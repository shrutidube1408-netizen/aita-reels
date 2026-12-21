"""Voiceover with Kokoro (open-weights TTS, runs on CPU, no API key)."""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
import soundfile as sf

from . import config

GAP = 0.06  # seconds of silence between beats
OUTRO = 1.6  # seconds kept free at the end for the "NTA or YTA?" card


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class BeatTiming:
    start: float
    end: float
    words: list[Word]


def _trim(samples: np.ndarray, sr: int, thresh: float = 0.01) -> np.ndarray:
    idx = np.where(np.abs(samples) > thresh)[0]
    if len(idx) == 0:
        return samples
    pad = int(0.03 * sr)
    return samples[max(0, idx[0] - pad): idx[-1] + pad]


def _word_times(text: str, start: float, dur: float) -> list[Word]:
    # Kokoro-onnx has no word timestamps; spread the beat's duration over its words
    # by spoken length (characters + a little per word, extra after punctuation).
    words = text.split()
    weights = [len(re.sub(r"\W", "", w)) + 2 + (3 if re.search(r"[,.!?…]$", w) else 0) for w in words]
    total = sum(weights) or 1
    out, t = [], start
    for w, wt in zip(words, weights):
        d = dur * wt / total
        out.append(Word(w, t, t + d))
        t += d
    return out


def synthesize(lines: list[str], gender: str, wav_path: str) -> tuple[list[BeatTiming], float]:
    from kokoro_onnx import Kokoro

    kokoro = Kokoro(config.KOKORO_MODEL, config.KOKORO_VOICES)
    voice = config.VOICE_FEMALE if gender == "female" else config.VOICE_MALE
    speed = config.VOICE_SPEED
    budget = config.MAX_SECONDS - OUTRO

    for _ in range(4):
        chunks, sr = [], 24000
        for line in lines:
            s, sr = kokoro.create(line, voice=voice, speed=speed, lang="en-us")
            chunks.append(_trim(np.asarray(s, dtype=np.float32), sr))
        total = sum(len(c) for c in chunks) / sr + GAP * (len(chunks) - 1)
        floor = config.MIN_SECONDS - OUTRO
        if total < floor and speed > 1.0:  # too short: read a little slower (not below 1.0)
            speed = max(1.0, speed * total / floor - 0.02)
            print(f"[tts] {total:.1f}s is under {floor:.1f}s, retrying at speed {speed:.2f}")
            continue
        if total <= budget:
            break
        speed = min(1.6, speed * total / budget + 0.02)  # too long: read faster and retry
        print(f"[tts] {total:.1f}s is over budget, retrying at speed {speed:.2f}")

    timings, pieces, t = [], [], 0.0
    gap = np.zeros(int(GAP * sr), dtype=np.float32)
    for line, c in zip(lines, chunks):
        dur = len(c) / sr
        timings.append(BeatTiming(t, t + dur, _word_times(line, t, dur)))
        pieces += [c, gap]
        t += dur + GAP
    audio = np.concatenate(pieces)
    peak = float(np.max(np.abs(audio))) or 1.0
    sf.write(wav_path, audio / peak * 0.9, sr)
    return timings, len(audio) / sr
