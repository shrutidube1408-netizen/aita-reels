"""Publish a finished couple reel:  python -m couple.publish couple/scripts/hate.json out/hate.mp4

Uploads it to YouTube, and attaches it to a GitHub release so the Instagram poster can fetch it.
state/couple_posted.json remembers what went out, so running it twice never uploads twice.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from reels import config, publish

STATE = config.ROOT / "state" / "couple_posted.json"


def main() -> int:
    script, video = Path(sys.argv[1]), sys.argv[2]
    post, name = json.loads(script.read_text())["post"], script.stem
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    entry = state.setdefault(name, {})
    caption = f"{post['caption']}\n\n" + " ".join("#" + h for h in post["hashtags"])
    try:
        if not entry.get("youtube"):
            entry["youtube"] = publish.youtube(video, post["youtube_title"] + " #shorts", caption, post["hashtags"],
                                               post.get("youtube_publish_at", ""))
            entry["date"] = datetime.now(ZoneInfo(config.POST_TIMEZONE)).date().isoformat()
        if not entry.get("video_url"):
            entry["video_url"] = publish.github_release(video, {**post, "caption": caption}, tag=f"couple-{name}")
    finally:
        STATE.write_text(json.dumps(state, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
