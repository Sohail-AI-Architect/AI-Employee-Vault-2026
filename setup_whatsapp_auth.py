"""
WhatsApp Business Cloud API Setup.
Guides you through getting WhatsApp credentials and saves to wa_config.json.
Run interactively: python3 setup_whatsapp_auth.py
"""
import json
import requests
from pathlib import Path

CONFIG_FILE = "wa_config.json"
GRAPH_API = "https://graph.facebook.com/v19.0"


def main():
    print("\n" + "=" * 55)
    print("  WHATSAPP BUSINESS CLOUD API SETUP")
    print("  AI Employee — Silver Tier")
    print("=" * 55)
    print()
    print("Prerequisites:")
    print("  1. Meta Developer account (you already have this)")
    print("  2. WhatsApp added to your Meta App")
    print("  3. A WhatsApp Business Phone Number registered")
    print()
    print("Steps to get credentials:")
    print("  1. Go to https://developers.facebook.com/apps/")
    print(f"  2. Open your app (App ID: check meta_config.json)")
    print("  3. Add 'WhatsApp' product if not already added")
    print("  4. Go to WhatsApp > API Setup")
    print("  5. Copy Phone Number ID and WhatsApp Business Account ID")
    print("  6. Generate a permanent token via Business Manager > System Users")
    print()

    phone_number_id = input("Phone Number ID: ").strip()
    waba_id = input("WhatsApp Business Account ID: ").strip()
    access_token = input("Permanent Access Token: ").strip()

    if not all([phone_number_id, waba_id, access_token]):
        print("ERROR: All fields are required.")
        return

    # Verify token by checking phone number
    print("\nVerifying credentials...")
    resp = requests.get(f"{GRAPH_API}/{phone_number_id}", params={
        "access_token": access_token,
    })

    if resp.status_code == 200:
        phone_data = resp.json()
        display_number = phone_data.get("display_phone_number", "unknown")
        print(f"Phone number verified: {display_number}")
    else:
        print(f"WARNING: Could not verify phone number (HTTP {resp.status_code})")
        print(f"  Response: {resp.text[:200]}")
        cont = input("Continue anyway? (y/n): ").strip().lower()
        if cont != "y":
            return

    # Load existing config or create new
    config = {}
    if Path(CONFIG_FILE).exists():
        config = json.loads(Path(CONFIG_FILE).read_text())

    config.update({
        "phone_number_id": phone_number_id,
        "waba_id": waba_id,
        "access_token": access_token,
        "verify_token": config.get("verify_token", "sohailaitech_wa_verify_2026"),
        "webhook_port": config.get("webhook_port", 5001),
    })

    Path(CONFIG_FILE).write_text(json.dumps(config, indent=2))
    print(f"\nwa_config.json saved!")
    print(f"  Phone Number ID: {phone_number_id}")
    print(f"  WABA ID: {waba_id}")
    print(f"  Token: ...{access_token[-10:]}")
    print()
    print("Next: Start the WhatsApp watcher:")
    print("  python3 watchers/whatsapp_watcher.py")


if __name__ == "__main__":
    main()
