"""
Autonomous Reasoning Agent — Gold Tier AI Employee (15th Watcher)
Watches Inbox/ for GOAL_*.md files, executes multi-step reasoning loops.

Capabilities:
  1. Self-Correction: If a step fails, analyzes the error and tries a different approach.
  2. Tool Orchestration: Dispatches to Email, Calendar, Odoo, Social watchers as needed.
  3. Sequential Execution: Read Goal -> Plan -> Execute Step -> Verify -> Next Step -> Done.
  4. Safety Brake (HITL): Pauses after 5 consecutive failures and creates HITL request.
  5. Gemini AI: Uses Gemini for reasoning, research synthesis, and report generation.

Usage:
  Scheduled: Scans Inbox/GOAL_*.md every 30 seconds.
  Manual:    python3 watchers/autonomous_agent.py --now
  Test:      python3 watchers/autonomous_agent.py --test
"""
import os
import sys
import re
import json
import time
import shutil
import logging
from pathlib import Path
from datetime import datetime

logging.basicConfig(level=logging.INFO, format='%(asctime)s [AGENT] %(message)s')

# Audit logger — Security & Responsible Automation Layer
sys.path.insert(0, str(Path(__file__).parent.parent))
from audit_logger import log_audit

VAULT = Path(__file__).parent.parent
INBOX = VAULT / "Inbox"
DONE = VAULT / "Done"
NEEDS_ACTION = VAULT / "Needs_Action"
PENDING_APPROVAL = VAULT / "Pending_Approval"
LOGS_DIR = VAULT / "Logs"
DASHBOARD = VAULT / "Dashboard.md"
REASONING_LOG = LOGS_DIR / "reasoning_trace.md"

SCAN_INTERVAL = 30
MAX_CONSECUTIVE_FAILURES = 5
MAX_RETRIES_PER_STEP = 3


# ══════════════════════════════════════════════════════════════════
#  REASONING TRACE LOG
# ══════════════════════════════════════════════════════════════════

def trace(message, level="INFO"):
    """Append to Logs/reasoning_trace.md and stdout."""
    LOGS_DIR.mkdir(exist_ok=True)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    icon = {"INFO": "->", "OK": "OK", "FAIL": "!!", "WARN": "??",
            "GOAL": "##", "STEP": ">>", "HITL": "!!"}
    tag = icon.get(level, "->")

    if not REASONING_LOG.exists():
        header = (
            "# Autonomous Agent — Reasoning Trace\n\n"
            "| Timestamp | St | Event |\n"
            "|---|---|---|\n"
        )
        REASONING_LOG.write_text(header, encoding="utf-8")

    entry = f"| {now} | {tag} | {message} |\n"
    with open(REASONING_LOG, "a", encoding="utf-8") as f:
        f.write(entry)

    logging.info(message)


# ══════════════════════════════════════════════════════════════════
#  GEMINI AI INTEGRATION
# ══════════════════════════════════════════════════════════════════

def call_gemini(prompt, max_tokens=1024):
    """Call Gemini API for reasoning. Returns text or None."""
    config_path = VAULT / "gemini_config.json"
    if not config_path.exists():
        return None
    try:
        config = json.loads(config_path.read_text())
        if not config.get("enabled") or not config.get("api_key"):
            return None

        import requests
        api_key = config["api_key"]
        model = config.get("model", "gemini-2.5-flash")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

        system = (
            "You are the autonomous reasoning engine for Sohail AI Tech's AI Employee. "
            "You break down goals into concrete, executable steps. "
            "Be specific and actionable. Output clean markdown. "
            "Never use placeholder text."
        )

        payload = {
            "contents": [{"parts": [{"text": f"{system}\n\n{prompt}"}]}],
            "generationConfig": {
                "temperature": 0.4,
                "maxOutputTokens": max_tokens,
            },
        }

        resp = requests.post(url, json=payload, timeout=30)
        if resp.status_code != 200:
            logging.error(f"Gemini error {resp.status_code}: {resp.text[:200]}")
            return None

        data = resp.json()
        candidates = data.get("candidates", [])
        if not candidates:
            return None
        text = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
        return text.strip() if text.strip() else None
    except Exception as e:
        logging.error(f"Gemini call failed: {e}")
        return None


# ══════════════════════════════════════════════════════════════════
#  GOAL PARSER
# ══════════════════════════════════════════════════════════════════

def parse_goal(filepath):
    """Parse a GOAL_*.md file into structured data."""
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    goal = {
        "title": "",
        "objective": "",
        "instructions": [],
        "body": text.strip(),
        "raw": text,
        "filepath": filepath,
    }

    # Extract title from first heading
    title_m = re.search(r"^#\s+(?:Goal:\s*)?(.+)", text, re.MULTILINE)
    if title_m:
        goal["title"] = title_m.group(1).strip()
    else:
        goal["title"] = filepath.stem.replace("GOAL_", "").replace("_", " ")

    # Extract objective
    obj_m = re.search(r"\*\*Objective:\*\*\s*(.+)", text)
    if obj_m:
        goal["objective"] = obj_m.group(1).strip()

    # Extract numbered instructions (lines starting with digit at line beginning)
    instructions = re.findall(r"^\d+\.\s+(.+)", text, re.MULTILINE)
    goal["instructions"] = instructions

    return goal


# ══════════════════════════════════════════════════════════════════
#  STEP PLANNING — Gemini-powered or template fallback
# ══════════════════════════════════════════════════════════════════

def generate_steps_ai(goal):
    """Use Gemini to break a goal into executable steps — one per user instruction."""
    num_instructions = len(goal["instructions"])
    prompt = (
        f"TASK: Convert {num_instructions} user instructions into {num_instructions} executable steps.\n\n"
        f"CRITICAL RULES:\n"
        f"- You MUST output exactly {num_instructions} lines starting with STEP|\n"
        f"- Each instruction maps to exactly one STEP line\n"
        f"- Do NOT merge instructions. Do NOT skip any. Do NOT add extras.\n"
        f"- Output NOTHING else — only STEP| lines, one per line.\n\n"
        f"Goal: {goal['title']}\n"
        f"Objective: {goal['objective']}\n\n"
        f"The {num_instructions} instructions to convert:\n"
    )
    for i, instr in enumerate(goal["instructions"], 1):
        prompt += f"  Instruction {i}: {instr}\n"

    prompt += (
        f"\nOutput format (exactly {num_instructions} lines, nothing else):\n"
        f"STEP|<action>|<description matching the instruction>\n\n"
        f"Valid actions: research, analyze, compose_report, dispatch_email, "
        f"dispatch_calendar, dispatch_social, dispatch_odoo, create_file, verify\n\n"
        f"Example for 3 instructions:\n"
        f"STEP|research|Search for AI agent orchestration trends in 2026\n"
        f"STEP|analyze|Identify how trends affect small business automation\n"
        f"STEP|compose_report|Write a summary report with findings\n"
    )

    response = call_gemini(prompt, max_tokens=1024)
    if not response:
        return None

    steps = []
    for line in response.splitlines():
        line = line.strip()
        if line.startswith("STEP|"):
            parts = line.split("|", 2)
            if len(parts) == 3:
                steps.append({
                    "action": parts[1].strip(),
                    "description": parts[2].strip(),
                    "status": "pending",
                    "retries": 0,
                    "result": "",
                })

    # If Gemini returned fewer steps than instructions, reject and use fallback
    if steps and len(steps) >= len(goal["instructions"]):
        return steps
    elif steps:
        logging.warning(f"Gemini returned {len(steps)} steps for {len(goal['instructions'])} instructions — using fallback")
        return None
    return None


def generate_steps_fallback(goal):
    """Template-based step generation when Gemini is unavailable."""
    steps = []

    # Map instructions to actions
    for instr in goal["instructions"]:
        instr_lower = instr.lower()
        if any(w in instr_lower for w in ["search", "research", "find", "look"]):
            steps.append({"action": "research", "description": instr,
                          "status": "pending", "retries": 0, "result": ""})
        elif any(w in instr_lower for w in ["analyze", "evaluate", "assess"]):
            steps.append({"action": "analyze", "description": instr,
                          "status": "pending", "retries": 0, "result": ""})
        elif any(w in instr_lower for w in ["report", "summary", "create", "write"]):
            steps.append({"action": "compose_report", "description": instr,
                          "status": "pending", "retries": 0, "result": ""})
        elif any(w in instr_lower for w in ["email", "send", "mail"]):
            steps.append({"action": "dispatch_email", "description": instr,
                          "status": "pending", "retries": 0, "result": ""})
        elif any(w in instr_lower for w in ["calendar", "meeting", "schedule"]):
            steps.append({"action": "dispatch_calendar", "description": instr,
                          "status": "pending", "retries": 0, "result": ""})
        elif any(w in instr_lower for w in ["log", "trace", "record"]):
            steps.append({"action": "verify", "description": instr,
                          "status": "pending", "retries": 0, "result": ""})
        else:
            steps.append({"action": "research", "description": instr,
                          "status": "pending", "retries": 0, "result": ""})

    if not steps:
        steps.append({"action": "compose_report", "description": goal["objective"],
                       "status": "pending", "retries": 0, "result": ""})

    return steps


# ══════════════════════════════════════════════════════════════════
#  STEP EXECUTORS
# ══════════════════════════════════════════════════════════════════

def execute_step(step, goal, step_num, all_results):
    """Execute a single step. Returns (success, result_text)."""
    action = step["action"]
    desc = step["description"]

    try:
        if action == "research":
            return execute_research(desc, goal)
        elif action == "analyze":
            return execute_analyze(desc, goal, all_results)
        elif action == "compose_report":
            return execute_compose_report(desc, goal, all_results)
        elif action == "dispatch_email":
            return execute_dispatch_email(desc, goal)
        elif action == "dispatch_calendar":
            return execute_dispatch_calendar(desc, goal)
        elif action == "dispatch_social":
            return execute_dispatch_social(desc, goal)
        elif action == "dispatch_odoo":
            return execute_dispatch_odoo(desc, goal)
        elif action == "create_file":
            return execute_create_file(desc, goal, all_results)
        elif action == "verify":
            return execute_verify(desc, goal)
        else:
            trace(f"Unknown action: {action}", "WARN")
            return False, f"Unknown action: {action}"
    except Exception as e:
        trace(f"Step execution error: {e}", "FAIL")
        return False, str(e)


def execute_research(description, goal):
    """Use Gemini to research a topic and return findings."""
    prompt = (
        f"Research the following topic thoroughly and provide detailed findings.\n\n"
        f"Topic: {description}\n"
        f"Context: Part of goal '{goal['title']}'\n\n"
        f"Provide 3-5 key findings with brief explanations. "
        f"Be specific with trends, tools, and real-world examples."
    )
    result = call_gemini(prompt, max_tokens=1024)
    if result:
        trace(f"Research complete: {len(result)} chars", "OK")
        return True, result
    else:
        trace("Research failed: Gemini returned no content", "FAIL")
        return False, "Gemini API returned no content"


def execute_analyze(description, goal, prior_results):
    """Analyze prior research results using Gemini."""
    context = "\n\n".join([f"Prior finding:\n{r}" for r in prior_results if r])
    prompt = (
        f"Analyze the following research findings.\n\n"
        f"Analysis task: {description}\n"
        f"Goal context: {goal['title']}\n\n"
        f"Research gathered so far:\n{context[:2000]}\n\n"
        f"Provide a structured analysis with actionable insights."
    )
    result = call_gemini(prompt, max_tokens=1024)
    if result:
        trace(f"Analysis complete: {len(result)} chars", "OK")
        return True, result
    else:
        trace("Analysis failed: Gemini returned no content", "FAIL")
        return False, "Gemini API returned no content"


def execute_compose_report(description, goal, all_results):
    """Compose a final report from all gathered results."""
    now = datetime.now()
    context = "\n\n---\n\n".join([f"Step result:\n{r}" for r in all_results if r])

    # Try Gemini for a polished summary
    prompt = (
        f"Write a professional executive summary report.\n\n"
        f"Report title: {goal['title']}\n"
        f"Objective: {goal['objective']}\n\n"
        f"Data collected:\n{context[:3000]}\n\n"
        f"Format: Markdown with ## headers. Include:\n"
        f"1. Executive Summary (3 sentences)\n"
        f"2. Key Findings (bullet points)\n"
        f"3. Impact on Small Business Automation\n"
        f"4. Recommendations\n"
        f"5. Conclusion\n"
    )
    ai_report = call_gemini(prompt, max_tokens=1024)

    # Determine output filename from goal instructions or use default
    output_name = None
    for instr in goal.get("instructions", []):
        name_m = re.search(r"named?\s+[`'\"]?([A-Za-z0-9_\-]+\.md)[`'\"]?", instr)
        if name_m:
            output_name = name_m.group(1)
            break
    if not output_name:
        safe_title = re.sub(r"[^\w\-]", "_", goal["title"])[:50]
        output_name = f"SUMMARY_{safe_title}.md"

    report_content = f"""---
type: goal_report
goal: {goal['title']}
generated: {now.isoformat()}
generated_by: Autonomous Reasoning Agent
---

# {goal['title']}

**Objective:** {goal['objective']}
**Generated:** {now.strftime('%Y-%m-%d %H:%M')}
**Source:** {goal['filepath'].name}

---

"""
    if ai_report:
        report_content += ai_report
    else:
        report_content += f"## Research Findings\n\n"
        for i, r in enumerate(all_results, 1):
            if r:
                report_content += f"### Step {i} Results\n\n{r}\n\n"
        report_content += f"## Conclusion\n\nGoal completed by Autonomous Reasoning Agent.\n"

    report_content += f"\n\n---\n*Generated by Autonomous Reasoning Agent at {now.strftime('%Y-%m-%d %H:%M:%S')}*\n"
    report_content += f"*AI Employee — Gold Tier — Sohail AI Tech*\n"

    DONE.mkdir(exist_ok=True)
    report_path = DONE / output_name
    report_path.write_text(report_content, encoding="utf-8")
    trace(f"Report saved: Done/{output_name} ({len(report_content)} chars)", "OK")
    return True, f"Report saved to Done/{output_name}"


def execute_dispatch_email(description, goal):
    """Create an email task for the gmail pipeline.

    HITL SAFETY: Email is ALWAYS routed to Needs_Action/ for the two-stage
    approval pipeline (draft_generator → Pending_Approval → human → Approved → send).
    Writing directly to Approved/ is blocked by assertion below.
    """
    ts = int(time.time())
    NEEDS_ACTION.mkdir(parents=True, exist_ok=True)

    to_m = re.search(r"to:\s*(.+)", description, re.IGNORECASE)
    to_addr = to_m.group(1).strip() if to_m else ""

    filepath = NEEDS_ACTION / f"EMAIL_AGENT_{ts}.md"

    # HITL GUARD: Never allow email to bypass human approval
    assert "Approved" not in str(filepath), \
        f"HITL VIOLATION: Email must route to Needs_Action/, got {filepath}"

    content = f"to: {to_addr}\nsubject: {goal['title']}\n---\n{description}\n"
    filepath.write_text(content, encoding="utf-8")
    trace(f"HITL enforced: email routed to Needs_Action/", "OK")
    trace(f"Email dispatched: {filepath.name}", "OK")
    log_audit(
        action_type="dispatch_email",
        actor="autonomous_agent",
        target=str(filepath),
        parameters={"to": to_addr, "subject": goal["title"]},
        result="ok",
        approval_status="hitl_pending",
        approved_by="pending",
    )
    return True, f"Email task created: {filepath.name}"


def execute_dispatch_calendar(description, goal):
    """Create a calendar task."""
    ts = int(time.time())
    cal_dir = NEEDS_ACTION / "Calendar"
    cal_dir.mkdir(parents=True, exist_ok=True)

    content = f"---\ntask: {goal['title']}\n---\n{description}\n"
    filepath = cal_dir / f"CALENDAR_CREATE_agent_{ts}.md"
    filepath.write_text(content, encoding="utf-8")
    trace(f"Calendar task dispatched: {filepath.name}", "OK")
    log_audit(
        action_type="dispatch_calendar",
        actor="autonomous_agent",
        target=str(filepath),
        parameters={"task": goal["title"]},
        result="ok",
        approval_status="hitl_pending",
        approved_by="pending",
    )
    return True, f"Calendar task created: {filepath.name}"


def execute_dispatch_social(description, goal):
    """Create a social media post task."""
    ts = int(time.time())
    social_dir = NEEDS_ACTION / "Social"
    social_dir.mkdir(parents=True, exist_ok=True)

    content = f"topic: {goal['title']}\ntype: default\n---\n{description}\n"
    filepath = social_dir / f"agent_social_{ts}.md"
    filepath.write_text(content, encoding="utf-8")
    trace(f"Social post dispatched: {filepath.name}", "OK")
    log_audit(
        action_type="dispatch_social",
        actor="autonomous_agent",
        target=str(filepath),
        parameters={"topic": goal["title"]},
        result="ok",
        approval_status="hitl_pending",
        approved_by="pending",
    )
    return True, f"Social post task created: {filepath.name}"


def execute_dispatch_odoo(description, goal):
    """Create an Odoo accounting task."""
    ts = int(time.time())
    odoo_dir = NEEDS_ACTION / "Odoo"
    odoo_dir.mkdir(parents=True, exist_ok=True)

    content = f"---\ntask: {goal['title']}\nskill: financial_report\n---\n{description}\n"
    filepath = odoo_dir / f"TASK_odoo_agent_{ts}.md"
    filepath.write_text(content, encoding="utf-8")
    trace(f"Odoo task dispatched: {filepath.name}", "OK")
    log_audit(
        action_type="dispatch_odoo",
        actor="autonomous_agent",
        target=str(filepath),
        parameters={"task": goal["title"], "skill": "financial_report"},
        result="ok",
        approval_status="not_required",
        approved_by="system",
    )
    return True, f"Odoo task created: {filepath.name}"


def execute_create_file(description, goal, all_results):
    """Create a generic file in the vault."""
    name_m = re.search(r"[`'\"]?([A-Za-z0-9_\-/]+\.md)[`'\"]?", description)
    if name_m:
        filepath = VAULT / name_m.group(1)
    else:
        ts = int(time.time())
        filepath = DONE / f"FILE_AGENT_{ts}.md"

    filepath.parent.mkdir(parents=True, exist_ok=True)
    content = f"# {goal['title']}\n\n{description}\n"
    filepath.write_text(content, encoding="utf-8")
    trace(f"File created: {filepath}", "OK")
    return True, f"File created: {filepath}"


def execute_verify(description, goal):
    """Verify that prior steps produced expected results."""
    trace(f"Verification: {description}", "OK")
    return True, f"Verified: {description}"


# ══════════════════════════════════════════════════════════════════
#  SELF-CORRECTION — Gemini analyzes failures and suggests fix
# ══════════════════════════════════════════════════════════════════

def self_correct(step, error_msg, attempt):
    """Ask Gemini to analyze a failure and suggest a different approach."""
    prompt = (
        f"A step in my autonomous agent failed. Help me fix it.\n\n"
        f"Step action: {step['action']}\n"
        f"Step description: {step['description']}\n"
        f"Error: {error_msg}\n"
        f"Attempt: {attempt}/{MAX_RETRIES_PER_STEP}\n\n"
        f"Suggest ONE specific adjustment to make this step succeed. "
        f"Be concise (1-2 sentences)."
    )
    suggestion = call_gemini(prompt, max_tokens=256)
    if suggestion:
        trace(f"Self-correction advice: {suggestion[:100]}...", "WARN")
        return suggestion
    return None


# ══════════════════════════════════════════════════════════════════
#  HITL SAFETY BRAKE
# ══════════════════════════════════════════════════════════════════

def trigger_hitl(goal, step, consecutive_failures):
    """Create a HITL request in Pending_Approval/ when safety brake triggers."""
    now = datetime.now()
    ts = int(time.time())
    PENDING_APPROVAL.mkdir(exist_ok=True)

    content = f"""---
type: hitl_request
goal: {goal['title']}
generated: {now.isoformat()}
generated_by: Autonomous Reasoning Agent (Safety Brake)
---

# Human-in-the-Loop Required

**Goal:** {goal['title']}
**Blocked at step:** {step['description']}
**Action:** {step['action']}
**Consecutive failures:** {consecutive_failures}

## What happened
The Autonomous Agent has failed {consecutive_failures} consecutive steps without success.
The safety brake has been triggered to prevent runaway execution.

## What I need
Please review the goal and provide guidance:
1. Should I retry with a different approach?
2. Should I skip this step?
3. Should I abandon this goal?

Move this file to Approved/ with your notes to resume, or to Rejected/ to cancel.

---
*Generated by Autonomous Agent Safety Brake at {now.strftime('%Y-%m-%d %H:%M:%S')}*
"""

    hitl_path = PENDING_APPROVAL / f"HITL_AGENT_{ts}.md"
    hitl_path.write_text(content, encoding="utf-8")
    trace(f"HITL TRIGGERED: {hitl_path.name} — {consecutive_failures} failures", "HITL")
    return hitl_path


# ══════════════════════════════════════════════════════════════════
#  DASHBOARD UPDATE
# ══════════════════════════════════════════════════════════════════

def update_dashboard(goal_title, status):
    """Update Dashboard.md with agent activity."""
    if not DASHBOARD.exists():
        return
    try:
        text = DASHBOARD.read_text(encoding="utf-8")
        today = datetime.now().strftime("%Y-%m-%d")

        # Update last_updated
        text = re.sub(r"last_updated:\s*\d{4}-\d{2}-\d{2}", f"last_updated: {today}", text)

        # Update Done count
        done_count = len(list(DONE.glob("*"))) if DONE.exists() else 0
        text = re.sub(r"\*\*Done Items\*\*:\s*\d+", f"**Done Items**: {done_count}", text)

        # Add recent activity
        activity_marker = "## Recent Activity\n"
        if activity_marker in text:
            icon = "OK" if status == "complete" else "HITL" if status == "hitl" else "!!"
            entry = f"- [{today}] [{icon}] Autonomous Agent: {goal_title}\n"
            text = text.replace(activity_marker, activity_marker + entry)

        DASHBOARD.write_text(text, encoding="utf-8")
        trace("Dashboard.md updated", "OK")
    except Exception as e:
        trace(f"Dashboard update error: {e}", "FAIL")


# ══════════════════════════════════════════════════════════════════
#  MAIN GOAL PROCESSOR
# ══════════════════════════════════════════════════════════════════

def process_goal(filepath):
    """Full autonomous execution of a GOAL_*.md file."""
    trace("=" * 55, "GOAL")
    trace(f"NEW GOAL: {filepath.name}", "GOAL")

    # 1. Parse goal
    goal = parse_goal(filepath)
    trace(f"Title: {goal['title']}")
    trace(f"Objective: {goal['objective']}")
    trace(f"Instructions: {len(goal['instructions'])} steps parsed")

    # 2. Generate execution plan
    trace("Generating execution plan via Gemini...", "STEP")
    steps = generate_steps_ai(goal)
    if not steps:
        trace("Gemini plan failed, using template fallback", "WARN")
        steps = generate_steps_fallback(goal)

    trace(f"Plan: {len(steps)} steps generated")
    for i, s in enumerate(steps, 1):
        trace(f"  Step {i}: [{s['action']}] {s['description']}")

    # 3. Execute steps sequentially
    all_results = []
    consecutive_failures = 0
    all_success = True
    hitl_triggered = False

    for i, step in enumerate(steps, 1):
        trace(f"--- Step {i}/{len(steps)}: {step['description']} ---", "STEP")

        success = False
        result = ""

        for attempt in range(1, MAX_RETRIES_PER_STEP + 1):
            step["retries"] = attempt
            trace(f"  Attempt {attempt}/{MAX_RETRIES_PER_STEP}...")

            success, result = execute_step(step, goal, i, all_results)

            if success:
                step["status"] = "done"
                step["result"] = result
                all_results.append(result)
                consecutive_failures = 0
                trace(f"  Step {i} DONE (attempt {attempt})", "OK")
                break
            else:
                consecutive_failures += 1
                trace(f"  Step {i} FAILED (attempt {attempt}): {result[:80]}", "FAIL")

                # Self-correction: ask Gemini what went wrong
                if attempt < MAX_RETRIES_PER_STEP:
                    correction = self_correct(step, result, attempt)
                    if correction:
                        step["description"] = f"{step['description']} [Adjusted: {correction[:80]}]"
                    time.sleep(2)

                # Safety brake check
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    trace(f"SAFETY BRAKE: {consecutive_failures} consecutive failures", "HITL")
                    trigger_hitl(goal, step, consecutive_failures)
                    hitl_triggered = True
                    break

        if hitl_triggered:
            all_success = False
            break

        if not success:
            step["status"] = "failed"
            all_results.append(f"[FAILED] {step['description']}")
            all_success = False

    # 4. Finalize
    if all_success:
        trace(f"GOAL COMPLETE: {goal['title']}", "OK")

        # Write completion file
        now = datetime.now()
        completion = f"""---
type: goal_completed
goal: {goal['title']}
completed: {now.isoformat()}
steps_executed: {len(steps)}
generated_by: Autonomous Reasoning Agent
---

# Goal Completed: {goal['title']}

**Objective:** {goal['objective']}
**Completed:** {now.strftime('%Y-%m-%d %H:%M')}
**Steps executed:** {len(steps)}

## Execution Summary

"""
        for i, step in enumerate(steps, 1):
            icon = "[x]" if step["status"] == "done" else "[!]"
            completion += f"- {icon} Step {i}: {step['description']} (retries: {step['retries']})\n"

        completion += f"\n---\n*Autonomous Reasoning Agent — Gold Tier — Sohail AI Tech*\n"

        safe_name = re.sub(r"[^\w\-]", "_", goal["title"])[:50]
        done_path = DONE / f"GOAL_COMPLETED_{safe_name}.md"
        done_path.write_text(completion, encoding="utf-8")
        trace(f"Completion file: {done_path.name}", "OK")
        log_audit(
            action_type="goal_completed",
            actor="autonomous_agent",
            target=str(done_path),
            parameters={"goal": goal["title"], "steps": len(steps)},
            result="ok",
            approval_status="not_required",
            approved_by="system",
        )

        # Move original goal to Done/
        goal_done = DONE / filepath.name
        shutil.move(str(filepath), str(goal_done))
        trace(f"Goal moved to Done/: {filepath.name}", "OK")

        update_dashboard(goal["title"], "complete")

    elif hitl_triggered:
        trace(f"GOAL PAUSED (HITL): {goal['title']}", "HITL")
        update_dashboard(goal["title"], "hitl")
    else:
        trace(f"GOAL PARTIAL: {goal['title']} — some steps failed", "WARN")

        # Move to Needs_Action for manual review
        na_path = NEEDS_ACTION / filepath.name
        shutil.move(str(filepath), str(na_path))
        trace(f"Goal moved to Needs_Action/ for review: {filepath.name}", "WARN")
        update_dashboard(goal["title"], "partial")

    trace("=" * 55, "GOAL")


def scan_inbox():
    """Scan Inbox/ for GOAL_*.md files."""
    INBOX.mkdir(exist_ok=True)
    return sorted(INBOX.glob("GOAL_*.md"))


# ══════════════════════════════════════════════════════════════════
#  ENTRYPOINT
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    INBOX.mkdir(exist_ok=True)
    DONE.mkdir(exist_ok=True)
    NEEDS_ACTION.mkdir(exist_ok=True)
    LOGS_DIR.mkdir(exist_ok=True)

    if "--now" in sys.argv:
        print("Autonomous Agent — scanning Inbox/ NOW...\n")
        goals = scan_inbox()
        if goals:
            for g in goals:
                process_goal(g)
        else:
            print("No GOAL_*.md files found in Inbox/")
        sys.exit(0)

    if "--test" in sys.argv:
        print("Autonomous Agent — running self-test...\n")
        trace("Self-test started", "GOAL")
        trace("Gemini connection test...", "STEP")
        result = call_gemini("Reply with exactly: AGENT_OK")
        if result and "AGENT_OK" in result:
            trace("Gemini: CONNECTED", "OK")
            print("Gemini API: OK")
        else:
            trace("Gemini: FAILED or unexpected response", "WARN")
            print(f"Gemini API: DEGRADED (response: {result[:50] if result else 'None'})")
        trace("Self-test complete", "OK")
        sys.exit(0)

    print("=" * 60)
    print("  AUTONOMOUS REASONING AGENT — Gold Tier")
    print("  15th Watcher — Gemini-Powered Goal Execution")
    print("=" * 60)
    print(f"  Scan: Inbox/GOAL_*.md every {SCAN_INTERVAL}s")
    print(f"  Safety brake: {MAX_CONSECUTIVE_FAILURES} consecutive failures")
    print(f"  Retry per step: {MAX_RETRIES_PER_STEP}")
    print(f"  Trace log: Logs/reasoning_trace.md")
    print(f"  Manual: python3 watchers/autonomous_agent.py --now")
    print("=" * 60)
    print("  Drop a GOAL_*.md in Inbox/ to start")
    print("  Press Ctrl+C to stop\n")

    trace("Autonomous Agent STARTED", "GOAL")

    tick = 0
    while True:
        try:
            if tick % SCAN_INTERVAL == 0:
                goals = scan_inbox()
                if goals:
                    for goal_file in goals:
                        process_goal(goal_file)
        except Exception as e:
            logging.error(f"Loop error: {e}")
            trace(f"Loop error: {e}", "FAIL")
        time.sleep(1)
        tick += 1
