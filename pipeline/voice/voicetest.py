"""``python -m pipeline.run --voice-test``: render the Part 3 Malayalam lines with every free, commercially
usable candidate voice and email the owner the samples before the first dialogue episode.

The owner replies (to the same email) with one line, e.g.::

    VOICES Arjun=G3 Raghavan=G6 Sreedevi=G2 Fathima=G7 Narrator=G1
    VOICES NONE        (no voice is good enough: dialogue episodes wait; other video types continue)

G* samples are the Gemini free voices (most natural; need GEMINI_API_KEY), A* the offline IMaSC voices.
"Narrator" is the voice for Malayalam narration in skill/product/brand videos.

The reply is parsed into ``voices/approved.json``. State lives in ``voices/voice_test.json``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import numpy as np

from pipeline import ff
from pipeline.config import Paths
from pipeline.github import Releases
from pipeline.jsonio import read_json, write_json
from pipeline.series import episode_dir, load_bible
from pipeline.voice.backends import VoiceError, VoiceRateLimited, write_wav
from pipeline.voice.models import VoiceBank, catalog
from pipeline.voice.render import LineCache, synth_line
from pipeline.voice.timing import trim

VOICES_LINE = re.compile(r"^\s*VOICES\b[:\s]*(.*)$", re.I)
PAIR = re.compile(r"([A-Za-zഀ-ൿ]+)\s*=\s*([A-Za-z]\d{1,2})\b")  # a5 typed on a phone = A5


def state_path(paths: Paths) -> Path:
    return paths.voices / "voice_test.json"


def load_state(paths: Paths) -> dict[str, Any]:
    data = read_json(state_path(paths), default={})
    return data if isinstance(data, dict) else {}


def save_state(paths: Paths, state: dict[str, Any]) -> None:
    write_json(state_path(paths), state)


def sample_lines(paths: Paths, series: str, episode: int = 3, limit: int = 4) -> list[str]:
    script = read_json(episode_dir(paths, series, episode) / "script.json")
    lines: list[str] = []
    for scene in script.get("scenes", []):
        for line in scene.get("dialogue", []):
            if line.get("line") and line["line"] not in lines:
                lines.append(str(line["line"]))
    return lines[:limit]


def candidates(paths: Paths, *, gemini: bool) -> list[dict[str, Any]]:
    cands = [dict(c) for c in catalog(paths).get("voice_test_candidates", {}).get("ml", [])]
    return [c for c in cands if gemini or c.get("backend") != "gemini"]


def render_samples(
    paths: Paths, bank: VoiceBank, series: str, work: Path, *, gemini: bool, cache: LineCache | None = None
) -> list[dict[str, Any]]:
    """One sample per candidate. An online voice reads all lines in ONE request (kept in ``cache``), so the
    whole test costs one free-tier request per Gemini voice. A free-tier 429 stops the test for this hour."""
    lines = sample_lines(paths, series)
    if not lines:
        raise VoiceError("episode 3 script has no dialogue lines")
    work.mkdir(parents=True, exist_ok=True)
    out: list[dict[str, Any]] = []
    for cand in candidates(paths, gemini=gemini):
        try:
            backend = bank.backend(cand)
            parts: list[np.ndarray] = []
            rate = 0
            texts = ["\n".join(lines)] if backend.name == "gemini" else lines
            for text in texts:
                audio, rate = synth_line(backend, text, cand, cache, work)
                audio, _ = trim(np.asarray(audio, dtype=np.float32), rate)
                parts += [audio, np.zeros(int(0.5 * rate), dtype=np.float32)]
        except VoiceRateLimited:
            raise
        except VoiceError as exc:
            out.append({**cand, "ok": False, "error": str(exc)[:200]})
            continue
        audio = np.concatenate(parts)
        audio = audio * (0.89 / (float(np.max(np.abs(audio))) or 1.0))
        wav = work / f"voice-{cand['id']}.wav"
        write_wav(wav, audio, rate)
        m4a = wav.with_suffix(".m4a")
        ff.run(["-i", wav, "-c:a", "aac", "-b:a", "128k", "-metadata", "comment=AI-generated voice sample", m4a])
        out.append({**cand, "ok": True, "file": m4a})
    return out


def email_body(samples: list[dict[str, Any]], release_url: str, characters: list[str], lines: list[str]) -> str:
    ok = [s for s in samples if s.get("ok")]
    rows = [f"  {s['id']}: {s.get('label', s['id'])} — {Path(s['file']).name}" for s in ok]
    skipped = [f"  {s['id']}: skipped ({s.get('error')})" for s in samples if not s.get("ok")]
    return "\n".join(
        [
            "Voice test for the Malayalam dialogue episodes (Part 3 lines). All voices are free and allowed for",
            "commercial use (licences in voices/catalog.json). Please listen on your phone speaker:",
            f"  {release_url}",
            "",
            "Lines used:",
            *[f"  {line}" for line in lines],
            "",
            "Samples:",
            *rows,
            *(["", "Not available:", *skipped] if skipped else []),
            "",
            "Reply with ONE line giving a sample id per character, for example:",
            "  VOICES " + " ".join(f"{c}={_example_id(ok, i)}" for i, c in enumerate(characters)),
            "or, if none is good enough:",
            "  VOICES NONE",
            "",
            "Until you approve voices, dialogue (story) episodes wait; skill, product and brand videos continue.",
        ]
    )


def _example_id(ok: list[dict[str, Any]], i: int) -> str:
    return str(ok[i % len(ok)]["id"]) if ok else f"A{i + 1}"


def parse_voices(body: str, characters: list[str]) -> dict[str, str] | str | None:
    """{character: sample id}, 'NONE', or None when the reply has no VOICES line."""
    for raw in body.replace("\r\n", "\n").split("\n"):
        if raw.strip().startswith(">"):
            break
        match = VOICES_LINE.match(raw)
        if not match:
            continue
        rest = match.group(1).strip()
        if rest.upper().startswith("NONE"):
            return "NONE"
        pairs = {name: sid.upper() for name, sid in PAIR.findall(rest)}
        known = {c.lower(): c for c in characters}
        mapped = {known[n.lower()]: sid for n, sid in pairs.items() if n.lower() in known}
        return mapped
    return None


def approve(paths: Paths, mapping: dict[str, str], samples: list[dict[str, Any]], at: str) -> dict[str, Any]:
    by_id = {s["id"]: s for s in samples}
    approved = read_json(paths.voices / "approved.json", default={})
    ml = approved.setdefault("ml", {})
    chars = ml.setdefault("characters", {})
    for character, sid in mapping.items():
        cand = by_id.get(sid)
        if cand is None:
            continue
        cfg = {k: v for k, v in cand.items() if k in ("backend", "model", "speaker", "voice", "length_scale", "style")}
        chars[character] = {**cfg, "sample": sid, "approved_at": at}
    write_json(paths.voices / "approved.json", approved)
    return approved


def series_characters(paths: Paths, series: str) -> list[str]:
    return [str(c["name"]) for c in load_bible(paths, series).get("characters", [])]


def upload(releases: Releases, samples: list[dict[str, Any]], tag: str) -> str:
    release = releases.ensure_release(tag, draft=False, body="Voice test samples (AI-generated voices).")
    for s in samples:
        if s.get("ok"):
            asset = releases.upload(release, Path(s["file"]))
            s["asset"] = asset.get("browser_download_url")
    return str(release.get("html_url", tag))
