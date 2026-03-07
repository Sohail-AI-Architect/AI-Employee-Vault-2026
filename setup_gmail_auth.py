"""
One-time Gmail OAuth setup — WSL-safe manual flow.
Requests full Gmail access (read + send).
Run interactively in WSL terminal to generate token.json.
"""
import json
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://mail.google.com/"]
CREDENTIALS_FILE = "credentials.json"
TOKEN_FILE = "token.json"
REDIRECT_URI = "http://localhost"

def main():
    if not Path(CREDENTIALS_FILE).exists():
        print(f"ERROR: {CREDENTIALS_FILE} not found.")
        return

    flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
    flow.redirect_uri = REDIRECT_URI

    auth_url, _ = flow.authorization_url(access_type="offline", prompt="consent")

    print("\n=== Gmail OAuth Setup (Full Access) ===\n")
    print("Step 1: Open this URL in your browser:\n")
    print(auth_url)
    print("\nStep 2: Sign in and grant access.")
    print("Step 3: Your browser redirects to http://localhost/?code=...")
    print("        Copy the FULL URL from the address bar and paste below.\n")

    authorization_response = input("Paste the full redirect URL here: ").strip()

    try:
        flow.fetch_token(authorization_response=authorization_response)
        creds = flow.credentials
        token_data = {
            "token": creds.token,
            "refresh_token": creds.refresh_token,
            "token_uri": creds.token_uri,
            "client_id": creds.client_id,
            "client_secret": creds.client_secret,
            "scopes": list(creds.scopes),
        }
        Path(TOKEN_FILE).write_text(json.dumps(token_data, indent=2))
        print("\n✅ token.json saved successfully with send permission")
    except Exception as e:
        print(f"\nERROR: {e}")

if __name__ == "__main__":
    main()
