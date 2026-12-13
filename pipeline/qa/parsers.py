"""Parsers for ffmpeg analysis logs (freezedetect, blackdetect, silencedetect, ebur128, signalstats)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_NUM = r"(-?\d+(?:\.\d+)?)"


@dataclass(frozen=True)
class Span:
    start: float
    end: float

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def freezes(log: str, total: float) -> list[Span]:
    """freezedetect: ``freeze_start: t`` ... ``freeze_end: t``; an open freeze runs to the end."""
    spans: list[Span] = []
    start: float | None = None
    for line in log.splitlines():
        m = re.search(r"freeze_start:\s*" + _NUM, line)
        if m:
            start = float(m.group(1))
            continue
        m = re.search(r"freeze_end:\s*" + _NUM, line)
        if m and start is not None:
            spans.append(Span(start, float(m.group(1))))
            start = None
    if start is not None:
        spans.append(Span(start, total))
    return spans


def blacks(log: str) -> list[Span]:
    out: list[Span] = []
    for m in re.finditer(r"black_start:\s*" + _NUM + r"\s+black_end:\s*" + _NUM, log):
        out.append(Span(float(m.group(1)), float(m.group(2))))
    return out


def silences(log: str, total: float) -> list[Span]:
    spans: list[Span] = []
    start: float | None = None
    for line in log.splitlines():
        m = re.search(r"silence_start:\s*" + _NUM, line)
        if m:
            start = max(0.0, float(m.group(1)))
            continue
        m = re.search(r"silence_end:\s*" + _NUM, line)
        if m and start is not None:
            spans.append(Span(start, float(m.group(1))))
            start = None
    if start is not None:
        spans.append(Span(start, total))
    return spans


def integrated_lufs(log: str) -> float | None:
    """The 'Integrated loudness ... I: -14.2 LUFS' line of the ebur128 summary."""
    m = re.search(r"Integrated loudness:\s*\n\s*I:\s*" + _NUM + r"\s*LUFS", log)
    if m:
        return float(m.group(1))
    found = re.findall(r"\bI:\s*" + _NUM + r"\s*LUFS", log)
    return float(found[-1]) if found else None


def yavg_values(log: str) -> list[float]:
    """Per-frame lavfi.signalstats.YAVG values printed by the metadata filter."""
    return [float(v) for v in re.findall(r"lavfi\.signalstats\.YAVG=" + _NUM, log)]
