"""
Twitter (X) Poster — Gold Tier AI Employee
Automates posting tweets and fetching mentions via X API v2.

Pipeline:
  Needs_Action/Twitter/TASK_twitter_*.md
    → (auto_post: true) → post immediately
    → (default)         → Pending_Approval/DRAFT_TWITTER_*.md → human → Approved/ → post
  Mentions: manual paste to Needs_Action/Twitter/MENTION_*.md → parsed + dispatched

Auth: OAuth 1.0a User Context (X Free Tier)
Config: twitter_config.json
"""
import json
import time
import re
import logging
import hmac
import hashlib
import base64
import urllib.parse
from pathlib import Path
from datetime import datetime

import requests
from requests_oauthlib import OAuth1

logging.basicConfig(level=logging.INFO, format='%(asctime)s [TWITTER] %(message)s')

VAULT = Path(__file__).parent.parent
NEEDS_ACTION = VAULT / "Needs_Action" / "Twitter"
PENDING_APPROVAL = VAULT / "Pending_Approval"
APPROVED = VAULT / "Approved"
DONE = VAULT / "Done"
LOGS_DIR = VAULT / "Logs"
DASHBOARD = VAULT / "Dashboard.md"
CONFIG_FILE = VAULT / "twitter_config.json"
TWITTER_LOG = LOGS_DIR / "twitter_log.md"

API_BASE = "https://api.twitter.com/2"
INTERVAL = 30
MAX_TWEET_LENGTH = 280


# ══════════════════════════════════════════════════════════════════
#  AUTH
# ══════════════════════════════════════════════════════════════════

def load_config():
    if not CONFIG_FILE.exists():
        logging.error("twitter_config.json not found.")
        return None
    try:
        cfg = json.loads(CONFIG_FILE.read_text())
        required = ("consumer_key", "consumer_secret", "access_token", "access_token_secret")
        for k in required:
            if k not in cfg:
                logging.error(f"twitter_config.json missing: {k}")
                return None
        return cfg
    except Exception as e:
        logging.error(f"Config error: {e}")
        return None


def get_auth(cfg):
    return OAuth1(
        cfg["consumer_key"],
        cfg["consumer_secret"],
        cfg["access_token"],
        cfg["access_token_secret"],
    )


# ══════════════════════════════════════════════════════════════════
#  TWITTER API CALLS
# ══════════════════════════════════════════════════════════════════

def post_tweet(auth, text: str) -> dict:
    """Post a tweet via X API v2."""
    if len(text) > MAX_TWEET_LENGTH:
        text = text[:MAX_TWEET_LENGTH - 3] + "..."
        logging.warning(f"Tweet truncated to {MAX_TWEET_LENGTH} chars")

    resp = requests.post(
        f"{API_BASE}/tweets",
        auth=auth,
        json={"text": text},
        headers={"Content-Type": "application/json"},
        timeout=15,
    )

    if resp.status_code == 201:
        data = resp.json().get("data", {})
        tweet_id = data.get("id", "unknown")
        logging.info(f"✅ Tweet posted — ID: {tweet_id}")
        return {"success": True, "tweet_id": tweet_id}
    elif resp.status_code == 403:
        err = resp.json().get("detail", resp.text)
        logging.error(f"❌ 403 Forbidden (likely Free Tier limit): {err}")
        return {"success": False, "error": f"403: {err}"}
    elif resp.status_code == 429:
        logging.error("❌ Rate limited — try again later")
        return {"success": False, "error": "429 Rate Limited"}
    else:
        logging.error(f"❌ Twitter API error {resp.status_code}: {resp.text}")
        return {"success": False, "error": resp.text}


def delete_tweet(auth, tweet_id: str) -> dict:
    """Delete a tweet by ID."""
    resp = requests.delete(f"{API_BASE}/tweets/{tweet_id}", auth=auth, timeout=15)
    if resp.status_code == 200:
        logging.info(f"✅ Tweet deleted: {tweet_id}")
        return {"success": True}
    else:
        return {"success": False, "error": resp.text}


def get_me(auth) -> dict:
    """Get authenticated user info."""
    resp = requests.get(f"{API_BASE}/users/me", auth=auth, timeout=15)
    if resp.status_code == 200:
        return resp.json().get("data", {})
    return {}


def fetch_mentions(auth, user_id: str, since_id: str = None) -> list:
    """Fetch recent mentions (requires Basic+ tier)."""
    params = {"max_results": 10, "tweet.fields": "created_at,author_id,text"}
    if since_id:
        params["since_id"] = since_id

    resp = requests.get(
        f"{API_BASE}/users/{user_id}/mentions",
        auth=auth, params=params, timeout=15,
    )

    if resp.status_code == 200:
        return resp.json().get("data", [])
    elif resp.status_code == 403:
        logging.warning("Mentions API requires Basic+ tier — using manual file-based mentions")
        return []
    else:
        logging.error(f"Mentions error {resp.status_code}: {resp.text}")
        return []


# ══════════════════════════════════════════════════════════════════
#  TASK FILE PARSING
# ══════════════════════════════════════════════════════════════════

def parse_task_file(filepath):
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    data = {"tweet": "", "auto_post": False, "action": "post"}

    for line in text.splitlines():
        if line.startswith("tweet:") or line.startswith("text:"):
            data["tweet"] = line.split(":", 1)[1].strip()
        elif line.startswith("auto_post:"):
            data["auto_post"] = line.split(":", 1)[1].strip().lower() in ("true", "yes", "1")
        elif line.startswith("action:"):
            data["action"] = line.split(":", 1)[1].strip().lower()
        elif line.startswith("tweet_id:"):
            data["tweet_id"] = line.split(":", 1)[1].strip()

    # If no tweet: field, use body after ---
    if not data["tweet"]:
        match = re.search(r"---\n(.+?)(?:\n---|\Z)", text, re.DOTALL)
        if match:
            data["tweet"] = match.group(1).strip()

    return data


def parse_mention_file(filepath):
    """Parse manually pasted mention for Odoo dispatch."""
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    data = {"from": "", "text": "", "commands": []}

    for line in text.splitlines():
        if line.startswith("from:"):
            data["from"] = line.split(":", 1)[1].strip()
        elif line.startswith("text:"):
            data["text"] = line.split(":", 1)[1].strip()

    # Detect Odoo-like commands: "Create Invoice for $100 for Acme Corp"
    inv_match = re.search(
        r"create\s+invoice.*?\$?([\d,.]+).*?for\s+(.+)",
        data["text"], re.IGNORECASE
    )
    if inv_match:
        data["commands"].append({
            "type": "odoo_invoice",
            "amount": inv_match.group(1).replace(",", ""),
            "partner": inv_match.group(2).strip(),
        })

    return data


# ══════════════════════════════════════════════════════════════════
#  LOGGING
# ══════════════════════════════════════════════════════════════════

def log_result(task_name, action, result, status="OK"):
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    if not TWITTER_LOG.exists():
        TWITTER_LOG.write_text(
            "# Twitter (X) Integration Log\n\n"
            "| Timestamp | Task | Action | Status | Details |\n"
            "|---|---|---|---|---|\n",
            encoding="utf-8",
        )
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    details = str(result)[:100]
    row = f"| {now} | {task_name} | {action} | {status} | {details} |\n"
    with open(TWITTER_LOG, "a", encoding="utf-8") as f:
        f.write(row)


def update_dashboard():
    if not DASHBOARD.exists():
        return
    text = DASHBOARD.read_text(encoding="utf-8")
    match = re.search(r"Tweets Posted\*\*:\s*(\d+)", text)
    if match:
        count = int(match.group(1)) + 1
        text = text.replace(match.group(0), f"Tweets Posted**: {count}")
        DASHBOARD.write_text(text, encoding="utf-8")


# ══════════════════════════════════════════════════════════════════
#  PROCESS TASK FILES
# ══════════════════════════════════════════════════════════════════

def process_tasks():
    NEEDS_ACTION.mkdir(parents=True, exist_ok=True)
    task_files = sorted(NEEDS_ACTION.glob("TASK_twitter_*.md"))

    if not task_files:
        return

    cfg = load_config()
    if not cfg:
        return
    auth = get_auth(cfg)

    for filepath in task_files:
        try:
            logging.info(f"Processing: {filepath.name}")
            task = parse_task_file(filepath)

            if task["action"] == "delete" and task.get("tweet_id"):
                result = delete_tweet(auth, task["tweet_id"])
                log_result(filepath.name, "delete", result,
                           "OK" if result["success"] else "ERROR")
                filepath.rename(DONE / filepath.name)
                continue

            if not task["tweet"]:
                logging.warning(f"No tweet text in {filepath.name}")
                continue

            if task["auto_post"]:
                # Post immediately
                result = post_tweet(auth, task["tweet"])
                if result["success"]:
                    result_path = DONE / filepath.name.replace("TASK_twitter_", "TWITTER_PUBLISHED_")
                    result_path.write_text(
                        f"# Tweet Published\n\n"
                        f"**Tweet ID:** {result['tweet_id']}\n"
                        f"**Posted:** {datetime.now().isoformat()}\n\n"
                        f"---\n{task['tweet']}\n",
                        encoding="utf-8",
                    )
                    update_dashboard()
                log_result(filepath.name, "auto_post", result,
                           "OK" if result["success"] else "ERROR")
                filepath.rename(DONE / filepath.name)
            else:
                # Draft for HITL approval
                draft_name = filepath.name.replace("TASK_twitter_", "DRAFT_TWITTER_")
                draft_path = PENDING_APPROVAL / draft_name
                draft_content = f"""---
type: twitter_post
generated: {datetime.now().isoformat()}
status: pending_approval
---

## Tweet Draft

{task['tweet']}

---

**Character count:** {len(task['tweet'])}/{MAX_TWEET_LENGTH}

## Actions
- [ ] Approve — move to Approved/ to post
- [ ] Edit tweet text above before approving
- [ ] Reject — move to Rejected/ to discard
"""
                PENDING_APPROVAL.mkdir(exist_ok=True)
                draft_path.write_text(draft_content, encoding="utf-8")
                logging.info(f"✅ Draft saved: {draft_name}")
                log_result(filepath.name, "draft", {"draft": draft_name}, "OK")
                filepath.rename(DONE / filepath.name)

        except Exception as e:
            logging.error(f"Error processing {filepath.name}: {e}")
            log_result(filepath.name, "error", str(e), "ERROR")


def process_approved_tweets():
    """Publish tweets that have been moved to Approved/."""
    draft_files = list(APPROVED.glob("DRAFT_TWITTER_*.md"))
    if not draft_files:
        return

    cfg = load_config()
    if not cfg:
        return
    auth = get_auth(cfg)

    for filepath in draft_files:
        try:
            text = filepath.read_text(encoding="utf-8", errors="ignore")
            match = re.search(r"## Tweet Draft\n\n(.+?)\n\n---", text, re.DOTALL)
            if not match:
                logging.error(f"Could not extract tweet from {filepath.name}")
                continue

            tweet_text = match.group(1).strip()
            result = post_tweet(auth, tweet_text)

            if result["success"]:
                pub_path = DONE / filepath.name.replace("DRAFT_TWITTER_", "TWITTER_PUBLISHED_")
                pub_path.write_text(
                    f"# Tweet Published\n\n"
                    f"**Tweet ID:** {result['tweet_id']}\n"
                    f"**Published:** {datetime.now().isoformat()}\n\n"
                    f"---\n{tweet_text}\n",
                    encoding="utf-8",
                )
                update_dashboard()
                logging.info(f"✅ Approved tweet published: {result['tweet_id']}")

            filepath.rename(DONE / filepath.name)
            log_result(filepath.name, "approved_post", result,
                       "OK" if result["success"] else "ERROR")

        except Exception as e:
            logging.error(f"Error publishing {filepath.name}: {e}")


def process_mentions():
    """Process manually pasted mention files for Odoo command dispatch."""
    mention_files = list(NEEDS_ACTION.glob("MENTION_*.md"))
    if not mention_files:
        return

    for filepath in mention_files:
        try:
            mention = parse_mention_file(filepath)

            for cmd in mention.get("commands", []):
                if cmd["type"] == "odoo_invoice":
                    odoo_dir = VAULT / "Needs_Action" / "Odoo"
                    odoo_dir.mkdir(parents=True, exist_ok=True)
                    ts = int(time.time())
                    odoo_task = odoo_dir / f"TASK_odoo_twitter_{ts}.md"
                    odoo_task.write_text(
                        f"skill: create_invoice\n"
                        f"partner: {cmd['partner']}\n"
                        f"amount: {cmd['amount']}\n"
                        f"description: Invoice from Twitter mention by {mention['from']}\n",
                        encoding="utf-8",
                    )
                    logging.info(f"📦 Odoo task dispatched from mention: {odoo_task.name}")

            filepath.rename(DONE / filepath.name)
            log_result(filepath.name, "mention_dispatch", mention["commands"], "OK")

        except Exception as e:
            logging.error(f"Error processing mention {filepath.name}: {e}")


# ══════════════════════════════════════════════════════════════════
#  MAIN LOOP
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import sys

    if "--verify" in sys.argv:
        cfg = load_config()
        if cfg:
            auth = get_auth(cfg)
            me = get_me(auth)
            if me:
                print(f"✅ Authenticated as @{me.get('username', '?')} (ID: {me.get('id', '?')})")
            else:
                print("❌ Auth failed — check twitter_config.json")
        sys.exit()

    if "--mentions" in sys.argv:
        cfg = load_config()
        if cfg:
            auth = get_auth(cfg)
            me = get_me(auth)
            if me:
                mentions = fetch_mentions(auth, me["id"])
                for m in mentions:
                    print(f"  @{m.get('author_id','?')}: {m['text'][:100]}")
                if not mentions:
                    print("  No mentions (or Free Tier — use manual MENTION_*.md files)")
        sys.exit()

    NEEDS_ACTION.mkdir(parents=True, exist_ok=True)
    PENDING_APPROVAL.mkdir(exist_ok=True)
    APPROVED.mkdir(exist_ok=True)
    DONE.mkdir(exist_ok=True)

    print("🚀 Twitter Poster STARTED — Watching Needs_Action/Twitter/ every 30s")
    print("   Verify auth: python3 watchers/twitter_poster.py --verify")
    print("   Check mentions: python3 watchers/twitter_poster.py --mentions")
    print("   Press Ctrl+C to stop")

    tick = 0
    while True:
        try:
            if tick % INTERVAL == 0:
                process_tasks()
                process_mentions()
            if tick % 15 == 0:
                process_approved_tweets()
        except Exception as e:
            logging.error(f"Loop error: {e}")
        time.sleep(1)
        tick += 1
