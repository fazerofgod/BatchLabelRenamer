import unittest

from app.ui.soulseek_panel import release_track_texts


class ReleaseTrackTexts(unittest.TestCase):
    def test_track_artist_then_release_fallback(self):
        det = {"artist": "Release Art", "tracklist": ["One", "Two", "Three"], "track_artists": ["Feat Guy (2)", "", ""]}
        self.assertEqual(release_track_texts(det, "Shown Art"), ["Feat Guy One", "Shown Art Two", "Shown Art Three"])

    def test_old_cache_without_track_artists_and_dedup(self):
        det = {"artist": "A*", "tracklist": ["Dub", "dub", "- Intro -"]}
        self.assertEqual(release_track_texts(det), ["A Dub", "A Intro"])

    def test_various_and_empty(self):
        self.assertEqual(release_track_texts({"artist": "Various", "tracklist": ["X"]}), ["X"])
        self.assertEqual(release_track_texts({}), [])
        self.assertEqual(release_track_texts({"tracklist": []}, "A"), [])


if __name__ == "__main__":
    unittest.main()
