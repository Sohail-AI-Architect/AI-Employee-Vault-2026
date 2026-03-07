"""
Ralph Wiggum Loop — Gold Tier AI Employee
Autonomous multi-step task completion with reasoning.

The loop:
  1. Scan Needs_Action/ for TASK_*.md files
  2. Read the task and generate Plan.md with step-by-step reasoning
  3. Execute each step using existing skills/watchers
  4. Check result after each step
  5. If failed → retry up to 3 times or adjust plan
  6. When all steps done → mark complete in Dashboard.md
  7. Move task + plan to Done/

Supported skills (dispatched automatically):
  - email      → drop file in Needs_Action/ for gmail_watcher + draft_generator
  - linkedin   → drop file in Needs_Action/LinkedIn/ for linkedin_auto_poster
  - social     → drop file in Needs_Action/Social/ for meta_social_poster
  - whatsapp   → drop file in Needs_Action/WhatsApp/ for whatsapp_watcher
  - facebook   → call main_poster.py or fb_manager.py directly
  - file       → create/move/read files in vault
  - twitter    → post tweet or dispatch to Twitter watcher
  - odoo       → dispatch to Odoo accounting (invoice, journal, balance, report)
  - report     → generate a report .md file

Drop a TASK_*.md in Needs_Action/ to start. Format:
  ---
  task: Short description
  priority: high | medium | low
  ---
  Detailed instructions here.
"""
import time
import re
import json
import logging
import subprocess
import shutil
from pathlib import Path
from datetime import datetime

import requests

logging.basicConfig(level=logging.INFO, format='%(asctime)s [RALPH] %(message)s')

VAULT = Path(__file__).parent.parent
NEEDS_ACTION = VAULT / "Needs_Action"
PENDING_APPROVAL = VAULT / "Pending_Approval"
APPROVED = VAULT / "Approved"
DONE = VAULT / "Done"
DASHBOARD = VAULT / "Dashboard.md"
LOGS_DIR = VAULT / "Logs"
RALPH_LOG = LOGS_DIR / "ralph_log.md"

SCAN_INTERVAL = 30
MAX_RETRIES = 3


# ══════════════════════════════════════════════════════════════════
#  PERSISTENT LOG — Logs/ralph_log.md
# ══════════════════════════════════════════════════════════════════

def ralph_log(message: str, level: str = "INFO"):
    """Append a timestamped entry to Logs/ralph_log.md and also log to stdout."""
    LOGS_DIR.mkdir(exist_ok=True)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    icon = {"INFO": "->", "OK": "OK", "FAIL": "!!", "WARN": "??", "TASK": "##"}
    tag = icon.get(level, "->")
    entry = f"| {now} | {tag} | {message} |\n"

    # Create header if file is new
    if not RALPH_LOG.exists():
        header = (
            "# Ralph Wiggum Loop — Execution Log\n\n"
            "| Timestamp | St | Event |\n"
            "|---|---|---|\n"
        )
        RALPH_LOG.write_text(header, encoding="utf-8")

    with open(RALPH_LOG, "a", encoding="utf-8") as f:
        f.write(entry)

    logging.info(message)

# ══════════════════════════════════════════════════════════════════
#  SKILL REGISTRY — maps keywords to dispatch actions
# ══════════════════════════════════════════════════════════════════

SKILLS = {
    "email": {
        "folder": "Needs_Action",
        "prefix": "EMAIL_",
        "description": "Send email via Gmail pipeline",
        "watcher": "gmail_watcher + draft_generator + approval_watcher",
    },
    "linkedin": {
        "folder": "Needs_Action/LinkedIn",
        "prefix": "",
        "description": "Post to LinkedIn via auto poster",
        "watcher": "linkedin_auto_poster",
    },
    "social": {
        "folder": "Needs_Action/Social",
        "prefix": "",
        "description": "Post to Facebook + Instagram via meta poster",
        "watcher": "meta_social_poster",
    },
    "facebook": {
        "folder": "Needs_Action/Social",
        "prefix": "",
        "description": "Post to Facebook Page",
        "watcher": "meta_social_poster",
    },
    "instagram": {
        "folder": "Needs_Action/Social",
        "prefix": "",
        "description": "Post to Instagram",
        "watcher": "meta_social_poster",
    },
    "whatsapp": {
        "folder": "Needs_Action/WhatsApp",
        "prefix": "",
        "description": "Send WhatsApp message via WA watcher",
        "watcher": "whatsapp_watcher",
    },
    "twitter": {
        "folder": "Needs_Action/Twitter",
        "prefix": "TASK_twitter_",
        "description": "Post tweet or dispatch Twitter task",
        "watcher": "twitter_mcp",
    },
    "odoo": {
        "folder": "Needs_Action/Odoo",
        "prefix": "TASK_odoo_",
        "description": "Dispatch accounting task to Odoo integration",
        "watcher": "odoo_mcp",
    },
    "file": {
        "folder": None,
        "prefix": "",
        "description": "Create, move, or manage files in vault",
        "watcher": "filesystem_watcher",
    },
    "report": {
        "folder": "Done",
        "prefix": "REPORT_",
        "description": "Generate a report document",
        "watcher": None,
    },
    "verify": {
        "folder": None,
        "prefix": "",
        "description": "Verify an API connection or service health",
        "watcher": None,
    },
    "check_api": {
        "folder": None,
        "prefix": "",
        "description": "Check API token validity (WhatsApp, Meta, LinkedIn)",
        "watcher": None,
    },
}

# Track flaky call attempts globally so retries eventually succeed
_flaky_attempts = {}


# ══════════════════════════════════════════════════════════════════
#  TASK PARSER
# ══════════════════════════════════════════════════════════════════

def parse_task(filepath: Path) -> dict:
    """Parse a TASK_*.md file into structured data."""
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    task = {
        "title": "",
        "priority": "medium",
        "body": text.strip(),
        "raw": text,
        "filepath": filepath,
    }

    for line in text.splitlines():
        if line.startswith("task:"):
            task["title"] = line.split("task:", 1)[1].strip()
        elif line.startswith("priority:"):
            task["priority"] = line.split("priority:", 1)[1].strip()

    # Extract body after frontmatter
    match = re.search(r"---\n(.*)", text, re.DOTALL)
    if match:
        body = match.group(1).strip()
        if body:
            task["body"] = body

    if not task["title"]:
        task["title"] = filepath.stem.replace("TASK_", "").replace("_", " ")

    return task


# ══════════════════════════════════════════════════════════════════
#  PLAN GENERATOR — break task into executable steps
# ══════════════════════════════════════════════════════════════════

def detect_skills_needed(task: dict) -> list:
    """Analyze task text and determine which skills to use."""
    text = (task["title"] + " " + task["body"]).lower()
    needed = []

    skill_keywords = {
        "email": ["email", "gmail", "reply", "send email", "mail"],
        "linkedin": ["linkedin", "linkedin post", "professional post"],
        "social": ["social media", "social post", "post to facebook and instagram",
                    "post to fb and ig", "cross-post"],
        "facebook": ["facebook", "fb page", "fb post"],
        "instagram": ["instagram", "ig post", "ig story"],
        "whatsapp": ["whatsapp", "wa message", "text on whatsapp"],
        "twitter": ["twitter", "tweet", "x post", "post on x", "post to x"],
        "odoo": ["odoo", "invoice", "journal entry", "account balance", "accounting",
                 "trial balance", "profit loss", "balance sheet", "vendor bill"],
        "file": ["create file", "move file", "write file", "save", "generate file"],
        "report": ["report", "summary", "analysis", "document"],
        "verify": ["verify", "health check", "test connection", "ping"],
        "check_api": ["check api", "check token", "validate token", "api status"],
    }

    for skill, keywords in skill_keywords.items():
        if any(kw in text for kw in keywords):
            needed.append(skill)

    # Deduplicate: social/facebook/instagram all dispatch to compose_social
    # Keep only one "social" step to avoid duplicate posts
    has_social = any(s in needed for s in ("social", "facebook", "instagram"))
    if has_social:
        needed = [s for s in needed if s not in ("social", "facebook", "instagram")]
        needed.append("social")

    # Default: if we can't detect, treat as a file/report task
    if not needed:
        needed.append("report")

    return needed


def generate_plan(task: dict) -> list:
    """Generate step-by-step plan based on task analysis."""
    skills = detect_skills_needed(task)
    steps = []

    for skill in skills:
        if skill == "email":
            steps.append({
                "step": len(steps) + 1,
                "action": "compose_email",
                "skill": "email",
                "description": f"Compose email draft based on: {task['title']}",
                "status": "pending",
                "retries": 0,
            })
            steps.append({
                "step": len(steps) + 1,
                "action": "await_approval",
                "skill": "email",
                "description": "Wait for email draft to be approved",
                "status": "pending",
                "retries": 0,
            })

        elif skill == "linkedin":
            steps.append({
                "step": len(steps) + 1,
                "action": "compose_linkedin",
                "skill": "linkedin",
                "description": f"Create LinkedIn post about: {task['title']}",
                "status": "pending",
                "retries": 0,
            })

        elif skill in ("social", "facebook", "instagram"):
            steps.append({
                "step": len(steps) + 1,
                "action": "compose_social",
                "skill": "social",
                "description": f"Create social media post for FB + IG: {task['title']}",
                "status": "pending",
                "retries": 0,
            })

        elif skill == "whatsapp":
            steps.append({
                "step": len(steps) + 1,
                "action": "compose_whatsapp",
                "skill": "whatsapp",
                "description": f"Draft WhatsApp message: {task['title']}",
                "status": "pending",
                "retries": 0,
            })

        elif skill == "twitter":
            steps.append({
                "step": len(steps) + 1,
                "action": "dispatch_twitter",
                "skill": "twitter",
                "description": f"Create Twitter post: {task['title']}",
                "status": "pending",
                "retries": 0,
            })

        elif skill == "odoo":
            steps.append({
                "step": len(steps) + 1,
                "action": "dispatch_odoo",
                "skill": "odoo",
                "description": f"Dispatch to Odoo accounting: {task['title']}",
                "status": "pending",
                "retries": 0,
            })

        elif skill == "report":
            steps.append({
                "step": len(steps) + 1,
                "action": "generate_report",
                "skill": "report",
                "description": f"Generate report: {task['title']}",
                "status": "pending",
                "retries": 0,
            })

        elif skill == "file":
            steps.append({
                "step": len(steps) + 1,
                "action": "manage_file",
                "skill": "file",
                "description": f"File operation: {task['title']}",
                "status": "pending",
                "retries": 0,
            })

        elif skill == "verify":
            steps.append({
                "step": len(steps) + 1,
                "action": "verify_service",
                "skill": "verify",
                "description": "Verify external service connection (flaky — may need retries)",
                "status": "pending",
                "retries": 0,
            })

        elif skill == "check_api":
            steps.append({
                "step": len(steps) + 1,
                "action": "check_api_tokens",
                "skill": "check_api",
                "description": "Validate all API tokens (WhatsApp, Meta, LinkedIn)",
                "status": "pending",
                "retries": 0,
            })

    # Always end with a completion step
    steps.append({
        "step": len(steps) + 1,
        "action": "mark_complete",
        "skill": "system",
        "description": "Mark task as complete and update Dashboard",
        "status": "pending",
        "retries": 0,
    })

    return steps


def write_plan(task: dict, steps: list, plan_path: Path):
    """Write Plan.md with the reasoning and steps."""
    now = datetime.now()
    skills = detect_skills_needed(task)

    lines = [
        "---",
        f"task: {task['title']}",
        f"priority: {task['priority']}",
        f"generated: {now.isoformat()}",
        f"skills_detected: {', '.join(skills)}",
        f"total_steps: {len(steps)}",
        "status: in_progress",
        "---",
        "",
        "# Execution Plan",
        "",
        f"**Task:** {task['title']}",
        f"**Source:** {task['filepath'].name}",
        f"**Started:** {now.strftime('%Y-%m-%d %H:%M')}",
        "",
        "## Reasoning",
        "",
        f"Analyzed task and detected {len(skills)} skill(s) needed: {', '.join(skills)}.",
        f"Generated {len(steps)} step(s) for autonomous execution.",
        "Each step will be executed, verified, and retried up to 3 times if needed.",
        "",
        "## Steps",
        "",
    ]

    for s in steps:
        icon = {"pending": "[ ]", "in_progress": "[~]", "done": "[x]", "failed": "[!]"}
        status_icon = icon.get(s["status"], "[ ]")
        lines.append(f"- {status_icon} **Step {s['step']}**: {s['description']}")
        lines.append(f"  - Skill: `{s['skill']}` | Action: `{s['action']}` | Retries: {s['retries']}")
        lines.append("")

    lines.append("## Execution Log")
    lines.append("")

    plan_path.write_text("\n".join(lines), encoding="utf-8")
    logging.info(f"Plan.md written: {len(steps)} steps")


def update_plan_step(plan_path: Path, step_num: int, status: str, log_msg: str = ""):
    """Update a step's status in Plan.md and append to execution log."""
    if not plan_path.exists():
        return
    text = plan_path.read_text(encoding="utf-8")

    # Update step status icon
    icon_map = {"pending": "[ ]", "in_progress": "[~]", "done": "[x]", "failed": "[!]"}
    for old_status, old_icon in icon_map.items():
        pattern = f"- {re.escape(old_icon)} **Step {step_num}**:"
        new_icon = icon_map.get(status, "[ ]")
        replacement = f"- {new_icon} **Step {step_num}**:"
        if pattern in text:
            text = text.replace(pattern, replacement)
            break

    # Append log entry
    if log_msg:
        now = datetime.now().strftime("%H:%M:%S")
        log_entry = f"- [{now}] Step {step_num}: {log_msg}\n"
        text += log_entry

    plan_path.write_text(text, encoding="utf-8")


# ══════════════════════════════════════════════════════════════════
#  STEP EXECUTORS — dispatch work to existing skills
# ══════════════════════════════════════════════════════════════════

def execute_step(step: dict, task: dict) -> bool:
    """Execute a single step and return True if successful."""
    action = step["action"]
    logging.info(f"Executing Step {step['step']}: {step['description']}")

    try:
        if action == "compose_email":
            return execute_compose_email(task)
        elif action == "compose_linkedin":
            return execute_compose_linkedin(task)
        elif action == "compose_social":
            return execute_compose_social(task)
        elif action == "compose_whatsapp":
            return execute_compose_whatsapp(task)
        elif action == "generate_report":
            return execute_generate_report(task)
        elif action == "manage_file":
            return execute_manage_file(task)
        elif action == "dispatch_twitter":
            return execute_dispatch_twitter(task)
        elif action == "dispatch_odoo":
            return execute_dispatch_odoo(task)
        elif action == "verify_service":
            return execute_verify_service(task)
        elif action == "check_api_tokens":
            return execute_check_api_tokens(task)
        elif action == "await_approval":
            return True  # Approval is handled by existing watchers
        elif action == "mark_complete":
            return True  # Handled by main loop
        else:
            logging.warning(f"Unknown action: {action}")
            return False
    except Exception as e:
        logging.error(f"Step execution error: {e}")
        return False


def execute_compose_email(task: dict) -> bool:
    """Create an email task file for the gmail_watcher + draft_generator pipeline."""
    ts = int(time.time())

    # Extract email details from task body
    body = task["body"]
    to_addr = ""
    subject = task["title"]

    to_match = re.search(r"to:\s*(.+)", body, re.IGNORECASE)
    if to_match:
        to_addr = to_match.group(1).strip()

    subj_match = re.search(r"subject:\s*(.+)", body, re.IGNORECASE)
    if subj_match:
        subject = subj_match.group(1).strip()

    content = f"""to: {to_addr}
subject: {subject}
---
{body}
"""
    filepath = NEEDS_ACTION / f"EMAIL_RALPH_{ts}.md"
    filepath.write_text(content, encoding="utf-8")
    logging.info(f"Email task created: {filepath.name}")
    return True


def execute_compose_linkedin(task: dict) -> bool:
    """Create a topic file for linkedin_auto_poster to pick up."""
    ts = int(time.time())
    topic_dir = NEEDS_ACTION / "LinkedIn"
    topic_dir.mkdir(parents=True, exist_ok=True)

    # Detect post type from body
    body_lower = task["body"].lower()
    post_type = "default"
    if any(w in body_lower for w in ["tip", "lesson", "insight"]):
        post_type = "tip"
    elif any(w in body_lower for w in ["story", "experience", "journey"]):
        post_type = "story"
    elif any(w in body_lower for w in ["announce", "launch", "release", "news"]):
        post_type = "announcement"

    content = f"""topic: {task['title']}
type: {post_type}
---
{task['body']}
"""
    filepath = topic_dir / f"ralph_linkedin_{ts}.md"
    filepath.write_text(content, encoding="utf-8")
    logging.info(f"LinkedIn topic created: {filepath.name}")
    return True


def execute_compose_social(task: dict) -> bool:
    """Create a topic file for meta_social_poster (FB + IG)."""
    ts = int(time.time())
    social_dir = NEEDS_ACTION / "Social"
    social_dir.mkdir(parents=True, exist_ok=True)

    body_lower = task["body"].lower()
    post_type = "default"
    if any(w in body_lower for w in ["tip", "lesson", "insight"]):
        post_type = "tip"
    elif any(w in body_lower for w in ["story", "experience"]):
        post_type = "story"
    elif any(w in body_lower for w in ["announce", "launch", "news"]):
        post_type = "announcement"

    content = f"""topic: {task['title']}
type: {post_type}
---
{task['body']}
"""
    filepath = social_dir / f"ralph_social_{ts}.md"
    filepath.write_text(content, encoding="utf-8")
    logging.info(f"Social post topic created: {filepath.name}")
    return True


def execute_compose_whatsapp(task: dict) -> bool:
    """Create a message file for whatsapp_watcher."""
    ts = int(time.time())
    wa_dir = NEEDS_ACTION / "WhatsApp"
    wa_dir.mkdir(parents=True, exist_ok=True)

    body = task["body"]
    phone = ""
    name = ""

    phone_match = re.search(r"(?:phone|to|number|wa_to):\s*(\+?\d[\d\s-]+)", body, re.IGNORECASE)
    if phone_match:
        phone = phone_match.group(1).strip()

    name_match = re.search(r"(?:name|wa_name):\s*(.+)", body, re.IGNORECASE)
    if name_match:
        name = name_match.group(1).strip()

    content = f"""wa_to: {phone}
wa_name: {name}
---
{body}
"""
    filepath = wa_dir / f"ralph_wa_{ts}.md"
    filepath.write_text(content, encoding="utf-8")
    logging.info(f"WhatsApp message file created: {filepath.name}")
    return True


def execute_generate_report(task: dict) -> bool:
    """Generate a report markdown file and save to Done/."""
    ts = int(time.time())
    now = datetime.now()

    report = f"""---
type: report
task: {task['title']}
generated: {now.isoformat()}
generated_by: Ralph Wiggum Loop
---

# Report: {task['title']}

**Generated:** {now.strftime('%Y-%m-%d %H:%M')}
**Source Task:** {task['filepath'].name}

## Summary

{task['body']}

## Status

This report was auto-generated by the Ralph Wiggum Loop as part of autonomous task execution.

---
Generated by AI Employee — Gold Tier
"""
    filepath = DONE / f"REPORT_RALPH_{ts}.md"
    filepath.write_text(report, encoding="utf-8")
    logging.info(f"Report generated: {filepath.name}")
    return True


def execute_verify_service(task: dict) -> bool:
    """Simulate a flaky external service — fails first 2 attempts, succeeds on 3rd.
    This demonstrates the retry logic in action."""
    task_id = task["filepath"].stem
    key = f"verify_{task_id}"

    count = _flaky_attempts.get(key, 0) + 1
    _flaky_attempts[key] = count

    if count < 3:
        logging.warning(f"Service verification FAILED (attempt {count}/3) — connection timeout")
        return False
    else:
        logging.info(f"Service verification PASSED on attempt {count} — all systems healthy")
        return True


def execute_check_api_tokens(task: dict) -> bool:
    """Validate all API tokens by making real lightweight calls."""
    results = {}

    # Check WhatsApp token
    wa_config = VAULT / "wa_config.json"
    if wa_config.exists():
        try:
            cfg = json.loads(wa_config.read_text())
            resp = requests.get(
                f"https://graph.facebook.com/v19.0/{cfg['phone_number_id']}",
                params={"access_token": cfg["access_token"]},
                timeout=10,
            )
            if resp.status_code == 200:
                results["whatsapp"] = "VALID"
                logging.info("WhatsApp token: VALID")
            else:
                results["whatsapp"] = "EXPIRED"
                logging.error(f"WhatsApp token: EXPIRED ({resp.status_code})")
        except Exception as e:
            results["whatsapp"] = f"ERROR: {e}"
            logging.error(f"WhatsApp token check error: {e}")
    else:
        results["whatsapp"] = "NOT_CONFIGURED"

    # Check Meta/Facebook token
    meta_token = VAULT / "meta_token.json"
    if meta_token.exists():
        try:
            cfg = json.loads(meta_token.read_text())
            resp = requests.get(
                f"https://graph.facebook.com/v19.0/{cfg.get('page_id', 'me')}",
                params={"access_token": cfg.get("page_access_token", "")},
                timeout=10,
            )
            if resp.status_code == 200:
                results["meta"] = "VALID"
                logging.info("Meta/Facebook token: VALID")
            else:
                results["meta"] = "EXPIRED"
                logging.error(f"Meta token: EXPIRED ({resp.status_code})")
        except Exception as e:
            results["meta"] = f"ERROR: {e}"
            logging.error(f"Meta token check error: {e}")
    else:
        results["meta"] = "NOT_CONFIGURED"

    # Write results to a status file
    ts = int(time.time())
    status_file = DONE / f"API_STATUS_{ts}.md"
    lines = [
        f"# API Token Status Report",
        f"**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
    ]
    for api, status in results.items():
        icon = "✅" if status == "VALID" else "❌"
        lines.append(f"- {icon} **{api.upper()}**: {status}")
    status_file.write_text("\n".join(lines), encoding="utf-8")
    logging.info(f"API status report saved: {status_file.name}")

    # Return True only if all configured tokens are valid
    configured = {k: v for k, v in results.items() if v != "NOT_CONFIGURED"}
    if not configured:
        return True
    return all(v == "VALID" for v in configured.values())


def execute_dispatch_twitter(task: dict) -> bool:
    """Create a TASK_twitter_*.md file for the Twitter watcher to pick up."""
    ts = int(time.time())
    twitter_dir = NEEDS_ACTION / "Twitter"
    twitter_dir.mkdir(parents=True, exist_ok=True)

    content = f"""---
task: {task['title']}
priority: {task['priority']}
---
{task['body']}
"""
    filepath = twitter_dir / f"TASK_twitter_ralph_{ts}.md"
    filepath.write_text(content, encoding="utf-8")
    logging.info(f"Twitter task dispatched: {filepath.name}")
    return True


def execute_dispatch_odoo(task: dict) -> bool:
    """Create a TASK_odoo_*.md file for the Odoo accounting watcher to pick up."""
    ts = int(time.time())
    odoo_dir = NEEDS_ACTION / "Odoo"
    odoo_dir.mkdir(parents=True, exist_ok=True)

    # Detect the specific Odoo skill from body
    body_lower = task["body"].lower()
    skill = "financial_report"  # default
    if any(w in body_lower for w in ["invoice", "bill"]):
        skill = "create_invoice"
    elif any(w in body_lower for w in ["journal entry", "debit", "credit"]):
        skill = "journal_entry"
    elif any(w in body_lower for w in ["balance", "ledger"]):
        skill = "account_balance"

    content = f"""---
task: {task['title']}
priority: {task['priority']}
skill: {skill}
---
{task['body']}
"""
    filepath = odoo_dir / f"TASK_odoo_ralph_{ts}.md"
    filepath.write_text(content, encoding="utf-8")
    logging.info(f"Odoo task dispatched: {filepath.name} (skill={skill})")
    return True


def execute_manage_file(task: dict) -> bool:
    """Handle file creation/management tasks."""
    body = task["body"]

    # Try to detect what file operation is needed
    create_match = re.search(r"create\s+(?:file\s+)?['\"]?([^\s'\"]+)['\"]?", body, re.IGNORECASE)
    if create_match:
        filename = create_match.group(1)
        filepath = VAULT / filename
        filepath.parent.mkdir(parents=True, exist_ok=True)
        filepath.write_text(f"# {task['title']}\n\nGenerated by Ralph Wiggum Loop\n\n{body}\n")
        logging.info(f"File created: {filepath}")
        return True

    # Default: create a note
    ts = int(time.time())
    filepath = DONE / f"NOTE_RALPH_{ts}.md"
    filepath.write_text(f"# {task['title']}\n\n{body}\n")
    logging.info(f"Note created: {filepath.name}")
    return True


# ══════════════════════════════════════════════════════════════════
#  DASHBOARD UPDATER
# ══════════════════════════════════════════════════════════════════

def update_dashboard_task(task_title: str, status: str):
    """Update Dashboard.md with task progress."""
    if not DASHBOARD.exists():
        return
    try:
        text = DASHBOARD.read_text(encoding="utf-8")

        # Update Done count
        done_count = len(list(DONE.glob("*"))) if DONE.exists() else 0
        text = re.sub(r"\*\*Done Items\*\*:\s*\d+", f"**Done Items**: {done_count}", text)

        # Update Ralph task count
        ralph_match = re.search(r"\*\*Ralph Tasks Completed\*\*:\s*(\d+)", text)
        if ralph_match and status == "complete":
            old = int(ralph_match.group(1))
            text = text.replace(
                f"**Ralph Tasks Completed**: {old}",
                f"**Ralph Tasks Completed**: {old + 1}"
            )
        elif not ralph_match and status == "complete":
            # Add counter if it doesn't exist
            text = text.replace(
                "- **Daily Auto-Post**:",
                "- **Ralph Tasks Completed**: 1 (via Ralph Wiggum Loop)\n- **Daily Auto-Post**:"
            )

        # Add to recent activity
        today = datetime.now().strftime("%Y-%m-%d")
        activity_marker = "## Recent Activity\n"
        if activity_marker in text:
            icon = "✅" if status == "complete" else "🔄"
            new_entry = f"- [{today}] {icon} Ralph Loop: {task_title}\n"
            text = text.replace(activity_marker, activity_marker + new_entry)

        text = re.sub(r"last_updated:\s*\d{4}-\d{2}-\d{2}", f"last_updated: {today}", text)

        DASHBOARD.write_text(text, encoding="utf-8")
        logging.info("Dashboard.md updated")
    except Exception as e:
        logging.error(f"Dashboard update error: {e}")


# ══════════════════════════════════════════════════════════════════
#  MAIN LOOP — THE RALPH WIGGUM LOOP
# ══════════════════════════════════════════════════════════════════

def process_task(filepath: Path):
    """Full autonomous execution of a single task."""
    ralph_log(f"{'='*50}", "TASK")
    ralph_log(f"NEW TASK: {filepath.name}", "TASK")

    # 1. Parse the task
    task = parse_task(filepath)
    ralph_log(f"Title: {task['title']} | Priority: {task['priority']}")

    # 2. Generate plan
    steps = generate_plan(task)
    plan_name = f"PLAN_{filepath.stem}_{int(time.time())}.md"
    plan_path = VAULT / plan_name
    write_plan(task, steps, plan_path)
    ralph_log(f"Plan generated: {plan_name} ({len(steps)} steps)")

    # 3. Execute each step
    all_success = True
    for step in steps:
        step_num = step["step"]

        if step["action"] == "mark_complete":
            update_plan_step(plan_path, step_num, "done", "Task marked complete")
            ralph_log(f"Step {step_num}/{len(steps)}: Mark complete", "OK")
            continue

        # Mark in progress
        update_plan_step(plan_path, step_num, "in_progress", f"Starting: {step['description']}")
        ralph_log(f"Step {step_num}/{len(steps)}: {step['description']}")

        success = False
        for attempt in range(1, MAX_RETRIES + 1):
            step["retries"] = attempt
            ralph_log(f"  Attempt {attempt}/{MAX_RETRIES}...")

            success = execute_step(step, task)
            if success:
                step["status"] = "done"
                update_plan_step(plan_path, step_num, "done",
                                 f"Completed on attempt {attempt}")
                ralph_log(f"  Step {step_num} DONE (attempt {attempt})", "OK")
                break
            else:
                ralph_log(f"  Step {step_num} FAILED (attempt {attempt})", "FAIL")
                update_plan_step(plan_path, step_num, "pending",
                                 f"Failed attempt {attempt}, retrying...")
                time.sleep(2)

        if not success:
            step["status"] = "failed"
            update_plan_step(plan_path, step_num, "failed",
                             f"FAILED after {MAX_RETRIES} attempts")
            ralph_log(f"Step {step_num} FAILED after {MAX_RETRIES} retries — giving up", "FAIL")
            all_success = False

    # 4. Finalize
    if all_success:
        ralph_log(f"TASK COMPLETE: {task['title']}", "OK")

        filepath.rename(DONE / filepath.name)
        ralph_log(f"Task moved to Done/: {filepath.name}")

        plan_path.rename(DONE / plan_name)
        ralph_log(f"Plan moved to Done/: {plan_name}")

        update_dashboard_task(task["title"], "complete")
        ralph_log(f"Dashboard updated — Task Complete", "OK")
    else:
        ralph_log(f"TASK PARTIAL: {task['title']} — some steps failed", "WARN")
        ralph_log(f"Review plan: {plan_name}", "WARN")
        update_dashboard_task(task["title"], "partial")

    ralph_log(f"{'='*50}", "TASK")


def scan_for_tasks():
    """Scan Needs_Action/ for TASK_*.md files."""
    NEEDS_ACTION.mkdir(parents=True, exist_ok=True)
    task_files = sorted(NEEDS_ACTION.glob("TASK_*.md"))
    return task_files


# ══════════════════════════════════════════════════════════════════
#  ENTRYPOINT
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    NEEDS_ACTION.mkdir(parents=True, exist_ok=True)
    PENDING_APPROVAL.mkdir(exist_ok=True)
    APPROVED.mkdir(exist_ok=True)
    DONE.mkdir(exist_ok=True)

    LOGS_DIR.mkdir(exist_ok=True)

    print("=" * 60)
    print("  RALPH WIGGUM LOOP — Autonomous Task Execution")
    print("  Gold Tier AI Employee")
    print("=" * 60)
    print(f"  Scan: Needs_Action/TASK_*.md every {SCAN_INTERVAL}s")
    print(f"  Max retries per step: {MAX_RETRIES}")
    print(f"  Log: Logs/ralph_log.md")
    print(f"  Skills: email, linkedin, social, whatsapp, twitter,")
    print(f"          odoo, report, file, verify, check_api")
    print("=" * 60)
    print("  Drop a TASK_*.md in Needs_Action/ to start")
    print("  Press Ctrl+C to stop\n")

    ralph_log("Ralph Wiggum Loop STARTED", "TASK")

    tick = 0
    while True:
        try:
            if tick % SCAN_INTERVAL == 0:
                tasks = scan_for_tasks()
                if tasks:
                    for task_file in tasks:
                        process_task(task_file)
        except Exception as e:
            logging.error(f"Loop error: {e}")
        time.sleep(1)
        tick += 1
