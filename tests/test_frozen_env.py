import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core import paths


class FrozenEnvTests(unittest.TestCase):
    def test_hors_app_rien_ne_change(self):
        self.assertFalse(paths.is_frozen())
        self.assertEqual(Path(paths.get_project_root()), Path(__file__).resolve().parents[1])
        cwd = os.getcwd()
        self.assertIsNone(paths.setup_frozen_environment())
        self.assertEqual(os.getcwd(), cwd)

    def test_en_app_dossier_application_support(self):
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {"HOME": home, "DEJA_LA": "garde"}), \
                mock.patch.object(sys, "frozen", True, create=True):
            support = Path(home) / "Library" / "Application Support" / "BatchLabelRenamer"
            self.assertEqual(paths.get_app_support_dir(), support)
            self.assertEqual(paths.get_project_root(), str(support))
            self.assertFalse(support.exists())
            support.parent.mkdir(parents=True)
            support.mkdir()
            (support / ".env").write_text("export FAUX_JETON='abc'\nDEJA_LA=ecrase\n# commentaire\n", encoding="utf-8")
            try:
                self.assertEqual(paths.setup_frozen_environment(), support)
                self.assertEqual(Path(os.getcwd()).resolve(), support.resolve())
                self.assertEqual(os.environ["FAUX_JETON"], "abc")      # chargé depuis .env
                self.assertEqual(os.environ["DEJA_LA"], "garde")       # jamais écrasé
            finally:
                os.chdir(cwd)
                os.environ.pop("FAUX_JETON", None)

    def test_en_app_cree_le_dossier(self):
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(os.environ, {"HOME": home}), \
                mock.patch.object(sys, "frozen", True, create=True):
            try:
                support = paths.setup_frozen_environment()
                self.assertTrue(support.is_dir())
            finally:
                os.chdir(cwd)


if __name__ == "__main__":
    unittest.main()
