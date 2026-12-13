"""Idempotently create the browser authentication tables as the application role."""
import os
from pathlib import Path

import psycopg


def migrate(conn):
    conn.execute("SET ROLE learnikal")
    conn.execute(Path(__file__).with_name("web-auth.sql").read_text(encoding="utf-8"))


def main():
    dsn = os.getenv("LEARNIKAL_DATABASE_URL", "dbname=learnikal user=postgres")
    with psycopg.connect(dsn) as conn:
        migrate(conn)
    print("Verified browser authentication tables")


if __name__ == "__main__":
    main()
