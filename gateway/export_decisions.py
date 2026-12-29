"""Export decision metadata from the local SQLite database, excluding arguments."""
import json
import os
import sqlite3
from pathlib import Path


def export(path):
    with sqlite3.connect(path) as connection:
        connection.row_factory = sqlite3.Row
        records = connection.execute(
            "SELECT id, created_at, agent_id, user_id, task_id, tool, outcome, "
            "rule_id, reason, execution_status, mode, policy_version "
            "FROM decisions ORDER BY rowid"
        ).fetchall()
        return [dict(row) for row in records]


if __name__ == "__main__":
    path = Path(os.environ.get("TOOLGATE_DB", "data/toolgate.sqlite"))
    if not path.is_file():
        raise SystemExit("Decision database not found.")
    print(json.dumps(export(path), indent=2))
