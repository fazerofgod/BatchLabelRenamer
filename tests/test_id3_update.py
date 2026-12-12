import struct
import tempfile
import unittest
from pathlib import Path

from app.features.id3.id3_utils import read_tags, update_tags, write_tags
from app.ui.widgets import forwards_to_tree


def _mp3(path: Path) -> None:
    path.write_bytes((b"\xff\xfb\x90\x00" + b"\x00" * 413) * 4)  # 4 frames MPEG1 L3 128 kbps silencieuses


def _flac(path: Path) -> None:
    info = struct.pack(">HH", 4096, 4096) + b"\x00" * 6 + struct.pack(">Q", (44100 << 44) | (1 << 41) | (15 << 36)) + b"\x00" * 16
    path.write_bytes(b"fLaC" + bytes([0x80, 0, 0, 34]) + info)  # STREAMINFO seul (suffisant pour mutagen)


class UpdateTagsTest(unittest.TestCase):
    def _check(self, make, name):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / name
            make(p)
            write_tags(p, {"title": "Mon titre", "artist": "Moi", "track": "3"})
            update_tags(p, album="Nouvel album", year="2015", title="")  # title vide = ignoré
            t = read_tags(p)
            self.assertEqual(t.get("album"), "Nouvel album")
            self.assertEqual(t.get("title"), "Mon titre")
            self.assertEqual(t.get("track"), "3")
            self.assertEqual(t.get("artist"), "Moi")
            self.assertTrue(t.get("year", "").startswith("2015"))

    def test_mp3_preserves_title_and_track(self):
        self._check(_mp3, "a.mp3")

    def test_flac_preserves_title_and_track(self):
        self._check(_flac, "a.flac")


class WheelForwardTest(unittest.TestCase):
    def test_forwards_only_for_direct_children_of_tree(self):
        class W:
            def __init__(self, parent): self._p = parent
            def winfo_parent(self): return self._p
        self.assertTrue(forwards_to_tree(W(".!frame.!treeview"), ".!frame.!treeview"))
        self.assertFalse(forwards_to_tree(W(".!frame"), ".!frame.!treeview"))


if __name__ == "__main__":
    unittest.main()
