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


def events_from_probe(records) -> list[dict]:
    """Assign seq numbers to probe records and validate. Raises C.Refusal."""
    if not isinstance(records, list):
        raise C.Refusal("CORRUPT")
    C._scan_forbidden(records)
    events = []
    for i, record in enumerate(records):
        if not isinstance(record, dict):
            raise C.Refusal("CORRUPT")
        if set(record) - {"op", "slot", "regs", "mpr", "section"}:
            raise C.Refusal("CORRUPT")
        if record.get("op") not in PROBE_OPS:
            raise C.Refusal("CORRUPT")
        event = {"seq": i, "slot": record.get("slot"), "kind": record.get("op")}
        for key in ("regs", "mpr", "section"):
            if key in record:
                event[key] = record[key]
        events.append(event)
    return C.normalize(events)


def record_from_probe(records, condition: dict, terminal: str) -> dict:
    """Assemble a validated comparator record from probe output.

    Returns the input-style record {condition, events, terminal} so that
    compare() remains the single validation choke point; the record is
    validated here before it is returned.
    """
    if terminal not in C.TERMINALS:
        raise C.Refusal("CORRUPT")
    cond = C.check_condition(condition)
    if not isinstance(records, list):
        raise C.Refusal("CORRUPT")
    C._scan_forbidden(records)
    events = []
    for i, record in enumerate(records):
        if not isinstance(record, dict):
            raise C.Refusal("CORRUPT")
        if set(record) - {"op", "slot", "regs", "mpr", "section"}:
            raise C.Refusal("CORRUPT")
        if record.get("op") not in PROBE_OPS:
            raise C.Refusal("CORRUPT")
        event = {"seq": i, "slot": record.get("slot"), "kind": record.get("op")}
        for key in ("regs", "mpr", "section"):
            if key in record:
                event[key] = record[key]
        events.append(event)
    record = {"condition": cond, "events": events, "terminal": terminal}
    C.validate_record(record)
    return record
