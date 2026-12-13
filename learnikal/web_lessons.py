"""Session-owned learning attempts using the existing adaptive question selector."""
import hashlib
import json
import uuid
from contextlib import contextmanager

import psycopg
from fastapi import HTTPException

from . import evaluator
from .postgres import StorageError
from .question_selection import QuestionSelectionService

# Hard application caps on provider requests, including unsuccessful requests.
GLOBAL_DAILY_LIMIT = 100
USER_DAILY_LIMIT = 10
SCORE_FIELDS = ("score", "independence_score", "clarity_score", "completeness_score")


class Lessons:
    def __init__(self, store):
        self.store = store

    @contextmanager
    def transaction(self, user_id):
        try:
            with self.store._connect() as conn:
                user = conn.execute("SELECT id, username FROM users WHERE id=%s FOR UPDATE",
                                    (user_id,)).fetchone()
                if not user:
                    raise HTTPException(401, "Sign in to continue.")
                yield conn, user
        except psycopg.Error as exc:
            raise StorageError("Learning service unavailable") from exc

    @staticmethod
    def question(conn, user_id, question_id):
        return conn.execute(
            """SELECT q.id AS question_id, q.text, q.difficulty, q.topic_id, q.subtopic_id,
                      t.name AS topic_name, s.name AS subtopic_name
               FROM questions q JOIN topics t ON t.id=q.topic_id
               JOIN subtopics s ON s.id=q.subtopic_id AND s.topic_id=q.topic_id
               JOIN user_topic_subscriptions u ON u.topic_id=t.id AND u.user_id=%s
               WHERE q.id=%s AND q.is_active AND t.is_active AND s.is_active""",
            (user_id, question_id),
        ).fetchone()

    @staticmethod
    def fingerprint(q):
        return hashlib.sha256(json.dumps([q[k] for k in ("question_id","text","difficulty",
            "topic_id","subtopic_id")], ensure_ascii=False).encode()).digest()

    @staticmethod
    def attempt(conn, user_id, attempt_id):
        row = conn.execute(
            """SELECT *, COALESCE(lease_until>now(),false) AS leased
               FROM web_learning_attempts WHERE user_id=%s AND id=%s""",
            (user_id, attempt_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Learning attempt not found.")
        return row

    def start(self, user_id, mode='adaptive'):
        with self.transaction(user_id) as (conn, user):
            row = conn.execute(
                """SELECT *, COALESCE(lease_until>now(),false) AS leased
                   FROM web_learning_attempts WHERE user_id=%s
                   AND status IN ('pending','evaluating')""", (user_id,)
            ).fetchone()
            if row:
                q = self.question(conn, user_id, row["question_id"])
                if q and self.fingerprint(q) == bytes(row["question_digest"]):
                    return {"attempt_id":str(row["id"]), "question":q, "ai_enabled":evaluator.enabled(),
                            "evaluating":row["status"]=="evaluating" and row["leased"],"mode":row["mode"]}
                if (row["status"]=="evaluating" and row["leased"]) or self.tutoring(conn,row):
                    raise HTTPException(409, "Evaluation in progress. Try again shortly.")
                conn.execute("UPDATE web_learning_attempts SET status='skipped', updated_at=now() WHERE id=%s", (row["id"],))
            # The existing selector keeps the same difficulty and unanswered-question rules.
            if mode == "review":
                candidate = conn.execute(
                    """WITH latest AS (SELECT DISTINCT ON (question_id) question_id,score,created_at
                           FROM answers WHERE user_id=%s AND question_id IS NOT NULL
                           ORDER BY question_id,created_at DESC,id DESC)
                       SELECT q.id FROM latest l JOIN questions q ON q.id=l.question_id AND q.is_active
                       JOIN subtopics s ON s.id=q.subtopic_id AND s.is_active
                       JOIN topics t ON t.id=q.topic_id AND t.is_active
                       JOIN user_topic_subscriptions u ON u.topic_id=t.id AND u.user_id=%s
                       WHERE l.score<=2 ORDER BY l.score,l.created_at,q.id LIMIT 1""",(user_id,user_id)
                ).fetchone()
                if not candidate:
                    raise HTTPException(409,"No active questions with a latest score of 2 or less to review.")
                q = self.question(conn,user_id,candidate["id"])
            else:
                selected = QuestionSelectionService(self.store).select(user["username"])
                q = self.question(conn, user_id, selected.question_id)
            if not q:
                raise HTTPException(409, "Question is no longer available. Try again.")
            attempt_id = uuid.uuid4()
            conn.execute(
                """INSERT INTO web_learning_attempts(id,user_id,question_id,question_digest,status,mode)
                   VALUES (%s,%s,%s,%s,'pending',%s)""",
                (attempt_id,user_id,q["question_id"],self.fingerprint(q),mode),
            )
            return {"attempt_id":str(attempt_id), "question":q, "ai_enabled":evaluator.enabled(),"evaluating":False,"mode":mode}

    @staticmethod
    def tutoring(conn,row):
        return bool(row["tutor_lease"] and conn.execute(
            "SELECT %s::timestamptz > now() AS active",(row["tutor_lease_until"],)
        ).fetchone()["active"])

    def skip(self, user_id, attempt_id):
        with self.transaction(user_id) as (conn, _):
            row = self.attempt(conn,user_id,attempt_id)
            if (row["status"] == "evaluating" and row["leased"]) or self.tutoring(conn,row):
                raise HTTPException(409, "Evaluation in progress. Try again shortly.")
            if row["status"] in ("pending","evaluating"):
                conn.execute(
                    """UPDATE web_learning_attempts SET status='skipped', lease=NULL,
                       lease_until=NULL,updated_at=now() WHERE id=%s""", (attempt_id,))
        return {"ok":True}

    @staticmethod
    def quota(conn, user_id):
        conn.execute("DELETE FROM web_evaluation_quota WHERE day < (now() AT TIME ZONE 'UTC')::date - 7")
        for bucket, maximum in (("global",GLOBAL_DAILY_LIMIT),("user:"+str(user_id),USER_DAILY_LIMIT)):
            row = conn.execute(
                """INSERT INTO web_evaluation_quota(day,bucket,calls)
                   VALUES ((now() AT TIME ZONE 'UTC')::date,%s,1)
                   ON CONFLICT(day,bucket) DO UPDATE SET calls=web_evaluation_quota.calls+1
                   RETURNING calls""", (bucket,)
            ).fetchone()
            if row["calls"] > maximum:
                raise HTTPException(429, "Daily AI evaluation limit reached. Try again tomorrow.")

    @staticmethod
    def saved_result(conn, row):
        answer = conn.execute(
            """SELECT id,score,independence_score,clarity_score,completeness_score
               FROM answers WHERE id=%s AND user_id=%s""", (row["answer_id"],row["user_id"])
        ).fetchone()
        if not answer:
            raise HTTPException(409, "The recorded result is no longer available.")
        return {"answer_id":answer["id"],"ratings":{k:answer[k] for k in SCORE_FIELDS},
                "feedback":None,"already_saved":True}

    def release(self, user_id, attempt_id, lease):
        with self.transaction(user_id) as (conn, _):
            conn.execute(
                """UPDATE web_learning_attempts SET status='pending',lease=NULL,lease_until=NULL,updated_at=now()
                   WHERE id=%s AND user_id=%s AND status='evaluating' AND lease=%s""",
                (attempt_id,user_id,lease))

    def submit(self, user_id, attempt_id, answer, language=None):
        lease = uuid.uuid4()
        with self.transaction(user_id) as (conn, _):
            row = self.attempt(conn,user_id,attempt_id)
            if row["status"] == "complete":
                return self.saved_result(conn,row)
            if row["status"] == "skipped":
                raise HTTPException(409, "This question was skipped. Start a new question.")
            if (row["status"] == "evaluating" and row["leased"]) or self.tutoring(conn,row):
                raise HTTPException(409, "Evaluation in progress. Try again shortly.")
            if not evaluator.enabled():
                raise HTTPException(503, "AI evaluation is not configured. Practice is available without scoring.")
            q = self.question(conn,user_id,row["question_id"])
            if not q or self.fingerprint(q) != bytes(row["question_digest"]):
                raise HTTPException(409, "Question changed or is no longer available. Skip and start again.")
            self.quota(conn,user_id)
            conn.execute(
                """UPDATE web_learning_attempts SET status='evaluating',lease=%s,
                   lease_until=now()+interval '2 minutes',updated_at=now() WHERE id=%s""",
                (lease,attempt_id))
        # Never hold a PostgreSQL transaction open during a paid provider request.
        try:
            result = evaluator.evaluate(q["text"],q["difficulty"],answer,
                                        language=language,help_count=row["help_count"])
            with self.transaction(user_id) as (conn, _):
                row = self.attempt(conn,user_id,attempt_id)
                if row["status"] == "complete":
                    return self.saved_result(conn,row)
                if row["status"] != "evaluating" or row["lease"] != lease:
                    raise HTTPException(409, "This evaluation attempt is no longer current.")
                current = self.question(conn,user_id,row["question_id"])
                if not current or self.fingerprint(current) != bytes(row["question_digest"]):
                    raise HTTPException(409, "Question changed. Skip and start again.")
                ratings = {k:getattr(result,k) for k in SCORE_FIELDS}
                if row["help_count"]:
                    ratings["independence_score"] = min(3,ratings["independence_score"])
                # Insert and finalize atomically; the browser cannot supply scores or ownership.
                saved = conn.execute(
                    """INSERT INTO answers(user_id,topic_id,subtopic_id,question_id,score,difficulty,
                       independence_score,clarity_score,completeness_score)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                    (user_id,current["topic_id"],current["subtopic_id"],current["question_id"],
                     ratings["score"],current["difficulty"],ratings["independence_score"],
                     ratings["clarity_score"],ratings["completeness_score"])
                ).fetchone()
                conn.execute(
                    """UPDATE web_learning_attempts SET status='complete',answer_id=%s,lease=NULL,
                       lease_until=NULL,updated_at=now() WHERE id=%s""", (saved["id"],attempt_id))
                return {"answer_id":saved["id"],"ratings":ratings,"feedback":result.feedback,"already_saved":False}
        except evaluator.EvaluationUnavailable:
            self.release(user_id,attempt_id,lease)
            raise HTTPException(503, "AI evaluation is temporarily unavailable. Your score was not recorded.") from None
        except (HTTPException,StorageError):
            self.release(user_id,attempt_id,lease)
            raise


    def tutor(self,user_id,attempt_id,mode,language,text,context):
        lease = uuid.uuid4()
        with self.transaction(user_id) as (conn,_):
            row = self.attempt(conn,user_id,attempt_id)
            graded = row["status"]=="complete"
            if row["status"] not in ("pending","complete") or self.tutoring(conn,row):
                raise HTTPException(409,"Finish the current operation before asking the tutor.")
            if not graded and mode not in ("hint","ask","translate"):
                raise HTTPException(409,"Submit your answer before requesting a solution or exercise.")
            if row["tutor_calls"]>=6:
                raise HTTPException(429,"Tutor limit for this question reached.")
            if not evaluator.enabled():
                raise HTTPException(503,"AI tutor is unavailable.")
            q = self.question(conn,user_id,row["question_id"])
            if not q or self.fingerprint(q)!=bytes(row["question_digest"]):
                raise HTTPException(409,"Question is no longer available.")
            self.quota(conn,user_id)
            conn.execute("""UPDATE web_learning_attempts SET tutor_lease=%s,
                tutor_lease_until=now()+interval '2 minutes',tutor_calls=tutor_calls+1
                WHERE id=%s""",(lease,attempt_id))
        delivered = False
        try:
            reply = evaluator.teach(q["text"],q["difficulty"],mode,language,text,context,graded)
            with self.transaction(user_id) as (conn,_):
                row = self.attempt(conn,user_id,attempt_id)
                if row["tutor_lease"]!=lease or row["status"] not in ("pending","complete"):
                    raise HTTPException(409,"Tutor request is no longer current.")
                conn.execute("""UPDATE web_learning_attempts SET tutor_lease=NULL,tutor_lease_until=NULL,
                    help_count=help_count+%s WHERE id=%s""",
                    (int(not graded and mode!="translate"),attempt_id))
            delivered = True
            return {"reply":reply}
        except evaluator.EvaluationUnavailable:
            raise HTTPException(503,"AI tutor temporarily unavailable.") from None
        finally:
            if not delivered:
                with self.transaction(user_id) as (conn,_):
                    conn.execute("""UPDATE web_learning_attempts SET tutor_lease=NULL,tutor_lease_until=NULL
                        WHERE id=%s AND user_id=%s AND tutor_lease=%s""",(attempt_id,user_id,lease))
