"""Temporary public media hosting for posting tools (ROCDUERT_CONTEXT: a temp branch of the media repo, deleted
after posting).

``GitMediaHost`` pushes the approved files to branch ``tmp-<job>`` of the media repo with plain git, then gives
raw.githubusercontent.com URLs. The token reaches git through GIT_CONFIG_* environment variables (an
``http.extraHeader``), so it is never on a command line, in a remote URL or in ``.git/config``. The branch is
deleted through the REST API (cloud sessions' git proxy refuses branch deletion).

``LocalMediaHost`` copies into a folder and returns file:// URLs (dry-run, simulate and tests).
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess  # nosec B404 - fixed git argument lists, no shell
import tempfile
from dataclasses import dataclass
from pathlib import Path

from pipeline.github import GitHub, GitHubError

GIT_TIMEOUT_S = 900


class MediaError(RuntimeError):
    pass


def branch_name(job: str) -> str:
    return f"tmp-{job}"


@dataclass
class GitMediaHost:
    repo: str  # owner/name, e.g. the media repo from topics.json publishing.media_repo
    token: str
    github: GitHub

    def _env(self) -> dict[str, str]:
        basic = base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
        env = dict(os.environ)
        env.update(
            {
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "http.https://github.com/.extraHeader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
            }
        )
        return env

    def _git(self, cwd: Path, *args: str) -> None:
        git = shutil.which("git")
        if not git:
            raise MediaError("git is not installed")
        proc = subprocess.run(  # nosec B603 - argument list, no shell
            [git, *args],
            cwd=cwd,
            env=self._env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
        if proc.returncode != 0:
            basic = base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
            message = (proc.stderr or proc.stdout).replace(self.token, "***").replace(basic, "***")[:400]
            raise MediaError(f"git {args[0]} failed: {message}")

    def put(self, job: str, files: list[Path]) -> dict[str, str]:
        branch = branch_name(job)
        with tempfile.TemporaryDirectory(prefix="media-") as tmp:
            folder = Path(tmp)
            self._git(folder, "init", "-q", "-b", branch)
            self._git(folder, "config", "user.name", "studio-autopilot")
            self._git(folder, "config", "user.email", "autopilot@users.noreply.github.com")
            for file in files:
                shutil.copy2(file, folder / file.name)
            self._git(folder, "add", "-A")
            self._git(folder, "commit", "-q", "-m", f"temporary media for {job} (deleted after posting)")
            self._git(
                folder, "push", "-q", "--force", f"https://github.com/{self.repo}.git", f"HEAD:refs/heads/{branch}"
            )
        return {f.name: f"https://raw.githubusercontent.com/{self.repo}/{branch}/{f.name}" for f in files}

    def cleanup(self, job: str) -> bool:
        branch = branch_name(job)
        try:
            if self.github.branch_exists(self.repo, branch):
                self.github.delete_branch(self.repo, branch)
            return True
        except GitHubError:
            return False


@dataclass
class LocalMediaHost:
    folder: Path

    def put(self, job: str, files: list[Path]) -> dict[str, str]:
        target = self.folder / branch_name(job)
        target.mkdir(parents=True, exist_ok=True)
        out: dict[str, str] = {}
        for file in files:
            shutil.copy2(file, target / file.name)
            out[file.name] = (target / file.name).resolve().as_uri()
        return out

    def cleanup(self, job: str) -> bool:
        shutil.rmtree(self.folder / branch_name(job), ignore_errors=True)
        return True
