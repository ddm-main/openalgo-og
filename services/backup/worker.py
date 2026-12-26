"""One backup in a process of its own: ``python -m services.backup.worker <kind>``.

Prints one JSON line: the file's name, or the sentence that says why there is none.
"""

import json
import sys
from pathlib import Path

from services.backup.archive import BackupError, create_backup

ROOT = Path(__file__).resolve().parents[2]


def main(kind: str) -> int:
    try:
        answer = {"name": create_backup(ROOT, kind).name}
    except BackupError as error:
        answer = {"error": str(error)}
    sys.stdout.write(json.dumps(answer) + "\n")
    return 1 if "error" in answer else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
