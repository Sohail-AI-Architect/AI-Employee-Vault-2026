"""
Calendar Watcher — Gold Tier AI Employee
Google Calendar integration with Human-in-the-Loop.

Job 1: Watch Needs_Action/Calendar/ every 30s
  - CALENDAR_CHECK_*.md  → check availability for a time range
  - CALENDAR_CREATE_*.md → create event from confirmed meeting details

Job 2: Write today's schedule to Dashboard.md every 5 minutes

Job 3: Scan Done/ for approved meeting-related drafts
  - Auto-detect meeting confirmations in sent emails
  - Generate CALENDAR_CREATE_*.md in Needs_Action/Calendar/ for HITL

Requires: calendar_token.json (run setup_calendar_auth.py first)
"""
import time
import re
import json
import logging
from pathlib import Path
from datetime import datetime, timedelta

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

logging.basicConfig(level=logging.INFO, format='%(asctime)s [CAL] %(message)s')

VAULT = Path(__file__).parent.parent
NEEDS_ACTION_CAL = VAULT / "Needs_Action" / "Calendar"
PENDING_APPROVAL = VAULT / "Pending_Approval"
APPROVED = VAULT / "Approved"
DONE = VAULT / "Done"
DASHBOARD = VAULT / "Dashboard.md"

TOKEN_PATHS = [
    VAULT / "calendar_token.json",
    Path.home() / "calendar_token.json",
]

CHECK_INTERVAL = 30   # Process calendar tasks every 30s
DASHBOARD_INTERVAL = 300  # Update dashboard schedule every 5 min
SCAN_INTERVAL = 60  # Scan Done/ for meeting confirmations every 60s

# Track which Done/ files we've already scanned
_scanned_done_files = set()


# ══════════════════════════════════════════════════════════════════
#  AUTH
# ══════════════════════════════════════════════════════════════════

def load_credentials():
    """Load Google Calendar credentials from calendar_token.json."""
    for token_path in TOKEN_PATHS:
        if not token_path.exists():
            continue
        try:
            creds = Credentials.from_authorized_user_file(str(token_path))
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            logging.info(f"Calendar API authenticated via {token_path.name}")
            return creds
        except Exception as e:
            logging.warning(f"Failed to load {token_path}: {e}")
            continue
    return None


def get_calendar_service(creds):
    """Build Google Calendar API service."""
    return build("calendar", "v3", credentials=creds)


# ══════════════════════════════════════════════════════════════════
#  CORE CALENDAR OPERATIONS
# ══════════════════════════════════════════════════════════════════

def check_availability(service, start_time: str, end_time: str,
                       calendar_id: str = "primary") -> list:
    """
    Check for busy slots in a time range.
    start_time/end_time: ISO format strings (e.g. '2026-03-06T09:00:00')
    Returns list of busy periods or empty list if free.
    """
    try:
        # Ensure timezone info
        if "+" not in start_time and "Z" not in start_time:
            start_time += "+05:00"  # Default PKT
        if "+" not in end_time and "Z" not in end_time:
            end_time += "+05:00"

        body = {
            "timeMin": start_time,
            "timeMax": end_time,
            "items": [{"id": calendar_id}],
        }
        result = service.freebusy().query(body=body).execute()
        busy = result.get("calendars", {}).get(calendar_id, {}).get("busy", [])
        return busy
    except Exception as e:
        logging.error(f"Availability check error: {e}")
        return []


def create_event(service, summary: str, start_time: str, end_time: str,
                 description: str = "", attendees: list = None,
                 calendar_id: str = "primary") -> dict:
    """
    Create a calendar event.
    Returns {'success': True, 'event_id': ..., 'link': ...} or error dict.
    """
    try:
        # Ensure timezone info
        if "+" not in start_time and "Z" not in start_time:
            start_time += "+05:00"
        if "+" not in end_time and "Z" not in end_time:
            end_time += "+05:00"

        event = {
            "summary": summary,
            "description": description,
            "start": {"dateTime": start_time, "timeZone": "Asia/Karachi"},
            "end": {"dateTime": end_time, "timeZone": "Asia/Karachi"},
        }

        if attendees:
            event["attendees"] = [{"email": a} for a in attendees if "@" in a]

        result = service.events().insert(
            calendarId=calendar_id, body=event, sendUpdates="all"
        ).execute()

        event_id = result.get("id", "unknown")
        link = result.get("htmlLink", "")
        logging.info(f"Event created: {summary} — ID: {event_id}")
        return {"success": True, "event_id": event_id, "link": link}

    except Exception as e:
        logging.error(f"Event creation error: {e}")
        return {"success": False, "error": str(e)}


def get_today_events(service, calendar_id: str = "primary") -> list:
    """Fetch all events for today."""
    try:
        now = datetime.now()
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end_of_day = start_of_day + timedelta(days=1)

        result = service.events().list(
            calendarId=calendar_id,
            timeMin=start_of_day.isoformat() + "+05:00",
            timeMax=end_of_day.isoformat() + "+05:00",
            singleEvents=True,
            orderBy="startTime",
            maxResults=20,
        ).execute()

        events = result.get("items", [])
        return events
    except Exception as e:
        logging.error(f"Error fetching today's events: {e}")
        return []


# ══════════════════════════════════════════════════════════════════
#  JOB 1: PROCESS CALENDAR TASK FILES
# ══════════════════════════════════════════════════════════════════

def parse_calendar_file(filepath: Path) -> dict:
    """Parse a CALENDAR_CHECK_*.md or CALENDAR_CREATE_*.md file."""
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    data = {
        "action": "unknown",
        "summary": "",
        "start": "",
        "end": "",
        "date": "",
        "description": "",
        "attendees": [],
    }

    for line in text.splitlines():
        lower = line.lower().strip()
        if line.startswith("action:"):
            data["action"] = line.split(":", 1)[1].strip().lower()
        elif line.startswith("summary:") or line.startswith("title:"):
            data["summary"] = line.split(":", 1)[1].strip()
        elif line.startswith("start:") or line.startswith("start_time:"):
            data["start"] = line.split(":", 1)[1].strip()
            # Handle "start: 2026-03-06T15:00" where split on : breaks the time
            if line.count(":") >= 3:
                data["start"] = ":".join(line.split(":")[1:]).strip()
        elif line.startswith("end:") or line.startswith("end_time:"):
            data["end"] = line.split(":", 1)[1].strip()
            if line.count(":") >= 3:
                data["end"] = ":".join(line.split(":")[1:]).strip()
        elif line.startswith("date:"):
            data["date"] = line.split(":", 1)[1].strip()
        elif line.startswith("description:"):
            data["description"] = line.split(":", 1)[1].strip()
        elif line.startswith("attendees:") or line.startswith("attendee:"):
            raw = line.split(":", 1)[1].strip()
            data["attendees"] = [a.strip() for a in raw.split(",") if a.strip()]

    # Detect action from filename if not in frontmatter
    name = filepath.name.lower()
    if data["action"] == "unknown":
        if "check" in name or "availability" in name:
            data["action"] = "check"
        elif "create" in name or "event" in name or "meeting" in name:
            data["action"] = "create"

    return data


def process_check_availability(service, data: dict, filepath: Path):
    """Handle availability check requests."""
    start = data.get("start", "")
    end = data.get("end", "")

    if not start:
        # Default: check today 9am-6pm
        today = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
        start = today.isoformat()
        end = today.replace(hour=18).isoformat()

    if not end and start:
        # Default: 1 hour window
        try:
            st = datetime.fromisoformat(start.replace("+05:00", ""))
            end = (st + timedelta(hours=1)).isoformat()
        except Exception:
            end = start

    busy = check_availability(service, start, end)
    now = datetime.now()

    if busy:
        busy_lines = ""
        for slot in busy:
            s = slot.get("start", "?")
            e = slot.get("end", "?")
            busy_lines += f"- {s} → {e}\n"
        result_text = f"**Status:** BUSY\n\n**Conflicting slots:**\n{busy_lines}"
    else:
        result_text = "**Status:** FREE — No conflicts found in this time range."

    result_content = f"""---
type: calendar_availability
checked: {now.isoformat()}
range: {start} → {end}
---

## Availability Check Result

{result_text}

---

**Checked:** {now.strftime('%Y-%m-%d %H:%M')}
**Range:** {start} to {end}
"""
    result_name = filepath.name.replace("CALENDAR_CHECK_", "RESULT_CALENDAR_")
    result_path = DONE / result_name
    result_path.write_text(result_content, encoding="utf-8")
    logging.info(f"Availability result saved: {result_name}")

    filepath.rename(DONE / filepath.name)
    logging.info(f"Moved to Done/: {filepath.name}")


def process_create_event(service, data: dict, filepath: Path):
    """
    Handle event creation.
    - No attendees → auto-approve: create event directly (personal blocks, reminders)
    - Has attendees → HITL: draft to Pending_Approval/ (sends real invites to people)
    """
    summary = data.get("summary", "Meeting")
    start = data.get("start", "")
    end = data.get("end", "")
    description = data.get("description", "")
    attendees = data.get("attendees", [])

    if not start:
        logging.error(f"No start time in {filepath.name} — skipping")
        return

    if not end:
        # Default: 1 hour meeting
        try:
            st = datetime.fromisoformat(start.replace("+05:00", ""))
            end = (st + timedelta(hours=1)).isoformat()
        except Exception:
            end = start

    # Check availability first
    busy = check_availability(service, start, end)
    conflict_note = ""
    if busy:
        conflict_note = "\n**WARNING:** Time conflict detected with existing event(s)!\n"

    # ── Auto-approve path: no attendees (personal events) ──
    if not attendees:
        logging.info(f"No attendees — auto-creating event: {summary}")

        if busy:
            logging.warning(f"Time conflict detected for auto-event: {summary}")

        result = create_event(
            service,
            summary=summary,
            start_time=start,
            end_time=end,
            description=description,
            attendees=None,
        )

        now = datetime.now()
        if result["success"]:
            logging.info(f"AUTO-CREATED: {summary} — {result['event_id']}")

            # Save confirmation to Done/
            confirm_content = f"""---
type: calendar_event_created
summary: {summary}
start: {start}
end: {end}
event_id: {result['event_id']}
created: {now.isoformat()}
auto_approved: true
---

## Calendar Event Created (Auto-Approved)

**Event:** {summary}
**Start:** {start}
**End:** {end}
**Description:** {description}
**Event ID:** {result['event_id']}
**Link:** {result.get('link', 'N/A')}

Auto-approved: no attendees (personal event / block / reminder).
"""
            confirm_name = f"CALENDAR_CREATED_{int(time.time())}_{filepath.stem}.md"
            (DONE / confirm_name).write_text(confirm_content, encoding="utf-8")
        else:
            logging.error(f"Auto-create failed: {result.get('error')}")

        filepath.rename(DONE / filepath.name)
        logging.info(f"Moved to Done/: {filepath.name}")
        return

    # ── HITL path: has attendees (sends real invites) ──
    attendee_lines = "\n".join(f"- {a}" for a in attendees)

    now = datetime.now()
    draft_content = f"""---
type: calendar_event_draft
summary: {summary}
start: {start}
end: {end}
attendees: {', '.join(attendees)}
generated: {now.isoformat()}
status: pending_approval
---

## Calendar Event Draft
{conflict_note}
**Event:** {summary}
**Start:** {start}
**End:** {end}
**Description:** {description}
**Attendees:**
{attendee_lines}

**Note:** This event has external attendees — Google Calendar will send them an invite email upon approval.

---

## Actions
- [ ] Approve — move this file to Approved/ to create the event
- [ ] Edit event details above before approving
- [ ] Reject — move to Rejected/ to discard
"""

    draft_name = f"DRAFT_CALENDAR_{int(time.time())}_{filepath.stem}.md"
    draft_path = PENDING_APPROVAL / draft_name
    draft_path.write_text(draft_content, encoding="utf-8")
    logging.info(f"Calendar draft saved (HITL — has attendees): {draft_name}")

    filepath.rename(DONE / filepath.name)
    logging.info(f"Moved to Done/: {filepath.name}")


def process_calendar_tasks(service):
    """Scan Needs_Action/Calendar/ for task files."""
    NEEDS_ACTION_CAL.mkdir(parents=True, exist_ok=True)
    task_files = list(NEEDS_ACTION_CAL.glob("*.md"))
    if not task_files:
        return

    for filepath in task_files:
        try:
            logging.info(f"Processing: {filepath.name}")
            data = parse_calendar_file(filepath)

            if data["action"] == "check":
                process_check_availability(service, data, filepath)
            elif data["action"] == "create":
                process_create_event(service, data, filepath)
            else:
                logging.warning(f"Unknown action in {filepath.name} — skipping")
        except Exception as e:
            logging.error(f"Error processing {filepath.name}: {e}")


# ══════════════════════════════════════════════════════════════════
#  JOB 1b: PROCESS APPROVED CALENDAR DRAFTS → CREATE EVENTS
# ══════════════════════════════════════════════════════════════════

def parse_approved_calendar_draft(filepath: Path) -> dict:
    """Extract event details from approved DRAFT_CALENDAR_*.md."""
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    data = {"summary": "", "start": "", "end": "", "description": "", "attendees": []}

    for line in text.splitlines():
        if line.startswith("summary:"):
            data["summary"] = line.split(":", 1)[1].strip()
        elif line.startswith("start:"):
            data["start"] = ":".join(line.split(":")[1:]).strip()
        elif line.startswith("end:"):
            data["end"] = ":".join(line.split(":")[1:]).strip()
        elif line.startswith("attendees:"):
            raw = line.split(":", 1)[1].strip()
            data["attendees"] = [a.strip() for a in raw.split(",") if a.strip()]

    # Extract description from body
    desc_match = re.search(r"\*\*Description:\*\*\s*(.+)", text)
    if desc_match:
        data["description"] = desc_match.group(1).strip()

    return data


def process_approved_calendar(service):
    """Create events from approved DRAFT_CALENDAR_*.md files."""
    draft_files = list(APPROVED.glob("DRAFT_CALENDAR_*.md"))
    if not draft_files:
        return

    for filepath in draft_files:
        try:
            logging.info(f"Creating event from: {filepath.name}")
            data = parse_approved_calendar_draft(filepath)

            if not data["summary"] or not data["start"]:
                logging.error(f"Missing summary or start in {filepath.name}")
                continue

            if not data["end"]:
                try:
                    st = datetime.fromisoformat(data["start"].replace("+05:00", ""))
                    data["end"] = (st + timedelta(hours=1)).isoformat()
                except Exception:
                    data["end"] = data["start"]

            result = create_event(
                service,
                summary=data["summary"],
                start_time=data["start"],
                end_time=data["end"],
                description=data["description"],
                attendees=data["attendees"],
            )

            if result["success"]:
                logging.info(f"Event created: {data['summary']} — {result['event_id']}")
                logging.info(f"Link: {result.get('link', 'N/A')}")

                # Append result to the file before moving to Done
                with open(filepath, "a", encoding="utf-8") as f:
                    f.write(f"\n\n---\n## Result\n")
                    f.write(f"**Status:** CREATED\n")
                    f.write(f"**Event ID:** {result['event_id']}\n")
                    f.write(f"**Link:** {result.get('link', 'N/A')}\n")
                    f.write(f"**Created:** {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")

                filepath.rename(DONE / filepath.name)
                logging.info(f"Moved to Done/: {filepath.name}")
            else:
                logging.error(f"Failed to create event: {result.get('error')}")

        except Exception as e:
            logging.error(f"Error processing {filepath.name}: {e}")


# ══════════════════════════════════════════════════════════════════
#  JOB 2: UPDATE DASHBOARD WITH TODAY'S SCHEDULE
# ══════════════════════════════════════════════════════════════════

def format_event_time(event: dict) -> str:
    """Format event start/end for display."""
    start = event.get("start", {})
    end = event.get("end", {})

    if "dateTime" in start:
        try:
            st = datetime.fromisoformat(start["dateTime"])
            et = datetime.fromisoformat(end.get("dateTime", start["dateTime"]))
            return f"{st.strftime('%H:%M')} – {et.strftime('%H:%M')}"
        except Exception:
            pass
    elif "date" in start:
        return "All Day"
    return "?"


def update_dashboard_schedule(service):
    """Write today's events into Dashboard.md under ## Today's Schedule."""
    if not DASHBOARD.exists():
        return

    try:
        events = get_today_events(service)
        today_str = datetime.now().strftime("%A, %B %d")

        if events:
            lines = [f"## Today's Schedule ({today_str})\n"]
            lines.append("| Time | Event | Status |")
            lines.append("|---|---|---|")
            for ev in events:
                time_str = format_event_time(ev)
                summary = ev.get("summary", "No title")
                status = ev.get("status", "confirmed")
                icon = "✅" if status == "confirmed" else "⏳"
                lines.append(f"| {time_str} | {summary} | {icon} {status} |")
            lines.append("")
            schedule_block = "\n".join(lines)
        else:
            schedule_block = f"## Today's Schedule ({today_str})\n\nNo meetings scheduled today.\n"

        text = DASHBOARD.read_text(encoding="utf-8")

        # Replace existing schedule block or insert before ## Recent Activity
        schedule_pattern = r"## Today's Schedule \(.+?\n(?:.*?\n)*?(?=## )"
        if re.search(schedule_pattern, text):
            text = re.sub(schedule_pattern, schedule_block + "\n", text)
        else:
            # Insert before Recent Activity
            marker = "## Recent Activity"
            if marker in text:
                text = text.replace(marker, schedule_block + "\n" + marker)

        # Update last_updated
        today = datetime.now().strftime("%Y-%m-%d")
        text = re.sub(r"last_updated:\s*\d{4}-\d{2}-\d{2}", f"last_updated: {today}", text)

        DASHBOARD.write_text(text, encoding="utf-8")
        logging.info(f"Dashboard updated with {len(events)} event(s) for today")

    except Exception as e:
        logging.error(f"Dashboard schedule update error: {e}")


# ══════════════════════════════════════════════════════════════════
#  JOB 3: SCAN DONE/ FOR MEETING CONFIRMATIONS IN SENT EMAILS
# ══════════════════════════════════════════════════════════════════

MEETING_KEYWORDS = [
    "meeting", "call", "schedule", "appointment", "sync",
    "connect", "discuss", "catch up", "demo", "presentation",
]

TIME_PATTERN = re.compile(
    r"(\d{1,2}[:\.]?\d{0,2}\s*(?:am|pm|AM|PM))"
    r"|(\d{1,2}:\d{2})"
)

DATE_PATTERN = re.compile(
    r"(\d{4}-\d{2}-\d{2})"
    r"|(\d{1,2}(?:st|nd|rd|th)?\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*)"
    r"|((?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*)",
    re.IGNORECASE,
)


def scan_done_for_meetings():
    """
    Scan Done/DRAFT_REPLY_*.md for meeting confirmations.
    If a sent email confirms a meeting, create a CALENDAR_CREATE_*.md
    in Needs_Action/Calendar/ so the user can approve event creation.
    """
    NEEDS_ACTION_CAL.mkdir(parents=True, exist_ok=True)

    draft_files = list(DONE.glob("DRAFT_REPLY_*.md"))
    if not draft_files:
        return

    for filepath in draft_files:
        if filepath.name in _scanned_done_files:
            continue
        _scanned_done_files.add(filepath.name)

        try:
            text = filepath.read_text(encoding="utf-8", errors="ignore")
            text_lower = text.lower()

            # Check if this is a meeting-related email
            if not any(kw in text_lower for kw in MEETING_KEYWORDS):
                continue

            # Check if it contains confirmation language
            confirmation_words = [
                "works for me", "confirmed", "see you", "looking forward",
                "i'll be there", "sounds good", "let's do", "happy to connect",
                "available", "schedule",
            ]
            if not any(cw in text_lower for cw in confirmation_words):
                continue

            # Extract subject for event title
            subj_match = re.search(r"original_subject:\s*(.+)", text)
            subject = subj_match.group(1).strip() if subj_match else "Meeting"
            subject = re.sub(r"^Re:\s*", "", subject)

            # Extract attendee from original_from
            from_match = re.search(r"original_from:\s*(.+)", text)
            attendee = ""
            if from_match:
                email_match = re.search(r"<(.+?)>", from_match.group(1))
                attendee = email_match.group(1) if email_match else from_match.group(1).strip()

            # Try to extract time mentions
            times = TIME_PATTERN.findall(text)
            dates = DATE_PATTERN.findall(text)

            # Build a calendar create task for the user to complete
            ts = int(time.time())
            cal_content = f"""---
action: create
summary: {subject}
start: <FILL IN — e.g. 2026-03-07T15:00:00>
end: <FILL IN — e.g. 2026-03-07T16:00:00>
description: Meeting confirmed via email reply
attendees: {attendee}
---

## Meeting Detected in Sent Email

This email draft was sent and appears to confirm a meeting:
- **Subject:** {subject}
- **With:** {attendee}

**Detected time references:** {', '.join(str(t) for t in times) if times else 'none found'}
**Detected date references:** {', '.join(str(d) for d in dates) if dates else 'none found'}

Please fill in the `start:` and `end:` fields above with the correct date/time,
then this file will be processed into a calendar event draft for your approval.

**Source:** {filepath.name}
"""
            cal_name = f"CALENDAR_CREATE_meeting_{ts}.md"
            cal_path = NEEDS_ACTION_CAL / cal_name
            cal_path.write_text(cal_content, encoding="utf-8")
            logging.info(f"Meeting detected in {filepath.name} → {cal_name}")

        except Exception as e:
            logging.error(f"Error scanning {filepath.name}: {e}")


# ══════════════════════════════════════════════════════════════════
#  MAIN LOOP
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    NEEDS_ACTION_CAL.mkdir(parents=True, exist_ok=True)
    PENDING_APPROVAL.mkdir(exist_ok=True)
    APPROVED.mkdir(exist_ok=True)
    DONE.mkdir(exist_ok=True)

    creds = load_credentials()

    print("=" * 55)
    print("  CALENDAR WATCHER — Google Calendar Integration")
    print("  Gold Tier AI Employee")
    print("=" * 55)

    if not creds:
        print("  ERROR: calendar_token.json not found.")
        print("  Run: python3 setup_calendar_auth.py")
        exit(1)

    service = get_calendar_service(creds)
    print("  Calendar API: CONNECTED")

    # Show today's events at startup
    events = get_today_events(service)
    print(f"  Today's events: {len(events)}")
    for ev in events:
        t = format_event_time(ev)
        print(f"    {t}  {ev.get('summary', 'No title')}")

    print(f"  Task check: Needs_Action/Calendar/ every {CHECK_INTERVAL}s")
    print(f"  Approved check: Approved/DRAFT_CALENDAR_* every {CHECK_INTERVAL}s")
    print(f"  Dashboard schedule: every {DASHBOARD_INTERVAL}s")
    print(f"  Meeting scan: Done/DRAFT_REPLY_* every {SCAN_INTERVAL}s")
    print("=" * 55)
    print("  Press Ctrl+C to stop\n")

    # Initial dashboard update
    update_dashboard_schedule(service)

    tick = 0
    while True:
        try:
            if tick % CHECK_INTERVAL == 0:
                process_calendar_tasks(service)
                process_approved_calendar(service)
            if tick % DASHBOARD_INTERVAL == 0 and tick > 0:
                update_dashboard_schedule(service)
            if tick % SCAN_INTERVAL == 0:
                scan_done_for_meetings()
        except Exception as e:
            logging.error(f"Loop error: {e}")
        time.sleep(1)
        tick += 1
