"""Opaque, revocable browser sessions; no access to the trusted API key."""
import hashlib
import secrets

import psycopg
from argon2.exceptions import InvalidHashError, VerificationError

from .postgres import PASSWORD_HASHER, PostgresStore, StorageError, UserConflictError
from .models import UserInput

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

    def dashboard(self, user_id: int):
        return self.store.dashboard(user_id=user_id)
