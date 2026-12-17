# G5 bank-dispatched API safety (#1241 G5)

Status: **Owner-approved Option B, implemented in all three G5 builders**.
DEV ONLY, synthetic evidence. Not a compatible System Card BIOS, not an ABI
claim, `release_eligible=false`. No `./rom` input was used.

Evidence classes used below (never merged):

| Class | Meaning |
|---|---|
| implemented | the code path exists in the builder |
| executed-pass | a test was run at the stated SHA and passed |
| executed-fail | a test was run at the stated SHA and failed |
| not-run | no run at the stated SHA; never reported as passing |
| static proof | instruction/byte-level proof from the linked image |
| Geargrafx measured | observed on the pinned Geargrafx core (not hardware) |
| real-hardware unverified | no physical-hardware observation |

## 1. Problem

The G5 image is bank0-only by design: bank0 is linked and the rest of the
256 KiB image is `$FF` padding. The normal DEV API table routes the
multibank-mapped slots to bank0 trampolines
(`src/trampoline/multibank_dispatcher*.s`, shared `far_call.inc`). Each
trampoline switches MPR6 to a body bank and `jsr`s into `$C000-$DFFF`. In a
bank0-only G5 image that window is `$FF`, so a call executes core-specific
`$FF` bytes instead of a body or a defined reject.

`$4F` entry `$E0ED` -> dispatcher -> `jsr $C04F` (bank6). On the pinned
Geargrafx core `$FF` decoded as `BBS7 $FF,$FF` (3-byte bit branch) and the
call **returned a silently wrong result** (historical witness, superseded; see
section 7). The path is core-specific and not a contract.

## 2. Decision and implementation

The Owner approved **Option B: fail-close the entries**. It is a G5-wide
guarantee: a bank0-only G5 image must never transfer to an unpopulated body
bank.

| Builder | Artifact | State |
|---|---|---|
| `tools/build_ipl_loader_g5.py` | IPL-loader G5 | implemented at `a4fbb175` |
| `tools/build_dev_g5.py` -> `build_experimental_bios_boot` | G5 DEV profile (real-core tests) | implemented in this branch |
| `tools/build_ipl_loader_g5_2base.py` | 2-base G5 loader | implemented in this branch |

The set is **derived from the DEV multibank map, never hardcoded**:
`build_rom.g5_fail_closed_slots()` reads `spec/multibank_map_dev.json` and
returns every slot whose `dispatcher` is `bank0` and whose `bank` is not 0.
At this HEAD that is `$3F $41 $44 $45 $4F`. A bank0-resident API (for example
`$43`) is not classified, and the set shrinks automatically when an API moves
back to bank0. G5-required APIs are never fail-closed (contract check).

Each fail-closed table entry must be the exact generated stub
`LDX #slot; JMP api_unimplemented` (non-returning). The builders refuse any
final image whose entry is a trampoline or a stub with the wrong slot number.
Normal DEV builds are unchanged (`stub_slots` is only passed by G5 builders).

`$46` MA_COS is a bank0 wrapper by contract: it tail-jumps to the `$45` stub,
so it rejects with `X=$45`, not `X=$46`. No Owner ruling changing this was
found; `X=$45` stays the current contract and `X=$46` remains an Owner
decision (section 8).

### 2.1 The `fail_closed_slots=None` path (decision: no code change)

`build_experimental_bios_boot(..., fail_closed_slots=None)` keeps the generic
experimental-boot behavior (no fail-close). This is **not** a G5 entry point:
every G5 builder passes the derived set (`build_dev_g5`, the IPL loader, the
2-base loader), and the G5 profile manifest records it. The generic builder is
also used by non-G5 experimental features and its CLI; making `None` imply the
G5 set would silently change every such image's API area and pin candidates
without an Owner decision. Rationale recorded here; no unnecessary change was
made. A host regression now pins the G5 boundary instead
(`tests/host/test_dev_g5_host.py` asserts the profile manifest's
`fail_closed_slots` equals the derived set).

## 3. Final verification at `53e50e11` (R3)

All three G5 builders were measured at the target implementation SHA. Each
entry was classified from the linked image: `JMP` table entry -> exact
`LDX #slot; JMP api_unimplemented` -> `BRA self` (`80 fe`).

| Builder | API | Target stub | Static result | Dynamic result |
|---|---|---|---|---|
| IPL-loader G5 | `$3F` | `api_unimplemented=$E227` | static proof: exact stub, X=`$3F` | not-run |
| IPL-loader G5 | `$41` | `$E227` | static proof: exact stub, X=`$41` | not-run |
| IPL-loader G5 | `$44` | `$E227` | static proof: exact stub, X=`$44` | not-run |
| IPL-loader G5 | `$45` | `$E227` | static proof: exact stub, X=`$45` | not-run |
| IPL-loader G5 | `$4F` | `$E227` | static proof: exact stub, X=`$4F` | not-run |
| IPL-loader G5 | `$46` | wrapper -> `$45` | static proof: tail JMP to `$45` entry, no TAM/TMA | not-run |
| IPL-loader G5 | `$43` | bank0 body `$E5BA` | static proof: bank0-resident, not a stub | not-run |
| G5 DEV profile | `$3F` | `api_unimplemented=$E21D` | static proof: exact stub, X=`$3F` | not-run |
| G5 DEV profile | `$41` | `$E21D` | static proof: exact stub, X=`$41` | not-run |
| G5 DEV profile | `$44` | `$E21D` | static proof: exact stub, X=`$44` | not-run |
| G5 DEV profile | `$45` | `$E21D` | static proof: exact stub, X=`$45` | not-run |
| G5 DEV profile | `$4F` | `$E21D` | static proof: exact stub, X=`$4F` | **Geargrafx measured: executed-pass** |
| G5 DEV profile | `$46` | wrapper -> `$45` | static proof: tail JMP to `$45` entry | not-run |
| G5 DEV profile | `$43` | bank0 body `$E5B0` | static proof: bank0-resident | **Geargrafx measured: executed-pass** (`$21/$23/$43` coexist) |
| 2-base G5 | `$3F` | `api_unimplemented=$E227` | static proof: exact stub, X=`$3F` | not-run |
| 2-base G5 | `$41` | `$E227` | static proof: exact stub, X=`$41` | not-run |
| 2-base G5 | `$44` | `$E227` | static proof: exact stub, X=`$44` | not-run |
| 2-base G5 | `$45` | `$E227` | static proof: exact stub, X=`$45` | not-run |
| 2-base G5 | `$4F` | `$E227` | static proof: exact stub, X=`$4F` | not-run |
| 2-base G5 | `$46` | wrapper -> `$45` | static proof: tail JMP to `$45` entry | not-run |
| 2-base G5 | `$43` | bank0 body `$E5BA` | static proof: bank0-resident | not-run |

Normal DEV dispatch was re-checked in the same run: every mapped slot still
routes to its populated body bank (`$3F`->1, `$41`->6, `$44`->5, `$45`->3,
`$4F`->6), `$46` still tail-jumps to `$45`, and `$43` keeps its bank0 body.
This is host/static evidence for the normal build, not a G5 claim.

The `$4F` dynamic observations (G5 DEV profile, pinned Geargrafx) are:
reaches `api_unimplemented`, `halt_confirmed` (64 consecutive steps on the
same label, never a timeout), `X=$4F`, MPR6 equal to the caller's value,
`SP=$FD` (only the caller JSR frame), no normal return (the payload's
post-call store stays `$00`). The "no transfer to the absent bank" claim is
**combined**: the static path above contains no MPR6 write, no push, no
branch away and no return, and the dynamic state (`PC=api_unimplemented`,
MPR6 unchanged, `SP=$FD`) is consistent only with executing that path. It is
not claimed from the final PC/MPR6 alone. `$43` in the same image remains
independent bank0 evidence only; it is never `$4F` evidence.

`$46` is verified indirectly (wrapper -> `$45` stub); no dynamic `$46` run and
no Owner ruling for `X=$46` exist at this SHA.

## 4. Capacity at `53e50e11`

Measured with the pinned cc65 `71746c82`; bank0 `headroom_to_overlay` is the
distance to the `$E800` probe-overlay floor.

| Image | bank0 used | bank0 headroom to `$E800` | bank6 used |
|---|---:|---:|---:|
| normal DEV multibank | 2082 B | 71 B | 217 B |
| IPL-loader G5 (single-base) | end `$E679` | 391 B | absent (`$FF`) |
| 2-base G5 loader | end `$E679` | 391 B | absent (`$FF`) |
| G5 DEV profile | end `$E66F` | 401 B | absent (`$FF`) |

Normal DEV bank0 segments sum to 2082 B (`multibank_link` report); the G5
images are linked by the G5 builders, so their figure is the measured end of
content against `$E800`.

**Why 91 B vs 61 B:** the `$41`/`$4F` body migration to bank6 released 91 B
of bank0 (gross). The `$4F` caller-SP runtime guard then consumed 30 B, so the
net release is 61 B (91 - 30). These are the migration's attribution figures
from `docs/research/mb41-4f-mul16-bank6.md`; the current normal-DEV headroom
is 71 B, because later branch changes consumed 36 B after that measurement.
91 B is gross, 61 B is net, 71 B is the present headroom - do not substitute
one for another.

### 4.1 Caller-SP guard (normal DEV only)

- `$41` floor `$0C`, `$4F` contract floor `$10` (provisional Owner decision
  3.A; the linked measured no-wrap floor `$0E` is tracked separately), common
  ceiling `$FB`.
- Status: implemented in the bank0 dispatchers; host-verified by the guard
  judge and covered at both ends by the real-core boundary suite. The reject
  path restores caller SP/PC and A/X/Y, leaves MPR6 unchanged, and consumes no
  caller operand.
- In G5 the guard is never reached: the entries reject in bank0 before any
  bank6 body is entered.

## 5. ROM pins (Owner-approved re-pin)

`python3 tools/rom_pins.py check --rebuilds 2` at the post-sync HEAD reports
**18/18 pins match** (none CHANGED, FLAKY, MISSING, or ERROR). The 18 entries in
`spec/rom_pins.json` were updated from the candidates in PR #1241 comment
7740991950 only after every regenerated ROM ID and full 64-hex SHA256 matched
that posted list; each entry records the approval reference. The Owner
approval covers the pin updates only, not merging. The G5 pin family is built
by `tools/rom_pins.py` through `build_ipl_loader_g5_2base` (2-base), so its
SHAs are attributed to that builder, not to the single-base loader:

| ROM ID / builder | Approved SHA256 | State |
|---|---|---|
| g5-stub-default/stub-stub-stub-stub (2-base) | `7f07fb5150ab349e8d5d7c3a2515a2484502287d15148826204ce8465cb7bc94` | APPROVED |
| g5-expg-full (2-base) | `3fefd921f3efa0ea56e0ec3360f6910b9e71a95618c64fb2e6743beb65de7c91` | APPROVED |
| default-ipl-loader | `8576cd09c42df9425366d4d6d403c36105eb0ee73e4a65ccef0855f885628405` | APPROVED (not a G5 artifact) |

Additional measured images at `53e50e11` (no manifest pin row): single-base
IPL-loader G5 `7bd96066d4f10befad84ae077c096e1b5558b6e099246d4e84b3376a3b30b9f3`;
G5 DEV profile `fdd6fc36378ef4bcb0df95c8e4344098a2343fb38c1e1a57877a78195b3cbe41`
(rebuilt 2/2). The single-base figure is the current single-base image and
must not be used as the 2-base pin (or vice versa). Neither figure is approved.

## 6. Historical record (superseded - do not treat as current)

The following was true before the Owner decision and is kept only as history:

- Option B was described as "recommended, NOT approved, NOT implemented".
- The `$4F` host witness was an `expectedFailure`.
- The real-core `$4F` call returned to the payload with `[00,03,00,02]`
  instead of the product and returned `P=$15` - a silent wrong result, not a
  reject.
- A hardcoded `G5_FAIL_CLOSED_API_SLOTS = {$3F,$41,$44,$45,$4F}` was proposed
  in a patch. It no longer exists: the classification is derived (section 2).

## 7. Remaining blockers / unresolved

- `$46` reject slot number: `X=$45` (current wrapper contract) or `X=$46`
  (own stub) remains an Owner decision; no new ruling was invented here.
- `$4F` caller-SP floor `$10` is provisional; the measured entry is `$0E`.
- ROM pins: resolved by the Owner-approved re-pin (18/18 match; section 5).
- Real-hardware NMI and `$FF` behavior remain unverified; pinned-core
  observations are not hardware proof.
- The pin suites are green after the re-pin; they are DEV pin identities,
  not a compatibility claim.
- Dynamic rejects for `$3F`/`$41`/`$44`/`$45`/`$46` in G5 images are not-run;
  only `$4F` and `$04` have dynamic G5 reject evidence.

## 8. Evidence attribution

- Target implementation SHA: `53e50e11` for the executed results above.
  Later commits `28b3f3c5` (tests), `02b5de15` (docs), the `origin/main` sync,
  and the ROM-pin manifest update change no ROM-producing source or tool; the
  18 pins regenerated at the post-sync HEAD still match the posted candidates.
- Evidence from other HEADs (for example the `09bc6376` throwaway-worktree
  measurement) is historical and is never attributed to that SHA.
