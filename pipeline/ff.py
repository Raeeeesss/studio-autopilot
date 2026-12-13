"""ffmpeg / ffprobe runner. Argument lists only (no shell), a timeout on every call, stderr kept for parsers."""

from __future__ import annotations

import json
import shutil
import subprocess  # nosec B404 - fixed ffmpeg argument lists, no shell
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_TIMEOUT_S = 1800


class FFError(RuntimeError):
    pass


def _tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise FFError(f"{name} is not installed (cloud setup script installs it: apt-get install -y ffmpeg)")
    return found


@dataclass
class Result:
    stdout: str
    stderr: str


def run(args: list[str | Path], *, timeout_s: float = DEFAULT_TIMEOUT_S, loglevel: str = "error") -> Result:
    cmd = [_tool("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-loglevel", loglevel, *[str(a) for a in args]]
    try:
        proc = subprocess.run(  # nosec B603 - argument list, no shell
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_s, check=False
        )
    except subprocess.TimeoutExpired:
        raise FFError(f"ffmpeg took longer than {timeout_s:.0f} s") from None
    if proc.returncode != 0:
        raise FFError(f"ffmpeg failed: {proc.stderr.strip()[-800:]}")
    return Result(proc.stdout, proc.stderr)


def analyse(args: list[str | Path], *, timeout_s: float = DEFAULT_TIMEOUT_S) -> str:
    """Run an analysis pass (``-f null -``) and return the info-level log for the parsers."""
    return run([*args, "-f", "null", "-"], timeout_s=timeout_s, loglevel="info").stderr


def probe(path: Path) -> dict[str, Any]:
    cmd = [
        _tool("ffprobe"),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    proc = subprocess.run(  # nosec B603 - argument list, no shell
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, check=False
    )
    if proc.returncode != 0:
        raise FFError(f"ffprobe could not read {path.name}: {proc.stderr.strip()[:300]}")
    return dict(json.loads(proc.stdout or "{}"))


def duration(path: Path) -> float:
    info = probe(path)
    try:
        return float(info["format"]["duration"])
    except (KeyError, TypeError, ValueError):
        raise FFError(f"no duration for {path.name}") from None


def stream(info: dict[str, Any], kind: str) -> dict[str, Any] | None:
    for item in info.get("streams", []):
        if item.get("codec_type") == kind:
            return dict(item)
    return None


def fps_of(info: dict[str, Any]) -> float:
    video = stream(info, "video") or {}
    rate = str(video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1")
    num, _, den = rate.partition("/")
    try:
        return float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return 0.0


def escape_filter_path(path: Path) -> str:
    """A file path for use inside a filtergraph option (ass=, lut3d=, movie=)."""
    text = path.resolve().as_posix()
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace(",", "\\,")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )
