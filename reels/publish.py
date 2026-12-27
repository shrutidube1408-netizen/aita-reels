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
def youtube(video_path: str, title: str, description: str, tags: list[str],
            publish_at: str = "") -> str:
    """YouTube Data API v3 upload with a stored OAuth refresh token.
    publish_at (UTC, ISO 8601): upload now as private and let YouTube make it public then."""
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
    if publish_at:
        body["status"].update(privacyStatus="private", publishAt=publish_at)
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(video_path, mimetype="video/mp4", resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    status = resp.get("status", {})
    print(f"[youtube] uploaded https://youtube.com/shorts/{resp['id']} "
          f"({status.get('privacyStatus')}, publishes {status.get('publishAt', 'now')})")
    return resp["id"]


# ------------------------------------------------------------------ GitHub release
def github_release(video_path: str, meta: dict, tag: str) -> str:
    """Attach the day's video + post text to a release, so it has a public URL
    (the repo is public) that Instagram (via Windsor.ai) can fetch."""
    import json

    repo, token = config.env("GITHUB_REPOSITORY"), config.env("GITHUB_TOKEN")
    if not (repo and token):
        raise RuntimeError("GITHUB_REPOSITORY / GITHUB_TOKEN not set")
    api = f"https://api.github.com/repos/{repo}"
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    old = requests.get(f"{api}/releases/tags/{tag}", headers=h, timeout=30)
    if old.status_code == 200:  # re-run on the same day: replace it
        requests.delete(f"{api}/releases/{old.json()['id']}", headers=h, timeout=30)
        requests.delete(f"{api}/git/refs/tags/{tag}", headers=h, timeout=30)
    r = requests.post(f"{api}/releases", headers=h, timeout=30, json={
        "tag_name": tag, "name": meta.get("youtube_title", tag),
        "body": meta.get("caption", ""), "make_latest": "true",
    })
    r.raise_for_status()
    upload = r.json()["upload_url"].split("{")[0]
    name = "reel.mp4"
    with open(video_path, "rb") as fh:
        a = requests.post(upload, params={"name": name}, data=fh, timeout=300,
                          headers={**h, "Content-Type": "video/mp4"})
    a.raise_for_status()
    meta = {**meta, "video_url": f"https://github.com/{repo}/releases/download/{tag}/{name}"}
    m = requests.post(upload, params={"name": "post.json"}, data=json.dumps(meta, indent=2).encode(),
                      timeout=60, headers={**h, "Content-Type": "application/json"})
    m.raise_for_status()
    print(f"[release] {meta['video_url']}")
    return meta["video_url"]
