"""Map passive-observer probe records to comparator input (synthetic-only).

Pure mapping, no emulator, no media. The observer probe emits structural
records only (slot ids, kinds, register snapshots); this module assigns
sequence numbers, drops observer-internal bookkeeping fields, and validates
the result through api_path_compare's own boundary. Anything the comparator
would refuse (contamination, corrupt shapes) is refused here too -- this
module never sanitizes by stripping.

Probe record schema (input):
  {"op": "entry"|"return"|"tailcall"|"irq"|"cd",
   "slot": int 0..80,
   "regs": {...} (optional), "mpr": [...] (optional), "section": "P0".."P5" (optional)}

Terminal/record assembly is the caller's responsibility: the observer declares
how its run ended (COMPLETE/TIMEOUT/BUDGET/TRUNCATED/EMPTY) separately from
the event stream, so a cut observation can never be upgraded to COMPLETE here.
"""
from __future__ import annotations

import api_path_compare as C

PROBE_OPS = frozenset({"entry", "return", "tailcall", "irq", "cd"})


def _probe_event(i: int, record) -> dict:
    """Map one probe record to a seq-numbered event. Raises C.Refusal."""
    if not isinstance(record, dict):
        raise C.Refusal("CORRUPT")
    if set(record) - {"op", "slot", "regs", "mpr", "section"}:
        raise C.Refusal("CORRUPT")
    op = record.get("op")
    if not isinstance(op, str) or op not in PROBE_OPS:
        raise C.Refusal("CORRUPT")
    event = {"seq": i, "slot": record.get("slot"), "kind": record.get("op")}
    for key in ("regs", "mpr", "section"):
        if key in record:
            event[key] = record[key]
    return event


def events_from_probe(records) -> list[dict]:
    """Assign seq numbers to probe records and validate. Raises C.Refusal.

    The returned events keep the probe's ``section`` labels: downstream
    contract checks (section-crossing COMPLETE refusal in validate_record
    and everything built on it) run on these events, so stripping the
    labels here would bypass them. Structural validation still runs
    through C.normalize; only the validated labels are re-attached."""
    if not isinstance(records, list):
        raise C.Refusal("CORRUPT")
    C._scan_forbidden(records)
    events = [_probe_event(i, record) for i, record in enumerate(records)]
    canonical = C.normalize(events)
    out = []
    for norm in canonical:
        # normalize() enforces contiguous seqs 0..n-1, so the raw event is
        # addressed by seq, not by position: no ordering assumption.
        raw = events[norm["seq"]]
        if "section" in raw:
            norm = dict(norm)
            norm["section"] = raw["section"]
        out.append(norm)
    return out


def record_from_probe(records, condition: dict, terminal: str) -> dict:
    """Assemble a validated comparator record from probe output.

    Returns the input-style record {condition, events, terminal} so that
    compare() remains the single validation choke point; the record is
    validated here before it is returned.
    """
    if not isinstance(terminal, str) or terminal not in C.TERMINALS:
        raise C.Refusal("CORRUPT")
    cond = C.check_condition(condition)
    if not isinstance(records, list):
        raise C.Refusal("CORRUPT")
    C._scan_forbidden(records)
    events = [_probe_event(i, record) for i, record in enumerate(records)]
    if terminal == "TIMEOUT":
        # Terminal is the source of truth: the probe never emits a "timeout"
        # op, so the converter expresses the declared timeout as the single
        # terminal timeout marker the comparator requires. Non-empty logs
        # reuse the last observed slot; empty logs use slot 0.
        if events:
            last_slot = events[-1].get("slot")
            slot = last_slot if isinstance(last_slot, int) and not isinstance(last_slot, bool) and 0 <= last_slot <= 80 else 0
        else:
            slot = 0
        events.append({"seq": len(events), "slot": slot, "kind": "timeout"})
    record = {"condition": cond, "events": events, "terminal": terminal}
    C.validate_record(record)
    return record
