"""Seen in the first real cloud run (2026-12-13): the checkout started on a detached HEAD, and a pull that could
not rebase reset the tree and threw away the LLM's uncommitted fix of its answer file."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from pipeline.gitsync import Git

GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(GIT is None, reason="git not installed")


def sh(cwd: Path, *args: str) -> str:
    assert GIT is not None
    base = [GIT, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    return subprocess.run([*base, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def make(tmp_path: Path) -> tuple[Path, Path, Path]:
    origin = tmp_path / "origin.git"
    sh(tmp_path, "init", "--bare", "-q", "-b", "main", str(origin))
    seed = tmp_path / "seed"
    sh(tmp_path, "clone", "-q", str(origin), str(seed))
    sh(seed, "checkout", "-q", "-b", "main")
    (seed / "answer.json").write_text('{"task_id": "TASKID"}\n', encoding="utf-8")
    (seed / "notes.txt").write_text("one\n", encoding="utf-8")
    sh(seed, "add", "-A")
    sh(seed, "commit", "-q", "-m", "seed")
    sh(seed, "push", "-q", "origin", "main")
    cloud = tmp_path / "cloud"
    sh(tmp_path, "clone", "-q", str(origin), str(cloud))
    for repo in (seed, cloud):
        sh(repo, "config", "user.name", "t")
        sh(repo, "config", "user.email", "t@example.invalid")
    return origin, seed, cloud


def test_pull_keeps_an_uncommitted_fix(tmp_path: Path) -> None:
    _, seed, cloud = make(tmp_path)
    (seed / "notes.txt").write_text("one\ntwo\n", encoding="utf-8")
    sh(seed, "commit", "-q", "-am", "elsewhere")
    sh(seed, "push", "-q", "origin", "main")
    (cloud / "answer.json").write_text('{"task_id": "2026-12-14-script-219f5c"}\n', encoding="utf-8")
    assert Git(cloud).pull() is True
    assert "219f5c" in (cloud / "answer.json").read_text(encoding="utf-8")
    assert "two" in (cloud / "notes.txt").read_text(encoding="utf-8")


def test_failed_rebase_resets_but_puts_the_fix_back(tmp_path: Path) -> None:
    _, seed, cloud = make(tmp_path)
    (seed / "notes.txt").write_text("remote line\n", encoding="utf-8")
    sh(seed, "commit", "-q", "-am", "remote")
    sh(seed, "push", "-q", "origin", "main")
    (cloud / "notes.txt").write_text("local line\n", encoding="utf-8")
    sh(cloud, "commit", "-q", "-am", "conflicting local commit")
    (cloud / "answer.json").write_text('{"task_id": "fixed"}\n', encoding="utf-8")
    assert Git(cloud).pull() is False
    assert (cloud / "notes.txt").read_text(encoding="utf-8") == "remote line\n"  # reset to the remote
    assert "fixed" in (cloud / "answer.json").read_text(encoding="utf-8")  # the uncommitted fix survived


def test_detached_head_goes_back_to_main(tmp_path: Path) -> None:
    _, _, cloud = make(tmp_path)
    sh(cloud, "checkout", "-q", "--detach", "main")
    Git(cloud).configure()
    assert sh(cloud, "symbolic-ref", "--short", "HEAD").strip() == "main"
