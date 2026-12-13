"""« Mes labels » : ordre manuel (move_label, ajout en fin, pas de troncature), renommage, préférence font_size, tailles de police."""
import unittest
from types import SimpleNamespace

from app.core import persistence as pe
from app.ui.theming import FONT_ATTRS, FONT_FLOOR, SIZE_BODY, font_sizes, row_height

U = [f"https://www.discogs.com/label/{i}-L{i}" for i in range(1, 5)]


def mem(urls=U):
    return SimpleNamespace(recent_labels=list(urls), hidden_labels=[], label_names={})


class MoveLabel(unittest.TestCase):
    def test_moves_and_bounds(self):
        m = mem()
        self.assertTrue(pe.move_label(m, U[2], "up"))
        self.assertEqual(m.recent_labels, [U[0], U[2], U[1], U[3]])
        self.assertTrue(pe.move_label(m, U[3], "top"))
        self.assertEqual(m.recent_labels[0], U[3])
        self.assertTrue(pe.move_label(m, U[3], "down"))
        self.assertTrue(pe.move_label(m, U[3], "bottom"))
        self.assertEqual(m.recent_labels[-1], U[3])
        before = list(m.recent_labels)
        for url, where in ((U[3], "down"), (U[3], "bottom"), (m.recent_labels[0], "up"), (m.recent_labels[0], "top"),
                           ("https://nope", "up"), (U[0], "sideways")):
            self.assertFalse(pe.move_label(m, url, where))
        self.assertEqual(m.recent_labels, before)

    def test_unnormalized_url(self):
        m = mem(["http://x/a b", "http://y"])
        self.assertTrue(pe.move_label(m, "http://x/a%20b", "bottom"))
        self.assertEqual(m.recent_labels, ["http://y", "http://x/a b"])
        self.assertEqual(pe.label_position(m, "http://x/a%20b "), (1, 2))


class OrderKept(unittest.TestCase):
    def test_existing_keeps_place_new_goes_last_no_truncation(self):
        m = mem()
        pe.register_label(m, U[2])  # déjà présent : ne bouge pas
        self.assertEqual(m.recent_labels, U)
        pe.register_label(m, "https://www.discogs.com/label/99-New")
        self.assertEqual(m.recent_labels[-1], "https://www.discogs.com/label/99-New")
        many = mem([f"u{i}" for i in range(40)])
        pe.register_label(many, "u-new")
        self.assertEqual((len(many.recent_labels), many.recent_labels[0]), (41, "u0"))

    def test_restore_appends(self):
        m = mem()
        m.hidden_labels = ["https://x/hidden"]
        pe.restore_label(m, "https://x/hidden")
        self.assertEqual((m.recent_labels[-1], m.hidden_labels), ("https://x/hidden", []))


class Rename(unittest.TestCase):
    def test_rename(self):
        m = mem()
        self.assertFalse(pe.rename_label(m, U[0], "   "))
        self.assertEqual(m.label_names, {})
        self.assertTrue(pe.rename_label(m, U[0], "  Mon nom "))
        self.assertEqual(m.label_names[U[0]], "Mon nom")

    def test_updates_raw_key_too(self):
        m = mem()
        m.label_names = {"https://www.discogs.com/fr/label/1-x/": "Ancien"}
        pe.rename_label(m, "https://www.discogs.com/fr/label/1-x/", "Neuf")
        self.assertEqual(set(m.label_names.values()), {"Neuf"})


class FontSize(unittest.TestCase):
    def test_pref(self):
        self.assertEqual(pe.pref(SimpleNamespace(prefs={}), "font_size"), 13)
        self.assertEqual(pe.clean_prefs({"font_size": "huge"}), {})
        self.assertEqual(pe.clean_prefs({"font_size": None}), {})
        self.assertEqual(pe.clean_prefs({"font_size": True}), {})
        for old, new in (("small", 12), ("standard", 13), ("large", 15), ("xlarge", 16)):  # anciennes valeurs texte
            self.assertEqual(pe.clean_prefs({"font_size": old}), {"font_size": new})
        for raw, new in ((8, 8), (16, 16), (7, 8), (99, 16), (-3, 8), (12.6, 13)):  # bornes
            self.assertEqual(pe.clean_prefs({"font_size": raw}), {"font_size": new})

    def test_sizes_and_row_height(self):
        self.assertEqual(font_sizes(13)["font_body"], SIZE_BODY)
        self.assertEqual(font_sizes(13), dict(FONT_ATTRS))
        self.assertEqual(font_sizes(16)["font_body"], 16)
        self.assertEqual(font_sizes(16)["font_title"], 17)
        self.assertEqual(font_sizes(8)["font_body"], 8)
        self.assertEqual(font_sizes(8)["font_title"], 9)
        for n in range(8, 17):
            self.assertGreaterEqual(min(font_sizes(n).values()), FONT_FLOOR)
        self.assertEqual(font_sizes("bogus"), font_sizes(13))
        self.assertEqual(font_sizes("xlarge"), font_sizes(16))
        self.assertEqual(row_height(48, 16), 48)  # la densité l'emporte
        self.assertEqual(row_height(40, 30), 46)  # police + marge l'emporte


if __name__ == "__main__":
    unittest.main()


class LastLabelUrl(unittest.TestCase):
    def test_last_label_url_persisted(self):
        from app.core.persistence import _default_mem, _to_plain_dict
        m = _default_mem()
        self.assertEqual(m.last_label_url, "")
        m.last_label_url = "https://www.discogs.com/label/1-X"
        self.assertEqual(_to_plain_dict(m)["last_label_url"], "https://www.discogs.com/label/1-X")


class SortLabels(unittest.TestCase):
    def test_sort_by_display_name_ignores_case_and_accents(self):
        from types import SimpleNamespace
        from app.core.persistence import sort_labels
        names = {"https://www.discogs.com/label/1-a": "funk Records", "https://www.discogs.com/label/2-b": "Écho",
                 "https://www.discogs.com/label/3-c": "Black Jack", "https://www.discogs.com/label/4-d": "Frappé"}
        mem = SimpleNamespace(recent_labels=list(names))
        self.assertTrue(sort_labels(mem, names.get))
        self.assertEqual([names[u] for u in mem.recent_labels], ["Black Jack", "Écho", "Frappé", "funk Records"])
        self.assertFalse(sort_labels(mem, names.get))  # déjà trié : rien ne change
