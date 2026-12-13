import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.core.persistence import registered_dirs, visible_label_urls
from app.core.utils import list_subdirs

A = "https://www.discogs.com/label/1-A"
B = "https://www.discogs.com/label/2-B"


class VisibleAndRegistered(unittest.TestCase):
    def mem(self):
        return SimpleNamespace(recent_labels=[A, "https://www.discogs.com/fr/label/2-B/"], hidden_labels=[B],
                               assoc_dir2url={"/x/a": A, "/x/b": B, "/x/c": ""})

    def test_visible_excludes_hidden_and_normalizes(self):
        self.assertEqual(visible_label_urls(self.mem()), {A})
        m = self.mem(); m.hidden_labels = []
        self.assertEqual(visible_label_urls(m), {A, B})  # /fr/ et « / » final ramenés à la même clé

    def test_registered_dirs_visible_only(self):
        self.assertEqual(registered_dirs(self.mem()), {"/x/a": A})


class ListSubdirs(unittest.TestCase):
    def test_hidden_excluded_special_first_then_lexicographic(self):
        with tempfile.TemporaryDirectory() as t:
            for n in ("d2", "Écho", "d10", "_misc", "[a]", "Bass", "1000", ".hid"):
                (Path(t) / n).mkdir()
            (Path(t) / "f.txt").write_text("")
            self.assertEqual(list_subdirs(t), ["[a]", "_misc", "1000", "Bass", "d10", "d2", "Écho"])


if __name__ == "__main__":
    unittest.main()
