# R52 Lane B: complete 32-bank inventory

Status: **RESEARCH ONLY. DEV ONLY. No System Card compatibility implied.**
Every number below was measured from project-own build artifacts (a 256 KiB DEV
image, ld65 maps, manifests, linked symbols, linker cfgs and the multibank maps).
No reference BIOS code was read, disassembled, executed or copied. `./rom/` was
not accessed in any form and no game-disc bytes, titles, hashes, sector contents,
audio or saves appear here. ABI stays `UNVERIFIED`; `release_eligible: false`.

## 1. Target and conditions

| Item | Value |
| --- | --- |
| Branch / HEAD measured | `r52/bank-table` at `b672a989f4c3522c8a61ccb90c604acd7109aab2` |
| Latest main at the time | `a6bf33e40bbc394ef1c3c51080bf88e97b081358` (`a6bf33e4`) |
| Code identity | `git diff a6bf33e4..HEAD -- src spec tools` is empty: HEAD adds only `docs/research/r49-bank0-api-inventory.md`, so every linked byte below is the `a6bf33e4` code tree |
| Toolchain | cc65 `71746c829e77f74c2b601a7d16821170c2610df3` (`ca65`/`ld65` V2.19 - Git `71746c829`) |
| Python / platform | 3.12.3, Linux |
| Normal profile | `dev-multibank` via `spec/multibank_map_dev.json` |
| Experimental profile | `multibank-experimental` via `spec/multibank_map.json` |
| Image geometry | 262144 B = 32 x 8192 B; bank0 at MPR7 `$E000-$FFFF`, extra banks at MPR6 `$C000-$DFFF` |

Measured images (SHA-256 of the whole 256 KiB file):

| Profile | File | Size | SHA-256 |
| --- | --- | --- | --- |
| normal | `build/debug/bios-dev/dev-only-not-compatible-syscard3.pce` | 262144 | `b6489d7126bb773f3b333f7a73b764bd121537734a9dac0453b7a300d59872d8` |
| experimental | `build/debug/bios-dev-multibank/dev-multibank-experimental-not-compatible.pce` | 262144 | `25f26da2276c32c612eb8f59e723669f71d44cf612de71607b6487da4ad91ecb` |

Per-bank SHA-256 recorded by the manifests: normal bank0 `e10eb774e507b5e4951c14d460655ce03303087fc014afdad58f97c5c17d2cdb`,
bank1 `1efef9165dcea0630dad4a62b63e32add5abd8958d75f0401fc9de4f442cd030`,
bank3 `07d75ff1db18882c6b8a13d3ab16a7f9edc648ef4ba068ccc1d716be3b308d15`;
experimental bank0 `b262702a5ecb07ec3bf40ff69f2a30043b6373dfd98a60bd6aa0200716546cfa`,
bank2 `a7696fafb6f01832635aae4f0e700a9a5d6c0db414e2be37843ef02d7c03e81c`
(bank1 and bank3 are byte-identical across profiles). Undeclared banks have no
manifest hash because they are pure `$FF` padding.

## 2. Method and evidence legend

Two independent views are used and cross-checked:

- **Linked view** - ld65 segment extents and module sizes (`used`). This is what
  the manifest's `bank_usage[].used` reports.
- **Image view** - a byte scan of the 256 KiB file. This is what actually sits in
  the ROM and it exposes `$FF` bytes *inside* linked segments.

They differ, and the difference is recorded rather than smoothed over: bank0 is
`used` 1970 but contains 1950 non-`$FF` bytes (20 `$FF` operands/padding inside
linked segments), bank3 181 vs 178, experimental bank2 40 vs 39. `used` is the
reserved extent; non-`$FF` is the occupied content. Neither is "free space".

Evidence codes used in the table:

| Code | Artifact |
| --- | --- |
| M | `build/debug/bios-dev/dev.map` (ld65 Segment list + Modules list) |
| ME | `build/debug/bios-dev-multibank/dev.map` (experimental profile) |
| L | `build/debug/bios-dev/dev.lbl` and `dev.dbg` (linked symbols) |
| B1/B2/B3 | `bank1.map`, `bank2.map`, `bank3.map` of the profile that links them |
| U | `manifest.json` `bank_usage` + per-bank hashes |
| I | byte scan of the 256 KiB image (runs of non-`$FF`, padding verification) |
| P | `spec/multibank_map.json` / `spec/multibank_map_dev.json` |
| C | linker cfgs `src/bank0.cfg`, `src/bank1.cfg`, `src/bank2.cfg`, `src/bank3.cfg` |
| V | `tools/multibank_link.py` + `tools/build_multibank_experimental.py` (structural verifier) |
| T | `tests/host/test_dev_capacity_floor.py` (fixed starts, `$E800` floor, padding banks) |
| S | bank body source header contract (`src/bankN/slot_XX_bankN.s`) |

Notation: **N** = normal `dev-multibank`, **E** = `multibank-experimental`.
All address ranges are inclusive. `used` = sum of linked segment sizes in that
bank; `unused` = 8192 - used; **available** = contiguous bytes that a placement
could use under the current contract (never the same as `unused` in bank0).

## 3. Global geometry and constraints (apply to every bank)

- The image is exactly 32 banks x 8192 B (`IMAGE_BYTES`, `BANK_BYTES`); bank `N`
  occupies file bytes `[N*8192, (N+1)*8192)` (`bank_image_offset`).
- Bank0 is MPR7 and is the only bank allowed to own the API table, BOOT and
  VECTORS. Extra banks are MPR6 `$C000-$DFFF` and hold API bodies only
  (`docs/1020-multibank-formal.md` section 1).
- A bank is usable only when it is declared in the active map (`banks[]` with
  `role`/`window`/`mpr`) and has a matching `src/bankN.cfg`, body source,
  bank0 dispatcher and slot entry; all of these are provenance-tracked inputs
  (`tools/build_multibank_experimental.py`).
- A declared bank must contain real linked code: an all-padding image, or an
  entry byte of `$FF`, is refused (`verify_multibank`).
- An undeclared bank must stay entirely `$FF` (`verify_multibank`;
  `test_dev_capacity_floor.test_total_rom_size_and_padding`).
- The map's MPR number must match its window: MPR6 for `$C000`, MPR7 for `$E000`.
  Several physical banks may share one MPR/window pair.
- Hard overflow at 8192 B per bank (`check_overflow`). No smaller per-bank
  budget exists yet: no formal per-bank capacity policy (#1020).
- Every dispatcher assumes `MPR1 = $F8` (stack page) and preserves MPR6/MPR7;
  per-slot stack bounds must be re-proved for each moved body.
- `spec/rom-contract.json` records the syscard mapper as 32 file banks selected by
  ROM bank `b` modulo 32 over banks 0-127 (`syscard_rom_mapping`, SOURCE_FACT from
  emulator sources). Only banks 0-31 exist in this file; banks 32-127 alias them
  in that mapper model. This is a mapping fact, not permission to use a bank.

## 4. The 32-bank table

Columns: `used`, `unused` and `Available` are `normal / experimental`. "Available"
means contiguous bytes usable under the current contract; for undeclared banks it
is the whole window but only after a map/cfg/body/dispatcher declaration.

| Bank | Current purpose (N / E) | used N/E | unused N/E | Available N/E | Reserved / constraints | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | Common bank: API table, fallback stubs, 22 bank0 bodies + dispatchers, BOOT, VECTORS / same + `$34` dispatcher | 1970 / 2050 | 6222 / 6142 | 80 / 0 | `$E800-$EFFF` reserved (2048); fixed starts `$E000`/`$E100`/`$F000`/`$FFF6`; OVERRIDES must start after FALLBACK and end `< $E800`; MPR7 fixed, never switched | M,ME,L,U,I,C,T |
| 1 | `$3F` MA_MUL8U body, 42 B at `$C000-$C029` / same | 42 / 42 | 8150 / 8150 | 8150 / 8150 | MPR6; bodies only; declared in both maps (`role api_slot_3F`); no reserved sub-region; dispatcher is in bank0 | B1,U,P,C,S,I |
| 2 | Padding (undeclared) / `$34` EX_DMAMOD body, 40 B at `$C000-$C027` | 0 / 40 | 8192 / 8152 | 8192 / 8152 | N: undeclared, must stay `$FF`; E: declared (`role api_slot_34`), `$34` body may touch MPR0 only; MPR6 | B2,U,P,C,S,I,V |
| 3 | `$45` MA_SIN body, 181 B at `$C000-$C0B4` / same | 181 / 181 | 8011 / 8011 | 8011 / 8011 | MPR6; bodies only; declared in both (`role api_slot_45`); `$46` tail-jumps into `$45` | B3,U,P,C,S,I |
| 4 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation (unapproved proposal only, section 8); no reserved sub-region | I,V,T |
| 5 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation (unapproved proposal only, section 8) | I,V,T |
| 6 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation (unapproved proposal only, section 8) | I,V,T |
| 7 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation anywhere | I,V,T |
| 8 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 9 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 10 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 11 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 12 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 13 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 14 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 15 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 16 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 17 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 18 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 19 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 20 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 21 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 22 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 23 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 24 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 25 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 26 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 27 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 28 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 29 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 30 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |
| 31 | Padding / padding | 0 / 0 | 8192 / 8192 | 8192 / 8192 | Undeclared; must stay `$FF`; no allocation | I,V,T |

All 32 rows are present. Banks 0-3 are declared in at least one profile; banks 4-31
are undeclared padding in both (normal padding banks: 2 and 4-31, 29 banks;
experimental padding banks: 4-31, 28 banks).

## 5. Bank0 in detail

### 5.1 Region table, normal (`dev-multibank`)

| Region | Inclusive range | Bytes | Source |
| --- | --- | --- | --- |
| API table, 81 x 3-byte `JMP` (`APITABLE`) | `$E000-$E0F2` | 243 | M |
| Alignment/padding gap | `$E0F3-$E0FF` | 13 | `FALLBACK` is pinned at `$E100` (C, T) |
| `FALLBACK`, 57 stubs x 5 B + 2-byte shared halt | `$E100-$E21E` | 287 | M |
| `OVERRIDES` | `$E21F-$E7AF` | 1425 | M |
| - 22 bank0 API bodies | `$E21F-$E733` | 1301 | M Modules list |
| - dispatchers `$3F` 62 + `$45` 62 | `$E734-$E7AF` | 124 | M, L (`api_slot_3F=$E734`, `api_slot_45=$E772`) |
| Contiguous free below the overlay | `$E7B0-$E7FF` | 80 | `$E800 - $E7B0` |
| Reserved diagnostic probe overlay | `$E800-$EFFF` | 2048 | `tools/diagnostics.py`, pinned by T |
| `BOOT` reset marker (`sei; ldx #$FF; bra`) | `$F000-$F004` | 5 | M, L (`reset_not_implemented=$F000`) |
| Upper free region | `$F005-$FFF5` | 4081 | fixed by `BOOT`/`VECTORS` (C, T) |
| `VECTORS`, 5 words | `$FFF6-$FFFF` | 10 | M |
| **Window total** | `$E000-$FFFF` | **8192** | |

Reconciliation: `used` = 243 + 287 + 1425 + 5 + 10 = **1970**; `free` = 13 + 80 +
2048 + 4081 = **6222**; `1970 + 6222 = 8192`. API placement area `$E000-$E7FF` =
243 + 13 + 287 + 1425 + 80 = **2048**, of which 1968 is linked and 80 free.

### 5.2 Region table, experimental (`multibank-experimental`)

| Region | Inclusive range | Bytes | Source |
| --- | --- | --- | --- |
| API table | `$E000-$E0F2` | 243 | ME |
| Alignment/padding gap | `$E0F3-$E0FF` | 13 | as above |
| `FALLBACK`, 56 stubs x 5 B + 2 | `$E100-$E219` | 282 | ME |
| `OVERRIDES` | `$E21A-$E7FF` | 1510 | ME |
| - 22 bank0 API bodies | `$E21A-$E72E` | 1301 | ME Modules list |
| - dispatchers `$34` 85 + `$3F` 62 + `$45` 62 | `$E72F-$E7FF` | 209 | ME, L (`$34=$E72F`, `$3F=$E784`, `$45=$E7C2`) |
| Contiguous free below the overlay | - | **0** | `OVERRIDES` ends at `$E7FF` |
| Reserved diagnostic probe overlay | `$E800-$EFFF` | 2048 | as above |
| `BOOT` | `$F000-$F004` | 5 | ME |
| Upper free region | `$F005-$FFF5` | 4081 | as above |
| `VECTORS` | `$FFF6-$FFFF` | 10 | ME |
| **Window total** | `$E000-$FFFF` | **8192** | |

Reconciliation: `used` = 243 + 282 + 1510 + 5 + 10 = **2050**; `free` = 13 + 0 +
2048 + 4081 = **6142**; `2050 + 6142 = 8192`. API placement area is again
**2048** (243 + 13 + 282 + 1510 + 0). The verifier accepts `OVERRIDES` ending at
`$E7FF` because it refuses only `ov_end > $E800` (V); the next byte is the
reserved overlay. Cross-check: experimental = normal + 85 (`$34` dispatcher) - 5
(one stub removed) = 2050, and headroom 80 - 80 = 0.

### 5.3 What bank0 actually contains

- **API table**: 81 entries at `$E000 + 3*slot`, each a `JMP` to that slot's body,
  dispatcher or fallback stub. Fixed cost 243 B.
- **Fallback stubs**: one 5-byte `LDX #slot; JMP api_unimplemented` per
  unimplemented slot, sharing one 2-byte non-returning halt. 57 stubs in N, 56 in E.
- **22 bank0 API bodies** (1301 B): `$1E,$21,$22,$23,$2D,$2E,$2F,$32,$38,$39,$3A,$3B,$3C,$3D,$3E,$40,$41,$42,$43,$44,$46,$4F`.
  Shared tails live here: `div16u_finish=$E60E` (`$43` owns it, `$42` jumps in) and
  `mul16s_epilogue=$E72F` (`$4F` owns it, `$41` jumps in) (L).
- **Dispatchers**: 62 B each for `$3F` and `$45` in N; plus 85 B for `$34`
  (carry-merge R3-02 form) in E. Each saves MPR6 on the stack, switches it,
  restores it and returns; MPR7 is never switched.
- **BOOT/VECTORS**: a 5-byte reset marker (`sei; ldx #$FF; bra @loop`, X=`$FF`
  distinguishes reset) and five vectors (`IRQ2/BRK`, `IRQ1/VDC`, timer, NMI,
  reset) all pointing at it. This is a DEV marker, not a boot implementation.
- **Reserved `$E800-$EFFF`** (2048 B): the diagnostic probe overlay. It must stay
  `$FF`; anything linked there would be silently discarded by the overlay copy.
  This is the largest locked block in bank0 and an Owner decision, not a diet.
- **Upper `$F005-$FFF5`** (4081 B): unused, but **not** available for API
  placement under the current contract - `BOOT` at `$F000` and `VECTORS` at
  `$FFF6` are fixed and pinned by T, and `src/bank0.cfg` keeps `OVERRIDES` below
  `$E800`. Using it would be a layout change, not a placement.
- **13-byte gap**: unused, not available. `APITABLE` is a fixed 243 B and
  `FALLBACK` is pinned at `$E100`; T also refuses a hidden gap before `OVERRIDES`.

So of 6222 unused bank0 bytes in N, only **80** are contiguous and usable for a
new body today; in E the figure is **0**.

## 6. Banks 1-3 in detail (existing API bodies)

| Bank | Slot / API | Body range | Body bytes | Profile | Dispatcher (bank0) | Stack contract (dispatcher / body) |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `$3F` MA_MUL8U | `$C000-$C029` | 42 | N and E | 62 B at `$E734` (N) / `$E784` (E) | `$0B` / `$05` |
| 2 | `$34` EX_DMAMOD | `$C000-$C027` | 40 | **E only** | 85 B at `$E72F` (E) | `$0A` / `$04` |
| 3 | `$45` MA_SIN | `$C000-$C0B4` | 181 | N and E | 62 B at `$E772` (N) / `$E7C2` (E) | `$08` / `$02` (caller SP >= `$0A`) |

- Each body is the byte-identical algorithm of its `src/overrides/slot_XX.s`
  counterpart with only the segment changed (S); the dispatcher manages MPR6 and
  restores it before `rts`.
- `$34` is the only **experimental-only** bank body: in N, bank2 is undeclared
  padding and `$34` is a fallback stub in bank0. The `$34` body's MPR allowance is
  MPR0 only (`_BODY_MPR_ALLOW` in V).
- `$45` has a dependent: `$46` (9 B, bank0) tail-jumps to `api_slot_45`, so moving
  or re-banking `$45` alone would change `$46`'s bank context.
- Each of these banks has 8150 / 8152 / 8011 contiguous bytes left. Nothing
  reserves a sub-region inside them, so those bytes are usable for further
  bodies in the same bank - subject to map declarations, a dispatcher per slot,
  re-proved stack bounds and the #1020 review gates.

## 7. Candidate banks 4-7

Nothing is allocated. No file in the repository gives banks 4-7 a role, and
**nothing distinguishes 4-7 from 8-31**: they are all undeclared padding with the
same constraints. 4-7 are merely the lowest undeclared banks above the used 1-3.

Constraints for any future placement in 4-7 (or 8-31):

1. Declare the bank in the active map (`banks[]`: `role`, `window`
   `0xC000-0xDFFF`, `mpr` 6) and add a slot entry with `bank`, `dispatcher`,
   `body`, `entry` (P, V).
2. Add `src/bankN.cfg` (CODE at `$C000`, 8192 B window) and the body
   `src/bankN/slot_XX_bankN.s`; add a bank0 dispatcher if the slot has none.
   All become required provenance inputs (V).
3. The bank must carry real code; an all-padding or entry-`$FF` image is refused
   (V).
4. The body must fit the per-slot MPR/stack contract; the dispatcher requires
   `MPR1=$F8`, preserves MPR6/MPR7, and each slot needs a re-proved stack bound
   (`STACK_BOUNDS` in `tests/host/test_wave4_laneB_dispatcher.py`).
5. Hard limit is the 8192 B window; no smaller per-bank budget policy exists.
6. Bank2 is already claimed by the experimental `$34` map; the documented
   recommendation is to use bank 4+ for normal-DEV placements unless the
   profiles are deliberately merged (section 8).
7. Nothing in 4-7 is reserved, and no hardware role attaches to a specific bank
   beyond the MPR6 window mapping.

## 8. Documented allocation plans (recorded, not assumed)

Only these are documented; everything else is an assumption and is not recorded
as a plan:

- `docs/research/r49-bank0-api-inventory.md` section 12 (R4-9 Lane B/D, a
  different session) proposes, explicitly as **unapproved proposals**:
  Wave 1 `$44` -> bank 4 (+43 B bank0), Wave 2 `$41`+`$4F` -> bank 5 (+91 B),
  Wave 3 `$42`+`$43` -> bank 6 (+346 B). No issue or PR has approved them, and
  this lane relocated nothing.
- `docs/1020-mb-laneE-capacity-survey.md` section 3 lists candidate placement
  banks (bank0, bank1, bank2/bank3) without assigning any.
- Bank2's use by the experimental `$34` body is the only de facto claim beyond
  banks 1 and 3; whether bank2 should stay experimental-only is an Owner decision.
- No document assigns bank 7 or any bank 8-31.

## 9. Capacity reconciliation

### 9.1 Per-profile totals (all 32 banks)

| Profile | Declared banks (used) | Undeclared padding | used total | unused total | 262144 check |
| --- | --- | --- | --- | --- | --- |
| normal | 0:1970, 1:42, 3:181 | 29 banks x 8192 = 237568 | 2193 | 259951 | 2193 + 259951 = 262144 |
| experimental | 0:2050, 1:42, 2:40, 3:181 | 28 banks x 8192 = 229376 | 2313 | 259831 | 2313 + 259831 = 262144 |

Unused decomposition - normal: bank0 6222 + bank1 8150 + bank2 8192 + bank3 8011 +
229376 = **259951**. Experimental: bank0 6142 + bank1 8150 + bank2 8152 + bank3
8011 + 229376 = **259831**.

### 9.2 Unused versus available

Available (usable under the current contract) excludes bank0's reserved overlay,
bank0's fixed upper region and the 13-byte table/stub gap:

| Profile | used | bank0 reserved `$E800-$EFFF` | bank0 upper `$F005-$FFF5` | 13-byte gap | available | Sum |
| --- | --- | --- | --- | --- | --- | --- |
| normal | 2193 | 2048 | 4081 | 13 | 253809 | 262144 |
| experimental | 2313 | 2048 | 4081 | 13 | 253689 | 262144 |

Available = bank0 80/0 + bank1 8150 + bank2 8192 (undeclared in N) / 8152 +
bank3 8011 + banks 4-31 229376. The bank2 term in the normal row is structurally
available but is claimed by the experimental profile, so it is a policy limit,
not a physical one.

### 9.3 Bank0 sum to the ROM

Bank0 is one of 32 equal 8192 B banks: 8192 + 31 x 8192 = 262144. Inside bank0,
1970 (N) / 2050 (E) linked + 6222 / 6142 unused = 8192, and the API placement
area is exactly 2048 = half the bank in both profiles.

## 10. Unknowns and limits

- ABI and reference behavior remain `UNVERIFIED` for every slot; this document
  makes no System Card compatibility claim.
- T=1 entry and IRQ reentrancy across the MPR6 switch window remain UNVERIFIED
  (#1024). Dispatchers assume T=0 and `MPR1=$F8`.
- No formal per-bank budget or promotion policy exists for banks 1-31 (#1020);
  "available" here is the geometric window minus linked bytes, not an approval.
- The syscard mapper's modulo-32 bank aliasing is a SOURCE_FACT from emulator
  sources, not physical-hardware proof.
- The bank0 upper region's unusability is a contract conclusion from fixed
  BOOT/VECTORS and the `$E800` floor, not a hardware observation.
- Whether bank2 should be shared between profiles is an Owner decision.
- Allocations proposed in section 8 are unapproved; no plan is assumed.

## 11. Reproduction

```sh
export TOOLS_DIR=/tmp/oss-pce-cd-bios-tools-1000
cd /tmp/r52-B   # branch r52/bank-table at b672a989

# both profiles
python3 tools/build_rom.py --mode debug
python3 tools/build_rom.py --profile multibank-experimental --mode debug

# linked view (bank0 regions, module sizes)
sed -n '/Modules list/,/Exports list/p' build/debug/bios-dev/dev.map
sed -n '/Segment list/,/Exports list/p' build/debug/bios-dev/dev.map
sed -n '/Segment list/,/Exports list/p' build/debug/bios-dev/bank3.map

# manifest view (per-bank used/free/headroom and hashes)
python3 -c "import json;print(json.load(open('build/debug/bios-dev/manifest.json'))['bank_usage'])"
python3 -c "import json;print(json.load(open('build/debug/bios-dev-multibank/manifest.json'))['bank_usage'])"

# image view: per-bank non-$FF count and padding check
python3 -c "
d=open('build/debug/bios-dev/dev-only-not-compatible-syscard3.pce','rb').read()
print(len(d), [sum(1 for x in d[b*8192:(b+1)*8192] if x!=255) for b in range(32)])"
```

No full host suite was run for this lane; the measurements are build artifacts
only.

## 12. Verification performed on this table

Independent re-checks of the numbers above (all passed):

- The 32-bank table contains every bank `0`-`31` exactly once.
- The `used` column equals `manifest.bank_usage[].used` for every bank in both
  profiles; `unused` equals `8192 - used`; `available` equals `80 / 0` for bank0
  and `8192 - used` elsewhere.
- Bank0 region sums are exactly 8192 in both profiles, the API placement area is
  exactly 2048 in both, and `used` equals the sum of linked segment sizes
  (1970 / 2050).
- `used + reserved(2048) + upper(4081) + gap(13) + available = 262144` in both
  profiles.
- Every undeclared bank is all `$FF` in both images; `$E800-$EFFF`,
  `$F005-$FFF5` and `$E0F3-$E0FF` are all `$FF` in bank0 of both images.
- The 22 bank0 body slots in section 5.3 match the OVERRIDES modules that are not
  dispatchers, as parsed from `dev.map`.
