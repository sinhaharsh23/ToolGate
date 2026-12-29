"""Synthetic file records. No caller-controlled filesystem access."""
import json
import os
from pathlib import Path


def load_files():
    path = Path(os.environ.get("TOOLGATE_FILES", "fixtures/files.json"))
    records = json.loads(path.read_text())
    if not isinstance(records, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in records.items()
    ):
        raise ValueError("File fixtures must map paths to text.")
    return records


FILES = load_files()


def read_file(arguments: dict) -> dict:
    path = arguments.get("path")
    if not isinstance(path, str) or path not in FILES:
        raise ValueError("File not found.")
    return {"path": path, "content": FILES[path]}
