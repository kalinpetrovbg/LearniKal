"""Optional PostgreSQL integration tests; run against a disposable test database only."""
import os
import unittest
from pathlib import Path
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient

from deploy.question_inventory import dependencies, inventory
from learnikal.api import app
from learnikal.models import AnswerInput, TopicInput, UserUpdate, SubtopicInput, QuestionInput
from learnikal.evaluator import Evaluation, EvaluationUnavailable
from learnikal.postgres import PostgresStore
from learnikal.web import get_browser_store
from learnikal.web_auth import BrowserStore, digest

DSN = os.getenv("LEARNIKAL_TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[1]


def reset_history(conn):
    # Compare every saved answer, including all scores. The question link
    # and trigger-managed modification time change when a question is removed.
    return conn.execute(
        """SELECT (SELECT count(*) FROM users),
                  (SELECT count(*) FROM topics),
                  (SELECT count(*) FROM subtopics),
                  (SELECT count(*) FROM user_topic_subscriptions),
                  (SELECT count(*) FROM answers),
                  (SELECT count(*) FROM web_learning_attempts),
                  (SELECT md5(string_agg((to_jsonb(a) - 'question_id' - 'updated_at')::text,
                                          ',' ORDER BY id)) FROM answers a)"""
    ).fetchone()


def reset(conn, expected):
    """Replay the retired migration only in the isolated test schema."""
    if not conn.execute("SELECT current_schema()").fetchone()[0].startswith("web_test_"):
        raise RuntimeError("Expected an isolated test schema")
    conn.execute("SET LOCAL lock_timeout = '4s'")
    conn.execute("SET LOCAL statement_timeout = '60s'")
    conn.execute("LOCK TABLE questions, answers, web_learning_attempts IN ACCESS EXCLUSIVE MODE")
    total, active, digest = inventory(conn)
    if not total:
        return 0
    count, enabled, segment = expected
    if (total, active) != (count, enabled) or len(segment) < 40 or segment not in digest:
        raise RuntimeError("Question bank changed. No reset performed.")
    if dependencies(conn) != [("answers", "n"), ("web_learning_attempts", "c")]:
        raise RuntimeError("Unexpected dependencies. No reset performed.")
    busy = conn.execute(
        """SELECT EXISTS (SELECT FROM web_learning_attempts
           WHERE (status='evaluating' AND lease_until > now())
              OR (tutor_lease IS NOT NULL AND tutor_lease_until > now()))"""
    ).fetchone()[0]
    if busy:
        raise RuntimeError("Attempt in progress. No reset performed.")

    before = reset_history(conn)
    # Detach historical attempts before the existing cascading FK fires.
    conn.execute("ALTER TABLE web_learning_attempts ALTER COLUMN question_id DROP NOT NULL")
    conn.execute(
        """UPDATE web_learning_attempts SET question_id=NULL,
           status=CASE WHEN status IN ('pending','evaluating') THEN 'skipped' ELSE status END,
           lease=NULL, lease_until=NULL, tutor_lease=NULL, tutor_lease_until=NULL
           WHERE question_id IS NOT NULL"""
    )
    conn.execute(
        """ALTER TABLE web_learning_attempts ADD CONSTRAINT attempt_open_question
           CHECK (question_id IS NOT NULL OR status IN ('complete','skipped'))"""
    )
    removed = conn.execute("DELETE FROM questions").rowcount
    if removed != total or conn.execute("SELECT EXISTS (SELECT FROM questions)").fetchone()[0]:
        raise RuntimeError("Incomplete reset")
    if reset_history(conn) != before:
        raise RuntimeError("Unexpected changes to learner history")
    return removed


@unittest.skipUnless(DSN, "Set LEARNIKAL_TEST_DATABASE_URL to a disposable database")
class BrowserPostgresTests(unittest.TestCase):
    def setUp(self):
        # A separate random schema ensures tests cannot touch pre-existing application tables.
        import secrets
        from psycopg import sql
        self.schema = "web_test_" + secrets.token_hex(8)
        with psycopg.connect(DSN) as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        test_dsn = psycopg.conninfo.make_conninfo(DSN, options=f"-csearch_path={self.schema}")
        self.store = PostgresStore(test_dsn, "unused")
        with self.store._connect() as conn:
            conn.execute((ROOT / "schema.sql").read_text(encoding="utf-8"))
            for _ in range(2):
                conn.execute((ROOT / "deploy/web-auth.sql").read_text(encoding="utf-8"))
        self.browser = BrowserStore(self.store)
        app.dependency_overrides[get_browser_store] = lambda: self.browser
        self.addCleanup(app.dependency_overrides.pop, get_browser_store, None)
        env = patch.dict(os.environ, {"LEARNIKAL_WEB_ORIGIN":"https://learnikal.com"})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app, base_url="https://learnikal.com")
        self.addCleanup(self.client.close)
        self.origin = {"Origin":"https://learnikal.com"}

    def drop_schema(self):
        from psycopg import sql
        with psycopg.connect(DSN) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def signup(self, username, approve=True):
        response = self.client.post("/web/register", headers=self.origin, json={
            "username":username, "first_name":username.title(), "last_name":"Example",
            "email":username+"@example.com", "password":"long test password 123",
        })
        self.assertEqual(response.status_code, 201, response.text)
        token=self.client.cookies.get("__Host-learnikal_session")
        if approve:
            uid=self.browser.session_user_id(token)
            with self.store._connect() as conn:
                conn.execute("INSERT INTO web_verified_emails(user_id,email) VALUES (%s,%s)",(uid,username+"@example.com"))
                conn.execute("INSERT INTO web_account_access(user_id,state,approved_email) VALUES (%s,'approved',%s)",(uid,username+"@example.com"))
        return token

    def test_real_registration_session_scope_expiry_and_logout(self):
        token_a = self.signup("alice")
        user_a = self.browser.session_user_id(token_a)
        topic = self.store.create_topic(TopicInput(slug="python", name="Python"))
        self.store.subscribe_topic(user_a, topic.id)
        self.assertEqual(self.client.get("/web/session").json()["subscriptions"][0]["topic_name"], "Python")
        with self.store._connect() as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE id=%s", (user_a,)).fetchone()
            self.assertTrue(row["password_hash"].startswith("$argon2id$"))
            row = conn.execute("SELECT token_digest FROM web_sessions WHERE user_id=%s", (user_a,)).fetchone()
            self.assertEqual(bytes(row["token_digest"]), digest(token_a))
        token_b = self.signup("bob")
        self.assertIsNone(self.browser.session_user_id(token_a))
        response = self.client.get("/web/session?username=alice&user_id=" + str(user_a))
        self.assertEqual(response.json()["user"]["username"], "bob")
        self.assertEqual(response.json()["subscriptions"], [])
        self.assertEqual(self.client.post("/web/logout", headers=self.origin, json={}).status_code, 200)
        self.assertIsNone(self.browser.session_user_id(token_b))
        response = self.client.post("/web/login", headers=self.origin, json={
            "identifier":"alice@example.com", "password":"long test password 123"})
        self.assertEqual(response.status_code, 200, response.text)
        token = self.client.cookies.get("__Host-learnikal_session")
        self.assertEqual(self.browser.session_user_id(token), user_a)
        self.store.update_user(user_a, UserUpdate(first_name="Changed"))
        self.assertIsNone(self.browser.session_user_id(token))
        response = self.client.post("/web/login", headers=self.origin, json={
            "identifier":"alice", "password":"long test password 123"})
        self.assertEqual(response.status_code, 200)
        token = self.client.cookies.get("__Host-learnikal_session")
        with self.store._connect() as conn:
            conn.execute("UPDATE web_sessions SET expires_at=now()-interval '1 second' WHERE token_digest=%s", (digest(token),))
        self.assertEqual(self.client.get("/web/session").status_code, 401)

    def test_catalog_subscriptions_history_and_ratings_are_private(self):
        token_a = self.signup("alice")
        user_a = self.browser.session_user_id(token_a)
        topic = self.store.create_topic(TopicInput(slug="python", name="Python"))
        hidden = self.store.create_topic(TopicInput(slug="hidden", name="Hidden", is_active=False))
        self.assertEqual(self.client.get("/web/learning").json()["topics"][0]["subscribed"], False)
        url = f"/web/topics/{topic.id}"
        for _ in range(2):
            self.assertEqual(self.client.post(url, headers=self.origin, json={"subscribed":True}).status_code, 200)
        self.assertEqual(self.client.post(f"/web/topics/{hidden.id}", headers=self.origin, json={"subscribed":True}).status_code, 404)
        self.store.create_answer(AnswerInput(user_id=user_a, topic_id=topic.id, score=4,
            difficulty=2, independence_score=3, clarity_score=4, completeness_score=5))
        overview = self.client.get("/web/learning").json()
        self.assertEqual(len(overview["topics"]), 1)
        self.assertTrue(overview["topics"][0]["subscribed"])
        self.assertEqual(overview["summary"]["answer_count"], 1)
        self.assertEqual(float(overview["summary"]["average_score"]), 4)
        self.assertEqual(len(overview["recent"]), 1)
        for _ in range(2):
            self.assertEqual(self.client.post(url, headers=self.origin, json={"subscribed":False}).status_code, 200)
        overview = self.client.get("/web/learning").json()
        self.assertFalse(overview["topics"][0]["subscribed"])
        self.assertEqual(overview["summary"]["answer_count"], 1)
        self.signup("bob")
        overview = self.client.get(f"/web/learning?user_id={user_a}").json()
        self.assertEqual(overview["summary"]["answer_count"], 0)
        self.assertEqual(overview["recent"], [])
        self.assertFalse(overview["topics"][0]["subscribed"])

    def test_limits_and_duplicate_registration(self):
        self.signup("alice")
        duplicate = self.client.post("/web/register", headers=self.origin, json={
            "username":"alice", "first_name":"Alice", "last_name":"Example",
            "email":"alice@example.com", "password":"long test password 123"})
        self.assertEqual(duplicate.status_code, 409)
        for _ in range(10):
            self.assertTrue(self.browser.limit("login", "203.0.113.1", "unknown"))
        self.assertFalse(self.browser.limit("login", "203.0.113.2", "unknown"))
        with self.store._connect() as conn:
            conn.execute("UPDATE web_auth_limits SET window_started=now()-interval '11 minutes'")
        self.assertTrue(self.browser.limit("login", "203.0.113.2", "unknown"))


    def test_browser_lessons_resume_scope_and_record_once(self):
        token_a = self.signup("alice")
        user_a = self.browser.session_user_id(token_a)
        topic = self.store.create_topic(TopicInput(slug="python", name="Python"))
        sub = self.store.create_subtopic(SubtopicInput(topic_id=topic.id,slug="lists",name="Lists"))
        question = self.store.create_question(QuestionInput(topic_id=topic.id,subtopic_id=sub.id,
            text="Explain lists.",difficulty=2))
        self.store.subscribe_topic(user_a,topic.id)
        start = lambda: self.client.post("/web/lesson/start",headers=self.origin,json={})
        with patch("learnikal.evaluator.enabled",return_value=False):
            first = start()
            self.assertEqual(first.status_code,200,first.text)
            data = first.json()
            self.assertEqual(data["question"]["question_id"],question.id)
            self.assertEqual(data["question"]["difficulty"],2)
            self.assertEqual(start().json()["attempt_id"],data["attempt_id"])
            path = "/web/lesson/"+data["attempt_id"]+"/evaluate"
            self.assertEqual(self.client.post(path,headers=self.origin,json={"text":"Lists are ordered."}).status_code,503)
        self.signup("bob")
        self.assertEqual(self.client.post(path,headers=self.origin,json={"text":"x"}).status_code,404)
        self.assertEqual(self.client.post("/web/lesson/"+data["attempt_id"]+"/skip",headers=self.origin,json={}).status_code,404)
        response = self.client.post("/web/login",headers=self.origin,json={"identifier":"alice","password":"long test password 123"})
        self.assertEqual(response.status_code,200)
        result = Evaluation(score=4,independence_score=4,clarity_score=4,completeness_score=3,feedback="Good start.")
        with patch("learnikal.evaluator.enabled",return_value=True), patch("learnikal.evaluator.evaluate",return_value=result) as mocked:
            self.assertEqual(self.client.post(path,json={"text":"x"}).status_code,403)
            self.assertEqual(self.client.post(path,headers=self.origin,json={"text":"x","score":5}).status_code,400)
            first = self.client.post(path,headers=self.origin,json={"text":"Lists are ordered."})
            self.assertEqual(first.status_code,200,first.text)
            retry = self.client.post(path,headers=self.origin,json={"text":"Different answer."})
            self.assertEqual(retry.status_code,200,retry.text)
            self.assertEqual(first.json()["answer_id"],retry.json()["answer_id"])
            self.assertTrue(retry.json()["already_saved"])
            self.assertIsNone(retry.json()["feedback"])
            mocked.assert_called_once()
            self.assertEqual(self.client.get("/web/learning").json()["summary"]["answer_count"],1)
            second = start().json()
            self.assertNotEqual(second["attempt_id"],data["attempt_id"])
            newpath = "/web/lesson/"+second["attempt_id"]+"/evaluate"
            mocked.side_effect = EvaluationUnavailable
            self.assertEqual(self.client.post(newpath,headers=self.origin,json={"text":"x"}).status_code,503)
            self.assertEqual(start().json()["attempt_id"],second["attempt_id"])
            self.assertEqual(self.client.get("/web/learning").json()["summary"]["answer_count"],1)
            self.assertEqual(self.client.post("/web/lesson/"+second["attempt_id"]+"/skip",headers=self.origin,json={}).status_code,200)
            self.assertEqual(self.client.post(newpath,headers=self.origin,json={"text":"x"}).status_code,409)


    def test_ai_requests_are_not_capped_by_legacy_quotas(self):
        token = self.signup("alice")
        user_id = self.browser.session_user_id(token)
        topic = self.store.create_topic(TopicInput(slug="python",name="Python"))
        sub = self.store.create_subtopic(SubtopicInput(topic_id=topic.id,slug="lists",name="Lists"))
        self.store.create_question(QuestionInput(topic_id=topic.id,subtopic_id=sub.id,text="Explain a list.",difficulty=2))
        self.store.subscribe_topic(user_id,topic.id)
        start = self.client.post("/web/lesson/start",headers=self.origin,json={}).json()
        path = "/web/lesson/"+start["attempt_id"]
        with self.store._connect() as conn:
            conn.execute("INSERT INTO web_evaluation_quota(day,bucket,calls) VALUES ((now() AT TIME ZONE 'UTC')::date,'global',1000), ((now() AT TIME ZONE 'UTC')::date,%s,1000)", ("user:"+str(user_id),))
            conn.execute("UPDATE web_learning_attempts SET tutor_calls=100 WHERE id=%s",(start["attempt_id"],))
        result = Evaluation(score=4,independence_score=4,clarity_score=4,completeness_score=4,feedback="Good.")
        with patch("learnikal.evaluator.enabled",return_value=True), patch("learnikal.evaluator.evaluate",return_value=result) as evaluate, patch("learnikal.evaluator.teach",return_value="Hint") as teach:
            for _ in range(12):
                response = self.client.post(path+"/tutor",headers=self.origin,json={"mode":"hint","language":"en","text":"","context":""})
                self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(teach.call_count,12)
            response = self.client.post(path+"/evaluate",headers=self.origin,json={"text":"Answer"})
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()["ratings"]["independence_score"],3)
            retry = self.client.post(path+"/evaluate",headers=self.origin,json={"text":"Answer"})
            self.assertEqual(retry.json()["answer_id"],response.json()["answer_id"])
            evaluate.assert_called_once()
            for _ in range(11):
                new = self.client.post("/web/lesson/start",headers=self.origin,json={}).json()
                response = self.client.post("/web/lesson/"+new["attempt_id"]+"/evaluate",headers=self.origin,json={"text":"Answer"})
                self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(evaluate.call_count,12)
        self.assertEqual(self.client.get("/web/learning").json()["summary"]["answer_count"],12)


    def test_retire_bank_without_losing_grades_or_attempts(self):
        uid = self.browser.session_user_id(self.signup("student"))
        topic = self.store.create_topic(TopicInput(slug="python", name="Python"))
        sub = self.store.create_subtopic(SubtopicInput(topic_id=topic.id, slug="lists", name="Lists"))
        self.store.subscribe_topic(uid, topic.id)

        def create(text):
            return self.store.create_question(QuestionInput(
                topic_id=topic.id, subtopic_id=sub.id, text=text, difficulty=2))

        q = create("Old question")
        self.store.create_answer(AnswerInput(
            user_id=uid, topic_id=topic.id, subtopic_id=sub.id, question_id=q.id,
            score=4, difficulty=2, independence_score=3, clarity_score=4, completeness_score=5))
        start = self.client.post("/web/lesson/start", headers=self.origin, json={})
        self.assertEqual(start.status_code, 200)
        with psycopg.connect(self.store.dsn) as conn:
            # Exercise the original schema, including the cascading foreign key.
            conn.execute("ALTER TABLE web_learning_attempts DROP CONSTRAINT attempt_open_question")
            conn.execute("ALTER TABLE web_learning_attempts ALTER COLUMN question_id SET NOT NULL")
            conn.execute("""INSERT INTO web_learning_attempts
                (id,user_id,question_id,question_digest,status,answer_id)
                SELECT gen_random_uuid(),user_id,question_id,'digest','complete',id FROM answers""")
            original = inventory(conn)
        other = create("Previously inactive question")
        with psycopg.connect(self.store.dsn) as conn:
            conn.execute("UPDATE questions SET is_active=false WHERE id=%s", (other.id,))
            full = inventory(conn)
            self.assertEqual(full[:2], (2,1))
            for expected in [original, (2,1,"0"*64)]:
                with self.assertRaises(RuntimeError), conn.transaction():
                    reset(conn, expected)
            self.assertEqual(inventory(conn), full)
            with self.assertRaisesRegex(RuntimeError, "in progress"), conn.transaction():
                conn.execute("""UPDATE web_learning_attempts SET status='evaluating',
                                lease_until=now()+interval '1 minute' WHERE status='pending'""")
                reset(conn, full)
            self.assertEqual(reset(conn, full), 2)
            self.assertEqual(reset(conn, full), 0)
            self.assertEqual(conn.execute(
                "SELECT score, question_id FROM answers").fetchall(), [(4,None)])
            self.assertEqual(conn.execute(
                "SELECT status, question_id FROM web_learning_attempts ORDER BY status"
            ).fetchall(), [("complete",None), ("skipped",None)])
            with self.assertRaises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute("UPDATE web_learning_attempts SET status='pending' WHERE status='skipped'")
        self.assertEqual(self.client.post(
            "/web/lesson/start",headers=self.origin,json={}).status_code, 409)
        self.assertEqual(self.client.get("/web/learning").status_code, 200)
        fresh = create("A new reviewed question")
        with psycopg.connect(self.store.dsn) as conn:
            with self.assertRaises(RuntimeError):
                reset(conn, full)
        lesson = self.client.post("/web/lesson/start",headers=self.origin,json={}).json()
        self.assertEqual(lesson["question"]["question_id"],fresh.id)

    def test_english_revisions_and_reports(self):
        uid = self.browser.session_user_id(self.signup("alice"))
        topic = self.store.create_topic(TopicInput(slug="python", name="Python"))
        sub = self.store.create_subtopic(SubtopicInput(topic_id=topic.id, slug="lists", name="Lists"))
        self.store.subscribe_topic(uid, topic.id)

        def post(path, **body):
            return self.client.post("/web/" + path, headers=self.origin, json=body)

        def insert(conn, language, revision, approved=True):
            rid = conn.execute(
                """INSERT INTO content_revision(question_id,language,revision,difficulty,task,
                   technology,prompt,reference,alternative,mistake,rubric)
                   VALUES ('one',%s,%s,2,'predict','Python',%s,'private','alt','error','rules')
                   RETURNING id""", (language, revision, f"What happens in example {revision}?")
            ).fetchone()["id"]
            if approved:
                for action, actor in (("validate","system"),("endorse","first"),("approve","second")):
                    conn.execute(
                        """INSERT INTO content_decision(revision_id,actor,action,reason)
                           VALUES (%s,%s,%s,'test')""", (rid, actor, action))
            return rid

        with self.store._connect() as conn:
            for _ in range(2):
                for name in ("content.sql", "lesson-content.sql"):
                    conn.execute((ROOT / "deploy" / name).read_text(encoding="utf-8"))
            conn.execute("INSERT INTO content_objective VALUES ('goal',%s,'Predict')", (sub.id,))
            conn.execute("INSERT INTO content_question VALUES ('one','goal')")
            insert(conn, "bg", 1)
            insert(conn, "en", 1, False)
        self.assertEqual(post("lesson/start").status_code, 409)
        with self.store._connect() as conn:
            first = insert(conn, "en", 2)
        start = post("lesson/start").json()
        self.assertEqual(start["question"]["revision_id"], first)
        self.assertNotIn("private", str(start))
        self.assertNotIn("rubric", start["question"])
        path = "lesson/" + start["attempt_id"]
        with self.store._connect() as conn:
            second = insert(conn, "en", 3)
        self.assertEqual(post("lesson/start").json(), start)
        self.assertEqual(post(path+"/report",reason="other").status_code, 400)
        for _ in range(2):
            self.assertEqual(post(path+"/report",reason="coding").status_code, 200)
        self.assertEqual(self.client.get("/web/admin/content").status_code, 403)
        args = dict(language="bg", text="", context="")
        self.assertEqual(post(path+"/tutor",mode="translate",**args).status_code, 400)
        result = Evaluation(score=1, independence_score=3, clarity_score=3,
                            completeness_score=3, feedback="Try again.")
        with patch("learnikal.evaluator.enabled",return_value=True), \
             patch("learnikal.evaluator.teach",return_value="Hint") as tutor, \
             patch("learnikal.evaluator.evaluate",return_value=result) as grade:
            self.assertEqual(post(path+"/tutor",mode="hint",**args).status_code, 200)
            self.assertEqual(tutor.call_args.args[3], "en")
            self.assertEqual(post(path+"/evaluate",language="bg", text="First.").status_code, 200)
            self.assertEqual(grade.call_args.args[0], start["question"]["text"])
            self.assertEqual(grade.call_args.kwargs["language"], "en")
        overview = self.client.get("/web/learning").json()
        self.assertEqual(overview["weak_questions"], 1)
        self.assertEqual(overview["summary"]["distinct_questions"], 1)
        self.assertEqual(overview["topics"][0]["question_count"], 1)
        review = post("lesson/start",mode="review").json()
        self.assertEqual(review["question"]["revision_id"], second)
        admin = self.browser.session_user_id(self.signup("bob"))
        self.assertEqual(post(path+"/report",reason="incorrect").status_code, 404)
        with self.store._connect() as conn:
            conn.execute("INSERT INTO web_administrator(user_id,email) VALUES (%s,'bob@example.com')",
                         (admin,))
        data = self.client.get("/web/admin/content").json()
        self.assertEqual(data["coverage"][0]["starter"], 1)
        self.assertEqual(data["items"][0]["reports"], 1)
        self.assertEqual(data["items"][0]["id"], first)
        target = f"admin/content/{second}"
        self.assertEqual(post(target,action="approve",reason="test").status_code, 400)
        self.assertEqual(post(target,action="retire",reason="obsolete").status_code, 200)
        self.assertEqual(self.client.get("/web/admin/content").json()["coverage"][0]["available"], 0)

    def test_goal_progress_review_and_tutor(self):
        token=self.signup("alice")
        uid=self.browser.session_user_id(token)
        topic=self.store.create_topic(TopicInput(slug="python",name="Python"))
        sub=self.store.create_subtopic(SubtopicInput(topic_id=topic.id,slug="lists",name="Lists"))
        q=self.store.create_question(QuestionInput(topic_id=topic.id,subtopic_id=sub.id,text="Explain lists.",difficulty=2))
        self.store.subscribe_topic(uid,topic.id)
        self.store.create_answer(AnswerInput(user_id=uid,topic_id=topic.id,subtopic_id=sub.id,
            question_id=q.id,score=1,difficulty=2,independence_score=2,clarity_score=2,completeness_score=2))
        self.assertEqual(self.client.post("/web/preferences",headers=self.origin,json={"daily_goal":7}).status_code,200)
        self.assertEqual(self.client.post("/web/preferences",headers=self.origin,json={"daily_goal":True}).status_code,400)
        overview=self.client.get("/web/learning").json()
        self.assertEqual(overview["daily_goal"],7)
        self.assertEqual(len(overview["activity"]),14)
        self.assertEqual(overview["activity"][-1]["count"],1)
        self.assertEqual(overview["weak_questions"],1)
        start=self.client.post("/web/lesson/start",headers=self.origin,json={"mode":"review"}).json()
        self.assertEqual(start["mode"],"review")
        self.assertEqual(start["question"]["question_id"],q.id)
        path="/web/lesson/"+start["attempt_id"]
        with patch("learnikal.evaluator.enabled",return_value=True),patch("learnikal.evaluator.teach",return_value="Hint") as teach:
            body={"mode":"explain","language":"bg","text":"","context":""}
            self.assertEqual(self.client.post(path+"/tutor",headers=self.origin,json=body).status_code,409)
            body["mode"]="hint"
            self.assertEqual(self.client.post(path+"/tutor",headers=self.origin,json=body).status_code,200)
            result=Evaluation(score=4,independence_score=5,clarity_score=4,completeness_score=4,feedback="Good")
            with patch("learnikal.evaluator.evaluate",return_value=result):
                graded=self.client.post(path+"/evaluate",headers=self.origin,json={"text":"Answer","language":"bg"})
                self.assertEqual(graded.status_code,200,graded.text)
                self.assertEqual(graded.json()["ratings"]["independence_score"],3)
            body["mode"]="exercise"
            self.assertEqual(self.client.post(path+"/tutor",headers=self.origin,json=body).status_code,200)
            self.assertEqual(teach.call_count,2)
            self.assertEqual(self.client.get("/web/learning").json()["weak_questions"],0)
            self.signup("bob")
            self.assertEqual(self.client.post(path+"/tutor",headers=self.origin,json=body).status_code,404)
            self.assertEqual(self.client.get("/web/learning").json()["daily_goal"],5)


    def test_verified_email_recovery_is_single_use_and_revokes_sessions(self):
        token=self.signup("alice",approve=False)
        uid=self.browser.session_user_id(token)
        self.assertFalse(self.client.get("/web/account/email").json()["verified"])
        def post(path,body):
            return self.client.post("/web/account/"+path,headers=self.origin,json=body)
        with patch("learnikal.recovery.mail_enabled",return_value=True),patch("learnikal.recovery.send_account_email") as send:
            # Unknown or unverified addresses have identical successful responses.
            self.assertEqual(post("reset/request",{"email":"alice@example.com"}).json(),{"ok":True})
            self.assertEqual(post("reset/request",{"email":"absent@example.com"}).json(),{"ok":True})
            send.assert_not_called()
            self.assertEqual(post("verify/request",{"language":"bg"}).status_code,200)
            verify=send.call_args.args[2]
            self.assertEqual(post("reset/confirm",{"token":verify,"password":"brand new password 123"}).status_code,400)
            self.assertEqual(post("verify/confirm",{"token":verify}).status_code,200)
            self.assertEqual(post("verify/confirm",{"token":verify}).status_code,400)
            self.assertTrue(self.client.get("/web/account/email").json()["verified"])
            self.assertEqual(post("reset/request",{"email":"alice@example.com"}).status_code,200)
            reset=send.call_args.args[2]
            with self.store._connect() as conn:
                row=conn.execute("SELECT digest FROM web_account_tokens WHERE purpose='reset'").fetchone()
                self.assertEqual(bytes(row["digest"]),__import__("hashlib").sha256(reset.encode()).digest())
            self.assertEqual(post("reset/confirm",{"token":reset,"password":"brand new password 123"}).status_code,200)
            self.assertIsNone(self.browser.session_user_id(token))
            self.assertEqual(post("reset/confirm",{"token":reset,"password":"another new password 123"}).status_code,400)
            self.assertEqual(self.client.post("/web/login",headers=self.origin,json={"identifier":"alice","password":"long test password 123"}).status_code,401)
            self.assertEqual(self.client.post("/web/login",headers=self.origin,json={"identifier":"alice","password":"brand new password 123"}).status_code,200)
            self.assertTrue(self.client.get("/web/account/email").json()["verified"])

    def test_account_recovery_disabled_without_mail(self):
        with patch("learnikal.recovery.mail_enabled",return_value=False):
            response=self.client.post("/web/account/reset/request",headers=self.origin,json={"email":"alice@example.com"})
            self.assertEqual(response.status_code,503)
        self.assertEqual(self.client.get("/forgot-password").status_code,200)
        self.assertEqual(self.client.get("/reset-password").status_code,200)
        self.assertEqual(self.client.get("/verify-email").status_code,200)


    def test_expired_or_stale_account_tokens_cannot_be_consumed(self):
        token=self.signup("alice",approve=False)
        uid=self.browser.session_user_id(token)
        from learnikal.recovery import Recovery
        r=Recovery(self.store)
        _,verify=r.request_verify(uid)
        self.assertTrue(r.consume(verify,"verify"))
        _,reset=r.request_reset("alice@example.com")
        with self.store._connect() as conn:
            conn.execute("UPDATE web_account_tokens SET expires_at=now()-interval '1 second'")
        self.assertFalse(r.consume(reset,"reset","long new password 456"))
        _,reset=r.request_reset("alice@example.com")
        self.store.update_user(uid,UserUpdate(email="changed@example.com"))
        self.assertFalse(r.consume(reset,"reset","long new password 456"))
        self.assertIsNone(r.request_reset("changed@example.com"))
        self.assertFalse(r.status(uid)["verified"])


    def test_pending_and_blocked_accounts_and_admin_authorization(self):
        token=self.signup("owner",approve=False)
        owner=self.browser.session_user_id(token)
        with self.store._connect() as conn:
            conn.execute("INSERT INTO web_administrator(user_id,email) VALUES (%s,'owner@example.com')",(owner,))
        self.assertTrue(self.client.get("/web/session").json()["admin"])
        self.assertEqual(self.client.get("/web/admin/accounts").status_code,200)
        self.assertEqual(self.client.get("/admin").status_code,200)
        self.assertEqual(self.client.get("/admin-assets/admin.js").status_code,200)
        self.assertEqual(self.client.post("/web/admin/resources/topics/create",headers=self.origin,json={"slug":"admin-test","name":"Admin test"}).status_code,200)
        self.assertEqual(self.client.get("/web/admin/resources/topics").json()["items"][0]["name"],"Admin test")
        self.assertEqual(self.client.post("/web/admin/resources/topics/create",json={"slug":"bad","name":"Bad"}).status_code,403)
        pending_token=self.signup("learner",approve=False)
        learner=self.browser.session_user_id(pending_token)
        self.assertEqual(self.client.get("/web/session").json()["access"],"pending")
        self.assertEqual(self.client.get("/web/learning").status_code,403)
        self.assertEqual(self.client.get("/admin").status_code,403)
        self.assertEqual(self.client.get("/admin-assets/admin.js").status_code,403)
        self.assertEqual(self.client.get("/web/admin/resources/topics").status_code,403)
        self.assertEqual(self.client.post("/web/admin/resources/topics/create",headers=self.origin,json={"slug":"no","name":"No"}).status_code,403)
        self.assertEqual(self.client.post("/web/lesson/start",headers=self.origin,json={}).status_code,403)
        self.assertEqual(self.client.get("/web/admin/accounts").status_code,403)
        self.assertEqual(self.client.post(f"/web/admin/accounts/{learner}",headers=self.origin,json={"state":"approved"}).status_code,403)
        with self.store._connect() as conn:
            conn.execute("INSERT INTO web_verified_emails(user_id,email) VALUES (%s,'learner@example.com')",(learner,))
        self.client.post("/web/login",headers=self.origin,json={"identifier":"owner","password":"long test password 123"})
        self.assertEqual(self.client.post(f"/web/admin/accounts/{learner}",headers=self.origin,json={"state":"approved"}).status_code,200)
        self.assertEqual(self.client.post(f"/web/admin/accounts/{owner}",headers=self.origin,json={"state":"blocked"}).status_code,403)
        self.client.post("/web/login",headers=self.origin,json={"identifier":"learner","password":"long test password 123"})
        self.assertEqual(self.client.get("/web/learning").status_code,200)
        self.assertEqual(self.client.get("/web/admin/accounts").status_code,403)
        learner_token=self.client.cookies.get("__Host-learnikal_session")
        self.client.post("/web/login",headers=self.origin,json={"identifier":"owner","password":"long test password 123"})
        self.assertEqual(self.client.post(f"/web/admin/accounts/{learner}",headers=self.origin,json={"state":"blocked"}).status_code,200)
        self.assertIsNone(self.browser.session_user_id(learner_token))
        self.client.post("/web/login",headers=self.origin,json={"identifier":"learner","password":"long test password 123"})
        self.assertEqual(self.client.get("/web/learning").status_code,403)


    def test_profile_is_session_owned_and_password_change_revokes_sessions(self):
        self.assertEqual(self.client.get("/profile").status_code,401)
        self.assertEqual(self.client.get("/web/account/profile").status_code,401)
        old=self.signup("alice")
        uid=self.browser.session_user_id(old)
        other=self.browser.login("alice","long test password 123")
        profile=self.client.get("/web/account/profile?user_id=999").json()
        self.assertEqual(profile["email"],"alice@example.com")
        self.assertNotIn("password_hash",profile)
        self.assertEqual(self.client.get("/profile").status_code,200)
        body={"current_password":"wrong","new_password":"different password 123"}
        self.assertEqual(self.client.post("/web/account/password",headers=self.origin,json=body).status_code,401)
        self.assertEqual(self.browser.session_user_id(old),uid)
        body["current_password"]="long test password 123"
        self.assertEqual(self.client.post("/web/account/password",json=body).status_code,403)
        self.assertEqual(self.client.post("/web/account/password",headers=self.origin,json=body|{"user_id":999}).status_code,400)
        self.assertEqual(self.client.post("/web/account/password",headers=self.origin,json=body).status_code,200)
        self.assertIsNone(self.browser.session_user_id(old))
        self.assertIsNone(self.browser.session_user_id(other))
        self.assertEqual(self.client.post("/web/login",headers=self.origin,json={"identifier":"alice","password":"different password 123"}).status_code,200)
        self.assertEqual(self.client.get("/web/account/profile").json()["username"],"alice")
        self.signup("pending",approve=False)
        self.assertEqual(self.client.get("/profile").status_code,403)
        self.assertEqual(self.client.get("/web/account/profile").status_code,403)
