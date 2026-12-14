"""Exercise the actual portal migrations against an isolated test schema."""
import os
import runpy
import unittest
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[1]
DSN = os.getenv("LEARNIKAL_TEST_DATABASE_URL")


@unittest.skipUnless(DSN, "Requires a disposable PostgreSQL database")
class PortalMigrationTests(unittest.TestCase):
    def test_repeat_install_preserves_open_attempt(self):
        install = runpy.run_path(str(ROOT / "deploy/migrate-web-auth.py"))["install_tables"]
        with psycopg.connect(DSN) as conn:
            conn.execute("CREATE SCHEMA lesson_migration_test")
            conn.execute("SET LOCAL search_path=lesson_migration_test")
            conn.execute((ROOT / "schema.sql").read_text(encoding="utf-8"))
            install(conn)
            self.assertEqual(conn.execute("SELECT count(*) FROM content_revision").fetchone(), (0,))
            conn.execute("""
                INSERT INTO users(username,first_name,last_name,email,password_hash)
                VALUES ('test','A','B','user@example.test','fixture');
                INSERT INTO topics(slug,name) VALUES ('python','Python');
                INSERT INTO subtopics(topic_id,slug,name) VALUES (1,'lists','Lists');
                INSERT INTO content_objective VALUES ('lists',1,'Reason about lists');
                INSERT INTO content_question VALUES ('q','lists');
                INSERT INTO content_revision(question_id,language,revision,difficulty,task,
                    technology,prompt,reference,alternative,mistake,rubric)
                VALUES ('q','en',1,2,'predict','Python','What happens?','a','b','c','d');
                INSERT INTO content_decision(revision_id, actor, action, reason)
                VALUES (1,'system','validate','test'),(1,'a','endorse','test'),(1,'b','approve','test');
                INSERT INTO web_learning_attempts(id,user_id,revision_id,question_digest,status)
                VALUES (gen_random_uuid(),1,1,'test','pending')
            """)
            install(conn)
            self.assertEqual(conn.execute(
                "SELECT revision_id,status FROM web_learning_attempts").fetchall(), [(1, "pending")])
            self.assertEqual(conn.execute("SELECT count(*) FROM lesson_pool").fetchone(), (1,))
            conn.rollback()
