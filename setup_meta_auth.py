"""
Meta (Facebook + Instagram) OAuth setup.
Generates meta_token.json with page_access_token, page_id, and ig_user_id.
Run interactively in WSL terminal.
"""
import json
from pathlib import Path
import requests

CONFIG_FILE = "meta_config.json"
TOKEN_FILE = "meta_token.json"
GRAPH_API = "https://graph.facebook.com/v19.0"

def main():
    if not Path(CONFIG_FILE).exists():
        print(f"ERROR: {CONFIG_FILE} not found.")
        return

    config = json.loads(Path(CONFIG_FILE).read_text())
    app_id = config["app_id"]
    app_secret = config["app_secret"]

    print("\n=== Meta (Facebook + Instagram) Auth Setup ===\n")
    print("Step 1: Go to https://developers.facebook.com/tools/explorer/")
    print("Step 2: Select your app, then generate a User Access Token")
    print("        with these permissions:")
    print("        - pages_manage_posts")
    print("        - pages_read_engagement")
    print("        - pages_show_list")
    print("        - instagram_basic")
    print("        - instagram_content_publish")
    print("Step 3: Copy the short-lived token and paste it below.\n")

    short_token = input("Paste your short-lived User Access Token: ").strip()

    # Exchange for long-lived token
    print("\nExchanging for long-lived token...")
    resp = requests.get(f"{GRAPH_API}/oauth/access_token", params={
        "grant_type": "fb_exchange_token",
        "client_id": app_id,
        "client_secret": app_secret,
        "fb_exchange_token": short_token,
    })

    if resp.status_code != 200:
        print(f"ERROR exchanging token: {resp.text}")
        return

    long_token = resp.json()["access_token"]
    print("✅ Long-lived user token obtained")

    # Get pages
    print("\nFetching your Facebook Pages...")
    pages_resp = requests.get(f"{GRAPH_API}/me/accounts", params={
        "access_token": long_token,
    })

    if pages_resp.status_code != 200:
        print(f"ERROR fetching pages: {pages_resp.text}")
        return

    pages = pages_resp.json().get("data", [])
    if not pages:
        print("ERROR: No pages found. Make sure you have a Facebook Page.")
        return

    if len(pages) == 1:
        page = pages[0]
    else:
        print("\nYour Pages:")
        for i, p in enumerate(pages):
            print(f"  {i+1}. {p['name']} (ID: {p['id']})")
        choice = int(input("Select page number: ").strip()) - 1
        page = pages[choice]

    page_id = page["id"]
    page_token = page["access_token"]
    print(f"✅ Selected page: {page['name']} (ID: {page_id})")

    # Try to get Instagram Business Account
    ig_user_id = None
    try:
        ig_resp = requests.get(f"{GRAPH_API}/{page_id}", params={
            "fields": "instagram_business_account",
            "access_token": page_token,
        })
        ig_data = ig_resp.json().get("instagram_business_account", {})
        ig_user_id = ig_data.get("id")
        if ig_user_id:
            print(f"✅ Instagram Business Account found (ID: {ig_user_id})")
        else:
            print("⚠️ No Instagram Business Account linked — FB-only mode")
    except Exception as e:
        print(f"⚠️ Could not fetch IG account: {e}")

    # Save token
    token_data = {
        "page_access_token": page_token,
        "page_id": page_id,
        "page_name": page["name"],
        "user_access_token": long_token,
    }
    if ig_user_id:
        token_data["ig_user_id"] = ig_user_id

    Path(TOKEN_FILE).write_text(json.dumps(token_data, indent=2))
    print(f"\n✅ meta_token.json saved successfully!")
    print(f"   Page: {page['name']}")
    print(f"   Instagram: {'Connected' if ig_user_id else 'Not connected'}")

if __name__ == "__main__":
    main()
