# AI Employee Vault 2026

[![CI](https://github.com/Sohail-AI-Architect/AI-Employee-Vault-2026/actions/workflows/ci.yml/badge.svg)](https://github.com/Sohail-AI-Architect/AI-Employee-Vault-2026/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)](./LICENSE)
[![HITL Safety](https://img.shields.io/badge/Safety-Human--in--the--Loop-gold?style=for-the-badge)](#folder-contract--safety-model)
[![MCP](https://img.shields.io/badge/Integrations-MCP%20Servers-111827?style=for-the-badge)](#architecture)

An autonomous Python "AI employee" vault that turns incoming work into structured actions through supervised watchers, Gemini-assisted drafting, human-in-the-loop (HITL) approvals, MCP integrations, and append-only audit logging.

## What to try

Follow a sample item from the inbox to the approval step. Review the folder contract before enabling watchers or any external integrations.

[Inspect CI runs](https://github.com/Sohail-AI-Architect/AI-Employee-Vault-2026/actions)

## What It Solves

- **Reduces manual ops load:** monitors email, files, calendar, and social/ops queues so routine work is captured automatically.
- **Keeps humans in control:** sensitive actions are drafted first and only executed after a human moves items through the approval queue.
- **Makes automation auditable:** watchdog restarts and action logs create a reviewable trail for what happened and why.
- **Uses a simple, inspectable runtime:** the vault is file-based (Markdown/JSON queues), so state is visible and debuggable without a hidden control plane.

## Architecture

```mermaid
flowchart LR
    W[Watchers / Schedulers\nGmail, Filesystem, Calendar, WhatsApp, Social, Odoo, Twitter, CEO Briefing]
    VQ[(Vault Queues\nNeeds_Action -> Pending_Approval -> Approved)]
    AI[AI Engine\nGemini drafting / reasoning]
    HITL{HITL Approval Gate\nHuman reviews & moves files}
    MCP[MCP / Action Executors\nEmail send, social post, Odoo/Twitter MCP servers]
    DONE[(Done / Reports / Dashboard)]
    LOG[(Audit + Watchdog Logs\nLogs/*.json, watchdog_log.md)]

    W --> VQ
    VQ --> AI
    AI --> VQ
    VQ --> HITL
    HITL -->|approved| MCP
    HITL -->|rejected/needs changes| VQ
    MCP --> DONE
    MCP --> LOG
    W --> LOG
```

## Complete Services & Watchers Table

**Reconciled count:** **15 supervised scripts** managed by `watchdog.py` + **1 watchdog process** = **16 total services** when started via `start_all_watchers.sh`.

| # | Service | Script | Role | Trigger / Interval | HITL Required |
|---|---|---|---|---|---:|
| 1 | Gmail Watcher | `watchers/gmail_watcher.py` | Detects incoming email and creates action items | Polling (watcher loop) | For outbound replies: yes |
| 2 | Draft Generator | `watchers/draft_generator.py` | Generates AI draft replies/content from queued work | Polling loop | Yes (drafts go to approval queue) |
| 3 | Approval Watcher | `watchers/approval_watcher.py` | Executes only human-approved drafts/actions | Polling loop | **Yes (enforced gate)** |
| 4 | LinkedIn Auto Poster | `watchers/linkedin_auto_poster.py` | Prepares/posts LinkedIn content workflow | Scheduled/polling | Yes before publish (approval flow) |
| 5 | Meta Social Poster | `watchers/meta_social_poster.py` | Handles Facebook/Instagram draft/post workflow | Scheduled/polling | Yes before publish (approval flow) |
| 6 | WhatsApp Watcher | `watchers/whatsapp_watcher.py` | Ingests WhatsApp events and drafts responses | Polling loop | Yes before send (approval flow) |
| 7 | Ralph Wiggum Loop | `watchers/ralph_wiggum_loop.py` | Autonomous task loop/orchestration worker | Polling loop | Depends on action type; approval gate for sensitive actions |
| 8 | Daily Scheduler | `daily_scheduler.py` | Runs daily scheduled jobs | Daily schedule | Depends on job action |
| 9 | Weekly CEO Briefing | `watchers/weekly_ceo_briefing.py` | Generates weekly executive briefing | Weekly schedule | No (report generation) |
| 10 | Odoo MCP | `mcp_servers/odoo_mcp.py` | Odoo MCP/action integration service | Supervised process | Sensitive ops should pass HITL policy |
| 11 | Calendar Watcher | `watchers/calendar_watcher.py` | Watches calendar events/reminders | Polling loop | Depends on downstream action |
| 12 | Twitter MCP | `mcp_servers/twitter_mcp.py` | Twitter/X MCP/action integration service | Supervised process | Yes before publish (approval flow) |
| 13 | Report Generator | `report_generator.py` | Produces operational reports/summaries | Scheduled/run loop | No (report generation) |
| 14 | Autonomous Agent | `watchers/autonomous_agent.py` | Goal-driven reasoning and task execution orchestration | Polling loop | Sensitive actions require HITL |
| 15 | Filesystem Watcher | `watchers/filesystem_watcher.py` | Detects new/changed files and routes work into vault | Polling loop | Depends on downstream action |
| 16 | Watchdog | `watchdog.py` | Monitors supervised scripts and restarts failures; writes watchdog log | 60s health checks | N/A (safety/ops control) |

**Note:** The `watchers/` folder also contains helper/alternate scripts (e.g. `ceo_briefing.py`, `odoo_manager.py`, `twitter_manager.py`, `twitter_poster.py`) that are not part of the watchdog-supervised start/stop registry above. The authoritative supervised registry is `watchdog.py` + `start_all_watchers.sh` + `stop_all_watchers.sh`.

## Folder Contract & Safety Model

The vault uses file-based queues to make state explicit and reviewable:

1. **`Needs_Action/`** - new work detected by watchers (inputs to process).
2. **`Pending_Approval/`** - AI-prepared drafts/actions waiting for human review.
3. **`Approved/`** - human-approved items that automation may execute.
4. **`Rejected/`** - items declined by a human.
5. **`Done/`** - completed items/archive.
6. **`Inbox/`** - raw incoming drops.
7. **`Logs/`** - runtime logs/audit artifacts (local runtime data).

**HITL safety model (why):** autonomous systems should not send emails or publish externally without an explicit human decision. This repo enforces that by separating draft generation from execution: drafts are written for review, and execution watchers consume approved items. Watchdog/audit logs provide visibility when services restart or actions are recorded.

<details>
<summary>Blank configuration checklist</summary>

Copy only the settings you need into local environment files. Keep credentials outside Git.

| Template | Variable | Local value |
| --- | --- | --- |
| [.env.example](.env.example) | `VAULT_PATH` | |
| [.env.example](.env.example) | `GEMINI_API_KEY` | |
| [.env.example](.env.example) | `GEMINI_MODEL` | |
| [.env.example](.env.example) | `GEMINI_ENABLED` | |
| [.env.example](.env.example) | `WHATSAPP_ACCESS_TOKEN` | |
| [.env.example](.env.example) | `WHATSAPP_PHONE_NUMBER_ID` | |
| [.env.example](.env.example) | `WHATSAPP_VERIFY_TOKEN` | |
| [.env.example](.env.example) | `META_APP_ID` | |
| [.env.example](.env.example) | `META_APP_SECRET` | |
| [.env.example](.env.example) | `META_ACCESS_TOKEN` | |
| [.env.example](.env.example) | `LINKEDIN_CLIENT_ID` | |
| [.env.example](.env.example) | `LINKEDIN_CLIENT_SECRET` | |
| [.env.example](.env.example) | `LINKEDIN_ACCESS_TOKEN` | |
| [.env.example](.env.example) | `TWITTER_API_KEY` | |
| [.env.example](.env.example) | `TWITTER_API_SECRET` | |
| [.env.example](.env.example) | `TWITTER_ACCESS_TOKEN` | |
| [.env.example](.env.example) | `TWITTER_ACCESS_TOKEN_SECRET` | |
| [.env.example](.env.example) | `ODOO_URL` | |
| [.env.example](.env.example) | `ODOO_DB` | |
| [.env.example](.env.example) | `ODOO_USERNAME` | |
| [.env.example](.env.example) | `ODOO_PASSWORD` | |

</details>

## Quick Start / Setup & Runbook (WSL/Linux)

### 1) Prerequisites
- Linux/WSL environment
- Python 3.11+ recommended
- Project dependencies installed (based on your environment; see Known Limitations)
- Required API credentials/config files (local only, never committed)

### 2) Configure secrets locally
- Copy `.env.example` as a reference for required values.
- Create local config/token files as needed (examples): `gemini_config.json`, Google OAuth credentials/token files, `wa_config.json`, `meta_config.json`, `linkedin_config.json`, `twitter_config.json`, `odoo_config.json`.
- Keep all secrets/config tokens out of git (already covered by `.gitignore`).

### 3) Start / stop services
```bash
# Start 15 supervised services + watchdog (16 total)
bash start_all_watchers.sh

# Check watchdog status
python3 watchdog.py --status

# Run one watchdog health check
python3 watchdog.py --now

# Stop all supervised services + watchdog
bash stop_all_watchers.sh
```

### 4) Logs and monitoring
```bash
# Watch service logs
tail -f watchers/*.log

# Watchdog restart log
tail -f Logs/watchdog_log.md
```

## Security Notes

- **No secrets committed:** credentials/tokens/config files are ignored via `.gitignore`.
- **OAuth/config separation:** auth setup scripts (`setup_*_auth.py`) support local credential bootstrap; runtime secrets stay local.
- **HITL by design:** approval queue is the control point for sensitive actions.
- **Auditability:** watchdog and audit logging provide operational traceability.
- **Before publishing changes:** re-run a secret scan and confirm no `.env`/token/config secrets are staged.

## Known Limitations

- External integrations (Gmail/Calendar/Meta/LinkedIn/Twitter/Odoo/WhatsApp/Gemini) require valid credentials and API access to execute live actions.
- This repository is an automation/vault runtime, not a web UI product.
- Some scripts in `watchers/` are helpers/alternates and are not in the supervised registry unless added to `watchdog.py` and start/stop scripts together.
- Local execution environment differences (WSL/Linux paths, Python packages, service credentials) affect runtime behavior.

## License

MIT - see [LICENSE](./LICENSE).
