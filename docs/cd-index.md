# CD documentation index

> Research / diagnostics only. Contract and observation notes; a PASS applies only to its stated evidence scope. Not proof of ABI parity, retail boot, or release eligibility.

## Contracts and ABI ledgers

| Document | Description |
| --- | --- |
| [CD_BASE contract](cd-base-contract.md) | Contract ledger for slot `$02` CD_BASE |
| [CD_BASE ABI ledger](cd-base-abi-ledger.md) | ABI evidence ledger for slot `$02`, candidate `$E006` |
| [CD_BASE proto v1](cd-base-proto-v1.md) | Real-action CD_BASE prototype v1 experiment note |
| [CD_BASE uncompleted conditions](cd-base-735-uncompleted.md) | Uncompleted CD_BASE conditions tracked under Issue #735 |
| [CD_READ contract](cd-read-contract.md) | Calling contract for `$03` CD_READ, candidate `$E009` |
| [CD_READ mode contract](cd-read-mode-contract.md) | One-sector, one-mode CD_READ contract |
| [CD_READ link v1](cd-read-link-v1.md) | Experimental CD_READ link contract v1 |
| [CD_READ commercial first-mode](cd-read-commercial-first-mode.md) | Commercial first-mode CD_READ experiment note |
| [CD_READ diagnostic](cd-read-diagnostic.md) | Independent development-only sector-read diagnostic |
| [CD_SEEK ABI ledger](cd-seek-abi-ledger.md) | Caller-side ABI and position-designation evidence ledger for slot `$04` |
| [CD_EXEC contract ledger](cd-exec-contract-ledger.md) | ABI contract ledger for slot `$05`, candidate `$E00F` |
| [CD_RESET contract](cd-reset-contract.md) | CD_RESET calling contract plus bus-reset diagnostic note |
| [CD_RESET DEV contract](01-cd-reset-contract.md) | Project-defined DEV contract for slot `$01` (bus reset, bounded); not the genuine ABI |
| [CD boot loader spec](cd-boot-loader-spec.md) | Minimal CD boot-loader spec and synthetic boot media |
| [CD load-and-execute probe](cd-load-exec-probe.md) | Development-only CD load-and-execute experiment |
| [CD media state](cd-media-state.md) | Minimal firmware-side CD media-state determination path |
| [Guest TOC data-track selection](145-guest-toc-data-track.md) | Normal DEV boot READ TOC track/type selection and INDEX 01 handoff (#145) |

## Device-layer observations

| Document | Description |
| --- | --- |
| [CD_STAT device observation](cd-stat-device-observation.md) | Device-layer observation for CD_STAT equivalent |
| [CD_SEEK device observation](cdseek-device-observation.md) | Device-layer execution record for CD_SEEK equivalent |
| [CD_SUBQ device observation](cdsubq-device-observation.md) | Device-layer observation diagnostic for CD_SUBQ |
| [CD-DA core observation](cdda-core-observation.md) | Real-core CD-DA observation diagnostic |
| [CD-DA unresolved facts](cdda-unresolved-facts.md) | Open facts remaining from CD-DA state observation |

## Reuse and survey context

| Document | Description |
| --- | --- |
| [CD OSS survey](cd-oss-survey.md) | Low-level CD control OSS survey with PENDING dispositions |
| [CD reuse decision (#309)](cd-reuse-decision-309.md) | Per-priority-CD-API OSS reuse decision table |
| [CD reuse dependency (#309)](cd-reuse-dependency-309.md) | OSS reuse classification and implementation dependency map |
