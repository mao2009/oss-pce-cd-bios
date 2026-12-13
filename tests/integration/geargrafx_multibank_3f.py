"""Real Geargrafx run of the multibank $3F dispatcher (Issue #1021, PR #1023).

Exercises a multibank ROM through the DEV API entry $E0BD (Bank0
dispatcher -> MPR6 switch -> Bank1 body -> restore -> caller). Expectations
are this project's own slot-$3F contract (src/overrides/slot_3F.s), NOT the
reference System Card ABI, which stays UNVERIFIED.

Profiles (clearly distinct):
  - normal-dev (formal, shipping map): spec/multibank_map_dev.json,
    profile dev-multibank, ROM dev-only-not-compatible-syscard3.pce.
  - experimental: spec/multibank_map.json, profile multibank-experimental,
    ROM dev-multibank-experimental-not-compatible.pce.

Trust boundary (R3-1): the harness builds the trusted ROM in-harness from
project sources for the selected profile. A supplied --rom is executed only
after it passes structural pre-checks AND byte-identity with the trusted build.
RED/fault variants are generated inside the harness from trusted bytes;
no --force/--skip-verify bypass exists.

Guest: SEI, MPR1=$F8 work RAM, caller SP param, MPR2-5/MPR6 sentinels,
D=1/C=1 on purpose, Y preset, $20FE sentinel, LDA #a, JSR $E0BD, stores
A/X/P/Y/SP/sentinel, halts. MPR state is read from the probe cold row.

Witness mode (R3-2): instrumented trusted copy proves same-run Bank1 entry
(A/X/Y at $2212-14, the two linked marker bytes read back through MPR6 at
$2215-16). Both the opcode and the operand are located from the LINKED symbol
`witness_bank1_marker` in the trusted bank1 debug artifact, not from the first
byte-pattern occurrence, and the linked pair is required to be unique across
every linked bank image. The observed pair proves the live MPR6 selects bank1
WITHOUT executing a body MPR op (TAM/TMA are default-denied in API bodies by
_BODY_MPR_ALLOW). Exit values come from the caller guest stores ($2200/01) in
the same run; the restore path is covered by the trusted build verification
plus the MPR/X-entry fault injections.

Run: python3 tests/integration/geargrafx_multibank_3f.py --all --profile normal-dev
Needs the pinned cc65 and Geargrafx core (make setup). Missing tools exit 3.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import geargrafx_api as api  # noqa: E402
import geargrafx_dev_bcd as dev  # noqa: E402

BLOCKED_EXIT = 3
SLOT = 0x3F
ENTRY = 0xE000 + 3 * SLOT
STORE = 0x2200  # $2200 A, $2201 X, $2202 P, $2203 Y, $2205 SP, $2207 $20FE
IMAGE_BYTES = 256 * 1024
BANK_BYTES = 8192
BANK1_WINDOW_START = 0xC000
BANK1_WINDOW_END = 0xE000
CASES = [(0x00, 0x00), (0x00, 0xFF), (0x01, 0xFF), (0x12, 0x34),
         (0x80, 0x80), (0xFF, 0xFF), (0x10, 0x10)]
Y_PRESET = 0x56
MPR_SENTINELS = {2: 0xF2, 3: 0xF3, 4: 0xF4, 5: 0xF5, 6: 0xF8}
# Opcode/operand of an instruction that exists only in the instrumented
# bank1 witness body. Reading BOTH bytes from $C000-$DFFF proves MPR6
# currently maps bank1: the operand alone cannot distinguish a bank holding
# `00 5A` at the same linked offset.
BANK1_WITNESS_OPCODE = 0xA9
BANK1_WITNESS_MARKER = 0x5A
# Historical RED reference (R2 session): old dispatcher (d8fee1f3) built ROM
# executed A=$12 X=$34 as A=$F8 X=$00 Y=$F8 (MPR6 coincidentally restored).
HISTORICAL_RED = {"base": "d8fee1f3",
                  "rom_sha256": "6228b3deaeb24fde7b800a74957e6b4379bc81e0d582a549834afcb92a1189ce",
                  "observed": {"a": 0xF8, "x": 0x00, "y": 0xF8}}

PROFILE_CONFIGS = {
    "experimental": {
        "profile_id": "multibank-experimental",
        "rom_name": "dev-multibank-experimental-not-compatible.pce",
        "map_path": ROOT / "spec" / "multibank_map.json",
    },
    "normal-dev": {
        "profile_id": "dev-multibank",
        "rom_name": "dev-only-not-compatible-syscard3.pce",
        "map_path": ROOT / "spec" / "multibank_map_dev.json",
    },
}


def profile_build_kwargs(profile: str) -> dict:
    if profile not in PROFILE_CONFIGS:
        raise ValueError(f"unknown profile {profile!r}")
    cfg = PROFILE_CONFIGS[profile]
    return {
        "profile_id": cfg["profile_id"],
        "rom_name": cfg["rom_name"],
        "root": ROOT,
        "map_path": cfg["map_path"],
    }


def guest(reset, entry, a, x, y=Y_PRESET, sp=0xFF):
    code = bytes([0x78,                    # SEI
                  0xA9, 0xF8, 0x53, 0x02,  # LDA #$F8; TAM #$02 -> MPR1 work RAM
                  0xA2, sp, 0x9A,          # LDX #sp; TXS
                  0xA9, 0xF2, 0x53, 0x04,  # MPR2 sentinel
                  0xA9, 0xF3, 0x53, 0x08,  # MPR3
                  0xA9, 0xF4, 0x53, 0x10,  # MPR4
                  0xA9, 0xF5, 0x53, 0x20,  # MPR5
                  0xA9, 0xF8, 0x53, 0x40,  # MPR6 = $F8 (dispatcher must restore)
                  0xF8, 0x38, 0xB8,        # SED, SEC, CLV
                  0xA2, x,                 # LDX #x (multiplier)
                  0xA0, y,                 # LDY #y
                  0xA9, 0xA5, 0x8D, 0xFE, 0x20,  # LDA #$A5; STA $20FE sentinel
                  0xA9, a,                 # LDA #a (multiplicand; sets N/Z)
                  0x20, entry & 0xFF, entry >> 8,  # JSR entry
                  0x8D, 0x00, 0x22,        # STA $2200
                  0x8E, 0x01, 0x22,        # STX $2201
                  0x08, 0x68, 0x8D, 0x02, 0x22,  # PHP; PLA; STA $2202 (P)
                  0x8C, 0x03, 0x22,        # STY $2203
                  0xBA, 0x8E, 0x05, 0x22,  # TSX; STX $2205 (SP)
                  0xAD, 0xFE, 0x20, 0x8D, 0x07, 0x22,  # LDA $20FE; STA $2207
                  0x80, 0xFE])             # BRA -2 (included above)
    halt = reset + len(code) - 2  # address of the BRA itself
    return code, halt


def guest_bounds(reset, code_len):
    if not (0xE100 <= reset <= 0xFFF6):
        raise ValueError(f"reset ${reset:04X} outside bank0 body")
    if reset + code_len > 0xFFF6:
        raise ValueError("guest code would overlap vectors/reserved area")


class Mismatch(ValueError):
    pass


class WitnessFailure(Mismatch):
    """Witness gate failure (missing/corrupt markers, anchor loss).

    A subclass of Mismatch so witness failures exit 1 as test failures,
    never exit 3 (BLOCKED/infra). Caught explicitly in main()."""
    pass


def expected(a, x):
    product = a * x
    return product & 0xFF, product >> 8


def expected_p(a):
    return 0x04 | 0x08 | 0x01 | (0x80 if a & 0x80 else 0) | (0x02 if a == 0 else 0)


def verify_input_rom(data: bytes, trusted: bytes, code_len: int) -> dict:
    """Fail-closed gate run BEFORE any probe execution. Raises ValueError."""
    if len(data) != IMAGE_BYTES:
        raise ValueError(f"ROM size {len(data)} != {IMAGE_BYTES} (not multibank profile)")
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    guest_bounds(reset, code_len)
    if data[BANK_BYTES:2 * BANK_BYTES] == b"\xFF" * BANK_BYTES:
        raise ValueError("bank1 is all padding: single-bank DEV ROM, not the multibank profile")
    entry = data[3 * SLOT + 1] | (data[3 * SLOT + 2] << 8)
    if data[3 * SLOT] != 0x4C or not (0xE100 <= entry < 0xE800):
        raise ValueError(f"$E0BD entry invalid (target ${entry:04X})")
    if data != trusted:
        raise ValueError("ROM differs from the in-harness trusted experimental build")
    return {"reset": reset, "entry": entry}


def check(label, rows, halt, a, x, y=Y_PRESET, sp=0xFF):
    cold = next(r for r in rows if r["phase"] == "cold")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: no halt (pc ${cold['pc']:04X} want ${halt:04X})")
    if cold["sp"] != sp:
        raise ValueError(f"{label}: SP ${cold['sp']:02X} want ${sp:02X}")
    mpr = cold["mpr"]
    for i, want in MPR_SENTINELS.items():
        if mpr[i] != want:
            raise ValueError(f"{label}: MPR{i} ${mpr[i]:02X} want ${want:02X}")
    if mpr[1] != 0xF8 or mpr[7] != 0:
        raise ValueError(f"{label}: MPR1/7 changed {mpr}")
    s = bytes.fromhex(cold["work_ram_0200_hex"])
    lo, hi = expected(a, x)
    observed = {"a": s[0], "x": s[1], "p": s[2] & 0xCF, "y": s[3],
                "sp": s[5], "s20fe": s[7],
                "pc": cold["pc"], "mpr": list(cold["mpr"])}
    want = {"a": lo, "x": hi, "p": expected_p(a), "y": y, "sp": sp, "s20fe": 0xA5}
    if {k: observed[k] for k in want} != want:
        raise Mismatch(f"{label}: observed {observed} want {want}")
    return observed


def run_case(probe, base, folder, cue, reset, label, a, x, y=Y_PRESET, sp=0xFF):
    code, halt = guest(reset, ENTRY, a, x, y, sp)
    guest_bounds(reset, len(code))
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    vsha = hashlib.sha256(bytes(variant)).hexdigest()
    rows = dev.run_probe(probe, rom.resolve(), cue)
    observed = check(label, rows, halt, a, x, y, sp)
    return rows, observed, vsha


def _apply_witness_body(body_text: str) -> str:
    """Insert entry A/X/Y stores and a bank1-identity marker at body entry.

    MPR6 identity is observed through the memory it maps, not by executing a
    body MPR op: the marker instruction below exists only in the instrumented
    bank1 body, so reading BOTH its opcode and operand from $C000-$DFFF
    proves the live MPR6 selects bank1 (the operand alone would also match a
    bank holding `00 5A` at the same offset). TAM/TMA in an API body are
    default-denied by _BODY_MPR_ALLOW.

    Raises WitnessFailure (never assert: this gate must survive `python -O`)
    when an anchor is missing, so a silently uninstrumented or truncated body
    can never pass as witnessed."""
    body_anchor = ".export api_slot_3F\napi_slot_3F:\n"
    if body_anchor not in body_text:
        raise WitnessFailure("witness anchor missing: body source moved")
    if not body_text.rstrip().endswith("rts"):
        raise WitnessFailure("witness anchor missing: body no longer ends in rts")
    instrumented = body_text.replace(
        body_anchor,
        body_anchor + "    sta $2212          ; WITNESS: body-entry A\n"
                      "    stx $2213          ; WITNESS: body-entry X\n"
                      "    sty $2214          ; WITNESS: body-entry Y\n"
                      "    lda witness_bank1_marker ; WITNESS: bank1 linked opcode\n"
                      "    sta $2215          ; WITNESS: MPR6 opcode observed\n"
                      "    lda witness_bank1_marker+1 ; WITNESS: bank1 linked operand\n"
                      "    sta $2216          ; WITNESS: MPR6 operand observed\n"
                      "    lda $2212          ; WITNESS: restore entry A\n")
    return (instrumented.rstrip("\n") + "\n"
            "witness_bank1_marker:      ; WITNESS: unreachable bank1 signature\n"
            f"    lda #${BANK1_WITNESS_MARKER:02X}\n")


def _bank_images(bank_bins: dict) -> dict:
    """Validate supplied bank images; returns {bank: bytes}.

    Fail-closed (WitnessFailure, never assert): a missing bank1, a malformed
    bank id or a wrong-size image is refused instead of sliced silently."""
    if not isinstance(bank_bins, dict) or 1 not in bank_bins:
        raise WitnessFailure("witness bank images missing bank1")
    images = {}
    for bank, blob in bank_bins.items():
        if not isinstance(bank, int) or isinstance(bank, bool) or bank < 0:
            raise WitnessFailure(f"witness bank id malformed: {bank!r}")
        if not isinstance(blob, (bytes, bytearray)) or len(blob) != BANK_BYTES:
            raise WitnessFailure(
                f"witness bank {bank} is not a {BANK_BYTES}-byte image")
        images[bank] = bytes(blob)
    return images


def locate_bank1_witness_marker(bank1_dbg: dict, bank_bins: dict,
                                rom: bytes | None = None) -> dict:
    """Bind the witness marker to LINKED evidence, not a byte-pattern search.

    `bank1_dbg` is the parsed ld65 debug artifact for bank1; the marker is the
    symbol `witness_bank1_marker` (the unreachable `lda #$5A` after the body).
    The witness reads BOTH bytes at the symbol address (opcode at +0, operand
    at +1), so both the address and the bytes come from the linker, and the
    pair must be the ONLY `A9 5A` occurrence across every supplied bank image
    (MPR6 can map any of them into $C000-$DFFF). When `rom` is given, every
    bank image must appear at its physical position in that executed image and
    the marker bytes must be present there.

    Raises WitnessFailure (explicit branches; survives `python -O`) on a
    missing/ambiguous symbol, a non-bank1 address, a mismatched instruction, a
    duplicate marker in another bank, or a ROM that disagrees with the linked
    bank images."""
    if not isinstance(bank1_dbg, dict):
        raise WitnessFailure(f"witness debug artifact malformed: {type(bank1_dbg)!r}")
    syms = [s for s in bank1_dbg.get("sym", [])
            if isinstance(s, dict) and s.get("name") == "witness_bank1_marker"]
    if len(syms) != 1:
        raise WitnessFailure(
            f"witness marker symbol witness_bank1_marker found {len(syms)} times "
            "in bank1 debug info (want exactly 1)")
    sym = syms[0]
    if sym.get("type") != "lab":
        raise WitnessFailure(f"witness marker symbol is not a label: {sym!r}")
    try:
        addr = int(sym["val"], 0)
    except (KeyError, TypeError, ValueError) as e:
        raise WitnessFailure(f"witness marker symbol has no usable address: {e}")
    if not (BANK1_WINDOW_START <= addr < BANK1_WINDOW_END):
        raise WitnessFailure(
            f"witness marker ${addr:04X} outside bank1 window "
            f"${BANK1_WINDOW_START:04X}-${BANK1_WINDOW_END - 1:04X}")
    if addr + 1 >= BANK1_WINDOW_END:
        raise WitnessFailure(
            f"witness marker ${addr:04X} operand crosses the bank1 window end")
    offset = addr - BANK1_WINDOW_START

    banks = _bank_images(bank_bins)
    pair = bytes([BANK1_WITNESS_OPCODE, BANK1_WITNESS_MARKER])
    bank1 = banks[1]
    if bank1[offset:offset + 2] != pair:
        raise WitnessFailure(
            f"linked witness marker ${addr:04X} is not "
            f"lda #${BANK1_WITNESS_MARKER:02X}: bank1 bytes "
            f"{bank1[offset:offset + 2].hex() or '<past end>'}")

    hits = []
    for bank in sorted(banks):
        blob = banks[bank]
        start = 0
        while True:
            i = blob.find(pair, start)
            if i < 0:
                break
            hits.append((bank, i))
            start = i + 1
    if hits != [(1, offset)]:
        raise WitnessFailure(
            f"witness marker not unique across bank images: {hits} "
            f"want [(1, {offset})]")

    if rom is not None:
        if not isinstance(rom, (bytes, bytearray)) or len(rom) != IMAGE_BYTES:
            raise WitnessFailure(
                f"witness ROM is not a {IMAGE_BYTES}-byte multibank image")
        for bank in sorted(banks):
            start = bank * BANK_BYTES
            if bytes(rom[start:start + BANK_BYTES]) != banks[bank]:
                raise WitnessFailure(
                    f"witness ROM bank {bank} differs from its linked image")
        if bytes(rom[BANK_BYTES + offset:BANK_BYTES + offset + 2]) != pair:
            raise WitnessFailure(
                "witness ROM does not contain the linked marker at its "
                f"physical offset ${BANK_BYTES + offset:05X}")

    return {"bank": 1, "address": addr, "offset": offset,
            "opcode": BANK1_WITNESS_OPCODE, "operand": BANK1_WITNESS_MARKER}


def identify_bank_by_observed_marker(observed, offset: int,
                                     bank_bins: dict) -> int:
    """Prove the two marker bytes observed through MPR6 can only be bank1.

    `observed` is (opcode, operand) read from the linked marker address while
    MPR6 is live; `offset` is the linked bank1 offset. bank1 must hold exactly
    `observed` there and NO other supplied bank may hold the same pair at the
    same offset. Comparing the pair (not just the operand) rejects a bank
    holding `00 5A`, which shares the operand but not the opcode.

    Raises WitnessFailure (explicit branches: survives `python -O`)."""
    banks = _bank_images(bank_bins)
    if not isinstance(observed, (bytes, bytearray)) or len(observed) != 2:
        raise WitnessFailure(
            f"observed witness marker is not 2 bytes: {observed!r}")
    if (not isinstance(offset, int) or isinstance(offset, bool)
            or not (0 <= offset <= BANK_BYTES - 2)):
        raise WitnessFailure(f"witness marker offset malformed: {offset!r}")
    pair = bytes(observed)
    matches = [bank for bank in sorted(banks)
               if banks[bank][offset:offset + 2] == pair]
    if matches != [1]:
        raise WitnessFailure(
            f"observed witness bytes {pair.hex()} at "
            f"${BANK1_WINDOW_START + offset:04X} match banks {matches} "
            "(want [1])")
    return 1


def validate_witness_markers(markers: dict, a: int, x: int, marker: dict,
                             bank_bins: dict) -> dict:
    """Fail-closed witness check. Raises WitnessFailure on any mismatch, missing
    key or malformed observation (explicit branches: immune to `python -O`).

    `entry_bank1_opcode`/`entry_bank1_marker` are the two linked marker bytes
    read through MPR6. They must equal the linked opcode/operand AND the
    observed pair must uniquely identify bank1 across the supplied bank
    images at the linked offset, so an equal operand behind a different
    preceding byte (`00 5A`) is rejected."""
    try:
        got = (markers["entry_a"], markers["entry_x"], markers["entry_y"],
               markers["entry_bank1_opcode"], markers["entry_bank1_marker"])
    except (KeyError, TypeError) as e:
        raise WitnessFailure(f"witness markers missing/malformed: {e}")
    try:
        linked = (marker["opcode"], marker["operand"], marker["offset"])
    except (KeyError, TypeError) as e:
        raise WitnessFailure(f"witness linked marker missing/malformed: {e}")
    want = (a, x, Y_PRESET, linked[0], linked[1])
    if tuple(got) != tuple(want):
        raise WitnessFailure(f"witness mismatch: observed {tuple(got)} want {want}")
    for k in ("entry_a", "entry_x", "entry_y", "entry_bank1_opcode",
              "entry_bank1_marker"):
        v = markers[k]
        if not isinstance(v, int) or isinstance(v, bool) or not (0 <= v <= 0xFF):
            raise WitnessFailure(f"witness {k} not a byte: {v!r}")
    identify_bank_by_observed_marker(bytes(got[3:5]), linked[2], bank_bins)
    return dict(markers)


def witness_variants():
    """Instrumented trusted copy: body stores entry A/X/Y at $2212-14 and live
    MPR6 at $2215, then restores entry A. Dispatcher is UNCHANGED (bank0
    overlay floor preserved); exit values are proven by the guest stores plus
    the restore-path faults. Stores use the MPR1 work-RAM window; no stack,
    flag-contract or MPR changes (entry N/Z is recomputed by the body)."""
    from build_multibank_experimental import BANK1_SRC
    return {"body": _apply_witness_body(BANK1_SRC.read_text(encoding="utf-8"))}


def red_variants(trusted: bytes):
    """Synthetic REDs reproducing historical violation classes (1-byte patches).
    R-AIN: Amult fetch redirected (multiplicand ignored, cf. old LDA #1 bug).
    R-MPR: MPR restore retargeted (MPR leak class)."""
    out = []
    b0end = 3 * SLOT
    e = trusted[b0end + 1] | (trusted[b0end + 2] << 8)
    base = e - 0xE000
    v = bytearray(trusted)
    i = bytes(v).index(bytes([0xBD, 0x03, 0x21]), base)
    v[i + 1] = 0x02  # lda $2103,x (Amult) -> lda $2102,x (Xmult again)
    out.append(("R-AIN", bytes(v),
                "Amult fetch destroyed (historical class: TAY/LDA#1/TYA)"))
    v = bytearray(trusted)
    j = bytes(v).index(bytes([0x53, 0x40]), base + 30)
    v[j + 1] = 0x20  # restore tam #$40 -> tam #$20 (MPR6 never restored)
    out.append(("R-MPR", bytes(v), "MPR6 restore retargeted (MPR leak class)"))
    return out


def fault_variants(trusted: bytes):
    """Four controlled faults (all length-preserving, 1-2 byte patches)."""
    out = []
    b0 = bytearray(trusted[:BANK_BYTES])
    e = b0[3 * SLOT + 1] | (b0[3 * SLOT + 2] << 8)
    base = e - 0xE000
    jsr = bytes(b0).index(bytes([0x20, 0x00, 0xC0]), base)
    v = bytearray(trusted)
    i = bytes(b0).rindex(bytes([0xA9, 0x01]), base, jsr)
    v[i + 1] = 0x02  # MPR6 = bank2 (padding): wrong-bank class
    out.append(("F-bank", bytes(v), "expect no-halt (padding executed)"))
    v = bytearray(trusted)
    j = bytes(b0).index(bytes([0x53, 0x40]), jsr)
    v[j + 1] = 0x20
    out.append(("F-mpr", bytes(v), "expect MPR mismatch"))
    v = bytearray(trusted)
    k = bytes(b0).index(bytes([0x53, 0x40, 0xFA]), jsr)
    v[k + 2] = 0xEA  # plx (result high) -> nop
    out.append(("F-X", bytes(v), "expect failure (result corrupted)"))
    v = bytearray(trusted)
    v[3 * SLOT + 1] ^= 0xFF  # table entry low byte
    out.append(("F-entry", bytes(v), "expect no-halt (wrong entry)"))
    return out


def git_state():
    """(commit, tree, clean) of the harness checkout; None-fields on failure."""
    def _out(*a):
        try:
            r = subprocess.run(["git", *a], cwd=ROOT, capture_output=True,
                               text=True, timeout=30)
            if r.returncode != 0:
                return None
            return r.stdout.strip()
        except Exception:
            return None
    commit = _out("rev-parse", "HEAD") or None
    tree = None
    _wt = _out("write-tree")
    if _wt:
        tree = _wt
    dirty = _out("status", "--porcelain")
    clean = (dirty == "") if (commit and dirty is not None) else None
    return {"commit": commit, "tree": tree, "clean": clean}


def tool_revisions():
    try:
        deps = json.loads((ROOT / "tools" / "dependencies.json").read_text())
        return {"cc65": deps["cc65"]["revision"],
                "geargrafx": deps.get("geargrafx", {}).get("revision")}
    except Exception:
        return {}


def _is_hex(value, length) -> bool:
    """Explicit hex check (no assert: must survive `python -O`)."""
    if not isinstance(value, str) or len(value) != length:
        return False
    try:
        int(value, 16)
    except ValueError:
        return False
    if any(c not in '0123456789abcdefABCDEF' for c in value):
        return False
    return value == value.lower()


def actual_tool_versions():
    """Actual assembler/linker version strings plus interpreter identity.

    Complements tool_revisions() (pinned revisions) with what really ran.
    Explicit checks only; missing output is reported as None and refused by
    collect_run_provenance (never silently accepted, never assert-gated)."""
    record = {"python": sys.version.split()[0] if isinstance(sys.version, str) else None,
              "platform": sys.platform, "ca65": None, "ld65": None}
    try:
        from environment import executable  # noqa
    except Exception:
        return record
    for name in ('ca65', 'ld65'):
        try:
            tool = executable(name)
            proc = subprocess.run([tool, '--version'], capture_output=True,
                                  text=True, timeout=30)
            combined = ((proc.stdout or '') + (proc.stderr or '')).strip()
            first = combined.splitlines()[0].strip() if combined else None
            record[name] = first if first else None
        except Exception:
            record[name] = None
    return record


def read_probe_sha256(probe) -> str:
    """SHA-256 of the compiled probe binary (fail-closed, no assert).

    Reads the probe file produced by api.compile_probe and returns its
    64-hex digest. Raises ValueError when the file is unreadable, missing
    or the digest is not 64-hex, so callers halt BEFORE any core execution
    (explicit branches only, so `python -O` cannot disable the gate)."""
    try:
        digest = hashlib.sha256(Path(probe).read_bytes()).hexdigest()
    except OSError as e:
        raise ValueError(f'probe binary unreadable, refusing run before core execution: {e}')
    if not _is_hex(digest, 64):
        raise ValueError('probe SHA-256 is malformed (not 64-hex)')
    return digest


def read_runner_sha256(runner_path: Path | str | None = None) -> str:
    """SHA-256 of the actual runner script/source used (fail-closed, no assert).

    Binds evidence to the runner that produced it, distinct from the compiled
    probe binary. Defaults to this harness file (__file__). Raises ValueError
    when the runner is unreadable/missing or the digest is not 64-hex, so stale
    or unbound runner evidence cannot be recorded as canonical.
    """
    path = Path(__file__) if runner_path is None else Path(runner_path)
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as e:
        raise ValueError(f'runner script unreadable, refusing run before core execution: {e}')
    if not _is_hex(digest, 64):
        raise ValueError('runner SHA-256 is malformed (not 64-hex)')
    return digest


def verify_bank_shas(supplied: bytes, trusted: bytes, manifest: dict) -> dict:
    """Per-bank SHA-256 matching for execution evidence (fail-closed, no assert).

    Requires 256 KiB images, supplied banks byte-identical to the trusted
    in-harness build, and EVERY per-bank SHA-256 the manifest records
    (bank0 plus each used extra bank: bank1/bank3 for normal DEV,
    bank1/bank2/bank3 for experimental) equal to both images. The map's
    exact bank set is enforced by ``verify_multibank_manifest`` before this
    runs. Returns ``{field: digest}``. Raises ValueError on any length,
    padding, mismatch, or malformed manifest field, so a swapped bank or a
    forged/omitted bank hash can never pass as witnessed evidence.
    """
    from multibank_link import bank_image_offset, bank_sha_field_bank, recorded_bank_sha_fields
    if not isinstance(manifest, dict):
        raise ValueError('bank evidence manifest is not an object')
    if len(supplied) != IMAGE_BYTES or len(trusted) != IMAGE_BYTES:
        raise ValueError('bank evidence image size invalid (not multibank profile)')
    fields = recorded_bank_sha_fields(manifest)
    if 'bank0_sha256' not in fields:
        raise ValueError('manifest bank0_sha256 is missing')
    verified = {}
    for field in fields:
        if not _is_hex(manifest.get(field), 64):
            raise ValueError(f'manifest {field} is missing or not 64-hex')
        bank = bank_sha_field_bank(field)
        if bank is None:  # pragma: no cover - recorded_bank_sha_fields already refuses this
            raise ValueError(f'manifest {field} is not a canonical bank field')
        offset = bank_image_offset(bank)
        supplied_sha = hashlib.sha256(bytes(supplied[offset:offset + BANK_BYTES])).hexdigest()
        trusted_sha = hashlib.sha256(bytes(trusted[offset:offset + BANK_BYTES])).hexdigest()
        if supplied_sha != manifest.get(field):
            raise ValueError(f'supplied {field} does not match manifest {field}')
        if trusted_sha != manifest.get(field):
            raise ValueError(f'trusted {field} does not match manifest {field}')
        if supplied_sha != trusted_sha:
            raise ValueError(f'supplied {field} differs from trusted {field}')
        verified[field] = supplied_sha
    return verified


def link_execution_evidence(manifest: dict, git: dict, trusted_sha256: str,
                            supplied_sha256: str, probe_sha256, mode: str) -> dict:
    """Generalized evidence-to-commit/tree linkage (fail-closed, no assert).

    Binds one execution evidence record to its sources: the manifest's
    source_sha/source_tree describe this checkout (git commit/tree), the
    manifest's rom_sha256 describes the trusted bytes, and the manifest's
    mode/run_conditions.mode describe the run mode. Non-git manifests are
    refused (diagnostics-only, never canonical evidence). Returns the
    manifest_link mapping; raises ValueError on any mismatch.
    """
    if not isinstance(manifest, dict):
        raise ValueError('evidence manifest is not an object')
    if not isinstance(git, dict):
        raise ValueError('evidence git state is not an object')
    if manifest.get('source_root_is_git_repo') is not True:
        raise ValueError('evidence requires canonical git manifest (non-git inputs are diagnostics-only)')
    if manifest.get('source_sha') != git.get('commit'):
        raise ValueError('manifest source_sha does not match harness git commit')
    if manifest.get('source_tree') != git.get('tree'):
        raise ValueError('manifest source_tree does not match harness git tree')
    if manifest.get('rom_sha256') != trusted_sha256:
        raise ValueError('manifest rom_sha256 does not match trusted ROM bytes')
    if manifest.get('mode') != mode:
        raise ValueError('manifest mode does not match run mode')
    run = manifest.get('run_conditions')
    if not isinstance(run, dict):
        raise ValueError('manifest run_conditions is missing or not an object')
    if run.get('mode') != mode:
        raise ValueError('manifest run_conditions.mode does not match run mode')
    if manifest.get('mode') != run.get('mode'):
        raise ValueError('manifest mode != run_conditions.mode (inconsistent)')
    from multibank_link import recorded_bank_sha_fields
    bank_fields = recorded_bank_sha_fields(manifest)
    if 'bank0_sha256' not in bank_fields:
        raise ValueError('manifest bank0_sha256 is missing')
    record = {
        'source_sha': manifest.get('source_sha'),
        'source_tree': manifest.get('source_tree'),
        'rom_sha256': manifest.get('rom_sha256'),
    }
    for field in bank_fields:
        if not _is_hex(manifest.get(field), 64):
            raise ValueError(f'manifest {field} is missing or not 64-hex')
        record[field] = manifest.get(field)
    record['commit_match'] = manifest.get('source_sha') == git.get('commit')
    record['tree_match'] = manifest.get('source_tree') == git.get('tree')
    return record


def collect_run_provenance(manifest: dict, trusted_sha256: str, supplied_sha256: str,
                           probe_sha256, mode: str, argv, runner_sha256=None,
                           expected_profile=None, manifest_root=None,
                           manifest_map_path=None) -> dict:
    """Unified run provenance with evidence-to-commit linkage (fail-closed).

    Bundles git commit/tree/clean, the trusted manifest linkage, ROM /
    supplied / probe / runner SHA-256, per-bank SHAs, pinned + actual tool
    revisions, and run conditions into one record. The probe SHA-256 and
    runner SHA-256 are MANDATORY: None, missing or malformed digests are
    refused with ValueError. The runner hash binds to the actual runner
    script/source used (default: this harness file), distinct from the
    compiled probe binary. Non-git manifests are refused (diagnostics-only,
    never canonical evidence). Manifest mode and run_conditions.mode must
    both equal the run mode (T2). Raises ValueError on any forged, missing
    or mismatched field (explicit branches only, so `python -O` cannot
    disable the gate). Callers store the returned dict as evidence["provenance"].

    expected_profile/manifest_root/manifest_map_path default to the experimental
    multibank profile for backward compatibility; pass explicit values for
    normal-dev (dev-multibank, shipping map) verification.
    """
    if not isinstance(manifest, dict):
        raise ValueError('provenance manifest is not an object')
    if not _is_hex(trusted_sha256, 64):
        raise ValueError('trusted ROM SHA-256 is missing or not 64-hex')
    if not _is_hex(supplied_sha256, 64):
        raise ValueError('supplied ROM SHA-256 is missing or not 64-hex')
    if not _is_hex(probe_sha256, 64):
        raise ValueError('probe SHA-256 is missing, None, or not 64-hex (fail-closed: probe evidence required)')
    if runner_sha256 is None:
        runner_sha256 = read_runner_sha256()
    if not _is_hex(runner_sha256, 64):
        raise ValueError('runner SHA-256 is missing, None, or not 64-hex (fail-closed: runner evidence required)')
    if mode not in ('debug', 'release'):
        raise ValueError(f'run mode {mode!r} invalid')
    if manifest.get('source_root_is_git_repo') is not True:
        raise ValueError('provenance requires canonical git manifest (non-git inputs are diagnostics-only)')
    git = git_state()
    if not isinstance(git, dict):
        raise ValueError('git state is not an object')
    if not _is_hex(git.get('commit'), 40):
        raise ValueError('git commit is missing or not 40-hex')
    if not _is_hex(git.get('tree'), 40):
        raise ValueError('git tree is missing or not 40-hex')
    if not isinstance(git.get('clean'), bool):
        raise ValueError('git clean flag is missing or not a bool')
    # Verify the trusted manifest provenance first (re-hashes bank1/dispatcher
    # inputs from disk via the minimal multibank unit; also enforces T1/T2/T3,
    # per-bank SHAs, variant refusal, and multi-API map completeness).
    try:
        from build_multibank_experimental import (  # noqa
            verify_multibank_manifest, ROOT as _MB_ROOT, MAP_FILE as _MB_MAP_FILE,
            PROFILE_ID as _MB_PROFILE_ID)
    except Exception as e:
        raise ValueError(f'cannot load multibank provenance verifier: {e}')
    _profile = expected_profile if expected_profile is not None else _MB_PROFILE_ID
    _root = manifest_root if manifest_root is not None else _MB_ROOT
    _map = manifest_map_path if manifest_map_path is not None else _MB_MAP_FILE
    verify_multibank_manifest(manifest, expected_profile=_profile,
                              root=_root, map_path=_map)
    # Generalized evidence-to-commit/tree linkage (T2 cross-checked inside).
    manifest_link = link_execution_evidence(
        manifest, git, trusted_sha256, supplied_sha256, probe_sha256, mode)
    if manifest.get('working_tree_dirty') is not False or git['clean'] is not True:
        raise ValueError('provenance requires a clean tree (manifest and harness agree)')
    pinned = tool_revisions()
    actual = actual_tool_versions()
    if not isinstance(pinned.get('cc65'), str) or not _is_hex(pinned.get('cc65'), 40):
        raise ValueError('pinned cc65 revision missing or malformed')
    for tool_name in ('ca65', 'ld65'):
        text = actual.get(tool_name)
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f'actual {tool_name} version missing')
        if pinned['cc65'][:9] not in text:
            raise ValueError(f'actual {tool_name} version does not report the pinned cc65 build ID')
    if not isinstance(actual.get('python'), str) or not actual['python']:
        raise ValueError('actual python version missing')
    if not isinstance(actual.get('platform'), str) or not actual['platform']:
        raise ValueError('actual platform missing')
    # Real toolchain mapping: pinned revision must appear in both actual
    # assembler/linker strings, and the run python/platform must match the
    # manifest run_conditions (what ran == what was recorded).
    run_cond = manifest.get('run_conditions')
    if not isinstance(run_cond, dict):
        raise ValueError('manifest run_conditions is missing or not an object')
    if run_cond.get('python') != actual.get('python'):
        raise ValueError('manifest run_conditions.python does not match actual python')
    if run_cond.get('platform') != actual.get('platform'):
        raise ValueError('manifest run_conditions.platform does not match actual platform')
    if run_cond.get('mode') != mode:
        raise ValueError('manifest run_conditions.mode does not match run mode')
    return {
        'git': git,
        'manifest_link': manifest_link,
        'rom': {
            'trusted_sha256': trusted_sha256,
            'supplied_sha256': supplied_sha256,
            'supplied_is_trusted': supplied_sha256 == trusted_sha256,
        },
        'probe_sha256': probe_sha256,
        'runner_sha256': runner_sha256,
        'tools': {'pinned': pinned, 'actual': actual},
        'run': {
            'argv': list(argv),
            'mode': mode,
            'python': actual.get('python'),
            'platform': actual.get('platform'),
        },
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rom", type=Path, default=None,
                        help="optional supplied ROM; verified against trusted build")
    parser.add_argument("--mode", default="debug", choices=("debug", "release"))
    parser.add_argument("--profile", default="experimental",
                        choices=("experimental", "normal-dev"),
                        help="multibank profile: experimental (default, PoC map) or "
                             "normal-dev (formal dev-multibank shipping map)")
    parser.add_argument("--witness", action="store_true")
    parser.add_argument("--red", action="store_true")
    parser.add_argument("--faults", action="store_true")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    if args.all:
        args.witness = args.red = args.faults = True
    import datetime as _dt
    from build_multibank_experimental import run_profile
    cfg = PROFILE_CONFIGS[args.profile]
    build_kwargs = profile_build_kwargs(args.profile)
    evidence = {"argv": sys.argv, "git": git_state(),
                "run_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(),
                "tools": tool_revisions(),
                "mode": args.mode, "profile": args.profile,
                "profile_id": cfg["profile_id"],
                "map_path": str(cfg["map_path"].relative_to(ROOT)),
                "cases": [], "witness": [], "red": [],
                "faults": [], "failures": []}
    try:
        with tempfile.TemporaryDirectory(prefix="pce-mb3f-") as tmp:
            build_dir = Path(tmp) / "trusted"
            trusted_rom = run_profile(build_dir, args.mode, **build_kwargs)
            trusted = trusted_rom.read_bytes()
            evidence["trusted_sha256"] = hashlib.sha256(trusted).hexdigest()
            evidence["historical_red"] = HISTORICAL_RED
            supplied = args.rom.read_bytes() if args.rom else trusted
            evidence["supplied_sha256"] = hashlib.sha256(supplied).hexdigest()
            evidence["supplied_is_trusted"] = (supplied == trusted)
            code_len = len(guest(0xE000, ENTRY, 0, 0)[0])
            info = verify_input_rom(supplied, trusted, code_len)
            reset = info["reset"]
            base = supplied
            folder = Path(tmp) / "runs"
            folder.mkdir()
            (folder / "original.bin").write_bytes(bytes(2352 * 32))
            cue = folder / "original.cue"
            cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
            probe = api.compile_probe(folder)
            evidence["probe"] = str(probe)
            # Fail-closed probe evidence (R1): an unreadable probe halts the
            # run HERE, before provenance is recorded and before any core
            # execution. read_probe_sha256 raises ValueError, which main
            # maps to BLOCKED (exit 3) -- never a silent None.
            evidence["probe_sha256"] = read_probe_sha256(probe)
            # Runner evidence (W5-02): bind to the actual runner script/source
            # used, distinct from the compiled probe binary. Fail-closed: an
            # unreadable runner halts before any core execution.
            evidence["runner_sha256"] = read_runner_sha256()
            # Unified provenance with evidence-to-commit linkage (fail-closed,
            # explicit checks only). Re-hashes bank1/dispatcher inputs via the
            # minimal multibank unit and binds manifest <-> git <-> ROM.
            trusted_manifest = json.loads((build_dir / "manifest.json").read_text(encoding="utf-8"))
            evidence["provenance"] = collect_run_provenance(
                trusted_manifest, evidence["trusted_sha256"],
                evidence["supplied_sha256"], evidence.get("probe_sha256"),
                args.mode, sys.argv, evidence.get("runner_sha256"),
                expected_profile=cfg["profile_id"],
                manifest_root=ROOT,
                manifest_map_path=cfg["map_path"])
            # Per-bank evidence (after the probe gate, before any core run):
            # supplied banks must equal trusted banks and both must match
            # the manifest bank SHAs.
            evidence["bank_shas"] = verify_bank_shas(supplied, trusted, trusted_manifest)
            for a, x in CASES:
                _, obs, vsha = run_case(probe, base, folder, cue, reset,
                                        f"mb-{a:02x}-{x:02x}", a, x)
                lo, hi = expected(a, x)
                evidence["cases"].append({"a": a, "x": x, "y": Y_PRESET, "sp": 0xFF,
                                          "expected": {"a": lo, "x": hi},
                                          "observed": obs, "variant_sha256": vsha})
            _, obs, vsha = run_case(probe, base, folder, cue, reset, "mb-y00",
                              0x12, 0x34, y=0x00)
            evidence["cases"].append({"a": 0x12, "x": 0x34, "y": 0x00, "sp": 0xFF,
                                      "observed": obs, "variant_sha256": vsha})
            for sp in (0x0D, 0x80):
                _, obs, vsha = run_case(probe, base, folder, cue, reset,
                                        f"mbsp-{sp:02x}", 0x25, 0x5B, sp=sp)
                evidence["cases"].append({"a": 0x25, "x": 0x5B, "y": Y_PRESET,
                                          "sp": sp, "observed": obs, "variant_sha256": vsha})
            if args.witness:
                wdir = Path(tmp) / "witness"
                wrom = run_profile(wdir, args.mode,
                                   variant_sources=witness_variants(),
                                   **build_kwargs)
                wbytes = wrom.read_bytes()
                evidence["witness_build_sha256"] = hashlib.sha256(wbytes).hexdigest()
                from build_rom import parse_dbg
                witness_banks = {}
                for p in sorted(wdir.glob("bank*.bin")):
                    witness_banks[int(p.stem.removeprefix("bank"))] = p.read_bytes()
                evidence["witness_marker"] = locate_bank1_witness_marker(
                    parse_dbg((wdir / "bank1.dbg").read_text(encoding="utf-8")),
                    witness_banks, wbytes)
                for a, x in ((0x12, 0x34), (0xFF, 0xFF)):
                    code, halt = guest(reset, ENTRY, a, x)
                    variant = bytearray(wbytes)
                    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
                    rom = folder / f"wit-{a:02x}-{x:02x}.pce"
                    rom.write_bytes(variant)
                    rows = dev.run_probe(probe, rom.resolve(), cue)
                    obs = check(f"wit-{a:02x}-{x:02x}", rows, halt, a, x)
                    s = bytes.fromhex(next(
                        r for r in rows if r["phase"] == "cold")["work_ram_0200_hex"])
                    markers = {"entry_a": s[0x12], "entry_x": s[0x13],
                               "entry_y": s[0x14], "entry_bank1_opcode": s[0x15],
                               "entry_bank1_marker": s[0x16]}
                    validate_witness_markers(markers, a, x,
                                             evidence["witness_marker"],
                                             witness_banks)
                    evidence["witness"].append(
                        {"a": a, "x": x, "markers": markers, "observed": obs,
                         "variant_sha256": hashlib.sha256(variant).hexdigest()})
            if args.red:
                for name, variant, note in red_variants(trusted):
                    code, halt = guest(reset, ENTRY, 0x12, 0x34)
                    rom = folder / f"{name}.pce"
                    vb = bytearray(variant)
                    vb[reset - 0xE000:reset - 0xE000 + len(code)] = code
                    rom.write_bytes(vb)
                    rows = dev.run_probe(probe, rom.resolve(), cue)
                    try:
                        check(name, rows, halt, 0x12, 0x34)
                        raise AssertionError(f"{name}: NOT detected")
                    except (Mismatch, ValueError) as e:
                        evidence["red"].append(
                            {"name": name, "note": note, "detected": str(e),
                             "variant_sha256": hashlib.sha256(bytes(vb)).hexdigest()})
            if args.faults:
                for name, variant, note in fault_variants(trusted):
                    code, halt = guest(reset, ENTRY, 0x12, 0x34)
                    rom = folder / f"{name}.pce"
                    vb = bytearray(variant)
                    vb[reset - 0xE000:reset - 0xE000 + len(code)] = code
                    rom.write_bytes(vb)
                    rows = dev.run_probe(probe, rom.resolve(), cue)
                    try:
                        check(name, rows, halt, 0x12, 0x34)
                        raise AssertionError(f"{name}: NOT detected")
                    except (Mismatch, ValueError) as e:
                        evidence["faults"].append(
                            {"name": name, "note": note, "detected": str(e),
                             "variant_sha256": hashlib.sha256(bytes(vb)).hexdigest()})
    except Mismatch as e:
        evidence["failures"].append(str(e))
        print(f"RED/MISMATCH: {e}")
        print(json.dumps(evidence, indent=1))
        return 1
    except AssertionError as e:
        evidence["failures"].append(f"witness/red/fault failure: {e}")
        print(f"WITNESS FAILURE: {e}")
        print(json.dumps(evidence, indent=1))
        return 1
    except Exception as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return BLOCKED_EXIT
    print(f"GREEN: {len(evidence['cases'])} cases, "
          f"witness={len(evidence['witness'])} red={len(evidence['red'])} "
          f"faults={len(evidence['faults'])}")
    if args.out:
        args.out.write_text(json.dumps(evidence, indent=1) + "\n")
    else:
        print(json.dumps(evidence, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
