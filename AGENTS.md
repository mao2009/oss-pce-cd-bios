# Agent instructions

These instructions apply to the entire repository. Follow [CONTRIBUTING.md](CONTRIBUTING.md), the provenance policy in `docs/provenance.md`, and the evidence boundaries in `docs/testing.md`. The project is **not yet a compatible System Card BIOS**; do not imply otherwise from diagnostic successes.

## Optional local ROM and CD media

- For tasks involving CD-media behavior, System Card reference comparisons, emulator diagnostics, or retail-game compatibility, check whether the repository-root `./rom/` directory contains relevant local inputs **before** reporting that real-media tests cannot be attempted.
- `./rom/` contains optional, developer-supplied **private reference inputs**, not redistributable project fixtures. It may contain game-disc images and/or separately obtained System Card firmware; do not conflate these, assume any particular file is available, or treat a game image as a BIOS.
- If a relevant diagnostic explicitly supports an input's format, use available local media for **applicable, non-destructive, opt-in local tests**. Inspect the diagnostic's arguments and supported formats first. The presence of `./rom/` alone does not mean there is an automatic real-ROM test command or a working boot path.
- Treat inputs as read-only. Keep any temporary derived files outside tracked paths and do not preserve or publish proprietary content. Never stage, commit, upload, attach to issues/PRs, or redistribute files under `./rom/` or extracted proprietary bytes. Do not copy their contents into an AI prompt, tool response, source fixture, or CI artifact.
- Do not require `./rom/` for ordinary builds, synthetic-fixture tests, CI, or release gates. All public tests must remain reproducible without private media.
- If media is absent, unsupported, or the necessary emulator/BIOS path is unimplemented, report `SKIP` or `BLOCKED` with the actual reason, **not** `PASS`. Never claim a test was run simply because a file was found.
- Share only appropriately sanitized diagnostic findings. Exclude copyrighted sector contents, audio, firmware bytes, game assets, user-private absolute paths, and saves from logs, PR descriptions, and artifacts. A fingerprint or hash is not permission to publish the input.

## Evidence reporting

Keep these categories distinct: host-model tests, synthetic-disc real-core diagnostics, local commercial-disc structural observations, callable System Card BIOS API execution, original homebrew-disc boot, and commercial-game compatibility. Specify which steps actually ran, their results and limitations, and the emulator/tool version when relevant. Geargrafx observations are not proof of physical hardware behavior.

## Public information hygiene

Apply these rules to AGENTS.md, Issues, PRs, reviews, commit messages, CI logs, and generated documents.

1. Post only technical information required for OSS development on GitHub.
2. Do not post personal absolute paths, host names, or internal network information.
3. Do not post AI model names, subscription/plan details, rate-limit/quota events, internal execution IDs, or agent parallelism counts.
4. Separate owner-internal operational reports from GitHub technical reports.
5. Before posting to GitHub, check for secrets, personal data, and internal operational information.
6. Preserve reproducibility, verification evidence, safety, and review traceability.
7. Record environment-caused unverified items as technical constraints without exposing internal circumstances.
8. Do not relax safety criteria when sanitizing public information.
9. Do not break existing operations by removing internal operational settings without a confirmed non-public replacement; when no non-public location is confirmed, report it as an owner decision item instead of moving it into this public repository.
10. Keep internal operational rules that depend on a specific AI service or personal development machine out of this public repository.

## Multi-bank first / No unnecessary ROM size optimization (Owner decision)

- Normal DEV ROM uses a multi-bank layout as the default development premise.
- Do not shrink API implementations unnecessarily to fit legacy single-bank free space.
- Resolve capacity pressure primarily by bank placement, not by byte shaving.
- Do not make existing-API changes whose only purpose is capacity recovery.
- Do not trade readability, maintainability, or safety for instruction-count reduction.
- Do not introduce unnecessary factoring or control-flow changes only to save a few bytes.
- Do not repeat convergence work whose main purpose is shaving a few bytes.
- Preserve bank-placement contracts, ROM size, reserved regions, and safety gates.
- When bank switching is involved, verify MPR save/restore, IRQ/NMI-related contracts, stack behavior, and return paths.
- Treat size optimization as a separate task only when an objective technical need is confirmed.
- When multi-bank migration is incomplete, manage it as a dependency and wait for safe integration; do not lower implementation quality to fit old-bank limits.
- Code review must not request unnecessary size-reduction changes when a safe multi-bank placement is the appropriate solution.
