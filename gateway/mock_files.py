"""Synthetic file records. No caller-controlled filesystem access."""
FILES = {
    "finance/summary.txt": "Synthetic monthly invoice summary.",
    "finance/invoice-001.txt": "Synthetic invoice INV-001.",
    "legal/contract.txt": "Synthetic confidential contract.",
}


def read_file(arguments: dict) -> dict:
    path = arguments.get("path")
    if not isinstance(path, str) or path not in FILES:
        raise ValueError("File not found.")
    return {"path": path, "content": FILES[path]}
