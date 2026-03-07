"""
Twitter (X) Integration — Gold Tier AI Employee
Posts tweets via X API v2 (Free Tier: POST + DELETE + self-lookup only).

Pipeline:
  Needs_Action/Twitter/TASK_twitter_*.md
    → twitter_mcp generates draft in Pending_Approval/DRAFT_TWITTER_*.md
      → (you move to Approved/) → twitter_mcp publishes tweet → Done/

  Needs_Action/Twitter/MENTION_*.md  (manually pasted mentions)
    → twitter_mcp parses for Odoo commands → dispatches to Needs_Action/Odoo/

  post_odoo_update(event, details) — auto-tweet when Odoo tasks complete

Also supports: python3 mcp_servers/twitter_mcp.py --test  (verify API keys)
"""
import time
import re
import json
import logging
import sys
import shutil
from pathlib import Path
from datetime import datetime

from requests_oauthlib import OAuth1Session

logging.basicConfig(level=logging.INFO, format='%(asctime)s [TWITTER] %(message)s')

VAULT = Path(__file__).parent.parent
NEEDS_ACTION = VAULT / "Needs_Action"
TWITTER_QUEUE = NEEDS_ACTION / "Twitter"
PENDING_APPROVAL = VAULT / "Pending_Approval"
APPROVED = VAULT / "Approved"
DONE = VAULT / "Done"
DASHBOARD = VAULT / "Dashboard.md"
LOGS_DIR = VAULT / "Logs"
TWITTER_LOG = LOGS_DIR / "twitter_log.md"
CONFIG_FILE = VAULT / "twitter_config.json"

SCAN_INTERVAL = 30  # seconds


# ══════════════════════════════════════════════════════════════════
#  PERSISTENT LOG — Logs/twitter_log.md
# ══════════════════════════════════════════════════════════════════

def twitter_log(message: str, level: str = "INFO"):
    """Append a timestamped entry to Logs/twitter_log.md."""
    LOGS_DIR.mkdir(exist_ok=True)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    icon = {"INFO": "->", "OK": "OK", "FAIL": "!!", "WARN": "??", "TASK": "##"}
    tag = icon.get(level, "->")
    entry = f"| {now} | {tag} | {message} |\n"

    if not TWITTER_LOG.exists():
        header = (
            "# Twitter (X) Integration — Execution Log\n\n"
            "| Timestamp | St | Event |\n"
            "|---|---|---|\n"
        )
        TWITTER_LOG.write_text(header, encoding="utf-8")

    with open(TWITTER_LOG, "a", encoding="utf-8") as f:
        f.write(entry)

    logging.info(message)


# ══════════════════════════════════════════════════════════════════
#  TWITTER API CLIENT (OAuth 1.0a User Context — X Free Tier)
# ══════════════════════════════════════════════════════════════════

class TwitterClient:
    """X API v2 client using OAuth 1.0a (User Context).
    Free tier supports: POST tweets, DELETE tweets, GET users/me."""

    def __init__(self):
        self.config = self._load_config()
        self.session = OAuth1Session(
            client_key=self.config["consumer_key"],
            client_secret=self.config["consumer_secret"],
            resource_owner_key=self.config["access_token"],
            resource_owner_secret=self.config["access_token_secret"],
        )
        self.tweet_endpoint = self.config.get("tweet_endpoint", "https://api.x.com/2/tweets")
        self.user_endpoint = self.config.get("user_endpoint", "https://api.x.com/2/users/me")

    def _load_config(self) -> dict:
        if not CONFIG_FILE.exists():
            raise FileNotFoundError(f"Missing {CONFIG_FILE}. Create twitter_config.json first.")
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))

    def post_tweet(self, text: str) -> dict:
        """Post a tweet via v2 API. Returns API response dict."""
        payload = {"text": text}
        resp = self.session.post(self.tweet_endpoint, json=payload)
        result = resp.json()

        if resp.status_code in (200, 201):
            tweet_id = result.get("data", {}).get("id", "unknown")
            twitter_log(f"Tweet posted: ID={tweet_id} — {text[:60]}...", "OK")
            return {"status": "success", "tweet_id": tweet_id, "text": text}
        elif resp.status_code == 402:
            twitter_log(
                "Tweet BLOCKED (402 CreditsDepleted) — Free tier POST credits not "
                "allocated. Add payment method at developer.x.com or submit support "
                "ticket. Draft saved for auto-retry.", "WARN"
            )
            return {"status": "credits_depleted", "http_code": 402, "error": "CreditsDepleted", "text": text}
        else:
            error_detail = result.get("detail", result.get("title", str(result)))
            twitter_log(f"Tweet FAILED ({resp.status_code}): {error_detail}", "FAIL")
            return {"status": "error", "http_code": resp.status_code, "error": error_detail}

    def delete_tweet(self, tweet_id: str) -> dict:
        """Delete a tweet by ID."""
        resp = self.session.delete(f"{self.tweet_endpoint}/{tweet_id}")
        if resp.status_code in (200, 204):
            twitter_log(f"Tweet deleted: ID={tweet_id}", "OK")
            return {"status": "success", "deleted_id": tweet_id}
        result = resp.json()
        twitter_log(f"Delete FAILED ({resp.status_code}): {result}", "FAIL")
        return {"status": "error", "http_code": resp.status_code, "error": str(result)}

    def get_me(self) -> dict:
        """Get authenticated user info (self-lookup)."""
        resp = self.session.get(self.user_endpoint)
        if resp.status_code == 200:
            data = resp.json().get("data", {})
            twitter_log(f"User lookup: @{data.get('username', '?')} (ID={data.get('id', '?')})", "OK")
            return {"status": "success", "user": data}
        result = resp.json()
        twitter_log(f"User lookup FAILED ({resp.status_code}): {result}", "FAIL")
        return {"status": "error", "http_code": resp.status_code, "error": str(result)}

    def test_connection(self) -> dict:
        """Test API keys by calling GET /2/users/me."""
        try:
            result = self.get_me()
            if result["status"] == "success":
                return {
                    "status": "connected",
                    "username": result["user"].get("username", "unknown"),
                    "user_id": result["user"].get("id", "unknown"),
                    "name": result["user"].get("name", "unknown"),
                }
            return {"status": "auth_failed", "error": result.get("error", "Unknown error")}
        except Exception as e:
            return {"status": "error", "error": str(e)}


# ══════════════════════════════════════════════════════════════════
#  TWEET TASK PROCESSOR
# ══════════════════════════════════════════════════════════════════

def parse_twitter_task(filepath: Path) -> dict:
    """Parse a TASK_twitter_*.md file."""
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    task = {
        "title": "",
        "priority": "medium",
        "body": text.strip(),
        "raw": text,
        "filepath": filepath,
        "auto_post": False,
    }

    for line in text.splitlines():
        if line.startswith("task:"):
            task["title"] = line.split("task:", 1)[1].strip()
        elif line.startswith("priority:"):
            task["priority"] = line.split("priority:", 1)[1].strip()
        elif line.startswith("auto_post:"):
            task["auto_post"] = line.split("auto_post:", 1)[1].strip().lower() == "true"

    # Extract body after frontmatter
    match = re.search(r"---\n(.*)", text, re.DOTALL)
    if match:
        body = match.group(1).strip()
        if body:
            task["body"] = body

    if not task["title"]:
        task["title"] = filepath.stem.replace("TASK_twitter_", "").replace("_", " ")

    return task


def process_twitter_task(filepath: Path, client: TwitterClient):
    """Process a TASK_twitter_*.md file.
    If auto_post: true → post immediately.
    Otherwise → generate draft in Pending_Approval/ for HITL."""
    twitter_log(f"{'='*50}", "TASK")
    twitter_log(f"NEW TWITTER TASK: {filepath.name}", "TASK")

    task = parse_twitter_task(filepath)
    twitter_log(f"Title: {task['title']} | Priority: {task['priority']} | Auto: {task['auto_post']}")

    tweet_text = task["body"]

    # Truncate to 280 chars (X limit)
    if len(tweet_text) > 280:
        tweet_text = tweet_text[:277] + "..."
        twitter_log("Tweet truncated to 280 chars", "WARN")

    if task["auto_post"]:
        # Post immediately (used by Odoo auto-updates)
        result = client.post_tweet(tweet_text)
        _save_result(task, result)
        filepath.rename(DONE / filepath.name)
        if result["status"] == "success":
            update_dashboard("tweet_posted")
    else:
        # HITL: generate draft for approval
        ts = int(time.time())
        draft_name = f"DRAFT_TWITTER_{ts}.md"
        draft_path = PENDING_APPROVAL / draft_name

        draft_content = f"""---
type: twitter_draft
task: {task['title']}
source: {filepath.name}
generated: {datetime.now().isoformat()}
char_count: {len(tweet_text)}
---

# Twitter Draft

**Tweet text ({len(tweet_text)} chars):**

{tweet_text}

---
*Move this file to Approved/ to publish. Edit the tweet text above before approving if needed.*
"""
        draft_path.write_text(draft_content, encoding="utf-8")
        twitter_log(f"Draft created: {draft_name} ({len(tweet_text)} chars)", "OK")

        # Move task to Done (draft is now in Pending_Approval)
        filepath.rename(DONE / filepath.name)

    twitter_log(f"{'='*50}", "TASK")


# ══════════════════════════════════════════════════════════════════
#  MENTION SIMULATION (file-based workaround for Free tier)
# ══════════════════════════════════════════════════════════════════

def parse_mention_file(filepath: Path) -> dict:
    """Parse a MENTION_*.md file with manually pasted mention."""
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    mention = {
        "from": "",
        "mention_text": "",
        "raw": text,
        "filepath": filepath,
    }

    for line in text.splitlines():
        if line.startswith("from:"):
            mention["from"] = line.split("from:", 1)[1].strip()
        elif line.startswith("mention_text:"):
            mention["mention_text"] = line.split("mention_text:", 1)[1].strip()

    return mention


def process_mention_file(filepath: Path):
    """Parse a mention file and dispatch Odoo commands if detected."""
    twitter_log(f"Processing mention: {filepath.name}", "TASK")

    mention = parse_mention_file(filepath)
    text = mention["mention_text"].lower()

    twitter_log(f"From: {mention['from']} | Text: {mention['mention_text'][:80]}")

    # Detect Odoo commands: "Create Invoice for $100 for Acme Corp"
    invoice_match = re.search(
        r"create\s+invoice\s+(?:for\s+)?\$?([\d,.]+)\s*(?:for\s+(.+))?",
        text, re.IGNORECASE
    )

    if invoice_match:
        amount = invoice_match.group(1).replace(",", "")
        partner = (invoice_match.group(2) or "Unknown").strip()
        _dispatch_odoo_from_mention(mention, "create_invoice", amount, partner)
    else:
        # Check for other Odoo commands
        if "journal entry" in text:
            _dispatch_odoo_from_mention(mention, "journal_entry", "0", "")
        elif "balance" in text or "report" in text:
            _dispatch_odoo_from_mention(mention, "financial_report", "0", "")
        else:
            twitter_log(f"No actionable command detected in mention from {mention['from']}", "WARN")

    # Move mention to Done
    filepath.rename(DONE / filepath.name)
    twitter_log(f"Mention processed and moved to Done/")


def _dispatch_odoo_from_mention(mention: dict, skill: str, amount: str, partner: str):
    """Create an Odoo task from a parsed Twitter mention."""
    odoo_dir = NEEDS_ACTION / "Odoo"
    odoo_dir.mkdir(parents=True, exist_ok=True)

    ts = int(time.time())
    task_content = f"""---
task: Twitter mention from {mention['from']} — {skill}
priority: high
skill: {skill}
source: twitter_mention
---
Dispatched from Twitter mention by {mention['from']}:
"{mention['mention_text']}"

partner: {partner}
amount: {amount}
"""
    task_path = odoo_dir / f"TASK_odoo_twitter_{ts}.md"
    task_path.write_text(task_content, encoding="utf-8")
    twitter_log(f"Odoo task dispatched: {task_path.name} (skill={skill}, amount={amount})", "OK")


# ══════════════════════════════════════════════════════════════════
#  ODOO AUTO-TWEET — post when Odoo tasks complete
# ══════════════════════════════════════════════════════════════════

def post_odoo_update(client: TwitterClient, event_type: str, details: str) -> dict:
    """Auto-tweet when an Odoo event completes.
    Example: post_odoo_update(client, "Invoice Created", "Invoice #123 for $500 — Acme Corp")
    """
    tweet_text = f"{event_type}: {details}"
    if len(tweet_text) > 280:
        tweet_text = tweet_text[:277] + "..."
    return client.post_tweet(tweet_text)


# ══════════════════════════════════════════════════════════════════
#  APPROVED DRAFT PROCESSOR
# ══════════════════════════════════════════════════════════════════

def process_approved_drafts(client: TwitterClient):
    """Scan Approved/ for DRAFT_TWITTER_*.md and publish them."""
    APPROVED.mkdir(exist_ok=True)
    drafts = sorted(APPROVED.glob("DRAFT_TWITTER_*.md"))

    for draft_path in drafts:
        twitter_log(f"Publishing approved draft: {draft_path.name}", "TASK")

        text = draft_path.read_text(encoding="utf-8", errors="ignore")

        # Extract tweet text: everything between the "**Tweet text" line and the "---" separator
        tweet_text = ""
        lines = text.splitlines()
        capture = False
        captured = []
        for line in lines:
            if line.startswith("**Tweet text"):
                capture = True
                continue
            if capture:
                if line.strip() == "---":
                    break
                if line.strip():
                    captured.append(line)
        tweet_text = "\n".join(captured).strip()

        if not tweet_text:
            # Fallback: grab the body between second --- and third ---
            parts = text.split("---")
            if len(parts) >= 3:
                tweet_text = parts[2].strip()
                # Remove the header line if present
                tweet_lines = tweet_text.splitlines()
                cleaned = []
                for tl in tweet_lines:
                    if tl.startswith("#") or tl.startswith("**") or tl.startswith("*Move"):
                        continue
                    if tl.strip():
                        cleaned.append(tl)
                tweet_text = "\n".join(cleaned).strip()

        if not tweet_text:
            twitter_log(f"Could not extract tweet text from {draft_path.name}", "FAIL")
            draft_path.rename(DONE / f"FAILED_{draft_path.name}")
            continue

        # Truncate
        if len(tweet_text) > 280:
            tweet_text = tweet_text[:277] + "..."

        result = client.post_tweet(tweet_text)

        if result["status"] == "success":
            # Save result and move to Done
            _save_draft_result(draft_path, result)
            draft_path.rename(DONE / draft_path.name)
            update_dashboard("tweet_posted")
        elif result["status"] == "credits_depleted":
            # Keep in Approved/ — will auto-retry next scan cycle
            twitter_log(f"Draft kept in Approved/ for auto-retry: {draft_path.name}", "WARN")
        else:
            twitter_log(f"Failed to publish draft: {result.get('error', 'unknown')}", "FAIL")
            # Keep in Approved for retry on next scan


# ══════════════════════════════════════════════════════════════════
#  HELPERS
# ══════════════════════════════════════════════════════════════════

def _save_result(task: dict, result: dict):
    """Save tweet result to Done/."""
    ts = int(time.time())
    status = result.get("status", "unknown")
    result_md = f"""---
type: twitter_result
task: {task['title']}
status: {status}
tweet_id: {result.get('tweet_id', 'N/A')}
generated: {datetime.now().isoformat()}
---

# Twitter Post Result: {task['title']}

**Status:** {status}
**Tweet ID:** {result.get('tweet_id', 'N/A')}
**Posted:** {datetime.now().strftime('%Y-%m-%d %H:%M')}

## Tweet Text

{result.get('text', 'N/A')}

## API Response

```json
{json.dumps(result, indent=2, default=str)}
```

---
*Processed by AI Employee — Twitter Integration*
"""
    result_path = DONE / f"TWITTER_RESULT_{ts}.md"
    result_path.write_text(result_md, encoding="utf-8")


def _save_draft_result(draft_path: Path, result: dict):
    """Save approved draft result."""
    ts = int(time.time())
    result_md = f"""---
type: twitter_result
source: {draft_path.name}
status: {result.get('status', 'unknown')}
tweet_id: {result.get('tweet_id', 'N/A')}
generated: {datetime.now().isoformat()}
---

# Approved Tweet Published

**Tweet ID:** {result.get('tweet_id', 'N/A')}
**Published:** {datetime.now().strftime('%Y-%m-%d %H:%M')}

---
*Published by AI Employee — Twitter Integration*
"""
    result_path = DONE / f"TWITTER_PUBLISHED_{ts}.md"
    result_path.write_text(result_md, encoding="utf-8")


# ══════════════════════════════════════════════════════════════════
#  DASHBOARD UPDATER
# ══════════════════════════════════════════════════════════════════

def update_dashboard(event: str):
    """Update Dashboard.md with Twitter activity."""
    if not DASHBOARD.exists():
        return
    try:
        text = DASHBOARD.read_text(encoding="utf-8")

        if event == "tweet_posted":
            # Update Tweets Posted counter
            tweet_match = re.search(r"\*\*Tweets Posted\*\*:\s*(\d+)", text)
            if tweet_match:
                old = int(tweet_match.group(1))
                text = text.replace(
                    f"**Tweets Posted**: {old}",
                    f"**Tweets Posted**: {old + 1}"
                )

        # Update Done count
        done_count = len(list(DONE.glob("*"))) if DONE.exists() else 0
        text = re.sub(r"\*\*Done Items\*\*:\s*\d+", f"**Done Items**: {done_count}", text)

        # Add to recent activity
        today = datetime.now().strftime("%Y-%m-%d")
        activity_marker = "## Recent Activity\n"
        if activity_marker in text:
            new_entry = f"- [{today}] Twitter: {event}\n"
            text = text.replace(activity_marker, activity_marker + new_entry)

        text = re.sub(r"last_updated:\s*\d{4}-\d{2}-\d{2}", f"last_updated: {today}", text)
        DASHBOARD.write_text(text, encoding="utf-8")
        twitter_log("Dashboard.md updated")
    except Exception as e:
        twitter_log(f"Dashboard update error: {e}", "FAIL")


# ══════════════════════════════════════════════════════════════════
#  WATCHER LOOP
# ══════════════════════════════════════════════════════════════════

def scan_twitter_tasks() -> list:
    """Scan Needs_Action/Twitter/ for TASK_twitter_*.md files."""
    TWITTER_QUEUE.mkdir(parents=True, exist_ok=True)
    return sorted(TWITTER_QUEUE.glob("TASK_twitter_*.md"))


def scan_mention_files() -> list:
    """Scan Needs_Action/Twitter/ for MENTION_*.md files."""
    TWITTER_QUEUE.mkdir(parents=True, exist_ok=True)
    return sorted(TWITTER_QUEUE.glob("MENTION_*.md"))


if __name__ == "__main__":
    TWITTER_QUEUE.mkdir(parents=True, exist_ok=True)
    PENDING_APPROVAL.mkdir(exist_ok=True)
    APPROVED.mkdir(exist_ok=True)
    DONE.mkdir(exist_ok=True)
    LOGS_DIR.mkdir(exist_ok=True)

    # --test flag: test connection and exit
    if "--test" in sys.argv:
        print("Testing Twitter (X) API connection...\n")
        client = TwitterClient()
        info = client.test_connection()
        print(json.dumps(info, indent=2))
        if info.get("status") == "connected":
            print(f"\nConnected as @{info['username']} (ID={info['user_id']})")
            twitter_log(f"Connection test PASSED — @{info['username']}", "OK")
        else:
            print(f"\nConnection failed: {info}")
            twitter_log(f"Connection test FAILED: {info}", "FAIL")
        sys.exit(0)

    # --tweet "text" flag: post a single tweet and exit
    if "--tweet" in sys.argv:
        idx = sys.argv.index("--tweet")
        if idx + 1 < len(sys.argv):
            tweet_text = sys.argv[idx + 1]
            client = TwitterClient()
            result = client.post_tweet(tweet_text)
            print(json.dumps(result, indent=2))
            if result["status"] == "success":
                update_dashboard("tweet_posted")
            sys.exit(0 if result["status"] == "success" else 1)
        else:
            print("Usage: python3 mcp_servers/twitter_mcp.py --tweet \"Your tweet text\"")
            sys.exit(1)

    print("=" * 60)
    print("  TWITTER (X) INTEGRATION")
    print("  Gold Tier AI Employee — Free Tier")
    print("=" * 60)
    print(f"  Scan: Needs_Action/Twitter/ every {SCAN_INTERVAL}s")
    print(f"  Approved drafts: Approved/DRAFT_TWITTER_*.md")
    print(f"  Log: Logs/twitter_log.md")
    print(f"  Skills: post_tweet, mention_dispatch, odoo_update")
    print("=" * 60)
    print("  Drop a TASK_twitter_*.md in Needs_Action/Twitter/ to start")
    print("  Or paste a MENTION_*.md to simulate incoming mentions")
    print("  Test: python3 mcp_servers/twitter_mcp.py --test")
    print("  Post:  python3 mcp_servers/twitter_mcp.py --tweet \"Hello\"")
    print("  Press Ctrl+C to stop\n")

    # Initialize client
    client = TwitterClient()
    conn = client.test_connection()
    if conn.get("status") == "connected":
        print(f"  Authenticated as @{conn['username']}\n")
    else:
        print(f"  WARNING: Auth check failed — {conn.get('error', 'unknown')}")
        print("  Will retry on each task.\n")

    twitter_log("Twitter Integration STARTED", "TASK")

    tick = 0
    while True:
        try:
            if tick % SCAN_INTERVAL == 0:
                # 1. Process tweet tasks
                tasks = scan_twitter_tasks()
                for task_file in tasks:
                    process_twitter_task(task_file, client)

                # 2. Process mention files
                mentions = scan_mention_files()
                for mention_file in mentions:
                    process_mention_file(mention_file)

                # 3. Check for approved drafts
                process_approved_drafts(client)

        except Exception as e:
            logging.error(f"Loop error: {e}")
            twitter_log(f"Loop error: {e}", "FAIL")
        time.sleep(1)
        tick += 1
