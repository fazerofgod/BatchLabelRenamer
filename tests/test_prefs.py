import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.core import persistence as pe
from app.ui import soulseek_panel as sp
from app.ui.settings_window import (clear_dirs, dir_size, validate_library_dir, validate_slsk_dir, validate_slsk_target,
                                    validate_token)
from tools import releases_manquantes as rm

U1 = "https://www.discogs.com/label/782-Black-Jack"
U2 = "https://www.discogs.com/label/6702-Royal-Fluo"


class PrefsTests(unittest.TestCase):
    def test_defaults_et_pref(self):
        self.assertEqual(pe.pref(SimpleNamespace(prefs={}), "theme"), "system")
        self.assertEqual(pe.pref(SimpleNamespace(prefs={"theme": "dark"}), "theme"), "dark")
        self.assertEqual(pe.pref(SimpleNamespace(), "density"), "standard")  # mem sans attribut prefs
        self.assertEqual(set(pe.DEFAULT_PREFS), {
            "startup_restore", "startup_scan", "finder_reveal", "autosearch", "label_images", "slsk_dir", "slsk_target",
            "slsk_dash", "slsk_confirm_remove", "theme", "density", "font_size"})

    def test_roundtrip_et_valeurs_invalides(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(pe, "MEM_PATH", Path(d) / "memory.json"):
            mem = pe.load_memory()
            self.assertEqual((mem.prefs, mem.hidden_labels), ({}, []))
            mem.prefs = {"theme": "dark", "slsk_dash": True, "slsk_dir": "/x"}
            mem.hidden_labels = [U1]
            pe.save_memory(mem)
            again = pe.load_memory()
            self.assertEqual(again.prefs, {"theme": "dark", "slsk_dash": True, "slsk_dir": "/x"})
            self.assertEqual(again.hidden_labels, [U1])
            raw = json.loads(pe.MEM_PATH.read_text())
            raw["prefs"] = {"theme": "rose", "density": 3, "autosearch": "oui", "inconnue": True, "finder_reveal": "select",
                            "startup_scan": False}
            raw["hidden_labels"] = [U2, 7, None, U2]
            pe.MEM_PATH.write_text(json.dumps(raw))
            bad = pe.load_memory()
            self.assertEqual(bad.prefs, {"finder_reveal": "select", "startup_scan": False})
            self.assertEqual(bad.hidden_labels, [U2])
            pe.MEM_PATH.write_text(json.dumps({"prefs": [1], "hidden_labels": "x"}))
            self.assertEqual((pe.load_memory().prefs, pe.load_memory().hidden_labels), ({}, []))


class HiddenLabelsTests(unittest.TestCase):
    def test_masquage_restauration(self):
        mem = SimpleNamespace(recent_labels=[U2], hidden_labels=[])
        pe.hide_label(mem, U1)
        pe.hide_label(mem, U2)
        pe.hide_label(mem, U1)  # dédoublonné, remonte en tête
        self.assertEqual(mem.hidden_labels, [U1, U2])
        pe.restore_label(mem, U2)
        self.assertEqual((mem.hidden_labels, mem.recent_labels), ([U1], [U2]))
        pe.restore_label(mem, U1)
        # « Mes labels » : un label restauré est ajouté en fin de liste (plus en tête)
        self.assertEqual((mem.hidden_labels, mem.recent_labels), ([], [U2, U1]))

    def test_max_50_et_oublier(self):
        mem = SimpleNamespace(recent_labels=[], hidden_labels=[])
        for i in range(60):
            pe.hide_label(mem, f"https://www.discogs.com/label/{i}-x")
        self.assertEqual(len(mem.hidden_labels), 50)
        self.assertEqual(mem.hidden_labels[0], "https://www.discogs.com/label/59-x")
        pe.forget_label(mem, "https://www.discogs.com/label/59-x")
        self.assertEqual(len(mem.hidden_labels), 49)
        self.assertEqual(mem.recent_labels, [])

    def test_reajout_demasque(self):
        mem = SimpleNamespace(recent_labels=[], hidden_labels=[U1, U2])
        pe.register_label(mem, U1)
        self.assertEqual((mem.hidden_labels, mem.recent_labels), ([U2], [U1]))


class QueryFormatTests(unittest.TestCase):
    def test_release_query(self):
        self.assertEqual(sp.release_query("[RF001] The Night - Energy (1999)", "d"), "The Night Energy")
        self.assertEqual(sp.release_query("[RF001] The Night - Energy (1999)", "d", dash=True), "The Night - Energy")
        self.assertEqual(sp.release_query("", "Dossier sans tiret", dash=True), "Dossier sans tiret")

    def test_track_query(self):
        self.assertEqual(sp.track_query("A1. The Night - Energy.mp3", "Autre"), "The Night Energy")
        self.assertEqual(sp.track_query("A1. The Night - Energy.mp3", "Autre", dash=True), "The Night - Energy")
        self.assertEqual(sp.track_query("Energy.mp3", "The Night", dash=True), "The Night - Energy")
        self.assertEqual(sp.track_query("Energy.mp3", "", dash=True), "Energy")

    def test_search_text(self):
        rel = {"artist": "Major Boys (2)", "title": "Khan Respect EP"}
        self.assertEqual(rm.search_text(rel, dash=True), "Major Boys - Khan Respect EP")
        self.assertEqual(rm.search_text({"artist": "Various", "title": "Vol 1"}, dash=True), "Vol 1")

    def test_deux_formats_reconnus(self):
        present = {}
        for t in ("Major Boys - Khan Respect EP", "Daft Punk Discovery"):
            present.setdefault(sp.loose_key(t), []).append(t)
        self.assertEqual(sp.match_present(["Major Boys Khan Respect EP"], present), ["Major Boys - Khan Respect EP"])
        self.assertEqual(sp.match_present(["major boys - khan respect ep"], present), ["Major Boys - Khan Respect EP"])
        self.assertEqual(sp.match_present(["daft punk - discovery", "Daft Punk Discovery"], present), ["Daft Punk Discovery"])
        self.assertEqual(sp.match_present(["Autre chose"], present), [])


class SlskPathsTests(unittest.TestCase):
    def test_slsk_paths(self):
        self.assertEqual(sp.slsk_paths(SimpleNamespace(prefs={})), (None, None))
        d, t = sp.slsk_paths(SimpleNamespace(prefs={"slsk_dir": "/a", "slsk_target": "/b.txt"}))
        self.assertEqual((d, t), (Path("/a"), Path("/b.txt")))

    def test_present_texts_cible_configuree(self):
        with tempfile.TemporaryDirectory() as d:
            t = Path(d) / "r.txt"
            t.write_text("# c\nMajor Boys - Khan\nA => B C\n", encoding="utf-8")
            present = sp.present_texts(Path(d), t)  # dossier sans .dat : ignoré
            self.assertEqual(present[sp.loose_key("Major Boys Khan")], ["Major Boys - Khan"])
            self.assertIn(sp.loose_key("B C"), present)

    def test_file_utilise_dossier_et_cible_configures(self):
        with tempfile.TemporaryDirectory() as d:
            target, done, add = Path(d) / "r.txt", threading.Event(), mock.Mock(return_value=("p", None))
            with mock.patch.object(sp.sw, "add_to_wishlist", add), mock.patch.object(sp.sw, "soulseek_running", lambda: False):
                q = sp.SlskQueue(lambda k, i, p: done.set(), delay=0.02, paths=lambda: (Path("/cfg"), target))
                q.add("a", "Un - Deux")
                self.assertTrue(done.wait(3))
                q.thread.join(2)
            add.assert_called_once_with(["Un - Deux"], data_dir=Path("/cfg"))
            self.assertIn("Un - Deux", target.read_text())


class ValidationTests(unittest.TestCase):
    def test_library_et_slsk(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(validate_library_dir(""))
            self.assertIsNone(validate_library_dir(d))
            self.assertIn("introuvable", validate_library_dir(d + "/nope"))
            self.assertIsNone(validate_slsk_dir(""))
            self.assertIn("introuvable", validate_slsk_dir(d + "/nope"))
            self.assertIn("soulseek-client.dat", validate_slsk_dir(d))
            (Path(d) / "soulseek-client.dat.1700000000000").write_bytes(b"")
            self.assertIsNone(validate_slsk_dir(d))
            self.assertIsNone(validate_slsk_target(""))
            self.assertIsNone(validate_slsk_target(d + "/r.txt"))
            self.assertIn("dossier", validate_slsk_target(d))
            self.assertIn("introuvable", validate_slsk_target(d + "/x/r.txt"))

    def test_token(self):
        self.assertIsNone(validate_token(""))
        self.assertIsNone(validate_token("abc123"))
        for bad in ("a b", "a'b", "a$b"):
            self.assertIsNotNone(validate_token(bad))


class CacheTests(unittest.TestCase):
    def test_taille_et_vidage(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / "cache", Path(d) / "temp"
            (a / "images").mkdir(parents=True)
            (b / "ai_cache").mkdir(parents=True)
            (a / "images" / "x.bin").write_bytes(b"1234")
            (a / "y.bin").write_bytes(b"12")
            (b / "ai_cache" / "z.json").write_bytes(b"123456")
            self.assertEqual(dir_size([a, b]), 12)
            self.assertEqual(clear_dirs([a, b]), 12)
            self.assertEqual(dir_size([a, b]), 0)
            self.assertTrue(a.is_dir() and b.is_dir())


if __name__ == "__main__":
    unittest.main()
