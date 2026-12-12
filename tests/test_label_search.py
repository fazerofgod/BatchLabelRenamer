import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core import persistence
from app.services import discogs_utils as du


class _Resp:
    def __init__(self, js):
        self._js = js

    def json(self):
        return self._js


class RankTests(unittest.TestCase):
    def test_exact_first_accents_case(self):
        res = [{"title": "Black Jack Records"}, {"title": "BLACK JACK"}, {"title": "Black Jack 2"}]
        out = du.rank_label_results("black jack", res)
        self.assertEqual(out[0]["title"], "BLACK JACK")
        self.assertEqual(out[0]["score"], 100)
        self.assertTrue(all(r["score"] < 100 for r in out[1:]))
        self.assertEqual(du.rank_label_results("Éditions", [{"title": "editions"}])[0]["score"], 100)

    def test_stable(self):
        res = [{"title": "Zzz", "n": 1}, {"title": "Yyy", "n": 2}]
        self.assertEqual([r["n"] for r in du.rank_label_results("qqq", res)], [1, 2])


class SearchTests(unittest.TestCase):
    def test_mapping_and_params(self):
        js = {"results": [
            {"id": 782, "title": "Black Jack", "uri": "/label/782-Black-Jack", "thumb": "t.jpg"},
            {"title": "sans id", "uri": "/label/1-x"},
            {"id": 5, "title": "mauvais uri", "uri": "/artist/5-x"},
            {"id": "abc", "uri": "/label/9-x"},
        ]}
        with mock.patch.object(du, "_get_with_retry", return_value=_Resp(js)) as g:
            out = du.search_labels("black jack")
        self.assertEqual(out, [{"id": 782, "title": "Black Jack",
                                "url": "https://www.discogs.com/label/782-Black-Jack", "thumb": "t.jpg"}])
        params = g.call_args.kwargs["params"]
        self.assertEqual((params["type"], params["q"]), ("label", "black jack"))


class PersistenceTests(unittest.TestCase):
    def test_roundtrip_and_register(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(persistence, "MEM_PATH", Path(d) / "memory.json"):
            mem = persistence.load_memory()
            self.assertEqual(mem.label_names, {})
            url = "https://www.discogs.com/label/782-Black-Jack"
            persistence.register_label(mem, url, "", "Black Jack")
            persistence.register_label(mem, url)  # sans nom : conserve l'existant
            persistence.save_memory(mem)
            self.assertEqual(persistence.load_memory().label_names, {url: "Black Jack"})

    def test_empty_thumb_kept(self):  # "" = label sans image (pas de nouveau GET Discogs)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(persistence, "MEM_PATH", Path(d) / "memory.json"):
            mem = persistence.load_memory()
            mem.label_thumbs["k"] = ""
            persistence.save_memory(mem)
            self.assertEqual(persistence.load_memory().label_thumbs, {"k": ""})

    def test_thumbs_roundtrip(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(persistence, "MEM_PATH", Path(d) / "memory.json"):
            mem = persistence.load_memory()
            self.assertEqual(mem.label_thumbs, {})
            url = "https://www.discogs.com/label/782-Black-Jack"
            persistence.register_label(mem, url, "", "Black Jack", "https://img/x.jpg")
            persistence.register_label(mem, url)  # sans thumb : conserve l'existant
            persistence.save_memory(mem)
            self.assertEqual(persistence.load_memory().label_thumbs, {url: "https://img/x.jpg"})


class FetchLabelName(unittest.TestCase):
    def test_name_and_missing(self):
        with mock.patch.object(du, "_get_with_retry", return_value=_Resp({"name": "Foo Exact"})) as g:
            self.assertEqual(du.fetch_label_name(123), "Foo Exact")
            self.assertTrue(g.call_args[0][0].endswith("/labels/123"))
        with mock.patch.object(du, "_get_with_retry", return_value=_Resp({})):
            self.assertEqual(du.fetch_label_name(123), "")


class FetchLabelInfo(unittest.TestCase):
    def _info(self, js):
        with mock.patch.object(du, "_get_with_retry", return_value=_Resp(js)):
            return du.fetch_label_info(1)

    def test_primary_preferred_and_uri150_first(self):
        js = {"name": "X", "images": [{"type": "secondary", "uri150": "s150", "uri": "s"},
                                      {"type": "primary", "uri150": "p150", "uri": "p"}]}
        self.assertEqual(self._info(js), {"name": "X", "image": "p150"})
        self.assertEqual(self._info({"name": "X", "images": [{"type": "primary", "uri": "p"}]})["image"], "p")

    def test_no_images(self):
        self.assertEqual(self._info({"name": "X"}), {"name": "X", "image": ""})


if __name__ == "__main__":
    unittest.main()
