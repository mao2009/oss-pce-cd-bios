"""CI timing report (measurement only, Issue #895 part of #853/#855).

Reads the per-shard evidence JSON files written by tools/ci_sharding.py
(host, integration-direct, static, real-core shards) and prints a Markdown
timing table plus a machine-readable summary. It never gates: unreadable or
shape-invalid evidence is reported as a MISSING/INVALID row and the tool
still exits 0, so a measurement gap can never RED a Required check. Gaps
are loud in the rendered table instead of silent.

The report separates two numbers the CI history otherwise conflates:
  * sum of shard durations (runner CPU-time proxy for one attempt), and
  * max shard duration (critical-path proxy among the parallel workers).
Runner queue/wait time is NOT in the evidence files and is therefore NOT
claimed here; a future scheduled collector may add it from the API.

Usage:
  python3 tools/ci_perf_report.py EVIDENCE... --out timings.json > summary.md
"""

import argparse
import json
import sys


def _load(path):
    """(status, evidence) with status in ok/missing/invalid. Never raises."""
    try:
        with open(path, encoding="utf-8") as fh:
            evidence = json.load(fh)
    except FileNotFoundError:
        return "MISSING", None
    except (OSError, ValueError) as error:
        return f"INVALID ({type(error).__name__})", None
    if not isinstance(evidence, dict):
        return "INVALID (root is not an object)", None
    return "ok", evidence


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _summarize(path):
    """One row per evidence file. Never raises; degrades to MISSING/INVALID."""
    status, evidence = _load(path)
    row = {"path": path, "status": status}
    if status != "ok":
        row.update({"kind": "-", "shard_id": "-",
                    "duration_s": None, "items": None,
                    "failures": None, "errors": None})
        return row
    kind = evidence.get("kind", "?")
    shard_id = evidence.get("shard_id", "?")
    duration = evidence.get("duration_s")
    failures = evidence.get("failures")
    errors = evidence.get("errors")
    executed = evidence.get("executed")
    planned = evidence.get("planned_units", evidence.get("planned_ids"))
    if isinstance(executed, list):
        items = len(executed)
    elif isinstance(planned, list):
        items = len(planned)
    else:
        items = None
    row.update({
        "kind": kind if isinstance(kind, str) else "?",
        "shard_id": shard_id if isinstance(shard_id, str) else "?",
        "duration_s": duration if _number(duration) else None,
        "items": items,
        "failures": failures if isinstance(failures, int) else None,
        "errors": errors if isinstance(errors, int) else None,
    })
    units = []
    if isinstance(executed, list):
        for entry in executed:
            if not isinstance(entry, dict):
                continue
            name = entry.get("unit", entry.get("id"))
            unit_duration = entry.get("duration_s")
            if name is not None and _number(unit_duration):
                units.append({"unit": str(name),
                              "duration_s": unit_duration,
                              "exit_code": entry.get("exit_code")})
    row["units"] = sorted(units, key=lambda u: u["duration_s"],
                          reverse=True)
    return row


def _format_cell(value):
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.1f}"
    return str(value)


def render(rows):
    """Markdown timing table. Pure function (unit-tested)."""
    lines = ["## CI timing report (measurement only; never gates)",
             "",
             "| evidence | kind | shard | duration_s | items | failures | errors |",
             "|---|---|---|---|---|---|---|"]
    for row in rows:
        lines.append("| " + " | ".join([
            row["path"], str(row["kind"]), str(row["shard_id"]),
            _format_cell(row["duration_s"]), _format_cell(row["items"]),
            _format_cell(row["failures"]), _format_cell(row["errors"]),
        ]) + " |")
    durations = [r["duration_s"] for r in rows
                 if _number(r["duration_s"])]
    lines += ["",
              f"shards with evidence: {len(durations)}/{len(rows)}",
              f"sum of shard durations: {_format_cell(sum(durations)) if durations else 'n/a'} s "
              "(runner CPU-time proxy, one attempt)",
              f"max shard duration: {_format_cell(max(durations)) if durations else 'n/a'} s "
              "(critical-path proxy among parallel workers)",
              ("missing/invalid evidence rows are a measurement gap, never a "
               "test result; a gap row above names the file to re-collect.")]
    missing = [r["path"] for r in rows if r["status"] != "ok"]
    if missing:
        lines.append("measurement gap: " + ", ".join(missing))
    top = sorted((u for r in rows for u in r.get("units", [])),
                 key=lambda u: u["duration_s"], reverse=True)[:5]
    if top:
        lines += ["", "slowest units across shards:"]
        for unit in top:
            lines.append(f"- {unit['unit']}: {_format_cell(unit['duration_s'])} s")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", nargs="+",
                        help="evidence JSON files (ci_sharding.py schema)")
    parser.add_argument("--out", required=True,
                        help="machine-readable summary JSON to write")
    parser.add_argument("--report-generator", default="tools/ci_perf_report.py",
                        help="generator tag recorded in the summary")
    args = parser.parse_args(argv)
    rows = [_summarize(path) for path in args.evidence]
    summary = {
        "generator": args.report_generator,
        "shards": [
            {key: row[key] for key in
             ("path", "status", "kind", "shard_id", "duration_s",
              "items", "failures", "errors")}
            for row in rows
        ],
    }
    durations = [r["duration_s"] for r in rows
                 if _number(r["duration_s"])]
    summary["shards_with_evidence"] = len(durations)
    summary["shards_total"] = len(rows)
    summary["sum_duration_s"] = sum(durations) if durations else None
    summary["max_duration_s"] = max(durations) if durations else None
    # Best-effort write: a failure here is reported AND fails the tool, but
    # callers in CI must still not gate on it (see workflow comment).
    try:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2, sort_keys=True)
            fh.write("\n")
    except OSError as error:
        print(f"ci_perf_report: cannot write {args.out}: {error}",
              file=sys.stderr)
        return 1
    sys.stdout.write(render(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
