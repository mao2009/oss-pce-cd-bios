# Logo display: multibank placement and staged display unit (Issue #1248)

Status: **linked into the experimental multibank ROM as a bank7 code+data unit
(#1266/#1267 merged contract, code+data role). Not enabled in normal DEV boot; no bank0 boot
call; no ROM pin/manifest update. DEV ONLY.** Geargrafx real-core execution of the handoff ROM
(boot call not enabled) shows no crash/hang (black DEV-stub screen expected). A separate
verification-only ROM (local, call wired, not committed) confirmed logo rendering; see §5/#1249
for evidence boundaries. `release_eligible: false`, ABI `UNVERIFIED`,
reference JSR permitted 0/81, `DEV_CALLABLE 0`.

Inputs read for this record (read-only): Issue #1248/#1249 records, Issue
#1241/#1260/#1266 records, `docs/1020-multibank-formal.md`,
`docs/1020-multibank-promotion-conditions.md`, `spec/multibank_map.json`,
`spec/multibank_map_dev.json`, `src/bank*.cfg`,
`docs/research/r52-bank-32-table.md`, `docs/research/r49-bank0-api-inventory.md`,
`docs/1247-logo-conversion.md`, and the unmerged branches at
`origin/r25/1241-converge` and `origin/r25/50-wram-dev` (#1260). `./rom/` was
never accessed. The data-only bank work previously cited here as #1263 is on
`main` through PR #1262 (commit `4897a689`); code+data bank support is on
`main` through PR #1267 (Issue #1266, merged). This record uses that merged
contract; it does not change the contract.

## 1. Capacity evidence

The #1247 conversion data is **3360 B** (tiles 2816 + BAT 512 + palette 32).
Display code is additional. The linked figures below were measured in this
checkout after syncing `origin/main`, with the pinned cc65 revision from an
external tool cache (`ca65`/`ld65`); normal DEV ROM does not include the logo unit.

| Region | Current use | Free | Why it is not the display placement |
| --- | --- | --- | --- |
| bank0 `OVERRIDES` | API bodies below the `$E800` probe overlay | 213 B (measured `dev.map`); 140 B only if unmerged #1260 ($50, 78 B body) lands | 3360 B data cannot fit; bank0 is contested by #1260 and must not be consumed |
| bank0 `OVERRIDES_HI` | new-API tail `$F005-$FFF5` | 21 B | 3360 B cannot fit |
| bank1 | `$3F` body | several KiB | declared `api_slot_3F`; API-body bank, not a data bank |
| bank2 | experimental `$34` body only (40 B) | 8192 B in normal DEV (undeclared padding) | policy-claimed by the experimental profile; reuse needs an Owner decision |
| bank3/4/5 | `$45`/`$42`/`$44` bodies | several KiB each | declared API-body banks |
| bank6 | unclaimed on `origin/main` | 8192 B | **unmerged #1241 claims it** for `$41`/`$4F`; do not take it |
| bank7..31 | undeclared `$FF` padding | 8192 B each | no documented role; bank7 is the lowest wholly unclaimed bank |

The bank0 wrapper in `src/display/logo_display_call.s` is **19 B**
(`$E000-$E012` in its test link) and is the only bank0 part; even the 140 B row
is enough for it. The display main routine is **241 B** (`$C000-$C0F0`,
measured), not an instruction-count estimate, so it does not fit either bank0
row; that is why the main routine is staged in bank7.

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
| bank7 `LOGO_MAIN` (linked, experimental map / no boot call) | 241 / 4096 code area | 3855 | `LOGO_MAIN $C000-$C0F0`; the `$C0F1-$CFFF` gap is reserved before the fixed data base |
| bank7 `LOGO_DATA` (linked, experimental map / no boot call) | 3360 / 8192 data window | 736 tail | `LOGO_DATA $D000-$DD1F`; `$DD20-$DFFF` is contiguous free tail |
| bank7 total (linked, experimental map / no boot call) | 3601 / 8192 | 4591 non-contiguous | 241 code + 3360 data; the 4591 is 3855 reserved gap + 736 tail, not one free block |
| bank0 wrapper (unlinked, test link only) | 19 B | - | `LOGO_CALL $E000-$E012`; fits the 213 B row and the 140 B #1260 row |

**The earlier 3600 B figure included code.** It is 241 B `LOGO_MAIN` plus
3360 B `LOGO_DATA`; the data alone is 3360 B. Both segments use alignment 1, so
the linker adds no alignment padding: the 3856 B between code end and `$D000`
is the fixed layout reservation, and the 736 B after `$DD1F` is the remaining
tail. Code can grow up to `$CFFF` (3856 B) and data up to `$DFFF` (736 B)
before they collide with the window end.

Bank2 in normal DEV, bank6 and banks 8-31 are undeclared and therefore
entirely `$FF` in the linked images (8192 B window each); #1241 claims bank6.
Bank7 is undeclared in the normal DEV map and is declared only in the
experimental map as this logo code_data unit (no boot call); code+data hosting
is on `main` (#1266/#1267) and the pure data-only role is #1262.

Related evidence:

- `docs/research/r52-bank-32-table.md` §7: bank2 is claimed by the experimental
  `$34` map; use bank 4+ for normal DEV unless the profiles are merged. §8: no
  document assigns bank 7 or any bank 8-31.
- `docs/research/r49-bank0-api-inventory.md` §13: bank2 reuse is an **Owner
  decision**.
- The merged data-only contract (`docs/1020-multibank-formal.md` §9) refuses
  assembled instruction spans in a data-only bank, so `LOGO_MAIN` cannot be
  linked into bank7 under it. The code+data role is #1266.

## 2. Bank7 adoption verdict

**Owner ruling: bank7 hosts the display CODE and the logo DATA together under a
explicit code+data bank contract (Issue #1266, merged via PR #1267). Bank7 remains
non-API: no slot, dispatcher, API body or shared-routine reference.**

| Contract | Evidence | Verdict |
| --- | --- | --- |
| Normal DEV map | `spec/multibank_map_dev.json` declares banks 0,1,3,4,5; no bank7 | free |
| Experimental map | `spec/multibank_map.json` declares banks 0,1,2,3,4,5 and now bank7 as the logo `code_data` unit | used by this unit |
| #1241 (bank6) | `origin/r25/1241-converge` maps `$41`/`$4F` to bank6 and adds `src/bank6.cfg`; no bank7 reference | no conflict |
| #1260 (bank0) | `origin/r25/50-wram-dev` adds `$50` to bank0 `OVERRIDES` (78 B body); no bank7 reference | no conflict |
| #1262 data-only (merged) | `4897a689` adds role `data_only`; the verifier refuses assembled instruction spans in such a bank | data-only alone cannot host `LOGO_MAIN` |
| #1266 code+data bank | merged on `main` (PR #1267) | **used by this linked experimental unit; no contract change** |
| G5 | G5 image is 256 KiB; non-bank0 banks may be `$FF` padding. `LOGO_DATA_PRESENT = 0` makes the call a no-op and the main routine refuses before any MPR/VDC/VCE access | must stay excluded |

Bank7 is free in every map checked. The alternatives considered before the
ruling (move `logo_display_main` to an API bank, use experimental bank2, or keep
bank7 data-only and put the code elsewhere) are superseded by the Owner ruling;
they are recorded only as history, not as open options.

## 3. Display unit design

Data interface (from merged #1247; only `src/bank7/data_logo.s` includes it):

```text
logo_tile_count   88      logo_bat_columns  16
logo_palette      16 words (RGB333)          logo_bat_rows  16
logo_tiles        88 x 32 B                  logo_bat       256 words (compact 16-column)
```

- **Bank7 window layout (R2-confirmed).** `src/bank7.cfg` is a single-MEMORY,
  single-output (`file = %O`), identity-mapped code+data cfg for the 8 KiB MPR6
  window at `$C000-$DFFF`: `LOGO_MAIN` starts at `$C000` and `LOGO_DATA` starts
  at `$D000` in the same `ROM7` memory. No split output, no second file, no
  load!=run. The linked ld65 debug records show both segments with the same
  oname and identity-mapped ooffs (`LOGO_MAIN` ooffs 0 / start $C000,
  `LOGO_DATA` ooffs $1000 / start $D000).
- **Code+data layout.** Code is `src/bank7/code_logo_display.s` (entry
  `logo_display_main`, segment `LOGO_MAIN`); data is `src/bank7/data_logo.s`
  (segment `LOGO_DATA`). The experimental map declares bank7 as `code_data`
  with these sources and entry; bank7 is not in the normal-dev map, not in
  bank0, and the boot call is **not** enabled.
- **VRAM map.** The HuC6270 background map is fixed at VRAM word 0; tile
  patterns go to VRAM word `$1000` (pattern index * 16 words). The VCE palette
  uses block 0 at `$0000`.
- **BAT upload, row-strided.** The VDC has no 16-column background map; the
  minimum stride is 32 tiles. Row `r` of the compact map is written at
  `VRAM_BAT + r*32`, followed by exactly 16 zero words of padding. Rows 16-31
  are cleared (512 words). A contiguous 256-entry copy would shear the image.
  The padding loop previously wrote 32 words per row (a real stride bug); it now
  writes one word per `dey`.
- **VDC port addresses.** `st0`/`st1`/`st2` are HuC6280 CPU instructions that
  store to `$0000`/`$0002`/`$0003`; `logo_display.inc` defines those port
  addresses (and the VDC/VCE layout) only, and the source uses the instructions
  directly.
- **MPR6 save/restore.** `logo_display_call.s` is the bank0-side wrapper:
  `PHP/PHA`, `TMA #$40`, `PHA`, `SEI`, `TAM #$40`, `JSR $C000`,
  `PLA/TAM #$40`, `PLA/PLP`, `RTS`. `logo_display_main` (code_logo_display.s) never switches MPR6.
  The full mapping flow, stack and IRQ/NMI exposure are analysed in §3.3.
- **CPU state.** The main routine saves `P/A/X/Y`, its two zero-page pointer
  bytes and MPR0, and restores them in reverse order. `SEI` is window-local; the
  final `PLP` restores the caller I. No block-transfer instruction is used.
  Caller SP floor is `$0E` for the exact push count; that floor has no NMI
  margin (NMI-safe floor is `$11`, §3.3).
- **VDC/VCE sequence.** Display off; MWR 32x32; BXR/BYR 0; staged 256x224 timing
  values; tiles; BAT; palette; then CR `$0080` (background on, sprite off, IRQ
  off). The timing values are project-defined staging values (HYPOTHESIS), not
  hardware-verified facts.
- **Safe return to boot.** The routine returns with all MPRs and CPU registers
  as on entry and with VDC/VCE in the documented display state. It never jumps
  to boot code; the normal boot path owns any later VDC re-initialization. The
  return is an ordinary `RTS` through the bank0 wrapper (§3.3).
- **G5 (proven vs unproven).** With `-D LOGO_DATA_PRESENT=0` (the include
  defaults it to 1) the wrapper and the main routine each assemble to a single
  `RTS`: no `TAM`, no `JSR $C000`, no VDC/VCE write, and no logo data imports.
  That is proven statically. It is **not** proven that the G5 build passes the
  define: no build file currently does, and nothing links this unit. A runtime
  bank-existence guard is not sufficient, because a 256 KiB G5 image has all 32
  banks physically present and MPR6=7 maps `$FF` padding rather than failing.
  G5 exclusion must be build-time (pass the define and exclude the call).
- **IPL/startup interaction.** DEV boot only, not an IPL or API-table change. It
  must run after reset MPR0/MPR1/SP setup and before any CD read, and never in
  G5.

## 3.2 R2 safety confirmation and Lane B handoff

R2 is the first live code+data use (Issue #1020 follow-up). Confirmed:

- `src/bank7.cfg` is single-MEMORY (`ROM7` only), single-output (`file = %O`),
  identity-mapped (`$C000-$DFFF`), with `LOGO_MAIN` at `$C000` and `LOGO_DATA`
  at `$D000` in the same memory. No split output, no second file, no load!=run.
- The actual builder/verifier (`tools/build_multibank_experimental.py`) links
  the real bank7 code+data unit and `verify_multibank` accepts it. The linked
  bank7 dbg records show single-output correspondence and identity mapping:
  `LOGO_MAIN` start `$C000` ooffs `$0000` oname `bank7.bin`; `LOGO_DATA` start
  `$D000` ooffs `$1000` oname `bank7.bin`.
- A split-output / different-output-file cfg (CODE routed to a different output
  file while DATA goes to `%O`, including the window-base case where
  `ooffs == start-window` would otherwise match) is rejected. A mismatched-oname
  two-file cfg is rejected. The reproduced mis-acceptance was fixed minimally by
  requiring single-output oname consistency and expected-output-file
  correspondence in the builder/verifier.
- Normal DEV boot is unchanged: no bank0 call, no override, no rom pin/manifest
  update, no dev-multibank map entry. Bank7 is declared only in
  `spec/multibank_map.json` (experimental profile, `code_data` role).

Lane B verification ROM (handoff artifact):

- Build command: `PATH=/tmp/oss-pce-cd-bios-tools-1000/cc65-71746c829e77f74c2b601a7d16821170c2610df3/bin:$PATH python3 -m tools.build_multibank_experimental --output /tmp/r25-logo-display-stage2-build --mode debug`
- Map/profile: `spec/multibank_map.json` (`multibank-experimental`, includes bank7 code_data)
- ROM path: `/tmp/r25-logo-display-stage2-build/dev-multibank-experimental-not-compatible.pce`
- ROM SHA256 (post-CR-02 rebuild, boot call NOT enabled): `069108233ee6a30f6043ab5d69aa1d65703a760bb50950768b446d52edd4261a`
- bank7.bin SHA256: `f10abcfbc8bde38d84dd780a069762fbef9fe32cd2f9a60580a3e7968ee7a2b7`
- bank7 usage: 3601/8192 (free 4591; 241 code + 3360 data)

The boot call is **NOT** enabled. This ROM is for Lane B verification only.

### 3.3 MPR6 mapping flow for executing `logo_display_main` from bank7

Preconditions at entry to `logo_display_call`: MPR7 = bank0 (the wrapper is
linked in `$E000-$FFFF`), MPR1 = `$F8` (work RAM: stack and zero page), MPR6
holds any caller value, MPR0 is whatever the caller had, IRQs may be enabled,
and the caller SP before its `JSR logo_display_call` is at least `$0E`.

| Step | Code | MPR state |
| --- | --- | --- |
| 1 | caller `JSR logo_display_call` | MPR6 = caller |
| 2 | `PHP`, `PHA`, `TMA #$40`, `PHA` | saves P, A, MPR6; MPR6 still caller |
| 3 | `SEI`, `LDA #7`, `TAM #$40` | I=1 **before** the switch; MPR6 = 7 |
| 4 | `JSR $C000` | executes bank7 code at the window base |
| 5 | main saves P/A/X/Y, ZP `$F0/$F1`, MPR0; `SEI`; `TMA #$01`; `LDA #$FF`; `TAM #$01` | MPR6 = 7 unchanged; MPR0 = `$FF` (I/O page) |
| 6 | main uploads tiles/BAT/palette and enables the background | MPR6 = 7 |
| 7 | main restores MPR0, ZP, Y/X/A/P; `RTS` | MPR6 = 7 |
| 8 | wrapper `PLA`, `TAM #$40`, `PLA`, `PLP`, `RTS` | MPR6 = caller; A and P restored; I = caller |

- **Exactly two MPR6 writes.** Both `TAM #$40` instructions are in the bank0
  wrapper: the switch in step 3 and the restore in step 8. The main routine
  never switches MPR6, and the wrapper never switches MPR0, MPR1 or MPR7.
- **Why switching in bank0 is safe.** The wrapper executes from the MPR7 window,
  so changing MPR6 cannot change the wrapper's own instruction fetch. The `JSR`
  return address is a bank0 address; `RTS` from bank7 therefore resumes in
  bank0 before MPR6 is restored. No far-call trampoline or relocation is
  involved, but this is also **not** an API slot: there is no dispatcher or
  table entry.
- **P and registers.** P is saved twice (wrapper and main) and restored in
  reverse order; the final `PLP` reinstates the caller's I and D. A is saved by
  both routines, X/Y only by the main routine. MPR0 is saved/restored by main,
  MPR6 by the wrapper, MPR1 is never changed. SP is balanced (no `JMP`/`RTI`).
- **Stack usage.** The floor is the exact push count, not a margin:

  | Frame below caller SP `S` | Bytes |
  | --- | --- |
  | caller `JSR` to wrapper | 2 |
  | wrapper `PHP`, `PHA` (A), `PHA` (MPR6) | 3 |
  | wrapper `JSR $C000` | 2 |
  | main `PHP`, `PHA`, `PHX`, `PHY` | 4 |
  | main ZP saves (2) + MPR0 save (1) | 3 |
  | **total** | **14 = `$0E`** |

  At `S = $0E` the deepest SP is `0`, so an NMI at that point would wrap the
  stack. The NMI-safe floor is `$11` (14 + the 3-byte NMI frame), before the NMI
  handler's own stack use.
- **IRQ exposure.** IRQs are masked by `SEI` from before the MPR6 switch until
after the restore (`I` stays 1 through `PLP`). Before `SEI` MPR6 is still the
caller's value, so an IRQ there is harmless. A pending level IRQ is serviced
only after `PLP`, with MPR6 already restored. There is no IRQ frame inside the
MPR6 window.
- **NMI exposure (not proven).** NMI is non-maskable and can preempt any step,
including while MPR6 = 7 and MPR0 = `$FF`. If it does, the NMI handler must
preserve MPR6 and MPR0 (and the shared ZP `$F0/$F1` if it uses them) and needs
its 3-byte frame. The current contract only assumes NMI is absent inside the
window, as in the VDC family; nothing here proves that assumption, and the
handler's MPR behavior is outside this unit's contract.
- **Shared zero page.** `$F0/$F1` are saved and restored for the caller, but an
  interrupt handler that uses the same bytes would corrupt the copy loops;
  this is covered only by the NMI/IRQ-masking assumptions above.
- **Return path to boot.** Main `RTS` returns to the wrapper in bank0; the
  wrapper restores MPR6/A/P and `RTS` returns to the boot caller. VDC is left in
  the documented background-on state, so the boot path owns any later VDC
  re-initialization. There is no jump to boot code and no MPR switch after
  return.

## 4. Implemented in this branch

| File | Purpose |
| --- | --- |
| `src/display/logo_display.inc` | interface constants, VDC port macros, bank7 layout, G5 flag |
| `src/display/logo_display_call.s` | bank0-side MPR6 save/switch/restore wrapper |
| `src/bank7/code_logo_display.s` | bank7 code+data upload entry (`logo_display_main`) |
| `src/bank7.cfg` | single-output identity-mapped bank7 window; `LOGO_MAIN` at `$C000` and `LOGO_DATA` at `$D000` in the same memory |
| `src/bank7/data_logo.s` | data unit: includes the merged #1247 data and exports the three symbols |
| `tests/host/test_1248_logo_display.py` | synthetic-data host model + static unit checks (23 tests) |
| `tests/host/test_1248_logo_bank7.py` | real-data model, bank7 scaffold, assembly contracts (16 tests) |
| `tests/host/test_1248_logo_r2_code_data.py` | R2 output-file identity and split-output rejection (6 tests) |

`LOGO_CALL` (bank0 wrapper) remains declared by no bank cfg and is not linked.
`LOGO_MAIN`/`LOGO_DATA` are linked only in `spec/multibank_map.json`
(multibank-experimental, code_data role). No normal DEV boot call is enabled and
no ROM pin/manifest is updated.

## 5. Verification

| Check | Result |
| --- | --- |
| Host tests `test_1248_logo_display.py` | PASS (23) |
| Host tests `test_1248_logo_bank7.py` | PASS (15) |
| Host tests `test_1248_logo_r2_code_data.py` | PASS (6, includes CR-01 regressions) |
| Real #1247 data shape and VRAM/VCE upload model | PASS (host model, not hardware) |
| BAT padding word count / VDC instruction use / mnemonic set | PASS (static) |
| MPR6, MPR0, CPU-register and stack-floor contracts | PASS (static) |
| MPR6 switch bracketed by `SEI` and restore | PASS (static) |
| IRQ masking window | PASS (static design; §3.3) |
| NMI-safe stack floor (`$11`) | **NOT PROVEN**; current floor `$0E` assumes NMI absent |
| ca65 assembly of main/call/data | PASS (pinned cc65 revision) |
| Linked bank7 (experimental map, no boot call) | PASS (`LOGO_MAIN $C000-$C0F0` 241 B + `LOGO_DATA $D000-$DD1F` 3360 B = 3601 B; gap `$F0F`; tail `$2E0`) |
| Bank0 wrapper link size | PASS (19 B, `$E000-$E012`; fits 213 B and the 140 B #1260 row) |
| CR-01 same-basename different-dir / wrong-dir oname | PASS (rejected) |
| CR-02 D=0/D=1 Geargrafx (verification-only ROM, local, call wired, not committed) | PASS (same image at 600/900 frames); no-CLD mutant differs under D=1 |
| Geargrafx handoff ROM execution (boot call NOT enabled) | PASS (no crash/hang; black DEV-stub screen expected) |

**Geargrafx evidence boundary:** The handoff ROM is linked but does not call
`logo_display_main` from normal boot, so it does not display the logo. A
verification-only ROM (local throwaway boot, not committed, no normal-boot
enablement) wired the call and produced the logo on pinned Geargrafx
`0a74ecf7398a798f8b426818518ef0147fc6eced`; D=0 and D=1 (CR-02 CLD fix)
matched at stable frames, while a D=1 no-CLD mutant differed. This is emulator
evidence, not physical-hardware proof. VCE palette is write-only on the pinned
core. Normal boot remains unchanged.

## 6. Remaining work and dependencies

1. **#1266/#1267** (code+data bank contract) — merged on `main`. This branch
   uses the merged contract and links bank7 as `code_data` in
   `spec/multibank_map.json` (experimental only, no boot call).
2. Independent review / merge of PR #1268. After merge, remeasure on main. The
   remaining normal-boot wiring decision is separate (Owner decision / #1249
   follow-up) and must not be treated as approved by display success.
3. Boot-path integration, G5 build exclusion (the define is not wired yet), and
   a logo-disable path if needed.
4. #1249 evidence boundaries are recorded in §5; remaining normal-boot wiring is separate.

### #1266 requirements (history; interface now merged)

The code+data bank interface was implemented in #1266 (merged via PR #1267).
This record does not define its role name, map schema or verifier behavior.
The requirements this lane needed from it were:

- bank7 may carry an executable segment starting at the window base `$C000`
  and a data segment at `$D000`;
- it stays non-API: no slot, dispatcher, API body or shared-routine reference;
- both segments must lie inside `$C000-$DFFF` and the 8 KiB file offset must map
  one-to-one onto the window;
- the pure `data_only` contract keeps refusing instruction spans; the new role
  is an explicit code+data declaration, not a relaxation of `data_only`.

The data-only map entry that was legal before the code+data declaration is
(kept as history):

```json
"7": {
  "role": "data_only",
  "window": "0xC000-0xDFFF",
  "mpr": 6,
  "source": "src/bank7/data_logo.s"
}
```

That entry linked the **data only**. It could not host `LOGO_MAIN`: the merged
verifier refuses assembled instruction spans in a data-only bank. The current
branch uses the merged #1266 code_data declaration instead.

## 7. Owner decisions

- Execution placement is **resolved by Owner ruling**: bank7 hosts the display
  code and the logo data under #1266.
- Is the logo default-on in DEV boot, and is a disable path required?
- Sequencing of #1266 (code+data bank), #1260 (bank0 capacity) and #1248.
