import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.core.persistence import normalize_label_url, register_label


class NormalizeLabelUrl(unittest.TestCase):
    def test_valid_forms(self):
        for raw, want in [
            ("https://www.discogs.com/label/782-Black-Jack", "https://www.discogs.com/label/782-Black-Jack"),
            ("discogs.com/label/782-Black-Jack/", "https://discogs.com/label/782-Black-Jack"),
            ("https://www.discogs.com/fr/label/4261-Funk%20Records?page=2", "https://www.discogs.com/fr/label/4261-Funk Records"),
            ("https://www.discogs.com/label/8778", "https://www.discogs.com/label/8778"),
        ]:
            self.assertEqual(normalize_label_url(raw), (want, ""), raw)

    def test_invalid(self):
        for raw in ("", "   ", "https://www.discogs.com/release/123-x", "https://example.com/label/1-x", "label/abc"):
            url, err = normalize_label_url(raw)
            self.assertEqual(url, "")
            self.assertTrue(err)


class RegisterLabel(unittest.TestCase):
    def test_recents_and_assoc(self):
        with tempfile.TemporaryDirectory() as d:
            mem = SimpleNamespace(recent_labels=["https://www.discogs.com/label/1-A"], assoc_dir2url={}, assoc_url2dir={})
            url = "https://www.discogs.com/label/2-B"
            register_label(mem, url, d)
            # « Mes labels » : ordre manuel, un nouveau label est ajouté en fin de liste (plus en tête)
            self.assertEqual(mem.recent_labels, ["https://www.discogs.com/label/1-A", url])
            key = str(Path(d).resolve())
            self.assertEqual(mem.assoc_dir2url[key], url)
            self.assertEqual(mem.assoc_url2dir[url], key)

    def test_without_folder(self):
        mem = SimpleNamespace(recent_labels=[])
        register_label(mem, "https://www.discogs.com/label/3-C")
        self.assertEqual(mem.recent_labels, ["https://www.discogs.com/label/3-C"])
        self.assertFalse(hasattr(mem, "assoc_dir2url"))


class LabelDisplayName(unittest.TestCase):
    def test_register_stores_name(self):
        mem = SimpleNamespace(recent_labels=[])
        register_label(mem, "https://www.discogs.com/label/9-X", "", name="X")
        self.assertEqual(mem.label_names["https://www.discogs.com/label/9-X"], "X")

    def test_display_name_normalized_lookup(self):
        from app.ui.main_window_part1 import MixinBootAndUI
        key = "https://www.discogs.com/fr/label/123-Foo"
        fake = SimpleNamespace(mem=SimpleNamespace(label_names={key: "Foo Exact"}))
        self.assertEqual(MixinBootAndUI._label_display_name(fake, key + "/"), "Foo Exact")
        self.assertEqual(MixinBootAndUI._label_display_name(fake, ""), "")


if __name__ == "__main__":
    unittest.main()
