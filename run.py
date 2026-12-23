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


def publish_one(reel: Reel, mp4: str, today: str, slot: str, story_id: str, story_url: str,
                state: list[dict], args) -> list[str]:
    tags = " ".join("#" + h.lstrip("#") for h in reel.hashtags)
    credit = "Story inspired by a post on r/AmItheAsshole. Names changed. AI voice."
    caption = f"{reel.caption}\n\n{credit}\n\n{tags}"
    yt_title = reel.youtube_title.replace("#shorts", "").strip()

    # Public copy of the video + post text, picked up by the Instagram (Windsor.ai) poster.
    if config.env("PUBLISH_RELEASE") == "1":
        publish.github_release(mp4, {
            "date": today, "slot": slot, "reddit_id": story_id, "caption": caption,
            "youtube_title": yt_title, "hashtags": reel.hashtags,
            "first_comment": reel.first_comment, "thumb_offset_ms": 900,
        }, tag=f"reel-{today}-{slot}")

    entry = next((e for e in state if e.get("date") == today and e.get("slot") == slot), None)
    if entry is None:
        entry = {"date": today, "slot": slot, "reddit_id": story_id, "url": story_url, "title": yt_title}
        state.append(entry)
    failed = []
    if args.only in (None, "instagram") and not entry.get("instagram") and config.IG_ACCESS_TOKEN:
        try:
            entry["instagram"] = publish.instagram(mp4, caption)
        except Exception as e:
            failed.append(f"instagram: {e}")
    if args.only in (None, "youtube") and not entry.get("youtube") and config.YT_REFRESH_TOKEN:
        try:
            entry["youtube"] = publish.youtube(mp4, yt_title + " #shorts", caption, reel.hashtags)
        except Exception as e:
            failed.append(f"youtube: {e}")
    save_state(state)
    return failed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--now", action="store_true", help="publish immediately")
    ap.add_argument("--no-post", action="store_true", help="render only")
    ap.add_argument("--script", help="render a saved script JSON instead of fetching a story")
    ap.add_argument("--only", choices=["instagram", "youtube"], help="publish to one platform")
    ap.add_argument("--day", default="today", choices=["today", "tomorrow"],
                    help="which day (POST_TIMEZONE, India by default) the reels are for (tomorrow = make them the day before)")
    ap.add_argument("--slot", default="all", choices=["all", "s1", "s2"],
                    help="s1 = one standalone reel; s2 = a two-part series (published as s2 and s3); "
                         "all = both, the default for the early-morning scheduled run")
    ap.add_argument("--republish", help="comma-separated fixes/<release tag> folders: replace that "
                    "release's post.json (and reel.mp4 if the folder has one) and re-upload to YouTube")
    args = ap.parse_args()
    state = load_state()
    if args.republish:
        return republish(args.republish.split(","), state)
    codes = []
    for slot in (["s1", "s2"] if args.slot == "all" else [args.slot]):
        try:
            codes.append(make_slot(slot, args, state))
        except Exception as e:  # keep going so one failure doesn't cost the other slot
            print(f"[error] slot {slot}: {e}", file=sys.stderr)
            codes.append(1)
    return max(codes)


def republish(folders: list[str], state: list[dict]) -> int:
    """Correct an already-made reel: e.g. fix a misleading caption/title or a re-voiced video.
    The old YouTube upload (private) is left for the owner to ignore or delete."""
    import requests

    failed = 0
    for folder in (f.strip().rstrip("/") for f in folders if f.strip()):
        tag = folder.split("/")[-1]
        meta = json.loads(open(f"{folder}/post.json").read())
        mp4 = f"{folder}/reel.mp4"
        try:
            open(mp4, "rb").close()
        except FileNotFoundError:
            mp4 = str(config.OUT_DIR / f"{tag}.mp4")
            config.OUT_DIR.mkdir(exist_ok=True)
            url = f"https://github.com/{config.env('GITHUB_REPOSITORY')}/releases/download/{tag}/reel.mp4"
            r = requests.get(url, timeout=300)
            r.raise_for_status()
            open(mp4, "wb").write(r.content)
        meta.pop("video_url", None)
        publish.github_release(mp4, meta, tag=tag)
        entry = next((e for e in state if e.get("date") == meta.get("date") and e.get("slot") == meta.get("slot")), None)
        if config.YT_REFRESH_TOKEN:
            try:
                yt = publish.youtube(mp4, meta["youtube_title"] + " #shorts", meta["caption"], meta.get("hashtags", []))
                if entry is not None:
                    entry.setdefault("youtube_replaced", []).append(entry.get("youtube"))
                    entry["youtube"] = yt
                    entry["title"] = meta["youtube_title"]
                print(f"[republish] {tag}: new YouTube upload {yt}")
            except Exception as e:
                print(f"[error] {tag} youtube: {e}", file=sys.stderr)
                failed = 1
        save_state(state)
    return failed


def make_slot(slot_name: str, args, state: list[dict]) -> int:
    series = slot_name == "s2"
    day = datetime.now(ZoneInfo(config.POST_TIMEZONE)).date()
    if args.day == "tomorrow":
        day += timedelta(days=1)
    today = day.isoformat()
    if not args.no_post and any(e.get("date") == today and e.get("slot") == slot_name for e in state):
        print(f"[run] slot {slot_name} already done today")
        return 0

    config.OUT_DIR.mkdir(exist_ok=True)
    if args.script:
        data = json.loads(open(args.script).read())
        if "part1" in data:
            from reels.writer import Series
            written = Series.model_validate(data)
            series = True
        else:
            written = Reel.model_validate(data)
        story_id, story_url = written.chosen_id, ""
    else:
        from reels.fetch import fetch_candidates
        from reels.writer import write_reel
        used = {e["reddit_id"] for e in state if e.get("reddit_id")}
        candidates = fetch_candidates(used)
        print(f"[run] {len(candidates)} candidate stories")
        try:
            written, story = write_reel(candidates, series=series)
        except Exception as e:
            if not series:
                raise
            print(f"[run] two-part script failed ({e}); making one standalone reel for s2")
            series = False
            written, story = write_reel(candidates)
        story_id, story_url = story.id, story.url
        print(f"[run] picked {story.id}: {story.title}")

    if series:
        parts = [("s2", written.part1), ("s3", written.part2)]
    else:
        parts = [(slot_name, written)]

    videos = []
    for slot, reel in parts:
        stem = config.OUT_DIR / f"{today}_{slot}_{story_id}"
        stem.with_suffix(".json").write_text(reel.model_dump_json(indent=2))
        wav, mp4 = str(stem) + ".wav", str(stem) + ".mp4"
        timings, vlen = tts.synthesize([b.narration for b in reel.beats], reel.narrator_gender, wav)
        dur = render.render(reel, timings, wav, vlen, mp4)
        print(f"[run] rendered {mp4} ({dur:.1f}s)")
        videos.append((slot, reel, mp4))
    if args.no_post:
        return 0

    # YouTube uploads from this unaudited API project are private until made public by hand,
    # so they go up straight away. Set WAIT_FOR_POST_TIME=1 to hold publishing until POST_HOUR.
    if not args.now and config.env("WAIT_FOR_POST_TIME") == "1":
        wait_until_post_time()

    failed = []
    for slot, reel, mp4 in videos:
        failed += publish_one(reel, mp4, today, slot, story_id, story_url, state, args)
    for f in failed:
        print("[error]", f, file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
