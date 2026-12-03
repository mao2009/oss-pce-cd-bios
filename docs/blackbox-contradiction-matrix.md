# Blackbox Contradiction / Identity Matrix (#1066)

> **Status**: Working evidence matrix (repo-evidence + scout chunk harvest). Not a contract lock.
> **Evidence boundary**: No ROM/BIOS disassembly, no commercial media, no callee execution. No ROM/BIOS bytes.
> **Caveat**: 13/14 external-research chunks completed; ADPCM 10-13 ($10-$13) public web fetch incomplete (scout timeout, repo-evidence fallback only). Third-party provenance remains PENDING where noted.

## Primary contradictions / identity ambiguities

| Slot(s) | Candidate name(s) | Conflict | Source kinds | Locator / evidence | Confidence | Status | Unknowns / required action |
|---|---|---|---|---|---|---|---|
| $0A | CD_SUBQ / CD_SUBA | HuCC/repo candidate `CD_SUBQ` vs Hugo HLE selector `CD_SUBA` (naming only) | CALLER_SOURCE vs HLE_SOURCE | `spec/api_contracts.json` slot 10 name_observations; `docs/api-inventory.md` $0A; Wave 1 scout w1066-cd-08-0b | HYPOTHESIS | UNRESOLVED | Do not merge semantics. Resolve name/behavior with public docs and, later, approved observation. |
| $0C | CD_CONTNTS / CD_CONTENTS | HuCC/repo `CD_CONTNTS` vs Hugo HLE `CD_CONTENTS` | CALLER_SOURCE vs HLE_SOURCE | spec/api_contracts slot 12; docs/api-inventory $0C; w1066-cd-0c-0f | HYPOTHESIS | UNRESOLVED | Naming-only; ABI/behavior UNKNOWN. |
| $0D | CD_SUBRQ / CD_SUBRD | Zeograd uses `CD_SUBRQ`; Stum/HuC/repo candidate uses `CD_SUBRD`; Hugo selector name differs by source record | PUBLIC_DOC/SECONDARY vs CALLER/HLE | spec/api_contracts slot 13; docs/api-inventory $0D; w1066-cd-0c-0f | HYPOTHESIS, conflicting | UNRESOLVED (high risk) | Dedicated evidence before any case. Do not assume identical semantics. |
| $42/$43 | MA_DIV16S / MA_DIV16U | HuCC name vs Hugo selector swap (opposite signedness naming) | CALLER_SOURCE vs HLE_SOURCE | spec/api_contracts slots 66,67; docs/api-inventory $42/$43; w1066-math-3c-43 | HYPOTHESIS, material conflict | BLOCKED_DESIGN | Signedness, operands, quotient/remainder, div0 behavior UNKNOWN. |
| $4A | KEY_BIOS / EX_MEMOPEN | Name/behavior ambiguity; generation-dependent secondary descriptions | CALLER/HLE/SECONDARY, REPO_RESEARCH | spec/api_contracts slot 74; docs/84-4a-contract.md; w1066-psg-48-4e | HYPOTHESIS | UNRESOLVED (P0 context) | Genuine ABI UNKNOWN; generation/identity must be isolated. |
| $4B | PSG_DRIVER / PSG_DRIVE | HuCC `PSG_DRIVER` vs Hugo `PSG_DRIVE` | CALLER vs HLE | spec/api_contracts slot 75; w1066-psg-48-4e | HYPOTHESIS | UNRESOLVED | ABI UNKNOWN. |
| $4C | EX_COLORCMD / EX_COLORC | HuCC `EX_COLORCMD` vs Hugo `EX_COLORC` | CALLER vs HLE | spec/api_contracts slot 76; w1066-psg-48-4e | HYPOTHESIS | UNRESOLVED | Side effects/ABI UNKNOWN. |
| $4D | AD_STREAM_START (provisional) | Unofficial/provisional name; empty mapping/name observations/sources in contract record | REPO_LEDGER gap | spec/api_contracts slot 77; w1066-psg-48-4e | UNKNOWN/LOW | UNRESOLVED | Exclude from early safe-observation set until identity confirmed. |
| $4E | AD_STREAM_POLL (provisional) | Unofficial/provisional name; empty mapping/name observations/sources in contract record | REPO_LEDGER gap | spec/api_contracts slot 78; w1066-psg-48-4e | UNKNOWN/LOW | UNRESOLVED | Exclude from early safe-observation set until identity confirmed. |
| $50 | MA_DIV8U / MA_CBASIS | Zeograd/Stum/public naming conflict | PUBLIC_DOC/SECONDARY conflict | spec/api_contracts slot 80; docs/api-inventory $50; w1066-math-44-50 | UNKNOWN/LOW | BLOCKED_DESIGN | Do not implement/test as resolved. Determine function/ABI first. |
| $2A-$33 family | EX_IRQOFF/CR/DSPOFF shadow semantics | `$20F3/$20F7` shadow/register-update conflicts in repo research; DEV-only behavior not genuine ABI | REPO_RESEARCH/DEV_IMPL | w1066-video-23-2b, w1066-video-2c-33, docs/55-ex-irqoff-contract.md etc. | HYPOTHESIS | UNRESOLVED (high risk) | Treat VDC/IRQ shadow behavior as UNKNOWN for pure BIOS observation. |

## Cross-cutting rules

- **No promotion**: contradictions/unknowns do not justify guessing ABI. Genuine ABI remains UNVERIFIED.
- **Public-source provenance**: Zeograd/Stum/Hugo/HuCC citations are useful but provenance/audit may be PENDING; record locator and confidence.
- **Test design gating**: slots marked BLOCKED_DESIGN/UNRESOLVED(high risk) must not be used for M1-M2 first-pass contract-lock claims.
- **ADPCM 10-13 gap**: $10-$13 external public fetch incomplete; repo-evidence only (all contract fields UNKNOWN).

## Next updates

- Add per-slot row-level citations (URL/commit/locator) after chunk artifact consolidation.
- Split into "name conflict", "ABI contract conflict", "generation/version conflict" columns when evidence matures.
- Link resolved contradictions to case design IDs only after evidence review.
