import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.ui import soulseek_panel as sp


class WishlistCache(unittest.TestCase):
    def test_decode_une_fois_par_version(self):
        with tempfile.TemporaryDirectory() as d:
            dat = Path(d) / "x.dat"
            dat.write_bytes(b"v1")
            graph = mock.Mock()
            graph.wishlist.return_value = ["a"]
            with mock.patch.object(sp, "latest_dat", return_value=dat), \
                 mock.patch.object(sp.DatGraph, "from_bytes", return_value=graph) as fb:
                sp._WISH_CACHE.clear()
                self.assertEqual(sp._wishlist(Path(d)), ["a"])
                self.assertEqual(sp._wishlist(Path(d)), ["a"])
                self.assertEqual(fb.call_count, 1)
                dat.write_bytes(b"v2-longer")  # nouvelle version (taille/mtime) : redécodée
                os.utime(dat, ns=(1, 1))
                sp._wishlist(Path(d))
                self.assertEqual(fb.call_count, 2)


if __name__ == "__main__":
    unittest.main()
