# Slot `$50` WRAM-method DEV contract (Issue #90, Lane C)

**Status: DEV CONTRACT + DEV ROM IMPLEMENTATION, OWNER-UNFROZEN FOR DEV ONLY.
Genuine System Card ABI: UNKNOWN / UNVERIFIED. Reference JSR: 0/81.
DEV_CALLABLE: 0. `release_eligible`: false.**

This document defines the project-own WRAM calling method for slot `$50`. It is a
**DEV contract**, not a claim about the genuine System Card 3.0 ABI. The Owner ruling
for this lane makes the WRAM method (`AL/BL -> CL/DL`) the DEV contract and does not
make CPU `A`/`X` passing a new DEV contract. The prepared A/X fixture
(`tests/fixtures/div8u/slot_50.s`) and its contract (`docs/90-ma-div8u-contract.md`)
remain a separate project fixture; they are not the WRAM method.

Implementation: `src/overrides/slot_50.s` (original code, 78 B assembled). Host
tests: `tests/host/test_90_ma_div8u_wram_dev.py`.

## 1. WRAM I/O

The fields are BIOS work RAM at `$F8:20F8-$20FF`, reached through MPR1. They are
**memory fields, not CPU registers**.

| Field | Address | Use in this contract |
| --- | --- | --- |
| `AL` | `$20F8` | Input: dividend, unsigned 8-bit |
| `BH` | `$20FB` | Not read (part of the 16-bit `BX` spelling) |
| `BL` | `$20FA` | Input: divisor/base, unsigned 8-bit |
| `CL` | `$20FC` | Output: quotient (high digit in the reference-invariant reading) |
| `DL` | `$20FE` | Output: remainder (low digit) |

`$20F9`, `$20FD` and `$20FF` are never read or written by this routine.

## 2. Defined behavior

For every `AL` in `$00..$FF` and `BL` in `$01..$FF`:

```text
CL = AL div BL
DL = AL mod BL          (therefore 0 <= DL < BL)
AL = DL + CL * BL       (the reported invariant, satisfied exactly)
```

For `BL = 0` the routine uses a **fail-closed encoding**:

```text
CL = $FF
DL = AL
```

This is not a quotient/remainder and does not satisfy the invariant as a canonical
divmod. `BL` is left unchanged, so a caller can detect the error by testing `BL`
before or after the call. `$FF`/`AL` is also the encoding used by the separate A/X
fixture for divide-by-zero; that agreement is a project convention, not reference
ABI evidence.

### `CL >= BL`

`CL >= BL` is a **valid output** whenever `BL > 0`; it is not an error and is not
clamped. Examples: `AL=$FF, BL=$01 -> CL=$FF, DL=$00`; `AL=$FF, BL=$02 ->
CL=$7F, DL=$01`. Public notes that leave `CL >= BL` undefined describe the
reference invariant, not this DEV contract. Incoming `CL`/`DL` values (including
`CL >= BL`) are ignored and overwritten: only `AL` and `BL` are inputs.

### Boundary examples

| `AL` | `BL` | `CL` | `DL` | Note |
| --- | --- | --- | --- | --- |
| `$00` | `$01` | `$00` | `$00` | minimum |
| `$00` | `$FF` | `$00` | `$00` | dividend below divisor |
| `$FF` | `$01` | `$FF` | `$00` | maximum quotient |
| `$FF` | `$FF` | `$01` | `$00` | exact |
| `$FF` | `$02` | `$7F` | `$01` | maximum dividend |
| `$FF` | `$81` | `$01` | `$7E` | wide divisor, maximum remainder |
| `$07` | `$03` | `$02` | `$01` | `2*3+1 == 7` |
| `$FF` | `$00` | `$FF` | `$FF` | fail-closed |
| `$7B` | `$00` | `$FF` | `$7B` | fail-closed |

There is no arithmetic overflow: with `AL <= $FF` and `BL >= 1`, the quotient is
at most `$FF` and the remainder is at most `$FE`. Only `BL = 0` leaves the
canonical domain, and it has the explicit encoding above.

## 3. CPU registers and flags

| Item | Behavior |
| --- | --- |
| `A` | Clobbered (internal working register; not the API) |
| `X` | Clobbered (internal working register; not the API) |
| `Y` | **Preserved** (`PHY` / `PLY`) |
| `P` | **Preserved exactly** (`PHP` at entry / `PLP` at exit, including `C`, `Z`, `I`, `D`, `V`, `N`, `T`) |
| `S` | Unchanged at return (pushes and pulls balance) |
| `D` | Forced binary inside (`CLD`); the caller's `D` is restored by `PLP` |
| `I` | Never changed: interrupts are not masked |

There is **no flag result**: because `PLP` is the last flag-affecting operation,
the caller's flags are exactly as before the call. In particular this routine
does not return a carry status for divide-by-zero; the WRAM encoding carries it.
`B` is not a stored flag (`PHP` pushes it as 1 and `PLP` drops it).

## 4. MPR precondition and save/restore

- **Precondition:** MPR1 maps WRAM bank `$F8` over `$2000-$3FFF`, so `$20F8-$20FE`
  are RAM. MPR7/other MPRs are not used.
- The routine performs **no `TAM`, `TMA`, or other MPR change** and therefore has
  nothing to save or restore. It does not mask interrupts around any MPR window
  (there is none).
- `MPR1=$F8` is the **ALLOW** side. `MPR1=$FF` (I/O) or any other mapping is
  **DENY / out of contract**: the routine has no runtime MPR check, so the caller
  must establish the mapping. This is the same WRAM trust boundary recorded in
  `docs/719-wram-deny-allow.md`; this routine does not change that gate.
- The routine does not touch the stack page under a wrong MPR1, but the JSR return
  and `PHP`/`PHY` pushes already require the stack page to be RAM, as for any JSR.

## 5. Stack

| Item | Value |
| --- | --- |
| Caller `JSR` return | 2 bytes |
| Callee pushes | `PHP` + `PHY` = 2 bytes |
| Maximum extra push depth | 2 |
| Entry `S` floor (after the JSR push) | `$05` |
| Caller `S` floor (before the JSR) | `$07` |
| Post-push `S` floor | `$03`; one 3-byte IRQ/NMI frame may then use `S=$00` without wrapping |
| Pulls | Balanced on both exits before `RTS` |

Per-slot stack-bound row for verification: `slot $50; max push depth 2;
interrupt reserve 3; caller SP >= $07; entry SP >= $05; boundary cases S=$07
(accept) and S=$06 (reject/out of contract)`. The floor reserves one IRQ or
NMI frame (both 3 bytes) while the routine keeps interrupts enabled and restores
`P` exactly. Deeper interrupt-handler stack use is the handler's own contract.
Host verification is by source/decode shape. The real-core case with caller
`S=$07` executes the body at the boundary: it asserts `S=$07` immediately before
the `JSR` and `$07` after the return, and checks that the body's four pushed
bytes occupy `S=$04..$07`, leaving `S=$03..$01` for one 3-byte IRQ/NMI frame.
`S=$06` remains out of contract and is not executed: after the four pushes the
frame would take `S` below `$00` (wrap).

## 6. IRQ / NMI and reentrancy

- Interrupts are **not disabled** and `I` is preserved. A taken IRQ/NMI uses the
  caller's mapping and the normal vector path.
- The routine is **not reentrant**: it owns the shared WRAM fields
  `$20F8-$20FF`. An interrupt handler that calls the routine, or writes those
  fields, corrupts the in-progress operation. There is no lock and no shadow copy.
- NMI behavior on the pinned core is UNKNOWN; the reasoning above is
  architecture-level and does not claim a measured NMI result.

## 7. DEV-only call conditions

A caller may use this routine only when all of the following hold:

1. MPR1 maps WRAM (`$F8`); `$FF` or another mapping is DENY.
2. Caller `S >= $07` and the stack page is RAM (2 JSR + 2 callee + 3 interrupt frame).
3. Caller `T = 0`. `T = 1` is out of contract (the pinned core may consume a
   preceding `SET` at the `JSR`; no `CLT` is executed here).
4. No interrupt handler reenters this routine or writes `$20F8-$20FF` during it.
5. `BL` is checked by the caller if a canonical quotient/remainder is required;
   `BL = 0` returns the fail-closed encoding, not a valid division.

## 8. ALLOW / DENY relation

| Axis | ALLOW | DENY / out of contract |
| --- | --- | --- |
| WRAM mapping (#719) | MPR1=`$F8` | MPR1=`$FF` (I/O) or other |
| Arithmetic domain | `BL > 0` (canonical divmod) | `BL = 0` (fail-closed encoding only) |
| CPU mode | `T = 0` | `T = 1` |
| Stack | caller `S >= $07`, stack page RAM | `S < $07` (interrupt frame may wrap) |
| Reentrancy | no concurrent user of `$20F8-$20FF` | interrupt reentry / concurrent writer |

`DENY` here is a contract statement, not a runtime check: the routine does not
validate MPR1 or `T`, and `BL = 0` is encoded rather than trapped.

## 9. What is mathematically defined vs genuine-ABI unknown

**Defined by this DEV contract (project decision):**

- WRAM field addresses and direction (`AL`, `BL` in; `CL`, `DL` out).
- Quotient/remainder for `BL > 0`, including `CL >= BL` outputs.
- The `BL = 0` fail-closed encoding.
- `Y` and `P` preservation, `A`/`X` clobber, no flag result.
- Stack floor and the no-MPR-change rule.
- Non-reentrancy.

**Genuine System Card ABI: UNKNOWN (not inferred here):**

- Whether the reference method takes `AL`/`BL` or different fields, and whether
  `CL`/`DL` are outputs or inputs.
- The reference behavior for `BL = 0`, `CL >= BL`, and digit overflow/clamping.
- Reference register/flag results, error signaling, and whether it returns.
- MPR/stack expectations of the reference BIOS.
- Whether slot `$50` is `MA_DIV8U`, `MA_CBASIS`, or a generation-dependent
  different method. Both names remain UNOFFICIAL labels for the same undocumented
  slot; `MA_CBASIS` radix conversion is out of scope.

The invariant `AL = DL + CL*BL` is a mathematical relation: for `BL > 0` and
`0 <= DL < BL` it makes `(CL, DL)` the unique canonical `divmod(AL, BL)`. It does
not by itself prove the reference ABI, and it does not define `BL = 0`.

## 10. Placement, capacity, and G5

- Linked as a direct bank0 override in the lower `OVERRIDES` segment (not
  `OVERRIDES_HI`), at `api_slot_50` `$E608-$E685` in the measured DEV build:
  **78 B**.
- Normal DEV bank0 headroom below the `$E800` overlay floor before this body:
  **213 B**. After linking: **140 B** (net cost 73 B, because the 5-byte fallback
  stub is replaced by a 3-byte table `JMP`). The `$E800` floor is intact.
- Slot `$50` is neither `G5_REQUIRED_API_SLOTS` nor `G5_EXCLUDABLE_API_SLOTS`: an
  unclassified slot is never excluded, so a G5 image keeps this direct bank0 body.
  The body performs no bank transition (`MPR6`/`MPR7` untouched), so it is safe in
  a bank0-only G5 image.

## 11. Evidence and limits

Host evidence in `tests/host/test_90_ma_div8u_wram_dev.py`: exhaustive 256 x 256
model-vs-oracle comparison, boundary/div0/invalid-input cases, source and decoded
instruction shape (pushes/pulls, register and flag preservation, WRAM address
allowlist, no MPR/TAM/TMA), stack row, ALLOW/DENY mapping via
`tools/mpr1_stack_contract.py`, G5 classification, and ledger consistency.

Real-core evidence: `tests/integration/geargrafx_api.py` (`make dev-integration`)
sets `MPR1=$F8`, seeds `AL/BL`, calls the linked `$50` body on the pinned
Geargrafx core, and checks the returned `CL/DL`, `S`/`Y`/`P`/MPR preservation,
and the final `AL/BL/CL/DL` bytes. Cases include `$FF/$81 -> $01/$7E`, a caller
with `D=1` (the body must operate binary and restore `D`), a caller with `I=0`
(the body must restore `I`, not mask interrupts), and a caller `S=$07` boundary
run. The checkpoint state is asserted before the call (MPR1, `Y` sentinel, `D`,
`I`, `S`), so an unset precondition fails instead of passing silently. It also
runs mutated bodies (wrong `CMP` operand and wrong loop branch displacement) and
requires each mutation to be detected. The DEV ledger keeps
`real_core_evidence: []` (no dedicated per-slot driver) and `DEV_CALLABLE: 0`;
this is not an ABI or release claim.

Evidence kinds in that real-core check are kept distinct:

| Kind | What it proves | What it does not prove |
| --- | --- | --- |
| Actual write events | Bounded statically: the source address allowlist (host test) shows only `$20FC`/`$20FE` are stored and `$20F8`/`$20FA` are read; mutation cases show the execution check detects a wrong operand or branch | No dynamic write-event log is recorded |
| Net changed bytes | The loaded->cold snapshot delta contains only the wrapper's four input seeds and the transient stack page | Not a write log: a write that restored the original byte is invisible |
| Wrapper input writes | `AL`, `BL`, `CL=$AA`, `DL=$55` are seeded by the wrapper before the call | Not writes of the routine |
| Transient stack writes | The push bytes in the stack page (`$0100-$01FF`) after the balanced pulls | Not part of the routine's data contract |
| Static instruction/address evidence | Register/flag shape, push/pull balance, MPR/TAM/TMA absence, WRAM address allowlist | Not execution |

Not claimed: genuine ABI, reference JSR, boot, commercial compatibility,
`DEV_CALLABLE`, release readiness. Geargrafx observations are not proof of
physical hardware behavior.

## Provenance

Original project code and prose. No reference BIOS code is copied, adapted, or
executed. No `./rom/` content, firmware bytes, or proprietary media is used.
