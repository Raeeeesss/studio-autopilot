"""git pull --rebase -> work -> commit -> push, with retry. No shell: every command is an argument list.

On a push rejection the runner pulls with rebase and pushes again. Shot files merge through the
``shotmerge`` driver (see ``.gitattributes``); any other conflict aborts the rebase, resets to the remote and
reports ``False`` so the caller redoes its (idempotent) step from the fresh state on the next pass.
"""

from __future__ import annotations

import shutil
import subprocess  # nosec B404 - fixed git argument lists, no shell
import sys
from dataclasses import dataclass
from pathlib import Path

GIT_TIMEOUT_S = 300


class GitError(RuntimeError):
    pass


@dataclass
class Git:
    root: Path
    remote: str = "origin"
    branch: str = "main"

    def _git(self) -> str:
        found = shutil.which("git")
        if not found:
            raise GitError("git is not installed")
        return found

    def run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(  # nosec B603 - argument list, no shell
            [self._git(), *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
        if check and proc.returncode != 0:
            raise GitError(f"git {args[0]} failed: {proc.stderr.strip()[:400]}")
        return proc

    def is_repo(self) -> bool:
        return (self.root / ".git").exists()

    def has_remote(self) -> bool:
        if not self.is_repo():
            return False
        return self.remote in self.run("remote", check=False).stdout.split()

    def configure(self) -> None:
        """Local config the runner needs: the shot merge driver and a bot identity if none is set."""
        if not self.is_repo():
            return
        driver = f'"{Path(sys.executable).as_posix()}" -m pipeline.shotmerge %O %A %B'
        self.run("config", "merge.shotmerge.name", "Studio Autopilot shot merge")
        self.run("config", "merge.shotmerge.driver", driver)
        if not self.run("config", "user.email", check=False).stdout.strip():
            self.run("config", "user.email", "autopilot@users.noreply.github.com")
            self.run("config", "user.name", "Studio Autopilot")
        if self.run("symbolic-ref", "-q", "HEAD", check=False).returncode != 0:
            # cloud checkouts can start on a detached HEAD: work on the real branch (the iPad reads it)
            self.run("checkout", self.branch, check=False)

    def pull(self) -> bool:
        """Pull with rebase, keeping uncommitted work (an LLM answer being fixed) through ``--autostash``.
        False (and the local branch reset to the remote) if it could not rebase; uncommitted work is put back
        after the reset when possible, and always kept in ``git stash`` otherwise."""
        if not self.has_remote():
            return True
        proc = self.run("pull", "--rebase", "--autostash", self.remote, self.branch, check=False)
        if proc.returncode == 0:
            return True
        self.run("rebase", "--abort", check=False)
        kept = self.run("stash", "push", "--include-untracked", "-m", "autopilot: kept before reset", check=False)
        stashed = kept.returncode == 0 and "No local changes" not in kept.stdout
        self.run("fetch", self.remote, self.branch, check=False)
        self.run("reset", "--hard", f"{self.remote}/{self.branch}", check=False)
        if stashed and self.run("stash", "pop", check=False).returncode != 0:
            self.run("reset", "--hard", f"{self.remote}/{self.branch}", check=False)  # the copy stays in the stash
        return False

    def commit(self, message: str) -> bool:
        if not self.is_repo():
            return False
        self.run("add", "-A")
        if not self.run("status", "--porcelain").stdout.strip():
            return False
        self.run("commit", "-m", message)
        return True

    def push(self, attempts: int = 5) -> bool:
        if not self.has_remote():
            return True
        for _ in range(attempts):
            if self.run("push", self.remote, f"HEAD:{self.branch}", check=False).returncode == 0:
                return True
            if not self.pull():
                return False
        return False

    def sync(self, message: str) -> bool:
        """Commit local work and push it (pull-rebase-retry). True when the remote has our commit."""
        self.commit(message)
        return self.push()
