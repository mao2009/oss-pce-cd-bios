# Lane D: $50 MA_DIV8U vs MA_CBASIS conflict lineage (Issue #90)

Status: **BLOCKED_ABI maintained.** No implementation, no slot override, no genuine
execution. This document records what independent sources confirm versus what is
UNKNOWN, plus the unblock conditions (解除条件).

## Lineage table

| Source | Claim on slot $50 | Kind | Confidence |
| --- | --- | --- | --- |
| Zeograd System Card notes | `MA_CBASIS` (base/radix conversion) | reverse-engineered HLE notes | name only; not entry proof |
| Stum 2025 System Card offsets | `MA_DIV8U` (8-bit division) | unofficial labels, revision-specific | name only; not entry proof |
| Hugo `bios.c` (mckayemu/hugo @64ed226d) | selector define + debug name only, no `handle_bios()` body | HLE emulator source | name only; not entry proof |
| `spec/api_contracts.json` slot 80 | candidate `MA_DIV8U / MA_CBASIS`, entry `$E0F0` | project ledger | HYPOTHESIS, no mapping sources |
| `spec/dev_implementations.json` id 80 | state `NOT_READY`, impl `null` | project ledger | UNKNOWN ABI |
| `docs/api-inventory.md` | conflict noted; block implementation until resolved | project doc | freeze |

## Confirmed vs UNKNOWN matrix

Confirmed (independent, non-genuine):
- The two published names collide on slot `$50` across sources/generations (Zeograd vs Stum).
- Hugo `bios.c` provides only a selector-name label, no behavioral body.
- System Card generation matters: Stum labels are revision-specific and unofficial; `$4A` is generation-dependent, so `$50` may also be generation-dependent.
- Project freeze is justified: `release_eligible=false`, reference JSR gate closed, no executable callee.

UNKNOWN (not confirmed by any source):
- Which name applies to System Card 3.0 (target generation).
- Function semantics: division vs radix conversion vs neither.
- Register placement, flags, MPR/stack/RAM/IRQ/error behavior.
- Executable entry proof for either name.
- Whether `$E0F0` is the true entry.
- Genuine ABI of either candidate.

## PR #1012 (agent/90-div8u-dev) inspection

- Intent: implement `MA_DIV8U` as a DEV-only project contract (slot `$50`), explicitly out of scope for `MA_CBASIS`.
- Conflict files: `docs/90-ma-div8u-contract.md`, `src/overrides/slot_50.s`, `tests/host/test_090_ma_div8u_dev.py`, plus 19-count pin package repins.
- Assessment: implements one side of an unresolved name conflict as a project-owned routine. Does NOT reconcile the conflict and does not provide genuine evidence. Adopting it would lift the freeze without independent evidence (forbidden). Therefore: **not merged here**; $50 stays BLOCKED_ABI.

## Synthetic fixture / contract-verification base

- `tools/ma_div8u_hypothesis_model.py` — HYPOTHESIS-only host model + edge pairs.
- `tests/fixtures/ma-div8u-edge-hypothesis.json` — synthetic edge/zero/div0 cases under the hypothesis.
- `tests/host/test_90_ma_div8u_blocked_abi.py` — asserts freeze + hypothesis status.

All div edge/zero/div0 semantics are HYPOTHESIS, never VERIFIED.

## Residual BLOCKED_ABI + 解除条件 (unblock conditions)

Remain BLOCKED_ABI until ALL of:
1. License-clean, genuine System Card 3.0 observation identifies the function behind slot `$50` (name + behavior) with executable callee evidence.
2. Generation difference resolved (which System Card revision each name applies to).
3. Full ABI contract (arguments, returns, clobbered, preserved, stack, MPR, RAM, flags, IRQ, errors, sync) observed, not inferred.
4. Reference JSR gate approved by human review; `release_eligible` remains false until then.
5. Independent re-review of any proposed implementation PR.

No slot override may be added and no freeze lifted before these conditions are met.
