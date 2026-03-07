"""
Monday Morning CEO Briefing — Gold Tier AI Employee
Aggregates data from Odoo logs, Social logs, Email logs, and Dashboard
to generate a comprehensive weekly briefing in Obsidian-flavored Markdown.

Schedule: Runs every Monday at 8:00 AM (or on-demand with --now)
Output:   Done/CEO_BRIEFING_YYYY-MM-DD.md
Also:     Updates Dashboard.md with latest briefing date
"""
import json
import re
import logging
from pathlib import Path
from datetime import datetime, timedelta

logging.basicConfig(level=logging.INFO, format='%(asctime)s [CEO] %(message)s')

VAULT = Path(__file__).parent.parent
DONE = VAULT / "Done"
LOGS_DIR = VAULT / "Logs"
DASHBOARD = VAULT / "Dashboard.md"
POST_LOG = VAULT / "post_log.json"
ODOO_LOG = LOGS_DIR / "odoo_log.md"
TWITTER_LOG = LOGS_DIR / "twitter_log.md"
WATCHDOG_LOG = LOGS_DIR / "watchdog_log.md"
BRIEFING_LOG = LOGS_DIR / "ceo_briefings.md"

INTERVAL_HOURS = 168  # Weekly (checked hourly, runs on Monday)


# ══════════════════════════════════════════════════════════════════
#  DATA AGGREGATORS
# ══════════════════════════════════════════════════════════════════

def count_done_items(since: datetime) -> dict:
    """Count files in Done/ created this week by type."""
    counts = {"emails": 0, "drafts": 0, "social": 0, "linkedin": 0,
              "twitter": 0, "odoo": 0, "goals": 0, "reports": 0, "other": 0}

    DONE.mkdir(exist_ok=True)
    for f in DONE.iterdir():
        if not f.is_file():
            continue
        # Use file modification time
        try:
            mtime = datetime.fromtimestamp(f.stat().st_mtime)
        except OSError:
            continue
        if mtime < since:
            continue

        name = f.name.upper()
        if "EMAIL" in name or "DRAFT_REPLY" in name:
            counts["emails"] += 1
        elif "META" in name or "SOCIAL" in name:
            counts["social"] += 1
        elif "LINKEDIN" in name:
            counts["linkedin"] += 1
        elif "TWITTER" in name:
            counts["twitter"] += 1
        elif "ODOO" in name:
            counts["odoo"] += 1
        elif "GOAL" in name:
            counts["goals"] += 1
        elif "REPORT" in name or "SUMMARY" in name:
            counts["reports"] += 1
        else:
            counts["other"] += 1

    counts["total"] = sum(counts.values())
    return counts


def parse_social_log() -> dict:
    """Parse post_log.json for this week's social activity."""
    stats = {"facebook": 0, "instagram": 0, "instagram_carousel": 0}

    if not POST_LOG.exists():
        return stats

    try:
        posts = json.loads(POST_LOG.read_text())
        week_ago = (datetime.now() - timedelta(days=7)).isoformat()
        for p in posts:
            if p.get("timestamp", "") >= week_ago:
                platform = p.get("platform", "").lower()
                if platform in stats:
                    stats[platform] += 1
    except Exception as e:
        logging.warning(f"Error parsing post_log.json: {e}")

    return stats


def parse_odoo_log() -> dict:
    """Parse Odoo log for this week's accounting activity."""
    stats = {"invoices": 0, "journal_entries": 0, "reports": 0, "errors": 0}

    if not ODOO_LOG.exists():
        return stats

    try:
        text = ODOO_LOG.read_text(encoding="utf-8")
        week_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
        for line in text.splitlines():
            if "|" not in line or "---" in line or "Timestamp" in line:
                continue
            parts = [p.strip() for p in line.split("|")]
            if len(parts) < 5:
                continue
            timestamp = parts[1]
            if timestamp < week_ago:
                continue
            skill = parts[3].lower() if len(parts) > 3 else ""
            status = parts[4].lower() if len(parts) > 4 else ""
            if "invoice" in skill:
                stats["invoices"] += 1
            elif "journal" in skill:
                stats["journal_entries"] += 1
            elif "report" in skill or "balance" in skill:
                stats["reports"] += 1
            if "error" in status:
                stats["errors"] += 1
    except Exception as e:
        logging.warning(f"Error parsing odoo_log.md: {e}")

    return stats


def parse_audit_logs() -> dict:
    """Parse JSONL audit logs for this week."""
    stats = {"total_actions": 0, "hitl_pending": 0, "hitl_approved": 0,
             "auto": 0, "errors": 0, "watcher_restarts": 0}

    LOGS_DIR.mkdir(exist_ok=True)
    week_ago = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")

    for logfile in sorted(LOGS_DIR.glob("*.json")):
        if logfile.stem < week_ago:
            continue
        try:
            for line in logfile.read_text().splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                stats["total_actions"] += 1
                approval = record.get("approval_status", "")
                if approval == "hitl_pending":
                    stats["hitl_pending"] += 1
                elif approval == "hitl_approved":
                    stats["hitl_approved"] += 1
                elif approval == "auto":
                    stats["auto"] += 1
                if record.get("result") == "error":
                    stats["errors"] += 1
                if record.get("action_type") == "watcher_restart":
                    stats["watcher_restarts"] += 1
        except Exception as e:
            logging.warning(f"Error parsing {logfile.name}: {e}")

    return stats


def get_dashboard_stats() -> dict:
    """Extract key counters from Dashboard.md."""
    stats = {}
    if not DASHBOARD.exists():
        return stats

    text = DASHBOARD.read_text(encoding="utf-8")
    patterns = {
        "emails_sent": r"Emails Sent\*\*:\s*(\d+)",
        "linkedin_posts": r"LinkedIn Posts Published\*\*:\s*(\d+)",
        "facebook_posts": r"Facebook Posts Published\*\*:\s*(\d+)",
        "instagram_posts": r"Instagram Posts Published\*\*:\s*(\d+)",
        "tweets_posted": r"Tweets Posted\*\*:\s*(\d+)",
        "odoo_tasks": r"Odoo Tasks Completed\*\*:\s*(\d+)",
        "done_items": r"Done Items\*\*:\s*(\d+)",
        "pending_drafts": r"Pending Approval Drafts\*\*:\s*(\d+)",
    }
    for key, pattern in patterns.items():
        match = re.search(pattern, text)
        if match:
            stats[key] = int(match.group(1))

    return stats


# ══════════════════════════════════════════════════════════════════
#  BRIEFING GENERATOR
# ══════════════════════════════════════════════════════════════════

def generate_briefing() -> str:
    """Generate the Monday Morning CEO Briefing."""
    now = datetime.now()
    week_start = now - timedelta(days=7)
    week_num = now.isocalendar()[1]

    logging.info("Aggregating data for CEO Briefing...")

    done_counts = count_done_items(week_start)
    social_stats = parse_social_log()
    odoo_stats = parse_odoo_log()
    audit_stats = parse_audit_logs()
    dash_stats = get_dashboard_stats()

    # Calculate a simple productivity score
    total_actions = done_counts["total"] + audit_stats["total_actions"]
    error_rate = (audit_stats["errors"] / max(total_actions, 1)) * 100
    score = min(100, max(0, int(
        50
        + done_counts["total"] * 2
        + social_stats["facebook"] * 3
        + social_stats["instagram"] * 3
        + odoo_stats["invoices"] * 5
        - audit_stats["errors"] * 10
        - error_rate
    )))

    briefing = f"""---
type: ceo_briefing
generated: {now.isoformat()}
week: {week_num}
period: {week_start.strftime('%Y-%m-%d')} to {now.strftime('%Y-%m-%d')}
score: {score}/100
---

# Monday Morning CEO Briefing

**Week {week_num} | {week_start.strftime('%b %d')} — {now.strftime('%b %d, %Y')}**
**AI Employee Status:** Gold Tier — Fully Operational
**Productivity Score:** {score}/100

---

## Executive Summary

Your AI Employee processed **{done_counts['total']} tasks** this week across email, social media, accounting, and autonomous goal execution. {'Excellent week — all systems green.' if score >= 70 else 'Some issues detected — review the details below.' if score >= 40 else 'Attention needed — multiple errors this week.'}

---

## Communication & Outreach

| Channel | This Week | All-Time |
|---|---|---|
| Emails Processed | {done_counts['emails']} | {dash_stats.get('emails_sent', 'N/A')} |
| LinkedIn Posts | {done_counts['linkedin']} | {dash_stats.get('linkedin_posts', 'N/A')} |
| Facebook Posts | {social_stats['facebook']} | {dash_stats.get('facebook_posts', 'N/A')} |
| Instagram Posts | {social_stats['instagram'] + social_stats['instagram_carousel']} | {dash_stats.get('instagram_posts', 'N/A')} |
| Tweets | {done_counts['twitter']} | {dash_stats.get('tweets_posted', 'N/A')} |

## Accounting & Finance (Odoo)

| Metric | Count |
|---|---|
| Invoices Created | {odoo_stats['invoices']} |
| Journal Entries | {odoo_stats['journal_entries']} |
| Financial Reports | {odoo_stats['reports']} |
| Errors | {odoo_stats['errors']} |

## Autonomous Agent Activity

| Metric | Count |
|---|---|
| Goals Completed | {done_counts['goals']} |
| Reports Generated | {done_counts['reports']} |
| Total Done Items | {done_counts['total']} |

## Security & Compliance

| Metric | Count |
|---|---|
| Total Audited Actions | {audit_stats['total_actions']} |
| HITL Pending | {audit_stats['hitl_pending']} |
| HITL Approved (Human) | {audit_stats['hitl_approved']} |
| Auto-Approved | {audit_stats['auto']} |
| Watcher Restarts | {audit_stats['watcher_restarts']} |
| Errors | {audit_stats['errors']} |

## System Health

- **Pending Approval Queue:** {dash_stats.get('pending_drafts', 'N/A')} drafts waiting
- **Error Rate:** {error_rate:.1f}%
- **Watcher Restarts:** {audit_stats['watcher_restarts']} (auto-recovered by Watchdog)

---

## Recommendations

"""

    # Auto-generate recommendations
    recs = []
    if done_counts["emails"] == 0:
        recs.append("- No emails processed this week — check Gmail Watcher status")
    if social_stats["facebook"] == 0 and social_stats["instagram"] == 0:
        recs.append("- No social media posts — consider scheduling content for engagement")
    if odoo_stats["errors"] > 0:
        recs.append(f"- {odoo_stats['errors']} Odoo errors — review Logs/odoo_log.md")
    if audit_stats["watcher_restarts"] > 3:
        recs.append(f"- {audit_stats['watcher_restarts']} watcher restarts — investigate instability")
    if dash_stats.get("pending_drafts", 0) > 10:
        recs.append(f"- {dash_stats['pending_drafts']} drafts pending — review and approve/reject backlog")
    if not recs:
        recs.append("- All systems nominal — no action required")

    briefing += "\n".join(recs)
    briefing += f"\n\n---\n\n*Generated by AI Employee — Gold Tier — {now.strftime('%Y-%m-%d %H:%M')}*\n"

    return briefing


# ══════════════════════════════════════════════════════════════════
#  OUTPUT & DASHBOARD UPDATE
# ══════════════════════════════════════════════════════════════════

def save_briefing(content: str):
    DONE.mkdir(exist_ok=True)
    now = datetime.now()
    filename = f"CEO_BRIEFING_{now.strftime('%Y-%m-%d')}.md"
    filepath = DONE / filename
    filepath.write_text(content, encoding="utf-8")
    logging.info(f"✅ CEO Briefing saved: {filename} ({len(content)} chars)")

    # Log to briefing history
    LOGS_DIR.mkdir(exist_ok=True)
    if not BRIEFING_LOG.exists():
        BRIEFING_LOG.write_text(
            "# CEO Briefing History\n\n"
            "| Date | Week | Score | File |\n"
            "|---|---|---|---|\n",
            encoding="utf-8",
        )

    week_num = now.isocalendar()[1]
    # Extract score from content
    score_match = re.search(r"score:\s*(\d+)/100", content)
    score = score_match.group(1) if score_match else "?"
    with open(BRIEFING_LOG, "a", encoding="utf-8") as f:
        f.write(f"| {now.strftime('%Y-%m-%d')} | {week_num} | {score}/100 | {filename} |\n")

    # Update Dashboard
    if DASHBOARD.exists():
        text = DASHBOARD.read_text(encoding="utf-8")
        # Update last briefing line
        text = re.sub(
            r"Last Weekly Briefing\*\*:.*",
            f"Last Weekly Briefing**: {now.strftime('%Y-%m-%d')} (Week {week_num}, Score: {score}/100)",
            text,
        )
        DASHBOARD.write_text(text, encoding="utf-8")
        logging.info("Dashboard updated with briefing date")

    return filepath


# ══════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import sys

    if "--now" in sys.argv:
        content = generate_briefing()
        path = save_briefing(content)
        print(f"✅ CEO Briefing generated: {path}")
        sys.exit()

    print("🚀 CEO Briefing Service STARTED — Generates Monday morning briefing")
    print("   On-demand: python3 watchers/ceo_briefing.py --now")
    print("   Press Ctrl+C to stop")

    import time
    while True:
        try:
            now = datetime.now()
            # Run on Monday between 7:50 AM and 8:10 AM
            if now.weekday() == 0 and 7 <= now.hour <= 8 and now.minute < 15:
                # Check if we already generated today
                today_file = DONE / f"CEO_BRIEFING_{now.strftime('%Y-%m-%d')}.md"
                if not today_file.exists():
                    content = generate_briefing()
                    save_briefing(content)
        except Exception as e:
            logging.error(f"Briefing error: {e}")
        time.sleep(3600)  # Check every hour
