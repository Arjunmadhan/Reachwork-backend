import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def connect():
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is required")
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=5)


def initialize():
    schemas = sorted((ROOT / "db").glob("*.sql"))
    with connect() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(1980331001)")
        for schema in schemas:
            connection.execute(schema.read_text(encoding="utf-8"))
