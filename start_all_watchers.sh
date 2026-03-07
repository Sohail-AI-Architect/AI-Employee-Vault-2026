#!/bin/bash
# AI Employee — Start All Watchers
# Run: bash start_all_watchers.sh

VAULT="/mnt/c/Users/sohail nawaz/AI_Employee_Vault"
cd "$VAULT"

# Kill any existing watchers
pkill -f "gmail_watcher.py" 2>/dev/null
pkill -f "draft_generator.py" 2>/dev/null
pkill -f "approval_watcher.py" 2>/dev/null
pkill -f "linkedin_auto_poster.py" 2>/dev/null
pkill -f "meta_social_poster.py" 2>/dev/null
pkill -f "daily_scheduler.py" 2>/dev/null
sleep 1

# Start all three
nohup python3 watchers/gmail_watcher.py >> watchers/gmail_watcher.log 2>&1 &
echo "✅ Gmail Watcher started (PID: $!)"

nohup python3 watchers/draft_generator.py >> watchers/draft_generator.log 2>&1 &
echo "✅ Draft Generator started (PID: $!)"

nohup python3 watchers/approval_watcher.py >> watchers/approval_watcher.log 2>&1 &
echo "✅ Approval Watcher started (PID: $!)"

nohup python3 watchers/linkedin_auto_poster.py >> watchers/linkedin_auto_poster.log 2>&1 &
echo "✅ LinkedIn Auto Poster started (PID: $!)"

nohup python3 watchers/meta_social_poster.py >> watchers/meta_social_poster.log 2>&1 &
echo "✅ Meta Social Poster started (PID: $!)"

nohup python3 daily_scheduler.py >> watchers/daily_scheduler.log 2>&1 &
echo "✅ Daily Scheduler started (PID: $!) — Posts at 10:00 AM daily"

echo ""
echo "All watchers running. They will survive terminal close."
echo "To check status: ps aux | grep watchers"
echo "To stop all:     pkill -f 'watchers/'"
