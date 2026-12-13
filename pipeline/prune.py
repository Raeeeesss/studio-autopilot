"""Housekeeping: delete ``clips-<date>`` releases (iPad keyframes and clips) and local work folders after 14 days.

Approved videos (``job-<date>`` releases) and the voice releases are kept. Nothing in git history is rewritten.
"""

from __future__ import annotations

import re
import shutil
from datetime import timedelta

from pipeline.clock import Clock, parse_date, to_ist
from pipeline.config import Paths
from pipeline.github import GitHubError, Releases

KEEP_DAYS = 14
CLIPS_TAG = re.compile(r"^clips-(\d{4}-\d{2}-\d{2})$")


def prune(paths: Paths, releases: Releases, clock: Clock, keep_days: int = KEEP_DAYS) -> list[str]:
    events: list[str] = []
    cutoff = to_ist(clock.now()).date() - timedelta(days=keep_days)
    try:
        listed = releases.list_releases()
    except GitHubError as exc:
        return [f"prune skipped: {exc}"]
    for rel in listed:
        match = CLIPS_TAG.match(str(rel.get("tag_name", "")))
        if not match:
            continue
        try:
            day = parse_date(match.group(1))
        except ValueError:
            continue
        if day < cutoff:
            try:
                if releases.delete_release(str(rel["tag_name"])):
                    events.append(f"pruned release {rel['tag_name']}")
            except GitHubError as exc:
                events.append(f"could not prune {rel['tag_name']}: {exc}")
    work = paths.local / "work"
    if work.is_dir():
        for folder in work.iterdir():
            try:
                day = parse_date(folder.name)
            except ValueError:
                continue
            if day < cutoff:
                shutil.rmtree(folder, ignore_errors=True)
                events.append(f"removed local work folder {folder.name}")
    return events
