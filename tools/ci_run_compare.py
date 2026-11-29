"""Compare GitHub Actions runs by job timing (Issue #853/#855, part of #895).

Read-only collector: fetches a completed run's jobs via `gh api` and
renders per-job wall times, total wall time, runner-minutes (sum of job
walls), and a baseline-vs-current comparison table (Markdown + JSON).
It never touches CI configuration, gates, or artifacts.

Known limits (stated, not hidden):
  * The jobs API exposes started/completed timestamps only. Runner queue
    time cannot be separated from setup time here; per-job wall includes
    setup, build, test, and artifact transfer on that worker.
  * Critical-path analysis needs the job dependency graph, which the API
    does not provide; this tool reports the longest jobs and the total
    wall instead of claiming a critical path it cannot see.
  * Cross-run comparison is only meaningful for the same workflow set and
    similar runner conditions; the tool labels the runs, it does not
    normalize them.

Usage:
  python3 tools/ci_run_compare.py --run 46238476364 --run 46239896628 \\
      --out /tmp/compare.json > compare.md
"""

import argparse
import datetime
import json
import subprocess
import sys


def _parse_time(value):
    """Parse a GitHub ISO-8601 timestamp. Returns None when unusable."""
    if not isinstance(value, str) or not value:
        return None
    try:
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        moment = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment


def fetch_jobs(run_id, repo=None):
    """Fetch one run's jobs via gh api. Raises on transport/API failure."""
    command = ["gh", "api",
               f"repos/mao2009/oss-pce-cd-bios/actions/runs/{run_id}/jobs",
               "--paginate"]
    if repo is not None:
        command[1:1] = ["-R", repo]
    proc = subprocess.run(command, capture_output=True, text=True,
                          timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"gh api failed for run {run_id}: "
                           f"{proc.stderr.strip()[-300:]}")
    try:
        payload = json.loads(proc.stdout)
    except ValueError as error:
        raise RuntimeError(f"gh api returned non-JSON for run {run_id}: "
                           f"{error}") from error
    jobs = []
    if isinstance(payload, dict) and isinstance(payload.get("jobs"), list):
        jobs = payload["jobs"]
    elif isinstance(payload, list):
        for page in payload:
            if isinstance(page, dict) and isinstance(page.get("jobs"), list):
                jobs.extend(page["jobs"])
    return jobs


def fetch_run_meta(run_id, repo=None):
    """Fetch one run's head SHA. Returns '?' when unavailable."""
    command = ["gh", "api",
               f"repos/mao2009/oss-pce-cd-bios/actions/runs/{run_id}"]
    if repo is not None:
        command[1:1] = ["-R", repo]
    try:
        proc = subprocess.run(command, capture_output=True, text=True,
                              timeout=60)
        if proc.returncode != 0:
            return "?"
        return json.loads(proc.stdout).get("head_sha", "?")[:7]
    except (OSError, ValueError, subprocess.SubprocessError):
        return "?"


def summarize_jobs(jobs):
    """Aggregate one run's jobs. Never raises; unusable jobs are gaps."""
    rows = []
    for job in jobs:
        if not isinstance(job, dict):
            continue
        name = job.get("name")
        started = _parse_time(job.get("started_at"))
        done = _parse_time(job.get("completed_at"))
        duration = None
        if started is not None and done is not None and done >= started:
            duration = (done - started).total_seconds()
        rows.append({
            "name": name if isinstance(name, str) else "?",
            "conclusion": job.get("conclusion"),
            "status": job.get("status"),
            "duration_s": duration,
        })
    measured = [r["duration_s"] for r in rows
                if isinstance(r["duration_s"], (int, float))]
    starts = [_parse_time(j.get("started_at")) for j in jobs
              if isinstance(j, dict)]
    dones = [_parse_time(j.get("completed_at")) for j in jobs
             if isinstance(j, dict)]
    starts = [t for t in starts if t is not None]
    dones = [t for t in dones if t is not None]
    wall = None
    if starts and dones and max(dones) >= min(starts):
        wall = (max(dones) - min(starts)).total_seconds()
    return {
        "jobs": sorted(rows, key=lambda r: (
            r["duration_s"] is None, -(r["duration_s"] or 0))),
        "jobs_measured": len(measured),
        "jobs_total": len(rows),
        "runner_minutes": (sum(measured) / 60.0) if measured else None,
        "wall_s": wall,
    }


def compare_runs(summaries):
    """Render a baseline-vs-current comparison table. Pure function."""
    if len(summaries) < 2:
        raise ValueError("comparison needs at least two runs")
    base, current = summaries[0], summaries[1]
    base_by_name = {r["name"]: r["duration_s"] for r in base["jobs"]}
    lines = ["## CI run comparison (job wall times, read-only)",
             "",
             f"baseline: run {base.get('run_id')} "
             f"({base.get('head_sha', '?')})",
             f"current: run {current.get('run_id')} "
             f"({current.get('head_sha', '?')})",
             "",
             "| job | baseline_s | current_s | delta_s | delta_% |",
             "|---|---|---|---|---|"]
    for row in current["jobs"]:
        name = row["name"]
        old = base_by_name.get(name)
        new = row["duration_s"]
        if isinstance(old, (int, float)) and isinstance(new, (int, float)):
            delta = new - old
            if old:
                lines.append(f"| {name} | {old:.0f} | {new:.0f} | "
                             f"{delta:+.0f} | {100.0 * delta / old:+.1f}% |")
            else:
                lines.append(f"| {name} | {old:.0f} | {new:.0f} | "
                             f"{delta:+.0f} | n/a |")
        else:
            old_cell = f"{old:.0f}" if isinstance(old, (int, float)) else "n/a"
            new_cell = f"{new:.0f}" if isinstance(new, (int, float)) else "n/a"
            lines.append(f"| {name} | {old_cell} | {new_cell} | "
                         "n/a | n/a |")
    for key, label, unit in (("wall_s", "total wall", "s"),
                             ("runner_minutes", "runner-minutes", "min")):
        old, new = base.get(key), current.get(key)
        if (isinstance(old, (int, float)) and isinstance(new, (int, float))
                and old):
            delta = new - old
            lines.append(f"| {label} | {old:.1f} | {new:.1f} | "
                         f"{delta:+.1f} | {100.0 * delta / old:+.1f}% |")
        else:
            lines.append(f"| {label} | {old} | {new} | n/a | n/a |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="append", required=True,
                        help="completed run id (repeat for comparison)")
    parser.add_argument("--repo", default=None,
                        help="override repo (default: current checkout)")
    parser.add_argument("--out", default=None,
                        help="machine-readable JSON summary to write")
    parser.add_argument("--compare", action="store_true",
                        help="render baseline-vs-current table (needs 2 runs)")
    args = parser.parse_args(argv)
    summaries = []
    for run_id in args.run:
        try:
            jobs = fetch_jobs(run_id, args.repo)
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            print(f"ci_run_compare: cannot fetch run {run_id}: {error}",
                  file=sys.stderr)
            return 1
        summary = summarize_jobs(jobs)
        summary["run_id"] = run_id
        summary["head_sha"] = fetch_run_meta(run_id, args.repo)
        summaries.append(summary)
    if args.compare:
        try:
            sys.stdout.write(compare_runs(summaries))
        except ValueError as error:
            print(f"ci_run_compare: {error}", file=sys.stderr)
            return 1
    else:
        for summary in summaries:
            sys.stdout.write(json.dumps(summary, indent=2, sort_keys=True,
                                        default=str) + "\n")
    if args.out is not None:
        try:
            with open(args.out, "w", encoding="utf-8") as fh:
                json.dump(summaries, fh, indent=2, sort_keys=True,
                          default=str)
                fh.write("\n")
        except OSError as error:
            print(f"ci_run_compare: cannot write {args.out}: {error}",
                  file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
