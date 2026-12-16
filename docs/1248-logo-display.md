# Logo display: multibank placement and staged display unit (Issue #1248)

Status: **staged, unlinked unit only. DEV ONLY. No bank placement is fixed, no
ROM byte changes, no boot-path change, no ABI/safety/release-gate change.**
Geargrafx display verification (#1249) is **not run** in this unit; see §5 for
the actual reason and the prepared plan. `release_eligible: false`, ABI
`UNVERIFIED`, reference JSR permitted 0/81, `DEV_CALLABLE 0`.

Inputs read for this record (read-only): Issue #1248/#1249 bodies, Issue #1241
and PR #1258/#1260 descriptions, `docs/1020-multibank-formal.md`,
`docs/1020-multibank-promotion-conditions.md`, `spec/multibank_map.json`,
`spec/multibank_map_dev.json`, `src/bank*.cfg`,
`docs/research/r52-bank-32-table.md`, `docs/research/r49-bank0-api-inventory.md`,
and PR #1258's design doc `docs/1247-logo-conversion.md` via
`git show b2a3da16:docs/1247-logo-conversion.md`. PR #1258 was not merged or
pulled into this branch, and `./rom/` was never accessed.

## 1. Capacity evidence at `bdd97dd4`

The #1247 conversion data is **3360 B** (tiles 2816 + BAT 512 + palette 32).
Display code is additional.

| Region | Current use | Free | Why it is not a placement |
| --- | --- | --- | --- |
| bank0 `OVERRIDES` | API bodies below the `$E800` probe overlay | 213 B; 140 B if unmerged #1260 ($50, 78 B body) lands | 3360 B data cannot fit; bank0 is contested by #1260 and must not be consumed |
| bank0 `OVERRIDES_HI` | new-API tail `$F005-$FFF5` | 21 B | 3360 B cannot fit |
| bank1 | `$3F` body | several KiB | declared `api_slot_3F`; API-body bank, not a data bank |
| bank2 | experimental `$34` body only (40 B) | 8192 B in normal DEV (undeclared padding) | policy-claimed by the experimental profile; see §2 |
| bank3/4/5 | `$45`/`$42`/`$44` bodies | several KiB each | declared API-body banks |
| bank6 | unclaimed on main | 8192 B | **PR #1241 claims it** for `$41`/`$4F` (217 B measured); do not take it |
| bank7..31 | undeclared `$FF` padding | 8192 B each | no documented role; bank7 is the lowest wholly unclaimed bank |

Related evidence:

- `docs/research/r52-bank-32-table.md` §7: "Bank2 is already claimed by the
  experimental `$34` map; the documented recommendation is to use bank 4+ for
  normal-DEV placements unless the profiles are deliberately merged"; §8: "No
  document assigns bank 7 or any bank 8-31."
- `docs/research/r49-bank0-api-inventory.md` §13: whether bank2 stays reserved
  for the experimental `$34` or is reused by normal DEV is an **Owner decision**.
- The multibank verifier refuses a declared bank with no built slot image:
  `tools/build_multibank_experimental.py` `verify_multibank()` raises
  `map declares bank{bank} with no built image`. A data-only bank therefore
  needs a #1020-reviewed map/verifier extension (or must share a bank that
  already hosts a slot body).

## 2. Candidate placement (ranked, not fixed)

No bank number is approved by this unit. The ranked candidates are:

1. **bank7 - preferred technical candidate.** Lowest bank that is unclaimed by
   every profile, every merged map and every open multibank PR. It needs a new
   `src/bank7.cfg` and a #1020-reviewed way to declare a data-only bank (the
   current verifier only builds banks that own a slot body). Risk: the map
   schema/verifier change is the actual gate, not the bank number.
2. **bank2 - only with an explicit Owner decision.** It is physically free in
   normal DEV and already has a cfg, but the experimental profile owns it for
   `$34`. Sharing it across profiles needs per-profile segment control and a
   ruling on the r52 §7 policy question; if `$34` is later promoted to normal
   DEV, the two uses collide.
3. **bank1/3/4/5 - no new bank, but widens an API bank.** These banks already
   have dispatchers and free space. Putting display data there mixes data with
   API bodies and changes their declared role, which also needs #1020 review.
4. **bank6 - rejected here.** It is the target of unmerged PR #1241
   (`$41` MA_MUL16U + `$4F` MA_MUL16S); taking it would create an unmerged-PR
   collision.

## 3. Display unit design

Data interface (from #1247; this unit never includes the data file):

```text
logo_tile_count   88      logo_bat_columns  16
logo_palette      16 words (RGB333)          logo_bat_rows  16
logo_tiles        88 x 32 B                  logo_bat       256 words (compact 16-column)
```

The display consumes `logo_tiles`, `logo_bat`, `logo_palette`; the count symbols
are documented but not imported because their ca65 symbol kind (constant vs
label) is not fixed by the unmerged converter.

- **VRAM map.** The HuC6270 background map is fixed at VRAM word 0 (the pinned
  core computes `bat_address = bat_offset + tile_col` with no BAT base
  register). Tile patterns go to VRAM word `$1000` (pattern index * 16 words).
  The VCE palette uses block 0 at `$0000`.
- **BAT upload, row-strided.** The VDC has no 16-column background map; the
  minimum stride is 32 tiles. Row `r` of the compact map is written at
  `VRAM_BAT + r*32`, followed by 16 zero words of padding. Rows 16-31 are
  cleared (512 words). A contiguous 256-entry copy would shear the image.
- **MPR6 save/restore.** `src/display/logo_display_call.s` is the bank0-side
  wrapper: `PHP/PHA`, `TMA #$40`, `PHA`, `SEI`, `TAM #$40`, `JSR $C000`,
  `PLA/TAM #$40`, `PLA/PLP`, `RTS`. The data-bank routine
  (`logo_display_main.s`) never switches MPR6.
- **CPU state.** The main routine saves `P/A/X/Y`, its two zero-page pointer
  bytes and MPR0 on the stack, and restores them in reverse order. `SEI` is
  window-local; the final `PLP` restores the caller I. No block-transfer
  instruction is used. Caller SP floor is `$0E` (wrapper 3 pushes + JSR, main
  4 register pushes + 2 zero-page saves + MPR0 save + the two JSR return
  addresses); NMI is assumed absent inside the window, as in the VDC family.
- **VDC/VCE sequence.** Display off; MWR 32x32; BXR/BYR 0; staged 256x224
  timing values; tiles; BAT; palette; then CR `$0080` (background on, sprite
  off, IRQ off). The timing values are project-defined staging values
  (HYPOTHESIS), not hardware-verified facts.
- **Safe return to boot.** The routine returns with all MPRs and CPU registers
  as on entry and with VDC/VCE in the documented display state. The normal boot
  path owns any later VDC re-initialization; this unit does not jump to it.
- **G5.** G5 images are bank0 plus `$FF` padding in every other bank. G5 builds
  set `LOGO_DATA_PRESENT = 0`: the wrapper is a plain `RTS` and the main
  routine refuses before any MPR/VDC/VCE access. G5 must also exclude the call
  at build time. Nothing in G5 may execute `$FF` from the data-bank window.
- **IPL/startup interaction.** This is DEV boot only, not an IPL change and not
  an API table change. It must run after the reset MPR0/MPR1/SP setup and before
  any CD read, and must not run in G5.

## 4. Implemented in this branch (unlinked)

| File | Purpose |
| --- | --- |
| `src/display/logo_display.inc` | interface constants, VRAM/VCE map, candidate bank, G5 flag |
| `src/display/logo_display_call.s` | bank0-side MPR6 save/switch/restore wrapper |
| `src/display/logo_display_main.s` | data-bank tile/BAT/palette upload and VDC setup |
| `tests/host/test_1248_logo_display.py` | synthetic-data host model + static unit checks |

The segments are `LOGO_CALL` / `LOGO_MAIN`, which no bank cfg declares, so an
accidental link fails closed. No bank0 or `OVERRIDES_HI` layout is changed and
no ROM is built with this code.

## 5. Geargrafx verification plan (#1249)

**Geargrafx logo display: SKIP in this unit, and #1249 is BLOCKED on #1248
placement/link and on #1258 data merge.** Nothing is linked, there is no boot
path that calls the display, and this unit cannot produce a ROM to observe.
The VCE palette is write-only on the pinned core, so palette checks stay static
(source/data) even when display exists. Geargrafx findings are emulator
evidence, never proof of physical-hardware behaviour.

When a linked unit exists, #1249 should check: logo appears after reset; BAT
row stride (no shear); tile/palette shape and position; transition to the normal
boot path; VDC register and VRAM snapshots non-invasively; VCE palette only
statically; existing ALLOW/DENY regressions; and the recorded ROM size and bank
placement. Each check needs a named test and a stated limitation; no check may
be reported as PASS before it runs.

## 6. Remaining work

1. #1020 review: how to declare a data-only bank (or approve sharing an API
   bank), and the map/verifier extension that goes with it.
2. Owner bank decision (bank2 reuse vs a new data-only bank7).
3. Merge #1258 (logo data) before linking; keep #1260's bank0 claim in mind.
4. Boot-path integration, G5 build exclusion and a logo-disable path if needed.
5. #1249 Geargrafx verification after 1-4.

## 7. Owner decisions

- Bank placement: reuse experimental bank2, or approve a new data-only bank
  (bank7 candidate)?
- Should the display code live in a bank0 wrapper + data bank (as designed
  here), or entirely in one bank?
- Is the logo default-on in DEV boot, and is a disable path required?
- Sequencing of #1258 (data), #1260 (bank0 capacity) and #1248 (display).
