"""Structural API-path comparator for black-box baselines (synthetic-only, Issue: blackbox baseline).

Pure logic, no emulator, no media. Inputs must already be sanitized structural
summaries (slot ids, sequence numbers, event kinds, register snapshots). The
comparator refuses contaminated inputs fail-closed instead of stripping them:
any forbidden key (paths, titles, hashes, dumps, disassembly, raw traces)
yields CONTAMINATION and no output record is produced.

Event schema (input):
  {"seq": int, "slot": int 0..80, "kind": one of entry|return|irq|cd|timeout,
   "regs": {"a":..,"x":..,"y":..,"p":..,"sp":..} (optional),
   "mpr": [8 ints] (optional), "section": "P0".."P5" (optional)}

Condition envelope (required for compare): both sides carry a "condition" dict
with exactly {"bios_variant", "budget_steps", "mode", "section"}. Any mismatch
is CONDITION_MISMATCH: comparing runs taken under different conditions as if
they were the same run is refused, never reported as a path difference.

Diff classes: MATCH, EXTRA_EVENT, MISSING_EVENT, ORDER_SWAP, SLOT_MISMATCH,
INCOMPLETE_CALL, NEST (depth>1 observed), IRQ_INTERLEAVE, TIMEOUT, EMPTY,
CORRUPT, CONDITION_MISMATCH, CONTAMINATION.

An EMPTY log is reported as EMPTY, never as success. A timeout is TIMEOUT,
never success. Unknown/commercial distinctions are out of scope: this tool
only compares structural records; evidence grading lives elsewhere.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

KINDS = frozenset({"entry", "return", "irq", "cd", "timeout"})

ALLOWED_EVENT_KEYS = frozenset({"seq", "slot", "kind", "regs", "mpr", "section"})
ALLOWED_REGS_KEYS = frozenset({"a", "x", "y", "p", "sp"})
FORBIDDEN_KEYS = frozenset({
    "path", "cue", "bin", "iso", "title", "hash", "sha", "sha256",
    "dump", "bytes", "hex", "disasm", "asm", "trace_raw", "trace",
    "media", "disc", "disk", "game", "save", "asset", "audio", "sector",
})

CONDITION_KEYS = frozenset({"bios_variant", "budget_steps", "mode", "section"})

SECTIONS = ("P0", "P1", "P2", "P3", "P4", "P5")


class Refusal(Exception):
    """Fail-closed refusal: comparison not performed."""

    def __init__(self, verdict: str, detail: str = ""):
        super().__init__(f"{verdict}: {detail}")
        self.verdict = verdict
        self.detail = detail


def _scan_forbidden(obj, where: str = "record") -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in FORBIDDEN_KEYS:
                raise Refusal("CONTAMINATION", f"forbidden key {key!r} in {where}")
            _scan_forbidden(value, f"{where}.{key}")
    elif isinstance(obj, (list, tuple)):
        for i, value in enumerate(obj):
            _scan_forbidden(value, f"{where}[{i}]")


def normalize(events) -> list[dict]:
    """Validate and canonicalize one event list. Raises Refusal on CORRUPT/CONTAMINATION."""
    if not isinstance(events, list):
        raise Refusal("CORRUPT", "event log must be a list")
    if len(events) == 0:
        return []
    _scan_forbidden(events, "events")
    seqs = []
    for i, ev in enumerate(events):
        if not isinstance(ev, dict):
            raise Refusal("CORRUPT", f"event {i} must be an object")
        unknown = set(ev) - ALLOWED_EVENT_KEYS
        if unknown:
            raise Refusal("CORRUPT", f"event {i} unknown keys {sorted(unknown)}")
        if not isinstance(ev.get("seq"), int) or ev["seq"] < 0:
            raise Refusal("CORRUPT", f"event {i} bad seq")
        if not isinstance(ev.get("slot"), int) or not 0 <= ev["slot"] <= 80:
            raise Refusal("CORRUPT", f"event {i} bad slot")
        if ev.get("kind") not in KINDS:
            raise Refusal("CORRUPT", f"event {i} bad kind")
        regs = ev.get("regs")
        if regs is not None:
            if not isinstance(regs, dict) or set(regs) - ALLOWED_REGS_KEYS:
                raise Refusal("CORRUPT", f"event {i} bad regs")
            for v in regs.values():
                if not isinstance(v, int) or not 0 <= v <= 255:
                    raise Refusal("CORRUPT", f"event {i} regs value out of range")
        mpr = ev.get("mpr")
        if mpr is not None:
            if not isinstance(mpr, list) or len(mpr) != 8:
                raise Refusal("CORRUPT", f"event {i} bad mpr")
        section = ev.get("section")
        if section is not None and section not in SECTIONS:
            raise Refusal("CORRUPT", f"event {i} bad section")
        seqs.append(ev["seq"])
    if len(set(seqs)) != len(seqs):
        raise Refusal("CORRUPT", "duplicate seq numbers")
    ordered = sorted(events, key=lambda e: e["seq"])
    if [e["seq"] for e in ordered] != list(range(len(ordered))):
        raise Refusal("CORRUPT", "seq numbers must be dense 0..n-1")
    return [{"seq": e["seq"], "slot": e["slot"], "kind": e["kind"]} for e in ordered]


def check_condition(base_cond, obs_cond) -> None:
    for name, cond in (("base", base_cond), ("obs", obs_cond)):
        if not isinstance(cond, dict) or set(cond) != CONDITION_KEYS:
            raise Refusal("CONDITION_MISMATCH", f"{name} condition keys must be {sorted(CONDITION_KEYS)}")
    if base_cond != obs_cond:
        raise Refusal("CONDITION_MISMATCH", "observation conditions differ; refusing comparison")


def describe(events: list[dict]) -> dict:
    """Single-run structural description: depth, balance, irq/timeout flags, counts."""
    depth = 0
    max_depth = 0
    balance: dict[int, int] = {}
    irq = False
    timeout = False
    counts: dict[int, int] = {}
    for ev in events:
        if ev["kind"] == "entry":
            depth += 1
            max_depth = max(max_depth, depth)
            balance[ev["slot"]] = balance.get(ev["slot"], 0) + 1
        elif ev["kind"] == "return":
            depth = max(0, depth - 1)
            balance[ev["slot"]] = balance.get(ev["slot"], 0) - 1
        elif ev["kind"] == "irq":
            irq = True
        elif ev["kind"] == "timeout":
            timeout = True
        if ev["kind"] in ("entry", "return"):
            counts[ev["slot"]] = counts.get(ev["slot"], 0) + 1
    incomplete = sorted(s for s, b in balance.items() if b != 0)
    return {
        "events": len(events),
        "max_depth": max_depth,
        "nested": max_depth > 1,
        "incomplete_slots": incomplete,
        "irq": irq,
        "timeout": timeout,
        "counts": counts,
        "empty": len(events) == 0,
    }


def compare(base_events, obs_events, base_cond, obs_cond) -> dict:
    """Compare two runs. Returns structural diff summary (no input passthrough)."""
    check_condition(base_cond, obs_cond)
    base = normalize(base_events)
    obs = normalize(obs_events)
    base_desc = describe(base)
    obs_desc = describe(obs)
    if base_desc["empty"] or obs_desc["empty"]:
        return {
            "verdict": "EMPTY",
            "first_divergence": None,
            "diffs": [],
            "base": _public_desc(base_desc),
            "obs": _public_desc(obs_desc),
        }
    diffs: list[dict] = []
    i = j = 0
    while i < len(base) and j < len(obs):
        b, o = base[i], obs[j]
        if b["slot"] == o["slot"] and b["kind"] == o["kind"]:
            i += 1
            j += 1
            continue
        # Adjacent transposition lookahead: ORDER_SWAP, not two independent diffs.
        if (i + 1 < len(base) and j + 1 < len(obs)
                and base[i + 1]["slot"] == o["slot"] and base[i + 1]["kind"] == o["kind"]
                and obs[j + 1]["slot"] == b["slot"] and obs[j + 1]["kind"] == b["kind"]):
            diffs.append({"class": "ORDER_SWAP", "seq_base": b["seq"], "seq_obs": o["seq"],
                          "slots": sorted([b["slot"], o["slot"]])})
            i += 2
            j += 2
            continue
        if b["seq"] == o["seq"] and b["kind"] == o["kind"]:
            diffs.append({"class": "SLOT_MISMATCH", "seq": b["seq"],
                          "slot_base": b["slot"], "slot_obs": o["slot"]})
            i += 1
            j += 1
            continue
        # Length-driven alignment: skip the side that is ahead.
        if len(base) - i > len(obs) - j:
            diffs.append({"class": "MISSING_EVENT", "seq_base": b["seq"],
                          "slot": b["slot"], "kind": b["kind"]})
            i += 1
        else:
            diffs.append({"class": "EXTRA_EVENT", "seq_obs": o["seq"],
                          "slot": o["slot"], "kind": o["kind"]})
            j += 1
    while i < len(base):
        diffs.append({"class": "MISSING_EVENT", "seq_base": base[i]["seq"],
                      "slot": base[i]["slot"], "kind": base[i]["kind"]})
        i += 1
    while j < len(obs):
        diffs.append({"class": "EXTRA_EVENT", "seq_obs": obs[j]["seq"],
                      "slot": obs[j]["slot"], "kind": obs[j]["kind"]})
        j += 1
    if base_desc["incomplete_slots"] != obs_desc["incomplete_slots"]:
        diffs.append({"class": "INCOMPLETE_CALL",
                      "slots_base": base_desc["incomplete_slots"],
                      "slots_obs": obs_desc["incomplete_slots"]})
    if base_desc["irq"] != obs_desc["irq"]:
        diffs.append({"class": "IRQ_INTERLEAVE",
                      "irq_base": base_desc["irq"], "irq_obs": obs_desc["irq"]})
    if base_desc["max_depth"] != obs_desc["max_depth"]:
        diffs.append({"class": "NEST", "depth_base": base_desc["max_depth"],
                      "depth_obs": obs_desc["max_depth"]})
    if base_desc["timeout"] or obs_desc["timeout"]:
        diffs.append({"class": "TIMEOUT", "timeout_base": base_desc["timeout"],
                      "timeout_obs": obs_desc["timeout"]})
        # A run that ended in timeout is never a successful match, even when
        # both sides timed out identically: the paths agree only in failing
        # to complete. Diagnostics remain available in diffs/base/obs.
        return {
            "verdict": "TIMEOUT",
            "first_divergence": diffs[0] if diffs else None,
            "diffs": diffs,
            "base": _public_desc(base_desc),
            "obs": _public_desc(obs_desc),
        }
    first = diffs[0] if diffs else None
    return {
        "verdict": "MATCH" if not diffs else "DIFFER",
        "first_divergence": first,
        "diffs": diffs,
        "base": _public_desc(base_desc),
        "obs": _public_desc(obs_desc),
    }


def _public_desc(desc: dict) -> dict:
    return {
        "events": desc["events"],
        "max_depth": desc["max_depth"],
        "incomplete_slots": desc["incomplete_slots"],
        "irq": desc["irq"],
        "timeout": desc["timeout"],
        "counts": desc["counts"],
    }


def reproducibility(runs: list, cond) -> dict:
    """Compare >=2 runs under one condition. STABLE needs full MATCH, never EMPTY-as-pass."""
    if not isinstance(runs, list) or len(runs) < 2:
        raise Refusal("CORRUPT", "reproducibility needs >= 2 runs")
    normalized = [normalize(r) for r in runs]
    if any(len(r) == 0 for r in normalized):
        return {"verdict": "EMPTY", "stable_prefix": 0, "flaky_seqs": [], "runs": len(runs)}
    reference = runs[0]
    flaky: set[int] = set()
    for other in runs[1:]:
        result = compare(reference, other, cond, cond)
        for d in result["diffs"]:
            for key in ("seq", "seq_base", "seq_obs"):
                if key in d:
                    flaky.add(d[key])
    # Stable prefix: longest leading run of seqs with no flakiness.
    prefix = 0
    while prefix < min(len(r) for r in normalized) and prefix not in flaky:
        same = all(r[prefix]["slot"] == normalized[0][prefix]["slot"]
                   and r[prefix]["kind"] == normalized[0][prefix]["kind"] for r in normalized)
        if not same:
            flaky.add(prefix)
            break
        prefix += 1
    return {
        "verdict": "STABLE" if not flaky else "FLAKY",
        "stable_prefix": prefix,
        "flaky_seqs": sorted(flaky),
        "runs": len(runs),
    }


def aggregate(runs_by_section: dict[str, list]) -> dict:
    """Per-section counts, first-appearance section, frequency. Input: {section: [events]}."""
    if not isinstance(runs_by_section, dict) or not runs_by_section:
        raise Refusal("CORRUPT", "aggregate needs a non-empty {section: events} mapping")
    for section in runs_by_section:
        if section not in SECTIONS:
            raise Refusal("CORRUPT", f"unknown section {section!r}")
    table: dict[int, dict] = {}
    for section in SECTIONS:
        events = normalize(runs_by_section.get(section, []))
        seen: dict[int, int] = {}
        for ev in events:
            if ev["kind"] == "entry":
                seen[ev["slot"]] = seen.get(ev["slot"], 0) + 1
        for slot, count in seen.items():
            row = table.setdefault(slot, {"slot": slot, "sections": [], "calls": 0})
            row["sections"].append(section)
            row["calls"] += count
    return {"slots": [table[s] for s in sorted(table)], "sections": [s for s in SECTIONS if s in runs_by_section]}


def main(argv=None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Compare two structural API-event logs (synthetic only).")
    parser.add_argument("--base", required=True)
    parser.add_argument("--obs", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    out_path = Path(args.out)
    try:
        base_doc = json.loads(Path(args.base).read_text(encoding="utf-8"))
        obs_doc = json.loads(Path(args.obs).read_text(encoding="utf-8"))
        result = compare(base_doc["events"], obs_doc["events"],
                         base_doc["condition"], obs_doc["condition"])
    except Refusal as exc:
        sys.stderr.write(f"REFUSED {exc.verdict}: {exc.detail}\n")
        return 2
    except (KeyError, json.JSONDecodeError, OSError) as exc:
        sys.stderr.write(f"REFUSED CORRUPT: {exc}\n")
        return 2
    # Output is written only on success: a refusal never creates or updates the file.
    out_path.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    sys.stdout.write(result["verdict"] + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
