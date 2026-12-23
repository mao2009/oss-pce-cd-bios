"""Stage-6 entry baseline after the normal DEV boot IPL handoff (Issue #145 follow-up).

Real pinned Geargrafx, synthetic media only. NOT a System Card BIOS, NOT a
BIOS ABI, NOT release eligible.

The #1279 path already proves Stage 5 (IPLJMP control transfer). This test
measures the next boundary without inventing API behavior:

  normal DEV boot -> TOC INDEX 01 -> PUBLIC IPL loader -> IPLJMP
    -> synthetic IPL payload at $3000
       -> clear two sentinel bytes at $2F80/$2F81
       -> JSR <jump-table entry>
       -> write the sentinels only if the call returned
       -> bra self

- $1E (EX_GETVER) is the positive control: the DEV body returns, so the
  sentinels are written. This proves API dispatch works after the handoff.
- $02, $4A and $1D are currently fail-closed stubs. The expected result is a
  confirmed halt at `api_unimplemented` with X == slot, the sentinels still
  clear and the IPL result block showing a clean launch (code 0 / stage 8).

A trap result is NOT a success for the API. It records the current first-call
blocker for each slot; when a slot is implemented this baseline must be
updated deliberately rather than silently passing.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE))

import geargrafx_1279_ipl_connect as T  # noqa: E402
import geargrafx_1274_boot_transition as t  # noqa: E402
from api_halt_classify import API_UNIMPLEMENTED_HALT, classify, implemented_slots  # noqa: E402

PRES = 0x2F80
MARK_A = 0xAB
MARK_B = 0xCD
CONTROL = (0x1E, "ex_getver")
TRAPS = ((0x1D, "bm_files"),)
CONTROLS = (CONTROL, (0x02, "cd_base"), (0x4A, "key_bios_ex_memopen"))
# Sequential call chain grounded in the published real commercial prefix
# $02 -> $33 -> $4A (docs/g5-commercial-reobservation-2026-11-18.md). Synthetic
# media only: this proves the chain runs on the integrated DEV ROM, not that a
# commercial game boots.
SEQUENCE = (0x02, 0x33, 0x4A)
SEQ_COUNTER = 0x2F82
# CR48-02: record the $02 return code and the cells the DEV contract defines.
RES_CODE = 0x2F84
RES_HI = 0x2F85
RES_MID = 0x2F86
RES_LO = 0x2F87
RES_MAGIC = 0x2F88
RES_VALID = 0x2F89


def entry_of(slot: int) -> int:
    """DEV jump table: 3-byte JMP per slot at $E000 + slot*3 (tools/build_rom.py)."""
    return 0xE000 + slot * 3


def payload(entry: int) -> bytes:
    """Clear two sentinels, call `entry`, write them only on return, then halt."""
    code = bytes([
        0xA9, 0x00,              # lda #$00
        0x8D, PRES & 0xFF, PRES >> 8,        # sta $2F80
        0x8D, (PRES + 1) & 0xFF, (PRES + 1) >> 8,  # sta $2F81
        0x20, entry & 0xFF, entry >> 8,      # jsr entry
        0xA9, MARK_A, 0x8D, PRES & 0xFF, PRES >> 8,
        0xA9, MARK_B, 0x8D, (PRES + 1) & 0xFF, (PRES + 1) >> 8,
        0x80, 0xFE,              # bra self
    ])
    return code


def sequence_payload(entries) -> bytes:
    """Clear a counter, call each entry in order, increment after each return, halt."""
    code = bytearray([0xA9, 0x00, 0x8D, SEQ_COUNTER & 0xFF, SEQ_COUNTER >> 8])  # lda #0; sta
    for entry in entries:
        code += bytes([0x20, entry & 0xFF, entry >> 8])          # jsr entry
        code += bytes([0xEE, SEQ_COUNTER & 0xFF, SEQ_COUNTER >> 8])  # inc counter
    code += bytes([0x80, 0xFE])  # bra self
    return bytes(code)


def judge_sequence(records, halt: int, baseline: dict) -> dict:
    """Every call returned, the stack is balanced and MPRs match the no-op control."""
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    observed = []
    for run in records["RUN"]:
        t.check_halt_confirmation(run)
        block = T.ipl_block(run)
        if (block["code"], block["stage"]) != (0, 8):
            raise ValueError(f"{run['cycle']}: IPL did not launch cleanly: {block}")
        if run["reason"] != "ipl_payload_halt" or run["pc"] != halt:
            raise ValueError(f"{run['cycle']}: sequence stopped with {run['reason']} at {run['pc']:#x}")
        buffer = bytes.fromhex(run["buffer_hex"])
        counter = buffer[SEQ_COUNTER - t.BUFFER_BASE]
        if counter != len(SEQUENCE):
            raise ValueError(f"{run['cycle']}: only {counter} of {len(SEQUENCE)} calls returned")
        if run["sp"] != baseline["sp"]:
            raise ValueError(f"{run['cycle']}: SP {run['sp']:#x} != control {baseline['sp']:#x} (unbalanced)")
        if run["mpr"] != baseline["mpr"]:
            raise ValueError(f"{run['cycle']}: MPR {run['mpr']} != control {baseline['mpr']} (leaked)")
        observed.append({"cycle": run["cycle"], "reason": run["reason"], "pc": run["pc"],
                         "calls_returned": counter, "sp": run["sp"], "mpr": run["mpr"]})
    if observed[0] != {**observed[1], "cycle": "cold"}:
        raise ValueError(f"sequence cold and warm runs differ: {observed}")
    return observed[0] | {"cold_warm_identical": True}


def result_payload(entry: int) -> bytes:
    """Call `entry`, then copy A and the CD_BASE contract cells into the probe buffer."""
    code = bytearray([0x20, entry & 0xFF, entry >> 8])  # jsr entry
    code += bytes([0x8D, RES_CODE & 0xFF, RES_CODE >> 8])  # sta result code
    for source, target in ((0x2400, RES_HI), (0x2401, RES_MID), (0x2402, RES_LO),
                           (0x240B, RES_MAGIC), (0x240C, RES_VALID)):
        code += bytes([0xAD, source & 0xFF, source >> 8])  # lda source
        code += bytes([0x8D, target & 0xFF, target >> 8])  # sta target
    code += bytes([0x80, 0xFE])  # bra self
    return bytes(code)


def judge_result(records, halt: int, expected_lba: int) -> dict:
    """$02 must return A=0 and seed recbase0 with the selected INDEX01 LBA."""
    observed = []
    for run in records["RUN"]:
        t.check_halt_confirmation(run)
        block = T.ipl_block(run)
        if (block["code"], block["stage"]) != (0, 8):
            raise ValueError(f"{run['cycle']}: IPL did not launch cleanly: {block}")
        if run["reason"] != "ipl_payload_halt" or run["pc"] != halt:
            raise ValueError(f"{run['cycle']}: result probe stopped with {run['reason']} at {run['pc']:#x}")
        buffer = bytes.fromhex(run["buffer_hex"])
        get = lambda addr: buffer[addr - t.BUFFER_BASE]  # noqa: E731
        want = ((expected_lba >> 16) & 0x1F, (expected_lba >> 8) & 0xFF, expected_lba & 0xFF)
        got = (get(RES_HI), get(RES_MID), get(RES_LO))
        if get(RES_CODE) != 0:
            raise ValueError(f"{run['cycle']}: $02 returned A={get(RES_CODE):#x}, not success")
        if got != want:
            raise ValueError(f"{run['cycle']}: recbase0 {got} != INDEX01 {want}")
        if get(RES_MAGIC) != 0xA5 or not get(RES_VALID) & 0x01:
            raise ValueError(f"{run['cycle']}: recbase0 magic/valid not set")
        observed.append({"cycle": run["cycle"], "code": get(RES_CODE), "recbase0": list(got),
                         "magic": get(RES_MAGIC), "valid": get(RES_VALID)})
    if observed[0] != {**observed[1], "cycle": "cold"}:
        raise ValueError(f"$02 result cold and warm runs differ: {observed}")
    return observed[0] | {"cold_warm_identical": True, "expected_index01": expected_lba}


def sentinels(run) -> tuple:
    buffer = bytes.fromhex(run["buffer_hex"])
    at = PRES - t.BUFFER_BASE
    return buffer[at], buffer[at + 1]


def judge_records(records, symbols, slot: int, halt: int, stub: int, trap: bool) -> dict:
    if [run["cycle"] for run in records["RUN"]] != ["cold", "warm"]:
        raise ValueError("missing cold/warm runs")
    observed = []
    for run in records["RUN"]:
        cycle = run["cycle"]
        t.check_halt_confirmation(run)
        block = T.ipl_block(run)
        if (block["code"], block["stage"]) != (0, 8):
            raise ValueError(f"{cycle}: IPL did not launch cleanly: {block}")
        got = sentinels(run)
        if trap:
            verdict = classify(run, stub_address=stub, expected_slot=slot)
            if verdict["state"] != API_UNIMPLEMENTED_HALT:
                raise ValueError(f"{cycle}: slot ${slot:02X} did not trap as expected: {verdict}")
            if got != (0, 0):
                raise ValueError(f"{cycle}: slot ${slot:02X} returned (sentinels {got}); "
                                 "update this blocker baseline")
            if run["reason"] == "ipl_payload_halt" or run["pc"] == halt:
                raise ValueError(f"{cycle}: slot ${slot:02X} reached the payload halt")
        else:
            if run["reason"] != "ipl_payload_halt" or run["pc"] != halt:
                raise ValueError(f"{cycle}: control ${slot:02X} stopped with {run['reason']} "
                                 f"at {run['pc']:#x}, not the payload halt {halt:#x}")
            if got != (MARK_A, MARK_B):
                raise ValueError(f"{cycle}: control ${slot:02X} did not return (sentinels {got})")
        observed.append({"cycle": cycle, "reason": run["reason"], "pc": run["pc"], "x": run["x"],
                         "sentinels": list(got), "ipl": {"code": block["code"], "stage": block["stage"]}})
    if observed[0] != {**observed[1], "cycle": "cold"}:
        raise ValueError(f"${slot:02X}: cold and warm runs differ: {observed}")
    return observed[0] | {"cold_warm_identical": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("debug", "release"), default="debug")
    args = parser.parse_args()
    dev = ROOT / "build" / args.mode / "bios-dev"
    rom_path = dev / "dev-only-not-compatible-syscard3.pce"
    if not rom_path.is_file():
        raise SystemExit("BLOCKED: run make dev-rom first")
    rom_bytes = rom_path.read_bytes()
    symbols = t.parse_needed_labels(dev / "dev.lbl", T.NEEDED + ("api_unimplemented",))
    missing = [name for name in T.NEEDED + ("api_unimplemented",) if name not in symbols]
    if missing:
        raise ValueError(f"normal DEV boot is missing labels: {missing}")
    implemented = implemented_slots()
    if CONTROL[0] not in implemented:
        raise ValueError(f"control slot ${CONTROL[0]:02X} is no longer implemented; "
                         "the dispatch/return positive control is invalid")
    for slot, _name in TRAPS:
        if slot in implemented:
            raise ValueError(f"slot ${slot:02X} is now implemented; update this Stage-6 blocker baseline")
    out = ROOT / "build" / args.mode / "stage6-api-entry"
    out.mkdir(parents=True, exist_ok=True)
    probe = t.compile_probe(out, "geargrafx_cdread_probe.cpp", "geargrafx-stage6-api-entry-probe")
    results = {}
    baseline = None
    with tempfile.TemporaryDirectory(prefix="pce-stage6-") as tmp:
        folder = Path(tmp)
        for slot, name in (*CONTROLS, *TRAPS):
            code = payload(entry_of(slot))
            halt = 0x3000 + len(code) - 2
            labels = out / f"labels-{slot:02X}.txt"
            labels.write_text("".join(f"{key} {value:04x}\n" for key, value in symbols.items())
                              + f"ipl_payload_halt {halt:04x}\n", encoding="ascii")
            disc = T.build_ipl_disc(folder / name, T.INDEX01, payload=code)
            variant = folder / f"{name}.pce"
            variant.write_bytes(rom_bytes)
            records = t.execute(probe, variant, disc, labels, t.STEP_BUDGET)
            trap = slot not in (c[0] for c in CONTROLS)
            observed = judge_records(records, symbols, slot, halt, symbols["api_unimplemented"], trap)
            if slot == CONTROL[0]:
                baseline = {"sp": records["RUN"][0]["sp"], "mpr": records["RUN"][0]["mpr"]}
            results[name] = {"slot": f"${slot:02X}", "entry": f"${entry_of(slot):04X}",
                             "expected": "TRAP" if trap else "RETURN", **observed}
            print(f"{'TRAP' if trap else 'RETURN'} ${slot:02X} {name}: {observed['reason']} "
                  f"pc={observed['pc']:#x} x={observed['x']:#x} sentinels={observed['sentinels']}")
        if baseline is None:
            raise ValueError("control baseline was not captured")
        code = sequence_payload([entry_of(slot) for slot in SEQUENCE])
        halt = 0x3000 + len(code) - 2
        labels = out / "labels-sequence.txt"
        labels.write_text("".join(f"{key} {value:04x}\n" for key, value in symbols.items())
                          + f"ipl_payload_halt {halt:04x}\n", encoding="ascii")
        disc = T.build_ipl_disc(folder / "sequence", T.INDEX01, payload=code)
        variant = folder / "sequence.pce"
        variant.write_bytes(rom_bytes)
        records = t.execute(probe, variant, disc, labels, t.STEP_BUDGET)
        seq = judge_sequence(records, halt, baseline)
        results["sequence_02_33_4a"] = {"slots": [f"${s:02X}" for s in SEQUENCE], **seq}
        print(f"SEQUENCE {'->'.join(f'${s:02X}' for s in SEQUENCE)}: {seq['calls_returned']} calls returned, "
              f"sp={seq['sp']:#x}, mpr preserved, halt pc={seq['pc']:#x}")
        code = result_payload(entry_of(0x02))
        halt = 0x3000 + len(code) - 2
        labels = out / "labels-02-result.txt"
        labels.write_text("".join(f"{key} {value:04x}\n" for key, value in symbols.items())
                          + f"ipl_payload_halt {halt:04x}\n", encoding="ascii")
        disc = T.build_ipl_disc(folder / "result02", T.INDEX01, payload=code)
        variant = folder / "result02.pce"
        variant.write_bytes(rom_bytes)
        records = t.execute(probe, variant, disc, labels, t.STEP_BUDGET)
        res = judge_result(records, halt, T.INDEX01)
        results["result_02"] = res
        print(f"RESULT $02: A=0, recbase0={res['recbase0']} == INDEX01 ${T.INDEX01:X}, "
              f"magic=$A5 valid bit0, cold/warm identical")
    evidence = {
        "scope": "Stage-6 entry after normal DEV boot IPL handoff; API dispatch baseline",
        "mode": args.mode, "rom_sha256": hashlib.sha256(rom_bytes).hexdigest(),
        "geargrafx_revision": t.DEPENDENCIES["geargrafx"]["revision"],
        "api_unimplemented": f"${symbols['api_unimplemented']:04X}",
        "cases": results,
        "not_tested": ["genuine API ABI", "commercial media", "reference BIOS", "real hardware"],
        "status": "PASS", "stage": "6-entry", "abi": "UNVERIFIED",
        "release_eligible": False, "dev_callable": False,
    }
    (out / "evidence.json").write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")
    print(f"PASS Stage-6 entry baseline via real Geargrafx: {len(results)} cases (cold+warm); "
          "NOT compatible, NOT BIOS ABI, release_eligible=false")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(f"stage6 API-entry integration FAIL/BLOCKED: {error}") from error
