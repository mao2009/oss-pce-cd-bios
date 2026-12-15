"""Issue #696 MINOR-2: pin the default 256 KiB IPL-loader image with an automated test.

docs/635-public-ipl-format.md stated the default (DEV) build was byte-identical
to the previous loader based on a ONE-TIME manual SHA-256 comparison, with no
automated test holding that property. This module rebuilds the 256 KiB default
image from a clean checkout and compares its SHA-256 against the pinned value
below, so a silent change to the default build fails closed.

Baseline provenance (how EXPECTED_DEFAULT_SHA256 was obtained):
- origin commit: 0f7a3257c4ee20c67400cc287438d225248d19e1 (origin/main, 2026-11-18)
  for the original pin b70aa19e9...; re-based per diet generation below.
- diet generation C (origin/main 4196fca6): MA_DIV16S/MA_DIV16U P-assembly/
  epilogue tail share (OVERRIDES -39B). Diet generation D
  (agent/w12-d-api-shrink): slot_44 trial-select fold (DEV ROM -4B).
  Diet generation G-sin (agent/w13-g-arith-diet): slot_45 MA_SIN
  arith diet (DEV ROM -8B: quadrant bit/bvc -2B, 1s-complement+1 negate -6B).
  Diet generation H (origin/main 61e6c50 via agent/w13-h-nonarith-diet):
  slot_3C/3D entry fall-through (-6B) + slot_3F dead-A single-RMW rewrites
  (-12B), DEV ROM OVERRIDES -18B.
  Diet generation G-extra (origin/main 51cd80a2 via agent/w14-g-cd-scsi
  #936): slot_41 shared-tail JMP to mul16s_epilogue in slot_4F (-2B) +
  slot_3E INC $2500 (-2B), DEV ROM -4B.
- combined pin (this merge of agent/w13-g-arith-diet 9816516c +
  origin/main 51cd80a2): all five diets present in the merged tree
  (C -39B + D -4B + H -18B + G-sin -8B + G-extra -4B = -73B).
  Merged-tree module evidence (dev.map Modules list, pinned cc65 71746c8):
  slot_42.o 0x122 / slot_43.o 0xB8 (C) + slot_44.o 0x80 (D) +
  slot_3C.o 0x20 / slot_3D.o 0x25 / slot_3F.o 0x2A (H) +
  slot_45.o 0xB5 (G-sin) + slot_41.o 0x4D / slot_3E.o 0x32 /
  slot_4F.o 0x8A (G-extra); OVERRIDES start $E23D end $E7B4 size 0x578
  (1400B = base 0x5C1 - 73), $E800 floor intact (headroom 0x4B);
  MA_COS (slot $46) still a 9-byte CLC/ADC/JMP tail-call into
  api_slot_45 (operand-only move).
- procedure: `make setup`, then `python3 tools/build_rom.py --mode debug`,
  then `build_ipl_loader_bios(original, out, sel=0x0109, mode="debug",
  variant="main", defines=())` with no extra defines (the default DEV build).
- SEL 0x0109 is the synthetic INDEX 01 LBA shared with
  tests/integration/geargrafx_ipl_loader.py (no commercial media, no BIOS bytes).
- pinned cc65 revision 71746c829e77f74c2b601a7d16821170c2610df3
  (tools/dependencies.json); the builder refuses any other toolchain.
- byte-diff evidence (DEV ROM, pinned toolchain, file offsets, ref builds
  from `git archive` of both parents in /tmp): merged vs HEAD 9816516c
  1112 diff bytes in file 0xBE-0x7B8 = the G-extra diet only (APITABLE
  lo-operand fixups on the -2/-4 staircase, slot_3E INC rewrite, slot_41
  shared tail, -4 link-shifted tail; tail run 0x73B-0x7B8 is a pure -4
  shift). Merged vs MAIN 51cd80a2 328 diff bytes in file 0xD3-0x7BC =
  the G-sin diet only (3 -8 fixups: APITABLE 0xD3 slot $46 + 0xEE slot
  $4F + slot_41 JMP operand 0x411 tracking the -8-shifted epilogue,
  BIT/BVC opcode site 0x676, diet rewrite, -8 link-shifted tail
  0x678-0x7BC; tail run 0x73B-0x7BC is a pure -8 shift). Zero diff
  bytes at/above file 0x800 in both comparisons (FALLBACK/BOOT/VECTORS
  and banks 1-31 bitwise identical). No unexplained delta (STOP rule
  satisfied).
- observed value (merged tree): 0e4c63c1bf03bc3599420782659ad79c04f96882bc287403a90ddf934eda811f
  (rebuilt in the merged worktree with the pinned cc65 71746c8 toolchain,
  including fresh temporary directories; DEV ROM deterministic across
  three independent rebuilds, SHA 08652c9b...; independent rebuild
  cross-checked against test-reported actuals).
- re-based on PR branch agent/55-irqoff-dev (parent origin/main 00b497db,
  Issue #55): +2B slot_2D SEI/RTS body (api_slot_2D $E296, `78 60`);
  FALLBACK 63->62 stubs so api_unimplemented $E23B->$E236 and all later
  overrides shift -5 (slots $1E/$21/$22/$23) or -3 ($2E-$4F); OVERRIDES
  $E238-$E7B1 size 0x57A, $E800 floor intact (headroom 0x4F); ROM size
  unchanged (262144). Procedure: `python3 tools/build_rom.py --mode debug`
  then build_ipl_loader_bios(original, out, sel=0x0109, mode='debug',
  variant='main', defines=()) with pinned cc65 71746c8. Byte-diff
  origin/main 00b497db vs branch (G5 stub image): 1359 diff bytes in file
  0x5B-0x7B4 = 19 APITABLE JMP retargets (each matches its symbol delta)
  + 62 FALLBACK JMP retargets + 22 LDX-imm cascade steps from the removed
  $2D stub + link-shifted OVERRIDES (14 bodies byte-identical; $41/$42/
  $45/$46 differ only by single -3 absolute-operand fixups);
  BOOT/VECTORS/banks 1-31 identical. Rebuilt in this worktree with fresh
  temporary directories; cross-checked vs test-reported actuals.
- observed value (Issue #55 branch): 80486e52de0723c95492d66f3e81d1b57ca92dc87078426a0921896639900b3c.

- re-based on PR #1011 / Issue #62 (agent/62-dmamod-dev, R2-03 stack contract comment
  update in src/overrides/slot_46.s + far_call.inc FAR_RESULT_CARRY path for $34
  multibank dispatcher; normal DEV ROM OVERRIDES shifted, no release/ABI claim change).
  Procedure: `python3 tools/build_rom.py --mode debug` then
  build_ipl_loader_bios(original, out, sel=0x0109, mode='debug', variant='main',
  defines=()) with pinned cc65 71746c8. Deterministic rebuild confirmed.
- observed value (PR #1011 R3 rebase): 4a7d04a85cc77bac7a2b54e411aa0f1cf041f16d07470d032f2396d2b665663d.

- re-based on PR branch agent/69-setdma-dev (parent origin/main e8b55880,
  Issue #69): +19B net slot_3B SETDMA body (24B body minus 5B FALLBACK
  reclaim); OVERRIDES $E238-$E7C4 size 0x592, $E800 floor intact (headroom
  0x3C/0x3B); ROM size unchanged (262144). Byte-diff vs origin/main e8b55880
  (G5 stub image): 1468 diff bytes confined to file 0x5B-0x7C4, zero bytes
  at/above file 0x800; BOOT/VECTORS/banks 1-31 identical.
- observed value (Issue #69 branch): 282dc80d25b5a4c7e45b4c66793c7e86d8a33900a392d68657b3f877d27b83b3.

- re-based on merge of origin/main 1ca9d9df (Issues #55 #69 merged) plus
  EX_SETRED $39 (Issue #67): +19B net slot_39 body (24B body minus 5B
  FALLBACK reclaim, 61->60 stubs); OVERRIDES $E22E-$E7D7 size 0x5AA,
  $E800 floor intact (headroom 0x28); ROM size unchanged (262144).
  Byte-diff vs origin/main 1ca9d9df (G5 stub image): 1496 diff bytes
  confined to file 0x5B-0x7D7, zero bytes at/above file 0x800;
  BOOT/VECTORS/banks 1-31 identical. Rebuilt deterministically
  (two identical rebuilds); cross-checked vs test-reported actuals.
- observed value (merged $39): 601c97b40eb2d5b4b62faeebee2bae04af0344690abec57c14c1b8fcd3e6664f.

- re-based on merge of origin/main 1a24c21b (Issues #55 #69 #67 merged) plus
  EX_SETRCR $38 (Issue #66): +19B net slot_38 body (24B body minus 5B
  FALLBACK reclaim, 60->59 stubs); OVERRIDES $E229-$E7EA size 0x5C2,
  $E800 floor intact (headroom 0x15); ROM size unchanged (262144).
  Byte-diff vs origin/main 1a24c21b (G5 stub image): 1518 diff bytes
  confined to file 0x5B-0x7EA, zero bytes at/above file 0x800;
  BOOT/VECTORS/banks 1-31 identical. Rebuilt deterministically
  (two identical rebuilds); cross-checked vs test-reported actuals.
- observed value (merged $38): 24e4ca3405e2f1b33757f18b795b198e1c78faff0ee33665b5c60fd936b7a68e.

- re-based on slot_44 trial_hi ROL diet (agent/mb-diet-B-20261202,
  Issues #926/#1020): trial_hi select `lda #0/bcc/lda #1/sta` (8B)
  becomes `lda #0/rol/sta` (5B), -3B; ROL carries old C into bit 0
  (LDA keeps C, downstream LDA/CMP reset flags before C is read).
  OVERRIDES $E229-$E7E7 size 0x5BF (1471B = base 0x5C2 - 3), $E800
  floor intact (headroom 0x18); ROM size unchanged (262144).
  Byte-diff confined below file 0x800 (slot_44 body -3B plus -3
  link-shift of slots $45/$46/$4F with absolute-operand fixups).
  Rebuilt deterministically (two identical rebuilds); cross-checked
  vs test-reported actuals.
- observed value (slot_44 ROL diet): f59dccec1153ba00454a16c263507e338e54c15eee2b97e356bdf0f5f2c05b18.

Scope notes:
- The pinned value covers the full 256 KiB image, i.e. the DEV API table plus
  the loader. An unrelated API-slot change therefore also moves this hash; that
  is intentional fail-closed behaviour, not a false alarm. Re-baseline only by
  rebuilding at a clean HEAD and recording the new commit plus procedure here;
  never edit the constant to match an unexplained build.
- NOT a compatibility claim: synthetic media only, NOT a System Card BIOS, NOT
  a BIOS ABI, release_eligible=false. API VERIFIED states are untouched.

Reference: pre-split base c41137e7 (main before PR #691) builds a different
full-image hash because the DEV API table and the loader both evolved since
(e.g. Issue #744); only the format-split commit itself kept the default build
byte-identical, as recorded in the PR. This test pins the current baseline and
guards all future default builds.

- re-based for R37-D1 formal normal-dev multibank migration (shipping
  spec/multibank_map_dev.json places real DEV slot $3F / MA_MUL8U in bank1 with
  bank0 dispatcher; bank0 OVERRIDES now includes dispatcher, bank1 contains body).
  Procedure: `python3 tools/build_rom.py --mode debug` then
  build_ipl_loader_bios(original, out, sel=0x0109, mode='debug', variant='main',
  defines=()) with pinned cc65 71746c8. Loader builder preserves extra-bank
  content.
- observed value (R37-D1): 7f07b0fea9e8cd9136469aee152650a6c0f79d4d42d1123c4adda954bf91e793.

- re-based for R39 formal normal-dev multibank migration extension (slot $45
  MA_SIN moved to bank3 alongside $3F in bank1; frees bank0 headroom for
  subsequent normal-dev API integration). Procedure: `python3 tools/build_rom.py
  --mode debug` then build_ipl_loader_bios(original, out, sel=0x0109,
  mode='debug', variant='main', defines=()) with pinned cc65 71746c8.
- observed value (R39 $3F+$45): 9284fbd31f8dde72c144ede0baf8585bb631275e67bd40fb77352ccc289bb9e7.
- re-based for R50 far-call trampoline in-page $2100,X stack fix (shared
  dispatcher +3 bytes in bank0; see src/trampoline/far_call.inc). Procedure
  unchanged: `python3 tools/build_rom.py --mode debug` then
  build_ipl_loader_bios(original, out, sel=0x0109, mode='debug',
  variant='main', defines=()) with pinned cc65 71746c8.
- observed value (R50): 6750d6292e6f3eba84fa6f37cc22fd6b3df963488a5d606446457752c2cec84c.
- re-based for R52: EX_DSPON ($32, bank0 override, 93 B linked) merged onto the
  #1106 normal-dev multibank base (main 89a66e95). Procedure unchanged
  (`python3 tools/build_rom.py --mode debug` then build_ipl_loader_bios(...,
  sel=0x0109, mode='debug', variant='main', defines=()) with pinned cc65
  71746c8).
- observed value (R52): 4ed3ab0e589065ec4b5942691d2e481a814efc1ccdac9a50996f915ad628f076.

- re-based for Issue #1204 ($47 MA_ATNI DEV-only override in OVERRIDES_HI at
  $FF7A, 62 B linked; the 5-byte $47 FALLBACK stub is removed). Origin commit:
  7f3fffb10bb1035d75a6f5997869c2e09a9de871 (2026-12-15, branch
  round3/laneB-1204). Procedure unchanged: `python3 tools/build_rom.py
  --mode debug` then build_ipl_loader_bios(original, out, sel=0x0109,
  mode='debug', variant='main', defines=()) with the pinned cc65
  71746c829e77f74c2b601a7d16821170c2610df3 (tools/dependencies.json).
- byte-diff evidence vs the previous pin (4ed3ab0e..., rebuilt at 4c169997 in
  a detached worktree with fresh temporary directories): 1587 diff bytes in
  164 runs, all inside bank 0 and all classified:
  - 35 runs / 37 B: APITABLE JMP operand retargets (file 0x00-0xF2);
  - 66 runs / 1203 B: content shifted -5 (link shift after the removed
    5-byte $47 stub; each byte equals the old byte 5 positions later);
  - 58 runs / 289 B: FALLBACK stub-table JMP operand retargets to the -5
    shifted api_unimplemented (file 0x103-0x6EF);
  - 5 runs / 58 B: the new $47 body (file 0x1F7A-0x1FB7 = $FF7A-$FFB7, 62 B
    linked; 4 bytes coincidentally unchanged).
  Zero diff bytes at/above the vectors ($FFF6 = file 0x1FF6), in banks 1-3,
  or in padding; bank 0 usage 2042 -> 2099 B (+57 = 62 B body - 5 B stub).
  No unexplained delta (STOP rule satisfied).
- Owner approval: round ruling 1.A, 2026-12-15, formally approves
  re-baselining this default-image pin for #1204. This is a pin change only:
  $47 stays at $FF7A, DEV counts stay 27 implemented / 54 stubs, ABI UNKNOWN,
  approval null, release_eligible false.
- observed value (#1204): 9a90ea9b673b9387c7574af9dbf4fe63c6787aa2d8c6e552ce584eab1df062f9.

- re-based for Issue #1193 after the #1204 merge: $33 EX_DSPOFF links as a
  DEV-only OVERRIDES_HI body at $FF7A (41 B) and $47 MA_ATNI moves to $FFA3
  (62 B); the 5-byte $33 FALLBACK stub is removed. Origin commit:
  4184ffca (merge of origin/main a2a3735b into round3/laneC-1193,
  2026-12-15). Procedure unchanged: `python3 tools/build_rom.py --mode
  debug` then build_ipl_loader_bios(original, out, sel=0x0109, mode='debug',
  variant='main', defines=()) with the pinned cc65
  71746c829e77f74c2b601a7d16821170c2610df3 (tools/dependencies.json).
- byte-diff evidence vs the #1204 pin (9a90ea9b..., rebuilt at a2a3735b in a
  temporary archive tree with fresh temporary directories; both parent pins
  reproduced exactly in this environment: 4ed3ab0e... at 06edc14a and
  9a90ea9b... at a2a3735b): 1637 diff bytes in 170 runs, all inside bank 0
  and all classified:
  - 40 runs / 42 B: APITABLE JMP operand retargets (file 0x00-0xF2); $E099
    JMP $E1CD -> $FF7A and $E0D5 JMP $FF7A -> $FFA3, and all 38 other
    changed entries target exactly -5 from their #1204 value;
  - 69 runs / 1063 B: content shifted -5 (link shift after the removed
    5-byte $33 stub; each byte equals the old byte 5 positions later);
  - 57 runs / 433 B: FALLBACK stub-table JMP operand retargets to the -5
    shifted api_unimplemented ($E20E -> $E209, file 0x103-0x77B);
  - 4 runs / 99 B: OVERRIDES_HI (file 0x1F7A-0x1FE0): the new $33 body at
    $FF7A-$FFA2 (41 B linked; 43 B span with 2 coincidentally unchanged
    bytes) and the $47 body moved +41 to $FFA3-$FFE0 (62 B); $FFE1-$FFF5
    stays free padding.
  Zero diff bytes at/above the vectors ($FFF6 = file 0x1FF6), in banks 1-31,
  in padding, or in $E800-$FF79; bank 0 usage 2099 -> 2135 B (+36 = 41 B
  body - 5 B stub); 79 labels shift exactly -5, and the only labels that do
  not are the two OVERRIDES_HI bodies plus their internal locals (moved
  +41). No unexplained delta (STOP rule satisfied).
- comparison with the earlier values: the pre-#1204 branch pin 4ed3ab0e...
  and the provisional #1193 value 2384a964... (rebuilt at 4351a82c:
  2384a9647cbfb5e4f067e1d738a63f862f1587d633a102662c0fca89e71cec76) both
  predate the #1204 sync, and the #1204 pin 9a90ea9b... lacks the $33 body.
  The merged tree is neither: it carries both OVERRIDES_HI bodies.
- Owner approval: round ruling 2.A, 2026-12-15, approves the #1193 re-pin
  work after #1204. This is a pin change only: $33 at $FF7A (41 B), $47 at
  $FFA3 (62 B), DEV counts 28 implemented / 53 stubs, ABI UNKNOWN,
  approval null, release_eligible false.
- observed value (#1193 after #1204): 565115a2de9170ab50d7b2cd6522248b3bab1f991c785aff8f6fb086db6319a7.

- re-based for #1233 ($44 MA_SQRT normal-DEV bank5 dispatcher + caller-SP
  guard): Owner approval: formally approved in this round for #1233.
  Approved HEAD 30db58b1 (round6/laneC-capacity, the PR #1233 head);
  measured HEAD 30db58b1 (latest main at approval 3be78adc, merged here as
  a4b5c31d; later main-only docs do not change the ROM). Old pin
  565115a2... (the #1193 pin above); new pin 5e939581.... Procedure
  unchanged: `python3 tools/build_rom.py --mode debug` then
  build_ipl_loader_bios(original, out, sel=0x0109, mode='debug',
  variant='main', defines=()) with the pinned cc65
  71746c829e77f74c2b601a7d16821170c2610df3 (no extra defines).
  Deterministic across fresh temporary directories.
- byte-diff evidence vs the old pin (rebuilt at bf99a77f in a detached
  worktree with fresh temporary directories; it reproduced 565115a2...
  exactly): 477 differing file bytes in 17 runs -- bank0 375 (file
  0xBE-0x7ED, all below file 0x800 = CPU $E800), bank5 102 (the $44 body
  span file 0xA000-0xA068, 105 B with 3 coincidentally equal bytes), all
  other banks 0. Classification (the existing DEV-only layout
  classification in docs/research/mb44-sqrt-bank5-dev-capacity.md,
  extended by the guard): 6 APITABLE JMP operand retargets (file
  0xBE-0xEE) plus the $44 relocation -- the 105 B bank0 body moves to
  bank5 and a 77 B bank0 dispatcher (62 B far-call + 15 B #1233
  caller-SP guard) takes its place, link-shifting the following override
  bodies and FALLBACK stub operands. Zero diff bytes at/above file 0x800
  in bank0 ($E800-$EFFF, BOOT, VECTORS) and zero in banks 1-31. No
  unexplained delta (STOP rule satisfied).
- capacity summary at the measured HEAD (linked dev.map, debug): bank0
  2107/8192 B used (headroom to $E800 46 B); OVERRIDES $E20B-$E7D1
  (end-exclusive $E7D2), 1479 B; $44 bank0 dispatcher 77 B; bank5
  105/8192 B ($44 body $C000-$C068); OVERRIDES_HI 103 B used / 21 B free.
- Owner approval covers this pin only: $44 stays DEV-only, ABI
  UNVERIFIED, approval null, release_eligible false.
- observed value (#1233): 5e9395816b761291b0f9a1f89032488ccf61159a7b3936e94c86c22ed93a85fb.

- re-based for #1236 R1 ($34 EX_DMAMOD direct body, Option C in the lower
  OVERRIDES region): Owner approval: formally approved for #1236 in this
  round. Measured HEAD 20315ef0 (PR #1236 head, round7/laneD-exdmamod);
  synced HEAD 19b06b37 (normal merge of origin/main ce07a50a, which adds
  only docs/dev-tooling-knowledge-base.md, so the ROM is unchanged). Old
  pin e9890e3c... (the #1233-era image at 37e1f438); new pin f75e5356....
  Procedure unchanged: `python3 tools/build_rom.py --mode debug` then
  build_ipl_loader_bios(original, out, sel=0x0109, mode='debug',
  variant='main', defines=()) with the pinned cc65
  71746c829e77f74c2b601a7d16821170c2610df3 (no extra defines).
  Deterministic across fresh temporary directories.
- R1 body and capacity at the synced HEAD (linked dev.map, debug): the
  $34 body is 41 B (slot_34.o OVERRIDES 0x29) replacing the 5-byte
  FALLBACK stub (net +36 B); bank0 2143/8192 B used, 10 B headroom below
  the $E800 overlay, $E800 floor intact.
- Owner approval covers this pin only: $34 stays DEV-only, ABI UNKNOWN,
  approval null, release_eligible false; no compatibility claim, and API
  VERIFIED states are untouched.
- observed value (#1236 R1, history): f75e53567328fac8657d3f17e0888a0c501c5d1afb1264390cf59511c285bd43.

- re-based for the Lane B $42 MA_DIV16S normal-DEV bank4 migration (PR
  #1254, Refs #1020, #76; Owner-approved independent work).
  `spec/multibank_map_dev.json` now maps $42 to bank4
  (`src/bank4/slot_42_bank4.s`) behind the existing $42 bank0 dispatcher,
  and declares `div16u_finish` as a named bank0 shared routine so the
  single $43 tail stays reachable from the bank4 body. The profile is
  unchanged (`dev-multibank`, normal DEV); this is not a promotion of the
  experimental profile. Procedure unchanged: `python3 tools/build_rom.py
  --mode debug` then build_ipl_loader_bios(original, out, sel=0x0109,
  mode='debug', variant='main', defines=()) with the pinned cc65
  71746c829e77f74c2b601a7d16821170c2610df3 (no extra defines).
  Deterministic across fresh temporary directories.
- capacity at the measured HEAD (linked dev.map, debug): bank0 1940/8192 B
  used (was 2143 B), headroom below the $E800 overlay 213 B (was 10 B);
  OVERRIDES $E206-$E72A (end-exclusive $E72B), 1317 B (was $E206-$E7F5,
  1520 B); $42 bank0 dispatcher 85 B; bank4 288/8192 B ($42 body
  $C000-$C11F). OVERRIDES_HI is unchanged ($FF7A-$FFE0, 103 B).
- Owner approval covers this pin only: $42 stays DEV-only, ABI
  UNVERIFIED, approval null, release_eligible false; the dispatcher raises
  the $42 caller-SP lower bound to S >= $0D at dispatcher entry (caller
  SP >= $0F) as recorded by the per-slot STACK_BOUNDS row.
- observed value (PR #1254): 3c0483156a22555652a8198ae275ad4d043c23b9493be4535b9208caf8fe058b.
"""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_dev_ipl_loader_bios import build_ipl_loader_bios  # noqa: E402
from build_rom import build as build_dev_rom  # noqa: E402
from environment import requires_cc65  # noqa: E402
from rom_pins import approved_sha  # noqa: E402

SEL = 0x0109
MODE = "debug"
VARIANT = "main"

# The approved value lives once, in spec/rom_pins.json (id:
# default-ipl-loader); this module never keeps an inline pin. The latest
# re-pin is PR #1254 for the $42 MA_DIV16S normal-DEV bank4 migration
# (#1236 R1 and earlier re-pins above are history). Build conditions as
# documented above (pinned cc65 71746c8, debug, sel=$0109, variant=main,
# no defines).
EXPECTED_DEFAULT_SHA256 = approved_sha("default-ipl-loader")

REBASELINE_HINT = (
    "default 256 KiB image hash moved; refusing to pass silently (Issue #696). "
    "If the change is intended, rebuild at a clean HEAD with "
    "`python3 tools/build_rom.py --mode debug` plus build_ipl_loader_bios("
    "original, out, sel=0x0109, mode='debug', variant='main'), record the new "
    "origin commit and procedure in this module, and update EXPECTED_DEFAULT_SHA256."
)


def _build_default_image(directory: Path, sel: int = SEL, defines=()):
    """Build the original DEV ROM and the loader image inside `directory`."""
    original = build_dev_rom(directory / "bios-dev", MODE)
    out = directory / "loader"
    rom, _symbols = build_ipl_loader_bios(original, out, sel, MODE, VARIANT, defines)
    data = rom.read_bytes()
    if len(data) != 262144:
        raise ValueError(f"loader image must be exactly 262,144 bytes, got {len(data)}")
    return data


@requires_cc65
class DefaultImageHashTest(unittest.TestCase):
    def test_default_image_matches_pinned_sha256(self):
        with tempfile.TemporaryDirectory(prefix="pce-696-default-hash-") as directory:
            data = _build_default_image(Path(directory))
            digest = hashlib.sha256(data).hexdigest()
            self.assertEqual(digest, EXPECTED_DEFAULT_SHA256, REBASELINE_HINT)

    def test_default_build_is_deterministic(self):
        with tempfile.TemporaryDirectory(prefix="pce-696-repro-a-") as first, \
                tempfile.TemporaryDirectory(prefix="pce-696-repro-b-") as second:
            digest_a = hashlib.sha256(_build_default_image(Path(first))).hexdigest()
            digest_b = hashlib.sha256(_build_default_image(Path(second))).hexdigest()
            self.assertEqual(digest_a, digest_b,
                             "same-source rebuilds must be byte-identical; "
                             "a flaky hash cannot guard the default build")
            self.assertEqual(digest_a, EXPECTED_DEFAULT_SHA256, REBASELINE_HINT)

    def test_public_build_differs_from_default_pin(self):
        # The golden must be configuration-specific: the PUBLIC format build
        # (IPL_PUBLIC) must NOT match the default pin. If this ever passes with
        # equality, the pin no longer distinguishes the default build.
        with tempfile.TemporaryDirectory(prefix="pce-696-public-") as directory:
            data = _build_default_image(Path(directory), defines=("-D", "IPL_PUBLIC"))
            self.assertEqual(len(data), 262144)
            self.assertNotEqual(hashlib.sha256(data).hexdigest(), EXPECTED_DEFAULT_SHA256,
                                "PUBLIC build must differ from the default pin")

    def test_different_sel_differs_from_default_pin(self):
        # The embedded synthetic INDEX 01 LBA is part of the image; a different
        # SEL must move the hash, proving the pin covers the embedded value.
        with tempfile.TemporaryDirectory(prefix="pce-696-sel-") as directory:
            data = _build_default_image(Path(directory), sel=0x010A)
            self.assertNotEqual(hashlib.sha256(data).hexdigest(), EXPECTED_DEFAULT_SHA256,
                                "SEL 0x010A image must differ from the SEL 0x0109 pin")


if __name__ == "__main__":
    unittest.main()
