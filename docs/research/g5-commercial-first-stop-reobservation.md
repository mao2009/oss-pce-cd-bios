# G5 commercial first-stop re-observation (experimental G5 image)

DEV-only measurement. **NOT a compatible System Card BIOS**, not a BIOS ABI,
`release_eligible=false`, `G5_OBSERVED=false`.

- Base HEAD: `3588f93c6f57e22017c62a7109c231a3f7592f55` (`origin/main`)
- Core pin: Geargrafx `b49ae82a012eade566d72e9d61c9d95a5caa4da3`
- Toolchain pin: cc65 `71746c829e77f74c2b601a7d16821170c2610df3`
- Safety gates unchanged: reference JSR 0/81, genuine ABI VERIFIED 0/81,
  owner-approved DEV_CALLABLE 0.

## Method

1. `make dev-rom` (debug), then build the current G5 experimental image from
   this HEAD with `tools/build_ipl_loader_g5.py` (PUBLIC loader format,
   `$02` -> `cd_base_proto`, `$33` -> EX_DSPOFF fragment, `$03` -> CD_READ link,
   `$4A` left as stub). Output: 262144-byte DEV image, `build/debug/g5-comm`
   (gitignored).
2. Selection: one local commercial CUE, selected by anonymous index **0**
   from the repository-local read-only media directory. The 16-bit
   INDEX 01 LBA was derived stat-only (`commercial_media.data_track_index01_lba`,
   CUE text only, BIN content never read) and embedded in both `IPL_SEL` and
   the XSEL record; the value is not recorded here. The single MODE1/2352
   data track is track 2, so `--track 2` was used for the XSEL record.
3. Observation: `tests/integration/geargrafx_api_entry_probe.cpp` in
   `commercial` mode via `geargrafx_api_entry.run_probe`, APICALL capacity
   **64** (bounded maximum), budget 80,000,000 steps, cold and warm cycles.
   Media was snapshotted before and after; unchanged.
4. No game title, CUE/BIN name, path, hash, sector content, save, dump or raw
   trace is recorded. Only structural CPU/API facts below.

## Commands (shape; no private paths or selection value)

```sh
make dev-rom
python3 tools/build_ipl_loader_g5.py --mode debug --sel <stat-only derived> \
  --track 2 --output build/debug/g5-comm
# local-only driver: resolve media CUE index 0, derive the 16-bit LBA
# stat-only, build the G5 image above, then
# geargrafx_api_entry.run_probe(probe, rom, cue, labels, 80_000_000,
#                               "commercial", max_apicalls=64)
```

`TOOLS_DIR` pointed at the external pinned tool cache; cc65 and Geargrafx were
the pins listed above.

## Observed facts (OBSERVED)

API order, identical cold and warm, all three calls from the real jump table:

| seq | slot | method | table | entry PC | caller PC | SP before/after | delta | stack check | return matches |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | `$02` | JSR | yes | `$E006` | `$3014` | `$FF` / `$FD` | 2 | MATCH | true |
| 1 | `$33` | JSR | yes | `$E099` | `$3017` | `$FF` / `$FD` | 2 | MATCH | true |
| 2 | `$4A` | JSR | yes | `$E0DE` | `$301D` | `$FF` / `$FD` | 2 | MATCH | true |

Entry call-state (same for all three, cold and warm):
`MPR = [$FF, $F8, $80, $81, $82, $83, $84, $00]`, `X=0`, `Y=0`, `P=$05`,
`A=$02` (slot `$02`) then `A=$10` (slots `$33`, `$4A`).

**First stop point:** `$4A` stub halt.

- Halt PC `$E21D`, reason `api_unimplemented`, confirmed halt.
- `A=$10`, `X=$4A`, `Y=0`, `P=$05`, `SP=$FD` (the JSR push frame; the stub
  never returns).
- MPR at halt `[$FF, $F8, $80, $81, $82, $83, $84, $00]`.
- Cold and warm records are identical (API order, entry state, halt state).
- APICALL trace not truncated (`truncated=false`, `dropped=0`).

Harness verdict: `API_ENTRY_CONFIRMED` (entry observed + stub halt on the last
call). This is not a compatibility or ABI claim.

The commercial FIRST handler `$03` was **not called** on this disc. `$1E` was
not called either. No title screen was observed.

## Unknowns

- The genuine `$4A` contract (KEY_BIOS / EX_MEMOPEN candidate): parameters,
  flags, RAM/MPR/stack effects, error behavior. UNKNOWN.
- Register/VDC/IRQ detail beyond the probe fields; per-API necessity.
- Whether `$03` (CD_READ commercial FIRST) is reached after a genuine `$4A`
  return.
- Hardware behavior: Geargrafx observations are not proof of physical
  hardware.

## Next blocker

`$4A` (Issue #84) is the direct first stop for this disc: the experimental
image has no wired body for it, so the stub halts. `$1D` (Issue #39) is not
involved on this disc; `$03` remains unreached.
