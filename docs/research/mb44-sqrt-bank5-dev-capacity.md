# $44 MA_SQRT bank5 migration in the normal DEV profile: measured bank0 capacity release

**Status: DEV only. ABI `UNVERIFIED`, `release_eligible: false`, `DEV_CALLABLE 0`,
reference `JSR 0/81`. Not a System Card compatibility claim.**
No reference BIOS code was read, disassembled, executed, or copied. `./rom/` was
never accessed. No game-disc bytes, titles, paths, hashes, sector contents, audio,
or saves appear here.

This note records the smallest capacity-gaining multibank unit available on
`origin/main 06edc14a`: the `$44` MA_SQRT body was already migrated to bank5 in
the *experimental* profile by #1219, and this change reuses exactly that tested
body (`src/bank5/slot_44_bank5.s`) and dispatcher
(`src/trampoline/multibank_dispatcher_44.s`) in the **normal DEV** profile
(`spec/multibank_map_dev.json`, `dev-multibank`) by adding one map entry. No
new assembler source, no new dispatcher, no new bank.

## Measurement (pinned cc65, debug profile, `python3 tools/build_rom.py --mode debug`)

| | bank0 used | `OVERRIDES` extent | size | headroom to `$E800` |
|---|---|---|---|---|
| before (`06edc14a`) | 2042 B | `$E215-$E7F7` | 1507 B | **8 B** |
| after | 1999 B | `$E215-$E7CC` | 1464 B | **51 B** |

- `$44` body: **105 B** (`$C000-$C068`, bank5, MPR6 window).
- `$44` bank0 dispatcher: **62 B** (`api_slot_44` `$E751`, `far_call.inc`
  instance without `FAR_RESULT_P`; the API table entry `$E0CC` is unchanged and
  still `JMP`s to it).
- Net bank0 release: `105 - 62 = 43 B` (`1507 - 1464 = 43`), measured from the
  linked `dev.map`, not estimated.
- Extra bank after migration: bank5 `$C000-$DFFF`, used 105 B / free 8087 B.
- `OVERRIDES_HI` (`$FF7A-$FFF5`, 124 B total): **unchanged, 0 B used** in this
  worktree. This release is in `OVERRIDES` below `$E800` only and must never be
  added to the `OVERRIDES_HI` budget (separate placement, see
  `docs/1020-multibank-formal.md` §7). The full-tree state "`$47` (62) + `$33`
  (41) in `OVERRIDES_HI` leaves 21 B" is not affected by this change.

## Re-measurement for #1233 (caller-SP runtime guard)

Historical numbers above are kept unchanged. Re-measured on
`round6/laneC-capacity` after merging `origin/main 9d485815` (base
`b6a25174`) with the #1233 guard enabled, pinned cc65, debug profile:

| | bank0 used | headroom to `$E800` | `OVERRIDES` extent | `$44` dispatcher |
|---|---|---|---|---|
| before the guard (this head) | 2092 B | 61 B | `$E20B-$E7C3` (end-exclusive), 1464 B | 62 B |
| with the #1233 guard | 2107 B | 46 B | `$E20B-$E7D2` (end-exclusive), 1479 B | 77 B |

- Guard cost: **15 B** (`$44` dispatcher 62 -> 77; bank0 +15).
- `$44` body in bank5: unchanged **105 B**; bank5 `$C000-$DFFF` used 105,
  free 8087. Net bank0 release is now `105 - 77 = 28 B` (was 43 B).
- `OVERRIDES_HI` (`$FF7A-$FFF5`, 124 B): **103 B used** (`$47` 62 + `$33`
  41, segment size `0x67`), **21 B free**, unchanged by this change.
- At 46 B headroom, `$34` EX_DMAMOD (net 35 B) still fits with 11 B left;
  `$50` MA_DIV8U (net 64 B) does not fit (18 B short).
- Fresh default 256 KiB image SHA-256 (not pinned; the #696 pin is left
  alone): `5e9395816b761291b0f9a1f89032488ccf61159a7b3936e94c86c22ed93a85fb`,
  from `python3 tools/build_rom.py --mode debug` followed by
  `build_ipl_loader_bios(original, out, sel=0x0109, mode="debug",
  variant="main", defines=())` in this worktree with the pinned cc65.

## Which prepared API becomes feasible

At the measured 51 B headroom, a prepared body with net cost `body - 5`
(one 5-byte fallback stub is replaced) fits when it is `<= 51 B`:

| prepared API | body | net | fits in 51 B |
|---|---|---|---|
| `$34` EX_DMAMOD | 40 B | 35 B | **yes** (16 B left) |
| `$50` MA_DIV8U | 69 B | 64 B | no (13 B short) |

`$50` would need a second migration; this change does not attempt one.

## Contracts checked

- **MPR6 save/switch/restore**: the dispatcher is the shared `far_call.inc`:
  `tma6`/`pha` save, `tam6` switch, `tam6` restore from the stack on the single
  return path. No fixed RAM cell, no `$20FE`. Host-structural verification is
  `tests/host/test_wave4_laneB_dispatcher.py` (same dispatcher object bytes in
  both profiles).
- **IRQ/NMI**: `SEI` masks only the MPR6 switch window; the final `PLP`
  restores the caller's `I`. No block-transfer instruction is present
  (`TIA/TDD/TII/TIN/TAI` host-refused). T=0 domain unchanged; T=1 entry and IRQ
  reentrancy across the window remain UNVERIFIED (#1024).
- **Stack / caller-SP bound**: the `$44` row registered by #1219 in
  `STACK_BOUNDS` is `dispatcher_entry_min = $07`, `body_entry_min = $01`
  (dispatcher net cost 6). The public caller pre-JSR floor is therefore `$09`,
  versus the single-bank documented `$06` (`$04` body + JSR). **This raises an
  existing caller-SP lower bound**, which Owner ruling 1.A nominally forbids for
  an existing API body. The same bound was accepted for the experimental
  profile in #1192 option A2/A2a / #1219; extending it to the normal DEV
  profile needs an Owner confirmation. The body itself is unchanged.
- **Fail-closed stubs**: `FALLBACK` is byte-size unchanged (`$E100-$E214`,
  277 B); `$44` was already an override, so no stub is removed or added.
- **ROM size / reserved regions / vectors**: image is 262144 B; `$E800-$EFFF`
  stays all `$FF` (enforced by `verify_bank`); `VECTORS` `$FFF6-$FFFF` unchanged.

## Bindiff confinement (base `06edc14a` vs this change, DEV ROM)

Independent rebuild of both trees with pinned cc65: base
`537d575a…`, change `c7544355…` (`dev-only-not-compatible-syscard3.pce`).

- 474 differing file bytes total.
- By bank: bank0 372, bank5 102, **all other banks 0**.
- Bank0: every differing byte is below file offset `0x7FF` (CPU `$E800`).
  **Zero** differences in `$E800-$EFFF`, `BOOT` (`$F000-$F004`) and
  `VECTORS` (`$FFF6-$FFFF`).
- Bank5: file `$A000-$A068` (the `$44` body), nothing else.

The bank0 differences are the expected link-shift of the override bodies after
`$44` and its 62 B dispatcher relocate, plus the `$E0CC` table target; they are
not analysed instruction by instruction here.

## Tests

- Full host suite (`OSS_PCE_REQUIRE_CC65=1 python3 -m unittest discover -s tests/host`)
  with the change and the derived pins updated: **9628 tests, OK (4 skipped,
  3 expected failures)**.
- Updated for the new DEV layout: `test_build_g5_{24,25,2b,2c,35,36,4a}_host`
  (derived G5 image pins), `test_multibank_bank_sha_binding_1165`
  (dev map now binds `bank5_sha256`), `test_api_build` (synthetic dev root now
  carries bank5 sources; the tampered-branch RED case targets a
  mid-instruction byte instead of a padding byte that the dispatcher now
  occupies).
- **NOT re-pinned: `test_696_default_image_hash`.** The default IPL image SHA
  changed from `4ed3ab0e589065ec4b5942691d2e481a814efc1ccdac9a50996f915ad628f076` to
  `8e05e39f93601f4aba555835b976252dba6c1a02a24a4bb430b1bba8e14c19da`. Its pin is
  left at the old value, so that module is RED by design until an Owner approves
  the re-baseline; it is reported, not silently re-pinned.
- Real-core: not run in this change. `tests/integration/geargrafx_dev_sqrt.py`
  (updated by #1219 to verify normal and experimental ROMs) is the existing
  harness and is the next step for the normal-DEV banked path.

## Proven vs unverified

**Proven**: the measured 43 B bank0 release and 51 B headroom at this head; the
bank5 placement and 105 B body; the 62 B dispatcher cost; `$34` fits and `$50`
does not at 51 B; the bindiff confinement; the full host gate.

**Unverified / residual**:
- Owner confirmation is required for the `$44` caller-SP floor `$06 -> $09` on an
  existing normal-DEV API body (ruling 1.A), and for the `test_696` re-baseline.
- Real-core execution of the banked `$44` path in the normal DEV image.
- `$44` ABI against a System Card reference stays `UNVERIFIED`.
- T=1 entry / IRQ reentrancy across the MPR6 window stays in #1024.

## Round 6 re-measurement on latest main (#1233)

`origin/main` was `a2a3735b` (#1204, `$47` MA_ATNI, merged after the numbers
above). The branch merged it as `49d0d076` (no conflicts) and every number
below was re-measured from the linked `dev.map` of pinned-cc65 debug builds.
The earlier table in this note is the pre-#1204 state and is kept only as
history; `8e05e39f...` is likewise a pre-#1204 measurement and is NOT final.
`./rom/` was never accessed.

| metric | main `a2a3735b` | branch `49d0d076` |
|---|---|---|
| bank0 used / free | 2099 B / 6093 B | 2056 B / 6136 B |
| `OVERRIDES` extent | `$E210-$E7F2` (1507 B) | `$E210-$E7C7` (1464 B) |
| headroom to `$E800` | **13 B** | **56 B** |
| `OVERRIDES_HI` extent | `$FF7A-$FFB7` (62 B) | `$FF7A-$FFB7` (62 B) |
| `$44` dispatcher | — | 62 B (`$E74C-$E789`, 46 instructions) |
| `$44` bank5 body | — | 105 B (`$C000-$C068`) |
| bank5 used / free | 0 / 8192 B | 105 B / 8087 B |
| net bank0 gain | — | **43 B** (`1507 - 1464`) |

- `$34` EX_DMAMOD feasibility at 56 B headroom: body 40 B, net 35 B
  (`40 - 5` fallback stub) -> **fits with 21 B left**.
- `$50` MA_DIV8U feasibility: body 69 B, net 64 B -> **does not fit (8 B short)**.
- Protected regions: `$E800-$EFFF` is all `$FF`; `BOOT` (`$F000-$F004`) and
  `VECTORS` (`$FFF6-$FFFF`) are byte-identical to main; image size is 262144 B.
  No protected-region erosion (the `OVERRIDES` end moved 43 B away from `$E800`).
- Bindiff main vs branch: 474 differing file bytes, bank0 372 (all below file
  offset `0x7FF`, i.e. CPU `$E800`), bank5 102 (the `$44` body), all other banks 0.

### Caller-SP boundary (Owner ruling 3.A)

`$44` is dispatched through `far_call.inc` in the normal DEV profile:
dispatcher net cost 6 stack bytes + body `php` 1 byte, so caller SP `$09`
(JSR already pushed 2 -> dispatcher entry `$07`) reaches deepest `S=$00`
exactly, without wrapping. Re-proved from linked bytes by
`tests/host/test_44_sp_boundary.py` and on the real Geargrafx core at
SP=`$09` by `tests/integration/geargrafx_dev_sqrt.py`.

| caller SP | dispatcher entry | deepest S | wraps via `$FF`? | verdict |
|---|---|---|---|---|
| `$FF` (representative) | `$FD` | `$F6` | no | works (real-core PASS) |
| `$09` | `$07` | `$00` | no | **minimum in contract** (real-core PASS) |
| `$08` | `$06` | `$FF` | **yes** (body `php` at `$00`) | out of contract; **no runtime guard, so not "safely rejected"** |
| `$07` | `$05` | `$FE` | yes | out of contract |
| `$06` (old single-bank floor) | `$04` | `$FF` | yes | the dispatcher `JSR` also writes `$FF/$FE`, **above caller SP** -> corrupts the caller's live stack |

Impact on the old `$06-$08` range: all of it is below the new floor. `$06`
is actively corrupting; `$07/$08` complete only while no IRQ/NMI is taken
during the transient `S=$FF` window. There is no runtime SP check in the
dispatcher or body, so `$08` is not rejected at run time -- it is only out
of contract. Making it fail closed would need a runtime guard (new bytes,
new ABI/reject convention), which is not approved here.

Maximum stack consumption below caller SP at the in-contract floor:
**9 bytes** = caller `JSR` 2 + dispatcher net 6 + body `php` 1.

Contracts: MPR6 is saved (`tma6`/`pha`) and restored (`tam6`) before the
single return `rts`; MPR7 is never touched. `Y` passes through, `A/X` are the
body result, and the final `PLP` restores caller `P` (including `I`). `SEI`
masks only the MPR6 window; at deepest `S=$00` an NMI can still push through
`$FF` above the caller SP, so IRQ/NMI reentrancy stays UNVERIFIED (#1024).
No in-ROM caller `JSR`s `$E0CC`; external callers are outside the ROM's
control and now face the documented `$09` floor (Owner ruling 1.A applies).

### Default-image SHA256

| | value |
|---|---|
| OLD (main `a2a3735b` pin, #1204) | `9a90ea9b673b9387c7574af9dbf4fe63c6787aa2d8c6e552ce584eab1df062f9` |
| NEW (`0d39c5ac` measured at `49d0d076`) | `0d39c5acbb8c201f1ed35ff268c04ef3dbbbc578b95f50ea48ae085c4e208948` |

Classification: expected DEV-only layout change (bank0 link shift after the
`$44` dispatcher relocation plus the bank5 body); not an ABI, compatibility,
or reference-BIOS claim. Measured twice in fresh directories with the pinned
cc65 (`71746c82`) and identical. `test_696_default_image_hash` is **RED by
design**: the pin was not updated, because re-baselining needs Owner
approval. Updating it is a MERGE_BLOCKER for Required CI.
