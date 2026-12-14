"""Clear retired question history for a single pre-existing test account only."""

from deploy.question_inventory import connect


def accounts(db):
    return db.execute(
        """SELECT u.id, u.created_at < TIMESTAMPTZ '2026-12-14 15:18:46+00',
                  admin.user_id IS NOT NULL, access.state,
                  EXISTS (SELECT FROM answers WHERE user_id=u.id)
                  OR EXISTS (SELECT FROM web_learning_attempts WHERE user_id=u.id)
           FROM users u LEFT JOIN web_administrator admin ON admin.user_id=u.id
           LEFT JOIN web_account_access access ON access.user_id=u.id
           ORDER BY u.id"""
    ).fetchall()


def reset(db):
    db.execute("SET LOCAL lock_timeout = '4s'")
    db.execute("SET LOCAL statement_timeout = '30s'")
    db.execute("""LOCK TABLE users, web_administrator, web_account_access, questions,
                  answers, web_learning_attempts IN SHARE ROW EXCLUSIVE MODE""")
    rows = accounts(db)
    if len(rows) != 1:
        return ("skipped", len(rows), sum(r[2] for r in rows),
                sum(r[2] and r[4] for r in rows), sum(not r[2] and r[4] for r in rows))
    uid, existing, admin, access, history = rows[0]
    if not existing or db.execute("SELECT EXISTS (SELECT FROM questions)").fetchone()[0]:
        return ("skipped: catalog or account changed",)
    if db.execute(
        """SELECT EXISTS (SELECT FROM web_learning_attempts
           WHERE status NOT IN ('complete','skipped') OR question_id IS NOT NULL
              OR lease_until > now() OR tutor_lease_until > now())
           OR EXISTS (SELECT FROM answers WHERE question_id IS NOT NULL)"""
    ).fetchone()[0]:
        return ("skipped: active history",)
    db.execute("DELETE FROM web_learning_attempts WHERE user_id=%s AND question_id IS NULL", (uid,))
    db.execute("DELETE FROM answers WHERE user_id=%s AND question_id IS NULL", (uid,))
    if accounts(db) != [(uid, existing, admin, access, False)]:
        raise RuntimeError("Account or history verification failed")
    return ("cleared" if history else "already empty", admin)


if __name__ == "__main__":
    with connect() as db:
        db.execute("SET LOCAL ROLE learnikal")
        db.execute("SET LOCAL search_path = public")
        if db.execute("SELECT current_database()").fetchone()[0] != "learnikal":
            raise RuntimeError("Unexpected database")
        outcome = reset(db)
    print("Learner check", outcome)
    if outcome[0] in ("cleared", "already empty"):
        with connect() as db:
            db.execute("SET TRANSACTION READ ONLY")
            db.execute("SET LOCAL ROLE learnikal")
            db.execute("SET LOCAL search_path = public")
            rows = accounts(db)
            if len(rows) != 1 or rows[0][4] or rows[0][2] != outcome[1]:
                raise RuntimeError("Post-commit verification failed")
            print("Learner verification passed: no attempts or scores, account retained")
