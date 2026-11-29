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

DEFAULT_REPO = "mao2009/oss-pce-cd-bios"


def _runs_path(run_id, repo, suffix=""):
    """Build the Actions API path, honouring --repo."""
    base = repo if repo else DEFAULT_REPO
    return f"repos/{base}/actions/runs/{run_id}{suffix}"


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


def _decode_json_docs(text):
    """Split gh --paginate stdout into JSON docs. Raises RuntimeError."""
    decoder = json.JSONDecoder()
    idx = 0
    size = len(text)
    docs = []
    while True:
        while idx < size and text[idx].isspace():
            idx += 1
        if idx >= size:
            break
        try:
            obj, end = decoder.raw_decode(text, idx)
        except json.JSONDecodeError as error:
            raise RuntimeError(f"gh api returned non-JSON: {error}") \
                from error
        docs.append(obj)
        idx = end
    if not docs:
        raise RuntimeError("gh api returned empty response")
    return docs


def fetch_jobs(run_id, repo=None):
    """Fetch one run's jobs via gh api. Raises on transport/API failure."""
    command = ["gh", "api", _runs_path(run_id, repo, "/jobs"),
               "--paginate"]
    if repo is not None:
        command[1:1] = ["-R", repo]
    proc = subprocess.run(command, capture_output=True, text=True,
                          timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"gh api failed for run {run_id}: "
                           f"{proc.stderr.strip()[-300:]}")
    try:
        docs = _decode_json_docs(proc.stdout)
    except RuntimeError as error:
        raise RuntimeError(f"gh api returned non-JSON for run {run_id}: "
                           f"{error}") from error
    jobs = []
    seen_pages = 0
    for doc in docs:
        pages = None
        if isinstance(doc, dict) and isinstance(doc.get("jobs"), list):
            pages = [doc]
        elif isinstance(doc, list):
            # --slurp-style array of per-page payloads.
            pages = doc
            for page in pages:
                if not (isinstance(page, dict)
                        and isinstance(page.get("jobs"), list)):
                    raise RuntimeError(
                        f"gh api returned malformed jobs payload for run "
                        f"{run_id}")
        else:
            raise RuntimeError(
                f"gh api returned malformed jobs payload for run {run_id}")
        for page in pages:
            seen_pages += 1
            jobs.extend(page["jobs"])
    if seen_pages == 0:
        raise RuntimeError(
            f"gh api returned malformed jobs payload for run {run_id}")
    return jobs


def fetch_run_meta(run_id, repo=None):
    """Fetch one run's head SHA. Returns '?' when unavailable."""
    command = ["gh", "api", _runs_path(run_id, repo)]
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
    valid_starts = []
    valid_dones = []
    for job in jobs:
        if not isinstance(job, dict):
            continue
        name = job.get("name")
        started = _parse_time(job.get("started_at"))
        done = _parse_time(job.get("completed_at"))
        duration = None
        if started is not None and done is not None and done >= started:
            duration = (done - started).total_seconds()
            valid_starts.append(started)
            valid_dones.append(done)
        rows.append({
            "name": name if isinstance(name, str) else "?",
            "conclusion": job.get("conclusion"),
            "status": job.get("status"),
            "duration_s": duration,
        })
    measured = [r["duration_s"] for r in rows
                if isinstance(r["duration_s"], (int, float))]
    wall = None
    if valid_starts and valid_dones and max(valid_dones) >= min(valid_starts):
        wall = (max(valid_dones) - min(valid_starts)).total_seconds()
    complete = bool(rows) and all(
        isinstance(r["duration_s"], (int, float))
        and r.get("status") == "completed" for r in rows)
    return {
        "jobs": sorted(rows, key=lambda r: (
            r["duration_s"] is None, -(r["duration_s"] or 0))),
        "jobs_measured": len(measured),
        "jobs_total": len(rows),
        "complete": complete,
        "runner_minutes": (sum(measured) / 60.0) if measured else None,
        "wall_s": wall,
    }


def _run_complete(summary):
    """True only for a fully measured, completed run."""
    if "complete" in summary:
        return bool(summary.get("complete"))
    measured = summary.get("jobs_measured")
    total = summary.get("jobs_total")
    if isinstance(measured, int) and isinstance(total, int):
        return total > 0 and measured == total
    return True


def _coverage_label(summary):
    measured = summary.get("jobs_measured")
    total = summary.get("jobs_total")
    if isinstance(measured, int) and isinstance(total, int):
        state = "complete" if _run_complete(summary) else "PARTIAL"
        return f"[{state}, {measured}/{total} jobs measured]"
    state = "complete" if _run_complete(summary) else "PARTIAL"
    return f"[{state}]"


def compare_runs(summaries):
    """Render a baseline-vs-current comparison table. Pure function."""
    if len(summaries) < 2:
        raise ValueError("comparison needs at least two runs")
    base, current = summaries[0], summaries[1]
    base_by_name = {r["name"]: r["duration_s"] for r in base["jobs"]}
    current_by_name = {r["name"]: r["duration_s"]
                       for r in current["jobs"]}
    comparable = _run_complete(base) and _run_complete(current)
    lines = ["## CI run comparison (job wall times, read-only)",
             "",
             f"baseline: run {base.get('run_id')} "
             f"({base.get('head_sha', '?')}) "
             f"{_coverage_label(base)}",
             f"current: run {current.get('run_id')} "
             f"({current.get('head_sha', '?')}) "
             f"{_coverage_label(current)}",
             "",
             "| job | baseline_s | current_s | delta_s | delta_% |",
             "|---|---|---|---|---|"]
    if not comparable:
        lines.append("_note: incomplete run(s) -- deltas shown as n/a; "
                      "compare only completed runs for % claims._")
        lines.append("")
    for name in sorted(set(base_by_name) | set(current_by_name)):
        old = base_by_name.get(name)
        new = current_by_name.get(name)
        old_ok = isinstance(old, (int, float))
        new_ok = isinstance(new, (int, float))
        if comparable and old_ok and new_ok:
            delta = new - old
            if old:
                lines.append(f"| {name} | {old:.0f} | {new:.0f} | "
                             f"{delta:+.0f} | {100.0 * delta / old:+.1f}% |")
            else:
                lines.append(f"| {name} | {old:.0f} | {new:.0f} | "
                             f"{delta:+.0f} | n/a |")
        else:
            old_cell = f"{old:.0f}" if old_ok else "n/a"
            new_cell = f"{new:.0f}" if new_ok else "n/a"
            lines.append(f"| {name} | {old_cell} | {new_cell} | "
                         "n/a | n/a |")
    for key, label, unit in (("wall_s", "total wall", "s"),
                             ("runner_minutes", "runner-minutes", "min")):
        old, new = base.get(key), current.get(key)
        if (comparable and isinstance(old, (int, float))
                and isinstance(new, (int, float)) and old):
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
                        help=f"repository OWNER/NAME (default: {DEFAULT_REPO})")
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
