"""Clear retired question history for the confirmed pair of existing accounts only."""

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
    if len(rows) != 2 or sum(r[2] for r in rows) != 1 or not all(r[1] for r in rows):
        raise RuntimeError("Account set changed")
    if db.execute("SELECT EXISTS (SELECT FROM questions)").fetchone()[0]:
        raise RuntimeError("Question bank changed")
    if db.execute(
        """SELECT EXISTS (SELECT FROM web_learning_attempts
           WHERE status NOT IN ('complete','skipped') OR question_id IS NOT NULL
              OR lease_until > now() OR tutor_lease_until > now())
           OR EXISTS (SELECT FROM answers WHERE question_id IS NOT NULL)"""
    ).fetchone()[0]:
        raise RuntimeError("Active history")
    expected = [(*r[:4], False) for r in rows]
    for uid, *_ in rows:
        db.execute("DELETE FROM web_learning_attempts WHERE user_id=%s AND question_id IS NULL", (uid,))
        db.execute("DELETE FROM answers WHERE user_id=%s AND question_id IS NULL", (uid,))
    if accounts(db) != expected:
        raise RuntimeError("Account or history verification failed")
    return expected


if __name__ == "__main__":
    with connect() as db:
        db.execute("SET LOCAL ROLE learnikal")
        db.execute("SET LOCAL search_path = public")
        if db.execute("SELECT current_database()").fetchone()[0] != "learnikal":
            raise RuntimeError("Unexpected database")
        expected = reset(db)
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        db.execute("SET LOCAL ROLE learnikal")
        db.execute("SET LOCAL search_path = public")
        if accounts(db) != expected or db.execute(
            """SELECT (SELECT count(*) FROM web_learning_attempts),
                      (SELECT count(*) FROM answers),
                      (SELECT count(*) FROM questions)"""
        ).fetchone() != (0, 0, 0):
            raise RuntimeError("Post-commit verification failed")
        print("Learner verification passed: accounts and access retained, attempts=0 answers=0 questions=0")
