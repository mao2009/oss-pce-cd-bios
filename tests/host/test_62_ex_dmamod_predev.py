"""Pre-development contract checks for EX_DMAMOD (slot $34, Issue #62) -- DEV only.

Fixture-driven: the contract lives in tests/fixtures/ex_dmamod_contract.json and
this module judges src/bank2/slot_34_bank2.s against it. The checker is proven
falsifiable: every contract-violating mutant below MUST be reported. A checker
that accepts a mutant fails this suite.

Scope: static source/contract checking only. No HuC6280 execution, no real-core
or hardware evidence. The genuine System Card EX_DMAMOD ABI stays
UNKNOWN/HYPOTHESIS (docs/62-ex-dmamod-contract.md, docs/62-ex-dmamod-predev.md).
NOT a compatible System Card BIOS. release_eligible=false.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = json.loads(
    (ROOT / "tests" / "fixtures" / "ex_dmamod_contract.json").read_text(encoding="utf-8"))
SOURCE = ROOT / CONTRACT["source"]

# Byte sizes of the mnemonics used by the body (HuC6280).
_SIZES = {"cmp": 2, "bcs": 2, "php": 1, "sei": 1, "cli": 1, "phy": 1, "pha": 1,
          "tma": 2, "tam": 2, "lda": 2, "sta": 3, "pla": 1, "tay": 1, "tya": 1,
          "ply": 1, "plp": 1, "clc": 1, "sec": 1, "rts": 1}
_LABELS = ("api_slot_34:", "dmamod_reject:")


def ops(text):
    """Instructions only: comments, directives and labels stripped, lower-cased."""
    out = []
    for line in text.splitlines():
        stripped = line.split(";")[0].strip()
        if not stripped or stripped.startswith(".") or stripped in _LABELS:
            continue
        out.append(re.sub(r"\s+", " ", stripped).lower())
    return out


def _flow(text):
    """Instructions with label positions kept, for the stack-path walk."""
    labels = {}
    program = []
    for line in text.splitlines():
        stripped = line.split(";")[0].strip()
        if not stripped or stripped.startswith("."):
            continue
        if stripped.endswith(":"):
            labels[stripped[:-1]] = len(program)
            continue
        program.append(re.sub(r"\s+", " ", stripped).lower())
    return program, labels


def _stack_extents(program, labels):
    """Per-path stack depth: (max depth, min depth, depth at each return).

    Walks every branch target and fall-through once per path. A returning path
    must end at depth 0; the contract cap is applied to the observed maximum.
    """
    pushes = ("php", "pha", "phy", "phx")
    pulls = ("plp", "pla", "ply", "plx")
    branches = ("bcs", "bcc", "beq", "bne", "bra", "jmp")
    max_depth = min_depth = 0
    returns = []
    pending = [(0, 0, frozenset())]
    while pending:
        index, depth, visited = pending.pop()
        while True:
            if index >= len(program):
                returns.append(depth)
                break
            if index in visited:  # loop: no return path, do not chase it
                break
            visited = visited | {index}
            op = program[index]
            mnemonic = op.split(" ", 1)[0]
            if mnemonic == "rts":
                returns.append(depth)
                break
            if mnemonic in pushes:
                depth += 1
            elif mnemonic in pulls:
                depth -= 1
            max_depth = max(max_depth, depth)
            min_depth = min(min_depth, depth)
            if mnemonic in branches:
                target = op.split(" ", 1)[1]
                pending.append((index + 1, depth, visited))
                index = labels.get(target, len(program))
            else:
                index += 1
    return max_depth, min_depth, returns


def body_bytes(instructions):
    total = 0
    for op in instructions:
        mnemonic = op.split(" ", 1)[0]
        size = _SIZES[mnemonic]
        if mnemonic in ("lda", "sta"):
            size = 3 if re.search(r"(a:\$|\$[0-9a-f]{3,4})", op) else 2
        total += size
    return total


def violations(text):
    """Contract violations of the source text against the fixture. Empty = conforms."""
    contract = CONTRACT
    ins = ops(text)
    found = []
    reserved = contract["input_a"]["reserved_min"]
    mirror = contract["ok"]["mirror_addr"]
    vdc_reg = contract["ok"]["vdc_register"]
    port_writes = [op for op in ins if re.search(r"sta a:\$000[0-3]$", op)]

    # 1. Range check first, and at the documented boundary.
    cmp_ops = [op for op in ins if op.startswith("cmp ")]
    if cmp_ops != [f"cmp #${reserved:02x}"]:
        found.append(f"range check must be exactly one 'cmp #${reserved:02x}', got {cmp_ops}")
    elif "sei" in ins and ins.index(cmp_ops[0]) > ins.index("sei"):
        found.append("range check must precede the MPR0 window (sei)")
    bcs_ops = [op for op in ins if op.startswith("bcs ")]
    if bcs_ops != ["bcs dmamod_reject"]:
        found.append(f"range check must branch exactly once to dmamod_reject, got {bcs_ops}")
    elif cmp_ops and ins.index(bcs_ops[0]) != ins.index(cmp_ops[0]) + 1:
        found.append("BCS must immediately follow the range CMP")
    if "dmamod_reject:" not in text:
        found.append("reject label dmamod_reject must be defined")

    # 2. VDC target: select the documented register, then write ST0 only once.
    st0 = [op for op in port_writes if op.endswith("$0000")]
    if st0 != ["sta a:$0000"]:
        found.append(f"exactly one absolute ST0 write expected, got {st0}")
    select = [op for op in ins if op.startswith("lda #$")]
    if f"lda #${vdc_reg:02x}" not in select:
        found.append(f"VDC register select must be #${vdc_reg:02x}, got {select}")
    elif "sta a:$0000" in ins and ins.index(f"lda #${vdc_reg:02x}") + 1 != ins.index("sta a:$0000"):
        found.append("register select must immediately precede the ST0 write")

    # 3. Data port: ST1 (low byte) only, absolute; the high byte is never written.
    st1 = [op for op in port_writes if op.endswith("$0002")]
    if st1 != ["sta a:$0002"]:
        found.append(f"exactly one absolute ST1 write expected, got {st1}")
    if any(op.endswith("$0003") for op in port_writes):
        found.append("DCR high byte (ST2) must never be written")
    for op in port_writes:
        if "a:$" not in op:
            found.append(f"{op} must use the absolute form (zero page would hit $20xx)")

    # 4. Mirror: one plain store to the documented cell, before the ST1 write.
    ram_stores = [op for op in ins if re.match(r"sta \$[0-9a-f]{4}$", op)]
    if ram_stores != [f"sta ${mirror[2:]}"]:
        found.append(f"exactly one work-RAM store to {mirror} expected, got {ram_stores}")
    elif f"sta ${mirror[2:]}" in ins and "sta a:$0002" in ins and \
            ins.index(f"sta ${mirror[2:]}") > ins.index("sta a:$0002"):
        found.append("mirror store must precede the ST1 write (published first)")

    # 5. MPR0 window: $FF, saved/restored, entered under SEI, no other TAM target.
    tam = [op for op in ins if op.startswith("tam ")]
    if tam != ["tam #$01", "tam #$01"]:
        found.append(f"MPR0 window must switch and restore exactly once each, got {tam}")
    if ins.count("tma #$01") != 1:
        found.append("MPR0 must be read exactly once (tma #$01)")
    if "tma #$01" in ins and "tam #$01" in ins and ins.index("tma #$01") > ins.index("tam #$01"):
        found.append("MPR0 must be read before it is overwritten")
    if "sei" not in ins:
        found.append("IRQs must be masked (sei) across the MPR0 window")
    if "lda #$ff" not in ins:
        found.append("MPR0 window must map the I/O page with lda #$FF")
    switches = [n for n, op in enumerate(ins) if op == "tam #$01"]
    if len(switches) == 2:
        first_switch, restore = switches
        if "lda #$ff" in ins and ins.index("lda #$ff") + 1 != first_switch:
            found.append("lda #$FF must immediately precede the MPR0 switch")
        if "sei" in ins and ins.index("sei") > first_switch:
            found.append("SEI must precede the MPR0 window")
        if "tma #$01" in ins:
            saved = ins.index("tma #$01")
            if saved + 1 >= len(ins) or ins[saved + 1] != "pha":
                found.append("MPR0 must be saved (tma #$01 then pha)")
            elif "tay" not in ins or not (saved < ins.index("tay") < restore):
                found.append("saved MPR0 must be parked in Y (tay) before the restore")
        if restore == 0 or ins[restore - 1] != "tya":
            found.append("MPR0 restore must write the saved value (tya then tam #$01)")
        elif "tay" not in ins or ins.index("tay") > ins.index("tya"):
            found.append("saved MPR0 must be parked in Y (tay) and restored (tya)")

    # 6. Y: saved before the TAY temp, restored after it and before PLP.
    if "phy" not in ins or "ply" not in ins:
        found.append("Y must be saved (phy) and restored (ply)")
    elif not (ins.index("phy") < ins.index("tay") < ins.index("ply") < ins.index("plp")):
        found.append("order must be phy < tay < ply < plp")

    # 7. Stack: per-path extents derived from the instruction sequence, balanced
    # at every return path, and PHP/PLP pairing.
    pushes = sum(1 for op in ins if op in ("php", "pha", "phy"))
    pulls = sum(1 for op in ins if op in ("plp", "pla", "ply"))
    if pushes != pulls:
        found.append(f"stack imbalance: {pushes} pushes vs {pulls} pulls")
    if ins.count("php") != 1 or ins.count("plp") != 1:
        found.append("PHP/PLP must be paired exactly once")
    program, labels = _flow(text)
    max_depth, min_depth, returns = _stack_extents(program, labels)
    if any(depth != 0 for depth in returns):
        found.append(f"stack must be balanced at every return path, got {returns}")
    if min_depth < 0:
        found.append(f"stack underflow on a path (depth {min_depth})")
    if max_depth > CONTRACT["bounds"]["max_transient_stack_bytes"]:
        found.append(f"max stack depth {max_depth} exceeds the contract cap "
                     f"{CONTRACT['bounds']['max_transient_stack_bytes']}")

    # 8. Result flag: ok path sets C=0 explicitly, reject path C=1.
    if "dmamod_reject:" in text:
        head = text.split("dmamod_reject:")[0]
        tail = text.split("dmamod_reject:")[1]
        head_ins, tail_ins = ops(head), ops(tail)
        if head_ins[-2:] != ["clc", "rts"]:
            found.append(f"ok path must end clc/rts, got {head_ins[-2:]}")
        if tail_ins[:2] != ["sec", "rts"]:
            found.append(f"reject path must be sec/rts, got {tail_ins[:2]}")
        if any(op in tail_ins for op in ("sta a:$0000", "sta a:$0002", "sta a:$0003")):
            found.append("reject path must perform no VDC access")
        if any(op.startswith("sta $") for op in tail_ins):
            found.append("reject path must not write work RAM")
        if any(op in tail_ins for op in ("php", "pha", "phy")):
            found.append("reject path must not push")

    # 9. Bounds.
    if body_bytes(ins) > CONTRACT["bounds"]["body_max_bytes"]:
        found.append(f"body is {body_bytes(ins)} bytes, budget is "
                     f"{CONTRACT['bounds']['body_max_bytes']}")

    # 10. Provenance markers.
    for marker in ("DEV ONLY", "PROJECT_SPEC_ONLY", "UNVERIFIED", "Issue #62",
                   mirror.replace("0x", "$")):
        if marker not in text:
            found.append(f"header must carry {marker!r}")
    return found


def _mutant(transform):
    return transform(SOURCE.read_text(encoding="utf-8"))


def _replace_once(old, new):
    def apply(text):
        if text.count(old) != 1:
            raise AssertionError(f"mutant anchor {old!r} occurs {text.count(old)} times")
        return text.replace(old, new)
    return apply


def _drop_line(prefix):
    def apply(text):
        lines = text.splitlines(keepends=True)
        kept = [line for line in lines if not line.strip().startswith(prefix)]
        if len(kept) == len(lines):
            raise AssertionError(f"mutant anchor line {prefix!r} not found")
        return "".join(kept)
    return apply


def _swap_lines(first, second):
    def apply(text):
        lines = text.splitlines(keepends=True)
        i = next(n for n, line in enumerate(lines) if line.strip().startswith(first))
        j = next(n for n, line in enumerate(lines) if line.strip().startswith(second))
        lines[i], lines[j] = lines[j], lines[i]
        return "".join(lines)
    return apply


def _move_line(prefix, after_prefix):
    def apply(text):
        lines = text.splitlines(keepends=True)
        i = next(n for n, line in enumerate(lines) if line.strip().startswith(prefix))
        moved = lines.pop(i)
        j = next(n for n, line in enumerate(lines) if line.strip().startswith(after_prefix))
        lines.insert(j + 1, moved)
        return "".join(lines)
    return apply


def _move_line_to_end(prefix):
    def apply(text):
        lines = text.splitlines(keepends=True)
        i = next(n for n, line in enumerate(lines) if line.strip().startswith(prefix))
        moved = lines.pop(i)
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(moved)
        return "".join(lines)
    return apply


def _compose(*transforms):
    def apply(text):
        for transform in transforms:
            text = transform(text)
        return text
    return apply


MUTANTS = {
    "wrong_boundary": _replace_once("cmp #$02", "cmp #$03"),
    "wrong_mirror": _replace_once("sta $2243", "sta $2244"),
    "st2_write": _replace_once("sta a:$0002", "sta a:$0003"),
    "wrong_vdc_register": _replace_once("lda #$0F", "lda #$0E"),
    "missing_ok_clc": _drop_line("clc"),
    "missing_mpr0_restore": _replace_once("tam #$01                  ; restore MPR0",
                                         "tam #$02                  ; restore MPR0"),
    "mirror_after_st1": _swap_lines("sta $2243", "sta a:$0002"),
    "missing_y_restore": _drop_line("ply"),
    "missing_php": _replace_once("    php\n", "    pha\n"),
    "extra_st2_write": _replace_once("    ply                       ; Y = caller Y",
                                     "    sta a:$0003\n    ply                       ; Y = caller Y"),
    # R01: the reject branch must exist and target the reject label.
    "missing_reject_branch": _drop_line("bcs"),
    "reject_branch_retargeted": _replace_once("bcs dmamod_reject", "bcs api_slot_34"),
    # R02: per-path stack extents, not a hard-coded maximum.
    "stack_depth_exceeds_contract": _move_line(
        "pha                       ; keep A", "pha                       ; save MPR0"),
    "unbalanced_ok_path": _move_line_to_end(
        "pla                       ; A = caller A (mode"),
    # R03: MPR0 window value, save/restore provenance, and SEI ordering.
    "wrong_mpr0_mapping": _replace_once("lda #$FF", "lda #$FE"),
    "broken_mpr0_restore": _replace_once("    tya", "    tay"),
    "irq_enabled_before_sei": _replace_once("    sei", "    cli"),
}


class DmamodContractModelTests(unittest.TestCase):
    """Fixture vectors: the documented outcome per input byte."""

    def model(self, a):
        legal = a in CONTRACT["input_a"]["legal"]
        if not legal:
            return {"ok": False, "carry": CONTRACT["reject"]["carry"],
                    "mirror_written": False, "dcr_low_written": False}
        return {"ok": True, "carry": CONTRACT["ok"]["carry"],
                "mirror_written": True, "dcr_low_written": True}

    def test_every_vector_matches_the_documented_outcome(self):
        for vector in CONTRACT["vectors"]:
            with self.subTest(a=vector["a"]):
                got = self.model(vector["a"])
                self.assertEqual(got["ok"], vector["ok"])
                self.assertEqual(got["carry"], vector["carry"])
                if vector["ok"]:
                    self.assertEqual(vector["mirror_after"], vector["a"])
                    self.assertEqual(vector["dcr_low_after"], vector["a"])
                else:
                    self.assertIsNone(vector["mirror_after"])
                    self.assertIsNone(vector["dcr_low_after"])

    def test_boundary_is_01_ok_02_reject(self):
        self.assertTrue(self.model(CONTRACT["input_a"]["reserved_min"] - 1)["ok"])
        self.assertFalse(self.model(CONTRACT["input_a"]["reserved_min"])["ok"])

    def test_input_is_a_byte(self):
        self.assertEqual(CONTRACT["input_a"]["max"], 0xFF)
        for vector in CONTRACT["vectors"]:
            self.assertTrue(0 <= vector["a"] <= 0xFF)


class DmamodSourceContractTests(unittest.TestCase):
    def test_real_source_conforms(self):
        self.assertEqual(violations(SOURCE.read_text(encoding="utf-8")), [])

    def test_checker_rejects_every_contract_mutant(self):
        for name, transform in MUTANTS.items():
            with self.subTest(mutant=name):
                found = violations(_mutant(transform))
                self.assertTrue(found, f"checker accepted contract-violating mutant {name!r}")

    def test_checker_accepts_comment_and_whitespace_changes(self):
        # Contract-level checking must not be a hidden exact-text check.
        text = SOURCE.read_text(encoding="utf-8").replace(
            "    cmp #$02                  ; legal modes are $00/$01 only (bits 7-1 reserved)",
            "    cmp #$02 ; reserved modes are rejected")
        self.assertEqual(violations(text), [])


if __name__ == "__main__":
    unittest.main()
