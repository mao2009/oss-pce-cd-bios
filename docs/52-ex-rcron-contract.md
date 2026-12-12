# $2A EX_RCRON contract notes + D2 limited-functional selection (Issue #52, G5 P0)

Status: **reference contract UNKNOWN; D2 limited-functional experimental
selected (synthetic only).**
**NOT a compatible System Card BIOS. NOT genuine ABI. NOT DEV_CALLABLE.
`release_eligible=false`.** Reference JSR 0/81, genuine ABI VERIFIED 0/81
(unchanged by this document). No System Card image was executed,
disassembled, or copied. No game-disc bytes, titles, paths, hashes, sector
contents, audio, or saves appear here. `./rom/` was not accessed.

Branch basis: `round2/laneC-2A`, base `origin/main` `4c169997`. Related:
#52 (`$2A` EX_RCRON), #53 (`$2B` EX_RCROFF, clear-side pair), #54 (`$2C`
EX_IRQON, bit-3 set), #55 (`$2D` EX_IRQOFF), #802 (G5 path), #843 (CR-family
single source), #844 (CR-shadow false-ok model).

## 1. Scope

The $2A body is a DEV-only experimental head (`NEED_CR2A` in
`src/ex_cr_family.s`) with the same family discipline as the $33/$2C/$2B
heads. It is wired only into opt-in experimental builders
(`cd_2a="experimental"` in `tools/build_ipl_loader_g5_2base.py`); the normal
81-slot API ledger (`spec/dev_implementations.json` id 42) is unchanged and
still `NOT_READY` / `UNKNOWN` / no implementation.

## 2. Grounded vs UNKNOWN

| Item | Status | Basis |
|------|--------|-------|
| VDC CR is R05; bit 2 is the scanline/RCR interrupt enable (`$04`) | **GROUNDED** | Pinned Geargrafx `huc6270_defines.h` (`REG_CR 0x05`, `CONTROL_SCANLINE 0x04`, `R[5]` mask `0x1FFF`) |
| CR bit 2 enable is separate from RCR R06 | **GROUNDED** | Same pinned register map (`REG_RCR 0x06`); setting a CR bit is not an R06 write |
| CR port reads are stale; a work-RAM shadow is required instead of port RMW | **GROUNDED** | Pinned core read-buffer behavior (same hazard as the existing family) |
| "sets bit 2 in VDC reg #5 and updates `$20F3`/`$20F7`" | REFERENCE_ONLY | Zeograd System Card notes (single reverse-engineering source; mirrors NOT implemented here) |
| D2 operation: `CR low |= $04` through the shared `$2502` image, all other CR bits kept, CR high untouched | **PROJECT_SPEC_ONLY** | Family discipline (`$2502`/`$2503` shadow, MPR0=$FF+SEI window, publish before VDC write) |
| Reject on unseeded shadow (`$2503 != $A5`): no VDC/RAM write, C=1 | **PROJECT_SPEC_ONLY** | Family convention; no genuine Carry contract exists (Zeograd OUT N/A) |
| A/X/Y/P preserved, stack balanced, no `$20F3`/`$20F7`/IDR/IRR write | **PROJECT_SPEC_ONLY** | Family discipline; asserted by the real-core harness |
| Genuine `$2A` inputs (A/X/Y/P), outputs, flags, mirrors, CPU-I action, IDR mask, SR handling, R06 handling, timing, handler setup, error codes, generation differences, `$2A`/`$2B` pair semantics | **UNKNOWN** | No public calling convention; the name and the symmetric one-liner are hints, not contracts |

The genuine `EX_RCRON` ABI remains **UNKNOWN/BLOCKED**. D2 is a scope
choice, never a genuine claim.

## 3. D2 body contract

- Entry: real `$E07E` table entry -> `JMP ex_rcron_entry` (BOOT region,
  `$F000-$FFF5`; `$E800-$EFFF` stays reserved for the probe overlay).
- Precondition: MPR1 = `$F8` (work RAM); caller seeds `$2502` (CR-low image)
  and `$2503` = `$A5`.
- ok: `$2502 = $2502 | $04` published first, then CR low written; CR high,
  RCR R06, `$20F3`, `$20F7`, IDR/IRR untouched; AR left at 5; C=0.
- reject: no VDC write, no shadow write; C=1.
- Max 3 transient stack bytes below the JSR return; caller SP >= `$05`.
- 29-byte head + shared 4-byte reject / 13-byte tail (single source, one link
  per image).

## 4. Wiring (opt-in only)

`tools/build_ipl_loader_g5_2base.py` accepts `cd_2a="experimental"` for two
bounded combinations only:

- `$2A`-only (all other experimental slots stub);
- `$2C+$2B+$2A` chain (all other experimental slots stub).

The full ExpH combination (`$4A+$25+$24+$36+$35+$2C+$2B+$2A`) is **refused**:
the linked image overflows the BOOT/CODE budget by 10 bytes. Per the
multi-bank-first policy, the $2A head is not forced in by shrinking another
body or by changing the pinned layout. Any other combination is refused
fail-closed.

## 5. Evidence

- Host: `tests/host/test_build_g5_2a_host.py` (head bytes, stub default,
  $2A-only and chain wiring, manifest flags, bounded-lattice refusals,
  normal-ledger invariance) and the family survey
  `tests/host/test_844_crshadow_survey.py`.
- Real core: `tests/integration/test_g5_rcron_2a.py` (pinned Geargrafx core;
  ok path bit-2 set with other bits/high preserved, bit-3 coexistence,
  SP=$05, unseeded reject, wrong-bit mutant rejected, cold/warm repeatability,
  RAM scope, AR=5, MPR/stack preservation).

Both layers are synthetic-media only. Commercial media: NOT_RUN. A passing
run does not establish the genuine ABI, hardware behavior beyond the pinned
core, or game compatibility.
