# Lane E capacity survey: BLOCKED_CAPACITY basis for $2C (E2) and queued DEV bodies (Refs #926, #1011, #54, #1020)

Status: **BLOCKED_CAPACITY. DEV ONLY. No System Card compatibility implied.**
No reference BIOS code was read, disassembled, executed, or copied. No game-disc
bytes, titles, paths, hashes, sector contents, audio, or saves appear here.
`./rom/` was never accessed in any form. No open-PR branch content is copied or
linked in this lane; PR body sizes below are cited as **measurements of unmerged
branches** (base `00b497db`-era builds), never as merged spec. Nothing here
implements slots `$2C`, `$34`, `$47`, or `$50`, and nothing here closes any issue.

Base: `origin/main 9bed9805` (Wave2 PoC #1023 merged; runtime proof #1024 open).

## 1. Re-confirmed BLOCKED_CAPACITY basis (measured on 9bed9805, `debug` profile)

`python3 tools/build_rom.py --mode debug` exit 0. From `build/debug/bios-dev/dev.map`:

| Segment    | Start   | End     | Size     |
|------------|---------|---------|----------|
| APITABLE   | `$E000` | `$E0F2` | `0xF3`   |
| FALLBACK   | `$E100` | `$E228` | `0x129`  |
| OVERRIDES  | `$E229` | `$E7EA` | `0x5C2` (1474 B) |
| BOOT       | `$F000` | fixed   | —        |
| VECTORS    | `$FFF6` | fixed   | —        |

`$E800`–`$EFFF` is reserved for the diagnostic probe overlay
(`tools/diagnostics.py`, pinned by `tests/host/test_dev_capacity_floor.py`).

- First free byte below the floor: `$E7EB`.
- Headroom: `$E800 - $E7EB = 0x15 = 21 bytes`.
- Reference: #926 measured 2 B headroom at `db53b86`; diets #928/#930/#931/#933/#934/#936
  have since merged, but so have new overrides (22 DEV slots on this HEAD vs 19 at the
  #1011 base); net headroom today is **21 B**.
- Rule: adding an override converts one 5 B FALLBACK stub (`LDX #slot + JMP`) into an
  N-byte OVERRIDES body, so **net bank0 growth = N − 5**. Any N ≥ 27 overflows.

## 2. Needed capacity vs headroom (all BLOCKED on bank0)

| Slot | Item | Body (measured) | Net (body−5) | End on this HEAD | Overflow past `$E800` |
|------|------|-----------------|--------------|------------------|-----------------------|
| `$2C` | E2 EX_IRQON (issue #54; task-given) | 44 B | **+39 B** | `$E811` | **18 B** |
| `$34` | EX_DMAMOD, open PR #1011 R1 (`slot_34.o` Size `0x28` = 40 B) | 40 B | **+35 B** | `$E80D` | **14 B** |
| `$47` | MA_ATNI, open PR #1010 (`slot_47.o` Size `0x3C` = 60 B) | 60 B | **+55 B** | `$E821` | **34 B** |
| `$50` | MA_DIV8U, open PR #1012 (`slot_50.o` Size `0x45` = 69 B) | 69 B | **+64 B** | `$E82A` | **43 B** |

Net arithmetic is base-independent (one stub ↔ one body). Branch `.o` sizes were read
from each PR lane's own `dev.map`, not rebuilt or copied here. **None of the four fits
in the current 21 B headroom.** PR #1011's own base had 43 B headroom (net +33 B at R0,
+35 B at R1); rebased onto this HEAD it overflows too — capacity-blocked, not review-blocked.

## 3. Candidate placement banks

- **bank0** (`$E000`–`$FFFF` window, MPR7=0): full. No further ≥27 B body fits without a
  diet or a layout change. `$E800` relaxation is out of scope (floor test pins it).
- **bank1** (`$C000`–`$DFFF` via MPR6, `src/bank1.cfg`): PoC-only today. Holds the slot
  `$3F` MA_MUL8U body for the `multibank-experimental` profile; the normal DEV ROM is
  unchanged (`release_eligible=false`, API entry `$E0BD` intact). First candidate for
  overflow bodies once the formal foundation lands.
- **banks 2–31**: `0xFF` padding, unused. Available to whatever partition Wave4 defines.
- Formal placement rules do not exist yet: partitioning, per-bank budgets, and the
  production (non-experimental) far-call path are #1020 Wave4 work, not landed.

## 4. Dependency routines that constrain migration

From this HEAD's `dev.map` imports list (merged tree, not speculation):

- `slot_46.o` imports `api_slot_45`: slot `$46` (9 B) **tail-calls slot `$45`** — the two
  must migrate together or `$45` must stay bank0-resident.
- `slot_42.o` imports `div16u_finish` exported by `slot_43.o`: the MA_DIV16S/U pair
  **shares a finish routine** — same co-migration constraint.
- `slot_41.o` imports `mul16s_epilogue` exported by `slot_4F.o`: MA_MUL16U depends on a
  routine living in the MA_MUL16S object — same constraint.
- Exclusive-writer discipline (caller contracts, per routine headers): slot `$34`
  (open PR) would be the exclusive in-tree writer of `$2243`; MPR0=`$FF` + SEI windows
  around VDC ports `$0000`/`$0002` are shared with slots `$2E`/`$3A`. A bank1 dispatcher
  must preserve these orderings (mirror-before-port, MPR restore-before-RTS) across the
  MPR6 switch, or keep such bodies bank0-resident.

## 5. Changes needed AFTER the formal multibank foundation lands (Lane-A dependency list)

"Lane A" = the #1020 Wave4 formal foundation (linker/ledger/verifier/fixture/G5/first
migration). None of the following exists on this HEAD (only the Wave2 PoC #1023 and the
open runtime-proof issue #1024). Lane E migration PRs start only after each dependency
merges; one issue / one branch / one PR per slot, no assigned-issue stealing.

1. **Far-call dispatcher (production)**: MPR6 save/restore, register preservation, and
   the stack contract. PoC state: bank0 dispatcher + `S >= $0B` experimental vs
   `S >= $05` single-bank (`docs/1021-multibank-poc.md`). Formal must define the
   production precondition, the T=1/IRQ-reentrancy position (#1024 scope), and the
   MPR0=`$FF` + SEI window rules for VDC-touching bodies.
2. **Linker**: `bank1.cfg`-class segments for banks 1+, build profile promotion
   (`multibank-experimental` → production path in `tools/build_rom.py`), 256 KiB and
   81-entry table invariance.
3. **Ledger**: `spec/multibank_map.json` extension plus per-migrated-slot updates to
   `spec/dev_implementations.json` and `spec/c3_static_contracts.json` (values-only pins
   follow the slot PR, never ahead of it).
4. **Verifier**: extend `verify_dev_rom*` for cross-bank bodies and shared-routine
   placement (§4 co-migration rules must be machine-checked, not just documented).
5. **Capacity floor update**: per-bank budget rules to replace/augment the single
   `$E800` bank0 rule (`test_dev_capacity_floor.py` stays green throughout; bank1
   `$C000`–`$DFFF` has no probe overlay but needs its own ceiling).
6. **G5 coexistence**: G5/experimental profiles keep building with byte-identical bank0
   where their contracts require it (cf. `test_696_default_image_hash.py`-class pins).
7. **Migration order + per-slot PRs**: owner decides blocked-first (`$2C`/`$34`) vs
   smallest-first; each migration re-runs the full host gate and re-pins hashes/counts.
8. **Runtime proof per migrated slot**: #1024-class real-core execution, MPR save/restore,
   fault injection — PoC success is never ABI VERIFIED.

## 6. What this lane did (independent of unmerged spec)

- `tests/host/test_mb_laneE_blocked_capacity.py` (new): builds **only the merged tree**,
  pins the §1 basis (OVERRIDES end `$E7EA`, headroom 21 B), asserts headroom against
  each §2 net budget (fail-closed: any of these turning false means capacity changed
  and this survey must be redone), and proves the E2 claim with a **synthetic**
  44 B NOP-sled `slot_2C.s` fixture in a temp root — old gates (`build` +
  `verify_dev_rom`) stay green while the floor trips, mirroring the existing
  `test_dev_capacity_floor.py` RED-proof pattern. No PR code, no ABI content.
- This survey doc. No `src/`, `spec/`, `tools/`, `site/`, or count/hash pins touched.

## 7. Status and release condition

**Status: BLOCKED_CAPACITY** (E2 `$2C`, and incidentally `$34`/`$47`/`$50` on this HEAD).
Release condition (either):
- (a) Wave4 foundation merges **and** the slot's own migration PR passes all gates; or
- (b) an approved diet frees ≥ the slot's §2 net bytes with the floor test green and
  all count/hash pins re-pinned.
Until then: no bank0 bodies, no stub conversions, no count/hash pins for unmerged slots.
