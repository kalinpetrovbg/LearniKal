"""Server-side account authorization. Missing approvals never grant access."""
import psycopg
from fastapi import HTTPException
from .postgres import StorageError

ACCESS_QUERY = """
SELECT u.id,u.username,u.first_name,u.last_name,u.email,u.created_at,
 EXISTS(SELECT 1 FROM web_verified_emails v WHERE v.user_id=u.id AND v.email=lower(u.email)) AS verified,
 EXISTS(SELECT 1 FROM web_administrator ad WHERE ad.user_id=u.id AND ad.email=lower(u.email)) AS admin,
 CASE WHEN EXISTS(SELECT 1 FROM web_administrator ad WHERE ad.user_id=u.id AND ad.email=lower(u.email)) THEN 'approved'
 WHEN a.state='blocked' THEN 'blocked'
 WHEN a.state='approved' AND a.approved_email=lower(u.email)
 AND EXISTS(SELECT 1 FROM web_verified_emails v WHERE v.user_id=u.id AND v.email=lower(u.email)) THEN 'approved'
 ELSE 'pending' END AS state
 FROM users u LEFT JOIN web_account_access a ON a.user_id=u.id
"""


class Accounts:
    def __init__(self,store):
        self.store=store

    @staticmethod
    def _status(conn,user_id):
        row=conn.execute(ACCESS_QUERY+" WHERE u.id=%s",(user_id,)).fetchone()
        if not row:
            raise HTTPException(401,"Sign in to continue.")
        return row

    def status(self,user_id):
        try:
            with self.store._connect() as conn:
                return self._status(conn,user_id)
        except psycopg.Error as exc:
            raise StorageError("Account authorization unavailable") from exc

    @staticmethod
    def _admin(conn,actor):
        if not Accounts._status(conn,actor)["admin"]:
            raise HTTPException(403,"Administrator access required.")

    @staticmethod
    def mail_available():
        from .recovery import mail_enabled
        return mail_enabled()

    def listing(self,actor,offset):
        try:
            with self.store._connect() as conn:
                self._admin(conn,actor)
                rows=conn.execute("SELECT * FROM ("+ACCESS_QUERY+
                    ") accounts ORDER BY (state='pending') DESC,created_at DESC,id DESC LIMIT 101 OFFSET %s",
                    (offset,)).fetchall()
                notices=conn.execute("SELECT COUNT(*) AS count FROM web_registration_notices WHERE sent_at IS NULL").fetchone()
                return {"accounts":rows[:100],"next_offset":offset+100 if len(rows)>100 else None,
                        "unsent_notices":notices["count"],"mail_available":self.mail_available()}
        except psycopg.Error as exc:
            raise StorageError("Account administration unavailable") from exc

    def decide(self,actor,target,state):
        try:
            with self.store._connect() as conn:
                self._admin(conn,actor)
                if conn.execute("SELECT 1 FROM web_administrator WHERE user_id=%s",(target,)).fetchone():
                    raise HTTPException(403,"Administrator account cannot be modified here.")
                user=conn.execute("SELECT id,email FROM users WHERE id=%s FOR UPDATE",(target,)).fetchone()
                if not user:
                    raise HTTPException(404,"Account not found.")
                current=self._status(conn,target)
                if state=="approved" and not current["verified"]:
                    raise HTTPException(409,"Verify the account email before approval.")
                conn.execute("""INSERT INTO web_account_access(user_id,state,approved_email,changed_by)
                    VALUES (%s,%s,lower(%s),%s) ON CONFLICT(user_id) DO UPDATE SET
                    state=EXCLUDED.state,approved_email=EXCLUDED.approved_email,
                    changed_by=EXCLUDED.changed_by,changed_at=now()""",(target,state,user["email"],actor))
                if state=="blocked":
                    conn.execute("DELETE FROM web_sessions WHERE user_id=%s",(target,))
                conn.execute("INSERT INTO web_admin_audit(actor_id,action,target) VALUES (%s,%s,%s)",
                             (actor,state,str(target)))
                return {"ok":True}
        except psycopg.Error as exc:
            raise StorageError("Account administration unavailable") from exc

    def notify(self,origin):
        from .recovery import mail_enabled, send_mail
        if not mail_enabled():
            return
        try:
            for _ in range(10):
                with self.store._connect() as conn:
                    admin=conn.execute("""SELECT a.email FROM web_administrator a
                        JOIN users u ON u.id=a.user_id AND lower(u.email)=a.email""").fetchone()
                    if not admin:
                        return
                    row=conn.execute("""WITH candidate AS (
                        SELECT user_id FROM web_registration_notices WHERE sent_at IS NULL
                        AND (lease_until IS NULL OR lease_until<now())
                        ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
                        UPDATE web_registration_notices n SET lease_until=now()+interval '5 minutes'
                        FROM candidate c WHERE n.user_id=c.user_id RETURNING n.user_id""").fetchone()
                if not row:
                    return
                delivered=send_mail(admin["email"],"LearniKal - New account awaiting approval",
                    "A new account has registered. Sign in to your administrator account to review it:\n"+origin+"/app\n\nAccount ID: "+str(row["user_id"]))
                if delivered:
                    with self.store._connect() as conn:
                        conn.execute("UPDATE web_registration_notices SET sent_at=now(),lease_until=NULL WHERE user_id=%s",(row["user_id"],))
                else:
                    return
        except psycopg.Error:
            import logging
            logging.getLogger(__name__).warning("Registration notification outbox unavailable")
