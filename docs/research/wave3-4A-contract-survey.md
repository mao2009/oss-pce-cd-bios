# Agent E: API $4A KEY_BIOS / EX_MEMOPEN 契約調査 (read-only survey)

- Date (UTC): 2026-11-29
- CWD: <worktree>
- Scope: Issue #84 only. No duplication (checked `gh issue view 84`, OPEN, kind:api/P2/area:ext/status:tracking).
- Repo writes: NONE (read-only). Notes only here in <private-dir-E>/.
- No new genuine measurements taken in this survey; genuine-unknown items stay UNKNOWN.

## 1. Findings table (grounded vs UNKNOWN)

| # | Item | Status | Grounds |
|---|------|--------|---------|
| F1 | Slot `$4A` = table entry `$E0DE`, names KEY_BIOS / EX_MEMOPEN (generation-dependent) | DOCUMENTED (mapping+names only) | S1 HuCC pcengine.inc (PENDING, REFERENCE_ONLY) + S2 Stum 2025-07-28 + S3 Zeograd pce_bios.html. See docs/84-4a-contract.md §A |
| F2 | Calling convention: A/X/Y in, return values, Carry/Zero, errors | UNKNOWN genuine; entry OBSERVED | Entry snapshots only (S7): CUE[0] `$4A` A=$00 X=$00 Y=$00 P=$07; CUE[1] `$4A` A=$B0 X=$03 Y=$00 P=$07. No source defines outputs/errors |
| F3 | Return-Carry sensitivity | OBSERVED constraint (SIMULATED class, never genuine) | S8 local-only /tmp matrix (12 runs, 6 shapes x 2 CUEs): CUE[0] diverts `$23`->`$05` iff return C=0; A/X/Y forcing changes nothing; CUE[1] insensitive to C/A/X/Y |
| F4 | MPR precondition | DOCUMENTED general + OBSERVED at entry | S2 general discipline (MPR0=$FF, MPR1=$F8, MPR7=$00 at startup); S7 MPR1=$F8 at both $4A entries. Per-slot require/preserve: UNKNOWN |
| F5 | Stack mechanics | OBSERVED (interface mechanics only) | Table JSR, SP delta 2, stack_check=MATCH, cold/warm identical. Semantics: UNKNOWN |
| F6 | 1.x/2.x KEY_BIOS vs 3.x EX_MEMOPEN functional difference | UNKNOWN (names DOCUMENTED) | S2 shows different body per generation (1.0=$FCCA, 2.0/2.1=$E175, 3.0=$FE92, TG2.0=$E18E, TG3.0=$FEAB); no single behavior assumable; no source describes what any generation does |
| F7 | BIOS work-RAM operands, extended-RAM/bank-switch relation | UNKNOWN (BRAM-service hypothesis REJECTED) | S5 HuCC hucc-systemcard.asm: BRAM helpers touch IFU $1803/$1807 + bank $F7 directly, no JSR $E0DE anywhere (negative evidence). S2 per-generation bodies warn vs one assumed behavior |
| F8 | Success/failure/unsupported codes; repeat/cold-warm post-return | UNKNOWN genuine | Entry-repeat cold==warm OBSERVED for prefix; post-$4A repeat unmeasured; no return-code source |
| F9 | Existing implementation state | EXISTS, DEV_EXPERIMENTAL, opt-in only, preservation-only | src/ex_memopen.s (EX_MEMOPEN_PRESERVE_V1): JSR $E0DE -> save P/A/X/Y, gate MPR1=$F8 (refusal SEC, BLOCKED class), restore, RTS. Default 2-base keeps stub halt; wired via cd_4a="experimental" in tools/build_ipl_loader_g5_2base.py. Synthetic real-core tests: tests/integration/test_g5_memopen_4a.py + tests/host/test_build_g5_4a_host.py + tests/integration/test_ipl_loader_g5_4a_793.py (SIMULATED). release_eligible=false, NOT DEV_CALLABLE, NOT genuine |
| F10 | Genuine TABLE observations of $4A | 0/81, TABLE 0 events | Genuine Wave1-2 passive watch: 1536 APICALL records / 29184 transfers, TABLE ($E000-$E0F2 3B-aligned) 0 events; VERIFIED 0/81, JSR permitted 0/81, G5_OBSERVED=false. No new genuine measurement in this survey |
| F11 | Compat boot-path relation | OBSERVED structural (sanitized, published) | CUE[0] PUBLIC IPL $02->$33->$4A stub halt; CUE[1] PUBLIC IPL $1E->$4A stub halt (cold/warm match, $03 FIRST-mode not called in prefix). Baseline: docs/g5-commercial-three-media-baseline.md §3 (A:$1E->$1D / B:$02 / C:$1E->$4A, API_ENTRY_CONFIRMED). ExpF chain CUE[0] $02->$33->$4A->$23->$25->$24->$36->$35->$2C->$2B. $4A is first common blocker 2/3 media (B exp, C normal/exp). Distinguish: default 2base $4A = unconnected stub halt; cd_4a=experimental = preservation resumption (NOT genuine) |

Rejected hypotheses (recorded, not implemented): H1 BRAM open/check (S5 negative evidence); H2 SuperSysCard ext-RAM map (no source); H3 fixed-success/bare-RTS as genuine service (no grounds).

## 2. Safely-implementable scope (no guessing)

Per Issue #84 DoD + docs/84-4a-contract.md §D + S-task S-4A acceptance (docs/blackbox-parallel-tasks.md):
1. Keep genuine contract UNKNOWN; document public-grounding vs UNKNOWN split (this file + existing §B table, no new claims).
2. Reuse assessment of existing preservation-only body (src/ex_memopen.s) + commercial applicability conditions (MPR1=$F8 gate, stack-in-RAM, IRQ-masked caller; MPR1!=$F8 BLOCKED) — documentation only, no code change in this task.
3. 1 API = 1 PR rule: do NOT bundle other APIs; any future $4A work goes to #84 only.
4. No guessed success values, no flag fabrication, no genuine-ABI promotion; JSR 0/81 / VERIFIED 0/81 / release_eligible=false / G5_OBSERVED=false unchanged.

## 3. Independent acceptance criteria (for the S-4A survey deliverable)

- [ ] Findings table separates DOCUMENTED / OBSERVED / UNKNOWN with per-row grounds; no genuine-unknown item marked resolved.
- [ ] TABLE 0/81 + VERIFIED 0/81 + reference-JSR 0/81 restated unchanged; no new genuine measurement claimed.
- [ ] Existing body reuse verdict + applicability conditions documented; default-stub vs opt-in-experimental distinction preserved.
- [ ] Compat boot-path relation ($1E->$4A / $02->$33->$4A, blocker 2/3) cited from published sanitized records only; no proprietory bytes/paths/hashes.
- [ ] No repo writes, no commits, no new Issue (reuse #84; per blackbox-parallel-tasks §E).

## 4. Wall time

- Survey start ~2026-11-29T11:43:45Z, notes written ~2026-11-29T11:45Z => ~2 min active survey (read-only greps + gh + file reads). No builds/tests run (survey-only; existing synthetic suites listed, not executed).

## 5. Sources consulted (all in-repo or public-record)

- gh issue 84 (body + 1 comment, PR #893 §9/§10 commercial blocker note)
- docs/84-4a-contract.md (S1-S8 ledger, §B 10-item classification, §C rejections, §D scope)
- src/ex_memopen.s (header contract EX_MEMOPEN_PRESERVE_V1)
- docs/api-inventory.md ($4A row), spec/api_slots.json (slot 74), spec/api_contracts.json
- tools/build_ipl_loader_g5_2base.py (cd_4a stub/experimental wiring)
- tests/integration/test_g5_memopen_4a.py, tests/host/test_build_g5_4a_host.py, tests/integration/test_ipl_loader_g5_4a_793.py (headers only)
- docs/g5-commercial-three-media-baseline.md §3, docs/g5-commercial-reobservation-2026-11-18.md, docs/802-next-candidate-selection.md, docs/blackbox-parallel-tasks.md (S-4A), docs/blackbox-priorities-81.md ($4A row), docs/genuine-blackbox-wave1-2-20261129.md (TABLE 0/81), docs/status.md (0/81 gates), docs/635-slot02-33-return-experiment.md (NEXT call is JSR $E0DE)
