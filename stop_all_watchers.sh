#!/bin/bash
# AI Employee — Stop All Watchers
# Run: bash stop_all_watchers.sh

echo "Stopping all AI Employee watchers..."

pkill -f "gmail_watcher.py" 2>/dev/null
pkill -f "draft_generator.py" 2>/dev/null
pkill -f "approval_watcher.py" 2>/dev/null
pkill -f "linkedin_auto_poster.py" 2>/dev/null
pkill -f "meta_social_poster.py" 2>/dev/null
pkill -f "whatsapp_watcher.py" 2>/dev/null
pkill -f "ralph_wiggum_loop.py" 2>/dev/null
pkill -f "daily_scheduler.py" 2>/dev/null
pkill -f "weekly_ceo_briefing.py" 2>/dev/null
pkill -f "odoo_mcp.py" 2>/dev/null
pkill -f "calendar_watcher.py" 2>/dev/null
pkill -f "twitter_mcp.py" 2>/dev/null
pkill -f "report_generator.py" 2>/dev/null
pkill -f "autonomous_agent.py" 2>/dev/null
pkill -f "watchdog.py" 2>/dev/null

sleep 1

# Verify nothing is left
REMAINING=$(ps aux | grep -E "(watchers/|daily_scheduler|odoo_mcp|twitter_mcp|report_generator|autonomous_agent|watchdog)" | grep -v grep | wc -l)

if [ "$REMAINING" -eq 0 ]; then
    echo ""
    echo "All 16 services stopped successfully."
else
    echo ""
    echo "WARNING: $REMAINING processes still running:"
    ps aux | grep -E "(watchers/|daily_scheduler|odoo_mcp|twitter_mcp|report_generator|autonomous_agent)" | grep -v grep
    echo ""
    echo "Force kill with: kill -9 on the PIDs above"
fi
