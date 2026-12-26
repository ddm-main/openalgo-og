# Backups

OpenAlgo copies everything it has saved into one file once a day while it runs.
**Admin, Backups** (`/admin/backups`) lists the files and has a **Back up now**
button.

## What a backup holds

- Every database: your account, saved broker keys, orders and strategies,
  Sandbox, Flow, alerts, logs and Historify.
- The `strategies` folder, chat attachments and the key files.
- `.env`, because the saved broker keys cannot be read without it.

It leaves out agent bots' work folders and the log files.

A backup holds your broker keys, so keep it as private as the computer itself.

## Where the files go

They go to `OpenAlgo Backups` in your home folder. To use another disk, set
`BACKUP_DIR` in `.env` and restart OpenAlgo. A folder inside OpenAlgo's own folder
is refused. A copy on another disk is the only one that survives this computer
failing.

The newest 14 daily backups are kept. The ones you make are never deleted.

## Restoring

1. Stop OpenAlgo.
2. Run `uv run python scripts/backup.py list` to see the files.
3. Run `uv run python scripts/backup.py restore <backup file>`.
4. Start OpenAlgo.

The restore checks the file, backs up what is there now, and then replaces it. It
prints the name of that last backup: restore it to undo.

To look inside a backup without changing anything, add `--to <empty folder>`.
