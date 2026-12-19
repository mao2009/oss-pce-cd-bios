# #844 C4: loader marker invalidation — concretization record (no production change)

> **更新（後続リビジョン）:** 本記録は当時の分析専用候補である。Owner承認のもと、#1279 で通常DEV IPL経路のみ `IPL_C4_MARKER_INVALIDATE` を定義し、最終BODY転送後・IPLJMP前に `$2503` を無効化する。G5の既定は off のまま。詳細は [1279](1279-ipl-loader-connection.md)。

Status: **analysis-only — no BIOS change, no ABI change, no release impact.**
`release_eligible=false`. Genuine ABI stays BLOCKED. `G5_OBSERVED=false`.
JSR 0/81, VERIFIED 0/81 unchanged. `$1C` BLOCKED_ABI, display-4 BLOCKED.
256 KiB, `$E800`/`$FFF6` layout guards unchanged. No `./rom/` access. No
commercial bytes, titles, paths, hashes, sector contents, audio, saves, or
firmware bytes were used. The project is not yet a compatible System Card BIOS.

This document concretizes the "loader marker invalidation" mitigation candidate
(C4) for #844. It does **not** implement C4. It records what would change, what
it affects, what it does not fix, and what Owner judgment is required before any
production change.

## 0. Evidence class

- **SOURCE_CONFIRMED**: read from tracked source in this tree.
- **SYNTHETIC_REPRODUCED**: reproduced by synthetic real-core/host tests in this tree.
- **HYPOTHESIS**: unproven reasoning, explicitly marked.
- **UNKNOWN**: never measured; no guess.
- **UNOBSERVED**: never observed commercially; never stated as fact.

## 1. Problem statement (grounded)

SOURCE_CONFIRMED (`tests/integration/ipl_loader_rom.s` `read_sector`,
`docs/844-crshadow-survey.md`, `docs/844-crshadow-connection-design.md`):
PUBLIC loader stages sectors into BUF `$2200-$29FF`. `$2502/$2503/$2504` are at
BUF offsets `$0302-$0304`. `read_sector` fills BUF with `$5A` then performs
READ(6) transfer into the same BUF. Last-sector-wins at IPLJMP.

SOURCE_CONFIRMED (`src/ex_cr_family.s`): CR-family gate is `lda $2503; cmp #$A5;
bne cr_reject`. Ok path publishes `shadow&mask` to `$2502` then VDC CR and
returns CLC. Reject returns SEC with no writes.

SYNTHETIC_REPRODUCED (`tests/integration/test_844_c2_loader_continuity.py`,
pinned geargrafx `b49ae82a012eade566d72e9d61c9d95a5caa4da3`, cc65
`71746c829e77f74c2b601a7d16821170c2610df3`, cold/warm identical):
- False-ok: crafted last body sector triple `(FF,A5,C6)` staged by PUBLIC loader
  -> residue at IPLJMP `(FF,A5,C6)` -> payload programs real CR independently
  -> JSR `$E081` -> C=0, shadow=`$FB` (stale-derived). Reject case
  `(5A,5A,5A)` -> C=1, shadow/marker unchanged. Sync case `(04,A5,C6)` with
  real==shadow -> C=0, shadow=`$00`.

HYPOTHESIS/UNOBSERVED: any commercial disc places `$A5` at marker offset with
desynced shadow. Not a proven commercial bug.

## 2. C4 candidate definition

C4 = **loader marker invalidation**: after loader staging has made the shadow
cells untrusted, the loader (or a defined handoff point) writes a non-`$A5`
value to `$2503` (and optionally normalizes `$2502/$2504`) so that the
CR-family gate cannot take the ok path on loader-residue bytes.

This is a mitigation candidate, not an approved production fix. It is not
implemented.

## 3. Change target (if ever implemented)

SOURCE_CONFIRMED candidate touch points:
- `tests/integration/ipl_loader_rom.s` `read_sector` / post-read / IPLJMP
  handoff path: currently no shadow-marker invalidation. Any invalidation write
  would be a loader behavior change in the execution path.
- Equivalent PUBLIC loader image(s) produced by G5/loader builders that embed or
  use this loader source.
- `docs/844-*` ownership/lifetime records and tests that pin "no auto-seed, no
  marker change" as current design decision.
- Host/integration tests that pin loader bytes, staging snapshots, or shadow
  state at IPLJMP.

A production implementation would touch loader code; therefore it is a
production change requiring separate acceptance conditions and Owner judgment.

## 4. Impact on existing invariants

| Invariant / contract | Expected impact of C4 | Class |
|---|---|---|
| "No intentional firmware CR-shadow init" | C4 is not init-to-sync; it is invalidation-to-reject. But it is a firmware write to marker space — the invariant text must be updated carefully if adopted. | HYPOTHESIS (wording impact) |
| "No auto-seed" | Unaffected if C4 writes non-$A5 only. Writing $A5 would violate this. | SOURCE_CONFIRMED constraint |
| "No RAM move, no marker value decision without grounds" | C4 selects a concrete invalidation byte/value policy; needs grounds. | HYPOTHESIS (decision required) |
| "Reject writes nothing" (CR-family body) | Unaffected; body behavior unchanged. | SOURCE_CONFIRMED |
| "SYNC: marker==$A5 && shadow==real && MPR1==$F8" | Unaffected as definition; C4 would reduce accidental $A5. | SOURCE_CONFIRMED |
| Loader last-sector-wins at IPLJMP | If invalidation happens after final sector read and before IPLJMP, residue is still staged but marker is invalidated. If before final read, final read can overwrite it. Placement matters. | HYPOTHESIS |
| IPLJMP report/observed residue | L5 snapshots currently observe last-sector bytes at $2502-$2504. Invalidation would change post-handoff state. Tests pinning current state need revision with explicit rationale. | SOURCE_CONFIRMED impact |
| Normal synchronized callers | A caller that seeds shadow+marker $A5 after loader handoff remains normal. A caller that relies on loader-residue $A5 being valid would be broken — but such reliance is unsafe by current contract. | HYPOTHESIS / needs audit |
| G5 boot path | Any caller in Route A/B/C that reaches CR family after loader with no explicit re-seed may observe reject instead of accidental false-ok. This is safer but behavior-changing. | HYPOTHESIS (must be measured) |

## 5. Normal call impact

SOURCE_CONFIRMED: normal synthetic CR-family usage seeds `$2502/$2503` before
calling the CR body (harness discipline; see 844/861/2b tests). For such
callers, C4 invalidation before caller seeding is harmless.

UNKNOWN/HYPOTHESIS: commercial or non-synthetic callers may assume marker state
after loader. No such assumption is supported by current contract, but absence
of evidence is not evidence of absence. Any C4 implementation must include an
audit of all in-tree call sites and G5 route paths that invoke CR-family APIs
after loader without an explicit seed.

## 6. G5 boot-path impact

Routes named by current G5 plan (user-specified):
- Route A: `$02 -> $33 -> $4A -> $23 -> $25`
- Route B: `$1E -> $4A -> $02 -> $02 -> $21 -> $1C`
- Route C: `$1E -> $1D`

CR-family slots in scope of 844 are `$2B/$2C/$2E/$33` (and shadow $2502-$2504).
Route A includes `$33` (EX_DSPOFF). Route B/C as named do not include
`$2B/$2C/$2E`, but $33 appears in Route A. Therefore C4 can affect Route A if
$33 is called after loader staging and before any explicit re-seed.

HYPOTHESIS: if C4 invalidates marker at IPLJMP, `$33` on Route A would reject
unless the caller/path seeds the shadow. This must be measured on synthetic
real core before any production adoption. It is not acceptable to "fix" 844 by
breaking a G5 route.

## 7. Safety

Potential safety improvement: reduces probability that loader-staged $A5 byte is
accepted as a valid CR shadow marker (false-ok gate closed). SYNTHETIC_REPRODUCED
false-ok exists; C4 would prevent that specific gate admission.

Potential safety risks/regressions:
- Behavior change for any path that relied on marker residue (unsupported, but
  possible). Could convert silent false-ok into explicit reject; that is safer
  if caller handles reject, but may change observable boot behavior.
- Wrong placement could be overwritten by a later sector read, giving false
  confidence.
- Writing $2503 in loader touches work RAM cell shared with CR family; must not
  introduce unexpected side effects, IRQ/window hazards, or MPR assumptions.
- Any loader code change risks BOOT/layout/budget/regression in PUBLIC loader
  path. 256KB ROM, $E800/$FFF6, BOOT budget guards must remain green.
- Invalidating marker without also defining ownership/lifetime can leave a
  confusing contract: "marker invalidated by loader but not by X" - must be
  documented.

## 8. Residual false-ok conditions after C4

C4 would not fully eliminate false-ok risk. Residual cases include:
- **Caller-supplied $A5 with stale shadow**: any caller can still seed
  $2503=$A5 and desynced $2502. C4 does not validate sync.
- **Post-invalidation sector write by other code**: if any other code writes
  $2503=$A5 before CR call, gate opens. Writer audit remains necessary.
- **Warm residual / unowned RAM**: C4 at loader handoff does not cover warm
  handoff/residual before loader runs or outside loader ownership window.
- **Placement gap**: if invalidation occurs before final body read, last read
  can overwrite marker. Only post-final-read, pre-IPLJMP placement addresses
  the loader-staging path.
- **Non-loader writers**: 844 survey identified other writer classes. C4
  addresses loader staging path only.
- **Sync proof gap**: $A5 marker is not sync proof by design. C4 reduces
  accidental admission, not semantic correctness.

## 9. Comparison with other mitigation candidates

| Candidate | Mechanism | Pros | Cons / risks | Status |
|---|---|---|---|---|
| C4 Loader marker invalidation | Write non-$A5 to $2503 at safe loader point | Directly closes loader-staged $A5 admission; small code surface | Placement-sensitive; behavior-changing; needs route audit; not full fix | Analysis only (this doc) |
| C1 Scope clarification | Document applicability/limits clearly | No runtime risk | No runtime mitigation | In-flight/recorded |
| C2 Continuity harness | Reproduce and measure | Evidence, not fix | No mitigation | Implemented (synthetic real-core) |
| Shadow relocation | Move $2502-$2504 out of BUF | Removes overlap class | Large ABI/RAM layout impact; all writers/callers/memory map affected; groundless move forbidden | Not selected; needs grounds |
| Auto-seed on boot/reset | Seed known sync state | Deterministic init | Must not fake sync; needs real CR source; may hide bugs; "no auto-seed" invariant | Not selected; needs grounds |
| Marker value change | New marker token | Reduces accidental $A5 | Breaks existing seeded callers/tests; no grounds; still not sync proof | Not selected |
| Stronger validity token | Generation/checksum/dual marker | Can encode validity | Larger design change; RAM/ABI impact; needs proof | Not selected |
| Caller-side mandatory re-seed contract | Require callers to seed before CR family | No loader change | Contract enforcement burden; commercial callers unknown | Partial/discipline only |

No candidate above is approved for production implementation by this document.

## 10. Owner judgment required (specific)

Owner decision is needed before any production C4 change:

1. **Placement**: where exactly should invalidation occur (post-final-body-read
   pre-IPLJMP? post-INFO? every read_sector exit?). Each has different
   overwrite and observability properties.
2. **Value policy**: write $00, $5A, or another non-$A5 value? Write only
   $2503 or also normalize $2502/$2504? Any value written becomes part of
   observable state.
3. **Contract update**: how to update "no intentional firmware CR-shadow init"
   / ownership/lifetime docs without weakening them.
4. **Route A impact acceptance**: is reject-on-unseeded-$33 after loader
   acceptable for Route A if it occurs? Must be measured first.
5. **Test migration**: which existing tests pin current IPLJMP residue/marker
   behavior and must be updated as part of same change?
6. **Scope boundary**: is C4 limited to PUBLIC loader path, or also DEV/test
   loader variants?
7. **Residual-risk communication**: C4 is not a full fix; Owner must accept the
   residual false-ok classes in §8 remain.

## 11. Reproduction / evidence commands

```sh
# C2 continuity harness (real-core, pinned toolchain)
TOOLS_DIR=<pinned-tools-dir> \
python3 -m unittest tests.integration.test_844_c2_loader_continuity -v

# 844 structural connection (host-only)
python3 -m unittest tests.integration.test_844_crshadow_connection -v

# 844 survey model (host-only)
python3 -m unittest tests.host.test_844_crshadow_survey -v
```

## 12. Experimental results (test-only profile; updated for R1)

Branch: `agent/844-c4-marker-invalidation-20261203` (based on C2).
Test: `tests/integration/test_844_c4_marker_invalidation.py` (real-core, pinned).
Result: 7/7 OK (cases 1,2,3,6/7,8/9,8b,10-isolated-$33).

| Case | C4 off | C4 on (no reseed) | C4 on (explicit reseed) |
|---|---|---|---|
| 1. loader-staged $A5 + stale shadow | false-ok C=0, shadow=FB | reject C=1, marker=00, shadow preserved FF | n/a |
| 2. explicit normal seed after loader | ok C=0, shadow=00 | reject C=1 (marker invalidated) | ok C=0, shadow=00 |
| 3. invalid marker | reject C=1 | reject C=1 | n/a |
| 6/7. multi-sector last-wins (distinct early/last triples) | false-ok C=0, residue=last | reject C=1, residue=(last_lo,00,last_res), $2502/$2504 preserved | n/a |
| 8/9. abnormal INFO | fail-closed code=20 | same fail-closed | n/a |
| 8b. abnormal BODY verify / IPLJMP not reached | fail-closed code=30, copied=2; L5_LAST snapshot (copy-time, RB+$30) shows $A5 | same fail-closed; L5_LAST snapshot shows $A5 (not direct final $2503; direct cell below $2800 dump) | n/a |
| 10. Isolated $33 impact (not full Route A) | ok C=0, shadow=3F | reject C=1, shadow FF | ok C=0, shadow=3F |

## 13. Verdict

- C2 continuity harness: **implemented and GREEN** (PR #1075, synthetic real-core).
- C4 loader marker invalidation: **experimentally evaluated in test-only profile**.
  C4 rejects loader-staged false-ok in tested cases but also rejects unseeded
  legitimate CR-family calls (isolated $33 impact, not full Route A). Explicit reseed after loader
  restores success. Production adoption requires Owner judgment on §10 items,
  route-impact measurement, and contract/lifecycle decision.
- No production code changed. No ABI/gate/promotion claim.
