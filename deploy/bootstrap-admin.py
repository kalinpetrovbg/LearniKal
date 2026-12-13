"""Trusted EC2 operator only: pin an existing account to its database ID."""
import argparse
import os
import psycopg


def bootstrap(conn,email):
    email=email.strip().lower()
    conn.execute("LOCK TABLE web_administrator IN EXCLUSIVE MODE")
    user=conn.execute("SELECT id FROM users WHERE lower(email)=%s FOR UPDATE",(email,)).fetchone()
    if not user:
        raise RuntimeError("The administrator must be an existing account.")
    existing=conn.execute("SELECT user_id,email FROM web_administrator").fetchone()
    if existing and (existing[0]!=user[0] or existing[1]!=email):
        raise RuntimeError("Administrator already configured; no automatic replacement.")
    conn.execute("INSERT INTO web_administrator(singleton,user_id,email) VALUES (true,%s,%s) ON CONFLICT(singleton) DO NOTHING",(user[0],email))
    return user[0]


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--email",required=True)
    args=parser.parse_args()
    with psycopg.connect(os.getenv("LEARNIKAL_DATABASE_URL","dbname=learnikal user=postgres")) as conn:
        user_id=bootstrap(conn,args.email)
    print(f"Administrator configured for existing user ID {user_id}.")
