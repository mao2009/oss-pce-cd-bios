"""Shared real-core harness for the DEV VDC CR display APIs (slot $2E EX_BGON;
the $2F-$33 family shares this discipline once the ROM layout allows it).

Each API preserves A/X/Y/P (C=0 on ok, C=1 on uninitialized-shadow reject),
balances the stack and rewrites only the BB/SB bits of VDC CR (R05) selected by
(set_mask, clear_mask), leaving every other CR bit untouched — via the work-RAM
shadow at $2502/$2503 (magic $A5), because the pinned core returns stale data
for CR port reads (MAJOR-1). This module builds the guest program and checks one
run; thin wrappers supply the slot, masks and evidence file name.

Guest program (reset-replacement code):
  1. SEI; CLD; MPR1 = work RAM ($F8); SP = case value; fill the $2300 sentinel.
  2. Seed the shadow ($2502 = pattern low or garbage, $2503 = $A5 or $00) and
     save the original MPR0, open the MPR0=$FF window and program VDC CR to the
     case pattern (low/high), then restore MPR0.
  3. Preset P (PHA/PLP, I=1 in every case), X, Y and A; JSR the slot entry; PHP and
     record A/P/X/Y/SP-after at $2200..$2204. The original MPR0 is kept at $2207
     for the MPR0-restored check.
The authoritative oracle is the probe's independent vdc_cr observation
(GetState()->R[5]); no guest port readback is asserted because the pinned core
returns stale data for CR data-port reads, which would make such an expectation
vacuous (MAJOR-1). The pre-call CR/AR state is known by construction (the guest
programs the case pattern through the window with AR=5 immediately before the
JSR); the post-call state is the probe's cold vdc_cr/vdc_ar observation.
Test patterns never set CR interrupt-enable bits (0-3), so no IRQ can fire.

Requires the pinned cc65 and Geargrafx core (TOOLS_DIR). Missing tools exit 3.
"""


class InvalidObservation(ValueError):
    """Probe observation is missing/malformed; not a contract verdict."""


class ContractViolation(ValueError):
    """A well-formed observation violates the project-own DEV contract."""


SHADOW_LO = 0x2502        # CR-low image (this DEV family is its single writer)
SHADOW_MAGIC = 0x2503     # $A5 iff the shadow is initialized
SHADOW_HI_RSVD = 0x2504   # reserved: CR-high image for the future $2F-$33 family
SHADOW_VALID = 0xA5
STORE = 0x2200            # A/P/X/Y/SP-after at STORE..STORE+4
STORE_MPR0 = STORE + 7    # original MPR0 saved here (8 bytes total, inside the 64-byte window)
SENTINEL = 0x2300         # 16-byte RAM sentinel, must be untouched
SENTINEL_LEN = 16
RUN_STEPS = 1024          # probe cap is 2048; the guest is ~130 instructions
WRAM_BASE = 0x2000        # full work-RAM dump (Issue #242) index 0 = CPU $2000
P_MASK = 0xCF             # PHP sets B (bit 4) and bit 5; PLP ignores them


def sentinel_byte(i):
    return i ^ 0xA5


def window_open():
    """MPR0=$FF window with IRQs masked. Clobbers A. Caller must have saved MPR0."""
    return bytes([0x78,                   # SEI
                  0xA9, 0xFF, 0x53, 0x01])  # LDA #$FF; TAM #$01


def window_close(store_addr):
    """Restore the MPR0 saved at store_addr. Clobbers A."""
    return bytes([0xAD, store_addr & 0xFF, store_addr >> 8,  # LDA store_addr
                  0x53, 0x01])                              # TAM #$01


def guest(reset, entry, cr_low, cr_high, a, x, y, p, sp, seed_shadow=True):
    """Reset-replacement code. seed_shadow=False leaves garbage ($FF) with a zero
    magic to exercise the uninitialized-shadow reject path. Returns (code, halt)."""
    code = bytearray([0x78, 0xD8,                # SEI; CLD
                      0xA9, 0xF8, 0x53, 0x02,    # LDA #$F8; TAM #$02 -> MPR1 = work RAM
                      0xA2, sp, 0x9A])           # LDX #sp; TXS
    code += bytes([0xA2, 0x00,                   # LDX #0 (sentinel fill loop)
                   0x8A, 0x49, 0xA5,             # TXA; EOR #$A5
                   0x9D, SENTINEL & 0xFF, SENTINEL >> 8,  # STA SENTINEL,X
                   0xE8,                         # INX
                   0xE0, SENTINEL_LEN,           # CPX #len
                   0xD0, 0xF5])                  # BNE fill (-11)
    # Save original MPR0 to STORE_MPR0. TMA #$01 is opcode $43 (TAM #$01 is $53).
    code += bytes([0x43, 0x01,                   # TMA #$01 (A = caller MPR0)
                   0x8D, STORE_MPR0 & 0xFF, STORE_MPR0 >> 8])  # STA STORE_MPR0
    # Seed the CR shadow (work RAM, MPR1=$F8 already maps it).
    shadow_lo = cr_low if seed_shadow else 0xFF
    shadow_magic = SHADOW_VALID if seed_shadow else 0x00
    code += bytes([0xA9, shadow_lo, 0x8D, 0x02, 0x25,   # LDA #lo; STA $2502
                   0xA9, shadow_magic, 0x8D, 0x03, 0x25])  # LDA #magic; STA $2503
    # Program the CR pattern through the window.
    code += window_open()
    code += bytes([0xA9, 0x05, 0x8D, 0x00, 0x00,  # LDA #5; STA $0000 (select CR)
                   0xA9, cr_low, 0x8D, 0x02, 0x00,  # LDA #lo; STA $0002
                   0xA9, cr_high, 0x8D, 0x03, 0x00])  # LDA #hi; STA $0003
    code += window_close(STORE_MPR0)
    # Preset regs and call the slot.
    code += bytes([0xA9, p, 0x48, 0x28,             # LDA #p; PHA; PLP (I=1/D=0 in every case)
                   0xA2, x, 0xA0, y,             # LDX #x; LDY #y
                   0xA9, a,                      # LDA #a
                   0x20, entry & 0xFF, entry >> 8,  # JSR entry
                   0x08,                         # PHP (record flags)
                   0x8D, STORE & 0xFF, STORE >> 8,  # STA STORE (A)
                   0x68,                         # PLA
                   0x8D, (STORE + 1) & 0xFF, (STORE + 1) >> 8,  # STA STORE+1 (P)
                   0x8E, (STORE + 2) & 0xFF, (STORE + 2) >> 8,  # STX STORE+2 (X)
                   0x8C, (STORE + 3) & 0xFF, (STORE + 3) >> 8,  # STY STORE+3 (Y)
                   0xBA,                         # TSX
                   0x8E, (STORE + 4) & 0xFF, (STORE + 4) >> 8])  # STX STORE+4 (SP)
    # NOTE: no guest port readback of CR is asserted. On the pinned core a CR
    # data-port read returns stale data, never the live register, so a readback
    # expectation would be vacuous; the vdc_cr oracle in check() is the
    # authoritative hardware observation. (MAJOR-1/MAJOR-2.)
    halt = reset + len(code)
    code += bytes([0x80, 0xFE])                  # BRA -2
    if reset + len(code) > 0xFFF6:
        raise ValueError("BLOCKED: guest code does not fit before the vectors")
    return bytes(code), halt


def _obs_error(label, msg):
    raise InvalidObservation(f"{label}: {msg}")


def _as_int(label, name, value, *, min_v=None, max_v=None):
    if not isinstance(value, int) or isinstance(value, bool):
        _obs_error(label, f"{name} must be an int")
    if min_v is not None and value < min_v:
        _obs_error(label, f"{name} out of range ({value})")
    if max_v is not None and value > max_v:
        _obs_error(label, f"{name} out of range ({value})")
    return value


def _decode_wram_hex(label, row, field="work_ram_hex"):
    try:
        raw = row[field]
    except Exception as err:
        raise InvalidObservation(f"{label}: probe observation lacks valid {field}") from err
    try:
        wram = bytes.fromhex(raw)
    except (TypeError, ValueError) as err:
        raise InvalidObservation(f"{label}: probe observation lacks valid {field}") from err
    if len(wram) < 0x2000:
        raise InvalidObservation(f"{label}: full work-RAM dump too short ({len(wram)} bytes)")
    return wram


def check(label, rows, halt, a, x, y, p, sp, cr_low, cr_high, set_mask, clear_mask,
          seed_shadow=True, extra_pushes=0):
    # --- observation shape/validity (must fail as InvalidObservation, never contract) ---
    if not isinstance(rows, (list, tuple)):
        _obs_error(label, "probe observation rows must be a list/tuple")
    if len(rows) < 1:
        _obs_error(label, "probe observation has no rows")
    cold = None
    loaded = None
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            _obs_error(label, f"probe observation row {i} is not an object")
        try:
            phase = row["phase"]
        except Exception as err:
            raise InvalidObservation(f"{label}: probe observation row {i} lacks phase") from err
        if phase == "cold":
            if cold is not None:
                _obs_error(label, "probe observation has duplicate cold phase")
            cold = row
        elif phase == "loaded":
            if loaded is not None:
                _obs_error(label, "probe observation has duplicate loaded phase")
            loaded = row
    if cold is None:
        _obs_error(label, "probe observation lacks cold phase")

    # Required cold fields/types/ranges.
    for name in ("pc", "sp", "mpr", "work_ram_hex", "vdc_ar", "vdc_cr"):
        if name not in cold:
            _obs_error(label, f"probe observation lacks {name}")
    _as_int(label, "pc", cold["pc"], min_v=0, max_v=0xFFFF)
    _as_int(label, "sp", cold["sp"], min_v=0, max_v=0xFF)
    mpr = cold["mpr"]
    if not isinstance(mpr, (list, tuple)) or len(mpr) != 8:
        _obs_error(label, "mpr must be an 8-element list")
    for j, v in enumerate(mpr):
        _as_int(label, f"mpr[{j}]", v, min_v=0, max_v=0xFF)
    _as_int(label, "vdc_ar", cold["vdc_ar"], min_v=0, max_v=0xFF)
    _as_int(label, "vdc_cr", cold["vdc_cr"], min_v=0, max_v=0xFFFF)

    wram = _decode_wram_hex(label, cold, "work_ram_hex")

    # Loaded row, when present, must also be a well-formed observation.
    before = None
    if loaded is not None and "work_ram_hex" in loaded:
        before = _decode_wram_hex(label, loaded, "work_ram_hex")
    elif loaded is not None:
        _obs_error(label, "probe observation lacks valid work_ram_hex")

    # --- contract checks (only after observation is valid) ---
    if cold["pc"] != halt:
        raise ContractViolation(f"{label}: guest did not reach its halt loop (pc ${cold['pc']:04X}, want ${halt:04X})")
    if cold["mpr"][1] != 0xF8 or cold["mpr"][7] != 0:
        raise ContractViolation(f"{label}: MPR changed (mpr={cold['mpr']})")

    def at(addr):
        return wram[addr - WRAM_BASE]

    if cold["mpr"][0] != at(STORE_MPR0):
        raise ContractViolation(f"{label}: MPR0 not restored (MPR0 ${cold['mpr'][0]:02X}, saved ${at(STORE_MPR0):02X})")
    # The LDA #a after PLP refreshes N/Z from A: fold that into the expectation.
    # (B/T are masked out: PHP always pushes B=1 and the pinned core pushes T=0.)
    # C is the result bit (SETWRT convention): C=0 on ok, C=1 on reject.
    want_p = (p & 0x7C) | (0x80 if a & 0x80 else 0) | (0x02 if a == 0 else 0)
    if not seed_shadow:
        want_p |= 0x01
    got = (at(STORE), at(STORE + 1) & P_MASK, at(STORE + 2), at(STORE + 3))
    want = (a, want_p & P_MASK, x, y)
    if got != want:
        raise ContractViolation(f"{label}: A/P/X/Y observed {[f'${v:02X}' for v in got]}, "
                         f"expected {[f'${v:02X}' for v in want]}")
    if at(STORE + 4) != sp or cold["sp"] != sp:
        raise ContractViolation(f"{label}: stack not balanced (SP after ${at(STORE + 4):02X}, halt ${cold['sp']:02X}, "
                         f"want ${sp:02X})")
    # Full-RAM invariance outside the owned cells FIRST (before the value
    # checks, so a stray write is reported as such): diff loaded (pre-guest)
    # vs cold (post-guest). Owned writes are the STORE record, the seeded
    # shadow bytes, the guest-filled sentinel (verified below) and exactly the
    # stack slots the call may push: JSR return address + PHP + PHA always,
    # plus the MPR0 save on the ok path — i.e. $21(SP-3)..$21(SP) on reject,
    # $21(SP-4)..$21(SP) on ok (MEDIUM-1: PHP/PHA/JSR do write stack RAM, so
    # "zero RAM writes" would be inaccurate; the rest of the stack page stays
    # checked, not blanket-excluded). Anything else changing means the API
    # wrote where it must not.
    if before is not None:
        # ok: JSR(2)+PHP+PHA+MPR0; reject: minus MPR0. extra_pushes counts
        # further caller-state saves a family head performs (e.g. PHX in the
        # shared $30/$31/$33 body), each one byte deeper on both paths.
        depth = (4 if seed_shadow else 3) + extra_pushes
        owned = set(range(STORE - WRAM_BASE, STORE - WRAM_BASE + 8))
        owned |= {SHADOW_LO - WRAM_BASE, SHADOW_MAGIC - WRAM_BASE}
        owned |= {SENTINEL - WRAM_BASE + i for i in range(SENTINEL_LEN)}
        owned |= {0x100 + i for i in range(sp - depth, sp + 1)}
        # STORE_MPR0 ($2207) is inside the STORE window already.
        bad = [WRAM_BASE + i for i in range(0x2000)
               if before[i] != wram[i] and i not in owned]
        # Sentinel cells are verified separately below; report the rest.
        bad = [a for a in bad if not (SENTINEL <= a < SENTINEL + SENTINEL_LEN)]
        if bad:
            shown = " ".join(f"${a:04X}" for a in bad[:8])
            raise ContractViolation(f"{label}: out-of-contract RAM write at {shown}"
                             f" ({len(bad)} bytes differ outside owned cells)")
    want_lo = (cr_low & ~clear_mask) | set_mask
    want_shadow_lo = want_lo if seed_shadow else 0xFF
    want_magic = SHADOW_VALID if seed_shadow else 0x00
    # Authoritative oracle: the VDC's actual CR state from the probe
    # (GetState()->R[5]), independent of any port read (MAJOR-2). No guest
    # port readback is asserted: on the pinned core CR reads return stale
    # data, so such an expectation would be vacuous (MAJOR-1).
    # (vdc_ar/vdc_cr presence and type/range validated above as observation shape.)
    # Pre-call state is known by construction: the guest selects AR=5 and
    # programs the case pattern through the window immediately before the JSR.
    # Post-call state is the cold observation. On the reject path the two must
    # match exactly (no VDC writes); the probe exposes no write-event trace,
    # so this is inferred from (CR, AR, shadow, RAM) invariance.
    pre_vdc = ((cr_high & 0x1F) << 8) | cr_low
    if cold["vdc_ar"] != 5:
        raise ContractViolation(f"{label}: VDC AR ${cold['vdc_ar']:02X}, want $05 (contract: AR left at CR)")
    # LOW-1: the reject-specific CR invariance check runs BEFORE the generic
    # expectation (they coincide when unseeded, so the generic check would
    # otherwise shadow it and the rejection would never name its cause).
    if not seed_shadow and cold["vdc_cr"] != pre_vdc:
        raise ContractViolation(f"{label}: reject path changed VDC CR ${pre_vdc:04X} -> "
                         f"${cold['vdc_cr']:04X} (contract: no VDC write on reject)")
    # CR high bits 13-15 are unwritable (k_register_mask[R05] = 0x1FFF) and read
    # back as 0; mask the expectation the same way the hardware does.
    want_vdc = (((cr_high & 0x1F) << 8) | (want_lo if seed_shadow else cr_low))
    if cold["vdc_cr"] != want_vdc:
        raise ContractViolation(f"{label}: VDC CR ${cold['vdc_cr']:04X}, "
                         f"want ${want_vdc:04X} (independent hardware oracle)")
    if at(SHADOW_LO) != want_shadow_lo or at(SHADOW_MAGIC) != want_magic:
        raise ContractViolation(f"{label}: shadow ${at(SHADOW_MAGIC):02X}{at(SHADOW_LO):02X}, "
                         f"want ${want_magic:02X}{want_shadow_lo:02X}")
    # Reserved CR-high image: this family never writes it; any change is a bug.
    # (Compared against the loaded pre-guest dump when available; otherwise the
    # reset fill is expected to be $00 and any nonzero cold value is reported.)
    loaded_rsvd = before[SHADOW_HI_RSVD - WRAM_BASE] if before is not None else None
    if loaded_rsvd is not None:
        if at(SHADOW_HI_RSVD) != loaded_rsvd:
            raise ContractViolation(f"{label}: reserved shadow ${SHADOW_HI_RSVD:04X} "
                             f"changed ${loaded_rsvd:02X} -> ${at(SHADOW_HI_RSVD):02X} (must be untouched)")
    elif at(SHADOW_HI_RSVD) != 0x00:
        raise ContractViolation(f"{label}: reserved shadow ${SHADOW_HI_RSVD:04X} "
                         f"is ${at(SHADOW_HI_RSVD):02X} (must stay $00)")
    sentinel = bytes(wram[SENTINEL - WRAM_BASE:SENTINEL - WRAM_BASE + SENTINEL_LEN])
    want_sentinel = bytes(sentinel_byte(i) for i in range(SENTINEL_LEN))
    if sentinel != want_sentinel:
        raise ContractViolation(f"{label}: RAM sentinel ${SENTINEL:04X} changed")
    return {"a": a, "x": x, "y": y, "p": f"{p:02X}", "sp": f"{sp:02X}",
            "cr": f"{want_vdc:04X}"}
