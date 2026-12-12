# Lane E capacity survey: $2C (E2) and queued DEV bodies (Refs #926, #1011, #54, #1020)

Status: **RE-MEASURED on `2fd33194`: bank0 capacity no longer blocks any body in §2
individually. The #1020 formal multibank foundation and per-slot review gates remain.
DEV ONLY. No System Card compatibility implied.** (Earlier measurement: 96 B headroom at `c7ca643b`;
the MA_SQRT `$44` diet in #1160 raised it to 116 B.)
No reference BIOS code was read, disassembled, executed, or copied. No game-disc
bytes, titles, paths, hashes, sector contents, audio, or saves appear here.
`./rom/` was never accessed in any form. No open-PR branch content is copied or
linked in this lane; PR body sizes below are cited as **measurements of unmerged
branches** (base `00b497db`-era builds), never as merged spec. Nothing here
implements slots `$2C`, `$34`, `$47`, or `$50`, and nothing here closes any issue.

Base: `origin/main c7ca643b` for the re-measurement row below; the original survey was
written on `origin/main fda163c0` (#1043 diet merged; Wave2 PoC #1023 merged; runtime proof
#1024 open). Rows are SHA-tagged: earlier rows are history, not current spec.

## 1. Original BLOCKED_CAPACITY basis (measured on fda163c0, `debug` profile)

`python3 tools/build_rom.py --mode debug` exit 0. From `build/debug/bios-dev/dev.map`:

| Segment    | Start   | End     | Size     |
|------------|---------|---------|----------|
| APITABLE   | `$E000` | `$E0F2` | `0xF3`   |
| FALLBACK   | `$E100` | `$E228` | `0x129`  |
| OVERRIDES  | `$E229` | `$E7E7` | `0x5BF` (1471 B) |
| BOOT       | `$F000` | fixed   | —        |
| VECTORS    | `$FFF6` | fixed   | —        |

`$E800`–`$EFFF` is reserved for the diagnostic probe overlay
(`tools/diagnostics.py`, pinned by `tests/host/test_dev_capacity_floor.py`).

- First free byte below the floor: `$E7E8`.
- Headroom: `$E800 - $E7E8 = 0x18 = 24 bytes`.
- Rule: adding an override converts one 5 B FALLBACK stub (`LDX #slot + JMP`) into an
  N-byte OVERRIDES body, so **net bank0 growth = N − 5**. On that 24 B row any
  N ≥ 30 overflowed.

### Measurement history (SHA-tagged; superseded rows are history, not spec)

- `c7ca643b` (re-measurement, `make dev-rom`): OVERRIDES `$E224`-`$E79F`, size `0x57C`
  (1404 B), headroom **96 B**, first free byte `$E7A0`, overflow rule N >= 102. 23 DEV
  slots. Every body in §2 now fits individually at this headroom (largest net +64 B);
  the §2 shortfall column describes the historical 24 B row only. `$E800`-`$EFFF`
  remains reserved for the probe overlay.
- `fda163c0` (original survey): OVERRIDES end `$E7E7`, size `0x5BF`, headroom **24 B**.
  The #1043 diet (`slot_44` trial_hi ROL, −3 B) moved the end from `$E7EA` to `$E7E7`.
- `9bed9805` (Wave2 PoC #1023 merge; this lane's original base): OVERRIDES end `$E7EA`,
  size `0x5C2` (1474 B), headroom **21 B**, first free byte `$E7EB`, overflow rule N ≥ 27.
  22 DEV slots on that HEAD vs 19 at the #1011 base.
- `db53b86` (#926 diet-tracker reference): headroom **2 B**; diets
  #928/#930/#931/#933/#934/#936 have since merged alongside new overrides.

The permanent test (`tests/host/test_mb_laneE_blocked_capacity.py`) never pins any of
these rows: it measures the end/headroom from the linked `dev.map` at runtime and
asserts structural gates, so the next diet narrows shortfalls without failing the suite
(PR #1046 R1 review).

## 2. Needed capacity vs headroom (historical: measured at the 24 B row)

| Slot | Item | Body (measured) | Net (body−5) | End on this HEAD | Short at 24 B headroom |
|------|------|-----------------|--------------|------------------|------------------------|
| `$2C` | E2 EX_IRQON (issue #54; task-given) | 44 B | **+39 B** | `$E80E` | **15 B** |
| `$34` | EX_DMAMOD, open PR #1011 R1 (`slot_34.o` Size `0x28` = 40 B) | 40 B | **+35 B** | `$E80A` | **11 B** |
| `$47` | MA_ATNI, open PR #1010 (`slot_47.o` Size `0x3C` = 60 B) | 60 B | **+55 B** | `$E81E` | **31 B** |
| `$50` | MA_DIV8U, open PR #1012 (`slot_50.o` Size `0x45` = 69 B) | 69 B | **+64 B** | `$E827` | **40 B** |

Net arithmetic is base-independent (one stub ↔ one body): nets do not change across
diets, only the shortfalls shrink. Branch `.o` sizes were read from each PR lane's own
`dev.map` (00b497db-era bases, measured there under that lane's conditions), not rebuilt
or copied here, and are cited as unmerged-lane measurements -- never merged spec.
**None of the four fits in the historical 24 B headroom** (shortfalls 15/11/31/40 B).
They all fit in the `c7ca643b` 96 B headroom; that is a capacity measurement, not a
migration or review approval.
For the record, on the superseded `9bed9805` row (21 B headroom) the same nets ended at
`$E811`/`$E80D`/`$E821`/`$E82A` with overflows 18/14/34/43 B. PR #1011's own base had
43 B headroom (net +33 B at R0, +35 B at R1); rebased onto this HEAD it overflows too
-- capacity-blocked, not review-blocked.

## 3. Candidate placement banks

- **bank0** (`$E000`–`$FFFF` window, MPR7=0): 8 B headroom at `4c169997` (the `$30`/`$31`
  EX_SPRON/EX_SPROFF merge consumed the earlier 116 B). A body with net <= 8 B fits in
  `OVERRIDES` without a diet or layout change; larger NEW bodies use the tail segment
  `OVERRIDES_HI` (nominal `$F005`–`$FFF5`, above the probe overlay; per-profile measured
  capacity in `docs/1020-multibank-formal.md` §7.1), not a migration of an existing body.
  Existing bank0 placements are pinned by `spec/bank0_api_placement.json`.
  `$E800` relaxation is out of scope (floor test pins it).
- **bank1** (`$C000`–`$DFFF` via MPR6, `src/bank1.cfg`): holds the slot
  `$3F` MA_MUL8U body in both the `multibank-experimental` and `dev-multibank` profiles.
  The normal DEV ROM is multibank since #1106 (`release_eligible=false`, API entry `$E0BD` intact).
- **bank2 / bank3**: bank2 holds `$34` only in the experimental profile; bank3 holds `$45`
  in both profiles. Remaining banks are `0xFF` padding.
- Per-bank budgets and promotion rules are #1020 work; the shipping map is still
  `spec/multibank_map_dev.json`, and promotion remains gated.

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

- `tests/host/test_mb_laneE_blocked_capacity.py` (diet-proofed per PR #1046 R1 review;
  the pre-#1043 version pinned OVERRIDES end `$E7EA`/headroom 21 B and broke on the
  #1043 diet, and re-pinning to `$E7E7`/24 B is forbidden as it recurs on the next
  diet): builds **only the merged tree**, measures headroom from the linked `dev.map`
  at runtime, and asserts (a) **structural gates** — `$E800` floor intact, 256 KiB
  image, dev.map size/start/end consistency — which a diet can only move away from
  red; (b) **per-slot BLOCKED only where actually short** at the current headroom
  (net vs shortfall kept distinct: net = body−5 is base-independent, shortfall =
  net−headroom is headroom-dependent); (c) the E2 claim with a **synthetic** 44 B
  NOP-sled `slot_2C.s` fixture in a temp root — RED-proof while short (it was 15 B
  short on the 24 B row) and GREEN at the `c7ca643b` 96 B headroom; and (d) a **dynamic** overflow
  fixture with net = headroom+1 that lands on/above `$E800` on *any* tree, plus a
  pure larger-headroom decision check proving improvement never fails the suite.
  Old gates (`build` + `verify_dev_rom`) stay green on every fixture while the floor
  trips, mirroring the existing `test_dev_capacity_floor.py` RED-proof pattern.
  No PR code, no ABI content.
- This survey doc. No `src/`, `spec/`, `tools/`, `site/`, or count/hash pins touched.

## 7. Status and release condition

**Status at `c7ca643b`: bank0 capacity is sufficient** for each of E2 `$2C` (+39 B),
`$34` (+35 B), `$47` (+55 B) and `$50` (+64 B) individually (96 B headroom). The earlier
**BLOCKED_CAPACITY** status (E2 short 15 B; `$34`/`$47`/`$50` short 11/31/40 B) applies
only to the historical 24 B row. Capacity availability is not a migration approval.
Release condition (either):
- (a) Wave4 foundation merges **and** the slot's own migration PR passes all gates; or
- (b) an approved diet frees ≥ the slot's §2 net bytes with the floor test green and
  all count/hash pins re-pinned.
Until then: no bank0 bodies, no stub conversions, no count/hash pins for unmerged slots.
Survey completeness here is independent of any API release: a slot fitting after a diet
is recorded, not celebrated as unblocking, and making an implementation land is not a
condition of this lane.

## 8. $2F EX_BGOFF addition and experimental-profile capacity RED (Refs #57, #1020)

Adding `src/overrides/slot_2F.s` (EX_BGOFF, 36-byte body / 41-byte `slot_2F.o`) on the
Issue #57 branch keeps the **normal DEV ROM** below the floor: `OVERRIDES` ends at
`$E7C3` with **60 bytes (0x3C) of headroom** below `$E800` (`make dev-rom`).

The **multibank-experimental** profile links all normal overrides into bank0 as well (at the time of the `$2F` survey; `$30`/`$31` are now excluded from that profile, see `docs/1020-multibank-formal.md` §8).
There `OVERRIDES` now ends at `$E813`, i.e. **20 bytes past the reserved `$E800`
probe overlay**, so `verify_bank` rejects the profile (`reserved $E800-$EFFF region
not all padding at $E800`). This is a capacity RED in a non-target profile, not a
contract failure of the normal DEV EX_BGOFF implementation: the normal DEV build and
the targeted EX_BGOFF host/real-core tests pass. Resolving it needs a bank-placement
decision under the formal multibank foundation (#1020); this PR deliberately makes no
multibank-map or placement change and does not weaken the `$E800` floor.
