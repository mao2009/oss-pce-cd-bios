#!/usr/bin/env python3
"""R52 dispatcher footprint fixture (research only; no ROM, no execution).

Measures the linked size of the dispatcher source shapes compared in
``docs/research/r52-dispatcher-research.md`` with the pinned ca65/ld65.
Every number printed here is evidence class **[M]**: the exact source shape is
assembled and linked, and the ``OVERRIDES`` segment ``Size`` is read from the
ld65 map. Nothing is executed on a HuC6280 CPU model or real core, so this
fixture says nothing about runtime stack depth, carry survival, register
transparency, or ABI compatibility.

The A and C rows include the real ``src/trampoline/far_call.inc``; the B and F
rows are research-only instruction shapes kept in this file. The fixture is
opt-in (it needs cc65) and is not part of ``make test``.

Usage::

    TOOLS_DIR=/tmp/oss-pce-cd-bios-tools-1000 \\
        python3 tests/fixtures/r52_dispatcher/gen_fixture.py
    # keep the generated sources/objects/maps in a directory outside the repo:
    ... gen_fixture.py --workdir /tmp/r52-fixture-a

Exit status is nonzero when any measured size differs from the expected value
recorded in ``CASES``.
"""
import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import environment  # noqa: E402

FAR_CALL_INC = ROOT / "src" / "trampoline"
MEASURE_CFG = (HERE / "r52_measure.cfg").read_text()
MAP_SIZE = re.compile(r"OVERRIDES\s+Offs=[0-9A-F]+\s+Size=([0-9A-F]+)")

HEADER = '.setcpu "huc6280"\n.segment "OVERRIDES"\n'

A_SOURCE = HEADER + "FAR_BANK = 1\napi_slot:\n.include \"far_call.inc\"\n"
A_CARRY_SOURCE = HEADER + "FAR_RESULT_CARRY = 1\nFAR_BANK = 1\napi_slot:\n.include \"far_call.inc\"\n"

# B carry tail (post-PLP C override) and B X-dead contract variant. These are
# the research shapes from the R52 lane, not production sources.
B_CARRY = HEADER + """FAR_BANK = 1
FAR_RESULT_CARRY = 1
    php
    sei
    pha
    phx
    tma6
    pha
    lda #FAR_BANK
    tam6
    tsx
    lda $2103,x
    pha
    lda $2102,x
    tax
    pla
    jsr $C000
    pha
    phx
    tsx
    inx
    inx
    inx
    lda $2100,x
    tam6
    plx
    pla
    pha
    txa
    pha
    tsx
    inx
    inx
    inx
    inx
    inx
    txs
    dex
    dex
    dex
    dex
    lda $2100,x
    pha
    inx
    lda $2100,x
    plx
    bcc @rc_keep
    plp
    sec
    bra @rc_done
@rc_keep:
    plp
    clc
@rc_done:
    rts
"""

B_NOX = HEADER + """FAR_BANK = 1
    php
    sei
    pha
    tma6
    pha
    lda #FAR_BANK
    tam6
    tsx
    lda $2102,x
    jsr $C000
    pha
    phx
    tsx
    inx
    inx
    inx
    lda $2100,x
    tam6
    plx
    pla
    pha
    txa
    pha
    tsx
    inx
    inx
    inx
    inx
    txs
    dex
    dex
    dex
    dex
    lda $2100,x
    pha
    inx
    lda $2100,x
    plx
    plp
    rts
"""

F_COMMON = HEADER + """common:
    tsx
    lda $2103,x
    pha
    lda $2102,x
    tax
    pla
    jsr $C000
    pha
    phx
    tsx
    inx
    inx
    inx
    lda $2100,x
    tam6
    plx
    pla
    pha
    txa
    pha
    tsx
    inx
    inx
    inx
    inx
    inx
    txs
    dex
    dex
    dex
    dex
    lda $2100,x
    pha
    inx
    lda $2100,x
    plx
    plp
    rts
"""

F_COMMON_CARRY = F_COMMON.replace(
    """    plp
    rts
""",
    """    bcc @rc_keep
    plp
    sec
    bra @rc_done
@rc_keep:
    plp
    clc
@rc_done:
    rts
""",
)

# F-prime moves PHX from the per-API prologue into the common body and rebases
# the restore-tail frame offset by one.
F_PRIME_COMMON = F_COMMON.replace("common:\n", "common:\n    phx\n").replace(
    """    inx
    inx
    inx
    lda $2100,x
    tam6""",
    """    inx
    inx
    inx
    inx
    lda $2100,x
    tam6""",
)

F_PROLOGUE = HEADER + """    php
    sei
    pha
    phx
    tma6
    pha
    lda #1
    tam6
    bra common
"""

F_PRIME_PROLOGUE = F_PROLOGUE.replace("    phx\n", "")


def prologue(branch):
    return F_PROLOGUE.replace("bra common", f"{branch} common")


def prime_prologue(branch):
    return F_PRIME_PROLOGUE.replace("bra common", f"{branch} common")


def c_stubs(n, branch):
    return HEADER + "FAR_BANK = 1\n" + "".join(
        f"stub{i}:\n    {branch} shared\n" for i in range(n)
    ) + "shared:\n.include \"far_call.inc\"\n"


def f_total(n, pro, common):
    return pro * n + common


def cases():
    out = [
        ("A inline (also C shared body)", A_SOURCE, (), 62),
        ("A carry", A_CARRY_SOURCE, (), 85),
        ("B carry tail", B_CARRY, (), 69),
        ("B X-dead", B_NOX, (), 54),
        ("F common", F_COMMON, (), 51),
        ("F common carry", F_COMMON_CARRY, (), 58),
        ("F-prime common", F_PRIME_COMMON, (), 53),
        ("F BRA prologue", prologue("bra") + "common:\n", (), 13),
        ("F JMP prologue", prologue("jmp") + "common:\n", (), 14),
        ("F-prime BRA prologue", prime_prologue("bra") + "common:\n", (), 12),
    ]
    for n in (1, 2, 4, 8):
        out.append((f"C BRA stub N={n}", c_stubs(n, "bra"), (), 62 + 2 * n))
        out.append((f"C JMP stub N={n}", c_stubs(n, "jmp"), (), 62 + 3 * n))
        out.append((f"F BRA N={n}", f_total(n, prologue("bra"), F_COMMON), (), 51 + 13 * n))
        out.append((f"F JMP N={n}", f_total(n, prologue("jmp"), F_COMMON), (), 51 + 14 * n))
        out.append(
            (f"F carry BRA N={n}", f_total(n, prologue("bra"), F_COMMON_CARRY), (), 58 + 13 * n)
        )
        out.append(
            (f"F-prime BRA N={n}", f_total(n, prime_prologue("bra"), F_PRIME_COMMON), (), 53 + 12 * n)
        )
    # N=3 is the experimental profile cited in the research note; it is
    # measured here so the 90 B / 97 B figures stay [M] rather than [A].
    out.append(("F BRA N=3", f_total(3, prologue("bra"), F_COMMON), (), 90))
    out.append(("F carry BRA N=3", f_total(3, prologue("bra"), F_COMMON_CARRY), (), 97))
    return out


def measure(ca65, ld65, workdir, name, source, includes):
    slug = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower()
    src = workdir / f"{slug}.s"
    obj = workdir / f"{slug}.o"
    bin_ = workdir / f"{slug}.bin"
    map_ = workdir / f"{slug}.map"
    src.write_text(source)
    cmd = [ca65, "-o", str(obj)]
    for include in includes:
        cmd += ["-I", str(include)]
    cmd.append(str(src))
    subprocess.run(cmd, check=True)
    subprocess.run(
        [ld65, "-C", str(HERE / "r52_measure.cfg"), "-o", str(bin_), "-m", str(map_), str(obj)],
        check=True,
    )
    match = MAP_SIZE.search(map_.read_text())
    if not match:
        raise RuntimeError(f"{name}: no OVERRIDES size in {map_}")
    return int(match.group(1), 16)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--workdir",
        type=Path,
        help="keep generated sources/objects/maps here (must be outside the repository)",
    )
    args = parser.parse_args()

    ca65 = environment.executable("ca65")
    ld65 = environment.executable("ld65")

    if args.workdir is None:
        with tempfile.TemporaryDirectory(prefix="r52-dispatcher-") as tmp:
            return run(ca65, ld65, Path(tmp))
    workdir = args.workdir.resolve()
    if workdir == ROOT or ROOT in workdir.parents:
        parser.error("--workdir must be outside the repository")
    workdir.mkdir(parents=True, exist_ok=True)
    return run(ca65, ld65, workdir)


def run(ca65, ld65, workdir):
    failures = 0
    print(f"{'shape':34s} {'expected':>8s} {'measured':>8s}  evidence")
    for name, source, includes, expected in cases():
        includes = tuple(includes) or (FAR_CALL_INC,)
        measured = measure(ca65, ld65, workdir, name, source, includes)
        status = "ok" if measured == expected else "MISMATCH"
        if measured != expected:
            failures += 1
        print(f"{name:34s} {expected:8d} {measured:8d}  [M] {status}")
    if failures:
        print(f"{failures} mismatch(es)", file=sys.stderr)
        return 1
    print("all shapes match [M]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
