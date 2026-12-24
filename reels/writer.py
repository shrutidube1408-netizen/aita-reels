"""Claude picks the best story and turns it into a <60s (about 40-45s) reel script with scene directions."""
from __future__ import annotations

import re
from typing import Literal

import anthropic
from pydantic import BaseModel, Field, model_validator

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
    narration: str = Field(description="1-2 very short spoken sentences, 4-14 words total, third person "
                                       "(he/she/they), e.g. 'He came home from a work trip. His car was gone.'")
    emphasis: list[str] = Field(default_factory=list, description="1-2 words from this beat's narration to "
                                "show in red, the most dramatic ones, e.g. ['gone']")
    caption: str = Field(default="", description="1-3 punchy words summing up the beat, e.g. 'NOT STOLEN.'")
    left_mood: Mood
    right_mood: Mood
    left_pose: Pose
    right_pose: Pose
    bubble_speaker: Literal["left", "right", "none"]
    bubble_text: str = Field(description="What that character says, max 4 words, '' if none")
    prop: Prop = Field(description="Object shown between the characters in this beat")
    tag_text: str = Field(default="", description="Tiny label next to the prop, max 12 chars, e.g. '1967', "
                          "'3 MONTHS', 'SCRAP', '$4,000', '' for none")
    tag_style: Literal["red", "white"] = Field(default="red", description="red = a key number/fact, white = a sign or name")


# Phrases that read as sexual even when the story only means sleeping arrangements.
INNUENDO = re.compile(r"\b(slept with|sleeps? with|sleeping with|in bed with|hook(ed|s|ing)? up|"
                      r"sex|sexual|affair with (his|her) (daughter|son|mom|mother|dad|father|sister|brother))\b", re.I)


class Reel(BaseModel):
    chosen_id: str = Field(description="id of the story you picked")
    narrator_gender: Literal["female", "male"] = Field(description="Gender of the main person (OP)")
    left: Character = Field(description="The main person (OP), always on the left")
    right: Character = Field(description="The partner/other person in the conflict")
    hook: str = Field(description="On-screen title for the first seconds, max 6 words, a curiosity gap")
    cover_top: str = Field(default="", description="Cover headline line 1, black, max 14 chars, e.g. 'THE LOCK'")
    cover_bottom: str = Field(default="", description="Cover headline line 2, red, max 12 chars, ends with "
                              "a period, e.g. 'STAYS.' Together they read like a verdict-bait headline: "
                              "'SHE SCRAPPED / HIS CAR.', 'NOBODY / NOTICED.'")
    verdict_question: str = Field(default="", description="End card question about the main person, "
                                  "max 16 chars, e.g. 'WAS HE WRONG?' or 'WAS SHE WRONG?'")
    beats: list[Beat] = Field(description="10 to 14 beats")
    youtube_title: str = Field(description="Under 70 chars, phrased the way people search YouTube: 'AITA for <what the poster did>?' in first person with the concrete detail (money, person, place), no hashtags")
    caption: str = Field(description="Caption: line 1 is a searchable keyword hook, then 1-2 short lines, "
                                     "then a share prompt, then a specific either/or verdict question")
    hashtags: list[str] = Field(description="4-6 niche hashtags without #")
    first_comment: str = Field(default="", description="Comment the account posts first and pins: a "
                               "specific either/or question about the story, max 20 words, one emoji")
    part_label: str = Field(default="", description="'PART 1' or 'PART 2' in a series, '' for a single reel")
    outro_title: str = Field(default="NTA or YTA?", description="End card headline, max 14 chars")
    outro_sub: str = Field(default="COMMENT YOUR VERDICT", description="End card line, max 24 chars")

    @model_validator(mode="after")
    def _long_enough(self):
        # Every reel (each series part too) must run 30-60 s; ~4 spoken words a second.
        words = sum(len(b.narration.split()) for b in self.beats)
        if words < 88:
            raise ValueError(f"narration is only {words} words; it must be 95-110 words in total "
                             "(add beats or detail so the reel runs over 30 seconds)")
        if words > 150:
            raise ValueError(f"narration is {words} words; cut it to 95-110 words")
        text = " ".join([self.hook, self.youtube_title, self.caption, self.first_comment]
                        + [t for b in self.beats for t in (b.narration, b.caption, b.bubble_text)]
                        + [getattr(self, f) for f in ("cover_top", "cover_bottom") if hasattr(self, f)])
        hit = INNUENDO.search(text)
        if hit:
            raise ValueError(f"'{hit.group(0)}' reads as sexual. Say literally what happened "
                             "(e.g. 'shared a bed with', 'fell asleep next to') everywhere")
        return self


class Series(BaseModel):
    chosen_id: str = Field(description="id of the story you picked")
    part1: Reel = Field(description="Part 1: setup, ends on a cliffhanger right before the big reveal")
    part2: Reel = Field(description="Part 2: one-line recap, the reveal and what happened next, ends on the question")


SYSTEM = """You write scripts for a faceless short-video account that retells relationship
stories from r/AmItheAsshole as fast, punchy, under-30-second vertical reels.

Rules:
- Pick the ONE candidate that will split the comments hardest: a romantic-partner or
  family conflict (partner, spouse, fiance(e), ex, in-laws, parents, siblings, step-family,
  weddings, money, inheritance, holidays, babies) where reasonable people would pick
  opposite sides. The best picks have both sides partly right, a choice that looks petty
  or harsh at first glance, a twist that flips who seems wrong, or a "you went too far"
  reaction to a real wrong. A high comments-to-score ratio means Reddit argued a lot:
  favour those. Avoid one-sided stories where everyone would say NTA, and avoid work
  and friend stories unless nothing else fits. Skip stories about minors' sexuality,
  abuse, self-harm, or anything graphic.
- The controversy must come from what actually happened in the story. Never exaggerate
  or invent drama in the hook, cover, title or captions.
- Retell it in your own words in THIRD PERSON, like a narrator ("He came home from a
  work trip. His car was gone. Not stolen. Thrown away."). Never copy sentences from
  the post. Change every name and drop identifying details.
- Style: very short declarative sentences, often 2-5 words, with deadpan punch lines
  ("Nobody noticed." "She never knew."). Concrete details (numbers, objects, times)
  beat adjectives.
- The total narration across all beats must be 95-110 words (about 30-33 seconds spoken). Beat 1 is a hook that
  makes people stop scrolling. The last beat ends on the question, e.g. "Was he
  wrong?" Do not reveal the verdict. Do not say "asshole"; say "wrong".
- Visual direction: the narrator is always on the LEFT, the other person on the RIGHT.
  Moods and poses should change between beats to match the drama. Use a prop when an
  object matters to the story, and a tag_text for the key number or sign (e.g. "1967",
  "3 MONTHS", "SCRAP"). Speech bubbles only for short, sharp lines ("TAKE IT OFF.").
- Keep everything brand-safe for Instagram and YouTube: no slurs, no explicit content.
- Never imply anything sexual, criminal or abusive that the story does not plainly say,
  above all between family members. Write what literally happened: "shared a bed with",
  "fell asleep next to", "stayed in his daughter's room", never "slept with", "sleeps with",
  "in bed with" or "hooked up". The same goes for the hook, cover headline, captions,
  title, first comment and narration. Clickbait must still be literally true.

Growth rules (these decide whether the reel is pushed to new viewers):
- The first 2 seconds decide everything. Beat 1 drops the viewer into the conflict with
  the most shocking fact, never a slow setup ("So, my boyfriend and I..." is banned).
  Good openings: "Her fiance invited his ex to the wedding. As a bridesmaid." /
  "Every morning he kissed his wife and left for work. He didn't have a job."
  The hook title is a curiosity gap that the story answers, e.g. "HE KEPT HER RING?!"
  cover_top + cover_bottom are the thumbnail headline (2-4 words total).
- Beat 1's first five words must already contain the conflict (who did what to whom).
  Background like "They married two years ago" or "She has a sister" is banned from
  beat 1; give it in beat 2 or 3, only if needed. Data from this account: the reel that
  opened "They had been happily married for twenty long years" lost 62% of its viewers
  in the first 3 seconds.
- Around the middle, add one re-hook line that raises the stakes ("And that was the
  nice part." / "Then his mom found out.").
- The last line asks a sharp either/or question with a stake, so people answer in one
  word ("Was she wrong to cancel the wedding?"), never a vague "What do you think?".
- Every beat must add new information or escalate. No filler, no moral lessons.
- Pick stories where commenters will split roughly 50/50, or where there is a twist.
- Caption line 1 reads like a search: who + what, e.g. "Boyfriend proposed with his ex's
  ring". Then one line of tension. Then a share prompt that fits the story, e.g.
  "Send this to the friend who'd lose it at her MIL". Then the verdict question made
  specific to this story ("Was she wrong to cancel, or was he? NTA or YTA").
- Hashtags: 4-6, specific to the story's topic (e.g. aita, redditstories, mil, wedding
  drama, relationshipadvice). Never generic tags like fyp, viral, explore, reels.
- first_comment is a pinned poll-style question that is easy to answer in one word,
  e.g. "Team bride or team groom? 👇"."""

SERIES_RULES = """

This time write a TWO-PART series from the one story (both parts follow every rule above,
each part 95-110 words of narration):
- part1: part_label "PART 1". Setup and escalation. Its LAST beat stops right before the
  reveal or the big twist, on a cliffhanger line such as "Then his mom stood up and said
  something nobody expected." It must NOT ask NTA or YTA. outro_title "PART 2 TONIGHT",
  outro_sub "FOLLOW SO YOU DON'T MISS IT". Its caption says Part 2 is out tonight and asks
  people to guess what happened next in the comments. youtube_title is the AITA question ending "(Part 1)".
  first_comment asks them to guess what happens next.
- part2: part_label "PART 2". Beat 1 recaps part 1 in one sentence ("Last time, ...").
  Then the reveal, what happened after (use the post's edits or updates if any), and it
  ends on the verdict question. Same characters as part1 (same labels, hair, shirts).
  Its caption mentions Part 1 is the previous reel. youtube_title is the AITA question ending "(Part 2)".
Set chosen_id to the story's id."""


def _learnings() -> str:
    """Lessons from the daily performance review (state/learnings.md), added to the rules."""
    path = config.ROOT / "state" / "learnings.md"
    try:
        text = path.read_text().strip()
    except FileNotFoundError:
        return ""
    if not text:
        return ""
    return ("\n\nLessons from this account's own reel performance (follow these; they come "
            "from real views, skip rates, watch time and likes):\n" + text[:4000])


def _listing(candidates: list[Story], body_chars: int) -> str:
    return "\n\n".join(
        f"<candidate id=\"{s.id}\" score=\"{s.score}\" comments=\"{s.comments}\">\n"
        f"<title>{s.title}</title>\n<body>{s.body[:body_chars]}</body>\n</candidate>"
        for s in candidates
    )


def write_reel(candidates: list[Story], series: bool = False):
    """Returns (Reel, Story), or (Series, Story) when series=True."""
    model, extra = (Series, SERIES_RULES) if series else (Reel, "")
    if config.env("ANTHROPIC_API_KEY"):
        reel = _write_with_claude(candidates, model, extra)
    elif config.env("GEMINI_API_KEY"):
        reel = _write_with_gemini(candidates, model, extra)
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
    # Best model first, then a fast "lite" model early, since the big ones are often
    # overloaded or slow on the free tier.
    order = preferred + auto[:1] + ["gemini-flash-lite-latest"] + auto[1:3] + [
        "gemini-flash-latest", "gemini-3.5-flash-lite"]
    seen, out = set(), []
    for n in order:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def _write_with_gemini(candidates: list[Story], target=Reel, extra: str = ""):
    """Free option: Google's Gemini API free tier (key from aistudio.google.com, no card)."""
    import json
    import time

    key = config.env("GEMINI_API_KEY")
    schema = json.dumps(target.model_json_schema())
    messages = [
        {"role": "system", "content": SYSTEM + _learnings() + extra + "\n\nReply with ONLY a JSON object matching this JSON schema:\n" + schema},
        {"role": "user", "content": "Here are today's candidate posts. Pick one and write the reel.\n\n"
                                    + _listing(candidates[:8], 4000)},
    ]
    last_error = ""
    models = _gemini_models(key)
    print("[writer] Gemini models to try:", models)
    # The free tier often answers 503 "high demand" for a few minutes: go round the
    # models up to 4 times, waiting longer each round, before giving up.
    for attempt in range(4):
        if attempt:
            print(f"[writer] all models busy, waiting {90 * attempt}s before round {attempt + 1}")
            time.sleep(90 * attempt)
        reel = _gemini_round(models, messages, key, target)
        if not isinstance(reel, str):
            return reel
        last_error = reel
    raise RuntimeError("Gemini could not write a script: " + last_error)


def _gemini_round(models, messages, key, target):
    """One pass over the models. Returns the parsed script, or the last error as a string."""
    import time

    import requests

    last_error = ""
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
                    timeout=150,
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
                reel = target.model_validate_json(text)
                print(f"[writer] script written by {model} in {time.time() - t0:.0f}s")
                return reel
            except Exception as e:  # ask once more, showing the validation error
                last_error = f"{model}: invalid JSON: {e}"
                print("[writer]", last_error[:300])
                msgs = messages + [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": f"That JSON did not match the schema: {e}. Reply with corrected JSON only."},
                ]
    return last_error


def _write_with_claude(candidates: list[Story], target=Reel, extra: str = ""):
    client = anthropic.Anthropic()
    listing = _listing(candidates, 6000)
    response = client.beta.messages.parse(
        model=config.CLAUDE_MODEL,
        max_tokens=16000,
        system=SYSTEM + _learnings() + extra,
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{
            "role": "user",
            "content": "Here are today's candidate posts. Pick one and write the reel.\n\n" + listing,
        }],
        output_format=target,
    )
    if response.stop_reason == "refusal" or response.parsed_output is None:
        raise RuntimeError(f"Claude did not return a script (stop_reason={response.stop_reason})")
    return response.parsed_output
