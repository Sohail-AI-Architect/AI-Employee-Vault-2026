"""
Daily Report Generator for AI Employee Vault.
Runs at 6:00 PM daily (or --now) to generate activity summary.
Collects data from Done/, Pending_Approval/, post_log.json, wa_log.json,
and Logs/ai_engine_log.md, then generates a markdown report in Reports/.
"""
import os
import sys
import json
import time
import re
import logging
from datetime import datetime, date
from pathlib import Path

import schedule

VAULT = os.path.dirname(os.path.abspath(__file__))
DONE_DIR = os.path.join(VAULT, "Done")
PENDING_DIR = os.path.join(VAULT, "Pending_Approval")
REPORTS_DIR = os.path.join(VAULT, "Reports")
POST_LOG = os.path.join(VAULT, "post_log.json")
WA_LOG = os.path.join(VAULT, "wa_log.json")
AI_LOG = os.path.join(VAULT, "Logs", "ai_engine_log.md")
DASHBOARD = os.path.join(VAULT, "Dashboard.md")

DAILY_REPORT_TIME = "18:00"

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')

# Prefix categories for Done/ files
DONE_PREFIXES = {
    "DRAFT_REPLY_": "Email Replies",
    "DRAFT_LINKEDIN_": "LinkedIn Posts",
    "DRAFT_META_": "Meta (FB/IG) Posts",
    "DRAFT_WHATSAPP_": "WhatsApp Messages",
    "DRAFT_WA_": "WhatsApp Messages",
    "DRAFT_TWITTER_": "Twitter Posts",
    "DRAFT_CALENDAR_": "Calendar Drafts",
    "CALENDAR_CREATED_": "Calendar Events",
    "CALENDAR_CHECK_": "Calendar Checks",
    "TASK_": "Tasks",
    "PLAN_": "Plans",
    "ODOO_RESULT_": "Odoo Results",
    "API_STATUS_": "API Status",
}


def collect_today_done(today_str):
    """Count files in Done/ modified today, grouped by prefix."""
    counts = {}
    total = 0
    if not os.path.isdir(DONE_DIR):
        return counts, total

    for fname in os.listdir(DONE_DIR):
        fpath = os.path.join(DONE_DIR, fname)
        if not os.path.isfile(fpath):
            continue
        mtime = datetime.fromtimestamp(os.path.getmtime(fpath))
        if mtime.strftime("%Y-%m-%d") != today_str:
            continue

        total += 1
        matched = False
        for prefix, label in DONE_PREFIXES.items():
            if fname.startswith(prefix):
                counts[label] = counts.get(label, 0) + 1
                matched = True
                break
        if not matched:
            counts["Other"] = counts.get("Other", 0) + 1

    return counts, total


def collect_pending_backlog():
    """Count files in Pending_Approval/, grouped by type."""
    counts = {}
    total = 0
    oldest_name = None
    oldest_time = None

    if not os.path.isdir(PENDING_DIR):
        return counts, total, oldest_name

    for fname in os.listdir(PENDING_DIR):
        fpath = os.path.join(PENDING_DIR, fname)
        if not os.path.isfile(fpath):
            continue

        total += 1
        mtime = os.path.getmtime(fpath)
        if oldest_time is None or mtime < oldest_time:
            oldest_time = mtime
            oldest_name = fname

        matched = False
        for prefix, label in DONE_PREFIXES.items():
            if fname.startswith(prefix):
                counts[label] = counts.get(label, 0) + 1
                matched = True
                break
        if not matched:
            counts["Other"] = counts.get("Other", 0) + 1

    return counts, total, oldest_name


def collect_today_posts(today_str):
    """Count posts published today from post_log.json."""
    fb_count = 0
    ig_count = 0
    if not os.path.isfile(POST_LOG):
        return fb_count, ig_count

    try:
        with open(POST_LOG, "r") as f:
            posts = json.load(f)
    except (json.JSONDecodeError, IOError):
        return fb_count, ig_count

    for post in posts:
        ts = post.get("timestamp", "")
        if not ts.startswith(today_str):
            continue
        platform = post.get("platform", post.get("type", "")).lower()
        if platform in ("instagram", "ig"):
            ig_count += 1
        else:
            fb_count += 1

    return fb_count, ig_count


def collect_today_wa(today_str):
    """Count WhatsApp messages today from wa_log.json."""
    sent = 0
    received = 0
    contacts = set()

    if not os.path.isfile(WA_LOG):
        return sent, received, contacts

    try:
        with open(WA_LOG, "r") as f:
            messages = json.load(f)
    except (json.JSONDecodeError, IOError):
        return sent, received, contacts

    for msg in messages:
        ts = msg.get("timestamp", "")
        if not ts.startswith(today_str):
            continue
        event = msg.get("event", "").lower()
        phone = msg.get("phone", "")
        if phone:
            contacts.add(phone)
        if event == "sent":
            sent += 1
        elif event == "received":
            received += 1

    return sent, received, contacts


def collect_today_ai_usage(today_str):
    """Parse Logs/ai_engine_log.md for today's AI calls."""
    calls_by_platform = {}
    ok_count = 0
    error_count = 0

    if not os.path.isfile(AI_LOG):
        return calls_by_platform, ok_count, error_count

    try:
        with open(AI_LOG, "r") as f:
            lines = f.readlines()
    except IOError:
        return calls_by_platform, ok_count, error_count

    for line in lines:
        line = line.strip()
        if not line.startswith("|"):
            continue
        parts = [p.strip() for p in line.split("|")]
        # Expected: ['', timestamp, platform, prompt, status, detail, '']
        if len(parts) < 6:
            continue
        timestamp = parts[1]
        if not timestamp.startswith(today_str):
            continue
        platform = parts[2]
        status = parts[4].upper()

        # Skip header rows
        if platform.lower() in ("platform", "---", ""):
            continue

        calls_by_platform[platform] = calls_by_platform.get(platform, 0) + 1
        if status == "OK":
            ok_count += 1
        elif "ERROR" in status:
            error_count += 1

    return calls_by_platform, ok_count, error_count


def calculate_activity_score(done_total, post_total, wa_total, ai_calls, calendar_events, ai_errors):
    """Calculate 0-100 activity score."""
    score = 0
    score += min(done_total * 5, 30)
    score += min(post_total * 10, 20)
    score += min(wa_total * 5, 15)
    score += min(ai_calls * 3, 15)
    score += min(calendar_events * 10, 10)
    if ai_errors == 0:
        score += 10
    score = min(score, 100)

    if score >= 80:
        label = "Excellent"
    elif score >= 60:
        label = "Strong"
    elif score >= 40:
        label = "Moderate"
    elif score >= 20:
        label = "Low"
    else:
        label = "Idle"

    return score, label


def generate_report():
    """Generate the daily report markdown."""
    today = date.today()
    today_str = today.strftime("%Y-%m-%d")
    now = datetime.now()

    # Collect data
    done_counts, done_total = collect_today_done(today_str)
    pending_counts, pending_total, oldest_pending = collect_pending_backlog()
    fb_posts, ig_posts = collect_today_posts(today_str)
    wa_sent, wa_received, wa_contacts = collect_today_wa(today_str)
    ai_by_platform, ai_ok, ai_errors = collect_today_ai_usage(today_str)

    post_total = fb_posts + ig_posts
    wa_total = wa_sent + wa_received
    ai_calls = ai_ok + ai_errors
    calendar_events = done_counts.get("Calendar Events", 0)

    score, label = calculate_activity_score(
        done_total, post_total, wa_total, ai_calls, calendar_events, ai_errors
    )

    # Build report
    lines = []
    lines.append("---")
    lines.append(f"type: daily_report")
    lines.append(f"date: {today_str}")
    lines.append(f"generated: {now.isoformat()}")
    lines.append(f"score: {score}")
    lines.append(f"health: {label}")
    lines.append("---")
    lines.append("")
    lines.append(f"# Daily Activity Report — {today.strftime('%A, %B %d, %Y')}")
    lines.append("")
    lines.append(f"**Activity Score:** {score}/100 ({label})")
    lines.append("")

    # Section 1: Today's Completed Items
    lines.append("## Today's Completed Items")
    lines.append("")
    if done_counts:
        lines.append("| Type | Count |")
        lines.append("|---|---|")
        for dtype, count in sorted(done_counts.items(), key=lambda x: -x[1]):
            lines.append(f"| {dtype} | {count} |")
        lines.append("")
        lines.append(f"**Total:** {done_total} items completed today")
    else:
        lines.append("No items completed today.")
    lines.append("")

    # Section 2: Pending Approval Backlog
    lines.append("## Pending Approval Backlog")
    lines.append("")
    lines.append(f"**Total pending:** {pending_total}")
    if pending_counts:
        lines.append("")
        lines.append("| Type | Count |")
        lines.append("|---|---|")
        for ptype, count in sorted(pending_counts.items(), key=lambda x: -x[1]):
            lines.append(f"| {ptype} | {count} |")
    if oldest_pending:
        lines.append("")
        lines.append(f"**Oldest item:** {oldest_pending}")
    if pending_total > 10:
        lines.append("")
        lines.append(f"**Warning:** Backlog exceeds 10 items — review recommended")
    lines.append("")

    # Section 3: Social Media Activity
    lines.append("## Social Media Activity")
    lines.append("")
    if post_total > 0:
        lines.append(f"- **Facebook posts:** {fb_posts}")
        lines.append(f"- **Instagram posts:** {ig_posts}")
        lines.append(f"- **Total published:** {post_total}")
    else:
        lines.append("No social media posts published today.")
    lines.append("")

    # Section 4: WhatsApp Activity
    lines.append("## WhatsApp Activity")
    lines.append("")
    if wa_total > 0:
        lines.append(f"- **Messages sent:** {wa_sent}")
        lines.append(f"- **Messages received:** {wa_received}")
        lines.append(f"- **Unique contacts:** {len(wa_contacts)}")
    else:
        lines.append("No WhatsApp activity today.")
    lines.append("")

    # Section 5: AI Engine Usage
    lines.append("## AI Engine Usage")
    lines.append("")
    if ai_calls > 0:
        lines.append("| Platform | Calls |")
        lines.append("|---|---|")
        for platform, count in sorted(ai_by_platform.items(), key=lambda x: -x[1]):
            lines.append(f"| {platform} | {count} |")
        lines.append("")
        lines.append(f"- **Total calls:** {ai_calls}")
        lines.append(f"- **Successful:** {ai_ok}")
        lines.append(f"- **Errors:** {ai_errors}")
    else:
        lines.append("No AI engine calls today.")
    lines.append("")

    # Section 6: Health Summary
    lines.append("## Health Summary")
    lines.append("")
    lines.append(f"- **Activity Score:** {score}/100")
    lines.append(f"- **Health Label:** {label}")
    lines.append(f"- **Done today:** {done_total}")
    lines.append(f"- **Posts today:** {post_total}")
    lines.append(f"- **WhatsApp today:** {wa_total}")
    lines.append(f"- **AI calls today:** {ai_calls}")
    lines.append(f"- **AI errors:** {ai_errors}")
    if pending_total > 10:
        lines.append(f"- **Backlog warning:** {pending_total} items pending approval")
    lines.append("")
    lines.append(f"---")
    lines.append(f"*Generated by Daily Report Generator at {now.strftime('%Y-%m-%d %H:%M:%S')}*")

    return "\n".join(lines), score, label, done_total, today_str


def update_dashboard(score, label, done_total, today_str):
    """Update Dashboard.md with report summary."""
    if not os.path.isfile(DASHBOARD):
        logging.warning("Dashboard.md not found — skipping update")
        return

    with open(DASHBOARD, "r") as f:
        content = f.read()

    # Update last_updated in frontmatter
    content = re.sub(
        r"last_updated: \d{4}-\d{2}-\d{2}",
        f"last_updated: {today_str}",
        content
    )

    # Add/update Last Daily Report line in Quick Status
    report_line = f"**Last Daily Report**: {today_str} — Score: {score}/100 ({label})"
    if "**Last Daily Report**:" in content:
        content = re.sub(
            r"\*\*Last Daily Report\*\*:.*",
            report_line,
            content
        )
    else:
        # Insert after the Daily Auto-Post line
        content = content.replace(
            "- **Daily Auto-Post**:",
            f"- **Daily Auto-Post**:",
            1
        )
        content = re.sub(
            r"(- \*\*Daily Auto-Post\*\*:.*\n)",
            rf"\1- {report_line}\n",
            content
        )

    # Update Done Items counter
    content = re.sub(
        r"\*\*Done Items\*\*: \d+",
        f"**Done Items**: {done_total}",
        content
    )

    # Add Recent Activity entry (after ## Recent Activity line)
    activity_entry = f"- [{today_str}] Daily Report generated — Score: {score}/100 ({label})"
    content = content.replace(
        "## Recent Activity\n",
        f"## Recent Activity\n{activity_entry}\n",
        1
    )

    with open(DASHBOARD, "w") as f:
        f.write(content)

    logging.info(f"Dashboard.md updated with daily report summary")


def run_daily_report():
    """Main report generation routine."""
    logging.info("Starting daily report generation...")

    os.makedirs(REPORTS_DIR, exist_ok=True)

    report_content, score, label, done_total, today_str = generate_report()

    # Count total Done items (all time) for dashboard
    total_done = 0
    if os.path.isdir(DONE_DIR):
        total_done = len([f for f in os.listdir(DONE_DIR) if os.path.isfile(os.path.join(DONE_DIR, f))])

    report_path = os.path.join(REPORTS_DIR, f"daily_report_{today_str}.md")
    with open(report_path, "w") as f:
        f.write(report_content)

    logging.info(f"Report saved to {report_path}")
    logging.info(f"Score: {score}/100 ({label}) | Done today: {done_total}")

    update_dashboard(score, label, total_done, today_str)

    logging.info("Daily report generation complete.")


if __name__ == "__main__":
    if "--now" in sys.argv:
        print(f"Running daily report NOW...")
        run_daily_report()
        print(f"Done. Check Reports/ for today's report.")
        sys.exit(0)

    schedule.every().day.at(DAILY_REPORT_TIME).do(run_daily_report)

    print(f"Daily Report Generator STARTED")
    print(f"   Report generates every day at {DAILY_REPORT_TIME}")
    print(f"   Next run: {schedule.next_run()}")
    print(f"   Press Ctrl+C to stop")

    while True:
        schedule.run_pending()
        time.sleep(30)
