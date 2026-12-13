import plistlib
import re
import tempfile
import unittest
from pathlib import Path

from app.core.paths import app_version


class VersionTest(unittest.TestCase):
    def test_dev_matches_app_conf(self):
        conf = Path(__file__).resolve().parents[1] / "packaging" / "app.conf"
        expected = re.search(r'^VERSION="([^"]+)"', conf.read_text(encoding="utf-8"), re.M).group(1)
        self.assertEqual(app_version(), expected)
        self.assertRegex(expected, r"^\d+\.\d+\.\d+")

    def test_plist(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "Info.plist"
            p.write_bytes(plistlib.dumps({"CFBundleShortVersionString": "2.3.4"}))
            self.assertEqual(app_version(plist_path=p), "2.3.4")

    def test_missing(self):
        self.assertEqual(app_version(plist_path=Path("/nonexistent/Info.plist")), "")
        self.assertEqual(app_version(conf_path=Path("/nonexistent/app.conf")), "")


if __name__ == "__main__":
    unittest.main()
