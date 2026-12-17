# Issue #5: independent CD-ROM² sector-read diagnostic (development-only)

An **original, isolated HuC6280 diagnostic ROM** whose guest code drives the CD-ROM² controller registers
and copies a 2048-byte data sector from a synthetic disc into guest RAM. It is **not** a production BIOS,
**not** `CD_READ` (API slot `$03`), and **not** an approved System Card ABI. `make release` and
`make dev-release-gate` keep rejecting the firmware; a successful sector read here does not make the System
Card replacement complete.

What it proves, and what it does not:

| Proven (pinned Geargrafx `b49ae82a`, real CPU execution) | Not proven |
| --- | --- |
| Guest HuC6280 code, using no System Card ROM, no HLE and no host-side data injection, issues READ(6) and receives the sector via `$1800`-`$1804` | Real PC Engine CD hardware behaviour, a second emulator, Super CD-ROM² RAM, CD_READ's ABI |
| All 2048 (or 6144) bytes in guest RAM equal an independently generated reference, on cold **and** warm reset | IRQ-driven transfer, `$1808` auto-ACK, ADPCM/VRAM destinations, TOC/track-type handling, retries |
| Negative runs (tampered disc, wrong sector, bad LBA, bad counts, timeout, drive abort, no disc, blank disc) are rejected by the same judge | No-disc behaviour of real hardware or the real System Card (the Geargrafx no-disc run is an expected failure only; see "Media-absent runs") |

## Commands

```sh
make setup
make dev-cdread                      # build build/<mode>/cdread-probe/cdread-probe-not-bios.pce
python3 -m unittest tests.host.test_cdimage tests.host.test_cdread -v
make dev-cdread-integration          # real Geargrafx; writes cdread-evidence.json
python3 tools/make_cd_image.py out/ --sectors 16 [--audio-sectors 8]   # inspect the fixture
make dev-cdread MODE=release
cmp build/debug/cdread-probe/cdread-probe-not-bios.pce build/release/cdread-probe/cdread-probe-not-bios.pce
```

The default DEV ROM, the #4 startup ROM and the 81-entry API table are untouched (the first 4 KiB of the
image is byte-identical to the base ROM and verified on every build).

The bank0 tail is verified against the exact DEV window, not blanket `$FF` padding: the diagnostic code
must end at or below `$FF7A` (`OVERRIDES_HI`), the bytes between its end and `$FF7A` must be `$FF`, and
`$FF7A-$FFF5` must equal the base DEV ROM byte for byte, because that window may hold a genuine NEW API
body. Vectors (`$FFF6-$FFFF`), the `$E800-$EFFF` probe overlay and all other banks keep their own unchanged
checks. `verify_diagnostic_tail` in `tools/build_rom.py` implements this for the cdread, startup and
reset-entry builders; the base ROM it compares against is the verified DEV ROM each builder already receives.

## Generic diagnostic READ(6) request

The guest diagnostic has an original, fixed-size request record immediately after its READ(6) CDB: a 21-bit
absolute LBA, an 8-bit count, and a 16-bit CPU target. It is **not callable BIOS API surface**. The checked
synthetic-only bounds are count `1..3` and a full 16-bit `target + count * 2048` end pointer no greater than
`$4000` (the transferred range is therefore within work RAM `$2800..$3FFF`); invalid requests stop before
selecting the bus with diagnostic error 9. The result byte count is relative to the selected target. The default
remains LBA 5, one sector, target `$2800` so existing fixed-LBA regression coverage is retained. The real-core
suite covers low-byte and exact-end target boundaries, a two-sector nondefault target, and invalid target bounds,
each cold and warm.

## Fixture disc (`tools/make_cd_image.py`)

* CUE/BIN, one **MODE1/2352** track, `INDEX 01 00:00:00` so SCSI LBA *n* is BIN sector *n*. 16 sectors by default.
* Sector *n* user data = 32-byte header (`OSSPCE-CD-TEST-V1\0`, LBA, ~LBA) + SHA-256 counter stream. Every sector
  is different in every 64-byte window; nothing third-party.
* Raw frame: sync, BCD MSF header (LBA + 150 frames), mode 1. **EDC/ECC are zero** (not computed) - fine for
  emulators returning user data, not a valid burnable image.
* Output includes `disc-manifest.json` with the SHA-256 of the BIN, the CUE and every sector's user data
  (`bin_sha256` for the default disc is recorded in `cdread-evidence.json`).
* Optional `--audio-sectors N` appends an original CD-DA track 02.

## Disc analysis (`tools/cue_analysis.py`)

For locally owned CUE/BIN images (never committed to Git), `cue_analysis.py` verifies
structure, classifies tracks, maps to absolute disc LBAs, probes MODE1/2352 sync/MSF
consistency, and can extract user sectors via `user_sector(cue, report, lba)`. The
report contains layout and validation results only; no sector payload is written.

**Streaming analysis.** The BIN is never loaded as a whole track. Each track is hashed in
`HASH_CHUNK` (1 MiB) reads, probed and pregap-scanned in `FRAME_CHUNK` (64-frame) reads, and an
AUDIO track is scanned for MODE sync only in its first 64 frames. Memory is bounded by these
chunks, not by BIN size. A short read (truncated or changed BIN) raises `CueError`.

**SHA-256 scope.** `sha256` in each track entry is the SHA-256 of that track's full span in the
BIN: from its first INDEX (INDEX 00 when present, otherwise INDEX 01) through the next track's
start, including any pregap bytes. `cue_sha256` is the SHA-256 of the CUE file itself.

**Format support.**

| Mode | Layout / hash | Sync / MSF check | `user_sector()` |
| --- | --- | --- | --- |
| MODE1/2352 | yes | yes (sync on every frame, header mode byte 0x01, MSF == LBA + 150) | yes (2048 bytes at +16) |
| MODE2/2352 | yes | yes (sync on every frame, header mode byte 0x02, MSF == LBA + 150) | no |
| MODE1/2048 (Cooked) | yes | **not verified** (no raw sync/MSF) | no |
| MODE2/2336 (Cooked) | yes | **not verified** | no |
| AUDIO | yes | only "no MODE sync in first 64 frames" | no (raises `CueError`) |

The sync/MSF check covers every user-data frame of a RAW track (streamed in bounded reads), and the pregap
sync check covers the full pregap. `MAX_PROBE_FRAMES` (4096) now only bounds the boot-signature search.

A RAW data frame without the 12-byte sync is a finding with its exact count and the first five frame
positions. Header byte 15 must be 0x01 for `MODE1/2352` and 0x02 for `MODE2/2352`; a mismatch is a finding.
The header MSF is decoded only when every nibble is 0..9 with seconds <= 59 and frames <= 74. Invalid BCD
(for example 0x1A) is a finding as an MSF mismatch and is never read as a number.

Cooked modes are validated for file size and layout only. The CLI reports them as
`sync/MSF not verified` and prints a PASS line that says layout validation only.

**INDEX 00/01, pregap and LBA (address contract).** The BIN files of a CUE are concatenated in FILE order,
and every frame advances the disc LBA, including pregap frames stored in the BIN and virtual CUE `PREGAP`
frames. A sector header MSF must equal `LBA + 150` (the 2-second lead-in offset, BCD).

Where BIN frame 0 sits depends on a virtual PREGAP before the first track:

* **Without a virtual PREGAP** before the first track, the first BIN frame is physical disc LBA 0.
  Examples: `INDEX 01 00:00:00` puts BIN frame 0 at LBA 0 (data starts at LBA 0). `INDEX 00 00:00:00` with
  `INDEX 01 00:02:00` puts the pregap at BIN frames 0..149 (LBA 0..149) and data at BIN frame 150 = LBA 150.
* **With a virtual PREGAP** (`PREGAP 00:02:00` + `INDEX 01 00:00:00`), LBA 0..149 are not stored in the BIN,
  so BIN frame 0 is **LBA 150**, not LBA 0. Regression test `test_virtual_cue_pregap_first_track`: track 1 data
  is BIN frames 0..149 = LBA 150..299, and track 2 (AUDIO) is BIN frames 150..249 = LBA 300..399.

Per track:

| Field | Meaning |
| --- | --- |
| `pregap_start_lba` | first disc LBA of the track (INDEX 00, or the start of a CUE `PREGAP`) |
| `start_lba` = `declared_data_lba` | disc LBA of INDEX 01, the first user-data frame |
| `index01_frame` | INDEX 01 as a BIN frame offset within its FILE (where the BIN bytes are read) |
| `pregap_frames` | INDEX 00..01 frames stored in the BIN, plus any CUE `PREGAP` frames |

A CUE `PREGAP` adds disc LBAs that are not stored in the BIN; `PREGAP` together with `INDEX 00` in the
same track is rejected as ambiguous. At most one `PREGAP` per track, and it must precede `INDEX 01`. The next track's pregap (its INDEX 00..01 frames) is never counted in
the previous track's `length_frames`.

Explicitly rejected (fail closed, nothing is guessed): `FILE` types other than `BINARY` (MOTOROLA, AIFF,
WAVE, MP3 are not decoded), `INDEX` numbers other than 00 and 01, a duplicate INDEX in one track, `POSTGAP`,
a duplicate `PREGAP` in one track, a `PREGAP` after INDEX 01, TRACK numbers that are not the next number from `01`
(two digits, 01..99), a track without INDEX 01, INDEX 00 after INDEX 01, non-increasing track starts within a FILE, and BIN frames before the first track's
start (they would belong to no track). `user_sector()` maps physical LBA *n* in
`[start_lba, start_lba + length_frames)` to BIN frame `index01_frame + (n - start_lba)` and rejects LBAs in
a pregap (`pregap_start_lba <= n < start_lba`), negative LBAs and LBAs past the track end.

Pregap sync sectors are legal (a data pregap may hold real MODE1 frames). Only a sync sector in the
pregap whose header MSF disagrees with its disc LBA is a finding (`structurally_valid` becomes false). The
header mode byte of pregap frames is not checked, because a pregap can still hold sectors recorded in the
previous track's mode. User-data frames (INDEX 01 onward) must carry sync and the declared mode byte.

INDEX timestamps are BIN frame offsets within their FILE (`00:00:00` = the FILE's first frame). Their disc LBA
equals the BIN frame only without a virtual PREGAP before the first track, the same convention as
`tools/make_cd_image.py` (`LBA 0 = first BIN sector`). An image whose headers differ by a constant from
this convention is reported as an MSF mismatch and is not auto-corrected. Whether the real disc follows
this convention is only confirmed by running the tool on that disc (see Issue #111); until then the
address contract is unverified for real images.

**MODE2 Form 1/2 user data is not supported.** `user_sector()` only extracts MODE1/2352.
Requesting a MODE2 track raises `CueError`.

**Scope.** This tool proves that a locally owned image matches its CUE layout and the raw
frame checks above. It does not prove that a real game boots, that a disc is compatible with
System Card 3.0, or that any real-hardware behaviour matches.

Run with:

```sh
python3 tools/cue_analysis.py rom/"Shin Megami Tensei (Japan)"/"Shin Megami Tensei (Japan).cue"
python3 -m unittest tests.host.test_cue_analysis -v
```

## Guest program (`src/cd_read_probe.s`)

Polling only (`SEI`, `$1802` written 0 at start so every CD IRQ enable is off), every wait bounded by a 24-bit counter
(`TMO_HI * 65536` polls, about 3 s of CPU time). Sequence, with the confidence of each step in
[the survey](cd-oss-survey.md):

1. `SEI/CLD/CSH`, explicit MPR0-7 (`$FF,$F8,1,2,$1F,3,4,0`, same diagnostic mapping as #4), `SP=$FF`.
2. Clear the 32-byte result block at `$2300` (`[0]=$FF` "in progress"), fill `$2800-$3FFF` with sentinel `$5A`
   so stale RAM can never pass.
3. Reject `count` outside 1..3 (buffer holds three sectors) without touching the hardware (error 9).
4. Pulse `$1804` bit 1 (SCSI bus reset) and require bus free (`$1800 & $F8 == 0`).
5. Write `$81` to `$1801`, then `$1800` (selection); wait for COMMAND phase (`$D0`).
6. Send the six READ(6) bytes (`cd_cdb`, default `08 00 00 05 01 00` = LBA 5, 1 sector), each as: wait
   COMMAND+REQ, write `$1801`, ACK handshake.
7. For each data byte: wait DATA_IN+REQ (`$C8`) - an early STATUS phase aborts the wait (error 5) - read `$1801`,
   store, ACK handshake.
8. Read STATUS byte and MESSAGE byte (both must be 0), wait for bus free, store the transferred byte count,
   write `[0]=0`, set `X=$C0` and stop at `cd_halt_ok`. Any failure stops at `cd_halt_fail` with `X=error`.

Error codes 1, 3, 6, 7, 8 and 10 have no negative test yet, and after any failure the bus is left as-is (no abort/reset). Warm reset (`ResetMedia`) and the eject notification are host-driven; the positive runs inject nothing.

Result block (`$2300`): `+0` error code (`$FF` in progress, 0 OK), `+1` last stage, `+2/+3` bytes transferred,
`+4` SCSI status, `+5` message byte, `+6` last `$1800` value seen.

| Code | Meaning | Code | Meaning |
| --- | --- | --- | --- |
| 1 | bus not free after reset | 6 | SCSI status/message not GOOD/COMPLETE |
| 2 | selection never reached COMMAND | 7 | status/message phase timeout |
| 3 | command byte REQ timeout | 8 | bus did not return to free |
| 4 | data timeout | 9 | invalid request (sector count) |
| 5 | STATUS phase before all data (no data / short read) | 10 | ACK handshake timeout |

`wait_phase`, `ack_byte` and the loop registers are internal to the diagnostic; none of this is a System Card
calling convention. The register values it writes (`$81` for ID/select, reset pulse length) are from public
sources and **only Geargrafx has accepted them** - real-hardware validity is UNKNOWN.

## How success is judged (`tools/cdread_verify.py`)

A run passes only if, for both cold and warm reset: the guest stopped at `cd_halt_ok` **and the halt was confirmed**: the probe executed 64 further
instructions one by one with the PC still on that `BRA` self-loop (`HALT_CONFIRM_STEPS`, kept equal in the C++ probe and
`tools/build_cdread.py`; the judge cross-checks the value each RUN row reports). Leaving the loop resets the count; running out
of step budget before the 64th instruction is reported as `reason="budget"`, `halt_confirmed=false`, never as a success.
The judge additionally requires `halt_confirmed is true`, `halt_confirmation_steps == halt_confirmation_required == 64`, and
`executed steps == halted_after_step + 64`; any missing field fails closed; `X=$C0`, `SP=$FF`, the
expected MPRs, `I` set / `D` clear; the result block is `0 / stage 9 / bytes = count*2048 / status 0 / message 0`;
**every transferred byte equals the independently generated sector data**; bytes beyond the request are still
`$5A`; the RAM was the sentinel at `cd_buffer_ready` and the data at `cd_data_done`; and the emulator itself saw
SCSI phases COMMAND, DATA_IN (with `load_sector/load_count` equal to the request), STATUS, MESSAGE_IN, BUS_FREE.
The C++ probe (`tests/integration/geargrafx_cdread_probe.cpp`) only reads state; it never writes guest memory or
registers.

## Test matrix (measured: `build/debug/cdread-probe/cdread-evidence.json`)

| Scenario | Expected | Status |
| --- | --- | --- |
| LBA 5 ×1 (default), LBA 0, LBA 15 (last), LBA 5 ×3, LBA 13 ×3 (ends at disc end) | full-byte match, cold+warm | PASS |
| Disc user data changed at byte 3 / byte 2047 of sector 5 | guest reads fine; judge rejects at that exact byte | PASS_EXPECTED_FAILURE |
| ROM requests LBA 6, judged as 5 | judge rejects at byte 24 (the LBA field) | PASS_EXPECTED_FAILURE |
| LBA 16 / `0x1FFFFF` (invalid) | error 5, 0 bytes, no RAM written | PASS_EXPECTED_FAILURE |
| LBA 14 ×3 (runs off the end) | 4096 bytes of sectors 14/15 correct, then error 5 | PASS_EXPECTED_FAILURE |
| count 0 / 4 | error 9 before touching the bus | PASS_EXPECTED_FAILURE |
| Selection redirected to `$1805` (nobody answers) | error 2, bounded timeout | PASS_EXPECTED_FAILURE |
| Drive-side abort at DATA_IN entry (emulator media-eject notification resets the SCSI bus, injected by the probe and logged as `INJECT`; it does not prove the abort *caused* the timeout beyond the injection order) | error 4 | PASS_EXPECTED_FAILURE |
| 18 corrupted copies of the good observations (RAM bit flips, overrun, budget, MPR, missing/altered SCSI phases) | judge rejects each | PASS_EXPECTED_FAILURE |
| Run cut 0 / 1 / 63 instructions after the PC reached the success loop (`cut-after-arrival=N`, cold and warm) | `reason=budget`, `halt_confirmed=false`, judge rejects | PASS_EXPECTED_FAILURE |
| Run cut exactly 64 instructions after arrival | confirmed, accepted | PASS |
| Budget exhausted before any halt label | `budget`, judge rejects | PASS_EXPECTED_FAILURE |
| Data sector with an audio track present | still reads correctly | PASS |
| READ(6) on an audio-track LBA | observed Geargrafx behaviour recorded (see below) | OBSERVED_EMULATOR_BEHAVIOUR |
| No media loaded (ROM run as the card with `SetCDROMType(STANDARD)`, no disc image) | error 5 at stage 5, 0 bytes, SCSI status GOOD, no DATA_IN, RAM untouched; judge and status classifier (`NO_MEDIA`, BLOCKED) both refuse it | PASS_EXPECTED_FAILURE (Geargrafx only) |
| Blank data disc (valid MODE1 headers, user data all zero) | read completes, judge rejects at byte 0 | PASS_EXPECTED_FAILURE |
| Zero-byte BIN | `LoadMedia` rejects it (probe exit 4); the guest never runs | OBSERVED_EMULATOR_BEHAVIOUR |
| Interrupt-driven transfer, `$1808` auto-ACK, second emulator, real hardware | - | NOT_TESTED |

## Media-absent runs

`LoadBiosFromBuffer` never resets the Geargrafx core, so a BIOS without media does not execute. The no-disc
run (probe argument `-`) therefore uses a different loader from every disc run, and the two paths are not
identical machines:

* Loader: disc runs use `LoadBiosFromBuffer(syscard)+LoadMedia(cue)`; the no-disc run uses
  `SetCDROMType(STANDARD)+LoadHuCardFromBuffer` (the ROM is the card; CD hardware is enabled by the forced
  CD-ROM type). Both strings are recorded in the probe `CAP` record and in the evidence `loader` field.
* Super CD-ROM² card RAM: enabled on the disc path (CD-ROM type AUTO), **disabled** on the no-disc path
  (`STANDARD`). This diagnostic does not use it.
* Header handling: the no-disc path goes through the HuCard loader, which drops a 512-byte copier header when
  `size & 512`. The diagnostic ROM is exactly 256 KiB, so nothing is dropped here.
* Evidence: `no_media_loaded` is `PASS_EXPECTED_FAILURE` because the expected failure was verified; its
  `status_classifier` field records `BLOCKED`/`NO_MEDIA`, and the run itself is never a PASS.
* Probe exit 7 (CD hardware not enabled for the no-disc run) is BLOCKED: `geargrafx_harness.classify` maps it
  so, and the integration runners stop with `BLOCKED: ... (probe exit 7)`. `geargrafx_harness.py trace` still
  requires `--cue`, so it never starts a no-disc run itself.

## Findings and open questions

* Measured: for a start LBA at or beyond the disc end, or a later sector running off the end, the guest sees a
  STATUS phase instead of DATA_IN (error 5, with 0 or 4096 bytes already transferred). That the status byte is GOOD
  respectively CHECK CONDITION comes from **reading the Geargrafx source only**; the guest does not read the byte on
  these paths yet. Hardware: UNKNOWN.
* READ(6) addressed to a CD-DA LBA is **not an error** in Geargrafx: it returns GOOD and 2048 raw PCM bytes
  starting 16 bytes into the frame. Real drives/firmware must therefore decide data-vs-audio from the TOC
  (`$DE` mode 2 → type byte `$04` data / `$00` audio per the Geargrafx source; **never sent by the guest, UNVERIFIED**); this diagnostic does not do that yet.
* In Geargrafx the 2048-byte transfer completes about 0.78M guest instructions after the command is sent
  (modelled seek + random initial phase + per-byte REQ latency); the loop is bounded by per-byte waits, not by a fixed delay.
* UNKNOWN: required reset-pulse width, meaning of the select byte on real hardware, behaviour when the drive is
  busy/spun down, retry policy, and how the real System Card splits work between BIOS and IRQ handlers.

## Toward the BIOS APIs (not done here)

* `CD_READ` ($03/$E009, Issue #12): the contract inputs (`al/ah/bl/bh/cl/ch/dl/dh` at `$20F8-$20FF`, destination
  modes, return codes, register/MPR preservation) are still `HYPOTHESIS`; HuCC's caller wrappers and Hu-Go!'s HLE
  were **not** promoted to the System Card 3.0 ABI. The reusable part of this work is the proven
  select/command/data/status sequence, which a future `CD_READ` can wrap once the ABI is reviewed.
* Suggested order: `CD_RESET` (#10, reuse the bus-reset + bus-free check) → `CD_BASE` (#11) → TOC/track type →
  `CD_READ` (#12) → `CD_EXEC` (#14) → `CD_BOOT`.
