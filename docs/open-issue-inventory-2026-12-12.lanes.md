# Inventory 2026-12-12: survey lane records (historical snapshot at `48e55cbc`)

Baseline `48e55cbc`. Independent read-only survey lanes ran in parallel (separate contexts) covering API/ABI, blackbox, capacity, boot and CI, plus a cross-cutting follow-up lane; results were aggregated. This file records each lane's findings and unchecked scope; the per-issue classes are in the main inventory document.

## Lane A: API implementation / ABI (103 issues)

- No API issue is RESOLVED. Genuine ABI VERIFIED 0/81, Owner-approved DEV_CALLABLE 0, reference JSR 0/81.
- 26 slots have a DEV body on main (`spec/dev_implementations.json`, `src/overrides/`); they remain open for the genuine-ABI and owner axes.
- Biggest unblocker: #82 `$48 PSG_BIOS` gates the nine 48/NN PSG issues (#91-#99). #3/#476/#324 gate the ledger as policy/identity, not implementation.
- Family next steps: EX display can extend the CR-shadow family to $33/$2B/$2C; $29 has a merged predev contract (PR #1200); MATH is complete except $47 (capacity) and $50 (name conflict); CD has prototypes for $02/$03 but no verified callee ABI; BURAM next is $19.
- Previous inventory drift: #57-#60 now have merged DEV bodies; #62 merged multibank evidence; #81 is explicitly BLOCKED_CAPACITY; #90 remains BLOCKED_ABI with a preserved archive tag.
- Unchecked: no build, no emulator, static evidence only; slot bodies not disassembled; comments sampled.

## Lane B: blackbox / genuine observation (36 issues)

- Close candidates (owner approval): #172, #225, #311, #364, #894, #1055, #1059.
- Real blockers: #173 (genuine JSR/ABI gate) unblocks #361/#365/#429/#727; #1065 parent gates blackbox children; #1067/#1070 unblock #1056/#1068; #635/#802 permission and genuine-callee evidence gate #1019/#1016/#844/#894.
- No true duplicates among the MCP screenshot children (#932/#978/#979) or the blackbox waves (#1066-#1070); #1059 layers on #1055 and should close together.
- Next experiments: a genuine-callee path permitted under #173 (needs Owner approval, cannot use DEV observation), Track A runner (#1068) plus #1070 fixtures, and a live MCP screenshot-gate run.
- Unchecked: no emulator/BIOS image/media; long threads sampled; medium/low confidence on the IN_PROGRESS vs RESOLVED boundary for #844/#1016/#919.

## Lane C: capacity / multibank (16 issues)

- Normal DEV bank0: **8 B headroom** at `fbc089d7` (PR #1212 body). Multibank-experimental: **0 B** at the `$E800` overlay floor. Older 2/75/96/80 B figures are stale.
- #1192 is the one genuine capacity blocker and needs an Owner option decision (A2/A2a recommended in the issue); #1206 (`OVERRIDES_HI`, 4,081 B) may remove the hard floor and should be evaluated first.
- Blocked by capacity: $33 family, $47 MA_ATNI, $50 MA_DIV8U, $2C, experimental display family.
- #307 is a dependency blocker unrelated to capacity; #926 is a tracker.
- Project policy (multibank-first) forbids byte-shaving as the capacity strategy.
- Unchecked: no build/link (no cc65/ld65), so headroom was not independently re-measured; PR diffs #1206/#1182/#1183 not read line by line.

## Lane D: IPL / CD / boot (52 issues)

- No issue in this lane meets full acceptance on main; no RESOLVED/DUPLICATE/SUPERSEDED/OBSOLETE.
- Close candidates (audit/owner only): #140, #265, #272, #283, #735.
- Dominant blocker: the genuine-ABI/execution gate (#173/#228/#365/#361) blocks #186, #187, #188, #189, #147, #190, #149 and every CD primitive/entry child.
- Boot-path chain: #291 (`$00`) ← #145 ← #149 ← #190, with #147 (`$02`) as the first title JSR. Loader-level gap: the DEV IPL loader refuses PUBLIC-format info sectors before any slot-$02 call (`docs/635-public-dev-gap.md`).
- The Fixture/Diagnostic/ROM-Primitive/ROM-Entry chains are intentional stage decomposition, not duplicates.
- Unchecked: emulator/`./rom`/commercial media not used; PR #1203 body only; not every issue body read in full.

## Lane E: tests / CI / development infrastructure (35 issues)

- Live ruleset `protect-main` (id 25220357): 6 required checks (`bios-dev`, `verify`, `guard-bios-dev`, `guard-verify`, `guard-core-harness`, `guard-bcdbin-core`); `core-harness` and `bcdbin-core` themselves are still NOT required. `docs/ruleset-required-checks-proposal.md` is stale.
- Close candidates: #584 (implementation + 14 tests), #909 (shipped via #910 but unmeasured).
- Owner-decision blockers: #124/#171 (trusted VERIFIED), #440 (required checks), #1088/#1037 (artifact-guard grammar), #626.
- CI speed work is real but partly unapplied: `staging-dev.yml` does not pass `--jobs` (#1033); sharding goal not met (#1034); JOBS lever unapplied (#1036).
- `make test` still depends on `build` (cc65), so #330's acceptance remains unmet.
- Unchecked: no CI runs launched; long threads sampled; low/medium confidence on #6/#7/#103/#304/#595/#649/#865/#884/#961/#977.

## Aggregation and audit notes

- One class per issue, no issue assigned twice.
- Two distinct parent/dependency cycles remain in the explicit graph after normalization: #173↔#361↔#365 (the #173↔#361 pair is a subset edge) and #171↔#124. Treat parent containment as hierarchy, not as a dependency edge, when planning.
- 107 extracted dependency edges point to issues that are already closed; these are stale references to re-check before following a dependency chain.
- Independent close-candidate audit used a separate read-only review context at the same SHA. Review verdicts are in the main document.

## Lane F: cross-cutting follow-up and miscellaneous (26 issues)

Issues: #1, #2, #8, #105, #244-#247, #295, #296, #300, #301, #303, #309, #337, #473, #634, #833, #836, #908, #1089, #1097, #1099-#1102.

- Reviewed against the previous inventory plus merged PRs and comments since 2026-12-03; no full re-investigation.
- Close candidates: #303 (safety model and 19 host tests on main; real ABI stays with #34) and #1097 (hygiene policy merged in #1098; historical cleanup tracked by #1099-#1102).
- Kept open: #1/#2 (spec/build hubs with remaining UNKNOWNs), #8/#105/#473 (policy/safety parents), #244-#247 (probe or environment gaps), #295/#296/#300/#301 (ADPCM ABI evidence missing), #309 (legal/UNKNOWN residual), #337 (stale tracker to re-triage), #634 (stale 23/81 count in docs/compatibility.md), #833/#836/#908 (test/probe follow-ups), #1089 (inventory methodology), #1099-#1102 (hygiene follow-ups).
- Unchecked: long issue threads were not re-read; classes rely on the prior audited inventory plus current references.
