# $44 MA_SQRT relocation stack contract (experimental profile)

Status: **contract note + host test design. DEV ONLY, experimental profile
only. No System Card compatibility implied.** `release_eligible=false`,
ABI `VERIFIED 0/81`, Reference JSR `0/81`, `DEV_CALLABLE 0`. Normal DEV keeps
its existing `$06` caller contract and its pins; nothing in this note changes
normal DEV bytes or contract.

Scope inputs: `src/overrides/slot_44.s` (body, 105 B),
`src/trampoline/far_call.inc` (shared dispatcher, 62 B in the non-carry shape),
`tests/host/test_wave4_laneB_dispatcher.py` (`STACK_BOUNDS`, bounds re-proof).
Related ownership: #78 ($44 DEV/reference contract), #1140 (formal
caller-return boundary, IRQ/NMI reentrancy), #1186 (dispatcher entry-S
premise), #1024 (closed; IRQ/T=1 scope moved to #1140), #1020/#1192 (capacity
and multibank migration), `docs/research/r49-bank0-api-inventory.md` (Wave 1
$44 relocation plan), `docs/research/r52-api-81-table.md` §8.2.

## 1. Approved change and rationale

Owner-approved: the **experimental-profile** caller SP contract for `$44`
changes from `$06` to `$0C`. Normal DEV keeps `$06`.

The dispatcher costs a fixed **net 6 bytes** before the body runs (4 saves +
1 balanced transient push + the 2-byte `jsr` return address). Therefore:

| Boundary | Normal DEV (direct) | Experimental (via dispatcher) |
|---|---:|---:|
| Caller SP before `jsr` | `$06` | `$0C` |
| Dispatcher entry S (caller − 2) | n/a | `$0A` |
| Body entry S (dispatcher − 6) | `$04` (caller − 2) | `$04` |
| Deepest S inside the body (`php`) | `$03` | `$03` |

`$0C` is exactly `$06 + 6`: the caller pays the dispatcher's net cost so the
`$44` body sees the **same** entry S (`$04`) and the same deepest S (`$03`)
as in normal DEV. This matches the existing `$34` row
(`dispatcher_entry_min = $0A`, `body_entry_min = $04`), which is the
precedent, not an inherited rule.

## 2. Stack model, JSR/RTS at each boundary

Caller SP `C = $0C`; dispatcher entry `D = C - 2 = $0A`.

Dispatcher push/pop trace (`far_call.inc`, non-carry shape), S relative to D:

| Step | Instruction | S |
|---|---|---:|
| 1 | `php` (save caller P) | D−1 |
| 2 | `sei` | D−1 |
| 3 | `pha` | D−2 |
| 4 | `phx` | D−3 |
| 5 | `tma6` / `pha` | D−4 |
| 6 | `tsx`, `lda $2103,x`, `pha` | D−5 |
| 7 | `lda $2102,x`, `tax`, `pla` | D−4 |
| 8 | `jsr $C000` (2 bytes pushed) | **D−6** |
| 9 | body entry | **D−6 = $04** |
| 10 | body `php` | **$03** |
| 11 | body `plp` | $04 |
| 12 | body `rts` (pops 2) | D−4 |
| 13 | `pha`, `phx` | D−6 |
| 14 | `tsx` … `tam6` … `plx`, `pla` | D−4 |
| 15 | `pha`, `txa`, `pha`, `tsx`, `inx`×5, `txs` | D−1 |
| 16 | `dex`×4, `lda`, `pha`, `inx`, `lda`, `plx` | D−1 |
| 17 | `plp` (restore caller P) | D |
| 18 | `rts` (pops 2) | C |

Boundaries:

- **Caller → dispatcher**: caller `jsr` pushes 2 bytes; the dispatcher's final
  `rts` pops them. Return target is in the caller's window (not a bank0
  address).
- **Dispatcher → body**: `jsr $C000` pushes a logical bank0 address (the
  dispatcher runs in `$E000-$FFFF` under fixed MPR7), so the body `rts`
  returns to the dispatcher even while MPR6 selects the body bank.
- **Dispatcher → caller**: MPR6 is restored from the stack before the final
  `rts`.

Stack page: MPR1 = `$F8` (work RAM) is a caller precondition. The dispatcher
uses only stack-page accesses; `$2100,X` with `X = S` never crosses the page
for any 8-bit X (at the tightest point `X = $04`, address `$2104`).

### 2.1 Measured hard floor vs approved contract

The `$44` body pushes only `php` (measured push depth 1, no `tsx`), so the
**measured** hard floor without IRQ/NMI is:

- body entry `$01` → dispatcher entry `$07` → caller `$09`.

At caller `$09` the deepest S is `$00` (body `php` writes `$0101`). The
approved `$0C` therefore carries **3 bytes of margin** over the measured hard
floor. `$0C` is a contract floor chosen to preserve the normal body-entry
condition, not a measured minimum.

## 3. Result and flag propagation

- Body returns: `A`/`X` = result (`X = 0`), `Y` untouched, `P` = body-entry P
  (single `php`/`plp` pair). The body's `cld` is undone by its own `plp`.
- Body-entry P is the dispatcher P at `jsr`: `I = 1` (from `sei`), `C`, `D`,
  `V`, `T` from the caller, `N`/`Z` from the `pla` that reloaded the body input.
- Dispatcher restores caller P at the final `plp` from the byte saved by the
  first `php`. For `$44`, `FAR_RESULT_CARRY` is not defined (the body returns
  no carry result), so P0 = caller C. Caller P is therefore **exactly
  restored** (B is not a stored flag). T-flag behavior at T=1 is not verified
  (#1140).
- The dispatcher never writes `Y`; caller Y passes through.

## 4. MPR6 / MPR7

- MPR6: `tma6`/`pha` save, `tam6` switch, `lda $2100,x`/`tam6` restore before
  the final `rts`.
- MPR7: never touched (no `tma7`/`tam7`), so bank0/vector visibility is
  unchanged.
- `$44` body: no MPR instruction at all (`slot_44.s` has no `tam`/`tma`).

## 5. IRQ / NMI conditions across the window

Proven by source order and the dispatcher allowlist verifier
(`_verify_dispatcher_allowlist`): exactly one `sei` after the MPR6 switch
premise, exactly one `plp` after the MPR6 restore, no `cli`.

- **Masked window**: from the instruction after `sei` through the final
  `plp`, IRQ is disabled. This covers the whole MPR6 switch, the body call
  and the restore. The body itself does not change I.
- **Pre-`sei` window**: `php` then `sei` run with the caller's I. If the caller
  enters with I=0 and an IRQ is pending, it can be accepted before `sei`.
  At D=`$0A`, an IRQ pushes 3 bytes → S=`$07`; this is **not** fail-closed and
  is not claimed safe.
- **Post-`plp` window**: I is restored to the caller's value; an IRQ after
  `plp` pushes at D+1 = `$0B` → `$08`.
- **NMI**: not maskable. The tightest point is S=`$04` (dispatcher `jsr` and
  post-body `phx`); an NMI pushes 3 bytes → S=`$01`, one byte from a stack-page
  wrap. This is the same worst case as normal DEV at body entry (`$04` → `$01`).
  The pinned emulator core has no NMI acceptance path
  (`docs/473-caller-stack-experiment.md`), so NMI is not observable here.
- IRQ reentrancy and T=1 entry are **UNVERIFIED** and owned by #1140. This
  note does not claim fail-closed behavior below the SP bound.

## 6. RAM / I/O side effects

- Dispatcher: stack page only; no fixed-RAM store, no I/O, no `$20FE`.
- Body: zero page `$F7-$FF` only (same as normal DEV); no I/O, no MPR.
- Combined: identical ZP clobber to normal `$44`; no fixed RAM or I/O write is
  added by the dispatcher.

## 7. Normal DEV invariance

`slot_44.s` and every normal-DEV input are unchanged, so normal DEV ROM bytes
and pins are unchanged (`tests/host/test_696_default_image_hash.py` pins the
default 256 KiB image). Normal `$44` keeps caller SP `$06` (body `$04`). No
normal `STACK_BOUNDS` pin changes.

## 8. Test design

`tests/host/test_ma_sqrt_relocation_contract.py` (host-only static analysis,
no assembly, no emulator):

1. Simulate `far_call.inc` push/pop depth to the first `jsr`: net 6, max 6.
2. Assert exactly one `php`/`plp`/`sei`, `plp` immediately before `rts`, one
   `tma6`, two `tam6`, no `tam7`/`tma7`, and no `sta` outside the
   `FAR_RESULT_CARRY` conditional.
3. Assert `slot_44.s`: one `php`, one `plp` (last before `rts`), no other
   push/pop, no MPR/I/O/`sei`/`cli`, all stores in ZP `$F7-$FF`, and the
   normal `$06` caller contract comment is still present.
4. Assert the arithmetic: `$0C − 2 = $0A`, `$0A − 6 = $04`, `$04 − 1 = $03`,
   and normal `$06 − 2 = $04` → same body entry and deepest S.
5. Assert the note records the approved row, the measured hard floor `$09`,
   and the UNVERIFIED IRQ/NMI scope (#1140).

## 9. Proven vs unverified

Proven (host, static): stack arithmetic and net cost; push/pop balance;
JSR/RTS pairing at each boundary; single PHP/PLP pairing; MPR6 save/restore and
MPR7 untouched; no fixed-RAM/I/O dispatch side effect; body ZP scope; normal
DEV contract/pin invariance.

Unverified: real-core execution of a `$44` dispatcher instance (no instance
exists yet); IRQ acceptance in the pre-`sei` window; NMI at any point; T=1
entry; reentrancy (#1140). No claim of fail-closed behavior below the bound.

## 10. Integration status (no branch)

The `$44` unit is **not independently integrable** in this lane:

- capacity at the `$E800` overlay floor is owned by #1192 / PR #1206;
- the generic caller-return boundary and IRQ/T scope are owned by #1140;
- the dispatcher entry-S premise is owned by #1186;
- `$44` relocation itself is planned in the r49 inventory.

Also, the current `STACK_BOUNDS` re-proof equates `body_entry_min` with the
body's measured push depth. A `$44` row `{$0A, $04}` would fail that equation
(measured depth is 1), so adding the row also needs a verifier rule for a
documented contract floor (or a `{$07, $01}` row). That is a verifier-owner
decision, not a silent change. This lane therefore delivers the note and the
test design only, with no branch or PR.
