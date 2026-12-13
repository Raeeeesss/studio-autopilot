"""Voice model files: listed in ``voices/catalog.json`` (with SHA-256 and licence), stored as assets of this
repo's ``voices-v1`` Release (uploaded once by ``scripts/fetch_voices.py``), cached under ``.autopilot/cache``.

A file whose SHA-256 does not match the catalog is never used.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pipeline.config import Paths
from pipeline.github import Releases
from pipeline.jsonio import read_json, sha256_file
from pipeline.voice.backends import Backend, GeminiBackend, KokoroBackend, PiperBackend, ToneBackend, VoiceError


def catalog(paths: Paths) -> dict[str, Any]:
    data = read_json(paths.voices / "catalog.json", default={})
    return data if isinstance(data, dict) else {}


def _local(paths: Paths, name: str) -> list[Path]:
    return [paths.voices / name, paths.cache / "voices" / name]


def ensure_file(paths: Paths, releases: Releases | None, entry: dict[str, Any], tag: str) -> Path:
    name, sha = str(entry["name"]), str(entry["sha256"])
    for candidate in _local(paths, name):
        if candidate.is_file() and sha256_file(candidate) == sha:
            return candidate
    if releases is None:
        raise VoiceError(f"voice file {name} is not available offline")
    release = releases.ensure_release(tag, draft=True)
    asset = next((a for a in releases.list_assets(release) if a.get("name") == name), None)
    if asset is None:
        raise VoiceError(f"voice file {name} is not on the {tag} Release (run scripts/fetch_voices.py --upload)")
    dest = paths.cache / "voices" / name
    releases.download(asset["id"], dest)
    if sha256_file(dest) != sha:
        dest.unlink(missing_ok=True)
        raise VoiceError(f"voice file {name} failed its SHA-256 check; not used")
    return dest


class VoiceBank:
    """Loads backends on demand and keeps them for the run."""

    def __init__(self, paths: Paths, releases: Releases | None, *, test_mode: bool = False) -> None:
        self.paths = paths
        self.releases = releases
        self.test_mode = test_mode
        self._loaded: dict[str, Backend] = {}

    def backend(self, cfg: dict[str, Any]) -> Backend:
        kind = "tone" if self.test_mode else str(cfg.get("backend", ""))
        key = f"{kind}:{cfg.get('model', '')}"
        if key in self._loaded:
            return self._loaded[key]
        cat = catalog(self.paths)
        tag = str(cat.get("release_tag", "voices-v1"))
        backend: Backend
        if kind == "tone":
            backend = ToneBackend()
        elif kind == "gemini":
            backend = GeminiBackend()
        elif kind in ("piper", "kokoro"):
            model = cat.get("models", {}).get(str(cfg.get("model")))
            if not model or model.get("backend") != kind:
                raise VoiceError(f"voice model {cfg.get('model')!r} is not in voices/catalog.json")
            files = {role: ensure_file(self.paths, self.releases, entry, tag) for role, entry in model["files"].items()}
            if kind == "piper":
                backend = PiperBackend(files["model"], files.get("config"))
            else:
                backend = KokoroBackend(files["model"], files["voices"])
        else:
            raise VoiceError(f"unknown voice backend {kind!r}")
        self._loaded[key] = backend
        return backend
