"""
One-time LinkedIn OAuth setup — WSL-safe manual flow.
Run interactively in WSL terminal to generate linkedin_token.json.
"""
import json
import urllib.parse as up
from pathlib import Path
import requests

CONFIG_FILE = "linkedin_config.json"
TOKEN_FILE = "linkedin_token.json"
REDIRECT_URI = "http://localhost"
SCOPES = "openid profile email w_member_social"

def main():
    if not Path(CONFIG_FILE).exists():
        print(f"ERROR: {CONFIG_FILE} not found. Create it first with client_id and client_secret.")
        return

    config = json.loads(Path(CONFIG_FILE).read_text())
    client_id = config["client_id"]
    client_secret = config["client_secret"]

    auth_url = (
        f"https://www.linkedin.com/oauth/v2/authorization?"
        f"response_type=code&client_id={client_id}"
        f"&redirect_uri={up.quote(REDIRECT_URI)}"
        f"&scope={up.quote(SCOPES)}"
    )

    print("\n=== LinkedIn OAuth Setup ===\n")
    print("Step 1: Open this URL in your browser:\n")
    print(auth_url)
    print("\nStep 2: Sign in and grant access.")
    print("Step 3: Browser redirects to http://localhost/?code=...")
    print("        Copy the FULL URL from the address bar and paste below.\n")

    response = input("Paste the full redirect URL here: ").strip()

    if "code=" not in response:
        print("ERROR: No 'code=' found in pasted URL.")
        return

    code = up.parse_qs(up.urlparse(response).query).get("code", [None])[0]
    if not code:
        print("ERROR: Could not extract code.")
        return

    try:
        token_resp = requests.post(
            "https://www.linkedin.com/oauth/v2/accessToken",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT_URI,
                "client_id": client_id,
                "client_secret": client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        token_resp.raise_for_status()
        token_data = token_resp.json()
        Path(TOKEN_FILE).write_text(json.dumps(token_data, indent=2))
        print(f"\n✅ linkedin_token.json saved. Expires in {token_data.get('expires_in', '?')} seconds.")
    except Exception as e:
        print(f"\nERROR: {e}")

if __name__ == "__main__":
    main()
