"""Label floor for the dev staging workflow (Issue #895).

Combines the automatic selector level with PR labels. Labels may only
ESCALATE the required verification, never lower it: the effective level is
the maximum of the automatic level, every recognised label floor, and the
event-kind/draft-state floor. Unknown `ci:*` labels fail closed to L3;
conflicting labels resolve to the highest level. Removing a label
recomputes from the automatic level (no sticky state). `ci:L4` is
manual-only opt-in (the existing mul16s sweep), never a Required
substitute, and runs only on the explicit `labeled: ci:L4` event itself:
it is honoured in addition to the required level, never re-run on plain
`synchronize` while the label lingers.

Event-kind and draft-state floor (never lowered by labels): a manual
`workflow_dispatch` run is L3; a `ready_for_review` event is L3; any
non-Draft PR event is L3. Only a Draft PR falls back to
max(automatic, label floors). An unreadable event payload, a PR event
with unknown draft state, an unknown automatic level, or a malformed /
empty / missing / bad-entry plan selection all fail closed to the
canonical full-L3 sequence, never to a silent empty command set.

The workflow never interpolates event strings into shell source: labels,
draft state, and the triggering action are read from $GITHUB_EVENT_PATH
as JSON inside this tool, so a label carrying an apostrophe, newline,
quote, or shell metacharacters cannot break or inject into the step.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "tools"))
from test_staging_select import FULL_L3_SEQUENCE  # noqa: E402  (read-only vocabulary)
from ci_staging_commands import is_executable, is_l4_sweep  # noqa: E402  (shared R2-2 contract)
from ci_staging_commands import L4_SWEEP_TARGET  # noqa: E402  (one contract, explicit L4 gate)

LEVELS = ("L0", "L1", "L2", "L3")
LABEL_FLOOR = {
    "ci:L0": "L0",
    "ci:L1": "L1",
    "ci:L2": "L2",
    "ci:L3": "L3",
    "ci:full": "L3",
}
L4_LABEL = "ci:L4"
L4_SWEEP = {"make": L4_SWEEP_TARGET}


def _entry_executable(command):
    """Shared contract with ci_staging_execute._resolve_argv (test-synced).

    Normal L0-L3 validation (L4 gate closed): True iff the executor
    could run this entry without guessing AND without L4 opt-in (see
    ci_staging_commands). The manual-only sweep is NOT executable here,
    so any plan selection containing it fails closed to full L3.
    """
    return is_executable(command)


def read_event(path):
    """Decode a GitHub event payload file as a dict (fail-closed)."""
    with open(path, encoding="utf-8") as fh:
        event = json.load(fh)
    if not isinstance(event, dict):
        raise ValueError(f"event {path} is not a JSON object")
    return event


def event_context(event):
    """(action, draft, labels, event_label) from a decoded payload.

    Never raises on odd shapes: unknown draft state is None (the event
    floor treats it as L3), missing labels are []. Pure function of the
    payload, so hostile label text (quotes, newlines, $(...)) stays data.
    """
    if not isinstance(event, dict):
        event = {}
    action = event.get("action")
    pull = event.get("pull_request")
    draft = pull.get("draft") if isinstance(pull, dict) else None
    if not isinstance(draft, bool):
        draft = None
    raw_labels = pull.get("labels") if isinstance(pull, dict) else None
    labels = []
    if isinstance(raw_labels, list):
        for entry in raw_labels:
            name = entry.get("name") if isinstance(entry, dict) else entry
            if isinstance(name, str) and name.strip():
                labels.append(name.strip())
    trigger = event.get("label")
    event_label = (trigger.get("name") if isinstance(trigger, dict)
                   else None)
    if not isinstance(event_label, str):
        event_label = None
    return action, draft, labels, event_label


def event_floor(event_name, action, draft):
    """Explicit floor from event kind + draft state, or None.

    Manual dispatch is L3 (it carries no labels to narrow it).
    `ready_for_review` is L3 (the HEAD that was L1 as a draft is now
    proposed for merge). Any non-Draft PR event is L3. A PR event with
    unknown draft state fails closed to L3. Only a Draft PR returns None
    (no event floor; the automatic level and label floors decide).
    """
    if event_name == "workflow_dispatch":
        return "L3"
    if event_name == "pull_request":
        if action == "ready_for_review":
            return "L3"
        if draft is not True:
            return "L3"
        return None
    return None


def l4_requested(labels, action, event_label):
    """True iff the manual-only L4 sweep must run (additive, never a level).

    With a known triggering action, only the explicit `labeled: ci:L4`
    event itself opts in: a lingering label does not re-run the sweep on
    plain `synchronize` (or any other action), and removing then re-adding
    the label re-arms exactly one run. Without event context (local use,
    action None), a present label counts as the request.
    """
    if L4_LABEL not in (labels or []):
        return False
    if action is None:
        return True
    return action == "labeled" and event_label == L4_LABEL


def effective_level(auto_level, labels, *, event_name=None, action=None,
                    draft=None, event_label=None):
    """(level, reasons, l4). Never lowers the automatic level. Never raises."""
    reasons = [f"auto: {auto_level}"]
    labels = [str(label) for label in (labels or [])]
    if auto_level not in LEVELS:
        rank = LEVELS.index("L3")
        reasons.append(f"unknown automatic level {auto_level!r} "
                       "-> L3 (fail-closed)")
    else:
        rank = LEVELS.index(auto_level)
    for label in labels:
        if label == L4_LABEL:
            continue  # Opt-in extension, decided below; never a level.
        elif label in LABEL_FLOOR:
            floor = LABEL_FLOOR[label]
            reasons.append(f"label {label}: floor {floor}")
            rank = max(rank, LEVELS.index(floor))
        elif label.startswith("ci:"):
            rank = LEVELS.index("L3")
            reasons.append(f"unknown {label}: -> L3 (fail-closed)")
    floor = event_floor(event_name, action, draft)
    if floor is not None:
        reasons.append(f"event {event_name}"
                       + (f"/{action}" if action else "")
                       + ("" if draft is None
                          else f" (draft={draft})")
                       + f": floor {floor}")
        rank = max(rank, LEVELS.index(floor))
    l4 = l4_requested(labels, action, event_label)
    if l4:
        reasons.append("label ci:L4: manual-only opt-in sweep "
                       "(in addition to the required level)")
    elif L4_LABEL in labels:
        reasons.append(f"ci:L4 present but the triggering event is "
                       f"{action}/{event_label}: sweep skipped "
                       "(manual-only, no re-run)")
    return LEVELS[rank], reasons, l4


def apply_floor(plan, labels, *, event_name=None, action=None, draft=None,
                event_label=None):
    """Return the effective plan dict. The plan itself is never rewritten.

    The returned `commands` are exactly what the executor must run: the
    automatic selection when the effective level equals it and the
    selection is fully executable, otherwise the canonical full local-L3
    sequence (escalation never runs a partial set), plus the manual-only
    L4 sweep when explicitly opted in. Any escalation or fallback that
    runs the full-L3 sequence declares `effective_level` L3 (declared
    level always equals the command set); the pre-fallback floor stays
    visible as `requested_level` for audit. A malformed plan, unknown level,
    empty or missing selection, or any bad (non-executable) entry fails
    closed to the canonical full-L3 sequence, never to a silent empty set
    (which would report GREEN having run nothing).
    """
    auto = plan.get("level") if isinstance(plan, dict) else None
    level, reasons, l4 = effective_level(
        auto, labels, event_name=event_name, action=action, draft=draft,
        event_label=event_label)
    auto_commands = (plan.get("selected") if isinstance(plan, dict)
                     else None)
    usable = (isinstance(auto_commands, list) and len(auto_commands) > 0
              and all(_entry_executable(entry) for entry in auto_commands))
    requested = level
    if auto not in LEVELS or not usable:
        # Fail closed: the declared level must equal the command set, so
        # a fallback to the full-L3 sequence is always declared L3.
        # (R2-1: requested stays visible in requested_level for audit.)
        if auto not in LEVELS:
            reasons = reasons + ["automatic level unusable: canonical "
                                 "full-L3 fallback (fail-closed)"]
        else:
            reasons = reasons + ["plan selection malformed, empty, "
                                 "missing, or holding a bad entry: "
                                 "canonical full-L3 fallback "
                                 "(fail-closed)"]
        level = "L3"
        commands = [dict(entry) for entry in FULL_L3_SEQUENCE]
    elif LEVELS.index(level) > LEVELS.index(auto):
        # R2-1: an escalation above auto cannot reuse auto's subset, and
        # the floor cannot regenerate a genuine L1/L2 set, so the only
        # safe set is the full local-L3 sequence -- declared L3 so the
        # declared level always equals the command set. The pre-fallback
        # floor stays visible as requested_level.
        reasons = reasons + [f"escalated above auto ({auto} -> "
                             f"{requested}): running the full local-L3 "
                             "sequence, never a partial set; declared L3"]
        level = "L3"
        commands = [dict(entry) for entry in FULL_L3_SEQUENCE]
    else:
        commands = [dict(entry) for entry in auto_commands]
    # R3: the L4 sweep is never part of the base set. The usability
    # check above already rejects any selection holding it (L4 gate
    # closed), and the canonical full-L3 sequence holds none, so a
    # sweep here is defensive-only; still, fail closed rather than run
    # a duplicate / non-trailing / malformed L4 entry.
    if any(is_l4_sweep(entry) for entry in commands):
        reasons = reasons + ["unexpected L4 sweep in base command set: "
                             "canonical full-L3 fallback (fail-closed)"]
        level = "L3"
        commands = [dict(entry) for entry in FULL_L3_SEQUENCE]
    if l4:
        # Genuine opt-in: exactly one trailing sweep. The base above
        # holds zero sweeps at this point, so this appends exactly one.
        commands = commands + [dict(L4_SWEEP)]
    return {"auto_level": auto, "requested_level": requested,
            "effective_level": level,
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
                        help="label payload JSON: [{name}] or null "
                             "(safe on dispatch)")
    parser.add_argument("--event-path", default=None,
                        help="GitHub event payload (default "
                             "$GITHUB_EVENT_PATH); labels, draft state, "
                             "and the triggering action are read here, "
                             "never from shell interpolation")
    parser.add_argument("--event-name", default=None,
                        help="GitHub event name (default "
                             "$GITHUB_EVENT_NAME)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        with open(args.plan, encoding="utf-8") as fh:
            plan = json.load(fh)
    except (OSError, ValueError) as error:
        print(f"staging floor: cannot read plan: {error}", file=sys.stderr)
        return 1
    event_path = args.event_path or os.environ.get("GITHUB_EVENT_PATH")
    event_name = args.event_name or os.environ.get("GITHUB_EVENT_NAME")
    action, draft, event_labels, event_label = (None, None, [], None)
    if event_path:
        try:
            event = read_event(event_path)
        except (OSError, ValueError) as error:
            print(f"staging floor: cannot read event: {error}",
                  file=sys.stderr)
            return 1
        action, draft, event_labels, event_label = event_context(event)
    # Without a payload there is no triggering action to gate on
    # (local use: no event floor, legacy L4). With a payload the action
    # below is the real trigger.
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
    for name in event_labels:
        if name not in labels:
            labels.append(name)
    # Without a payload there is no triggering action to gate on: a passed
    # label keeps its legacy meaning (local use only; the workflow always
    # has a payload). With a payload but no action (e.g. dispatch), mark
    # the action known-but-blank so a lingering ci:L4 cannot opt in.
    if event_path and action is None:
        action = ""
    result = apply_floor(plan, labels, event_name=event_name,
                         action=action, draft=draft,
                         event_label=event_label)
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
