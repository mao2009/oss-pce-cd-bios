"""Read-trace driver for the genuine System Card $4A (KEY_BIOS/EX_MEMOPEN) path.

Observation only, reusing the existing commercial media and probe plumbing
from geargraf_api_entry.py unchanged. It compiles the separate
geargrafx_4a_read_trace_probe.cpp (a derivative of the merged API-entry
observer) and runs it on one local disc read-only. The probe installs pinned
core READ breakpoints only while a watched $4A call is live and emits the
per-instruction traced-region read hit (the pinned core reports the
opcode address of the reading instruction, plus the MPR snapshot) inside the RETURN
record as an additive "reads" array. No BIOS patch, no injected JSR, no guest
register/RAM write, no RAM dump.

Inputs are private and read-only; no media name, path, hash or BIOS byte is
printed. The structural JSON is written to an explicit local-only --output.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(Path(__file__).resolve().parent)]
import geargrafx_api_entry as E  # noqa: E402
from geargrafx_api import compile_probe  # noqa: E402


WATCH_SLOT = 74                  # $4A is TABLE entry $E0DE; this driver observes only it
REQUIRED_CYCLES = ("cold", "warm")
KNOWN_RECORD_TAGS = ("CAP", "HIT", "PHASE", "RUN", "APICALL", "RETURN")
# The shared probe emits every record tag it knows, even when the corresponding
# feature is off (empty list). This driver validates only the read-trace tags;
# the others must be empty, because their semantics are not checked here.
AUX_RECORD_TAGS = ("MEMDELTA", "POSCTL", "STWRITE", "APIRETURN", "READADDR")
KNOWN_RECORD_TAGS += AUX_RECORD_TAGS
WATCH_COUNTERS = ("watch_dropped", "watch_unmatched", "watch_anomaly", "watch_resync")
ZERO_COUNTERS = WATCH_COUNTERS + ("apicall_dropped",)
# The probe arms exactly the ranges selected by OSS_PCE_PROBE_READ_REGION and
# reports them as "region:lo-hi" (read_range_text in the probe). "all" is the
# three distinct regions only: the probe's stack range ($0100-$01FF) is a
# subset of the 8 KiB WRAM range, so it is armed by the "stack" selector alone
# and never in addition to WRAM (one hook per address, no overlapping arming).
READ_REGION_RANGES = {
    "all": ("wram:0000-1fff", "cdram:0000-ffff", "bram:0000-07ff"),
    "wram": ("wram:0000-1fff",),
    "stack": ("stack:0100-01ff",),
    "cdram": ("cdram:0000-ffff",),
    "bram": ("bram:0000-07ff",),
}
RANGE_TEXT = re.compile(r"^(wram|stack|cdram|bram):[0-9a-f]{4}-[0-9a-f]{4}$")


def _is_int(value):
    """JSON integer only: bool is an int subclass but is never a count/seq here."""
    return isinstance(value, int) and not isinstance(value, bool)


def _require_int(record, field, label, failures, minimum=0):
    if field not in record:
        failures.append(f"{label}: {field} is missing")
        return None
    value = record[field]
    if not _is_int(value) or value < minimum:
        failures.append(f"{label}: {field}={value!r} is not an int >= {minimum}")
        return None
    return value


def _require_true(record, field, label, failures, message=None):
    if record.get(field) is not True:
        failures.append(f"{label}: {message or field + ' is not true'}")


def _require_false(record, field, label, failures):
    if record.get(field) is not False:
        failures.append(f"{label}: {field}={record.get(field)!r} is not false")


def _require_zero(record, field, label, failures):
    if field not in record:
        failures.append(f"{label}: {field} is missing")
        return
    value = record[field]
    if not _is_int(value) or value != 0:
        failures.append(f"{label}: {field}={value!r} is not exactly 0")


def _record_seq(record, label, failures):
    if "seq" not in record:
        failures.append(f"{label}: seq is missing")
        return None
    seq = record["seq"]
    if not _is_int(seq) or seq < 0:
        failures.append(f"{label}: seq={seq!r} is not a non-negative int")
        return None
    return seq


def _armed_ranges(value, label, failures):
    """Parse a probe read_armed value into a set of "region:lo-hi" ranges."""
    if not isinstance(value, list) or not value:
        failures.append(f"{label}: read_armed is not a non-empty list")
        return set()
    ranges = set()
    for item in value:
        if not isinstance(item, str):
            failures.append(f"{label}: read_armed entry {item!r} is not a string")
            continue
        for token in item.split(","):
            if RANGE_TEXT.match(token):
                ranges.add(token)
            else:
                failures.append(f"{label}: read_armed entry {token!r} is not a region range")
    return ranges


def _check_read_entry(entry, label, failures):
    if not isinstance(entry, dict):
        failures.append(f"{label}: entry is not an object")
        return
    for field in ("step", "pc", "opcode_pc"):
        _require_int(entry, field, label, failures)
    if entry.get("pc") != entry.get("opcode_pc"):
        failures.append(f"{label}: opcode_pc={entry.get('opcode_pc')!r} != pc={entry.get('pc')!r}")
    mpr = entry.get("mpr")
    if not isinstance(mpr, list) or len(mpr) != 8 or not all(_is_int(value) for value in mpr):
        failures.append(f"{label}: mpr is not a list of 8 ints")


def check_read_trace(records):
    """Fail-closed read-trace verdict for one probe output.

    Returns a list of failure strings; an empty list means the observation is
    usable as evidence. Every record is validated, and an unrepresentable value
    is a failure rather than an exception:

    - cycles: only cold/warm exist, both RUN cycles are required exactly once,
      and every APICALL/RETURN must belong to a RUN. An unknown, missing or
      orphan cycle is a failure, never silently ignored.
    - record tags: the shared probe emits every tag it knows even when the
      feature is off. MEMDELTA/POSCTL/STWRITE/APIRETURN/READADDR are accepted
      only as empty lists; this driver does not validate their semantics, so a
      non-empty list is a failure rather than silently ignored evidence.
    - RUN: watch_slot is $4A, read_trace_valid and the natural-path positive
      control are true, the watch/dropped counters are present and exactly
      integer 0, the read machinery flags are false, the read counters and
      apicall_recorded are present non-negative ints, and read_armed is exactly
      the range set selected by read_region.
    - seq: present and a non-negative int (not None/bool/string/float/negative)
      on every APICALL/RETURN, with one-to-one (cycle, seq) correspondence and
      no duplicates.
    - RETURN: read_valid and correlated, positive control consistent with RUN,
      read_recorded == len(reads), read_hit_instructions == recorded + dropped,
      read_dropped == 0, and read_armed exactly the RUN armed set (a partial
      RETURN range set is a failure, not a weaker observation). Each hit
      entry is an object with step/pc/opcode_pc ints (pc == opcode_pc) and an
      8-int MPR snapshot.
    - totals: RUN read_hit_instructions equals the RETURN sum, read_calls equals
      the RETURN count and splits into calls with/without reads, and
      apicall_recorded equals the number of APICALL records for the cycle.

    An invalid observation and a zero-call observation are both failures, never
    "no reads found" success.
    """
    failures = []
    if not isinstance(records, dict):
        return ["records is not an object"]
    for tag in records:
        if tag not in KNOWN_RECORD_TAGS:
            failures.append(f"unknown record tag {tag!r}")
        elif tag in AUX_RECORD_TAGS and records[tag]:
            failures.append(f"unexpected {tag} records: this driver validates read-trace tags only")

    rows = {}
    for tag in ("RUN", "APICALL", "RETURN"):
        value = records.get(tag, [])
        if not isinstance(value, list):
            failures.append(f"{tag} is not a list")
            value = []
        rows[tag] = value

    # --- RUN: the only valid grouping keys, each validated in full. ---
    run_cycles = []
    runs = []
    for index, run in enumerate(rows["RUN"]):
        if not isinstance(run, dict):
            failures.append(f"RUN[{index}]: record is not an object")
            continue
        cycle = run.get("cycle")
        if cycle not in REQUIRED_CYCLES:
            failures.append(f"RUN[{index}]: unknown cycle {cycle!r}")
            runs.append((run, None, f"RUN[{index}]"))
        else:
            run_cycles.append(cycle)
            runs.append((run, cycle, cycle))
    if not rows["RUN"]:
        failures.append("no RUN records")
    for cycle in sorted({c for c in run_cycles if run_cycles.count(c) > 1}):
        failures.append(f"{cycle}: duplicate RUN cycle records")
    for required in REQUIRED_CYCLES:
        if required not in run_cycles:
            failures.append(f"missing {required} cycle")

    run_state = {}
    for run, cycle, label in runs:
        slot = run.get("watch_slot")
        if not _is_int(slot) or slot != WATCH_SLOT:
            failures.append(f"{label}: watch_slot is not {WATCH_SLOT}")
        _require_true(run, "read_trace_valid", label, failures)
        _require_true(run, "read_positive_control", label, failures,
                      message="read positive control did not fire")
        _require_true(run, "read_positive_control_done", label, failures)
        for counter in ZERO_COUNTERS:
            _require_zero(run, counter, label, failures)
        for flag in ("read_nested", "read_arm_failed", "read_disarm_failed",
                     "read_overflow", "read_attr_failed"):
            _require_false(run, flag, label, failures)
        _require_zero(run, "read_dropped", label, failures)
        _require_zero(run, "read_calls_unterminated", label, failures)
        # apicall_recorded is the probe's own record count for the cycle; it is
        # required, int-typed and checked against the APICALL records below, so
        # a missing or wrongly-typed value can never skip that comparison.
        apicall_recorded = _require_int(run, "apicall_recorded", label, failures)
        hits = _require_int(run, "read_hit_instructions", label, failures)
        capacity = _require_int(run, "read_capacity", label, failures, minimum=1)
        call_count = _require_int(run, "read_calls", label, failures)
        with_reads = _require_int(run, "read_calls_with_reads", label, failures)
        without_reads = _require_int(run, "read_calls_without_reads", label, failures)
        if call_count is not None and with_reads is not None and without_reads is not None:
            if call_count != with_reads + without_reads:
                failures.append(f"{label}: read_calls={call_count} != "
                                "read_calls_with_reads + read_calls_without_reads")
        region = run.get("read_region")
        expected = set(READ_REGION_RANGES[region]) if isinstance(region, str) and region in READ_REGION_RANGES else None
        if expected is None:
            failures.append(f"{label}: read_region={region!r} is not a known selector")
        armed = _armed_ranges(run.get("read_armed"), label, failures)
        if expected is not None and armed != expected:
            failures.append(f"{label}: read_armed={sorted(armed)} does not match read_region={region}")
        if cycle is not None:
            run_state.setdefault(cycle, {
                "armed": armed or None,
                "capacity": capacity,
                "hits": hits,
                "calls": call_count,
                "with_reads": with_reads,
                "without_reads": without_reads,
                "positive": run.get("read_positive_control"),
                "apicall_recorded": apicall_recorded,
            })

    # --- APICALL/RETURN: every record validated, grouped only by known cycle. ---
    calls_by_cycle = {}
    rets_by_cycle = {}
    apicall_rows_by_cycle = {}
    for index, call in enumerate(rows["APICALL"]):
        label = f"APICALL[{index}]"
        if not isinstance(call, dict):
            failures.append(f"{label}: record is not an object")
            continue
        cycle = call.get("cycle")
        cycle_ok = cycle in REQUIRED_CYCLES
        if not cycle_ok:
            failures.append(f"{label}: unknown cycle {cycle!r}")
        elif cycle not in run_cycles:
            failures.append(f"{cycle}: APICALL record has no RUN")
        else:
            apicall_rows_by_cycle.setdefault(cycle, []).append(call)
        seq = _record_seq(call, label, failures)
        if cycle_ok and seq is not None:
            calls_by_cycle.setdefault(cycle, []).append(seq)

    for index, ret in enumerate(rows["RETURN"]):
        label = f"RETURN[{index}]"
        if not isinstance(ret, dict):
            failures.append(f"{label}: record is not an object")
            continue
        cycle = ret.get("cycle")
        cycle_ok = cycle in REQUIRED_CYCLES
        if not cycle_ok:
            failures.append(f"{label}: unknown cycle {cycle!r}")
        elif cycle not in run_cycles:
            failures.append(f"{cycle}: RETURN record has no RUN")
        seq = _record_seq(ret, label, failures)
        seq_text = f" seq={seq}" if seq is not None else ""
        if cycle_ok and seq is not None:
            rets_by_cycle.setdefault(cycle, []).append(seq)
        if ret.get("read_valid") is not True:
            failures.append(f"{label}{seq_text}: read_valid is not true")
        if ret.get("ret_kind") != "correlated":
            failures.append(f"{label}{seq_text}: ret_kind={ret.get('ret_kind')!r}")
        _require_true(ret, "read_positive_control", label, failures,
                      message="read positive control did not fire")
        _require_false(ret, "read_nested", label, failures)
        state = run_state.get(cycle, {}) if cycle_ok else {}
        if ret.get("read_positive_control") is True and state.get("positive") is not True:
            failures.append(f"{label}{seq_text}: read positive control contradicts RUN")
        reads = ret.get("reads")
        if not isinstance(reads, list):
            failures.append(f"{label}{seq_text}: reads is not a list")
            reads = []
        for read_index, entry in enumerate(reads):
            _check_read_entry(entry, f"{label}{seq_text}: reads[{read_index}]", failures)
        recorded = _require_int(ret, "read_recorded", label, failures)
        hits = _require_int(ret, "read_hit_instructions", label, failures)
        dropped = ret.get("read_dropped")
        _require_zero(ret, "read_dropped", label, failures)
        if recorded is not None and recorded != len(reads):
            failures.append(f"{label}{seq_text}: read_recorded={recorded} != len(reads)={len(reads)}")
        if recorded is not None and hits is not None and _is_int(dropped):
            if hits != recorded + dropped:
                failures.append(f"{label}{seq_text}: read_hit_instructions={hits} != "
                                "read_recorded + read_dropped")
        capacity = state.get("capacity")
        if recorded is not None and capacity is not None and recorded > capacity:
            failures.append(f"{label}{seq_text}: read_recorded={recorded} exceeds read_capacity={capacity}")
        ret_armed = _armed_ranges(ret.get("read_armed"), f"{label}{seq_text}", failures)
        run_armed = state.get("armed")
        # Exact equality: the RETURN states the ranges armed during the call, so
        # it must be the same set the RUN armed -- neither a subset (a silently
        # missing region) nor a superset (an unconfigured range).
        if run_armed is not None and ret_armed != run_armed:
            failures.append(f"{label}{seq_text}: read_armed={sorted(ret_armed)} does not "
                            f"match the RUN read_armed={sorted(run_armed)} exactly")

    # --- One-to-one (cycle, seq) correspondence. ---
    for cycle in sorted(set(run_cycles) | set(calls_by_cycle) | set(rets_by_cycle)):
        call_seqs = calls_by_cycle.get(cycle, [])
        ret_seqs = rets_by_cycle.get(cycle, [])
        if not call_seqs:
            failures.append(f"{cycle}: zero observed $4A calls")
        if not ret_seqs:
            failures.append(f"{cycle}: zero observed returns")
        for seq in sorted({s for s in call_seqs if call_seqs.count(s) > 1}):
            failures.append(f"{cycle}: duplicate APICALL seq={seq}")
        for seq in sorted({s for s in ret_seqs if ret_seqs.count(s) > 1}):
            failures.append(f"{cycle}: duplicate RETURN seq={seq}")
        for seq in ret_seqs:
            if seq not in call_seqs:
                failures.append(f"{cycle}: RETURN seq={seq} has no APICALL")
        for seq in call_seqs:
            if seq not in ret_seqs:
                failures.append(f"{cycle}: APICALL seq={seq} has no RETURN")

    # --- Per-cycle totals: RUN must describe exactly the emitted records. ---
    for cycle, state in run_state.items():
        rets = [r for r in rows["RETURN"] if isinstance(r, dict) and r.get("cycle") == cycle]
        recorded = state["apicall_recorded"]
        apicall_count = len(apicall_rows_by_cycle.get(cycle, []))
        if recorded is not None and recorded != apicall_count:
            failures.append(f"{cycle}: apicall_recorded={recorded} != APICALL records={apicall_count}")
        if state["calls"] is not None and state["calls"] != len(rets):
            failures.append(f"{cycle}: read_calls={state['calls']} != RETURN records={len(rets)}")
        ret_hits = [r.get("read_hit_instructions") for r in rets]
        if state["hits"] is not None and all(_is_int(value) for value in ret_hits):
            if state["hits"] != sum(ret_hits):
                failures.append(f"{cycle}: read_hit_instructions={state['hits']} != "
                                f"sum of RETURN hits={sum(ret_hits)}")
        if state["with_reads"] is not None:
            count = sum(1 for r in rets if _is_int(r.get("read_recorded")) and r["read_recorded"] > 0)
            if state["with_reads"] != count:
                failures.append(f"{cycle}: read_calls_with_reads={state['with_reads']} != {count}")
        if state["without_reads"] is not None:
            count = sum(1 for r in rets if _is_int(r.get("read_recorded")) and r["read_recorded"] == 0)
            if state["without_reads"] != count:
                failures.append(f"{cycle}: read_calls_without_reads={state['without_reads']} != {count}")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom-dir", type=Path, required=True,
                        help="private media root (test hook; requires OSS_PCE_ALLOW_ROM_DIR=1)")
    parser.add_argument("--commercial-index", type=int, required=True,
                        help="sorted CUE index (never auto-picked)")
    parser.add_argument("--system-card", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="local-only structural JSON")
    parser.add_argument("--budget", type=int, default=80_000_000)
    parser.add_argument("--max-apicalls", type=int, default=64)
    args = parser.parse_args()
    if os.environ.get("OSS_PCE_ALLOW_ROM_DIR") != "1":
        raise SystemExit("FAIL: --rom-dir is a test hook requiring OSS_PCE_ALLOW_ROM_DIR=1")
    # $4A is the only watched slot: reject any other value before running, and
    # default to it when unset so a forgotten variable cannot silently observe
    # a different slot.
    watch_slot = os.environ.get("OSS_PCE_PROBE_WATCH_SLOT", str(WATCH_SLOT))
    if watch_slot != str(WATCH_SLOT):
        raise SystemExit(f"FAIL: the read-trace driver observes $4A only (watch slot {WATCH_SLOT})")
    os.environ["OSS_PCE_PROBE_WATCH_SLOT"] = str(WATCH_SLOT)
    rom_dir = Path(os.path.abspath(args.rom_dir))
    try:
        cue_path = E.resolve_commercial_cue(rom_dir, None, args.commercial_index)
        snap = E.snapshot_media(cue_path, rom_dir)
    except ValueError as error:
        raise SystemExit(str(error))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    failure = None
    records = None
    try:
        probe = compile_probe(args.output.parent, "geargrafx_4a_read_trace_probe.cpp",
                              "geargrafx-4a-read-trace")
        records = E.run_probe(probe, args.system_card, cue_path, args.labels, args.budget,
                              "commercial", max_apicalls=args.max_apicalls, vdc_snapshot=True)
    except ValueError as error:
        failure = f"FAIL commercial observation: {error}"
    except Exception:
        # Compile crash, signal, or abnormal probe exit: the media check below
        # still runs, and the original failure is never turned into success.
        failure = "FAIL commercial observation: probe build/run failed"
    finally:
        try:
            E.verify_media_unchanged(snap)
        except ValueError as media_error:
            if failure:
                raise SystemExit(f"{failure}; {media_error}")
            raise SystemExit(str(media_error))
    if failure:
        raise SystemExit(failure)
    args.output.write_text(json.dumps(records, indent=1, sort_keys=True) + "\n", encoding="ascii")
    failures = check_read_trace(records)
    # Structural summary only: no paths, names, hashes or memory values. Every
    # field is read defensively: a malformed record must reach the FAIL list, not
    # crash the summary before the verdict is printed.
    for cycle in REQUIRED_CYCLES:
        calls = {}
        for call in records["APICALL"]:
            seq = call.get("seq") if isinstance(call, dict) else None
            if isinstance(call, dict) and call.get("cycle") == cycle and isinstance(seq, int):
                calls[seq] = call
        rets = [r for r in records["RETURN"] if isinstance(r, dict) and r.get("cycle") == cycle]
        runs = [r for r in records["RUN"] if isinstance(r, dict) and r.get("cycle") == cycle]
        print(f"cycle={cycle} apicalls={len(calls)} returns={len(rets)} "
              f"read_trace_valid={runs[0].get('read_trace_valid') if runs else None}")
        for ret in rets:
            seq = ret.get("seq")
            call = calls.get(seq) if isinstance(seq, int) else None
            caller_pc = call.get("caller_pc") if call else None
            caller = f"{caller_pc:#06x}" if isinstance(caller_pc, int) else "none"
            ret_pc = ret.get("ret_pc")
            ret_pc_text = f"{ret_pc:#06x}" if isinstance(ret_pc, int) else "none"
            reads = ret.get("reads")
            print(f"  seq={seq} caller_pc={caller} entry_mpr={call.get('mpr') if call else None} "
                  f"ret_pc={ret_pc_text} ret_kind={ret.get('ret_kind')} "
                  f"hit_instructions={len(reads) if isinstance(reads, list) else None} "
                  f"read_valid={ret.get('read_valid')}")
    for item in failures:
        print(f"FAIL {item}")
    if failures:
        raise SystemExit(1)
    print("PASS read trace valid with observed calls in both cycles")


if __name__ == "__main__":
    main()
