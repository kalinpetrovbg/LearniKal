import json
import os
import unittest
from pathlib import Path

import psycopg

from pilot.check import BANK, validate
from pilot.stage import stage
from pilot.worker import Candidate, Review, generate, similar
from pilot import pipeline

DSN = os.getenv("LEARNIKAL_TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(DSN, "Requires a disposable PostgreSQL database")
class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.db = psycopg.connect(DSN)
        self.addCleanup(self.db.close)
        self.db.execute("CREATE SCHEMA pilot_test")
        self.db.execute("SET LOCAL search_path = pilot_test")
        self.db.execute((ROOT / "schema.sql").read_text(encoding="utf-8"))
        for _ in range(2):
            self.db.execute((ROOT / "deploy/content.sql").read_text(encoding="utf-8"))
        self.db.execute("INSERT INTO topics(slug,name) VALUES ('python','Python')")
        bank = json.loads(BANK.read_text(encoding="utf-8"))
        for slug in sorted({goal.split(".")[0] for goal in bank["objectives"]}):
            self.db.execute("INSERT INTO subtopics(topic_id,slug,name) VALUES (1,%s,%s)",
                            (slug, slug))
        self.key = {"revision": validate(bank), "items": {
            q["id"]: dict.fromkeys(("reference", "alternative", "mistake", "rubric"), "fixture")
            for q in bank["questions"]}}

    def test_worker(self):
        from unittest.mock import Mock

        bank = json.loads(BANK.read_text(encoding="utf-8"))
        goal = "functions.defaults"
        stage(self.db, self.key)
        # Keep the outer test transaction for rollback. The actual worker uses autocommit.
        conn = Mock(wraps=self.db)
        conn.autocommit = True
        candidate = Candidate(prompt="When can an expensive default slow down module import?",
                              reference="During definition.", alternative="At module load.",
                              mistake="Assuming lazy evaluation.", rubric="Identify timing.")
        ok = Review(**dict.fromkeys(Review.model_fields, True))
        call = Mock()
        def run(target):
            return generate(conn, bank, goal, 2, target, "writer", "reviewer", call)

        self.assertEqual(run(3), "filled")
        call.assert_not_called()
        call.side_effect = [candidate, ok.model_copy(update={"plain_answer": False})]
        self.assertEqual(run(4), "held:plain_answer")
        call.side_effect = [candidate, ok]
        self.assertEqual(run(4), "draft")
        self.assertEqual(run(4), "filled")
        call.side_effect = [candidate]
        self.assertEqual(run(5), "duplicate")
        self.assertEqual(self.available("en"), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM content_revision").fetchone(), (151,))
        self.assertTrue(similar(candidate.prompt, [candidate.prompt.upper() + "!"]))
        with self.assertRaises(ValueError):
            Candidate(**{**candidate.model_dump(), "prompt": "Write a Python function to sort numbers."})
        with self.assertRaises(ValueError):
            generate(conn, bank, goal, 2, 4, "same", "same", call)

    def test_import(self):
        self.assertEqual(stage(self.db, self.key), 150)
        self.assertEqual(stage(self.db, self.key), 0)
        self.assertEqual(self.available("en"), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM questions").fetchone(), (0,))
        self.key["items"]["py.functions.defaults.1.1"]["reference"] = "changed"
        with self.assertRaises(ValueError):
            stage(self.db, self.key)
        with self.assertRaises(psycopg.Error), self.db.transaction():
            self.db.execute("UPDATE content_revision SET prompt='changed'")
        with self.assertRaises(ValueError):
            stage(self.db, dict(self.key, revision="stale"))

    def available(self, language):
        rows = self.db.execute("SELECT * FROM content_available WHERE language=%s", (language,))
        self.assertEqual([x.name for x in rows.description],
                         ["id", "question_id", "language", "revision", "difficulty",
                          "task", "technology", "prompt"])
        return [r[0] for r in rows]

    def decide(self, rid, action, actor="a"):
        self.db.execute(
            "INSERT INTO content_decision(revision_id,actor,reason,action) VALUES (%s,%s,'test',%s)",
            (rid, actor, action))

    def test_review_and_translation(self):
        stage(self.db, self.key)
        self.decide(1, "validate")
        with self.assertRaises(psycopg.Error), self.db.transaction():
            self.decide(1, "approve")
        self.decide(1, "endorse")
        with self.assertRaises(psycopg.Error), self.db.transaction():
            self.decide(1, "approve")
        self.decide(1, "approve", "b")
        self.assertEqual(self.available("en"), [1])
        self.assertEqual(self.available("bg"), [])
        for lang, version in (("bg", 1), ("en", 2)):
            rid, = self.db.execute(
                """INSERT INTO content_revision(question_id,language,revision,difficulty,task,
                       technology,prompt,reference,alternative,mistake,rubric)
                   SELECT question_id,%s,%s,difficulty,task,technology,'updated',reference,
                       alternative,mistake,rubric FROM content_revision WHERE id=1 RETURNING id""",
                (lang, version)).fetchone()
            self.assertEqual(self.available("en"), [1])
            self.decide(rid, "validate")
            self.decide(rid, "endorse")
            self.decide(rid, "approve", "b")
            self.assertEqual(self.available(lang), [rid])
        self.decide(rid, "retire")
        self.assertEqual(self.available("en"), [])
        self.assertEqual(len(self.available("bg")), 1)
        self.decide(2, "reject")
        with self.assertRaises(psycopg.Error), self.db.transaction():
            self.decide(2, "validate")


    def test_calibrated_review_evidence_and_approval(self):
        from unittest.mock import patch, Mock
        stage(self.db, self.key)
        first, second = "first-model", "second-model"
        conn = Mock(wraps=self.db)
        conn.autocommit = True
        bank = json.loads(BANK.read_text(encoding="utf-8"))
        goal = "functions.defaults"
        items = [
            "Why should the lifetime of a fallback value be part of an API contract?",
            "What ownership guarantee prevents cross-request sharing of omitted options?",
            "Why can an optional setting need an explicit distinction from omission?",
            "How can a default configuration be selected without changing caller data?",
            "Which lifecycle boundary matters when choosing a time-dependent default?",
        ]
        for prompt in items:
            item = Candidate(prompt=prompt, reference="fixture", alternative="fixture",
                             mistake="fixture", rubric="fixture")
            self.assertEqual(generate(
                conn,bank,goal,2,10,"writer",first,
                Mock(side_effect=[item,Review(**dict.fromkeys(Review.model_fields,True))])),
                "draft")
        ids = [row[0] for row in self.db.execute(
            "SELECT revision_id FROM content_generation_evidence ORDER BY revision_id")]
        self.assertEqual(len(ids),5)
        def good():
            return {"first": [], "second": [], "local": []}
        held = {"first": [], "second": ["correct"], "local": []}
        with patch.dict(os.environ, {"LEARNIKAL_AUTO_APPROVE":"true"}):
            self.assertEqual(pipeline.record(self.db, ids[0], first, second, good(), True), "approval_blocked")
            self.assertEqual(self.available("en"), [])
            sql = """INSERT INTO content_calibration
                     (policy,reviewer_a,reviewer_b,fixture_digest,positives,negatives,
                      accepted_positives,accepted_negatives)
                     VALUES (%s,%s,%s,%s,20,20,%s,%s)"""
            args = (pipeline.POLICY, first, second, "a"*64)
            self.db.execute(sql, (*args, 18, 0))
            self.assertIsNotNone(pipeline.calibration(self.db, first, second))
            self.assertIsNone(pipeline.calibration(self.db, second, first))
            self.assertEqual(pipeline.record(self.db, 1, first, second, good(), True), "held")
            self.assertEqual(pipeline.record(self.db, ids[1], first, second, held, True), "held")
            self.assertEqual(pipeline.record(self.db, ids[2], first, second, good()), "screened")
            self.assertEqual(self.available("en"), [])
            self.assertEqual(pipeline.record(self.db, ids[3], first, second, good(), True), "approved")
            self.assertEqual(self.available("en"), [ids[3]])
            self.assertEqual(pipeline.record(self.db, ids[3], first, second, good(), True), "changed")
            self.assertEqual(self.db.execute("SELECT count(*) FROM content_decision").fetchone(), (3,))
            self.assertEqual(self.db.execute("SELECT count(*) FROM content_review_evidence").fetchone(), (5,))
            with self.assertRaises(psycopg.Error), self.db.transaction():
                self.db.execute("UPDATE content_review_evidence SET policy='changed'")
            self.db.execute(sql, (*args, 20, 1))
            self.assertIsNone(pipeline.calibration(self.db, first, second))
            self.assertEqual(pipeline.record(self.db, ids[4], first, second, good(), True), "approval_blocked")
            self.assertEqual(pipeline.record(self.db, ids[4], "writer", second, good(), True), "held")
            self.assertEqual(self.available("en"), [ids[3]])
