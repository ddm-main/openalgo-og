"""Admin, Backups: what has been backed up, and a button to back up now.

Restoring is done from the command line with OpenAlgo stopped
(``scripts/backup.py``), because a database cannot be replaced under the
process that has it open.
"""

from flask import Blueprint, jsonify
from flask.typing import ResponseReturnValue

from limiter import limiter
from services.backup import runner
from services.backup.archive import MANUAL, BackupError
from utils.logging import get_logger
from utils.session import check_session_validity

logger = get_logger(__name__)

backup_bp = Blueprint("backup_bp", __name__, url_prefix="/admin/api/backups")


@backup_bp.route("", methods=["GET"])
@check_session_validity
@limiter.limit("120/minute")
def list_all() -> ResponseReturnValue:
    try:
        response = jsonify({"status": "success", **runner.status()})
    except BackupError as error:
        return jsonify({"status": "error", "message": str(error)}), 409
    except OSError:
        logger.exception("Could not read the backup folder")
        return jsonify(
            {
                "status": "error",
                "message": "The backup folder could not be read. Check that its disk is connected.",
            }
        ), 500
    response.headers["Cache-Control"] = "no-store"
    return response


@backup_bp.route("", methods=["POST"])
@check_session_validity
@limiter.limit("6/minute")
def back_up_now() -> ResponseReturnValue:
    if not runner.start_backup(MANUAL):
        return jsonify({"status": "error", "message": "A backup is already running."}), 409
    return jsonify({"status": "success", "message": "Backup started."}), 202
