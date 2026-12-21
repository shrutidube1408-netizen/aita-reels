"""Daily job: find a story -> write the script -> voice -> render -> wait for post time -> publish.

  python run.py                 # full daily run (waits for POST_HOUR, then posts)
  python run.py --now           # skip the wait
  python run.py --no-post       # make the video only (saved in out/)
  python run.py --script samples/demo_reel.json --no-post   # render a saved script, no Reddit/Claude
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from reels import config, publish, render, tts
from reels.writer import Reel


def load_state() -> list[dict]:
    if config.STATE_FILE.exists():
        return json.loads(config.STATE_FILE.read_text())
    return []


def save_state(state: list[dict]) -> None:
    config.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    config.STATE_FILE.write_text(json.dumps(state, indent=2) + "\n")


def wait_until_post_time() -> None:
    tz = ZoneInfo(config.POST_TIMEZONE)
    now = datetime.now(tz)
    target = now.replace(hour=config.POST_HOUR, minute=config.POST_MINUTE, second=0, microsecond=0)
    wait = (target - now).total_seconds()
    if wait < -3600:  # more than an hour late: today's slot was missed, post anyway
        print(f"[schedule] {-wait / 60:.0f} min past post time, posting now")
        return
    if wait > 0:
        print(f"[schedule] sleeping {wait / 60:.0f} min until {target:%H:%M %Z}")
        time.sleep(wait)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--now", action="store_true", help="publish immediately")
    ap.add_argument("--no-post", action="store_true", help="render only")
    ap.add_argument("--script", help="render a saved script JSON instead of fetching a story")
    ap.add_argument("--only", choices=["instagram", "youtube"], help="publish to one platform")
    args = ap.parse_args()

    state = load_state()
    today = datetime.now(ZoneInfo(config.POST_TIMEZONE)).date().isoformat()
    if not args.no_post and any(e.get("date") == today and e.get("youtube") for e in state):
        print("[run] already posted today")
        return 0

    config.OUT_DIR.mkdir(exist_ok=True)
    if args.script:
        reel = Reel.model_validate(json.loads(open(args.script).read()))
        story_id, story_url = reel.chosen_id, ""
    else:
        from reels.fetch import fetch_candidates
        from reels.writer import write_reel
        used = {e["reddit_id"] for e in state if e.get("reddit_id")}
        candidates = fetch_candidates(used)
        print(f"[run] {len(candidates)} candidate stories")
        reel, story = write_reel(candidates)
        story_id, story_url = story.id, story.url
        print(f"[run] picked {story.id}: {story.title}")

    stem = config.OUT_DIR / f"{today}_{story_id}"
    stem.with_suffix(".json").write_text(reel.model_dump_json(indent=2))
    wav, mp4 = str(stem) + ".wav", str(stem) + ".mp4"
    timings, vlen = tts.synthesize([b.narration for b in reel.beats], reel.narrator_gender, wav)
    dur = render.render(reel, timings, wav, vlen, mp4)
    print(f"[run] rendered {mp4} ({dur:.1f}s)")
    if args.no_post:
        return 0

    tags = " ".join("#" + h.lstrip("#") for h in reel.hashtags)
    credit = "Story inspired by a post on r/AmItheAsshole. Names changed. AI voice."
    caption = f"{reel.caption}\n\n{credit}\n\n{tags}"

    # Public copy of the video + post text, picked up by the Instagram (Windsor.ai) poster.
    if config.env("PUBLISH_RELEASE") == "1":
        publish.github_release(mp4, {
            "date": today, "reddit_id": story_id, "caption": caption,
            "youtube_title": reel.youtube_title, "hashtags": reel.hashtags,
            "thumb_offset_ms": 900,
        }, tag=f"reel-{today}")

    if not args.now:
        wait_until_post_time()

    entry = next((e for e in state if e.get("date") == today and e.get("reddit_id") == story_id), None)
    if entry is None:
        entry = {"date": today, "reddit_id": story_id, "url": story_url, "title": reel.youtube_title}
        state.append(entry)
    failed = []
    if args.only in (None, "instagram") and not entry.get("instagram") and config.IG_ACCESS_TOKEN:
        try:
            entry["instagram"] = publish.instagram(mp4, caption)
        except Exception as e:
            failed.append(f"instagram: {e}")
    if args.only in (None, "youtube") and not entry.get("youtube") and config.YT_REFRESH_TOKEN:
        try:
            entry["youtube"] = publish.youtube(mp4, reel.youtube_title, caption, reel.hashtags)
        except Exception as e:
            failed.append(f"youtube: {e}")
    save_state(state)
    for f in failed:
        print("[error]", f, file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
