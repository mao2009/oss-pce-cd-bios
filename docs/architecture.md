# Architecture — proposed firmware and current development diagnostics

## Target

A self-contained **HuC6280 System Card 3.0-compatible BIOS ROM image** for software emulators and, if validated later, FPGA implementations capable of loading a third-party System Card image.

No emulator-resident BIOS interception should be required to use the resulting ROM. The emulator/FPGA owns the CPU, RAM, CD-ROM peripheral implementation, ADPCM, video and input. The ROM owns startup and guest-visible BIOS services. Physical HuCARD design and hardware expansion are out of scope.

## Responsibilities and boundaries

The following module table is a PROPOSED future firmware layout, not the
actual source tree. The actual current layout is flat `src/*.s` diagnostic
sources, per-slot `src/overrides/slot_*.s`, bank bodies in `src/bank1/`,
`src/bank2/` and `src/bank3/`, shared math in `src/math/`, and the bank
switch/dispatch code in `src/trampoline/` (see [status](status.md));
the `src/<module>/` directories below do not exist as directories.

| Module (PROPOSED — not the actual layout) | Responsibility |
| --- | --- |
| `src/boot/` | Startup vectors, reset sequencing, validated image/banking metadata |
| `src/abi/` | BIOS jump/entry tables and calling conventions |
| `src/cd/` | CD-ROM status, commands, reads, boot protocol |
| `src/memory/` | System Card RAM usage, HuC6280 MPR/bank setup and persistent data where applicable |
| `src/services/` | Console-visible BIOS helper functions; graphics/input/audio routines only as needed |
| `src/regions/` | Explicit JP/US/EU behavior differences (initially JP); avoid duplicating common logic |
| `tests/fixtures/` | Original standalone ROM/CD programs and disc-image generators |
| `tools/` | Pinned assembler, binary validators, Geargrafx runner and sanitized evidence |
| `docs/` | Behavioral contracts, source provenance, release verification |

These `src/<module>/` directories are aspirational/PROPOSED until code exists; no empty directory is required. Do not read them as the current `src/*.s` + `src/overrides/` + `src/bank*/` + `src/trampoline/` tree.

## Initial firmware boundaries

- HuC6280-specific CPU semantics (MPR mapping, vectors, stack, interrupts) are not the same as the Mega Drive's Motorola 68000.
- A System Card 3.0 image does not itself supply the additional physical RAM of SUPER CD-ROM². The **target emulator/FPGA must already model that expansion**.
- CD service API and CD controller/SCSI/ADPCM interaction must be validated separately; a mocked sector fetch on a PC cannot substitute for a guest CPU ROM reading the emulated CD subsystem.
- User program handoff and persistent BIOS work RAM may be externally observable by retail games; internal behavior is flexible only where observationally equivalent.
- The CPU-visible `$E000` function table described in third-party literature must be mapped/qualified with MPR/bank state. No addresses, opcode values or service signatures become normative merely by appearing in external documentation.
- Arcade Card is an extension milestone, not automatically solved by System Card 3.0.

## Current multibank layout (implemented)

The normal DEV image is 256 KiB (32 x 8 KiB banks). Bank 0 is the common bank mapped at MPR7 (`$E000-$FFFF`) and holds the 81-entry API table, the reset/startup path and one dispatcher per far slot. Additional banks are mapped into the MPR6 window at `$C000-$DFFF` for the duration of a call. `$E800` is the overlay floor: the bank-0 OVERRIDES region must stay below it (BOOT at `$F000` and the vectors at `$FFF6-$FFFF` are above it by design). In the normal DEV map (`spec/multibank_map_dev.json`), slot `$3F` lives in bank 1 and slot `$45` in bank 3; the experimental map (`spec/multibank_map.json`) also places `$34` in bank 2. Each dispatcher saves MPR6, switches the bank, calls the body with the shared `far_call.inc` convention, restores MPR6 and returns. Bank count, placement and promotion conditions are tracked in [Issue #1020](https://github.com/mao2009/oss-pce-cd-bios/issues/1020); promotion to the shipping map is still gated, so the migration is incomplete rather than finished.

## Design principles

1. Favor behaviorally compatible **original or properly licensed reused/adapted OSS** over reproducing proprietary ROM layout byte-for-byte. Prefer direct reuse to unnecessary reinvention; review each file's origin, license and technical fit before integration.
2. Expose and test calling conventions, register effects, memory side effects, timing/event ordering, error paths and reset/retry.
3. Avoid game-title checks as the first response to a bug; fix the general contract, retaining precise evidence of any necessary exception.
4. Build deterministic ROM images and require true emulator execution for functional claims.
5. Keep console-specific implementation out of generalized validation tooling so oss-mcd-bios and future RetroRecompStudio can reuse **methodology and schemas**, not unsafe binary dependencies.
6. Track unknowns explicitly; fail closed when tests or reference inputs are unavailable.

## Architecture milestone sequence

Format/ABI inventory → pinned toolchain + valid ROM → Geargrafx reset checkpoint → synthetic CD read → homebrew disc startup → named retail scenarios → independent emulator validation → optional FPGA.

Pinned tools, original HuCARD smoke and separate System Card startup/CD
**diagnostics** are implemented and run in pinned real Geargrafx. Production
ROM format/ABI, callable BIOS startup/CD services, disc boot and retail-game
compatibility remain unimplemented/unverified. [Status](status.md).

## Current status pointer

Current main DEV ledger: 23/81 implementations, 58 stubs, owner-approved
DEV_CALLABLE 0, reference ABI VERIFIED 0/81, reference JSR permitted 0/81,
`release_eligible=false`. EX_DSPON ($32) is merged in
[PR #1103](https://github.com/mao2009/oss-pce-cd-bios/pull/1103). Earlier
snapshot counts and their commits are recorded in [status](status.md).

## 2026-11-06 時点の実装境界（履歴）

main `5a8dc5a` の DEV implementation count は 14/81、67 stubs、owner-approved DEV_CALLABLE 0、reference ABI VERIFIED 0/81、reference JSR permitted 0/81。歴史的 main `f90c16b` は9 DEV実装・72スタブ。合成媒体複数セクタIPL実験は、[#681](https://github.com/mao2009/oss-pce-cd-bios/pull/681) の8 KiB HuCARD+CUE経路と、[#683](https://github.com/mao2009/oss-pce-cd-bios/pull/683) の256 KiB DEV BIOSバッファ経路に分かれる。いずれも製品互換BIOSの実装を意味しない。[現状](status.md)参照。

## Implemented development bootstrap

`tests/fixtures/smoke.s` and `smoke.cfg` define an original one-bank test program,
not BIOS source. Its 8 KiB bank occupies CPU `$E000-$FFFF` in this test; vectors
occupy `$FFF6-$FFFF`. Reset sets MPR0 to `$FF`, MPR1 to `$F8`, the stack and high
CPU speed, then copies `PCE!` into RAM `$2200` using TII. `$2204` records TMA's
MPR1 result and `$2205` records `$5A`. Execution loops at `$E030`. These are
fixture contracts verified against the pinned Geargrafx core, not a declaration
of the final System Card ROM layout or official BIOS work-RAM allocation.

`tools/dependencies.json` is the external version/hash/license lock.
`tools/setup.py` fetches and builds into an external cache. `tools/build.py`
assembles, links, validates all fixture bytes and writes a manifest.
`tests/host/` exercises repeatability, format and failure contracts.
`tests/integration/geargrafx_smoke.py` is an independently authored minimal
libretro frontend: it observes real Geargrafx guest RAM, never simulates CPU
execution. `tools/check.py` validates source and Actions using pinned actionlint.
`tools/nightly.py` compares main against success-only build-state artifacts.

The separate development diagnostic in `src/boot.s` and `src/bank0.cfg` is
built by `tools/build_rom.py` from `spec/api_slots.json`. It does not replace
the HuCARD fixture or establish a production BIOS layout. Optional per-slot
sources belong to `src/overrides/`; no empty modules are required.
Current main also has `src/startup_probe.s` and `src/cd_read_probe.s`,
assembled by `tools/build_startup.py` and `tools/build_cdread.py` and run
by `tests/integration/geargrafx_startup.py` /
`tests/integration/geargrafx_cdread.py`. The CD guest issues READ(6) and
fills RAM itself; `tools/cdread_verify.py` asserts cold/warm full data,
ordered SCSI phases and 64-instruction success-halt confirmation. These are
not callable BIOS services or disc boot. `api-source.yml` independently
tests diagnostics; primary CI tests HuCARD/provenance; Nightly is HuCARD-only.

Synthetic CD→RAM **payload execution** is merged as a diagnostic (#122, main `c20ac06`,
2026-10-16); it is not a BIOS service or CD boot. Proposed firmware modules require validated #1/#3
contracts; GPL emulator code stays outside MIT firmware source.
