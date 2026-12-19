# Normal DEV boot after the logo: media gate and title-screen reach (long-run observation)

Status: **DEV ONLY / NOT compatible / NOT a BIOS ABI / release_eligible: false**.
Observed on the normal DEV multibank image at `origin/main`
`6c536a5a565ba5b3cbc8226911cd4d64b2cf6895`. ABI `UNVERIFIED`,
`DEV_CALLABLE 0`, reference JSR gate `BLOCKED`, release gate `BLOCKED`.

This note records what the normal DEV boot actually does for five emulated
minutes after the logo, with no media, with the project's synthetic media, and
with locally supplied commercial discs. No BIOS source was changed for the
observation. Commercial disc identifiers, contents, hashes, and traces are
deliberately absent (see [provenance](provenance.md) and the repository
`AGENTS.md`).

## 1. Question

After [Issue #1274](https://github.com/mao2009/oss-pce-cd-bios/issues/1274)
connected the logo to `boot_cd_continue`, can the normal DEV image reach a
game title screen, and if not, which check stops it first?

## 2. Environment

| Item | Value |
| --- | --- |
| Base revision | `origin/main` `6c536a5a565ba5b3cbc8226911cd4d64b2cf6895` |
| ROM | `build/debug/bios-dev/dev-only-not-compatible-syscard3.pce`, 262144 bytes |
| ROM SHA-256 | `1db72473f93cffa433856dd7d92959ff5d3a1e947b7658db2d6b8dc92554e5d0` |
| Emulator | pinned Geargrafx `0a74ecf7398a798f8b426818518ef0147fc6eced` (libretro core objects) |
| Assembler | pinned cc65 `71746c829e77f74c2b601a7d16821170c2610df3` |
| Host tooling | Python 3.12.3, g++ 13.3.0, Linux |
| Input handling | no controller input; runs start from reset |

The ROM hash is the normal DEV candidate documented for #1274; it is not one
of the 18 approved pins and was not promoted by this observation.

## 3. Method

A local, read-only observation probe was linked against the pinned core
objects with the same libretro build defines as the existing integration
probes. It loads the DEV image as a System Card (`LoadBiosFromBuffer`,
`syscard=true`) and the disc image through the core's normal CUE loader, then
runs whole frames with `RunToVBlank` and RGB565 rendering. It never writes
guest memory, edits registers, services the CD for the guest, or injects data.
For the no-media case the core has no disc image to make `Media::IsReady()`
true, so the same ROM is loaded as the card while the CD unit is forced on -
the same arrangement as the existing no-media probe path.

Recorded per frame: master-clock cycle count (emulated time), PC, SP, A/X/Y/P,
MPR 0-7, IRQ input/request latches, timer state, SCSI phase/signals and
requested LBA/count, CD IRQ active/enabled, VDC address/status and R0-R19, VCE
CR/CTA, framebuffer hash, and non-background pixel count. At the capture
points the framebuffer (RGB565), the full 8 KiB work RAM (`$2000-$3FFF`), and
the register state were saved. All captures are framebuffer reads, so a
disconnected display cannot be mistaken for a BIOS black screen.

Emulated time comes from `GG_MASTER_CLOCK_RATE` (21,477,273 Hz), not wall
clock. Five emulated minutes is 18000 frames at the core's ~60.05 Hz.

### In-repo reproduction

The same post-logo boot path has a public real-core test:

```sh
make setup
make dev-rom
python3 tests/integration/geargrafx_1274_boot_transition.py
```

At the observation revision `6c536a5` it reports `PASS Issue #1274 normal DEV boot transition via
real Geargrafx: 5 positive scenarios (cold+warm, logo -> media -> loader ->
payload)`. (The tally has since grown with the #145 TOC cases; see section 11.) That line is a status tally, not five payload successes: the
counter sums every suite result whose status is `PASS`. The five are two
positive runs (diagnostic payload from LBA 5 and from LBA 15, each checked
cold and warm) plus three expected rejections (media magic mismatch,
one-byte-off magic, aborted media READ). The remaining negative cases (`PCEX` field
errors, bad IPL magic, two-sector request, partial payload READ, tampered
transfer, wrong marker) and the judge-mutation checks are recorded as
`PASS_EXPECTED_FAILURE`, and the no-media observation is `BLOCKED`; none of
them is in the five. Only the two positive runs execute the diagnostic
payload, which is not an IPL. Commercial media cannot be part of public CI;
the five-minute captures are owner-local evidence.

> **Correction (later revision):** item 2 describes the observed revision. Since
> [Issue #1279](1279-ipl-loader-connection.md) the normal DEV boot connects the
> TOC-selected `INDEX 01` to the PUBLIC IPL loader; the diagnostic PCEX path is
> kept for synthetic LBA 0 media. This note does not change the historical
> observation below.

## 4. Results

Media result block `MS_RES = $3F40` is `[state, stage, bytes lo, bytes hi,
SCSI status, message, last $1800]` (`src/cd_media_state.s`).

| Condition | Media | LBA 0 READ | `MS_RES` at stop | CPU at 5 min | Stage reached |
| --- | --- | --- | --- | --- | --- |
| A | none | no DATA_IN | `03 06 00 00 00 00 00` (`NO_DATA`) | `PC=$F028` (`dev_media_halt`) | 2 |
| B | project synthetic | 2048 bytes | `01 06 00 08 00 00 00` (`MEDIA_SIGNATURE_OK`) | `PC=$F4CB` (`cd_halt_ok`) | 3 + diagnostic payload execution (non-IPL) |
| C1 | commercial disc 1 | 2048 bytes, GOOD | `02 06 00 08 00 00 00` (`MEDIA_UNRECOGNISED`) | `PC=$F028` (`dev_media_halt`) | 2 |
| C2 | commercial disc 2 | 2048 bytes, GOOD | `02 06 00 08 00 00 00` (`MEDIA_UNRECOGNISED`) | `PC=$F028` (`dev_media_halt`) | 2 |

All four runs ran 18000 frames (last frame index 17999, 299.728 s emulated). The framebuffer hash
stopped changing at frame 3 (0.066 s) in every run, and the CPU stayed at the
same PC for the rest of the run (A/C: 299.6 s at `$F028`; B: 298.7 s at
`$F4CB`). At the capture points after the park, IRQ input/request latches were
0 with the I flag set, SCSI was idle, and no CD IRQ was active or enabled.
SCSI reads happened earlier (frames 7-61); the sampled state is the post-park
state, not a claim that the drive was never used.

The logo is drawn once and is not cleared. The captured screens reviewed by
the Supervisor show the project logo and no game screen in all four runs, but
the framebuffer hashes differ between runs (A; B and C1; C2), so the images are
not byte-identical. "Logo end" below therefore means the logo routine
returned, not that the pixels disappeared.

### Stage judgement

| Stage | A (none) | B (synthetic) | C (commercial) |
| --- | --- | --- | --- |
| 0 BIOS start | PASS | PASS | PASS |
| 1 Logo displayed | PASS | PASS | PASS |
| 2 Logo routine returned | PASS | PASS | PASS |
| 3 Media recognised by the BIOS | BLOCKED (`NO_DATA`, no media) | PASS | FAIL (`MEDIA_UNRECOGNISED`) |
| 4 IPL loaded | NOT_REACHED | NOT_APPLICABLE | NOT_REACHED |
| 5 IPL control transferred | NOT_REACHED | NOT_APPLICABLE | NOT_REACHED |
| 6 Game initialisation | NOT_REACHED | NOT_APPLICABLE | NOT_REACHED |
| 7 Game-specific screen | NOT_REACHED | NOT_APPLICABLE | NOT_REACHED |
| 8 Title screen | NOT_REACHED | NOT_APPLICABLE | NOT_REACHED |
| 9 Input / game start | NOT_REACHED | NOT_APPLICABLE | NOT_REACHED |

A is an approximation of "no media": the pinned core only runs when
`Media::IsReady()`, so with no disc the same DEV image is loaded as the card
with the CD unit forced on. The reset and boot code is the same, but this is
not a System-Card-mapped no-media boot; Stages 0-2 are judged on that basis.

For B, the payload is the project's diagnostic `cd_load_exec_payload.s`, not a
game and not an IPL, so Stages 4-5 are not applicable. Separately, B did reach
the diagnostic payload: the loader result at `$2300` was
`00 10 00 08 00 00 00` (success, stage 16, 2048 bytes), the payload marker at
`$3F00` was `A5 5A 00 00 F8 FF 3C`, and the CPU ended at `cd_halt_ok`. B
confirms the harness and the post-logo loader path; it does not claim a title
screen.

For C, the emulator did load the disc (TOC parsed) and the guest's READ(6)
completed with 2048 bytes and GOOD status. Stage 3 fails at the BIOS's own
media-signature check, not at the emulated drive.

## 5. First blocker

`cd_media_state` compares the first 18 user bytes of LBA 0 with this project's
synthetic-disc magic (`OSSPCE-CD-TEST-V1`) and returns `$02` when it differs
(`src/cd_media_state.s`, the `ms_cmp` / `@ms_unrecognised` path). The caller
accepts only `$01`:

```asm
; src/boot_cd_continue.s
jsr cd_media_state
cmp #$01
bne dev_media_halt
jmp cd_entry
```

`dev_media_halt` is `BRA dev_media_halt`. The observation matches the source:
for both commercial discs the LBA 0 transfer completed, `MS_RES` is
`02 06 00 08 ...`, and the CPU is parked at `$F028` forever. This is a
deliberate safe stop, not a crash, an infinite CD wait, or an emulator fault.

The same gate explains the no-media result: without a disc the drive answers
without DATA_IN, so the state is `$03` and the boot parks identically.

## 6. Why LBA 0 is not a general boot-sector location

A CD data area is addressed by track and `INDEX 01`, not by assuming that LBA 0
is the data track. The pinned core's own CUE parse during the run (CUE text
only; no BIN content read) showed that both tested commercial discs have an
audio track 1 starting at LBA 0, with the MODE1/2352 data track later. The
LBA 0 read therefore returns audio-track bytes (non-magic data in one case,
zeros in the other), and the signature check cannot succeed. This is a
structural explanation, not a claim about every disc.

## 7. Next blockers (code-derived predictions, not executed)

Because the gate was not bypassed, the following are read from the source and
are **not** measurements:

1. `cd_entry` reads LBA 5 and requires the `PCEX` header (magic, length, entry
   range, checksum) before jumping to `$3000` (`src/cd_load_exec_probe.s`).
   A commercial disc's IPL is not at LBA 5 and does not carry `PCEX`, so even
   an accepted disc is predicted to stop in `cd_halt_fail` at a header check.
   This is a conditional prediction; the `PCEX` rejection itself was not run
   against commercial media.
2. The normal DEV boot has no IPL loader connection. The PUBLIC IPL loader
   used by the experimental/G5 work needs the data track's `INDEX 01` LBA;
   [the #1274 survey](1274-boot-transition.md) records that discovery as not
   implemented in this boot path. [#729](https://github.com/mao2009/oss-pce-cd-bios/issues/729)
   (closed) covered stat-only `INDEX 01` derivation tooling, and
   [#802](https://github.com/mao2009/oss-pce-cd-bios/issues/802) covers the
   commercial IPL path with the experimental wiring.
3. If an IPL were loaded and executed, the next boundary would be the first
   unsupported BIOS API, tracked by
   [#635](https://github.com/mao2009/oss-pce-cd-bios/issues/635). The $4A
   blocker previously observed on commercial media
   ([#84](https://github.com/mao2009/oss-pce-cd-bios/issues/84)) is downstream
   of everything above.

## 8. Recommended priority

Host-side CUE analysis and guest-side media selection are different contracts.
`tools/cue_analysis.py` reads CUE/BIN layout on the host and is useful as a
development oracle; the BIOS never sees CUE text and must obtain TOC data from
the drive itself. Feeding a host-derived `IPL_SEL` into the normal DEV boot is
not automatic media identification.

Host side (validation oracle, not shipped logic):

1. Derive the expected `INDEX 01` LBA with `tools/cue_analysis.py` and check it
   against synthetic media layouts.

Guest/BIOS side (the actual contract to design and review):

1. Establish how TOC information is obtained (`CD_DINFO` `$0B`;
   [#236](https://github.com/mao2009/oss-pce-cd-bios/issues/236) /
   [#237](https://github.com/mao2009/oss-pce-cd-bios/issues/237) /
   [#238](https://github.com/mao2009/oss-pce-cd-bios/issues/238)), and
   identify AUDIO versus DATA tracks.
2. Define the MSF-to-LBA conversion contract and select the data track's
   `INDEX 01` LBA.
3. Validate the read range, the IPL header, the load address, and the entry
   point before any jump.
4. Reject invalid, unsupported, or unreadable media safely. A data track
   alone must never be accepted as a valid IPL.
5. Only then connect the loader to the normal DEV boot, preserving the bank map
   and the `$E800-$EFFF` reservation, and re-run this observation to record
   the first failing BIOS API with the #635 harness.

This handoff is tracked in
[#145](https://github.com/mao2009/oss-pce-cd-bios/issues/145), with cross-links
to #291, #635, #802, and the CD_DINFO issues. No bypass of the media gate, no
commercial-media-specific hard-coding, and no speculative API implementation
is proposed.

## 9. Safety contract

Unchanged by this observation: ROM size 256 KiB, existing bank placement, the
`$E800-$EFFF` reserved overlay, the formal ROM pins, the ALLOW/DENY contract,
normal DEV/G5 separation, the Artifact Guard trust boundary, genuine ABI
verification state, the Reference JSR gate, `DEV_CALLABLE`, and
`release_eligible=false`. A logo or a synthetic payload is not a compatibility
result and promotes none of these.

## 10. Evidence limits

- One emulator (pinned Geargrafx), no real hardware and no second emulator.
- Two commercial discs, one representative run each, no input, five emulated
  minutes; not an exhaustive compatibility survey.
- Commercial-media screenshots and detailed logs remain owner-local and are
  not published. The published screens are the project logo only.
- The observation probe is a local artifact; the reproducible in-repo checks
  for the same boot path remain
  `tests/integration/geargrafx_1274_boot_transition.py` and the host tests
  listed in [the #1274 note](1274-boot-transition.md).

## 11. Follow-up: data-track selection (#145)

A later change replaced the LBA 0 synthetic-magic decision for non-synthetic
media with a guest `READ TOC` data-track selection (`INDEX 01`) before the
existing loader. With that change the same commercial media reach Stage 3
(DATA track identified) and stop at the diagnostic `PCEX` header check
(Stage 4), instead of parking at `dev_media_halt` at Stage 2. The LBA 0 probe
and the synthetic-media path are unchanged. See
[Guest READ TOC and INDEX 01 selection](145-guest-toc-data-track.md). The
Stage 3 judgement in section 4 of this note is the historical record of the
earlier image, not a contradiction of the later result.
