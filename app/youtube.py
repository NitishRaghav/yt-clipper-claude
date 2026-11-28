"""YouTube Data API v3 upload. Run `python -m app.youtube auth` once to authorize."""
import json, sys
from pathlib import Path
from . import db

SECRETS = db.DATA / "client_secret.json"   # downloaded from Google Cloud Console
TOKEN = db.DATA / "token.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def authorized():
    return TOKEN.exists()


def creds():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    c = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if not c.valid and c.refresh_token:
        c.refresh(Request())
        TOKEN.write_text(c.to_json())
    return c


def upload(path, title, description, tags, privacy="private"):
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    yt = build("youtube", "v3", credentials=creds(), cache_discovery=False)
    body = {"snippet": {"title": title[:100], "description": description[:4900],
                        "tags": tags, "categoryId": "22"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(path, chunksize=8 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    return resp["id"]


if __name__ == "__main__" and sys.argv[1:] == ["auth"]:
    from google_auth_oauthlib.flow import InstalledAppFlow
    flow = InstalledAppFlow.from_client_secrets_file(str(SECRETS), SCOPES)
    TOKEN.write_text(flow.run_local_server(port=0).to_json())
    print("Saved", TOKEN)
