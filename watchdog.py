"""
Watchdog Service â€” Security & Responsible Automation Layer
Monitors all 15 watcher processes and auto-restarts any that go down.

Usage:
  Default:   python3 watchdog.py          # Run continuously (check every 60s)
  One-shot:  python3 watchdog.py --now    # Run one check cycle and exit
  Status:    python3 watchdog.py --status # Print status table and exit
"""
import sys
import subprocess
import time
import logging
from datetime import datetime
from pathlib import Path

logging.basicConfig(level=logging.INFO, format='%(asctime)s [WATCHDOG] %(message)s')

VAULT = Path(__file__).parent
LOGS_DIR = VAULT / "Logs"
WATCHDOG_LOG = LOGS_DIR / "watchdog_log.md"

# Import audit logger
sys.path.insert(0, str(VAULT))
from audit_logger import log_audit

# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  WATCHER REGISTRY â€” must match start_all_watchers.sh
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•

WATCHERS = [
    {"name": "gmail_watcher", "script": "watchers/gmail_watcher.py", "log": "watchers/gmail_watcher.log"},
    {"name": "draft_generator", "script": "watchers/draft_generator.py", "log": "watchers/draft_generator.log"},
    {"name": "approval_watcher", "script": "watchers/approval_watcher.py", "log": "watchers/approval_watcher.log"},
    {"name": "linkedin_auto_poster", "script": "watchers/linkedin_auto_poster.py", "log": "watchers/linkedin_auto_poster.log"},
    {"name": "meta_social_poster", "script": "watchers/meta_social_poster.py", "log": "watchers/meta_social_poster.log"},
    {"name": "whatsapp_watcher", "script": "watchers/whatsapp_watcher.py", "log": "watchers/whatsapp_watcher.log"},
    {"name": "ralph_wiggum_loop", "script": "watchers/ralph_wiggum_loop.py", "log": "watchers/ralph_wiggum_loop.log"},
    {"name": "daily_scheduler", "script": "daily_scheduler.py", "log": "watchers/daily_scheduler.log"},
    {"name": "weekly_ceo_briefing", "script": "watchers/weekly_ceo_briefing.py", "log": "watchers/weekly_ceo_briefing.log"},
    {"name": "odoo_mcp", "script": "mcp_servers/odoo_mcp.py", "log": "watchers/odoo_mcp.log"},
    {"name": "calendar_watcher", "script": "watchers/calendar_watcher.py", "log": "watchers/calendar_watcher.log"},
    {"name": "twitter_mcp", "script": "mcp_servers/twitter_mcp.py", "log": "watchers/twitter_mcp.log"},
    {"name": "report_generator", "script": "report_generator.py", "log": "watchers/report_generator.log"},
    {"name": "autonomous_agent", "script": "watchers/autonomous_agent.py", "log": "watchers/autonomous_agent.log"},
    {"name": "filesystem_watcher", "script": "watchers/filesystem_watcher.py", "log": "watchers/filesystem_watcher.log"},
]

# Autonomous agent gets extra delay on restart (Gemini API timeout protection)
RESTART_DELAY_SECS = {"autonomous_agent": 30}


def is_running(script_name: str) -> bool:
    """Check if a watcher process is running using pgrep."""
    try:
        result = subprocess.run(
            ["pgrep", "-f", script_name],
            capture_output=True, text=True, timeout=5,
        )
        return result.returncode == 0
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False


def restart_watcher(watcher: dict) -> bool:
    """Restart a watcher process with nohup."""
    script_path = str(VAULT / watcher["script"])
    log_path = str(VAULT / watcher["log"])

    delay = RESTART_DELAY_SECS.get(watcher["name"], 0)
    if delay:
        logging.info(f"Waiting {delay}s before restarting {watcher['name']} (API cooldown)")
        time.sleep(delay)

    try:
        with open(log_path, "a") as log_fd:
            subprocess.Popen(
                ["nohup", "python3", script_path],
                stdout=log_fd, stderr=log_fd,
                start_new_session=True,
            )
        logging.info(f"Restarted: {watcher['name']}")
        return True
    except Exception as e:
        logging.error(f"Failed to restart {watcher['name']}: {e}")
        return False


def log_to_markdown(watcher_name: str, action: str, status: str):
    """Append a row to Logs/watchdog_log.md."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    if not WATCHDOG_LOG.exists():
        WATCHDOG_LOG.write_text(
            "# Watchdog Log\n\n"
            "| Timestamp | Watcher | Action | Status |\n"
            "|---|---|---|---|\n",
            encoding="utf-8",
        )

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    row = f"| {now} | {watcher_name} | {action} | {status} |\n"
    with open(WATCHDOG_LOG, "a", encoding="utf-8") as f:
        f.write(row)


def check_all():
    """Check all watchers and restart any that are down."""
    logging.info("Running health check on all watchers...")
    for w in WATCHERS:
        if is_running(w["script"]):
            continue

        logging.warning(f"DOWN: {w['name']} â€” attempting restart")
        success = restart_watcher(w)
        result = "ok" if success else "error"

        log_to_markdown(w["name"], "auto_restart", "restarted" if success else "FAILED")
        log_audit(
            action_type="watcher_restart",
            actor="watchdog",
            target=w["script"],
            parameters={"watcher": w["name"]},
            result=result,
            approval_status="auto",
            approved_by="system",
        )

    logging.info("Health check complete.")


def print_status():
    """Print a status table for all 15 watchers."""
    print(f"\n{'='*60}")
    print(f"  Watchdog Status â€” {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*60}")
    print(f"  {'#':<4} {'Watcher':<25} {'Status':<10}")
    print(f"  {'-'*4} {'-'*25} {'-'*10}")

    up_count = 0
    for i, w in enumerate(WATCHERS, 1):
        running = is_running(w["script"])
        status = "UP" if running else "DOWN"
        icon = "âœ…" if running else "âŒ"
        if running:
            up_count += 1
        print(f"  {i:<4} {w['name']:<25} {icon} {status}")

    print(f"\n  Total: {up_count}/{len(WATCHERS)} running")
    print(f"{'='*60}\n")


def run_loop():
    """Run the watchdog in a continuous loop (every 60 seconds)."""
    logging.info("Watchdog service started â€” checking every 60 seconds")
    while True:
        check_all()
        # Poll every 30s but only run check_all every 60s
        time.sleep(60)


if __name__ == "__main__":
    if "--status" in sys.argv:
        print_status()
    elif "--now" in sys.argv:
        check_all()
    else:
        run_loop()

