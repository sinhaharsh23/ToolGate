"""Persistent decision records for the single-instance gateway."""
from contextlib import contextmanager
import sqlite3
from pathlib import Path


class DecisionStore:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS decisions (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    rule_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    execution_status TEXT NOT NULL
                )
            """)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def save(self, record: dict):
        with self.connect() as connection:
            connection.execute(
                """INSERT INTO decisions VALUES (
                    :id, :created_at, :agent_id, :user_id, :task_id, :tool,
                    :outcome, :rule_id, :reason, :execution_status
                )""", record,
            )

    def update_status(self, request_id: str, status: str):
        with self.connect() as connection:
            connection.execute(
                "UPDATE decisions SET execution_status = ? WHERE id = ?", (status, request_id)
            )

    def recent(self, limit: int = 100) -> list[dict]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM decisions ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]
