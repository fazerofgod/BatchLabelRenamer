import unittest

from app.core.vinyl import (
    global_track_numbers, natural_key, normalize_position, order_tracks,
    parse_position, position_from_filename, strip_position_prefix,
)


class ParsePosition(unittest.TestCase):
    def test_vinyl_variants(self):
        cases = {
            "A1": ("A", 1, ""), "B2": ("B", 2, ""), "C1": ("C", 1, ""), "a3": ("A", 3, ""),
            "A1a": ("A", 1, "a"), "A1b": ("A", 1, "b"), "Side A - 1": ("A", 1, ""),
            "Side B-2": ("B", 2, ""), "Face C: 3": ("C", 3, ""), "AA1": ("AA", 1, ""),
            "A": ("A", 0, ""), "A10": ("A", 10, ""),
        }
        for raw, (side, num, sub) in cases.items():
            p = parse_position(raw)
            self.assertEqual((p.kind, p.side, p.num, p.sub), ("vinyl", side, num, sub), raw)

    def test_numeric_and_unknown(self):
        self.assertEqual(parse_position("7")[:4], ("number", "", 1, 7))
        self.assertEqual(parse_position("CD2-3")[:4], ("number", "", 2, 3))
        self.assertEqual(parse_position("1-12")[:4], ("number", "", 1, 12))
        for raw in ("", None, "Video", "Bonus Track"):
            self.assertEqual(parse_position(raw).kind, "unknown", raw)


class GlobalNumbering(unittest.TestCase):
    def test_ep_continues_across_sides(self):
        self.assertEqual(global_track_numbers(["A1", "A2", "B1", "B2"]), [1, 2, 3, 4])

    def test_side_b_does_not_reset(self):
        self.assertEqual(global_track_numbers(["A1", "B1", "B2", "B3"]), [1, 2, 3, 4])

    def test_natural_sort_a10_after_a2(self):
        pos = ["A10", "A2", "A1", "B1"]
        self.assertEqual([pos[i] for i in order_tracks(pos)], ["A1", "A2", "A10", "B1"])
        self.assertEqual(global_track_numbers(pos), [3, 2, 1, 4])

    def test_double_lp(self):
        pos = ["A1", "A2", "B1", "C1", "C2", "D1", "D2"]
        self.assertEqual(global_track_numbers(pos), [1, 2, 3, 4, 5, 6, 7])

    def test_unsorted_input_is_reordered(self):
        self.assertEqual(global_track_numbers(["D1", "C1", "B1", "A1"]), [4, 3, 2, 1])

    def test_single_sided(self):
        self.assertEqual(global_track_numbers(["A1", "A2", "A3"]), [1, 2, 3])
        self.assertEqual(global_track_numbers(["A", "B"]), [1, 2])

    def test_subtracks(self):
        self.assertEqual(global_track_numbers(["A1a", "A1b", "A2", "B1"]), [1, 2, 3, 4])

    def test_aa_side_single(self):
        self.assertEqual(global_track_numbers(["AA1", "A1"]), [2, 1])

    def test_mixed_vinyl_plus_digital_bonus(self):
        # vinyle d'abord, puis bonus numériques numérotés, puis positions inconnues (ordre d'origine)
        pos = ["Bonus", "A1", "5", "B1", "", "A2", "6"]
        order = [pos[i] for i in order_tracks(pos)]
        self.assertEqual(order, ["A1", "A2", "B1", "5", "6", "Bonus", ""])
        self.assertEqual(global_track_numbers(pos), [6, 1, 4, 3, 7, 2, 5])

    def test_cd_multi_disc(self):
        self.assertEqual(global_track_numbers(["2-1", "1-2", "1-1"]), [3, 2, 1])

    def test_empty(self):
        self.assertEqual(global_track_numbers([]), [])


class Filenames(unittest.TestCase):
    def test_position_from_filename(self):
        cases = {
            "A1. The Funksters - Squeeze": "A1", "B2 - Feel So Good": "B2",
            "a1a_intro": "A1a", "C10 Title": "C10", "01 - Major Boys - Khan Respect": "1",
            "02.The Night - Disco Magic": "2", "08. Devil": "8",
            "Energy": None, "DJ Funk - Track": None, "B2B Session": None, "1999 - Title": None,
            "Stephane B & Robert Collado - Feel The Sax": None,
        }
        for stem, expected in cases.items():
            self.assertEqual(position_from_filename(stem), expected, stem)

    def test_strip_prefix(self):
        self.assertEqual(strip_position_prefix("A1. The Funksters - Squeeze"), "The Funksters - Squeeze")
        self.assertEqual(strip_position_prefix("02.The Night - Disco Magic"), "The Night - Disco Magic")
        self.assertEqual(strip_position_prefix("Energy"), "Energy")
        self.assertEqual(strip_position_prefix("A1"), "A1")

    def test_normalize_matches_equivalent_positions(self):
        self.assertEqual(normalize_position("Side A - 1"), normalize_position("A1"))
        self.assertEqual(normalize_position("01"), normalize_position("1"))
        self.assertNotEqual(normalize_position("A1"), normalize_position("A1a"))

    def test_natural_key(self):
        names = ["A10.mp3", "A2.mp3", "A1.mp3", "track 10", "track 2"]
        self.assertEqual(sorted(names, key=natural_key), ["A1.mp3", "A2.mp3", "A10.mp3", "track 2", "track 10"])


if __name__ == "__main__":
    unittest.main()
