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


def write_reel(candidates: list[Story]) -> tuple[Reel, Story]:
    client = anthropic.Anthropic()
    listing = "\n\n".join(
        f"<candidate id=\"{s.id}\" score=\"{s.score}\" comments=\"{s.comments}\">\n"
        f"<title>{s.title}</title>\n<body>{s.body[:6000]}</body>\n</candidate>"
        for s in candidates
    )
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
    reel = response.parsed_output
    by_id = {s.id: s for s in candidates}
    story = by_id.get(reel.chosen_id) or candidates[0]
    return reel, story
