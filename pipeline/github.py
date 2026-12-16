"""A small GitHub REST client (urllib, no extra package) for Releases and the temporary media branch.

- Fixed hosts only: api.github.com and uploads.github.com. Asset downloads follow GitHub's redirect by hand,
  only to *.githubusercontent.com, and WITHOUT the token (the signed URL needs none).
- The token comes from ``AUTOPILOT_GITHUB_TOKEN`` (env or the secrets file outside the repo); it is never
  logged: error texts have it removed.
- ``LocalReleases`` is the offline stand-in used by --dry-run, --simulate and the tests.
"""

from __future__ import annotations

import json
import mimetypes
import shutil
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from pipeline.config import TOKEN_ENV, read_secret

API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"
ALLOWED_HOSTS = {"api.github.com", "uploads.github.com"}
REDIRECT_SUFFIX = ".githubusercontent.com"
TIMEOUT_S = 300


class GitHubError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class Releases(Protocol):
    def ensure_release(self, tag: str, *, draft: bool, body: str = "") -> dict[str, Any]: ...
    def upload(self, release: dict[str, Any], path: Path, name: str | None = None) -> dict[str, Any]: ...
    def download(self, asset_id: int, dest: Path) -> Path: ...
    def list_assets(self, release: dict[str, Any]) -> list[dict[str, Any]]: ...
    def delete_release(self, tag: str) -> bool: ...
    def list_releases(self) -> list[dict[str, Any]]: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


@dataclass
class GitHub:
    repo: str  # owner/name
    token: str = field(default="", repr=False)

    @classmethod
    def from_env(cls, repo: str) -> GitHub:
        token = read_secret(TOKEN_ENV)
        if not token:
            raise GitHubError(f"{TOKEN_ENV} is not set (TAB_SETUP.md step 5: cloud environment variable)")
        if not repo or "/" not in repo:
            raise GitHubError("topics.json repo.slug must be 'owner/name'")
        return cls(repo, token)

    # ------------------------------------------------------------------ raw
    def _clean(self, text: str) -> str:
        return text.replace(self.token, "***") if self.token else text

    def request(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        content_type: str = "application/json",
        accept: str = "application/vnd.github+json",
    ) -> tuple[int, dict[str, str], bytes]:
        host = urllib.parse.urlparse(url).hostname or ""
        if host not in ALLOWED_HOSTS or not url.startswith("https://"):
            raise GitHubError(f"refusing to call {host}")
        req = urllib.request.Request(url, data=body, method=method)  # noqa: S310 - fixed https host, checked above
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Accept", accept)
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("User-Agent", "studio-autopilot")
        if body is not None:
            req.add_header("Content-Type", content_type)
        try:
            with _OPENER.open(req, timeout=TIMEOUT_S) as resp:  # nosec B310 - https to fixed GitHub hosts
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                return exc.code, dict(exc.headers), b""
            detail = self._clean(exc.read().decode("utf-8", "replace")[:300])
            raise GitHubError(
                f"GitHub {method} {urllib.parse.urlparse(url).path} -> {exc.code}: {detail}", exc.code
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise GitHubError(f"GitHub could not be reached: {self._clean(str(exc))[:200]}") from None

    def json(self, method: str, path: str, payload: Any | None = None) -> Any:
        body = None if payload is None else json.dumps(payload).encode()
        status, _, data = self.request(method, f"{API}{path}", body=body)
        if status == 204 or not data:
            return {}
        return json.loads(data)

    # ------------------------------------------------------------------ releases
    def release_by_tag(self, tag: str) -> dict[str, Any] | None:
        for rel in self.list_releases():
            if rel.get("tag_name") == tag:
                return rel
        return None

    def list_releases(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for page in range(1, 11):
            batch = self.json("GET", f"/repos/{self.repo}/releases?per_page=100&page={page}")
            if not batch:
                break
            out.extend(batch)
        return out

    def ensure_release(self, tag: str, *, draft: bool, body: str = "") -> dict[str, Any]:
        found = self.release_by_tag(tag)
        if found:
            return found
        payload = {"tag_name": tag, "name": tag, "body": body, "draft": draft, "prerelease": True}
        return dict(self.json("POST", f"/repos/{self.repo}/releases", payload))

    def publish_release(self, release: dict[str, Any]) -> dict[str, Any]:
        return dict(self.json("PATCH", f"/repos/{self.repo}/releases/{release['id']}", {"draft": False}))

    def list_assets(self, release: dict[str, Any]) -> list[dict[str, Any]]:
        return list(self.json("GET", f"/repos/{self.repo}/releases/{release['id']}/assets?per_page=100"))

    def upload(self, release: dict[str, Any], path: Path, name: str | None = None) -> dict[str, Any]:
        name = name or path.name
        for asset in self.list_assets(release):
            if asset.get("name") == name:
                self.json("DELETE", f"/repos/{self.repo}/releases/assets/{asset['id']}")
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        query = urllib.parse.urlencode({"name": name})
        status, _, data = self.request(
            "POST",
            f"{UPLOADS}/repos/{self.repo}/releases/{release['id']}/assets?{query}",
            body=path.read_bytes(),
            content_type=ctype,
        )
        if status not in (200, 201):
            raise GitHubError(f"upload of {name} returned {status}", status)
        return dict(json.loads(data))

    def download(self, asset_id: int, dest: Path) -> Path:
        status, headers, data = self.request(
            "GET", f"{API}/repos/{self.repo}/releases/assets/{asset_id}", accept="application/octet-stream"
        )
        if status in (301, 302, 303, 307, 308):
            location = headers.get("Location") or headers.get("location") or ""
            parsed = urllib.parse.urlparse(location)
            if parsed.scheme != "https" or not (parsed.hostname or "").endswith(REDIRECT_SUFFIX):
                raise GitHubError("asset download redirected to an unexpected host")
            req = urllib.request.Request(location, headers={"User-Agent": "studio-autopilot"})  # noqa: S310 - fixed https host, checked above
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310 # nosec B310 - https githubusercontent
                data = resp.read()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return dest

    def delete_release(self, tag: str) -> bool:
        rel = self.release_by_tag(tag)
        if not rel:
            return False
        self.json("DELETE", f"/repos/{self.repo}/releases/{rel['id']}")
        if not rel.get("draft"):
            try:
                self.json("DELETE", f"/repos/{self.repo}/git/refs/tags/{urllib.parse.quote(tag)}")
            except GitHubError:
                pass
        return True

    # ------------------------------------------------------------------ media branch (other repo)
    def delete_branch(self, repo: str, branch: str) -> None:
        self.json("DELETE", f"/repos/{repo}/git/refs/heads/{urllib.parse.quote(branch)}")

    def branch_exists(self, repo: str, branch: str) -> bool:
        try:
            self.json("GET", f"/repos/{repo}/git/ref/heads/{urllib.parse.quote(branch)}")
            return True
        except GitHubError as exc:
            if exc.status == 404:
                return False
            raise


@dataclass
class LocalReleases:
    """Offline releases in a folder: same calls as GitHub, used by --dry-run, --simulate and tests."""

    folder: Path
    _next: int = 1

    def _rel_dir(self, tag: str) -> Path:
        return self.folder / tag

    def _meta(self, tag: str) -> Path:
        return self._rel_dir(tag) / "_release.json"

    def ensure_release(self, tag: str, *, draft: bool, body: str = "") -> dict[str, Any]:
        meta = self._meta(tag)
        if meta.is_file():
            return dict(json.loads(meta.read_text(encoding="utf-8")))
        meta.parent.mkdir(parents=True, exist_ok=True)
        rel = {"id": tag, "tag_name": tag, "draft": draft, "html_url": f"local://{tag}"}
        meta.write_text(json.dumps(rel), encoding="utf-8")
        return rel

    def list_assets(self, release: dict[str, Any]) -> list[dict[str, Any]]:
        folder = self._rel_dir(str(release["tag_name"]))
        out = []
        for file in sorted(folder.glob("*")):
            if file.name.startswith("_"):
                continue
            out.append(
                {
                    "id": f"{release['tag_name']}/{file.name}",
                    "name": file.name,
                    "size": file.stat().st_size,
                    "browser_download_url": file.resolve().as_uri(),
                }
            )
        return out

    def upload(self, release: dict[str, Any], path: Path, name: str | None = None) -> dict[str, Any]:
        dest = self._rel_dir(str(release["tag_name"])) / (name or path.name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
        return {
            "id": f"{release['tag_name']}/{dest.name}",
            "name": dest.name,
            "size": dest.stat().st_size,
            "browser_download_url": dest.resolve().as_uri(),
        }

    def download(self, asset_id: Any, dest: Path) -> Path:
        src = self.folder / str(asset_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        return dest

    def delete_release(self, tag: str) -> bool:
        folder = self._rel_dir(tag)
        if not folder.exists():
            return False
        shutil.rmtree(folder)
        return True

    def list_releases(self) -> list[dict[str, Any]]:
        out = []
        if self.folder.is_dir():
            for meta in sorted(self.folder.glob("*/_release.json")):
                out.append(json.loads(meta.read_text(encoding="utf-8")))
        return out


# --------------------------------------------------------------------------- cloud-safe release store
def _creation_refused(exc: GitHubError) -> bool:
    return exc.status in (401, 403, 404, 405, 415, 422)


@dataclass
class RepoBackedReleases:
    """Releases for the cloud runs, whose GitHub access may READ releases but not create/edit/delete them.

    Found on 2026-12-17: the Claude Code cloud session's GitHub proxy answers 403 "Creating, editing, or deleting
    releases is not permitted for this session type". So:
      * reading uses real GitHub releases (the iPad, which talks to GitHub directly, creates ``clips-<date>`` and
        uploads keyframes/clips into it);
      * everything the cloud itself must store (renders, thumbnails) goes into the repository under
        ``media/<tag>/`` and is committed and pushed by the normal git sync (git pushes are allowed).
    Asset ids of repo files are the string ``repo:<tag>/<name>``; GitHub asset ids stay integers.
    """

    github: GitHub
    root: Path  # repository root
    branch: str = "main"

    def _dir(self, tag: str) -> Path:
        return self.root / "media" / tag

    def _web_url(self, rel_path: str) -> str:
        return f"https://github.com/{self.github.repo}/blob/{self.branch}/{rel_path}"

    def ensure_release(self, tag: str, *, draft: bool, body: str = "") -> dict[str, Any]:
        found: dict[str, Any] | None = None
        try:
            found = self.github.release_by_tag(tag)
        except GitHubError:
            found = None
        if found:
            return found
        try:
            return self.github.ensure_release(tag, draft=draft, body=body)
        except GitHubError as exc:
            if not _creation_refused(exc):
                raise
        folder = self._dir(tag)
        return {"id": None, "tag_name": tag, "draft": draft, "html_url": self._web_url(f"media/{tag}"), "repo": True,
                "folder": str(folder)}

    def list_assets(self, release: dict[str, Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if release.get("id") is not None:
            try:
                out.extend(self.github.list_assets(release))
            except GitHubError:
                pass
        folder = self._dir(str(release["tag_name"]))
        if folder.is_dir():
            for file in sorted(folder.iterdir()):
                if file.is_file() and not file.name.startswith("."):
                    rel_path = f"media/{release['tag_name']}/{file.name}"
                    out.append({"id": f"repo:{release['tag_name']}/{file.name}", "name": file.name,
                                "size": file.stat().st_size, "browser_download_url": self._web_url(rel_path)})
        return out

    def upload(self, release: dict[str, Any], path: Path, name: str | None = None) -> dict[str, Any]:
        name = name or path.name
        tag = str(release["tag_name"])
        dest = self._dir(tag) / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if path.resolve() != dest.resolve():
            shutil.copyfile(path, dest)
        if dest.stat().st_size > 95 * 1024 * 1024:
            dest.unlink()
            raise GitHubError(f"{name} is over 95 MB: too big to keep in the repository")
        rel_path = f"media/{tag}/{name}"
        return {"id": f"repo:{tag}/{name}", "name": name, "size": dest.stat().st_size,
                "browser_download_url": self._web_url(rel_path)}

    def download(self, asset_id: Any, dest: Path) -> Path:
        if isinstance(asset_id, str) and asset_id.startswith("repo:"):
            src = self.root / "media" / asset_id[len("repo:"):]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            return dest
        return self.github.download(int(asset_id), dest)

    def delete_release(self, tag: str) -> bool:
        removed = False
        folder = self._dir(tag)
        if folder.is_dir():
            shutil.rmtree(folder)
            removed = True
        try:
            removed = self.github.delete_release(tag) or removed
        except GitHubError:
            pass  # the cloud may not delete releases; the iPad-created clips release just stays
        return removed

    def list_releases(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        try:
            out.extend(self.github.list_releases())
        except GitHubError:
            pass
        media = self.root / "media"
        seen = {r.get("tag_name") for r in out}
        if media.is_dir():
            for folder in sorted(media.iterdir()):
                if folder.is_dir() and folder.name not in seen:
                    out.append({"id": None, "tag_name": folder.name, "repo": True})
        return out
