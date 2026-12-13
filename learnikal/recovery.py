"""Email verification and recovery. No plaintext token is persisted or logged."""
import logging
import os
import re
import secrets
import smtplib
import ssl
from email.message import EmailMessage

import psycopg
from fastapi import HTTPException

from .postgres import PASSWORD_HASHER, StorageError
from .web_auth import digest

logger = logging.getLogger(__name__)
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_{|}~\-]+@(?:[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?")


def mail_enabled():
    return (os.getenv("LEARNIKAL_MAIL_ENABLED")=="true"
            and bool(os.getenv("LEARNIKAL_SMTP_HOST"))
            and bool(EMAIL.fullmatch(os.getenv("LEARNIKAL_SMTP_FROM","")))
            and bool(os.getenv("LEARNIKAL_SMTP_USER"))==bool(os.getenv("LEARNIKAL_SMTP_PASSWORD")))


def send_account_email(recipient, purpose, token, origin, language):
    # URL fragments never travel in HTTP requests or reverse proxy access logs.
    path="/verify-email" if purpose=="verify" else "/reset-password"
    url=origin+path+"#token="+token
    bg=language=="bg"
    subject=(("Потвърди имейла си" if bg else "Verify your email") if purpose=="verify"
             else ("Възстанови паролата си" if bg else "Reset your password"))
    body=(f"Отвори еднократната връзка:\n{url}\n\nАко не си поискал това, игнорирай съобщението."
          if bg else f"Open this single-use link:\n{url}\n\nIf you did not request this, ignore this message.")
    return send_mail(recipient,"LearniKal — "+subject,body)


def send_mail(recipient,subject,body):
    try:
        if not mail_enabled() or not EMAIL.fullmatch(recipient):
            return False
        msg=EmailMessage()
        msg["From"]=os.environ["LEARNIKAL_SMTP_FROM"]
        msg["To"]=recipient
        msg["Subject"]=subject
        msg.set_content(body)
        host=os.environ["LEARNIKAL_SMTP_HOST"]
        port=int(os.getenv("LEARNIKAL_SMTP_PORT","587"))
        context=ssl.create_default_context()
        smtp=(smtplib.SMTP_SSL(host,port,timeout=15,context=context) if port==465
              else smtplib.SMTP(host,port,timeout=15))
        with smtp:
            if port!=465:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
            if os.getenv("LEARNIKAL_SMTP_USER"):
                smtp.login(os.environ["LEARNIKAL_SMTP_USER"],os.environ["LEARNIKAL_SMTP_PASSWORD"])
            smtp.send_message(msg,from_addr=os.environ["LEARNIKAL_SMTP_FROM"],to_addrs=[recipient])
        return True
    except (OSError,smtplib.SMTPException,ValueError,KeyError):
        logger.warning("Account email delivery failed")
        return False


class Recovery:
    def __init__(self,store):
        self.store=store

    def status(self,user_id):
        try:
            with self.store._connect() as conn:
                row=conn.execute("""SELECT u.email,EXISTS(SELECT 1 FROM web_verified_emails v
                    WHERE v.user_id=u.id AND v.email=lower(u.email)) AS verified
                    FROM users u WHERE u.id=%s""",(user_id,)).fetchone()
                if not row:
                    raise HTTPException(401,"Sign in to continue.")
                return {"email":row["email"],"verified":row["verified"],"available":mail_enabled()}
        except psycopg.Error as exc:
            raise StorageError("Account email status unavailable") from exc

    @staticmethod
    def issue(conn,user,purpose):
        if not EMAIL.fullmatch(user["email"]):
            return None
        token=secrets.token_urlsafe(32)
        conn.execute("DELETE FROM web_account_tokens WHERE expires_at<=now()")
        # Route-level rate limits bound issuance; earlier links remain valid until consumed or expired.
        ttl=3600 if purpose=="verify" else 900
        conn.execute("""INSERT INTO web_account_tokens(digest,user_id,email,user_version,purpose,expires_at)
            VALUES (%s,%s,lower(%s),%s,%s,now()+make_interval(secs=>%s))""",
            (digest(token),user["id"],user["email"],user["updated_at"],purpose,ttl))
        return user["email"],token

    def request_verify(self,user_id):
        try:
            with self.store._connect() as conn:
                user=conn.execute("SELECT id,email,updated_at FROM users WHERE id=%s FOR UPDATE",(user_id,)).fetchone()
                if not user:
                    raise HTTPException(401,"Sign in to continue.")
                if conn.execute("SELECT 1 FROM web_verified_emails WHERE user_id=%s AND email=lower(%s)",
                                (user_id,user["email"])).fetchone():
                    return None
                return self.issue(conn,user,"verify")
        except psycopg.Error as exc:
            raise StorageError("Account email verification unavailable") from exc

    def request_reset(self,email):
        try:
            with self.store._connect() as conn:
                user=conn.execute("""SELECT u.id,u.email,u.updated_at FROM users u
                    JOIN web_verified_emails v ON v.user_id=u.id AND v.email=lower(u.email)
                    WHERE lower(u.email)=%s FOR UPDATE OF u""",(email,)).fetchone()
                return self.issue(conn,user,"reset") if user else None
        except psycopg.Error as exc:
            raise StorageError("Account recovery unavailable") from exc

    def consume(self,token,purpose,password=None):
        try:
            with self.store._connect() as conn:
                # Lock the user first, matching issuance. Recheck token after acquiring the lock.
                key=digest(token)
                candidate=conn.execute("SELECT user_id FROM web_account_tokens WHERE digest=%s AND purpose=%s",
                                       (key,purpose)).fetchone()
                if not candidate:
                    return False
                user=conn.execute("SELECT id,email,updated_at FROM users WHERE id=%s FOR UPDATE",
                                  (candidate["user_id"],)).fetchone()
                if not user:
                    return False
                row=conn.execute("""DELETE FROM web_account_tokens
                    WHERE digest=%s AND purpose=%s AND expires_at>now() AND user_id=%s
                    AND email=lower(%s) AND user_version=%s RETURNING user_id,email""",
                    (key,purpose,user["id"],user["email"],user["updated_at"])).fetchone()
                if not row:
                    return False
                if purpose=="verify":
                    conn.execute("""INSERT INTO web_verified_emails(user_id,email) VALUES (%s,%s)
                        ON CONFLICT(user_id) DO UPDATE SET email=EXCLUDED.email,verified_at=now()""",
                        (row["user_id"],row["email"]))
                    conn.execute("DELETE FROM web_account_tokens WHERE user_id=%s AND purpose='verify'",
                                 (row["user_id"],))
                else:
                    if not conn.execute("SELECT 1 FROM web_verified_emails WHERE user_id=%s AND email=%s",
                                        (row["user_id"],row["email"])).fetchone():
                        return False
                    conn.execute("UPDATE users SET password_hash=%s WHERE id=%s",
                                 (PASSWORD_HASHER.hash(password),row["user_id"]))
                    conn.execute("DELETE FROM web_sessions WHERE user_id=%s",(row["user_id"],))
                    conn.execute("DELETE FROM web_account_tokens WHERE user_id=%s",(row["user_id"],))
                return True
        except psycopg.Error as exc:
            raise StorageError("Account token unavailable") from exc
