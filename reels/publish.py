"""Upload the finished reel to Instagram (Reels) and YouTube (Shorts)."""
from __future__ import annotations

import os
import time

import requests

from . import config


# ------------------------------------------------------------------ Instagram
def instagram(video_path: str, caption: str, cover_ms: int = 900) -> str:
    """Instagram Graph API, resumable upload (no public video URL needed)."""
    if not config.IG_ACCESS_TOKEN:
        raise RuntimeError("IG_ACCESS_TOKEN not set")
    base = f"https://graph.facebook.com/{config.GRAPH_VERSION}"
    auth = {"Authorization": f"OAuth {config.IG_ACCESS_TOKEN}"}
    ig_user = config.IG_USER_ID or _find_ig_user(base, auth)

    r = requests.post(f"{base}/{ig_user}/media", headers=auth, data={
        "media_type": "REELS", "upload_type": "resumable",
        "caption": caption, "share_to_feed": "true",
        "thumb_offset": str(cover_ms),  # cover = the hook frame
    }, timeout=60)
    r.raise_for_status()
    container = r.json()["id"]

    size = os.path.getsize(video_path)
    with open(video_path, "rb") as fh:
        up = requests.post(
            f"https://rupload.facebook.com/ig-api-upload/{config.GRAPH_VERSION}/{container}",
            headers={**auth, "offset": "0", "file_size": str(size)}, data=fh, timeout=600)
    up.raise_for_status()

    for _ in range(60):  # wait up to ~10 minutes for Instagram to process the video
        st = requests.get(f"{base}/{container}", headers=auth,
                          params={"fields": "status_code,status"}, timeout=60).json()
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {st}")
        time.sleep(10)
    else:
        raise RuntimeError("Instagram processing timed out")

    pub = requests.post(f"{base}/{ig_user}/media_publish", headers=auth,
                        data={"creation_id": container}, timeout=60)
    pub.raise_for_status()
    media_id = pub.json()["id"]
    print(f"[instagram] published media {media_id}")
    return media_id


def _find_ig_user(base: str, auth: dict) -> str:
    """Look up the Instagram account linked to the token's Facebook Page."""
    r = requests.get(f"{base}/me/accounts", headers=auth,
                     params={"fields": "name,instagram_business_account{id,username}"}, timeout=60)
    r.raise_for_status()
    for page in r.json().get("data", []):
        ig = page.get("instagram_business_account")
        if ig:
            print(f"[instagram] posting as @{ig.get('username')} (page {page.get('name')})")
            return ig["id"]
    raise RuntimeError("No Instagram professional account is linked to a Page this token can see")


# ------------------------------------------------------------------ YouTube
def youtube(video_path: str, title: str, description: str, tags: list[str]) -> str:
    """YouTube Data API v3 upload with a stored OAuth refresh token."""
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    if not (config.YT_CLIENT_ID and config.YT_CLIENT_SECRET and config.YT_REFRESH_TOKEN):
        raise RuntimeError("YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN not set")
    creds = Credentials(
        None, refresh_token=config.YT_REFRESH_TOKEN, token_uri="https://oauth2.googleapis.com/token",
        client_id=config.YT_CLIENT_ID, client_secret=config.YT_CLIENT_SECRET,
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags[:15],
            "categoryId": "24",  # Entertainment
        },
        "status": {
            "privacyStatus": config.YT_PRIVACY,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": True,  # AI voice disclosure
        },
    }
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(video_path, mimetype="video/mp4", resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    print(f"[youtube] uploaded https://youtube.com/shorts/{resp['id']}")
    return resp["id"]
