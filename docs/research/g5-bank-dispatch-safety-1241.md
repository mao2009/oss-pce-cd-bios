# G5 bank-dispatched API safety (#1241 G5)

Status: **Owner-approved Option B, implemented**. DEV ONLY, synthetic evidence.
Not a compatible System Card BIOS, not an ABI claim, `release_eligible=false`.
No `./rom` input was used.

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
call **returned a silently wrong result** (measured, historical witness - see
§5). The path is core-specific and not a contract.

## 2. Decision and implementation

The Owner approved **Option B: fail-close the entries**. It is a G5-wide
guarantee: a bank0-only G5 image must never transfer to an unpopulated body
bank.

Implemented at `a4fbb175` for the IPL-loader G5 image
(`tools/build_ipl_loader_g5.py`). This branch extends the same classification
to the other two G5 builders:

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
so it rejects with `X=$45`, not `X=$46`.

## 3. Evidence

- Host static checks (`tests/host/test_g5_4f_bank_dispatch_safety.py`,
  `tests/host/test_ipl_loader_g5_host_800.py`,
  `tests/integration/test_dev_g5_profile.py`): exact stub target, `X=slot`,
  non-returning loop for all five derived slots plus the `$46` wrapper; a
  normal-DEV dispatch regression keeps the mapped slots callable there.
- The old `$4F` witness is no longer an `expectedFailure`: it is a normal
  assertion over the fail-closed contract.
- Real-core `$4F` reject (`test_dev_g5_profile.py`,
  `test_bank_dispatched_4f_rejects_fail_closed`): the call reaches
  `api_unimplemented` with `halt_confirmed` (clear termination, **not** a
  timeout), `X=$4F`, MPR6 equal to the caller's value (the stub never TAMs),
  PC inside the bank0 window (no transfer to the absent `$C000-$DFFF` bank),
  `SP=$FD` (only the caller `JSR` frame; the stub uses no stack) and it never
  returns to the caller. `$43` MA_DIV16U stays in the same image as
  **independent bank0 evidence only** - it is never `$4F` evidence.

## 4. ROM pin candidates (NONE APPROVED)

Measured on this branch with the pinned cc65
`71746c829e77f74c2b601a7d16821170c2610df3`. Pins are **candidates only**;
`spec/rom_pins.json` is not rewritten and no row is Owner-approved.

The current IPL-loader G5 image (g5-stub-default, all slots stub) is
`7f07fb5150ab349e8d5d7c3a2515a2484502287d15148826204ce8465cb7bc94`.
An earlier historical Option-B candidate measured in a throwaway worktree at
`09bc6376` plus the prepared patch was
`7bd96066d4f10befad84ae077c096e1b5558b6e099246d4e84b3376a3b30b9f3`; it is
**historical, not the current image**, and must not be used as a pin.
At `09bc6376` the Option-B validation measured the API area end `$E679`
(391 B headroom to `$E800`).

G5 DEV profile ROM (`build_g5_dev_rom`, deterministic synthetic media,
measured once at HEAD of this branch):
`fdd6fc36378ef4bcb0df95c8e4344098a2343fb38c1e1a57877a78195b3cbe41`
(UNAPPROVED; reproducibility: single measurement, rebuild comparison
UNMEASURED).

`python3 tools/rom_pins.py check --diff` at this HEAD reports **0/18 pins
match**. Every row is `NEEDS_APPROVAL`; default-ipl-loader and several G5
variant rows changed for reasons that predate this branch's fail-closed work
(merged builder changes). Full old/new SHA256 for all 18 rows is in the
`rom_pins.py` candidate output; the two representative G5 rows are:

| ROM ID | Old (approved) SHA256 | New candidate SHA256 | Reason | Owner |
|---|---|---|---|---|
| g5-stub-default/stub-stub-stub-stub | `f1df284400b3cab577089f4e3aa4ed32fd9e3b37c80b04596d22dabeb529fbee` | `7f07fb5150ab349e8d5d7c3a2515a2484502287d15148826204ce8465cb7bc94` | Option B fail-closed entries | UNAPPROVED |
| g5-expg-full | `e8ddf83ed0fe1c3e9ddf3fe9a98e501e82f1800efbe32cdd011b4ec959087877` | `3fefd921f3efa0ea56e0ec3360f6910b9e71a95618c64fb2e6743beb65de7c91` | combined G5 builder changes | UNAPPROVED |

Other rows: `default-ipl-loader` approved
`f75e53567328fac8657d3f17e0888a0c501c5d1afb1264390cf59511c285bd43` ->
candidate `8576cd09c42df9425366d4d6d403c36105eb0ee73e4a65ccef0855f885628405`
(not a G5 artifact; pre-existing drift).

## 5. Historical record (superseded - do not treat as current)

The following was true before the Owner decision and is kept only as history:

- Option B was described as "recommended, NOT approved, NOT implemented".
- The `$4F` host witness was an `expectedFailure`.
- The real-core `$4F` call returned to the payload with `[00,03,00,02]`
  instead of the product and returned `P=$15` - a silent wrong result, not a
  reject.
- A hardcoded `G5_FAIL_CLOSED_API_SLOTS = {$3F,$41,$44,$45,$4F}` was proposed
  in a patch. It no longer exists: the classification is derived (section 2).

## 6. Remaining blockers

- Pin approval for the candidates in section 4 (Owner).
- `$46` reject slot number: `X=$45` (wrapper contract) or `X=$46` (own stub)
  remains an Owner decision; the current contract is `X=$45`.
- Real-hardware NMI and `$FF` behavior remain UNKNOWN; pinned-core
  observations are not hardware proof.
- Pre-existing RED pin suites (`rom_pins.py`: 0/18 match) stay RED until an
  Owner-approved re-pin.
