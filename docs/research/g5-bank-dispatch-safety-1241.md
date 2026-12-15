# G5 bank-dispatched API safety (#1241 G5)

Status: **OPEN, Owner decision required**. DEV ONLY, synthetic evidence.
Not a compatible System Card BIOS, not an ABI claim, `release_eligible=false`.
No `./rom` input was used.

## 1. Problem

The G5 loader image is bank0-only by design: `build_ipl_loader_g5.py` writes
bank0 and pads the rest of the 256 KiB image with `$FF`. The normal DEV API
table still routes the multibank-mapped slots to their bank0 trampolines
(`src/trampoline/multibank_dispatcher*.s`, shared `far_call.inc`). Each
trampoline switches MPR6 to a body bank and `jsr`s into `$C000-$DFFF`. In G5
that window is `$FF`, so a call executes core-specific `$FF` bytes instead of a
body or a defined reject.

`$4F` entry `$E0ED` -> dispatcher -> `jsr $C04F` (bank6). On the pinned
Geargrafx core `$FF` decodes as `BBS7 $FF,$FF` (3-byte bit branch), which is
not a defined reject. The path is core-specific and not a contract.

## 2. Options

| | A: keep bank0 bodies in G5 | B: fail-close the entries | C: add the banks to G5 |
|---|---|---|---|
| Contract | Restores pre-#1241 bank0 behavior in G5 only; two implementations of the same API depending on build; bank6 `+6` operand frame does not apply | Uses the existing fallback stub (`X=slot; jmp api_unimplemented`), the documented unimplemented-API behavior | All APIs callable through the same bank6 bodies as normal DEV |
| Safety | Safe if it fits, but diverges from normal DEV | Fail-closed; no silent wrong result; removes dead trampolines | Safe only after bank linking and MPR6/boot-path verification |
| Capacity | Direct bodies total 543 B vs 355 B of trampolines = **+188 B**. G5 `OVERRIDES` is `$E210-$E7C2` (headroom 61 B to `$E800`); `$4F` alone is +61 B (zero margin). `OVERRIDES_HI` is reserved for new slots (Owner ruling 1.A), so A does not fit cleanly | **-330 B** net (355 B trampolines out, 25 B of already-generated stubs in); headroom grows | Bank bodies 545 B across banks 1/3/5/6 plus a multi-bank cfg/link path |
| Cost | Medium; needs per-slot capacity decision | **Lowest**: table/exclusion classification only | High: bank linking, boot path, verification |
| Other PRs | Changes G5 pins and capacity tests; conflicts with #1020/#1192 capacity work | Localized G5 table pin changes only | Broad layout/pin impact; conflicts with multibank work |

**Recommendation: B.** It is the only option that is safe, minimal and does not
pretend the APIs work. G5 does not require any of these slots
(`G5_REQUIRED_API_SLOTS`), and the G5 loader path never calls them.

## 3. Owner ruling need

No existing Owner ruling decides this (searched `docs/`, `spec/`, rulings on
G5 exclusion/capacity). B changes existing G5 table entries, so it is **not**
implemented here. The ruling-independent work in this lane is the `$4F`-specific
test in `tests/host/test_g5_4f_bank_dispatch_safety.py` and this record.

The Owner text received for this lane says B is the **recommended** option
("recommended option B") but also "do not change G5 table entries or runtime
contract until explicit Owner approval". A recommendation plus an explicit
hold is **not** approval, so B remains unimplemented, G5 runtime behavior is
unchanged, and the exact patch is prepared for later approval in §8.

## 4. Per-API G5 audit (measured on a built G5 image)

Bank-dispatched in the normal DEV map (`spec/multibank_map_dev.json`):

| API | Body bank | G5 bank | Classification |
|---|---|---|---|
| `$3F` MA_MUL8U | 1 | `$FF` | DISPATCHES_TO_ABSENT_BANK |
| `$41` MA_MUL16U | 6 | `$FF` | DISPATCHES_TO_ABSENT_BANK |
| `$44` MA_SQRT | 5 | `$FF` | DISPATCHES_TO_ABSENT_BANK |
| `$45` MA_SIN | 3 | `$FF` | DISPATCHES_TO_ABSENT_BANK |
| `$4F` MA_MUL16S | 6 | `$FF` | DISPATCHES_TO_ABSENT_BANK |

Other relevant slots:

| API | G5 entry | Classification |
|---|---|---|
| `$46` MA_COS | bank0 wrapper, tail-jumps to `$45` | TRANSITIVELY_EXPOSED through `$45` |
| `$43` MA_DIV16U | bank0 body | BANK0_RESIDENT (safe; independent evidence, not `$4F` evidence) |
| `$42` MA_DIV16S | bank0 body | BANK0_RESIDENT |
| `$34` EX_DMAMOD | bank0 body | BANK0_RESIDENT |
| `$33`, `$47` | G5-excluded | Not linked (stub / BOOT redirect) |

## 5. `$4F` regression evidence

The `$43` coexist test in `tests/integration/test_dev_g5_profile.py` is kept
(it passes on the pinned core) but it is not `$4F` evidence. The old `$4F`
coexist check was replaced by `$43` in a WIP commit; that replacement is not
accepted as a fix.

Host regression witness (`test_g5_4f_bank_dispatch_safety.py`):
`$4F` table entry -> `php; sei` trampoline -> `lda #6; tam #$40` -> `jsr $C04F`,
and bank6 is `$FF`; the safety invariant is an `expectedFailure` until the
Owner decides. The invariant now classifies each entry exactly instead of
treating "no dispatcher" as fail-closed: an entry passes only as
`LDX #slot; JMP api_unimplemented; BRA self` (checked against the manifest
`api_unimplemented`) or as a trampoline whose body bank exists. A normal
regression pins the real stub path (`$04`, `$47`: correct target, correct
slot, non-returning loop; the `$04` dynamic trap stays covered by the
real-core G5 profile test), and mutation cases (wrong slot, wrong JMP target,
RTS at the halt) prove the witness is not vacuous.

Real-core observation on the pinned Geargrafx (temporary probe, not committed
because it would pin accidental behavior): the G5 `$4F` call with operands
`2*3` **returned** to the payload (`cd_halt_ok`, SP `$FF`, MPR1 `$F8`) but
produced `[00,03,00,02]` instead of the expected product bytes and returned
P `$15`. It is a silent wrong result, not a reject, and it depends on
core-specific `$FF` execution. Real hardware is UNKNOWN.

Normal-DEV `$4F`/`$41` guard boundaries were re-verified on the pinned core:
accept `$4F` caller SP `$10/$14/$40/$FA/$FB`, reject
`$00/$01/$02/$03/$08/$0A/$0E/$0F/$FC-$FF`; `$41` accept `$0C/$10/$40/$FA/$FB`,
reject `$00/$01/$02/$03/$06/$0B/$FC-$FF`; 20/20 mutants rejected. Caller-SP
basis is pre-JSR S. `$41` floor stays `$0C`, `$4F` contract floor `$10`
(measured `$0E` separate), ceiling `$FB`. NMI on real hardware stays UNSETTLED.

## 6. ROM pin candidates

**None is approved.** The final configuration is not settled, so the default
pin stays unapproved until the Owner acts. Measured at branch HEAD
`09bc6376`, pinned cc65 `71746c8`, deterministic (two rebuilds byte-identical
for each row). The Option B row was measured by applying the prepared §8 patch
in a throwaway worktree; it is **not** applied to this branch. Reproduction
for every row: build the normal DEV image with `tools/build_rom.py` (or
`build_rom.build()`), then call `build_ipl_loader_g5_rom(dev, out, 0x109,
"debug", "host", ["-D", "IPL_PUBLIC"], track=2)` and hash the `.pce`.

| ROM ID | Build config | Old SHA256 | New SHA256 | Reason | Owner |
|---|---|---|---|---|---|
| dev-base | `tools/build_rom.py --mode debug` | no pin for this artifact on this branch | `9f6c084bc66def6613eed2fda43deb43db472f28545601fab3e24b782d273b7c` | baseline; unchanged by this test-only lane | UNAPPROVED |
| g5-loader-host | `build_ipl_loader_g5_rom(dev-base, sel=$0109, debug, variant=host, ["-D","IPL_PUBLIC"], track=2)` | `e0751777c7c0380716df32f4a776f1b29b288657865c4725f832c10174a62252` | `e0751777c7c0380716df32f4a776f1b29b288657865c4725f832c10174a62252` | current G5 image; unchanged by this lane; still dispatches into absent banks | UNAPPROVED |
| g5-loader-host-optionB | same, with the §8 fail-close patch applied | `e0751777c7c0380716df32f4a776f1b29b288657865c4725f832c10174a62252` | `7bd96066d4f10befad84ae077c096e1b5558b6e099246d4e84b3376a3b30b9f3` | candidate only: entries reject with X=slot; patch NOT applied | UNAPPROVED (Owner) |
| g5-loader-host-optionA | same with bank0 bodies | - | not determinable (capacity-blocked) | rejected | UNAPPROVED |
| g5-loader-host-optionC | same with banks linked | - | not determinable (large change) | not minimal | UNAPPROVED |

## 7. Remaining blockers

- Owner decision A/B/C (recommend B; the received text only recommends and
  holds, §3).
- G5 multi-bank or fail-close implementation and re-pin after the decision.
- Real-hardware NMI and `$FF` behavior remain UNKNOWN; the pinned-core
  observation is not a hardware proof.

## 8. Prepared Option B patch (NOT applied, NOT approved)

`docs/research/g5-bank-dispatch-safety-1241-option-b.patch` is the exact
patch for option B. It applies cleanly to `09bc6376` and is a G5-profile-only
change:

- `tools/build_rom.py`: adds `G5_FAIL_CLOSED_API_SLOTS = {$3F,$41,$44,$45,$4F}`;
  `assemble_api_objects(..., stub_slots=...)` drops those slots from the
  override/multibank set so `render_table` emits the existing fallback stub
  (`LDX #slot; JMP api_unimplemented`), and the G5 contract refuses an
  unclassified or required fail-closed slot.
- `tools/build_ipl_loader_g5.py`: passes the G5 set, links the API-only
  reference for the pre-patch identity check, and refuses a final image whose
  entry is not the exact stub (entry is `JMP`, stub is
  `LDX #slot; JMP api_unimplemented`).

Redirect table (measured with the patch applied in a throwaway worktree;
"target" is the table entry target):

| API | Slot | Current target | Option B target | Stub slot (X) |
|---|---|---|---|---|
| MA_MUL8U | `$3F` | `$E660` (TAM6 bank 1) | `$E1E1` | `$3F` |
| MA_MUL16U | `$41` | `$E69E` (TAM6 bank 6) | `$E1E6` | `$41` |
| MA_SQRT | `$44` | `$E6EB` (TAM6 bank 5) | `$E1EB` | `$44` |
| MA_SIN | `$45` | `$E738` (TAM6 bank 3) | `$E1F0` | `$45` |
| MA_MUL16S | `$4F` | `$E776` (TAM6 bank 6) | `$E21D` | `$4F` |
| MA_COS | `$46` | wrapper `$E657` -> `$E738` | wrapper `$E670` -> `$E1F0` | `$45` (indirect) |

The `$46` row is a remaining decision: its bank0 wrapper tail-jumps to `$45`
by contract, so it rejects with `X=$45`. If the Owner wants `X=$46`, `$46`
must be added to the fail-closed set and its wrapper body dropped.

Validation of the patch (throwaway worktree, not committed):

- G5 build passes; banks 1-7 remain `$FF`; the normal DEV image SHA256 is
  unchanged (`9f6c084b...`).
- API area end `$E7C3` -> `$E679` (+330 B; headroom to `$E800` 61 B -> 391 B),
  matching the §2 estimate without redoing the A/B/C comparison.
- New G5 image SHA256 `7bd96066...`, deterministic (two rebuilds identical).
- G5 host suites under the patch: 36 failures + 1 unexpected success, all
  layout/pin expectations that must be updated **with** the approval:
  `test_ipl_loader_g5_host_800` 29 (18-override table byte identity,
  three-window API diff), `test_1204_g5_slot47_exclusion` 1 (`$47` pin),
  `test_g5_4f_bank_dispatch_safety` 6 + 1 (tests that pin the current
dispatch; the expected failure becomes an unexpected success).
  `test_dev_g5_host` stays green.

## 9. Remaining decisions

- Owner A/B/C approval. The received text recommends B but explicitly holds
  changes until approval, so B is not applied.
- `$46` reject slot number: `X=$45` (wrapper contract) or `X=$46` (own stub).
- Pin approval for the candidate in §6.
- Test updates listed in §8 must land together with an approval.
- Real-hardware NMI and `$FF` behavior remain UNKNOWN.
