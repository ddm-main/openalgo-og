"""Backups: what one holds, what a restore puts back, and what is refused."""

import json
import sqlite3
import threading
import zipfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import pytest

from services.backup import archive, runner


@pytest.fixture
def install(tmp_path):
    root = tmp_path / "openalgo"
    (root / "db").mkdir(parents=True)
    (root / "strategies" / "scripts").mkdir(parents=True)
    (root / ".env").write_text(
        "DATABASE_URL = 'sqlite:///db/openalgo.db'\n"
        "HISTORIFY_DATABASE_URL = 'db/historify.duckdb'\n"
        f"BACKUP_DIR = '{(tmp_path / 'saved').as_posix()}'\n"
    )
    (root / "strategies" / "scripts" / "mine.py").write_text("print('mine')\n")
    _write(root, "before")
    with duckdb.connect(str(root / "db" / "historify.duckdb")) as candles:
        candles.execute("CREATE TABLE candles AS SELECT 42 AS close")
    return root


def _write(root, value):
    with closing(sqlite3.connect(root / "db" / "openalgo.db")) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS notes (value TEXT)")
        db.execute("DELETE FROM notes")
        db.execute("INSERT INTO notes VALUES (?)", (value,))
        db.commit()


def _read(root):
    with closing(sqlite3.connect(root / "db" / "openalgo.db")) as db:
        return db.execute("SELECT value FROM notes").fetchall()


def test_restore_brings_back_databases_strategies_and_settings(install):
    saved = archive.create_backup(install)
    settings = (install / ".env").read_text()
    _write(install, "after")
    (install / "strategies" / "scripts" / "mine.py").write_text("broken")
    (install / ".env").write_text("lost")
    (install / "db" / "historify.duckdb").unlink()

    archive.restore_backup(saved, install)

    assert _read(install) == [("before",)]
    assert (install / "strategies" / "scripts" / "mine.py").read_text() == "print('mine')\n"
    assert (install / ".env").read_text() == settings
    with duckdb.connect(str(install / "db" / "historify.duckdb")) as candles:
        assert candles.execute("SELECT close FROM candles").fetchall() == [(42,)]


def test_backup_holds_rows_still_in_the_write_ahead_log(install, tmp_path):
    with closing(sqlite3.connect(install / "db" / "openalgo.db")) as app:
        app.execute("PRAGMA wal_autocheckpoint=0")
        app.execute("UPDATE notes SET value = 'just saved'")
        app.commit()
        assert (install / "db" / "openalgo.db-wal").stat().st_size > 0
        saved = archive.create_backup(install)

    archive.restore_backup(saved, tmp_path / "elsewhere")
    assert _read(tmp_path / "elsewhere") == [("just saved",)]


def test_restore_does_not_replay_the_old_log_onto_the_restored_database(install):
    saved = archive.create_backup(install)
    log = install / "db" / "openalgo.db-wal"
    log.write_bytes(b"left over")

    archive.restore_backup(saved, install)

    assert not log.exists()
    assert _read(install) == [("before",)]


def test_restore_puts_everything_back_when_it_fails_part_way(install, monkeypatch):
    saved = archive.create_backup(install)
    _write(install, "after")
    (install / "strategies" / "scripts" / "mine.py").write_text("newer")
    real = archive.os.replace

    def full_disk(source, target):
        if "new" in Path(source).parts and Path(target).name == "mine.py":
            raise OSError("No space left on device")
        real(source, target)

    monkeypatch.setattr(archive.os, "replace", full_disk)
    with pytest.raises(archive.BackupError, match="put back as they were"):
        archive.restore_backup(saved, install)

    assert _read(install) == [("after",)]
    assert (install / "strategies" / "scripts" / "mine.py").read_text() == "newer"


def _tampered(saved, tmp_path, name, content):
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(saved) as old, zipfile.ZipFile(bad, "w") as new:
        for item in old.namelist():
            new.writestr(item, content if item == name else old.read(item))
        if name not in old.namelist():
            new.writestr(name, content)
    return bad


def test_a_changed_file_is_refused_before_anything_is_replaced(install, tmp_path):
    bad = _tampered(archive.create_backup(install), tmp_path, ".env", "changed")
    with pytest.raises(archive.BackupError, match="damaged"):
        archive.restore_backup(bad, install)
    assert "DATABASE_URL" in (install / ".env").read_text()


def test_a_file_outside_the_install_is_refused(install, tmp_path):
    saved = archive.create_backup(install)
    with zipfile.ZipFile(saved) as old:
        manifest = json.loads(old.read(archive.MANIFEST))
    manifest["files"]["../outside"] = {"sha256": "", "size": 0}
    bad = _tampered(saved, tmp_path, archive.MANIFEST, json.dumps(manifest))
    with zipfile.ZipFile(bad, "a") as new:
        new.writestr("../outside", "x")
    with pytest.raises(archive.BackupError, match="should not have"):
        archive.restore_backup(bad, install)
    assert not (tmp_path / "outside").exists()


def test_a_backup_folder_inside_openalgo_is_refused(install):
    (install / ".env").write_text("BACKUP_DIR = 'db/backups'\n")
    with pytest.raises(archive.BackupError, match="inside the OpenAlgo folder"):
        archive.create_backup(install)


def test_a_failed_backup_leaves_no_file(install, tmp_path):
    (install / "db" / "openalgo.db").write_bytes(b"not a database" * 200)
    with pytest.raises((archive.BackupError, sqlite3.DatabaseError)):
        archive.create_backup(install)
    assert list((tmp_path / "saved").iterdir()) == []


def test_only_old_automatic_backups_are_dropped(install, tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "KEEP_AUTOMATIC", 2)
    mine = archive.create_backup(install, archive.MANUAL)
    daily = [archive.create_backup(install, archive.AUTOMATIC) for _ in range(3)]

    names = {item["name"] for item in archive.list_backups(tmp_path / "saved")}
    assert names == {mine.name, daily[1].name, daily[2].name}


def test_a_daily_backup_is_due_after_a_day(install, monkeypatch):
    monkeypatch.setattr(runner, "ROOT", install)
    now = datetime.now(archive.IST)
    assert runner.is_due(now)
    archive.create_backup(install, archive.MANUAL)
    assert runner.is_due(now)
    archive.create_backup(install, archive.AUTOMATIC)
    assert not runner.is_due(now)
    assert runner.is_due(now + timedelta(hours=24, minutes=1))


def test_two_requests_start_one_backup(monkeypatch):
    release, started = threading.Event(), []

    def worker(kind):
        started.append(kind)
        release.wait(10)
        return {"error": "The disk is full."}

    monkeypatch.setattr(runner, "_run_worker", worker)
    barrier, answers = threading.Barrier(2), []

    def ask():
        barrier.wait(10)
        answers.append(runner.start_backup("manual"))

    askers = [threading.Thread(target=ask) for _ in range(2)]
    for asker in askers:
        asker.start()
    for asker in askers:
        asker.join(10)
    release.set()
    for thread in threading.enumerate():
        if thread.name == "Backup":
            thread.join(10)

    assert sorted(answers) == [False, True]
    assert started == ["manual"]
    assert runner._state.running is False
    assert runner._state.error == "The disk is full."
