import glob
import os
import unittest
from pathlib import Path
from unittest import mock

from app.services.soulseek_wishlist import DatFormatError, DatGraph, parse_dat, serialize_dat
from tools import soulseek_wishlist as cli


def sample_bytes() -> bytes:
    """Mini fichier au format SoulseekQt : réglages, mot de passe, un utilisateur, 2 recherches."""
    tables = [
        ("global", [(1, b"password"), (2, b"save_data_every")]),
        ("user", [(3, b"someone")]),
        ("global_value", [(4, b"secret"), (5, b"60")]),
        ("discard_repeated_results", [(6, b"1")]),
        ("wish_list_item", [(7, "Air Moon Safari".encode()), (8, "Café del Mar".encode())]),
        ("wish_list_item_enabled", [(9, b"1")]),
        ("received_results_from_users", [(10, b"2")]),
        ("wish_list_item_filter_text", [(11, b"flac")]),
    ]
    links = sorted([(1, 4), (2, 5), (3, 10), (6, 7), (7, 9), (8, 9), (7, 10), (8, 11)])
    return serialize_dat(tables, links)


class Rotation(unittest.TestCase):
    def test_garde_les_10_plus_recentes(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "sauvegardes-wishlist"
            names = [f"2026010{d}-120000" for d in range(1, 10)] + [f"202601{d}-120000" for d in range(10, 15)]
            for n in names:
                (root / n).mkdir(parents=True)
            (root / "notes").mkdir()
            (root / "readme.txt").write_text("x")
            cli.prune_backups(root)
            left = sorted(p.name for p in root.iterdir())
            self.assertEqual(left, sorted(names[-10:] + ["notes", "readme.txt"]))


class SauvegardeMemeSeconde(unittest.TestCase):
    def test_deux_sauvegardes_meme_seconde(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            data = Path(t) / "SoulseekQt"
            data.mkdir()
            (data / "soulseek-client.dat.1").write_bytes(b"x")
            with mock.patch.object(cli, "dat_files", lambda d: [data / "soulseek-client.dat.1"]), \
                    mock.patch.object(cli.time, "strftime", lambda f: "20260101-120000"):
                a, b = cli.backup(data), cli.backup(data)
            self.assertNotEqual(a, b)
            self.assertEqual(b.name, "20260101-120000-2")


class Format(unittest.TestCase):
    def test_roundtrip_identique(self):
        d = sample_bytes()
        self.assertEqual(DatGraph.from_bytes(d).to_bytes(), d)

    def test_fichier_tronque_refuse(self):
        with self.assertRaises(DatFormatError):
            DatGraph.from_bytes(sample_bytes()[:-3])

    @unittest.skipUnless(glob.glob("/tmp/slsk-audit/soulseek-client.dat.*"), "copie réelle absente")
    def test_copies_reelles_roundtrip(self):
        for f in glob.glob("/tmp/slsk-audit/soulseek-client.dat.*"):
            d = Path(f).read_bytes()
            self.assertEqual(DatGraph.from_bytes(d).to_bytes(), d, f)


class Operations(unittest.TestCase):
    def setUp(self):
        self.g = DatGraph.from_bytes(sample_bytes())
        self.sig = self.g.signature_hors_wishlist()

    def reread(self) -> DatGraph:
        out = self.g.to_bytes()
        t, links = parse_dat(out)
        ids = [i for _, rows in t for i, _ in rows]
        self.assertEqual(ids, list(range(1, len(ids) + 1)))           # id contigus
        self.assertEqual(links, sorted(set(links)))                   # liens triés, uniques
        self.assertTrue(all(a < b for a, b in links))
        g2 = DatGraph.from_bytes(out)
        self.assertEqual(g2.signature_hors_wishlist(), self.sig)       # reste intact (mot de passe compris)
        return g2

    def test_ajout_avec_attribut_active(self):
        self.assertTrue(self.g.add("Daft Punk Discovery FLAC"))
        g2 = self.reread()
        self.assertEqual(g2.wishlist()[-1], "Daft Punk Discovery FLAC")
        new_id = [i for i, v in g2.rows["wish_list_item"] if v == b"Daft Punk Discovery FLAC"][0]
        enabled = g2.rows["wish_list_item_enabled"][0][0]
        self.assertIn((min(new_id, enabled), max(new_id, enabled)), g2.links)

    def test_pas_de_doublon_casse_espaces_accents(self):
        self.assertFalse(self.g.add("air  moon SAFARI"))
        self.assertFalse(self.g.add("café del mar"))  # é décomposé (NFD macOS)

    def test_modification_garde_les_options(self):
        self.assertTrue(self.g.rename("Café del Mar", "Café del Mar Volume 1"))
        g2 = self.reread()
        self.assertIn("Café del Mar Volume 1", g2.wishlist())
        rid = [i for i, v in g2.rows["wish_list_item"] if v == "Café del Mar Volume 1".encode()][0]
        filt = g2.rows["wish_list_item_filter_text"][0][0]
        self.assertIn((min(rid, filt), max(rid, filt)), g2.links)     # filtre "flac" conservé

    def test_modification_vers_existante_refusee(self):
        with self.assertRaises(ValueError):
            self.g.rename("Café del Mar", "Air Moon Safari")

    def test_suppression_nettoie_les_attributs_exclusifs(self):
        self.assertTrue(self.g.remove("Café del Mar"))
        g2 = self.reread()
        self.assertEqual(g2.wishlist(), ["Air Moon Safari"])
        self.assertEqual(g2.rows["wish_list_item_filter_text"], [])   # filtre orphelin retiré
        self.assertEqual(len(g2.rows["wish_list_item_enabled"]), 1)   # encore utilisé par Air
        self.assertEqual(len(g2.rows["received_results_from_users"]), 1)  # partagé avec un utilisateur

    def test_suppression_de_tout(self):
        self.g.remove("Café del Mar")
        self.g.remove("Air Moon Safari")
        g2 = self.reread()
        self.assertEqual(g2.wishlist(), [])
        self.assertEqual(g2.rows["discard_repeated_results"], [])


class Plan(unittest.TestCase):
    def test_plan_et_idempotence(self):
        src = cli.Source(wanted=["Air Moon Safari", "Massive Attack Mezzanine"],
                         renames=[("Café del Mar", "Café del Mar Vol. 1")])
        current = ["Air Moon Safari", "Café del Mar", "Vieille recherche"]
        p = cli.build_plan(current, src, prune=False)
        self.assertEqual((p.add, p.rename, p.remove), (["Massive Attack Mezzanine"], [("Café del Mar", "Café del Mar Vol. 1")], []))
        p2 = cli.build_plan(["Air Moon Safari", "Café del Mar Vol. 1", "Vieille recherche", "Massive Attack Mezzanine"], src, prune=False)
        self.assertTrue(p2.empty())                                    # 2e passage : rien à faire
        p3 = cli.build_plan(current, src, prune=True)
        self.assertEqual(p3.remove, ["Vieille recherche"])

    def test_lecture_source(self):
        path = Path(self.id().replace(".", "_") + ".txt")
        path.write_text("# commentaire\n\nAir Moon Safari\nair moon safari\nA => \nX => Y\n", encoding="utf-8")
        try:
            s = cli.read_source(path)
        finally:
            path.unlink()
        self.assertEqual(s.wanted, ["Air Moon Safari"])
        self.assertEqual(s.renames, [("X", "Y")])
        self.assertEqual(len(s.ignored), 2)


class CliEndToEnd(unittest.TestCase):
    """Chaîne complète sur un dossier temporaire (jamais sur ~/.SoulseekQt)."""

    def test_appliquer_puis_relancer(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "1"
            data.mkdir()
            (data / "soulseek-client.dat.1000").write_bytes(sample_bytes())
            src = Path(tmp) / "recherches.txt"
            src.write_text("Air Moon Safari\nMassive Attack Mezzanine\nCafé del Mar => Café del Mar Vol. 1\n", encoding="utf-8")
            with mock.patch.object(cli, "soulseek_running", return_value=False), mock.patch("builtins.print"):
                self.assertEqual(cli.main([str(src), "--dossier", str(data), "--appliquer", "--oui"]), 0)
                files = sorted(data.glob("soulseek-client.dat.*"))
                self.assertEqual(len(files), 2)                         # original conservé + nouveau
                self.assertEqual(files[0].read_bytes(), sample_bytes())
                g = DatGraph.from_bytes(files[-1].read_bytes())
                self.assertEqual(g.wishlist(), ["Air Moon Safari", "Café del Mar Vol. 1", "Massive Attack Mezzanine"])
                self.assertTrue((Path(tmp) / "sauvegardes-wishlist").is_dir())
                # 2e exécution : idempotente, aucun nouveau fichier
                self.assertEqual(cli.main([str(src), "--dossier", str(data), "--appliquer", "--oui"]), 0)
                self.assertEqual(len(list(data.glob("soulseek-client.dat.*"))), 2)

    def test_add_to_wishlist_pour_app(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "1"
            data.mkdir()
            (data / "soulseek-client.dat.1000").write_bytes(sample_bytes())
            with mock.patch.object(cli, "soulseek_running", return_value=False):
                plan, new = cli.add_to_wishlist(["air moon  safari", "Massive Attack Mezzanine"], data_dir=data)
                self.assertEqual((plan.add, plan.remove), (["Massive Attack Mezzanine"], []))
                self.assertEqual(DatGraph.from_bytes(new.read_bytes()).wishlist(),
                                 ["Air Moon Safari", "Café del Mar", "Massive Attack Mezzanine"])
                self.assertEqual(cli.add_to_wishlist(["Massive Attack Mezzanine"], data_dir=data)[1], None)
            with mock.patch.object(cli, "soulseek_running", return_value=True):
                with self.assertRaises(RuntimeError):
                    cli.add_to_wishlist(["X"], data_dir=data)
            self.assertEqual(len(list(data.glob("soulseek-client.dat.*"))), 2)

    def test_remove_from_wishlist_pour_app(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "1"
            data.mkdir()
            (data / "soulseek-client.dat.1000").write_bytes(sample_bytes())
            with mock.patch.object(cli, "soulseek_running", return_value=False):
                plan, new = cli.remove_from_wishlist(["AIR  moon safari", "Inconnu"], data_dir=data)
                self.assertEqual(plan.remove, ["Air Moon Safari"])
                self.assertEqual(DatGraph.from_bytes(new.read_bytes()).wishlist(), ["Café del Mar"])
                self.assertEqual(cli.remove_from_wishlist(["Air Moon Safari"], data_dir=data)[1], None)
            with mock.patch.object(cli, "soulseek_running", return_value=True):
                with self.assertRaises(RuntimeError):
                    cli.remove_from_wishlist(["Café del Mar"], data_dir=data)
            self.assertEqual(len(list(data.glob("soulseek-client.dat.*"))), 2)

    def test_refus_si_soulseek_ouvert(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "1"
            data.mkdir()
            (data / "soulseek-client.dat.1000").write_bytes(sample_bytes())
            src = Path(tmp) / "r.txt"
            src.write_text("Nouveau\n", encoding="utf-8")
            with mock.patch.object(cli, "soulseek_running", return_value=True), mock.patch("builtins.print"):
                self.assertEqual(cli.main([str(src), "--dossier", str(data), "--appliquer", "--oui"]), 2)
            self.assertEqual(len(list(data.glob("soulseek-client.dat.*"))), 1)


if __name__ == "__main__":
    unittest.main()
