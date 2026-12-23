# CD_READ ($03 / $E009) DEV implementation contract (Issue #12, Lane F Round 44)

Status: **DEV ROM implementation with a PROJECT-DEFINED contract.**
This is **not** the genuine System Card CD_READ ABI, **not** DEV_CALLABLE, and **not** a
reference-BIOS claim. `spec/api_contracts.json` slot 3 keeps `verification.status: NOT_RUN`,
`implementation_status: NOT_STARTED`; the DEV ledger (`spec/dev_implementations.json` slot 3)
records `NOT_READY` with no approval. Reference ABI VERIFIED stays 0/81, DEV_CALLABLE stays 0,
`release_eligible` stays `false`.

Implementation: `src/overrides/slot_03.s` (bank0 wrapper) + `src/bank2/code_cd_read.s`
(engine) + `src/bank2/data_cd_read.s` (signature). Placement is documented in §8.

Related documents: [cd-read-contract.md](cd-read-contract.md) (genuine callee ledger, unchanged),
[cd-read-mode-contract.md](cd-read-mode-contract.md), [cd-read-diagnostic.md](cd-read-diagnostic.md),
[cd-read-v16-prep.md](cd-read-v16-prep.md).

## 1. Evidence vocabulary used here

The project separates axes (see [abi-verification-tiers.md](abi-verification-tiers.md)). This
document uses three words only:

* **SOURCE_CONFIRMED** - a fact stated by a fixed-revision public *caller-side* source (HuCC
  headers/callers). It describes what callers do or expect, never what the callee returns.
* **PROJECT-DEFINED** - a choice made by this DEV implementation because the callee behaviour is
  not observable and no reference execution is allowed. It is a contract of this ROM only.
* **UNKNOWN** - no admissible evidence. Not "probably", not "same as Hu-Go!".

A caller expectation is never evidence of callee behaviour: "HuCC branches on A" is
SOURCE_CONFIRMED as a caller fact and UNKNOWN as a callee return value. No measurement of the
genuine `$E009` exists (`CALLEE_REAL_CORE_RUNS = 0`), and none is claimed here.

## 2. Caller-visible items

Work-RAM argument block: `$20F8-$20FF` (bank `$F8`, CPU addresses), words low byte first.

| Address | Name | Meaning in caller sources | Status |
| --- | --- | --- | --- |
| `$20F8` | `_al` | mode 0: byte count low; mode 3: sector count | SOURCE_CONFIRMED (caller usage) |
| `$20F9` | `_ah` | mode 0: byte count high | SOURCE_CONFIRMED (caller usage) |
| `$20FA` | `_bl` | mode 3: destination bank (card RAM `$68-$87`, §3.2) | SOURCE_CONFIRMED (caller usage) |
| `$20FB` | `_bh` | mode 0: destination address high | SOURCE_CONFIRMED (caller usage) |
| `$20FC` | `_cl` | sector number high | SOURCE_CONFIRMED (caller usage) |
| `$20FD` | `_ch` | sector number middle | SOURCE_CONFIRMED (caller usage) |
| `$20FE` | `_dl` | sector number low | SOURCE_CONFIRMED (caller usage) |
| `$20FF` | `_dh` | destination mode | SOURCE_CONFIRMED for modes 0/3 descriptions; complete mode list UNKNOWN |

Other items:

| Item | Status | Note |
| --- | --- | --- |
| Entry `$E009` = `$E000 + 3*$03`, MPR7 = bank 0 at call | SOURCE_CONFIRMED (HuCC `pcengine.inc`) | The table wiring is the project's own (`spec/api_slots.json`). |
| `_bx` = destination (mode 0) | SOURCE_CONFIRMED (caller usage) | Interpreted as a work-RAM CPU address here. |
| `_ax` = byte count (mode 0), `_al` = sectors (mode 3) | SOURCE_CONFIRMED (caller usage) | Units as described by callers. |
| Block-number base: CD_BASE-relative or absolute | UNKNOWN | §7. |
| Return value, flags, X/Y, MPR, stack, IRQ of the genuine callee | UNKNOWN | §5 defines only this DEV contract. |
| Valid mode list, count 0/upper bounds, bank wrap, VRAM modes | UNKNOWN | Unsupported modes fail closed here. |

## 3. Implemented modes

### 3.1 Mode 0 (`_dh = 0`): local-RAM byte transfer

* Read `_ax` bytes starting at the sector addressed by `_cl:_ch:_dl` into work RAM at
  `_bx` (16-bit, low byte at `$20FA`).
* `_ax = 0` is a defined no-op success: A = 0, no CD bus access, no RAM write.
* `1 <= _ax <= $1E00` and `$2200 <= _bx` and `_bx + _ax <= $4000`; otherwise error 9 before
  any bus access. `$2200` keeps the destination clear of the zero-page scratch, the argument
  block (`$20F8-$20FF`) and the HuC6280 stack page (`$2100-$21FF`).
* Whole 2048-byte sectors are consumed from the drive. Bytes past `_ax` in the last sector are
  read and discarded, so exactly `[bx, bx+ax)` is written.

### 3.2 Mode 3 (`_dh = 3`): bank transfer

* MPR3 (`$6000-$7FFF`) is set to bank `_bl`; `_al` whole sectors are written at the window
  start `$6000` (offset 0). `1 <= _al <= 4` (4 × 2048 = 8192 fits the window).
* `_bl` must be a writable card-RAM bank of the Super CD RAM window, **`$68-$87`**: the
  192 KiB Super CD expansion (`$68-$7F`) plus the 64 KiB CD RAM (`$80-$87`) listed in
  [system-card-rom.md](system-card-rom.md) ("Peripheral RAM and IO are outside the ROM
  image"). The IPL loader maps its MPR2..6 windows to these banks
  ([635-public-ipl-format.md](635-public-ipl-format.md) §2: DEV MPR bytes must already be
  `$80..$87`; PUBLIC maps the raw index to `$80 + index`). Any other value - ROM/file banks
  `$00-$1F` (including bank0 and the CD_READ engine bank `$02`), BRAM `$F7`, work RAM
  `$F8-$FB`, I/O `$FF` - is refused with **error 9 before any CD bus access**, with no
  destination write and MPR3 restored. Whether the 192 KiB expansion is physically present
  is a media/configuration property this routine cannot detect; the DEV target core is
  configured with 192 KiB card RAM.
* `_bx` / `_bh` are **not used** by mode 3 (the bank is the destination). The offset inside
  the bank is UNKNOWN in the caller ledger, so this contract fixes it at 0 rather than guess.
* MPR3 is saved before the switch and restored on every return path.

### 3.3 Every other mode: fail closed

`_dh` = `$FE`, `$FF` (VRAM), `1`, `2`, `4`, `5`, `6` and any other value return **error 9**
with **no CD bus access**, **no MPR3 change**, and **no destination write**. VRAM behaviour is
not guessed.

## 4. Sector address model

The sector triple `_cl:_ch:_dl` is treated as a **24-bit absolute LBA** (`_cl` high, `_ch`
middle, `_dl` low) and must be `< $200000`; larger values return error 9. This is the same
absolute-LBA discipline as the measured READ(6) transport path
([cd-read-contract.md](cd-read-contract.md) T1) and is **PROJECT-DEFINED**. Whether the genuine
CD_READ adds a base set by CD_BASE (#11) is **UNKNOWN**; this DEV contract does not implement
CD_BASE and does not claim a base-relative interpretation.

## 5. Return convention (PROJECT-DEFINED)

| Resource | Result |
| --- | --- |
| A | `0` = success; nonzero = error code (§6) |
| N, Z | from A (`N` = bit 7 of A, `Z` = A == 0) |
| C, V, T, D, I | restored from the caller's P; not part of the result |
| X, Y | preserved |
| MPR0 | saved, set to `$FF` for the CD I/O window, restored |
| MPR3 | saved, set to `_bl` only for a validated mode 3 request (card RAM `$68-$87`), restored |
| MPR6 | saved by the bank0 wrapper, set to bank 2, restored |
| MPR1 | never remapped; caller must have MPR1 = `$F8` (work RAM/stack) on entry |
| Argument block `$20F8-$20FF` | read only, never written |
| Work RAM `$2000-$2022` | transient scratch (zero page `$2000-$201A` plus the READ(6) CDB at `$201D-$2022`), **clobbered** |
| Stack | balanced on every path; deepest path pushes 15 (`$0F`) bytes below the caller SP (caller JSR 2 + wrapper `php/pha` 2 + wrapper `jsr` 2 + engine `php/phx/phy/pha/pha` 5 + engine `jsr` 2 + `cr_ack` `jsr` 2), so caller SP before the JSR must be >= `$0F`; reserve 3 more for one NMI frame (`$12`) |

The wrapper and engine mask IRQs (`SEI`) for the MPR switch and the bus transfer and restore
the caller's I on return. NMI is assumed absent (same assumption as the existing multibank
dispatchers); an NMI handler must be bank-agnostic or not run during the call.

## 6. Error codes (PROJECT-DEFINED, not genuine BIOS codes)

| Code | Meaning |
| --- | --- |
| 0 | success: all requested bytes transferred, GOOD status, COMMAND COMPLETE, bus free |
| 1 | bus not free after the SCSI bus reset |
| 2 | selection never reached the COMMAND phase |
| 3 | REQ for a command byte never arrived |
| 4 | DATA_IN timeout |
| 5 | STATUS phase before all data (no data / short read; also a start LBA past the disc end) |
| 6 | SCSI status or message byte not GOOD/COMPLETE |
| 7 | STATUS / MESSAGE_IN / bus-free timeout |
| 9 | invalid request (unsupported mode, count, destination, LBA, or destination bank) |
| 10 | REQ/ACK handshake timeout |

Codes follow the existing diagnostic stage vocabulary in
[cd-read-diagnostic.md](cd-read-diagnostic.md). They are not the System Card's codes, which are
UNKNOWN.

## 7. Base-sector interpretation: UNKNOWN

Callers pass a 24-bit block number, and HuCC's `get_file_lba` suggests a file-relative value,
but no admissible source fixes whether the genuine BIOS adds a base. This DEV implementation
therefore uses the absolute LBA directly, exactly like the measured READ(6) path, and says so
instead of guessing. A caller that needs CD_BASE-relative addressing must add the base itself
until #11 is resolved.

## 8. Placement and bank0 capacity

Measured bank0 headroom before this change: 201 B below the reserved `$E800-$EFFF` probe
overlay, plus 21 B free in `OVERRIDES_HI`. The engine is 654 B, so it cannot live in bank0
without eroding reserved space. Slot `$03` is also in `G5_REQUIRED_API_SLOTS`, so it cannot be
moved to a standard multibank API slot (G5 would classify it fail-closed and conflict with the
required list).

Placement therefore uses the existing code+data bank pattern of the bank7 logo unit:

* `src/overrides/slot_03.s` - 46-byte bank0 wrapper in `OVERRIDES` (net +41 B over the 5-byte
  fallback stub): saves MPR6, selects bank 2,
  checks the bank2 signature, calls `$C000`, restores MPR6.
* `src/bank2/code_cd_read.s` - engine at `$C000` (`CODE`).
* `src/bank2/data_cd_read.s` - `cd_read_signature` at `$D000` (`DATA`).
* `spec/multibank_map_dev.json` declares bank 2 as `code_data` with entry `cd_read_engine`.

When bank 2 is absent (G5 bank0-only images leave every other bank `$FF`), the signature check
returns error 9 instead of executing padding. G5 builds additionally redirect the `$E009` table
entry to their own CD_READ link entry, as before; this change does not alter that redirect or
any G5 gate.

## 9. Evidence

* Host contract/model tests: `tests/host/test_cd_read_slot03_dev.py` (model, argument guards,
  static source properties, wrapper/map consistency).
* Real-core synthetic integration: `tests/integration/geargrafx_dev_cdread.py` (pinned
  Geargrafx, synthetic disc, DEV ROM). Success mode 0 and mode 3, boundary counts, invalid
  mode-3 destination banks (a ROM bank and the engine's own bank) refused with error 9 and
  the card-RAM destination read back unchanged, the same invalid bank refused with no media
  (proving the check precedes the bus), unsupported mode with an untouched sentinel
  destination, no-media, error/timeout paths, register/stack preservation. Real-core
  observations are Geargrafx behaviour, not physical hardware, and not the System Card ABI.

## 10. Non-claims

* Not the genuine CD_READ ABI; no field of `spec/api_contracts.json` slot 3 changed.
* Not DEV_CALLABLE; no owner approval is recorded.
* No System Card compatibility, no commercial-game compatibility, no boot claim.
* No reference BIOS code, no reference execution, no `./rom/` media.
* Modes `$FE`/`$FF` (VRAM), 1/2/4/5/6, CD_BASE, IRQ-driven transfer, retries and multi-sector
  mode-3 geometry beyond 4 sectors remain UNKNOWN/unimplemented.
* Whether a Super CD expansion is present at `$68-$7F` cannot be detected here; on a
  configuration without it those bank numbers are ROM, and a mode-3 transfer there would not
  be stored even though the routine returns success.
