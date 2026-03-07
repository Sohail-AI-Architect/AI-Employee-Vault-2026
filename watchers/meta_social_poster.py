"""
Meta Social Poster — Gold Tier AI Employee
Facebook Page + Instagram Business posting with Human-in-the-Loop.

Job 1: Watch Needs_Action/Social/ every 30s
  - Read .md topic files + optional matching image
  - Generate professional post draft for FB + IG
  - Save to Pending_Approval/DRAFT_META_*.md

Job 2: Watch Approved/ every 15s
  - Publish to Facebook Page (text or text+image)
  - Publish to Instagram Business (image required)
  - Log results, move to Done/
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
NEEDS_ACTION_SOCIAL = VAULT / "Needs_Action" / "Social"
PENDING_APPROVAL = VAULT / "Pending_Approval"
APPROVED = VAULT / "Approved"
DONE = VAULT / "Done"
TOKEN_FILE = VAULT / "meta_token.json"
POST_LOG = VAULT / "post_log.json"
GRAPH_API = "https://graph.facebook.com/v19.0"

DRAFT_INTERVAL = 30
PUBLISH_INTERVAL = 15
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")


# ── Token Loading ───────────────────────────────────────────────

def load_meta_tokens() -> dict:
    if not TOKEN_FILE.exists():
        logging.error("meta_token.json not found. Run setup_meta_auth.py first.")
        return None
    try:
        data = json.loads(TOKEN_FILE.read_text())
        if "page_access_token" not in data or "page_id" not in data:
            logging.error("meta_token.json missing required keys.")
            return None
        return data
    except Exception as e:
        logging.error(f"Error loading meta_token.json: {e}")
        return None


def log_post(platform: str, content: str, post_id: str, **extra):
    log = []
    if POST_LOG.exists():
        try:
            log = json.loads(POST_LOG.read_text())
        except Exception:
            log = []
    log.append({
        "timestamp": datetime.now().isoformat(),
        "platform": platform,
        "content": content[:200],
        "post_id": post_id,
        **extra,
    })
    POST_LOG.write_text(json.dumps(log, indent=2))


# ── Draft Generation ────────────────────────────────────────────

TEMPLATES = {
    "tip": (
        "Here's a valuable insight I want to share:\n\n"
        "{content}\n\n"
        "What do you think? Share your thoughts!\n\n"
        "#SohailAITech #Productivity #Growth #Insights"
    ),
    "story": (
        "Let me share a quick story:\n\n"
        "{content}\n\n"
        "Can you relate? Drop a comment below.\n\n"
        "#SohailAITech #Journey #Lessons #Motivation"
    ),
    "announcement": (
        "Exciting update:\n\n"
        "{content}\n\n"
        "Stay tuned for more!\n\n"
        "#SohailAITech #News #Milestone"
    ),
    "default": (
        "{content}\n\n"
        "What are your thoughts? Let me know in the comments.\n\n"
        "#SohailAITech #AI #Automation #Tech"
    ),
}


def parse_topic_file(filepath: Path) -> dict:
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    data = {"topic": "", "type": "default", "content": text.strip(), "image": None}

    for line in text.splitlines():
        if line.startswith("topic:"):
            data["topic"] = line.split("topic:", 1)[1].strip()
        elif line.startswith("type:"):
            data["type"] = line.split("type:", 1)[1].strip()
        elif line.startswith("image_url:"):
            data["image_url"] = line.split("image_url:", 1)[1].strip()

    match = re.search(r"---\n(.*)", text, re.DOTALL)
    if match:
        body = match.group(1).strip()
        if body:
            data["content"] = body

    # Check for local images: topic.jpg or topic_1.jpg, topic_2.jpg, ...
    images = []
    for ext in IMAGE_EXTENSIONS:
        single = filepath.with_suffix(ext)
        if single.exists():
            images.append(single)
        # Check numbered images: topic_1.jpg, topic_2.jpg, ...
        for i in range(1, 11):
            numbered = filepath.parent / f"{filepath.stem}_{i}{ext}"
            if numbered.exists():
                images.append(numbered)

    if images:
        data["image"] = images[0]
        data["carousel_images"] = images if len(images) >= 2 else []

    return data


def generate_draft(topic_data: dict) -> str:
    template = TEMPLATES.get(topic_data["type"], TEMPLATES["default"])
    post_body = template.format(content=topic_data["content"])

    image_line = ""
    if topic_data.get("image"):
        image_line = f"\nimage_file: {topic_data['image'].name}"
    if topic_data.get("image_url"):
        image_line += f"\nimage_url: {topic_data['image_url']}"

    return f"""---
type: meta_social_post
topic: {topic_data['topic']}
generated: {datetime.now().isoformat()}
status: pending_approval
platforms: facebook, instagram{image_line}
---

## Social Media Post Draft (Facebook + Instagram)

{post_body}

---

## Actions
- [ ] Approve — move this file to Approved/ to publish on FB + IG
- [ ] Edit the post above before approving
- [ ] Reject — move to Rejected/ to discard
"""


def process_topic_files():
    NEEDS_ACTION_SOCIAL.mkdir(parents=True, exist_ok=True)
    topic_files = list(NEEDS_ACTION_SOCIAL.glob("*.md"))
    if not topic_files:
        return

    for filepath in topic_files:
        try:
            logging.info(f"Reading social topic: {filepath.name}")
            topic_data = parse_topic_file(filepath)
            draft_content = generate_draft(topic_data)

            draft_name = f"DRAFT_META_{int(time.time())}_{filepath.stem}.md"
            draft_path = PENDING_APPROVAL / draft_name
            draft_path.write_text(draft_content, encoding="utf-8")
            logging.info(f"✅ Meta draft saved: {draft_name}")

            # Copy image to Pending_Approval if present
            if topic_data.get("image") and topic_data["image"].exists():
                img_dest = PENDING_APPROVAL / topic_data["image"].name
                img_dest.write_bytes(topic_data["image"].read_bytes())
                topic_data["image"].unlink()
                logging.info(f"📷 Image copied to Pending_Approval/")

            done_path = DONE / filepath.name
            filepath.rename(done_path)
            logging.info(f"📁 Topic moved to Done/: {filepath.name}")

        except Exception as e:
            logging.error(f"Error processing {filepath.name}: {e}")


# ── Facebook Publishing ─────────────────────────────────────────

def publish_to_facebook(tokens: dict, message: str, image_path: Path = None) -> dict:
    page_id = tokens["page_id"]
    token = tokens["page_access_token"]

    try:
        if image_path and image_path.exists():
            url = f"{GRAPH_API}/{page_id}/photos"
            with open(image_path, "rb") as img:
                resp = requests.post(url, data={
                    "access_token": token,
                    "message": message,
                }, files={"source": img})
        else:
            url = f"{GRAPH_API}/{page_id}/feed"
            resp = requests.post(url, data={
                "access_token": token,
                "message": message,
            })

        if resp.status_code in (200, 201):
            post_id = resp.json().get("id", resp.json().get("post_id", "unknown"))
            logging.info(f"✅ Facebook post published — ID: {post_id}")
            log_post("facebook", message, post_id)
            return {"success": True, "post_id": post_id}
        else:
            err = resp.json().get("error", {})
            logging.error(f"❌ Facebook error {err.get('code','?')}: {err.get('message', resp.text)}")
            return {"success": False, "error": resp.text}

    except Exception as e:
        logging.error(f"Facebook publish error: {e}")
        return {"success": False, "error": str(e)}


# ── Instagram Publishing ────────────────────────────────────────

def publish_to_instagram(tokens: dict, caption: str, image_url: str = None, image_path: Path = None) -> dict:
    ig_user_id = tokens.get("ig_user_id")
    token = tokens["page_access_token"]

    if not ig_user_id:
        ig_user_id = auto_detect_ig_user_id(tokens)
    if not ig_user_id:
        logging.warning("No ig_user_id and auto-detect failed — skipping Instagram")
        return {"success": False, "error": "No IG user ID"}

    # Instagram requires a publicly accessible image URL
    # If we have a local image but no URL, try uploading to FB first as hosted image
    if not image_url and image_path and image_path.exists():
        image_url = upload_image_for_ig(tokens, image_path)

    if not image_url:
        logging.warning("Instagram requires an image URL — skipping IG post")
        return {"success": False, "error": "No image URL for IG"}

    try:
        # Step 1: Create media container
        resp = requests.post(f"{GRAPH_API}/{ig_user_id}/media", data={
            "access_token": token,
            "image_url": image_url,
            "caption": caption,
        })

        if resp.status_code not in (200, 201):
            err = resp.json().get("error", {})
            logging.error(f"❌ IG container error: {err.get('message', resp.text)}")
            return {"success": False, "error": resp.text}

        container_id = resp.json().get("id")
        logging.info(f"IG media container created: {container_id}")

        # Wait for container to be ready
        time.sleep(5)

        # Step 2: Publish
        pub_resp = requests.post(f"{GRAPH_API}/{ig_user_id}/media_publish", data={
            "access_token": token,
            "creation_id": container_id,
        })

        if pub_resp.status_code in (200, 201):
            post_id = pub_resp.json().get("id", "unknown")
            logging.info(f"✅ Instagram post published — ID: {post_id}")
            log_post("instagram", caption, post_id)
            return {"success": True, "post_id": post_id}
        else:
            err = pub_resp.json().get("error", {})
            logging.error(f"❌ IG publish error: {err.get('message', pub_resp.text)}")
            return {"success": False, "error": pub_resp.text}

    except Exception as e:
        logging.error(f"Instagram publish error: {e}")
        return {"success": False, "error": str(e)}


def upload_image_for_ig(tokens: dict, image_path: Path) -> str:
    """Upload image to FB Page as unpublished photo, return its URL for IG."""
    page_id = tokens["page_id"]
    token = tokens["page_access_token"]

    try:
        url = f"{GRAPH_API}/{page_id}/photos"
        with open(image_path, "rb") as img:
            resp = requests.post(url, data={
                "access_token": token,
                "published": "false",
            }, files={"source": img})

        if resp.status_code in (200, 201):
            photo_id = resp.json().get("id")
            # Get the image URL from the photo
            photo_resp = requests.get(f"{GRAPH_API}/{photo_id}", params={
                "fields": "images",
                "access_token": token,
            })
            if photo_resp.status_code == 200:
                images = photo_resp.json().get("images", [])
                if images:
                    img_url = images[0]["source"]
                    logging.info(f"📷 Image uploaded for IG — URL obtained")
                    return img_url
        logging.warning("Could not upload image for IG")
        return None
    except Exception as e:
        logging.error(f"Image upload error: {e}")
        return None


def auto_detect_ig_user_id(tokens: dict) -> str:
    """Auto-detect Instagram Business Account linked to the Facebook Page."""
    page_id = tokens["page_id"]
    token = tokens["page_access_token"]

    try:
        resp = requests.get(
            f"{GRAPH_API}/{page_id}",
            params={"fields": "instagram_business_account", "access_token": token},
            timeout=15,
        )
        if resp.status_code == 200:
            ig_data = resp.json().get("instagram_business_account", {})
            ig_id = ig_data.get("id")
            if ig_id:
                logging.info(f"📸 Auto-detected IG Business Account: {ig_id}")
                # Save back to token file so we don't need to detect again
                tokens["ig_user_id"] = ig_id
                TOKEN_FILE.write_text(json.dumps(tokens, indent=2))
                return ig_id
        logging.warning("No IG Business Account linked to this Page")
        return None
    except Exception as e:
        logging.error(f"IG auto-detect error: {e}")
        return None


def publish_ig_carousel(tokens: dict, caption: str, image_paths: list) -> dict:
    """Publish an Instagram carousel post (2-10 images)."""
    ig_user_id = tokens.get("ig_user_id")
    token = tokens["page_access_token"]

    if not ig_user_id:
        ig_user_id = auto_detect_ig_user_id(tokens)
    if not ig_user_id:
        return {"success": False, "error": "No IG user ID"}

    if len(image_paths) < 2:
        return {"success": False, "error": "Carousel requires at least 2 images"}
    if len(image_paths) > 10:
        image_paths = image_paths[:10]

    try:
        # Step 1: Create child containers for each image
        child_ids = []
        for img_path in image_paths:
            image_url = upload_image_for_ig(tokens, img_path)
            if not image_url:
                logging.warning(f"Skipping image (upload failed): {img_path.name}")
                continue

            resp = requests.post(f"{GRAPH_API}/{ig_user_id}/media", data={
                "access_token": token,
                "image_url": image_url,
                "is_carousel_item": "true",
            })
            if resp.status_code in (200, 201):
                child_ids.append(resp.json()["id"])
            else:
                logging.warning(f"Carousel child failed: {resp.text}")

        if len(child_ids) < 2:
            return {"success": False, "error": f"Only {len(child_ids)} carousel items created (need 2+)"}

        # Step 2: Create carousel container
        resp = requests.post(f"{GRAPH_API}/{ig_user_id}/media", data={
            "access_token": token,
            "media_type": "CAROUSEL",
            "caption": caption,
            "children": ",".join(child_ids),
        })

        if resp.status_code not in (200, 201):
            return {"success": False, "error": resp.text}

        container_id = resp.json()["id"]
        logging.info(f"Carousel container created: {container_id}")

        import time as _time
        _time.sleep(10)  # Carousel needs more processing time

        # Step 3: Publish
        pub_resp = requests.post(f"{GRAPH_API}/{ig_user_id}/media_publish", data={
            "access_token": token,
            "creation_id": container_id,
        })

        if pub_resp.status_code in (200, 201):
            post_id = pub_resp.json().get("id", "unknown")
            logging.info(f"✅ IG carousel published — ID: {post_id}")
            log_post("instagram_carousel", caption, post_id, images=len(child_ids))
            return {"success": True, "post_id": post_id, "images": len(child_ids)}
        else:
            return {"success": False, "error": pub_resp.text}

    except Exception as e:
        logging.error(f"Carousel error: {e}")
        return {"success": False, "error": str(e)}


# ── Extract Post Data from Draft ────────────────────────────────

def extract_post_data(filepath: Path) -> dict:
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    data = {"message": None, "image_file": None, "image_url": None, "carousel_images": []}

    match = re.search(
        r"## Social Media Post Draft \(Facebook \+ Instagram\)\n\n(.+?)\n\n---",
        text, re.DOTALL
    )
    if match:
        data["message"] = match.group(1).strip()

    # Check for image references in frontmatter
    img_file_match = re.search(r"^image_file:\s*(.+)$", text, re.MULTILINE)
    if img_file_match:
        img_name = img_file_match.group(1).strip()
        # Check multiple locations for the image
        for folder in [APPROVED, PENDING_APPROVAL, DONE, VAULT]:
            candidate = folder / img_name
            if candidate.exists():
                data["image_file"] = candidate
                break

    img_url_match = re.search(r"^image_url:\s*(https?://.+)$", text, re.MULTILINE)
    if img_url_match:
        data["image_url"] = img_url_match.group(1).strip()

    return data


# ── Process Approved Drafts ─────────────────────────────────────

def process_approved_meta():
    draft_files = list(APPROVED.glob("DRAFT_META_*.md"))
    if not draft_files:
        return

    tokens = load_meta_tokens()
    if not tokens:
        return

    for filepath in draft_files:
        try:
            logging.info(f"Publishing Meta draft: {filepath.name}")
            post_data = extract_post_data(filepath)

            if not post_data["message"]:
                logging.error(f"Could not extract post text from {filepath.name}")
                continue

            # Publish to Facebook
            fb_result = publish_to_facebook(
                tokens, post_data["message"], post_data.get("image_file")
            )

            # Publish to Instagram (carousel if multiple images, else single)
            carousel_images = post_data.get("carousel_images", [])
            if len(carousel_images) >= 2:
                ig_result = publish_ig_carousel(tokens, post_data["message"], carousel_images)
            else:
                ig_result = publish_to_instagram(
                    tokens,
                    post_data["message"],
                    image_url=post_data.get("image_url"),
                    image_path=post_data.get("image_file"),
                )

            # Summary
            fb_status = "✅" if fb_result["success"] else "❌"
            ig_status = "✅" if ig_result["success"] else "⚠️"
            logging.info(f"Results — Facebook: {fb_status} | Instagram: {ig_status}")

            if fb_result["success"]:
                done_path = DONE / filepath.name
                filepath.rename(done_path)
                logging.info(f"📁 Moved to Done/: {filepath.name}")

                # Move image to Done if present
                if post_data.get("image_file") and post_data["image_file"].exists():
                    post_data["image_file"].rename(DONE / post_data["image_file"].name)

        except Exception as e:
            logging.error(f"Error processing {filepath.name}: {e}")


# ── Main Loop ───────────────────────────────────────────────────

if __name__ == "__main__":
    NEEDS_ACTION_SOCIAL.mkdir(parents=True, exist_ok=True)
    PENDING_APPROVAL.mkdir(exist_ok=True)
    APPROVED.mkdir(exist_ok=True)
    DONE.mkdir(exist_ok=True)

    print("🚀 Meta Social Poster STARTED (Facebook + Instagram)")
    print("   Draft generation: checking Needs_Action/Social/ every 30s")
    print("   Publishing: checking Approved/DRAFT_META_* every 15s")
    print("   Press Ctrl+C to stop")

    tick = 0
    while True:
        try:
            if tick % DRAFT_INTERVAL == 0:
                process_topic_files()
            if tick % PUBLISH_INTERVAL == 0:
                process_approved_meta()
        except Exception as e:
            logging.error(f"Loop error: {e}")
        time.sleep(1)
        tick += 1
