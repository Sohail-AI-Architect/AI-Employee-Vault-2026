#!/usr/bin/env bash
# AI Employee Vault - stop all supervised services.
# Must stay aligned with watchdog.py and start_all_watchers.sh.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VAULT="$SCRIPT_DIR"
cd "$VAULT" || exit 1

SERVICES=(
  "watchers/gmail_watcher.py"
  "watchers/draft_generator.py"
  "watchers/approval_watcher.py"
  "watchers/linkedin_auto_poster.py"
  "watchers/meta_social_poster.py"
  "watchers/whatsapp_watcher.py"
  "watchers/ralph_wiggum_loop.py"
  "daily_scheduler.py"
  "watchers/weekly_ceo_briefing.py"
  "mcp_servers/odoo_mcp.py"
  "watchers/calendar_watcher.py"
  "mcp_servers/twitter_mcp.py"
  "report_generator.py"
  "watchers/autonomous_agent.py"
  "watchers/filesystem_watcher.py"
  "watchdog.py"
)

echo "Stopping AI Employee Vault services..."
for script in "${SERVICES[@]}"; do
  pkill -f "$script" 2>/dev/null || true
done

sleep 1

REMAINING=0
for script in "${SERVICES[@]}"; do
  if pgrep -f "$script" >/dev/null 2>&1; then
    REMAINING=$((REMAINING + 1))
    echo "Still running: $script"
  fi
done

if [ "$REMAINING" -eq 0 ]; then
  echo "All 16 services stopped successfully."
else
  echo "WARNING: $REMAINING service(s) still running. Review PIDs before force-killing."
fi
