"""SQLite database connection, initialization, and health check helpers."""

from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import Iterator

from app.models import REQUIRED_TABLES, SCHEMA_SQL


def create_connection(db_path: Path) -> sqlite3.Connection:
    """Open a configured SQLite connection."""
    is_memory = str(db_path) == ":memory:"
    if not is_memory:
        db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    if not is_memory:
        conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def get_db_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Context manager yielding a transactional SQLite connection."""
    conn = create_connection(db_path)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db(db_path: Path) -> list[str]:
    """Initialize required ShiftRelay SQLite tables if they do not exist."""
    with get_db_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(pending_actions);").fetchall()
        }
        if "result_payload" not in cols:
            conn.execute("ALTER TABLE pending_actions ADD COLUMN result_payload TEXT;")
        task_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(tasks);").fetchall()
        }
        if "assigned_to" not in task_cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN assigned_to TEXT;")
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
        ).fetchall()
    return [row["name"] for row in rows]


def check_database_health(db_path: Path) -> tuple[bool, bool, list[str]]:
    """Verify SQLite connectivity and presence of required tables."""
    conn = create_connection(db_path)
    try:
        row = conn.execute("SELECT 1 AS ok;").fetchone()
        connected = bool(row and row["ok"] == 1)
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
        ).fetchall()
        tables = [item["name"] for item in rows]
        schema_ready = all(table in tables for table in REQUIRED_TABLES)
        return connected, schema_ready, tables
    finally:
        conn.close()
