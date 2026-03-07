"""
Draft Generator — Phase 1 of AI Employee Silver Tier
Watches Needs_Action/ every 30 seconds.
For each EMAIL_*.md: generates a reply draft, saves to Pending_Approval/, moves original to Done/.
No external AI API required — uses rule-based professional templates.
"""
import time
import logging
import re
from pathlib import Path
from datetime import datetime

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')

VAULT = Path(__file__).parent.parent
NEEDS_ACTION = VAULT / "Needs_Action"
PENDING_APPROVAL = VAULT / "Pending_Approval"
DONE = VAULT / "Done"
INTERVAL = 30


def parse_email_md(filepath: Path) -> dict:
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    data = {"from": "Unknown", "subject": "No Subject", "snippet": "", "raw": text}
    for line in text.splitlines():
        if line.startswith("from:"):
            data["from"] = line.split("from:", 1)[1].strip()
        elif line.startswith("subject:"):
            data["subject"] = line.split("subject:", 1)[1].strip()
    # Extract snippet from ## Email Content section
    match = re.search(r"## Email Content\n(.+?)(?:\n##|\Z)", text, re.DOTALL)
    if match:
        data["snippet"] = match.group(1).strip()
    return data


def extract_sender_name(from_field: str) -> str:
    # "John Smith <john@example.com>" → "John Smith"
    match = re.match(r"^(.+?)\s*<", from_field)
    if match:
        return match.group(1).strip()
    return from_field.split("@")[0].strip()


def generate_draft(email: dict) -> str:
    sender_name = extract_sender_name(email["from"])
    subject = email["subject"]
    snippet = email["snippet"]

    # Detect email type for appropriate template
    subject_lower = subject.lower()
    snippet_lower = snippet.lower()

    if any(w in subject_lower for w in ["invoice", "payment", "bill"]):
        body = (
            f"Thank you for sending over the invoice. "
            f"I have received it and will review the details shortly. "
            f"I will follow up with any questions or confirmation of payment."
        )
    elif any(w in subject_lower + snippet_lower for w in ["meeting", "call", "schedule", "appointment"]):
        body = (
            f"Thank you for reaching out regarding scheduling. "
            f"I would be happy to connect. Please let me know your availability "
            f"and I will do my best to accommodate."
        )
    elif any(w in subject_lower + snippet_lower for w in ["invite", "invitation", "invited", "join"]):
        body = (
            f"Thank you for the invitation. I appreciate you thinking of me. "
            f"I will review the details and get back to you shortly with my response."
        )
    elif any(w in subject_lower + snippet_lower for w in ["follow up", "following up", "checking in"]):
        body = (
            f"Thank you for following up. I appreciate your patience. "
            f"I am currently reviewing this and will provide a full response very soon."
        )
    elif any(w in subject_lower + snippet_lower for w in ["urgent", "asap", "immediately", "critical"]):
        body = (
            f"Thank you for flagging this. I understand the urgency and am looking into it immediately. "
            f"I will get back to you with an update as soon as possible."
        )
    else:
        body = (
            f"Thank you for your email regarding \"{subject}\". "
            f"I have received your message and will review it carefully. "
            f"I will get back to you with a full response shortly."
        )

    draft = f"""---
type: draft_reply
original_from: {email['from']}
original_subject: {subject}
generated: {datetime.now().isoformat()}
status: pending_approval
---

## Draft Reply

**To:** {email['from']}
**Subject:** Re: {subject}

---

Dear {sender_name},

{body}

Best regards,
Sohail

---

## Original Email Snippet
{snippet}

## Actions
- [ ] Approve — move this file to Approved/ to send
- [ ] Edit draft above before approving
- [ ] Reject — move to Rejected/ to discard
"""
    return draft


def process_emails():
    email_files = list(NEEDS_ACTION.glob("EMAIL_*.md"))
    if not email_files:
        return

    for filepath in email_files:
        try:
            logging.info(f"Processing: {filepath.name}")
            email = parse_email_md(filepath)
            draft_content = generate_draft(email)

            # Save draft to Pending_Approval/
            draft_name = filepath.name.replace("EMAIL_", "DRAFT_REPLY_")
            draft_path = PENDING_APPROVAL / draft_name
            draft_path.write_text(draft_content, encoding="utf-8")
            logging.info(f"✅ Draft saved: {draft_path.name}")

            # Move original to Done/
            done_path = DONE / filepath.name
            filepath.rename(done_path)
            logging.info(f"📁 Original moved to Done/: {filepath.name}")

        except Exception as e:
            logging.error(f"Error processing {filepath.name}: {e}")


if __name__ == "__main__":
    PENDING_APPROVAL.mkdir(exist_ok=True)
    DONE.mkdir(exist_ok=True)

    print("🚀 Draft Generator STARTED - Checking Needs_Action/ every 30 seconds")
    print("Drafts will appear in Pending_Approval/")
    print("Press Ctrl+C to stop")

    while True:
        try:
            process_emails()
        except Exception as e:
            logging.error(f"Loop error: {e}")
        time.sleep(INTERVAL)
