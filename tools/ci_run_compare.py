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
    # NOTE: `gh api` has no -R/--repo flag (see `gh api --help`); the
    # repository is addressed by embedding it in the API path below.
    command = ["gh", "api", _runs_path(run_id, repo, "/jobs"),
               "--paginate"]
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
    total_counts = []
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
            if "total_count" in page:
                count = page["total_count"]
                if (not isinstance(count, int)
                        or isinstance(count, bool) or count < 0):
                    raise RuntimeError(
                        f"gh api returned malformed jobs payload for run "
                        f"{run_id}")
                total_counts.append(count)
            jobs.extend(page["jobs"])
    if seen_pages == 0:
        raise RuntimeError(
            f"gh api returned malformed jobs payload for run {run_id}")
    if total_counts and len(set(total_counts)) > 1:
        raise RuntimeError(
            f"gh api returned inconsistent total_count for run "
            f"{run_id}: {sorted(set(total_counts))}")
    if total_counts and len(jobs) != total_counts[0]:
        raise RuntimeError(
            f"gh api returned incomplete jobs for run {run_id}: "
            f"total_count={total_counts[0]} but fetched {len(jobs)}")
    attempts = set()
    for job in jobs:
        if isinstance(job, dict):
            attempt = job.get("run_attempt")
            if (isinstance(attempt, int)
                    and not isinstance(attempt, bool)):
                attempts.add(attempt)
    if len(attempts) > 1:
        raise RuntimeError(
            f"gh api returned mixed run_attempt jobs for run "
            f"{run_id}: {sorted(attempts)}")
    return jobs


def fetch_run_meta(run_id, repo=None):
    """Fetch one run's head SHA and run-level status. Never raises.

    Returns a dict with head_sha/status/conclusion/run_attempt. Status
    is "unknown" whenever the run object cannot be fetched or parsed,
    so callers must treat unknown runs as NOT complete: fetched jobs
    can all read "completed" while the run itself is still in_progress.
    """
    # NOTE: `gh api` has no -R/--repo flag (see `gh api --help`); the
    # repository is addressed by embedding it in the API path below.
    command = ["gh", "api", _runs_path(run_id, repo)]
    unknown = {"head_sha": "?", "status": "unknown",
               "conclusion": None, "run_attempt": None}
    try:
        proc = subprocess.run(command, capture_output=True, text=True,
                              timeout=60)
        if proc.returncode != 0:
            return dict(unknown)
        doc = json.loads(proc.stdout)
        if not isinstance(doc, dict):
            return dict(unknown)
        sha = doc.get("head_sha")
        head = sha[:7] if isinstance(sha, str) and sha else "?"
        status = doc.get("status")
        if not isinstance(status, str) or not status:
            status = "unknown"
        attempt = doc.get("run_attempt")
        if not isinstance(attempt, int) or isinstance(attempt, bool):
            attempt = None
        return {"head_sha": head, "status": status,
                "conclusion": doc.get("conclusion"),
                "run_attempt": attempt}
    except (OSError, ValueError, subprocess.SubprocessError):
        return dict(unknown)


def apply_run_gate(summary, run_meta):
    """Combine job-level completeness with run-level status in place.

    Job-level `complete` alone is not enough: a run whose jobs all read
    "completed" may still be in_progress at run level, and an unfetched
    or unparsed run (status "unknown") must not compare as complete.
    Only a run-level status of "completed" keeps job-level completeness.
    A re-run snapshot mix is also rejected: when the jobs carry a single
    observed run_attempt and the run metadata carries a different
    attempt, the snapshot mixes attempts and must not compare as
    complete. Returns the same summary dict for convenience.
    """
    if not isinstance(run_meta, dict) or run_meta.get("status") \
            != "completed":
        summary["complete"] = False
        return summary
    observed = summary.get("job_run_attempt")
    expected = run_meta.get("run_attempt")
    if (isinstance(observed, int) and not isinstance(observed, bool)
            and isinstance(expected, int)
            and not isinstance(expected, bool)
            and observed != expected):
        summary["complete"] = False
    return summary


def summarize_jobs(jobs):
    """Aggregate one run's jobs. Never raises; unusable jobs are gaps.

    Coverage rule: non-dict entries are counted as invalid gaps, duplicate
    job ids are indeterminate, and mixed run_attempt values mix re-run
    snapshots. Any of those forces complete=False so partial or
    indeterminate snapshots never compare as complete.
    """
    rows = []
    valid_starts = []
    valid_dones = []
    invalid = 0
    seen_ids = set()
    has_duplicate_ids = False
    job_attempts = set()
    for job in jobs:
        if not isinstance(job, dict):
            invalid += 1
            continue
        job_id = job.get("id")
        try:
            if job_id is not None:
                if job_id in seen_ids:
                    has_duplicate_ids = True
                else:
                    seen_ids.add(job_id)
        except TypeError:
            invalid += 1
            continue
        attempt = job.get("run_attempt")
        if isinstance(attempt, int) and not isinstance(attempt, bool):
            job_attempts.add(attempt)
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
    if invalid > 0 or has_duplicate_ids or len(job_attempts) > 1:
        complete = False
    observed_attempt = next(iter(job_attempts)) \
        if len(job_attempts) == 1 else None
    return {
        "jobs": sorted(rows, key=lambda r: (
            r["duration_s"] is None, -(r["duration_s"] or 0))),
        "jobs_measured": len(measured),
        "jobs_total": len(rows) + invalid,
        "jobs_invalid": invalid,
        "has_duplicate_ids": has_duplicate_ids,
        "job_run_attempt": observed_attempt,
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
        run_meta = fetch_run_meta(run_id, args.repo)
        summary["head_sha"] = run_meta.get("head_sha", "?")
        summary["run_status"] = run_meta.get("status", "unknown")
        summary["run_conclusion"] = run_meta.get("conclusion")
        if run_meta.get("run_attempt") is not None:
            summary["run_attempt"] = run_meta.get("run_attempt")
        apply_run_gate(summary, run_meta)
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
