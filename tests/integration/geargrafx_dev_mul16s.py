"""Real Geargrafx run of MA_MUL16S (slot $4F, Issue #494) through the DEV ROM entry $E0ED.

DEV-only, project-own contract (docs/ma-mul16s.md); NOT the reference System Card ABI, which stays UNVERIFIED.

A guest HuC6280 program (assembled with the pinned ca65/ld65 and written over the reset code of the built DEV ROM)
pushes the four operand bytes (multiplicand lo, hi, multiplier lo, hi), presets Y and P, JSRs the entry and stores the
product frame, P, Y and S after the call. The guest runs every multiplication on the pinned core; the host only
supplies operands (a table in work RAM, or a counter the guest increments) and compares the recorded result with
tools/ma_mul16s_model.expected() (Python integer multiplication, independent of the routine's algorithm).

geargrafx_mul16s_probe.cpp is an observer: it steps the core one instruction at a time, records the guest's result
area at a checkpoint PC, and arms CPU-address breakpoints for the routine's own instructions (PC window). A store of
the same value or a write-and-restore still raises the flag, which a before/after RAM diff cannot see. Per call the
routine may write only the six bytes it pushes below the JSR return address and the four frame bytes above it; it may
not write the JSR return bytes, any other stack byte, zero page, BSS, I/O or the ROM window, and may not read zero page,
BSS, I/O or stack bytes outside its own frame. MPR0-7 are compared after every instruction.

The slot $4F body may be the bank6 body (normal DEV multibank map): the window is then resolved from
bank6.map (slot_4F_bank6.o), not from the $E000 table JMP target, and the caller-SP floor moves by the
dispatcher's fixed net cost of 6 bytes.

Suites:
  default  boundary/edge/random/flag tables at caller SP $14 (the bank6 contract floor), $40 and $FF, the write
           and read traces on those runs, the final work-RAM diff, the slot $41 unsigned normal path, the
           caller-SP guard boundaries of $41/$4F (there caller SP is the pre-JSR S, after the four pushes;
           $0C/$10..$FB is the accepted window and $FC-$FF is rejected because the four operand pushes
           would wrap past the stack page; $00-$03 are the wrapped reject with only the return contract
           asserted), and the mutants (each must be rejected).
  --full   additionally the large sweeps: every 65,536 multiplier x 6 multiplicands and every 65,536 multiplicand x
           6 multipliers (786,432 calls) at caller SP $FF and again at $14 (1,572,864 calls), with the trace.
           Manual (`make dev-mul16s-sweep`), not part of CI.
Not checked: A and X (declared clobbered); T=1 is out of contract and no case runs it; VDC/PSG state is not observed.
Run: python3 tests/integration/geargrafx_dev_mul16s.py --rom build/debug/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core (make setup, TOOLS_DIR on Linux). Missing tools exit 3 (BLOCKED).
"""
import argparse
import hashlib
import itertools
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_rom import verify_dev_rom  # noqa: E402
from environment import executable  # noqa: E402
import geargrafx_api as api  # noqa: E402
import ma_mul16s_model as model  # noqa: E402

BLOCKED_EXIT = 3
SLOT = 0x4F
SENTINEL = 0xC3
TABLE = 0x2400  # work RAM: u16 count, then 6-byte entries (a lo, a hi, b lo, b hi, Y, P)
RES = 0x2200  # guest result area: product x4, P after, Y after, S just after the call, S after the 4 pops
RES_LEN = 8
GUEST_ZP = range(0, 8)  # work RAM index of the guest's pointer/counter/temp ($2000-$2007)
MAX_ENTRIES = (0x4000 - TABLE - 2) // 6
STEPS_PER_CALL = 1000  # a call takes about 400 instructions; the budget catches a routine that never returns
EDGES = (0x0000, 0x0001, 0xFFFF, 0x0002, 0xFFFE, 0x7FFF, 0x8001, 0x8000, 0x00FF, 0x0100, 0xFF00, 0xFF01,
         0x5555, 0xAAAA, 0x1234, 0xEDCC)
SWEEP_FIXED = (0x8000, 0x7FFF, 0xFFFF, 0x0001, 0x0000, 0x1234)
FLAG_BITS = (0x01, 0x02, 0x04, 0x08, 0x40, 0x80)  # C Z I D V N; B (0x10) and T (0x20) are 0 on input
# Caller SP before the four pushes. For the bank6 $4F dispatcher, FAR_SP_MIN (S after the
# pushes, before the JSR) is the contract floor $10, so the pre-push floor is $14; $12 is
# the measured no-wrap floor and $13 is one below the contract floor. A direct-placement
# profile keeps its own contract.
CALLER_SP_FLOOR = 0x14
CALLER_SPS = (CALLER_SP_FLOOR, 0x40, 0xFF)
RANDOM_PAIRS = 3000  # per default run; the host model checks 20,000 more
RANDOM_SEED = 494
# TRAMPOLINE is computed dynamically from the OVERRIDES segment end (see find_trampoline_address).
# It must not be hardcoded: adding/removing override sources changes the ROM layout, and a fixed
# address like $E700 can land inside another override's code.
SIGNED_BOUNDARY = ((-32768, -32768), (-32768, 32767), (32767, -32768), (32767, 32767), (-1, -1), (-1, 1), (1, -1),
                   (-1, 32767), (32767, -1), (-32768, -1), (-1, -32768), (-32768, 1), (1, -32768), (0, 0),
                   (0, -32768), (-32768, 0), (1, 1), (0x00FF, 0x0101), (0x0101, 0x00FF), (255, 256), (0x7FFF, 2))
# Trampoline payload codes used by the T-mutants. Each is entered at the trampoline address and ends with RTS ($60).
# The longest payload determines how many consecutive unused-ROM bytes must be verified.
TRAMPOLINE_PAYLOADS = (
    bytes.fromhex("08A50085002860"),   # T1: same-value zero-page write          (7 bytes)
    bytes.fromhex("08EE0023CE00232860"), # T2: write-and-restore BSS             (9 bytes)
    bytes.fromhex("08AD03142860"),     # T3: I/O read                            (6 bytes)
    bytes.fromhex("08AD00218D00212860"), # T4: same-value stack below frame      (9 bytes)
    bytes.fromhex("08A9F853042860"),   # T5: MPR change                          (8 bytes)
    bytes.fromhex("08AD34218D34212860"), # T6: same-value below lowest push      (9 bytes)
    bytes.fromhex("08AD3C218D3C212860"), # T7: same-value JSR return byte        (9 bytes)
    bytes.fromhex("08AD41218D41212860"), # T8: same-value above frame            (9 bytes)
    bytes.fromhex("08AD3B218D3B212860"), # T9: same-value JSR return low byte    (9 bytes)
    bytes.fromhex("08AD00222860"),     # T10: BSS read                           (6 bytes)
)
MAX_TRAMPOLINE_PAYLOAD = max(len(p) for p in TRAMPOLINE_PAYLOADS) + 5  # bank6 wraps a payload with 3 displaced bytes + JMP


PROBE_OVERLAY_START = 0xE800
PROBE_OVERLAY_END = 0xEFFF


def parse_dev_map_segments(dev_map_text):
    """Parse the ld65 dev.map Segment list.

    Returns {name: {"start": int, "end": int, "size": int}}. The map's End column is the
    inclusive last byte address of the segment (Size == End - Start + 1), so the first
    unused byte after a segment is End + 1.
    """
    segments = {}
    for line in dev_map_text.splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        hex_fields = parts[1:5]
        if not all(f and all(c in "0123456789ABCDEFabcdef" for c in f) for f in hex_fields):
            continue
        try:
            start, end, size, _align = (int(f, 16) for f in hex_fields)
        except ValueError:
            continue
        if size != end - start + 1:
            continue  # not a genuine segment row (defensive: ld65 maps Size = End - Start + 1)
        segments[parts[0]] = {"start": start, "end": end, "size": size}
    return segments


def check_trampoline_region(segments, addr, payload_len, rom_data=None):
    """Common safety validation shared by trampoline placement helpers.

    Raises ValueError if the region is unsafe. Reserved diagnostic probe
    overlay $E800-$EFFF must never be used by a mutation trampoline.
    """
    end_addr = addr + payload_len - 1  # inclusive last byte of the trampoline payload

    # $F000 boundary: the whole payload region (start AND end) must stay below $F000.
    if addr >= 0xF000 or end_addr >= 0xF000:
        raise ValueError(
            f"trampoline region ${addr:04X}-${end_addr:04X} crosses the $F000 boundary")

    # Reserved probe overlay is off-limits for test trampoline placement.
    if not (end_addr < PROBE_OVERLAY_START or addr > PROBE_OVERLAY_END):
        raise ValueError(
            f"trampoline region ${addr:04X}-${end_addr:04X} intrudes into reserved "
            f"${PROBE_OVERLAY_START:04X}-${PROBE_OVERLAY_END:04X} probe overlay")

    # Never overlap any defined segment (OVERRIDES, BOOT, APITABLE, FALLBACK, VECTORS, ...).
    for name, seg in segments.items():
        if seg["start"] <= end_addr and addr <= seg["end"]:
            raise ValueError(
                f"trampoline ${addr:04X}-${end_addr:04X} overlaps {name} segment "
                f"${seg['start']:04X}-${seg['end']:04X}")

    # The entire payload region must be unused ROM ($FF).
    if rom_data is not None:
        for i in range(payload_len):
            rom_addr = addr + i - 0xE000
            if rom_addr < 0 or rom_addr >= len(rom_data) or rom_data[rom_addr] != 0xFF:
                raise ValueError(f"trampoline byte at ${addr+i:04X} is not unused ROM ($FF)")

    return addr


def _find_trampoline_ff_gap(segments, rom_data, payload_len):
    """Find a safe unused-ROM gap for trampoline placement below $E800."""
    if rom_data is None:
        raise ValueError("no safe trampoline region below $E800 (ROM bytes unavailable)")
    bank = rom_data[:0x2000]
    limit = PROBE_OVERLAY_START - 0xE000
    for run_start_off in range(limit):
        if bank[run_start_off] != 0xFF:
            continue
        run_end_off = run_start_off
        while run_end_off < limit and bank[run_end_off] == 0xFF:
            run_end_off += 1
        run_start = run_start_off + 0xE000
        # try aligned start first, then natural start
        for addr in sorted({(run_start + 1) & ~1, run_start}):
            if addr < run_start or addr + payload_len > run_end_off + 0xE000:
                continue
            try:
                return check_trampoline_region(segments, addr, payload_len, rom_data)
            except ValueError:
                continue
        # continue after run
        # (outer loop will step byte-by-byte but cheap enough; ensure progress)
    # fallback linear scan by addresses
    for addr in range(0xE000, PROBE_OVERLAY_START - payload_len + 1):
        if addr & 1:
            continue
        try:
            return check_trampoline_region(segments, addr, payload_len, rom_data)
        except ValueError:
            continue
    for addr in range(0xE000, PROBE_OVERLAY_START - payload_len + 1):
        try:
            return check_trampoline_region(segments, addr, payload_len, rom_data)
        except ValueError:
            continue
    raise ValueError("no safe trampoline region below $E800 outside defined segments")


def _preferred_trampoline_address(segments):
    if "OVERRIDES" not in segments:
        raise ValueError("OVERRIDES segment not found in dev.map")
    ov = segments["OVERRIDES"]
    addr = ov["end"] + 1
    return (addr + 1) & ~1  # round up to next even address


def find_trampoline_address(rom_dir, rom_path=None, payload_len=MAX_TRAMPOLINE_PAYLOAD):
    """Return a safe trampoline address for MA_MUL16S mutation testing.

    Preferred location: immediately after the OVERRIDES segment end (rounded
    up to even). If that region cannot safely host the trampoline (including
    reserved $E800-$EFFF probe overlay or layout constraints), fall back to a
    safe unused-ROM ($FF) gap below $E800 outside all defined segments.

    Mutation coverage is preserved (JMP patch + trampoline payload semantics
    unchanged); only placement is constrained to a safe region.
    """
    text = (rom_dir / "dev.map").read_text()  # unreadable map -> fail safe
    segments = parse_dev_map_segments(text)
    addr = _preferred_trampoline_address(segments)

    if rom_path is not None:
        if not rom_path.exists():
            raise ValueError(f"ROM not found: {rom_path}")
        rom_data = rom_path.read_bytes()  # unreadable ROM -> fail safe
    else:
        rom_data = None

    try:
        return check_trampoline_region(segments, addr, payload_len, rom_data)
    except ValueError:
        return _find_trampoline_ff_gap(segments, rom_data, payload_len)


def validate_trampoline_address(dev_map_text, rom_data=None, payload_len=MAX_TRAMPOLINE_PAYLOAD):
    """Standalone validation used by negative test cases.

    Reconstructs trampoline placement from dev.map (and ROM bytes when needed)
    using the same safety/placement logic as find_trampoline_address.
    """
    segments = parse_dev_map_segments(dev_map_text)
    addr = _preferred_trampoline_address(segments)
    try:
        return check_trampoline_region(segments, addr, payload_len, rom_data)
    except ValueError:
        return _find_trampoline_ff_gap(segments, rom_data, payload_len)


def guest_source(kind, sp, entry, sweep=None):
    """ca65 source of the guest. kind 'table': operands/Y/P come from the table at TABLE. kind 'sweep': `sweep` =
    (fixed value, 'multiplier'|'multiplicand'); the other operand is a 16-bit counter 0..65535, Y = counter lo ^ $A5 and
    P = (counter lo & $CB) | $04 (N V D Z C vary, I=1, T=0, B=0). The guest never multiplies by itself."""
    head = f"""\
.setcpu "huc6280"
.segment "CODE"
ptr = $00
cnt = $02
ytmp = $04
RES = ${RES:04X}
.export start, rec_point, halt
start:
    sei
    lda #$F8
    tam #$02                 ; MPR1 = work RAM $2000-$3FFF
    ldx #${(sp + 1) & 0xFF:02X}
    beq @nosent
@sent:
    lda #${SENTINEL:02X}
    sta $2100,x              ; caller stack data above the caller SP
    inx
    bne @sent
@nosent:
"""
    if kind == "table":
        head += f"""\
    lda ${TABLE:04X}
    sta cnt
    lda ${TABLE + 1:04X}
    sta cnt+1
    lda #<${TABLE + 2:04X}
    sta ptr
    lda #>${TABLE + 2:04X}
    sta ptr+1
"""
        push = """\
    lda (ptr),y
    pha
    iny
    lda (ptr),y
    pha
    iny
    lda (ptr),y
    pha
    iny
    lda (ptr),y
    pha
    iny
    lda (ptr),y
    sta ytmp
    iny
    lda (ptr),y
    pha                      ; caller P
    eor #$FF                 ; A != P at the JSR, so a routine that pushes A instead of P is caught
"""
        tail = """\
    clc
    lda ptr
    adc #6
    sta ptr
    bcc @c1
    inc ptr+1
@c1:
    lda cnt
    bne @c2
    dec cnt+1
@c2:
    dec cnt
    lda cnt
    ora cnt+1
    bne nextcall
"""
    else:
        fixed, role = sweep
        head += "    stz cnt\n    stz cnt+1\n"
        fixed_push = f"    lda #${fixed & 0xFF:02X}\n    pha\n    lda #${fixed >> 8:02X}\n    pha\n"
        count_push = "    lda cnt\n    pha\n    lda cnt+1\n    pha\n"
        push = (fixed_push + count_push) if role == "multiplier" else (count_push + fixed_push)  # multiplicand first
        push += """\
    lda cnt
    eor #$A5
    sta ytmp                 ; Y = counter lo ^ $A5
    lda cnt
    and #$CB
    ora #$04
    pha                      ; caller P
    eor #$FF                 ; A != P at the JSR, so a routine that pushes A instead of P is caught
"""
        tail = """\
    inc cnt
    bne nextcall
    inc cnt+1
    bne nextcall
"""
    call = f"""\
nextcall:
    ldx #${sp:02X}
    txs                      ; caller SP before the 4 pushes
    ldy #0
{push}    ldy ytmp
    plp                      ; caller P (T=0, B=0)
    jsr ${entry:04X}
    php
    pla
    sta RES+4                ; P after the call
    sty RES+5                ; Y after the call
    tsx
    stx RES+6                ; S just after the call
    pla
    sta RES+3
    pla
    sta RES+2
    pla
    sta RES+1
    pla
    sta RES+0
    tsx
    stx RES+7                ; S after the 4 pops
rec_point:
    cld                      ; the caller P may have had D=1
"""
    return head + call + tail + "halt:\n    bra halt\n"


def assemble_guest(source, reset, folder, name):
    """Assemble + link at CPU address `reset`; returns (code, {label: address})."""
    src, cfg = folder / f"{name}.s", folder / f"{name}.cfg"
    src.write_text(source, encoding="utf-8")
    cfg.write_text(f"MEMORY {{ M: start = ${reset:04X}, size = $0F00, file = %O; }}\n"
                   f"SEGMENTS {{ CODE: load = M, type = ro; }}\n", encoding="utf-8")
    obj, out, lbl = folder / f"{name}.o", folder / f"{name}.bin", folder / f"{name}.lbl"
    for command in ([executable("ca65"), str(src), "-o", str(obj)],
                    [executable("ld65"), "-C", str(cfg), "-o", str(out), "-Ln", str(lbl), str(obj)]):
        done = subprocess.run(command, capture_output=True, text=True)
        if done.returncode:
            raise ValueError(f"guest {Path(command[0]).name} failed: {done.stdout}{done.stderr}")
    labels = {m.group(2): int(m.group(1), 16) for m in re.finditer(r"al ([0-9A-F]+) \.(\w+)", lbl.read_text())}
    return out.read_bytes(), labels


def table_entries(pairs, offset=0):
    """(a, b, y, p) per pair: Y and the six P flags C Z I D V N cycle through all 64 combinations (T=0, B=0)."""
    result = []
    for i, (a, b) in enumerate(pairs, offset):
        flags = 0
        for bit, mask in enumerate(FLAG_BITS):
            if (i >> bit) & 1:
                flags |= mask
        result.append((a & 0xFFFF, b & 0xFFFF, (i * 37 + 0x5A) & 0xFF, flags))
    return result


def table_bytes(entries):
    body = b"".join(bytes([a & 0xFF, a >> 8, b & 0xFF, b >> 8, y, p]) for a, b, y, p in entries)
    return len(entries).to_bytes(2, "little") + body


def sweep_entries(fixed, role):
    """The (a, b, y, p) the sweep guest generates: counter v = 0..65535 in the role's slot."""
    for v in range(0x10000):
        yield ((fixed, v) if role == "multiplier" else (v, fixed), (v & 0xFF) ^ 0xA5, (v & 0xCB) | 0x04)


class Probe:
    """Compile once, run many: a probe run is one core boot plus the whole guest loop."""

    def __init__(self, folder):
        self.folder = folder
        self.exe = api.compile_probe(folder, "geargrafx_mul16s_probe.cpp", "geargrafx-mul16s-probe")
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        self.cue = folder / "original.cue"
        self.cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        self.counter = itertools.count(1)

    def run(self, rom_bytes, config):
        index = next(self.counter)
        rom, cfg = self.folder / f"run{index}.pce", self.folder / f"run{index}.cfg"
        rom.write_bytes(rom_bytes)
        cfg.write_text("\n".join(config) + "\n")
        done = subprocess.run([str(self.exe), str(rom), str(self.cue), str(cfg)], capture_output=True, text=True,
                              timeout=3600)
        rom.unlink()
        cfg.unlink()
        if done.returncode not in (0, 9):
            raise ValueError(f"probe exit {done.returncode}: {done.stderr[:300]}")
        out = {"records": [], "viol": [], "mprchg": [], "obs": {}}
        for line in done.stdout.splitlines():
            if line.startswith("REC "):
                out["records"].append(bytes.fromhex(line[4:]))
            elif line.startswith("OBS "):
                row = json.loads(line[4:])
                out["obs"][row["phase"]] = row
            elif line.startswith("VIOL "):
                out["viol"].append(json.loads(line[5:]))
            elif line.startswith("MPRCHG "):
                out["mprchg"].append(json.loads(line[7:]))
            elif line.startswith("SUMMARY "):
                out["summary"] = json.loads(line[8:])
        if "summary" not in out or set(out["obs"]) != {"loaded", "final"}:
            raise ValueError("probe output incomplete")
        return out


class RoutineWindow(tuple):
    """(CPU start, CPU end) of the slot $4F body, plus the bank that holds it.

    tuple keeps the old (start, end) unpacking; bank/file_offset are needed because a
    bank6 body is not in the $E000 window: $C000-$DFFF maps to ROM file offset
    bank*$2000 + (cpu - $C000).
    """

    def __new__(cls, start, end, bank, frame_low):
        self = super().__new__(cls, (start, end))
        self.start, self.end, self.bank, self.frame_low = start, end, bank, frame_low
        return self

    def file_offset(self, cpu):
        base = 0xE000 if self.bank == 0 else 0xC000
        return cpu - base + self.bank * 0x2000


def routine_window(data, rom_dir, slot=SLOT):
    """(body start, end) of the override body, resolved in its linked bank.

    Bank6 placement: the slot $4F table entry still points at the bank0 dispatcher,
    so the body window comes from bank6.map (CODE segment start + slot_4F_bank6.o
    offset/size), not from the table JMP target. Direct/experimental placement keeps
    the old $E000 resolution.
    """
    table = 3 * slot
    if data[table] != 0x4C:
        raise ValueError(f"slot ${slot:02X} table entry is not a JMP")
    bank6_map = rom_dir / "bank6.map"
    if bank6_map.is_file():
        text = bank6_map.read_text()
        module = re.search(rf"slot_{slot:02X}_bank6\.o:\s*\n\s*CODE\s+Offs=([0-9A-Fa-f]+)\s+Size=([0-9A-Fa-f]+)", text)
        segment = re.search(r"^CODE\s+([0-9A-Fa-f]+)\s+[0-9A-Fa-f]+\s+[0-9A-Fa-f]+", text, re.MULTILINE)
        if module and segment:
            start = int(segment.group(1), 16) + int(module.group(1), 16)
            size = int(module.group(2), 16)
            window = RoutineWindow(start, start + size, 6, 17 if slot == 0x4F else 15)
            first, last = window.file_offset(start), window.file_offset(start + size - 1)
            if data[first] != 0x08:  # PHP
                raise ValueError(f"slot ${slot:02X} bank6 body at ${start:04X} does not start with PHP")
            if data[last] != 0x60:
                raise ValueError(f"slot ${slot:02X} bank6 body does not end with RTS")
            return window
    body = data[table + 1] | data[table + 2] << 8
    text = (rom_dir / "dev.map").read_text()
    sizes = dict(re.findall(r"(slot_\w+)\.o:\s+OVERRIDES\s+Offs=\w+\s+Size=(\w+)", text))
    size = int(sizes[f"slot_{slot:02X}"], 16)
    if data[body - 0xE000 + size - 1] != 0x60:
        raise ValueError("slot $4F body does not end with RTS")
    return RoutineWindow(body, body + size, 0, 11 if slot == 0x4F else 9)


def trace_config(c, window, extra=0, trampoline_range=None):
    """Window + breakpoints for caller SP c. Routine-allowed writes: its six pushes c-11..c-6 and the frame c-3..c.
    Allowed reads: c-11..c (its own bytes and the JSR return it pops)."""
    lo, hi = window
    end = hi + extra
    if trampoline_range is not None:
        tlo, tend = trampoline_range
        lo = min(lo, tlo)
        end = max(end, tend)
    base = 0x2100
    lines = [f"window 0x{lo:04X} 0x{end:04X}"]
    w = [(0x0000, 0x20FF), (0x2200, 0xFFFF)]
    # Bank6 code lives at $C000-$DFFF, inside the old forbidden-read span; the
    # instruction fetch of the body itself must not count as an I/O/BSS read.
    r = [(0x0000, 0x20FF), (0x2200, 0xBFFF)] if window.bank == 6 else [(0x0000, 0x20FF), (0x2200, 0xDFFF)]
    low = getattr(window, "frame_low", 11)  # forbidden range ends one below the routine's lowest write
    if c - low - 1 >= 0:  # AddBreakpoint's upper bound is inclusive: allow the lowest routine byte
        w.append((base, base + c - low - 1))
        r.append((base, base + c - low - 1))
    w.append((base + c - 5, base + c - 4))  # the JSR return address belongs to the caller
    if c < 0xFF:
        w.append((base + c + 1, 0x21FF))
        r.append((base + c + 1, 0x21FF))
    lines += [f"wbp 0x{a:04X} 0x{b:04X}" for a, b in w] + [f"rbp 0x{a:04X} 0x{b:04X}" for a, b in r]
    return lines


def check(label, run, expected_rows, c, halt_pc, errors_by_kind=None, frame_low=9, expected=None):
    """Compare one probe run with the contract. Returns {kind: [message]} (empty dict = PASS).
    expected_rows: list of (a, b, y, p). Kinds: halt, count, product, P, Y, S, mpr, ram, trace."""
    errs = {}

    def add(kind, text):
        errs.setdefault(kind, []).append(f"{label}: {text}")

    s, final, loaded = run["summary"], run["obs"]["final"], run["obs"]["loaded"]
    if not s["ok"] or final["pc"] != halt_pc:
        add("halt", f"guest did not reach its halt loop (pc ${final['pc']:04X}, steps {s['steps']})")
    recs = run["records"]
    if len(recs) != len(expected_rows) and s["ok"]:
        add("count", f"{len(recs)} records, expected {len(expected_rows)}")
    for (a, b, y, p), rec in zip(expected_rows, recs):
        got, p_after, y_after, s_now, s_end = int.from_bytes(rec[0:4], "little"), rec[4], rec[5], rec[6], rec[7]
        want = (expected or model.expected)(a, b)
        if got != want:
            add("product", f"a={a:04x} b={b:04x} got {got:08x} want {want:08x}")
        if (p_after ^ p) & 0xEF:  # B (bit 4) ignored, T (bit 5) must be 0 like the input
            add("P", f"a={a:04x} b={b:04x} P {p:02x}->{p_after:02x}")
        if y_after != y:
            add("Y", f"a={a:04x} b={b:04x} Y {y:02x}->{y_after:02x}")
        if s_now != (c - 4) & 0xFF or s_end != c:
            add("S", f"a={a:04x} b={b:04x} S after call ${s_now:02x} (want ${(c - 4) & 0xFF:02x}), after pops ${s_end:02x}")
    for kind, key in (("trace", "viol"), ("mpr", "mprchg")):
        if run[key]:
            add(kind, f"{len(run[key])}+ {key} events, first {run[key][0]}")
    if s["violations"] and not run["viol"]:
        add("trace", f"{s['violations']} violations")
    if s["mpr_changes"]:
        add("mpr", f"{s['mpr_changes']} MPR changes during the run")
    for index in (0, 2, 3, 4, 5, 6, 7):  # MPR1 is set by the guest (absolute $F8 below)
        if loaded["mpr"][index] != final["mpr"][index] and "mpr" not in errs:
            add("mpr", f"MPR{index} ${loaded['mpr'][index]:02X} -> ${final['mpr'][index]:02X}")
    if final["mpr"][1] != 0xF8 or final["mpr"][7] != 0:
        add("mpr", f"MPR1/MPR7 not absolute ({final['mpr']})")
    pre, post = bytes.fromhex(loaded["work_ram_hex"]), bytes.fromhex(final["work_ram_hex"])
    stack = range(0x100 + c - frame_low, 0x100 + c + 1)
    above = range(0x100 + c + 1, 0x200)
    allowed = set(GUEST_ZP) | set(range(RES - 0x2000, RES - 0x2000 + RES_LEN)) | set(stack) | set(above)
    changed = [i for i in range(0x2000) if pre[i] != post[i]]
    outside = [i for i in changed if i not in allowed]
    if outside:
        add("ram", f"work RAM changed outside the expected set: {', '.join(f'${0x2000 + i:04X}' for i in outside[:8])}"
                   f" ({len(outside)} total)")
    lost = [i for i in above if post[i] != SENTINEL]
    if lost:
        add("ram", f"caller stack data above SP overwritten at ${0x2000 + lost[0]:04X} (value ${post[lost[0]]:02X})")
    return errs


class Rig:
    """Built ROM + probe + helper to run a table or sweep guest with the full trace."""

    def __init__(self, data, rom_dir, folder, slot=SLOT, probe=None):
        self.data = data
        self.slot = slot
        self.reset = int.from_bytes(data[0x1FFE:0x2000], "little")
        self.entry = 0xE000 + 3 * slot
        self.window = routine_window(data, rom_dir, slot)
        self.folder = folder
        self.probe = probe or Probe(folder)
        self.n = itertools.count(1)

    def variant(self, code, patches=()):
        rom = bytearray(self.data)
        for offset, value in patches:
            rom[offset:offset + len(value)] = value
        rom[self.reset - 0xE000:self.reset - 0xE000 + len(code)] = code
        return bytes(rom)

    def run_table(self, entries, c, patches=(), extra_window=0, trace=True, max_per_call=STEPS_PER_CALL, trampoline_range=None):
        if len(entries) > MAX_ENTRIES:
            raise ValueError("too many entries for one run")
        n = next(self.n)
        code, labels = assemble_guest(guest_source("table", c, self.entry), self.reset, self.folder, f"g{n}")
        cfg = [f"halt 0x{labels['halt']:04X}", f"max {max(len(entries), 1) * max_per_call + 5000}",
               f"rec 0x{labels['rec_point']:04X} 0x{RES:04X} {RES_LEN}", f"poke 0x{TABLE:04X} {table_bytes(entries).hex()}"]
        cfg += trace_config(c, self.window, extra_window, trampoline_range) if trace else [f"window 0x{self.window[0]:04X} 0x{self.window[1]:04X}"]
        run = self.probe.run(self.variant(code, patches), cfg)
        return run, labels["halt"]

    def run_sweep(self, fixed, role, c=0xFF, trace=False):
        n = next(self.n)
        code, labels = assemble_guest(guest_source("sweep", c, self.entry, (fixed, role)), self.reset, self.folder,
                                      f"s{n}")
        cfg = [f"halt 0x{labels['halt']:04X}", f"max {65536 * STEPS_PER_CALL + 5000}",
               f"rec 0x{labels['rec_point']:04X} 0x{RES:04X} {RES_LEN}"]
        cfg += trace_config(c, self.window) if trace else [f"window 0x{self.window[0]:04X} 0x{self.window[1]:04X}"]
        run = self.probe.run(self.variant(code), cfg)
        return run, labels["halt"]



GUARD_BOUNDARY = {
    # Caller SP = S immediately before the public JSR (after the four operand pushes),
    # the same basis as a dispatcher's FAR_SP_MIN. The four pushes start at caller SP + 4,
    # so the maximum non-wrap value is $FB (pre-push S = $FF): $FC-$FF start those pushes
    # at > $FF, they wrap through $00 and the 4-byte operand access can cross the
    # $2100-$21FF stack page, so the guard rejects them (Owner ruling, #1241 R1).
    # $00-$03 are the wrapped reject ($FC-$FF as seen by the guard's TSX): only the
    # return contract is asserted there, never live-stack protection. This is the
    # guard's basis only: CALLER_SPS above is the arithmetic guest's pre-push S, where
    # $FF is legitimate (it is caller SP $FB at the JSR).
    0x41: {"reject": (0x00, 0x01, 0x02, 0x03, 0x06, 0x0B, 0xFC, 0xFD, 0xFE, 0xFF),
           "accept": (0x0C, 0x10, 0x40, 0xFA, 0xFB)},
    0x4F: {"reject": (0x00, 0x01, 0x02, 0x03, 0x08, 0x0A, 0x0E, 0x0F, 0xFC, 0xFD, 0xFE, 0xFF),
           "accept": (0x10, 0x14, 0x40, 0xFA, 0xFB)},
}
GUARD_OPERANDS = (0x00, 0x80, 0x01, 0x00)  # a=$8000, b=$0001 in push order (a lo, a hi, b lo, b hi)
GUARD_A, GUARD_X, GUARD_Y, GUARD_P = 0xA5, 0x3C, 0x5A, 0x04
GUARD_P_BEFORE = 0x84  # caller P at the JSR: I=1 (sei), N=1 (LDA #$A5), Z=0, C=0 (CLC); only I/T are asserted
GUARD_DIAG = 0x2210


def guard_layout(pre_jsr_sp):
    """Stack layout of a guarded call at caller SP `pre_jsr_sp`.

    `pre_jsr_sp` is S immediately before the public JSR, i.e. after the guest pushed the
    four operand bytes (the dispatcher FAR_SP_MIN basis). Returns (pre_push_sp,
    operand_addrs): the four pushes start at `pre_push_sp` and the operands occupy
    pre_jsr_sp+1..pre_jsr_sp+4 (mod 256), which is also the pop order v3..v0.
    All arithmetic is 8-bit: for caller SP $FC-$FF (and $00-$03) the pushes and the
    callee frame wrap through $00. That layout is real, but it is the out-of-contract
    region, so only the return contract is judged there (see judge_guard).
    """
    pre_jsr_sp &= 0xFF
    pre_push_sp = (pre_jsr_sp + 4) & 0xFF
    return pre_push_sp, [(pre_jsr_sp + 1 + k) & 0xFF for k in range(4)]


def dispatcher_window(data, entry):
    """(start, end) of the dispatcher code, from the slot's JMP target through its reject stub."""
    off = entry - 0xE000
    if data[off] != 0x4C:
        raise ValueError(f"slot entry ${entry:04X} is not a JMP")
    target = data[off + 1] | data[off + 2] << 8
    stub = bytes.fromhex("FA283860")  # PLX PLP SEC RTS
    at = data.find(stub, target - 0xE000)
    if at < 0:
        raise ValueError(f"no reject stub after ${target:04X}")
    return target, at + 0xE000 + len(stub)


def dispatcher_plp_offset(data, entry):
    """File offset of the dispatcher's final PLP (the one that restores caller P)."""
    target, end = dispatcher_window(data, entry)
    base, stop = target - 0xE000, end - 0xE000
    stub = data.rfind(bytes.fromhex("FA283860"), base, stop)
    at = data.rfind(bytes.fromhex("FA2860"), base, stub)
    if at < 0:
        raise ValueError("dispatcher final PLP/RTS not found")
    return at + 1


def guard_guest_source(pre_jsr_sp, entry):
    """One guarded call at caller SP `pre_jsr_sp` (S after the four pushes, before the JSR).

    The guest records the actual pre-JSR S, A/X/Y/P/S after the call and the four bytes
    popped after it, then parks. Final work RAM carries the operand slots and the
    sentinel above the stack, so the probe's final dump proves whether the callee
    consumed or overwrote them. P is captured immediately after the call, before TSX
    (which changes N/Z); the pre-JSR S measurement is followed by a reload of X and A so
    the caller register and flag state at the JSR is unchanged.
    """
    pre_push_sp, _ = guard_layout(pre_jsr_sp)
    sentinel = ""
    if pre_push_sp < 0xFF:
        sentinel = f"""\
    ldx #${pre_push_sp + 1:02X}
    beq @nosent
@sent:
    lda #${SENTINEL:02X}
    sta $2100,x
    inx
    bne @sent
@nosent:
"""
    pushes = "".join(f"    lda #${v:02X}\n    pha\n" for v in GUARD_OPERANDS)
    return f"""\
.setcpu "huc6280"
.segment "CODE"
DIAG = ${GUARD_DIAG:04X}
.export start, halt
start:
    sei
    lda #$F8
    tam #$02                 ; MPR1 = work RAM
    lda #$00
    tam #$40                 ; MPR6 = bank 0: a non-bank6 value the dispatcher must restore
{sentinel}    ldx #${pre_push_sp:02X}
    txs
{pushes}    ldy #${GUARD_Y:02X}
    ldx #${GUARD_X:02X}
    lda #${GUARD_P:02X}
    pha
    plp
    lda #${GUARD_A:02X}
    tsx                      ; X = S before the JSR (TSX sets N/Z)
    stx DIAG+11              ; measured pre-JSR S, independent of the requested value
    ldx #${GUARD_X:02X}               ; restore X (TSX clobbered it)
    lda #${GUARD_A:02X}               ; restore A and the caller N/Z for the JSR
    clc                      ; caller C = 0, so the reject stub's SEC is distinguishable
    jsr ${entry:04X}
    sta DIAG+0               ; A after
    stx DIAG+1               ; X after
    sty DIAG+2               ; Y after
    php
    pla
    sta DIAG+4               ; P after (B set by PHP), captured before TSX changes N/Z
    tsx
    stx DIAG+3               ; S after the call
    pla
    sta DIAG+5               ; popped bytes, top first
    pla
    sta DIAG+6
    pla
    sta DIAG+7
    pla
    sta DIAG+8
    tsx
    stx DIAG+9               ; S after the four pops (= pre-JSR S)
    lda #$5A
    sta DIAG+10              ; reached-post magic
    cld
halt:
    bra halt
"""


def judge_guard(slot, pre_jsr_sp, body_run, disp_run, expected=None):
    """Contract checks for one guarded call at caller SP `pre_jsr_sp` (pre-JSR S).

    `expected` is the product on the accept path. Only the P bits the run can attribute are
    asserted: I/T on both paths and C on reject (SEC is the last P write before RTS). The
    pinned core's PLP is partial, so N/Z/V/D preservation is structural (entry PHP / final
    PLP pairing in far_call.inc), not asserted from the run.
    """
    final = bytes.fromhex(body_run["obs"]["final"]["work_ram_hex"])
    loaded = body_run["obs"]["loaded"]["mpr"]
    mpr = body_run["obs"]["final"]["mpr"]
    diag = final[GUARD_DIAG - 0x2000:GUARD_DIAG - 0x2000 + 12]
    pre_push_sp, operands = guard_layout(pre_jsr_sp)
    floor = 0x0C if slot == 0x41 else 0x10
    accept = floor <= pre_jsr_sp <= 0xFB
    # Caller SP $00-$03 or $FC-$FF: the pushes and the frame wrap through $00, bytes
    # above caller SP are written before the guard can stop it and the JSR/PHP/PHX
    # frame overlaps the operand block. Only the return contract is asserted
    # (balanced SP, return PC, A/X/Y, defined P, no body, no MPR switch), never
    # live-stack or operand preservation.
    wrapped = pre_jsr_sp > 0xFB or pre_jsr_sp < 0x04
    problems = []
    if diag[10] != 0x5A:
        problems.append("return PC: post-call magic not recorded")
    # Check the pre-JSR SP from what the guest measured, not from the requested value:
    # DIAG+11 is S just before the JSR and DIAG+3 is S just after the RTS returned.
    if diag[11] != pre_jsr_sp:
        problems.append(f"measured pre-JSR S {diag[11]:02X} != requested caller SP {pre_jsr_sp:02X}")
    if diag[3] != diag[11]:
        problems.append(f"S after call {diag[3]:02X} != measured pre-JSR S {diag[11]:02X}")
    if diag[9] != pre_push_sp:
        problems.append(f"S after pops {diag[9]:02X} != pre-push S {pre_push_sp:02X}")
    if diag[9] != (diag[11] + 4) & 0xFF:
        problems.append(f"S after pops {diag[9]:02X} != measured pre-JSR S + 4 ({(diag[11] + 4) & 0xFF:02X})")
    if (diag[4] & 0x24) != (GUARD_P_BEFORE & 0x24):
        problems.append(f"P after {diag[4]:02X}: I/T {diag[4] & 0x24:02X} != caller {GUARD_P_BEFORE & 0x24:02X}")
    if mpr[6] != 0:
        problems.append(f"MPR6 not restored to the initial non-bank6 0: {mpr[6]}")
    if mpr[7] != loaded[7]:
        problems.append(f"MPR7 changed {loaded[7]} -> {mpr[7]}")
    if not wrapped:
        sentinels = [a for a in range(pre_push_sp + 1, 0x100)]
        bad_sent = [a for a in sentinels if final[0x100 + a] != SENTINEL]
        if bad_sent:
            problems.append(f"live-stack sentinel overwritten at {[hex(a) for a in bad_sent[:4]]}")
    body_steps = body_run["summary"]["routine_steps"]
    mpr_changes = disp_run["summary"]["mpr_changes"]
    if accept:
        if body_steps == 0:
            problems.append("body not executed on an accept case")
        if mpr_changes == 0:
            problems.append("no MPR6 switch observed on an accept case")
        if expected is not None:
            product = (diag[5] << 24) | (diag[6] << 16) | (diag[7] << 8) | diag[8]
            if product != expected:
                problems.append(f"product {product:08X} != {expected:08X}")
        # A/X are declared clobbered on the normal path; Y is contract-preserved.
        if diag[2] != GUARD_Y:
            problems.append(f"Y after {diag[2]:02X} != {GUARD_Y:02X}")
    else:
        if body_steps != 0:
            problems.append(f"body executed on a reject case ({body_steps} steps)")
        if mpr_changes != 0:
            problems.append(f"MPR switch on a reject case ({mpr_changes})")
        if (diag[0], diag[1], diag[2]) != (GUARD_A, GUARD_X, GUARD_Y):
            problems.append(f"A/X/Y after {(diag[0], diag[1], diag[2])} != {(GUARD_A, GUARD_X, GUARD_Y)}")
        if not wrapped:
            for addr, want in zip(operands, reversed(GUARD_OPERANDS)):
                if final[0x100 + addr] != want:
                    problems.append(f"operand byte ${addr:02X} {final[0x100 + addr]:02X} != {want:02X}")
        # The caller enters with C=0, so the reject stub's SEC is observable. C=1 is
        # auxiliary, not a unique reject code: the normal path restores caller C too.
        if diag[4] & 0x01 != 0x01:
            problems.append(f"reject C=1 signal missing (P after {diag[4]:02X}, caller C=0); "
                            "C=1 is auxiliary, not a unique reject code")
    return problems


def build_default_tables():
    """name -> list of (a, b): boundaries, signed combinations, all EDGES x EDGES, commuted pairs, seeded random."""
    rng = random.Random(RANDOM_SEED)
    boundary = [(a & 0xFFFF, b & 0xFFFF) for a, b in SIGNED_BOUNDARY]
    boundary += [(b, a) for a, b in boundary]  # commutativity
    signs = [(sa * x, sb * y) for sa in (1, -1) for sb in (1, -1) for x in (0, 1, 2, 0x7FFF, 255, 256)
             for y in (1, 3, 0x7FFF, 128) if -32768 <= sa * x <= 32767 and -32768 <= sb * y <= 32767]
    boundary += [(a & 0xFFFF, b & 0xFFFF) for a, b in signs]
    edges = [(a, b) for a in EDGES for b in EDGES]
    random_pairs = [(rng.randrange(65536), rng.randrange(65536)) for _ in range(RANDOM_PAIRS)]
    return {"boundary": boundary, "edges": edges, "random": random_pairs}


def chunks(items, size=MAX_ENTRIES):
    for i in range(0, len(items), size):
        yield i, items[i:i + size]


def find_unique(data, pattern, window, name):
    lo, hi = window.file_offset(window[0]), window.file_offset(window[1])
    hits = [i for i in range(lo, hi - len(pattern) + 1) if data[i:i + len(pattern)] == pattern]
    if len(hits) != 1:
        raise ValueError(f"{name}: pattern {pattern.hex()} found {len(hits)} times in the slot $4F body, want 1")
    return hits[0]


# Byte patterns of the body instructions mutated below. The caller-operand window is
# +6 in the bank6 body (docs/research/mb41-4f-mul16-bank6.md), so these follow the
# linked placement instead of the direct frame: $4F MC_HI $210B->$2111, product top
# store $2109->$210F, ROR multiplier lo $210A->$2110. Body temporaries (MULCP) stay.
def _operand_patterns(window):
    op = 6 if window.bank == 6 else 0
    # M2/M9 address the multiplier copies. MULCP_HI=$2104, MULCP_LO=$2103 in both
    # placements (the $4F byte order is fixed by 0f5a5bba), so only the caller
    # operand patterns move with OP.
    if op:
        return (f"BD{0x0B + op:02X}2110", "BD042110", f"9D{0x09 + op:02X}21", "FD0321",
                f"7E{0x0A + op:02X}21")
    return ("BD0B2110", "BD042110", "9D0921", "FD0321", "7E0A21")


def mutants(data, window, trampoline_addr):
    """name -> (patches, required error kinds, window extra, c, trampoline_range_or_None).

    One edit each; the length and stack effect are kept except M5 (a lost PLA),
    which must be caught as a failed return. Trampoline mutants place a small
    payload at `trampoline_addr` (a safe unused-ROM location, never in the
    reserved $E800-$EFFF probe overlay) and jump to it from the routine body.
    Trace/PC window coverage is extended to include the trampoline range.
    """
    CORR_MC_HI, CORR_MULCP_HI, PROD_TOP_STORE, CORR_SBC_LO, ROR_MUL_LO = _operand_patterns(window)
    f = lambda pat, name: find_unique(data, bytes.fromhex(pat), window, name)
    nop_block = lambda head, name: (lambda at: [(at + 5, b"\xEA" * data[at + 4])])(f(head, name))  # BPL n -> n NOPs
    body_end = window.file_offset(window[0]) + 3

    def tr(code, required, extra, c):
        if window.bank == 6:
            # Resume at an instruction boundary: displace the first three 1-byte
            # instructions (php cld phy), replay them in the trampoline, run the
            # payload, then JMP back to the TSX at +3. The payload's own PHP/PLP
            # stays balanced; the entry PHP remains for the body's final PLP.
            resume = window.file_offset(window[0]) + 3
            payload = bytes([0x08, 0xD8, 0x5A]) + code[:-1] + bytes([0x4C, resume & 0xFF, resume >> 8])
            return (
                [(window.file_offset(window[0]), bytes([0x4C, trampoline_addr & 0xFF, trampoline_addr >> 8])),
                 (trampoline_addr - 0xE000, payload)],
                required,
                extra,
                c,
                (trampoline_addr, trampoline_addr + len(payload)),
            )
        return (
            [(body_end, bytes([0x4C, trampoline_addr & 0xFF, trampoline_addr >> 8])),
             (trampoline_addr - 0xE000, code)],
            required,
            extra,
            c,
            (trampoline_addr, trampoline_addr + len(code)),
        )

    return {
        "M1_multiplicand_correction_NOP": (nop_block(CORR_MC_HI, "M1"), {"product"}, 0, 0xFF, None),
        "M2_multiplier_correction_NOP": (nop_block(CORR_MULCP_HI, "M2"), {"product"}, 0, 0xFF, None),
        "M3_product_top_byte_not_stored": ([(f(PROD_TOP_STORE, "M3"), b"\xEA\xEA\xEA")], {"product"}, 0, 0xFF, None),
        "M4_Y_not_restored": ([(f("7A2860", "M4"), b"\x68")], {"Y"}, 0, 0xFF, None),
        "M5_stack_restore_broken": ([(f("6868686 87A".replace(" ", ""), "M5"), b"\xEA")], {"halt", "S"}, 0, 0xFF, None),
        # The body PLP is masked by the dispatcher PLP that restores caller P afterwards, so
        # M6 targets the dispatcher's final PLP (bank0, outside the body window).
        "M6_PLP_as_PLA": ([(dispatcher_plp_offset(data, 0xE000 + 3 * SLOT), b"\x68")], {"P"}, 0, 0xFF, None),
        # The body PHP/PLP pair is masked by the dispatcher PLP too: M7 targets the dispatcher entry PHP.
        "M7_PHP_as_PHA": ([(dispatcher_window(data, 0xE000 + 3 * SLOT)[0] - 0xE000, b"\x48")], {"P"}, 0, 0xFF, None),
        "M8_CLD_as_NOP": ([(window.file_offset(window[0]) + 1, b"\xEA")], {"product"}, 0, 0xFF, None),
        "M9_correction_SBC_as_ADC": ([(f(CORR_SBC_LO, "M9"), b"\x7D")], {"product"}, 0, 0xFF, None),
        "M10_ROR_as_ROL": ([(f(ROR_MUL_LO, "M10"), b"\x3E")], {"product"}, 0, 0xFF, None),
        # Value-neutral side effects the final RAM diff cannot see: the product, Y, P (PHP/PLP around the probe) and S stay correct.
        "T1_same_value_zero_page_write": tr(TRAMPOLINE_PAYLOADS[0], {"trace"}, 0x100, 0x40),
        "T2_write_and_restore_bss": tr(TRAMPOLINE_PAYLOADS[1], {"trace"}, 0x100, 0x40),
        "T3_io_read": tr(TRAMPOLINE_PAYLOADS[2], {"trace"}, 0x100, 0x40),
        "T4_same_value_stack_below_frame": tr(TRAMPOLINE_PAYLOADS[3], {"trace"}, 0x100, 0x40),
        # c = $40: $2134 is the byte just below the routine's lowest push, $213C a JSR return byte, $2141 the first byte above the frame.
        # Below the lowest push moves with frame_low (bank6: $17): $2134 was the direct-frame address.
        "T6_same_value_below_lowest_push": tr(bytes.fromhex(f"08AD{0x40 - window.frame_low - 1:02X}21"
                                                           f"8D{0x40 - window.frame_low - 1:02X}212860"),
                                              {"trace"}, 0x100, 0x40),
        "T7_same_value_jsr_return_byte": tr(TRAMPOLINE_PAYLOADS[6], {"trace"}, 0x100, 0x40),
        "T8_same_value_above_frame": tr(TRAMPOLINE_PAYLOADS[7], {"trace"}, 0x100, 0x40),
        "T9_same_value_jsr_return_low_byte": tr(TRAMPOLINE_PAYLOADS[8], {"trace"}, 0x100, 0x40),
        "T10_bss_read": tr(TRAMPOLINE_PAYLOADS[9], {"trace"}, 0x100, 0x40),
        "T5_mpr_change": tr(TRAMPOLINE_PAYLOADS[4], {"mpr"}, 0x100, 0x40),
    }


def flag_matrix():
    """Four pairs x all 64 C/Z/I/D/V/N combinations x 4 Y values (P and Y preservation for every flag state)."""
    pairs = [(0x8000, 0x8000), (0x1234, 0xEDCC), (0, 0), (0xFFFF, 0x7FFF)]
    entries = []
    for a, b in pairs:
        for combo in range(64):
            flags = sum(m for bit, m in enumerate(FLAG_BITS) if (combo >> bit) & 1)
            entries += [(a, b, y, flags) for y in (0x00, 0xFF, 0x5A, 0xA5)]
    return entries


def jobs_for_default():
    tables = build_default_tables()
    jobs = []
    for c in CALLER_SPS:
        for name, pairs in tables.items():
            for start, part in chunks(pairs):
                jobs.append((f"{name}-sp{c:02x}-{start}", table_entries(part, start), c))
        for start, part in chunks(flag_matrix()):
            jobs.append((f"flags-sp{c:02x}-{start}", part, c))
    return jobs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--full", action="store_true", help="also run the 786,432-call sweeps (manual)")
    parser.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    started = time.time()
    evidence = {"scope": "DEV ROM real-core run of project-own MA_MUL16S, NOT System Card ABI compatibility",
                "rom_sha256": hashlib.sha256(data).hexdigest(), "caller_sps": list(CALLER_SPS),
                "runs": [], "mutants": [], "sweeps": []}
    with tempfile.TemporaryDirectory(prefix="pce-dev-mul16s-") as tmp:
        rig = Rig(data, args.rom.parent, Path(tmp))
        evidence["window"] = [f"${rig.window[0]:04X}", f"${rig.window[1]:04X}"]
        trampoline_addr = find_trampoline_address(args.rom.parent, args.rom, payload_len=MAX_TRAMPOLINE_PAYLOAD)
        evidence["trampoline"] = f"${trampoline_addr:04X}"
        jobs = jobs_for_default()
        calls = 0

        def do(job):
            label, entries, c = job
            run, halt = rig.run_table(entries, c)
            return job, run, check(label, run, entries, c, halt, frame_low=rig.window.frame_low)

        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            for (label, entries, c), run, errs in pool.map(do, jobs):
                if errs:
                    raise ValueError(f"{label}: FAIL {sorted(errs)}: {next(iter(errs.values()))[0]}")
                calls += len(entries)
                evidence["runs"].append({"label": label, "calls": len(entries), "steps": run["summary"]["steps"],
                                         "routine_steps": run["summary"]["routine_steps"],
                                         "violations": run["summary"]["violations"],
                                         "mpr_changes": run["summary"]["mpr_changes"]})
        evidence["calls"] = calls
        print(f"PASS {calls} calls in {len(jobs)} runs (caller SP {', '.join(f'${c:02X}' for c in CALLER_SPS)}), "
              f"write/read trace clean, {time.time() - started:.0f}s", flush=True)
        # Slot $41 (MA_MUL16U, unsigned) shares the dispatcher and the probe. Its body has no
        # sign-correction copy, so the same normal-path contract is checked with the unsigned
        # product; caller SP $10 is the bank6 floor (body entry $04, X = $00 after 4 pushes).
        rig41 = Rig(data, args.rom.parent, Path(tmp), slot=0x41, probe=rig.probe)
        pairs41 = [(0, 0), (0, 0xFFFF), (0xFFFF, 0), (1, 1), (0xFFFF, 0xFFFF), (0x8000, 0x8000),
                   (0x8000, 2), (2, 0x8000), (0x0100, 0x0100), (0x00FF, 0x0101), (0xAAAA, 0x5555),
                   (0x1234, 0x5678)]
        for c in (0x10, 0xFF):
            entries = table_entries(pairs41)
            run, halt = rig41.run_table(entries, c)
            errs = check(f"slot41-sp{c:02x}", run, entries, c, halt, frame_low=rig41.window.frame_low,
                         expected=lambda a, b: (a * b) & 0xFFFFFFFF)
            if errs:
                raise ValueError(f"slot $41 sp ${c:02X}: FAIL {sorted(errs)}: {next(iter(errs.values()))[0]}")
            evidence["runs"].append({"label": f"slot41-sp{c:02x}", "calls": len(entries),
                                     "steps": run["summary"]["steps"],
                                     "routine_steps": run["summary"]["routine_steps"],
                                     "violations": run["summary"]["violations"],
                                     "mpr_changes": run["summary"]["mpr_changes"]})
        print(f"PASS slot $41 unsigned normal path at caller SP $10/$FF ({2 * len(pairs41)} calls)", flush=True)
        for slot, slot_rig in ((0x41, rig41), (0x4F, rig)):
            body_win = (slot_rig.window[0], slot_rig.window[1])
            disp_win = dispatcher_window(data, slot_rig.entry)
            for kind, sps in GUARD_BOUNDARY[slot].items():
                for pre_jsr_sp in sps:
                    code, labels = assemble_guest(guard_guest_source(pre_jsr_sp, slot_rig.entry), slot_rig.reset,
                                                  Path(tmp), f"guard-{slot:02x}-{pre_jsr_sp:02x}")
                    cfg = [f"halt 0x{labels['halt']:04X}", "max 5000"]
                    body_run = slot_rig.probe.run(slot_rig.variant(code),
                                                  cfg + [f"window 0x{body_win[0]:04X} 0x{body_win[1]:04X}"])
                    disp_run = slot_rig.probe.run(slot_rig.variant(code),
                                                  cfg + [f"window 0x{disp_win[0]:04X} 0x{disp_win[1]:04X}"])
                    expected = None
                    if kind == "accept":
                        expected = model.expected(0x8000, 0x0001) if slot == 0x4F else 0x8000 * 0x0001
                    problems = judge_guard(slot, pre_jsr_sp, body_run, disp_run, expected)
                    if problems:
                        raise ValueError(f"guarded call ${slot:02X} caller SP (pre-JSR) ${pre_jsr_sp:02X}: "
                                         + "; ".join(problems))
                    evidence["runs"].append({"label": f"guard-{slot:02x}-prejsr{pre_jsr_sp:02x}", "kind": kind,
                                             "caller_sp_basis": "pre-JSR (after the four pushes)",
                                             "body_steps": body_run["summary"]["routine_steps"],
                                             "mpr_changes": disp_run["summary"]["mpr_changes"]})
        print("PASS guard normal/reject boundaries (caller SP = pre-JSR S, $41/$4F): "
              + ", ".join(f"${slot:02X} " + "/".join(f"${sp:02X}" for sp in GUARD_BOUNDARY[slot][k])
                          for slot in GUARD_BOUNDARY for k in ("reject", "accept")), flush=True)
        # Mutants: reduced table (boundaries + part of EDGES + part of the flag matrix), one patched ROM each.
        tables = build_default_tables()
        reduced = table_entries(tables["boundary"] + tables["edges"][:100], 0) + flag_matrix()[:128]
        control, control_halt = rig.run_table(reduced, 0x40)
        if check("control", control, reduced, 0x40, control_halt, frame_low=rig.window.frame_low):
            raise ValueError("unmutated control run failed")
        plan = mutants(data, rig.window, trampoline_addr)

        def do_mutant(item):
            name, (patches, required, extra, c, trampoline_range) = item
            run, halt = rig.run_table(reduced, c, patches=patches, extra_window=extra, trampoline_range=trampoline_range)
            if trampoline_range is not None:
                # The PC window spans body..trampoline, so the dispatcher's own
                # MPR6 switch is inside it. A T mutant is about the trampoline's
                # side effect: keep only MPR changes that happened there.
                lo, hi = trampoline_range
                run = dict(run)
                run["mprchg"] = [e for e in run["mprchg"] if lo <= e["pc"] < hi]
                run["summary"] = dict(run["summary"], mpr_changes=len(run["mprchg"]))
            return name, required, run, check(name, run, reduced, c, halt, frame_low=rig.window.frame_low)

        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            for name, required, run, errs in pool.map(do_mutant, plan.items()):
                if not errs or not (set(errs) & required):
                    raise ValueError(f"mutant {name} was NOT rejected as {sorted(required)} (seen: {sorted(errs)})")
                if name.startswith("T") and name != "T5_mpr_change":
                    # A trace mutant is detected by the write/read trace; "halt" may accompany it
                    # because the probe stops at the first trace violation before the guest reaches
                    # its halt loop. Any other error kind (product/Y/P/S/mpr/ram) means the mutant
                    # changed visible state beyond the trace, which is not value-neutral.
                    trace_only = set(errs) - {"halt"}
                    if trace_only != {"trace"}:
                        raise ValueError(f"{name}: a value-neutral side effect must be seen only by the trace, got {sorted(errs)}")
                evidence["mutants"].append({"mutant": name, "kinds": sorted(errs), "required": sorted(required),
                                            "first": next(iter(errs.values()))[0]})
        print(f"PASS mutants rejected {len(evidence['mutants'])}/{len(plan)}: "
              + ", ".join(m["mutant"].split("_")[0] for m in evidence["mutants"]), flush=True)
        if args.full:
            total = 0

            def do_sweep(item):
                fixed, role, c = item
                run, halt = rig.run_sweep(fixed, role, c, trace=True)
                rows = [(pair[0], pair[1], y, p) for pair, y, p in sweep_entries(fixed, role)]
                return item, run, check(f"sweep-{role}-{fixed:04x}-sp{c:02x}", run, rows, c, halt, frame_low=rig.window.frame_low)

            with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                for (fixed, role, c), run, errs in pool.map(do_sweep, [(f, r, c) for c in (0xFF, CALLER_SP_FLOOR)
                                                                       for r in ("multiplier", "multiplicand")
                                                                       for f in SWEEP_FIXED]):
                    if errs:
                        raise ValueError(f"sweep {role} {fixed:04x} sp {c:02x}: FAIL {sorted(errs)}: "
                                         f"{next(iter(errs.values()))[0]}")
                    total += len(run["records"])
                    evidence["sweeps"].append({"fixed": fixed, "role": role, "caller_sp": c,
                                               "calls": len(run["records"]), "steps": run["summary"]["steps"],
                                               "violations": run["summary"]["violations"]})
                    print(f"PASS sweep {role} (fixed ${fixed:04X}, caller SP ${c:02X}): {len(run['records'])} calls, "
                          f"trace clean", flush=True)
            print(f"PASS full sweep: {total} calls, {time.time() - started:.0f}s")
    name = "geargrafx-dev-mul16s-full-evidence.json" if args.full else "geargrafx-dev-mul16s-evidence.json"
    (args.rom.parent / name).write_text(json.dumps(evidence, indent=2) + "\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) or "missing tool" in str(error) else "FAIL"
        print(f"DEV MUL16S integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
