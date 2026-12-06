# Independent review unavailable-model handling

This note complements the repository's independent-review rules and does
not weaken read-only, independence, or evidence requirements.

## Policy

- Before launch, verify the actual reviewer identity/model information
  available in the current runtime. Do not guess IDs.
- Use an available/usable model or agent. The same model as the implementer
  is allowed when the reviewer is an independent read-only agent/context.
- Treat model unavailability, quota/rate-limit exhaustion, retirement,
  timeout, crash, truncated output, SHA mismatch, required-scope gaps, or
  malformed output as incomplete independent review.
- Do not retry the same unavailable model/condition meaninglessly.
- Try another available independent reviewer before declaring
  `BLOCKED_INDEPENDENT_REVIEW`.
- Do not silently switch to self-review or to a reviewer outside the
  project's independence/read-only requirements.

## Evidence

Record review SHA, base SHA, scope checked, verdict/result, and that an
independent read-only review was performed in the public PR/review record.
Do not post AI model/service names, internal session IDs, or internal
runtime identifiers in public GitHub records.

Record reviewer identity/model information (or that it was unavailable) in
the owner-internal report when needed for operations; keep that record
outside public GitHub posts.

## Scope

Policy/ops only. No required CI reduction, no safety gate weakening, and
no self-review. Service-specific fallback lists or personal-runtime details,
when needed, must be maintained outside this public repository.
