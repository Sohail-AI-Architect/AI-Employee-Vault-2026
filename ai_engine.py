"""
AI Engine â€” Centralized Gemini 2.5 Flash integration for all watchers.
Imported by draft_generator, linkedin_auto_poster, meta_social_poster,
whatsapp_watcher, and main_poster.

All public functions return (text, is_ai_bool).
Returns (None, False) on any failure â€” caller falls back to templates.

Free Tier Limits (Gemini 2.5 Flash): 10 RPM / 250 RPD.
Includes retry-with-backoff for transient 429 errors.
"""
import json
import time
import threading
import logging
from pathlib import Path
from datetime import datetime, date

import requests

logging.basicConfig(level=logging.INFO, format='%(asctime)s [AI] %(message)s')

VAULT = Path(__file__).parent
CONFIG_FILE = VAULT / "gemini_config.json"
LOG_FILE = VAULT / "Logs" / "ai_engine_log.md"

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

# Retry settings for 429 errors
MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = [4, 10, 20]  # Escalating wait times

SYSTEM_PROMPT = (
    "You are the AI assistant for Sohail AI Tech. "
    "You are professional, polite, proactive, and extremely reliable. "
    "You write clear, concise, and helpful content. "
    "Never use placeholder text. Always deliver complete, ready-to-use output. "
    "Sign off as 'Sohail' when writing emails or messages."
)

# â”€â”€ Rate Limiter (thread-safe sliding window + daily counter) â”€â”€

_call_times = []
_daily_count = 0
_daily_date = None
_rate_lock = threading.Lock()


def _check_rate_limit(max_rpm: int, max_rpd: int = 250) -> bool:
    """Return True if under both RPM and RPD limits, False if over."""
    global _daily_count, _daily_date
    now = time.time()
    today = date.today()

    with _rate_lock:
        # Reset daily counter on new day
        if _daily_date != today:
            _daily_count = 0
            _daily_date = today

        # Check daily limit (Free tier: 250 RPD)
        if _daily_count >= max_rpd:
            logging.warning(f"Daily limit reached ({max_rpd} RPD) â€” falling back to template")
            return False

        # Check per-minute limit (sliding window)
        while _call_times and _call_times[0] < now - 60:
            _call_times.pop(0)
        if len(_call_times) >= max_rpm:
            logging.warning(f"Rate limit reached ({max_rpm} RPM) â€” falling back to template")
            return False

        _call_times.append(now)
        _daily_count += 1
        return True


# â”€â”€ Config Loading â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def load_config() -> dict:
    """Load gemini_config.json. Returns None if missing, disabled, or no key."""
    if not CONFIG_FILE.exists():
        return None
    try:
        config = json.loads(CONFIG_FILE.read_text())
        if not config.get("enabled", False):
            return None
        if not config.get("api_key"):
            return None
        return config
    except Exception:
        return None


# â”€â”€ Gemini API Call (with retry-on-429) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def _call_gemini(prompt: str, platform: str, config: dict) -> str:
    """POST to Gemini REST API with retry-on-429. Returns text or None."""
    model = config.get("model", "gemini-2.5-flash")
    api_key = config["api_key"]
    temperature = config.get("temperature", 0.7)
    max_tokens = config.get("max_tokens_per_request", 1024)

    url = f"{GEMINI_API_BASE}/{model}:generateContent?key={api_key}"

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": f"{SYSTEM_PROMPT}\n\n{prompt}"}
                ]
            }
        ],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        }
    }

    for attempt in range(MAX_RETRIES + 1):
        try:
            resp = requests.post(url, json=payload, timeout=30)

            if resp.status_code == 429:
                if attempt < MAX_RETRIES:
                    wait = RETRY_BACKOFF_SECONDS[attempt]
                    logging.warning(f"Gemini 429 (attempt {attempt + 1}/{MAX_RETRIES + 1}) â€” retrying in {wait}s")
                    time.sleep(wait)
                    continue
                else:
                    logging.error(f"Gemini 429 after {MAX_RETRIES + 1} attempts â€” giving up")
                    _log_call(platform, prompt[:80], "ERROR", f"HTTP 429 after {MAX_RETRIES + 1} retries")
                    return None

            if resp.status_code != 200:
                error_msg = resp.text[:200]
                logging.error(f"Gemini API error {resp.status_code}: {error_msg}")
                _log_call(platform, prompt[:80], "ERROR", f"HTTP {resp.status_code}")
                return None

            data = resp.json()
            candidates = data.get("candidates", [])
            if not candidates:
                logging.error("Gemini returned no candidates")
                _log_call(platform, prompt[:80], "ERROR", "No candidates")
                return None

            text = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
            if not text.strip():
                logging.error("Gemini returned empty text")
                _log_call(platform, prompt[:80], "ERROR", "Empty response")
                return None

            _log_call(platform, prompt[:80], "OK", f"{len(text)} chars")
            logging.info(f"Gemini generated {len(text)} chars for {platform}")
            return text.strip()

        except requests.exceptions.Timeout:
            logging.error("Gemini API timeout (30s)")
            _log_call(platform, prompt[:80], "ERROR", "Timeout")
            return None
        except Exception as e:
            logging.error(f"Gemini call error: {e}")
            _log_call(platform, prompt[:80], "ERROR", str(e)[:100])
            return None

    return None


# â”€â”€ Logging â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def _log_call(platform: str, prompt_preview: str, status: str, detail: str):
    """Append to Logs/ai_engine_log.md as markdown table row."""
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

        if not LOG_FILE.exists():
            header = (
                "# AI Engine Call Log\n\n"
                "| Timestamp | Platform | Prompt | Status | Detail |\n"
                "|---|---|---|---|---|\n"
            )
            LOG_FILE.write_text(header, encoding="utf-8")

        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # Sanitize for markdown table
        prompt_clean = prompt_preview.replace("|", "/").replace("\n", " ")
        detail_clean = detail.replace("|", "/").replace("\n", " ")

        row = f"| {now} | {platform} | {prompt_clean} | {status} | {detail_clean} |\n"

        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(row)
    except Exception:
        pass  # Never let logging break the caller


# â”€â”€ Public API â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def generate_email_reply(sender_name: str, subject: str, snippet: str):
    """Generate an email reply. Returns (text, is_ai_bool)."""
    config = load_config()
    if not config:
        return (None, False)
    if not _check_rate_limit(config.get("max_rpm", 10)):
        return (None, False)

    prompt = (
        f"Write a professional email reply.\n"
        f"Sender: {sender_name}\n"
        f"Subject: {subject}\n"
        f"Their message snippet: {snippet[:500]}\n\n"
        f"Requirements:\n"
        f"- Professional and polite tone\n"
        f"- Acknowledge their message\n"
        f"- Provide a helpful, relevant response\n"
        f"- Keep it concise (3-5 sentences)\n"
        f"- Sign off as 'Sohail' followed by a newline and 'â€” Sent by your AI Employee (Autonomous Loop)'\n"
        f"- Do NOT include subject line or email headers â€” just the body text"
    )

    text = _call_gemini(prompt, "email", config)
    if text:
        return (text, True)
    return (None, False)


def generate_linkedin_post(topic: str, content: str, post_type: str):
    """Generate a LinkedIn post. Returns (text, is_ai_bool)."""
    config = load_config()
    if not config:
        return (None, False)
    if not _check_rate_limit(config.get("max_rpm", 10)):
        return (None, False)

    prompt = (
        f"Write a LinkedIn post for Sohail AI Tech.\n"
        f"Topic: {topic}\n"
        f"Content/context: {content[:500]}\n"
        f"Post style: {post_type}\n\n"
        f"Requirements:\n"
        f"- Professional but engaging tone\n"
        f"- Include a hook in the first line\n"
        f"- Add 3-5 relevant hashtags at the end\n"
        f"- Keep it under 300 words\n"
        f"- End with a question or call-to-action\n"
        f"- Do NOT use markdown formatting â€” plain text only"
    )

    text = _call_gemini(prompt, "linkedin", config)
    if text:
        return (text, True)
    return (None, False)


def generate_meta_post(topic: str, content: str, post_type: str):
    """Generate a Facebook + Instagram post. Returns (text, is_ai_bool)."""
    config = load_config()
    if not config:
        return (None, False)
    if not _check_rate_limit(config.get("max_rpm", 10)):
        return (None, False)

    prompt = (
        f"Write a social media post for Sohail AI Tech (Facebook + Instagram).\n"
        f"Topic: {topic}\n"
        f"Content/context: {content[:500]}\n"
        f"Post style: {post_type}\n\n"
        f"Requirements:\n"
        f"- Casual but professional tone\n"
        f"- Eye-catching first line\n"
        f"- Include 4-6 relevant hashtags (always include #SohailAITech)\n"
        f"- Keep it under 250 words\n"
        f"- End with engagement prompt\n"
        f"- Do NOT use markdown formatting â€” plain text only"
    )

    text = _call_gemini(prompt, "meta", config)
    if text:
        return (text, True)
    return (None, False)


def generate_whatsapp_reply(sender_name: str, sender_phone: str, message_text: str):
    """Generate a WhatsApp reply. Returns (text, is_ai_bool)."""
    config = load_config()
    if not config:
        return (None, False)
    if not _check_rate_limit(config.get("max_rpm", 10)):
        return (None, False)

    prompt = (
        f"Write a WhatsApp reply message.\n"
        f"From: {sender_name} ({sender_phone})\n"
        f"Their message: {message_text[:500]}\n\n"
        f"Requirements:\n"
        f"- Friendly and professional\n"
        f"- Acknowledge their message\n"
        f"- Provide helpful response\n"
        f"- Keep it short (2-4 sentences) â€” this is WhatsApp, not email\n"
        f"- Sign off as 'Sohail (via AI Employee)'\n"
        f"- Do NOT use markdown â€” plain text only"
    )

    text = _call_gemini(prompt, "whatsapp", config)
    if text:
        return (text, True)
    return (None, False)


def generate_tech_tip_ai():
    """Generate an AI-powered tech tip for Facebook. Returns (text, is_ai_bool)."""
    config = load_config()
    if not config:
        return (None, False)
    if not _check_rate_limit(config.get("max_rpm", 10)):
        return (None, False)

    day = datetime.now().strftime("%A")
    prompt = (
        f"Generate a unique tech tip for {day} for the Sohail AI Tech Facebook page.\n\n"
        f"Requirements:\n"
        f"- Topic: AI automation, Python, productivity, or tech entrepreneurship\n"
        f"- Practical and actionable advice\n"
        f"- 2-3 sentences max\n"
        f"- Do NOT include hashtags â€” they will be added separately\n"
        f"- Do NOT include day name or 'Tip of the Day' prefix\n"
        f"- Fresh and original â€” not generic advice"
    )

    text = _call_gemini(prompt, "tech_tip", config)
    if text:
        return (text, True)
    return (None, False)

