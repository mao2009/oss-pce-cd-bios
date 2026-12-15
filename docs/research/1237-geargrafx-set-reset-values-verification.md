# #1237 Geargrafx re-pin candidate verification: MCP `set_reset_values`

Date: 2026-12-15
Status: **BLOCKED for the re-pin.** The feature was verified on the candidate,
but the repository's pinned verification-only core patches do not apply to it,
so the Required-CI core path cannot be validated. The pin is unchanged.

Scope: this document records candidate verification only. It does not change
the pinned Geargrafx revision, Required CI, the verification environment, any
ABI verification state, any ALLOW/DENY decision or any release gate.
Geargrafx observations are emulator evidence, not proof of physical PC Engine
or System Card behavior.

## 1. Comparands

| Role | Revision | Notes |
| --- | --- | --- |
| Current pin | `b49ae82a012eade566d72e9d61c9d95a5caa4da3` | `1.8.2-10-gb49ae82`; MCP reports 87 tools and no `set_reset_values` |
| Candidate chosen | `0a74ecf7398a798f8b426818518ef0147fc6eced` | `1.8.10-31-g0a74ecf`; adds `set_reset_values`; MCP reports 91 tools |
| Later `origin/main` inspected | `38513a7c33955dc417ecf3f7fb89fb3d68d1fb81` | Four commits after the candidate: third-party notices, per-VDC sprite setting, automatic save/load state, MCP HTTP log level |

`git log -S'set_reset_values'` attributes the tool to `0a74ecf` itself. The
later main commits do not touch reset values or the MCP reset path, so the
minimal feature commit was chosen rather than newer main. The candidate is
179 commits after the pin; it is not a narrow cherry-pick.

Upstream: <https://github.com/drhelius/Geargrafx> (GPL-3.0). The upstream
`LICENSE` is byte-identical between the pin and the candidate.

## 2. Build environment

- SDL3 was built from source at `release-3.2.28`; the checked-out revision was
  `7f3ae3d57459e59943a4ecfefc8f6277ec6bf540`, matching the expected revision in
  the repository documentation.
- The libretro core and the standalone/desktop binary were built for the pin
  and for the candidate from clean trees. Every binary used below is identified
  by its source revision and was built for this investigation.
- No `./rom/`, commercial ROM/CD image, System Card firmware, save or secret
  was used. The CD tests used the project's synthetic CUE/BIN fixture generated
  by `tools/make_cd_image.py` and the original DEV ROM loaded as a System Card
  stand-in. That ROM is not a genuine System Card and is not compatible.

## 3. Real MCP surface at the candidate

`tools/list` at `0a74ecf` returns 91 tools (the pin returns 87). The
`set_reset_values` entry has no required fields and
`additionalProperties: false`:

```json
{
  "name": "set_reset_values",
  "title": "Set Reset Values",
  "inputSchema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "restore_config": {"type": "boolean"},
      "registers": {"type": "string", "enum": ["random", "zero", "ones"]},
      "mpr": {"type": "string", "enum": ["random", "zero", "ones"]},
      "ram": {"type": "string", "enum": ["random", "zero", "ones"]},
      "card_ram": {"type": "string", "enum": ["random", "zero", "ones"]},
      "arcade_card_ram": {"type": "string", "enum": ["random", "zero", "ones"]},
      "color_table": {"type": "string", "enum": ["random", "zero", "ones"]},
      "scsi_read_delay": {"type": "string", "enum": ["random", "zero"]}
    }
  }
}
```

The tool returns all seven modes on every call, even with an empty argument
object. Omitted fields keep their current value; `restore_config: true`
reloads the configured defaults before any supplied mode is applied.

## 4. Observed behavior

HuCARD fixture (`build/debug/smoke-test-not-bios.pce`) unless stated otherwise.
"cold" is the reset performed by `load_media`; "warm" is `debug_reset` after a
load. Both were measured for each mode.

| Field | Probe | Result |
| --- | --- | --- |
| `registers` | zero / ones | PASS. zero: A=X=Y=S=`00`, SP=`2100`, P=`04`; ones: A=X=Y=S=`FF`, SP=`21FF`, P=`C7`. Warm reset reproduced the same values. |
| `mpr` | zero / ones | PASS. zero: MPR0-7 all `00`; ones: MPR0-6 `FF`, MPR7 `00` (MPR7 always starts at zero). |
| `ram` | zero / ones | PASS. SYSTEM RAM read `00`/`FF`; CD-ROM RAM also read `00`/`FF` with the synthetic CD loaded. |
| `card_ram` | zero / ones | PASS (CD media). Super CD-ROM card RAM (192 KiB area) read `00`/`FF`. The plain HuCARD fixture exposes no card RAM. |
| `color_table` | zero / ones | PASS. 9-bit palette entries read `0000`/`01FF`. |
| `arcade_card_ram` | zero / ones | SCHEMA PASS, BEHAVIOR NOT OBSERVED. The mode is accepted and echoed, but the runtime memory effect could not be read back. |
| `scsi_read_delay` | zero / random | SCHEMA PASS, BEHAVIOR NOT OBSERVED at runtime. The mode is accepted and echoed. |
| persistence | set zero, load; set ones, load | PASS. Each media load used the value set most recently, without a separate reset. |
| `restore_config` | after zero modes | PASS. Returned the configured defaults (registers/MPR/color table/SCSI random, RAM/card/arcade zero in this build's portable config). |
| default/random initialization | explicit random all | PASS. Consecutive cold and warm resets produced different registers, MPR and palette values; MPR entries were non-zero. |

### Why two behaviors were not observed

- **Arcade Card RAM.** The portable config option `CDROMType=3` was written and
  read, but headless mode never applies it: `get_media_info` still reported
  `Super CD-ROM²`, `is_arcade_card` was false, and no Arcade Card RAM area was
  exposed by `list_memory_areas`. The setting is applied only by the GUI path,
  which headless mode does not run. This is an upstream headless limitation; no
  emulator code was patched to work around it.
- **SCSI initial read delay.** With the synthetic CD and DEV ROM loaded, a
  bounded 180-frame `debug_step_frame` run with SCSI trace filters produced no
  SCSI trace entries for either `zero` or `random`, so no first-read timing
  could be compared. Source inspection confirms the mapping: the desktop layer
  passes `0` for zero and `-1` for random, and `ScsiController::Reset` uses it
  for the initial read-phase cycle count (zero = 0 cycles, random = a random
  value up to the configured maximum). That is source-level confirmation, not a
  runtime measurement.

## 5. Regression comparison

| Check | Pin `b49ae82` | Candidate `0a74ecf` | Difference |
| --- | --- | --- | --- |
| libretro core build | PASS | PASS | none |
| standalone/desktop build with SDL3 | PASS | PASS | none |
| MCP `initialize` + `tools/list` | PASS, 87 tools | PASS, 91 tools | superset; `set_reset_values` is new |
| `geargrafx_smoke.py` (pin-named TOOLS_DIR) | PASS | FAIL | identity check only: the core reports the candidate revision, not the pin |
| `geargrafx_smoke.py` (candidate-named TOOLS_DIR) | n/a | PASS | two cold starts and warm resets, marker/TAM/TMA/TII, negative mutation |
| `make integration` | PASS (exit 0) | BLOCKED | smoke passed, then `block-write-guard` could not build |
| Eight libretro harnesses (`ex_binbcd`, `ex_rnd`, `ma_div16s`, `ma_div16u`, `ma_mul16u`, `ma_mul8s`, `ma_mul8u`, `bcdbin_conditions`) | PASS 8/8 | FAIL 8/8 strict | every failure is the same pin-revision identity check; with only that check relaxed to the candidate revision, all 8 pass functionally |
| `python -m unittest discover -s tests/integration` with candidate core | not rerun | PASS | 893 tests OK, 1 skipped |
| `make test` (host-only suite) | FAIL | FAIL | 20 pre-existing failures in linker/diet/dispatcher host tests, unrelated to Geargrafx; the run was on a clean branch before any change |

The only behavioral differences found are the intended MCP reset controls; no
existing core behavior regression was observed in the checks that could run
against the candidate.

## 6. Re-pin blocker

`make integration` against a candidate-based `TOOLS_DIR` (built exactly as
`tools/setup.py` builds the pin) fails at the first verification-only patch:

```text
FAIL/BLOCKED issue-367 block write guard: BLOCKED: probe build failed (exit 1):
patch -p1 --batch --forward -d .../patched -i .../patches/geargrafx-b49ae82-block-write-guard.patch
make[1]: *** [Makefile:150: block-write-guard] エラー 1
```

The patch is written against `b49ae82`; upstream changed the block-transfer
code around it. `geargrafx-b49ae82-stack-access-guard.patch` also fails one
hunk against the candidate. These patches are verification-only hooks used by
Required-CI harnesses, and the harness constants, patches and recorded
expectations are all pin-coupled. Making the re-pin safe therefore requires:

1. porting and renaming every verification-only core patch to the candidate,
2. re-baselining the pin-coupled harness constants and expected observations,
3. re-running the full core harness and integration shards against the new pin,
4. re-checking the MCP checkpoint client against the new schema.

That is a larger change than this lane can complete and verify safely. The pin
was left unchanged rather than half-updated.

## 7. Decision and recommendation

- Keep the pin at `b49ae82a012eade566d72e9d61c9d95a5caa4da3`.
- The `set_reset_values` feature is real and verified for registers, MPR, RAM,
  CD-ROM RAM, Super CD card RAM, color table, persistence across media loads,
  `restore_config`, and both cold and warm resets.
- Treat `0a74ecf` as an auxiliary validation environment for this feature until
  the pinned patches and harness baselines are migrated.
- The re-pin needs a dedicated change that ports the verification-only patches
  and re-establishes the core-harness baselines; it should not be folded into
  a feature-only issue.

## 8. Rollback

No pin change was made, so there is nothing to roll back. If a later change
does re-pin, the recorded rollback is:

- revision `b49ae82a012eade566d72e9d61c9d95a5caa4da3`
- codeload URL
  `https://codeload.github.com/drhelius/Geargrafx/tar.gz/b49ae82a012eade566d72e9d61c9d95a5caa4da3`
- sha256 `a80a3eae26a8efcd994350e84bbe73c975e406ced41f8f2404c88b00d4217f68`
- license `GPL-3.0 (upstream LICENSE; bundled dependencies retain their licenses)`

Revert `tools/dependencies.json` to that record and remove any candidate-named
tool directories from an isolated `TOOLS_DIR`.

## 9. Reproduction sketch

```sh
# SDL3 (source build, external scratch directory)
git clone --branch release-3.2.28 --depth 1 https://github.com/libsdl-org/SDL.git <sdl3>
test "$(git -C <sdl3> rev-parse HEAD)" = 7f3ae3d57459e59943a4ecfefc8f6277ec6bf540
cmake -S <sdl3> -B <sdl3>/build -DCMAKE_INSTALL_PREFIX=<sdl3-install> -DSDL_TESTS=OFF -DSDL_EXAMPLES=OFF
cmake --build <sdl3>/build -j8 && cmake --install <sdl3>/build

# Geargrafx (external scratch directory), pin and candidate
git clone https://github.com/drhelius/Geargrafx <gg>
git -C <gg> checkout b49ae82a012eade566d72e9d61c9d95a5caa4da3   # or 0a74ecf...
make -C <gg>/platforms/libretro -j8 GIT_VERSION=<full-sha>
PKG_CONFIG_PATH=<sdl3-install>/lib/pkgconfig make -C <gg>/platforms/linux -j8

# MCP probe: launch with --headless --mcp-stdio --portable, then
# initialize, tools/list, set_reset_values, load_media, get_huc6280_status,
# read_memory, debug_reset.
```

All commands in this investigation were time-bounded.
