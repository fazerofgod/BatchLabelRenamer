import unittest
from unittest import mock

from app.core.vinyl import global_track_numbers
from app.services import discogs_utils


class FakeResp:
    def __init__(self, js):
        self._js = js

    def json(self):
        return self._js


RELEASE = {
    "title": "Double Pack", "year": 1999, "artists": [{"name": "X"}], "labels": [{"catno": "RF010"}],
    "tracklist": [
        {"type_": "heading", "position": "", "title": "Disc 1"},
        {"type_": "track", "position": "A1", "title": "One"},
        {"type_": "index", "position": "", "title": "Medley", "sub_tracks": [
            {"type_": "track", "position": "A2a", "title": "Two a"},
            {"type_": "track", "position": "A2b", "title": "Two b"},
        ]},
        {"type_": "track", "position": "B1", "title": "Three"},
        {"type_": "heading", "position": "", "title": "Disc 2"},
        {"type_": "track", "position": "C1", "title": "Four"},
        {"type_": "track", "position": "D1", "title": "Five"},
        {"type_": "track", "position": "", "title": "Digital Bonus"},
    ],
}


class DiscogsTracklist(unittest.TestCase):
    def test_headings_skipped_subtracks_flattened_positions_kept(self):
        with mock.patch.object(discogs_utils, "_get_with_retry", return_value=FakeResp(RELEASE)):
            det = discogs_utils.fetch_release_details(1)
        self.assertEqual(det["tracklist"], ["One", "Two a", "Two b", "Three", "Four", "Five", "Digital Bonus"])
        self.assertEqual(det["positions"], ["A1", "A2a", "A2b", "B1", "C1", "D1", ""])
        self.assertEqual(global_track_numbers(det["positions"]), [1, 2, 3, 4, 5, 6, 7])


if __name__ == "__main__":
    unittest.main()
