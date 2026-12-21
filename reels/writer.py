"""Claude picks the best story and turns it into a <30s reel script with scene directions."""
from __future__ import annotations

from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from . import config
from .fetch import Story

Mood = Literal["neutral", "happy", "angry", "sad", "shocked", "smug"]
Pose = Literal["idle", "point", "arms_crossed", "hands_up", "facepalm"]
Prop = Literal[
    "none", "phone", "ring", "broken_heart", "heart", "money", "gift",
    "cake", "door", "suitcase", "house", "car", "calendar", "wine", "question",
]
Hair = Literal["black", "brown", "blonde", "red", "gray"]
Shirt = Literal["pink", "blue", "green", "yellow", "purple", "red", "teal", "orange"]


class Character(BaseModel):
    label: str = Field(description="Name tag shown under the character, max 8 chars, e.g. 'ME' or 'JAKE'")
    gender: Literal["female", "male"]
    hair: Hair
    shirt: Shirt


class Beat(BaseModel):
    narration: str = Field(description="One spoken sentence, 5-16 words, first person")
    caption: str = Field(description="1-3 punchy words shown huge on screen, e.g. 'HIS MOM?!'")
    left_mood: Mood
    right_mood: Mood
    left_pose: Pose
    right_pose: Pose
    bubble_speaker: Literal["left", "right", "none"]
    bubble_text: str = Field(description="What that character says, max 4 words, '' if none")
    prop: Prop = Field(description="Object shown between the characters in this beat")


class Reel(BaseModel):
    chosen_id: str = Field(description="id of the story you picked")
    narrator_gender: Literal["female", "male"]
    left: Character = Field(description="The narrator (OP)")
    right: Character = Field(description="The partner/other person in the conflict")
    hook: str = Field(description="On-screen title for the first seconds, max 6 words")
    beats: list[Beat] = Field(description="5 to 8 beats")
    youtube_title: str = Field(description="Under 70 chars, curiosity-driven, ends with #shorts")
    caption: str = Field(description="Instagram/YouTube caption, 2-4 short lines, ends asking NTA or YTA")
    hashtags: list[str] = Field(description="6-10 hashtags without #")


SYSTEM = """You write scripts for a faceless short-video account that retells relationship
stories from r/AmItheAsshole as fast, punchy, under-30-second vertical reels.

Rules:
- Pick the ONE candidate with the strongest ROMANTIC relationship conflict: the poster
  vs their boyfriend, girlfriend, partner, spouse, fiance(e), date or ex (a partner's
  family can be involved). Juicy family drama (in-laws, parents, siblings, weddings) is
  the next best choice. Avoid work and friend stories unless nothing else fits. Prefer a
  clear "who's wrong?" question, and a twist or a
  line people will argue about in the comments. Skip stories about minors' sexuality,
  abuse, self-harm, or anything graphic.
- Retell it in your own words in first person as the original poster. Never copy
  sentences from the post. Change every name and drop identifying details.
- The total narration across all beats must be 55-72 words. It is read fast, so use
  short, spoken sentences. Beat 1 is a hook that makes people stop scrolling.
  The last beat ends on the question, e.g. "So... am I wrong?" Do not reveal the
  verdict. Do not say "asshole"; say "wrong" or "the jerk".
- Visual direction: the narrator is always on the LEFT, the other person on the RIGHT.
  Moods and poses should change between beats to match the drama. Use a prop when an
  object matters to the story. Captions are the 1-3 most dramatic words of the beat.
- Keep everything brand-safe for Instagram and YouTube: no slurs, no explicit content."""


def _listing(candidates: list[Story], body_chars: int) -> str:
    return "\n\n".join(
        f"<candidate id=\"{s.id}\" score=\"{s.score}\" comments=\"{s.comments}\">\n"
        f"<title>{s.title}</title>\n<body>{s.body[:body_chars]}</body>\n</candidate>"
        for s in candidates
    )


def write_reel(candidates: list[Story]) -> tuple[Reel, Story]:
    if config.env("ANTHROPIC_API_KEY"):
        reel = _write_with_claude(candidates)
    elif config.env("GEMINI_API_KEY"):
        reel = _write_with_gemini(candidates)
    else:
        raise RuntimeError("Add a GEMINI_API_KEY (free) or ANTHROPIC_API_KEY secret")
    by_id = {s.id: s for s in candidates}
    return reel, by_id.get(reel.chosen_id) or candidates[0]


GEMINI = "https://generativelanguage.googleapis.com/v1beta"


def _gemini_models(key: str) -> list[str]:
    """Free-tier text models, best first. Google renames models often, so ask the API."""
    import re

    import requests

    preferred = [m for m in config.env("GEMINI_MODEL").split(",") if m]
    try:
        r = requests.get(f"{GEMINI}/models", params={"key": key, "pageSize": 200}, timeout=30)
        r.raise_for_status()
        names = [m["name"].split("/", 1)[1] for m in r.json().get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
    except Exception as e:
        print("[writer] could not list Gemini models:", e)
        names = []
    skip = re.compile(r"tts|image|audio|live|embed|vision|thinking-exp|learnlm|robotics|computer|native")

    def rank(n: str):
        ver = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)", n)[:1]] or [0.0]
        return (("pro" not in n), ("flash" in n and "lite" not in n), ("preview" not in n and "exp" not in n), ver[0])

    auto = sorted((n for n in names if n.startswith("gemini") and not skip.search(n)), key=rank, reverse=True)
    fallback = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash-lite"]
    seen, out = set(), []
    for n in preferred + auto[:4] + fallback:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def _write_with_gemini(candidates: list[Story]) -> Reel:
    """Free option: Google's Gemini API free tier (key from aistudio.google.com, no card)."""
    import json
    import time

    import requests

    key = config.env("GEMINI_API_KEY")
    schema = json.dumps(Reel.model_json_schema())
    messages = [
        {"role": "system", "content": SYSTEM + "\n\nReply with ONLY a JSON object matching this JSON schema:\n" + schema},
        {"role": "user", "content": "Here are today's candidate posts. Pick one and write the reel.\n\n"
                                    + _listing(candidates[:8], 4000)},
    ]
    last_error = ""
    models = _gemini_models(key)
    print("[writer] Gemini models to try:", models)
    for model in models:
        msgs = list(messages)
        for _ in range(2):
            t0 = time.time()
            try:
                r = requests.post(
                    f"{GEMINI}/openai/chat/completions",
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json={"model": model, "messages": msgs, "response_format": {"type": "json_object"},
                          "reasoning_effort": "low"},
                    timeout=300,
                )
            except requests.RequestException as e:
                last_error = f"{model}: {type(e).__name__} after {time.time() - t0:.0f}s"
                print("[writer]", last_error)
                break  # try the next model
            try:
                if r.status_code >= 400:
                    raise ValueError("bad status")
                text = r.json()["choices"][0]["message"]["content"]
            except Exception:
                last_error = f"{model}: HTTP {r.status_code} {r.text[:300]!r}"
                print("[writer]", last_error)
                break  # try the next model
            text = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
            try:
                reel = Reel.model_validate_json(text)
                print(f"[writer] script written by {model} in {time.time() - t0:.0f}s")
                return reel
            except Exception as e:  # ask once more, showing the validation error
                last_error = f"{model}: invalid JSON: {e}"
                print("[writer]", last_error[:300])
                msgs = messages + [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": f"That JSON did not match the schema: {e}. Reply with corrected JSON only."},
                ]
    raise RuntimeError("Gemini could not write a script: " + last_error)


def _write_with_claude(candidates: list[Story]) -> Reel:
    client = anthropic.Anthropic()
    listing = _listing(candidates, 6000)
    response = client.beta.messages.parse(
        model=config.CLAUDE_MODEL,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{
            "role": "user",
            "content": "Here are today's candidate posts. Pick one and write the reel.\n\n" + listing,
        }],
        output_format=Reel,
    )
    if response.stop_reason == "refusal" or response.parsed_output is None:
        raise RuntimeError(f"Claude did not return a script (stop_reason={response.stop_reason})")
    return response.parsed_output
