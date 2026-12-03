# Lane E: G5 subsequent-stop observation conditions for $25 EX_SCRMOD / $1C BM_DELETE

Status: **observation base only.** No genuine ABI resolved. No implementation.
`release_eligible=false`. `G5_OBSERVED=false`. Real-media/commercial observation
remains **BLOCKED_PERMISSION** (owner approval not granted). Synthetic fixtures only.

Scope refs: #47 (EX_SCRMOD), #38 (BM_DELETE), #1019 items 2A/2B, base 233bd189.
This document organizes observation conditions; it does not execute a BIOS or
write BRAM. See docs/47-ex-scrmod-contract.md and docs/38-bm-delete-contract.md
for per-slot contract unknowns.

## 1. Observation entry-state capture set

For every synthetic observation run (cold + warm) the following entry state
MUST be captured at the moment the guest JSRs the table entry ($E06F for
$25, $E054 for $1C):

| # | Field | $25 EX_SCRMOD | $1C BM_DELETE | Notes |
|---|-------|---------------|---------------|-------|
| 1 | A register | both Carry seeds C=0 and C=1 | both Carry seeds | preservation proof |
| 2 | X register | captured | captured | + name pointer probe (read-only) for $1C |
| 3 | Y register | captured | captured | |
| 4 | P (flags) | captured incl. Carry | captured incl. Carry | C_in == C_out for B1 |
| 5 | MPR0 | captured (expect $FF) | captured | project discipline |
| 6 | MPR1 | captured (expect $F8) | captured (expect $F8) | work-RAM mapping |
| 7 | MPR7 | captured (expect $00) | captured | startup discipline |
| 8 | SP | captured | captured | min derived from body depth |
| 9 | VDC AR | captured (guest-set) | n/a (no VDC) | AR_out == AR_in for $25 B1 |
| 10 | cold + warm | both cycles required | both cycles required | must agree |
| 11 | work RAM | snapshot + canary | snapshot + canary | no out-of-scope writes |
| 12 | input state | captured (joypad not touched) | captured | no input side effects |
| 13 | name-pointer probe ($1C) | n/a | read-only: 12-byte name at `_ax` ($F8:20F8); no mutation, no BRAM unlock | never writes BRAM |

## 2. Harness / scaffold requirements

- Synthetic fixtures only (HuCARD-style guest, SEI, MPR0/1=$F8, JSR table entry, halt).
- Normal path: body returns via RTS, marker written, cold==warm.
- Abnormal path: control-flow mutant mis-returns to halt (api_unimplemented / cd_halt_fail).
- Fault injection: drop pop, force CLC/SEC, stack smash, table reroute, buffer corruption.
- Read-only probes: name pointer read for $1C; VDC AR snapshot for $25; no writes.
- Safe-stop: every run must halt within budget; no hang counts as detection.
- Sanitized logging: API order, entry regs, MPR, SP, cold/warm match only.
  No sector contents, audio, firmware bytes, game assets, saves, or absolute paths.

## 3. Observation rows vs genuine ABI

Observation rows (resolvable here, SIMULATED only):
- Entry PC $E06F/$E054 reached through the real table.
- Per-call entry regs, MPR1=$F8, SP delta 2, stack_check MATCH.
- Cold/warm structural agreement.

Genuine ABI (never resolved here):
- Callee input/output semantics, return codes, flags, VDC target, BRAM effects.
- Any promotion to VERIFIED/DEV_CALLABLE/release_eligible.

## 4. Remaining blockers (BLOCKED_PERMISSION)

Permission to run genuine observation on commercial media / real BRAM is NOT granted.
Required to lift:
- Owner approval for any commercial-media structural observation.
- Owner approval for any BRAM read/write probe (currently forbidden; only in-memory mock).
- Pinned NEC manual citations for VDC bit/mask/timing (S5c) before $25 VDC work.
- Independent second source for $1C callee behavior before any implementation.

Until lifted: all $25/$1C work remains synthetic-only, release_eligible=false.
