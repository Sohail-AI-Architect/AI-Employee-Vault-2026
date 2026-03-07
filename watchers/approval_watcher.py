"""
Approval Watcher — Phase 2 of AI Employee Silver Tier
Watches Approved/ every 15 seconds.
When a DRAFT_REPLY_*.md appears: sends the email via Gmail API, moves file to Done/.
Uses same credential loading as gmail_watcher.py.
"""
import time
import logging
import re
import base64
from email.mime.text import MIMEText
from pathlib import Path
from datetime import datetime

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')

VAULT = Path(__file__).parent.parent
APPROVED = VAULT / "Approved"
DONE = VAULT / "Done"
INTERVAL = 15

# Try vault token first, then home directory
TOKEN_PATHS = [
    VAULT / "token.json",
    Path.home() / "token.json",
]


def load_credentials():
    for token_path in TOKEN_PATHS:
        if not token_path.exists():
            continue
        try:
            creds = Credentials.from_authorized_user_file(str(token_path))
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            logging.info(f"Authenticated using {token_path}")
            return creds
        except Exception as e:
            logging.warning(f"Failed to load {token_path}: {e}")
            continue
    return None


def extract_email_address(raw: str) -> str:
    """Extract bare email from 'Name <email>' format."""
    match = re.search(r"<(.+?)>", raw)
    if match:
        return match.group(1)
    return raw.strip()


def parse_draft(filepath: Path) -> dict:
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    data = {"to": None, "subject": None, "body": None}

    to_match = re.search(r"\*\*To:\*\*\s*(.+)", text)
    if to_match:
        data["to"] = extract_email_address(to_match.group(1).strip())

    subj_match = re.search(r"\*\*Subject:\*\*\s*(.+)", text)
    if subj_match:
        data["subject"] = subj_match.group(1).strip()

    body_match = re.search(r"---\n\n(Dear .+?)\n\n---", text, re.DOTALL)
    if body_match:
        data["body"] = body_match.group(1).strip()

    return data


def send_email(service, draft: dict) -> bool:
    if not all([draft["to"], draft["subject"], draft["body"]]):
        logging.error(f"Incomplete draft — to: {draft['to']}, subject: {draft['subject']}, body present: {bool(draft['body'])}")
        return False

    mime = MIMEText(draft["body"], "plain")
    mime["to"] = draft["to"]
    mime["subject"] = draft["subject"]
    raw = base64.urlsafe_b64encode(mime.as_bytes()).decode()

    result = service.users().messages().send(userId="me", body={"raw": raw}).execute()
    logging.info(f"Gmail API response id: {result.get('id', 'unknown')}")
    return True


def process_approved(service):
    draft_files = list(APPROVED.glob("DRAFT_REPLY_*.md"))
    if not draft_files:
        return

    for filepath in draft_files:
        try:
            logging.info(f"Reading approved draft: {filepath.name}")
            draft = parse_draft(filepath)
            logging.info(f"Parsed — To: {draft['to']} | Subject: {draft['subject']}")

            if send_email(service, draft):
                logging.info(f"✅ Email sent successfully to {draft['to']}")
                done_path = DONE / filepath.name
                filepath.rename(done_path)
                logging.info(f"📁 Moved to Done/: {filepath.name}")
            else:
                logging.error(f"❌ Send failed for {filepath.name}")

        except Exception as e:
            logging.error(f"Error processing {filepath.name}: {e}")


if __name__ == "__main__":
    APPROVED.mkdir(exist_ok=True)
    DONE.mkdir(exist_ok=True)

    creds = load_credentials()
    if not creds:
        logging.error("❌ No valid token.json found. Run setup_gmail_auth.py first.")
        exit(1)

    service = build("gmail", "v1", credentials=creds)
    logging.info("✅ Gmail API connected")

    print("🚀 Approval Watcher STARTED - Watching Approved/ every 15 seconds")
    print("Move any DRAFT_REPLY_*.md into Approved/ to trigger sending")
    print("Press Ctrl+C to stop")

    while True:
        try:
            process_approved(service)
        except Exception as e:
            logging.error(f"Loop error: {e}")
        time.sleep(INTERVAL)
