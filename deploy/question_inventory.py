"""Identify the current question bank without exporting content."""
import hashlib
import os

import psycopg


def inventory(conn):
    digest = hashlib.sha256()
    count = 0
    active = 0
    for qid, enabled, fingerprint in conn.execute(
        """SELECT id, is_active,
                  sha256(convert_to(jsonb_build_array(
                      id, topic_id, subtopic_id, difficulty, is_active, text
                  )::text, 'UTF8'))
           FROM questions ORDER BY id"""
    ):
        count += 1
        active += int(enabled)
        digest.update(bytes(fingerprint))
    return count, active, digest.hexdigest()


def dependencies(conn):
    return conn.execute(
        """SELECT conrelid::regclass::text, confdeltype::text
           FROM pg_constraint WHERE contype='f' AND confrelid='questions'::regclass
           ORDER BY 1, 2"""
    ).fetchall()


def connect():
    return psycopg.connect(os.getenv("LEARNIKAL_DATABASE_URL", "dbname=learnikal user=postgres"))


if __name__ == "__main__":
    with connect() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        conn.execute("SET LOCAL ROLE learnikal")
        conn.execute("SET LOCAL search_path = public")
        print("Bank inventory", inventory(conn), dependencies(conn))
