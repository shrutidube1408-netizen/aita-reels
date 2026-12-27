"""Free YouTube Shorts stats, no API key and no extra OAuth scope.

For every Short in state/posted.json it checks whether the video is public
(YouTube's oEmbed endpoint only answers for public/unlisted videos) and reads
view and like counts from the channel's public RSS feed. Writes
state/yt_stats.json and appends one line per run to state/yt_stats_history.jsonl.
"""
import datetime as dt
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state"
UA = {"User-Agent": "aita-reels-stats/1.0", "Accept-Language": "en-US,en;q=0.9"}
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}


def oembed(vid: str):
    r = requests.get("https://www.youtube.com/oembed",
                     params={"url": f"https://www.youtube.com/shorts/{vid}", "format": "json"},
                     headers=UA, timeout=20)
    return r.json() if r.status_code == 200 else None


def channel_id(public_meta: list[dict]) -> str | None:
    cached = STATE / "yt_channel.txt"
    if os.environ.get("YT_CHANNEL_ID"):
        return os.environ["YT_CHANNEL_ID"]
    if cached.exists():
        return cached.read_text().strip()
    for meta in public_meta:
        url = meta.get("author_url")
        if not url:
            continue
        html = requests.get(url, headers=UA, timeout=20).text
        m = (re.search(r'"(?:externalId|channelId)":"(UC[\w-]{22})"', html)
             or re.search(r'youtube\.com/channel/(UC[\w-]{22})', html))
        if m:
            cached.write_text(m.group(1))
            return m.group(1)
    return None


def _feed(cid: str):
    """The feed often answers 503 for a while; try the channel and uploads-playlist URLs."""
    import time
    urls = [{"channel_id": cid}, {"playlist_id": "UU" + cid[2:]}]
    for attempt in range(6):
        for params in urls:
            r = requests.get("https://www.youtube.com/feeds/videos.xml", params=params,
                             headers=UA, timeout=20)
            if r.status_code == 200:
                return r.content
        print(f"[feed] {r.status_code}, retrying", file=sys.stderr)
        time.sleep(20 * (attempt + 1))
    return None


def feed_stats(cid: str) -> dict:
    content = _feed(cid)
    if content is None:
        print("[feed] unavailable; reporting public status only", file=sys.stderr)
        return {}
    r = type("R", (), {"content": content})
    out = {}
    for e in ET.fromstring(r.content).findall("a:entry", NS):
        vid = e.findtext("yt:videoId", namespaces=NS)
        group = e.find("media:group", NS)
        stats = group.find("media:community/media:statistics", NS) if group is not None else None
        rating = group.find("media:community/media:starRating", NS) if group is not None else None
        out[vid] = {
            "views": int(stats.get("views", 0)) if stats is not None else None,
            "likes": int(rating.get("count", 0)) if rating is not None else None,
            "went_public": e.findtext("a:published", namespaces=NS),
        }
    return out


def api_stats(ids: list[str]) -> dict:
    """Try the Data API with the upload login (works only if its scope allows reading)."""
    cid, sec, tok = (os.environ.get(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"))
    if not (cid and sec and tok):
        return {}
    try:
        at = requests.post("https://oauth2.googleapis.com/token", timeout=20, data={
            "client_id": cid, "client_secret": sec, "refresh_token": tok,
            "grant_type": "refresh_token"}).json()["access_token"]
        out = {}
        for i in range(0, len(ids), 50):
            r = requests.get("https://www.googleapis.com/youtube/v3/videos", timeout=20,
                             params={"part": "statistics,status", "id": ",".join(ids[i:i + 50])},
                             headers={"Authorization": f"Bearer {at}"})
            if r.status_code != 200:
                print(f"[api] {r.status_code} {r.text[:200]}", file=sys.stderr)
                return out
            for it in r.json().get("items", []):
                st = it.get("statistics", {})
                out[it["id"]] = {"views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)),
                                 "comments": int(st.get("commentCount", 0)),
                                 "privacy": it.get("status", {}).get("privacyStatus")}
        return out
    except Exception as e:  # noqa: BLE001
        print(f"[api] {e}", file=sys.stderr)
        return {}


def main() -> int:
    posted = json.loads((STATE / "posted.json").read_text())
    rows, public_meta = [], []
    for p in posted:
        vid = p.get("youtube")
        if not vid:
            continue
        meta = oembed(vid)
        if meta:
            public_meta.append(meta)
        rows.append({"tag": f"reel-{p['date']}-{p.get('slot', '?')}", "id": vid,
                     "title": p.get("title"), "public": bool(meta)})
    couple = STATE / "couple_posted.json"
    for name, p in (json.loads(couple.read_text()) if couple.exists() else {}).items():
        meta = oembed(p["youtube"])
        if meta:
            public_meta.append(meta)
        rows.append({"tag": f"couple-{name}", "id": p["youtube"],
                     "title": (meta or {}).get("title", name), "public": bool(meta)})
    cid = channel_id(public_meta)
    feed = api_stats([r["id"] for r in rows]) or (feed_stats(cid) if cid else {})
    for row in rows:
        row.update(feed.get(row["id"], {}))
        if row["id"] in feed:
            row["public"] = True
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    report = {"checked_at": now, "channel_id": cid, "shorts": rows,
              "note": "views/likes come from the public RSS feed (latest 15 public uploads)"}
    (STATE / "yt_stats.json").write_text(json.dumps(report, indent=2) + "\n")
    with open(STATE / "yt_stats_history.jsonl", "a") as f:
        f.write(json.dumps({"t": now, "v": {r["id"]: r.get("views") for r in rows if r.get("views") is not None}}) + "\n")
    for r in rows:
        print(f"{r['tag']:20} {r['id']} public={r['public']!s:5} views={r.get('views')} likes={r.get('likes')}  {r['title']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
