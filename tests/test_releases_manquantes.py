import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.releases_manquantes import catno_sort_key, compare, main, match_releases, remove_searches, search_text

FOLDERS = [
    "[RF001] The Night – Energy : Disco Magic (1999)",
    "[RF002]The Funksters (Robbie Rivera) - Essential Grooves Part 1 (1999)",
    "Stephane B - Funky Stuff",  # pas de référence : retrouvé par le titre
]
RELEASES = [
    {"id": 1, "artist": "The Night", "title": "Energy / Disco Magic", "catno": "RF 001"},
    {"id": 11, "artist": "The Night", "title": "Energy / Disco Magic", "catno": "RF 001"},  # autre format
    {"id": 2, "artist": "The Funksters", "title": "Essential Grooves Part 1", "catno": "RF-002, RF002CD"},
    {"id": 4, "artist": "Stephane B", "title": "Funky Stuff", "catno": "RF004"},
    {"id": 5, "artist": "Deaf'N' Dumb Crew*", "title": "Funk Ya Head Up !", "catno": "RF003"},
    {"id": 6, "artist": "Various", "title": "Royal Flush - Volume 1", "catno": "RFCD01", "year": 2000},
    {"id": 7, "artist": "Major Boys (2)", "title": "Khan Respect EP", "catno": "none"},
]


class MatchTests(unittest.TestCase):
    def test_match_releases(self):
        owned, missing = match_releases(RELEASES, [Path(f) for f in FOLDERS])
        self.assertEqual(owned, {1: Path(FOLDERS[0]), 11: Path(FOLDERS[0]),  # catno exact + autre format
                                 2: Path(FOLDERS[1]),                         # catno multiple
                                 4: Path(FOLDERS[2])})                        # par le titre
        self.assertEqual([r["id"] for r in missing], [5, 6, 7])

    def test_rien(self):
        self.assertEqual(match_releases(RELEASES, []), ({}, [r for r in RELEASES if r["id"] != 11]))
        self.assertEqual(match_releases([], [Path("[X1] a")]), ({}, []))

    def test_tri_catno(self):
        rels = [("RF10", "b"), ("RF2", "c"), ("", "a"), ("none", "A0"), ("RF1, RF1CD", "d")]
        order = sorted(rels, key=lambda r: catno_sort_key(*r))
        self.assertEqual([r[0] for r in order], ["RF1, RF1CD", "RF2", "RF10", "", "none"])


class RemoveSearchesTests(unittest.TestCase):
    def test_remove_searches(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "r.txt"
            f.write_text("# en-tête\nAir  Moon Safari\nancien => Nouveau Titre\nAutre\n\n", encoding="utf-8")
            gone = remove_searches(f, ["air moon safari", "nouveau titre", "absent"])
            self.assertEqual(gone, ["Air  Moon Safari", "ancien => Nouveau Titre"])
            self.assertEqual(f.read_text(encoding="utf-8"), "# en-tête\nAutre\n\n")
            self.assertEqual(remove_searches(f, ["absent"]), [])
            self.assertEqual(remove_searches(Path(tmp) / "nope.txt", ["x"]), [])


class CompareTests(unittest.TestCase):
    def test_compare(self):
        missing, by_title, by_cat = compare(RELEASES, FOLDERS)
        self.assertEqual(by_cat, 2)  # RF001 (doublon de format compté une fois), RF002
        self.assertEqual([(r["id"], f) for r, f in by_title], [(4, FOLDERS[2])])
        self.assertEqual([r["id"] for r in missing], [5, 6, 7])

    def test_search_text(self):
        self.assertEqual(search_text(RELEASES[4]), "Deaf'N' Dumb Crew Funk Ya Head Up")
        self.assertEqual(search_text(RELEASES[5]), "Royal Flush Volume 1")
        self.assertEqual(search_text(RELEASES[6]), "Major Boys Khan Respect EP")


class MainTests(unittest.TestCase):
    def test_append_dedup_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            label = Path(d, "label")
            for f in FOLDERS:
                (label / f).mkdir(parents=True)
            target = Path(d, "recherches.txt")
            target.write_text("# entête\nMajor Boys Khan Respect EP", encoding="utf-8")  # sans \n final
            args = [str(label), "--label", "https://www.discogs.com/label/123-Royal-Flush", "--cible", str(target)]
            with mock.patch.dict(os.environ, {"DISCOGS_TOKEN": "x"}), \
                    mock.patch("app.services.discogs_utils.fetch_label_releases", return_value=RELEASES) as f:
                self.assertEqual(main(args), 0)  # aperçu : rien écrit
                self.assertEqual(target.read_text(encoding="utf-8").count("\n"), 1)
                self.assertEqual(main(args + ["--ecrire", "--oui"]), 0)
                f.assert_called_with(123)
                after = target.read_text(encoding="utf-8")
                self.assertEqual(main(args + ["--ecrire", "--oui"]), 0)  # 2e passage : rien de plus
                self.assertEqual(target.read_text(encoding="utf-8"), after)
            lines = after.splitlines()
            self.assertEqual(lines[1], "Major Boys Khan Respect EP")
            self.assertEqual(lines[-2:], ["Deaf'N' Dumb Crew Funk Ya Head Up", "Royal Flush Volume 1"])
            self.assertEqual(after.count("Major Boys"), 1)


if __name__ == "__main__":
    unittest.main()
