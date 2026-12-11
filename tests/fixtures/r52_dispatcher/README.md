# R52 dispatcher footprint fixture

Research/test-support fixture for
[`docs/research/r52-dispatcher-research.md`](../../../docs/research/r52-dispatcher-research.md).
It reproduces the linked byte sizes of the dispatcher shapes compared there.

**Target and guarantee scope:** linked segment bytes only. The fixture builds
no ROM, links no API table, and executes nothing. It is not evidence about
runtime stack depth, carry survival, register transparency, IRQ/NMI behavior,
or BIOS ABI compatibility. Every number it reports is evidence class **[M]**
(assembled and linked with the pinned toolchain, size read from the ld65 map);
the stack figures in the research note remain **[R]** unless a CPU-model or
real-core run marks them **[E]**.

## Pinned toolchain

`ca65`/`ld65` from the cc65 revision pinned in
[`tools/dependencies.json`](../../../tools/dependencies.json)
(`71746c829e77f74c2b601a7d16821170c2610df3`). The generator resolves them
through `tools/environment.py`, so `TOOLS_DIR` selects the local install and a
different assembler is never silently used.

## Exact commands

From the repository root:

```sh
TOOLS_DIR=/tmp/oss-pce-cd-bios-tools-1000 \
    python3 tests/fixtures/r52_dispatcher/gen_fixture.py
```

Independent rebuild into two separate output directories, then compare the
reported tables:

```sh
TOOLS_DIR=/tmp/oss-pce-cd-bios-tools-1000 \
    python3 tests/fixtures/r52_dispatcher/gen_fixture.py --workdir /tmp/r52-fixture-a > /tmp/r52-a.txt
TOOLS_DIR=/tmp/oss-pce-cd-bios-tools-1000 \
    python3 tests/fixtures/r52_dispatcher/gen_fixture.py --workdir /tmp/r52-fixture-b > /tmp/r52-b.txt
diff -u /tmp/r52-a.txt /tmp/r52-b.txt
```

`--workdir` must be outside the repository; generated sources, objects, maps
and binaries are otherwise written to a temporary directory and discarded.
The command exits nonzero if any measured size differs from the expected value.

## How linked sizes are read

Each shape is written as one ca65 source in the `OVERRIDES` segment, assembled,
and linked against [`r52_measure.cfg`](r52_measure.cfg) (one 8 KiB
`$E000-$FFFF` window). The size is the `Size=` field of the `OVERRIDES` module
line in the ld65 map, i.e. the linked segment size, not an instruction-length
sum.

## Measured results

`N` is the number of per-API prologues/stubs. All values are `[M]`.

| Shape | Size |
| --- | ---: |
| A inline (same body as C shared) | 62 |
| A carry | 85 |
| B carry tail | 69 |
| B X-dead | 54 |
| C + `BRA` stub, N=1/2/4/8 | 64 / 66 / 70 / 78 |
| C + `JMP` stub, N=1/2/4/8 | 65 / 68 / 74 / 86 |
| F common | 51 |
| F carry common | 58 |
| F-prime common | 53 |
| F `BRA` prologue | 13 |
| F `JMP` prologue | 14 |
| F-prime `BRA` prologue | 12 |
| F `BRA`, N=1/2/4/8 | 64 / 77 / 103 / 155 |
| F `JMP`, N=1/2/4/8 | 65 / 79 / 107 / 163 |
| F carry `BRA`, N=1/2/4/8 | 71 / 84 / 110 / 162 |
| F-prime `BRA`, N=1/2/4/8 | 65 / 77 / 101 / 149 |
| F `BRA`, N=3 (experimental profile) | 90 |
| F carry `BRA`, N=3 | 97 |

All `[M]` values cited in the research note reproduce. The note's
`209 B` A-profile sum, `148 B` two-common combination and the `23 B`/`7 B`
carry deltas are arithmetic from these measurements and stay `[A]`; they are
not separate fixture rows.

## Conditions

- One 8 KiB `$E000` segment, `FAR_BANK = 1`, no body linked, no map pressure.
- A and C rows include the production `src/trampoline/far_call.inc`; B and F
  rows are research-only instruction shapes embedded in the generator.
- The `BRA` prologue range limit (roughly N <= 9 before the shared body) is a
  layout property, not measured here beyond N=8.
- No `./rom/` input, no reference BIOS, no commercial media, no firmware
  bytes, and no absolute private path is used or recorded.
