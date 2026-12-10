# R52 Lane C: dispatcher bank0 footprint and stack cost (research)

Status: **research only. DEV ONLY. No System Card compatibility implied.**
No production ROM, dispatcher, API body, table entry, or map was changed in
this lane. ABI stays UNVERIFIED, `release_eligible: false`.

- Base: `b672a989` (branch `r52/dispatcher-research`)
- Scope: compare dispatcher organizations for the multibank far-call path,
  preserving the existing caller-SP contracts (a design MUST NOT raise an
  existing caller-SP minimum).
- Toolchain: pinned cc65 `71746c829` from the local tools directory, used in
  `/tmp` fixtures only.

Measurement labels used below:

- **[M]** measured by assembling the exact source shape with the pinned
  ca65/ld65 and reading the linked segment size.
- **[A]** arithmetic from measured components (a formula, not a linked
  measurement).
- **[R]** reasoned/static analysis (push/pop count, register trace), not
  executed on a CPU model or real core.

No reference BIOS code was read, disassembled, executed, or copied. No
`./rom/` access, no game-disc bytes, titles, hashes, sector contents, audio,
saves, or firmware bytes appear here.

## 1. Baseline A: current per-API dispatcher

`src/trampoline/far_call.inc`, one inline copy per migrated slot:

| Item | Value |
|------|-------|
| Base dispatcher (non-carry) | **62 B [M]** |
| `FAR_RESULT_CARRY` variant (`$34`) | **85 B [M]** |
| Stack saves before the body | 4 (`P`, `A`, `X`, `MPR6`) |
| Net stack at body entry | **6 B [R]**: 4 saves + one balanced transient push + 2-byte body `JSR` |
| Caller-SP relation | `caller_min = body_min + 8` (caller `JSR` 2 + dispatcher 6) |

Existing documented levels (`$3F` body `$05` / dispatcher `$0B` / caller
`$0D`; `$34` body `$04` / dispatcher `$0A`; `$45` body `$02` / dispatcher
`$08` / caller `$0A`) are all consistent with this 6-byte net cost.

## 2. Designs compared

- **A** - current per-API inline dispatcher (`far_call.inc` per slot).
- **B** - smaller per-API dispatcher: same structure, shorter restore/carry
  tail, or a contract-specific variant.
- **C** - one shared dispatcher per bank plus a small per-API entry.
- **D** - contract-specific dispatcher sharing (separate shared bodies for
  carry / non-carry / X-dead contracts).
- **E** - same-bank grouping: C applied with `B` banks holding the APIs.
- **F** - cross-bank combination: per-API bank prologue + one shared common
  body (the only sharing form that works when each API owns its own bank and
  body entry is fixed at `$C000`).

### 2.1 Key structural constraint

The current architecture maps **one slot per bank** with the body at
`$C000` (`spec/multibank_map*.json`, `spec/multibank_map_dev.json`). A shared
dispatcher that does `jsr $C000` therefore cannot distinguish two different
APIs in the same bank. Passing a body entry from a per-API stub would need
either extra stack (raising the caller minimum) or a clobbered caller
register / WRAM scratch (breaking an existing contract). **C, D and E are
therefore only arithmetic lower bounds for distinct APIs unless the body
entry is fixed or a new body-entry mechanism is approved.** F keeps the body
entry fixed and shares everything else.

## 3. Measured variants

All fixture sources were assembled under `/tmp` only (no repository file was
changed).

| Variant | Linked size | Stack net | Notes |
|---------|-------------|-----------|-------|
| A non-carry | **62 B [M]** | 6 | baseline |
| A carry | **85 B [M]** | 6 | `$34` merge |
| B carry, post-`PLP` C override | **69 B [M]** | 6 | branch on body C, `PLP`, then `SEC`/`CLC`; saves 16 B |
| B X-dead contract variant | **54 B [M]** | **5** | skips `PHX` and the X ferry; only valid when X is dead on entry and is an output |
| C shared body (non-carry) | **62 B [M]** | 6 | same body, one per bank |
| C + N `BRA` stubs | 64 / 66 / 70 / 78 B for N=1/2/4/8 **[M]** | 6 | `62 + 2N` |
| C + N `JMP` stubs | 65 / 68 / 74 / 86 B for N=1/2/4/8 **[M]** | 6 | `62 + 3N` |
| F common body (non-carry) | **51 B [M]** | 6 | prologue saves `P/A/X/MPR6` and switches; common ferries and restores |
| F common body (carry) | **58 B [M]** | 6 | same carry override |
| F per-API prologue `BRA` | **13 B [M]** | 0 | `php; sei; pha; phx; tma6; pha; lda #bank; tam6; bra common` |
| F per-API prologue `JMP` | **14 B [M]** | 0 | same with `jmp` |
| F total N=1/2/4/8 (`BRA`) | 64 / 77 / 103 / 155 B **[M]** | 6 | `51 + 13N` |
| F total N=1/2/4/8 (`JMP`) | 65 / 79 / 107 / 163 B **[M]** | 6 | `51 + 14N` |
| F carry total N=1/2/4/8 (`BRA`) | 71 / 84 / 110 / 162 B **[M]** | 6 | `58 + 13N` |
| F' variant (X saved in common) | 65 / 77 / 101 / 149 B **[M]** | 6 | `53 + 12N`; changes frame offsets, needs re-proof |

The F prologue is 13 bytes because `TMA`/`TAM` are 2-byte instructions. The
F common body is 51 bytes; the `JSR` to `$C000` is still the only body call
and the restore tail is byte-identical in shape to A.

## 4. Comparison table

Assumptions are stated per row. `N` is the number of migrated APIs. For
A/B the table is non-carry (a carry API adds 23 B for A, 7 B for B). For C/E
the "same body entry" assumption of §2.1 applies. D assumes one shared body
per contract class present.

| Design | Fixed/common | Per API | N=1 | N=2 | N=4 | N=8 | Stack net |
|--------|--------------|---------|-----|-----|-----|-----|-----------|
| A inline | 0 | 62 (85 carry) | 62 | 124 | 248 | 496 | 6 |
| B inline, optimized carry | 0 | 62 (69 carry; 54 X-dead) | 62 | 124 | 248 | 496 | 6 (5 X-dead) |
| C per-bank shared + `BRA` stub | 62 / bank | 2 | 64 | 66 | 70 | 78 | 6 |
| C per-bank shared + `JMP` stub | 62 / bank | 3 | 65 | 68 | 74 | 86 | 6 |
| D three contract bodies + stub (all linked) | 185 | 2 | 187 | 189 | 193 | 201 | 6 / 5 |
| E grouping, 1 bank | 62 | 2 | 64 | 66 | 70 | 78 | 6 |
| E grouping, 4 banks | 248 | 2 | 64 | 128 | 256 | 264 | 6 |
| E grouping, 8 banks | 496 | 2 | 64 | 128 | 256 | 512 | 6 |
| **F prologue + shared common (`BRA`)** | **51** | **13** | **64** | **77** | **103** | **155** | **6** |
| F prologue + shared common (`JMP`) | 51 | 14 | 65 | 79 | 107 | 163 | 6 |
| F carry common (`BRA`) | 58 | 13 | 71 | 84 | 110 | 162 | 6 |
| F' X-in-common (`BRA`) | 53 | 12 | 65 | 77 | 101 | 149 | 6 |
| F hybrid: bank prologue + 2 B stub | 51 + 13B | 2 | B=1: 66 | B=1: 68 | B=1: 72 | B=4: 119 | 6 |

Rows not marked [M] in §3 are **[A]** (formula from measured components).
E rows are arithmetic: `62B + 2N`.

Current profiles: experimental N=3 (62 + 85 + 62 = 209 B for A) becomes
**90 B [M]** with F `BRA` (97 B if the carry common is used for all), or
**148 B [A]** if both a non-carry and a carry common are linked. Dev-multibank
N=2: 124 B (A) becomes **77 B [M]** (84 B with the carry common).

## 5. Per-criterion evaluation

| Criterion | A | B | C | D | E | F |
|-----------|---|---|---|---|---|---|
| Fixed/common code | none | none | 62/bank | 62 + variants | 62/bank | 51 (58 carry) |
| Per-API addition | 62 (85) | 62 (69/54) | 2-3 | 2-3 | 2-3 | 13 (14) |
| Stack added | 6 | 6 (5) | 6 | 6/5 | 6 | 6 |
| MPR6 save/restore | yes | yes | yes | yes | yes | yes (prologue saves, common restores) |
| Caller bank restore | yes | yes | yes | yes | yes | yes (common `TAM6` before `RTS`) |
| Caller-SP preservation | baseline | same | same | same/lower | same | **same (4 saves + `JSR` = 6)** |
| A/X/Y/P/Carry | full | full; carry re-proved | full | per contract | full | full; carry variant |
| IRQ/NMI | `SEI` window, NMI unmasked | same | same | same | same | same; `SEI` is in the prologue before `TAM6` |
| Verifier compatibility | yes | carry variant needs update | needs major update | needs major update | needs major update | **needs major update** |
| Viable today | yes | carry variant blocked by verifier | **no** (body entry) | **no** (body entry + bytes) | **no** (body entry) | **promising, verifier-blocked** |

Details:

- **MPR6 / MPR7.** Every design keeps `MPR6` on the stack (`tma6`/`pha` ...
  `tam6`) and never touches `MPR7`. In F the prologue saves and switches
  `MPR6`; the common body restores it before `RTS`.
- **Caller bank restore.** F's common body is in `$E000-$FFFF`, so its
  `JSR $C000` stacks a bank0 return address; the body `RTS` returns to the
  common body while `MPR6` still selects the body bank. The common body
  restores `MPR6` before its own `RTS`, which returns to the caller window.
- **Caller-SP contract.** A/B/C/D/E/F all keep the dispatcher net at 6 bytes
  (F: prologue `P/A/X/MPR6` + `JSR`; the transient `PHA` is balanced), so no
  existing caller minimum is raised. B's X-dead variant lowers it by 1; it
  does not raise it.
- **Carry.** A's 23-byte merge is replaced in B/F by branching on the body
  carry before `PLP`, then `SEC`/`CLC` after `PLP`. `PLX`/`PLA`/`INX`/`DEX`/
  `TXS`/`LDA` do not modify C, so the body carry survives the restore tail.
  This is reasoned and assembled, but not executed on a CPU model or core.
- **IRQ/NMI.** `SEI` masks the `MPR6` switch window; the final `PLP`
  restores the caller I. NMI is not masked in any design (same as A).
  T=1 entry and IRQ reentrancy remain out of contract (#1024).
- **Verifier.** `_verify_dispatcher_slot` requires a per-slot, straight-line
  dispatcher and rejects `JMP`/`BRA` (except the `$34` carry diamond);
  `_dispatcher_spans_for` attributes spans to `slot_XX.o` only. F's prologue
  is a branch into a shared object, so the current verifier rejects it. C/E/F
  therefore need the verifier/ledger work in §7 before any production use.

## 6. Synthetic fixture and its guarantee limits

Fixture (kept in `/tmp`, not committed): generated ca65 sources with N
prologues (`php; sei; pha; phx; tma6; pha; lda #bank; tam6; bra common`)
followed by the shared common body, linked into an 8 KiB `$E000` segment
with the pinned ld65.

Guarantee limits:

- Only **bytes** were measured. No ROM was built, no API table was linked,
  and nothing ran on a HuC6280 model or real core.
- Stack depth is a static push/pop count (6 at the body `JSR`), not a
  runtime measurement.
- The carry tail and the X-dead variant are reasoned from the documented
  instruction semantics; they need a CPU-model or real-core proof before use.
- The `BRA` prologue is range-dependent: at 13 B per prologue, a single
  common body is reachable for roughly N <= 9 when the prologues precede it;
  larger N needs `JMP` or a layout that interleaves the common body.
- F assumes one API per bank with the body at `$C000`. Multiple APIs per
  bank would need a body-entry mechanism that this research did not find
  without raising SP or breaking a register/WRAM contract.

## 7. Recommendation and follow-up Issues

**Recommendation:** design **F** is the viable footprint reduction for the
current one-API-per-bank architecture: `51 + 13N` bytes (`BRA`) versus
`62N`, preserving the 6-byte dispatcher net and every caller-SP minimum.
At N=1 it costs +2 B; it wins from N=2 and saves ~70 % at N=8. The carry
common (`58 B`) and the B carry tail (85 -> 69 B) are independent wins.
C/E only win under a same-body-entry assumption that the current
architecture cannot satisfy; D is byte-worse. No production change is made
in this lane.

Suggested follow-up Issues (not filed):

1. **Shared bank0 far-call dispatcher (design F), experimental profile**
   - Scope: add a shared common body and per-slot bank prologue for the
     existing multibank slots; keep `MPR7` untouched, no WRAM stores, body
     entry `$C000`.
   - Acceptance: `$3F`/`$45` (and `$34` with the carry common) link; bank0
     `OVERRIDES` stays below `$E800`; per-slot `STACK_BOUNDS` rows keep the
     same dispatcher-entry minima (6-byte net); table entries unchanged;
     no `$20FE`/MPR7 references.
   - Verification: host structural verifier, per-slot stack-depth proof
     across prologue + common, full-ROM byte diff, #1024-class real-core
     execution.
   - Dependencies: #1020 foundation, Issue 2, map/ledger schema field for a
     shared dispatcher object.

2. **Verifier and ledger support for a shared bank0 dispatcher object**
   - Scope: attribute spans across the prologue and the shared object; allow
     `BRA`/`JMP` from a per-slot prologue to a declared shared dispatcher;
     extend the straight-line MPR ordering proof across that edge; update
     `tests/host/test_wave4_laneB_dispatcher.py` depth/count checks.
   - Acceptance: the existing inline A layout still passes; a shared
     fixture passes; negative cases (branch that skips `TAM6`, undeclared
     target, `MPR7` op, non-terminal `RTS`) fail closed.
   - Verification: host tests only.
   - Dependencies: Issue 1 design.

3. **Carry-preserving dispatcher tail (B)**
   - Scope: replace the 23-byte saved-P merge with the post-`PLP` C
     override (or an equivalent branchless merge).
   - Acceptance: 85 -> 69 B, same P0 result, same stack, no new register
     clobber.
   - Verification: CPU-model exhaust over caller/body C and P bits, `$34`
     real-core run, verifier carry-diamond update.
   - Dependencies: Issue 2.

4. **Contract-specific X-dead dispatcher variant (`$45`)**
   - Scope: skip `PHX` and the X ferry only when the API contract says X is
     dead on entry and is an output (documented for `$45`).
   - Acceptance: 54 B, stack net 5 (never higher than today), `$45` caller
     minimum not raised, body contract unchanged.
   - Verification: `$45` ABI review, real-core run, per-variant stack-bound
     table.
   - Dependencies: `$45` ABI documentation and Issue 2.

## 8. Blockers / risks

- **Verifier blocker:** the current per-slot straight-line verifier rejects
  any shared dispatcher. F cannot land before Issue 2.
- **C/E body-entry blocker:** a shared dispatcher cannot know a per-API body
  entry without extra stack, a clobbered caller register, or WRAM scratch.
- **Shared-object risk:** one bug in the common body affects every API.
  The verifier extension must keep the MPR ordering proof fail-closed.
- **Carry/no-X variants:** both rely on reasoned instruction semantics and
  contract assumptions that are not yet real-core proven.
- **No production change:** this lane only records the comparison and the
  fixture measurements.
