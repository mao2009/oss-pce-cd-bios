"""Option C checks for a direct $34 EX_DMAMOD body (Issue #62, DEV only).

The direct body src/overrides/slot_34.s is linked into the normal DEV ROM:
Owner ruling 3.A approves the placement and #1233 (main 23a34985) released the
lower-OVERRIDES capacity. This module proves from the direct body's OWN
assembled and linked bytes:

  - one algorithm source: both wrappers contribute zero instructions and link
    to byte-identical 41-byte bodies;
  - result Carry is written explicitly on both exits (never inherited);
  - only MPR0 is switched (VDC window) and MPR6 is never touched;
  - only the expected memory writers exist ($2243 mirror + VDC ST0/ST1, no ST2)
    and $2243 has exactly one writer in src/;
  - direct-caller SP floor $06 does not wrap, $05 does;
  - the API table entry ($E09C = $E000 + 3*$34) is unchanged;
  - G5 classification stays fail-safe (neither required nor excludable);
  - the reference-JSR gate stays DENY (never ALLOWED);
  - the slot is linked and ledgered in normal DEV with approval still null.

No HuC6280 execution happens here. These checks are NOT hardware or Geargrafx
evidence; the genuine System Card EX_DMAMOD ABI stays UNKNOWN/HYPOTHESIS
(docs/62-ex-dmamod-contract.md). release_eligible=false.
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import executable, requires_cc65  # noqa: E402

ALGORITHM = ROOT / "src" / "ex_dmamod_body.inc"
BANK2_BODY = ROOT / "src" / "bank2" / "slot_34_bank2.s"
DIRECT_BODY = ROOT / "src" / "overrides" / "slot_34.s"
INCLUDE_LINE = '.include "../ex_dmamod_body.inc"'
SLOT = 0x34

PUSHES = {"php", "pha", "phx", "phy"}
POPS = {"plp", "pla", "plx", "ply"}
WRITES = {"sta", "stx", "sty", "stz", "inc", "dec", "asl", "lsr", "rol", "ror", "tsb", "trb"}


def _expand(path):
    """Source text with .include lines expanded (relative to the including file)."""
    lines = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        stripped = line.split(";")[0].strip()
        if stripped.startswith(".include "):
            lines.append(_expand(Path(path).parent / stripped.split("\"", 2)[1]))
        else:
            lines.append(line)
    return "\n".join(lines) + "\n"


def _instructions(path):
    """Instruction mnemonics/operands of `path`, directives, comments and labels dropped."""
    ops = []
    for line in _expand(path).splitlines():
        stripped = re.sub(r"\s+", " ", line.split(";")[0].strip()).lower()
        if not stripped or stripped.startswith(".") or stripped.endswith(":"):
            continue
        ops.append(stripped)
    return ops


def _assemble(wrapper, segment, base):
    """Assemble+link one wrapper standalone and return its segment bytes."""
    cfg = (f"MEMORY {{ BANK: start = ${base:04X}, size = $2000, file = %O, fill = yes, fillval = $FF; }}\n"
           f"SEGMENTS {{ {segment}: load = BANK, type = ro; }}\n")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "bank.cfg").write_text(cfg, encoding="utf-8")
        subprocess.run([executable("ca65"), str(wrapper), "-o", str(tmp / "body.o")],
                       check=True, capture_output=True, text=True)
        subprocess.run([executable("ld65"), "-C", str(tmp / "bank.cfg"), "-o", str(tmp / "bank.bin"),
                        "-m", str(tmp / "dev.map"), str(tmp / "body.o")],
                       check=True, capture_output=True, text=True)
        map_text = (tmp / "dev.map").read_text(encoding="utf-8")
        image = (tmp / "bank.bin").read_bytes()
    match = re.search(rf"{segment}\s+Offs=000000\s+Size=([0-9A-Fa-f]+)", map_text)
    if match is None:
        raise AssertionError(f"linked map must record the {segment} segment")
    return image[:int(match.group(1), 16)]


def _decode(image, base):
    """Decode the linked body bytes into instruction rows (address/raw/mnemonic/operand)."""
    from build_rom import decode
    rows = []
    address = base
    while address < base + len(image):
        raw = image[address - base:address - base + 4]
        length, mnemonic, operand = decode(raw, address)
        rows.append({"address": address, "raw": raw[:length], "length": length,
                     "mnemonic": mnemonic, "operand": operand})
        address += length
    return rows


def _memory_address(row):
    """Absolute target of a 3-byte direct memory write (zero-page/immediate/indirect rejected)."""
    if row["length"] != 3 or row["mnemonic"] not in WRITES:
        return None
    operand = row["operand"].strip().lower()
    if not operand or operand[0] in "#(," or "," in operand:
        return None
    return row["raw"][1] | (row["raw"][2] << 8)


def _walk_stack(caller_sp, rows):
    """Walk a direct JSR + body; return (min_s, wrapped, written addresses)."""
    s = caller_sp & 0xFF
    wrapped = False
    writes = []
    min_s = s

    def push():
        nonlocal s, wrapped, min_s
        writes.append(s)
        if s == 0:
            wrapped = True
        s = (s - 1) & 0xFF
        min_s = min(min_s, s)

    push()  # caller JSR return address
    push()
    for row in rows:
        if row["mnemonic"] in PUSHES:
            push()
        elif row["mnemonic"] in POPS:
            s = (s + 1) & 0xFF
        elif row["mnemonic"] == "rts":
            s = (s + 2) & 0xFF
    return min_s, wrapped, writes


class SharedAlgorithmTests(unittest.TestCase):
    def test_wrappers_contribute_no_instructions(self):
        algorithm = _instructions(ALGORITHM)
        self.assertTrue(algorithm)
        for wrapper in (BANK2_BODY, DIRECT_BODY):
            with self.subTest(wrapper=wrapper.name):
                text = wrapper.read_text(encoding="utf-8")
                self.assertIn(INCLUDE_LINE, text)
                self.assertNotIn("cmp #$02", text, "wrapper must not duplicate the algorithm")
                self.assertNotIn("tam #$01", text, "wrapper must not duplicate the algorithm")
                self.assertEqual(_instructions(wrapper), algorithm,
                                 "a wrapper must add no instruction of its own")

    @requires_cc65
    def test_both_wrappers_link_to_identical_41_byte_bodies(self):
        bank2 = _assemble(BANK2_BODY, "CODE", 0xC000)
        direct = _assemble(DIRECT_BODY, "OVERRIDES", 0xE000)
        self.assertEqual(len(bank2), 41)
        self.assertEqual(bank2, direct,
                         "the bank2 body and the prepared direct body must be byte-identical")


@requires_cc65
class DirectPathBodyTests(unittest.TestCase):
    """Properties of the prepared direct body, proved from its own linked bytes."""

    @classmethod
    def setUpClass(cls):
        cls.image = _assemble(DIRECT_BODY, "OVERRIDES", 0xE000)
        cls.rows = _decode(cls.image, 0xE000)

    def test_result_carry_is_explicit_on_both_exits(self):
        rows = self.rows
        rts = [i for i, row in enumerate(rows) if row["mnemonic"] == "rts"]
        self.assertEqual(len(rts), 2, "one return per path")
        ok_rts, ng_rts = rts
        # Ok path: PLP restores caller flags, then CLC defines the result C=0.
        self.assertEqual(rows[ok_rts - 1]["mnemonic"], "clc")
        plps = [i for i, row in enumerate(rows) if row["mnemonic"] == "plp"]
        self.assertEqual(len(plps), 2, "one caller-P restore per exit")
        self.assertLess(plps[0], ok_rts - 1, "PLP must precede the explicit CLC")
        # Reject path: PLP restores caller N/Z, then SEC defines C=1 before RTS.
        self.assertEqual([rows[ng_rts - 2]["mnemonic"], rows[ng_rts - 1]["mnemonic"]],
                         ["plp", "sec"])
        # The range check branches exactly to the reject path's PLP.
        bcs = next(row for row in rows if row["mnemonic"] == "bcs")
        target = bcs["address"] + 2 + (bcs["raw"][1] - 256 if bcs["raw"][1] & 0x80 else bcs["raw"][1])
        self.assertEqual(target, rows[ng_rts - 2]["address"])

    def test_registers_a_x_y_p_are_preserved(self):
        ops = [row["mnemonic"] for row in self.rows]
        # X is never an input, destination, or index: no X transfer or X-indexed access.
        x_ops = {"tax", "txa", "tsx", "txs", "ldx", "stx", "inx", "dex", "phx", "plx"}
        self.assertFalse(x_ops & set(ops), "X must never be touched")
        self.assertFalse(any(",x" in row["operand"].lower() for row in self.rows),
                         "no X-indexed access")
        # Y is parked before TAY and restored before PLP (PLY sets N/Z).
        self.assertEqual(ops.count("phy"), 1)
        self.assertEqual(ops.count("ply"), 1)
        self.assertLess(ops.index("phy"), ops.index("tay"))
        self.assertLess(ops.index("tay"), ops.index("ply"))
        self.assertLess(ops.index("ply"), ops.index("plp"))
        # A (mode byte) is saved at entry, re-saved around the window, and restored last.
        self.assertEqual(ops.count("pha"), 3)
        self.assertEqual(ops.count("pla"), 3)
        last_pla = max(i for i, op in enumerate(ops) if op == "pla")
        self.assertEqual(ops[last_pla + 1:last_pla + 3], ["ply", "plp"])
        # P is saved once, before the range CMP, and restored once per exit;
        # the result Carry is written after each PLP.
        self.assertEqual(ops.count("php"), 1)
        self.assertEqual(ops.count("plp"), 2)
        self.assertLess(ops.index("php"), ops.index("cmp"),
                        "PHP must precede the range CMP or N/Z are CMP-derived")
        self.assertEqual(ops[ops.index("plp") + 1], "clc")
        self.assertEqual(ops[-2:], ["sec", "rts"])
        self.assertEqual(ops[-3], "plp")

    def test_only_mpr0_is_switched_and_mpr6_is_never_touched(self):
        mpr = [(row["mnemonic"], row["operand"]) for row in self.rows
               if row["mnemonic"] in ("tam", "tma")]
        self.assertEqual([m for m, _ in mpr], ["tma", "tam", "tam"],
                         "save MPR0, set the $FF window, restore it")
        for _mnemonic, operand in mpr:
            mask = int(operand.lstrip("#$"), 16)
            self.assertEqual(mask & 0xFE, 0, f"{operand} must address MPR0 only")
        text = _expand(DIRECT_BODY).lower()
        for forbidden in ("tam6", "tma6", "tam #$06", "tma #$06", "tam #$40", "tam #$80"):
            self.assertNotIn(forbidden, text, "the direct path must not switch MPR6/MPR7")
        # The window is paired: TMA + PHA before the first TAM, TYA before the restore.
        first_tam = next(i for i, row in enumerate(self.rows) if row["mnemonic"] == "tam")
        self.assertEqual(self.rows[first_tam - 3]["mnemonic"], "tma")
        self.assertEqual(self.rows[first_tam - 2]["mnemonic"], "pha")
        last_tam = max(i for i, row in enumerate(self.rows) if row["mnemonic"] == "tam")
        self.assertEqual(self.rows[last_tam - 1]["mnemonic"], "tya")

    def test_only_expected_memory_writers(self):
        writers = []
        for row in self.rows:
            address = _memory_address(row)
            if address is not None:
                writers.append((row["mnemonic"], address))
        self.assertEqual(writers, [("sta", 0x0000), ("sta", 0x2243), ("sta", 0x0002)],
                         "VDC ST0 select, RAM mirror, VDC ST1 data -- in that order")
        self.assertFalse(any(address == 0x0003 for _m, address in writers),
                         "DCR high byte (ST2) must never be written")
        # Both VDC accesses are absolute ($8D STA abs), never zero page ($85).
        for row in self.rows:
            if _memory_address(row) in (0x0000, 0x0002):
                self.assertEqual(row["raw"][0], 0x8D, "a: absolute form required")

    def test_mirror_has_one_writer_in_src(self):
        found = []
        for path in sorted((ROOT / "src").rglob("*")):
            if path.suffix not in (".s", ".inc"):
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split(";")[0].strip().lower()
                if "$2243" in code:
                    found.append((path.relative_to(ROOT).as_posix(), number, code))
        self.assertEqual(len(found), 1, f"exclusive $2243 writer expected, got {found}")
        self.assertEqual(found[0][0], "src/ex_dmamod_body.inc")
        self.assertTrue(found[0][2].startswith("sta $2243"))

    def test_direct_caller_floor_06_does_not_wrap_and_05_wraps(self):
        min_s, wrapped, writes = _walk_stack(0x06, self.rows)
        self.assertFalse(wrapped)
        self.assertEqual(min_s, 0x00)
        self.assertEqual(0x06 - min_s, 6, "caller JSR 2 + 4 transient body pushes")
        self.assertTrue(all(address <= 0x06 for address in writes))
        _min_s, wrapped, _writes = _walk_stack(0x05, self.rows)
        self.assertTrue(wrapped, "one below the floor the last push runs at S=$00 and wraps")


class DirectPlacementContractTests(unittest.TestCase):
    """Placement/gate facts that the post-#1233 link must keep unchanged."""

    def test_api_table_entry_is_unchanged(self):
        slots = json.loads((ROOT / "spec" / "api_slots.json").read_text(encoding="utf-8"))["slots"]
        slot = next(entry for entry in slots if entry["id"] == SLOT)
        self.assertEqual(slot["candidate_name"], "EX_DMAMOD")
        self.assertEqual(0xE000 + 3 * SLOT, 0xE09C)
        contracts = json.loads((ROOT / "spec" / "api_contracts.json").read_text(encoding="utf-8"))
        self.assertEqual(contracts["apis"][SLOT]["candidate_entry"], "0xE09C")
        # The direct body supplies the target label only: no table or fallback of its own.
        text = DIRECT_BODY.read_text(encoding="utf-8")
        exports = [line.strip() for line in text.splitlines() if line.strip().startswith(".export")]
        self.assertEqual(exports, [".export api_slot_34"])
        code = "\n".join(line.split(";")[0] for line in text.splitlines()).lower()
        self.assertNotIn("apitable", code)
        self.assertNotIn("fallback", code)

    def test_slot_is_linked_and_ledgered_in_normal_dev(self):
        self.assertTrue((ROOT / "src" / "overrides" / "slot_34.s").exists(),
                        "the direct body must be in the linked override glob")
        # $34 is a direct override, not a dispatcher slot: the multibank map stays unchanged.
        dev_map = json.loads((ROOT / "spec" / "multibank_map_dev.json").read_text(encoding="utf-8"))
        self.assertNotIn(f"{SLOT:02X}", dev_map["slots"])
        ledger = json.loads((ROOT / "spec" / "dev_implementations.json").read_text(encoding="utf-8"))
        entry = ledger["slots"][SLOT]
        self.assertEqual(entry["candidate_name"], "EX_DMAMOD")
        self.assertEqual(entry["implementation"]["source"], "src/overrides/slot_34.s")
        self.assertIn("tests/host/test_34_direct_placement.py", entry["host_evidence"])
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertEqual(entry["approval"], {"approved_by": None, "review_ref": None})
        implemented = sum(1 for slot in ledger["slots"] if slot["implementation"])
        # Re-pinned for the linked $02 CD_BASE override + G5 table redirect.
        self.assertEqual((implemented, len(ledger["slots"]) - implemented), (34, 47))

    def test_owner_ruling_recorded_and_link_landed(self):
        doc = (ROOT / "docs" / "62-ex-dmamod-placement.md").read_text(encoding="utf-8")
        header = DIRECT_BODY.read_text(encoding="utf-8")
        for text, label in ((doc, "placement note"), (header, "linked body header")):
            self.assertIn("Owner ruling 3.A", text, f"{label} must record the approval")
            self.assertIn("#1233", text, f"{label} must name the capacity dependency")
        self.assertIn("23a34985", doc)
        self.assertIn("LINKED", header)
        self.assertNotIn("BLOCKED", header)

    def test_g5_classification_is_fail_safe(self):
        import build_rom
        self.assertNotIn(SLOT, build_rom.G5_REQUIRED_API_SLOTS)
        self.assertNotIn(SLOT, build_rom.G5_EXCLUDABLE_API_SLOTS)
        # Unclassified -> never excluded: a G5 build would keep the $34 body.
        with self.assertRaises(ValueError):
            build_rom.validate_g5_build_contract(excluded_slots={SLOT})
        self.assertTrue(build_rom.validate_g5_build_contract(excluded_slots=set()))

    def test_reference_jsr_gate_stays_deny(self):
        import reference_jsr_gate as gate
        ledger, contracts = gate.load()
        record = gate.resolve(SLOT, ledger, contracts)
        self.assertEqual(record["execution"], "BLOCKED")
        self.assertFalse(record["execution_permitted"])
        self.assertFalse(record["release_eligible"])
        self.assertFalse(gate.is_execution_permitted(record["execution"]))
        # Even well-formed caller-supplied approval materials never produce ALLOWED.
        approval = {"reviewer": "r", "pr": 1, "abi_status": "REVIEWED",
                    "hazard_controls": {h: "CONTROLLED" for h in gate.HAZARDS},
                    "callee_run_evidence": ["evidence"]}
        self.assertNotEqual(gate.resolve(SLOT, ledger, contracts, approval)["execution"], "ALLOWED")


if __name__ == "__main__":
    unittest.main()
