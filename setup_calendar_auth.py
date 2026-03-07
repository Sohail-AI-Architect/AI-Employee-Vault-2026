"""
One-time Google Calendar OAuth setup — WSL-safe manual flow.
Requests full Calendar read/write access.
Run interactively in WSL terminal to generate calendar_token.json.

Uses the same credentials.json (Google Cloud project) as Gmail.
Generates a SEPARATE token file so re-auth for one doesn't break the other.
"""
import json
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/calendar"]
CREDENTIALS_FILE = "credentials.json"
TOKEN_FILE = "calendar_token.json"
REDIRECT_URI = "http://localhost"


def main():
    if not Path(CREDENTIALS_FILE).exists():
        print(f"ERROR: {CREDENTIALS_FILE} not found.")
        print("This should be the same credentials.json used for Gmail OAuth.")
        return

    flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
    flow.redirect_uri = REDIRECT_URI

    auth_url, _ = flow.authorization_url(access_type="offline", prompt="consent")

    print("\n" + "=" * 55)
    print("  GOOGLE CALENDAR — OAuth Setup")
    print("=" * 55)
    print("\nStep 1: Open this URL in your browser:\n")
    print(auth_url)
    print("\nStep 2: Sign in with your Google account and grant Calendar access.")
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
        print(f"\n✅ {TOKEN_FILE} saved successfully!")
        print("   Calendar watcher can now access your Google Calendar.")
    except Exception as e:
        print(f"\nERROR: {e}")
        print("Make sure you copied the FULL redirect URL including the ?code= parameter.")


if __name__ == "__main__":
    main()
