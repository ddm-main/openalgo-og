"""Make, check and restore one backup file.

A backup is a zip holding every database, the strategies folder, the chat
attachments, the settings (``.env``) and the key files, with a manifest of
checksums. The databases are copied through their own engines, so a backup made
while OpenAlgo is running is consistent.

The keys are included on purpose: broker keys and tokens are stored encrypted,
and without ``API_KEY_PEPPER`` and ``FERNET_SALT`` a restored database cannot
read them. That makes the file as sensitive as the install itself, so it is
written for this account only and outside the repository folder.

Runs in a process of its own (``services/backup/worker.py`` or
``scripts/backup.py``), never on a request thread, because SQLite's and DuckDB's
copies are C code that would stop every other request under eventlet.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any
from zoneinfo import ZoneInfo

from dotenv import dotenv_values

IST = ZoneInfo("Asia/Kolkata")
FORMAT = 1
MANIFEST = "manifest.json"
AUTOMATIC = "auto"
MANUAL = "manual"
BEFORE_RESTORE = "before-restore"
KINDS = (AUTOMATIC, MANUAL, BEFORE_RESTORE)
KEEP_AUTOMATIC = 14

_DATABASE_KEYS = (
    "DATABASE_URL",
    "LATENCY_DATABASE_URL",
    "LOGS_DATABASE_URL",
    "HEALTH_DATABASE_URL",
    "SANDBOX_DATABASE_URL",
    "HISTORIFY_DATABASE_URL",
)
#: Folders and files copied as they are. A missing one is skipped.
_PLAIN = (
    ".env",
    "strategies",
    "keys",
    "db/attachments",
    "db/agent-vault",
    "db/strategy_encryption.key",
)
_SKIPPED_FOLDERS = frozenset({"__pycache__", "node_modules", ".venv", ".git"})
#: Another process can hold the DuckDB file for the length of one query.
_DUCKDB_WAIT_S = 30.0


class BackupError(Exception):
    """A backup or a restore that did not happen, with a sentence for the trader."""


def backup_folder(root: Path) -> Path:
    """Where this install's backups go: ``BACKUP_DIR``, or a folder in the home folder.

    Raises:
        BackupError: if the folder is inside OpenAlgo's own folder, where a
            commit could publish the keys and a deleted install takes its
            backups with it.
    """
    configured = (dotenv_values(root / ".env").get("BACKUP_DIR") or "").strip()
    folder = (
        Path(configured).expanduser()
        if configured
        else Path.home() / "OpenAlgo Backups" / root.name
    )
    folder = folder.resolve() if folder.is_absolute() else (root / folder).resolve()
    if folder.is_relative_to(root.resolve()):
        raise BackupError(
            "The backup folder is inside the OpenAlgo folder. Set BACKUP_DIR in .env to a folder "
            "outside it, then restart OpenAlgo."
        )
    return folder


def database_files(root: Path) -> list[Path]:
    """Every database this install uses that exists, the configured ones first."""
    env = dotenv_values(root / ".env")
    found: dict[Path, None] = {}
    for key in _DATABASE_KEYS:
        value = (env.get(key) or "").strip()
        if "://" in value and not value.startswith("sqlite:///"):
            raise BackupError(
                f"{key} is not a file on this computer, so OpenAlgo cannot back it up. "
                "Back it up with your database server's own tool."
            )
        path = (root / value.removeprefix("sqlite:///")).resolve() if value else None
        if path and path.is_file():
            if not path.is_relative_to(root.resolve()):
                raise BackupError(
                    f"{key} points outside the OpenAlgo folder, so a backup cannot put it back. "
                    "Move that database into the db folder, or back it up yourself."
                )
            found[path] = None
    for pattern in ("*.db", "*.duckdb"):
        for path in sorted((root / "db").glob(pattern)):
            # The test suite's own databases sit beside the real ones.
            if not path.stem.endswith("-test"):
                found[path.resolve()] = None
    return list(found)


def _copy_sqlite(source: Path, target: Path) -> None:
    uri = f"{source.as_uri()}?mode=ro"
    with (
        closing(sqlite3.connect(uri, uri=True, timeout=30)) as live,
        closing(sqlite3.connect(target)) as copy,
    ):
        live.backup(copy)
        # The copy is one file, with no write-ahead log to lose.
        copy.execute("PRAGMA journal_mode=DELETE")
        answer = copy.execute("PRAGMA integrity_check").fetchone()[0]
    if answer != "ok":
        raise BackupError(f"{source.name} is damaged, so it was not backed up: {answer}")


def _copy_whole(source: Path, target: Path) -> None:
    """Copy a file, instantly where the disk can share the blocks."""
    clone = {"darwin": ["cp", "-c"], "linux": ["cp", "--reflink=auto"]}.get(sys.platform)
    if clone:
        done = subprocess.run([*clone, str(source), str(target)], capture_output=True, check=False)
        if done.returncode == 0:
            return
    shutil.copyfile(source, target)


def _copy_duckdb(source: Path, target: Path) -> None:
    import duckdb

    deadline = time.monotonic() + _DUCKDB_WAIT_S
    while True:
        try:
            # An open reader keeps every writer out while the file is copied.
            holder = duckdb.connect(str(source), read_only=True)
            break
        except duckdb.IOException as error:
            if time.monotonic() >= deadline:
                raise BackupError(
                    "Historify is busy, so its data could not be copied. Try again when the "
                    "download has finished."
                ) from error
            time.sleep(0.2)
    try:
        _copy_whole(source, target)
        log = source.with_name(source.name + ".wal")
        if log.is_file():
            _copy_whole(log, target.with_name(target.name + ".wal"))
    finally:
        holder.close()
    # Opening the copy for writing folds its log in, and proves that it opens.
    with duckdb.connect(str(target)) as copy:
        copy.execute("CHECKPOINT")


def _digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _plain_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for name in _PLAIN:
        start = root / name
        if start.is_file():
            files.append(start)
        for folder, inner, names in os.walk(start):
            inner[:] = sorted(set(inner) - _SKIPPED_FOLDERS)
            candidates = (Path(folder) / name for name in sorted(names))
            files.extend(path for path in candidates if path.is_file() and not path.is_symlink())
    return files


def create_backup(root: Path, kind: str = MANUAL, folder: Path | None = None) -> Path:
    """Write one backup and return its path. A failed one leaves no file behind."""
    if kind not in KINDS:
        raise ValueError(f"unknown backup kind: {kind}")
    root = root.resolve()
    folder = folder or backup_folder(root)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    made = datetime.now(IST)
    target = folder / f"openalgo-{made:%Y-%m-%d-%H%M%S-%f}-{kind}.zip"
    entries: dict[str, dict[str, Any]] = {}
    with tempfile.TemporaryDirectory(prefix=".backup-", dir=folder) as work:
        staged = Path(work)
        part = staged / "backup.zip"
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as archive:

            def add(path: Path, name: str) -> None:
                entries[name] = {"sha256": _digest(path), "size": path.stat().st_size}
                archive.write(path, name)

            for number, source in enumerate(database_files(root)):
                copy = staged / f"{number}{source.suffix}"
                (_copy_duckdb if source.suffix == ".duckdb" else _copy_sqlite)(source, copy)
                add(copy, source.relative_to(root).as_posix())
                copy.unlink()
            for number, source in enumerate(_plain_files(root)):
                # Copied first, so a file saved meanwhile still matches its checksum.
                copy = staged / f"plain-{number}"
                shutil.copyfile(source, copy)
                add(copy, source.relative_to(root).as_posix())
                copy.unlink()
            manifest = {"format": FORMAT, "made_at": made.isoformat(), "files": entries}
            archive.writestr(MANIFEST, json.dumps(manifest, indent=1))
        check_backup(part)
        part.chmod(0o600)
        os.replace(part, target)
    if kind == AUTOMATIC:
        _drop_old_automatic(folder)
    return target


def list_backups(folder: Path) -> list[dict[str, Any]]:
    """The backups in a folder, newest first."""
    found = []
    for path in sorted(folder.glob("openalgo-*.zip"), reverse=True):
        stem = path.stem.removeprefix("openalgo-")
        kind = next((known for known in KINDS if stem.endswith(f"-{known}")), None)
        if kind is None:
            continue
        stamp = stem.removesuffix(f"-{kind}")
        try:
            made = datetime.strptime(stamp, "%Y-%m-%d-%H%M%S-%f").replace(tzinfo=IST)
        except ValueError:
            continue
        found.append(
            {"name": path.name, "kind": kind, "made_at": made, "size": path.stat().st_size}
        )
    return found


def _drop_old_automatic(folder: Path) -> None:
    automatic = [item for item in list_backups(folder) if item["kind"] == AUTOMATIC]
    for item in automatic[KEEP_AUTOMATIC:]:
        (folder / item["name"]).unlink(missing_ok=True)


def _safe_name(name: str) -> bool:
    path = PurePosixPath(name)
    return (
        not path.is_absolute() and ".." not in path.parts and "\\" not in name and ":" not in name
    )


def check_backup(path: Path) -> dict[str, Any]:
    """Read every file in a backup against its checksum and return the manifest."""
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read(MANIFEST))
            files = manifest["files"]
            if manifest["format"] != FORMAT:
                raise BackupError("This backup was made by a newer OpenAlgo. Update, then restore.")
            if set(archive.namelist()) != {*files, MANIFEST} or not all(map(_safe_name, files)):
                raise BackupError("This backup has files it should not have, so it was refused.")
            for name, facts in files.items():
                digest = hashlib.sha256()
                with archive.open(name) as handle:
                    while chunk := handle.read(1 << 20):
                        digest.update(chunk)
                    if digest.hexdigest() != facts["sha256"]:
                        raise BackupError(f"This backup is damaged: {name} does not match.")
    except (OSError, zipfile.BadZipFile, KeyError, TypeError, ValueError) as error:
        raise BackupError("This file is not a complete OpenAlgo backup.") from error
    return manifest


def _put_back(moved: list[tuple[Path, Path]], placed: list[Path]) -> None:
    for path in placed:
        path.unlink(missing_ok=True)
    for kept, original in reversed(moved):
        os.replace(kept, original)


def restore_backup(path: Path, root: Path) -> int:
    """Put a backup's files into ``root`` and return how many.

    Every file is unpacked and checked before the first one is replaced, and a
    failure part of the way puts the old files back. Files the backup does not
    hold are left alone. OpenAlgo must not be running on ``root``.
    """
    root = root.resolve()
    names = list(check_backup(path)["files"])
    root.mkdir(parents=True, exist_ok=True)
    moved: list[tuple[Path, Path]] = []
    placed: list[Path] = []
    with tempfile.TemporaryDirectory(prefix=".restore-", dir=root) as work:
        fresh, kept = Path(work) / "new", Path(work) / "old"
        with zipfile.ZipFile(path) as archive:
            archive.extractall(fresh, names)
        try:
            for name in names:
                target = root / name
                replaced = [target]
                if target.suffix in (".db", ".duckdb"):
                    # A log left from the old database would be replayed onto the new one.
                    replaced += [
                        target.with_name(target.name + end)
                        for end in ("-wal", "-shm", "-journal", ".wal")
                    ]
                for old in replaced:
                    if old.exists():
                        aside = kept / old.relative_to(root)
                        aside.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(old, aside)
                        moved.append((aside, old))
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(fresh / name, target)
                placed.append(target)
                if not name.startswith("strategies/"):
                    target.chmod(0o600)
        except OSError as error:
            _put_back(moved, placed)
            raise BackupError(
                "The restore could not finish, so your files were put back as they were."
            ) from error
    return len(names)
