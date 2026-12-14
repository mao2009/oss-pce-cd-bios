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
