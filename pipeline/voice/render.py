"""VOICE stage: synthesise every narration beat / dialogue line on CPU, with word timestamps.

Audio stays in the run's work folder (re-made if a later run needs it: synthesis is deterministic and fast);
``jobs/<date>/voice.json`` keeps the timings for the edit and the record.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from pipeline.config import Paths, Settings
from pipeline.series import approved_voices
from pipeline.voice.backends import VoiceError, write_wav
from pipeline.voice.models import VoiceBank
from pipeline.voice.timing import trim, word_times

DEFAULT_EN = {"backend": "kokoro", "model": "kokoro-v1.0-int8", "voice": "am_michael", "speed": 1.0}
STYLE_EN = {
    "skill": {"voice": "am_michael", "speed": 1.08},
    "product": {"voice": "am_michael", "speed": 1.0},
    "brand": {"voice": "af_heart", "speed": 0.95},
    "story": {"voice": "bm_george", "speed": 0.95},
}


def voice_config(paths: Paths, settings: Settings, kind: str, language: str, character: str | None) -> dict[str, Any]:
    if language == "ml":
        approved = approved_voices(paths).get("ml", {})
        if character:
            cfg = approved.get("characters", {}).get(character)
            if not cfg:
                raise VoiceError(f"no owner-approved Malayalam voice for {character} (run --voice-test)")
            return dict(cfg)
        cfg = approved.get("narrator")
        if not cfg:
            raise VoiceError("no owner-approved Malayalam narrator voice (run --voice-test)")
        return dict(cfg)
    en = settings.get("voice", "en", default={}) or {}
    base = {**DEFAULT_EN, **(en.get("default") or {})}
    style = {**STYLE_EN.get(kind, {}), **((en.get("styles") or {}).get(kind) or {})}
    if character:
        style = {**style, **((en.get("characters") or {}).get(character) or {})}
    return {**base, **style}


def lines_for(script: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for beat in script["beats"]:
        if beat["narration"].strip():
            out.append(
                {
                    "id": f"n-{beat['id']}",
                    "beat_id": beat["id"],
                    "character": None,
                    "text": beat["narration"].strip(),
                    "language": script["language"],
                }
            )
        for line in beat["dialogue"]:
            out.append(
                {
                    "id": line["id"],
                    "beat_id": beat["id"],
                    "character": line["character"],
                    "text": line["line"].strip(),
                    "language": line.get("language", script["language"]),
                    "delivery": line.get("delivery", ""),
                }
            )
    return out


def render(
    paths: Paths, settings: Settings, bank: VoiceBank, script: dict[str, Any], kind: str, work: Path, tempo: float = 1.0
) -> dict[str, Any]:
    """Render every line. ``tempo`` > 1 speaks a little faster (the editor's first fix when speech outruns footage)."""
    folder = work / "voice"
    folder.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {"lines": [], "voices": {}}
    for line in lines_for(script, kind):
        cfg = voice_config(paths, settings, kind, line["language"], line["character"])
        if tempo != 1.0:
            cfg = {
                **cfg,
                "speed": float(cfg.get("speed", 1.0)) * tempo,
                "length_scale": float(cfg.get("length_scale", 1.0)) / tempo,
            }
        backend = bank.backend(cfg)
        audio, rate = backend.synth(line["text"], cfg)
        audio, _ = trim(np.asarray(audio, dtype=np.float32), rate)
        if audio.size == 0:
            raise VoiceError(f"line {line['id']} came out silent")
        peak = float(np.max(np.abs(audio))) or 1.0
        audio = audio * (0.89 / peak)
        file = folder / f"{line['id']}.wav"
        write_wav(file, audio, rate)
        duration = audio.size / rate
        manifest["lines"].append(
            {
                **line,
                "file": file.name,
                "duration": round(duration, 3),
                "words": word_times(line["text"], duration),
                "backend": backend.name,
            }
        )
        manifest["voices"][line["character"] or "narrator"] = {k: v for k, v in cfg.items() if k != "key"}
    return manifest
