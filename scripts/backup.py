"""Back up this OpenAlgo, check a backup, or restore one.

    uv run python scripts/backup.py create
    uv run python scripts/backup.py list
    uv run python scripts/backup.py check  <backup file>
    uv run python scripts/backup.py restore <backup file>
    uv run python scripts/backup.py restore <backup file> --to <empty folder>

Stop OpenAlgo before a restore. The restore first backs up what is there now,
so it can be undone. ``--to`` unpacks into another folder instead, to look at a
backup without touching this install.
"""

from __future__ import annotations

import argparse
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import dotenv_values  # noqa: E402 - the import needs the path above

from services.backup import archive  # noqa: E402 - the import needs the path above


def is_running(root: Path) -> bool:
    """Whether something answers on this install's own port."""
    env = dotenv_values(root / ".env")
    host = env.get("FLASK_HOST_IP") or "127.0.0.1"
    try:
        port = int(env.get("FLASK_PORT") or 5000)
        address = ("127.0.0.1" if host == "0.0.0.0" else host, port)
        with socket.create_connection(address, timeout=2):
            return True
    except (OSError, ValueError):
        return False


def restore(path: Path, to: Path | None) -> str:
    if to is not None:
        to.mkdir(parents=True, exist_ok=True)
        if any(to.iterdir()):
            raise archive.BackupError("Choose an empty folder for --to.")
        return f"Unpacked {archive.restore_backup(path, to)} files into {to}."
    if is_running(ROOT):
        raise archive.BackupError("OpenAlgo is running. Stop it, then restore.")
    archive.check_backup(path)
    print("Backing up what is here now, so this restore can be undone.")
    before = archive.create_backup(ROOT, archive.BEFORE_RESTORE)
    count = archive.restore_backup(path, ROOT)
    return f"Restored {count} files. To undo it, restore {before}."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Back up and restore OpenAlgo.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create")
    commands.add_parser("list")
    commands.add_parser("check").add_argument("file", type=Path)
    restoring = commands.add_parser("restore")
    restoring.add_argument("file", type=Path)
    restoring.add_argument("--to", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            print(f"Backup made: {archive.create_backup(ROOT)}")
        elif args.command == "list":
            folder = archive.backup_folder(ROOT)
            print(f"Backups in {folder}:")
            for item in archive.list_backups(folder):
                print(f"  {item['name']}  {item['size'] / 1e6:.1f} MB")
        elif args.command == "check":
            print(f"Complete: {len(archive.check_backup(args.file)['files'])} files.")
        else:
            print(restore(args.file, args.to))
    except archive.BackupError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
