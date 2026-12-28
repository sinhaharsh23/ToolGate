"""Create private first-run credentials without replacing an existing .env."""
import os
import secrets
from pathlib import Path


def setup(path: Path) -> bool:
    if path.is_symlink():
        raise ValueError("Refusing to use a symbolic link for .env.")
    if path.exists():
        values = {}
        for line in path.read_text().splitlines():
            key, separator, value = line.partition("=")
            if separator:
                values[key.strip()] = value.strip().strip('"').strip("'")
        signing = values.get("TOOLGATE_SIGNING_KEY", "")
        admin = values.get("TOOLGATE_ADMIN_TOKEN", "")
        if min(len(signing.encode()), len(admin.encode())) < 32 or signing == admin:
            raise ValueError("Existing .env needs two separate secrets of at least 32 bytes. "
                             "It has been left unchanged.")
        path.chmod(0o600)
        return False
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write("TOOLGATE_SIGNING_KEY=" + secrets.token_hex(32) + "\n")
        file.write("TOOLGATE_ADMIN_TOKEN=" + secrets.token_hex(32) + "\n")
    return True


if __name__ == "__main__":
    try:
        created = setup(Path(".env"))
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    print("Created private .env." if created else "Existing .env preserved.")
