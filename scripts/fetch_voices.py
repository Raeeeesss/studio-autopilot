"""Download the free voice models, check every SHA-256, and (optionally) put them on this repo's 'voices-v1' Release.

    python -I scripts/fetch_voices.py                 # download + verify into .autopilot/cache/voices
    python -I scripts/fetch_voices.py --upload        # ... and upload to the voices-v1 Release (needs the token)

Run once from the laptop during setup (SETUP.md, done 2026-12-13). The cloud task then downloads the files from the
Release (GitHub is reachable from cloud tasks; the original hosts may not be).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

IMASC_URL = "https://thennal.net/assets/models/ml-multi-low.tar.gz"
IMASC_TAR_SHA = "37bd39dc5016c41cc26a49b0242a889e72b4b58038c3b4d27b6684b8845166c7"
KOKORO_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url: str, dest: Path) -> Path:
    if not url.startswith("https://"):
        raise SystemExit(f"refusing non-https URL {url}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "studio-autopilot-setup"})  # noqa: S310 - https only
    with urllib.request.urlopen(req, timeout=600) as resp, dest.open("wb") as out:  # noqa: S310 # nosec B310
        while True:
            block = resp.read(1 << 20)
            if not block:
                break
            out.write(block)
    return dest


def fetch(cache: Path, downloads: Path) -> list[Path]:
    catalog = json.loads((ROOT / "voices" / "catalog.json").read_text(encoding="utf-8"))
    wanted = {f["name"]: f["sha256"] for m in catalog["models"].values() for f in m["files"].values()}
    cache.mkdir(parents=True, exist_ok=True)
    have = {name for name, sha in wanted.items() if (cache / name).is_file() and sha256(cache / name) == sha}
    if {"ml-multi-low.onnx", "ml-multi-low.onnx.json"} - have:
        tar = downloads / "imasc" / "ml-multi-low.tar.gz"
        if not tar.is_file() or sha256(tar) != IMASC_TAR_SHA:
            download(IMASC_URL, tar)
        if sha256(tar) != IMASC_TAR_SHA:
            raise SystemExit("IMaSC archive SHA-256 mismatch: not used")
        with tarfile.open(tar, "r:gz") as archive:
            for member in archive.getmembers():
                name = Path(member.name).name
                if name in ("ml-multi-low.onnx", "ml-multi-low.onnx.json") and member.isfile():
                    source = archive.extractfile(member)
                    if source is not None:
                        (cache / name).write_bytes(source.read())
    for name in ("kokoro-v1.0.int8.onnx", "voices-v1.0.bin"):
        if name not in have:
            download(KOKORO_BASE + name, cache / name)
    files = []
    for name, sha in wanted.items():
        got = sha256(cache / name)
        if got != sha:
            (cache / name).unlink(missing_ok=True)
            raise SystemExit(f"{name}: SHA-256 {got} does not match voices/catalog.json; removed")
        files.append(cache / name)
        print(f"OK {name}")
    return files


def upload(files: list[Path]) -> None:
    from pipeline.config import Settings, paths_from_env
    from pipeline.github import GitHub
    from pipeline.run import repo_slug

    paths = paths_from_env()
    github = GitHub.from_env(repo_slug(paths, Settings.load(paths)))
    release = github.ensure_release(
        "voices-v1", draft=False, body="Free voice models (licences in voices/catalog.json)."
    )
    present = {a["name"] for a in github.list_assets(release)}
    for file in files:
        if file.name in present:
            print(f"already on the Release: {file.name}")
            continue
        github.upload(release, file)
        print(f"uploaded {file.name}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--upload", action="store_true", help="also upload to the voices-v1 Release")
    parser.add_argument("--cache", type=Path, default=ROOT / ".autopilot" / "cache" / "voices")
    args = parser.parse_args()
    files = fetch(args.cache, ROOT / ".autopilot" / "downloads")
    if args.upload:
        upload(files)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
