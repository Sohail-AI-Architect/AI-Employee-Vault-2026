"""
Weekly CEO Briefing — Gold Tier AI Employee
Runs every Sunday at 9:00 PM automatically.

Aggregates daily reports from the past 7 days into a high-level
Executive Summary. Uses Gemini AI for CEO-level insights.

Jobs:
  1. Collect daily reports from Reports/daily_report_*.md (past 7 days)
  2. Aggregate metrics from Done/, post_log.json, wa_log.json, Pending_Approval/
  3. Call Gemini API for executive summary + strategic outlook
  4. Generate briefing → Reports/Weekly_Briefings/Briefing_YYYY_Week_WW.md
  5. Update Dashboard.md with last briefing date

Also supports: python3 watchers/weekly_ceo_briefing.py --now
"""
import os
import sys
import re
import json
import time
import logging
from pathlib import Path
from datetime import datetime, timedelta, date
from collections import Counter

logging.basicConfig(level=logging.INFO, format='%(asctime)s [CEO] %(message)s')

VAULT = Path(__file__).parent.parent
DONE = VAULT / "Done"
NEEDS_ACTION = VAULT / "Needs_Action"
PENDING_APPROVAL = VAULT / "Pending_Approval"
REPORTS_DIR = VAULT / "Reports"
BRIEFINGS_DIR = REPORTS_DIR / "Weekly_Briefings"
DASHBOARD = VAULT / "Dashboard.md"
POST_LOG = VAULT / "post_log.json"
WA_LOG = VAULT / "wa_log.json"
AI_LOG = VAULT / "Logs" / "ai_engine_log.md"

BRIEFING_HOUR = 21   # 9:00 PM
BRIEFING_DAY = 6     # Sunday (0=Mon, 6=Sun)

# Done/ file prefix categories
DONE_PREFIXES = {
    "DRAFT_REPLY_": "email_replies",
    "DRAFT_LINKEDIN_": "linkedin_posts",
    "DRAFT_META_": "meta_posts",
    "DRAFT_WHATSAPP_": "whatsapp_messages",
    "DRAFT_WA_": "whatsapp_messages",
    "DRAFT_TWITTER_": "twitter_posts",
    "DRAFT_CALENDAR_": "calendar_drafts",
    "CALENDAR_CREATED_": "calendar_events",
    "CALENDAR_CHECK_": "calendar_checks",
    "TASK_": "tasks",
    "PLAN_": "plans",
    "ODOO_RESULT_": "odoo_results",
    "API_STATUS_": "api_status",
}


# ══════════════════════════════════════════════════════════════════
#  DATA COLLECTION
# ══════════════════════════════════════════════════════════════════

def get_week_dates():
    """Return list of date strings for the past 7 days (including today)."""
    today = date.today()
    return [(today - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]


def parse_daily_reports(week_dates):
    """Read daily report files from Reports/ and extract scores + health labels."""
    reports = []
    for d in week_dates:
        report_path = REPORTS_DIR / f"daily_report_{d}.md"
        if not report_path.exists():
            continue
        try:
            text = report_path.read_text(encoding="utf-8")
            score_m = re.search(r"^score:\s*(\d+)", text, re.MULTILINE)
            health_m = re.search(r"^health:\s*(\w+)", text, re.MULTILINE)
            done_m = re.search(r"\*\*Total:\*\*\s*(\d+)\s*items completed", text)

            reports.append({
                "date": d,
                "score": int(score_m.group(1)) if score_m else 0,
                "health": health_m.group(1) if health_m else "Unknown",
                "done_today": int(done_m.group(1)) if done_m else 0,
            })
        except Exception as e:
            logging.warning(f"Failed to parse {report_path.name}: {e}")
    return reports


def collect_week_done(week_dates):
    """Count Done/ files modified in the past 7 days, grouped by type."""
    counts = Counter()
    total = 0
    if not DONE.exists():
        return dict(counts), total

    date_set = set(week_dates)
    for f in DONE.iterdir():
        if not f.is_file():
            continue
        mtime_str = datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d")
        if mtime_str not in date_set:
            continue
        total += 1
        matched = False
        for prefix, label in DONE_PREFIXES.items():
            if f.name.startswith(prefix):
                counts[label] += 1
                matched = True
                break
        if not matched:
            counts["other"] += 1

    return dict(counts), total


def collect_week_posts(week_dates):
    """Count social media posts from post_log.json in the past 7 days."""
    fb = 0
    ig = 0
    if not POST_LOG.exists():
        return fb, ig
    try:
        posts = json.loads(POST_LOG.read_text())
        date_set = set(week_dates)
        for p in posts:
            ts = p.get("timestamp", "")[:10]
            if ts not in date_set:
                continue
            platform = p.get("platform", p.get("type", "")).lower()
            if platform in ("instagram", "ig", "instagram_carousel"):
                ig += 1
            else:
                fb += 1
    except Exception:
        pass
    return fb, ig


def collect_week_wa(week_dates):
    """Count WhatsApp messages from wa_log.json in the past 7 days."""
    sent = 0
    received = 0
    contacts = set()
    if not WA_LOG.exists():
        return sent, received, contacts
    try:
        messages = json.loads(WA_LOG.read_text())
        date_set = set(week_dates)
        for msg in messages:
            ts = msg.get("timestamp", "")[:10]
            if ts not in date_set:
                continue
            event = msg.get("event", "").lower()
            phone = msg.get("phone", "")
            if phone:
                contacts.add(phone)
            if event == "sent":
                sent += 1
            elif event == "received":
                received += 1
    except Exception:
        pass
    return sent, received, contacts


def collect_week_ai_usage(week_dates):
    """Parse ai_engine_log.md for AI calls in the past 7 days."""
    calls_by_platform = Counter()
    ok_count = 0
    error_count = 0
    if not AI_LOG.exists():
        return dict(calls_by_platform), ok_count, error_count
    try:
        date_set = set(week_dates)
        for line in AI_LOG.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line.startswith("|"):
                continue
            parts = [p.strip() for p in line.split("|")]
            if len(parts) < 6:
                continue
            timestamp = parts[1]
            ts_date = timestamp[:10]
            if ts_date not in date_set:
                continue
            platform = parts[2]
            status = parts[4].upper()
            if platform.lower() in ("platform", "---", ""):
                continue
            calls_by_platform[platform] += 1
            if status == "OK":
                ok_count += 1
            elif "ERROR" in status:
                error_count += 1
    except Exception:
        pass
    return dict(calls_by_platform), ok_count, error_count


def collect_pending_backlog_health():
    """Analyze Pending_Approval/ for stale items (>3 days old)."""
    total = 0
    stale_items = []
    counts_by_type = Counter()
    now = time.time()
    three_days_ago = now - (3 * 86400)

    if not PENDING_APPROVAL.exists():
        return total, [], dict(counts_by_type)

    for f in PENDING_APPROVAL.iterdir():
        if not f.is_file():
            continue
        total += 1
        mtime = f.stat().st_mtime
        age_days = (now - mtime) / 86400

        # Categorize
        matched = False
        for prefix, label in DONE_PREFIXES.items():
            if f.name.startswith(prefix):
                counts_by_type[label] += 1
                matched = True
                break
        if not matched:
            counts_by_type["other"] += 1

        if mtime < three_days_ago:
            stale_items.append({
                "name": f.name,
                "age_days": round(age_days, 1),
            })

    stale_items.sort(key=lambda x: -x["age_days"])
    return total, stale_items, dict(counts_by_type)


def collect_dashboard_stats():
    """Extract key counters from Dashboard.md."""
    stats = {}
    if not DASHBOARD.exists():
        return stats
    try:
        text = DASHBOARD.read_text(encoding="utf-8")
        patterns = {
            "emails_sent": r"\*\*Emails Sent\*\*:\s*(\d+)",
            "linkedin_published": r"\*\*LinkedIn Posts Published\*\*:\s*(\d+)",
            "facebook_published": r"\*\*Facebook Posts Published\*\*:\s*(\d+)",
            "instagram_published": r"\*\*Instagram Posts Published\*\*:\s*(\d+)",
            "whatsapp_received": r"\*\*WhatsApp Messages Received\*\*:\s*(\d+)",
            "whatsapp_sent": r"\*\*WhatsApp Messages Sent\*\*:\s*(\d+)",
            "ralph_tasks": r"\*\*Ralph Tasks Completed\*\*:\s*(\d+)",
            "odoo_tasks": r"\*\*Odoo Tasks Completed\*\*:\s*(\d+)",
            "done_items": r"\*\*Done Items\*\*:\s*(\d+)",
        }
        for key, pat in patterns.items():
            m = re.search(pat, text)
            stats[key] = int(m.group(1)) if m else 0
    except Exception:
        pass
    return stats


# ══════════════════════════════════════════════════════════════════
#  GEMINI AI INTEGRATION
# ══════════════════════════════════════════════════════════════════

def call_gemini_for_briefing(prompt):
    """Call Gemini API for CEO-level insight generation. Returns text or None."""
    config_path = VAULT / "gemini_config.json"
    if not config_path.exists():
        logging.warning("gemini_config.json not found — using template fallback")
        return None
    try:
        config = json.loads(config_path.read_text())
        if not config.get("enabled") or not config.get("api_key"):
            return None

        api_key = config["api_key"]
        model = config.get("model", "gemini-2.5-flash")
        base_url = "https://generativelanguage.googleapis.com/v1beta/models"
        url = f"{base_url}/{model}:generateContent?key={api_key}"

        system = (
            "You are the executive AI advisor for Sohail AI Tech. "
            "Write in a professional, concise, CEO-briefing tone. "
            "Use bullet points. Be data-driven and actionable. "
            "Never use markdown headers — just plain paragraphs and bullet points."
        )

        payload = {
            "contents": [{"parts": [{"text": f"{system}\n\n{prompt}"}]}],
            "generationConfig": {
                "temperature": 0.5,
                "maxOutputTokens": 1024,
            },
        }

        import requests
        resp = requests.post(url, json=payload, timeout=30)
        if resp.status_code != 200:
            logging.error(f"Gemini API error {resp.status_code}: {resp.text[:200]}")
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


def generate_executive_summary_ai(metrics):
    """Use Gemini to write a 3-sentence executive overview."""
    prompt = (
        f"Write exactly 3 sentences summarizing this week's AI Employee productivity for the CEO.\n\n"
        f"Data:\n"
        f"- Average daily activity score: {metrics['avg_score']}/100\n"
        f"- Total items completed: {metrics['total_done_week']}\n"
        f"- Emails handled: {metrics['emails_handled']}\n"
        f"- Social media posts: {metrics['total_posts']}\n"
        f"- WhatsApp messages: {metrics['wa_total']}\n"
        f"- Calendar events created: {metrics['calendar_events']}\n"
        f"- AI engine calls: {metrics['ai_calls']} (errors: {metrics['ai_errors']})\n"
        f"- Pending backlog: {metrics['pending_total']} items ({metrics['stale_count']} stale >3 days)\n"
        f"- Hours saved estimate: {metrics['hours_saved']:.1f}h\n\n"
        f"Be specific with numbers. Mention the strongest area and any concern."
    )
    return call_gemini_for_briefing(prompt)


def generate_strategic_outlook_ai(metrics):
    """Use Gemini to identify top 3 priorities for next week."""
    prompt = (
        f"Based on this week's AI Employee data, list exactly 3 strategic priorities "
        f"for the upcoming week. Number them 1-3.\n\n"
        f"Data:\n"
        f"- Emails handled this week: {metrics['emails_handled']}\n"
        f"- Social posts (FB: {metrics['fb_posts']}, IG: {metrics['ig_posts']})\n"
        f"- WhatsApp sent: {metrics['wa_sent']}, received: {metrics['wa_received']}\n"
        f"- Calendar events: {metrics['calendar_events']}\n"
        f"- Pending approval backlog: {metrics['pending_total']} items\n"
        f"- Stale items (>3 days): {metrics['stale_count']}\n"
        f"- AI engine errors: {metrics['ai_errors']}\n"
        f"- Odoo tasks completed: {metrics['odoo_tasks']}\n"
        f"- Days with reports: {metrics['days_with_reports']}/7\n\n"
        f"Focus on actionable items: backlog reduction, content scheduling, "
        f"client follow-ups, and system improvements."
    )
    return call_gemini_for_briefing(prompt)


# ══════════════════════════════════════════════════════════════════
#  REPORT GENERATION
# ══════════════════════════════════════════════════════════════════

def build_briefing():
    """Collect all data, call Gemini, and build the full briefing markdown."""
    now = datetime.now()
    today = date.today()
    today_str = today.strftime("%Y-%m-%d")
    week_num = today.isocalendar()[1]
    year = today.year
    week_dates = get_week_dates()
    week_start = week_dates[-1]
    week_end = week_dates[0]

    logging.info(f"Collecting data for week {week_start} to {week_end}...")

    # Collect all data
    daily_reports = parse_daily_reports(week_dates)
    done_counts, done_total = collect_week_done(week_dates)
    fb_posts, ig_posts = collect_week_posts(week_dates)
    wa_sent, wa_received, wa_contacts = collect_week_wa(week_dates)
    ai_by_platform, ai_ok, ai_errors = collect_week_ai_usage(week_dates)
    pending_total, stale_items, pending_by_type = collect_pending_backlog_health()
    dash_stats = collect_dashboard_stats()

    # Derived metrics
    emails_handled = done_counts.get("email_replies", 0)
    calendar_events = done_counts.get("calendar_events", 0)
    total_posts = fb_posts + ig_posts
    wa_total = wa_sent + wa_received
    ai_calls = ai_ok + ai_errors

    # Activity score average from daily reports
    scores = [r["score"] for r in daily_reports]
    avg_score = round(sum(scores) / len(scores), 1) if scores else 0
    days_with_reports = len(daily_reports)

    # Efficiency: 15 min per email, 30 min per calendar event
    hours_saved = (emails_handled * 15 + calendar_events * 30) / 60.0

    metrics = {
        "avg_score": avg_score,
        "total_done_week": done_total,
        "emails_handled": emails_handled,
        "total_posts": total_posts,
        "fb_posts": fb_posts,
        "ig_posts": ig_posts,
        "wa_sent": wa_sent,
        "wa_received": wa_received,
        "wa_total": wa_total,
        "calendar_events": calendar_events,
        "ai_calls": ai_calls,
        "ai_errors": ai_errors,
        "pending_total": pending_total,
        "stale_count": len(stale_items),
        "hours_saved": hours_saved,
        "odoo_tasks": dash_stats.get("odoo_tasks", 0),
        "days_with_reports": days_with_reports,
    }

    # Call Gemini for AI-powered sections
    logging.info("Calling Gemini for executive summary...")
    exec_summary_ai = generate_executive_summary_ai(metrics)
    logging.info("Calling Gemini for strategic outlook...")
    strategic_outlook_ai = generate_strategic_outlook_ai(metrics)

    # Fallbacks if Gemini is unavailable
    if not exec_summary_ai:
        if avg_score >= 60:
            exec_summary_ai = (
                f"This week saw strong productivity with an average activity score of {avg_score}/100 "
                f"across {days_with_reports} reporting days. "
                f"The team completed {done_total} items, handled {emails_handled} emails, "
                f"and published {total_posts} social media posts. "
                f"The pending backlog stands at {pending_total} items "
                f"{'with ' + str(len(stale_items)) + ' stale items requiring attention' if stale_items else 'and is under control'}."
            )
        else:
            exec_summary_ai = (
                f"This week's average activity score was {avg_score}/100 across {days_with_reports} "
                f"reporting days, indicating room for improvement. "
                f"{done_total} items were completed and {emails_handled} emails handled. "
                f"Consider increasing scheduled content and reviewing the {pending_total}-item backlog."
            )

    if not strategic_outlook_ai:
        priorities = []
        if len(stale_items) > 0:
            priorities.append(f"1. Clear the {len(stale_items)} stale items in Pending_Approval/ (oldest: {stale_items[0]['age_days']} days)")
        else:
            priorities.append("1. Maintain clean backlog — all items are current")
        if total_posts < 5:
            priorities.append("2. Increase social media posting frequency (target: 5+ posts/week across platforms)")
        else:
            priorities.append("2. Continue strong social media cadence and explore new content formats")
        if ai_errors > 0:
            priorities.append(f"3. Investigate {ai_errors} AI engine errors from this week to improve reliability")
        else:
            priorities.append("3. Expand AI automation to additional workflows (CRM, analytics)")
        strategic_outlook_ai = "\n".join(priorities)

    # ── Build the briefing markdown ──

    # Score trend from daily reports
    score_trend_rows = ""
    for r in sorted(daily_reports, key=lambda x: x["date"]):
        score_trend_rows += f"| {r['date']} | {r['score']}/100 | {r['health']} | {r['done_today']} |\n"
    if not score_trend_rows:
        score_trend_rows = "| (no daily reports found) | — | — | — |\n"

    # Stale items table
    stale_rows = ""
    for item in stale_items[:10]:
        stale_rows += f"| {item['name'][:60]} | {item['age_days']} days |\n"

    # Pending by type table
    pending_type_rows = ""
    for ptype, count in sorted(pending_by_type.items(), key=lambda x: -x[1]):
        label = ptype.replace("_", " ").title()
        pending_type_rows += f"| {label} | {count} |\n"

    # AI usage table
    ai_rows = ""
    for platform, count in sorted(ai_by_platform.items(), key=lambda x: -x[1]):
        ai_rows += f"| {platform} | {count} |\n"

    briefing = f"""---
type: weekly_ceo_briefing
week: {week_start} to {week_end}
week_number: {week_num}
generated: {now.isoformat()}
generated_by: Weekly CEO Briefing (Gemini-Enhanced)
avg_score: {avg_score}
---

# Weekly CEO Briefing — Week {week_num}, {year}

**Period:** {week_start} to {week_end}
**Generated:** {now.strftime('%A, %B %d, %Y at %H:%M')}
**Average Activity Score:** {avg_score}/100

---

## 1. Executive Summary

{exec_summary_ai}

---

## 2. Performance Metrics

### Daily Score Trend

| Date | Score | Health | Items Done |
|---|---|---|---|
{score_trend_rows}
**Average Score:** {avg_score}/100
**Days with Reports:** {days_with_reports}/7

### Weekly Totals

| Metric | This Week |
|---|---|
| Items Completed | {done_total} |
| Emails Handled | {emails_handled} |
| Social Media Posts | {total_posts} (FB: {fb_posts}, IG: {ig_posts}) |
| WhatsApp Messages | {wa_total} (Sent: {wa_sent}, Received: {wa_received}) |
| WhatsApp Contacts | {len(wa_contacts)} |
| Calendar Events Created | {calendar_events} |
| AI Engine Calls | {ai_calls} (OK: {ai_ok}, Errors: {ai_errors}) |
| Odoo Tasks | {dash_stats.get('odoo_tasks', 0)} |

---

## 3. Efficiency Wins

**Estimated Hours Saved:** {hours_saved:.1f} hours

| Task Type | Count | Time Saved (per item) | Total Saved |
|---|---|---|---|
| Email Replies | {emails_handled} | 15 min | {emails_handled * 15} min |
| Calendar Events | {calendar_events} | 30 min | {calendar_events * 30} min |
| **Total** | **{emails_handled + calendar_events}** | | **{hours_saved:.1f} hours** |

---

## 4. Backlog Health

**Total Pending:** {pending_total} items
**Stale Items (>3 days):** {len(stale_items)}

"""
    if pending_type_rows:
        briefing += f"""### Pending by Type

| Type | Count |
|---|---|
{pending_type_rows}
"""

    if stale_items:
        briefing += f"""### Stale Items Alert

| Item | Age |
|---|---|
{stale_rows}
**Action Required:** These items have been waiting more than 3 days for approval. Review and clear them to prevent pipeline congestion.

"""
    else:
        briefing += "No stale items — all pending items are less than 3 days old.\n\n"

    briefing += f"""---

## 5. Strategic Outlook — Next Week Priorities

{strategic_outlook_ai}

---

### AI Engine Usage This Week

| Platform | Calls |
|---|---|
{ai_rows if ai_rows else '| (no AI calls) | - |' + chr(10)}
**Total:** {ai_calls} calls | **Success Rate:** {round(ai_ok / ai_calls * 100, 1) if ai_calls > 0 else 100}%

---

*Generated by Weekly CEO Briefing (Gemini-Enhanced) at {now.strftime('%Y-%m-%d %H:%M:%S')}*
*AI Employee — Gold Tier — Sohail AI Tech*
"""

    return briefing, avg_score, week_num, year, today_str, hours_saved


# ══════════════════════════════════════════════════════════════════
#  DASHBOARD UPDATE
# ══════════════════════════════════════════════════════════════════

def update_dashboard(today_str, week_num, avg_score):
    """Update Dashboard.md with last briefing date and week info."""
    if not DASHBOARD.exists():
        return
    try:
        text = DASHBOARD.read_text(encoding="utf-8")

        # Update Last Weekly Briefing line
        briefing_line = f"**Last Weekly Briefing**: {today_str} (Week {week_num}, Avg: {avg_score}/100)"
        if "**Last Weekly Briefing**:" in text:
            text = re.sub(
                r"\*\*Last Weekly Briefing\*\*:.*",
                briefing_line,
                text,
            )
        else:
            text = text.replace(
                "- **Next Briefing**: Sunday night",
                f"- {briefing_line}\n- **Next Briefing**: Sunday night",
            )

        # Update last_updated
        text = re.sub(
            r"last_updated:\s*\d{4}-\d{2}-\d{2}",
            f"last_updated: {today_str}",
            text,
        )

        # Update Done count
        done_count = len(list(DONE.glob("*"))) if DONE.exists() else 0
        text = re.sub(r"\*\*Done Items\*\*:\s*\d+", f"**Done Items**: {done_count}", text)

        # Add recent activity entry
        activity_marker = "## Recent Activity\n"
        if activity_marker in text:
            entry = f"- [{today_str}] Weekly CEO Briefing generated — Week {week_num}, Avg Score: {avg_score}/100\n"
            text = text.replace(activity_marker, activity_marker + entry)

        DASHBOARD.write_text(text, encoding="utf-8")
        logging.info("Dashboard.md updated with weekly briefing date")
    except Exception as e:
        logging.error(f"Dashboard update error: {e}")


# ══════════════════════════════════════════════════════════════════
#  FULL RUN
# ══════════════════════════════════════════════════════════════════

def run_weekly_briefing():
    """Execute the full weekly CEO briefing generation."""
    logging.info("=" * 60)
    logging.info("WEEKLY CEO BRIEFING — Starting generation (Gemini-Enhanced)")
    logging.info("=" * 60)

    BRIEFINGS_DIR.mkdir(parents=True, exist_ok=True)
    DONE.mkdir(exist_ok=True)

    # Generate the briefing
    briefing_content, avg_score, week_num, year, today_str, hours_saved = build_briefing()

    # Save to Reports/Weekly_Briefings/
    filename = f"Briefing_{year}_Week_{week_num:02d}.md"
    briefing_path = BRIEFINGS_DIR / filename
    briefing_path.write_text(briefing_content, encoding="utf-8")
    logging.info(f"Briefing saved: {briefing_path}")

    # Also generate the legacy audit report for backward compatibility
    audit_path = REPORTS_DIR / f"weekly_audit_{today_str}.md"
    import shutil
    shutil.copy2(briefing_path, audit_path)
    logging.info(f"Audit copy saved: {audit_path}")

    # Copy to Done/
    done_copy = DONE / f"BRIEFING_{year}_Week_{week_num:02d}.md"
    shutil.copy2(briefing_path, done_copy)
    logging.info(f"Briefing copied to Done/: {done_copy.name}")

    # Update Dashboard
    update_dashboard(today_str, week_num, avg_score)

    logging.info("=" * 60)
    logging.info("WEEKLY CEO BRIEFING COMPLETE")
    logging.info(f"  File:        Reports/Weekly_Briefings/{filename}")
    logging.info(f"  Avg Score:   {avg_score}/100")
    logging.info(f"  Hours Saved: {hours_saved:.1f}h")
    logging.info("=" * 60)


# ══════════════════════════════════════════════════════════════════
#  SCHEDULER LOOP
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    REPORTS_DIR.mkdir(exist_ok=True)
    BRIEFINGS_DIR.mkdir(parents=True, exist_ok=True)
    DONE.mkdir(exist_ok=True)

    # Support --now flag for immediate execution
    if "--now" in sys.argv:
        print("Running Weekly CEO Briefing NOW (manual trigger)...\n")
        run_weekly_briefing()
        sys.exit(0)

    print("=" * 60)
    print("  WEEKLY CEO BRIEFING — Gemini-Enhanced")
    print("  Gold Tier AI Employee")
    print("=" * 60)
    print(f"  Schedule:  Every Sunday at {BRIEFING_HOUR}:00")
    print(f"  Output:    Reports/Weekly_Briefings/Briefing_YYYY_Week_WW.md")
    print(f"  Manual:    python3 watchers/weekly_ceo_briefing.py --now")
    print("=" * 60)
    print("  Press Ctrl+C to stop\n")

    last_run_date = None

    while True:
        try:
            now = datetime.now()
            today = now.strftime("%Y-%m-%d")

            # Run on Sunday at 9:00 PM, but only once per day
            if now.weekday() == BRIEFING_DAY and now.hour == BRIEFING_HOUR and last_run_date != today:
                logging.info("Sunday 9:00 PM — triggering weekly CEO briefing")
                run_weekly_briefing()
                last_run_date = today
                logging.info(f"Next run: next Sunday at {BRIEFING_HOUR}:00")

        except Exception as e:
            logging.error(f"Scheduler error: {e}")

        time.sleep(30)
