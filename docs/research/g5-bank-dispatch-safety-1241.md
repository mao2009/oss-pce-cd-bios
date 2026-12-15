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
and bank6 is `$FF`; the safety invariant "fail-closed or target bank present"
is an `expectedFailure` until the Owner decides.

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
`e261a0d9` (full commit `e261a0d9`), pinned cc65 `71746c8`, deterministic
(two rebuilds byte-identical).

| ROM ID | Build config | Old SHA256 | New SHA256 | Reason | Owner |
|---|---|---|---|---|---|
| dev-base | `tools/build_rom.py --mode debug` | no pin for this artifact on this branch | `9f6c084bc66def6613eed2fda43deb43db472f28545601fab3e24b782d273b7c` | baseline; unchanged by this test-only lane | UNAPPROVED |
| g5-loader-host | `build_ipl_loader_g5_rom(dev-base, sel=$0109, debug, variant=host, ["-D","IPL_PUBLIC"], track=2)` | none on this branch | `e0751777c7c0380716df32f4a776f1b29b288657865c4725f832c10174a62252` | current G5 image; still dispatches into absent banks | UNAPPROVED |
| g5-loader-host-optionB | same with the fail-close classification | - | not determinable (needs the Owner-approved change) | recommended | UNAPPROVED |
| g5-loader-host-optionA | same with bank0 bodies | - | not determinable (capacity-blocked) | rejected | UNAPPROVED |
| g5-loader-host-optionC | same with banks linked | - | not determinable (large change) | not minimal | UNAPPROVED |

## 7. Remaining blockers

- Owner decision A/B/C (recommend B).
- G5 multi-bank or fail-close implementation and re-pin after the decision.
- Real-hardware NMI and `$FF` behavior remain UNKNOWN; the pinned-core
  observation is not a hardware proof.
