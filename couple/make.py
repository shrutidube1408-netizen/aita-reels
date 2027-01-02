"""Make one couple reel:  python -m couple.make couple/scripts/fries.json out/fries.mp4 [--preview]

Voiceover and word timings first, then every frame is posed and rendered in Blender (the `bpy`
package, CPU only), then captions and speech bubbles are drawn on top and the sound is mixed in.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFont

from reels.config import ASSETS
from . import sound

W, H = 1080, 1920
LOOK = {  # yaw, pitch, gaze; mirrored for him where it matters
    "camera": (0, 0, (0, 0)), "partner": (30, 0, (1, 0)), "table": (16, 15, (.7, -1.1)), "fry": (0, 9, (-.4, -1.2)), "phone": (0, 13, (0, -1.3)),
}
REST = [(-.62, -.75, .3), (.62, -.75, .3)]
SHOTS = {  # camera position, target, push-in distance per second
    "wide": ((0, -16.2, 4.2), (0, 0, 3.3), .22), "two": ((0, -13.2, 4.0), (0, 0, 3.35), .25),
    "her": ((-1.22, -9.6, 3.85), (-1.22, 0, 3.45), .25), "him": ((1.22, -9.6, 3.85), (1.22, 0, 3.45), .25),
    "table": ((0, -10.0, 3.9), (0, -1.6, 2.35), .3), "phone": ((0, -17.4, 3.35), (0, -7, 3.25), .15),
}


def ease(x):
    x = min(1, max(0, x))
    return x * x * (3 - 2 * x)


def back(x):
    x = min(1, max(0, x)) - 1
    return 1 + 2.7 * x ** 3 + 1.7 * x ** 2


@lru_cache(None)
def font(name, size, weight=None):
    f = ImageFont.truetype(str(ASSETS / "fonts" / name), size)
    if weight:
        f.set_variation_by_axes([weight])
    return f


# ---- phone screen ------------------------------------------------------------------------------
def phone_screen(path, count, pressed, note):
    w, h = 970, 2020
    im = Image.new("RGB", (w, h), "#FFF6E8")
    d = ImageDraw.Draw(im)
    nb = lambda s, wt=900: font("Nunito.ttf", s, wt)
    d.text((60, 150), "your order", font=nb(92), fill="#17131A")
    d.text((60, 262), "arrives in 12 min", font=nb(48, 700), fill="#8A7F78")
    d.rounded_rectangle((50, 380, w - 50, 1130), 60, fill="#FFE1A8")
    for k in range(count):
        cx = w / 2 + (0 if count == 1 else (-200 if k == 0 else 200))
        sc = 1.25 if count == 1 else .95
        rng = random.Random(7)
        for i in range(9):
            x = cx + (i - 4) * 38 * sc
            top = 470 + rng.randint(0, 90)
            d.rounded_rectangle((x - 16 * sc, top, x + 16 * sc, 860), 10, fill="#F7C544", outline="#DD9A1E", width=4)
        for i in range(7):
            u0, u1 = i / 7 * 2 - 1, (i + 1) / 7 * 2 - 1
            d.polygon([(cx + u0 * 190 * sc, 760), (cx + u1 * 190 * sc, 760), (cx + u1 * 130 * sc, 1070), (cx + u0 * 130 * sc, 1070)],
                      fill="#E2483D" if i % 2 == 0 else "#FFF3DD")
    d.text((60, 1190), "large fries", font=nb(84), fill="#17131A")
    d.rounded_rectangle((w - 300, 1185, w - 60, 1305), 60, fill="#2F7F86")
    d.text((w - 180, 1245), f"x {count}", font=nb(76), fill="white", anchor="mm")
    d.text((60, 1330), note, font=nb(56, 800), fill="#8A7F78")
    g = 10 if pressed else 0
    d.rounded_rectangle((60 + g, 1660 + g, w - 60 - g, 1850 - g), 70, fill="#B9362C" if pressed else "#E2483D")
    d.text((w / 2, 1755), "ordered!" if pressed else "place order", font=nb(80), fill="white", anchor="mm")
    corners = Image.new("L", (w, h), 0)
    ImageDraw.Draw(corners).rounded_rectangle((0, 0, w - 1, h - 1), 90, fill=255)
    Image.composite(im, Image.new("RGB", (w, h), "#17131A"), corners).save(path)
    return str(path)


def note_screens(path, b):
    """Extra phone screens. Returns [(seconds, image)]: which picture shows from when.
    screen: {"type": "lock"}, {"type": "call", "name", "sub"} or {"type": "note", "title", "items", "ticks", "last"}"""
    sc, w, h = b["screen"], 970, 2020
    nb = lambda s, wt=900: font("Nunito.ttf", s, wt)
    out = []

    def save(im, at):
        corners = Image.new("L", (w, h), 0)
        ImageDraw.Draw(corners).rounded_rectangle((0, 0, w - 1, h - 1), 90, fill=255)
        name = f"{path}_{len(out)}.png"
        Image.composite(im, Image.new("RGB", (w, h), "#17131A"), corners).save(name)
        out.append((at, name))

    if sc["type"] == "lock":
        for n in range(6):  # four digits, then unlocked
            im = Image.new("RGB", (w, h), "#2F7F86" if n < 5 else "#4F8F5B")
            d = ImageDraw.Draw(im)
            d.text((w / 2, 330), "2:07", font=nb(230), fill="white", anchor="mm")
            d.text((w / 2, 560), "enter passcode" if n < 5 else "unlocked", font=nb(70, 800), fill="white", anchor="mm")
            for k in range(4):
                x = w / 2 + (k - 1.5) * 110
                d.ellipse((x - 28, 672, x + 28, 728), fill="white" if k < n else None, outline="white", width=7)
            for k in range(12):
                if k in (9, 11):
                    continue
                x, y = w / 2 + (k % 3 - 1) * 260, 930 + (k // 3) * 250
                d.ellipse((x - 105, y - 105, x + 105, y + 105), fill="#4A939A" if n < 5 else "#6BA576")
                d.text((x, y), "0" if k == 10 else str(k + 1), font=nb(96, 800), fill="white", anchor="mm")
            save(im, 0 if n == 0 else .3 + .24 * n)
        return out
    if sc["type"] == "call":
        for n in range(24):  # the picture pulses while it rings
            im = Image.new("RGB", (w, h), "#2B2540")
            d = ImageDraw.Draw(im)
            for r, col in ((250 + 40 * (n % 2), "#3B3357"), (200, "#F4B52E")):
                d.ellipse((w / 2 - r, 560 - r, w / 2 + r, 560 + r), fill=col)
            d.text((w / 2, 560), sc.get("face", "?"), font=nb(230), fill="#17131A", anchor="mm")
            size = 112
            while nb(size).getlength(sc["name"]) > w - 90:
                size -= 4
            d.text((w / 2, 960), sc["name"], font=nb(size), fill="white", anchor="mm")
            d.text((w / 2, 1090), sc["sub"], font=nb(66, 800), fill="#B9AFD6", anchor="mm")
            for x, col in ((w / 2 - 230, "#E2483D"), (w / 2 + 230, "#4F8F5B")):
                d.ellipse((x - 120, 1580, x + 120, 1820), fill=col)
                d.arc((x - 62, 1660, x + 62, 1784), *((200, 340) if x < w / 2 else (110, 250)), fill="white", width=34)
            save(im, .22 * n)
        return out
    items, ticks = sc.get("items", []), sc.get("ticks", 0)
    for n in range(ticks + 1):
        im = Image.new("RGB", (w, h), "#FFF6D8")
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, w, 300), fill="#F4B52E")
        size = 96
        while nb(size).getlength(sc["title"]) > w - 130:
            size -= 4
        d.text((65, 215), sc["title"], font=nb(size), fill="#17131A", anchor="lm")
        y = 390
        for k, it in enumerate(items):
            d.rounded_rectangle((60, y, 132, y + 72), 18, outline="#17131A", width=7, fill="#4F8F5B" if k < n else None)
            if k < n:
                d.line([(76, y + 38), (92, y + 54), (118, y + 20)], fill="white", width=11, joint="curve")
            d.text((165, y + 36), it, font=nb(70, 800), fill="#17131A", anchor="lm")
            if k < n:
                d.text((165, y + 112), "bought it anyway", font=nb(56, 800), fill="#E2483D", anchor="lm")
            y += 210
        if sc.get("last"):
            y0 = h / 2 - 60 * len(sc["last"])
            for k, line in enumerate(sc["last"]):
                d.text((w / 2, y0 + 150 * k), line, font=nb(110), fill="#E2483D" if k == len(sc["last"]) - 1 else "#17131A", anchor="mm")
        save(im, 0 if n == 0 else .15 + .24 * n)
    return out


# ---- animation ---------------------------------------------------------------------------------
def aim_values(who, look):
    yaw, pitch, (gx, gy) = LOOK[look]
    s = 1 if who == "her" else -1
    return dict(yaw=yaw * s, pitch=pitch, gx=gx * s, gy=gy)


class Actor:
    def __init__(self, who, seed):
        self.who, self.cur = who, None
        rng = random.Random(seed)
        self.blinks, t = [], .9
        while t < 120:
            self.blinks.append(t)
            t += rng.uniform(1.8, 3.6)
        self.ph = rng.uniform(0, 6)

    def step(self, spec, t, local, dt, cut, talk):
        from .stage import MOODS
        mood, look = spec[0], spec[1]
        act = spec[2] if len(spec) > 2 else ""
        s = 1 if self.who == "her" else -1
        goal = {**MOODS[mood], **aim_values(self.who, look)}
        k = 1 if (cut or self.cur is None) else 1 - math.exp(-dt / .07)
        self.cur = dict(goal) if k == 1 else {a: self.cur[a] + (goal[a] - self.cur[a]) * k for a in goal}
        p = dict(self.cur)
        p.update(roll=2.2 * math.sin(t * 1.3 + self.ph), bob=.018 * math.sin(t * 2.6 + self.ph), t=t, talk=talk, chew=0, fry=0)
        p["yaw"] += 1.5 * math.sin(t * .9 + self.ph)
        blink = max((1 - abs(t - b) / .08 for b in self.blinks if abs(t - b) < .08), default=0)
        p["blink"] = min(1, blink * 1.4) if mood not in ("shocked",) else 0
        if cut or local < .25:  # small squash as the shot lands
            p["bob"] += .06 * math.sin(math.pi * min(1, local / .25))
        p["roll"] += 3 * math.sin(t * 11) * (talk > .05)
        hands = [list(h) for h in REST]
        near, m = (1 if s > 0 else 0), None
        box_hand = (1.05 * s, -2.35, .75)
        mouth = (.16 * s, -1.12, 1.62)
        if act == "shake":
            p["yaw"] += 16 * math.sin(local * 9) * ease(local / .2) * ease((1.5 - local) / .4)
        elif act == "nod":
            p["pitch"] += 7 * max(0, math.sin(local * 7)) * ease((1.6 - local) / .4)
        elif act in ("eat", "grab"):
            cyc = .72 if act == "eat" else .56
            u = (local % cyc) / cyc
            go = ease(u / .45) if u < .5 else ease((1 - u) / .45)  # 0 at the box, 1 at the mouth
            m = [a + (b - a) * go for a, b in zip(box_hand, mouth)]
            m[2] += .35 * math.sin(math.pi * go)
            p["fry"] = (1 - .5 * go) if u < .5 else 0
            p["chew"] = 1
            p["pitch"] += 3 * math.sin(local * 14)
        elif act == "hold":
            m = [.28 * s, -1.2, .78 + .03 * math.sin(t * 3)]
            m[0] += .012 * math.sin(t * 40)
            p["fry"] = .8
        elif act == "phone":
            hands = [[-.3, -1.1, .62], [.3, -1.1, .62]]
            p["phone"] = True
        elif act == "asleep":
            p["roll"] = 9 * s + 1.5 * math.sin(t * 1.6)
            p["pitch"] += 7 + 3 * math.sin(t * 1.6)
            p["blink"] = 0
        elif act == "give":
            g = ease((local - .15) / .5)
            m = [a + (b - a) * g for a, b in zip((.28 * s, -1.2, .78), (1.25 * s, -1.3, .95))]
            p["fry"] = .8
        if m:
            hands[near] = m
        p["gaze"], p["hands"] = (p["gx"], p["gy"]), hands
        return p


def animate(stage, script, beats, fps, tmp, only=None, frames_dir=None):
    actors = {"her": Actor("her", 5), "him": Actor("him", 11)}
    screens = {(k, p): phone_screen(tmp / f"screen{k}{int(p)}.png", b["phone"], p, b.get("phone_note", "for: just me"))
               for k, b in enumerate(script["beats"]) if "phone" in b for p in (False, True)}
    notes = {k: note_screens(tmp / f"note{k}", b) for k, b in enumerate(script["beats"]) if "screen" in b}
    total = round(beats[-1]["end"] * fps)
    i, prev, shot_start = 0, -1, 0.0
    state = {"her": ["happy", "camera"], "him": ["happy", "camera"], "fries": -1, "fries2": -1, "plant": False}
    for f in range(total):
        t = f / fps
        while i + 1 < len(beats) and t >= beats[i]["end"]:
            i += 1
        b, m = script["beats"][i], beats[i]
        new = i != prev
        cut = new and (prev < 0 or script["beats"][prev]["shot"] != b["shot"])
        if new:
            state.update({k: b[k] for k in ("her", "him", "fries", "fries2", "plant") if k in b})
            if "fries2" not in b:
                state["fries2"] = -1
            if cut:
                shot_start = t
            prev = i
        local, st = t - m["start"], t - shot_start
        talk = 0
        for w, a, e, q in m["words"]:
            if q and a <= t < e:
                talk = .25 + .75 * abs(math.sin((t - a) * 15 + 1))
        after = t > m["speech_end"] + .15
        him = b["him_after"] if "him_after" in b and after else state["him"]
        her = b["her_after"] if "her_after" in b and after else state["her"]
        poses = {"her": actors["her"].step(her, t, local, 1 / fps, cut, talk if b.get("speaker") == "her" else 0),
                 "him": actors["him"].step(him, t, local, 1 / fps, cut, talk if b.get("speaker") == "him" else 0)}
        n = state["fries"]
        if "fries_to" in b:
            u = min(1, local / max(.1, m["speech_end"] - m["start"]))
            n = round(n + (b["fries_to"] - n) * u)
            if u == 1:
                state["fries"] = n
        if only is not None and f not in only:
            continue
        target_file = frames_dir / f"{f:05d}.jpg"
        if target_file.exists():  # an interrupted render picks up where it stopped
            continue
        drop = squash = 0
        if b.get("drop"):
            drop = 4 * (1 - min(1, local / .3) ** 2)
            squash = .22 * math.exp(-(local - .3) * 9) * math.cos((local - .3) * 26) if local > .3 else -.1
        stage.her.pose(poses["her"])
        stage.him.pose(poses["him"])
        stage.her.grandma(bool(b.get("grandma")))
        for o in stage.him.kiss:
            o.hide_render = not b.get("kiss")
        stage.box.home.x = -.75 if state["fries2"] >= 0 else 0
        stage.box2.home.x = .75
        stage.box.pose(n, 0 if state["plant"] else drop, 0 if state["plant"] else squash)
        stage.box2.pose(state["fries2"])
        stage.plant.pose(state["plant"], t, drop, squash)
        stage.pose_hearts(local - .55 if b.get("hearts") else None)
        lit = next((c for c, sp in ((stage.her, her), (stage.him, him)) if "phone" in sp[2:]), None) or getattr(stage, b.get("glow", ""), None)
        stage.night(bool(b.get("night")), lit)
        if b["shot"] == "phone":
            image = [p for at, p in notes[i] if local >= at][-1] if i in notes else screens[(i, local > .7)]
            stage.phone.pose(image, -4.5 * (1 - back(st / .35)), 3 * math.sin(t * 1.5))
        else:
            stage.phone.pose(None)
        pos, target, push = SHOTS[b["shot"]]
        pos = np.array(pos, float)
        d = np.array(target, float) - pos
        dist = np.linalg.norm(d)
        pos += d / dist * push * b.get("push", 1) * st
        shake = .05 * math.exp(-(local - .3) * 9) * math.sin(local * 60) if b.get("drop") and local > .3 else 0
        stage.camera(tuple(pos + [0, 0, shake]), target, focus=9.9 if b["shot"] == "phone" else None)
        part = frames_dir / "part.jpg"
        stage.render(str(part))
        part.replace(target_file)
        if f % 50 == 0:
            print(f"[render] {f}/{total}", flush=True)
    return total


# ---- captions and bubbles ------------------------------------------------------------------------
@lru_cache(None)
def caption(word):
    word = word.upper()
    size = 92
    while font("ArchivoBlack-Regular.ttf", size).getlength(word) > 900:
        size -= 4
    f = font("ArchivoBlack-Regular.ttf", size)
    w = int(f.getlength(word)) + 60
    im = Image.new("RGBA", (w, 170))
    d = ImageDraw.Draw(im)
    d.text((w / 2, 92), word, font=f, fill=(0, 0, 0, 90), anchor="mm", stroke_width=12, stroke_fill=(0, 0, 0, 90))
    d.text((w / 2, 85), word, font=f, fill="white", anchor="mm", stroke_width=10, stroke_fill="#17131A")
    return im


@lru_cache(None)
def bubble(text):
    f = font("Nunito.ttf", 66, 800)
    w = int(f.getlength(text)) + 100
    im = Image.new("RGBA", (w + 20, 210))
    d = ImageDraw.Draw(im)
    tail = [(w / 2 - 34, 130), (w / 2 + 34, 130), (w / 2 - 6, 196)]
    d.rounded_rectangle((10, 16, w + 10, 156), 66, fill=(60, 30, 20, 60))
    d.polygon(tail, fill="white")
    d.rounded_rectangle((10, 8, w + 10, 146), 66, fill="white")
    d.text((w / 2 + 10, 76), text, font=f, fill="#17131A", anchor="mm")
    return im


def paste(frame, im, cx, cy, sc):
    if sc != 1:
        im = im.resize((max(1, int(im.width * sc)), max(1, int(im.height * sc))), Image.BICUBIC)
    x = min(max(int(cx - im.width / 2), 24), W - 24 - im.width)
    frame.paste(im, (x, int(cy - im.height / 2)), im)


def overlay(frame, script, beats, t):
    i = next((k for k, m in enumerate(beats) if t < m["end"]), len(beats) - 1)
    b, m = script["beats"][i], beats[i]
    if b.get("bubble") and t >= sound.bubble_at(m, b):
        x, y = {"wide": (330, 560), "two": (330, 480), "table": (330, 215)}.get(b["shot"], (W / 2, 330))
        if b.get("speaker") == "him" and x != W / 2:
            x = W - x
        paste(frame, bubble(b["bubble"]), x, y, max(.05, back((t - sound.bubble_at(m, b)) / .2)))
    for w, a, e, _ in m["words"]:
        if a <= t < e:
            paste(frame, caption(w), W / 2, 1600 if b["shot"] in ("phone", "table") else 1330, .82 + .18 * back((t - a) / .1))
    return frame


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script")
    ap.add_argument("out")
    ap.add_argument("--preview", action="store_true", help="fast, rough and small")
    ap.add_argument("--stills", help="only render the middle of these beats, e.g. 0,3,8 or all")
    ap.add_argument("--fresh", action="store_true", help="discard frames kept from an earlier run (use after changing the script)")
    ap.add_argument("--fps", type=int, default=24)
    a = ap.parse_args()
    script = json.loads(Path(a.script).read_text())
    out = Path(a.out)
    tmp = out.parent / (out.stem + "_work")
    frames = tmp / "frames"
    if a.fresh:
        shutil.rmtree(tmp, ignore_errors=True)
    frames.mkdir(parents=True, exist_ok=True)
    timing = tmp / "timing.json"
    voice, beats = sound.narrate(script)
    timing.write_text(json.dumps(beats, indent=1))
    audio = sound.mix(voice, script, beats)
    sf.write(tmp / "audio.wav", audio, sound.SR)
    print(f"[sound] {len(audio) / sound.SR:.1f}s")

    from .stage import Stage
    small = a.preview or a.stills
    stage = Stage(*((360, 640) if small else (720, 1280)), 3 if a.preview else 4)
    fps = 8 if a.preview else a.fps
    only = None
    if a.stills:
        idx = range(len(beats)) if a.stills == "all" else [int(x) for x in a.stills.split(",")]
        only = {round((beats[k]["start"] * .35 + beats[k]["end"] * .65) * fps) for k in idx}
    total = animate(stage, script, beats, fps, tmp, only, frames)
    if only:
        for f in sorted(only):
            im = Image.open(frames / f"{f:05d}.jpg").convert("RGB").resize((W, H), Image.LANCZOS)
            overlay(im, script, beats, f / fps).save(tmp / f"still_{f:05d}.jpg")
        return
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps),
           "-i", "-", "-i", str(tmp / "audio.wav"), "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:v", "libx264", "-crf", "18",
           "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
           "-shortest", str(out)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in range(total):
        im = Image.open(frames / f"{f:05d}.jpg").convert("RGB").resize((W, H), Image.LANCZOS)
        p.stdin.write(overlay(im, script, beats, f / fps).tobytes())
    p.stdin.close()
    if p.wait():
        raise SystemExit("ffmpeg failed")
    print(f"[done] {out}")


if __name__ == "__main__":
    main()
