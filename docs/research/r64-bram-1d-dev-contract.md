# Round 64 — BRAM facts and the project-defined $1D DEV contract (BM_FILES_DEV_V1)

Status: **DEV contract defined and implemented as a project-defined DEV
service. Genuine $1D ABI remains UNKNOWN/BLOCKED. NOT DEV_CALLABLE.
`release_eligible=false`.** Synthetic media / synthetic BRAM only in
evidence. This document separates verified-by-source facts, emulator
facts, and project-defined choices; nothing here promotes the genuine ABI.

## 1. Facts (classification per docs/39-bm-files-contract.md)

| # | Fact | Class | Source |
|---|---|---|---|
| F1 | Backup RAM size is 2048 bytes ($0800) | CONFIRMED-by-source (emulator) | Pinned Geargrafx core: `GetBackupRAMSize()` returns `0x800`; persistence file is exactly $0800 bytes (`memory_inline.h`, `memory.cpp` in the pinned Geargrafx tree) |
| F2 | Initialized BRAM starts with the 8-byte string `48 55 42 4D 00 A0 10 80` ("HUBM" + `00 A0 10 80`) | CONFIRMED-by-source (emulator) | Geargrafx `k_backup_ram_init_string`; fresh BRAM is zero-filled then seeded with it |
| F3 | BRAM is reachable in bank $F7 (window symbols `IFU_BRAM_LOCK=$FF:1803`, `IFU_BRAM_UNLOCK=$FF:1807`; HuC direct code switches MPR4=$F7) | CONFIRMED-by-source (caller-side) | docs/38-bm-delete-contract.md S1/R25 (HuCC `pcengine.inc`, `hucc-systemcard.asm`); REFERENCE_ONLY, proves caller symbols only |
| F4 | HuC's route-B (non-BIOS) library scans directory entries comparing 12-byte names (`lib2_bm_open`) and checks a 4-byte tag (`lib2_bm_enable`) | CONFIRMED-by-source (caller library) | docs/38 S4 line refs; this is NOT BIOS $1D behavior |
| F5 | `$1D` genuine inputs/outputs/termination/errors/preservation | UNKNOWN | docs/39 D06–D11; no public wrapper, no genuine observation (0/3) |
| F6 | Synthetic in-memory oracle (`SyntheticBram`) is an abstract insertion-ordered list, not a byte format | CONFIRMED (project artifact) | `tools/refobs/slots/slot_1d.py` (PROJECT-INVENTED) |

No other directory-entry layout (name encoding beyond the route-B
12-byte compare, size field position/units, free-space accounting,
checksum) is established by any source available to this project.
Those fields are **not** claimed below; the DEV format in §2 is a
project definition, labeled as such everywhere it is used.

## 2. BM_FILES_DEV_V1 (project-defined DEV contract)

Implemented in `src/overrides/slot_1D.s` (bank0 wrapper) +
`src/bank2/code_cd_read.s` BMFILES segment (bank2 body at $C900).
Fixture/reference model: `tools/bm_files_dev_fixture.py`.

- Entry: JSR $E057. Inputs: buffer pointer lo/hi in $20FA/$20FB
  (caller-set before JSR, same parameter-area convention as $03).
  CR64-01 fix: BRAM is read through MPR4=$F7 at its $8000-$87FF window
  (MPR4 window), never through $2000 (MPR1 Work RAM). CR64-02 fix:
  buffer must satisfy start >= $2200 and end <= $3F60 (clear of the
  $2000-$20FF parameter/scratch page, $2100-$21FF stack page, CD state
  $2400s and TOC state $3F60+); violations fail before any copy.
  Preconditions: T=0, valid stack in work RAM. CR64-03: body CLDs after
  saving caller P; PLP restores D (and I) on every exit.
- DEV image (2048 B): magic `48 55 42 4D 00 A0 10 80` at $0000 (chosen to
  match Geargrafx-initialized images for the synthetic harness; not a
  genuine-format claim), then 14-byte entries: 12-byte NUL-padded name
  (first byte $00 terminates) + u16-LE size.
- Two passes: validate everything (buffer range, magic, bounds, name
  NUL, output capacity) writing nothing; then copy entries verbatim to
  the caller buffer. Read-only: no BRAM/MMIO writes, no IFU lock/unlock
  (genuine lock behavior UNKNOWN; DEV choice documented in slot_1D.s).
- Results (CR64-04 unified PUBLIC contract, wrapper output): success
  A=entry count, C=0, N/Z from count; failure A=1 (bad magic) /
  2 (corrupt directory) / 3 (bad buffer or capacity), C=1; bank absent
  A=9, C=1. The bank2 BODY internally exits A=0 + count in zp $1D on
  success (separated internal contract); the wrapper converts it.
  X/Y/P/MPR4/SP restored; zp $F0-$F7 + $20FA/$20FB + $1C/$1D scratch
  clobbered (documented).
- Ledger: slot 29 `implementation` set, state stays **NOT_READY**,
  ABI status **UNKNOWN**, approval null. ROM pins for the new image are
  part of the pending O-02 re-pin set (not enacted here).

## 3. Evidence

- Host: `tests/host/test_bm_files_dev_fixture.py` (fixture builder +
  reference enumerator mirror, incl. corrupt/capacity cases).
- Real core (normal DEV ROM, synthetic): Stage-6 entry harness shows
  $1D RETURN (sentinels AB/CD) alongside $02 RETURN / $1E RETURN /
  $4A TRAP — see `docs/stage6-api-entry.md`.
- CR64-01/02/03 negative controls (Round 65): Work RAM holds a decoy
  WRONG_RAM directory while BRAM holds BRAM_OK; the fixed body
  enumerates only BRAM_OK (D=0 and D=1 entries, D restored), and the
  pre-fix body enumerated WRONG_RAM (RED recorded). See
  `tests/integration/test_stage6_bm_files_bram_window.py`. Round 64's
  B2 claim is superseded by this correction: BRAM semantics were NOT
  verified in Round 64 (the body read Work RAM).
- NOT_RUN: genuine $1D observation, commercial media, reference BIOS,
  real hardware. Continuous $02→$4A→$1D in one run remains blocked in
  the normal DEV ROM by $4A (Owner O-01); the G5 experimental chain
  (`test_g5_chain_02_4a_continuous.py`) proves $02→$4A in one run with
  $1D as the next (stub) stop there.
