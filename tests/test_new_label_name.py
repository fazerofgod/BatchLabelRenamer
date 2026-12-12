import unittest

from app.services.label_guess import deduce_label_name, may_autofill


class DeduceLabelName(unittest.TestCase):
    def test_cases(self):
        for folder, want in [("[RF] Royal Flush Records", "Royal Flush Records"), ("Royal Flush Records", "Royal Flush Records"),
                             ("[CAJ] Cajual", "Cajual"), ("", ""), ("  ", "")]:
            self.assertEqual(deduce_label_name(folder), want, folder)

    def test_no_overwrite_manual_input(self):
        self.assertTrue(may_autofill("", ""))
        self.assertTrue(may_autofill("Cajual", "Cajual"))
        self.assertFalse(may_autofill("Mon nom", "Cajual"))
        self.assertFalse(may_autofill("Mon nom", ""))


if __name__ == "__main__":
    unittest.main()
