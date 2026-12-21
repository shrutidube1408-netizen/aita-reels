"""Assemble the reel: animated frames (Pillow) piped into ffmpeg with the voiceover."""
from __future__ import annotations

import math
import random
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import art
from .config import ASSETS, FPS, HEIGHT, WIDTH
from .tts import OUTRO, BeatTiming
from .writer import Reel

PAPER = (239, 228, 208)
GROUND_Y = 1330
LEFT_X, RIGHT_X = 265, 815


def _paper() -> Image.Image:
    rng = np.random.default_rng(7)
    base = np.empty((HEIGHT, WIDTH, 3), dtype=np.int16)
    base[:] = PAPER
    noise = rng.integers(-7, 8, size=(HEIGHT // 4, WIDTH // 4, 1), dtype=np.int16)
    noise = np.repeat(np.repeat(noise, 4, axis=0), 4, axis=1)
    fine = rng.integers(-4, 5, size=(HEIGHT, WIDTH, 1), dtype=np.int16)
    img = np.clip(base + noise + fine, 0, 255).astype(np.uint8)
    bg = Image.fromarray(img, "RGB")
    d = ImageDraw.Draw(bg)
    d.line([(70, GROUND_Y), (WIDTH - 70, GROUND_Y)], fill=art.INK[:3], width=5)
    f = art.font("Nunito.ttf", 34)
    d.text((70, 120), "r/AmItheAsshole story", font=f, fill=(90, 84, 78))
    d.text((WIDTH - 70, 120), "AI voice", font=f, fill=(90, 84, 78), anchor="ra")
    return bg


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
    duration = voice_len + OUTRO
    nframes = int(math.ceil(duration * FPS))
    bg = _paper().convert("RGBA")
    tags = (art.name_tag(reel.left.label), art.name_tag(reel.right.label))
    bubbles = [
        art.bubble(b.bubble_text, "left" if b.bubble_speaker == "left" else "right")
        if b.bubble_speaker != "none" and b.bubble_text.strip() else None
        for b in reel.beats
    ]
    sub_chunks = [(_chunks(t.words)) for t in timings]
    hook_font = _text_fit(reel.hook.upper(), 940, 120)
    sub_font = art.font("Nunito.ttf", 58)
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
            hop = int(-18 * math.sin(math.pi * min(1, since / 0.22))) if since < 0.22 else 0
            y = GROUND_Y - spr.height + 22 + art.bob(t, phase) // 2 + hop
            frame.alpha_composite(spr, (x - spr.width // 2 + (14 if side == 0 else -14) + jx, y))
            head_top[side] = y + int(art.HEAD_TOP * art.CHAR_SCALE)
            tag = tags[side]
            frame.alpha_composite(tag, (x - tag.width // 2, GROUND_Y + 28))

        # prop between them
        pr = art.prop(beat.prop)
        if pr is not None:
            sc = art.ease_out_back(since / 0.25)
            _paste_scaled(frame, pr, (WIDTH // 2, 1090 + art.bob(t, 0.7, 8)), sc * 0.8)

        # speech bubble above the speaker
        bub = bubbles[bi]
        if bub is not None:
            left = beat.bubble_speaker == "left"
            sx = LEFT_X + 40 + bub.width // 2 - 60 if left else RIGHT_X - 40 - bub.width // 2 + 60
            sx = min(max(sx, bub.width // 2 + 30), WIDTH - bub.width // 2 - 30)
            sy = head_top[0 if left else 1] - 20 - bub.height // 2
            _paste_scaled(frame, bub, (sx, sy), art.ease_out_back((since - 0.05) / 0.2))

        d = ImageDraw.Draw(frame)
        # hook title for the first beat, then the beat's big caption
        if bi == 0 and t < bt.end:
            txt, f = reel.hook.upper(), hook_font
        else:
            txt = beat.caption.upper()
            f = _text_fit(txt, 960, 150)
        punch = 1 + 0.35 * max(0.0, 1 - since / 0.14)
        if punch > 1.01:
            f = art.font(f.path.split("/")[-1], int(f.size * punch))
        d.text((WIDTH // 2, 330), txt, font=f, fill=art.INK[:3], anchor="mm",
               stroke_width=0)

        # word-by-word subtitles
        chunk, active = None, None
        for ch_words in sub_chunks[bi]:
            if ch_words[0].start <= t < ch_words[-1].end + 0.05:
                chunk = ch_words
                for w in ch_words:
                    if w.start <= t:
                        active = w
        if chunk and t < timings[-1].end:
            words = [w.text for w in chunk]
            space = sub_font.getlength(" ")
            widths = [sub_font.getlength(w) for w in words]
            total = sum(widths) + space * (len(words) - 1)
            x0 = WIDTH / 2 - total / 2
            d.rounded_rectangle((x0 - 30, 1450, x0 + total + 30, 1550), 26, fill=(43, 40, 38))
            x = x0
            for w, wd, wobj in zip(words, widths, chunk):
                col = (255, 214, 90) if wobj is active else (255, 255, 255)
                d.text((x, 1500), w, font=sub_font, fill=col, anchor="lm")
                x += wd + space

        # series badge, e.g. PART 1
        if part_badge is not None:
            frame.alpha_composite(part_badge, (WIDTH // 2 - part_badge.width // 2, 180))
            d = ImageDraw.Draw(frame)

        # progress bar
        d.rectangle((0, HEIGHT - 14, int(WIDTH * min(1, t / duration)), HEIGHT), fill=art.RED[:3])

        # outro card
        if t >= voice_len:
            k = min(1, (t - voice_len) / 0.2)
            overlay = Image.new("RGBA", (WIDTH, HEIGHT), (239, 228, 208, int(215 * k)))
            frame.alpha_composite(overlay)
            d = ImageDraw.Draw(frame)
            s = art.ease_out_back(k)
            f1 = art.font("Anton-Regular.ttf", max(10, int(200 * s)))
            f1 = _text_fit(reel.outro_title, 960, max(10, int(200 * s)))
            d.text((WIDTH // 2, 820), reel.outro_title, font=f1, fill=art.RED[:3], anchor="mm")
            f2 = _text_fit(reel.outro_sub.upper(), 960, max(10, int(58 * s)), "ArchivoBlack-Regular.ttf")
            d.text((WIDTH // 2, 1010), reel.outro_sub.upper(), font=f2, fill=art.INK[:3], anchor="mm")
            d.text((WIDTH // 2, 1090), "new stories every day", font=art.font("Nunito.ttf", 44),
                   fill=(90, 84, 78), anchor="mm")

        proc.stdin.write(frame.convert("RGB").tobytes())

    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    sfx_path.unlink(missing_ok=True)
    return duration
