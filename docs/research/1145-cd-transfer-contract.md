# Issue #1145: CD-ROM RAM CPU interface vs CD transfer (CD-DMA) contract

| Field | Value |
| --- | --- |
| Issue | [#1145](https://github.com/mao2009/oss-pce-cd-bios/issues/1145) `[FOLLOW_UP] CD-ROM RAM CPU interface vs CD transfer contract (CD-DMA): public-spec research and BLOCKED_CONTRACT record` (OPEN) |
| Parent | [#1068](https://github.com/mao2009/oss-pce-cd-bios/issues/1068) (blackbox verification; blackbox parent #1065) |
| Related, not duplicated here | [#188](https://github.com/mao2009/oss-pce-cd-bios/issues/188) (one-sector CD_READ destination/count), [#825](https://github.com/mao2009/oss-pce-cd-bios/issues/825) (slot `$0D` request-kind semantics), [#12](https://github.com/mao2009/oss-pce-cd-bios/issues/12) (CD_READ ABI), [#173](https://github.com/mao2009/oss-pce-cd-bios/issues/173) (in-core I/O monitoring) |
| Source of the CD-ROM RAM CPU-side verification | PR [#1114](https://github.com/mao2009/oss-pce-cd-bios/pull/1114), head `6983f5ec60520928c86d4247b36e6ae9191b944a`, merged as `5c82ff90a1e7f283c8567141a551ec2dfdcb6922` |
| Research base | `main` `532dcfc180b2aa06043c6bd528a12581e4800695`; branch `r43/cd-transfer-research` |
| Status | Research/documentation only. **BLOCKED_CONTRACT** for a CD transfer (CD-DMA) into CD-ROM RAM. No implementation. No emulator run in this task. |

## 1. Purpose

Issue #1145 records that the 64 KiB CD-ROM RAM array has been verified exhaustively
from the **CPU side** (PR #1114), while the **CD transfer (CD-DMA) contract into
that same RAM** has no consolidated public-specification basis. The two are
different contracts:

* **CPU-side CD-ROM RAM contract**: the CPU reads and writes CD-ROM RAM as
  ordinary mapped memory. This is measurable entirely from the guest CPU.
* **CD-transfer contract**: CD subsystem data is moved into CD-ROM RAM by some
  agent other than an ordinary CPU store (a device DMA engine, an auto-ACK data
  port used by a CPU loop, or a BIOS service that copies sectors to a RAM bank).

This document separates those contracts, classifies the available sources, and
records confirmed facts separately from unconfirmed items. It does not
reconstruct System Card internals, does not disassemble a BIOS, and does not
implement a guessed transfer path.

## 2. Sources and versions/SHAs

Evidence classes used below:

* **[HW-SPEC]** public PC Engine CD hardware specification.
* **[EMU]** emulator implementation source (a model, not a hardware specification).
* **[PROJ-DEV]** project-own DEV contract evidence and audits.
* **[REPO-DOC]** existing repository contract/ledger documentation.
* **[PUBLIC-REC]** public GitHub issue/PR record for this repository.

| Source | Version / SHA | Class | What it can establish | What it cannot establish |
| --- | --- | --- | --- | --- |
| Pinned Geargrafx source | `b49ae82a012eade566d72e9d61c9d95a5caa4da3`; archive SHA-256 `a80a3eae26a8efcd994350e84bbe73c975e406ced41f8f2404c88b00d4217f68` (`tools/dependencies.json`); GPL-3.0, read-only reference | [EMU] | What the pinned test core models: memory map, SCSI data path, ADPCM DMA | Real hardware behaviour; System Card ABI |
| CD-ROM RAM 64 KiB probe | `tests/integration/cdrom_ram_64k_probe.s`, `.cfg`; host pattern test `tests/host/test_cdrom_ram_pattern.py`; driver `tests/integration/geargrafx_mpr_bank_probe.py`; PR #1114 merged `5c82ff90` | [PROJ-DEV] | CPU-side read/write retention over banks `$80-$87` on the pinned core | Any device-originated transfer into CD-ROM RAM |
| Device-write audit | `docs/research/367-device-write-audit.md`, machine record `tests/fixtures/367_device_write_sites.tsv`, host check `tests/host/test_367_device_write_audit.py` | [PROJ-DEV] | Source-level inventory of writers to CD-ROM RAM in the pinned core | Absence of every indirect path; hardware behaviour |
| Block-transfer audit | `docs/367-block-transfer-audit.md` | [PROJ-DEV] | TII/TIN/TDD/TIA/TAI are CPU instruction state machines whose stores go through `Memory::Write` | A CD device DMA path |
| CD_READ contracts | `docs/cd-read-contract.md`, `docs/188-cd-read-transfer-mode-contract.md`, `docs/cd-read-mode-contract.md`, `docs/188-cd-read-mode-safety.md` | [REPO-DOC] | Caller-side facts; callee items that remain HYPOTHESIS/UNKNOWN; safety gates | The genuine `$E009` callee behaviour; it has not been run |
| ADPCM/AD_TRANS contract | `docs/research/ad-trans-contract.md` | [REPO-DOC] | The CD-sourced DMA that is implemented: SCSI data to **ADPCM RAM**; callee ABI unconfirmed | A DMA destination in CD-ROM RAM |
| CD OSS survey | `docs/cd-oss-survey.md` | [REPO-DOC] | Register/phase facts gathered from emulator sources (ares, MAME, Mednafen, Geargrafx) | An official hardware specification |
| System-card memory notes | `docs/system-card-rom.md`, `docs/architecture.md` | [REPO-DOC] | The Geargrafx-derived memory map and the project boundary that a System Card image does not supply Super CD physical RAM | The architectural name/ownership of the Super CD expansion on real hardware |
| Issue #1145 and PR #1114 text | `gh issue view 1145`; `gh pr view 1114` | [PUBLIC-REC] | Scope, acceptance criteria, and the explicit "CD-DMA writes into CD RAM: not run" statement | Any technical contract by itself |

**Hardware specification availability.** No public PC Engine CD hardware
specification document is present in the repository or in the external tool cache
used for this task. The only locally available low-level descriptions are
emulator implementations and repository documents derived from them. Therefore
no statement below about CD-DMA is labelled [HW-SPEC]; hardware-level items stay
UNKNOWN.

## 3. The two contracts and the ambiguity of "CD-DMA"

### 3.1 CPU-side CD-ROM RAM contract

The CPU maps a CD-ROM RAM bank into an MPR window and performs ordinary loads and
stores. This contract is about **CPU address mapping, retention, aliasing and
boundaries**. It says nothing about how CD data arrives in the RAM.

### 3.2 CD-transfer contract

The CD subsystem is the source of bytes and something moves them into CD-ROM RAM.
At least four different mechanisms are called "CD-DMA" in or around this project:

| Candidate meaning | Evidence | Destination | Status |
| --- | --- | --- | --- |
| ADPCM DMA (`AD_TRANS`-related) | [EMU] `adpcm_inline.h:191-226`; [REPO-DOC] `docs/research/ad-trans-contract.md`; [PROJ-DEV] `docs/research/367-device-write-audit.md` | **ADPCM RAM**, not CD-ROM RAM | Implemented in the pinned core; callee ABI unconfirmed |
| `$1808` auto-ACK data port ("fast CD" read) | [EMU] `cdrom.cpp:194-201`, `scsi_controller_inline.h:195-202`; [REPO-DOC] `docs/cd-oss-survey.md` | CPU register `A`, then wherever the CPU stores it | Implemented as `ReadData()` + `AutoAck()`; it is not a memory DMA |
| BIOS `CD_READ` destination mode (RAM bank `_bl`, `_al` sectors) | [REPO-DOC] `docs/cd-read-contract.md`, `docs/188-cd-read-transfer-mode-contract.md`; [PUBLIC-REC] #12/#188 | A CPU-visible RAM bank | Caller-side HYPOTHESIS; callee UNKNOWN; BLOCKED |
| A controller DMA engine that writes CD-ROM RAM without CPU stores | No [HW-SPEC] locally; no [EMU] path in the pinned core | CD-ROM RAM | **UNCONFIRMED** (not confirmed to exist, not confirmed to be absent on hardware) |

The rest of this document keeps these meanings separate. It does not silently
choose one.

## 4. Confirmed facts

### 4.1 CPU-side CD-ROM RAM (pinned Geargrafx)

| ID | Fact | Evidence | Class |
| --- | --- | --- | --- |
| C1 | CD-ROM RAM is a 64 KiB byte array (`u8 m_cdrom_ram[0x10000]`). | `memory.h:137` | [EMU] |
| C2 | Its size is `0x10000` when CD hardware is enabled, otherwise 0. | `memory.cpp:146` | [EMU] |
| C3 | Banks `$80-$87` map to the eight 8 KiB pages of CD-ROM RAM and are marked writable. | `memory.cpp:231-234` | [EMU] |
| C4 | A CPU store to a mapped bank goes through the ordinary `m_memory_map[bank][offset] = value` path. | `memory_inline.h:285-295` | [EMU] |
| C5 | CD hardware registers are a separate window: with MPR0 `$FF`, `$1800`-based offsets reach `CdRom::ReadRegister` / `CdRom::WriteRegister`, not CD-ROM RAM. | `memory_inline.h:130-137`, `memory_inline.h:349-356`; `cdrom.cpp:150-205`, `cdrom.cpp:250-330` | [EMU] |
| C6 | CD-ROM RAM writes in the pinned core are CPU stores plus reset initialization and host save-state restore. No SCSI/CD/ADPCM path references `m_cdrom_ram`. | `grep m_cdrom_ram src/` returns only `memory.cpp`, `memory.h`, `memory_inline.h`; `memory.cpp:151,153` (reset), `memory.cpp:506` (LoadState), `memory_inline.h:293` (CPU store) | [EMU] |

### 4.2 CD data path in the pinned Geargrafx

| ID | Fact | Evidence | Class |
| --- | --- | --- | --- |
| C7 | A READ(6) sector is read from the media into the SCSI controller's 2048-byte `m_data_buffer`. | `scsi_controller.cpp:32`, `:813-815` | [EMU] |
| C8 | The CPU obtains data by reading `$1801` (`ReadData()`, no auto-ACK) or `$1808` (`ReadData()` + `AutoAck()`). | `cdrom.cpp:159-163`, `:194-201`; `scsi_controller_inline.h:108-113`, `:195-202` | [EMU] |
| C9 | The only CD-sourced DMA in the pinned core pulls SCSI bytes into `m_write_value` and later stores them to `m_adpcm_ram[m_write_address]`. | `adpcm_inline.h:205` (`ReadData()` + `AutoAck()`), `:173` (`m_adpcm_ram[...] = m_write_value`) | [EMU] |
| C10 | No CD-sourced DMA targets `m_cdrom_ram`. | C6 and C9 together | [EMU] |

### 4.3 Project-own DEV contract (CPU side)

| ID | Fact | Evidence | Class |
| --- | --- | --- | --- |
| C11 | The 64 KiB probe writes and reads back every byte of banks `$80-$87` with two address-discriminating patterns (`A = lo ^ hi ^ bank`, `B = (lo + 2*hi + bank) mod 256`), cold and warm, and reports 65536/65536 matches per pattern per run. | `tests/integration/cdrom_ram_64k_probe.s`; `tests/integration/geargrafx_mpr_bank_probe.py`; PR #1114 | [PROJ-DEV] |
| C12 | The pattern pair is injective over all 65536 `(lo, hi)` pairs for a fixed bank; alias and bank-independence checks are sampled, not exhaustive. | `tests/host/test_cdrom_ram_pattern.py`; probe header comment | [PROJ-DEV] |
| C13 | `$88` is outside the 64 KiB contract and is observation-only: sampled writes are not retained. | probe `$88` section; `docs/blackbox-geargrafx-observation-findings.md` | [PROJ-DEV] |
| C14 | TII/TIN/TDD/TIA/TAI perform their destination stores through `Memory::Write`, i.e. they are CPU-originated stores that can land in CD-ROM RAM, not a CD device transfer. | `docs/367-block-transfer-audit.md`; `docs/research/367-device-write-audit.md` | [PROJ-DEV] |
| C15 | The device-write audit enumerates CD-ROM RAM writers as CPU-05 (`memory_inline.h:293`), with reset and host state-load rows. It found no CD or ADPCM transfer writing CD-ROM RAM directly in its search scope. | `docs/research/367-device-write-audit.md`; `tests/fixtures/367_device_write_sites.tsv` | [PROJ-DEV] |

### 4.4 What is confirmed about a CD transfer into CD-ROM RAM

| ID | Statement | Status | Basis |
| --- | --- | --- | --- |
| C16 | In the pinned Geargrafx, CD data reaches CD-ROM RAM only if CPU code reads `$1801`/`$1808` and stores the byte to a `$80-$87` bank (possibly with a block-transfer instruction). | Confirmed in emulator | C7-C10, C14 |
| C17 | The pinned Geargrafx has no device DMA whose destination is CD-ROM RAM. | Confirmed in emulator | C6, C9, C10 |
| C18 | A BIOS-mediated `CD_READ` RAM-bank transfer is a caller-side hypothesis, not a confirmed callee contract. | Unconfirmed | `docs/cd-read-contract.md`; `docs/188-cd-read-transfer-mode-contract.md` |
| C19 | A real-hardware CD-DMA into CD-ROM RAM is not established by any local source. | Unconfirmed | No [HW-SPEC] available |

## 5. Contradictions and terminology conflicts

| ID | Conflict | Resolution in this document |
| --- | --- | --- |
| X1 | "CD-DMA" is used for ADPCM DMA (CD-sourced bytes to ADPCM RAM) in the AD_TRANS/#367 material, while #1145 uses "CD-DMA into CD-ROM RAM". | Keep them separate: ADPCM DMA is confirmed and targets ADPCM RAM; a CD-ROM RAM DMA is UNCONFIRMED. Do not transfer the ADPCM contract to CD-ROM RAM. |
| X2 | `docs/blackbox-geargrafx-observation-findings.md` says "No CD-DMA write coverage" for the 64 KiB probe, which can read as if a CD-DMA path exists but is untested. | The probe covers CPU-side writes only. In the pinned core no CD-DMA-to-CD-ROM-RAM path exists to cover (C17). Whether hardware has one is UNKNOWN. |
| X3 | `docs/system-card-rom.md` lists "CD RAM, 64 KiB" at `$80-$87` and a separate "Super CD expansion, 192 KiB" at `$68-$7F` as card RAM; other text calls the Super CD memory simply CD RAM. | This document treats #1145's "CD-ROM RAM" as the 64 KiB CPU-visible array verified by #1114. The naming/ownership of the 192 KiB expansion is an emulator/configuration description, not a hardware fact confirmed here. |
| X4 | CD_READ destination modes are described with bank/sector wording in caller comments and declarations, while the caller code only copies `_dh` into `_al`. | Cross-linked to #188 and #12; not re-investigated here. Callee semantics remain UNKNOWN. |
| X5 | `$1808` is a "fast" data port with automatic ACK; calling it "DMA" would suggest memory transfer. | Geargrafx implements it as `ReadData()` + `AutoAck()` (C8), not as a memory DMA. The terminology is UNCONFIRMED. |

## 6. Unconfirmed items

| ID | Item | Current status | Why it is not confirmed |
| --- | --- | --- | --- |
| U1 | Existence of a hardware CD-DMA engine that writes CD-ROM RAM without CPU stores | UNKNOWN | No local public hardware specification; pinned emulator has no such path |
| U2 | If it exists: trigger, source, destination address/bank, count unit, byte order, alignment, completion/IRQ, error behaviour | UNKNOWN | U1 |
| U3 | Whether "CD-DMA" in #1145 means ADPCM DMA, `$1808` auto-ACK, `CD_READ` destination transfer, or a controller DMA | UNKNOWN | The term is used with different destinations; no local source defines it |
| U4 | `CD_READ` destination mode `_dh = 3` or `6`: what the callee does with `_bl`, `_al`, the destination offset, and the block base | UNKNOWN | Callee never executed; #188/#12 track this |
| U5 | `CD_READ` count unit (sector vs byte) and count 0/upper-bound behaviour | UNKNOWN | Caller code does not establish it; #188 tracks it |
| U6 | `CD_READ` return value, error codes, flags, MPR/stack/IRQ side effects | UNKNOWN | `CALLEE_REAL_CORE_RUNS = 0`; `docs/cd-read-contract.md` |
| U7 | Whether the 192 KiB Super CD expansion is "CD RAM", card RAM or both on real hardware | UNKNOWN | Emulator/configuration terminology only; no local hardware specification |
| U8 | CD-ROM RAM initial contents and reset values on hardware | UNKNOWN | Geargrafx uses a random or WRAM reset value (`memory.cpp:148-154`); that is an emulator choice |
| U9 | Whether ADPCM DMA address registers can ever select CD-ROM RAM on hardware | UNCONFIRMED | In Geargrafx the destination array is `m_adpcm_ram`; hardware not specified locally |

## 7. Applicability to DEV implementation

**Allowed now.** DEV code and probes may rely on the CPU-side contract:
CD-ROM RAM banks `$80-$87` are CPU-visible writable memory on the pinned core,
with the boundaries and retention recorded by #1114. Any DEV probe that reads or
writes CD-ROM RAM is still a CPU-side probe unless it explicitly demonstrates a
CD-sourced transfer.

**Not allowed now.** Do not implement a CD-transfer/CD-DMA path into CD-ROM RAM
from the current evidence. A guessed path would fix a destination, count unit,
trigger and completion model that no local source specifies. It would also
create a new device-originated write path while #173's pre-write blocking items
(#365, #366, #367) remain open.

**If a contract is later grounded**, a separate implementation issue would need
at least:

1. The exact mechanism (controller DMA, auto-ACK port loop, or BIOS service) and
   its register/command interface.
2. Source and destination description, including bank/MPR and offset, count unit,
   alignment, and wrap behaviour.
3. Completion, IRQ, timeout and error semantics.
4. CPU-visible side effects: MPR, stack, flags, return registers, and whether CPU
   access to CD-ROM RAM during a transfer is blocked, buffered or interleaved.
5. A real-core probe with positive, negative and boundary cases using synthetic
   media only.
6. A pre-write safety mechanism reviewed under #173, or an explicit decision that
   the path is outside the current in-core guard scope.

## 8. Why BLOCKED_CONTRACT remains

BLOCKED_CONTRACT is not a claim that the hardware feature does or does not exist.
It records that no contract is available to implement against:

1. **No public hardware specification is locally available.** The repository and
   tool cache contain emulator models and repo documents, not an official
   PC Engine CD hardware specification. Hardware-level CD-DMA semantics are
   therefore UNKNOWN.
2. **The pinned emulator has no CD-to-CD-ROM-RAM DMA path.** Its only CD-sourced
   DMA targets ADPCM RAM. There is nothing to observe or test in the current core
   for a CD-ROM RAM transfer.
3. **The BIOS-mediated alternative is an unverified callee contract.** `CD_READ`
   destination modes are HYPOTHESIS/UNKNOWN; the genuine callee has not been run
   (`CALLEE_REAL_CORE_RUNS = 0`). #188 owns that observation scope.
4. **The terminology is unresolved.** "CD-DMA" maps to at least three distinct
   mechanisms; implementing one would silently choose a meaning.
5. **The safety gates are not satisfied.** #173's children #365/#366/#367 are
   open, and device-originated writes are explicitly in scope there. Adding a
   transfer path now would widen the unguarded write surface.
6. **The CPU-side evidence is complete but not transferable.** #1114 proves CPU
   read/write retention over the 64 KiB array. It says nothing about a transfer
   engine, and treating it as transfer evidence would be an unsupported
   inference.

## 9. Acceptance criteria for follow-up

A follow-up can move beyond BLOCKED_CONTRACT only when all of these are met:

- [ ] A public hardware specification, or an independently reviewable emulator implementation other than the pinned Geargrafx, documents the CD-DMA mechanism into CD-ROM RAM (register/command, source, destination, count, completion, error).
- [ ] "CD-DMA" is defined explicitly and distinguished from ADPCM DMA, `$1808` auto-ACK, and BIOS `CD_READ` destination transfer.
- [ ] The CPU-side CD-ROM RAM contract and the CD-transfer contract are recorded in separate tables with separate evidence classes.
- [ ] Confirmed facts and UNKNOWN/HYPOTHESIS items are separated, with no hardware claim derived from an emulator-only fact.
- [ ] `CD_READ` destination/count/base semantics are grounded by #188/#12 evidence (or explicitly left out of scope).
- [ ] A synthetic-media real-core probe design exists with positive, negative and boundary cases, and a mutation/negative control that can fail.
- [ ] A pre-write blocking or containment decision is recorded under #173, or the path is explicitly out of the in-core guard scope.
- [ ] #188, #825 and #12 are cross-linked without duplicating their observation scope.
- [ ] Any implementation is a separate issue with real-core verification; #1145 remains documentation-only.

## 10. Scope boundaries with related issues

| Issue | Owns | This document |
| --- | --- | --- |
| #188 | One CD_READ destination mode, one sector, count boundary, callee observation and safety gates | Cites the callee uncertainty; does not design or run the observation |
| #825 | Slot `$0D` CD_SUBRQ/SUBRD request-kind semantics | Only cross-linked; not discussed |
| #12 | CD_READ ABI ledger and implementation tracking | Cites the ABI status; does not promote any row |
| #173 | In-core I/O monitoring and pre-write blocking | Cites the open gates; does not propose a guard implementation |
| #1068 | Blackbox verification parent | Records the #1145 follow-up status only |

## 11. Verification of this document

* Documentation/research only: no emulator execution, no real-core run, no
  reference BIOS run, no commercial media, no `./rom` access.
* No relative Markdown links are used. Repository paths are cited as inline code
  and were checked to exist in the tree; external issue/PR links are public records.
* The Geargrafx facts are source citations at the pinned revision listed in §2.
  They are emulator facts, not hardware proof.
