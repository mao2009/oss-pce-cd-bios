# Proposals (research / diagnostics only)

> A PASS applies only to its stated evidence scope. Proposal documents record
> intent, pins, bounds, and BLOCKED semantics. They are not implementation,
> not live evidence, and never a compatibility claim.

## Active proposals

| Proposal | Issues | Status |
| --- | --- | --- |
| [MCP screenshot-gate survey](mcp-screenshot-gate.md) | #915, #932 follow-up, #103 | PROPOSAL ONLY; frontend-absent work is BLOCKED_ENV |

## Rules for every proposal in this directory

- Synthetic fixtures only. No commercial discs, no proprietary BIOS, no
  `./rom/` inputs. Never stage, commit, or publish proprietary bytes.
- No gate relaxation: missing binary/frontend is BLOCKED, timeout is
  FAIL/TIMEOUT, invalid image is FAIL. Never PASS on unavailable tools.
- Sanitized outcomes only (PASS/FAIL/BLOCKED + reason + tool/schema names).
- Screen captures, if ever taken locally, stay local-only and are never
  committed to the repo. Screenshots never gate fused TABLE observation.
- Geargrafx observations are not proof of physical hardware behavior.
