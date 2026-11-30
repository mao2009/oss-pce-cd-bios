# Wave6 genuine-BIOS black-box canon (2026-11-30)

- Status: **canon record, not a compatibility claim.** The project is **not yet a
  compatible System Card BIOS**; nothing below implies otherwise.
- Basis: owner permission envelope Wave6 §2 (= Wave5 §2): genuine `syscard3.pce` +
  local commercial media, read-only, CUE-explicit, finite RUN via the public
  controller API, cold/warm, local-only logs. PROHIBITED items were honored
  everywhere: no disassembly, no mutation, no injection, no proprietary bytes
  (titles, paths, hashes, sectors, audio, saves) in repo/PR, no JSR/ABI escalation,
  no gate relaxation, no main direct commit, no force-push.
- Sanitization rule for this file: media are **M0 / M1 / M2 = sorted-CUE-order
  indices only** (local correspondence, never published as identity). No title, no
  path, no hash, no sector layout appears below.
- Evidence classes are kept distinct per AGENTS.md: host-model tests, synthetic-disc
  real-core diagnostics, local commercial-disc structural observations, callable
  System Card BIOS API execution, original homebrew-disc boot, commercial-game
  compatibility. Geargrafx observations are not proof of physical hardware behavior.

## 1. Environment / SHA / producer

| Item | Value |
|---|---|
| Base ref | `e7a7726` (Merge PR #911; verified `git rev-parse HEAD` in every worktree) |
| Canon branch | `agent/wave6-genuine-canon` (sole writer: Agent L; this file is its only repo write) |
| Pinned real core | Geargrafx `b49ae82a` (per `tools/dependencies.json`; `doctor` PASS at run time) |
| Toolchain (synthetic builds) | cc65 `71746c8` (Agent D fixture builds) |
| TABLE producer | Gen3 (`tests/integration/geargrafx_table_entry_probe.cpp`, #905-integrated: exact-once budget-final drain, cap-independent 81-slot aggregation, commercial fail-closed output) |
| Input producers | `geargrafx_frame_tracer` (single press/release pair + INPUT readback + CD/HANDOFF timeline; 15 Wave6-H runs); fused probe (Agent C, synthetic-only, §8) |
| Design contract | `docs/run-button-experiment-design.md` (§4 stage conjunctions + anti-fallacy rules; §6 matrices; §10 gates) |

## 2. Run matrix (what actually ran in Wave6)

| Agent | Track | Input scope | Runs | Verdict |
|---|---|---|---|---|
| H (timing) | D, P1 | local commercial-disc structural observation, frame tracer | 15 runs: 6 controls cold + 6 RUN cold (late f6 + ready-proxy f40, 3 media) + 1 RUN warm (M2-late f6 warm2 ONLY, run W1) + 2 hold-comparison cold (M2 12f, runs H1/H2) | All PASS, gap-free exact SCSI; ring intact all 15 (overflow false, dropped 0) |
| I (IPL progress) | E, P0 | same class, 2 progressed lines only (M1-late, M2-ready) | 9 rows: M1-late cold 60/150/300/600 + M1-late warm 60f ONLY + M2-ready cold 60f ONLY + M2-ready warm 150/300/600 (n=1/cell) | All PASS, lossless core-trace + MEASURED SCSI; ring intact at 60f, window-limited ≥150f (retained absence ≠ absence) |
| J (GUI/screen) | F, P1 | normal-GUI boot attempt + screen-means survey | 0 boots (no frontend binary) | BLOCKED (frontend-missing); MCP proposal only |
| C (fused probe) | B, P0 | **synthetic fixtures only**, cue `-` HuCARD path | 1 commit `9a2bede` (2 files, +827) | Landed on `agent/wave6-fused-probe`, unmerged |
| D (fused tests) | B, P0 | **synthetic only**, same | Gen3 matrix + 40-claim fused matrix (but see §8 tally query) | PASS within synthetic scope |
| E (review) | B, P0 | read-only review of C (+D when landed) | Pass 1/2/3 | Contract-conformance confirmed; **no merge approval** |
| F (640M M1) | C, P2 | Gen3 no-input, budget 640M, medium M1 | FINAL rc 0, wall 894.5 s, media_unchanged true; attempt1 rc −15 (external SIGTERM, superseded, history only) | per-cycle ZERO_OBSERVED cold+warm (table_total 0, nontable 21947, hist[81] all-zero, valid+complete, drain present, exit budget/halt false) |
| G (640M M2) | C, P2 | Gen3 no-input, budget 640M, medium M2 | FINAL rc 0, wall 905.4 s, media_unchanged true; first attempt rc −15 (fratricide SIGTERM with F, superseded, history only) | per-cycle ZERO_OBSERVED cold+warm (table_total 0, nontable 21947, hist[81] all-zero, valid+complete, drain present, exit budget/halt false) |

Wave5 bases carried (not re-run): Gen3 no-input re-observation (Agent A + remainder):
20M / 80M / 160M × M0/M1/M2 × cold/warm, 320M × M0/M1/M2 × cold/warm, 640M × M0 ×
cold/warm — every completed cycle `table_total=0, valid=true, complete=true`
(§9). 640M × M1/M2 were already FOLLOW_UP before Wave6 (§4).

## 3. Completeness

- Covered: no-input Gen3 silence through 320M all-media + 640M M0 (Wave5 base);
  RUN timing onset on all 3 media cold (+1 warm) (H); post-CD progression on the two
  progressed lines to 600f (I); fused-probe synthetic contract + tests + review (C/D/E);
  GUI capability inventory (J).
- NOT covered: any RUN+TABLE fused genuine run (no such run exists anywhere); 640M Gen3 is COVERED (FINAL F/G rc 0, §4; first rc −15 attempts are history only, never counted); any
  screen/pixel/title observation (no means + no binary); any game-start input
  (deliberately withheld throughout); warm RUN coverage beyond one reset line per agent — specifically: H warm RUN = M2-late f6 ONLY, run W1 (no warm ready-proxy, no warm on the other two media, no warm controls); I warm = M1-late-60f-only + M2-ready-150/300/600-only; Wave5 M1 warm = control-only, Wave5 M2 warm = M2-only; F/G warm = no-input Gen3 cycles, not RUN evidence. No all-media cold+warm RUN grid exists anywhere.
- Nothing below promotes an uncovered cell to a verdict. Unseen is UNSEEN.

## 4. 640M remainder status (for #635)

- DONE (Wave5 remainder, carried): 320M M1 + M2 (rc 0, valid+complete, `table_total=0`
  both cycles, wall ~482/~489 s), 640M M0 (rc 0, `table_total=0` both cycles,
  wall ~919 s). Per-cycle (β) verdicts stand; no summation, no back-application.
- Wave6 F (640M M1) FINAL: rc 0, wall 894.5 s, `media_unchanged=true`, CAP 9-key intact, per-cycle `table_total=0 / nontable_total=21947 / table_hist[81]=all-zero / valid=true / complete=true / drain present / exit=budget / halt_confirmed=false / phase=0 / load 0/0` cold AND warm, structural APICALL 128. Attempt1 rc −15 (wall 75.1 s, external SIGTERM, zero cycle records) is superseded history, kept as `attempt1` files only.
- Wave6 G (640M M2) FINAL: rc 0, wall 905.4 s, `media_unchanged=true`, identical per-cycle values to F (`0 / 21947 / 81×0 / valid+complete / drain / budget / halt false`), structural APICALL 128. First-attempt rc −15 (35.5 s fratricide SIGTERM with F) is superseded history.
- Remainder after Wave6: **640M Gen3 matrix CLOSED — 15 runs × cold/warm = 30 RUN cycles** (13 Wave5 runs = 26 cycles + F/G FINAL = 4 cycles; 60 records incl. exact-once drains), every completed cycle (β) ZERO_OBSERVED, no summation, no back-application to Gen1/Gen2. The old-Gen2 terminal gap stays UNKNOWN; Gen3 re-acquisition never retro-determines it.

## 5. RUN repro (Agent H timing — local commercial-disc structural observation)

- Controls (no RUN), all 3 media, 8f + 60f + one 150f: **SILENT** — 0 cd events,
  `scsi_max` MEASURED 0, gap-free (`gap_frames=0, discontinuity=0, lost=0`,
  `pushed==events`, `dropped=0`).
- RUN-late (press f6, hold 2): CD **ONSET f7 (next frame)** on all 3 media, cold (R1–R3, n=1/cell; 16 cd ev f7:3+f8:13, SCSI MEASURED 12); warm evidence is a SINGLE line (W1 M2 f6h2 8f warm2 reproduces R1 onset f7, n=1; no warm late on the other two media). RUN-ready-proxy (press f40, hold 2): CD
  **ONSET f41** on all 3 media, cold 60f ONLY (R4–R6, n=1/cell; 44 cd ev f41–44, SCSI MEASURED 24; NO warm ready-proxy in H — warm ready-proxy exists only on the Agent-I M2 line, §6).
- Hold comparison (hold-2 vs hold-6 from f6, 12f): onset f7 both, structurally
  identical — hold length did not move onset within this window.
- Every run gap-free with `max_frame_scsi_events.status == MEASURED` (exact, nothing
  overwritten before reading). PASS here = bounded trace completed + schedule
  issue→reflection readback matched (`press→true, release→false`); guest-side polling
  and genuine-BIOS acceptance stay UNOBSERVABLE (no fused genuine probe; §10 links
  (c)/(d) separated).
- Causal language cap: matched-condition contrast (RUN runs show onset, controls show
  silence, n=1 per cell). Causation is HYPOTHESIS (Wave-follow-on target), never
  determined. No averaging across media or cold/warm.

## 6. Post-CD progress (Agent I IPL — same evidence class)

- Lines: M1-late `(6,p),(7,r)` and M2-ready `(40,p),(42,r)`; cold + warm-reset-f2;
  stepwise 60f → 150f → 300f → 600f (single 600f run per line, gated on new f300
  progression; M0 untouched — no all-media all-max burst).
- New progression vs shorter budgets: M1-late extends SCSI-correlated WRAM frames
  through f199 with card-RAM activity from f66–67; M2-ready extends through
  f177/225/239 with cdrom-RAM correlated loads at f100/103/141/177 and sustained
  cdrom-RAM REGION traffic.
- HANDOFF candidates (hint-only, same-run confinement, never exported): structurally
  identical candidate fields (PC-match + bank-match across all four observations;
  concrete values withheld by public-gate rule) at M2-ready f297 (warm, matches
  the Wave5 cold-f297 report as same-design contrast only), M1-late f298, M1-late
  f591 + f598. No arrival/return/SP-MPR/order gate exists in this probe, so no
  candidate is a transfer determination.
- 600f plateau: no new SCSI-correlated RAM frames after f199 (M1) / f239 + f177
  (M2); `scsi_max` stays MEASURED 24; execution demonstrably continues each frame.
  The plateau is **budget exhaustion + ring window-limit, not a stop/hang/CD-death/
  timing-failure diagnosis** (all such diagnoses UNOBSERVABLE per §4; ring dropped
  ~194k / ~13k events, so retained-window content cannot speak for the evicted
  middle). Separated verdict: core-trace lossless · SCSI-aggregate exact ·
  ring window-limited (intact at 60f, overflowed ≥150f).
- IPL determination: **UNK in every RUN run.** No INFO/BODY/IPLJMP record exists in
  the tracer; cdrom/card writes and REGION traffic are hints only; TABLE/API behavior
  under RUN input is UNOBSERVED (fused gap — no input+TABLE genuine probe exists).
  Cross-probe synthesis (RUN-run HANDOFF × no-input TABLE) is banned and was not
  performed.

## 7. GUI result (Agent J — BLOCKED + MCP proposal)

- Display server PRESENT (`:0`, 1440×900, accepts clients — read-only probes only,
  no test window opened). Reason for no GUI boot is NOT the display.
- Desktop frontend ABSENT: no `geargrafx`/`mednafen`/retroarch binary anywhere; only
  the libretro `.so` build products exist in cache; desktop-build prerequisites
  (cmake, SDL3 dev files) absent; no screenshot tooling (`grim`, `gnome-screenshot`,
  `scrot`, `magick`, `ffmpeg` all missing). **GUI boot BLOCKED (frontend-missing).**
  No emulator was started, no BIOS/disc loaded, no screen captured. This blocks
  nothing else (§11).
- Screen-observation mechanism survey (proposal only, no implementation): Option A
  desktop GUI + operator eyeball; **Option B (recommended) headless MCP
  `get_screenshot` + `controller_button`** over `--headless --mcp-stdio --portable`
  (bounded client pattern exists in `tools/mcp_checkpoint.py`); Option C libretro
  framebuffer extension; Option D second-frontend cross-check. Common guardrails:
  isolated `--portable` profile, explicit CUE, genuine BIOS from the local private
  path only, commercial pixels local-only then discarded, missing binary → BLOCKED/
  SKIP never PASS, M5 discipline on any title statement. Proposed follow-up Issue:
  **MCP screenshot observation gate (genuine syscard + explicit CUE, local-only,
  BLOCKED-without-binary)** — see §14.
- No title claim: nothing booted, nothing observed.

## 8. Fused result (Agents C + D + E — SYNTHETIC SCOPE ONLY)

- No genuine-BIOS or commercial-media execution belongs to this track by #913 design
  (separate permission envelope). Everything below is synthetic-fixture
  (HuCARD `run_input_guest.s` + fabricated labels, cue `-`) and transfers nothing to
  genuine behavior (synthetic≠commercial, emulator≠hardware).
- Agent C landed `9a2bede` on `agent/wave6-fused-probe` (2 files, +827, zero
  modifications elsewhere): Gen3-verbatim base (stepped loop, 81-slot aggregation,
  exact-once drain, commercial fail-closed) + additive input plane only — 8th argv
  `schedule` (`Np,Nr`, ≤64 events, ≤512 chars, default `-`; malformed → rc 2 before
  any guest execution), per-cycle silent `KeyReleased` baseline, loop-top public-API
  `KeyPressed`/`KeyReleased` + `IsKeyPressed` readback on `INPUT` lines sharing the
  TABLE `(cycle,step)` timeline, additive CAP keys. Step-indexed, NOT frame-indexed;
  no causality claim (probe header guards). The step-indexed INPUT+TABLE correlation
  guarantees issuance→reflection ordering within the synthetic timeline only: it
  determines neither BIOS-accept link (d) nor IPL progress, provides no per-frame
  CD timeline, and phase/load end-values are per-cycle end-state only (not a
  time series).
- Agent D validated within synthetic scope, separated by SHA: initial SHA `9a2bede` — 30/30 host tests (parser-mirror + static-contract; re-executed read-only in E pass-2) + Gen3 regression 60/60 (Gen3 file untouched by the fused diff) + full fused matrix 40 executed checks claimed on transcribed console (provenance open at that SHA); latest SHA `b8fb27e` (host-test-only fix, probe `.cpp` byte-identical) — **92/92 host OK** (fused 32/32 incl. 2 new empty-input/trailing-comma cases + Gen3 60/60, H-913a) + full fused matrix **40 executed checks** (F-01 4 + F-02 3 + F-03 3 + F-04 1 + F-05 3 + F-06 12 + F-07 4 + F-08 3 + F-09 3 + F-10 1 + F-11 1 + F-12 2; compat, press/release/hold/re-press, boundaries, budget, drain, cold/warm, cap-independence, ALLOW/DENY, leakage). **Denominator CLOSED (FU-2 resolved): static 32 `check(` call-sites (2 in loops -- F-06 malformed x8, F-07 budget x2) expand to executed 40; D M-913 tee-captured `DONE 40/40 PASS` with 0 FAIL (`/tmp/wave7/D-913pr/console.log`); E independently reproduced the 40/40 tally at `b8fb27e` (`/tmp/wave7/E-verify/console-fused-matrix.log`, byte-identical binary/fixtures). The earlier static-39 figure was an F-01 grouping undercount (3 counted instead of 4). Cite as executed 40/40 on the captured tally -- the executed-vs-static distinction stands as method (loops and `if rc==0` guards unroll differently), not as an open query.** Fixture note: `caller107.cfg` absent at base — D built on the named
  in-repo neighbor + WRAM-payload fixtures; a byte-identical caller107 rerun is
  unexecuted and NOT claimed.
- Agent E reviewed read-only in three passes: Pass 1 (C/D empty → NOT_REVIEWED, never
  PASS unseen); Pass 2 (landed C: checklist A–H PASS — verbatim base, drain intact,
  fail-closed, public-API-only, gates/leakage clean; 30/30 host tests re-executed
  read-only); Pass 3 (landed D: claims corroborated where independently checkable —
  fail-closed 0-byte logs, F-12 commercial INPUT-intact + hex-free, leakage/ALLOW-DENY
  clean, script FAILs honestly reported; TABLE/compat tallies script-parsed with
  shapes consistent). **No merge was approved by any pass; E never approves merge.**
  Non-blocking follow-ups, actual states at `b8fb27e`: **FU-1 CLOSED** (host mirror corrected for empty-input + trailing-comma, 2 new cases, 32/32 OK; C++ already fail-closed both — ground truth is D's F-06 rc-2 0-byte logs, confirmed in E-verify §3); **FU-2 CLOSED** (tee-captured `DONE 40/40 PASS`, 0 FAIL in both D and E reruns; static-32 to executed-40 accounting with F-01:4 correction — groupings resolved; the matrix verdict is tally-determined on the captured consoles); **FU-3 RESOLVED in rerun** (per-tag parsed INPUT JSON, 30 files, replaces tail-slice weakness; D PI-913 + E raw INPUT JSON); **FU-4 standing decision** (raw logs stay `/tmp`-only local-only, never published; fused filenames carry no medium identity — all fixtures synthetic). D-synthesis-landed
  closed Pass-2 MB-1; merge itself stays an owner decision outside E's seat.

## 9. TABLE API numbers / order / counts (zero / UNOBSERVED separation)

- Universe: 81 TABLE slots (`cap.table_slots=81`, `detector_valid_over_full_range=true`,
  `instruction_step=true`, `bios_loaded=true` in every completed file).
- **No-input Gen3 (Wave5 base, carried): ZERO_OBSERVED per completed cycle** under the
  (β) rule (`valid && complete-lossless(drain-inclusive) && table_total==0`):
  all 81 `counts[]` entries 0 in every completed cold AND warm cycle independently;
  order vacuous (zero events ⇒ no DETAIL sequence/distribution/periodicity observable);
  window-exterior DETAIL order UNOBSERVABLE by construction. Same-run CD fields:
  `phase=0, load_sector=0, load_count=0` every completed cycle (`APICALL=128` is a
  cap-level structural constant, not a TABLE event). The same-run CD fields are
  per-cycle end-state values only, not a time series; no within-cycle transition is
  observable from Gen3 output. No-input IPL status is UNK by means (no screen/fused
  path); per-cycle zeros are a TABLE-silence reference only, never an IPL
  determination. Nontable totals grow with budget
  per-budget-contrast only (702 / 2758 / 5499 / 10982 / 21947 at 20M/80M/160M/320M/
  640M-M0; RUN `dropped` 638/2694/5435/10918/21883) — never summed across budgets,
  media, or cycles; never back-applied to Gen1/Gen2.
- **Under RUN input: TABLE behavior is UNOBSERVED (fused gap), not zero.** No
  RUN+TABLE fused genuine run exists; in-run TABLE is UNOBSERVABLE for every RUN run
  in H and I. The no-input zeros above are a separate-run reference and are NEVER
  combined with RUN runs into a causal or silence claim.
- **Under 640M M1/M2: FINAL TABLE numbers exist** (F+G rc 0; per-cycle `0 / 21947 / 81×0 / valid+complete`, §4). Nothing is interpolated beyond the measured cycles.

## 10. Stage verdicts (experiment-design §4 conjunctions)

Legend: OBS = conjunction met · NOTOBS = exercised but not detected (not a
non-occurrence proof) · UNK = unknown · UNOBS = unobservable with current means ·
N/A = link not applicable. (c) guest-read link is synthetic-fixture-only → N/A for
all genuine runs. (d) BIOS-accept link: no fused genuine probe → UNK everywhere.

| Evidence class | BIOS_BOOT | SYSTEM_CARD_READY | RUN_INPUT_ACCEPTED (a/b/c/d) | CD_ACCESS_STARTED | IPL_PROGRESS | GAME_CONTROL_TRANSFER | GAME_TITLE_OBSERVED | GAME_STARTED |
|---|---|---|---|---|---|---|---|---|
| Gen3 no-input (Wave5 base) | OBS (execution advances; nontable>0; reason=budget) | UNK/UNOBS (no screen means) | N/A (schedule `-`) | NOTOBS (phase=0/load 0/0, lossless) | UNK by means (no INFO/BODY/IPLJMP/TABLE in window; no screen/fused path, so silence is not a determination) | UNK (no HANDOFF fields) | UNK/UNOBS (M5 unmet; G5_OBSERVED=false) | UNK/BLOCKED |
| H controls | OBS | UNK/UNOBS | N/A | NOTOBS (exact, MEASURED 0) | UNK | UNK | UNK/UNOBS | UNK/BLOCKED |
| H RUN measured cells (R1–R6 cold all-media + W1 M2-late warm2 only + H1/H2 M2 hold cold only; n=1/cell) | OBS | UNK/UNOBS | OBS/OBS/N/A/UNK | OBS (onset next frame + gap-free MEASURED SCSI; WRAM corr supporting, reported per run, not required) | UNK (hint only) | UNK | UNK/UNOBS | UNK/BLOCKED |
| I RUN extended (M1-late, M2-ready) | OBS (incl. through 600f) | UNK/UNOBS | OBS/OBS/N/A/UNK | OBS + extension (corr through f199 / f239+f177) | UNK (hint only) | UNK (HANDOFF candidates = same-run hints, never determinations) | UNK/UNOBS | UNK/BLOCKED |
| Fused synthetic (C/D) | n/a (HuCARD fixture) | n/a | issuance→reflection only (no (d), no IPL determination) | Gen3-depth only (PHASE + end-state) | n/a (no IPL determination) | n/a | n/a | n/a |
| GUI (J) | NOT_RUN | BLOCKED (no binary) | NOT_RUN | NOT_RUN | NOT_RUN | NOT_RUN | UNK/UNOBS | NOT_RUN |

Refused determinations (anti-fallacy compliance): INPUT readback ⇒ guest-read ⇒
BIOS-accept is NOT chained; single-run `scsi_max` not promoted beyond its gap-free
window; cdrom/card writes and REGION traffic not promoted to IPL_PROGRESS; HANDOFF
candidates not promoted to transfer and never exported cross-run; M5 conjunction
欠落 ⇒ no title/started claim; control silence and the 600f plateau not promoted to
hang/CD-death/timing-failure; nothing averaged across media or cold/warm; Gen1/Gen2
never mixed with Gen3; `dropped` (record-window truncation) never worded as
invalidating drain `complete=true` (lossless Gen3 aggregation).

## 11. Unobserved / unobservable / BLOCKED inventory

- UNOBSERVED (ran or could run, not detected / not yet run): TABLE order under any
  condition (zero events); DETAIL distribution beyond `counts[81]`; 640M M1/M2 TABLE are OBSERVED FINAL (F/G rc 0, per-cycle 0/21947/81×0/valid+complete/drain, §4 — not pending); warm coverage beyond one reset line per agent; re-press on
  genuine media (tracer supports one pair; not needed — first press sufficed).
- UNOBSERVABLE (no current means): menu/ready screen content and timing; genuine
  RUN acceptance/processing (needs fused genuine probe); input→CD→TABLE→transfer→
  title causal proof (needs same-run evidence); full-range TABLE silence for old
  generations; warm-reset-frame SCSI attribution; gap/discontinuity-frame exact SCSI
  maxima; medium-specific non-TABLE branch absence; hang/CD-path-death/timing-failure
  diagnosis; BIOS→game transfer determination; title (M5 conjunction unmet by
  design); game start (S7 unmet, input unpermitted, no in-game observation means);
  reference ABI (all slots).
- BLOCKED (permission/environment, not failure): GUI boot (no frontend binary);
  game-start input (withheld by stop rule); 640M M1/M2 need no completion (both FINAL rc 0, first rc −15 attempts history only, §4); any merge of C/D or wave-level conclusion (owner decision
  + re-review outstanding).

## 12. Compat suggestions — hypotheses H1–H5 carried, no ABI promotion

All priorities are hypotheses for follow-on matrices to test. None promotes any slot
to API_ENTRY-confirmed, ABI VERIFIED, or release-relevant. Order changes require
same-run structural evidence not present in these inputs. Genuine-observed TABLE
coverage is 0/81 slots with nonzero counts, so no observed slot→implementation
mapping exists; the mapping is empty and existing compat priority/order is retained
for lack of contrary observed evidence.

| Priority | Hypothesis | Would-be evidence (same-run only) | Status |
|---|---|---|---|
| H1 (highest) | No-input baseline stays TABLE-silent through 640M; RUN input is the variable that may elicit first nonzero TABLE slots | Same-run correlated observation: schedule → INPUT readback → genuine behavior change → nonzero `counts[slot]` + phase/load advance within one run | UNTESTED (RUN half missing; baseline half exists) |
| H2 | If RUN elicits TABLE activity, lowest-numbered IPL-adjacent slots appear before higher slots (order hypothesis only) | Same-run DETAIL order showing slot-first-appearance sequence in a lossless window | UNOBSERVED (zero events; not a claim about slot numbering) |
| H3 | CD_ACCESS_STARTED (phase/load advance) precedes first TABLE event rather than following it | Same-run phase/load transition + first TABLE event co-timestamped with gap-free window | UNOBSERVED (phase=0, load 0/0 throughout no-input) |
| H4 | Cold/warm divergence appears only after input or CD advance, not in the silent baseline | Same-run cold-vs-warm structural divergence co-located with first nonzero TABLE or phase change | UNOBSERVED (cold/warm identical while silent) |
| H5 (lowest) | Cross-media slot/order differences, if any, emerge only after control transfer begins | Same-run slot+order+HANDOFF-hint triple within one run per medium | UNOBSERVED (no slots; HANDOFF hints only) |

HANDOFF note: any future HANDOFF-pattern fields remain reference candidates (mapped
WRAM PC + recent WRAM update, warm-reset frames excluded), never transfer proof
alone. H3 and H5 evidence requirements are separated: H3 needs phase/load + first-
TABLE co-timestamp only (no HANDOFF field); H5 needs slot+order+HANDOFF-hint triple
only (no phase/load transition); neither subsumes the other, and a HANDOFF hint
alone never constitutes transfer proof. Title note: any future title claim requires the M5 full conjunction
(`--title-observed` + `--title-basis` + `--title-evidence` JSON + cold/warm agreement
+ sanitizer pass); bare observation stays CLAIMED_UNVERIFIED.

## 13. Fact vs hypothesis ledger

- FACT (ran, lossless or exact): control silence all-media cold 8f/60f (H, n=1/cell); RUN onset next-frame
  on all 3 media cold (late f7 / ready-proxy f41) + SINGLE-line warm repro (M2-late warm2, run W1; n=1) (H); extension cutoffs f199 / f239+f177 with MEASURED
  SCSI aggregates (I); HANDOFF-candidate field equality across lines/frames (I, hint
  only); 600f continued execution with plateau (I); Gen3 per-cycle zeros with
  valid+complete (Wave5 base); fused synthetic contract conformance incl. 92/92 host at `b8fb27e` (C/D/E; fused 32/32 incl. 2 new + Gen3 60/60; fused-matrix tally closed: tee-captured DONE 40/40 in D and E reruns); GUI BLOCKED reason frontend-missing with display present (J);
  640M M1+M2 FINAL rc 0 with media unchanged (F wall 894.5 s; G wall 905.4 s; per-cycle 0/21947/81×0/valid+complete/drain/budget).
- HYPOTHESIS (follow-on targets, undetermined): RUN input causes CD onset (H1-adjacent;
  contrast only, n=1/cell); a common late-stage WRAM location is reached under both
  progressed schedules (I HANDOFF field equality); hold length irrelevant to onset
  (one comparison); silent-baseline-then-RUN-elicits-TABLE ordering (H1–H5).
- Explicitly NOT claimed: RUN acceptance by the BIOS; IPL progress beyond hints;
  control transfer; title; game start; hang/death/failure diagnoses; any ABI slot;
  any cross-budget/cross-media/cross-generation merged value.

## 14. Follow-up issues

- **#913 (fused probe):** C landed (`9a2bede`), D landed synthetic validation, E
  pass 1–3 confirm contract-conformance with no merge approval; fix `b8fb27e` (host-test-only, probe byte-identical) verified by D-913pr + E-verify reruns. Non-blocking
  FU-1 CLOSED (mirror correction + 2 cases, 32/32), FU-2 CLOSED (tee-captured DONE 40/40 in D and E reruns; static-32 to executed-40 with F-01:4 correction), FU-3 RESOLVED in rerun (per-tag parsed INPUT JSON, 30 files), FU-4 standing decision (raw logs `/tmp`-only local-only).
  Merge remains an owner decision on the normal review/CI path. No genuine/
  commercial validation may ride this PR (separate permission envelope).
- **#635 (Gen3 matrix remainder):** CLOSED — 640M M1 (FINAL rc 0, wall 894.5 s) + 640M M2 (FINAL rc 0, wall 905.4 s); 15 runs x cold/warm = 30 cycles, every completed cycle per-cycle ZERO_OBSERVED (valid+complete, 0/21947/81×0/drain/budget); first rc −15 attempts history only, never counted; FINAL comment posted on #635; everything else in the Gen3 matrix was already
  complete with per-cycle ZERO_OBSERVED verdicts.
- **GUI-screenshot proposal (new Issue, J §3):** MCP screenshot observation gate
  (genuine syscard + explicit CUE, local-only, BLOCKED-without-binary), with Options
  A/C/D recorded as alternatives and M5 + local-only guardrails attached. Default:
  proposal, no implementation.
- Standing: any future long-budget tracer work must rely on lossless fields or
  segmented budgets (ring cap 256 overflows by 150f on progressed lines); do not
  extend blind frame counts for title (UNOBSERVABLE — needs M5-grade screen path +
  separate game-start input permission).

## 15. Gates (all reaffirmed, none relaxed)

- Reference JSR: **0/81**. Genuine ABI VERIFIED: **0/81**. Observation ≠ verification.
- `release_eligible=false` — unchanged; no release implication from any PASS above.
- `G5_OBSERVED=false` — unchanged; no title/boot-success claim from INPUT readback,
  TABLE activity, or budget consumption.
- ALLOW/DENY ledgers — unchanged by every diff in this wave (C: zero gate-vocabulary
  hits outside its own `assertNotIn` checks; D: token scans PASS; no gate-file paths
  in any diff).

## 16. Residual risks / provenance

- R1 (timing proxy): ready-f40 press frame is arbitrary absent screen state; late-f6
  works on two lines but early-f2 presses are inert in-window (Wave5 base).
  Latch-vs-poll UNKNOWN; schedule window fixed by structural divergence only.
- R2 (fused gap, blocking for IPL determination): input→CD→TABLE→transfer→title
  chain cannot be closed with current genuine probes; a fused genuine input+TABLE
  run is the only path to link (d) and any IPL determination. Until then IPL stays
  UNK by means.
- R3 (retention): `--events` 256 overflows by 150f on progressed lines; long runs use
  lossless fields only (as done here) or segmented budgets.
- R4 (640M fragility, recorded): both 640M Wave6 FINALs succeeded only after an rc −15 fratricide-SIGTERM attempt (F 75.1 s; G 35.5 s; broad `pkill -f` suspected, solo pkill-free retry rc 0) — any future 640M work must use pkill-free solo runs with narrow process targeting, decided by its owner, never by promoting partial logs.
- Raw evidence lives ONLY under `/tmp/wave6/{H-timing,I-ipl,J-gui,C-fused,D-test,
  E-review,F-640m1,G-640m2}/` and `/tmp/wave5/` bases (local-only; filenames under
  H/I/J carry medium abbreviations and are therefore gated — never republished).
  This canon cites counts/frames/codes/indices only. Repo `git status` clean except
  this file; media `lstat` before==after everywhere measured (UNCHANGED).
