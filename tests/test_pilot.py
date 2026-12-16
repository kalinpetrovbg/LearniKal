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


    def test_blind_review_is_independent_and_example_gate_is_conservative(self):
        from pilot.pipeline import BlindSolution, IndependentReview, review_pair, clean
        from pilot.worker import Candidate, context
        from unittest.mock import Mock
        item = Candidate(prompt="Why can caller ownership matter when choosing resource cleanup?",
                         reference="private reference", alternative="private alternative",
                         mistake="private misconception", rubric="private marking criteria")
        spec = context(self.bank, "context_managers.composition", 4, [])
        blind = BlindSolution(solution="The owner controls the lifetime.",
                              uncertain=False, needs_example_check=False)
        review = IndependentReview(**{k: k != "needs_example_check"
                                      for k in IndependentReview.model_fields})
        call = Mock(side_effect=[blind, review, blind, review])
        result = review_pair("a", "b", spec, item, call)
        self.assertTrue(clean(result))
        self.assertEqual([x.args[0] for x in call.call_args_list], ["a","a","b","b"])
        for i in (0, 2):
            data = call.call_args_list[i].args[3]
            self.assertNotIn("candidate", data)
            self.assertNotIn("private reference", json.dumps(data))
        call = Mock(side_effect=[blind, review, blind, review])
        example = item.model_copy(update={"prompt": "What does len([]) return?"})
        self.assertFalse(clean(review_pair("a", "b", spec, example, call)))
        call = Mock(side_effect=[blind, review, blind.model_copy(update={"uncertain":True}), review])
        self.assertFalse(clean(review_pair("a", "b", spec, item, call)))
        with self.assertRaises(ValueError):
            review_pair("same", "SAME", spec, item, Mock())

    def test_calibration_rejects_small_or_reused_controls(self):
        from pilot.pipeline import read_calibration, POLICY
        with self.assertRaises(ValueError):
            read_calibration(self.bank, {"policy":POLICY, "items":[]})
        q = self.bank["questions"][0]
        item = {"objective":q["objective"], "level":q["level"], "expected_accept":True,
                "candidate":{"prompt":q["prompt"], "reference":"r", "alternative":"a",
                             "mistake":"m", "rubric":"r"}}
        with self.assertRaises(ValueError):
            read_calibration(self.bank, {"policy":POLICY, "items":[item]*40})


    def test_blind_solution_normalizes_only_english_typographic_punctuation(self):
        from pilot.pipeline import BlindSolution
        from pydantic import ValidationError
        data = {"solution": "Python’s default — not a new value…", "uncertain": False,
                "needs_example_check": False}
        self.assertEqual(BlindSolution.model_validate(data).solution,
                         "Python's default - not a new value...")
        for value in ("", "Код", "x\x00y", "x"*1601):
            with self.subTest(value=value[:10]), self.assertRaises(ValidationError):
                BlindSolution.model_validate(dict(data, solution=value))
        with self.assertRaises(ValidationError):
            BlindSolution.model_validate(dict(data, uncertain="false"))

    def test_review_schema_error_is_sanitized(self):
        from pilot.worker import request, ReviewResponseError
        from pilot.pipeline import BlindSolution, IndependentReview
        from unittest.mock import patch
        malformed = json.dumps({"solution":"private answer key", "uncertain":"secret value",
                                "needs_example_check":False})
        with patch("pilot.worker._provider_text", return_value=malformed):
            with self.assertRaises(ReviewResponseError) as caught:
                request("test", BlindSolution, "test", {})
        err = caught.exception
        self.assertEqual(err.schema, "BlindSolution")
        self.assertEqual(err.errors, [{"field":"uncertain", "type":"bool_type"}])
        self.assertNotIn("secret value", str(err))
        self.assertNotIn("private answer key", json.dumps(err.errors))
        with patch("pilot.worker._provider_text", return_value='{"correct":true}'):
            with self.assertRaises(ReviewResponseError):
                request("test", IndependentReview, "test", {})
