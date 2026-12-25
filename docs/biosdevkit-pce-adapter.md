# PCE BiosDevKit Adapter

Synthetic media only. DEV ONLY, not a compatible System Card BIOS, not release eligible.

## Pinned BiosDevKit

- Commit: `52ac191d56d98c51aeadcf45fc6eda27ee4cf0b2`
- CLI version: `0.1.0` (required prefix `biosdevkit 0.1.0`)

## Usage

```sh
python3 tools/biosdevkit_pce_adapter.py --mode debug
python3 tools/biosdevkit_pce_adapter.py --mode release --required-biosdevkit
```

Options: `--rom`, `--biosdevkit`, `--required-biosdevkit`, `--timeout`, `--run-id`, `--out-dir`, `--source-revision`.

## Outputs (out-dir)

- `trace.jsonl` — Trace Event v1 JSONL (single run_id, stream_id `geargrafx-stage6`, cpu `huc6280`).
- `test-evidence-v3.json` — Test Evidence v3.
- `MANIFEST.sha256` — sha256sum manifest for trace.jsonl and test-evidence-v3.json.
- `evidence.json` — adapter summary mirroring v3 plus exit code.

## Formats

Trace Event v1 requires `schema_version=1,sequence,cpu,event,registers,run_id,stream_id`; event enum `bios_call|bios_return|interrupt|memory_write|device_event`; registers values strings; additionalProperties false (BDK accepts `address` and `details`). Events: session_start, per-case bios_call, RETURN->bios_return or TRAP->device_event halt, session_end.

Test Evidence v3 requires `schema_version=3,test_id,platform,result,source_revision,observations`; non-PASS requires reason; NOT_RUN reason enum `MISMATCH|TIMEOUT|INPUT_UNAVAILABLE|DISABLED|INVALID_INPUT`; source_revision 40 hex.

## Session semantics

One `run_id` for all events; monotonic `sequence`; sorted cases by slot. Cold/warm identical asserted by harness.

## NOT_RUN gaps

- screenshot capture (headless probe captures none)
- milestones (BDK milestone evaluation is library-only, no CLI)
- persistence/save
- disc swap
- genuine API ABI, commercial media, reference BIOS, real hardware

## Safety

Synthetic media only; never access `./rom/`; DEV ONLY not compatible; `release_eligible=false`; `dev_callable=false`.
