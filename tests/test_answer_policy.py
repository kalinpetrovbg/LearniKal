import json
import os
import unittest
from unittest.mock import patch

from learnikal import evaluator
from learnikal.answer_policy import ANSWER_POLICY
from learnikal.models import QuestionInput, QuestionUpdate


class AnswerPolicyTests(unittest.TestCase):
    def test_api_and_admin_question_models(self):
        for text in ("Write a Python function to sort a list.", "Complete the missing lines.",
                     "Implement a cache.", "Give pseudocode.", "Write a SQL query.",
                     "Fix this code.", "Напиши функция за сумиране.", "Допълнете кода.",
                     "Напишете SQL заявка.", "Write\nunit tests for the method."):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    QuestionInput(topic_id=1, subtopic_id=1, difficulty=3, text=text)
                with self.assertRaises(ValueError):
                    QuestionUpdate(text=text)
        self.assertEqual(QuestionUpdate(text="What does print(2) display?").text,
                         "What does print(2) display?")
        self.assertEqual(QuestionUpdate(is_active=False).is_active, False)

    @patch.dict(os.environ, LEARNIKAL_AI_ENABLED="true", LEARNIKAL_AI_MODEL="test",
                LEARNIKAL_OPENAI_API_KEY="test")
    @patch("learnikal.evaluator._provider_text")
    def test_tutor_and_assessment(self, provider):
        for language in ("bg", "en"):
            reply = evaluator.teach("What happens?", 2, "exercise", language, "", "", True)
            self.assertIn("own words", reply)
        provider.assert_not_called()
        provider.return_value = json.dumps({"reply": "Write a function to demonstrate."})
        with self.assertRaises(evaluator.EvaluationUnavailable):
            evaluator.teach("What happens?", 2, "ask", "en", "Explain", "", False)
        self.assertIn(ANSWER_POLICY, provider.call_args.args[0]["instructions"])
        self.assertIn("Always reply in English", provider.call_args.args[0]["instructions"])
        provider.return_value = json.dumps({"reply": "\u041e\u0442\u0433\u043e\u0432\u043e\u0440"})
        with self.assertRaises(evaluator.EvaluationUnavailable):
            evaluator.teach("What happens?", 2, "hint", "bg", "", "", False)
        result = dict(score=5, clarity_score=5, independence_score=5, completeness_score=5)
        provider.return_value = json.dumps(dict(result, feedback="Correct explanation."))
        self.assertEqual(evaluator.evaluate("What happens?", 2, "It stops.").score, 5)
        self.assertIn(ANSWER_POLICY, provider.call_args.args[0]["instructions"])
        provider.return_value = json.dumps(dict(result, feedback="Напиши програма."))
        with self.assertRaises(evaluator.EvaluationUnavailable):
            evaluator.evaluate("What happens?", 2, "It stops.")
