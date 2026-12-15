# #1237 candidate measurement: SCSI first-read delay and Arcade Card RAM reset

Date: 2026-12-15
Status: **BOTH ITEMS OBSERVED AND PASSING on the candidate.**
This document records emulator evidence only. Geargrafx observations are not
proof of physical PC Engine or System Card behavior.

Scope: measurements against the Geargrafx candidate `0a74ecf`. No pin change,
no Required-CI change, no ABI/ALLOW/DENY or release-gate change. The companion
document `1237-geargrafx-set-reset-values-verification.md` records the rest of
the `set_reset_values` verification and the re-pin blocker; this document
supersedes its two NOT OBSERVED rows (`arcade_card_ram`, `scsi_read_delay`).

## 1. Binary and environment

| Item | Value |
| --- | --- |
| Candidate revision | `0a74ecf7398a798f8b426818518ef0147fc6eced` (`1.8.10-31-g0a74ecf`) |
| Source checkout used | `/tmp/round7/laneA-ggfx-cand`, `git rev-parse HEAD` = `0a74ecf7398a798f8b426818518ef0147fc6eced` |
| Desktop binary | `/tmp/round8/laneC-mcp/geargrafx`, `--version` prints `Build: 1.8.10-31-g0a74ecf` |
| Binary sha256 | `bb837fdfad75a88386d18131960a47f714f0979fd4c0755eb4304bbe9579f326` |
| Transport | portable headless MCP over stdio (`--headless --mcp-stdio --portable`) |
| Platform | Linux x86-64 desktop build, SDL3 |

The binary was verified to be the candidate build, so no rebuild was needed.
No `./rom/`, commercial media, System Card firmware, save or secret was used.
The CD input was the project's synthetic CUE/BIN fixture and the System Card
stand-in was the project's own DEV ROM.

Every MCP exchange was bounded by a client timeout (20 s per request, 10 s per
breakpoint wait); every session was closed and the child process reaped. No
`geargrafx` process was left running.

## 2. Arcade Card RAM reset values

### 2.1 How the desktop selects the Arcade Card

Reading the candidate source (not guessing):

- `config_emulator.cdrom_type` is defined in
  `platforms/shared/desktop/config_definitions.inc.h` (`CONFIG_INT("Emulator",
  "CDROMType", ...)`).
- It is applied **only** by the GUI settings path: `gui_apply_settings()` at
  `platforms/shared/desktop/gui.cpp:170` and the settings menu at
  `platforms/shared/desktop/gui_menus.cpp:741`, both calling
  `emu_set_cdrom_type()` (`emu.cpp:1106`).
- `application_headless_init()` (`platforms/shared/desktop/application_headless.cpp`)
  never calls `emu_set_cdrom_type()`. Headless mode therefore ignores
  `CDROMType` entirely.

Measured with `CDROMType= 3` (Arcade CD-ROM) in the session `config.ini` and the
synthetic data CD loaded:

```text
config CDROMType line: ['CDROMType= 3']
media_info cdrom_type: Super CD-ROM² is_arcade_card: False mapper: Standard
arcade area present: False
```

So the config-only route is **not supported headless**. That is an upstream
headless limitation, not a defect in `set_reset_values`.

The MMI media path *does* select the Arcade Card in headless mode:
`Media::InitRomMAP()` (`src/media.cpp:985-1008`) resolves `GG_CDROM_AUTO`
from `MediaInfo.json`'s `system` field; `ArcadeCDROM2` sets
`m_mapper = ARCADE_CARD_MAPPER`. `Media::IsArcadeCard()` then returns true and
the MCP `ARCADE` memory area is exposed
(`mcp_debug_adapter.cpp`, `MEMORY_EDITOR_ARCADE_RAM`, gated on
`media->IsArcadeCard()`).

### 2.2 Synthetic MMI fixture

Built only for this measurement under `/tmp/round8/laneC-mmi/` (not committed,
no third-party content): a stored ZIP `arcade-test.mmi`
(sha256 `4d110bf96a1d8271ee9db95e063c29a669e3d32e1af34322d9c4f4a3d5e0107d`)
containing

- `MediaInfo.json`: `system = "ArcadeCDROM2"`, one `media` entry of type `cd`
  with one `redbook` stream pointing at `disc.cue`;
- `disc.cue` and `disc.bin`: copies of the project's synthetic CD fixture
  (`disc.bin` sha256 `6330aa0880d1b4fda4e8a66491441e1612f51bd52b1531bac37784c50ac61994`).

### 2.3 MCP commands and responses

```json
load_bios  {"file_path": ".../dev-only-not-compatible-syscard3.pce", "type": "syscard"}
           -> {"bios_name":"Unknown","success":true,"valid_crc":false,
               "warning":"CRC does not match any known BIOS"}
load_media {"file_path": ".../arcade-test.mmi"}
           -> {"file_path":".../arcade-test.mmi","is_cdrom":true,"success":true}
get_media_info
           -> {"cdrom_type":"Arcade CD-ROM²","is_arcade_card":true,
               "mapper":"Arcade Card","mmi_system":"ArcadeCDROM2",
               "emulator_version":"1.8.10-31-g0a74ecf","ready":true}
list_memory_areas
           -> {"areas":[...,{"id":12,"name":"ARCADE","size":2097152,"byte_size":2097152},...]}
set_reset_values {"arcade_card_ram":"zero"}
debug_reset  (warm) or load_media (cold)
read_memory  {"area":12,"offset":"000000","size":16}
           -> {"area":12,"offset":"000000","data":"00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00"}
```

### 2.4 Results

All 2 MiB of area 12 were read in 32 chunks of 64 KiB after each reset.
`mismatches` counts bytes not equal to the expected value; for `random` it is
the sum over chunks of the number of distinct byte values (256 per chunk for a
fully random fill).

| Mode | Reset | Mismatches | First 8 bytes |
| --- | --- | --- | --- |
| zero | warm (`debug_reset`) | 0 | `00 00 00 00 00 00 00 00` |
| ones | warm | 0 | `FF FF FF FF FF FF FF FF` |
| random | warm | 8192 | `81 F0 EF C6 7C 74 F6 5A` |
| zero | warm | 0 | `00 00 00 00 00 00 00 00` |
| ones | warm | 0 | `FF FF FF FF FF FF FF FF` |
| zero | cold (media load) | 0 | `00 00 00 00 00 00 00 00` |
| ones | cold | 0 | `FF FF FF FF FF FF FF FF` |
| random | cold | 8192 | `15 09 C8 A0 25 AC 28 23` |
| zero | cold | 0 | `00 00 00 00 00 00 00 00` |
| ones | cold | 0 | `FF FF FF FF FF FF FF FF` |

Verdict: **PASS.** `arcade_card_ram` `zero`/`ones` deterministically fill the
whole 2 MiB Arcade Card RAM on both cold and warm resets; `random` produces a
non-uniform fill. Repeated zero/ones cycles reproduce exactly.

## 3. SCSI first-read delay

### 3.1 Why the stock headless boot is not enough

With the DEV System Card stand-in and the synthetic CD loaded, a bounded
120-frame run with SCSI trace filters produced **no SCSI trace entries at
all** (`total_entries: 0`): the DEV ROM does not issue CD reads. This matches
the earlier observation in the companion document.

### 3.2 Method: a minimal injected SCSI READ(6)

A 186-byte HuC6280 routine (sha256
`27992230512a43e3fa869513107177b40d1d896300e4476a44c55ebf25d0b9a5`) was
assembled with the project's ca65 toolchain and written into a copy of the DEV
System Card stand-in at CPU address `$F100`. It:

1. sets MPR0 `$FF` (hardware I/O) and MPR1 `$F8` (work RAM), disables interrupts,
2. pulses the SCSI bus reset and waits for BUS FREE,
3. selects the target and performs the manual REQ/ACK handshake for the six
   CDB bytes of `READ(6)` at LBA 5, count 1,
4. branches to a self-loop at `$F164` (the breakpoint).

The routine is executed through real MCP calls: `debug_pause`,
`write_huc6280_register` (`PC=$F100`, `S=$FF`), `set_breakpoint`
(`cpu_addr $F164`, execute), `debug_continue`, then `get_cdrom_status` while the
emulator is paused at the breakpoint. For each run:

```json
set_reset_values {"scsi_read_delay":"zero"}   -> {"scsi_read_delay":"zero", ...}
debug_reset                                  -> {"paused":false,"success":true}
set_breakpoint {"address":"F164","memory_area":"cpu_addr","execute":true}
write_huc6280_register {"name":"PC","value":"F100"}
write_huc6280_register {"name":"S","value":"FF"}
debug_continue                               -> reaches $F164 (at_breakpoint true)
get_cdrom_status
  -> {"cycles_to_load": ..., "next_sector_load": 5, "scsi_phase": "DATA IN", "sectors_left": 1}
```

`cycles_to_load` is `ScsiController::m_next_load_cycles`, i.e. the seek plus
transfer cycles scheduled by `CommandRead()` including the first-read delay.

### 3.3 Results

Eight paired runs (`zero`, `random` alternating), each preceded by
`set_reset_values` and `debug_reset`:

| Mode | `cycles_to_load` |
| --- | --- |
| zero | 8146999, 8146999, 8146999, 8146999, 8146999, 8146999, 8146999, 8146999 |
| random | 8154036, 8469022, 8456665, 8333067, 8332258, 8149664, 8199770, 8231585 |

Random minus the deterministic zero baseline: `7037, 322023, 309666, 186068,
185259, 2665, 52771, 84586`. Every value is within
`[0, 357954]` where `357954 = GG_MASTER_CLOCK_RATE / 60` is
`k_scsi_initial_read_phase_max_cycles` (`src/scsi_controller.cpp:35`). The zero
baseline is bit-identical on every run; the random extra delay varies per run.

SCSI trace (filters `scsi.commands`, `scsi.phases`, `scsi.responses`,
`scsi.transfers`, `scsi.problems`) for the first valid read, both modes:

```text
@000000721023                 [SCSI] PHASE    COMMAND
@000000738843 +17820          [SCSI] CMD      READ  LBA:5  Count:1  CDB:08 00 00 05 01 00
@000000738843 +0              [SCSI] PHASE    DATA IN
```

The trace confirms the first valid READ is issued. The delay itself is not
visible in the trace timestamps because the DATA IN phase is entered
immediately; the extra cycles postpone sector loading (`LoadSector()`), which is
why `cycles_to_load` is the direct measurement.

### 3.4 Source mapping

- `mcp_debug_adapter.cpp:292` maps the MCP `scsi_read_delay` mode.
- `emu.cpp:1093` calls `GetScsiController()->SetResetValue(values.scsi_read_delay == 1 ? 0 : -1)`.
- `scsi_controller.cpp:205-208` (`Reset`) sets
  `m_initial_read_phase_cycles` to 0, or to `m_random->Next(max + 1)` for random.
- `scsi_controller.cpp:538-541` (`CommandRead`) adds it once to `seek_cycles`
  and clears it, so only the first valid read is affected.

Verdict: **PASS.** `scsi_read_delay=zero` removes the extra delay and
`random` adds a per-run random delay up to the documented maximum, measured at
runtime through the MCP path.

## 4. Remaining limitations

- The `CDROMType` config route cannot select the Arcade Card in headless mode
  (Section 2.1). The Arcade Card measurement used the MMI metadata route
  instead; both are desktop/media paths in the same binary.
- The MMI fixture is synthetic metadata wrapping the project's synthetic CD
  data. It selects the Arcade Card mapper but is not a retail Arcade Card disc.
  The RAM reset code path (`Memory::Reset`, 2 MiB fill) and the MCP read area
  are the same for any disc once the mapper is active.
- The SCSI routine is a local diagnostic driver, not the System Card BIOS. It
  exercises the real `ScsiController` command and timing path.
- Emulator evidence, not physical-hardware proof.

## 5. Reproduction sketch

```sh
# binary: candidate 0a74ecf desktop build; verify
./geargrafx --version    # Build: 1.8.10-31-g0a74ecf

# MCP session (portable, headless, stdio) from a session dir containing config.ini
#   initialize, then for Arcade:
#   load_bios(syscard stand-in); load_media(arcade-test.mmi);
#   set_reset_values {"arcade_card_ram":"zero"|"ones"}; debug_reset | load_media;
#   read_memory {"area":12,"offset":"000000","size":16}
# for SCSI:
#   load_bios(patched stand-in with the probe at $F100); load_media(synthetic CUE);
#   set_reset_values {"scsi_read_delay":"zero"|"random"}; debug_reset;
#   set_breakpoint $F164 execute; set PC $F100; debug_continue;
#   get_cdrom_status -> cycles_to_load
```

All commands were time-bounded; temporary scripts and fixtures live under
`/tmp/round8/laneC-*` and are not part of the repository.
