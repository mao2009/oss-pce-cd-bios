# Independent review model fallback policy

This note records the operating policy for independent review model
selection when the standard reviewer model is retired or unavailable.
It complements the global AGENTS.md independent-review rules and does not
weaken read-only, independence, or evidence requirements.

## Approved fallback priority

Before launch, verify the actual provider/model ID from the current
runtime (`opencode models`, `pi --list-models`, or equivalent). Do not
guess IDs.

1. `beam-contributor` (OpenCode CLI) / `opencode-go/beam-contributor`
   (Pi), if available in the current runtime.
2. `opencode-go/iceman-contributor-free` (Pi), if available.
3. Another independent reviewer model already approved by AGENTS.md or
   explicit Owner policy, with read-only enforcement and recorded model ID.

## Unavailable model handling

Treat 410 ModelDeprecated, 429/quota exhaustion, model retired, Model
unavailable, timeout, crash, truncated output, SHA mismatch, required
scope unchecked, or malformed output as incomplete independent review.

- Do not retry the same unavailable model/condition meaninglessly.
- Try the next approved fallback model in priority order before declaring
  BLOCKED.
- No silent fallback to a model outside the approved
  priority/AGENTS.md/Owner-approved set.
- If all approved paths are unavailable, report
  `BLOCKED_INDEPENDENT_REVIEW`.

## Independence and evidence

- Implementer and independent reviewer must be different.
- Reviewer is read-only; Supervisor/authorized assignee posts results.
- Supervisor review is not a substitute for independent review.
- Record model ID used, review SHA, base SHA, and verdict/result in the
  PR review thread.

## Scope

Policy/ops only. No required CI reduction, no safety gate weakening, no
self-review, and no service-terms workaround.
