"""Command line for the hourly cloud task (and for the owner).

    python -m pipeline.run --begin            new session: pull, create/start jobs, heavy pass, push
    python -m pipeline.run                    heavy pass (download + check clips, voice, edit, QA, publish), push
    python -m pipeline.run --next-llm-task    light pass, then print the next LLM task as JSON (or NO_TASK)
    python -m pipeline.run --validate PATH    check + apply the task output written to PATH, then light pass, push
    python -m pipeline.run --status           one line per job
    python -m pipeline.run --voice-test       render + email the Malayalam voice test now
    python -m pipeline.run --dry-run          15 s offline end-to-end test (fake LLM + fake iPad)
    python -m pipeline.run --simulate         offline failure scenarios (iPad offline, crashes, QA loops ...)

Exit code 0 = OK, 1 = the task output has problems (printed), 2 = setup problem.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from pipeline import capabilities, prune
from pipeline.clock import Clock, SystemClock, iso, parse_iso
from pipeline.config import TOKEN_ENV, Paths, Settings, paths_from_env, read_secret
from pipeline.edit.render import FULL_HD, PREVIEW
from pipeline.github import GitHub, GitHubError, LocalReleases, Releases, RepoBackedReleases
from pipeline.gitsync import Git, GitError
from pipeline.jsonio import JsonError, dumps, read_json, write_json
from pipeline.media import GitMediaHost, LocalMediaHost
from pipeline.stages import HANDLERS, Pass, Services, advance, ipad_queue, voice_step
from pipeline.state import PRODUCTION, TERMINAL, Job, ensure_jobs, load_all, production_job
from pipeline.tasks import Ctx, describe, pending, validate
from pipeline.voice.models import VoiceBank

LOCK_STALE = timedelta(minutes=60)
MAX_ROUNDS = 8


# =========================================================================== session, lock, services
def session_file(paths: Paths) -> Path:
    return paths.local / "session.json"


def session_id(paths: Paths, clock: Clock, *, new: bool = False) -> str:
    data = read_json(session_file(paths), default={})
    if new or not isinstance(data, dict) or not data.get("id"):
        data = {"id": secrets.token_hex(8), "started_at": iso(clock.now())}
        write_json(session_file(paths), data)
    return str(data["id"])


class LockError(RuntimeError):
    pass


@dataclass
class Lock:
    path: Path
    clock: Clock

    def __enter__(self) -> Lock:
        if self.path.is_file():
            data = read_json(self.path, default={})
            started = data.get("at") if isinstance(data, dict) else None
            try:
                fresh = started and self.clock.now() - parse_iso(str(started)) < LOCK_STALE
            except ValueError:
                fresh = False
            if fresh:
                raise LockError(f"another run is still working (started {started}); wait for it to finish")
        write_json(self.path, {"at": iso(self.clock.now()), "pid": os.getpid()})
        return self

    def __exit__(self, *exc: object) -> None:
        self.path.unlink(missing_ok=True)


def repo_slug(paths: Paths, settings: Settings) -> str:
    slug = str(settings.get("repo", "slug", default="") or "")
    if slug:
        return slug
    git = Git(paths.root)
    if git.is_repo():
        url = git.run("remote", "get-url", "origin", check=False).stdout.strip()
        if "github.com" in url:
            tail = url.split("github.com", 1)[1].lstrip(":/")
            return tail.removesuffix(".git")
    return ""


def build_services(paths: Paths, settings: Settings, *, offline: bool, test_mode: bool = False) -> Services:
    """GitHub Releases + media repo with the token; local folders when ``offline``; nothing when neither."""
    releases: Releases | None = None
    media: Any = None
    if offline:
        releases = LocalReleases(paths.local / "releases")
        media = LocalMediaHost(paths.local / "media")
    elif read_secret(TOKEN_ENV):
        github = GitHub.from_env(repo_slug(paths, settings))
        # cloud sessions may read but not create releases: the cloud's own files go into the repo (media/)
        releases = RepoBackedReleases(github, paths.root)
        media_repo = str(settings.get("publishing", "media_repo", default=""))
        media = GitMediaHost(media_repo, github.token, GitHub(media_repo, github.token)) if media_repo else None
    return Services(
        releases=releases,
        voice_bank=lambda: VoiceBank(paths, releases, test_mode=test_mode),
        profile=PREVIEW if test_mode else FULL_HD,
        media_host=media,
        modal_ready=False,  # ladder level 3 (Modal) is not built in this version: zero-cost rule, credit unconfirmed
    )


def make_ctx(paths: Paths, clock: Clock, session: str, settings: Settings | None = None) -> Ctx:
    return Ctx(
        paths=paths,
        settings=settings or Settings.load(paths),
        clock=clock,
        session=session,
        caps=capabilities.load(paths),
    )


# =========================================================================== passes
def run_pass(p: Pass) -> list[str]:
    """Advance every open job until nothing changes (bounded); start queued jobs as earlier ones are delivered."""
    ctx = p.ctx
    for _ in range(MAX_ROUNDS):
        p.events += ensure_jobs(ctx.paths, ctx.clock, create=not ctx.settings.get("pause_new_jobs", default=False))
        changed = False
        for job in load_all(ctx.paths):
            if job.stage not in HANDLERS or job.date in p.failed:
                continue
            before = dumps(job.state)
            advance(p, job)
            if dumps(job.state) != before:
                job.save()
                changed = True
        if not changed:
            break
    jobs = load_all(ctx.paths)
    current = production_job(jobs) or next((j for j in reversed(jobs) if j.stage not in TERMINAL), None)
    if current is not None:
        before = dumps(current.state)
        voice_step(p, current)
        from pipeline.stages import flush_outbox

        flush_outbox(p, current)
        if dumps(current.state) != before:
            current.save()
    write_json(ctx.paths.root / "ipad" / "queue.json", ipad_queue([] if ctx.settings.get("pause_ipad", default=False) else load_all(ctx.paths)))
    if p.heavy and p.svc.releases is not None and p.time_left() > 60:
        p.events += prune.prune(ctx.paths, p.svc.releases, ctx.clock)
    return p.events


def next_task(ctx: Ctx) -> dict[str, Any] | None:
    jobs = load_all(ctx.paths)
    ordered = sorted(jobs, key=lambda j: (j.stage not in PRODUCTION, j.date))
    for job in ordered:
        record = pending(job)
        if record is not None:
            return describe(ctx, job, record)
    return None


def find_job_for_output(paths: Paths, output_path: Path) -> Job:
    rel = output_path.resolve().relative_to(paths.jobs.resolve())
    date = rel.parts[0]
    return next(j for j in load_all(paths) if j.date == date)


def summary_lines(paths: Paths) -> list[str]:
    from pipeline.shots import load_shots, summary

    lines = []
    for job in load_all(paths):
        task = pending(job)
        shots = summary(load_shots(job.dir)) if job.dir.joinpath("shots").is_dir() else {}
        extra = f" shots={shots}" if shots else ""
        lines.append(
            f"{job.date} {job.stage:<17} type={job.state.get('type') or '-':<8} "
            f"task={task['kind'] if task else '-'}{extra}"
            + (f" BLOCKED: {job.state['blocked']}" if job.state.get("blocked") else "")
        )
    return lines or ["no jobs yet"]


# =========================================================================== git wrapper
def git_begin(paths: Paths, use_git: bool) -> Git | None:
    if not use_git:
        return None
    git = Git(paths.root)
    if not git.is_repo():
        return None
    git.configure()
    git.pull()
    return git


def git_end(git: Git | None, message: str) -> None:
    if git is None:
        return
    try:
        if not git.sync(message):
            print("WARNING: could not push; the next run retries from the remote state")
    except GitError as exc:
        print(f"WARNING: git: {exc}")


# =========================================================================== main
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.run", description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--begin", action="store_true", help="start a new session (each hourly run)")
    mode.add_argument("--next-llm-task", action="store_true", help="print the next LLM task as JSON")
    mode.add_argument("--validate", metavar="PATH", help="check and apply an LLM task output file")
    mode.add_argument("--status", action="store_true", help="show the jobs")
    mode.add_argument("--voice-test", action="store_true", help="render and email the Malayalam voice test now")
    mode.add_argument("--dry-run", action="store_true", help="offline 15-second end-to-end run")
    mode.add_argument("--simulate", action="store_true", help="offline failure scenarios")
    parser.add_argument("--no-git", action="store_true", help="do not pull/commit/push")
    parser.add_argument("--offline", action="store_true", help="use local folders instead of GitHub Releases")
    parser.add_argument("--budget-min", type=float, default=40.0, help="time budget of a heavy pass (minutes)")
    parser.add_argument("scenarios", nargs="*", help="with --simulate: only these scenarios (default: all)")
    args = parser.parse_args(argv)
    if args.scenarios and not args.simulate:
        parser.error("scenario names only go with --simulate")
    for stream in (sys.stdout, sys.stderr):  # Malayalam text must print on any console
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    if args.dry_run:
        from pipeline import dryrun

        return dryrun.main()
    if args.simulate:
        from pipeline import simulate

        return simulate.main(args.scenarios)

    paths = paths_from_env()
    clock = SystemClock()
    if args.status:
        print("\n".join(summary_lines(paths)))
        return 0
    offline = bool(args.offline)
    if not offline and not read_secret(TOKEN_ENV):
        print(f"NOTE: {TOKEN_ENV} is not set: GitHub steps (shots for the iPad, renders, publishing) wait. "
              "LLM tasks still run: keep going with --next-llm-task.")
    try:
        with Lock(paths.local / "run.lock", clock):
            return _dispatch(args, paths, clock, offline)
    except LockError as exc:
        print(f"BUSY: {exc}")
        return 2
    except (GitHubError, JsonError) as exc:
        print(f"SETUP PROBLEM: {exc}")
        return 2


def _dispatch(args: argparse.Namespace, paths: Paths, clock: Clock, offline: bool) -> int:
    use_git = not args.no_git
    git = git_begin(paths, use_git)
    session = session_id(paths, clock, new=args.begin)
    settings = Settings.load(paths)
    ctx = make_ctx(paths, clock, session, settings)

    if args.validate:
        output_path = Path(args.validate)
        if not output_path.is_absolute():
            output_path = paths.root / output_path
        try:
            job = find_job_for_output(paths, output_path)
            output = read_json(output_path)
        except (StopIteration, ValueError, JsonError) as exc:
            print(f"PROBLEMS:\n- cannot read {args.validate}: {exc}")
            return 1
        problems = validate(ctx, job, output)
        job.save()
        if problems:
            print("PROBLEMS (fix the JSON and run --validate again):")
            print("\n".join(f"- {x}" for x in problems))
            git_end(git, f"autopilot: {job.date} task output needs fixes")
            return 1
        p = Pass(ctx, build_services(paths, settings, offline=offline), heavy=False)
        events = run_pass(p)
        git_end(git, f"autopilot: {job.date} {output.get('task_id', '')} applied")
        print("OK")
        for line in events:
            print(f"  {line}")
        print("Next: python -m pipeline.run --next-llm-task")
        return 0

    if args.next_llm_task:
        p = Pass(ctx, build_services(paths, settings, offline=offline), heavy=False)
        run_pass(p)
        task = next_task(ctx)
        git_end(git, "autopilot: light pass")
        if task is None:
            print(json.dumps({"task": None, "message": "NO_TASK: nothing for the LLM right now"}, indent=2))
        else:
            print(json.dumps(task, indent=2, ensure_ascii=False))
        return 0

    services = build_services(paths, settings, offline=offline)
    p = Pass(ctx, services, heavy=True, budget_s=args.budget_min * 60)
    if args.voice_test:
        job = production_job(load_all(paths)) or next(iter(reversed(load_all(paths))), None)
        if job is None:
            print("no job yet: run --begin first")
            return 2
        from pipeline.stages import send_voice_test
        from pipeline.voice import voicetest

        name = str(settings.get("rotation", "active_series", default=""))
        send_voice_test(p, job, name, voicetest.series_characters(paths, name))
        job.save()
        git_end(git, "autopilot: voice test")
        print("\n".join(p.events))
        return 0

    started = time.monotonic()
    events = run_pass(p)
    waiting = [pending(j) for j in load_all(paths) if pending(j)]
    if args.begin:
        write_run_report(paths, clock, offline, events, waiting)
    git_end(git, "autopilot: hourly run" if args.begin else "autopilot: heavy pass")
    print(f"pass done in {time.monotonic() - started:.0f} s")
    for line in events:
        print(f"  {line}")
    print("\n".join(summary_lines(paths)))
    print_next_step(waiting, offline)
    return 0


def print_next_step(waiting: list[dict], offline: bool) -> None:
    """Hourly runs stopped right after --begin while a task was waiting: say plainly that they must go on."""
    if waiting:
        kinds = ", ".join(str(t.get("kind")) for t in waiting)
        print(f"ACTION REQUIRED: {len(waiting)} LLM task(s) waiting ({kinds}).")
        print("Run `python -m pipeline.run --next-llm-task` NOW and do every task until it prints NO_TASK.")
        print("NOTE / late-email / missing-token lines above are NOT a reason to stop: LLM tasks need no token.")
    else:
        print("Next: python -m pipeline.run --next-llm-task")


def write_run_report(paths: Paths, clock: Clock, offline: bool, events: list[str], waiting: list[dict]) -> None:
    """runs/last_begin.md: what the last hourly --begin saw (token presence only, never its value)."""
    token = "offline" if offline else ("set" if read_secret(TOKEN_ENV) else "MISSING")
    lines = [
        f"# Last cloud --begin: {clock.now().isoformat(timespec='seconds')}",
        "",
        f"- {TOKEN_ENV}: {token}",
        f"- tasks waiting for the LLM: {', '.join(str(t.get('id')) for t in waiting) or 'none'}",
        "",
        "## Events",
        *[f"- {e}" for e in events[-20:]],
        "",
        "## Jobs",
        *[f"- {line}" for line in summary_lines(paths)],
        "",
    ]
    out = paths.root / "runs" / "last_begin.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
