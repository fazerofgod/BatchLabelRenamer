import unittest

from app.ui.soulseek_panel import build_rows


class BuildRowsTest(unittest.TestCase):
    def test_absentes_selectionnees_puis_a_verifier(self):
        a = {"title": "Alpha", "artist": "Foo", "catno": "RF001", "year": 2020}
        b = {"title": "Beta", "artist": "Bar", "catno": "RF002", "year": 2021}
        rows = build_rows([a], [(b, "Beta (dossier)")])
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0][4])
        self.assertEqual(rows[0][1:3], ("RF001", "2020"))
        self.assertFalse(rows[1][4])
        self.assertIn("Beta (dossier)", rows[1][3])


if __name__ == "__main__":
    unittest.main()
