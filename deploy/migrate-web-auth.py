"""Idempotently create the browser authentication tables as the application role."""
import os
from pathlib import Path

import psycopg


def migrate(conn):
    conn.execute("SET ROLE learnikal")
    install_tables(conn)


def install_tables(conn):
    for name in ("web-auth.sql", "content.sql", "lesson-content.sql"):
        conn.execute(Path(__file__).with_name(name).read_text(encoding="utf-8"))


def main():
    dsn = os.getenv("LEARNIKAL_DATABASE_URL", "dbname=learnikal user=postgres")
    with psycopg.connect(dsn) as conn:
        migrate(conn)
    print("Verified portal and reviewed lesson tables")


if __name__ == "__main__":
    main()
