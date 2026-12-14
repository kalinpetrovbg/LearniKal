"""Opaque, revocable browser sessions; no access to the trusted API key."""
import hashlib
import secrets

import psycopg

from argon2.exceptions import InvalidHashError, VerificationError

from . import content
from .postgres import PASSWORD_HASHER, PostgresStore, StorageError, UserConflictError
from .models import UserInput
from .accounts import Accounts

SESSION_SECONDS = 12 * 60 * 60
# Equalize the expensive part of authentication for unknown identifiers.
DUMMY_HASH = PASSWORD_HASHER.hash(secrets.token_urlsafe(32))


def digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


class BrowserStore:
    def __init__(self, store: PostgresStore):
        self.store = store

    def limit(self, action: str, ip: str, identifier: str = "") -> bool:
        """Atomic fixed windows, shared across processes and restarts."""
        if action == "register":
            limits = [("register:global", 60, 3600),
                      ("register:ip:" + digest(ip).hex(), 5, 3600)]
        elif action == "password_change":
            limits=[("password_change:ip:"+digest(ip).hex(),15,600),
                    ("password_change:account:"+digest(identifier).hex(),5,600)]
        elif action in ("reset_request","verify_request","reset_consume","verify_consume"):
            sending=action.endswith("_request")
            limits=[(action+":global",60,3600),
                    (action+":ip:"+digest(ip).hex(),5 if sending else 15,3600),
                    (action+":account:"+digest(identifier).hex(),3 if sending else 10,3600)]
        else:
            limits = [("login:global", 60, 60),
                      ("login:ip:" + digest(ip).hex(), 15, 600),
                      ("login:account:" + digest(identifier).hex(), 10, 600)]
        allowed = True
        try:
            with self.store._connect() as conn:
                conn.execute("DELETE FROM web_auth_limits WHERE window_started < now() - interval '1 day'")
                for bucket, maximum, seconds in sorted(limits):
                    row = conn.execute(
                        """INSERT INTO web_auth_limits (bucket, window_started, attempts)
                           VALUES (%s, now(), 1)
                           ON CONFLICT (bucket) DO UPDATE SET
                             attempts = CASE WHEN web_auth_limits.window_started <= now() - make_interval(secs => %s)
                                      THEN 1 ELSE LEAST(web_auth_limits.attempts + 1, 1000000) END,
                             window_started = CASE WHEN web_auth_limits.window_started <= now() - make_interval(secs => %s)
                                      THEN now() ELSE web_auth_limits.window_started END
                           RETURNING attempts""",
                        (bucket, seconds, seconds),
                    ).fetchone()
                    allowed = allowed and row["attempts"] <= maximum
            return allowed
        except psycopg.Error as exc:
            raise StorageError("Browser rate limit unavailable") from exc

    @staticmethod
    def _issue(conn, user, previous: str | None = None) -> str:
        conn.execute("DELETE FROM web_sessions WHERE expires_at <= now()")
        if previous:
            conn.execute("DELETE FROM web_sessions WHERE token_digest = %s", (digest(previous),))
        token = secrets.token_urlsafe(32)
        conn.execute(
            """INSERT INTO web_sessions (token_digest, user_id, user_version, expires_at)
               VALUES (%s, %s, %s, now() + make_interval(secs => %s))""",
            (digest(token), user["id"], user["updated_at"], SESSION_SECONDS),
        )
        return token

    def register(self, user: UserInput, previous: str | None = None) -> str:
        encoded = PASSWORD_HASHER.hash(user.password)
        try:
            with self.store._connect() as conn:
                row = conn.execute(
                    """INSERT INTO users (username, first_name, last_name, email, password_hash)
                       VALUES (%s, %s, %s, %s, %s) RETURNING id, updated_at""",
                    (user.username, user.first_name, user.last_name, user.email, encoded),
                ).fetchone()
                conn.execute("INSERT INTO web_registration_notices(user_id) VALUES (%s)",(row["id"],))
                return self._issue(conn, row, previous)
        except psycopg.errors.UniqueViolation as exc:
            raise UserConflictError from exc
        except psycopg.Error as exc:
            raise StorageError("Browser registration unavailable") from exc

    def login(self, identifier: str, password: str, previous: str | None = None) -> str | None:
        # A username cannot contain @; email addresses are never used as proof of
        # ownership. The original password remains required for both login methods.
        query = ("SELECT id, updated_at, password_hash FROM users WHERE lower(email) = %s"
                 if "@" in identifier else
                 "SELECT id, updated_at, password_hash FROM users WHERE lower(username) = %s")
        try:
            with self.store._connect() as conn:
                row = conn.execute(query, (identifier,)).fetchone()
                try:
                    valid = PASSWORD_HASHER.verify(row["password_hash"] if row else DUMMY_HASH, password)
                except (VerificationError, InvalidHashError):
                    valid = False
                if row is None or not valid:
                    return None
                return self._issue(conn, row, previous)
        except psycopg.Error as exc:
            raise StorageError("Browser login unavailable") from exc

    def session_user_id(self, token: str) -> int | None:
        try:
            with self.store._connect() as conn:
                row = conn.execute(
                    """SELECT u.id FROM web_sessions s JOIN users u ON u.id = s.user_id
                       WHERE s.token_digest = %s AND s.expires_at > now()
                         AND s.user_version = u.updated_at""",
                    (digest(token),),
                ).fetchone()
                return row["id"] if row else None
        except psycopg.Error as exc:
            raise StorageError("Browser session unavailable") from exc

    def logout(self, token: str) -> None:
        try:
            with self.store._connect() as conn:
                conn.execute("DELETE FROM web_sessions WHERE token_digest = %s", (digest(token),))
        except psycopg.Error as exc:
            raise StorageError("Browser session unavailable") from exc

    def change_password(self,user_id,token,current,new):
        if not token:
            return False
        try:
            with self.store._connect() as conn:
                user=conn.execute("SELECT id,password_hash,updated_at FROM users WHERE id=%s FOR UPDATE",
                                  (user_id,)).fetchone()
                if not user or not conn.execute("""SELECT 1 FROM web_sessions WHERE token_digest=%s
                        AND user_id=%s AND user_version=%s AND expires_at>now()""",
                        (digest(token),user_id,user["updated_at"])).fetchone():
                    return False
                if Accounts._status(conn,user_id)["state"]!="approved":
                    return False
                try:
                    valid=PASSWORD_HASHER.verify(user["password_hash"],current)
                except (VerificationError,InvalidHashError):
                    valid=False
                if not valid:
                    return False
                conn.execute("UPDATE users SET password_hash=%s WHERE id=%s",
                             (PASSWORD_HASHER.hash(new),user_id))
                conn.execute("DELETE FROM web_sessions WHERE user_id=%s",(user_id,))
                conn.execute("DELETE FROM web_account_tokens WHERE user_id=%s",(user_id,))
                return True
        except psycopg.Error as exc:
            raise StorageError("Password change unavailable") from exc

    def access_status(self,user_id):
        return Accounts(self.store).status(user_id)

    def notify_registrations(self,origin):
        Accounts(self.store).notify(origin)

    def dashboard(self, user_id: int):
        return self.store.dashboard(user_id=user_id)


    def learning_overview(self, user_id: int) -> dict:
        """Read catalog and real progress, always scoped to the session owner."""
        try:
            with self.store._connect() as conn:
                topics = conn.execute(
                    """SELECT t.id AS topic_id, t.name AS topic_name, t.slug,
                              EXISTS (SELECT 1 FROM user_topic_subscriptions u
                                      WHERE u.user_id = %s AND u.topic_id = t.id) AS subscribed,
                              (SELECT COUNT(*) FROM subtopics s
                               WHERE s.topic_id = t.id AND s.is_active) AS subtopic_count,
                              (SELECT COUNT(*) FROM questions q JOIN subtopics s ON s.id = q.subtopic_id
                               WHERE q.topic_id = t.id AND q.is_active AND s.is_active) AS question_count
                       FROM topics t WHERE t.is_active ORDER BY t.name, t.id""",
                    (user_id,),
                ).fetchall()
                summary = conn.execute(
                    """SELECT COUNT(*) AS answer_count,
                              COUNT(DISTINCT question_id) AS distinct_questions,
                              ROUND(AVG(score)::numeric, 2) AS average_score,
                              ROUND(AVG(independence_score)::numeric, 2) AS average_independence_score,
                              ROUND(AVG(clarity_score)::numeric, 2) AS average_clarity_score,
                              ROUND(AVG(completeness_score)::numeric, 2) AS average_completeness_score
                       FROM answers WHERE user_id = %s""",
                    (user_id,),
                ).fetchone()
                recent = conn.execute(
                    """SELECT a.id, t.name AS topic_name, s.name AS subtopic_name,
                              a.score, a.difficulty, a.independence_score, a.clarity_score,
                              a.completeness_score, a.created_at
                       FROM answers a JOIN topics t ON t.id = a.topic_id
                       LEFT JOIN subtopics s ON s.id = a.subtopic_id
                       WHERE a.user_id = %s
                       ORDER BY a.created_at DESC, a.id DESC LIMIT 20""",
                    (user_id,),
                ).fetchall()
                activity = conn.execute(
                    """WITH days AS (SELECT generate_series(
                           (now() AT TIME ZONE 'UTC')::date - 13,
                           (now() AT TIME ZONE 'UTC')::date, '1 day'::interval)::date AS day)
                       SELECT days.day, COUNT(a.id) AS count, ROUND(AVG(a.score)::numeric,2) AS average
                       FROM days LEFT JOIN answers a ON a.user_id=%s
                         AND a.created_at >= days.day::timestamp AT TIME ZONE 'UTC'
                         AND a.created_at < (days.day+1)::timestamp AT TIME ZONE 'UTC'
                       GROUP BY days.day ORDER BY days.day""", (user_id,)
                ).fetchall()
                goal = conn.execute("SELECT daily_goal FROM web_learning_preferences WHERE user_id=%s", (user_id,)).fetchone()
                weak = content.overview(conn, user_id, topics, summary) if content.installed(conn) else conn.execute(
                    """WITH latest AS (SELECT DISTINCT ON (question_id) question_id,score
                           FROM answers WHERE user_id=%s AND question_id IS NOT NULL
                           ORDER BY question_id,created_at DESC,id DESC)
                       SELECT COUNT(*) AS count FROM latest l
                       JOIN questions q ON q.id=l.question_id AND q.is_active
                       JOIN subtopics s ON s.id=q.subtopic_id AND s.is_active
                       JOIN topics t ON t.id=q.topic_id AND t.is_active
                       JOIN user_topic_subscriptions u ON u.topic_id=t.id AND u.user_id=%s
                       WHERE l.score<=2""",(user_id,user_id)
                ).fetchone()
                return {"topics": topics, "summary": summary, "recent": recent,
                        "activity":activity,"daily_goal":goal["daily_goal"] if goal else 5,
                        "weak_questions":weak["count"]}
        except psycopg.Error as exc:
            raise StorageError("Learning overview unavailable") from exc

    def set_subscription(self, user_id: int, topic_id: int, subscribed: bool) -> None:
        if subscribed:
            self.store.subscribe_topic(user_id, topic_id)
        else:
            # Idempotent removal; never delete learning history.
            try:
                with self.store._connect() as conn:
                    conn.execute(
                        "DELETE FROM user_topic_subscriptions WHERE user_id = %s AND topic_id = %s",
                        (user_id, topic_id),
                    )
            except psycopg.Error as exc:
                raise StorageError("Subscription update unavailable") from exc


    def set_goal(self,user_id: int,goal: int) -> None:
        try:
            with self.store._connect() as conn:
                conn.execute("""INSERT INTO web_learning_preferences(user_id,daily_goal)
                    VALUES (%s,%s) ON CONFLICT(user_id) DO UPDATE SET daily_goal=EXCLUDED.daily_goal""",
                    (user_id,goal))
        except psycopg.Error as exc:
            raise StorageError("Learning preferences unavailable") from exc
