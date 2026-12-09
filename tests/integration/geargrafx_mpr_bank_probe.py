"""Issue #670 Phase 1: measure MPR2-3 bank selection and readback on the pinned Geargrafx core.

Synthetic ROMs only (tests/integration/mpr_bank_probe.s and cdrom_ram_64k_probe.s).
No commercial media, no reference BIOS, no JSR gate.
Prints the decoded table for cold and warm runs and asserts the expectations; exit non-zero on mismatch.

The 64 KiB probe writes and reads back every byte of banks $80-$87 with two
address-derived patterns (A = lo ^ hi ^ bank, B = (lo + 2*hi + bank) mod 256).
That gives full 64 KiB write/read coverage with an address-discriminating pattern
pair; its alias and bank-independence checks are sampled, and it is NOT exhaustive
memory-fault detection.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from environment import executable
from geargrafx_api import compile_probe
from geargrafx_cdread import execute

BANKS = list(range(0x80, 0x88))
RES_BASE = 0x2800
CD_RAM_WINDOW = 0x2000  # 8 KiB per CD RAM bank; 8 banks = 64 KiB


def pattern_a(lo: int, hi: int, bank: int) -> int:
    """Pattern A used by cdrom_ram_64k_probe.s: lo ^ hi ^ bank."""
    return (lo ^ hi ^ bank) & 0xFF


def pattern_b(lo: int, hi: int, bank: int) -> int:
    """Pattern B used by cdrom_ram_64k_probe.s: (lo + 2*hi + bank) mod 256."""
    return (lo + 2 * hi + bank) & 0xFF


def pattern_pair_injective() -> bool:
    """True iff (pattern_a, pattern_b) is unique over all 65536 (lo, hi) addresses.

    The bank is constant here (a per-bank comparison), so this covers address aliasing.
    """
    seen = set()
    for hi in range(256):
        for lo in range(256):
            seen.add((pattern_a(lo, hi, 0), pattern_b(lo, hi, 0)))
    return len(seen) == 256 * 256


def build_rom(out: Path, src_name: str = "mpr_bank_probe.s", cfg_name: str = "mpr_bank_probe.cfg",
              rom_name: str = "mpr-bank-probe") -> tuple[Path, Path]:
    out.mkdir(parents=True, exist_ok=True)
    src = Path(__file__).resolve().parent / src_name
    cfg = Path(__file__).resolve().parent / cfg_name
    obj, rom, lbl = out / f"{rom_name}.o", out / f"{rom_name}.pce", out / f"{rom_name}.lbl"
    subprocess.run([executable("ca65"), str(src), "-o", str(obj), "-g"], check=True)
    subprocess.run([executable("ld65"), "-C", str(cfg), "-o", str(rom), "-Ln", str(lbl), str(obj)], check=True)
    if rom.stat().st_size != 0x2000:
        raise ValueError("probe ROM is not 8 KiB")
    return rom, lbl


def labels_from(lbl: Path, out: Path) -> Path:
    names = []
    for line in lbl.read_text().splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == "al":
            addr, name = int(parts[1], 16), parts[2].lstrip(".")
            names.append(f"{name} {addr:04x}")
    path = out / "trace-labels.txt"
    path.write_text("\n".join(names) + "\n", encoding="ascii")
    return path


def decode(run) -> dict:
    buf = bytes.fromhex(run["buffer_hex"])
    res = buf[:32]  # the probe dump starts at $2800 = RES_BASE
    rows = []
    for i, bank in enumerate(BANKS):
        rows.append({"bank": f"{bank:02X}", "mpr2_readback": f"{res[i]:02X}",
                     "val_4000": f"{res[8 + i]:02X}", "val_5FFF": f"{res[16 + i]:02X}"})
    return {
        "cycle": run["cycle"], "reason": run["reason"], "pc": f"{run['pc']:04X}",
        "a": run["a"], "x": run["x"], "y": run["y"], "p": run["p"], "sp": run["sp"],
        "mpr": [f"{m:02X}" for m in run["mpr"]],
        "banks": rows,
        "boundary": {"5FFF_bank80": f"{res[24]:02X}", "6000_bank81": f"{res[25]:02X}", "mpr3_readback": f"{res[26]:02X}"},
        "alias": {"bank80_view_4002": f"{res[27]:02X}", "bank88_view_4002": f"{res[28]:02X}", "mpr2_when_88": f"{res[29]:02X}"},
        "sentinel": f"{res[31]:02X}",
    }


def check(d: dict) -> list:
    errs = []
    if d["reason"] != "cd_halt_ok":
        errs.append(f"{d['cycle']}: stopped with {d['reason']}, expected cd_halt_ok after the probe program")
    for i, row in enumerate(d["banks"]):
        bank = BANKS[i]
        if row["mpr2_readback"] != f"{bank:02X}":
            errs.append(f"{d['cycle']}: TMA readback {row['mpr2_readback']} != {bank:02X}")
        if row["val_4000"] != f"{bank ^ 0x5A:02X}":
            errs.append(f"{d['cycle']}: bank {bank:02X} $4000 {row['val_4000']} != {bank ^ 0x5A:02X}")
        if row["val_5FFF"] != f"{bank ^ 0xA5:02X}":
            errs.append(f"{d['cycle']}: bank {bank:02X} $5FFF {row['val_5FFF']} != {bank ^ 0xA5:02X}")
    if d["boundary"]["5FFF_bank80"] != "11":
        errs.append(f"{d['cycle']}: boundary $5FFF bank80 {d['boundary']['5FFF_bank80']} != 11")
    if d["boundary"]["6000_bank81"] != "22":
        errs.append(f"{d['cycle']}: boundary $6000 bank81 {d['boundary']['6000_bank81']} != 22")
    if d["boundary"]["mpr3_readback"] != "81":
        errs.append(f"{d['cycle']}: MPR3 readback {d['boundary']['mpr3_readback']} != 81")
    # Alias observations at ONE offset ($4002) only: bank $88 writes were not retained and bank $80 saw no $33.
    if d["alias"]["bank80_view_4002"] != "00":
        errs.append(f"{d['cycle']}: bank80 view of $4002 {d['alias']['bank80_view_4002']} != 00 (alias observed)")
    if d["alias"]["bank88_view_4002"] != "FF":
        errs.append(f"{d['cycle']}: bank88 view of $4002 {d['alias']['bank88_view_4002']} != FF (write retained)")
    if d["sentinel"] != "C3":
        errs.append(f"{d['cycle']}: sentinel {d['sentinel']} != C3 (program did not reach halt)")
    return errs


def decode_64k(run) -> dict:
    """Decode the exhaustive probe's $2800 result area (one cold/warm run)."""
    res = bytes.fromhex(run["buffer_hex"])
    match_a = [res[8 + i] | (res[24 + i] << 8) for i in range(8)]
    match_b = [res[16 + i] | (res[32 + i] << 8) for i in range(8)]
    return {
        "cycle": run["cycle"], "reason": run["reason"], "pc": f"{run['pc']:04X}",
        "mpr": [f"{m:02X}" for m in run["mpr"]],
        "magic": f"{res[0]:02X}", "version": res[1], "status": f"{res[2]:02X}",
        "mpr_switch_failure_mask": f"{res[3]:02X}",
        "matched_a": match_a, "matched_a_total": sum(match_a),
        "matched_b": match_b, "matched_b_total": sum(match_b),
        "mpr3_page_matched": res[40] | (res[41] << 8),
        "first_mismatch": {"pattern": res[42], "bank": f"{res[43]:02X}", "page": res[44],
                           "offset": f"{res[45]:02X}", "expected": f"{res[46]:02X}", "got": f"{res[47]:02X}"},
        "bank_independence": [f"{v:02X}" for v in res[48:56]],
        "boundary": {"5FFF_mpr2_80": f"{res[56]:02X}", "6000_mpr3_81": f"{res[57]:02X}",
                     "5FFF_mpr2_81": f"{res[58]:02X}", "6000_mpr3_80": f"{res[59]:02X}"},
        "mpr_switch": {"mpr2_after_84": f"{res[60]:02X}", "mpr3_after_85": f"{res[61]:02X}",
                       "mpr3_after_mpr2_switch": f"{res[62]:02X}", "mpr2_after_mpr3_switch": f"{res[63]:02X}"},
        "alias": {"4000_via_mpr2": f"{res[64]:02X}", "6000_via_mpr3": f"{res[65]:02X}",
                  "4000_after_mpr3_write": f"{res[66]:02X}", "6000_after_mpr3_write": f"{res[67]:02X}"},
        "out_of_contract_88": {"4000_before": f"{res[68]:02X}", "4000_after_write": f"{res[69]:02X}",
                               "5000_after_write": f"{res[70]:02X}", "5FFF_after_write": f"{res[71]:02X}",
                               "bank80_4000_after": f"{res[72]:02X}"},
        "sentinel": f"{res[73]:02X}",
    }


def check_64k(d: dict) -> list:
    errs = []
    if d["reason"] != "cd_halt_ok":
        errs.append(f"{d['cycle']}: stopped with {d['reason']}, expected cd_halt_ok")
    if d["magic"] != "A5" or d["version"] != 1:
        errs.append(f"{d['cycle']}: bad result header magic={d['magic']} version={d['version']}")
    if d["sentinel"] != "C3":
        errs.append(f"{d['cycle']}: sentinel {d['sentinel']} != C3 (program did not reach halt)")
    if d["status"] != "3F":
        errs.append(f"{d['cycle']}: status {d['status']} != 3F (a phase did not complete)")
    if d["mpr_switch_failure_mask"] != "00":
        errs.append(f"{d['cycle']}: MPR switch failure mask {d['mpr_switch_failure_mask']} != 00")
    for pattern, counts in (("A", d["matched_a"]), ("B", d["matched_b"])):
        for i, count in enumerate(counts):
            if count != CD_RAM_WINDOW:
                errs.append(f"{d['cycle']}: pattern {pattern} bank {0x80 + i:02X} matched {count}/{CD_RAM_WINDOW}")
    if d["mpr3_page_matched"] != 256:
        errs.append(f"{d['cycle']}: MPR3 page matched {d['mpr3_page_matched']}/256")
    bi = d["bank_independence"]
    if len(set(bi)) != 8 or bi[4] != "AA":
        errs.append(f"{d['cycle']}: bank independence readout {bi} (want 8 distinct values with bank 84 = AA)")
    # The patterns are derived from the logical CPU address, so the expected values
    # below are measured consequences of the formulas, not new contracts.
    expected_boundary = {"5FFF_mpr2_80": "5F", "6000_mpr3_81": "60",
                         "5FFF_mpr2_81": f"{pattern_b(0xFF, 0x5F, 0x81):02X}",
                         "6000_mpr3_80": f"{pattern_b(0x00, 0x40, 0x80):02X}"}
    for key, want in expected_boundary.items():
        if d["boundary"][key] != want:
            errs.append(f"{d['cycle']}: boundary {key} {d['boundary'][key]} != {want}")
    # Initial MPR invariant test: MPR2=$84/MPR3=$85, then switch one and read the other back.
    expected_switch = {"mpr2_after_84": "84", "mpr3_after_85": "85",
                       "mpr3_after_mpr2_switch": "85", "mpr2_after_mpr3_switch": "86"}
    for key, want in expected_switch.items():
        if d["mpr_switch"][key] != want:
            errs.append(f"{d['cycle']}: MPR switch state {key} {d['mpr_switch'][key]} != {want}")
    expected_alias = {"4000_via_mpr2": "AA", "6000_via_mpr3": "AA",
                      "4000_after_mpr3_write": "55", "6000_after_mpr3_write": "55"}
    for key, want in expected_alias.items():
        if d["alias"][key] != want:
            errs.append(f"{d['cycle']}: alias {key} {d['alias'][key]} != {want}")
    ooc = d["out_of_contract_88"]
    # Observation only: bank $88 is outside the 64 KiB contract. Pin only the sampled
    # offsets the probe recorded ($4000 write retained?, bank-$80 $4000 unchanged);
    # $5000/$5FFF are decoded but not asserted, so this is not a full-bank claim and
    # never a new contract for the window's read values.
    if ooc["4000_after_write"] != ooc["4000_before"]:
        errs.append(f"{d['cycle']}: $88 $4000 write was retained ({ooc['4000_before']} -> {ooc['4000_after_write']})")
    if ooc["bank80_4000_after"] != f"{pattern_b(0x00, 0x40, 0x80):02X}":
        errs.append(f"{d['cycle']}: $88 writes changed bank $80 $4000 ({ooc['bank80_4000_after']} != pattern B value)")
    if d["first_mismatch"]["pattern"] != 0xFF:
        errs.append(f"{d['cycle']}: first mismatch recorded {d['first_mismatch']} despite full match counts")
    return errs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("debug", "release"), default="debug")
    args = parser.parse_args()
    out = ROOT / "build" / args.mode / "mpr-bank-probe"
    rom, lbl = build_rom(out)
    labels = labels_from(lbl, out)
    probe = compile_probe(out, "geargrafx_cdread_probe.cpp", "geargrafx-mpr-bank-probe")
    records = execute(probe, rom, None, labels, 200_000, None)
    decoded = [decode(run) for run in records["RUN"]]
    errors = [e for d in decoded for e in check(d)]
    result = {"scope": "synthetic MPR/bank probe; DEV only", "rom_sha256": records["rom_sha256"],
              "runs": decoded, "errors": errors, "status": "PASS" if not errors else "FAIL"}
    (out / "mpr-bank-probe.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if errors:
        raise SystemExit("FAIL: " + "; ".join(errors[:5]))
    print("PASS mpr/bank probe on pinned Geargrafx (cold+warm)")

    rom64, lbl64 = build_rom(out, "cdrom_ram_64k_probe.s", "cdrom_ram_64k_probe.cfg", "cdrom-ram-64k-probe")
    labels64 = labels_from(lbl64, out)
    records64 = execute(probe, rom64, None, labels64, 20_000_000, None)
    decoded64 = [decode_64k(run) for run in records64["RUN"]]
    if len(decoded64) != 2 or [d["cycle"] for d in decoded64] != ["cold", "warm"]:
        raise ValueError(f"expected one cold and one warm 64 KiB run, got {[d['cycle'] for d in decoded64]}")
    errors64 = [e for d in decoded64 for e in check_64k(d)]
    result64 = {"scope": "synthetic exhaustive 64 KiB CD-ROM RAM probe; DEV only",
                "rom_sha256": records64["rom_sha256"], "runs": decoded64,
                "errors": errors64, "status": "PASS" if not errors64 else "FAIL"}
    (out / "cdrom-ram-64k-probe.json").write_text(json.dumps(result64, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result64, indent=2))
    if errors64:
        raise SystemExit("FAIL: " + "; ".join(errors64[:5]))
    print("PASS exhaustive 64 KiB CD-ROM RAM probe on pinned Geargrafx (cold+warm)")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"mpr-bank-probe FAIL/BLOCKED: {error}") from error
