# Independent review operating policy (Owner decision)

This note records the operating policy for independent review selection.
It complements the global AGENTS.md independent-review rules and does not
weaken read-only, independence, or evidence requirements.

## Independence (required)

- Implementer and independent reviewer must be different Agent/session/context.
- Same model is allowed when independence is satisfied. A different model is NOT required.
- Reviewer is read-only; Supervisor/authorized assignee posts results.
- Supervisor review is not a substitute for independent review.

## Model/agent selection

- Before launch, confirm the actual runtime model/agent identity when visible
  (`opencode models`, `pi --list-models`, or equivalent). Do not guess IDs.
  If model ID is not exposed, record that fact and record the agent/session used.
- Use an available/usable model/agent. No mandatory fallback order and no
  mandatory specific model designation.
- Model diversity may be used as an optional risk control, not as a
  merge/review prerequisite.

## Failure / unavailability handling

Treat quota exhaustion, API outage, model retired/deprecated, timeout,
crash, truncated output, SHA mismatch, required scope unchecked, or
malformed output as incomplete independent review.

- Do not retry the same unavailable model/condition meaninglessly.
- Try another available model/agent before declaring BLOCKED (same or
  different model is acceptable if independence/read-only are satisfied).
- Do not stop development solely because of model unavailability, limits, or timeout.
- If no available model/agent can complete an independent read-only review
  after reasonable attempts, report `BLOCKED_INDEPENDENT_REVIEW` with evidence.

## Evidence

- Record model/agent ID used (or unavailable), review SHA, base SHA, and
  verdict/result in the PR review thread.
- Latest HEAD review, MERGE_BLOCKER judgment, Required CI, ABI verification
  criteria, safety gates, and release gate remain unchanged.

## Scope

Policy/ops only. No required CI reduction, no safety gate weakening, no
self-review, and no service-terms workaround.
