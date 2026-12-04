"""Apply the Taskline schema with the same transaction lock used at startup."""
import os
from pathlib import Path

import psycopg


def migrate(db):
    db.execute("SELECT pg_advisory_xact_lock(78516431)")
    db.execute(Path(__file__).with_name("schema.sql").read_text())


def main():
    with psycopg.connect(os.getenv("DATABASE_URL", "")) as db:
        migrate(db)
    print("Taskline schema migration complete.")


if __name__ == "__main__":
    main()
