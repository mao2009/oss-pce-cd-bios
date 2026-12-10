# Lane B: common far-call dispatcher (Refs #1020)

Status: **experimental profile only. DEV ONLY. No System Card compatibility implied.**
No reference BIOS code was read, disassembled, executed, or copied. No game-disc
bytes, titles, paths, hashes, sector contents, audio, saves, or `./rom/` access in
any form. Normal DEV ROM bytes unchanged (`release_eligible=false`, ABI UNVERIFIED,
0/81). Source comments aligned with `docs/1020-multibank-formal.md` (PR #1042 review).

Base: `682ac8cb`. Branch: `agent/wave4-laneB-dispatcher`.

## 1. PoC dispatcher measurement (task step 1)

Measured from the `multibank-experimental` debug build (ld65 spans decoded with
da65, same pinned cc65 as all gates):

| Item | Value |
|------|-------|
| Dispatcher blob | `08 78 48 DA 43 40 48 A9 01 53 40 BA BD 03 21 48 BD 02 21 AA 68 20 00 C0 48 DA BA BD 03 21 53 40 FA 68 48 8A 48 BA E8 E8 E8 E8 E8 9A CA CA CA CA BD 01 21 48 BD 00 21 AA 68 28 60` |
| Dispatcher size | **59 bytes / 43 instructions**, entry `$E7BE` (= `$E0BD` table target) |
| Bank1 `$3F` body | **42 bytes / 26 instructions** at `$C000` |
| OVERRIDES extent (experimental) | `$E229-$E7F9` (7 B below the `$E800` floor; at this lane's base normal DEV ended `$E7E8`, headroom 24 B. At `2fd33194` normal DEV headroom is 116 B after the MA_SQRT `$44` diet #1160) |
| Net bank0 delta of the `$3F` migration | `59 - 42 = +17` bytes vs the single-bank body |

The blob is pinned in `tests/host/test_wave4_laneB_dispatcher.py`
(`POC_DISPATCHER_BLOB`); any linked-byte change fails closed there.

## 2. Multi-API dispatcher design (task step 2)

One shared source body, inline bytes per instance (no inter-slot JMP coupling):

- `src/trampoline/far_call.inc` -- the common body (plain `.include`, NOT a
  `.macro`: ca65 attributes all macro-expanded bytes to the single invocation
  line, collapsing the ld65 line spans the structural verifiers decode
  instruction-by-instruction; included lines keep one span per instruction).
  Only the `lda #FAR_BANK` immediate is parameterized; a scratch BANK=2
  instance assembles to the identical 59 bytes except that immediate
  (host-verified).
- `src/trampoline/multibank_dispatcher.s` -- the `$3F` instance: `FAR_BANK = 1`
  + `.include`, plus the instance's own contract header. Emits byte-identical
  output to the pre-lane-B PoC (whole-ROM `cmp` clean).

Contract (each point host-checked, see §4):

- MPR6 save/switch/restore guaranteed (`tma6`/`pha` ... `tam6` ... restore
  from stack); MPR7 never touched (no `tam7`/`tma7`; operand must be `#$40`).
- MPR1 = work RAM (`$F8`) stays a caller precondition; every stack access
  assumes a RAM stack page.
- A/X/Y/P transparency is per-API: the dispatcher never writes Y; caller A/X
  are ferried from stack slots; body A/X results are stashed across the MPR6
  restore and reloaded; P via PHP/PLP; leftover saves are DROPPED with
  TSX/INX/TXS, never popped into A/X/Y. Register diversity already covered:
  `$3F` (out A/X, Y kept), `$1E` (out X/Y, A kept), `$21` (out A, X/Y kept)
  all pass through this shape untouched.
- No WRAM scratch: stack page only (`$20FE` never referenced; no
  `sta`/`stx`/`sty` in the decoded body).
- Two return paths distinguished: (1) body -> dispatcher via the
  dispatcher-stacked logical bank0 address (valid while MPR6 still selects
  the body bank); (2) dispatcher -> caller into the CALLER's window (a
  `$C000-$DFFF` caller stacks an address in that window, not a bank0
  address) after MPR6 is restored. The old blanket "return address is a
  logical bank0 address" claim is removed everywhere (PR #1042).
- Per-API stack bounds: the shared body costs a fixed net 6 bytes before the
  body runs (4 saves + 1 balanced transient push + 2-byte JSR), so
  `dispatcher_entry_min - 6 == body_entry_min` is re-proved per slot from
  linked bytes against the `STACK_BOUNDS` table (`$3F`: `$0B`/`$05`). Slots
  without a table row fail closed -- the PoC `$0D`/`$0B`/`$05` levels are
  never inherited blindly.
- T-flag/IRQ scope: SEI masks only the MPR6 switch window; final PLP
  restores caller P (incl. I). Verified domain T=0, I=1; no block-transfer
  instructions; T=1 entry and IRQ reentrancy across the switch window stay
  UNVERIFIED (tracked in #1024).

## 3. Sharing capacity effect (task step 3)

Bank0 headroom was 24 B at this lane's base; it is 116 B at `2fd33194` after the MA_SQRT `$44` diet (#1160). The relative deltas below are unchanged by that diet. A migrated slot frees its single-bank body and pays
the dispatcher, so net bank0 delta = dispatcher cost - body size:

| Candidate body (lane E sizes) | Inline (59 B) net | Shared-tail (27 B prefix) net |
|------|------|------|
| `$2C` EX_IRQON 44 B | **+15 B** (fits: 24-15 = 9 B left) | -17 B + amortized tail |
| `$34` EX_DMAMOD 40 B | **+19 B** (fits: 5 B left) | -13 B + amortized tail |
| `$47` MA_ATNI 60 B | **-1 B** (bank0 shrinks) | -33 B + amortized tail |
| `$50` MA_DIV8U 69 B | **-10 B** (bank0 shrinks) | -42 B + amortized tail |

The evaluated shared-tail alternative (per-slot 27 B prefix + one shared 35 B
restore/return tail, ~62 B at N=1) was REJECTED: at N=1 it is 3 B worse than
the PoC-proven inline 59 B, it adds cross-slot JMP coupling the verifier
would have to re-prove per slot, and its only win appears at N>=2 -- which no
approved migration needs yet. Verdict: source-shared / byte-inline (this
lane) is the size- and safety-optimal point today; revisit the tail only when
a second migrated slot is approved and measured.

## 4. Tests

- New `tests/host/test_wave4_laneB_dispatcher.py` (13 tests): PoC blob/size
  pins, BANK=2 shape invariance, per-API bound re-proof from linked bytes,
  unknown-slot fail-closed, instruction allowlist (incl. `tam`/`tma #$40`
  only, exactly 1 JSR/1 TMA/2 TAM/1 SEI/1 PLP), no fixed-RAM stores,
  contract-language pins (two return paths, no blanket claims, PoC-scoped
  bounds, T/IRQ/MPR scope).
- Updated `tests/host/test_1021_multibank_poc.py` (source scans now cover the
  instance file + shared body) and
  `tests/host/test_multibank_provenance_1025.py` (new required input
  `src/trampoline/far_call.inc` in `REQUIRED_MULTIBANK_INPUTS` +
  `multibank_inputs()`; the `.include` edge is additionally covered by
  ca65 `--create-dep` include keys).
- Full-ROM byte-identity: pre/post-refactor experimental ROMs are identical
  (`cmp` clean), so the normal-DEV and multibank gates keep their meaning.

## 5. Blockers / non-goals

- No new slot migrated here (single `$3F` instance linked); promotion of any
  dispatcher-based call to normal DEV still requires its own sub-issue proof.
- Production (non-experimental) far-call path, linker/ledger/verifier
  generalization to N slots, and per-bank budget rules remain #1020 Wave4
  follow-ups (lane A dependency); `verify_multibank` is still `$3F`-scoped.
- T=1 entry and IRQ reentrancy across the switch window stay UNVERIFIED
  (#1024); real-core (Geargrafx) proof of the refactored bytes is owed by the
  Wave4 integration lane, not claimed here.
