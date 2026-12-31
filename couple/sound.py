"""Voiceover, word timings, and a small synthesised music bed and sound effects (no samples, no licences)."""
from __future__ import annotations

import re

import numpy as np

from reels import config

SR = 24000
GAP = 0.16


def _env(n, a, d):
    t = np.arange(n) / SR
    return np.minimum(1, t / a) * np.exp(-t / d)


def pluck(freq, dur, bright=0.5):
    """Karplus-Strong string: sounds like a soft ukulele."""
    n, p = int(dur * SR), int(SR / freq)
    rng = np.random.default_rng(int(freq))
    buf = rng.uniform(-1, 1, p)
    for _ in range(3):
        buf = bright * buf + (1 - bright) * np.roll(buf, 1)
    out = np.empty(n + p)
    out[:p] = buf
    i = p
    while i < n + p:
        m = min(p, n + p - i)
        prev = out[i - p:i - p + m]
        out[i:i + m] = 0.996 * 0.5 * (prev + np.concatenate([[out[i - p - 1] if i > p else 0], prev[:-1]]))
        i += m
    return out[:n] * np.exp(-np.arange(n) / SR / (dur * .5))


def music(seconds):
    beat = 60 / 104 / 2
    chords = [(261.6, 329.6, 392.0, 440.0), (220.0, 261.6, 329.6, 392.0), (174.6, 261.6, 349.2, 440.0), (196.0, 293.7, 392.0, 493.9)]
    out = np.zeros(int((seconds + 3) * SR))
    cache = {}
    i = 0
    while i * beat < seconds:
        c = chords[(i // 8) % 4]
        step = i % 8
        notes = {0: (c[0] / 2, c[1]), 2: (c[2],), 3: (c[3],), 4: (c[0], c[2]), 6: (c[1],), 7: (c[3],)}.get(step, ())
        for f in notes:
            if f not in cache:
                cache[f] = pluck(f, 1.1)
            a = int(i * beat * SR)
            out[a:a + len(cache[f])] += cache[f] * .5
        i += 1
    return out[:int(seconds * SR)]


def sfx(name):
    rng = np.random.default_rng(3)
    if name == "pop":
        n = int(.09 * SR)
        f = np.linspace(420, 980, n)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, .004, .03) * .5
    if name == "thud":
        n = int(.3 * SR)
        f = np.linspace(150, 60, n)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, .003, .07) + rng.normal(0, .12, n) * _env(n, .001, .02)
    if name == "ding":
        n = int(.9 * SR)
        t = np.arange(n) / SR
        return (np.sin(2 * np.pi * 1318 * t) + .5 * np.sin(2 * np.pi * 1976 * t)) * _env(n, .003, .2) * .28
    if name == "sparkle":
        out = np.zeros(int(1.2 * SR))
        for i, f in enumerate((1046, 1318, 1568, 2093, 2637)):
            n = int(.6 * SR)
            a = int(i * .07 * SR)
            out[a:a + n] += np.sin(2 * np.pi * f * np.arange(n) / SR) * _env(n, .003, .14) * .16
        return out
    if name == "sting":  # low "uh-oh" for a reveal
        n = int(1.4 * SR)
        t = np.arange(n) / SR
        return sum(np.sin(2 * np.pi * f * t) for f in (98, 103.8, 147, 196)) * _env(n, .02, .5) * .22
    if name == "ring":  # a phone buzzing on a table, twice
        n = int(.42 * SR)
        t = np.arange(n) / SR
        buzz = np.sign(np.sin(2 * np.pi * 155 * t)) * (.6 + .4 * np.sin(2 * np.pi * 26 * t)) * np.minimum(1, np.minimum(t, t[::-1]) / .02)
        tone = np.sin(2 * np.pi * np.where((t * 12).astype(int) % 2, 1175, 988) * t) * np.minimum(1, np.minimum(t, t[::-1]) / .02)
        one = buzz * .07 + tone * .13
        return np.concatenate([one, np.zeros(int(.18 * SR)), one])
    if name == "hmm":
        n = int(.5 * SR)
        f = np.where(np.arange(n) < n // 2, 233, 196)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, .01, .16) * .3
    if name == "crunch":
        out = np.zeros(int(1.9 * SR))
        for k in range(5):
            a = int(k * .36 * SR)
            for j in range(3):
                n = int(.035 * SR)
                b = a + int(j * .032 * SR)
                noise = np.diff(rng.normal(0, 1, n + 1))
                out[b:b + n] += noise * _env(n, .001, .009) * .16
        return out
    raise ValueError(name)


def _norm(w):
    return re.sub(r"[^a-z0-9]", "", w.lower())


def _align(audio, words):
    """Word start times from Whisper, matched to the script; None if it can't be trusted."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return None
    global _whisper
    if "_whisper" not in globals():
        _whisper = WhisperModel("base.en", device="cpu", compute_type="int8")
    n = int(len(audio) * 16000 / SR)
    a16 = np.interp(np.arange(n) * SR / 16000, np.arange(len(audio)), audio).astype(np.float32)
    segs, _ = _whisper.transcribe(a16, word_timestamps=True, initial_prompt=" ".join(words), language="en")
    got = [w for s in segs for w in s.words if _norm(w.word)]
    if len(got) != len(words) or sum(_norm(g.word) == _norm(w) for g, w in zip(got, words)) < .7 * len(words):
        return None
    return [float(g.start) for g in got]


def narrate(script):
    """Returns (voice track, beats) where each beat is dict(start, end, words=[(text, start, end, quoted)])."""
    from kokoro_onnx import Kokoro
    from reels.tts import _trim, _word_times

    k = Kokoro(config.KOKORO_MODEL, config.KOKORO_VOICES)
    t, beats, parts = 0.0, [], []
    for b in script["beats"]:
        s, _ = k.create(b["say"].replace('"', ""), voice=script["voice"], speed=script["speed"], lang="en-us")
        s = _trim(np.asarray(s, dtype=np.float32), SR)
        dur = len(s) / SR
        toks = b["say"].split()
        starts = _align(s, toks) or [w.start for w in _word_times(b["say"], 0, dur)]
        starts[0] = 0.0
        words, quoted = [], False
        for i, w in enumerate(toks):
            quoted = quoted or w.startswith('"')
            end = starts[i + 1] if i + 1 < len(toks) else dur
            words.append((w.strip('".,?!'), t + starts[i], t + end, quoted))
            if w.endswith('"'):
                quoted = False
        hold = b.get("hold", script.get("gap", GAP))
        beats.append(dict(start=t, speech_end=t + dur, end=t + dur + hold, words=words))
        parts += [s, np.zeros(int(hold * SR), np.float32)]
        t = sum(len(p) for p in parts) / SR
        beats[-1]["end"] = t
    return np.concatenate(parts), beats


def mix(voice, script, beats):
    out = voice / (np.abs(voice).max() or 1) * .85
    bed = music(len(out) / SR + .01)[:len(out)]
    fade = np.minimum(1, np.arange(len(bed))[::-1] / (.6 * SR))
    out = out + bed * fade * .10

    def add(name, at, vol=1.0):
        s, a = sfx(name) * vol, int(at * SR)
        n = max(0, min(len(s), len(out) - a))
        out[a:a + n] += s[:n]
    for b, m in zip(script["beats"], beats):
        if b.get("sfx"):
            add(b["sfx"], m["start"] + (.35 if b["sfx"] == "ding" else .05), .5)
        if b.get("drop"):
            add("thud", m["start"] + .3, .8)
        if b.get("bubble"):
            add("pop", bubble_at(m, b), .6)
    return np.clip(out, -1, 1)


def bubble_at(m, b):
    if b.get("bubble_after"):
        return m["speech_end"] + b["bubble_after"]
    return next((w[1] for w in m["words"] if w[3]), m["start"])
