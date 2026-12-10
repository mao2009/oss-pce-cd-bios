# Issues #14 and #5: CD load-and-execute experiment (development-only)

An **original, isolated HuC6280 experiment** that reads one 2048-byte sector of a synthetic CUE/BIN disc with the
existing READ(6) path, validates a small header, copies the code it contains to work RAM at `$3000`, jumps there,
and checks the code's return marker. It is **not** a production BIOS, **not** `CD_READ` (API slot `$03`), **not** a
System Card compatibility claim, and **not** a successful System Card or commercial game boot.

## Pipeline and what each stage proves

| Stage | Mechanism | Observed by (pinned Geargrafx `b49ae82a`, real CPU) |
| --- | --- | --- |
| 1. payload | `src/cd_load_exec_payload.s`, assembled separately, linked at `$3000`, 28 bytes | `payload.bin` digest in the manifest |
| 2. data sector | `tools/build_cdload_exec.py` writes `PCEX`, entry offset, length, checksum, reserved, then the code into LBA 5 | sector bytes compared with the independent generator |
| 3. READ(6) | Stage 0 polls `$1800`-`$1804` with the Issue #5 protocol (copied, not linked) | `cd_data_done` reached, transferred bytes = 2048 |
| 4. RAM transfer | sector staged at `$2800`, code copied to `$3000` | RAM dump `$2800`-`$3FFF` equals sector + payload |
| 4b. copy boundary (#668) | `BUF`/`EXEC $3000-$30FF` seeded `$5A` before READ(6); success tail `$EXEC+len..$30FF` must stay sentinel | partial copy and 1-byte overshoot rejected by judges (stage 11 = copy blocked, no payload hints = execution blocked) |
| 5. MPR / stack | MPR set as in the Issue #5 diagnostic; payload reads MPR1 with `TMA #$02` and SP with `TSX` | MPR at halt `[ff f8 01 02 1f 03 04 00]`; payload-observed MPR1 `$F8`, SP `$FF` |
| 6. control transfer | `jmp (EXECVEC)` into `$3000` | `payload_entry` PC `$3000` |
| 7. marker | payload writes `$3F00`=`A5`, `$3F01`=`5A`, `$3F04`=MPR1, `$3F05`=SP, `$3F06`=`3C`, then `jmp (RETVEC)` | marker bytes in the RAM dump |
| 8. return | stage 0 `cd_payload_return` checks the marker, then halts at `cd_halt_ok` | `cd_halt_ok` confirmed for 64 instructions, cold AND warm |

PC order must be exactly `cd_buffer_ready`, `cd_data_done`, `payload_entry`, `payload_done`, `cd_payload_return`,
`cd_halt_ok`. The judge rejects any other order. The positive LBA cases also include a one-sector disc (LBA 0 is
both the first and the last sector).

## Sequential READ diagnostic (`BUF+7 = 1`)

The PCEX reserved byte is not a header field: `BUF+7 = 1` makes stage 0 issue one more READ(6) of the
next LBA before the header check, and `0` keeps the normal single-READ path. The repeat is bounded to
one even if the next sector also carries `1`; the repeat-bound scenario sets that byte in both sectors and
the judge requires exactly two READ command sequences (no third READ). The staging buffer is deliberately
not re-seeded before the second transfer, so the post-READ 2048-byte compare proves the whole buffer was
replaced rather than a stale prefix surviving. A second READ past the disc end must report the project-own
result block `(5, 5, 0)` and leave both the staging buffer and the `$3000` EXEC sentinel unchanged; at that
halt the judge also pins SP `$FF` and the full expected MPR to the DEV contract.

The probe's HIT records expose only the first 32 bytes of the staging buffer, so the between-READ
check is a 32-byte head check at `cd_data_done` and `cd_second_read`; it is not a whole-sector check.
Every checked HIT's real PC must equal its linked symbol address. The sequential-success judge also
requires the execution path after the second READ: the HIT order must be
`cd_second_read`, `payload_entry`, `payload_done`, `cd_payload_return` (steps increasing), and the full marker
tuple `A5 5A, MPR1, SP, trailer` must be the variant payload's. The emulator's phase trace must show two
complete `COMMAND -> DATA_IN -> STATUS -> MESSAGE_IN -> BUS_FREE` sequences with the two requested LBAs.
A record missing an execution HIT, arriving out of order, carrying a wrong PC or a wrong marker tuple is
rejected. The judges are also covered by synthetic-record host tests (`tests.host.test_cdload_exec`).
`exec-disc-manifest.json` is refreshed from the on-disc sector whenever a caller mutates the BIN.

## Negative cases (same judge; each must be rejected)

| Case | Expected guest result |
| --- | --- |
| No header on the disc (plain generator sector) | stage 11, `BAD_MAGIC` (20), 2048 bytes transferred, payload never reached |
| Magic byte flipped | `BAD_MAGIC` (20) |
| Code byte flipped (checksum mismatch) | `BAD_CHECKSUM` (23) |
| Entry offset = code length (invalid execution address) | `BAD_ENTRY_OFFSET` (21) |
| Length byte = 0 | `BAD_LENGTH` (22) |
| READ(6) for LBA 16 on a 16-sector disc | SCSI `PREMATURE_STATUS_PHASE` (5), 0 bytes |
| READ(6) for LBA `0x1FFFFF` | `PREMATURE_STATUS_PHASE` (5), 0 bytes |
| Drive abort at DATA-IN (`eject-in-data`) | `DATA_TIMEOUT` (4), 0 bytes (incomplete read) |
| Drive abort after 512 DATA_IN bytes (`eject-after-data=512`) | `DATA_TIMEOUT` (4), 512 bytes; staging buffer is the sector prefix, the rest is still the `$5A` sentinel |
| READ(6) with count = 2 (this experiment reads exactly one sector) | `INVALID_REQUEST` (9) at stage 1, 0 bytes |
| Step budget 1000 | `budget`, header never reached |
| Mutated observations (RAM code byte, marker MPR, MPR at halt, payload entry PC, missing return, unconfirmed halt, sector byte, result block, copy overshoot bytes, staging-buffer byte past a partial read) | rejected by the success/failure judge |
| Partial EXEC copy before a header failure (synthetic records, `tests.host.test_pcex_boundary`) | rejected by the failure judge (`EXEC sentinel overwritten`) |

## Commands

```sh
make setup
make dev-cdload-exec                  # build/<mode>/cdload-exec/cdload-exec-probe-not-bios.pce
python3 -m unittest tests.host.test_cdload_exec -v
make dev-cdload-exec-integration      # real Geargrafx; writes cdload-exec-evidence.json
make dev-cdload-exec MODE=release
cmp build/debug/cdload-exec/cdload-exec-probe-not-bios.pce build/release/cdload-exec/cdload-exec-probe-not-bios.pce
```

## Not proven

- `CD_READ` ABI, System Card layout, interrupt-driven transfer, retries, TOC or track-type handling.
- Real PC Engine hardware or a second emulator (NOT_TESTED).
- A partial sector read with bytes transferred strictly between 0 and 2048 is covered only by the deterministic
  `eject-after-data=N` abort; an abort at another SCSI phase is NOT_TESTED.
- Sequential-READ between-READ buffer observation is the 32-byte head only (a wider dump would change the
  shared probe's HIT record contract). Real PC Engine hardware or a second emulator is NOT_TESTED.
- A RAM copy fault (no RAM fault injection), an exec address other than `$3000`, and a payload larger than one sector.
  Length 256+, sector overflow and load-address excess are unrepresentable in one-byte PCEX (see `tests.host.test_pcex_boundary` and #668 evidence); the 255-byte maximum is proven on the real core, but a real-core negative for the unencodable values is NOT_RUN.
- Any compatibility, boot, or game-loading result. The default DEV ROM, the #4 startup ROM and the 81-entry API table
  are untouched and remain release-blocked.
