"""Stage the pinned pilot as drafts inside a caller-owned transaction."""
import json

from pilot.check import BANK, TASKS, require, validate_key


def stage(conn, key):
    """Use a psycopg connection with tuple rows. Use a savepoint inside an existing transaction."""
    bank = json.loads(BANK.read_text(encoding="utf-8"))
    validate_key(bank, key)
    with conn.transaction():
        for goal, text in bank["objectives"].items():
            subtopic = goal.split(".")[0]
            row = conn.execute(
                """SELECT s.id FROM subtopics s JOIN topics t ON t.id=s.topic_id
                   WHERE t.slug='python' AND s.slug=%s""", (subtopic,)
            ).fetchone()
            require(row, f"Missing Python subtopic {subtopic}")
            conn.execute(
                "INSERT INTO content_objective VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                (goal, row[0], text),
            )
            require(conn.execute(
                "SELECT subtopic_id,goal FROM content_objective WHERE id=%s", (goal,)
            ).fetchone() == (row[0], text), f"Objective conflict {goal}")
        inserted = 0
        for item in bank["questions"]:
            qid = item["id"]
            answer = key["items"][qid]
            conn.execute(
                "INSERT INTO content_question VALUES (%s,%s) ON CONFLICT DO NOTHING",
                (qid, item["objective"]),
            )
            values = (qid, bank["language"], 1, item["level"], TASKS[item["level"]],
                      "Python " + bank["version"], item["prompt"], answer["reference"],
                      answer["alternative"], answer["mistake"], answer["rubric"])
            inserted += conn.execute(
                """INSERT INTO content_revision
                   (question_id,language,revision,difficulty,task,technology,prompt,
                    reference,alternative,mistake,rubric)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                values,
            ).rowcount
            saved = conn.execute(
                """SELECT question_id,language,revision,difficulty,task,technology,prompt,
                          reference,alternative,mistake,rubric,objective_id
                   FROM content_revision r JOIN content_question q ON q.id=r.question_id
                   WHERE question_id=%s AND language=%s AND revision=1""", values[:2]
            ).fetchone()
            require(saved == (*values, item["objective"]), f"Revision conflict {qid}")
    return inserted
