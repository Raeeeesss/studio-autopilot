"""Word timestamps for captions.

Each line is synthesised on its own, so its start and end are exact. Inside a line the speech span (after
trimming silence) is shared between the words by spoken weight (letters, plus pauses after punctuation).
Accurate to roughly +/- 0.15 s per word, which is enough for word-by-word caption highlights.
"""

from __future__ import annotations

import re
import unicodedata

import numpy as np

FRAME_S = 0.02


def trim(audio: np.ndarray, rate: int, floor_db: float = -40.0) -> tuple[np.ndarray, float]:
    """Cut leading/trailing silence (relative to the peak). Returns the trimmed audio and the lead cut in seconds."""
    if audio.size == 0:
        return audio, 0.0
    frame = max(1, int(rate * FRAME_S))
    count = audio.size // frame
    if count == 0:
        return audio, 0.0
    rms = np.sqrt(np.mean(np.square(audio[: count * frame].reshape(count, frame)), axis=1))
    peak = float(rms.max()) or 1e-9
    loud = np.nonzero(20 * np.log10(np.maximum(rms, 1e-9) / peak) > floor_db)[0]
    if loud.size == 0:
        return audio, 0.0
    start = max(0, loud[0] - 1) * frame
    end = min(audio.size, (loud[-1] + 2) * frame)
    return audio[start:end], start / rate


def _letters(word: str) -> int:
    return sum(1 for ch in word if unicodedata.category(ch)[0] in ("L", "M", "N"))


def word_times(text: str, duration: float) -> list[dict[str, float | str]]:
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    if not words:
        return []
    weights: list[float] = []
    pauses: list[float] = []
    for word in words:
        weights.append(max(1.0, _letters(word)))
        pauses.append(4.0 if word.endswith((".", "?", "!", "।")) else 2.0 if word.endswith((",", ";", ":")) else 0.6)
    pauses[-1] = 0.0
    total = sum(weights) + sum(pauses)
    scale = duration / total if total else 0.0
    out: list[dict[str, float | str]] = []
    t = 0.0
    for word, weight, pause in zip(words, weights, pauses, strict=True):
        start = t
        end = t + weight * scale
        out.append({"w": word, "start": round(start, 3), "end": round(end, 3)})
        t = end + pause * scale
    return out
