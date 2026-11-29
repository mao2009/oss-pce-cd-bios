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
| F2 | Calling convention: A/X/Y in, return values, Carry/Zero, errors | Genuine: UNKNOWN; compat entry: OBSERVED (structural, interface only) | Entry snapshots only per published S7 (structural call-state; no memory/sector/content data). This survey repeats no register values and defines no outputs/errors; no source defines outputs/errors |
| F3 | Return-Carry sensitivity | Genuine: UNKNOWN; synthetic constraint: OBSERVED (SIMULATED class, never genuine) | Return-Carry sensitivity constraint per published S8 (local-only throwaway diagnostics, SIMULATED class, never genuine ABI). This survey adds no run counts, shapes, or branch values; details per S8 only |
| F4 | MPR precondition | General discipline: DOCUMENTED; per-slot require/preserve: UNKNOWN; entry state: compat-structural OBSERVED (per published S7, no values repeated here) | S2 general MPR discipline at startup (mapping+discipline only, per S2); entry MPR state per published S7 (structural only). Per-slot require/preserve: UNKNOWN. This survey adds no register values |
| F5 | Stack mechanics | OBSERVED (interface mechanics only) | Table JSR, SP delta 2, stack_check=MATCH, cold/warm identical. Semantics: UNKNOWN |
| F6 | 1.x/2.x KEY_BIOS vs 3.x EX_MEMOPEN functional difference | UNKNOWN (names DOCUMENTED) | S2 shows different body per generation (1.0=$FCCA, 2.0/2.1=$E175, 3.0=$FE92, TG2.0=$E18E, TG3.0=$FEAB); no single behavior assumable; no source describes what any generation does |
| F7 | BIOS work-RAM operands, extended-RAM/bank-switch relation | UNKNOWN (BRAM-service hypothesis NOT ADOPTED: insufficient grounds) | S5 HuCC hucc-systemcard.asm shows no caller-side `JSR $E0DE` use by BRAM helpers (negative observation only; does not prove nonexistence of any function). S2 per-generation bodies differ, warning against one assumed behavior. No affirmative source; hypothesis not adopted for lack of grounds, not proven nonexistent |
| F8 | Success/failure/unsupported codes; repeat/cold-warm post-return | UNKNOWN genuine | Entry-repeat cold==warm OBSERVED for prefix; post-$4A repeat unmeasured; no return-code source |
| F9 | Existing implementation state | EXISTS, DEV_EXPERIMENTAL, opt-in only, preservation-only | src/ex_memopen.s (EX_MEMOPEN_PRESERVE_V1): JSR $E0DE -> save P/A/X/Y, gate MPR1=$F8 (refusal SEC, BLOCKED class), restore, RTS. Default 2-base keeps stub halt; wired via cd_4a="experimental" in tools/build_ipl_loader_g5_2base.py. Synthetic real-core tests: tests/integration/test_g5_memopen_4a.py + tests/host/test_build_g5_4a_host.py + tests/integration/test_ipl_loader_g5_4a_793.py (SIMULATED). release_eligible=false, NOT DEV_CALLABLE, NOT genuine |
| F10 | Genuine callee observations of $4A | Genuine: UNOBSERVED (within cited watch scope; this survey takes no new measurement and claims no wider full-range ZERO beyond the cited scope) | Project gates unchanged: VERIFIED 0/81, reference-JSR permitted 0/81, G5_OBSERVED=false (per api-inventory/spec/status). No new genuine measurement in this survey |
| F11 | Compat boot-path relation | Compat-structural OBSERVED (sanitized, published records only); genuine: UNOBSERVED | CUE-indexed prefixes per published S7/#802: `$02->$33->$4A` stub halt and `$1E->$4A` stub halt (cold/warm match; structural call-state only). Anonymous-media chains per published baseline §§3/9-10 (A: `$1E->$1D`; B: `$02` baseline; C: `$1E->$4A`; residual blockers `$1D` on one medium, `$4A` on two). CUE-index to media-symbol correspondence is local-only per baseline §2 and is NOT recorded here. Post-`$4A` continuation chains: per published #802 §2 / S8 class only (SIMULATED/preservation resumption, never genuine). Default 2base `$4A` = unconnected stub halt; `cd_4a=experimental` = preservation resumption (NOT genuine) |

Hypotheses not adopted (recorded, not implemented — insufficient grounds, not proven nonexistent): H1 BRAM open/check (S5 shows no caller-side use only); H2 SuperSysCard ext-RAM map (no source); H3 fixed-success/bare-RTS as genuine service (no grounds).

## 2. Safely-implementable scope (no guessing)

Per Issue #84 DoD + docs/84-4a-contract.md §D + S-task S-4A acceptance (docs/blackbox-parallel-tasks.md):
1. Keep genuine contract UNKNOWN; document public-grounding vs UNKNOWN split (this file + existing §B table, no new claims).
2. Reuse assessment of existing preservation-only body (src/ex_memopen.s) + commercial applicability conditions (MPR1=$F8 gate, stack-in-RAM, IRQ-masked caller; MPR1!=$F8 BLOCKED) — documentation only, no code change in this task.
3. 1 API = 1 PR rule: do NOT bundle other APIs; any future $4A work goes to #84 only.
4. No guessed success values, no flag fabrication, no genuine-ABI promotion; JSR 0/81 / VERIFIED 0/81 / release_eligible=false / G5_OBSERVED=false unchanged.

## 3. Independent acceptance criteria (for the S-4A survey deliverable)

- [x] Findings table separates DOCUMENTED / compat-structural OBSERVED / synthetic OBSERVED (SIMULATED) / HYPOTHESIS / UNKNOWN with per-row grounds; no genuine-unknown item marked resolved (F7/H1-H3 scoped as not-adopted, not disproven).
- [x] Genuine UNOBSERVED stated within cited watch scope only (no full-range TABLE ZERO extension, no new counts); VERIFIED 0/81 + reference-JSR 0/81 + G5_OBSERVED=false restated unchanged; no new genuine measurement claimed.
- [x] Existing body reuse verdict + applicability conditions documented; default-stub vs opt-in-experimental distinction preserved.
- [x] Compat boot-path relation cited from published sanitized records only (CUE-indexed prefixes and anonymous-media chains kept separate; CUE-to-media correspondence not recorded); no proprietary bytes/paths/hashes; no raw register or branch values added.
- [x] No repo writes, no commits, no new Issue (reuse #84; per blackbox-parallel-tasks §E).

## 4. Wall time

- Survey start ~2026-11-29T11:43:45Z, notes written ~2026-11-29T11:45Z => ~2 min active survey (read-only greps + gh + file reads). No builds/tests run (survey-only; existing synthetic suites listed, not executed).
- B1/B2 amendment (PR #907 review, 2026-11-29T13:13:57Z→13:16Z, ~2 min): doc-only rewording in this file (evidence-class relabels, CUE-to-media mapping removal, register/branch-value summarization, checklist alignment). No new measurements, no builds/tests run.

## 5. Sources consulted (all in-repo or public-record)

- gh issue 84 (body + 1 comment, PR #893 §9/§10 commercial blocker note)
- docs/84-4a-contract.md (S1-S8 ledger, §B 10-item classification, §C rejections, §D scope)
- src/ex_memopen.s (header contract EX_MEMOPEN_PRESERVE_V1)
- docs/api-inventory.md ($4A row), spec/api_slots.json (slot 74), spec/api_contracts.json
- tools/build_ipl_loader_g5_2base.py (cd_4a stub/experimental wiring)
- tests/integration/test_g5_memopen_4a.py, tests/host/test_build_g5_4a_host.py, tests/integration/test_ipl_loader_g5_4a_793.py (headers only)
- docs/g5-commercial-three-media-baseline.md §§2/3/9-10, docs/g5-commercial-reobservation-2026-11-18.md, docs/802-next-candidate-selection.md, docs/blackbox-parallel-tasks.md (S-4A), docs/blackbox-priorities-81.md ($4A row), docs/status.md (0/81 gates)
