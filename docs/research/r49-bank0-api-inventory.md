# R4-9 Lane B/D: 81-API inventory and bank0 relocation plan

Status: **RESEARCH ONLY. DEV ONLY. No System Card compatibility implied.**
No reference BIOS code was read, disassembled, executed, or copied. No game-disc
bytes, titles, paths, hashes, sector contents, audio, saves or `./rom/` access of any
form appear here. Nothing was relocated in this lane; no `src/`, `spec/`, `tools/`
or count/hash pin is changed by this document.

## 1. Purpose and scope

This document answers two questions from actual build artifacts, not source line
counts:

1. **Inventory**: for each of the 81 API slots, where is it implemented, how many
   bank0 bytes does it consume, and which MPR/stack contract does it carry?
2. **Relocation plan**: if a body were moved out of bank0 into an extra 8 KiB bank,
   what is the **net** bank0 saving, and in what order should such migrations be
   attempted?

The normal DEV ROM is already multibank since PR #1106, so "relocate to a bank" is
an established mechanism, not a proposal. What is missing is a per-API accounting
of who is where and what moving another body would actually buy.

Non-goals: no ABI verification, no new bank map, no promotion decision, no
implementation, no reference-BIOS behaviour claim. Relocation classes and waves are
planning labels, not approvals.

## 2. Target, toolchain and conditions

| Item | Value |
| --- | --- |
| Target main SHA | `d00af136` (`d00af1363c8241def0ad42124a43e328b5037caf`), branch `r49/api-inventory` |
| Toolchain | cc65 `71746c829e77f74c2b601a7d16821170c2610df3` (`ca65`/`ld65` V2.19 - Git `71746c829`) |
| Python / platform | 3.12.3, Linux |
| Build profile (normal DEV) | `dev-multibank` via `spec/multibank_map_dev.json` |
| Build profile (experimental) | `multibank-experimental` via `spec/multibank_map.json` |
| Image | 262144 B = 32 x 8192 B; bank0 at MPR7 `$E000-$FFFF`, bodies at MPR6 `$C000-$DFFF` |
| ABI / release | `abi: UNVERIFIED`, `release_eligible: false` |

`make build` builds only the smoke fixture (`tools/build.py`), **not** the BIOS
image. The ROM measurements below come from `tools/build_rom.py`.

## 3. Reproduction

```sh
export TOOLS_DIR=/tmp/oss-pce-cd-bios-tools-1000
cd /tmp/r49-B

# normal DEV ROM (dev-multibank profile)
python3 tools/build_rom.py --mode debug
#   -> build/debug/bios-dev/{dev.map,dev.lbl,dev.dbg,api_table.s,manifest.json,bank1.map,bank3.map}

# multibank-experimental ROM (adds $34 -> bank2)
python3 tools/build_rom.py --profile multibank-experimental --mode debug
#   -> build/debug/bios-dev-multibank/{dev.map,dev.lbl,api_table.s,manifest.json,bank2.map,...}

# the numbers below are read from the artifacts:
sed -n '/Segment list/,$p' build/debug/bios-dev/dev.map
grep -E 'OVERRIDES|FALLBACK|APITABLE' build/debug/bios-dev/dev.map
cat build/debug/bios-dev/manifest.json
```

Every size in this document is an ld65 segment/object size or a manifest value from
those builds. No size was derived by counting source lines.

## 4. Evidence sources and table legend

| Code | Artifact |
| --- | --- |
| M | `build/.../dev.map` (module segment sizes, segment list, import list) |
| L | `build/.../dev.lbl` (linked symbol addresses) |
| T | `build/.../api_table.s` (generated 81-entry table: name, `jmp api_slot_XX`) |
| B | `build/.../bankN.map` (extra-bank `CODE` sizes) |
| C | `spec/c3_static_contracts.json` (per-file TAM/transfer/MMIO declarations) |
| S | source header contract (`src/overrides/*.s`, `src/trampoline/*`, `src/bank*/*`) |
| D | `dev.map` Imports list (cross-object dependencies) |
| P | `spec/multibank_map.json` / `spec/multibank_map_dev.json` |
| I | `spec/dev_implementations.json` (implementation ledger) |

Table columns: `Entry` = public table address `$E000 + 3*slot`; `Body` = linked body
entry (`$C000` for banked slots); `Body B` = body bytes; `Entry B` = 3 (JMP); `Disp B`
= dispatcher bytes in bank0 (`@ address`); `Shared B` = shared-tail bytes owned or
used; `Bank0 B` = attributable bank0 bytes (entry + body/dispatcher + stub and halt
share); `D>=` / `B>=` = minimum stack pointer at dispatcher / body entry;
`caller SP>=` = pre-JSR bound as stated by the source. Flag codes: `STUB`,`HALT`,
`IO`,`MPR0`,`IRQ`,`ZP`,`WRAM`,`MATH`,`STACK`,`SHARED`,`DEP`,`MULTIBANK`,`REG`,`NOOP`.

Bank0 attribution identity (verified numerically): the 81 `Bank0 B` values sum to
**1919.00** = APITABLE 243 + FALLBACK 292 + OVERRIDES 1384 for the normal DEV build.

## 5. Full 81-API inventory (normal DEV profile)

| Slot | Name | Impl | Entry | Body | Bank | Body B | Entry B | Disp B | Shared B | Bank0 B | MPR | Stack | Flags | Deps | Relocation class | Evidence | ABI | Issue/PR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `$00` | CD_BOOT | stub | `$E000` | $E100 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #9 |
| `$01` | CD_RESET | stub | `$E003` | $E105 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #10 |
| `$02` | CD_BASE | stub | `$E006` | $E10A | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #11 |
| `$03` | CD_READ | stub | `$E009` | $E10F | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #12 |
| `$04` | CD_SEEK | stub | `$E00C` | $E114 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #13 |
| `$05` | CD_EXEC | stub | `$E00F` | $E119 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #14 |
| `$06` | CD_PLAY | stub | `$E012` | $E11E | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #15 |
| `$07` | CD_SEARCH | stub | `$E015` | $E123 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #16 |
| `$08` | CD_PAUSE | stub | `$E018` | $E128 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #17 |
| `$09` | CD_STAT | stub | `$E01B` | $E12D | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #18 |
| `$0A` | CD_SUBQ | stub | `$E01E` | $E132 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #19 |
| `$0B` | CD_DINFO | stub | `$E021` | $E137 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #20 |
| `$0C` | CD_CONTNTS | stub | `$E024` | $E13C | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #21 |
| `$0D` | CD_SUBRQ / CD_SUBRD | stub | `$E027` | $E141 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #22 |
| `$0E` | CD_PCMRD | stub | `$E02A` | $E146 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #23 |
| `$0F` | CD_FADE | stub | `$E02D` | $E14B | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #24 |
| `$10` | AD_RESET | stub | `$E030` | $E150 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #25 |
| `$11` | AD_TRANS | stub | `$E033` | $E155 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #26 |
| `$12` | AD_READ | stub | `$E036` | $E15A | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #28 |
| `$13` | AD_WRITE | stub | `$E039` | $E15F | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #29 |
| `$14` | AD_PLAY | stub | `$E03C` | $E164 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #30 |
| `$15` | AD_CPLAY | stub | `$E03F` | $E169 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #31 |
| `$16` | AD_STOP | stub | `$E042` | $E16E | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #32 |
| `$17` | AD_STAT | stub | `$E045` | $E173 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #33 |
| `$18` | BM_FORMAT | stub | `$E048` | $E178 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #34 |
| `$19` | BM_FREE | stub | `$E04B` | $E17D | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #35 |
| `$1A` | BM_READ | stub | `$E04E` | $E182 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #36 |
| `$1B` | BM_WRITE | stub | `$E051` | $E187 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #37 |
| `$1C` | BM_DELETE | stub | `$E054` | $E18C | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #38 |
| `$1D` | BM_FILES | stub | `$E057` | $E191 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #39 |
| `$1E` | EX_GETVER | implemented | `$E05A` | $E224 | 0 | 5 | 3 | 0 | - | 8 | none | balanced (JSR only) | REG | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #40 |
| `$1F` | EX_SETVEC | stub | `$E05D` | $E196 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #41 |
| `$20` | EX_GETFNT | stub | `$E060` | $E19B | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #42 |
| `$21` | EX_JOYSNS | implemented | `$E063` | $E229 | 0 | 50 | 3 | 0 | - | 53 | MPR0=$FF window (restored) | B>=0x06 | IO,MPR0,IRQ | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #43 |
| `$22` | EX_JOYREP | implemented | `$E066` | $E25B | 0 | 2 | 3 | 0 | - | 5 | none | B>=0x02 | NOOP | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #44 |
| `$23` | EX_SCRSIZ | implemented | `$E069` | $E25D | 0 | 35 | 3 | 0 | - | 38 | MPR0=$FF window (restored) | B>=0x05 | IO,MPR0,IRQ | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #45 |
| `$24` | EX_DOTMOD | stub | `$E06C` | $E1A0 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #46 |
| `$25` | EX_SCRMOD | stub | `$E06F` | $E1A5 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #47 |
| `$26` | EX_IMODE | stub | `$E072` | $E1AA | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #48 |
| `$27` | EX_VMODE | stub | `$E075` | $E1AF | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #49 |
| `$28` | EX_HMODE | stub | `$E078` | $E1B4 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #50 |
| `$29` | EX_VSYNC | stub | `$E07B` | $E1B9 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #51 |
| `$2A` | EX_RCRON | stub | `$E07E` | $E1BE | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #52 |
| `$2B` | EX_RCROFF | stub | `$E081` | $E1C3 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #53 |
| `$2C` | EX_IRQON | stub | `$E084` | $E1C8 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #54 |
| `$2D` | EX_IRQOFF | implemented | `$E087` | $E280 | 0 | 2 | 3 | 0 | - | 5 | none | B>=0x02 | IRQ | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #55 |
| `$2E` | EX_BGON | implemented | `$E08A` | $E282 | 0 | 41 | 3 | 0 | - | 44 | MPR0=$FF window (restored) | caller SP>=0x05 | IO,MPR0,IRQ,WRAM | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #56 |
| `$2F` | EX_BGOFF | stub | `$E08D` | $E1CD | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #57 |
| `$30` | EX_SPRON | stub | `$E090` | $E1D2 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #58 |
| `$31` | EX_SPROFF | stub | `$E093` | $E1D7 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #59 |
| `$32` | EX_DSPON | implemented | `$E096` | $E2AB | 0 | 41 | 3 | 0 | - | 44 | MPR0=$FF window (restored) | caller SP>=0x05 | IO,MPR0,IRQ,WRAM | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #60 / PR #1103 |
| `$33` | EX_DSPOFF | stub | `$E099` | $E1DC | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #61 |
| `$34` | EX_DMAMOD | stub | `$E09C` | $E1E1 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #62 / PR #1011 (open) |
| `$35` | EX_SPRDMA | stub | `$E09F` | $E1E6 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #63 |
| `$36` | EX_SATCLR | stub | `$E0A2` | $E1EB | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #64 |
| `$37` | EX_SPRPUT | stub | `$E0A5` | $E1F0 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #65 |
| `$38` | EX_SETRCR | implemented | `$E0A8` | $E2D4 | 0 | 24 | 3 | 0 | - | 27 | caller MPR0=$FF (not remapped) | caller SP>=0x04 | IO,IRQ | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #66 |
| `$39` | EX_SETRED | implemented | `$E0AB` | $E2EC | 0 | 24 | 3 | 0 | - | 27 | caller MPR0=$FF (not remapped) | caller SP>=0x04 | IO,IRQ | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #67 |
| `$3A` | EX_SETWRT | implemented | `$E0AE` | $E304 | 0 | 40 | 3 | 0 | - | 43 | MPR0=$FF window (restored) | caller SP>=0x07 | IO,MPR0,IRQ | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #68 |
| `$3B` | EX_SETDMA | implemented | `$E0B1` | $E32C | 0 | 24 | 3 | 0 | - | 27 | caller MPR0=$FF (not remapped) | caller SP>=0x04 | IO,IRQ | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #69 |
| `$3C` | EX_BINBCD | implemented | `$E0B4` | $E344 | 0 | 32 | 3 | 0 | - | 35 | none | 3 bytes (JSR+PHX) | STACK | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #70 |
| `$3D` | EX_BCDBIN | implemented | `$E0B7` | $E364 | 0 | 37 | 3 | 0 | - | 40 | none | UNKNOWN (stack-only stated) | STACK | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #71 |
| `$3E` | EX_RND | implemented | `$E0BA` | $E389 | 0 | 50 | 3 | 0 | - | 53 | MPR1=$F8 (reads $2500) | pushes X (balanced) | WRAM,STACK | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #72 |
| `$3F` | MA_MUL8U | experimental | `$E0BD` | $C000 | 1 | 42 | 3 | 62 ($E710) | - | 65 | MPR6 save/switch/restore; MPR7 fixed; MPR1=$F8 | D>=0x0B / B>=0x05 | MULTIBANK,MATH,STACK | - | ALREADY_BANKED | M,L,T,C,B,P | UNVERIFIED (DEV); ref UNKNOWN | #436 / #1021 |
| `$40` | MA_MUL8S | implemented | `$E0C0` | $E3BB | 0 | 54 | 3 | 0 | - | 57 | none | B>=0x05 | MATH,STACK | - | LOW_BENEFIT | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #461 |
| `$41` | MA_MUL16U | implemented | `$E0C3` | $E3F1 | 0 | 77 | 3 | 0 | 5 used (<-$4F) | 80 | none | B in 0x04..0xF9 | MATH,STACK,SHARED | mul16s_epilogue ($4F) | BLOCKED_DEPENDENCY | M,L,T,C,D | UNVERIFIED (DEV); ref UNKNOWN | #448 |
| `$42` | MA_DIV16S | implemented | `$E0C6` | $E43E | 0 | 288 | 3 | 0 | 42 used (<-$43) | 291 | none | B>=0x07 | MATH,STACK,SHARED | div16u_finish ($43) | BLOCKED_DEPENDENCY | M,L,T,C,D | UNVERIFIED (DEV); ref UNKNOWN | #447 |
| `$43` | MA_DIV16U | implemented | `$E0C9` | $E55E | 0 | 182 | 3 | 0 | 42 owned (->$42) | 185 | none | B>=0x07 | MATH,STACK,SHARED | - | CONDITIONAL_RELOCATION | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #478 |
| `$44` | MA_SQRT | implemented | `$E0CC` | $E614 | 0 | 105 | 3 | 0 | - | 108 | none | caller SP>=0x06 | ZP,MATH | - | EASY_RELOCATION | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #78 |
| `$45` | MA_SIN | experimental | `$E0CF` | $C000 | 3 | 181 | 3 | 62 ($E74E) | - | 65 | MPR6 save/switch/restore; MPR7 fixed; MPR1=$F8 | D>=0x08 / B>=0x02 | MULTIBANK,MATH,STACK,ZP | - | ALREADY_BANKED | M,L,T,C,B,P | UNVERIFIED (DEV); ref UNKNOWN | #79 / #1021 |
| `$46` | MA_COS | implemented | `$E0D2` | $E67D | 0 | 9 | 3 | 0 | - | 12 | none | caller SP>=0x06 (D>=0x08 transitive) | MATH,DEP | $45 (tail JMP) | FIXED_BANK0 | M,L,T,C,D | UNVERIFIED (DEV); ref UNKNOWN | #80 |
| `$47` | MA_ATNI | stub | `$E0D5` | $E1F5 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #81 |
| `$48` | PSG_BIOS | stub | `$E0D8` | $E1FA | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #82 |
| `$49` | GRP_BIOS | stub | `$E0DB` | $E1FF | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #83 |
| `$4A` | KEY_BIOS / EX_MEMOPEN | stub | `$E0DE` | $E204 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #84 |
| `$4B` | PSG_DRIVE / PSG_DRIVER | stub | `$E0E1` | $E209 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #85 |
| `$4C` | EX_COLORC / EX_COLORCMD | stub | `$E0E4` | $E20E | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #86 |
| `$4D` | AD_STREAM_START | stub | `$E0E7` | $E213 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #87 |
| `$4E` | AD_STREAM_POLL | stub | `$E0EA` | $E218 | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #88 |
| `$4F` | MA_MUL16S | implemented | `$E0ED` | $E686 | 0 | 138 | 3 | 0 | 5 owned (->$41) | 141 | none | B in 0x08..0xF9 | MATH,STACK,SHARED | - | CONDITIONAL_RELOCATION | M,L,T,C | UNVERIFIED (DEV); ref UNKNOWN | #494 |
| `$50` | MA_DIV8U / MA_CBASIS | stub | `$E0F0` | $E21D | 0 | 5 | 3 | 0 | 2/58 | 8 + 2/58 | none | n/a (JMP; never returns) | STUB,HALT | api_unimplemented | FUTURE_UNIMPLEMENTED | M,L,T | UNVERIFIED (DEV); ref UNKNOWN | #90 |

Notes on individual rows:

- `$34` is a stub **in the normal DEV profile** (`FUTURE_UNIMPLEMENTED`). The
  multibank-experimental profile already banks it: dispatcher 85 B at `$E70B`
  (R3-02 carry-merge path), body 40 B at `$C000` in bank2, ledger issue #62 / open
  PR #1011. Its classification in that profile would be `ALREADY_BANKED`.
- `$3F` and `$45` are `ALREADY_BANKED` in both profiles; their `Body B` is the
  bank-resident body, their `Disp B` the bank0 trampoline.
- `$46` tail-jumps to `$45`'s bank0 entry; `$42` tail-jumps to `div16u_finish`
  owned by `$43`; `$41` tail-jumps to `mul16s_epilogue` owned by `$4F`.
- The 58 stub rows share one 2-byte `api_unimplemented` halt loop (`2/58 B` each).

## 6. Classification

Rules applied in this order:

1. `ALREADY_BANKED` - body linked in a bank other than 0.
2. `FUTURE_UNIMPLEMENTED` - no body; slot still points at a FALLBACK stub.
3. `FIXED_BANK0` - another body tail-jumps to this slot's bank0 entry, so moving
   it alone would change the caller's bank context.
4. `BLOCKED_DEPENDENCY` - body tail-calls code owned by another slot and cannot
   move alone.
5. `CONDITIONAL_RELOCATION` - positive net saving, but shared-code ownership and
   dependents must be resolved in the same change.
6. `EASY_RELOCATION` - positive net saving, no MPR/I/O/shared dependency.
7. `LOW_BENEFIT` - body is smaller than one dispatcher instance (net <= 0).
8. `BLOCKED_CONTRACT` - contract requires bank0 context. **No slot currently
   qualifies**: no measured contract states that its body must execute in bank0,
   and the dispatcher preserves MPR6/MPR7. It is kept as a defined class for
   future bodies.

| Class | Count | Slots |
| --- | --- | --- |
| ALREADY_BANKED | 2 | `$3F`, `$45` |
| FUTURE_UNIMPLEMENTED | 58 | every stub (incl. `$34` in the normal profile) |
| FIXED_BANK0 | 1 | `$46` |
| BLOCKED_DEPENDENCY | 2 | `$41`, `$42` |
| CONDITIONAL_RELOCATION | 2 | `$43`, `$4F` |
| EASY_RELOCATION | 1 | `$44` |
| LOW_BENEFIT | 15 | `$1E`,`$21`,`$22`,`$23`,`$2D`,`$2E`,`$32`,`$38`,`$39`,`$3A`,`$3B`,`$3C`,`$3D`,`$3E`,`$40` |
| BLOCKED_CONTRACT | 0 | - |
| **Total** | **81** | |

## 7. Bank0 breakdown

### 7.1 normal DEV (`dev-multibank`)

| Region | Bytes | Notes |
| --- | --- | --- |
| API table `$E000-$E0F2` | 243 | 81 x 3-byte `JMP`; fixed cost |
| Alignment gap `$E0F3-$E0FF` | 13 | FALLBACK is pinned at `$E100` |
| FALLBACK (common/stubs) `$E100-$E223` | 292 | 58 stubs x 5 + 2-byte halt |
| OVERRIDES bodies | 1260 | 21 bank0 bodies (interleaved with the dispatchers)
| Dispatchers (inside OVERRIDES) | 124 | `$3F` 62 + `$45` 62 |
| OVERRIDES total `$E224-$E78B` | 1384 | 1260 + 124 |
| Free below overlay `$E78C-$E7FF` | 116 | headroom |
| Reserved `$E800-$EFFF` | 2048 | diagnostic probe overlay (must stay `$FF`) |
| BOOT `$F000-$F004` | 5 | reset/startup entry |
| Free `$F005-$FFF5` | 4081 | |
| VECTORS `$FFF6-$FFFF` | 10 | |
| **Total** | **8192** | sum of all regions |

`used` (sum of linked segments) = 1934, `free` = 6258, `headroom_to_overlay` = 116.
The manifest's `bank_usage[0]` reports exactly these values; the 13-byte gap and the
reserved/upper-free regions explain the difference between `free` and the window.

### 7.2 multibank-experimental

| Region | Bytes | Notes |
| --- | --- | --- |
| API table | 243 | unchanged |
| Alignment gap | 13 | unchanged |
| FALLBACK | 287 | 57 stubs x 5 + 2 (because `$34` is overridden) |
| OVERRIDES bodies | 1260 | same 21 bank0 bodies |
| Dispatchers | 209 | `$3F` 62 + `$45` 62 + `$34` 85 (R3-02) |
| OVERRIDES total `$E21F-$E7DB` | 1469 | |
| Free below overlay | 36 | headroom |
| Reserved overlay | 2048 | |
| BOOT + VECTORS | 15 | |
| Free `$F005-$FFF5` | 4081 | |
| **Total** | **8192** | |

`used` = 2014, `free` = 6178, `headroom_to_overlay` = 36. Check:
1934 (normal) + 85 (`$34` dispatcher) - 5 (one stub removed) = 2014.

### 7.3 Maximum R3-02 variant

**Definition used here**: the bank0 layout that contains the maximum R3-02 form
permitted by the verifier - the carry-merge diamond in the `$34` dispatcher
(`FAR_RESULT_CARRY`, `_verify_slot34_carry_diamond`). R3-02 allows branches only
for `$34` and only the exact diamond shape, so this *is* the maximum R3-02 form.

Measured: the `$34` dispatcher is **85 B** with the diamond versus **62 B** without
(assembled both ways in this lane from `src/trampoline/multibank_dispatcher_34.s`;
delta **+23 B**). Because the experimental build already uses the diamond, its
bank0 breakdown (7.2) *is* the maximum-R3-02 breakdown: `used` 2014, headroom 36.
The plain-`$34` counterfactual would be 1991 used / 59 headroom.

The `docs/1020-mb-laneB-dispatcher.md` note says "+9 for the `$34` carry path";
that figure does not match the linked difference. The linked measurement (+23) is
authoritative here; what the +9 counted is UNKNOWN.

**Caveat**: if "maximum R3-02 variant" was meant as a different build configuration,
that intent is UNKNOWN; no other R3-02 maximum is representable in the artifacts.

### 7.4 Sum consistency

For every column the region arithmetic equals 8192 exactly, and the manifest
`used` equals the sum of linked segment sizes (1934 / 2014). The API attribution
sums to 1919 = table + fallback + overrides, leaving BOOT + VECTORS = 15.

## 8. Other banks: usage, free space, reserved regions, mapping constraints

| Bank | normal DEV used/free | experimental used/free | Contents |
| --- | --- | --- | --- |
| 0 | 1934 / 6258 | 2014 / 6178 | table, stubs, dispatchers, 21 bodies, BOOT, VECTORS; `$E800-$EFFF` reserved |
| 1 | 42 / 8150 | 42 / 8150 | `$3F` MA_MUL8U body |
| 2 | 0 / 8192 | 40 / 8152 | experimental `$34` body only |
| 3 | 181 / 8011 | 181 / 8011 | `$45` MA_SIN body |
| 4-31 | 0 each | 0 each | `$FF` padding (must stay padding) |

Mapping constraints (from `spec/rom-contract.json`, `spec/multibank_map*.json`,
`tools/multibank_link.py`, `src/bank*.cfg`):

- Extra banks are mapped through **MPR6** at `$C000-$DFFF`; each window is exactly
  8192 B; body entry is `$C000`; each bank image sits at file offset `bank * 8192`.
- MPR7 (`$E000-$FFFF`) stays bank0 and is never switched by a dispatcher.
- `MPR1 = $F8` (work RAM / stack page) is a caller precondition for every dispatcher.
- Undeclared banks must be all `$FF`; a bank declared but empty is refused.
- Bank0 bodies may not be declared in a bank map (`plan_banks` refuses bank 0).
- No per-bank ceiling is formally defined for banks 1-31 beyond the 8192 B window;
  bank0 alone has the `$E800` overlay floor.
- Bank2 is already claimed by the experimental `$34` map, so new normal-DEV
  placements should use bank 4+ unless the profiles are deliberately merged.

## 9. Contracts

### 9.1 MPR

- Dispatcher: save MPR6 on the stack (`tma6`/`pha`), `tam6` to the target bank,
  restore from the stack, then `rts`. No fixed RAM cell, no `$20FE`.
- MPR7 fixed bank0; **no** `tam7`/`tma7` anywhere.
- MPR1 = `$F8` caller precondition (stack page). Bodies `$2E/$32/$3A/$21/$23` open an
  MPR0 = `$FF` VDC/joypad window and restore it; `$38/$39/$3B` require the caller's
  MPR0 = `$FF` and never remap it.

### 9.2 Stack

The dispatcher costs a fixed net **6 bytes** before the body runs, so
`dispatcher_entry_min - 6 == body_entry_min` is re-proved per slot
(`STACK_BOUNDS` in `tests/host/test_wave4_laneB_dispatcher.py`):

| Slot | Dispatcher entry | Body entry |
| --- | --- | --- |
| `$34` | `$0A` | `$04` |
| `$3F` | `$0B` | `$05` |
| `$45` | `$08` | `$02` |
| `$41` (planned) | `$0A` | `$04` |
| `$42`/`$43` (planned) | `$0D` | `$07` |
| `$44` (planned) | `$0A` | `$04` |
| `$4F` (planned) | `$0E` | `$08` |

A slot without a row fails closed. Banked bodies must not use `$21xx,X` with a
non-zero base plus a wrapped X; the dispatchers use `$2100,X` with an exact
in-page offset.

### 9.3 Shared code and dependencies

- `$42` -> `div16u_finish` (42-byte tail owned by `$43`, `jmp` same-bank).
- `$41` -> `mul16s_epilogue` (5-byte tail owned by `$4F`, `jmp` same-bank).
- `$46` -> `$45` (`jmp api_slot_45`, crossing into a banked dispatcher today).
- 58 stubs share the 2-byte `api_unimplemented` halt.

## 10. Relocation economics

For a body of `N` bytes moved to a bank with an inline dispatcher of `D` bytes:

```
NET bank0 saving = N - D          (the 3-byte table entry stays; it is NOT a saving)
D = 62 (plain far_call instance) or 85 ($34 R3-02 carry-merge instance)
```

There is no alignment effect: all segments are `Align=00001` and OVERRIDES is
contiguous, so the linked delta equals the arithmetic delta.

| Group | Bodies removed | Dispatchers added | Net | Cumulative |
| --- | --- | --- | --- | --- |
| `$44` | 105 | 62 | **+43** | 43 |
| `$41` + `$4F` | 215 | 124 | **+91** | 134 |
| `$42` + `$43` | 470 | 124 | **+346** | **480** |

Every other implemented body is net-negative with an inline dispatcher, because
its body is smaller than 62 B: `$40` 54 (-8), `$3E`/`$21` 50 (-12), `$2E`/`$32` 41
(-21), `$3A` 40 (-22), `$23` 35 (-27), `$3C` 32 (-30), `$3D` 37 (-25),
`$38`/`$39`/`$3B` 24 (-38), `$1E` 5 (-57), `$22`/`$2D` 2 (-60). `$46` (9 B, -53) is
additionally `FIXED_BANK0`. The 58 stubs have no body to move.

**Dispatcher reuse**: today every instance is a separate inline copy (62 B), so
reuse is 1. `docs/1020-mb-laneB-dispatcher.md` evaluated a shared-tail form (27 B
prefix + one 35 B tail) and rejected it at N=1; at N=5 it would raise the ceiling to
790 - (5*27 + 35) = **620 B**. That is future benefit only, not a current plan.

**Future rule**: a newly implemented body should be placed in a bank only when
`N > 62` (or when a shared dispatcher is adopted); otherwise bank0 is cheaper and
the 5-byte stub -> body conversion is the only bank0 delta (+N-5).

## 11. Ranked candidates

Scores 1-5 (5 best). Unweighted sum; net saving is listed first because it is the
objective, but risk and verification cost decide the order between close scores.

| Rank | Candidate | Net | Disp reuse | Contract clarity | Independence | Regression risk (5=low) | Verification cost (5=cheap) | Session conflicts (5=none) | Future benefit | Score |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `$44` | 43 | 2 | 5 | 5 | 5 | 4 | 5 | 3 | **32** |
| 2 | `$41`+`$4F` | 91 | 3 | 4 | 3 | 3 | 3 | 4 | 4 | **28** |
| 3 | `$42`+`$43` | 346 | 3 | 4 | 3 | 2 | 2 | 4 | 5 | **28** |

Rank 2/3 tie. `$41`+`$4F` goes first on lower regression risk and cheaper
verification; if bank0 pressure becomes urgent, swapping them (346 first) is
defensible - the scores are close while the savings are not.

Why not rank by net alone: the 346-B pair needs two bodies, a shared tail and four
real-core suites in one change; the 43-B single body proves the per-slot migration
process (map entry, STACK_BOUNDS row, verifier, hash re-pin) at the lowest cost.

## 12. Wave plan

All waves are **proposals**. Nothing here is approved, and this lane relocated
nothing. Target banks are chosen to avoid banks 1/2/3; they can be revised.

### Wave 1 - `$44` MA_SQRT (Issue #78)

- APIs: `$44`. Target bank: **4**. Expected saving: **+43 B**.
- Bank0 after: 1891 used, headroom 159. Bank4: 105 B used.
- Dependencies: none (no MPR, no I/O, ZP `$F7-$FF` only, stack `caller SP>=6`).
- Acceptance: normal DEV build succeeds with `verify_multibank` for `$44`; API
  table entry `$E0CC` unchanged; 256 KiB image; bank4 window exactly 105 B; ABI
  stays UNVERIFIED; `release_eligible=false`.
- Required regressions: `tests/host/test_ma_sqrt_dev.py`,
  `tests/host/test_wave4_laneB_dispatcher.py` (new `STACK_BOUNDS[0x44]`),
  multibank verifier tests, `test_dev_capacity_floor.py`,
  `test_696_default_image_hash.py` (re-pin), manifest/provenance tests, and the
  real-core `tests/integration/geargrafx_dev_sqrt.py`.
- Issue/PR split: Issue #78; one PR.

### Wave 2 - `$41` + `$4F` (Issues #448, #494)

- APIs: `$41` MA_MUL16U and `$4F` MA_MUL16S (co-migration: `$41` jumps to
  `mul16s_epilogue` owned by `$4F`). Target bank: **5**. Expected saving: **+91 B**.
- Bank0 after: 1800 used, headroom 250. Bank5: 215 B used.
- Dependencies: shared 5-byte epilogue; both need `STACK_BOUNDS` rows
  (`$41` `$0A`/`$04`, `$4F` `$0E`/`$08`); T=0 caller precondition.
- Acceptance: both bodies in one bank, one dispatcher each; epilogue exists once;
  no cross-bank `jmp`; bank5 <= 8192.
- Required regressions: `test_ma_mul16u_dev.py`, `test_ma_mul16s_dev.py`,
  `test_ma_mul16s_model.py`, dispatcher tests, verifier, capacity floor, hash
  re-pin, real-core `geargrafx_dev_mul16u.py` and `geargrafx_dev_mul16s.py`.
- Issue/PR split: Issues #448 and #494; one PR for the pair (splitting would leave
  one body unable to link).

### Wave 3 - `$42` + `$43` (Issues #447, #478)

- APIs: `$42` MA_DIV16S and `$43` MA_DIV16U (`$42` jumps to `div16u_finish` owned
  by `$43`). Target bank: **6**. Expected saving: **+346 B**.
- Bank0 after: 1454 used, headroom 596. Bank6: 470 B used.
- Dependencies: shared 42-byte finish tail; `STACK_BOUNDS` `$0D`/`$07` for both;
  T=0 caller precondition.
- Acceptance: both bodies in one bank, tail exists once, no cross-bank `jmp`;
  bank6 <= 8192.
- Required regressions: `test_ma_div16s.py`, `test_ma_div16u_dev.py`, dispatcher
  tests, verifier, capacity floor, hash re-pin, real-core
  `geargrafx_dev_div16s.py` and `geargrafx_dev_div16u.py`.
- Issue/PR split: Issues #447 and #478; one PR for the pair.

### Wave 4 - policy and re-evaluation (no bank0 saving expected)

- Remaining 76 slots yield **0 B**: 15 `LOW_BENEFIT`, 1 `FIXED_BANK0` (`$46`),
  2 `ALREADY_BANKED`, 58 `FUTURE_UNIMPLEMENTED`.
- Deliverables: (a) adopt the placement rule "bank only when `N > 62`, else keep
  bank0"; (b) decide whether to revisit the shared-tail dispatcher when N >= 2
  (potential ceiling 620 B); (c) when a stub is implemented, decide bank placement
  before writing the body; (d) re-check `$46` if `$45` ever moves back to bank0.
- Issue #1020 (umbrella); no PR unless a policy decision changes.

## 13. Unknowns and limits

- Reference System Card ABI for all 81 slots: **UNKNOWN**; DEV contracts are
  project-own and ABI remains UNVERIFIED.
- IRQ reentrancy and T=1 entry across the MPR6 switch window: UNVERIFIED (#1024).
- "Maximum R3-02 variant" was interpreted as the carry-merge maximum (section
  7.3); any other intended meaning is UNKNOWN.
- The `+9` growth figure in `docs/1020-mb-laneB-dispatcher.md` is not reproducible
  from linked sizes (measured +23).
- Shared-tail dispatcher economics are a design-note estimate, not a build.
- There is no formal per-bank budget policy for banks 1-31 yet.
- `$3D`'s stack bound is not stated by its contract: UNKNOWN.
- Real-core proof of any relocated body is owed per slot and not claimed here.
- Whether bank2 should stay reserved for the experimental `$34` or be reused by
  normal DEV is an Owner decision.

## 14. Related issues and PRs

- Multibank foundation: #1020 (umbrella), #1021 (Wave2 PoC), PR #1023 (PoC merge),
  #1024 (runtime proof), #1025 (promotion), PR #1106 (normal DEV multibank).
- `$34` EX_DMAMOD: #62, open PR #1011.
- Capacity/diet context: #926, #1011, #1043, #1160 (MA_SQRT diet), #1020 lane E.
- Already banked slots: #436 (`$3F`), #79 (`$45`).
- Per-slot API issues: #9-#90 (see `docs/api-inventory.md`); waves 1-3 use #78,
  #448/#494, #447/#478.
- VDC/EX family implemented slots: #43-#72, PR #1103 (`$32`).

## 15. Conclusion

At `d00af136` the normal DEV ROM uses **1934 of 8192 bank0 bytes** (116 B below
the `$E800` overlay floor), so bank0 capacity is not currently blocking any single
implementation. Of the 23 implemented slots, only **five bodies** have a positive
net bank0 saving under the inline dispatcher, in three dependency groups, with a
maximum of **480 B** (bank0 -> 1454 used). Two of those groups are pairs that must
migrate together because of same-bank shared tails. Everything else is either
already banked, too small to pay for a 62-byte dispatcher (`LOW_BENEFIT`), or has
no body yet. The recommended order is `$44` (43 B, process proof), then
`$41`+`$4F` (91 B), then `$42`+`$43` (346 B); the 2048-byte reserved overlay
remains the largest locked block and is an Owner decision, not a relocation.

---

## 16. R51 re-measurement (2026-12-10, target `a6bf33e4`)

This section supersedes sections 5-7 for **current** bank0 numbers only. The earlier
sections were measured at `d00af136` and are kept as dated history; their figures are
not merged with the ones below.

| Item | Value |
| --- | --- |
| Target main SHA | `a6bf33e40bbc394ef1c3c51080bf88e97b081358` (`a6bf33e4`, main) |
| Branch HEAD measured | `62765c5ab5af92f2cb32c44193e5405a5971d6c5` (merge of `a6bf33e4`; tree of `src/` and `spec/` identical to the target) |
| Toolchain | cc65 `71746c829e77f74c2b601a7d16821170c2610df3` (`TOOLS_DIR=/tmp/oss-pce-cd-bios-tools-1000`) |
| Profiles built | `dev-multibank` (`python3 tools/build_rom.py --mode debug`), `multibank-experimental` (`--profile multibank-experimental`), and the maximum existing variant (definition in 16.3) |

**Address convention**: every range below is **inclusive** `$START-$END`, inside the
8 KiB bank0 CPU window `$E000-$FFFF`. `used` is the sum of linked ld65 segment sizes
(the manifest `bank_usage[].used`); `free = 8192 - used`; `headroom_to_overlay` is the
number of contiguous free bytes between the end of the last linked segment and the
first reserved byte `$E800` (i.e. `$E800 - first_free`). A byte belongs to exactly one
region; shared code is counted once. All segments are `Align=00001`.

### 16.1 normal DEV (`dev-multibank`): used 1970, free 6222, headroom 80

| Region | Inclusive range | Bytes | Source |
| --- | --- | --- | --- |
| API table (`APITABLE`, 81 x 3-byte `JMP`) | `$E000-$E0F2` | 243 | `dev.map` |
| Alignment/padding gap | `$E0F3-$E0FF` | 13 | derived: `FALLBACK` is pinned at `$E100` |
| `FALLBACK` (57 stubs x 5 + 2-byte shared halt) | `$E100-$E21E` | 287 | `dev.map` |
| `OVERRIDES` | `$E21F-$E7AF` | 1425 | `dev.map` |
| - 22 bank0 API bodies | `$E21F-$E733` | 1301 | module sizes |
| - dispatchers `$3F` 62 + `$45` 62 | `$E734-$E7AF` | 124 | module sizes |
| Contiguous free to overlay | `$E7B0-$E7FF` | 80 | `$E800 - $E7B0` |
| Reserved diagnostic probe overlay | `$E800-$EFFF` | 2048 | fixed, must stay `$FF` |
| `BOOT` (reset/startup) | `$F000-$F004` | 5 | `dev.map` |
| Upper free | `$F005-$FFF5` | 4081 | fixed |
| `VECTORS` | `$FFF6-$FFFF` | 10 | `dev.map` |
| **Window total** | `$E000-$FFFF` | **8192** | |

Reconciliation: `used` = 243 + 287 + 1425 + 5 + 10 = **1970**. `free` = 13 + 80 +
2048 + 4081 = **6222**. `1970 + 6222 = 8192` and `1970 + 13 + 80 + 2048 + 4081 = 8192`.
Attribution identity: 243 (table) + 287 (fallback) + 1425 (overrides) = **1955**;
+ 15 (`BOOT` + `VECTORS`) = 1970.

### 16.2 multibank-experimental: used 2050, free 6142, headroom 0

| Region | Inclusive range | Bytes | Source |
| --- | --- | --- | --- |
| API table | `$E000-$E0F2` | 243 | `dev.map` |
| Alignment/padding gap | `$E0F3-$E0FF` | 13 | as above |
| `FALLBACK` (56 stubs x 5 + 2) | `$E100-$E219` | 282 | `dev.map` |
| `OVERRIDES` | `$E21A-$E7FF` | 1510 | `dev.map` |
| - 22 bank0 API bodies | `$E21A-$E72E` | 1301 | module sizes |
| - dispatchers `$34` 85 + `$3F` 62 + `$45` 62 | `$E72F-$E7FF` | 209 | module sizes |
| Contiguous free to overlay | - | **0** | ends exactly at `$E7FF` |
| Reserved probe overlay | `$E800-$EFFF` | 2048 | fixed |
| `BOOT` | `$F000-$F004` | 5 | `dev.map` |
| Upper free | `$F005-$FFF5` | 4081 | fixed |
| `VECTORS` | `$FFF6-$FFFF` | 10 | `dev.map` |
| **Window total** | `$E000-$FFFF` | **8192** | |

Reconciliation: `used` = 243 + 282 + 1510 + 5 + 10 = **2050**; `free` = 13 + 0 +
2048 + 4081 = **6142**; `2050 + 6142 = 8192`. Attribution: 243 + 282 + 1510 =
**2035**; + 15 = 2050. Cross-check: experimental = normal + 85 (`$34` dispatcher)
- 5 (one stub removed) = 1970 + 80 = 2050.

`OVERRIDES` ends at `$E7FF`, the last byte before the reserved overlay: bank0
headroom is exactly zero. The verifier condition is `OVERRIDES end > $E800`
(`tools/build_multibank_experimental.py`), so `$E7FF` is accepted. PR #1163 is
test-only (it judges the `$34` R3-02 mutants in an isolated `$E100` fixture, whose
assembled dispatcher is 85 B, instead of needing spare headroom in a full ROM); it
changes no linked byte and is not the cause of the 0 B row.

### 16.3 Maximum existing variant and dispatcher content

**Definition**: the maximum existing variant is the `multibank-experimental` build.
It contains every normal DEV override plus the maximum R3-02 form of the `$34`
dispatcher - the `FAR_RESULT_CARRY` carry-merge diamond, which is the only branch
shape the verifier permits for `$34`. Measured at 85 B (versus 62 B for the plain
form), so 16.2 *is* the maximum-variant breakdown: used 2050, headroom 0. The
plain-`$34` counterfactual is arithmetic only (not built): 2050 - 23 = 2027 used,
23 B headroom.

The isolated R3-02 fixture in `tests/host/test_multibank_ledger_lanec.py` was
assembled standalone at `$E100` in this lane: **85 B**, identical in size to the
linked `$34` dispatcher.

Dispatcher bytes read from `bank0.bin` at their linked addresses:

| Profile | Slot | Range | Bytes | Form |
| --- | --- | --- | --- | --- |
| normal | `$3F` | `$E734-$E771` | 62 | plain, `FAR_BANK=$01` |
| normal | `$45` | `$E772-$E7AF` | 62 | plain, `FAR_BANK=$03` |
| experimental | `$34` | `$E72F-$E783` | 85 | carry-merge, `FAR_BANK=$02`, `FAR_RESULT_CARRY=1` |
| experimental | `$3F` | `$E784-$E7C1` | 62 | plain |
| experimental | `$45` | `$E7C2-$E7FF` | 62 | plain |

Byte-level comparison: the `$3F` and `$45` instances differ at exactly one offset
(byte 8, the `FAR_BANK` immediate `$01` vs `$03`); `$34` equals the plain prefix
plus the 23-byte diamond after `TSX`. All three include the same
`src/trampoline/far_call.inc`.

### 16.4 R49/R50 vs R51 discrepancy: one merged change, not a bug

Earlier figure set (as committed in this document at `d00af136`, and as quoted as
"R50"): normal 116 B headroom, experimental 36 B, attribution 1919 B, used
1934/2014 B. Current figures:

| Figure | Earlier (`d00af136`) | R51 (`a6bf33e4`) | Delta |
| --- | --- | --- | --- |
| normal `used` | 1934 | 1970 | +36 |
| experimental `used` | 2014 | 2050 | +36 |
| normal headroom | 116 | 80 | -36 |
| experimental headroom | 36 | 0 | -36 |
| attribution (table + fallback + overrides) | 1919 | 1955 | +36 |
| `APITABLE` | 243 | 243 | 0 |
| `FALLBACK` | 292 | 287 | -5 |
| `OVERRIDES` | 1384 | 1425 | +41 |

Cause: **PR #1146 merged EX_BGOFF `$2F`**. One 5-byte stub (plus its share of the
2-byte halt) became a 41-byte bank0 body: net `+41 - 5 = +36` B in *both* profiles,
headroom `-36`. `1919 + 36 = 1955`; `1934 + 36 = 1970`; `2014 + 36 = 2050`.

Measurement-condition candidates, and why they are ruled out:

- **Target SHA**: the only bank0-affecting change between `d00af136` and
  `a6bf33e4` is #1146 (`src/overrides/slot_2F.s`, `spec/dev_implementations.json`).
  #1163 is tests-only, #1164 docs-only (`git diff --stat`).
- **Unmerged EX_BGOFF**: this is exactly the +36; it explains every row above.
- **Profile**: normal vs experimental differ by +80 (85-byte `$34` dispatcher - 5-byte
  stub), not 36, and the 36 B appears in both profiles.
- **Dispatcher set / variant**: dispatchers are unchanged since `d00af136` (same 2 in
  normal, same 3 in experimental). The R3-02 diamond vs plain difference is 23 B and
  affects only the experimental `$34` instance.
- **Counted items**: attribution excludes `BOOT` + `VECTORS` (15 B); including them
  would change the sum by 15, not 36. The 2-byte halt is counted once (shared), not
  twice per stub.
- **Alignment**: every segment is `Align=00001`, and the 13-byte gap is fixed by
  `FALLBACK` at `$E100` at both SHAs; there is no alignment delta.
- **Artifact mix**: a figure set that pairs 80/0 B headroom with 1934/2014 B used or
  1919 B attribution is internally inconsistent - `used = 1970` is implied by 80 B
  headroom (and 2050 by 0 B). Such a mix comes from combining a current build with
  copied earlier values, not from a single measurement.

### 16.5 UNKNOWN / unconfirmed

- Why the #1146 commit message states 60 B normal headroom and an experimental end
  at `$E813`: the merged tree measures 80 B and `$E7FF` (exactly 20 B less in both).
  It describes an earlier revision of that PR branch; which revision is UNKNOWN.
- Whether any "R50" document reported 80/0 headroom *together with* 1934/2014 used:
  that combination cannot be a single-HEAD measurement (see 16.4); its exact source
  artifacts are UNKNOWN.
- Real-core behaviour, ABI, and T=1/IRQ reentrancy across the MPR6 window remain
  UNVERIFIED; this section measures linked bytes only.

### 16.6 Reproduction

```sh
export TOOLS_DIR=/tmp/oss-pce-cd-bios-tools-1000
cd /tmp/r49-B
python3 tools/build_rom.py --mode debug
python3 tools/build_rom.py --profile multibank-experimental --mode debug
sed -n '/Segment list/,$p' build/debug/bios-dev/dev.map
sed -n '/Segment list/,$p' build/debug/bios-dev-multibank/dev.map
python3 -c "import json;print(json.load(open('build/debug/bios-dev/manifest.json'))['bank_usage'])"
python3 -c "import json;print(json.load(open('build/debug/bios-dev-multibank/manifest.json'))['bank_usage'])"
```
