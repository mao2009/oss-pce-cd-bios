# $29 EX_VSYNC contract research (Issue #51)

Status: **BLOCKED_ABI. Reference contract UNKNOWN; no DEV body added; no verification.**
**NOT a compatible System Card BIOS. NOT genuine ABI. NOT DEV_CALLABLE.
`release_eligible=false`.**
Reference JSR permitted 0 of 81 entries; genuine ABI VERIFIED 0 of 81 entries
(entry counts, unchanged by this document).
No System Card image was executed, disassembled, or copied.
No game-disc bytes, titles, paths, hashes, sector contents, audio, or saves
appear here. `./rom/` was not accessed (this tree has no such directory).

Branch basis: `c7ca643b` (origin/main at task start, PR #1103 EX_DSPON `$32`).

This document records what is confirmed and what stays UNKNOWN for slot `$29`
(`EX_VSYNC`, candidate entry `$E07B`). It adds no override, changes no ledger,
no gate and no ROM bytes. It is not an implementation and not an ABI claim.

## 1. Purpose and scope

`$29` is one of the 81 candidate System Card API entries in the project table
(`$E000 + 3*$29 = $E07B`, project layout fact). The candidate name is
`EX_VSYNC` and the only public caller-side sources found in-tree name or select
it (§2). The question for a DEV body is:

1. What does vertical synchronization mean for this entry, and
2. Is any part of it safely determinable without guessing?

The answer recorded here is that the entry is a vertical-sync-related service
(name + caller practice only), and that **no callable semantics is safely
determinable** from public, non-proprietary sources. A DEV body would have to
choose, without evidence, between "wait for VD set", "wait for VD rising
edge", "wait N frames", "dispatch `vsync_hook`", or "return immediately", and
would have to interact with the VDC IRQ path in a way this DEV ROM does not
implement. That is exactly the guess this project forbids.

## 2. References and provenance

All external items are REFERENCE_ONLY / PENDING unless stated otherwise. No
file or fragment from them enters the firmware. Only fact citations are kept.

| ID | Source (pinned where applicable) | What it establishes about `$29` | Disposition |
|----|----------------------------------|--------------------------------|-------------|
| S1 | pce-devel/huc `include/hucc/pcengine.inc` @ `54f5c73606c1e7142e8095c727cab2767e2b3cb3` (BSL-1.0) | Caller equate `ex_vsync = $00:E07B, FUNC` (single line in the System Card function block). Name-to-entry only; no inputs, outputs, flags or timing | REFERENCE_ONLY, PENDING. Nothing copied |
| S1b | same file, System Card variable block | Reference work-RAM names (caller-visible, not `$29` ABI): `vsync_hook = $F8:2208, 2` ("officially called `sync_jmp`"), `vdc_sr = $F8:20F6` ("shadow of VDC status register"), `vdc_reg = $F8:20F7`, `vdc_crl/crh = $F8:20F3/$20F4`, `irq_cnt = $F8:2241`. Shows that the reference design has a VBlank-IRQ hook, a status shadow and an IRQ counter | REFERENCE_ONLY, PENDING. HYPOTHESIS that `$29` cooperates with that IRQ path; the names do not prove it |
| S2 | mckayemu/hugo `bios.c` @ `64ed226da2288738781743eeef228c069e8973a4` (GPL-2.0) | HLE selector/name entry for `EX_VSYNC` (per `spec/api_contracts.json` name observation; no body observed in-tree) | REFERENCE_ONLY, PENDING for license. REJECTED for ROM inclusion. Nothing copied. Not re-verified in this task |
| S3 | Pinned Geargrafx `b49ae82a` (`tools/dependencies.json`; GPL-3.0, test-only) `src/huc6270_defines.h`, `src/huc6270.cpp` | Hardware map as implemented by the pinned core: status bit `HUC6270_STATUS_VBLANK = 0x20`; `ReadRegister(0)` returns `m_status_register & 0x3F` then `AssertIRQ1(false)` and `m_status_register = 0` (**read-to-clear**); `VBlankIRQ()` sets `STATUS_VBLANK` **only if** `R[CR] & HUC6270_CONTROL_VBLANK` (CR bit 3) | REFERENCE_ONLY, PENDING for license. Hardware facts only, NOT `$29` BIOS facts. No code copied |
| S4 | In-tree DEV precedents (MIT): `src/overrides/slot_2E.s`, `slot_32.s` (CR shadow family), `slot_2D.s` (`SEI; RTS` mask-only), `src/ex_scrmod.s` (B1 preservation-only scaffold), `docs/54-ex-irqon-contract.md`, `docs/55-ex-irqoff-contract.md` | Project-own contract discipline: MPR0 `$FF` + `SEI` + absolute `a:` window + restore, stack accounting, RAM-diff scoping. B1 scaffolds are wired only into opt-in experimental images, never the normal DEV slot | PROJECT_SPEC_ONLY. Reusable as engineering discipline only, never as `$29` proof |
| S5 | Ledgers: `spec/api_slots.json` id 41, `spec/api_contracts.json` slot 41, `spec/dev_implementations.json` id 41, `spec/reference_jsr_gate.json` | Candidate `EX_VSYNC`/`$E07B`; every contract field UNKNOWN; verification NOT_RUN with `executed_callee: false`; DEV state NOT_READY with no implementation; reference JSR BLOCKED (no slot record, fail closed) | Project record. Layout fact `$E07B = $E000 + 3*$29`, not ABI proof |

## 3. ABI contract table (confirmed vs UNKNOWN)

| # | Item | Status | Basis |
|---|------|--------|-------|
| 1 | Name `EX_VSYNC`, slot `$29`, candidate entry `$E07B` | **CALLER-ONLY**: caller-side label/entry confirmed; HYPOTHESIS as callee contract | S1, S5 |
| 2 | Purpose category is vertical synchronization | HYPOTHESIS (name only) | S1. `VSYNC` is a name, not a specification |
| 3 | Inputs A/X/Y, stack arguments, work-RAM inputs | UNKNOWN | No public contract. S1 gives none |
| 4 | Outputs A/X/Y/flags/zero-page | UNKNOWN | No public contract |
| 5 | Preserved vs clobbered registers | UNKNOWN | No public contract |
| 6 | Wait edge (VD set, VD clear, 0->1, N frames), timeout, reentrancy | UNKNOWN | No public contract. S1b hook/shadow names do not decide it |
| 7 | IRQ interaction (CPU I, IDR/IRR, VDC CR IE, SR clear, handler/vector) | UNKNOWN | S3 shows SR read is destructive and VBlank status needs CR IE; S1b shows an IRQ hook exists, but no contract |
| 8 | MPR preconditions, stack use, return mechanism | UNKNOWN | RTS/JMP return not established for the genuine entry |
| 9 | Errors / refusal values | UNKNOWN | No public error codes |
| 10 | Timing and side effects | UNKNOWN | No public contract |

Verdict: the only caller-side confirmed facts are the label, the slot/entry
mapping and that the name points at vertical synchronization. Every callable
field is UNKNOWN. Evidence labels are scopes: `CALLER-ONLY` (or `CONFIRMED`
for a project record) never means a callee ABI field, and no count in this
document is a verification result.

## 4. Why no DEV body is added

A DEV contract is normally a documented project-own choice grounded in public
hardware facts (as with the `$2E`/`$32` CR shadow family). For `$29` that
grounding is missing at the most basic level, and the hardware route is not
neutral:

1. **No non-destructive VD observation exists.** On the pinned core the VDC
   status VD bit is only latched when CR VBlank interrupt enable (bit 3) is
   set (S3), and every status read clears the latched status and deasserts
   IRQ1 (S3). A polling wait would therefore consume the VBlank IRQ events a
   caller's handler may own, and would require the caller to own CR bit 3 -
   which is exactly the `$2C`/`$2D` IRQ family whose contract is UNKNOWN
   (`$2C` has no DEV body; `$2D` is mask-only).
2. **The genuine design appears IRQ-driven.** The reference variable block
   documents `vsync_hook` at `$2208`, a VDC status shadow and an IRQ counter
   (S1b). Waiting correctly would require the VBlank handler/vector
   architecture, which this DEV ROM does not implement. Building one is a
   separate, unapproved scope decision.
3. **Every semantic choice would be a guess.** Waiting for VD set, for a
   rising edge, for a frame count, or dispatching a hook are all plausible and
   mutually incompatible (S1, S2, S1b). The project forbids completing a
   specification by guessing.
4. **A preservation-only body would be mislabelled.** A save/restore/`RTS`
   scaffold (B1 precedent) is technically safe but implements no part of
   `EX_VSYNC`; the B1 scaffolds are wired only into opt-in experimental images,
   not into the normal DEV slot. Adding one here would turn a non-returning
   stub into a fast no-op that callers could mistake for synchronization.

Conclusion: no part of a callable `$29` DEV contract is safely determinable
now. `BLOCKED_ABI` is recorded instead of an invented body.

## 5. What would unblock

- An approved IRQ/VBlank-handler architecture for the DEV ROM (reference
  `vsync_hook`/`vdc_sr` semantics), with `$2C`/`$2D` owned separately.
- A pure-BIOS black-box observation of `$29` under the reference JSR gate
  (gate is BLOCKED; owner local read-only permission alone is not a gate
  bypass; no reference media is present in this tree).
- An owner-approved DEV contract decision that fixes the wait semantics and
  the IRQ/status side effects explicitly.

## 6. Tests

- Host: `tests/host/test_051_ex_vsync_contract.py` pins this BLOCKED record
  (no override, ledger UNKNOWN/NOT_READY, JSR gate BLOCKED, document
  contents).
- Real core: NOT_APPLICABLE / BLOCKED. There is no `$29` callee body to
  execute; the current slot is the shared non-returning stub, and running it
  would only prove the stub halts, not any `EX_VSYNC` behavior.

## 7. Acceptance criteria for this document

- [x] Confirmed vs UNKNOWN aspects recorded per field.
- [x] No guessed implementation, no VERIFIED promotion, `release_eligible=false`.
- [x] Reference JSR stays BLOCKED; no reference BIOS code or media used.
- [ ] Callable `$29` contract - **BLOCKED_ABI** (needs §5).
