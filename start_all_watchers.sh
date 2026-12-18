#!/usr/bin/env bash
# AI Employee Vault - start all supervised services.
# Dynamic repo-root path (no hardcoded personal paths). Safe for Linux/WSL.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VAULT="$SCRIPT_DIR"
cd "$VAULT" || exit 1

mkdir -p watchers Logs

# Supervised service registry (must stay aligned with watchdog.py and stop_all_watchers.sh).
# 15 watcher-managed scripts + watchdog itself = 16 total services.
SERVICES=(
  "gmail_watcher:watchers/gmail_watcher.py:watchers/gmail_watcher.log"
  "draft_generator:watchers/draft_generator.py:watchers/draft_generator.log"
  "approval_watcher:watchers/approval_watcher.py:watchers/approval_watcher.log"
  "linkedin_auto_poster:watchers/linkedin_auto_poster.py:watchers/linkedin_auto_poster.log"
  "meta_social_poster:watchers/meta_social_poster.py:watchers/meta_social_poster.log"
  "whatsapp_watcher:watchers/whatsapp_watcher.py:watchers/whatsapp_watcher.log"
  "ralph_wiggum_loop:watchers/ralph_wiggum_loop.py:watchers/ralph_wiggum_loop.log"
  "daily_scheduler:daily_scheduler.py:watchers/daily_scheduler.log"
  "weekly_ceo_briefing:watchers/weekly_ceo_briefing.py:watchers/weekly_ceo_briefing.log"
  "odoo_mcp:mcp_servers/odoo_mcp.py:watchers/odoo_mcp.log"
  "calendar_watcher:watchers/calendar_watcher.py:watchers/calendar_watcher.log"
  "twitter_mcp:mcp_servers/twitter_mcp.py:watchers/twitter_mcp.log"
  "report_generator:report_generator.py:watchers/report_generator.log"
  "autonomous_agent:watchers/autonomous_agent.py:watchers/autonomous_agent.log"
  "filesystem_watcher:watchers/filesystem_watcher.py:watchers/filesystem_watcher.log"
)

echo "Stopping existing watcher processes (if any)..."
for entry in "${SERVICES[@]}"; do
  IFS=':' read -r name script _log <<< "$entry"
  pkill -f "$script" 2>/dev/null || true
done
pkill -f "watchdog.py" 2>/dev/null || true
sleep 1

echo "Starting AI Employee Vault services from: $VAULT"
for entry in "${SERVICES[@]}"; do
  IFS=':' read -r name script log <<< "$entry"
  nohup python3 "$script" >> "$log" 2>&1 &
  echo "Started $name (PID: $!)"
done

# Watchdog monitors/restarts the 15 supervised scripts above.
nohup python3 watchdog.py >> watchers/watchdog.log 2>&1 &
echo "Started watchdog (PID: $!)"

echo ""
echo "Started 15 supervised services + watchdog (16 total)."
echo "Status: python3 watchdog.py --status"
echo "Logs:   tail -f watchers/*.log"
