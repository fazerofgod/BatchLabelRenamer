import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from app.ui import soulseek_panel as sp
from app.ui.theming import TOKENS, ease_calm, ease_out, lerp_hex
from tools import releases_manquantes as rm


class Couleurs(unittest.TestCase):
    def test_lerp_et_easing(self):
        self.assertEqual(lerp_hex((0, 0, 0), (255, 255, 255), 0), "#000000")
        self.assertEqual(lerp_hex((0, 0, 0), (255, 255, 255), 1), "#ffffff")
        self.assertEqual(lerp_hex((0, 100, 200), (100, 200, 0), 0.5), "#329664")
        self.assertEqual((ease_out(0), ease_out(1), ease_out(2)), (0, 1, 1))
        self.assertGreater(ease_out(0.5), 0.5)  # démarre vite


def _lum(h: str) -> float:
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class Calme(unittest.TestCase):
    def test_ease_calm(self):
        self.assertAlmostEqual(ease_calm(0), 0, places=6)
        self.assertAlmostEqual(ease_calm(1), 1, places=6)
        self.assertEqual((ease_calm(-1), ease_calm(2)), (ease_calm(0), ease_calm(1)))
        vals = [ease_calm(i / 50) for i in range(51)]
        self.assertEqual(vals, sorted(vals))  # monotone
        self.assertGreater(ease_calm(0.5), 0.5)

    def test_contrastes_wcag(self):
        for mode, tk_ in TOKENS.items():
            for fg in ("text", "secondary", "accent"):
                for surf in ("bg", "bar", "content"):
                    self.assertGreaterEqual(contrast(tk_[fg], tk_[surf]), 4.5, f"{mode} {fg}/{surf}")
            self.assertGreaterEqual(contrast("#FFFFFF", tk_["accent_fill"]), 4.5, f"{mode} blanc/accent_fill")
            for fg in ("success", "warning", "error"):
                for surf in ("bg", "bar", "content"):
                    self.assertGreaterEqual(contrast(tk_[fg], tk_[surf]), 4.5, f"{mode} {fg}/{surf}")
            for fg, surf in (("accent_text", "selection"), ("accent_text", "content"), ("tint_fg", "tint"),
                             ("ok_fg", "ok_bg"), ("neutral_fg", "neutral_bg"), ("warn_fg", "warn_bg"), ("err_fg", "err_bg")):
                self.assertGreaterEqual(contrast(tk_[fg], tk_[surf]), 4.5, f"{mode} {fg}/{surf}")
            for surf in ("bg", "bar", "content"):  # texte non essentiel seulement (en-têtes, raccourcis, lignes manquantes)
                self.assertGreaterEqual(contrast(tk_["tertiary"], tk_[surf]), 3.0, f"{mode} tertiary/{surf}")

    def test_memes_cles_clair_sombre(self):
        self.assertEqual(set(TOKENS["light"]), set(TOKENS["dark"]))


class Requetes(unittest.TestCase):
    def test_clean_query(self):
        self.assertEqual(rm.clean_query("Mr. Mike (2)  -  Deaf'N' Dumb*   - Funk"), "Mr. Mike Deaf'N' Dumb Funk")
        self.assertEqual(rm.clean_query(""), "")

    def test_search_text_inchange(self):
        self.assertEqual(rm.search_text({"artist": "Major Boys (2)", "title": "Khan Respect EP"}), "Major Boys Khan Respect EP")
        self.assertEqual(rm.search_text({"artist": "Various", "title": "Vol 1"}), "Vol 1")

    def test_release(self):
        self.assertEqual(sp.release_query("[RF001] The Night - Energy (1999)", "dossier"), "The Night Energy")
        self.assertEqual(sp.release_query("Résoudre par IA…", "[RF002] Foo (2) - Bar Baz (2000)"), "Foo Bar Baz")
        self.assertEqual(sp.release_query("", "Dossier sans tiret"), "Dossier sans tiret")

    def test_morceau(self):
        self.assertEqual(sp.track_query("A1. The Night - Energy.mp3", "Autre"), "The Night Energy")
        self.assertEqual(sp.track_query("01 - Energy.flac", "The Night"), "The Night Energy")
        self.assertEqual(sp.track_query("Energy.mp3", "The Night"), "The Night Energy")
        self.assertEqual(sp.track_query("B2 Funk Ya Head Up.wav"), "Funk Ya Head Up")
        self.assertEqual(sp.release_artist("", "[RF001] The Night - Energy"), "The Night")


class Raccourcis(unittest.TestCase):
    def test_garde_partage_menu_et_raccourci(self):
        from app.ui.main_window_part1 import MixinBootAndUI

        class Stub:
            pass
        stub, n = Stub(), []
        fn = lambda: n.append(1)
        menu, binding = MixinBootAndUI._once(stub, fn), MixinBootAndUI._once(stub, fn)
        self.assertIs(menu, binding)  # UN seul garde par commande
        menu(); binding()
        self.assertEqual(len(n), 1)


class FileSlsk(unittest.TestCase):
    def run_queue(self, running, add_side=None):
        events, tmp = [], tempfile.mkdtemp()
        done = threading.Event()

        def notify(kind, iids, payload):
            events.append((kind, sorted(i for _op, i, _t in iids)))
            if kind in ("ok", "err"):
                done.set()

        add = mock.Mock(side_effect=add_side or (lambda texts: ("plan", None)))
        with mock.patch.object(rm, "DEFAULT_TARGET", Path(tmp) / "r.txt"), \
                mock.patch.object(sp.sw, "add_to_wishlist", add), \
                mock.patch.object(sp.sw, "soulseek_running", running):
            q = sp.SlskQueue(notify, delay=0.05, retry=0.05)
            for i in ("a", "b", "c"):
                q.add(i, f"Artiste Titre {i}")
            self.assertTrue(done.wait(3))
            q.thread.join(2)
        return events, add, (Path(tmp) / "r.txt").read_text()

    def test_regroupement(self):
        events, add, txt = self.run_queue(lambda: False)
        self.assertEqual(events, [("ok", ["a", "b", "c"])])
        add.assert_called_once()  # UN seul appel pour les 3 clics
        self.assertIn("Artiste Titre b", txt)

    def test_attente_puis_succes(self):
        state = iter([True, True, False, False, False])  # SoulseekQt ouvert puis quitté
        events, add, _ = self.run_queue(lambda: next(state, False))
        self.assertEqual([k for k, _ in events], ["wait", "ok"])
        add.assert_called_once()

    def test_notify_qui_leve_ne_bloque_pas_la_file(self):
        calls = []

        def notify(kind, iids, payload):
            calls.append(kind)
            raise ValueError("boum")

        with mock.patch.object(rm, "DEFAULT_TARGET", Path(tempfile.mkdtemp()) / "r.txt"), \
                mock.patch.object(sp.sw, "add_to_wishlist", lambda t: ("plan", None)), \
                mock.patch.object(sp.sw, "soulseek_running", lambda: False):
            q = sp.SlskQueue(notify, delay=0.02, retry=0.02)
            q.add("a", "Un")
            q.thread.join(2)
            self.assertFalse(q.running)  # le thread a fini proprement
            q.add("b", "Deux")  # la file redémarre
            q.thread.join(2)
        self.assertEqual(calls, ["ok", "ok"])

    def test_clic_pendant_l_attente_est_ecrit(self):
        tmp, release, events = Path(tempfile.mkdtemp()) / "r.txt", threading.Event(), []
        done, waiting = threading.Event(), threading.Event()

        def notify(kind, iids, payload):
            events.append(kind)
            (waiting if kind == "wait" else done).set()

        with mock.patch.object(rm, "DEFAULT_TARGET", tmp), \
                mock.patch.object(sp.sw, "add_to_wishlist", lambda t: ("plan", None)), \
                mock.patch.object(sp.sw, "soulseek_running", lambda: not release.is_set()):
            q = sp.SlskQueue(notify, delay=0.02, retry=0.02)
            q.add("a", "Premier")
            self.assertTrue(waiting.wait(3))
            q.add("b", "Second tardif")
            time.sleep(0.3)  # plusieurs tours d'attente
            self.assertIn("Second tardif", tmp.read_text())  # écrit AVANT la reprise
            release.set()
            self.assertTrue(done.wait(3))
        self.assertEqual(events[0], "wait")

    def test_autre_erreur(self):
        events, _, _ = self.run_queue(lambda: False, add_side=ValueError("boum"))
        self.assertEqual(events, [("err", ["a", "b", "c"])])

    def test_retrait_ordre_et_timeout(self):
        tmp = Path(tempfile.mkdtemp()) / "r.txt"
        tmp.write_text("# c\nAncien\n", encoding="utf-8")
        events, add, rem = [], mock.Mock(return_value=("p", None)), mock.Mock(return_value=("p", None))
        done = threading.Event()

        def notify(kind, items, payload):
            events.append(kind)
            done.set()

        with mock.patch.object(rm, "DEFAULT_TARGET", tmp), \
                mock.patch.object(sp.sw, "add_to_wishlist", add), \
                mock.patch.object(sp.sw, "remove_from_wishlist", rem), \
                mock.patch.object(sp.sw, "soulseek_running", lambda: False):
            q = sp.SlskQueue(notify, delay=0.05, retry=0.02)
            q.add("a", "Nouveau")
            q.remove("b", "Ancien")
            q.add("c", "Ancien")  # dernier mot : « Ancien » est ré-ajouté, pas retiré
            self.assertTrue(done.wait(3))
            q.thread.join(2)
        add.assert_called_once_with(["Nouveau", "Ancien"])
        rem.assert_not_called()
        self.assertEqual(events, ["ok"])
        # attente bornée
        events.clear()
        done.clear()
        with mock.patch.object(rm, "DEFAULT_TARGET", tmp), mock.patch.object(sp.sw, "soulseek_running", lambda: True):
            q = sp.SlskQueue(notify, delay=0.02, retry=0.02, max_wait=0.1)
            q.remove("a", "Nouveau")
            self.assertTrue(done.wait(1) and (time.sleep(0.5) or True))
            q.thread.join(2)
        self.assertEqual(events, ["wait", "timeout"])
        self.assertNotIn("Nouveau", tmp.read_text())


if __name__ == "__main__":
    unittest.main()
