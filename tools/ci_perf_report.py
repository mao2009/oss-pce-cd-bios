"""CI timing report (measurement only, Issue #895 part of #853/#855).

Reads the per-shard evidence JSON files written by tools/ci_sharding.py
(host, integration-direct, static, real-core shards) and prints a Markdown
timing table plus a machine-readable summary. It never gates: unreadable or
shape-invalid evidence is reported as a MISSING/INVALID row and the tool
still exits 0, so a measurement gap can never RED a Required check. Gaps
are loud in the rendered table instead of silent.

Measurement methods, chosen by evidence kind (R2-1):
  * shard-wall (host-unittest, integration-unittest, anything else): the
    producer-recorded root duration_s, i.e. the suite wall time on that
    worker. Per-test durations feed the slowest-units pool only.
  * sum-of-units (integration-direct, static): the real producer
    (_run_unit_list) records NO root duration_s, so the row measures the
    sum of the complete, valid per-unit durations. The planned set must
    match executed exactly (no missing, duplicate, or extra unit) and every
    unit duration must be valid; otherwise the row is INVALID. The sum
    covers unit execution only -- never setup, build, artifact
    download/upload, runner queue/wait, or whole-runner CPU time.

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
import math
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


def _valid_duration(value):
    """A usable measurement: a finite, non-negative number."""
    return (_number(value) and math.isfinite(value) and value >= 0)


def _summarize(path):
    """One row per evidence file. Never raises; degrades to MISSING/INVALID."""
    status, evidence = _load(path)
    row = {"path": path, "status": status}
    if status != "ok":
        row.update({"kind": "-", "shard_id": "-", "method": "-",
                    "duration_s": None, "items": None,
                    "failures": None, "errors": None,
                    "units": []})
        return row
    kind = evidence.get("kind")
    shard_id = evidence.get("shard_id")
    if not isinstance(kind, str):
        return _invalid(row, "?", "?", f"bad kind: {kind!r}")
    if not isinstance(shard_id, str):
        shard_id = "?"
    failures = evidence.get("failures")
    errors = evidence.get("errors")
    if not ((failures is None or isinstance(failures, int))
            and (errors is None or isinstance(errors, int))):
        return _invalid(row, kind, shard_id,
                        "failures/errors must be ints")
    failures = failures if isinstance(failures, int) else None
    errors = errors if isinstance(errors, int) else None
    executed = evidence.get("executed")
    planned = evidence.get("planned_units", evidence.get("planned_ids"))
    if isinstance(executed, list):
        items = len(executed)
    elif isinstance(planned, list):
        items = len(planned)
    else:
        items = None
    if kind in ("integration-direct", "static"):
        return _summarize_summed(row, kind, shard_id, failures, errors,
                                 items, executed, planned)
    return _summarize_wall(row, kind, shard_id, failures, errors, items,
                           evidence, executed)


def _invalid(row, kind, shard_id, reason):
    """Degrade one row to a measurement gap. Never raises."""
    row.update({"kind": kind, "shard_id": shard_id, "method": "-",
                "status": f"INVALID ({reason})",
                "duration_s": None, "items": None,
                "failures": None, "errors": None,
                "units": []})
    return row


def _summarize_summed(row, kind, shard_id, failures, errors, items,
                      executed, planned):
    """Measure a direct/static shard as the sum of its unit durations.

    Completeness is the validity condition: planned_units must be a
    non-empty list, every planned unit must appear exactly once in
    executed, nothing else may appear, and every unit duration must be
    valid. A zero may never paper over a missing measurement, and a
    partial sum is never reported as a full-shard measurement.
    """
    if not (isinstance(planned, list) and planned
            and all(isinstance(unit, str) and unit for unit in planned)):
        return _invalid(row, kind, shard_id,
                        "planned_units must be a non-empty string list")
    if not isinstance(executed, list) or not executed:
        return _invalid(row, kind, shard_id, "empty unit set")
    seen = []
    total = 0.0
    units = []
    for entry in executed:
        if not isinstance(entry, dict):
            return _invalid(row, kind, shard_id,
                            f"malformed unit entry: {entry!r}")
        name = entry.get("unit")
        unit_duration = entry.get("duration_s")
        if not isinstance(name, str) or not name:
            return _invalid(row, kind, shard_id,
                            f"unit entry without a unit name: {entry!r}")
        if name not in planned:
            return _invalid(row, kind, shard_id,
                            f"unexpected unit {name!r} (not planned)")
        if name in seen:
            return _invalid(row, kind, shard_id,
                            f"duplicate unit {name!r}")
        if not _valid_duration(unit_duration):
            return _invalid(row, kind, shard_id,
                            f"bad duration_s for unit {name!r}: "
                            f"{unit_duration!r}")
        seen.append(name)
        total += unit_duration
        units.append({"unit": name, "duration_s": unit_duration,
                      "exit_code": entry.get("exit_code")})
    missing = [unit for unit in planned if unit not in seen]
    if missing:
        return _invalid(row, kind, shard_id,
                        f"incomplete unit set, missing: {missing!r}")
    row.update({
        "kind": kind, "shard_id": shard_id, "method": "sum-of-units",
        "duration_s": total, "items": items,
        "failures": failures, "errors": errors,
    })
    row["units"] = sorted(units, key=lambda u: u["duration_s"],
                          reverse=True)
    return row


def _summarize_wall(row, kind, shard_id, failures, errors, items,
                    evidence, executed):
    """Measure other shards by the producer-recorded root duration_s.

    Per-test durations (host/real-core executed records) feed the
    slowest-units pool only; malformed test records are excluded from the
    pool without invalidating the row, whose measurement does not derive
    from them.
    """
    duration = evidence.get("duration_s")
    if not _valid_duration(duration):
        return _invalid(row, kind, shard_id,
                        f"bad duration_s: {duration!r}")
    units = []
    if isinstance(executed, list):
        for entry in executed:
            if not isinstance(entry, dict):
                continue
            name = entry.get("id")
            test_duration = entry.get("duration_s")
            if (isinstance(name, str) and name
                    and _valid_duration(test_duration)):
                units.append({"unit": name, "duration_s": test_duration,
                              "exit_code": None})
    row.update({
        "kind": kind, "shard_id": shard_id, "method": "shard-wall",
        "duration_s": duration, "items": items,
        "failures": failures, "errors": errors,
    })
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
             "| evidence | status | method | kind | shard | duration_s | items | failures | errors |",
             "|---|---|---|---|---|---|---|---|---|"]
    for row in rows:
        lines.append("| " + " | ".join([
            row["path"], str(row["status"]), str(row["method"]),
            str(row["kind"]), str(row["shard_id"]),
            _format_cell(row["duration_s"]), _format_cell(row["items"]),
            _format_cell(row["failures"]), _format_cell(row["errors"]),
        ]) + " |")
    durations = [r["duration_s"] for r in rows
                 if _valid_duration(r["duration_s"])]
    lines += ["",
              f"shards with evidence: {len(durations)}/{len(rows)}",
              f"sum of shard durations: {_format_cell(sum(durations)) if durations else 'n/a'} s "
              "(runner CPU-time proxy, one attempt)",
              f"max shard duration: {_format_cell(max(durations)) if durations else 'n/a'} s "
              "(critical-path proxy among parallel workers)",
              "methods: shard-wall = producer-recorded suite wall time; "
              "sum-of-units = complete per-unit durations only (no setup, "
              "build, artifact transfer, queue/wait, or whole-runner CPU).",
              ("missing/invalid evidence rows are a measurement gap, never a "
               "test result; a gap row above names the file to re-collect.")]
    missing = [r["path"] for r in rows if r["status"] != "ok"]
    if missing:
        lines.append("measurement gap: " + ", ".join(missing))
    top = sorted((u for r in rows for u in r.get("units", [])),
                 key=lambda u: u["duration_s"], reverse=True)[:5]
    if top:
        lines += ["", "slowest units across shards (per-unit and per-test timings):"]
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
             ("path", "status", "method", "kind", "shard_id", "duration_s",
              "items", "failures", "errors")}
            for row in rows
        ],
    }
    durations = [r["duration_s"] for r in rows
                 if _valid_duration(r["duration_s"])]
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
