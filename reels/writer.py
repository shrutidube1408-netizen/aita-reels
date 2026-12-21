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
- Pick the ONE candidate with the strongest relationship conflict (partners, spouses,
  dating, exes, weddings, in-laws), a clear "who's wrong?" question, and a twist or a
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
    else:
        reel = _write_with_github_models(candidates)
    by_id = {s.id: s for s in candidates}
    return reel, by_id.get(reel.chosen_id) or candidates[0]


def _write_with_github_models(candidates: list[Story]) -> Reel:
    """Free option: GitHub Models, using the workflow's own GITHUB_TOKEN (no key, no billing).

    The free tier caps each request at roughly 8k tokens in, so only the top few
    candidates go in, trimmed."""
    import json

    import requests

    token = config.env("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("Set ANTHROPIC_API_KEY, or run in GitHub Actions with `models: read`")
    schema = json.dumps(Reel.model_json_schema())
    messages = [
        {"role": "system", "content": SYSTEM + "\n\nReply with ONLY a JSON object matching this JSON schema:\n" + schema},
        {"role": "user", "content": "Here are today's candidate posts. Pick one and write the reel.\n\n"
                                    + _listing(candidates[:5], 2000)},
    ]
    last_error = ""
    for model in (config.env("GITHUB_MODEL", "openai/gpt-4.1"), "openai/gpt-4o", "openai/gpt-4.1-mini"):
        for _ in range(2):
            r = requests.post(
                "https://models.github.ai/inference/chat/completions",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"model": model, "messages": messages, "response_format": {"type": "json_object"},
                      "max_tokens": 3000},
                timeout=120,
            )
            try:
                if r.status_code >= 400:
                    raise ValueError("bad status")
                text = r.json()["choices"][0]["message"]["content"]
            except Exception:
                last_error = f"{model}: HTTP {r.status_code} {r.headers.get('content-type')} {r.text[:300]!r}"
                print("[writer]", last_error)
                break  # try the next model
            try:
                reel = Reel.model_validate_json(text)
                print(f"[writer] script written by {model}")
                return reel
            except Exception as e:  # ask once more, showing the validation error
                last_error = f"{model}: invalid JSON: {e}"
                print("[writer]", last_error[:300])
                messages = messages[:2] + [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": f"That JSON did not match the schema: {e}. Reply with corrected JSON only."},
                ]
    raise RuntimeError("GitHub Models could not write a script: " + last_error)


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
