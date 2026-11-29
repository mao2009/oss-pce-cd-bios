"""Label floor for the dev staging workflow (Issue #895).

Combines the automatic selector level with PR labels. Labels may only
ESCALATE the required verification, never lower it: the effective level is
the maximum of the automatic level and every recognised label floor.
Unknown `ci:*` labels fail closed to L3; conflicting labels resolve to the
highest level. Removing a label recomputes from the automatic level (no
sticky state). `ci:L4` is manual-only opt-in (the existing mul16s sweep),
never a Required substitute, and is honoured only as an explicit label.
"""
import argparse
import json
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "tools"))
from test_staging_select import FULL_L3_SEQUENCE  # noqa: E402  (read-only vocabulary)

LEVELS = ("L0", "L1", "L2", "L3")
LABEL_FLOOR = {
    "ci:L0": "L0",
    "ci:L1": "L1",
    "ci:L2": "L2",
    "ci:L3": "L3",
    "ci:full": "L3",
}
L4_LABEL = "ci:L4"
L4_SWEEP = {"make": "dev-mul16s-sweep"}


def effective_level(auto_level, labels):
    """(level, reasons). Never lowers the automatic level. Never raises."""
    reasons = [f"auto: {auto_level}"]
    labels = [str(label) for label in (labels or [])]
    if auto_level not in LEVELS:
        return "L3", reasons + ["unknown automatic level -> L3 (fail-closed)"], False
    rank = LEVELS.index(auto_level)
    l4 = False
    for label in labels:
        if label == L4_LABEL:
            # Opt-in EXTENSION, never a substitute: the required level is
            # unaffected (it can only stay or escalate below).
            l4 = True
            reasons.append("label ci:L4: manual-only opt-in sweep "
                           "(in addition to the required level)")
        elif label in LABEL_FLOOR:
            floor = LABEL_FLOOR[label]
            reasons.append(f"label {label}: floor {floor}")
            rank = max(rank, LEVELS.index(floor))
        elif label.startswith("ci:"):
            rank = LEVELS.index("L3")
            reasons.append(f"unknown {label}: -> L3 (fail-closed)")
    return LEVELS[rank], reasons, l4


def apply_floor(plan, labels):
    """Return the effective plan dict. The plan itself is never rewritten.

    The returned `commands` are exactly what the executor must run: the
    automatic selection when the effective level equals it, otherwise the
    full local-L3 sequence (escalation never runs a partial set), plus
    the manual-only L4 sweep when explicitly opted in.
    """
    auto = plan.get("level") if isinstance(plan, dict) else None
    level, reasons, l4 = effective_level(auto, labels)
    auto_commands = (plan.get("selected") if isinstance(plan, dict)
                     else None)
    if not isinstance(auto_commands, list):
        auto_commands = []
    if LEVELS.index(level) > LEVELS.index(auto if auto in LEVELS else "L3"):
        commands = [dict(entry) for entry in FULL_L3_SEQUENCE]
        reasons = reasons + ["escalated above auto: running the full "
                             "local-L3 sequence, never a partial set"]
    else:
        commands = [dict(entry) for entry in auto_commands
                    if isinstance(entry, dict)]
    if l4:
        commands = commands + [dict(L4_SWEEP)]
    return {"auto_level": auto, "effective_level": level,
            "labels": [str(label) for label in (labels or [])],
            "reasons": reasons,
            "l4_opt_in": bool(l4),
            "commands": commands}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="selector plan JSON")
    parser.add_argument("--labels", default="",
                        help="comma-separated PR labels")
    parser.add_argument("--labels-json", default=None,
                        help="toJSON(github.event.pull_request.labels): "
                             "[{name}] or null (safe on dispatch)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        with open(args.plan, encoding="utf-8") as fh:
            plan = json.load(fh)
    except (OSError, ValueError) as error:
        print(f"staging floor: cannot read plan: {error}", file=sys.stderr)
        return 1
    labels = [label.strip() for label in args.labels.split(",")
              if label.strip()]
    if args.labels_json is not None:
        try:
            decoded = json.loads(args.labels_json)
        except ValueError as error:
            print(f"staging floor: bad labels json: {error}",
                  file=sys.stderr)
            return 1
        if decoded is None:
            decoded = []
        if not isinstance(decoded, list):
            print("staging floor: labels json is not a list",
                  file=sys.stderr)
            return 1
        for entry in decoded:
            name = entry.get("name") if isinstance(entry, dict) else entry
            if (isinstance(name, str) and name.strip()
                    and name.strip() not in labels):
                labels.append(name.strip())
    result = apply_floor(plan, labels)
    try:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2, sort_keys=True)
            fh.write("\n")
    except OSError as error:
        print(f"staging floor: cannot write {args.out}: {error}",
              file=sys.stderr)
        return 1
    print(f"effective staging level: {result['effective_level']} "
          f"(auto {result['auto_level']}, labels {labels})")
    for reason in result["reasons"]:
        print(f"  - {reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
