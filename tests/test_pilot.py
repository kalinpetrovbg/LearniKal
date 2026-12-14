import json
import unittest

from pilot.check import BANK, validate, worksheet


class PilotTests(unittest.TestCase):
    def setUp(self):
        self.bank = json.loads(BANK.read_text(encoding="utf-8"))

    def test_plain_language_only(self):
        with self.assertRaises(ValueError):
            validate(dict(self.bank, response_mode="code"))
        self.bank["questions"][0]["prompt"] = "Write a Python function to add two integers."
        with self.assertRaises(ValueError):
            validate(self.bank)

    def test_blind_sample(self):
        revision = validate(self.bank)
        sheet = worksheet(self.bank, revision)
        self.assertEqual(sheet.count("## py."), 50)
        self.assertIn(revision, sheet)
        for goal in self.bank["objectives"]:
            for level in range(1, 6):
                self.assertEqual(sheet.count(f"## py.{goal}.{level}."), 1)
        self.bank["questions"][0]["prompt"] += " Explain."
        self.assertNotEqual(validate(self.bank), revision)

    def test_reject_incomplete_or_unsafe_bank(self):
        for change in ({"level": 2}, {"reference": "leak"},
                       {"prompt": "  " + self.bank["questions"][1]["prompt"].upper()}):
            with self.subTest(change=change):
                changed = dict(self.bank["questions"][0], **change)
                with self.assertRaises(ValueError):
                    validate(dict(self.bank, questions=[changed] + self.bank["questions"][1:]))
        with self.assertRaises(ValueError):
            validate(dict(self.bank, state="approved"))
        with self.assertRaises(ValueError):
            validate(dict(self.bank, questions=self.bank["questions"][1:]))
