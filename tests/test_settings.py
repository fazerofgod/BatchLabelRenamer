import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core.env_file import save_env_var
from app.ui.settings_window import validate_patterns, write_openai_key


class EnvFileTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.p = Path(self.d.name) / ".env"
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)

    def test_cree_et_chmod(self):
        save_env_var("DISCOGS_TOKEN", "abc123", self.p)
        self.assertEqual(self.p.read_text(), "DISCOGS_TOKEN='abc123'\n")
        self.assertEqual(stat.S_IMODE(self.p.stat().st_mode), 0o600)
        self.assertEqual(os.environ["DISCOGS_TOKEN"], "abc123")

    def test_preserve_remplace_supprime(self):
        self.p.write_text("# note\nA=1\nexport DISCOGS_TOKEN=old\nB='2'\n")
        save_env_var("DISCOGS_TOKEN", "new", self.p)
        self.assertEqual(self.p.read_text(), "# note\nA=1\nDISCOGS_TOKEN='new'\nB='2'\n")
        save_env_var("DISCOGS_TOKEN", "", self.p)
        self.assertEqual(self.p.read_text(), "# note\nA=1\nB='2'\n")
        self.assertNotIn("DISCOGS_TOKEN", os.environ)

    def test_valeurs_refusees(self):
        for bad in ("a b", "a'b", "a\nb", 'a"b', "a$b"):
            with self.assertRaises(ValueError):
                save_env_var("DISCOGS_TOKEN", bad, self.p)
        self.assertFalse(self.p.exists())

    def test_relecture_par_load_env(self):
        from tools.releases_manquantes import load_env
        save_env_var("ZZ_TEST_TOKEN", "tok9", self.p)
        os.environ.pop("ZZ_TEST_TOKEN", None)
        load_env(self.p)
        self.assertEqual(os.environ["ZZ_TEST_TOKEN"], "tok9")


class PatternsTests(unittest.TestCase):
    def test_validation(self):
        self.assertIsNone(validate_patterns("[{catno}] {title}", "{nn} {title}{ext}"))
        self.assertIsNotNone(validate_patterns("", "{ext}"))
        self.assertIn("{title}", validate_patterns("{artist}", "{title}{ext}"))
        self.assertIn("{ext}", validate_patterns("{title}", "{nn} {title}"))
        self.assertIn("invalide", validate_patterns("{title}{bad}", "{title}{ext}"))


class OpenAIKeyTests(unittest.TestCase):
    def test_ecriture_et_suppression(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "secret" / "k.txt"
            write_openai_key("sk-x", p)
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
            write_openai_key("", p)
            self.assertFalse(p.exists())


if __name__ == "__main__":
    unittest.main()
