# Round60-S — $4A causal packet: why normal DEV traps at `api_unimplemented`

Status: **causal chain CONFIRMED (one mechanism correction, §2.3).**
Scope: source-level confirmation at HEAD `5ad31d2b` ("test(stage6): reflect
slot $02 CD_BASE now returns; new first blocker $4A"). No code change made by
this packet. No local/private media, no emulator run, and no Geargrafx
re-observation were performed for this packet; the runtime halt is confirmed
structurally (generated table + built labels in the worktree) and against the
already-published sanitized observations cited in `docs/84-4a-contract.md`.
This project is not a compatible System Card BIOS; genuine `$4A`
(`KEY_BIOS / EX_MEMOPEN`, slot 74 / `$4A`, table `$E0DE`) semantics remain
UNKNOWN, `release_eligible=false`, and no DEV_CALLABLE claim is made here.

## 1. Verdict summary

| # | Supervisor trace claim | Verdict |
| --- | --- | --- |
| 1 | `implemented_slots()` (`tools/api_halt_classify.py:44`) = glob `src/overrides/slot_XX.s` | **CONFIRMED** — `tools/api_halt_classify.py:21,44-58` (strict `slot_([0-9A-F]{2}).s`, slot > 80 is an error). Returns 34 slots at HEAD; `0x4A ∉` set, `0x1D ∉` set (run §5). |
| 2 | No `slot_4A.s` / `slot_1D.s` exists | **CONFIRMED** — `ls src/overrides/` (34 files, neither present); pinned by `tests/host/test_slot02_return_experiment.py:56-58` (`slot_4A.s` absent) and `tests/host/test_bm_files_contract.py:30` (`slot_1D.s` absent). Ledger agrees: `spec/dev_implementations.json` id 74 and id 29 both `implementation: null`, `state: NOT_READY`. |
| 3 | `ex_memopen` body (`src/ex_memopen.s`) linked only by experimental builder (`tools/build_experimental_bios_boot.py`, `_SLOT4A_PATCH_LABELS`), patching the `api_slot_4A` stub in G5/experimental builds | **CONFIRMED with correction** — the constants/helper live in `tools/build_experimental_bios_boot.py:93-94,319-344`, but the actual invocation is in the G5 2-base builder, `tools/build_ipl_loader_g5_2base.py:906-908`, only when `cd_4a == "experimental"` (default `"stub"`: `:571`, source added only then: `:518,534,709-710,746-747,838`). Mechanism correction: `_redirect_slot4a_to_body` redirects the **$E0DE table entry** (3·$4A) from `JMP api_slot_4A` to `JMP ex_memopen_entry` (`:336-340`); it does not patch the stub bytes themselves, and it fail-closes unless the table still holds the stub and the BOOT body starts `PHP,PHA` (`08 48`, `:342-343`). Within `build_experimental_bios_boot.py` itself the $4A redirect is defined but not called (only `_redirect_slot33_to_body`/`_redirect_slot03_to_link` are called there, `:1268-1270`). |
| 4 | Normal DEV (`build_rom` `overrides()`) therefore traps $4A at `api_unimplemented` (Geargrafx: x=$4A, pc=$E1EB) | **CONFIRMED structurally** — `tools/build_rom.py:190-203` (`overrides()` = `slot_*.s` glob), `:421-441` (`render_table`: slot not in overridden set ⇒ `ldx #$XX; jmp api_unimplemented`, `:435`; shared `api_unimplemented: bra @halt`, `:440`). `--check-source` prints `47 fail-closed stubs, 34 override(s)` (§5). Current built DEV labels agree: `api_slot_4A = $E1D2`, `api_unimplemented = $E1EB` (worktree `build/debug/bios-dev/dev.lbl:76,83`; generated `api_table.s:370-373`). Caveat: `$E1EB` is a build-layout address, not an invariant — older inventories place the stubs elsewhere (e.g. `docs/research/r49-bank0-api-inventory.md:169` lists the $4A fallback at `$E204` in that layout). The classifier maps a RUN with reason `api_unimplemented`, pc = stub, x = slot to `API_UNIMPLEMENTED_HALT` (`tools/api_halt_classify.py:65-89`). The Geargrafx run itself was **not re-run** here (SKIP, scoped out); published first-stop observations of exactly this shape are in `docs/84-4a-contract.md` S7 (`:19`): `$02->$33->$4A` and `$1E->$4A` stub halts. |
| 5 | W5 findings in `docs/84-4a-contract.md`: preservation-only shape + MPR1 gate with 6 stack bytes before the gate (`src/ex_memopen.s`) | **CONFIRMED** — contract §D: `docs/84-4a-contract.md:53` ("6 stack bytes already written — so it is NOT a safe refusal") and `:55` (preservation-only return, forced-refusal tests keep a valid stack). Body: `src/ex_memopen.s:17-24` (precondition/BLOCKED statement), `:95-106` (`php/pha/phx/phy` at 96-100, `tma #$02`/`cmp #$F8`/`bne @refuse` at 101-106). Same pin in `spec/c3_static_contracts.json:155`. |

## 2. Causal chain (file:line)

Normal DEV path — every step is fail-closed by construction:

1. **Slot universe:** 81 slots, id 74 = `KEY_BIOS / EX_MEMOPEN`
   (`spec/api_slots.json:303-306`).
2. **DEV implementation ledger is the filesystem:**
   `tools/build_rom.py:190-203` — `overrides()` returns
   `{slot: src/overrides/slot_XX.s}`; `tools/api_halt_classify.py:44-58` is
   the same ledger read-side. No `slot_4A.s` ⇒ $4A ∉ overridden set.
3. **Table generation:** `tools/build_rom.py:421-441` — for each slot not in
   the overridden set it emits `.export api_slot_XX` + `ldx #$XX` +
   `jmp api_unimplemented` (`:434-435`); `api_unimplemented` is the shared
   non-returning `bra @halt` (`:440`). The table entry at `$E0DE` (3·74)
   therefore reads `JMP api_slot_4A -> LDX #$4A -> JMP api_unimplemented`.
   `build()` (`:999-1026`) and `assemble_api_objects()` (`:313-377`) link
   only the generated table plus `src/overrides/slot_XX.s` objects (and
   declared multibank dispatchers); `src/ex_memopen.s` is never an input.
4. **Runtime consequence:** a caller `JSR $E0DE` lands in the stub, X is
   overwritten with `$4A`, and control never returns — observed as
   `x=$4A, pc=api_unimplemented` (`$E1EB` in the current built layout).
   This is by design for every unimplemented slot (47 of 81 at HEAD), not a
   $4A-specific defect.
5. **Experimental-only detour (does not reach DEV):** the preservation body
   `src/ex_memopen.s` (export `ex_memopen_entry`, `:93`, BOOT segment) is
   assembled only in G5 images with `cd_4a="experimental"`
   (`tools/build_ipl_loader_g5_2base.py:518,838`), and the $E0DE table entry
   is redirected to it fail-closed
   (`tools/build_experimental_bios_boot.py:319-344`, called at
   `tools/build_ipl_loader_g5_2base.py:906-908`). Default `cd_4a="stub"`
   (`:571`, documented `:595-598`) keeps the table on the stub — including
   the default 2-base image in which the published stub halts were observed.

## 3. MPR1 safety assessment

**Finding: the in-body gate is not, and cannot be made into, a safe refusal
for `MPR1 != $F8`. CONFIRMED (W5 correct).**

- Entry contract is a **caller obligation**: `MPR1=$F8`, stack in work RAM,
  IRQs masked (`src/ex_memopen.s:12-15`). Both published commercial entries
  satisfy it (`docs/84-4a-contract.md:19`, S7). `MPR1 != $F8` is explicitly
  OUT OF CONTRACT / BLOCKED (`src/ex_memopen.s:17-24`;
  `docs/84-4a-contract.md:53`).
- By the time the gate compares, **6 stack bytes are already written**:
  the table `JSR` pushed a 2-byte return address, then `php/pha/phx/phy`
  (`src/ex_memopen.s:96-100`) precede `tma #$02`/`cmp #$F8` (`:101-106`).
  If the stack page is not backed by work RAM under the actual mapping,
  those writes — including the JSR's own — have already gone to the wrong
  place before any check executes. The `@refuse` path (`:114-121`, SEC +
  restore) is therefore only meaningful for the synthetic forced-refusal
  tests, which retain a valid `MPR1=$F8` stack (`docs/84-4a-contract.md:55`);
  it proves the experimental Carry signal under a safe stack, nothing about
  invalid mappings.
- **Reordering the gate first does not fix this:** (a) the 2-byte JSR push
  precedes every body instruction regardless; (b) `TMA`/`CMP` clobber A and
  flags, which the preservation contract must save first — a check-first
  body either destroys entry state or still pushes before checking;
  (c) the redirect helper pins the `PHP,PHA` prologue fail-closed
  (`tools/build_experimental_bios_boot.py:342-343`), so a reordered body
  breaks the experimental wiring contract and its mutant tests. A safe
  refusal would require validation **before the caller's JSR**, i.e. in the
  caller — outside this body's control (`src/ex_memopen.s:22-24`).

Classification: `MPR1=$F8` entry = OBSERVED + DOCUMENTED discipline;
any `MPR1 != $F8` execution = BLOCKED/unproven, never a safe rejection.

## 4. Classification-independent step: existence proof (none)

Claim: **no step exists that is simultaneously (i) classification-independent,
(ii) safe, and (iii) changes the normal-DEV $4A outcome.** Proof from §2:

- The DEV $4A outcome is a function of exactly one thing: membership of
  $4A in `overrides()` (`tools/build_rom.py:190-203,421-441`). Changing the
  outcome requires adding that membership — i.e. creating
  `src/overrides/slot_4A.s` exporting `api_slot_4A` — or special-casing $4A
  in `render_table`/`assemble_api_objects`/`build`. The former **is** the
  Owner O-01 decision (promote the preservation-only, genuine-ABI-UNKNOWN
  body to a DEV slot); the latter is the same promotion disguised as builder
  logic and bypasses the ledger/tests that pin absence
  (`tests/host/test_slot02_return_experiment.py:56-58`). Either way the
  classification decision (is a preservation-only UNKNOWN-ABI return an
  acceptable DEV `$4A` service, under what MPR1 precondition?) is made, not
  avoided.
- Steps that do not touch DEV membership provably leave DEV bytes unchanged:
  editing `src/ex_memopen.s` (not a DEV link input, §2 step 3), editing the
  experimental builders, editing `tools/api_halt_classify.py`, or editing
  docs — none alters the generated DEV table. A gate reorder in
  `ex_memopen.s` additionally fails (ii): it cannot achieve safe refusal
  (§3) and breaks the pinned prologue.
- Therefore the only classification-independent safe actions are
  documentation/measurement — this packet is one. Any RED/GREEN code step
  must wait for the Owner decision in §5 (the packet's "no code changes"
  branch). Note: the label "O-01" is the task-supplied name for this
  decision; `grep -rn "O-01" docs/` finds no in-tree definition at HEAD.

## 5. Owner decision options

| | A. Link as DEV `slot_4A.s` | B. Keep experimental-only (status quo) | C. Fix gate first, then decide |
| --- | --- | --- | --- |
| DEV $4A outcome | Returns via preservation-only body; first stop moves past $4A (published simulated continuations then reach the next blockers, e.g. $25/$1C — not genuine progress proof) | Unchanged: stub halt at $4A in DEV and default 2-base; opt-in experimental images unchanged | Unchanged until A or B is chosen; gate work alone does not unblock DEV (§4) |
| MPR1 risk | Accepts `MPR1=$F8` as a DEV caller precondition (observed on the two published paths only); invalid-mapping calls remain BLOCKED, never safely refused (§3) | No new exposure; precondition stays experimental-only | Cannot deliver a safe in-body refusal (§3); only achievable scope is caller-side precondition documentation/tests, which already exist (`docs/84-4a-contract.md:53-55`) |
| ABI claim risk | Highest: must record a DEV-only project contract (`EX_MEMOPEN_PRESERVE_V1`) with genuine ABI still UNKNOWN, ledger id 74 `implementation` set but state stays NOT_READY until approval — same pattern as other DEV overrides. Must not imply genuine/DEV_CALLABLE | None; current EXPERIMENTAL labeling (`src/ex_memopen.s:1-6`, `spec/c3_static_contracts.json:155`) stays accurate | Low if scoped to tests/docs; high if it pretends to make invalid-MPR1 calls safe |
| Work if chosen | New `src/overrides/slot_4A.s` (cannot be a verbatim copy: export `api_slot_4A`, segment/link placement incl. multibank map check at `tools/build_rom.py:1015-1021`, capacity), ledger + c3 contract updates, deliberate updates to absence-pinning tests, synthetic + (separately permitted) real-core evidence. Size/capacity resolved by bank placement per AGENTS.md, not byte-shaving | None | Bounded experimental-body/test work only; still leaves the A/B decision open |
| Reversible | Yes (remove file), but DEV ROM bytes change for all consumers | n/a | Yes |

Recommendation recorded for the Owner (not a decision by this packet):
**B until O-01 is ruled; if A is chosen, rule explicitly that `MPR1=$F8` is
an accepted DEV caller precondition (option C collapses into A), because C
as a standalone prerequisite cannot produce a safe refusal.**

## 6. Validation performed (this packet)

- Read/audited: `tools/api_halt_classify.py`, `tools/build_rom.py`
  (`overrides`, `render_table`, `assemble_api_objects`, `build`),
  `tools/build_experimental_bios_boot.py`, `tools/build_ipl_loader_g5_2base.py`,
  `src/ex_memopen.s`, `docs/84-4a-contract.md`, `spec/api_slots.json`,
  `spec/dev_implementations.json`, `spec/c3_static_contracts.json`.
- `implemented_slots()` → 34 implemented, `0x4A`/`0x1D` absent;
  id 74/id 29 ledger entries `implementation: null`.
- `python3 tools/build_rom.py --check-source` → `PASS: 81 ordered entries,
  47 fail-closed stubs, 34 override(s)`.
- `python3 -m unittest tests.host.test_slot02_return_experiment
  tests.host.test_bm_files_contract` → 102 tests OK (absence pins hold).
- Built-label cross-check: `api_unimplemented = $E1EB`,
  `api_slot_4A = $E1D2` in worktree `build/debug/bios-dev/dev.lbl`.
- NOT RUN: any emulator/Geargrafx run, any private-media test (skipped by
  scope; `rom/` not consulted), any DEV ROM rebuild. No RED/GREEN cycle —
  no code changed, per §4.

Residual risks: `$E1EB` is layout-dependent (see §1 #4); the S7/S8
observations behind the preservation shape are path-specific (two call
paths) and do not generalize (`docs/84-4a-contract.md:33,55`); promoting the
body (option A) without further genuine observation would still leave the
genuine ABI UNKNOWN.
