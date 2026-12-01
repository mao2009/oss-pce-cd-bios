# Slot `$0D` request-kind semantics survey (Issue #825)

**State: callee ABI undetermined. No ROM implementation. No real-core measurement.**
Parent #272 (synthetic fixture baseline), related #22 (naming), #271 (conflicts).
Ledger: `spec/api_contracts.json` slot 13 `mapping_status=HYPOTHESIS`,
`provenance_status=PENDING`, `implementation_status=NOT_STARTED`,
`verification=NOT_RUN` (`executed_callee=False`, `evidence=[]`).
**Callee side: `BLOCKED_ABI`. `release_eligible=false`. Not `DEV_CALLABLE`.**
**Execution: `NOT_RUN`. Reference JSR gate: `BLOCKED` (DENY). Never `ALLOWED`.**
**`./rom/` is not accessed. No genuine System Card firmware is executed, copied, or redistributed.**

This note separates hypothesis from established fact for the slot `$0D`
(`CD_SUBRQ / CD_SUBRD`, candidate `$E027`) request-kind semantics.
The single grounded kind `current_q` in
the slot `$0D` synthetic fixture baseline (Issue #272) is an unverified author
choice (`HYPOTHESIS`). No public source proves it is a real System Card ABI
call mode. Issue #272 grounded-kind acceptance stays open.

No `VERIFIED` or genuine `OBSERVED` claim is made here. Promotion requires
reproducible real-core evidence, independent verification, and owner approval.

## 1. Rules

- `SOURCE_FACT`: a caller-side fact written in a pinned primary source.
  Independent of provenance `PENDING`. It does not describe BIOS callee behavior.
- `HYPOTHESIS`: inferred content, unverified by callee execution. Marked with
  `未確認` in the reason column.
- `UNKNOWN`: insufficient source. Value column is `UNKNOWN`.
- `BLOCKED_ABI`: callee ABI undetermined and not measurable (no executable callee).

Prohibitions:

- Do not use `VERIFIED` or genuine `OBSERVED` as a row status. No callee is executed.
- Do not use `PASS` or `DEV_CALLABLE`. Slot `$0D` is not implemented as callable.
- A `callee` side row is `HYPOTHESIS` / `UNKNOWN` / `BLOCKED_ABI` only.
- An `UNKNOWN` row carries no filled value. A `HYPOTHESIS` row cites its source
  and states `未確認`.
- HLE behavior is not System Card evidence (`side` is `reference`).

## 2. Sources surveyed

Pinned ledger sources for slot 13 (no new source is introduced):

| ID | Source (pinned) | Kind | Note |
| --- | --- | --- | --- |
| S1 | `pce-devel/huc` `54f5c73606c1e7142e8095c727cab2767e2b3cb3` `include/hucc/pcengine.inc` | `CALLER_SOURCE` | Ledger `mapping_sources`; name observation `CD_SUBRD` at entry `0xE027` (`HYPOTHESIS`, locator `System Card function equates, lines 468-552`) |
| S2 | `mckayemu/hugo` `64ed226da2288738781743eeef228c069e8973a4` `bios.c` | `HLE_SOURCE` | Ledger name observation `CD_SUBRQ` with entry `UNKNOWN` (`HYPOTHESIS`, locator `function selector defines, lines 30-133 (HLE selector, not executable entry proof)`) |
| S3 | `docs/api-inventory.md` (repo ledger) | project ledger | Slot `$0D` row: Zeograd `CD_SUBRQ` vs Stum `CD_SUBRD`; instruction not to merge before evidence (#22) |
| S4 | `spec/api_slots.json` slot 13 | project ledger | `candidate_name` `CD_SUBRQ / CD_SUBRD` only; no request-kind field |
| S5 | `spec/api_contracts.json` slot 13 | project ledger | All 11 contract fields `UNKNOWN`; `verification.status=NOT_RUN`; `sources=[S1, S2]` |
| S6 | slot `$0D` synthetic fixture baseline (Issue #272) | synthetic fixture | `grounded_request=current_q`; `request_provenance` states unverified author choice (`HYPOTHESIS`); `abi_status=BLOCKED_ABI`, `release_eligible=false`, `execution=NOT_RUN` |
| S7 | `tests/host/test_cd_subrq_subrd_fixture.py` | pure-host judge | `GROUNDED_REQUEST=current_q` is an unverified author choice; any other request string is unmodelled (`UNKNOWN`), never a refusal |

Survey scope: S1-S7 plus `docs/blackbox-priorities-81.md` slot `$0D` row
(`UNVERIFIED`, `G:0/3`, `P4`, `未観測`). No additional public document is
surveyed in this note. No System Card firmware, disassembly, retail data, or
`./rom/` content is read.

## 3. Claim ledger

| ID | side | Item | status | Value | Source | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| R01 | caller | Name spelling `CD_SUBRD` in HuC equates | SOURCE_FACT | HuC `CD_SUBRD` at `0xE027` | S1 | Caller-side declaration only; callee behavior is out of scope |
| R02 | reference | Name `CD_SUBRQ` in HLE selector | HYPOTHESIS | HLE selector name, entry `UNKNOWN` | S2 | HLE selector, not executable entry proof; 未確認 for callee use |
| R03 | name | Combined ledger name | SOURCE_FACT | `CD_SUBRQ / CD_SUBRD` | S3, S4, S5 | Slash form records the #22 conflict; merging is refused before evidence |
| R04 | callee | `current_q` is a real System Card request kind | UNKNOWN | UNKNOWN | — | No public source in S1-S5 proves any request kind; S6-S7 state author choice explicitly |
| R05 | callee | Any other request-kind string (`stream_q`, `cached_q`, others) | UNKNOWN | UNKNOWN | — | Unmodelled call mode in S6 fixture; no ABI refusal or acceptance is defined |
| R06 | callee | Request-kind encoding (register, value, Q-buffer layout) | UNKNOWN | UNKNOWN | — | S5 contract fields are all `UNKNOWN`; no source surveyed gives an encoding |
| R07 | callee | `current_q` as synthetic grounded kind | HYPOTHESIS | `current_q` only inside S6 fixture | S6, S7 | Synthetic model only; 未確認 as real ABI; do not treat as System Card fact |
| R08 | callee | Slot `$0D` returns, flags, stack, MPR, RAM, IRQ, errors, synchronization | UNKNOWN | UNKNOWN | — | S5 all `UNKNOWN`; execution is `NOT_RUN` |
| R09 | reference | HLE Q-channel behavior as ABI evidence | HYPOTHESIS | HLE only, not ABI evidence | S2 | Reference-only; 未確認 for System Card; no code is copied or translated |

No row uses `VERIFIED`, genuine `OBSERVED`, `PASS`, or `DEV_CALLABLE`.

## 4. Consistency with contract, inventory, and provenance

- Contract (`spec/api_contracts.json` slot 13): all fields `UNKNOWN`,
  `confidence=UNKNOWN` or `SOURCE_SUPPORTED` only where a source exists,
  `verification=NOT_RUN` with `executed_callee=False` and `evidence=[]`.
  This note changes no contract row.
- Inventory (`spec/api_slots.json`, `docs/api-inventory.md`): combined name
  `CD_SUBRQ / CD_SUBRD` with the #22 conflict note. This note does not merge
  the two spellings and does not assign identical semantics.
- Provenance: S1 is `CALLER_SOURCE`, S2 is `HLE_SOURCE`, both `PENDING`.
  Neither proves callee execution. No `APPROVED` or `RESTRICTED` change.
- Synthetic vs real: S6-S7 are synthetic-only (`synthetic:true`,
  `needs_callee` handling, `BLOCKED_ABI` for callee-dependent cases).
  `current_q` grounds the synthetic model; it does not ground the real ABI.
- Gate: reference JSR stays `BLOCKED` (DENY). `ALLOWED` is never produced.
  `release_eligible` stays `false`.

## 5. Relation to #272 acceptance

Issue #272 acceptance on the grounded kind remains open. PR #816 completed
the fixture/judge baseline at `31fde98f1d641fd0f4e28c877205793afcdcfbf4`;
this note does not close that acceptance. Closing requires a public source
that documents a real request kind, plus reproducible real-core evidence,
independent verification, and owner approval. Until then `current_q` stays
`HYPOTHESIS` and every real request kind stays `UNKNOWN`.

## 6. Remaining UNKNOWN and closure conditions

| Item | How to close |
| --- | --- |
| R04-R06 (real request kinds and encoding) | Cite a public source with exact version, path, and lines; record why it is `SOURCE_FACT` or `HYPOTHESIS`; never promote caller text to callee fact |
| R07 (synthetic grounding) | Keep as `HYPOTHESIS`; remove only if a real kind is established, then update S6-S7 in a separate change |
| R08 (callee fields) | Measure on an executable callee via an approved real-core path only; `NOT_RUN` until then |
| Naming (#22) | Resolve only with public evidence that both spellings denote the same or different operations |

## 7. Next work

1. Survey additional public caller sources for Q-channel request vocabulary, if any, without executing firmware.
2. Keep the synthetic fixture and the real ABI in separate records.
3. Do not add `measurement_point_id`, `observation_kind`, or evidence entries
   for slot `$0D` until a real measurable claim exists.
