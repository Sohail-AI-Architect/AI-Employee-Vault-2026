# AI Employee Vault 2026

> A fully autonomous AI Employee running as 16 background services — email, social media, accounting, and goal execution with Human-in-the-Loop safety.

## Tier Completion

| Tier | Status | Services |
|---|---|---|
| **Bronze** — Foundation | ✅ 100% | Vault structure, Dashboard, Filesystem Watcher |
| **Silver** — Assistant | ✅ 100% | Gmail, Draft Generator, Approval Watcher, LinkedIn |
| **Gold** — Autonomous | ✅ 100% | Odoo, Twitter/X, Instagram, WhatsApp, Calendar, CEO Briefing, Ralph Wiggum Loop, Autonomous Agent, Watchdog, Audit Logger |

## Architecture

```
Gmail → gmail_watcher → Needs_Action/EMAIL_*.md
  → draft_generator (Gemini AI) → Pending_Approval/DRAFT_REPLY_*.md
    → (human moves to Approved/) → approval_watcher → Gmail API → Done/

Social Topic → meta_social_poster → Pending_Approval/DRAFT_META_*.md
  → (human approves) → Facebook Page + Instagram Business → Done/

GOAL_*.md → autonomous_agent (Gemini reasoning) → research → analyze
  → compose_report → dispatch_email/social/odoo → Done/GOAL_COMPLETED_*.md

Watchdog (60s) → monitors all 15 watchers → auto-restart on crash
Audit Logger → Logs/YYYY-MM-DD.json (JSONL with HITL approval tracking)
```

## Active Services (16)

| # | Service | Script | Interval |
|---|---|---|---|
| 1 | Gmail Watcher | `watchers/gmail_watcher.py` | 60s |
| 2 | Draft Generator | `watchers/draft_generator.py` | 30s |
| 3 | Approval Watcher | `watchers/approval_watcher.py` | 15s |
| 4 | LinkedIn Auto Poster | `watchers/linkedin_auto_poster.py` | 30s/15s |
| 5 | Meta Social Poster | `watchers/meta_social_poster.py` | 30s/15s |
| 6 | Daily Scheduler | `daily_scheduler.py` | 10:00 AM |
| 7 | WhatsApp Watcher | `watchers/whatsapp_watcher.py` | 30s |
| 8 | Ralph Wiggum Loop | `watchers/ralph_wiggum_loop.py` | 30s |
| 9 | Weekly CEO Briefing | `watchers/weekly_ceo_briefing.py` | Sunday 9 PM |
| 10 | Odoo Manager | `watchers/odoo_manager.py` | 30s |
| 11 | Calendar Watcher | `watchers/calendar_watcher.py` | 60s |
| 12 | Twitter Poster | `watchers/twitter_poster.py` | 30s |
| 13 | Report Generator | `report_generator.py` | 6:00 PM |
| 14 | Autonomous Agent | `watchers/autonomous_agent.py` | 30s |
| 15 | Filesystem Watcher | `watchers/filesystem_watcher.py` | 5s |
| 16 | Watchdog | `watchdog.py` | 60s |

## Quick Start

```bash
# Start all services
bash start_all_watchers.sh

# Check status
python3 watchdog.py --status

# Generate CEO Briefing on demand
python3 watchers/ceo_briefing.py --now

# Test Odoo connection
python3 watchers/odoo_manager.py --test

# Verify Twitter auth
python3 watchers/twitter_poster.py --verify

# Stop all services
bash stop_all_watchers.sh
```

## Security

- **HITL Enforcement**: Emails never bypass human approval (assertion guard)
- **Audit Trail**: Every action logged to `Logs/YYYY-MM-DD.json` (JSONL)
- **Watchdog**: Auto-restarts crashed watchers within 60 seconds
- **Credentials**: All tokens/configs excluded via `.gitignore`

## Key Technologies

- **AI Engine**: Google Gemini 2.5 Flash (rate-limited, retry-with-backoff)
- **Email**: Gmail API (OAuth 2.0)
- **Social**: LinkedIn API, Meta Graph API (FB + IG), Twitter/X API v2
- **Accounting**: Odoo 19 Community (JSON-RPC)
- **Messaging**: WhatsApp Business Cloud API
- **Calendar**: Google Calendar API
- **Orchestration**: File-based message passing via Obsidian vault

## Documentation

- `Dashboard.md` — Live operational dashboard
- `Company_Handbook.md` — Workflow rules and HITL policies
- `Lessons_Learned.md` — Architecture decisions and Timeout 524 fix

---

*Built by Sohail + Claude Code — March 2026*
