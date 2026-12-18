"""
Why: append-only audit records provide a human-reviewable trail for HITL-governed actions.

Audit Logger â€” Security & Responsible Automation Layer
Writes structured JSONL audit logs with approval tracking fields.

Log location: Logs/YYYY-MM-DD.json (one JSON object per line)
Thread-safe with file locking via fcntl.
"""
import json
import os
import fcntl
from datetime import datetime
from pathlib import Path

VAULT = Path(__file__).parent
LOGS_DIR = VAULT / "Logs"

# Valid values for structured fields
VALID_ACTIONS = {
    "dispatch_email", "dispatch_social", "dispatch_calendar",
    "dispatch_odoo", "goal_completed", "watcher_restart",
    "email_sent", "goal_paused", "goal_partial",
}
VALID_RESULTS = {"ok", "error", "pending"}
VALID_APPROVAL_STATUSES = {"hitl_pending", "hitl_approved", "auto", "not_required"}
VALID_APPROVED_BY = {"human", "system", "pending"}


def log_audit(
    action_type: str,
    actor: str,
    target: str,
    parameters: dict = None,
    result: str = "ok",
    approval_status: str = "not_required",
    approved_by: str = "system",
):
    """
    Append one audit record to today's JSONL log file.

    Args:
        action_type:     What happened (e.g. dispatch_email, watcher_restart)
        actor:           Which component did it (e.g. autonomous_agent, watchdog)
        target:          File path or resource name affected
        parameters:      Optional dict of extra context (to, subject, etc.)
        result:          ok | error | pending
        approval_status: hitl_pending | hitl_approved | auto | not_required
        approved_by:     human | system | pending
    """
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    record = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "action_type": action_type,
        "actor": actor,
        "target": str(target),
        "parameters": parameters or {},
        "result": result,
        "approval_status": approval_status,
        "approved_by": approved_by,
    }

    log_file = LOGS_DIR / f"{datetime.now().strftime('%Y-%m-%d')}.json"
    line = json.dumps(record, ensure_ascii=False) + "\n"

    # Thread-safe append with file locking
    fd = os.open(str(log_file), os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.write(fd, line.encode("utf-8"))
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

