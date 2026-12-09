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

Valid input: `cd_read_link_entry` runs. `RL_STAGE` is this wrapper's **own** progress
stage and is never the CD_READ link stage: `1` = entered/validating, `2` = CD_READ
transport called, `3` = copying, `4` = done. A link error is propagated unchanged
(`$60-$64`, `$70`, `$71`): `RL_CODE` = `A`, and exactly `RL_BYTES`, `RL_BYTES_HI`,
`RL_SCSI`, `RL_MSG`, `RL_LAST` are copied from `LINK_RES`; `RL_STAGE` stays `2` and
nothing is copied to the destination. Link success copies exactly 2048 bytes
`$2800-$2FFF` to `[dest, dest+2048)` (`dest >= $3000`, so there is no overlap).

Returns: `A` = code, `C=0/Z=1` on success, `C=1/Z=0` on error. `X`/`Y`/MPRs preserved
(no `TAM`, no `TXS`); `SP` balanced.

Side effects: `RL_RES $2330-$233A` on every call. On valid media the link writes
`$2800-$2FFF` and `LINK_RES $2320-$2329`; on full success `[dest, dest+2048)` is
written. A `NO_MEDIA`/`INVALID_LEN`/`INVALID_DEST`/CD_READ refusal path performs no
`$1800` access, no CDB write and no destination write.

### 2.1 Zero-page scratch ownership

On the HuC6280 the zero page is CPU `$2000-$20FF`, so ZP offset `$12` is physical
work RAM `$2012`. This linkage owns exactly ZP `$12-$16` (`$2012-$2016`):
`cp_src $12-$13`, `cp_dst $14-$15`, `cp_pages $16`. That is the complete allowed
write range, and it is written only on the copy path (link success); the values are
not preserved. No real conflict exists, so the scratch is kept (not moved and not
save/restored). Ownership check against the in-tree users:

| Range | Owner | Evidence |
| --- | --- | --- |
| ZP `$00-$11` (`$2000-$2011`) | `CD_READ_LINK_V1` transport temps | `src/cd_read_link.s` equates; `docs/cd-read-link-v1.md` says ZP `$00-$11` scratch |
| ZP `$12-$16` (`$2012-$2016`) | this linkage | `src/cd_ram_load_link.s` `cp_src`/`cp_dst`/`cp_pages` |
| `$2100-$21FF` | stack page | `src/reset_entry.s`, `src/dev_boot_internal.s` |
| `$2320-$233A` | `LINK_RES` / `RL_RES` result blocks | source equates; no ZP overlap |
| `$2800-$2FFF` | link staging buffer | source equates; no ZP overlap |
| `$3F00-$3F06`, `$3F10` | probe mailbox / return vector | `tests/integration/test_cd_ram_load_link.py` payload |
| ZP `$12-$16` elsewhere | none found | no other `src/*.s` ZP equate or operand in `$10-$1F`; `cd_read_commercial.s` saves only `$2000-$2011`; the IPL loader uses no ZP `$12-$16` |

CD_EXEC ABI zero-page reservations are UNKNOWN (Lane B contract not merged) and are
not claimed by this helper.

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

The real-core test runs cold and warm, loads one 2048-byte sector into `$3100` (not
`$3800`), and compares `$3100-$38FF` byte for byte plus its SHA-256 against the
synthetic sector. The negative calls each leave the other inputs valid, so each
refusal isolates its intended condition: invalid destination `$2FFF` (LBA+1),
invalid length `$07FF` (LBA+2, destination restored to `$3100`), no media (LBA+3,
destination and length restored), and CD_READ invalid state (positive LBA; the link
refuses on state before any transport). The LBA offsets make a wrongly issued
transfer visible in `$2800`; the payload returns through the probe mailbox, proving
no PC transfer.

The allowed upper boundary `dest = $3800` is **NOT_RUN** in real core: its
2048-byte destination `[$3800,$4000)` contains the harness result block at `$3900`
and the mailbox/return vector at `$3F00`/`$3F10`, so the load would overwrite the
observation and return data. No PASS is claimed for the upper boundary in real core;
the host model tests it.

| Environment | Result |
| --- | --- |
| Host model/source tests | PASS (`python3 -m unittest tests.host.test_cd_ram_load_link`) |
| Real core (pinned Geargrafx + pinned cc65, synthetic disc) | PASS: cold and warm, `dest=$3100`, length 2048, destination and staging SHA-256 `e0c08f876cf126e10156c1307f257c29411a9538bbcf865b33f3b638b1ed0397`; negatives `$66`/`$67`/`$60`/`$65` |
| Upper boundary `$3800` in real core | `NOT_RUN` (destination window overlaps `$3900` result block and `$3F00`/`$3F10` mailbox/return vector); covered by the host model |
| Commercial game compatibility | out of scope |

`BLOCKED` (never PASS) is reported when the pinned Geargrafx core or pinned cc65 is
unavailable.

## 5. Remaining work

1. Decide the genuine CD_EXEC ABI (Lane B contract) before any slot `$05` wiring.
2. Issue #243 owns control transfer, MPR/SP/IRQ handoff and the jump-table decision.
