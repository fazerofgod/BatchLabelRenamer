import unittest

from app.ui.filters import make_haystack, row_visible, segment_counts, split_flex, truncate_text
from app.ui.theming import TOKENS
from tests.test_design import contrast


class Predicat(unittest.TestCase):
    def test_segments(self):
        h = make_haystack("[CAT-001] Artiste – Titre (2001)", "CAT-001", "")
        self.assertTrue(row_visible("owned", False, "all", h, ""))
        self.assertTrue(row_visible("owned", False, "owned", h, ""))
        self.assertFalse(row_visible("missing", False, "owned", h, ""))
        self.assertTrue(row_visible("missing", False, "missing", h, ""))
        self.assertFalse(row_visible("owned", True, "missing", h, ""))
        self.assertTrue(row_visible("owned", True, "slsk", h, ""))
        self.assertFalse(row_visible("missing", False, "slsk", h, ""))

    def test_requete_insensible_casse_accents(self):
        h = make_haystack("Étienne – Été", "", "Proposition X")
        self.assertTrue(row_visible("owned", False, "all", h, make_haystack("ETIENNE")))
        self.assertTrue(row_visible("owned", False, "all", h, make_haystack("proposition")))
        self.assertFalse(row_visible("owned", False, "all", h, make_haystack("zzz")))

    def test_combine_segment_et_requete(self):
        h = make_haystack("Foo", "ABC 1")
        self.assertTrue(row_visible("missing", False, "missing", h, "abc"))
        self.assertFalse(row_visible("owned", False, "missing", h, "abc"))
        self.assertFalse(row_visible("missing", False, "missing", h, "nope"))

    def test_compteurs(self):
        c = segment_counts([("owned", True), ("missing", False), ("missing", True)])
        self.assertEqual(c, {"all": 3, "owned": 1, "missing": 2, "slsk": 2})
        self.assertEqual(segment_counts([])["all"], 0)


class Troncature(unittest.TestCase):
    m = staticmethod(len)  # 1 px par caractère

    def test_tient(self):
        self.assertEqual(truncate_text("abc", 3, self.m), "abc")

    def test_coupe(self):
        self.assertEqual(truncate_text("abcdefghij", 6, self.m), "abcde…")

    def test_bords(self):
        self.assertEqual(truncate_text("abc", 0, self.m), "")
        self.assertEqual(truncate_text("abcdef", 1, self.m), "…")

    def test_pas_despace_avant_ellipse(self):
        self.assertEqual(truncate_text("ab cdef", 4, self.m), "ab…")


class Colonnes(unittest.TestCase):
    def test_somme_et_plancher_nom(self):
        for total, fixed, n0, n1 in ((900, 300, 100, 100), (900, 300, 800, 800), (620, 300, 400, 400), (1500, 300, 300, 200)):
            w0, w1 = split_flex(total, fixed, n0, n1)
            self.assertEqual(w0 + w1, total - fixed)
            self.assertGreaterEqual(w1, 100)
            self.assertGreaterEqual(w0, min(int(total * 0.4), total - fixed - max(100, (total - fixed) // 5)))

    def test_nom_prioritaire(self):
        w0, w1 = split_flex(1200, 300, 500, 500)
        self.assertGreater(w0, w1)


class ContrasteSelection(unittest.TestCase):
    def test_missing_sel_lisible(self):
        for mode, t in TOKENS.items():
            self.assertGreaterEqual(contrast(t["secondary"], t["selection"]), 4.5, mode)


if __name__ == "__main__":
    unittest.main()
