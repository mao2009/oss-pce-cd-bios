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
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(Path(__file__).resolve().parent)]
import geargrafx_api_entry as E  # noqa: E402
from geargrafx_api import compile_probe  # noqa: E402


WATCH_SLOT = 74                  # $4A is TABLE entry $E0DE; this driver observes only it
REQUIRED_CYCLES = ("cold", "warm")
WATCH_COUNTERS = ("watch_dropped", "watch_unmatched", "watch_anomaly", "watch_resync")


def check_read_trace(records):
    """Fail-closed read-trace verdict for one probe output.

    Returns a list of failure strings; an empty list means the observation is
    usable as evidence. A trace is usable only for the $4A watch slot with both
    cold and warm cycles present, every cycle's RUN read_trace_valid with the
    natural-path positive control fired and no dropped/unmatched/anomaly/resync
    watch records, at least one $4A call, and a one-to-one APICALL/RETURN
    correspondence by (cycle, seq) where every RETURN is read_valid and
    stack-correlated. An invalid observation and a zero-call observation are
    both failures, never "no reads found" success.
    """
    failures = []
    runs = records.get("RUN", [])
    if not runs:
        failures.append("no RUN records")
    seen_cycles = [run.get("cycle", "?") for run in runs]
    if len(seen_cycles) != len(set(seen_cycles)):
        failures.append("duplicate RUN cycle records")
    for required in REQUIRED_CYCLES:
        if required not in seen_cycles:
            failures.append(f"missing {required} cycle")
    for run in runs:
        cycle = run.get("cycle", "?")
        if run.get("watch_slot") != WATCH_SLOT:
            failures.append(f"{cycle}: watch_slot is not {WATCH_SLOT}")
        if run.get("read_trace_valid") is not True:
            failures.append(f"{cycle}: read_trace_valid is not true")
        if run.get("read_positive_control") is not True:
            failures.append(f"{cycle}: read positive control did not fire")
        for counter in WATCH_COUNTERS:
            if run.get(counter, 0) != 0:
                failures.append(f"{cycle}: {counter}={run.get(counter)}")
        if run.get("apicall_dropped", 0) != 0:
            failures.append(f"{cycle}: apicall_dropped={run.get('apicall_dropped')}")
        calls = [c for c in records.get("APICALL", []) if c.get("cycle") == cycle]
        rets = [r for r in records.get("RETURN", []) if r.get("cycle") == cycle]
        if not calls:
            failures.append(f"{cycle}: zero observed $4A calls")
        if not rets:
            failures.append(f"{cycle}: zero observed returns")
        call_seqs = [c.get("seq") for c in calls]
        ret_seqs = [r.get("seq") for r in rets]

        def duplicates(seqs):
            return sorted({seq for seq in seqs if seqs.count(seq) > 1})

        for seq in duplicates(call_seqs):
            failures.append(f"{cycle}: duplicate APICALL seq={seq}")
        for seq in duplicates(ret_seqs):
            failures.append(f"{cycle}: duplicate RETURN seq={seq}")
        for seq in ret_seqs:
            if seq not in call_seqs:
                failures.append(f"{cycle}: RETURN seq={seq} has no APICALL")
        for seq in call_seqs:
            if seq not in ret_seqs:
                failures.append(f"{cycle}: APICALL seq={seq} has no RETURN")
        for ret in rets:
            seq = ret.get("seq")
            if ret.get("read_valid") is not True:
                failures.append(f"{cycle}: seq={seq} read_valid is not true")
            if ret.get("ret_kind") != "correlated":
                failures.append(f"{cycle}: seq={seq} ret_kind={ret.get('ret_kind')!r}")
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
    # Structural summary only: no paths, names, hashes or memory values.
    for cycle in ("cold", "warm"):
        calls = {c["seq"]: c for c in records["APICALL"] if c["cycle"] == cycle}
        rets = [r for r in records["RETURN"] if r["cycle"] == cycle]
        runs = [r for r in records["RUN"] if r["cycle"] == cycle]
        print(f"cycle={cycle} apicalls={len(calls)} returns={len(rets)} "
              f"read_trace_valid={runs[0].get('read_trace_valid') if runs else None}")
        for r in rets:
            call = calls.get(r["seq"])
            caller = f"{call['caller_pc']:#06x}" if call else "none"
            entry_mpr = call["mpr"] if call else None
            print(f"  seq={r['seq']} caller_pc={caller} entry_mpr={entry_mpr} "
                  f"ret_pc={r['ret_pc']:#06x} ret_kind={r['ret_kind']} "
                  f"hit_instructions={len(r.get('reads', []))} read_valid={r.get('read_valid')}")
    for item in failures:
        print(f"FAIL {item}")
    if failures:
        raise SystemExit(1)
    print("PASS read trace valid with observed calls in both cycles")


if __name__ == "__main__":
    main()
