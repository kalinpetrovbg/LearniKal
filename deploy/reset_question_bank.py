"""One-time transition for the inspected December 2026 question bank."""

from deploy.question_inventory import connect, dependencies, inventory


# A contiguous 180-bit segment of the audited SHA-256 digest. The public
# deployment log redacts parts of the full digest.
LEGACY = (20437, 17875, "0eaf4261ef561a06815f2628f4894a461feb1b26f49fe")


def history(conn):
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

    before = history(conn)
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
    if history(conn) != before:
        raise RuntimeError("Unexpected changes to learner history")
    return removed


if __name__ == "__main__":
    with connect() as db:
        db.execute("SET LOCAL ROLE learnikal")
        db.execute("SET LOCAL search_path = public")
        if db.execute("SELECT current_database()").fetchone()[0] != "learnikal":
            raise RuntimeError("Unexpected database")
        deleted = reset(db, LEGACY)
    print(f"Bank reset committed: removed={deleted}, learner history verified")
