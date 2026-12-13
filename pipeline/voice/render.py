"""VOICE stage: synthesise every narration beat / dialogue line on CPU, with word timestamps.

Audio stays in the run's work folder (re-made if a later run needs it: local synthesis is deterministic and fast);
``jobs/<date>/voice.json`` keeps the timings for the edit and the record. Lines from the online Gemini voice are
also kept as assets of the job's draft clips Release (``LineCache``), so a re-render never asks the free tier for
the same line twice.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from pipeline.config import Paths, Settings
from pipeline.github import Releases
from pipeline.series import approved_voices
from pipeline.voice.backends import Backend, VoiceError, read_wav, write_wav
from pipeline.voice.models import VoiceBank
from pipeline.voice.timing import trim, word_times

ONLINE_BACKENDS = ("gemini",)


class LineCache(Protocol):
    def get(self, key: str, dest: Path) -> Path | None: ...
    def put(self, key: str, path: Path) -> None: ...


class ReleaseLineCache:
    """Voice lines as ``voice-<key>.wav`` assets of a draft Release (the job's ``clips-<date>``)."""

    def __init__(self, releases: Releases, tag: str) -> None:
        self.releases = releases
        self.tag = tag
        self._release: dict[str, Any] | None = None
        self._assets: dict[str, dict[str, Any]] | None = None

    def _load(self) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        if self._release is None or self._assets is None:
            self._release = self.releases.ensure_release(self.tag, draft=True)
            self._assets = {str(a.get("name")): a for a in self.releases.list_assets(self._release)}
        return self._release, self._assets

    def get(self, key: str, dest: Path) -> Path | None:
        _, assets = self._load()
        asset = assets.get(f"voice-{key}.wav")
        if asset is None:
            return None
        return self.releases.download(asset["id"], dest)

    def put(self, key: str, path: Path) -> None:
        release, assets = self._load()
        name = f"voice-{key}.wav"
        if name not in assets:
            assets[name] = self.releases.upload(release, path, name=name)


def line_key(text: str, cfg: dict[str, Any]) -> str:
    fields = {k: cfg.get(k) for k in ("backend", "model", "voice", "speaker", "style")}
    raw = json.dumps({"text": text, **fields}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def synth_line(
    backend: Backend, text: str, cfg: dict[str, Any], cache: LineCache | None, folder: Path
) -> tuple[np.ndarray, int]:
    if cache is None or backend.name not in ONLINE_BACKENDS:
        return backend.synth(text, cfg)
    key = line_key(text, cfg)
    hit = cache.get(key, folder / f"cache-{key}.wav")
    if hit is not None:
        return read_wav(hit)
    audio, rate = backend.synth(text, cfg)
    raw = folder / f"raw-{key}.wav"
    write_wav(raw, np.asarray(audio, dtype=np.float32), rate)
    cache.put(key, raw)
    return audio, rate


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
        cfg = approved.get("narrator") or approved.get("characters", {}).get("Narrator")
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
    paths: Paths,
    settings: Settings,
    bank: VoiceBank,
    script: dict[str, Any],
    kind: str,
    work: Path,
    tempo: float = 1.0,
    cache: LineCache | None = None,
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
        if cfg.get("backend") == "gemini" and line.get("delivery"):
            # the script's delivery note ("worried, low voice") steers the online voice's acting
            cfg = {**cfg, "style": "; ".join(x for x in (str(cfg.get("style", "")), str(line["delivery"])) if x)[:300]}
        backend = bank.backend(cfg)
        audio, rate = synth_line(backend, line["text"], cfg, cache, folder)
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
