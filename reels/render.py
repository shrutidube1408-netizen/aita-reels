"""Assemble the reel: animated frames (Pillow) piped into ffmpeg with the voiceover."""
from __future__ import annotations

import math
import random
import re
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import art, config
from .config import ASSETS, FPS, HEIGHT, WIDTH
from .tts import OUTRO, BeatTiming
from .writer import Reel

PAPER = (239, 228, 208)
GROUND_Y = 1290
LEFT_X, RIGHT_X = 255, 825
CAPTION_Y = 1420
MUTED = (110, 102, 94)


def _paper() -> Image.Image:
    rng = np.random.default_rng(7)
    base = np.empty((HEIGHT, WIDTH, 3), dtype=np.int16)
    base[:] = PAPER
    noise = rng.integers(-6, 7, size=(HEIGHT // 4, WIDTH // 4, 1), dtype=np.int16)
    noise = np.repeat(np.repeat(noise, 4, axis=0), 4, axis=1)
    fine = rng.integers(-4, 5, size=(HEIGHT, WIDTH, 1), dtype=np.int16)
    img = np.clip(base + noise + fine, 0, 255).astype(np.uint8)
    bg = Image.fromarray(img, "RGB")
    d = ImageDraw.Draw(bg)
    d.line([(90, GROUND_Y), (WIDTH - 90, GROUND_Y)], fill=art.INK[:3], width=4)
    f = art.font("Nunito.ttf", 30)
    d.text((90, 150), "r/AmItheAsshole story", font=f, fill=MUTED)
    d.text((WIDTH - 90, 150), "AI voice", font=f, fill=MUTED, anchor="ra")
    return bg


def _caption_chunks(words, max_words=3):
    """Group spoken words into 1-3 word on-screen phrases, breaking at punctuation."""
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= max_words or re.search(r"[.,!?;:…]$", w.text):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return chunks


def _clean(word: str) -> str:
    return re.sub(r"[^a-z0-9']", "", word.lower())


def _text_fit(text: str, max_w: int, size: int, name="Anton-Regular.ttf"):
    while size > 40:
        f = art.font(name, size)
        if f.getlength(text) <= max_w:
            return f
        size -= 6
    return art.font(name, 40)


def _paste_scaled(frame: Image.Image, img: Image.Image, center: tuple[int, int], scale: float):
    if scale <= 0.02:
        return
    if abs(scale - 1) > 0.01:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.BILINEAR)
    frame.alpha_composite(img, (int(center[0] - img.width / 2), int(center[1] - img.height / 2)))


def _chunks(words, size=3):
    return [words[i:i + size] for i in range(0, len(words), size)]


def _pop_sound(sr=48000) -> np.ndarray:
    t = np.arange(int(0.09 * sr)) / sr
    f = 900 * np.exp(-t * 18) + 300
    return (0.25 * np.sin(2 * np.pi * np.cumsum(f) / sr) * np.exp(-t * 40)).astype(np.float32)


def render(reel: Reel, timings: list[BeatTiming], voice_wav: str, voice_len: float, out_path: str) -> float:
    # Hold the end card longer if needed so every reel is at least MIN_SECONDS long.
    duration = max(voice_len + OUTRO, config.MIN_SECONDS)
    nframes = int(math.ceil(duration * FPS))
    bg = _paper().convert("RGBA")
    beat_tags = [art.tag(b.tag_text, b.tag_style) if b.tag_text.strip() else None for b in reel.beats]
    bubbles = [
        art.bubble(b.bubble_text, "left" if b.bubble_speaker == "left" else "right")
        if b.bubble_speaker != "none" and b.bubble_text.strip() else None
        for b in reel.beats
    ]
    chunks = [_caption_chunks(t.words) for t in timings]
    emph = [{_clean(w) for e in b.emphasis for w in e.split()} for b in reel.beats]
    top, bottom = reel.cover_top.strip().upper(), reel.cover_bottom.strip().upper()
    if not (top or bottom):
        hw = reel.hook.upper().split()
        top, bottom = " ".join(hw[: (len(hw) + 1) // 2]), " ".join(hw[(len(hw) + 1) // 2:])
    head_f = min(_text_fit(top, 960, 190).size, _text_fit(bottom, 960, 190).size)
    # lowest pixel of the full-size headline, plus a small gap
    head_bottom = 330 + int(head_f * 0.98) + art.font("Anton-Regular.ttf", head_f).getbbox(bottom, anchor="mm")[3] + 12
    small_head = art.font("Anton-Regular.ttf", max(40, int(head_f * 0.5)))
    rng = random.Random(1)
    part_badge = None
    if reel.part_label.strip():
        bf = art.font("ArchivoBlack-Regular.ttf", 44)
        label = reel.part_label.strip().upper()
        w = int(bf.getlength(label)) + 56
        part_badge = Image.new("RGBA", (w, 72), (0, 0, 0, 0))
        bd = ImageDraw.Draw(part_badge)
        bd.rounded_rectangle((0, 0, w - 1, 71), 20, fill=art.RED)
        bd.text((w // 2, 36), label, font=bf, fill=(255, 255, 255), anchor="mm")

    # --- audio: voice + a soft pop on every beat + optional music bed
    sfx_path = Path(out_path).with_suffix(".sfx.wav")
    sr = 48000
    sfx = np.zeros(int(duration * sr) + sr, dtype=np.float32)
    pop = _pop_sound(sr)
    for t in [b.start for b in timings] + [voice_len]:
        i = int(t * sr)
        sfx[i:i + len(pop)] += pop
    import soundfile as sf
    sf.write(sfx_path, sfx, sr)
    music = sorted((ASSETS / "music").glob("*.mp3")) + sorted((ASSETS / "music").glob("*.m4a"))

    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-",
           "-i", voice_wav, "-i", str(sfx_path)]
    mix = "[1:a]aresample=48000,volume=1.0[v];[2:a]volume=0.6[s];"
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(rng.choice(music))]
        mix += "[3:a]volume=0.10[m];[v][s][m]amix=inputs=3:normalize=0:duration=first,loudnorm=I=-14:TP=-1.5:LRA=11[a]"
    else:
        mix += "[v][s]amix=inputs=2:normalize=0:duration=longest,loudnorm=I=-14:TP=-1.5:LRA=11[a]"
    cmd += ["-filter_complex", mix, "-map", "0:v", "-map", "[a]", "-t", f"{duration:.2f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-profile:v", "high", "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
            "-movflags", "+faststart", out_path]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    for fi in range(nframes):
        t = fi / FPS
        bi = 0
        for i, b in enumerate(timings):
            if t >= b.start:
                bi = i
        beat, bt = reel.beats[bi], timings[bi]
        since = t - bt.start
        frame = bg.copy()

        # characters
        head_top = [0, 0]
        for side, ch, mood, pose, x, phase in (
            (0, reel.left, beat.left_mood, beat.left_pose, LEFT_X, 0.0),
            (1, reel.right, beat.right_mood, beat.right_pose, RIGHT_X, 1.9),
        ):
            spr = art.character(ch.gender, ch.hair, ch.shirt, mood, pose, side == 1)
            jx = 0
            if mood in ("angry", "shocked") and since < 0.35:
                jx = rng.randint(-6, 6)
            hop = int(-12 * math.sin(math.pi * min(1, since / 0.22))) if since < 0.22 else 0
            y = GROUND_Y - spr.height + int(22 * art.CHAR_SCALE) + art.bob(t, phase, 3) + hop
            frame.alpha_composite(spr, (x - spr.width // 2 + jx, y))
            head_top[side] = y + int(art.HEAD_TOP * art.CHAR_SCALE)

        # prop between them
        pr = art.prop(beat.prop)
        if pr is not None:
            sc = art.ease_out_back(since / 0.25)
            _paste_scaled(frame, pr, (WIDTH // 2, GROUND_Y - 150 + art.bob(t, 0.7, 5)), sc * 0.75)
        tg = beat_tags[bi]
        if tg is not None:
            _paste_scaled(frame, tg, (WIDTH // 2, GROUND_Y - (330 if pr is not None else 160)),
                          art.ease_out_back((since - 0.12) / 0.22))

        # speech bubble above the speaker
        bub = bubbles[bi]
        if bub is not None and not (bi == 0 and since < 1.2):  # headline owns the top at first
            left = beat.bubble_speaker == "left"
            sx = LEFT_X - 50 + bub.width // 2 if left else RIGHT_X + 50 - bub.width // 2
            sx = min(max(sx, bub.width // 2 + 30), WIDTH - bub.width // 2 - 30)
            bottom_y = head_top[0 if left else 1] - 20
            # In beat 1 the big headline is still up: shrink a tall bubble to fit under it.
            fit = min(1.0, (bottom_y - head_bottom) / bub.height) if bi == 0 else 1.0
            _paste_scaled(frame, bub, (sx, bottom_y - int(bub.height * fit / 2)),
                          fit * art.ease_out_back((since - 0.05) / 0.2))

        d = ImageDraw.Draw(frame)
        # Headline: full size from the very first frame (the first frame is what people see
        # before deciding to stay, and what YouTube may pick as the thumbnail), then it shrinks
        # and stays on screen, so anyone who lands mid-reel knows the story.
        if bi == 0 and t < bt.end:
            hf = art.font("Anton-Regular.ttf", head_f)
            d.text((WIDTH // 2, 330), top, font=hf, fill=art.INK[:3], anchor="mm")
            d.text((WIDTH // 2, 330 + int(head_f * 0.98)), bottom, font=hf, fill=art.RED[:3], anchor="mm")
        elif t < voice_len:
            d.text((WIDTH // 2, 300), top, font=small_head, fill=art.INK[:3], anchor="mm")
            d.text((WIDTH // 2, 300 + int(small_head.size * 0.98)), bottom, font=small_head,
                   fill=art.RED[:3], anchor="mm")

        # kinetic caption under the ground line: the words being spoken, key words in red
        if t < timings[-1].end + 0.05:
            cur = None
            for ci, chunk in enumerate(chunks[bi]):
                if chunk[0].start <= t:
                    cur = (ci, chunk)
            if cur is not None:
                ci, chunk = cur
                words = [w.text.upper() for w in chunk]
                cf = _text_fit(" ".join(words), 860, 104, "ArchivoBlack-Regular.ttf")  # room for the pop
                pop = 1 + 0.18 * max(0.0, 1 - (t - chunk[0].start) / 0.1)
                if pop > 1.01:
                    cf = art.font("ArchivoBlack-Regular.ttf", int(cf.size * pop))
                space = cf.getlength(" ")
                widths = [cf.getlength(w) for w in words]
                x = WIDTH / 2 - (sum(widths) + space * (len(words) - 1)) / 2
                for w, wd, wobj in zip(words, widths, chunk):
                    col = art.RED[:3] if _clean(wobj.text) in emph[bi] else art.INK[:3]
                    d.text((x, CAPTION_Y), w, font=cf, fill=col, anchor="lm")
                    x += wd + space

        # series badge, e.g. PART 1
        if part_badge is not None:
            frame.alpha_composite(part_badge, (WIDTH // 2 - part_badge.width // 2, 180))
            d = ImageDraw.Draw(frame)


        # end card
        if t >= voice_len:
            k = min(1, (t - voice_len) / 0.2)
            frame.alpha_composite(Image.new("RGBA", (WIDTH, HEIGHT), PAPER + (int(240 * k),)))
            d = ImageDraw.Draw(frame)
            s_ = art.ease_out_back(k)
            if reel.part_label.strip().upper() == "PART 1":
                f1 = _text_fit(reel.outro_title.upper(), 960, max(10, int(170 * s_)))
                d.text((WIDTH // 2, 820), reel.outro_title.upper(), font=f1, fill=art.RED[:3], anchor="mm")
                f2 = _text_fit(reel.outro_sub.upper(), 960, max(10, int(56 * s_)), "ArchivoBlack-Regular.ttf")
                d.text((WIDTH // 2, 1000), reel.outro_sub.upper(), font=f2, fill=art.INK[:3], anchor="mm")
            else:
                q = (reel.verdict_question.strip() or
                     ("WAS SHE WRONG?" if reel.narrator_gender == "female" else "WAS HE WRONG?")).upper()
                d.text((WIDTH // 2, 640), "?", font=art.font("Anton-Regular.ttf", max(10, int(260 * s_))),
                       fill=art.RED[:3], anchor="mm")
                fq = _text_fit(q, 960, max(10, int(110 * s_)), "ArchivoBlack-Regular.ttf")
                d.text((WIDTH // 2, 860), q, font=fq, fill=art.INK[:3], anchor="mm")
                bw, bh, gap = int(330 * s_), int(130 * s_), 40
                fb = art.font("ArchivoBlack-Regular.ttf", max(10, int(64 * s_)))
                for i, (lbl, fill, col) in enumerate((("NTA", (255, 255, 255), art.INK[:3]),
                                                      ("YTA", art.RED[:3], (255, 255, 255)))):
                    x0 = WIDTH // 2 - bw - gap // 2 if i == 0 else WIDTH // 2 + gap // 2
                    d.rounded_rectangle((x0, 990, x0 + bw, 990 + bh), 18, fill=fill, outline=art.INK[:3], width=5)
                    d.text((x0 + bw // 2, 990 + bh // 2), lbl, font=fb, fill=col, anchor="mm")
                d.text((WIDTH // 2, 1210), "COMMENT YOUR VERDICT", font=art.font("Nunito.ttf", 44),
                       fill=MUTED, anchor="mm")
                d.text((WIDTH // 2, 1420), "FOLLOW FOR DAILY DRAMA",
                       font=_text_fit("FOLLOW FOR DAILY DRAMA", 960, max(10, int(56 * s_)), "ArchivoBlack-Regular.ttf"), fill=art.RED[:3], anchor="mm")
                d.line([(WIDTH // 2, 1255), (WIDTH // 2, 1330)], fill=art.INK[:3], width=6)
                d.line([(WIDTH // 2 - 26, 1302), (WIDTH // 2, 1332), (WIDTH // 2 + 26, 1302)], fill=art.INK[:3], width=6)

        proc.stdin.write(frame.convert("RGB").tobytes())

    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    sfx_path.unlink(missing_ok=True)
    return duration
