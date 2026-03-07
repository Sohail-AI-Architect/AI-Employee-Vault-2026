"""
LinkedIn Auto Poster — Silver Tier AI Employee
Two jobs running in one loop:

Job 1: Watch Needs_Action/LinkedIn/ every 30s
  - Read .md topic files
  - Generate professional LinkedIn post draft
  - Save to Pending_Approval/DRAFT_LINKEDIN_*.md
  - Move original to Done/

Job 2: Watch Approved/ every 15s
  - When DRAFT_LINKEDIN_*.md appears in Approved/
  - Publish to LinkedIn via API v2
  - Move to Done/
"""
import time
import re
import json
import logging
from pathlib import Path
from datetime import datetime

import requests

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')

VAULT = Path(__file__).parent.parent
NEEDS_ACTION_LI = VAULT / "Needs_Action" / "LinkedIn"
PENDING_APPROVAL = VAULT / "Pending_Approval"
APPROVED = VAULT / "Approved"
DONE = VAULT / "Done"
TOKEN_FILE = VAULT / "linkedin_token.json"
CONFIG_FILE = VAULT / "linkedin_config.json"

DRAFT_CHECK_INTERVAL = 30
PUBLISH_CHECK_INTERVAL = 15


# ── Draft Generation (template-based) ──────────────────────────

POST_TEMPLATES = {
    "tip": (
        "Here's something I've learned that might help you too:\n\n"
        "{content}\n\n"
        "What are your thoughts? I'd love to hear your perspective.\n\n"
        "#ProfessionalGrowth #Insights #LinkedIn"
    ),
    "story": (
        "A quick story that changed my perspective:\n\n"
        "{content}\n\n"
        "Has something similar happened to you? Share below.\n\n"
        "#CareerJourney #Lessons #Growth"
    ),
    "announcement": (
        "Excited to share some news:\n\n"
        "{content}\n\n"
        "Stay tuned for more updates!\n\n"
        "#Update #Milestone #Excited"
    ),
    "default": (
        "{content}\n\n"
        "What do you think? Drop your thoughts in the comments.\n\n"
        "#LinkedIn #Professional #Networking"
    ),
}


def parse_topic_file(filepath: Path) -> dict:
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    data = {"topic": "", "type": "default", "content": text.strip()}

    for line in text.splitlines():
        if line.startswith("topic:"):
            data["topic"] = line.split("topic:", 1)[1].strip()
        elif line.startswith("type:"):
            data["type"] = line.split("type:", 1)[1].strip()

    # Extract content after frontmatter
    match = re.search(r"---\n(.*)", text, re.DOTALL)
    if match:
        body = match.group(1).strip()
        if body:
            data["content"] = body

    return data


def generate_post(topic_data: dict) -> str:
    post_type = topic_data["type"]
    template = POST_TEMPLATES.get(post_type, POST_TEMPLATES["default"])
    post_body = template.format(content=topic_data["content"])

    draft = f"""---
type: linkedin_post
topic: {topic_data['topic']}
generated: {datetime.now().isoformat()}
status: pending_approval
---

## LinkedIn Post Draft

{post_body}

---

## Actions
- [ ] Approve — move this file to Approved/ to publish
- [ ] Edit the post above before approving
- [ ] Reject — move to Rejected/ to discard
"""
    return draft


def process_topic_files():
    NEEDS_ACTION_LI.mkdir(parents=True, exist_ok=True)
    topic_files = [f for f in NEEDS_ACTION_LI.glob("*.md")]
    if not topic_files:
        return

    for filepath in topic_files:
        try:
            logging.info(f"Reading topic: {filepath.name}")
            topic_data = parse_topic_file(filepath)
            draft_content = generate_post(topic_data)

            draft_name = f"DRAFT_LINKEDIN_{int(time.time())}_{filepath.stem}.md"
            draft_path = PENDING_APPROVAL / draft_name
            draft_path.write_text(draft_content, encoding="utf-8")
            logging.info(f"✅ LinkedIn draft saved: {draft_name}")

            done_path = DONE / filepath.name
            filepath.rename(done_path)
            logging.info(f"📁 Topic moved to Done/: {filepath.name}")

        except Exception as e:
            logging.error(f"Error processing {filepath.name}: {e}")


# ── LinkedIn Publishing ─────────────────────────────────────────

def load_linkedin_token() -> str:
    if not TOKEN_FILE.exists():
        logging.error(f"linkedin_token.json not found. Run setup_linkedin_auth.py first.")
        return None
    data = json.loads(TOKEN_FILE.read_text())
    return data.get("access_token")


def get_linkedin_user_id(token: str) -> str:
    resp = requests.get(
        "https://api.linkedin.com/v2/userinfo",
        headers={"Authorization": f"Bearer {token}"},
    )
    resp.raise_for_status()
    return resp.json()["sub"]


def publish_to_linkedin(token: str, user_id: str, post_text: str) -> bool:
    payload = {
        "author": f"urn:li:person:{user_id}",
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": post_text},
                "shareMediaCategory": "NONE",
            }
        },
        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
    }
    resp = requests.post(
        "https://api.linkedin.com/v2/ugcPosts",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-Restli-Protocol-Version": "2.0.0",
        },
        json=payload,
    )
    if resp.status_code in (200, 201):
        return True
    logging.error(f"LinkedIn API error {resp.status_code}: {resp.text}")
    return False


def extract_post_text(filepath: Path) -> str:
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    match = re.search(r"## LinkedIn Post Draft\n\n(.+?)\n\n---", text, re.DOTALL)
    if match:
        return match.group(1).strip()
    return None


def process_approved_linkedin():
    draft_files = list(APPROVED.glob("DRAFT_LINKEDIN_*.md"))
    if not draft_files:
        return

    token = load_linkedin_token()
    if not token:
        return

    try:
        user_id = get_linkedin_user_id(token)
    except Exception as e:
        logging.error(f"Failed to get LinkedIn user ID: {e}")
        return

    for filepath in draft_files:
        try:
            logging.info(f"Publishing: {filepath.name}")
            post_text = extract_post_text(filepath)

            if not post_text:
                logging.error(f"Could not extract post text from {filepath.name}")
                continue

            if publish_to_linkedin(token, user_id, post_text):
                logging.info(f"✅ LinkedIn post published successfully!")
                done_path = DONE / filepath.name
                filepath.rename(done_path)
                logging.info(f"📁 Moved to Done/: {filepath.name}")
            else:
                logging.error(f"❌ Failed to publish {filepath.name}")

        except Exception as e:
            logging.error(f"Error processing {filepath.name}: {e}")


# ── Main Loop ───────────────────────────────────────────────────

if __name__ == "__main__":
    NEEDS_ACTION_LI.mkdir(parents=True, exist_ok=True)
    PENDING_APPROVAL.mkdir(exist_ok=True)
    APPROVED.mkdir(exist_ok=True)
    DONE.mkdir(exist_ok=True)

    print("🚀 LinkedIn Auto Poster STARTED")
    print("   Draft generation: checking Needs_Action/LinkedIn/ every 30s")
    print("   Publishing: checking Approved/DRAFT_LINKEDIN_* every 15s")
    print("   Press Ctrl+C to stop")

    tick = 0
    while True:
        try:
            if tick % DRAFT_CHECK_INTERVAL == 0:
                process_topic_files()
            if tick % PUBLISH_CHECK_INTERVAL == 0:
                process_approved_linkedin()
        except Exception as e:
            logging.error(f"Loop error: {e}")
        time.sleep(1)
        tick += 1
