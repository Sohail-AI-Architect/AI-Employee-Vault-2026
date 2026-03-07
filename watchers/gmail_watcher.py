import time
import logging
from pathlib import Path
from datetime import datetime
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from google.auth.transport.requests import Request

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')

class GmailWatcher:
    def __init__(self, vault_path: str, credentials_path: str = "token.json"):
        self.vault_path = Path(vault_path)
        self.needs_action = self.vault_path / "Needs_Action"
        self.credentials_path = Path(credentials_path)
        self.processed_ids = set()
        self.service = None
        self.authenticate()

    def authenticate(self):
        if self.credentials_path.exists():
            creds = Credentials.from_authorized_user_file(str(self.credentials_path))
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            self.service = build("gmail", "v1", credentials=creds)
            logging.info("✅ Gmail API authenticated")
        else:
            logging.warning("⚠️ credentials.json not found yet. Run setup first.")

    def check_for_updates(self):
        if not self.service:
            return []
        try:
            results = self.service.users().messages().list(
                userId="me", q="is:unread is:important", maxResults=5
            ).execute()
            messages = results.get("messages", [])
            new_msgs = [m for m in messages if m["id"] not in self.processed_ids]
            return new_msgs
        except Exception as e:
            logging.error(f"Gmail error: {e}")
            return []

    def create_action_file(self, message):
        msg = self.service.users().messages().get(userId="me", id=message["id"]).execute()
        headers = {h["name"]: h["value"] for h in msg["payload"].get("headers", [])}

        content = f"""---
type: email
from: {headers.get("From", "Unknown")}
subject: {headers.get("Subject", "No Subject")}
received: {datetime.now().isoformat()}
priority: high
status: pending
---

## Email Content
{msg.get("snippet", "")}

## Suggested Actions
- [ ] Reply
- [ ] Archive
- [ ] Move to Done after processing
"""
        filepath = self.needs_action / f"EMAIL_{message['id']}_{int(time.time())}.md"
        filepath.write_text(content)
        self.processed_ids.add(message["id"])
        logging.info(f"✅ New email action file created: {filepath.name}")

if __name__ == "__main__":
    watcher = GmailWatcher(".")
    print("🚀 Gmail Watcher STARTED - Checking every 60 seconds")
    print("Press Ctrl+C to stop")
    while True:
        try:
            items = watcher.check_for_updates()
            for item in items:
                watcher.create_action_file(item)
        except Exception as e:
            logging.error(f"Loop error: {e}")
        time.sleep(60)
