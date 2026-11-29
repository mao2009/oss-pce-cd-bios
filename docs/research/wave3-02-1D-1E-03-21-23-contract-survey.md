# Agent F: API $02/$1D/$1E/$03/$21/$23 契約調査 (read-only survey)

- Date (UTC): 2026-11-29
- CWD: <worktree>
- Scope: Issues #11 ($02), #39 ($1D), #40 ($1E), #12 ($03), #43 ($21), #45 ($23). Read-only; NO repo writes, no commits, no code changes. Notes only here in <private-dir-F>/.
- Method: `gh issue view` (11/39/12/40/43/45/84 bodies+state), `docs/api-inventory.md`, `docs/cd-base-contract.md`, `docs/cd-read-contract.md`, `docs/38-bm-delete-contract.md` (§R05/BM_FILES対照), `spec/api_slots.json`, `spec/api_contracts.json`, `spec/dev_implementations.json`, `src/overrides/slot_1E.s|slot_21.s|slot_23.s`, `src/cd_base_*.s`, `src/cd_read_*.s`, `docs/blackbox-priorities-81.md` ($02/$03/$1D/$1E/$21/$23 rows), `docs/evidence/dev-callable-1e.md`, `docs/84-4a-contract.md` §A/B (boundary only), Agent E shared note `<private-dir-E>/agent-E-4A-contract-survey.md` (coordination, no duplication).
- No new genuine measurements taken in this survey; all genuine-UNKNOWN items stay UNKNOWN. No `./rom/` access.

## 0. Global gates (apply to all six APIs)

- Reference ABI VERIFIED 0/81, reference JSR permitted 0/81, owner-approved DEV_CALLABLE 0 (per `docs/api-inventory.md` header + `spec/dev_implementations.json` `release_eligible:false`). Unchanged by this survey.
- Genuine callee observation for all six slots: UNOBSERVED within the cited watch scope (per Agent E note F10 as revised; restated, not re-measured). This survey claims no wider full-range TABLE ZERO beyond the cited scope.
- Per-API separated results below; NEVER bundled into one PR (1 API = 1 PR rule per blackbox-parallel-tasks §E). Ungrounded APIs are NOT judged implementable.

## 1. Per-API grounded-vs-UNKNOWN table

### $02 CD_BASE (Issue #11, P0/CD, OPEN/tracking) — parent Epic, spec=HYPOTHESIS

| # | Item | Status | Grounds |
|---|------|--------|---------|
| $02-F1 | Slot `$02` = entry `$E006`, name CD_BASE | DOCUMENTED mapping+name only | HuCC `pcengine.inc` L468-552 (caller-side equates, BSL-1.0 PENDING, REFERENCE_ONLY); `docs/cd-base-contract.md` §1; `spec/api_contracts.json` slot 2 `mapping_status:HYPOTHESIS`. Hu-Go! HLE selector demoted HYPOTHESIS→UNKNOWN (#573; HLE never proves BIOS). |
| $02-F2 | Calling contract: A/X/Y/P in, `$20F8-$20FF` work-RAM, MPR, stack, returns, errors, timing, persistence | UNKNOWN genuine, all rows | `docs/cd-base-contract.md` §2: every callee row UNKNOWN (args, LBA/MSF/track-origin basis, range, returns, no-media/out-of-range errors, work-RAM writes, MPR, IRQ, sync/async, reset persistence). 24-bit `_cl:_ch:_dl` at `$20FC-$20FE` is a CD_READ-side HYPOTHESIS, not a CD_BASE fact. |
| $02-F3 | Genuine callee observation | Genuine: UNOBSERVED, 0 events (BLOCKED) | Issue #11 comment 2026-11-08: pure-System-Card `$02` callee observation 0件 BLOCKED (#173 pre-write block + entry/entry-boundary + #228 gate). Child #138 (synthetic probe) done but "CD_BASE実ABIは未検証"; #146 done, "実callee観測0件". Open children #186 (LBA/INDEX01 coordinates, observation-ready, unmeasured), #187 (returns/MPR/RAM/reset-hold, unmeasured), #147 (implementation, not started). Parent #11 stays OPEN. |
| $02-F4 | Existing experimental bodies | EXIST, DEV_EXPERIMENTAL, synthetic-only | `src/cd_base_proto.s` (CD_BASE_PROTO_V1), `src/cd_base_2base.s` (CD_BASE_2BASE_V1, 2-base recbase0/1, JSR $E006 tail-jump). Headers: NOT genuine ABI, NOT release eligible, never linked into normal/production BIOS. Commercial FIRST-mode helper `src/cd_read_commercial.s` builds on 2-base state — experimental only. |
| $02-F5 | Compat boot-path relation | Compat-structural OBSERVED (sanitized) | priorities-81 + baseline §§3/9: anonymous-media `$02` halt (1/3), and a CUE-indexed post-`$4A` experimental continuation chain per published #802 §2 (SIMULATED class only). Kept separate; CUE-index to media-symbol correspondence is not recorded here. #802 tracks `$02/$03/$33` real-measurement as follow-up (OPEN). |

### $03 CD_READ (Issue #12, P0/CD, OPEN/tracking) — parent Epic, spec=HYPOTHESIS

| # | Item | Status | Grounds |
|---|------|--------|---------|
| $03-F1 | Slot `$03` = entry `$E009`, name CD_READ | DOCUMENTED mapping+name only | HuCC `pcengine.inc` L468-552 + `hucc-systemcard.asm` L283-459 + `core-kernel.asm` L486-552 (caller side, PENDING REFERENCE_ONLY); `docs/cd-read-contract.md` §T-entry HYPOTHESIS; `spec/api_contracts.json` slot 3 `mapping_status:HYPOTHESIS`. |
| $03-F2 | Caller-prepared triple/mode/dest hypothesis | HYPOTHESIS (caller side only) | `docs/cd-read-contract.md`: HuCC callers prepare sector triple `_cl:_ch:_dl`, dest `_bx`, mode `_dh` (mode 0: local bytes `_ax`; mode 3: bank `_bl`+count `_al`; $FE/$FF: VRAM). Callee acceptance/validation unmeasured; effective trust BLOCKED without evidence bundle. |
| $03-F3 | Callee ABI (returns, errors, clobbered, timing, MPR, IRQ) | UNKNOWN genuine | `spec/api_contracts.json` slot 3: arguments/returns/clobbered HYPOTHESIS-from-caller at best; Issue #12 Required-work rows 2-4 unexecuted for genuine callee. |
| $03-F4 | Genuine callee observation | Genuine: UNOBSERVED, 0 events (BLOCKED) | Children #188 (1-mode dest/count genuine reference, OPEN), #189 (no-media/out-of-range genuine, OPEN), #190 (1-sector RAM routine slot-unconnected, OPEN), #149 (slot-$03 wiring, OPEN) — none executed. #139 (contract ledger/SCSI transport model) merged but "実BIOS calleeは未実装". priorities-81: FIRST configured but never called 3/3; genuine 0/3. |
| $03-F5 | Existing experimental/diagnostic bodies | EXIST, DEV/diagnostic only | `src/cd_read_probe.s` (dev diagnostic, NOT $03 ABI), `src/cd_read_link.s` (CD_READ_LINK_V1), `src/cd_read_commercial.s` (FIRST-mode helper V1), `src/cd_load_exec_probe.s`. Headers: NOT production BIOS, NOT approved ABI. T1-T4 effective BLOCKED (no bundle in repo). |

### $1D BM_FILES (Issue #39, P1/BURAM, OPEN/tracking) — spec=HYPOTHESIS, NOT_STARTED, NOT_RUN

| # | Item | Status | Grounds |
|---|------|--------|---------|
| $1D-F1 | Slot `$1D` = entry `$E057`, name BM_FILES | DOCUMENTED mapping+name only | HuCC `pcengine.inc` L499 `bm_files=$00:E057` (S1 in `docs/38-bm-delete-contract.md` §S1, BSL-1.0 PENDING REFERENCE_ONLY); Hugo `bios.c` L65-70 selector label only, NO `case` behavior (same §S7 pattern as BM_DELETE). `spec/api_contracts.json` slot 29: mapping HYPOTHESIS, every behavioral field UNKNOWN. |
| $1D-F2 | Caller-side wrapper/usage | ABSENT (negative evidence) | `docs/38-bm-delete-contract.md` R05 CONFIRMED-by-source: S2 `hucc-systemcard.asm` has NO `_bm_files` wrapper (`grep` no match), unlike BM_DELETE/BM_FREE/BM_FORMAT. So even caller-side IN/OUT is unavailable. |
| $1D-F3 | Enumeration semantics, termination, errors, work-RAM/MPR | UNKNOWN genuine, all rows | No source names `$1D` operands; Issue #39 DoD rows 2-4 unexecuted. Zeograd gives BM_FILES a bare heading (no IN/OUT) per `docs/38-bm-delete-blocker-20261127.md` §S-table pattern. |
| $1D-F4 | Compat-structural OBSERVED (stub halt); genuine callee UNOBSERVED | Compat: anonymous media-A `$1E→$1D` stub halt per published baseline §§3/9 (cold/warm match; `$1E` DEV-override resumption is project-defined, never genuine; `$02/$33/$03` not called per baseline §9). Genuine: no `$1D` callee execution observed (genuine 0/3). Direct first-stop cause is a compat-structural fact, not execution evidence. CUE-index to media-symbol correspondence is not recorded here. |
| $1D-F5 | Existing implementation | NONE in `src/` (no `bm_files` body; BURAM bodies present only for `$18-$1C` neighbors/diagnostics + `tools/buram_free_judge.py` PROJECT-INVENTED model) | `grep -il BM_ src/` hits only `ex_satclr/scrdma/dotmod/cr_family` (unrelated) + overrides; no slot-$1D source. |

### $1E EX_GETVER (Issue #40, P0/EX, OPEN/tracking) — spec=HYPOTHESIS, NOT_STARTED genuine

| # | Item | Status | Grounds |
|---|------|--------|---------|
| $1E-F1 | Slot `$1E` = entry `$E05A`, name EX_GETVER | DOCUMENTED mapping+name only | HuCC `pcengine.inc` + Hugo selector (same pattern as above, both REFERENCE_ONLY); `spec/api_contracts.json` slot 30 mapping HYPOTHESIS. Version value 3.0: PROJECT-DEFINED, not genuine. |
| $1E-F2 | Caller-side shape (no explicit API args) | HYPOTHESIS-from-caller | `spec/api_contracts.json` slot 30: "HuCC `cd_getver(void)` supplies no explicit API arguments; system trampoline supplies Y as entry low byte. This does not establish unused registers in the BIOS." |
| $1E-F3 | Genuine returns (X/Y/A? flags? other-version compat?) | UNKNOWN genuine | No source defines genuine outputs; 3.0-vs-others compat unmeasured. Issue #40 DoD unexecuted for genuine side. |
| $1E-F4 | Existing DEV body + real-core evidence | EXISTS, DEV_EXPERIMENTAL, strongest in this set — but NOT genuine | `src/overrides/slot_1E.s` 5 bytes `a2 03 a0 00 60` (LDX #3; LDY #0; RTS; A preserved). `docs/evidence/dev-callable-1e.md` E1-E18: CI PASS (host table/identity/tamper), pinned-Geargrafx 96-case multi-input (8 A × 2 C × 2 X/Y × 3 SP, cold+warm) PASS for the DEV contract. `spec/dev_implementations.json` slot 30 approval still null (owner-only). #173 gate: genuine-`$1E` JSR force-gate stays BLOCKED. |
| $1E-F5 | Compat boot-path role | Compat-structural OBSERVED; genuine UNOBSERVED (0/3) | priorities-81: `$1E` IMPL(DEV); DEV-override resumption (project-defined, never genuine). Prefixes per published records kept separate: CUE-indexed `$1E→$4A` (per S7/#802) and anonymous-media `$1E→$1D` / `$1E→$4A` chains (per baseline §§3/9). CUE-index to media-symbol correspondence is not recorded here. |

### $21 EX_JOYSNS (Issue #43, P2/EX, OPEN/tracking) — spec=HYPOTHESIS, NOT_STARTED genuine

| # | Item | Status | Grounds |
|---|------|--------|---------|
| $21-F1 | Slot `$21` = entry `$E063`, name EX_JOYSNS | DOCUMENTED mapping+name only | HuCC `pcengine.inc` L468-552 + Hugo selector, REFERENCE_ONLY; `spec/api_contracts.json` slot 33 mapping HYPOTHESIS, all behavioral fields UNKNOWN. |
| $21-F2 | Genuine contract (inputs/outputs, work-RAM, multi-pad, trigger/delta, timing, flags) | UNKNOWN genuine | Issue #43 DoD unexecuted; no dedicated `docs/` contract file (only `47-ex-scrmod-contract.md` neighbor refs). |
| $21-F3 | Existing DEV body + evidence | EXISTS, DEV_EXPERIMENTAL only | `src/overrides/slot_21.s`: real `$1000` pad-1 I/O (SEL=1 dir / SEL=0 btn), A=(dir<<4)\|btn active-low, X/Y/MPR0 preserved, IRQ-masked window, no VDC/work-RAM writes, DEV-defined N/Z-from-result. Host model `tests/host/test_api_joysns_dev.py` (MODEL-ONLY, not ABI); real-core `tests/integration/geargrafx_dev_joysns.py`. release_eligible=false. |
| $21-F4 | Compat observation | Compat-structural OBSERVED only; genuine UNOBSERVED (0/3) | Position in a CUE-indexed chain per published records (38-bm-delete-contract §1: "因果の証明ではない"); PUBLIC-IPL synthetic coexistence (priorities-81). CUE-index to media-symbol correspondence is not recorded here. |

### $23 EX_SCRSIZ (Issue #45, P2/EX, OPEN/tracking) — spec=HYPOTHESIS, NOT_STARTED genuine

| # | Item | Status | Grounds |
|---|------|--------|---------|
| $23-F1 | Slot `$23` = entry `$E069`, name EX_SCRSIZ | DOCUMENTED mapping+name only | HuCC `pcengine.inc` + Hugo selector, REFERENCE_ONLY; `spec/api_contracts.json` slot 35 mapping HYPOTHESIS, all behavioral fields UNKNOWN. |
| $23-F2 | Genuine contract (inputs, VDC params, side effects, timing) | UNKNOWN genuine | Issue #45 DoD unexecuted; no dedicated `docs/` contract file for `$23` (only neighbor EX-family docs). |
| $23-F3 | Existing DEV body + evidence | EXISTS, DEV_EXPERIMENTAL only | `src/overrides/slot_23.s`: programs VDC MWR reg `$09` low byte from A via MPR0=`$FF` window (mask `$00FF`), AR left at `$09`, A/X/Y/MPR0 preserved, IRQ-masked, no work-RAM writes. Host `tests/host/test_api_scrsiz_dev.py` (MODEL-ONLY); real-core `tests/integration/geargrafx_dev_scrsiz.py`. release_eligible=false. |
| $23-F4 | Compat observation | Compat-structural OBSERVED only (SIMULATED class); genuine UNOBSERVED (0/3) | Post-`$4A` continuation per published #802 §2 / S8 class (SIMULATED/preservation `$4A` return only; no branch values repeated here). |

## 2. Agent E coordination ($1E/$4A boundary, no duplication)

- Agent E owns `$4A` (Issue #84); this survey does NOT re-investigate `$4A` behavior. Shared boundary facts used here (all from Agent E note + `docs/84-4a-contract.md`, restated not re-derived):
  - Observed `$4A` entry prefixes per published S7/#802 (CUE-indexed structural call-state only; no memory/sector/content data): `$02→$33→$4A` and `$1E→$4A`. Anonymous-media chains per published baseline §§3/9 are recorded separately. CUE-index to media-symbol correspondence is local-only per baseline §2 and is NOT recorded here.
  - S8 return-Carry sensitivity is SIMULATED-class (local-only throwaway diagnostics, never genuine; no run counts, shapes, or branch values repeated here) — constrains experimental-service compatibility only, decides nothing genuine.
  - `$4A` genuine contract UNKNOWN/BLOCKED; default 2base `$4A` = unconnected stub halt; `cd_4a=experimental` preservation-only resumption (NOT genuine). This survey's `$02/$1D/$1E/$21/$23` rows that cite post-`$4A` chains inherit that qualification.
- No conflicting edits: this task made zero repo writes, so no merge conflict with E possible. Future `$1E`-genuine work must coordinate with #173 gate + #228 gate (same blockers E cites for `$4A` commercial observation).

## 3. Safe scope (per-API, no bundling, no guessing)

1. `$02`: contract research only via children #186 (coordinate candidates, 1 condition at a time) → #187 (returns/MPR/RAM/reset-hold) → #147 (implementation on VERIFIED ABI only). Genuine JSR stays BLOCKED until #173 allowlist + #228 gate. No PR may claim CD_BASE ABI from proto/2base matching formulas.
2. `$03`: contract research only via #148 → #188 (one transfer mode + count boundary) → #189 (no-media/out-of-range) → #190 (slot-unconnected routine) → #149 (slot wiring). #190 must not be re-implemented inside #149. Genuine JSR BLOCKED (same gates).
3. `$1D`: caller-side ledger first (mirror `docs/38-bm-delete-contract.md` / `docs/305-bm-free-contract.md` pattern: HuCC `pcengine.inc` L499 + wrapper-absence R05-class fact + Hugo no-`case` fact), then synthetic enumeration oracle (mock-only, in-memory, no real BRAM), then — only after gates — opt-in genuine observation. Destructive-adjacent caution: enumeration reads directory state; treat as read-only probe, never format/delete path.
4. `$1E`: DEV body exists and is the most evidenced in this set, but genuine value/flags/version-compat remain UNKNOWN. Any genuine-`$1E` observation needs #173 slot-1e JSR gate + provenance review (#8); until then, DEV X=3/Y=0 must never be presented as the System Card 3.0 value.
5. `$21`/`$23`: DEV bodies exist (real I/O: `$1000` joypad / VDC MWR) with host+real-core DEV-contract tests, but genuine ABIs UNKNOWN. Safe scope is DEV-contract documentation + synthetic coexistence only; no genuine-ABI promotion, no multi-pad/timing claims, no VDC-parameter generalization.
6. Cross-cutting: 1 API = 1 PR, ~3 files / 200-250 lines each (per #11/#12 child discipline); `release_eligible=false`, VERIFIED 0/81, JSR 0/81 unchanged; `./rom/` untouched; no proprietary bytes in notes.

## 4. Acceptance criteria (for THIS survey deliverable)

- [x] Per-API table separates DOCUMENTED (mapping+name, caller-side) / compat-structural OBSERVED / synthetic OBSERVED (SIMULATED, class-labeled) / HYPOTHESIS / UNKNOWN (genuine callee) with per-row grounds; $1D-F4 reclassified as compat-structural with genuine-unobserved noted separately; no genuine-unknown item marked implementable.
- [x] Existing impl/tests/public-specs checked first and cited per API (§1 F-rows + §5); no duplication of Agent E's `$4A` work (§2 boundary only; CUE-to-media correspondence not recorded).
- [x] Safe scope per API stated without forced bundling (§3); ungrounded APIs explicitly NOT judged implementable.
- [x] No repo writes, no commits, no new Issues (reuse #11/#12/#39/#40/#43/#45 + children); survey delivered as PR docs.
- [x] Wall time recorded (§6).

## 5. Sources consulted

- `gh issue view` 11 (body+comment, CD_BASE Epic + children #138/#146/#147/#186/#187), 39 (body+comment PR#893 §9/§10), 12 (body, CD_READ Epic + children #139/#148/#188/#189/#190/#149), 40, 43, 45, 84 (boundary).
- `docs/api-inventory.md` (candidate rows $02/$03/$1D/$1E/$21/$23 + Known-conflicts: $4A/$4C/$4D/$4E/$50/$42-$43 — none of the six rows is conflict-listed).
- `docs/cd-base-contract.md` (§1-§2), `docs/cd-read-contract.md` (entry/mode hypothesis, BLOCKED effective), `docs/38-bm-delete-contract.md` (S1/S2/S7/R05 `$1D`-absence fact, CUE-indexed chain), `docs/38-bm-delete-blocker-20261127.md` (Zeograd bare-heading pattern), `docs/305-bm-free-contract.md` (caller-ledger pattern).
- `spec/api_slots.json` (ids 2/3/29/30/33/35), `spec/api_contracts.json` (slots 2/3/29/30/33/35), `spec/dev_implementations.json` (all NOT_READY/UNKNOWN, approval null).
- `src/overrides/slot_1E.s`, `slot_21.s`, `slot_23.s`, `slot_22.s` (neighbor reference); `src/cd_base_proto.s`, `src/cd_base_2base.s`, `src/cd_read_probe.s`, `src/cd_read_link.s`, `src/cd_read_commercial.s`, `src/ipl_loader_g5_glue.s`.
- `docs/blackbox-priorities-81.md` ($02/$03/$1D/$1E/$21/$23 rows), `docs/evidence/dev-callable-1e.md` (E1-E18), `docs/84-4a-contract.md` (§A S1-S8, §B, §D), Agent E shared note.
- `tests/host/test_api_joysns_dev.py`, `tests/host/test_api_scrsiz_dev.py`, `tests/host/test_getver_observation.py` (headers — MODEL-ONLY/SYNTHETIC disclaimers confirmed).

## 6. Wall time

- Survey start: 2026-11-29T11:44:09Z (`date -u` at session start).
- Notes written: 2026-11-29T11:45:01Z (`date -u` at completion).
- Active survey effort: ~1 min wall (11:44:09Z→11:45:01Z; read-only greps + gh + file reads; no builds/tests run — survey-only, existing suites listed not executed). No code changes, no commits.
- B1/B2 amendment (PR #907 review, 2026-11-29T13:13:57Z→13:16Z, ~2 min): doc-only rewording in this file (evidence-class relabels, CUE-to-media mapping removal, register/branch-value summarization, checklist alignment). No new measurements, no builds/tests run.
