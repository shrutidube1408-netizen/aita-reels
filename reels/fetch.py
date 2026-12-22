"""Find fresh, popular relationship stories on r/AmItheAsshole.

Sources are tried in order until one returns posts:
  1. Reddit OAuth API (only if REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET are set; Reddit
     now approves new API apps case by case)
  2. Reddit's public JSON listing (often blocked from cloud IPs, but free)
  3. Arctic Shift, a public Reddit archive API (no key needed)
  4. PullPush, a second archive API, newest posts (no key needed)
If every source is down, stories saved by the last good fetch (state/story_cache.json)
are used, so a reel still goes out.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass

import requests

from . import config

RELATIONSHIP_WORDS = re.compile(
    r"\b(boyfriend|girlfriend|bf|gf|husband|wife|partner|fianc[eé]e?|spouse|ex|"
    r"dating|date|wedding|marriage|married|engaged|proposal|propose[d]?|anniversary|"
    r"in-laws?|mother-in-law|situationship|cheat(ed|ing)?|divorce|"
    r"mom|mother|dad|father|parents?|sister|brother|siblings?|daughter|son|"
    r"step-?(mom|mother|dad|father|daughter|son|sister|brother|kids?)|"
    r"grandma|grandmother|grandpa|grandfather|aunt|uncle|cousin|twins?|"
    r"mil|fil|sil|bil|inheritance|funeral|baby shower|gender reveal|"
    r"christmas|thanksgiving|family)\b",
    re.I,
)
ROMANTIC_TITLE = re.compile(
    r"\b(boyfriend|girlfriend|bf|gf|husband|wife|partner|fianc[eé]e?|ex|date|dating|wedding)\b", re.I)
SKIP_FLAIRS = {"META", "Open Forum", "UPDATE", "TL;DR"}


@dataclass
class Story:
    id: str
    title: str
    body: str
    score: int
    comments: int
    flair: str
    url: str

    def relationship_score(self) -> int:
        score = len(RELATIONSHIP_WORDS.findall(self.title)) * 3 + min(
            len(RELATIONSHIP_WORDS.findall(self.body)), 10
        )
        return score + 6 * len(ROMANTIC_TITLE.findall(self.title))


# Verdict flairs that mean the comments did not simply side with the poster.
DIVISIVE_FLAIRS = re.compile(r"asshole|everyone sucks|no a-?holes", re.I)


def _drama_rank(s: "Story") -> float:
    """Popular, on-theme and, above all, argued-over: lots of comments for its score."""
    controversy = min(s.comments / max(s.score, 1), 1.5)
    flair = 1.3 if s.flair and DIVISIVE_FLAIRS.search(s.flair) and "not the" not in s.flair.lower() else 1.0
    return (s.score + 3 * s.comments) * (1 + s.relationship_score() / 10) * (1 + controversy) * flair


def _session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = config.REDDIT_USER_AGENT
    return s


def _from_reddit_children(children: list[dict]) -> list[Story]:
    out = []
    for c in children:
        d = c.get("data", c)
        out.append(
            Story(
                id=d["id"],
                title=d.get("title", ""),
                body=d.get("selftext", ""),
                score=int(d.get("score") or 0),
                comments=int(d.get("num_comments") or 0),
                flair=d.get("link_flair_text") or "",
                url=f"https://www.reddit.com/r/{config.SUBREDDIT}/comments/{d['id']}/",
            )
        )
    return out


def _reddit_oauth() -> list[Story]:
    cid, secret = config.env("REDDIT_CLIENT_ID"), config.env("REDDIT_CLIENT_SECRET")
    if not (cid and secret):
        return []
    s = _session()
    tok = s.post(
        "https://www.reddit.com/api/v1/access_token",
        auth=(cid, secret),
        data={"grant_type": "client_credentials"},
        timeout=30,
    )
    tok.raise_for_status()
    s.headers["Authorization"] = f"bearer {tok.json()['access_token']}"
    stories = []
    for window in ("day", "week"):
        r = s.get(
            f"https://oauth.reddit.com/r/{config.SUBREDDIT}/top",
            params={"t": window, "limit": 100},
            timeout=30,
        )
        r.raise_for_status()
        stories += _from_reddit_children(r.json()["data"]["children"])
    return stories


def _reddit_public() -> list[Story]:
    s = _session()
    stories = []
    for window in ("day", "week"):
        r = s.get(
            f"https://www.reddit.com/r/{config.SUBREDDIT}/top.json",
            params={"t": window, "limit": 100, "raw_json": 1},
            timeout=30,
        )
        r.raise_for_status()
        stories += _from_reddit_children(r.json()["data"]["children"])
    return stories


def _arctic_shift() -> list[Story]:
    s = _session()
    # Posts from 2 to 12 days ago, so votes have had time to settle. Several windows,
    # because the API returns at most 100 posts a call and we post 3 reels a day.
    now = int(time.time())
    stories: list[Story] = []
    errors = []
    for after_d, before_d in ((5, 2), (8, 5), (12, 8)):
        # The API sometimes answers 5xx (e.g. 530) for a few minutes: retry with backoff.
        for attempt in range(3):
            try:
                r = s.get(
                    "https://arctic-shift.photon-reddit.com/api/posts/search",
                    params={
                        "subreddit": config.SUBREDDIT,
                        "after": now - after_d * 86400,
                        "before": now - before_d * 86400,
                        "limit": 100,
                        "sort": "desc",
                        "fields": "id,title,selftext,score,num_comments,link_flair_text",
                    },
                    timeout=60,
                )
                r.raise_for_status()
                stories += _from_reddit_children(r.json().get("data", []))
                break
            except Exception as e:
                print(f"[fetch] arctic shift window {after_d}-{before_d}d, try {attempt + 1}: {e}")
                if attempt == 2:
                    errors.append(str(e))
                else:
                    time.sleep(30 * 2 ** attempt)
        if errors and not stories:
            break  # still down after retries: stop and let the next source try
    if not stories and errors:
        raise RuntimeError(errors[-1])
    return stories


def _pullpush() -> list[Story]:
    """Backup archive (api.pullpush.io) for when Arctic Shift is down."""
    s = _session()
    now = int(time.time())
    r = s.get(
        "https://api.pullpush.io/reddit/search/submission/",
        params={"subreddit": config.SUBREDDIT, "before": now - 6 * 3600, "size": 100,
                "sort": "desc", "sort_type": "created_utc"},
        timeout=90,
    )
    r.raise_for_status()
    data = r.json().get("data", [])
    print(f"[fetch] pullpush returned {len(data)} posts")
    return _from_reddit_children(data)


def _reddit_rss() -> list[Story]:
    """Reddit's RSS feed of the week's top posts; sometimes allowed when JSON is blocked."""
    import html
    import xml.etree.ElementTree as ET

    s = _session()
    out = []
    for host in ("https://old.reddit.com", "https://www.reddit.com"):
        try:
            r = s.get(f"{host}/r/{config.SUBREDDIT}/top/.rss", params={"t": "week", "limit": 100}, timeout=30)
            r.raise_for_status()
        except Exception as e:
            print(f"[fetch] rss {host}: {e}")
            continue
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for e in ET.fromstring(r.content).findall("a:entry", ns):
            pid = (e.findtext("a:id", "", ns) or "").removeprefix("t3_")
            body = re.sub(r"<[^>]+>", " ", html.unescape(e.findtext("a:content", "", ns) or ""))
            body = re.sub(r"\s*submitted by .*$", "", re.sub(r"\s+", " ", body)).strip()
            # RSS has no vote counts; rank by position in the top list instead.
            out.append(Story(pid, e.findtext("a:title", "", ns), body, 1000 - len(out), 0, "",
                             f"https://www.reddit.com/r/{config.SUBREDDIT}/comments/{pid}/"))
        if out:
            break
    print(f"[fetch] rss returned {len(out)} posts")
    return out


def fetch_candidates(exclude_ids: set[str], limit: int = 12) -> list[Story]:
    stories: list[Story] = []
    errors = []
    # The archive APIs sometimes go down for a while: try every source, and if all
    # fail, wait and go round again (about 25 minutes in total) before giving up.
    for round_ in range(4):
        if round_:
            print(f"[fetch] every source failed, waiting {5 * round_} min before round {round_ + 1}")
            time.sleep(300 * round_)
            errors = []
        for source in (_reddit_oauth, _reddit_public, _arctic_shift, _pullpush, _reddit_rss):
            try:
                stories = source()
            except Exception as e:  # try the next source
                errors.append(f"{source.__name__}: {e}")
                continue
            if stories:
                print(f"[fetch] {len(stories)} posts from {source.__name__}")
                break
        if stories or _load_cache():
            break
    if not stories:
        stories = _load_cache()
        if not stories:
            raise RuntimeError("No stories from any source: " + "; ".join(errors))
        print(f"[fetch] every source failed, using {len(stories)} cached stories: " + "; ".join(errors)[:300])

    seen, good = set(), []
    for st in stories:
        if st.id in seen or st.id in exclude_ids:
            continue
        seen.add(st.id)
        if st.flair in SKIP_FLAIRS or st.body in ("", "[removed]", "[deleted]"):
            continue
        if not (600 <= len(st.body) <= 9000):
            continue
        if st.title.lower().startswith(("update", "meta")):
            continue
        if st.relationship_score() < 4:
            continue
        good.append(st)

    good.sort(key=_drama_rank, reverse=True)
    _save_cache(good[:60])
    return good[:limit]


CACHE_FILE = config.ROOT / "state" / "story_cache.json"


def _save_cache(stories: list[Story]) -> None:
    if len(stories) >= 10:  # only replace the cache with a healthy batch
        CACHE_FILE.write_text(json.dumps([asdict(s) for s in stories], indent=1))


def _load_cache() -> list[Story]:
    try:
        return [Story(**d) for d in json.loads(CACHE_FILE.read_text())]
    except Exception:
        return []
