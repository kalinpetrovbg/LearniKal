"""Reviewed English lesson selection. No answer keys in learner projections."""
import secrets

from fastapi import HTTPException

from .answer_policy import require_plain_answer
from .question_selection import EmptyQuestionCatalogError, QuestionSelectionService


def installed(conn):
    # Older standalone databases can still use their original English catalog.
    return conn.execute("SELECT to_regclass('lesson_pool') IS NOT NULL AS ready").fetchone()["ready"]


LATEST = """WITH latest AS (
    SELECT DISTINCT ON (content_id) content_id, score, created_at
    FROM lesson_history WHERE user_id=%s ORDER BY content_id, created_at DESC, id DESC
) """
WEAK = LATEST + """SELECT p.revision_id FROM lesson_pool p
    JOIN latest l ON l.content_id=p.content_id
    JOIN user_topic_subscriptions u ON u.topic_id=p.topic_id AND u.user_id=%s
    WHERE l.score<=2 ORDER BY l.score,l.created_at,p.revision_id"""


def pick(conn, user_id, mode, store):
    if mode == "review":
        row = conn.execute(WEAK + " LIMIT 1", (user_id, user_id)).fetchone()
        if not row:
            raise HTTPException(409, "No approved weak questions to review.")
        return row["revision_id"]
    stats = conn.execute(
        """SELECT topic_id, count(*) AS n, avg(score) AS mean FROM lesson_history
           WHERE user_id=%s GROUP BY topic_id""", (user_id,)
    ).fetchall()
    selector = QuestionSelectionService(store)
    bounds = {r["topic_id"]: selector.difficulty_range(r["n"], r["mean"]) for r in stats}
    rows = conn.execute(
        LATEST + """SELECT p.topic_id,p.subtopic_id,p.difficulty,p.revision_id,
                           l.content_id IS NOT NULL AS seen
                    FROM lesson_pool p
                    JOIN user_topic_subscriptions u ON u.topic_id=p.topic_id AND u.user_id=%s
                    LEFT JOIN latest l ON l.content_id=p.content_id""", (user_id, user_id)
    )
    choices = {}
    for row in rows:
        topic = row["topic_id"]
        lo, hi = bounds.get(topic, (2, 2))
        if lo <= row["difficulty"] <= hi:
            subtopics = choices.setdefault(topic, {})
            levels = subtopics.setdefault(row["subtopic_id"], {})
            levels.setdefault(row["difficulty"], []).append(row)
    if not choices:
        raise EmptyQuestionCatalogError
    subtopics = secrets.choice(tuple(choices.values()))
    levels = secrets.choice(tuple(subtopics.values()))
    pool = secrets.choice(tuple(levels.values()))
    unseen = [r for r in pool if not r["seen"]]
    return secrets.choice(unseen or pool)["revision_id"]


def read(conn, user_id, revision_id, *, new=False):
    view = "lesson_pool" if new else "lesson_revision"
    row = conn.execute(
        f"""SELECT r.* FROM {view} r JOIN user_topic_subscriptions u
            ON u.topic_id=r.topic_id WHERE u.user_id=%s AND r.revision_id=%s""",
        (user_id, revision_id)
    ).fetchone()
    if row:
        try:
            require_plain_answer(row["text"])
        except ValueError:
            return None
    return row


def overview(conn, user_id, topics, summary):
    counts = conn.execute(
        "SELECT topic_id, count(*) AS n FROM lesson_pool GROUP BY topic_id"
    ).fetchall()
    available = {row["topic_id"]: row["n"] for row in counts}
    for topic in topics:
        topic["question_count"] = available.get(topic["topic_id"], 0)
    summary["distinct_questions"] += conn.execute(
        "SELECT count(DISTINCT content_id) AS n FROM lesson_history WHERE user_id=%s", (user_id,)
    ).fetchone()["n"]
    return conn.execute("SELECT count(*) AS count FROM (" + WEAK + ") w",
                        (user_id, user_id)).fetchone()
