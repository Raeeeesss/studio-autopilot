"""Git merge driver for ``jobs/*/shots/*.json``: ``python -m pipeline.shotmerge %O %A %B``.

Git calls it with the base, ours (result is written here) and theirs versions. Exit 0 = merged cleanly.
Any file that is not valid JSON makes it exit 1 so git reports a normal conflict instead of guessing.
"""

from __future__ import annotations

import sys
from pathlib import Path

from pipeline.jsonio import JsonError, read_json, write_json
from pipeline.shots import merge_shot


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: python -m pipeline.shotmerge BASE OURS THEIRS", file=sys.stderr)
        return 2
    base_p, ours_p, theirs_p = (Path(a) for a in argv)
    try:
        base = read_json(base_p, default={}) if base_p.stat().st_size else {}
        ours = read_json(ours_p)
        theirs = read_json(theirs_p)
    except (JsonError, OSError) as exc:
        print(f"shotmerge: {exc}", file=sys.stderr)
        return 1
    if not all(isinstance(x, dict) for x in (base, ours, theirs)):
        return 1
    write_json(ours_p, merge_shot(base, ours, theirs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
