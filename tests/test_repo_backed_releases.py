"""The cloud session may read releases but not create them (403 from its GitHub proxy, 2026-12-17)."""
from pathlib import Path

from pipeline.github import GitHubError, RepoBackedReleases


class RefusingGitHub:
    repo = "owner/studio-autopilot"

    def __init__(self, releases=None):
        self.releases = releases or []
        self.downloads = []

    def release_by_tag(self, tag):
        return next((r for r in self.releases if r["tag_name"] == tag), None)

    def ensure_release(self, tag, *, draft, body=""):
        raise GitHubError("Creating, editing, or deleting releases is not permitted for this session type", 403)

    def list_assets(self, release):
        return [{"id": 7, "name": "s01-clip.mp4", "size": 3}]

    def download(self, asset_id, dest):
        self.downloads.append(asset_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"gh")
        return dest

    def delete_release(self, tag):
        raise GitHubError("not permitted", 403)

    def list_releases(self):
        return list(self.releases)


def test_cloud_files_go_into_the_repo_when_release_creation_is_refused(tmp_path: Path):
    store = RepoBackedReleases(RefusingGitHub(), tmp_path)
    rel = store.ensure_release("job-2026-12-14", draft=True)
    assert rel["id"] is None and rel["tag_name"] == "job-2026-12-14"
    src = tmp_path / "work" / "final.mp4"
    src.parent.mkdir()
    src.write_bytes(b"video")
    asset = store.upload(rel, src)
    assert asset["id"] == "repo:job-2026-12-14/final.mp4"
    assert (tmp_path / "media" / "job-2026-12-14" / "final.mp4").read_bytes() == b"video"
    names = [a["name"] for a in store.list_assets(rel)]
    assert names == ["final.mp4"]
    out = store.download(asset["id"], tmp_path / "out" / "x.mp4")
    assert out.read_bytes() == b"video"
    assert store.delete_release("job-2026-12-14") is True
    assert not (tmp_path / "media" / "job-2026-12-14").exists()


def test_ipad_created_release_is_read_from_github(tmp_path: Path):
    gh = RefusingGitHub([{"id": 42, "tag_name": "clips-2026-12-14", "draft": True}])
    store = RepoBackedReleases(gh, tmp_path)
    rel = store.ensure_release("clips-2026-12-14", draft=True)
    assert rel["id"] == 42
    assert [a["id"] for a in store.list_assets(rel)] == [7]
    store.download(7, tmp_path / "c.mp4")
    assert gh.downloads == [7]
