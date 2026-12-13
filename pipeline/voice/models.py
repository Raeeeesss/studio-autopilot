"""Voice model files: listed in ``voices/catalog.json`` (with SHA-256 and licence), cached under
``.autopilot/cache``. Where they come from, in order:

1. assets of this repo's ``voices-v1`` Release (``scripts/fetch_voices.py --upload``);
2. the hidden git ref ``refs/voices/v1`` of this repo: one commit with only the four files, pushed from the PC
   with plain ``git push`` (a normal clone does not download it, so the hourly checkout stays small).

A file whose SHA-256 does not match the catalog is never used.
"""

from __future__ import annotations

import shutil
import subprocess  # nosec B404 - git with argument lists only, no shell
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


VOICE_REF = "refs/voices/v1"


def from_git_ref(paths: Paths, name: str, sha: str, remote: str = "origin") -> Path | None:
    """Copy ``name`` out of the hidden ref ``refs/voices/v1`` (fetched on demand). None if it is not there."""
    git = shutil.which("git")
    if git is None or not (paths.root / ".git").exists():
        return None
    fetch = subprocess.run(  # nosec B603 - fixed git arguments
        [git, "fetch", "--quiet", remote, f"+{VOICE_REF}:{VOICE_REF}"],
        cwd=paths.root,
        capture_output=True,
        text=True,
        timeout=900,
        check=False,
    )
    if fetch.returncode != 0:
        return None
    dest = paths.cache / "voices" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("wb") as out:
        show = subprocess.run(  # nosec B603 - fixed git arguments
            [git, "show", f"{VOICE_REF}:{name}"], cwd=paths.root, stdout=out, stderr=subprocess.PIPE, timeout=600
        )
    if show.returncode != 0 or sha256_file(dest) != sha:
        dest.unlink(missing_ok=True)
        return None
    return dest


def ensure_file(paths: Paths, releases: Releases | None, entry: dict[str, Any], tag: str) -> Path:
    name, sha = str(entry["name"]), str(entry["sha256"])
    for candidate in _local(paths, name):
        if candidate.is_file() and sha256_file(candidate) == sha:
            return candidate
    if releases is not None:
        release = releases.ensure_release(tag, draft=True)
        asset = next((a for a in releases.list_assets(release) if a.get("name") == name), None)
        if asset is not None:
            dest = paths.cache / "voices" / name
            releases.download(asset["id"], dest)
            if sha256_file(dest) == sha:
                return dest
            dest.unlink(missing_ok=True)
    found = from_git_ref(paths, name, sha)
    if found is not None:
        return found
    raise VoiceError(
        f"voice file {name} is neither on the {tag} Release nor in {VOICE_REF} (or failed its SHA-256 check)"
    )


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
