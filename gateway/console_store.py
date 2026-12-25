"""Persistent console settings, sessions and policy history."""
import hashlib
import json
import secrets
import time

from gateway.store import DecisionStore


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class ConsoleStore:
    def __init__(self, store: DecisionStore, initial_policy: str):
        self.store = store
        with store.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS console_settings (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS console_sessions (
                    token_hash TEXT PRIMARY KEY, csrf TEXT NOT NULL, expires REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS policy_versions (
                    version INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL,
                    created REAL NOT NULL, note TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS policy_tests (
                    id TEXT PRIMARY KEY, source_hash TEXT NOT NULL, base_version INTEGER NOT NULL,
                    created REAL NOT NULL, result TEXT NOT NULL
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO console_settings VALUES ('mode', 'enforce')")
            if not db.execute("SELECT 1 FROM policy_versions LIMIT 1").fetchone():
                db.execute("INSERT INTO policy_versions VALUES (1, ?, ?, 'Initial policy')",
                           (initial_policy, time.time()))
                db.execute("INSERT OR REPLACE INTO console_settings VALUES ('active_version', '1')")

    def session_create(self):
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with self.store.connect() as db:
            db.execute("DELETE FROM console_sessions WHERE expires < ?", (time.time(),))
            db.execute("INSERT INTO console_sessions VALUES (?, ?, ?)",
                       (digest(token), csrf, time.time() + 8 * 3600))
        return token, csrf

    def session_csrf(self, token):
        with self.store.connect() as db:
            row = db.execute("SELECT csrf FROM console_sessions WHERE token_hash=? AND expires>?",
                             (digest(token), time.time())).fetchone()
        return row["csrf"] if row else None

    def session_delete(self, token):
        with self.store.connect() as db:
            db.execute("DELETE FROM console_sessions WHERE token_hash=?", (digest(token),))

    def setting(self, key):
        with self.store.connect() as db:
            row = db.execute("SELECT value FROM console_settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def set_mode(self, mode):
        if mode not in ("enforce", "dry-run"):
            raise ValueError("Unknown mode.")
        with self.store.connect() as db:
            db.execute("UPDATE console_settings SET value=? WHERE key='mode'", (mode,))

    def active(self):
        with self.store.connect() as db:
            row = db.execute("""SELECT * FROM policy_versions WHERE version=(
                SELECT CAST(value AS INTEGER) FROM console_settings WHERE key='active_version')""").fetchone()
        return dict(row)

    def versions(self):
        with self.store.connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT * FROM policy_versions ORDER BY version DESC"
            ).fetchall()]

    def save_version(self, source, note):
        with self.store.connect() as db:
            cursor = db.execute("INSERT INTO policy_versions(source, created, note) VALUES (?, ?, ?)",
                                (source, time.time(), note))
            version = cursor.lastrowid
            db.execute("UPDATE console_settings SET value=? WHERE key='active_version'", (str(version),))
        return version

    def save_test(self, test_id, source, version, result):
        with self.store.connect() as db:
            db.execute("INSERT INTO policy_tests VALUES (?, ?, ?, ?, ?)",
                       (test_id, digest(source), version, time.time(), json.dumps(result)))

    def valid_test(self, test_id, source, version):
        with self.store.connect() as db:
            row = db.execute("""SELECT 1 FROM policy_tests WHERE id=? AND source_hash=?
                AND base_version=? AND created>?""",
                             (test_id, digest(source), version, time.time() - 3600)).fetchone()
        return bool(row)

    def decisions(self, filters=None, limit=100, before=None):
        filters = filters or {}
        clauses, values = [], []
        for key in ("agent_id", "tool", "outcome", "mode"):
            if filters.get(key):
                clauses.append(f"{key} = ?")
                values.append(filters[key])
        if filters.get("q"):
            clauses.append("(id LIKE ? ESCAPE '\\' OR rule_id LIKE ? ESCAPE '\\' OR task_id LIKE ? ESCAPE '\\')")
            value = "%" + filters["q"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            values.extend([value] * 3)
        if before is not None:
            clauses.append("rowid < ?")
            values.append(before)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.store.connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT rowid AS cursor, * FROM decisions" + where + " ORDER BY rowid DESC LIMIT ?",
                (*values, min(max(limit, 1), 200)),
            ).fetchall()]

    def after(self, cursor):
        with self.store.connect() as db:
            return [dict(r) for r in db.execute(
                "SELECT rowid AS cursor, * FROM decisions WHERE rowid>? ORDER BY rowid LIMIT 100",
                (cursor,),
            ).fetchall()]

    def stats(self):
        with self.store.connect() as db:
            counts = {r["outcome"]: r["n"] for r in db.execute(
                "SELECT outcome, count(*) n FROM decisions GROUP BY outcome"
            )}
            hits = [dict(r) for r in db.execute(
                "SELECT rule_id, count(*) count FROM decisions GROUP BY rule_id ORDER BY count DESC"
            )]
            cursor = db.execute("SELECT coalesce(max(rowid), 0) FROM decisions").fetchone()[0]
        return {"counts": counts, "hits": hits, "cursor": cursor}

    def recorded_contexts(self):
        with self.store.connect() as db:
            rows = db.execute("""SELECT d.id, d.outcome, d.rule_id, c.context
                FROM calls c JOIN decisions d ON d.id=c.request_id
                ORDER BY d.rowid DESC LIMIT 200""").fetchall()
        return [{"id": r["id"], "outcome": r["outcome"], "rule_id": r["rule_id"],
                 "context": json.loads(r["context"])} for r in rows]
