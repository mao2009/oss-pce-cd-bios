# EX_VSYNC `$29` pre-development contract note (Issue #51)

Status: **BLOCKED_ABI. DEV-only / PROJECT_SPEC_ONLY. Reference ABI UNKNOWN.**
**NOT a compatible System Card BIOS. NOT genuine ABI. NOT DEV_CALLABLE.
`release_eligible=false`.**
Reference JSR 0/81 and genuine ABI VERIFIED 0/81 are unchanged by this note.
No reference BIOS was executed, disassembled, or copied. No commercial media
was accessed. `./rom/` was not touched (no existence check, listing, or read).

This note is the pre-development package for `$29`. It adds no implementation,
changes no ledger, no source, no gate, and no ROM bytes. Its artifacts are this
note, `tests/fixtures/ex_vsync_contract.json`, and
`tests/host/test_051_ex_vsync_predev.py`. The existing contract research is
`docs/51-ex-vsync-contract.md`; this note separates the three evidence classes
that must never be merged.

## 1. Confirmed public hardware facts

Hardware-level facts only. None of them states what the reference System Card
`$29` routine does. Ground: pinned Geargrafx `huc6270` (test-only dependency,
`tools/dependencies.json`); machine-readable vectors in the fixture.

| Fact | Consequence |
|------|-------------|
| VDC status `VD` is bit 5 (`$20`); a status read returns `status & $3F` | VD is observable only by reading the status port |
| A VBlank event latches `VD` **only when** CR VBlank interrupt enable (bit 3) is set | Polling for VD requires the caller to own CR bit 3 |
| Every status read clears the latched status and deasserts IRQ1 | A poll consumes the VBlank event a caller's IRQ handler may own |
| A read clears a pre-existing latch even when CR IE is now clear | The destructive read is unconditional on the latch, not on IE |

These facts are why a `$29` body cannot be neutral. They do not define `$29`.

## 2. Project-own DEV contract

There is **no callable DEV contract** for `$29`. The project-own decision is
fail-closed:

- Slot `$29` stays on the shared non-returning stub in the normal DEV ROM.
- No override body is registered (`spec/dev_implementations.json` id 41:
  `NOT_READY`, `implementation: null`).
- No semantics are invented from the name: not "wait for VD set", not "wait
  for a rising edge", not "wait N frames", not "dispatch a hook", not "return
  success". The fixture lists these as forbidden.
- IRQ/status ownership is not taken from the caller.
- `release_eligible=false`, DEV_CALLABLE false, genuine ABI not claimed.

A B1-style preservation-only scaffold would be safe but would implement no
part of `EX_VSYNC`; it is deliberately not added here (contrast `$24`/`$25`/
`$36`, which are wired only into opt-in experimental images).

## 3. UNKNOWN reference ABI

Never guessed, never implemented from the name:

- U1. Input registers and value domain (A/X/Y), stack arguments, work-RAM
  inputs.
- U2. Outputs: registers, flags, work-RAM writes, error/return codes.
- U3. Preserved vs clobbered registers, including the Carry convention.
- U4. Wait semantics: VD set, VD clear, rising edge, frame count, timeout,
  reentrancy.
- U5. IRQ interaction: CPU I, IDR/IRR, VDC CR IE, status clear, handler/vector.
- U6. MPR preconditions, stack discipline, return mechanism (RTS/JMP).
- U7. Timing and side effects.
- U8. Generation differences (bodies move per generation; a single-behavior
  assumption is forbidden).

The caller equate (`ex_vsync = $00:E07B`) and the name are HYPOTHESIS pointers
only. The pinned-core facts in §1 are not a BIOS contract.

## 4. Verification of this package

`tests/host/test_051_ex_vsync_predev.py` is fixture-driven and proven
falsifiable:

- The contract checker must accept the real fixture and reject every
  promotion mutant (a field removed from the UNKNOWN set, an implementation
  registered, an invented wait semantic, an ABI/DEV_CALLABLE/release claim, a
  changed entry or name).
- The VDC status model must reproduce every pinned-core vector, and every
  alternative model (no read-to-clear, IRQ1 not deasserted, VD latched without
  CR IE, VD never latched) must be rejected by at least one vector.
- The ledger guards pin `$29` UNKNOWN/NOT_READY, the reference JSR gate
  BLOCKED, and the absence of an override.

A checker that accepts a mutant fails the suite. Not covered: real-core
execution (there is no `$29` callee body; running the stub would prove only
the stub) and any genuine ABI measurement.
