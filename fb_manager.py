"""
Facebook Page Manager — Core module for Sohail AI Tech
Handles posting text + images to Facebook Page via Graph API v19.0.
Loads credentials from meta_token.json.
"""
import json
import logging
from pathlib import Path
from datetime import datetime

import requests

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')

VAULT = Path(__file__).parent
TOKEN_FILE = VAULT / "meta_token.json"
LOG_FILE = VAULT / "post_log.json"
GRAPH_API = "https://graph.facebook.com/v19.0"


class FacebookManager:
    def __init__(self):
        self.page_id = None
        self.access_token = None
        self.page_name = None
        self._load_credentials()

    def _load_credentials(self):
        if not TOKEN_FILE.exists():
            raise FileNotFoundError(f"{TOKEN_FILE} not found. Run setup_meta_auth.py first.")
        data = json.loads(TOKEN_FILE.read_text())
        self.page_id = data["page_id"]
        self.access_token = data["page_access_token"]
        self.page_name = data.get("page_name", "Unknown")
        logging.info(f"Loaded credentials for page: {self.page_name} (ID: {self.page_id})")

    def post_text(self, message: str) -> dict:
        """Post a text update to the Facebook Page feed."""
        url = f"{GRAPH_API}/{self.page_id}/feed"
        resp = requests.post(url, data={
            "access_token": self.access_token,
            "message": message,
        })

        if resp.status_code in (200, 201):
            result = resp.json()
            post_id = result.get("id", "unknown")
            logging.info(f"✅ Text post published — ID: {post_id}")
            self._log_post("text", message, post_id)
            return {"success": True, "post_id": post_id}
        else:
            error = self._handle_error(resp)
            return {"success": False, "error": error}

    def post_image(self, message: str, image_url: str) -> dict:
        """Post an image with caption to the Facebook Page using a URL."""
        url = f"{GRAPH_API}/{self.page_id}/photos"
        resp = requests.post(url, data={
            "access_token": self.access_token,
            "message": message,
            "url": image_url,
        })

        if resp.status_code in (200, 201):
            result = resp.json()
            post_id = result.get("id", result.get("post_id", "unknown"))
            logging.info(f"✅ Image post published — ID: {post_id}")
            self._log_post("image", message, post_id, image_url=image_url)
            return {"success": True, "post_id": post_id}
        else:
            error = self._handle_error(resp)
            return {"success": False, "error": error}

    def post_image_file(self, message: str, image_path: Path) -> dict:
        """Post an image from a local file to the Facebook Page."""
        url = f"{GRAPH_API}/{self.page_id}/photos"
        with open(image_path, "rb") as img:
            resp = requests.post(url, data={
                "access_token": self.access_token,
                "message": message,
            }, files={"source": img})

        if resp.status_code in (200, 201):
            result = resp.json()
            post_id = result.get("id", result.get("post_id", "unknown"))
            logging.info(f"✅ Image file post published — ID: {post_id}")
            self._log_post("image_file", message, post_id, image_path=str(image_path))
            return {"success": True, "post_id": post_id}
        else:
            error = self._handle_error(resp)
            return {"success": False, "error": error}

    def _handle_error(self, resp) -> str:
        try:
            err = resp.json().get("error", {})
            code = err.get("code", "?")
            msg = err.get("message", resp.text)

            if code == 190:
                logging.error(f"❌ Token expired or invalid. Re-run setup_meta_auth.py. Detail: {msg}")
            elif code == 4:
                logging.error(f"❌ API rate limit reached. Wait and retry. Detail: {msg}")
            elif code == 200:
                logging.error(f"❌ Permission error. Check app permissions. Detail: {msg}")
            else:
                logging.error(f"❌ Facebook API error (code {code}): {msg}")

            return f"Error {code}: {msg}"
        except Exception:
            logging.error(f"❌ HTTP {resp.status_code}: {resp.text}")
            return resp.text

    def _log_post(self, post_type: str, content: str, post_id: str, **extra):
        log = []
        if LOG_FILE.exists():
            try:
                log = json.loads(LOG_FILE.read_text())
            except Exception:
                log = []

        entry = {
            "timestamp": datetime.now().isoformat(),
            "type": post_type,
            "content": content[:200],
            "post_id": post_id,
            "page": self.page_name,
            **extra,
        }
        log.append(entry)
        LOG_FILE.write_text(json.dumps(log, indent=2))
        logging.info(f"📝 Post logged to post_log.json (total: {len(log)} posts)")
