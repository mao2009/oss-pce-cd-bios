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
import re
import subprocess
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "tools"))
from test_staging_select import FULL_L3_SEQUENCE  # noqa: E402  (read-only vocabulary)
from ci_staging_commands import is_executable, is_l4_sweep, resolve_argv  # noqa: E402  (shared R2-2 contract)
from ci_staging_commands import L4_SWEEP_TARGET  # noqa: E402  (one contract, explicit L4 gate)
from ci_staging_prep import normalize_bare_scripts, prep_for  # noqa: E402 (render-time prep/normalize)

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


# Canonical advisory L3 set, normalized: the exact argv each of the 8
# mandatory local-L3 make targets renders to (Issue #909, R1). Ledger
# audit basis for the advisory skip: EACH of these 8 targets was audited
# as must-keep content already executed by the Required checks running
# unconditionally on every PR event at the same SHA, so re-running this
# EXACT set in the advisory domain adds no signal. Any SUBSET (e.g. an
# L3 declaration covering only [build, check] -- which the executor's L3
# coverage gate rejects loudly, so skipping it would hide the failure)
# or any EXTRA target (e.g. dev-sweep: unaudited content outside the
# must-keep set) is NOT audit-covered and therefore RUNS. Raw
# ``{"make": target}`` entries and real-selector RENDERED entries
# (``{"make": ..., "argv": [...], "env": {...}}``) normalize through
# the SAME shared resolver the executor uses, so both shapes gate
# identically; only usable passthrough or full-L3-fallback sets can
# ever present the full 8 here (anything else fell back to full L3
# upstream and is untrusted via clean_basis).
CANONICAL_L3_ARGVS = sorted([["make", entry["make"]]
                             for entry in FULL_L3_SEQUENCE])


def _normalized_argvs(commands):
    """Canonical argv list for a command set, or None when unresolvable.

    Every entry must resolve through the shared executor contract
    (resolve_argv, L4 gate closed -- sweeps are excluded upstream); a
    single unresolvable entry makes the whole set non-canonical (RUN).
    Sorted so raw and rendered shapes compare identically.
    """
    argvs = []
    for entry in commands or []:
        argv = resolve_argv(entry)
        if argv is None:
            return None
        argvs.append(argv)
    return sorted(argvs)


def read_event(path):
    """Decode a GitHub event payload file as a dict (fail-closed)."""
    with open(path, encoding="utf-8") as fh:
        event = json.load(fh)
    if not isinstance(event, dict):
        raise ValueError(f"event {path} is not a JSON object")
    return event


def event_context(event):
    """(action, draft, labels, event_label, labels_strict_ok) from payload.

    Never raises on odd shapes: unknown draft state is None (the event
    floor treats it as L3). Strict label check (Issue #910, R5-1): for
    a PR event the `pull_request.labels` value must be a list and every
    entry must be a plain string or a `{name: <str>}` object -- the
    same strictness as the `--labels-json` flag. Blank strings/names
    are benign no-ops (parsed, never appended). Missing, null,
    non-list, or malformed entries (including valid entries mixed with
    malformed ones) set `labels_strict_ok` False: the malformed set is
    never silently coerced to a skippable `[]` (the skip basis requires
    the flag). A payload without a `pull_request` object (local use,
    dispatch) carries no event labels to validate: `labels_strict_ok`
    stays True (unchanged behavior). Pure function of the payload, so
    hostile label text (quotes, newlines, $(...)) stays data.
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
    if not isinstance(pull, dict):
        # No PR payload: nothing to validate (local/dispatch
        # behavior unchanged).
        labels_strict_ok = True
    elif not isinstance(raw_labels, list):
        # Missing / null / non-list PR labels: malformed, never a
        # skippable [] (fail-closed downstream: RUN, never skip).
        labels_strict_ok = False
    else:
        labels_strict_ok = True
        for entry in raw_labels:
            if isinstance(entry, dict):
                name = entry.get("name")
                if not isinstance(name, str):
                    labels_strict_ok = False
                    continue
            elif isinstance(entry, str):
                name = entry
            else:
                labels_strict_ok = False
                continue
            if name.strip():
                labels.append(name.strip())
    trigger = event.get("label")
    event_label = (trigger.get("name") if isinstance(trigger, dict)
                   else None)
    if not isinstance(event_label, str):
        event_label = None
    return action, draft, labels, event_label, labels_strict_ok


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


def is_hex40(value):
    """True iff value is a well-formed 40-hex git SHA (lowercase)."""
    return (isinstance(value, str)
            and re.fullmatch(r"[0-9a-f]{40}", value) is not None)


def merge_identity_ok(checkout_sha, event_head_sha, event_base_sha,
                      *, repo=None):
    """True iff the checkout is the event head merged onto a base descended from the event base.

    Read-only binding (Issue #909, R2; exact-head/ancestor-base Issue
    #910, R6-3): in pull_request CI the plan-job checkout is the merge
    commit, so the plan fingerprint (head/base) alone cannot prove the
    checkout is the merge the event describes -- a stale or forged plan
    could name the right SHAs. This checks the checkout object itself
    via read-only git on its HEADER only (never the message body, so
    `parent <sha>` body lines are forgery, not parents):

    * the checkout is a commit object (`git cat-file -t`);
    * it has EXACTLY two parents with the event head as the SECOND
      parent (GitHub base-then-head merge order, verified);
    * the event base is an ANCESTOR of the FIRST parent
      (`git merge-base --is-ancestor event_base parents[0]`).

    The base side binds to parents[0] -- NOT to the merge commit as
    a whole and NOT via exact first-parent equality. Binding to the
    merge commit would accept an event base reachable only through
    the second (head-side) parent while the first parent is unrelated
    (R7). Exact parents[0] equality would deadlock the skip forever
    because the event base payload lags live main while the merge
    uses the live base. Ancestor-of-first-parent accepts genuine
    lag (base still in the first parent's history) and rejects
    second-parent-only ancestry. Any unreadable object, non-commit
    object, non-merge commit,
    octopus (3+ parents), single-parent commit, order swap, degenerate
    query (`head == base`), malformed SHA, missing git, or git failure
    returns False (fail-closed: RUN, never skip). Never raises.
    """
    if not (is_hex40(checkout_sha) and is_hex40(event_head_sha)
            and is_hex40(event_base_sha)):
        return False
    if event_head_sha == event_base_sha:
        return False
    try:
        type_proc = subprocess.run(
            ["git", "cat-file", "-t", checkout_sha],
            capture_output=True, text=True, timeout=60, cwd=repo)
        if (type_proc.returncode != 0
                or type_proc.stdout.strip() != "commit"):
            return False
        parents_proc = subprocess.run(
            ["git", "show", "-s", "--format=%P", checkout_sha],
            capture_output=True, text=True, timeout=60, cwd=repo)
        if parents_proc.returncode != 0:
            return False
        parents = parents_proc.stdout.strip().split()
        if len(parents) != 2 or parents[1] != event_head_sha:
            return False
        ancestor_proc = subprocess.run(
            ["git", "merge-base", "--is-ancestor", event_base_sha,
             parents[0]],
            capture_output=True, text=True, timeout=60, cwd=repo)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return ancestor_proc.returncode == 0


SKIP_ACTIONS = ("opened", "synchronize", "reopened")

SKIP_BLOCKING_LABELS = ("ci:L3", "ci:full", L4_LABEL)


def decide_skip(*, event_name=None, action=None, draft=None, labels=None,
                plan_readable=True, floor_result=None, sha_consistent=True,
                labels_strict_ok=True):
    """(should_execute, skip_reason) for the advisory execute job.

    Pure function of the triggering event and the floor outcome. The ONLY
    skip is a normal (non-Draft, unlabeled-escalation-free) PR auto event
    resolving to the NORMALIZED CANONICAL full-8 L3 set via the
    non-Draft event floor on a SHA-consistent plan with STRICTLY valid
    event labels (R5-1: a malformed label set never silently coerces to
    a skippable `[]` -- it RUNS with an audit reason) -- raw and rendered
    shapes alike (both normalize through the shared executor resolver). Rationale (structural, no runtime proof needed):
    the Required checks run UNCONDITIONALLY on every PR event, and exactly
    this audited 8 (CANONICAL_L3_ARGVS, each target individually audited
    must-keep) is their strict content-subset in a non-gating domain --
    running it adds no signal, so the execute job may skip (SKIPPED/neutral).
    The reason cites this Required-superset-on-same-SHA basis and never
    claims the change is GREEN, full, or verified (no advisory verdict
    is produced at all). Usability is the gate: only a trustworthy plan
    (clean_basis, i.e. no malformed/unknown/sweep/orphan fallback) whose
    commands all resolve AND normalize to exactly the canonical full 8
    can be skipped; anything untrusted, partial, or extended RUNS so a
    human still sees the failure output.

    Everything else RUNS: mapped L3 SUBSETS (an incomplete L3 is rejected
    loudly by the executor's L3-coverage gate -- skipping it would hide
    that failure) and EXTRA-target sets (unaudited content outside the
    must-keep 8), Draft levels (the subset still adds signal),
    ready_for_review, workflow_dispatch, any labeled event, unknown or
    malformed events (fail-closed L3), lingering-L4 base-only runs,
    unknown `ci:*` labels, malformed plans (fail-closed L3 runs -- an
    untrusted plan cannot establish the subset basis), and any
    SHA mismatch (fail-closed: never skip on a plan built for another
    HEAD).
    """
    result = floor_result if isinstance(floor_result, dict) else {}
    blockers = skip_blockers(
        event_name=event_name, action=action, draft=draft,
        labels=labels, plan_readable=plan_readable,
        floor_result=result, sha_consistent=sha_consistent,
        labels_strict_ok=labels_strict_ok)
    if not blockers:
        safe_action = "".join(
            char for char in str(action)
            if char.isascii() and (char.isalnum() or char in "-_")) or "unknown"
        reason = (
            f"skip: non-Draft PR event '{safe_action}' resolves to the "
            "audited canonical full-8 advisory L3 set, a strict "
            "content-subset of the "
            "Required checks that run unconditionally on the same SHA; "
            "the redundant advisory run is skipped with no verdict "
            "claimed (neither green nor a Required substitute)")
        return False, reason
    return True, None


def skip_blockers(*, event_name=None, action=None, draft=None, labels=None,
                  plan_readable=True, floor_result=None,
                  sha_consistent=True, labels_strict_ok=True):
    """Names of the failed skip conjuncts (empty iff the skip holds).

    Pure function of the same inputs as decide_skip: one stable name
    per failed conjunct, in conjunct order (Issue #910, R6-3). The
    effective plan carries this list as `skip_blockers` so a future
    RUN names its cause in the step summary; an empty list means the
    skip basis holds (decide_skip returns should_execute False).
    Entry-level conjuncts are evaluated only for a non-empty command
    list (mirroring decide_skip's short-circuit order). Never raises.
    """
    result = floor_result if isinstance(floor_result, dict) else {}
    commands = result.get("commands")
    labels = [str(label) for label in (labels or [])]
    blocked_label = any(
        label in SKIP_BLOCKING_LABELS
        or (label.startswith("ci:") and label not in LABEL_FLOOR)
        for label in labels)
    blockers = []
    if event_name != "pull_request":
        blockers.append("event-not-pull-request")
    if action not in SKIP_ACTIONS:
        blockers.append("action-not-skip-action")
    if draft is not False:
        blockers.append("draft-or-unknown")
    if blocked_label:
        blockers.append("blocking-label")
    if not plan_readable:
        blockers.append("plan-unreadable")
    if not sha_consistent:
        blockers.append("sha-inconsistent")
    if labels_strict_ok is not True:
        blockers.append("labels-not-strict")
    if event_floor(event_name, action, draft) != "L3":
        blockers.append("event-floor-not-l3")
    if result.get("clean_basis") is not True:
        blockers.append("basis-not-clean")
    if result.get("l4_opt_in") is not False:
        blockers.append("l4-opt-in")
    if not (isinstance(commands, list) and len(commands) > 0):
        blockers.append("no-commands")
    else:
        if not all(_entry_executable(entry) for entry in commands):
            blockers.append("non-executable-entry")
        if any(is_l4_sweep(entry) for entry in commands):
            blockers.append("l4-sweep-present")
        if _normalized_argvs(commands) != CANONICAL_L3_ARGVS:
            blockers.append("not-canonical-full-8")
    return blockers


def apply_floor(plan, labels, *, event_name=None, action=None, draft=None,
                event_label=None, plan_readable=True, sha_consistent=True,
                labels_strict_ok=True):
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
    (which would report GREEN having run nothing). A malformed event
    label set (`labels_strict_ok` False, Issue #910 R5-1) is recorded in
    `reasons` and in the returned `labels_strict_ok` field and blocks
    the skip basis (RUN with an audit reason, never a silent skip).
    The returned `skip_blockers` names the failed skip conjuncts
    (Issue #910, R6-3; empty iff `should_execute` is False).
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
    # clean_basis: the outcome rests on a trustworthy plan and the
    # non-Draft/label floors only -- never on a malformed-plan or
    # sweep-in-base fallback. Only a clean full-L3-via-event-floor
    # outcome can establish the advisory skip basis (see decide_skip).
    clean_basis = True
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
        # A fallback plan is untrusted: it cannot establish the subset
        # basis, so it never skips (decide_skip requires clean_basis).
        clean_basis = False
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
        clean_basis = False
    if clean_basis:
        # Render-time bare-script normalization (Issue #909, wave 4):
        # drop bare dupes co-covered by a selected make target, render
        # a known-but-uncovered script through its covering target, and
        # fall back to full L3 on an orphan no target is known to run.
        # Full-L3 fallbacks above hold no scripts (no-op here).
        commands, orphan_found = normalize_bare_scripts(commands)
        if orphan_found:
            reasons = reasons + ["bare script entry with no known "
                                 "covering make target: canonical full-L3 "
                                 "fallback (fail-closed)"]
            level = "L3"
            commands = [dict(entry) for entry in FULL_L3_SEQUENCE]
            clean_basis = False
    if l4:
        # Genuine opt-in: exactly one trailing sweep. The base above
        # holds zero sweeps at this point, so this appends exactly one.
        commands = commands + [dict(L4_SWEEP)]
    if not labels_strict_ok:
        # R5-1: the event label set failed strict validation (missing,
        # non-list, or a malformed entry) -- the valid entries above
        # still set the level, but the skip basis is refused: RUN with
        # this audit reason, never a silent skip on a misread set.
        reasons = reasons + ["event labels malformed (missing, "
                             "non-list, or a non-string/non-object "
                             "entry): fail-closed RUN, never skip"]
    should_execute, skip_reason = decide_skip(
        event_name=event_name, action=action, draft=draft,
        labels=labels, plan_readable=plan_readable,
        floor_result={"clean_basis": clean_basis,
                      "effective_level": level,
                      "requested_level": requested,
                      "l4_opt_in": bool(l4),
                      "commands": commands},
        sha_consistent=sha_consistent,
        labels_strict_ok=labels_strict_ok)
    # R6-3 RUN-reason diagnostics: the failed skip conjunct names
    # travel in the effective plan (empty on SKIP) and are printed
    # with the RUN summary, so a future RUN names its cause.
    blockers = [] if not should_execute else skip_blockers(
        event_name=event_name, action=action, draft=draft,
        labels=labels, plan_readable=plan_readable,
        floor_result={"clean_basis": clean_basis,
                      "effective_level": level,
                      "requested_level": requested,
                      "l4_opt_in": bool(l4),
                      "commands": commands},
        sha_consistent=sha_consistent,
        labels_strict_ok=labels_strict_ok)
    # Safe: pass-through entries are all executor-resolvable (the
    # usability check above) and every resolvable shape has a prep row;
    # fallback sets are make-only (unknown deps provision the full set,
    # never raise). Malformed shapes never reach here.
    prep = prep_for(commands)
    return {"auto_level": auto, "requested_level": requested,
            "effective_level": level,
            "labels": [str(label) for label in (labels or [])],
            "reasons": reasons,
            "l4_opt_in": bool(l4),
            "commands": commands,
            "clean_basis": clean_basis,
            "labels_strict_ok": bool(labels_strict_ok),
            "should_execute": should_execute,
            "skip_reason": skip_reason,
            "skip_blockers": blockers,
            "prep": prep}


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
    parser.add_argument("--head-sha", default=None,
                        help="checkout SHA the plan was produced from "
                             "(workflow passes `git rev-parse HEAD` of the "
                             "plan-job checkout); must equal the plan's "
                             "recorded fingerprint head -- a mismatch is "
                             "SHA-inconsistent (fail-closed: run, never "
                             "skip on a plan built for another HEAD)")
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
    action, draft, event_labels, event_label, labels_strict_ok = (
        None, None, [], None, True)
    event_head_sha = None
    event_base_sha = None
    if event_path:
        try:
            event = read_event(event_path)
        except (OSError, ValueError) as error:
            print(f"staging floor: cannot read event: {error}",
                  file=sys.stderr)
            return 1
        action, draft, event_labels, event_label, labels_strict_ok = (
            event_context(event))
        pull = event.get("pull_request")
        head = pull.get("head") if isinstance(pull, dict) else None
        head_sha = head.get("sha") if isinstance(head, dict) else None
        if isinstance(head_sha, str) and head_sha:
            event_head_sha = head_sha
        base = pull.get("base") if isinstance(pull, dict) else None
        base_sha = base.get("sha") if isinstance(base, dict) else None
        if isinstance(base_sha, str) and base_sha:
            event_base_sha = base_sha
        else:
            event_base_sha = None
    # SHA consistency for the skip basis (Issue #909, R2). Local use --
    # no event payload at all -- has no cross-job handoff to mismatch
    # (unchanged: consistent). A non-PR payload (e.g. dispatch) carries
    # no PR head/base to bind, so it is likewise consistent (it never
    # skips anyway: the event floor and decide_skip only skip PR autos).
    # A PR event, by contrast, MUST present a complete well-formed
    # binding, or the run is SHA-inconsistent (fail-closed, never skips):
    # well-formed 40-hex event head AND base SHAs, a plan fingerprint
    # whose head equals the checkout the plan was built from (--head-sha:
    # workflow passes `git rev-parse HEAD` of the plan-job checkout, a
    # fixed hex string, never event text) and whose base equals the
    # event base, PLUS merge identity: the checkout object itself must
    # be the event head merged onto a base descended from the event
    # base (exact head second-parent plus base ancestry -- Issue #910,
    # R6-3: the event base payload lags live main, so exact
    # first-parent equality would deadlock the skip; read-only git on
    # the plan-job checkout; git unavailable or any mismatch refuses). In pull_request CI the checkout is the merge
    # commit while event head.sha is the PR head, so comparing against
    # the event head alone can never match; the plan fingerprint (built
    # by the selector on the same checkout) plus the merge binding is
    # the anchor. Missing/unknown/manual/non-hex plan SHAs, missing
    # event SHAs, any mismatch, a missing flag, or a failed merge check
    # is SHA-inconsistent and runs.
    head_sha = args.head_sha or None
    plan_fp = plan.get("fingerprint") if isinstance(plan, dict) else None
    plan_head = (plan_fp.get("head")
                 if isinstance(plan_fp, dict) else None)
    plan_base = (plan_fp.get("base")
                 if isinstance(plan_fp, dict) else None)
    is_pr_event = (event_path is not None
                   and event_name == "pull_request")
    if not is_pr_event:
        sha_consistent = True
    else:
        sha_consistent = bool(
            is_hex40(event_head_sha)
            and is_hex40(event_base_sha)
            and is_hex40(plan_head)
            and is_hex40(plan_base)
            and plan_head == head_sha
            and plan_base == event_base_sha
            and merge_identity_ok(head_sha, event_head_sha,
                                  event_base_sha))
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
            # Strict labels (Issue #909, R2): a label item is either a
            # plain string or a {name: str} object. Anything else
            # (non-dict-non-str items, non-str names -- including a
            # missing name) is malformed input, never silently dropped:
            # exit 1 (fail-closed) rather than risk skipping on a
            # misread label set. Blank strings are benign no-ops.
            if isinstance(entry, dict):
                name = entry.get("name")
                if not isinstance(name, str):
                    print("staging floor: labels json entry has "
                          "a non-string name", file=sys.stderr)
                    return 1
            elif isinstance(entry, str):
                name = entry
            else:
                print("staging floor: labels json entry is neither "
                      "an object nor a string", file=sys.stderr)
                return 1
            if name.strip() and name.strip() not in labels:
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
    # The plan file parsed above, so it is readable; a malformed
    # CONTENT still runs (clean_basis=False, never skips). A malformed
    # event label set likewise runs (labels_strict_ok=False, never
    # skips -- the conservative RUN outcome; only --labels-json
    # malformation exits 1 above).
    result = apply_floor(plan, labels, event_name=event_name,
                         action=action, draft=draft,
                         event_label=event_label,
                         plan_readable=True,
                         sha_consistent=sha_consistent,
                         labels_strict_ok=labels_strict_ok)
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
    if result["should_execute"]:
        print("advisory execute: RUN (no skip basis)")
        print("skip blockers: " + ", ".join(result["skip_blockers"]))
    else:
        print("advisory execute: SKIP: " + str(result["skip_reason"]))
    prep = result["prep"]
    build_need = "yes" if prep["build"] else "no"
    dev_need = "yes" if prep["dev_rom"] else "no"
    print("fixture prep: setup=yes, build=" + build_need
          + ", dev-rom=" + dev_need)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
