"""SQLite persistence for decisions, approval events and rate reservations."""
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


class DecisionStore:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS decisions (
                    id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                    agent_id TEXT NOT NULL, user_id TEXT NOT NULL, task_id TEXT NOT NULL,
                    tool TEXT NOT NULL, outcome TEXT NOT NULL, rule_id TEXT NOT NULL,
                    reason TEXT NOT NULL, execution_status TEXT NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'enforce', policy_version TEXT NOT NULL DEFAULT '1'
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    request_id TEXT PRIMARY KEY REFERENCES decisions(id),
                    arguments TEXT NOT NULL, status TEXT NOT NULL,
                    expires_at REAL NOT NULL, review_reason TEXT
                );
                CREATE TABLE IF NOT EXISTS approval_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT NOT NULL,
                    event TEXT NOT NULL, reason TEXT NOT NULL, created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS rate_windows (
                    agent_id TEXT NOT NULL, tool TEXT NOT NULL, window INTEGER NOT NULL,
                    count INTEGER NOT NULL, PRIMARY KEY (agent_id, tool, window)
                );
                CREATE TABLE IF NOT EXISTS calls (
                    request_id TEXT PRIMARY KEY REFERENCES decisions(id), context TEXT NOT NULL
                );
            """)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(decisions)")}
            for name, default in (("mode", "enforce"), ("policy_version", "1")):
                if name not in columns:
                    connection.execute(
                        f"ALTER TABLE decisions ADD COLUMN {name} TEXT NOT NULL DEFAULT '{default}'"
                    )

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def save(self, record: dict, context: dict | None = None):
        with self.connect() as connection:
            connection.execute(
                """INSERT INTO decisions
                (id, created_at, agent_id, user_id, task_id, tool, outcome, rule_id,
                 reason, execution_status, mode, policy_version)
                VALUES (:id, :created_at, :agent_id, :user_id, :task_id, :tool,
                    :outcome, :rule_id, :reason, :execution_status, :mode, :policy_version)""",
                {"mode": "enforce", "policy_version": "1", **record},
            )
            if context is not None:
                safe = {**context, "arguments": dict(context["arguments"])}
                for key in ("body", "password", "token", "api_key"):
                    if key in safe["arguments"]:
                        safe["arguments"][key] = "[redacted]"
                connection.execute("INSERT INTO calls VALUES (?, ?)",
                                   (record["id"], json.dumps(safe)))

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

    def reserve_rate(self, agent: str, tool: str, now: float | None = None) -> int:
        window = int(time.time() if now is None else now) // 60
        with self.connect() as connection:
            connection.execute("DELETE FROM rate_windows WHERE window < ?", (window - 1,))
            connection.execute(
                """INSERT INTO rate_windows VALUES (?, ?, ?, 1)
                ON CONFLICT(agent_id, tool, window) DO UPDATE SET count = count + 1""",
                (agent, tool, window),
            )
            row = connection.execute(
                "SELECT count FROM rate_windows WHERE agent_id=? AND tool=? AND window=?",
                (agent, tool, window),
            ).fetchone()
            return row["count"]

    def _event(self, connection, request_id, event, reason):
        connection.execute("INSERT INTO approval_events VALUES (NULL, ?, ?, ?, ?)",
                           (request_id, event, reason, time.time()))

    def queue(self, request_id: str, arguments: dict, ttl: int = 300):
        with self.connect() as connection:
            connection.execute("INSERT INTO approvals VALUES (?, ?, 'pending', ?, NULL)",
                               (request_id, json.dumps(arguments), time.time() + ttl))
            connection.execute("UPDATE decisions SET execution_status='pending_approval' WHERE id=?",
                               (request_id,))
            self._event(connection, request_id, "pending", "Human review required.")

    def _expire(self, connection, request_id):
        row = connection.execute(
            "SELECT status, expires_at FROM approvals WHERE request_id=?", (request_id,)
        ).fetchone()
        if row and row["status"] in ("pending", "approved") and row["expires_at"] <= time.time():
            connection.execute(
                "UPDATE approvals SET status='expired', arguments='{}' WHERE request_id=?",
                (request_id,),
            )
            connection.execute("UPDATE decisions SET execution_status='expired' WHERE id=?",
                               (request_id,))
            self._event(connection, request_id, "expired", "Approval deadline passed.")
            return True
        return False

    def review(self, request_id: str, approved: bool, reason: str) -> bool:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._expire(connection, request_id)
            status = "approved" if approved else "rejected"
            cursor = connection.execute(
                """UPDATE approvals SET status=?, review_reason=?,
                   arguments=CASE WHEN ? THEN arguments ELSE '{}' END
                   WHERE request_id=? AND status='pending'""",
                (status, reason, approved, request_id),
            )
            if cursor.rowcount != 1:
                return False
            connection.execute("UPDATE decisions SET execution_status=? WHERE id=?",
                               (status, request_id))
            self._event(connection, request_id, status, reason)
            return True

    def approval(self, request_id: str) -> dict | None:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._expire(connection, request_id)
            row = connection.execute(
                """SELECT a.*, d.agent_id, d.user_id, d.task_id, d.tool, d.rule_id
                   FROM approvals a JOIN decisions d ON d.id=a.request_id
                   WHERE a.request_id=?""", (request_id,),
            ).fetchone()
            return dict(row) if row else None

    def pending(self) -> list[dict]:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            ids = connection.execute("SELECT request_id FROM approvals WHERE status='pending'").fetchall()
            for row in ids:
                self._expire(connection, row["request_id"])
            rows = connection.execute(
                """SELECT a.request_id, a.expires_at, a.arguments, d.agent_id, d.user_id, d.task_id,
                   d.tool, d.rule_id FROM approvals a JOIN decisions d ON d.id=a.request_id
                   WHERE a.status='pending' ORDER BY a.expires_at"""
            ).fetchall()
            result = [dict(row) for row in rows]
            for row in result:
                row["arguments"] = json.loads(row["arguments"])
            return result

    def claim(self, request_id: str, agent: str, user: str) -> dict | None:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._expire(connection, request_id)
            row = connection.execute(
                """SELECT a.*, d.agent_id, d.user_id, d.task_id, d.tool, d.rule_id
                   FROM approvals a JOIN decisions d ON d.id=a.request_id
                   WHERE a.request_id=? AND a.status='approved'
                   AND d.agent_id=? AND d.user_id=?""", (request_id, agent, user),
            ).fetchone()
            if not row:
                return None
            connection.execute("UPDATE approvals SET status='executing' WHERE request_id=?", (request_id,))
            connection.execute("UPDATE decisions SET execution_status='executing' WHERE id=?", (request_id,))
            self._event(connection, request_id, "executing", "Approved request claimed.")
            return dict(row)

    def finish(self, request_id: str, status: str, reason: str):
        with self.connect() as connection:
            connection.execute("UPDATE approvals SET status=?, arguments='{}' WHERE request_id=?",
                               (status, request_id))
            connection.execute("UPDATE decisions SET execution_status=? WHERE id=?", (status, request_id))
            self._event(connection, request_id, status, reason)
