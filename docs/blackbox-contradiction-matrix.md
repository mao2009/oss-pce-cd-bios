# Blackbox Contradiction / Identity Matrix (#1066)

> **Status**: Working evidence matrix (repo-evidence + partial scout chunk harvest). Not a contract lock, not a per-slot completion claim.
> **Evidence boundary**: No ROM/BIOS disassembly, no commercial media, no callee execution. No ROM/BIOS bytes.
> **Caveat**: External-research chunk harvest is partial and not a complete per-slot external-source review. ADPCM slots $10-$13 (hex, decimal 16-19) external web fetch incomplete in Wave 2 chunk harvest timeout (repo-evidence fallback only); ADPCM slots $14-$17 (hex, decimal 20-23) had a separate chunk. PR #1071 records grouped repo-evidence consolidation for ADPCM $10-$17 and notes CD/MATH external web fetch incomplete. Do not report external coverage as a single unqualified slot count without traceable per-slot mapping. Third-party provenance remains PENDING where noted.

## Primary contradictions / identity ambiguities

| Slot(s) | Candidate name(s) | Conflict | Source kinds | Locator / evidence | Confidence | Status | Unknowns / required action |
|---|---|---|---|---|---|---|---|
| $0A | CD_SUBQ / CD_SUBA | HuCC/repo candidate `CD_SUBQ` vs Hugo HLE selector `CD_SUBA` (naming only) | CALLER_SOURCE vs HLE_SOURCE | `spec/api_contracts.json` slot 10 name_observations; `docs/api-inventory.md` $0A; lane report (session-local, not archived) | HYPOTHESIS | UNRESOLVED | Do not merge semantics. Resolve name/behavior with public docs and, later, approved observation. |
| $0C | CD_CONTNTS / CD_CONTENTS | HuCC/repo `CD_CONTNTS` vs Hugo HLE `CD_CONTENTS` | CALLER_SOURCE vs HLE_SOURCE | spec/api_contracts slot 12; docs/api-inventory $0C; lane report (session-local, not archived) | HYPOTHESIS | UNRESOLVED | Naming-only; ABI/behavior UNKNOWN. |
| $0D | CD_SUBRQ / CD_SUBRD | Zeograd uses `CD_SUBRQ`; Stum/HuC/repo candidate uses `CD_SUBRD`; Hugo selector name differs by source record | PUBLIC_DOC/SECONDARY vs CALLER/HLE | `spec/api_contracts.json` slot 13 (`contract.name_observations`); `docs/api-inventory.md` $0D; Wave 2 chunk harvest (session-local artifact, not archived) | HYPOTHESIS, conflicting | UNRESOLVED (high risk) | Dedicated evidence before any case. Do not assume identical semantics. |
| $42/$43 | MA_DIV16S / MA_DIV16U | HuCC name vs Hugo selector swap (opposite signedness naming) | CALLER_SOURCE vs HLE_SOURCE | spec/api_contracts slots 66,67; docs/api-inventory $42/$43; lane report (session-local, not archived) | HYPOTHESIS, material conflict | BLOCKED_DESIGN | Signedness, operands, quotient/remainder, div0 behavior UNKNOWN. |
| $4A | KEY_BIOS / EX_MEMOPEN | Name/behavior ambiguity; generation-dependent secondary descriptions | CALLER/HLE/SECONDARY, REPO_RESEARCH | spec/api_contracts slot 74; docs/84-4a-contract.md; lane report (session-local, not archived) | HYPOTHESIS | UNRESOLVED (P0 context) | Genuine ABI UNKNOWN; generation/identity must be isolated. |
| $4B | PSG_DRIVER / PSG_DRIVE | HuCC `PSG_DRIVER` vs Hugo `PSG_DRIVE` | CALLER vs HLE | spec/api_contracts slot 75; lane report (session-local, not archived) | HYPOTHESIS | UNRESOLVED | ABI UNKNOWN. |
| $4C | EX_COLORCMD / EX_COLORC | HuCC `EX_COLORCMD` vs Hugo `EX_COLORC` | CALLER vs HLE | spec/api_contracts slot 76; lane report (session-local, not archived) | HYPOTHESIS | UNRESOLVED | Side effects/ABI UNKNOWN. |
| $4D | AD_STREAM_START (provisional) | Unofficial/provisional name; empty mapping/name observations/sources in contract record | REPO_LEDGER gap | spec/api_contracts slot 77; lane report (session-local, not archived) | UNKNOWN/LOW | UNRESOLVED | Exclude from early safe-observation set until identity confirmed. |
| $4E | AD_STREAM_POLL (provisional) | Unofficial/provisional name; empty mapping/name observations/sources in contract record | REPO_LEDGER gap | spec/api_contracts slot 78; lane report (session-local, not archived) | UNKNOWN/LOW | UNRESOLVED | Exclude from early safe-observation set until identity confirmed. |
| $50 | MA_DIV8U / MA_CBASIS | Zeograd/Stum/public naming conflict | PUBLIC_DOC/SECONDARY conflict | spec/api_contracts slot 80; docs/api-inventory $50; lane report (session-local, not archived) | UNKNOWN/LOW | BLOCKED_DESIGN | Do not implement/test as resolved. Determine function/ABI first. |
| $2A-$33 family | EX_IRQOFF/CR/DSPOFF shadow semantics | `$20F3/$20F7` shadow/register-update conflicts in repo research; DEV-only behavior not genuine ABI | REPO_RESEARCH/DEV_IMPL | video lane reports (session-local, not archived), docs/55-ex-irqoff-contract.md etc. | HYPOTHESIS | UNRESOLVED (high risk) | Treat VDC/IRQ shadow behavior as UNKNOWN for pure BIOS observation. |

## Cross-cutting rules

- **No promotion**: contradictions/unknowns do not justify guessing ABI. Genuine ABI remains UNVERIFIED.
- **Public-source provenance**: Zeograd/Stum/Hugo/HuCC citations are useful but provenance/audit may be PENDING; record locator and confidence.
- **Test design gating**: slots marked BLOCKED_DESIGN/UNRESOLVED(high risk) must not be used for M1-M2 first-pass contract-lock claims.
- **ADPCM $10-$13 (hex, decimal 16-19) gap**: external public fetch incomplete in Wave 2 chunk harvest (timeout); repo-evidence fallback only (all contract fields UNKNOWN in `spec/api_contracts.json` slots 16-19). Do not conflate with ADPCM $14-$17 or treat #1071 grouped repo-evidence as complete external-source review.

## Next updates

- Add per-slot row-level citations (URL/commit/locator) after chunk artifact consolidation.
- Split into "name conflict", "ABI contract conflict", "generation/version conflict" columns when evidence matures.
- Link resolved contradictions to case design IDs only after evidence review.
