# Logo display: multibank placement and staged display unit (Issue #1248)

Status: **staged, unlinked unit. Bank7 is adopted for the data-only scaffold;
the unit is still not enabled. DEV ONLY. No ROM byte changes, no boot-path
change, no ABI/safety/release-gate change.** Geargrafx display verification
(#1249) is **not run**; see §5. `release_eligible: false`, ABI `UNVERIFIED`,
reference JSR permitted 0/81, `DEV_CALLABLE 0`.

Inputs read for this record (read-only): Issue #1248/#1249 bodies, Issue
#1241/#1260/#1263 records, `docs/1020-multibank-formal.md`,
`docs/1020-multibank-promotion-conditions.md`, `spec/multibank_map.json`,
`spec/multibank_map_dev.json`, `src/bank*.cfg`,
`docs/research/r52-bank-32-table.md`, `docs/research/r49-bank0-api-inventory.md`,
`docs/1247-logo-conversion.md`, and the unmerged branches at
`origin/r25/1241-converge`, `origin/r25/50-wram-dev` (#1260) and
`4897a689` (#1263). `./rom/` was never accessed. #1263 is **not** treated as
merged.

## 1. Capacity evidence

The #1247 conversion data is **3360 B** (tiles 2816 + BAT 512 + palette 32).
Display code is additional. Bank0 figures are the recorded linked measurements
from `docs/1247-logo-conversion.md` (this environment has no cc65, so the ROM
was not rebuilt here; see §5).

| Region | Current use | Free | Why it is not the display placement |
| --- | --- | --- | --- |
| bank0 `OVERRIDES` | API bodies below the `$E800` probe overlay | 213 B; 140 B if unmerged #1260 ($50, 78 B body) lands | 3360 B data cannot fit; bank0 is contested by #1260 and must not be consumed |
| bank0 `OVERRIDES_HI` | new-API tail `$F005-$FFF5` | 21 B | 3360 B cannot fit |
| bank1 | `$3F` body | several KiB | declared `api_slot_3F`; API-body bank, not a data bank |
| bank2 | experimental `$34` body only (40 B) | 8192 B in normal DEV (undeclared padding) | policy-claimed by the experimental profile; reuse needs an Owner decision |
| bank3/4/5 | `$45`/`$42`/`$44` bodies | several KiB each | declared API-body banks |
| bank6 | unclaimed on `origin/main` | 8192 B | **unmerged #1241 claims it** for `$41`/`$4F`; do not take it |
| bank7..31 | undeclared `$FF` padding | 8192 B each | no documented role; bank7 is the lowest wholly unclaimed bank |

The bank0 wrapper in `src/display/logo_display_call.s` is a few dozen bytes and
is the only bank0 part; even the 140 B row is enough for it. The display main
routine (roughly 250 B by instruction count) does **not** fit either bank0 row,
which is why the main routine was staged in the data bank instead.

Measured from linked maps on this branch with the pinned cc65 (not estimates):

| Linked image | Used / window | Free | Detail |
| --- | --- | --- | --- |
| normal DEV bank0 (`dev.map`) | 1940 / 8192 | 6252 | `OVERRIDES` ends `$E72A`; 213 B to `$E800`; `OVERRIDES_HI` `$FF7A-$FFE0`, 21 B to `VECTORS` |
| normal DEV bank1 | 42 / 8192 | 8150 | `CODE $C000-$C029` |
| normal DEV bank3 | 181 / 8192 | 8011 | `CODE $C000-$C0B4` |
| normal DEV bank4 | 288 / 8192 | 7904 | `CODE $C000-$C11F` |
| normal DEV bank5 | 105 / 8192 | 8087 | `CODE $C000-$C068` |
| experimental bank0 | 1912 / 8192 | 6280 | 241 B to `$E800` |
| experimental bank2 | 41 / 8192 | 8151 | `$34` body |
| bank7 scaffold (unlinked, test link) | 3600 / 8192 | 4592 | `LOGO_MAIN $C000-$C0EF` 240 B + `LOGO_DATA $D000-$DD1F` 3360 B |
| bank0 wrapper (unlinked, test link) | 19 B | - | fits the 213 B row and the 140 B #1260 row |

Bank2 in normal DEV, bank6, bank7 and banks 8-31 are undeclared and therefore
entirely `$FF` in the linked images (8192 B window each); #1241 claims bank6 and
#1263 proposes bank7 as data-only.

Related evidence:

- `docs/research/r52-bank-32-table.md` §7: bank2 is claimed by the experimental
  `$34` map; use bank 4+ for normal DEV unless the profiles are merged. §8: no
  document assigns bank 7 or any bank 8-31.
- `docs/research/r49-bank0-api-inventory.md` §13: bank2 reuse is an **Owner
  decision**.
- The current multibank verifier refuses a declared bank with no built slot
  image (`map declares bank{bank} with no built image`). A data-only bank needs
  the #1263 map/verifier extension.

## 2. Bank7 adoption verdict

**Adopted for the logo DATA unit; NOT yet adopted as the execution location of
the display main routine.**

| Contract | Evidence | Verdict |
| --- | --- | --- |
| Normal DEV map | `spec/multibank_map_dev.json` declares banks 0,1,3,4,5; no bank7 | free |
| Experimental map | `spec/multibank_map.json` declares banks 0,1,2,3,4,5; no bank7 | free |
| #1241 (bank6) | `origin/r25/1241-converge` maps `$41`/`$4F` to bank6 and adds `src/bank6.cfg`; no bank7 reference | no conflict |
| #1260 (bank0) | `origin/r25/50-wram-dev` adds `$50` to bank0 `OVERRIDES` (78 B body); no bank7 reference | no conflict |
| #1263 (data-only bank) | `4897a689` adds role `data_only`; its tests use bank7 and `src/bank7/data_logo.s`; a slot may never target it | interface match |
| G5 | G5 image is 256 KiB; non-bank0 banks may be `$FF` padding. `LOGO_DATA_PRESENT = 0` makes the call a no-op and the main routine refuses before any MPR/VDC/VCE access | must stay excluded |

Bank7 is therefore free in every map and every open PR checked, and #1263
already names it as the data-only example. The remaining conflict is semantic:
#1263 documents a data-only bank as "never an execution target", while the
staged wrapper calls `$C000` to run `logo_display_main` from that bank. A
private bank0 `JSR` is not an API slot, but it is still execution from the
window. That execution placement needs an explicit decision; it is not forced
here. Alternatives with evidence:

1. **Bank7 data-only + display main elsewhere.** Cleanest for #1263, but bank0
   has no room for the main routine (above), so it needs an API bank (widens a
   declared role) or the experimental bank2 (Owner decision).
2. **Extend the #1020 bank role** to allow a declared, non-API service bank that
   carries data and private code. This is the architecture already staged; it
   needs a #1020 review, not just the #1263 data-only change.
3. **Use bank2 for both.** It has 8192 B free in normal DEV, but the
   experimental profile owns it for `$34`; this needs an Owner decision.

## 3. Display unit design

Data interface (from merged #1247; only `src/bank7/data_logo.s` includes it):

```text
logo_tile_count   88      logo_bat_columns  16
logo_palette      16 words (RGB333)          logo_bat_rows  16
logo_tiles        88 x 32 B                  logo_bat       256 words (compact 16-column)
```

- **Bank7 window layout.** `src/bank7.cfg` maps the 8 KiB MPR6 window at
  `$C000-$DFFF`. `$C000-$CFFF` is reserved for the display main entry
  (`LOGO_MAIN_ENTRY = $C000`); `LOGO_DATA` starts at `$D000` and the 3360 B data
  ends at `$DD1F`. The display main is **not** declared in any cfg yet.
- **VRAM map.** The HuC6270 background map is fixed at VRAM word 0; tile
  patterns go to VRAM word `$1000` (pattern index * 16 words). The VCE palette
  uses block 0 at `$0000`.
- **BAT upload, row-strided.** The VDC has no 16-column background map; the
  minimum stride is 32 tiles. Row `r` of the compact map is written at
  `VRAM_BAT + r*32`, followed by exactly 16 zero words of padding. Rows 16-31
  are cleared (512 words). A contiguous 256-entry copy would shear the image.
  The padding loop previously wrote 32 words per row (a real stride bug); it now
  writes one word per `dey`.
- **VDC port macros.** `st0`/`st1`/`st2` in `logo_display.inc` now expand to the
  real `$0000`/`$0002`/`$0003` stores. They were used by the staged source but
  never defined, so the source could not assemble.
- **MPR6 save/restore.** `logo_display_call.s` is the bank0-side wrapper:
  `PHP/PHA`, `TMA #$40`, `PHA`, `SEI`, `TAM #$40`, `JSR $C000`,
  `PLA/TAM #$40`, `PLA/PLP`, `RTS`. `logo_display_main.s` never switches MPR6.
- **CPU state.** The main routine saves `P/A/X/Y`, its two zero-page pointer
  bytes and MPR0, and restores them in reverse order. `SEI` is window-local; the
  final `PLP` restores the caller I. No block-transfer instruction is used.
  Caller SP floor is `$0E`; NMI is assumed absent inside the window, as in the
  VDC family.
- **VDC/VCE sequence.** Display off; MWR 32x32; BXR/BYR 0; staged 256x224 timing
  values; tiles; BAT; palette; then CR `$0080` (background on, sprite off, IRQ
  off). The timing values are project-defined staging values (HYPOTHESIS), not
  hardware-verified facts.
- **Safe return to boot.** The routine returns with all MPRs and CPU registers
  as on entry and with VDC/VCE in the documented display state. It never jumps
  to boot code; the normal boot path owns any later VDC re-initialization.
- **G5.** G5 images are bank0 plus `$FF` padding in every other bank. G5 builds
  pass `-D LOGO_DATA_PRESENT=0` (the include defaults it to 1): the wrapper is a
  plain `RTS` and the main routine refuses before any MPR/VDC/VCE access, and it
  imports no logo data symbols. G5 must also exclude the call at build time.
  Nothing in G5 may execute `$FF` from the data-bank window.
- **IPL/startup interaction.** DEV boot only, not an IPL or API-table change. It
  must run after reset MPR0/MPR1/SP setup and before any CD read, and never in
  G5.

## 4. Implemented in this branch (unlinked)

| File | Purpose |
| --- | --- |
| `src/display/logo_display.inc` | interface constants, VDC port macros, bank7 layout, G5 flag |
| `src/display/logo_display_call.s` | bank0-side MPR6 save/switch/restore wrapper |
| `src/display/logo_display_main.s` | data-bank tile/BAT/palette upload and VDC setup |
| `src/bank7.cfg` | unlinked bank7 window; data at `$D000`, `$C000-$CFFF` reserved |
| `src/bank7/data_logo.s` | data-only unit: includes the merged #1247 data and exports the three symbols |
| `tests/host/test_1248_logo_display.py` | synthetic-data host model + static unit checks (23 tests) |
| `tests/host/test_1248_logo_bank7.py` | real-data model, bank7 scaffold, assembly contracts (12 tests) |

`LOGO_CALL` / `LOGO_MAIN` are declared by no bank cfg, and no map references
bank7 or `data_logo.s`, so an accidental link fails closed. No bank0 or
`OVERRIDES_HI` layout is changed and no ROM is built with this code.

## 5. Verification

| Check | Result |
| --- | --- |
| Host tests `test_1248_logo_display.py` | PASS (23) |
| Host tests `test_1248_logo_bank7.py` | PASS (14) |
| Real #1247 data shape and VRAM/VCE upload model | PASS (host model, not hardware) |
| BAT padding word count / VDC instruction use / mnemonic set | PASS (static) |
| MPR6, MPR0, CPU-register and stack-floor contracts | PASS (static) |
| ca65 assembly of main/call/data | PASS (pinned cc65 revision) |
| Unlinked bank7 link (main `$C000-$C0EF` 240 B + data `$D000-$DD1F` 3360 B) | PASS |
| Bank0 wrapper link size | PASS (19 B, fits 213 B and the 140 B #1260 row) |
| Full DEV/G5 ROM build with this unit | not linked, so not applicable |
| Geargrafx logo display (#1249) | **SKIP** |

**Geargrafx: SKIP, and #1249 is BLOCKED.** Nothing is linked or enabled, there
is no boot path that calls the display, and no ROM can be observed. The VCE
palette is write-only on the pinned core, so palette checks stay static even
when display exists. Geargrafx findings are emulator evidence, never proof of
physical-hardware behaviour.

When a linked unit exists, #1249 should check: logo after reset; BAT row stride
(no shear); tile/palette shape and position; transition to normal boot; VDC and
VRAM snapshots non-invasively; VCE palette statically; existing ALLOW/DENY
regressions; and the recorded ROM size and bank placement. No check may be
reported PASS before it runs.

## 6. Remaining work and dependencies

1. **#1263** must merge and its data-only map/verifier support must be used; do
   not duplicate its verifier changes here.
2. **Execution placement decision** for `logo_display_main` (§2): extend the
   bank role, move the routine, or use bank2.
3. Add the bank7 map entry only after 1-2, then assemble/link and measure the
   real bank7 and bank0 usage.
4. Boot-path integration, G5 build exclusion, and a logo-disable path if needed.
5. #1249 Geargrafx verification after 1-4.

### Exact #1263 dependency

When #1263 is merged, the intended map entry is:

```json
"7": {
  "role": "data_only",
  "window": "0xC000-0xDFFF",
  "mpr": 6,
  "source": "src/bank7/data_logo.s"
}
```

with `src/bank7.cfg` linking `LOGO_DATA` at `$D000`. That links the **data only**.
The wrapper must stay disabled until the display main routine has an approved
execution location; enabling it now would call `$C000`, which the data-only path
leaves as `$FF` padding.

## 7. Owner decisions

- Execution placement: extend #1020's bank role for a private service bank,
  move the display main to an API bank, or use experimental bank2?
- Is the logo default-on in DEV boot, and is a disable path required?
- Sequencing of #1263 (data-only bank), #1260 (bank0 capacity) and #1248.
