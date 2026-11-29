"""Structural API-path comparator for black-box baselines (synthetic-only).

Pure logic, no emulator, no media. Inputs must already be sanitized structural
summaries. All input boundaries are validated fail-closed:

- any forbidden key (paths, titles, hashes, dumps, disassembly, raw traces)
  anywhere in the record -> CONTAMINATION, no output;
- any unknown key, wrong type, out-of-range value, contradictory record or
  oversized log -> CORRUPT, no output;
- condition mismatch for the requested comparison mode -> CONDITION_MISMATCH.

Comparison modes (B1):

- SAME_BIOS_REPRODUCIBILITY: every condition field must be identical.
  Used for repeat runs of one BIOS build (reproducibility gate).
- CROSS_BIOS_COMPARISON: bios_variant MUST differ; every other condition
  field must be identical. Genuine media identifiers are never valid
  condition values: scenario/core_pin/initial_state/inputs are abstract
  labels matching ^[A-Za-z0-9_.-]{1,64}$ and hash-shaped strings are refused.

Scope (B4): MATCH means path-only agreement of (slot, kind) sequences.
regs/mpr/section are validated but NOT compared. A path MATCH is never
reported as ABI equivalence; contract comparison is out of scope
(UNVERIFIED) and stated as such in every result's "scope" field.

Completion (B2) is tracked independently of structural agreement: a run that
ended by timeout/budget/truncation, left entries unreturned, or shows orphan
or crossed returns is never a successful observation, even when two such runs
agree structurally. STABLE additionally requires every run terminal to be
COMPLETE. An intentionally cut observation is a valid PARTIAL record, never
a COMPLETE success.

Alignment (B4): one exact minimal edit script via LCS dynamic programming
on (slot, kind) signatures (no general-purpose diff library, no difflib).
Complexity O(n*m) time and O(n*m) bytes for the backtrack table, capped by
MAX_ALIGN_CELLS signature comparisons; logs over MAX_EVENTS are refused.
Exact fast paths that preserve optimality without DP: identical logs,
maximal common prefix/suffix stripping, pure head/middle/tail insert/delete
(one middle empty), and a bounded pure-reorder summary (ORDER_SWAP, both
middles non-empty with equal multisets and combined length <= 8). Beyond the
cap with both middles non-empty the comparison is safe-capped: it never
reports MATCH (ALIGNMENT_CAPPED marker, minimality not established, must not
be used for cause determination). Repeats may admit several equally minimal
scripts: tie-breaking is deterministic (equal signatures preferred;
deletions before insertions) and the result is one minimal script,
non-canonical under repeats; pure count differences of one repeated
signature get a REPEAT_COUNT summary. Paths that only share noise are still
aligned (never INCOMPARABLE-by-choice); genuinely incomparable inputs
(condition mismatch, corrupt records) are refused, and capped comparisons
never report success.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

KINDS = frozenset({"entry", "return", "tailcall", "irq", "cd", "timeout"})

ALLOWED_RECORD_KEYS = frozenset({"condition", "events", "terminal"})
ALLOWED_EVENT_KEYS = frozenset({"seq", "slot", "kind", "regs", "mpr", "section"})
ALLOWED_REGS_KEYS = frozenset({"a", "x", "y", "p", "sp"})
FORBIDDEN_KEYS = frozenset({
    "path", "cue", "bin", "iso", "title", "hash", "sha", "sha256",
    "dump", "bytes", "hex", "disasm", "asm", "trace_raw", "trace",
    "media", "disc", "disk", "game", "save", "asset", "audio", "sector",
})

CONDITION_KEYS = frozenset({
    "bios_variant", "scenario", "core_pin", "budget_steps",
    "initial_state", "inputs", "section", "method_version",
})
IDENTIFIER_KEYS = frozenset({
    "bios_variant", "scenario", "core_pin", "initial_state", "inputs", "method_version",
})
TERMINALS = frozenset({"COMPLETE", "TIMEOUT", "BUDGET", "TRUNCATED", "EMPTY"})

SECTIONS = ("P0", "P1", "P2", "P3", "P4", "P5")

MODES = ("SAME_BIOS_REPRODUCIBILITY", "CROSS_BIOS_COMPARISON")

MAX_EVENTS = 100000

# Exact LCS DP budget: maximum signature comparisons (len(mid_a) * len(mid_b))
# for which the full backtrack table is built. Larger middles use exact
# prefix/suffix handling plus a safe ALIGNMENT_CAPPED marker (never MATCH).
MAX_ALIGN_CELLS = 1000000

ALIGNMENT_EXACT = "exact-minimal-edit (LCS DP, non-canonical under repeats)"
ALIGNMENT_CAPPED = (
    "capped (minimality NOT established; "
    "do not use for cause determination)"
)

_IDENTIFIER_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
_HEX_RE = re.compile(r"[0-9a-fA-F]+\Z")


def _no_dup_object(pairs) -> dict:
    """object_pairs_hook that refuses JSON duplicate keys fail-closed."""
    obj: dict = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate key")
        obj[key] = value
    return obj


def loads_strict(text: str):
    """Parse JSON refusing duplicate object keys at any nesting level."""
    return json.loads(text, object_pairs_hook=_no_dup_object)

SCOPE_NOTE = (
    "path-only: (slot, kind) sequences. regs/mpr/section are validated, "
    "not compared. A path MATCH is not ABI equivalence; contract "
    "comparison is not performed (UNVERIFIED)."
)


class Refusal(Exception):
    """Fail-closed refusal: comparison not performed."""

    def __init__(self, verdict: str):
        super().__init__(verdict)
        self.verdict = verdict
        self.detail = ""


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _scan_forbidden(obj) -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in FORBIDDEN_KEYS:
                raise Refusal("CONTAMINATION")
            _scan_forbidden(value)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            _scan_forbidden(value)


def _check_identifier(name: str, value) -> None:
    if not isinstance(value, str) or not _IDENTIFIER_RE.match(value):
        raise Refusal("CORRUPT")
    if len(value) in (32, 40, 64) and _HEX_RE.match(value):
        # Hash-shaped strings are never valid abstract labels.
        raise Refusal("CORRUPT")


def check_condition(cond) -> dict:
    """Validate one condition envelope. Returns it unchanged."""
    if not isinstance(cond, dict) or set(cond) != CONDITION_KEYS:
        raise Refusal("CORRUPT")
    for key in IDENTIFIER_KEYS:
        _check_identifier(key, cond[key])
    if cond["section"] not in SECTIONS:
        raise Refusal("CORRUPT")
    if not _is_int(cond["budget_steps"]) or cond["budget_steps"] <= 0:
        raise Refusal("CORRUPT")
    return cond


def check_mode(base_cond: dict, obs_cond: dict, mode: str) -> None:
    if mode not in MODES:
        raise Refusal("CORRUPT")
    if mode == "SAME_BIOS_REPRODUCIBILITY":
        if base_cond != obs_cond:
            raise Refusal("CONDITION_MISMATCH")
    else:  # CROSS_BIOS_COMPARISON
        if base_cond["bios_variant"] == obs_cond["bios_variant"]:
            raise Refusal("CONDITION_MISMATCH")
        for key in CONDITION_KEYS - {"bios_variant"}:
            if base_cond[key] != obs_cond[key]:
                raise Refusal("CONDITION_MISMATCH")


def _check_regs(regs) -> None:
    if not isinstance(regs, dict) or not regs or set(regs) - ALLOWED_REGS_KEYS:
        raise Refusal("CORRUPT")
    for value in regs.values():
        if not _is_int(value) or not 0 <= value <= 255:
            raise Refusal("CORRUPT")


def _check_mpr(mpr) -> None:
    if not isinstance(mpr, list) or len(mpr) != 8:
        raise Refusal("CORRUPT")
    for value in mpr:
        if not _is_int(value) or not 0 <= value <= 255:
            raise Refusal("CORRUPT")


def normalize(events) -> list[dict]:
    """Validate and canonicalize one event list. Raises Refusal on CORRUPT/CONTAMINATION."""
    if not isinstance(events, list):
        raise Refusal("CORRUPT")
    if len(events) > MAX_EVENTS:
        raise Refusal("CORRUPT")
    if len(events) == 0:
        return []
    _scan_forbidden(events)
    for i, ev in enumerate(events):
        if not isinstance(ev, dict):
            raise Refusal("CORRUPT")
        if set(ev) - ALLOWED_EVENT_KEYS or "seq" not in ev or "slot" not in ev or "kind" not in ev:
            raise Refusal("CORRUPT")
        if not _is_int(ev["seq"]) or ev["seq"] < 0:
            raise Refusal("CORRUPT")
        if not _is_int(ev["slot"]) or not 0 <= ev["slot"] <= 80:
            raise Refusal("CORRUPT")
        if not isinstance(ev.get("kind"), str) or ev["kind"] not in KINDS:
            raise Refusal("CORRUPT")
        if "regs" in ev:
            _check_regs(ev["regs"])
        if "mpr" in ev:
            _check_mpr(ev["mpr"])
        if "section" in ev and (not isinstance(ev["section"], str) or ev["section"] not in SECTIONS):
            raise Refusal("CORRUPT")
    seqs = [ev["seq"] for ev in events]
    if len(set(seqs)) != len(seqs):
        raise Refusal("CORRUPT")
    ordered = sorted(events, key=lambda e: e["seq"])
    if [e["seq"] for e in ordered] != list(range(len(ordered))):
        raise Refusal("CORRUPT")
    for k, ev in enumerate(ordered):
        if ev["kind"] == "timeout" and k != len(ordered) - 1:
            # Events after the terminal timeout contradict the log itself.
            raise Refusal("CORRUPT")
    return [{"seq": e["seq"], "slot": e["slot"], "kind": e["kind"]} for e in ordered]


def completion(events: list[dict]) -> dict:
    """Call-balance analysis of one normalized run.

    tailcall model: a tail call transfers control out of the current call, so
    it closes the innermost open entry (when any) and opens its own entry.
    A return naming a slot with no open entry is ORPHAN_RETURN; a return
    naming a slot while a different slot's entry is innermost is
    CROSSED_RETURN (the stack is left unchanged for further analysis).
    irq/cd interleave does not affect the balance.
    """
    stack: list[tuple[int, int]] = []
    orphans: list[int] = []
    crossed: list[int] = []
    max_depth = 0
    timeout = False
    irq = False
    for ev in events:
        kind = ev["kind"]
        if kind == "entry":
            stack.append((ev["slot"], ev["seq"]))
            max_depth = max(max_depth, len(stack))
        elif kind == "tailcall":
            if stack:
                stack.pop()
            stack.append((ev["slot"], ev["seq"]))
            max_depth = max(max_depth, len(stack))
        elif kind == "return":
            if not stack:
                orphans.append(ev["seq"])
            elif stack[-1][0] == ev["slot"]:
                stack.pop()
            else:
                crossed.append(ev["seq"])
        elif kind == "irq":
            irq = True
        elif kind == "timeout":
            timeout = True
    if timeout:
        state = "TIMEOUT"
    elif orphans:
        state = "ORPHAN_RETURN"
    elif crossed:
        state = "CROSSED_RETURN"
    elif stack:
        state = "INCOMPLETE"
    else:
        state = "COMPLETE"
    return {
        "state": state,
        "open": [{"slot": s, "seq": q} for s, q in stack],
        "orphan_seqs": orphans,
        "crossed_seqs": crossed,
        "max_depth": max_depth,
        "irq": irq,
        "timeout": timeout,
        "events": len(events),
    }


def _check_section_consistency(raw_events, cond_section: str, terminal: str) -> None:
    """Refuse a COMPLETE record whose event sections contradict the condition.

    Section labels are validated in normalize() but dropped from the
    canonical event (path comparison is section-blind by design). The
    consistency decision must therefore run on the raw events before they
    are stripped: any explicit event section differing from the declared
    condition section means the observation crossed a section boundary, so
    the run is at best a TRUNCATED partial observation and COMPLETE is a
    contradictory upgrade (CORRUPT). Non-COMPLETE terminals keep the
    existing partial-observation contract and are not refused here.
    """
    if terminal != "COMPLETE":
        return
    if not isinstance(raw_events, list):
        return
    for ev in raw_events:
        if isinstance(ev, dict) and "section" in ev:
            if ev["section"] != cond_section:
                raise Refusal("CORRUPT")


def validate_record(record) -> dict:
    """Validate a full {condition, events, terminal} record. Returns canonical form."""
    if not isinstance(record, dict):
        raise Refusal("CORRUPT")
    _scan_forbidden(record)
    if set(record) != ALLOWED_RECORD_KEYS:
        raise Refusal("CORRUPT")
    cond = check_condition(record["condition"])
    terminal = record["terminal"]
    if not isinstance(terminal, str) or terminal not in TERMINALS:
        raise Refusal("CORRUPT")
    _check_section_consistency(record.get("events"), cond["section"], record["terminal"])
    events = normalize(record["events"])
    terminal = record["terminal"]
    if terminal == "EMPTY" and events:
        raise Refusal("CORRUPT")
    if not events and terminal != "EMPTY":
        raise Refusal("CORRUPT")
    comp = completion(events)
    if terminal == "COMPLETE" and (comp["state"] != "COMPLETE" or comp["timeout"]):
        raise Refusal("CORRUPT")
    if terminal == "TIMEOUT" and not comp["timeout"]:
        raise Refusal("CORRUPT")
    if comp["timeout"] and terminal in ("BUDGET", "TRUNCATED"):
        # A timeout marker belongs to a TIMEOUT termination only; accepting
        # it under BUDGET/TRUNCATED would contradict the declared stop reason.
        raise Refusal("CORRUPT")
    return {"condition": cond, "events": events, "terminal": terminal, "completion": comp}


def _signatures(events: list[dict]) -> list[tuple[int, str]]:
    return [(e["slot"], e["kind"]) for e in events]


def _strip_affixes(a: list, b: list) -> tuple[int, int]:
    """Maximal common prefix/suffix lengths. Stripping them preserves an
    optimal LCS (any optimal alignment can be extended to align the common
    prefix and suffix event-for-event)."""
    prefix = 0
    while prefix < len(a) and prefix < len(b) and a[prefix] == b[prefix]:
        prefix += 1
    suffix = 0
    while (suffix < len(a) - prefix and suffix < len(b) - prefix
           and a[len(a) - 1 - suffix] == b[len(b) - 1 - suffix]):
        suffix += 1
    return prefix, suffix


def _maybe_add_repeat(diffs: list[dict]) -> None:
    """Append a REPEAT_COUNT summary for pure count differences of one
    repeated signature. Presentation only; does not change minimality."""
    if diffs and all(d["class"] in ("MISSING_EVENT", "EXTRA_EVENT") for d in diffs):
        sigs = {(d["slot"], d["kind"]) for d in diffs}
        if len(sigs) == 1:
            slot, kind = next(iter(sigs))
            missing = sum(1 for d in diffs if d["class"] == "MISSING_EVENT")
            extra = sum(1 for d in diffs if d["class"] == "EXTRA_EVENT")
            diffs.append({"class": "REPEAT_COUNT", "slot": slot, "kind": kind,
                          "missing": missing, "extra": extra})


def _lcs_ops(a: list, b: list) -> list[tuple]:
    """Exact LCS primitive ops for signature lists a/b.

    Returns ops in order: ("equal", i, j), ("delete", i, None),
    ("insert", None, j) with indices relative to a/b. Lengths table uses
    two O(n) rows; backtrack decisions use one byte per cell. Tie-breaking
    is deterministic: equal signatures are always aligned (optimal for LCS),
    otherwise deletions are preferred over insertions when both preserve the
    optimal length. The result is one minimal script; under repeats other
    equally minimal scripts may exist (non-canonical).
    """
    m, n = len(a), len(b)
    prev = [0] * (n + 1)
    table: list[bytearray] = []
    for i in range(1, m + 1):
        cur = [0] * (n + 1)
        row = bytearray(n + 1)
        ai = a[i - 1]
        for j in range(1, n + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                row[j] = 0  # diag (match)
            elif prev[j] >= cur[j - 1]:
                cur[j] = prev[j]
                row[j] = 1  # up (delete from a)
            else:
                cur[j] = cur[j - 1]
                row[j] = 2  # left (insert from b)
        table.append(row)
        prev = cur
    ops: list[tuple] = []
    i, j = m, n
    while i > 0 and j > 0:
        if a[i - 1] == b[j - 1]:
            ops.append(("equal", i - 1, j - 1))
            i -= 1
            j -= 1
        elif table[i - 1][j] == 1:
            ops.append(("delete", i - 1, None))
            i -= 1
        else:
            ops.append(("insert", None, j - 1))
            j -= 1
    while i > 0:
        ops.append(("delete", i - 1, None))
        i -= 1
    while j > 0:
        ops.append(("insert", None, j - 1))
        j -= 1
    ops.reverse()
    return ops


def _ops_to_diffs(base_mid: list[dict], obs_mid: list[dict],
                  ops: list[tuple]) -> list[dict]:
    """Present exact primitive ops as cause classes.

    Consecutive non-equal ops between two equals form one block with D
    deletes and I inserts. The first min(D, I) pairs share one position:
    same kind -> one SLOT_MISMATCH (paired 1 delete + 1 insert, not a
    reduced-cost claim), different kinds -> one MISSING_EVENT plus one
    EXTRA_EVENT. Leftovers are MISSING/EXTRA. This preserves the maximal
    number of equals from the LCS; only presentation is paired."""
    diffs: list[dict] = []
    k = 0
    while k < len(ops):
        if ops[k][0] == "equal":
            k += 1
            continue
        dels: list[int] = []
        inss: list[int] = []
        while k < len(ops) and ops[k][0] != "equal":
            if ops[k][0] == "delete":
                dels.append(ops[k][1])
            else:
                inss.append(ops[k][2])
            k += 1
        paired = min(len(dels), len(inss))
        for t in range(paired):
            be = base_mid[dels[t]]
            oe = obs_mid[inss[t]]
            if be["kind"] == oe["kind"]:
                diffs.append({"class": "SLOT_MISMATCH", "seq_base": be["seq"],
                              "seq_obs": oe["seq"], "kind": be["kind"],
                              "slot_base": be["slot"], "slot_obs": oe["slot"]})
            else:
                diffs.append({"class": "MISSING_EVENT", "seq_base": be["seq"],
                              "slot": be["slot"], "kind": be["kind"]})
                diffs.append({"class": "EXTRA_EVENT", "seq_obs": oe["seq"],
                              "slot": oe["slot"], "kind": oe["kind"]})
        for idx in dels[paired:]:
            be = base_mid[idx]
            diffs.append({"class": "MISSING_EVENT", "seq_base": be["seq"],
                          "slot": be["slot"], "kind": be["kind"]})
        for idx in inss[paired:]:
            oe = obs_mid[idx]
            diffs.append({"class": "EXTRA_EVENT", "seq_obs": oe["seq"],
                          "slot": oe["slot"], "kind": oe["kind"]})
    return diffs


def _alignment_label(diffs: list[dict]) -> str:
    for d in diffs:
        if d.get("class") == "ALIGNMENT_CAPPED":
            return ALIGNMENT_CAPPED
    return ALIGNMENT_EXACT


def _align(base: list[dict], obs: list[dict]) -> list[dict]:
    """Exact minimal edit script between signature sequences.

    One minimal script via LCS DP with documented cap MAX_ALIGN_CELLS.
    Non-canonical under repeats (deterministic tie-break; do not infer a
    unique cause from an ambiguous alignment). Beyond the cap with both
    middles non-empty, returns a single ALIGNMENT_CAPPED marker (never an
    empty/MATCH result)."""
    a = _signatures(base)
    b = _signatures(obs)
    if a == b:
        return []
    # Exact fast path: maximal common prefix/suffix (optimality-preserving).
    prefix, suffix = _strip_affixes(a, b)
    if suffix:
        base_mid = base[prefix:len(base) - suffix]
        obs_mid = obs[prefix:len(obs) - suffix]
        mid_a = a[prefix:len(a) - suffix]
        mid_b = b[prefix:len(b) - suffix]
    else:
        base_mid = base[prefix:]
        obs_mid = obs[prefix:]
        mid_a = a[prefix:]
        mid_b = b[prefix:]
    # Exact fast path: pure head/middle/tail insert/delete (LCS of the
    # middle is 0 when one side is empty after maximal stripping).
    if not mid_a:
        diffs = [{"class": "EXTRA_EVENT", "seq_obs": e["seq"],
                  "slot": e["slot"], "kind": e["kind"]} for e in obs_mid]
        _maybe_add_repeat(diffs)
        return diffs
    if not mid_b:
        diffs = [{"class": "MISSING_EVENT", "seq_base": e["seq"],
                  "slot": e["slot"], "kind": e["kind"]} for e in base_mid]
        _maybe_add_repeat(diffs)
        return diffs
    # Bounded pure-reorder presentation summary (not an edit-cost claim:
    # a single ORDER_SWAP stands in for 2*(len-LCS) positional edits and is
    # excluded from edit-cost accounting). Multiset equality means no net loss or
    # gain, so reporting ORDER_SWAP cannot misclassify a shared event as
    # missing/extra; the prefix/suffix above are already exact. Larger or
    # partial reorderings fall through to the explicit minimal script.
    if sorted(mid_a) == sorted(mid_b) and len(mid_a) + len(mid_b) <= 8:
        return [{"class": "ORDER_SWAP",
                 "seqs_base": [e["seq"] for e in base_mid],
                 "seqs_obs": [e["seq"] for e in obs_mid],
                 "slots": sorted({e["slot"] for e in base_mid} | {e["slot"] for e in obs_mid})}]
    cells = len(mid_a) * len(mid_b)
    if cells > MAX_ALIGN_CELLS:
        return [{"class": "ALIGNMENT_CAPPED",
                 "events_base": len(base), "events_obs": len(obs),
                 "prefix": prefix, "suffix": suffix,
                 "cells": cells, "cap": MAX_ALIGN_CELLS,
                 "note": ("exact LCS DP skipped: %d cells exceed cap %d; "
                            "minimality not established; do not use for "
                            "cause determination" % (cells, MAX_ALIGN_CELLS))}]
    ops = _lcs_ops(mid_a, mid_b)
    diffs = _ops_to_diffs(base_mid, obs_mid, ops)
    _maybe_add_repeat(diffs)
    return diffs


def _public_completion(comp: dict) -> dict:
    return {
        "state": comp["state"],
        "open": comp["open"],
        "orphan_seqs": comp["orphan_seqs"],
        "crossed_seqs": comp["crossed_seqs"],
        "max_depth": comp["max_depth"],
        "irq": comp["irq"],
        "timeout": comp["timeout"],
        "events": comp["events"],
    }


def _terminal_verdict(term_a: str, term_b: str) -> str | None:
    """Non-COMPLETE terminal verdict by precedence. None when both COMPLETE."""
    order = ["EMPTY", "TIMEOUT", "BUDGET", "PARTIAL", "ANOMALY"]
    states = set()
    for term in (term_a, term_b):
        if term == "EMPTY":
            states.add("EMPTY")
        elif term == "TIMEOUT":
            states.add("TIMEOUT")
        elif term == "BUDGET":
            states.add("BUDGET")
        elif term == "TRUNCATED":
            states.add("PARTIAL")
    for state in order:
        if state in states:
            return state
    return None


def compare(base_record, obs_record, mode: str = "SAME_BIOS_REPRODUCIBILITY") -> dict:
    """Compare two validated run records. Never reports success for partial runs."""
    base = validate_record(base_record)
    obs = validate_record(obs_record)
    check_mode(base["condition"], obs["condition"], mode)
    result_base = {"terminal": base["terminal"], "completion": _public_completion(base["completion"])}
    result_obs = {"terminal": obs["terminal"], "completion": _public_completion(obs["completion"])}
    # Completion anomalies are never success, even under a COMPLETE terminal
    # (such a record would already have been refused as contradictory, so any
    # anomaly here rides on a non-COMPLETE terminal).
    anomaly = (base["completion"]["state"] in ("ORPHAN_RETURN", "CROSSED_RETURN")
               or obs["completion"]["state"] in ("ORPHAN_RETURN", "CROSSED_RETURN"))
    non_complete_completion = (base["completion"]["state"] != "COMPLETE"
                                or obs["completion"]["state"] != "COMPLETE")
    term_verdict = _terminal_verdict(base["terminal"], obs["terminal"])
    if base["terminal"] != "COMPLETE" or obs["terminal"] != "COMPLETE":
        verdict = "ANOMALY" if anomaly else (term_verdict or "PARTIAL")
        if non_complete_completion and base["completion"]["state"] == "INCOMPLETE":
            pass
        diffs = _align(base["events"], obs["events"])
        if non_complete_completion or verdict in ("TIMEOUT", "BUDGET"):
            summary = [d for d in diffs if d["class"] in
                       ("TIMEOUT", "INCOMPLETE_CALL", "ORPHAN_RETURN", "CROSSED_RETURN")]
            diffs = summary + [d for d in diffs if d not in summary]
            if base["completion"]["state"] == "INCOMPLETE" or obs["completion"]["state"] == "INCOMPLETE":
                diffs.append({"class": "INCOMPLETE_CALL",
                              "open_base": base["completion"]["open"],
                              "open_obs": obs["completion"]["open"]})
            if "ORPHAN_RETURN" in (base["completion"]["state"], obs["completion"]["state"]):
                diffs.append({"class": "ORPHAN_RETURN",
                              "seqs_base": base["completion"]["orphan_seqs"],
                              "seqs_obs": obs["completion"]["orphan_seqs"]})
            if "CROSSED_RETURN" in (base["completion"]["state"], obs["completion"]["state"]):
                diffs.append({"class": "CROSSED_RETURN",
                              "seqs_base": base["completion"]["crossed_seqs"],
                              "seqs_obs": obs["completion"]["crossed_seqs"]})
            if base["completion"]["timeout"] or obs["completion"]["timeout"]:
                diffs.append({"class": "TIMEOUT",
                              "timeout_base": base["completion"]["timeout"],
                              "timeout_obs": obs["completion"]["timeout"]})
        return {
            "verdict": verdict,
            "mode": mode,
            "scope": SCOPE_NOTE,
            "alignment": _alignment_label(diffs),
            "first_divergence": diffs[0] if diffs else None,
            "diffs": diffs,
            "base": result_base,
            "obs": result_obs,
        }
    if anomaly:  # Unreachable for valid records; kept fail-closed.
        raise Refusal("CORRUPT")
    diffs = _align(base["events"], obs["events"])
    if base["completion"]["irq"] != obs["completion"]["irq"]:
        diffs.append({"class": "IRQ_INTERLEAVE",
                      "irq_base": base["completion"]["irq"],
                      "irq_obs": obs["completion"]["irq"]})
    if base["completion"]["max_depth"] != obs["completion"]["max_depth"]:
        diffs.append({"class": "NEST", "depth_base": base["completion"]["max_depth"],
                      "depth_obs": obs["completion"]["max_depth"]})
    return {
        "verdict": "MATCH" if not diffs else "DIFFER",
        "mode": mode,
        "scope": SCOPE_NOTE,
        "alignment": _alignment_label(diffs),
        "first_divergence": diffs[0] if diffs else None,
        "diffs": diffs,
        "base": result_base,
        "obs": result_obs,
    }


def reproducibility(records: list, mode: str = "SAME_BIOS_REPRODUCIBILITY") -> dict:
    """>=2 runs of one BIOS build. STABLE needs every terminal COMPLETE,
    every completion clean, and every pairwise path comparison MATCH."""
    if mode != "SAME_BIOS_REPRODUCIBILITY":
        raise Refusal("CORRUPT")
    if not isinstance(records, list) or len(records) < 2:
        raise Refusal("CORRUPT")
    validated = [validate_record(r) for r in records]
    reference_cond = validated[0]["condition"]
    for other in validated[1:]:
        if other["condition"] != reference_cond:
            raise Refusal("CONDITION_MISMATCH")
    terminals = {v["terminal"] for v in validated}
    if terminals != {"COMPLETE"}:
        return {"verdict": _terminal_verdict_all(terminals), "mode": mode,
                "stable_prefix": _common_prefix(validated),
                "flaky_seqs": [], "runs": len(records)}
    completions = {v["completion"]["state"] for v in validated}
    if completions != {"COMPLETE"}:
        worst = "ANOMALY" if completions & {"ORPHAN_RETURN", "CROSSED_RETURN"} else "PARTIAL"
        return {"verdict": worst, "mode": mode,
                "stable_prefix": _common_prefix(validated),
                "flaky_seqs": [], "runs": len(records)}
    flaky: set[int] = set()
    mismatch = False
    reference = records[0]
    for other in records[1:]:
        result = compare(reference, other, mode)
        if result["verdict"] != "MATCH":
            # Any pairwise non-MATCH forbids STABLE, even when the diff
            # markers carry no sequence keys (e.g. ALIGNMENT_CAPPED).
            mismatch = True
            for d in result["diffs"]:
                for key in ("seq_base", "seq_obs", "seq"):
                    if key in d:
                        flaky.add(d[key])
                for key in ("seqs_base", "seqs_obs"):
                    if key in d:
                        flaky.update(d[key])
    return {
        "verdict": "STABLE" if not flaky and not mismatch else "FLAKY",
        "mode": mode,
        "stable_prefix": _common_prefix(validated) if (flaky or mismatch) else len(validated[0]["events"]),
        "flaky_seqs": sorted(flaky),
        "runs": len(records),
    }


def _terminal_verdict_all(terminals: set) -> str:
    for state in ("EMPTY", "TIMEOUT", "BUDGET", "PARTIAL", "ANOMALY"):
        if state == "PARTIAL" and "TRUNCATED" in terminals:
            return "PARTIAL"
        if state in terminals:
            return state
    return "PARTIAL"


def _common_prefix(validated: list) -> int:
    sigs = [_signatures(v["events"]) for v in validated]
    prefix = 0
    for group in zip(*sigs):
        if all(g == group[0] for g in group):
            prefix += 1
        else:
            break
    return prefix


def aggregate(runs_by_section: dict) -> dict:
    """Per-section state and slot counts. Input: {section: record}.

    Sections absent from the mapping are UNOBSERVED. Present sections are
    classified EMPTY/TIMEOUT/BUDGET/PARTIAL/ANOMALY/COMPLETE from the
    record's terminal and completion; counts are reported per section state
    so partial or failed observations never masquerade as normal findings.
    """
    if not isinstance(runs_by_section, dict) or not runs_by_section:
        raise Refusal("CORRUPT")
    table: dict[int, dict] = {}
    section_states: dict[str, dict] = {}
    for section, record in runs_by_section.items():
        if section not in SECTIONS:
            raise Refusal("CORRUPT")
        valid = validate_record(record)
        if valid["condition"]["section"] != section:
            raise Refusal("CORRUPT")
        state = valid["terminal"]
        if state == "COMPLETE":
            state = "COMPLETE" if valid["completion"]["state"] == "COMPLETE" else "ANOMALY"
        elif state == "TRUNCATED":
            state = "PARTIAL"
        section_states[section] = {
            "terminal": valid["terminal"],
            "completion": valid["completion"]["state"],
            "state": state,
            "events": valid["completion"]["events"],
        }
        seen: dict[int, int] = {}
        for ev in valid["events"]:
            if ev["kind"] in ("entry", "tailcall"):
                seen[ev["slot"]] = seen.get(ev["slot"], 0) + 1
        for slot, count in seen.items():
            row = table.setdefault(slot, {"slot": slot, "sections": [], "calls": 0, "by_state": {}})
            row["sections"].append(section)
            row["calls"] += count
            row["by_state"][state] = row["by_state"].get(state, 0) + count
    return {
        "slots": [table[s] for s in sorted(table)],
        "section_states": {s: section_states[s] for s in SECTIONS if s in section_states},
        "unobserved_sections": [s for s in SECTIONS if s not in section_states],
    }


def main(argv=None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Compare two structural API-event records (synthetic only).")
    parser.add_argument("--base", required=True)
    parser.add_argument("--obs", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--mode", default="SAME_BIOS_REPRODUCIBILITY",
                        choices=list(MODES))
    args = parser.parse_args(argv)
    out_path = Path(args.out)
    try:
        try:
            base_doc = loads_strict(Path(args.base).read_text(encoding="utf-8"))
            obs_doc = loads_strict(Path(args.obs).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise Refusal("CORRUPT")
        result = compare(base_doc, obs_doc, args.mode)
    except Refusal as exc:
        # Fixed diagnostic only: never echo input details, paths, or tracebacks.
        sys.stderr.write(f"REFUSED {exc.verdict}\n")
        return 2
    except Exception:
        sys.stderr.write("REFUSED CORRUPT\n")
        return 2
    # Output is written only on success: a refusal never creates or updates the file.
    # A write failure is also fail-closed with the same fixed diagnostic.
    try:
        out_path.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    except OSError:
        sys.stderr.write("REFUSED CORRUPT\n")
        return 2
    sys.stdout.write(result["verdict"] + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
