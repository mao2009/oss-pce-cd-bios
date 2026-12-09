# CD_EXEC RAM-load linkage V1 (Issue #241)

Status: **experimental DEV-only linkage. The genuine CD_EXEC ($05) callee ABI stays UNKNOWN/BLOCKED.
No ROM wiring, no PC transfer, no jump table.** `release_eligible=false`.

This document covers only `src/cd_ram_load_link.s` and its tests. The CD_EXEC caller/callee
contract is owned by [`cd-exec-contract-ledger.md`](cd-exec-contract-ledger.md); the CD_READ
transport contract is owned by [`cd-read-contract.md`](cd-read-contract.md).

## 1. What is reused, what is new

- Reused: the one-sector READ(6) transport, error and timeout paths of
  `CD_READ_LINK_V1` (`src/cd_read_link.s`), called by direct `JSR cd_read_link_entry`.
  The SCSI protocol is not re-implemented here.
- New: media/length/destination validation **before** any `$1800` access, and a staged
  copy of exactly 2048 bytes from the link staging buffer `$2800` to the validated
  destination.
- Out of scope: Issue #243 (control transfer / slot `$05` handoff). The helper never
  changes PC, never installs a jump table and is not a BIOS slot entry.

## 2. Contract `CD_RAM_LOAD_LINK_V1` (experimental, synthetic media only)

Entry: `JSR cd_ram_load_entry`, direct JSR by address, `RTS` returns.

Inputs (work RAM, read-only, preserved; experimental placements, **not** confirmed ABI):

| Address | Meaning |
| --- | --- |
| `$20F8/$20F9` | destination start LO/HI |
| `$20FA/$20FB` | requested length LO/HI; must be `$0800` (one sector) |
| `$20FC` | media flag: `0` = no media, nonzero = media present |
| `$2400-$2404`, `$20F2-$20F7` | CD_READ_LINK_V1 base/state/block/window inputs, delegated unchanged |

Validation order (all before `$1800` access or transport call):

| Condition | Code |
| --- | --- |
| media flag = 0 | `NO_MEDIA $65` |
| length != `$0800` | `INVALID_LEN $67` |
| destination outside `[$3000, $3800]` (the 2048-byte sector must fit in `$3000-$3FFF`) | `INVALID_DEST $66` |

Valid input: `cd_read_link_entry` runs. A link error is propagated unchanged
(`$60-$64`, `$70`, `$71`) with its stage/bytes/SCSI/message/last fields copied into
`RL_RES`; nothing is copied to the destination. Link success copies exactly 2048
bytes `$2800-$2FFF` to `[dest, dest+2048)` (`dest >= $3000`, so there is no overlap).

Returns: `A` = code, `C=0/Z=1` on success, `C=1/Z=0` on error. `X`/`Y`/MPRs preserved
(no `TAM`, no `TXS`); `SP` balanced.

Side effects: `RL_RES $2330-$233A` on every call. On valid media the link writes
`$2800-$2FFF` and `LINK_RES $2320-$2329`; on full success `[dest, dest+2048)` is
written. A `NO_MEDIA`/`INVALID_LEN`/`INVALID_DEST`/CD_READ refusal path performs no
`$1800` access, no CDB write and no destination write.

## 3. Unconfirmed CD_EXEC aspects

The Lane B CD_EXEC contract is not merged here. The following stay **UNKNOWN** and are
not assumed by this helper:

- slot `$05` entry address and call mechanism,
- caller argument/return register ABI,
- PC transfer on success (Issue #243),
- MPR/IRQ/SP state at entry.

The input placements `$20F8-$20FC` are this experiment's own convention, chosen next to
the existing `$20F2-$20F7` parameter area; they are not a CD_EXEC ABI.

## 4. Tests

Host (no emulator, no cc65):

```sh
python3 -m unittest tests.host.test_cd_ram_load_link -v
```

The host tests cover the Python mirror (`tools/cd_ram_load_model.py`) for the
validation boundaries, the no-side-effect paths, error propagation from the CD_READ
mirror, and static source checks (no `TAM`, no `JMP`, no `$E00F` wiring, constants equal
to the mirror, result block disjoint from `LINK_RES` and `$2800`).

Real core (pinned Geargrafx + pinned cc65, synthetic disc):

```sh
python3 -m unittest tests.integration.test_cd_ram_load_link -v
```

The real-core test loads one sector into `$3100`, compares `$3100-$38FF` byte for byte,
and then calls the helper with an invalid destination, invalid length, no media and a
CD_READ invalid state. The invalid-destination, invalid-length and no-media calls request
LBA+1/+2/+3 so a wrongly issued transfer would be visible in `$2800`; the invalid-state
call keeps the positive LBA (the link refuses on state before any transport). The payload returns through the probe mailbox, proving no
PC transfer.

| Environment | Result |
| --- | --- |
| Host model/source tests | see the PR validation section |
| Real core | `BLOCKED` when the pinned Geargrafx core or pinned cc65 is unavailable (no PASS is claimed) |
| Commercial game compatibility | out of scope |

## 5. Remaining work

1. Run the real-core test in an environment with the pinned tools and record the result.
2. Decide the genuine CD_EXEC ABI (Lane B contract) before any slot `$05` wiring.
3. Issue #243 owns control transfer, MPR/SP/IRQ handoff and the jump-table decision.
