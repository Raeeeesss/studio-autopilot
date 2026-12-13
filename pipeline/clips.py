"""Bring the iPad's results into the cloud: download Release assets and turn frame packs into mp4 clips.

The worker uploads either a video file (when Draw Things returns one) or a frame pack: a JSON file
``{"fps": 16, "width": W, "height": H, "format": "jpeg"|"png", "frames": ["<base64>", ...]}`` because Scriptable
cannot encode video. Frames are checked (count, image type, same size) before encoding.
"""

from __future__ import annotations

import base64
import json
import shutil
from pathlib import Path
from typing import Any

from pipeline import ff
from pipeline.github import Releases

PNG = b"\x89PNG\r\n\x1a\n"
JPEG = b"\xff\xd8\xff"


class ClipError(ValueError):
    pass


def image_kind(data: bytes) -> str | None:
    if data.startswith(PNG):
        return "png"
    if data.startswith(JPEG):
        return "jpeg"
    return None


def is_video(data: bytes) -> bool:
    return len(data) > 12 and data[4:8] == b"ftyp"


def frames_pack_to_mp4(pack: Path, dest: Path, scratch: Path) -> dict[str, Any]:
    try:
        data = json.loads(pack.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ClipError(f"frame pack {pack.name} is not valid JSON: {exc}") from None
    frames = data.get("frames")
    fps = float(data.get("fps") or 16)
    if not isinstance(frames, list) or len(frames) < 5:
        raise ClipError(f"frame pack {pack.name} has fewer than 5 frames: not a motion clip")
    if not 1 <= fps <= 60:
        raise ClipError(f"frame pack {pack.name} has an impossible fps {fps}")
    folder = scratch / f"{pack.stem}-frames"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    kinds: set[str] = set()
    for index, item in enumerate(frames):
        try:
            raw = base64.b64decode(str(item), validate=True)
        except ValueError:
            raise ClipError(f"frame {index} of {pack.name} is not base64") from None
        kind = image_kind(raw)
        if kind is None:
            raise ClipError(f"frame {index} of {pack.name} is not a PNG or JPEG image")
        kinds.add(kind)
        (folder / f"f{index:05d}.{'png' if kind == 'png' else 'jpg'}").write_bytes(raw)
    if len(kinds) != 1:
        raise ClipError(f"frame pack {pack.name} mixes image types")
    ext = "png" if kinds == {"png"} else "jpg"
    dest.parent.mkdir(parents=True, exist_ok=True)
    ff.run(
        [
            "-framerate",
            f"{fps:g}",
            "-i",
            folder / f"f%05d.{ext}",
            # JPEG frames decode as full range; make every clip standard (limited, "tv") range
            "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2:out_range=tv,format=yuv420p",
            "-color_range",
            "tv",
            "-c:v",
            "libx264",
            "-crf",
            "14",
            "-preset",
            "medium",
            "-movflags",
            "+faststart",
            dest,
        ]
    )
    shutil.rmtree(folder, ignore_errors=True)
    return {"frames": len(frames), "fps": fps}


def fetch_clip(releases: Releases, shot: dict[str, Any], work: Path) -> Path:
    """Download a finished shot's clip and return a local mp4 path (cached per attempt)."""
    result = shot.get("result") or {}
    clip = result.get("clip") or {}
    if not clip.get("asset_id"):
        raise ClipError(f"shot {shot['id']} has no clip asset")
    name = str(clip.get("name") or f"{shot['id']}.bin")
    dest = work / "clips" / f"{shot['id']}-a{shot.get('attempts', 0)}-{shot.get('seed')}.mp4"
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    raw = work / "downloads" / name
    releases.download(clip["asset_id"], raw)
    head = raw.read_bytes()[:16]
    if is_video(head):
        dest.parent.mkdir(parents=True, exist_ok=True)
        ff.run(
            [
                "-i",
                raw,
                "-an",
                "-vf",
                "scale=out_range=tv,format=yuv420p",
                "-color_range",
                "tv",
                "-c:v",
                "libx264",
                "-crf",
                "14",
                "-pix_fmt",
                "yuv420p",
                dest,
            ]
        )
    elif head.lstrip().startswith(b"{"):
        frames_pack_to_mp4(raw, dest, work / "scratch")
    else:
        raise ClipError(f"shot {shot['id']}: clip {name} is neither a video nor a frame pack")
    return dest


def fetch_keyframe(releases: Releases, shot: dict[str, Any], work: Path) -> Path | None:
    key = (shot.get("result") or {}).get("keyframe") or {}
    if not key.get("asset_id"):
        return None
    dest = work / "keyframes" / f"{shot['id']}-{shot.get('seed')}{Path(str(key.get('name', 'k.png'))).suffix or '.png'}"
    if not dest.is_file():
        releases.download(key["asset_id"], dest)
    return dest
