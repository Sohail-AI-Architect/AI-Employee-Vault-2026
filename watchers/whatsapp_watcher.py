"""
WhatsApp Watcher + Auto-Reply — Silver Tier AI Employee
WhatsApp Business Cloud API with Human-in-the-Loop approval.

Job 1: Watch Needs_Action/WhatsApp/ every 30s
  - Incoming webhook messages land here, OR manual .md files
  - Generate professional reply draft
  - Save to Pending_Approval/DRAFT_WHATSAPP_[phone]_[timestamp].md

Job 2: Webhook listener (Flask) on configurable port
  - Receives incoming WhatsApp messages via Meta Cloud API webhook
  - Saves to Needs_Action/WhatsApp/ for Job 1 to pick up

Job 3: Watch Approved/ every 15s
  - When DRAFT_WHATSAPP_*.md appears in Approved/
  - Send reply via WhatsApp Business Cloud API
  - Log sent message to wa_log.json
  - Move to Done/
  - Update Dashboard.md with stats
"""
import time
import re
import json
import logging
import sys
import threading
from pathlib import Path
from datetime import datetime

import requests

# AI Engine import (Gemini smart drafts)
sys.path.insert(0, str(Path(__file__).parent.parent))
try:
    from ai_engine import generate_whatsapp_reply
    AI_ENGINE_AVAILABLE = True
except ImportError:
    AI_ENGINE_AVAILABLE = False

logging.basicConfig(level=logging.INFO, format='%(asctime)s [WA] %(message)s')

VAULT = Path(__file__).parent.parent
NEEDS_ACTION_WA = VAULT / "Needs_Action" / "WhatsApp"
PENDING_APPROVAL = VAULT / "Pending_Approval"
APPROVED = VAULT / "Approved"
DONE = VAULT / "Done"
CONFIG_FILE = VAULT / "wa_config.json"
DASHBOARD = VAULT / "Dashboard.md"
WA_LOG = VAULT / "wa_log.json"
GRAPH_API = "https://graph.facebook.com/v19.0"

DRAFT_INTERVAL = 30   # Check Needs_Action/WhatsApp/ every 30s
PUBLISH_INTERVAL = 15  # Check Approved/DRAFT_WHATSAPP_* every 15s


# ══════════════════════════════════════════════════════════════════
#  CONFIG + LOGGING
# ══════════════════════════════════════════════════════════════════

def load_wa_config() -> dict:
    """Load WhatsApp Business Cloud API credentials from wa_config.json."""
    if not CONFIG_FILE.exists():
        logging.error("wa_config.json not found. Run setup_whatsapp_auth.py first.")
        return None
    try:
        data = json.loads(CONFIG_FILE.read_text())
        required = ["phone_number_id", "access_token"]
        missing = [k for k in required if not data.get(k)]
        if missing:
            logging.error(f"wa_config.json missing: {', '.join(missing)}")
            return None
        logging.info(f"Credentials loaded — Phone Number ID: {data['phone_number_id']}")
        return data
    except Exception as e:
        logging.error(f"Error loading wa_config.json: {e}")
        return None


def log_wa_event(event_type: str, phone: str, message: str, **extra):
    """Append event to wa_log.json."""
    log = []
    if WA_LOG.exists():
        try:
            log = json.loads(WA_LOG.read_text())
        except Exception:
            log = []
    log.append({
        "timestamp": datetime.now().isoformat(),
        "event": event_type,
        "phone": phone,
        "message": message[:200],
        **extra,
    })
    WA_LOG.write_text(json.dumps(log, indent=2))


def verify_api_connection(config: dict) -> bool:
    """Verify WhatsApp API credentials are valid by checking the phone number."""
    try:
        phone_id = config["phone_number_id"]
        token = config["access_token"]
        resp = requests.get(
            f"{GRAPH_API}/{phone_id}",
            params={"access_token": token},
            timeout=10,
        )
        if resp.status_code == 200:
            display = resp.json().get("display_phone_number", "unknown")
            name = resp.json().get("verified_name", "")
            logging.info(f"API verified — Phone: {display} | Name: {name}")
            return True
        else:
            err = resp.json().get("error", {})
            logging.error(f"API verify failed — {err.get('code','?')}: {err.get('message', resp.text)}")
            return False
    except Exception as e:
        logging.error(f"API connection error: {e}")
        return False


# ══════════════════════════════════════════════════════════════════
#  DASHBOARD UPDATE
# ══════════════════════════════════════════════════════════════════

def update_dashboard(received: int = 0, sent: int = 0):
    """Update Dashboard.md with WhatsApp stats."""
    if not DASHBOARD.exists():
        return
    try:
        text = DASHBOARD.read_text(encoding="utf-8")

        if sent > 0:
            wa_sent_match = re.search(r"\*\*WhatsApp Messages Sent\*\*:\s*(\d+)", text)
            if wa_sent_match:
                old = int(wa_sent_match.group(1))
                text = text.replace(
                    f"**WhatsApp Messages Sent**: {old}",
                    f"**WhatsApp Messages Sent**: {old + sent}"
                )

        if received > 0:
            wa_recv_match = re.search(r"\*\*WhatsApp Messages Received\*\*:\s*(\d+)", text)
            if wa_recv_match:
                old = int(wa_recv_match.group(1))
                text = text.replace(
                    f"**WhatsApp Messages Received**: {old}",
                    f"**WhatsApp Messages Received**: {old + received}"
                )

        # Update Done count
        done_count = len(list(DONE.glob("*"))) if DONE.exists() else 0
        text = re.sub(r"\*\*Done Items\*\*:\s*\d+", f"**Done Items**: {done_count}", text)

        today = datetime.now().strftime("%Y-%m-%d")
        text = re.sub(r"last_updated:\s*\d{4}-\d{2}-\d{2}", f"last_updated: {today}", text)

        DASHBOARD.write_text(text, encoding="utf-8")
        logging.info("Dashboard.md updated")
    except Exception as e:
        logging.error(f"Dashboard update error: {e}")


# ══════════════════════════════════════════════════════════════════
#  DRAFT GENERATION
# ══════════════════════════════════════════════════════════════════

REPLY_TEMPLATES = {
    "greeting": (
        "Hi {name}! Thank you for reaching out.\n\n"
        "I've received your message and will get back to you shortly.\n\n"
        "Best regards,\nSohail (via AI Employee)"
    ),
    "question": (
        "Hi {name}, thanks for your question!\n\n"
        "I've noted your message:\n\"{message}\"\n\n"
        "Let me look into this and get back to you with a proper answer.\n\n"
        "Best regards,\nSohail (via AI Employee)"
    ),
    "default": (
        "Hi {name}, thanks for your message!\n\n"
        "I've received:\n\"{message}\"\n\n"
        "I'll review and respond soon.\n\n"
        "Best regards,\nSohail (via AI Employee)"
    ),
}


def detect_message_type(text: str) -> str:
    """Classify incoming message as greeting, question, or default."""
    low = text.lower().strip()
    greetings = ["hi", "hello", "hey", "assalam", "salam", "good morning",
                 "good evening", "good afternoon", "aoa"]
    if any(low.startswith(g) for g in greetings):
        return "greeting"
    if "?" in text or low.startswith(("what", "how", "why", "when", "where",
                                      "can", "do", "is", "could", "would")):
        return "question"
    return "default"


def clean_phone(phone: str) -> str:
    """Strip phone to digits only."""
    return re.sub(r"[^\d]", "", phone)


def generate_draft(sender_phone: str, sender_name: str,
                   message_text: str, msg_id: str = "") -> str:
    """Generate a DRAFT_WHATSAPP markdown file content."""
    generation_method = "template"

    # Try Gemini AI first
    ai_body = None
    if AI_ENGINE_AVAILABLE:
        try:
            ai_body, is_ai = generate_whatsapp_reply(
                sender_name or sender_phone, sender_phone, message_text
            )
            if is_ai and ai_body:
                generation_method = "ai_gemini"
        except Exception as e:
            logging.warning(f"AI engine error: {e}")

    if generation_method == "ai_gemini":
        reply_body = ai_body
    else:
        msg_type = detect_message_type(message_text)
        template = REPLY_TEMPLATES.get(msg_type, REPLY_TEMPLATES["default"])
        reply_body = template.format(
            name=sender_name or sender_phone,
            message=message_text[:300],
        )

    gen_label = "Gemini AI" if generation_method == "ai_gemini" else "Template"
    now = datetime.now()

    return f"""---
type: whatsapp_reply
to_phone: {sender_phone}
to_name: {sender_name}
received: {now.isoformat()}
original_message_id: {msg_id}
generation_method: {generation_method}
status: pending_approval
---

## Incoming WhatsApp Message

**From:** {sender_name} ({sender_phone})
**Received:** {now.strftime('%Y-%m-%d %H:%M')}
**Message:** {message_text}

---

## Draft Reply

**Generated by:** {gen_label}

{reply_body}

---

## Actions
- [ ] Approve — move this file to Approved/ to send via WhatsApp
- [ ] Edit the reply above before approving
- [ ] Reject — move to Rejected/ to discard
"""


# ══════════════════════════════════════════════════════════════════
#  WEBHOOK SERVER (receives incoming messages from Meta)
# ══════════════════════════════════════════════════════════════════

def start_webhook_server(config: dict):
    """Start Flask webhook to receive WhatsApp Cloud API callbacks."""
    try:
        from flask import Flask, request as flask_request, jsonify
    except ImportError:
        logging.warning("Flask not installed — webhook disabled (pip install flask)")
        logging.info("Manual mode still active via Needs_Action/WhatsApp/")
        return

    app = Flask(__name__)
    app.logger.disabled = True
    verify_token = config.get("verify_token", "sohailaitech_wa_verify_2026")

    @app.route("/webhook", methods=["GET"])
    def verify():
        mode = flask_request.args.get("hub.mode")
        token = flask_request.args.get("hub.verify_token")
        challenge = flask_request.args.get("hub.challenge")
        if mode == "subscribe" and token == verify_token:
            logging.info("Webhook verified by Meta")
            return challenge, 200
        return "Forbidden", 403

    @app.route("/webhook", methods=["POST"])
    def receive():
        data = flask_request.get_json()
        try:
            process_webhook_payload(data)
        except Exception as e:
            logging.error(f"Webhook error: {e}")
        return jsonify({"status": "ok"}), 200

    port = config.get("webhook_port", 5001)

    def run():
        app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    logging.info(f"Webhook server listening on port {port}")


def process_webhook_payload(data: dict):
    """Parse Meta WhatsApp webhook payload → save to Needs_Action/WhatsApp/."""
    entries = data.get("entry", [])
    for entry in entries:
        for change in entry.get("changes", []):
            value = change.get("value", {})
            messages = value.get("messages", [])
            contacts = value.get("contacts", [])

            contact_map = {}
            for c in contacts:
                contact_map[c.get("wa_id", "")] = c.get("profile", {}).get("name", "Unknown")

            for msg in messages:
                msg_from = msg.get("from", "unknown")
                msg_id = msg.get("id", "")
                msg_type = msg.get("type", "text")
                sender_name = contact_map.get(msg_from, "Unknown")

                if msg_type == "text":
                    msg_text = msg.get("text", {}).get("body", "")
                elif msg_type == "image":
                    msg_text = "[Image] " + msg.get("image", {}).get("caption", "")
                elif msg_type == "document":
                    msg_text = "[Document] " + msg.get("document", {}).get("filename", "")
                elif msg_type == "audio":
                    msg_text = "[Voice message]"
                elif msg_type == "video":
                    msg_text = "[Video] " + msg.get("video", {}).get("caption", "")
                elif msg_type == "location":
                    loc = msg.get("location", {})
                    msg_text = f"[Location] {loc.get('latitude','?')}, {loc.get('longitude','?')}"
                else:
                    msg_text = f"[{msg_type} message]"

                if not msg_text.strip():
                    continue

                logging.info(f"RECEIVED from {sender_name} ({msg_from}): {msg_text[:80]}")

                # Save to Needs_Action/WhatsApp/ for the main loop to pick up
                ts = int(time.time())
                fname = f"WA_MSG_{msg_from}_{ts}.md"
                fpath = NEEDS_ACTION_WA / fname
                fpath.write_text(
                    f"wa_from: {msg_from}\n"
                    f"wa_name: {sender_name}\n"
                    f"wa_msg_id: {msg_id}\n"
                    f"received: {datetime.now().isoformat()}\n"
                    f"---\n{msg_text}\n",
                    encoding="utf-8",
                )
                log_wa_event("received", msg_from, msg_text, sender_name=sender_name)


# ══════════════════════════════════════════════════════════════════
#  JOB 1: PROCESS INCOMING MESSAGES → GENERATE DRAFTS
# ══════════════════════════════════════════════════════════════════

def process_incoming_messages():
    """Scan Needs_Action/WhatsApp/ for .md files and generate reply drafts."""
    NEEDS_ACTION_WA.mkdir(parents=True, exist_ok=True)
    md_files = list(NEEDS_ACTION_WA.glob("*.md"))
    if not md_files:
        return

    for filepath in md_files:
        try:
            text = filepath.read_text(encoding="utf-8", errors="ignore")
            data = {"phone": "", "name": "", "message": text.strip(), "msg_id": ""}

            for line in text.splitlines():
                if line.startswith("wa_from:") or line.startswith("wa_to:"):
                    data["phone"] = line.split(":", 1)[1].strip()
                elif line.startswith("wa_name:"):
                    data["name"] = line.split(":", 1)[1].strip()
                elif line.startswith("wa_msg_id:"):
                    data["msg_id"] = line.split(":", 1)[1].strip()

            # Extract body after ---
            match = re.search(r"---\n(.*)", text, re.DOTALL)
            if match:
                body = match.group(1).strip()
                if body:
                    data["message"] = body

            if not data["phone"]:
                logging.warning(f"No phone in {filepath.name} — need wa_from: or wa_to: field")
                continue

            phone_clean = clean_phone(data["phone"])
            ts = int(time.time())

            logging.info(f"Processing message from {data['name'] or phone_clean} ({data['phone']})")

            # Generate draft with DRAFT_WHATSAPP_[phone]_[timestamp].md naming
            draft_content = generate_draft(
                data["phone"], data["name"], data["message"], data["msg_id"]
            )
            draft_name = f"DRAFT_WHATSAPP_{phone_clean}_{ts}.md"
            draft_path = PENDING_APPROVAL / draft_name
            draft_path.write_text(draft_content, encoding="utf-8")
            logging.info(f"DRAFT saved: {draft_name}")

            # Move original to Done
            filepath.rename(DONE / filepath.name)
            logging.info(f"Moved to Done/: {filepath.name}")

            update_dashboard(received=1)

        except Exception as e:
            logging.error(f"Error processing {filepath.name}: {e}")


# ══════════════════════════════════════════════════════════════════
#  JOB 3: PROCESS APPROVED DRAFTS → SEND VIA WHATSAPP API
# ══════════════════════════════════════════════════════════════════

def extract_reply_data(filepath: Path) -> dict:
    """Extract phone number and reply body from approved DRAFT_WHATSAPP_*.md."""
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    data = {"to_phone": None, "reply": None, "to_name": ""}

    phone_match = re.search(r"^to_phone:\s*(.+)$", text, re.MULTILINE)
    if phone_match:
        data["to_phone"] = phone_match.group(1).strip()

    name_match = re.search(r"^to_name:\s*(.+)$", text, re.MULTILINE)
    if name_match:
        data["to_name"] = name_match.group(1).strip()

    reply_match = re.search(r"## Draft Reply\n\n(?:\*\*Generated by:\*\*.*\n\n)?(.+?)\n\n---", text, re.DOTALL)
    if reply_match:
        data["reply"] = reply_match.group(1).strip()

    return data


def send_whatsapp_message(config: dict, to_phone: str, message_text: str) -> dict:
    """Send a text message via WhatsApp Business Cloud API."""
    phone_id = config["phone_number_id"]
    token = config["access_token"]
    dest = clean_phone(to_phone)

    try:
        url = f"{GRAPH_API}/{phone_id}/messages"
        payload = {
            "messaging_product": "whatsapp",
            "to": dest,
            "type": "text",
            "text": {"body": message_text},
        }
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        resp = requests.post(url, json=payload, headers=headers, timeout=15)

        if resp.status_code in (200, 201):
            wa_msg_id = resp.json().get("messages", [{}])[0].get("id", "unknown")
            logging.info(f"SENT to {dest} — WA Message ID: {wa_msg_id}")
            log_wa_event("sent", dest, message_text, wa_message_id=wa_msg_id)
            return {"success": True, "message_id": wa_msg_id}
        else:
            err = resp.json().get("error", {})
            code = err.get("code", "?")
            msg = err.get("message", resp.text)
            logging.error(f"SEND FAILED — Error {code}: {msg}")
            return {"success": False, "error": f"Error {code}: {msg}"}

    except Exception as e:
        logging.error(f"Send error: {e}")
        return {"success": False, "error": str(e)}


def process_approved_whatsapp(config: dict):
    """Find approved DRAFT_WHATSAPP_*.md files and send via API."""
    draft_files = list(APPROVED.glob("DRAFT_WHATSAPP_*.md"))
    if not draft_files:
        return

    for filepath in draft_files:
        try:
            logging.info("=" * 50)
            logging.info(f"Publishing: {filepath.name}")

            reply_data = extract_reply_data(filepath)

            if not reply_data["to_phone"]:
                logging.error(f"No to_phone in {filepath.name}")
                continue
            if not reply_data["reply"]:
                logging.error(f"No reply body in {filepath.name}")
                continue

            dest_display = reply_data["to_name"] or reply_data["to_phone"]
            logging.info(f"Sending to: {dest_display} ({reply_data['to_phone']})")

            result = send_whatsapp_message(config, reply_data["to_phone"], reply_data["reply"])

            if result["success"]:
                logging.info(f"SUCCESS — Reply sent to {dest_display}")
                logging.info(f"Message ID: {result['message_id']}")
                filepath.rename(DONE / filepath.name)
                logging.info(f"Moved to Done/: {filepath.name}")
                update_dashboard(sent=1)
            else:
                logging.error(f"FAILED — {result.get('error', 'unknown')}")

            logging.info("=" * 50)

        except Exception as e:
            logging.error(f"Error processing {filepath.name}: {e}")


# ══════════════════════════════════════════════════════════════════
#  MAIN LOOP
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    NEEDS_ACTION_WA.mkdir(parents=True, exist_ok=True)
    PENDING_APPROVAL.mkdir(exist_ok=True)
    APPROVED.mkdir(exist_ok=True)
    DONE.mkdir(exist_ok=True)

    config = load_wa_config()

    print("=" * 55)
    print("  WHATSAPP WATCHER + AUTO-REPLY")
    print("  Silver Tier AI Employee")
    print("=" * 55)

    if not config:
        print("  ERROR: wa_config.json not valid. Exiting.")
        exit(1)

    # Verify API connection
    api_ok = verify_api_connection(config)
    if api_ok:
        print("  API Status: CONNECTED")
    else:
        print("  API Status: FAILED (check token / phone_number_id)")
        print("  Continuing in manual-draft mode...")

    # Start webhook server for incoming messages
    start_webhook_server(config)

    print(f"  Draft generation: Needs_Action/WhatsApp/ every {DRAFT_INTERVAL}s")
    print(f"  Send check: Approved/DRAFT_WHATSAPP_* every {PUBLISH_INTERVAL}s")
    print(f"  Webhook: port {config.get('webhook_port', 5001)}")
    print("=" * 55)
    print("  Press Ctrl+C to stop\n")

    tick = 0
    while True:
        try:
            if tick % DRAFT_INTERVAL == 0:
                process_incoming_messages()
            if tick % PUBLISH_INTERVAL == 0:
                process_approved_whatsapp(config)
        except Exception as e:
            logging.error(f"Loop error: {e}")
        time.sleep(1)
        tick += 1
