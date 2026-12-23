"""Issue #800 host gates: PUBLIC loader + experimental $02/$03/$33 (commercial IPL path).

Parent #635. Synthetic only, no ./rom probing, no commercial media.
NOT a compatible System Card BIOS, NOT an ABI claim, release_eligible=False.

Part A (documents the boot-path differential, passes on current main):
  - PUBLIC loader (build_dev_ipl_loader_bios, IPL_PUBLIC) carries the normal
    18 DEV overrides (including $21/$23) and leaves $02/$03/$33 as
    nonreturning fallback stubs.
  - G5 DEV profile (build_dev_g5, PCEX path) wires $02/$03/$33 to real
    experimental bodies but boots only single-sector PCEX via XSEL selection.
  - The commercial IPL path needs the PUBLIC multi-sector INFO/BODY loader
    (IPL_SEL 16-bit, IPLSTA/IPLJMP, MPR2..6 mapping) AND the experimental
    bodies. The contract mismatches (XSEL vs IPL_SEL, link window/state
    seeding, dspoff shadow seeding, MPR/RAM init) are fail-closed BLOCKED
    until measured.

Part B (new builder, RED before tools/build_ipl_loader_g5.py exists):
  - PUBLIC loader + $02/$03/$33 real wiring in one image, reusing the
    existing patch helpers (no large new builder, no unconditional RTS).
  - Normal DEV ROM byte-identical, API-area diff exactly three windows,
    $4A stays a stub (SIMULATED control separate), fail-closed negatives.
"""
import hashlib
import json
import re
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from environment import requires_cc65  # noqa: E402
from build_dev_ipl_loader_bios import build_ipl_loader_bios  # noqa: E402
from build_rom import (G5_EXCLUDABLE_API_SLOTS, IMAGE_BYTES, build, g5_fail_closed_slots,
                       overrides, verify_dev_rom)  # noqa: E402


ORIGINAL = ROOT / "build" / "debug" / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
SEL = 0x0109  # synthetic INDEX 01 used by geargrafx_ipl_loader (265)


def _mapped_banks(m: dict) -> set:
    """Banks the map actually references (bank0 is always linked).

    `bank` is a decimal int but `dispatcher`/`body` are `bankN` strings, so
    each field is parsed by its own schema instead of one shared int().
    """
    used = {0}
    for slot, spec in m["slots"].items():
        used.add(int(spec["bank"]))
        for role in ("dispatcher", "body"):
            ref = spec[role]
            match = re.fullmatch(r"bank(\d+)", str(ref))
            if match is None:
                raise ValueError(
                    f"multibank map slot ${slot} {role} reference {ref!r} is not 'bankN'")
            used.add(int(match.group(1)))
    return used


def _map_without_excluded(m: dict, excluded) -> dict:
    """Map copy with excluded slots (and then unreferenced banks) removed.

    The multibank map must not reference a slot whose body was just removed
    (fail-closed means a stub, not a bank-dispatched entry). A bank is kept
    only while a remaining slot still references it.
    """
    excluded = sorted(set(excluded))
    slots = {k: v for k, v in m["slots"].items() if int(k, 16) not in excluded}
    used = _mapped_banks({"slots": slots})
    banks = {k: v for k, v in m["banks"].items() if int(k, 10) in used}
    return {**m, "slots": slots, "banks": banks}


def _normal_dev_rom_with_excluded(output: Path, excluded) -> bytes:
    """Normal DEV ROM linked as if the G5-excluded slots were not implemented.

    The G5 builders exclude DEV-only OVERRIDES_HI bodies, which restores their
    5-byte fallback stubs and shifts the later API area. Pins compared against
    the normal DEV ROM must use this excluded layout (byte-identical to the
    builder's API-only reference), or they silently encode the pre-exclusion
    layout.
    """
    import shutil
    excluded = sorted(set(excluded))
    root = Path(output).parent / ("root-excl-" + "-".join(f"{s:02X}" for s in excluded))
    shutil.copytree(ROOT / "src", root / "src")
    (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                root / "tests" / "integration" / "ipl_loader_rom.s")
    shutil.copytree(ROOT / "spec", root / "spec")
    for slot in excluded:
        (root / "src" / "overrides" / f"slot_{slot:02X}.s").unlink(missing_ok=True)
    # An excluded slot may also be multibank-mapped (e.g. $42). The map must
    # not reference an absent override, and an emptied bank must be dropped.
    map_path = root / "spec" / "multibank_map_dev.json"
    m = json.loads(map_path.read_text(encoding="utf-8"))
    m = _map_without_excluded(m, excluded)
    # A declared shared routine is provided by its owner slot's residual
    # override ($43 div16u_finish). When that slot is excluded the declaration
    # must go too, or the map names a bank0 symbol nothing defines.
    import re
    for name in list(m.get("shared_routines", {}).get("bank0", [])):
        for slot in excluded:
            src = ROOT / "src" / "overrides" / f"slot_{slot:02X}.s"
            if src.is_file() and re.search(rf'^\s*\.export\b[^\n]*\b{re.escape(name)}\b',
                                          src.read_text(encoding="utf-8"), re.M):
                m["shared_routines"]["bank0"].remove(name)
                break
    map_path.write_text(json.dumps(m, indent=2), encoding="utf-8")
    return build(Path(output), root=root).read_bytes()


def _read_table_target(data: bytes, slot: int) -> int:
    at = 3 * slot
    assert data[at] == 0x4C, f"slot ${slot:02X} entry is not JMP"
    return data[at + 1] | (data[at + 2] << 8)


class NormalDevExcludedMapTest(unittest.TestCase):
    """The excluded-slot reference map keeps a strict-loader-valid schema."""

    @staticmethod
    def _real_map() -> dict:
        return json.loads((ROOT / "spec" / "multibank_map_dev.json").read_text(encoding="utf-8"))

    def test_mapped_banks_parses_the_real_map_schema(self):
        # `bank` is an int; `dispatcher`/`body` are "bankN" strings. Reading
        # all three with one int(x, 0) is a TypeError/ValueError on the real map.
        self.assertEqual(_mapped_banks(self._real_map()), {0, 1, 3, 4, 5, 6})

    def test_partial_removal_keeps_banks_still_referenced(self):
        # The all-removed set used by the G5 builder test leaves an empty slot
        # table, which never exercises the bankN reference parsing.
        m = self._real_map()
        del m["slots"]["41"]
        self.assertEqual(_mapped_banks(m), {0, 1, 3, 4, 5, 6})  # $4F still uses bank6
        del m["slots"]["4F"]
        self.assertEqual(_mapped_banks(m), {0, 1, 3, 4, 5, 6})  # $43 still uses bank6

    def test_malformed_bank_reference_is_rejected(self):
        m = self._real_map()
        m["slots"]["41"]["body"] = 6  # int instead of "bank6"
        with self.assertRaises(ValueError):
            _mapped_banks(m)

    def test_pruned_maps_pass_the_strict_loader(self):
        from build_multibank_experimental import load_multibank_map  # noqa: E402
        real = self._real_map()
        variants = [(), (0x33,), (0x41,), (0x41, 0x4F), tuple(int(k, 16) for k in real["slots"])]
        for excluded in variants:
            with self.subTest(excluded=sorted(excluded)):
                m = _map_without_excluded(real, excluded)
                # Strict loader: slot -> bank refs, MPR/window pairing,
                # shared_routines bank0 must stay declared.
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "multibank_map_dev.json"
                    path.write_text(json.dumps(m), encoding="utf-8")
                    loaded = load_multibank_map(path, expected_profile="dev-multibank")
                self.assertEqual(set(loaded["banks"]), _mapped_banks(m))
                self.assertEqual(set(loaded["slots"]), {int(k, 16) for k in m["slots"]})


@requires_cc65
class BootPathDifferentialTest(unittest.TestCase):
    """Part A: PUBLIC vs G5-PCEX boot-path contract differences (existing code)."""

    @classmethod
    def setUpClass(cls):
        if not ORIGINAL.is_file():
            raise unittest.SkipTest("needs make dev-rom output (CI build step)")
        tmp = tempfile.TemporaryDirectory(prefix="pce-800-diff-")
        cls.addClassCleanup(tmp.cleanup)
        cls.out = Path(tmp.name)
        cls.base = build(cls.out / "base-check", root=ROOT)
        cls.normal = cls.base.read_bytes()
        rom, syms = build_ipl_loader_bios(
            ORIGINAL, cls.out / "public-probe", SEL, "debug", "probe800",
            ["-D", "IPL_PUBLIC"])
        cls.public_rom = rom.read_bytes()
        cls.public_syms = syms
        cls.public_path = rom

    def test_normal_dev_has_overrides_including_21_23_2D_32(self):
        ov = overrides(ROOT)
        # 26 pre-#1204 overrides + $33 EX_DSPOFF and $47 MA_ATNI (DEV-only
        # OVERRIDES_HI bodies).
        self.assertEqual(len(ov), 32)
        for slot in (0x21, 0x23, 0x2D, 0x32):
            self.assertIn(slot, ov, f"EX slot ${slot:02X} must be in normal DEV 23")

    def test_public_loader_keeps_18_overrides(self):
        # PUBLIC loader reuses assemble_api_objects: $21/$23 table targets
        # must equal the normal DEV ROM's (real DEV APIs callable on IPL path).
        for slot in sorted(overrides(ROOT)):
            with self.subTest(slot=hex(slot)):
                self.assertEqual(_read_table_target(self.public_rom, slot),
                                 _read_table_target(self.normal, slot))

    def test_public_loader_leaves_02_as_fallback_stub(self):
        # $02 is NOT wired to a real body in the PUBLIC loader: its table entry
        # points at its own LDX #$slot fallback (5 bytes). $03 is a DEV override
        # now, so it is covered by test_public_loader_keeps_18_overrides.
        for slot in (0x02,):
            with self.subTest(slot=hex(slot)):
                target = _read_table_target(self.public_rom, slot)
                self.assertGreaterEqual(target, 0xE100)
                off = target - 0xE000
                self.assertEqual(self.public_rom[off:off + 2], bytes((0xA2, slot)))
                # And the normal DEV ROM agrees (same stub layout).
                ntarget = _read_table_target(self.normal, slot)
                self.assertEqual(self.public_rom[off:off + 5],
                                 self.normal[ntarget - 0xE000:ntarget - 0xE000 + 5])

    def test_public_loader_keeps_33_on_the_linked_overrides_hi_body(self):
        # $33 is a normal DEV override now (#1193): the PUBLIC loader keeps the
        # same OVERRIDES_HI target as the normal DEV ROM instead of a stub.
        target = _read_table_target(self.public_rom, 0x33)
        self.assertEqual(target, _read_table_target(self.normal, 0x33))
        self.assertGreaterEqual(target, 0xFF7A)
        self.assertLessEqual(target, 0xFFF5)

    def test_public_loader_reset_is_ipl_loader_not_pcex(self):
        # PUBLIC path RESET validates INFO/BODY (multi-sector), not PCEX+XSEL.
        # The reset symbol exists, starts with SEI, and differs from the
        # experimental_bios_reset entry (different boot contract).
        self.assertIn("reset", self.public_syms)
        reset = self.public_syms["reset"]
        self.assertGreaterEqual(reset, 0xF000)
        off = reset - 0xE000
        self.assertEqual(self.public_rom[off], 0x78)  # SEI first
        # INFO signature present in the linked image (PUBLIC contract).
        self.assertIn(b"PC Engine CD-ROM SYSTEM", self.public_rom)

    def test_proto_needs_xsel_while_loader_embeds_ipl_sel(self):
        # Contract mismatch documented (not bypassed): cd_base_proto.s reads
        # experimental_selection+7 (track) and +8/+9/+10 (HI/MID/LO), while
        # the PUBLIC loader embeds a 16-bit IPL_SEL and validates INFO/BODY.
        # The new builder must bind both to the same synthetic INDEX 01 and
        # refuse any mismatch (fail-closed), never silently reinterpret.
        import re
        proto = (ROOT / "src" / "cd_base_proto.s").read_text(encoding="utf-8")
        self.assertIn("experimental_selection+7", proto)
        self.assertIn("experimental_selection+8", proto)
        loader = (ROOT / "tests" / "integration" / "ipl_loader_rom.s").read_text(
            encoding="utf-8")
        self.assertIn("IPL_SEL", loader)
        self.assertIn("validate_info", loader)

    def test_link_and_dspoff_need_explicit_seeding(self):
        # cd_read_link needs $2400 proto state + $20F2-$20F7 window/block;
        # ex_dspoff needs $2502/$2503 shadow seeded ($A5 marker). The PUBLIC
        # loader does not seed them by default (loader owns $2200/$2F00/$3000+ only).
        # Exceptions (both TEST-ONLY/EXPERIMENTAL, explicit opt-in, never default):
        #   - IPL_C4_MARKER_INVALIDATE: invalidate $2503 marker only (no $A5 seed,
        #     no $2502/$2504 write), lda #$00; sta $2503.
        #   - IPL_CRSHADOW_RESEED: reseed $2502=0/$2503=$A5 (no $2504 write),
        #     stz $2502; lda #$A5; sta $2503. Placed in else-branch of C4 so the
        #     two options are mutually exclusive by structure.
        link = (ROOT / "src" / "cd_read_link.s").read_text(encoding="utf-8")
        self.assertIn("$2400", link)
        self.assertIn("INVALID_STATE", link)
        dsp = (ROOT / "src" / "ex_cr_family.s").read_text(encoding="utf-8")
        self.assertIn("$2502", dsp)
        self.assertIn("$2503", dsp)
        loader = (ROOT / "tests" / "integration" / "ipl_loader_rom.s").read_text(
            encoding="utf-8")
        # $2502/$2504: only allowed as stz $2502 in active IPL_CRSHADOW_RESEED block.
        # No $2504 store at all.
        self.assertNotRegex(loader, r"\bsta\s+\$2504\b")
        self.assertNotRegex(loader, r"\bstz\s+\$2504\b")
        lines = loader.splitlines()
        stack = []  # [(name, kind, in_else)]
        shadow_stores = []  # (idx, addr, in_c4_active, in_c4_else, in_reseed_active, stack_snapshot)
        for i, l in enumerate(lines):
            st = l.strip()
            if st.startswith(".ifdef ") or st.startswith(".ifndef "):
                parts = st.split()
                kind = parts[0][1:]
                name = parts[1] if len(parts) > 1 else ""
                stack.append((name, kind, False))
                continue
            if st.startswith(".if") and not st.startswith(".ifdef ") and not st.startswith(".ifndef "):
                stack.append(("<if>", "if", False))
                continue
            if st.startswith(".else"):
                if stack:
                    n, k, ie = stack[-1]; stack[-1] = (n, k, not ie)
                continue
            if st.startswith(".endif"):
                if stack:
                    stack.pop()
                continue
            m = re.search(r"\b(sta|stz)\s+\$(2502|2503|2504)\b", l, re.I)
            if m:
                in_c4_active = any(n == "IPL_C4_MARKER_INVALIDATE" and k == "ifdef" and not ie
                                   for n, k, ie in stack)
                in_c4_else = any(n == "IPL_C4_MARKER_INVALIDATE" and k == "ifdef" and ie
                                 for n, k, ie in stack)
                in_reseed_active = any(n == "IPL_CRSHADOW_RESEED" and k == "ifdef" and not ie
                                       for n, k, ie in stack)
                shadow_stores.append((i, m.group(2), in_c4_active, in_c4_else, in_reseed_active, list(stack)))
        self.assertEqual(stack, [], f"unbalanced conditional stack: {stack}")
        # Exactly 3 stores total: C4 sta $2503, reseed stz $2502, reseed sta $2503.
        self.assertEqual(len(shadow_stores), 3, shadow_stores)
        by_addr = [(a, c4, c4e, rs) for _, a, c4, c4e, rs, _stk in shadow_stores]
        self.assertIn(("2503", True, False, False), by_addr)   # C4 invalidate
        self.assertIn(("2502", False, True, True), by_addr)    # reseed shadow-lo (inside C4 else)
        self.assertIn(("2503", False, True, True), by_addr)    # reseed marker (inside C4 else)
        # No $2504 stores.
        self.assertFalse(any(a == "2504" for a, _, _, _ in by_addr))
        launch_i = next(i for i, l in enumerate(lines) if l.strip() == "launch:")
        jmp_i = next(i for i, l in enumerate(lines) if "jmp (R_ENTRY)" in l)
        for idx, addr, c4, c4e, rs, stk in shadow_stores:
            self.assertGreater(idx, launch_i)
            self.assertLess(idx, jmp_i)
            self.assertTrue(c4 or rs, f"shadow store outside allowed blocks: {lines[idx]}")
            # R21-C02: reseed must be nested inside C4's else branch (not sibling ifdef).
            if rs:
                self.assertTrue(c4e, f"reseed store not nested inside C4 else branch: {lines[idx]}")
                self.assertFalse(c4, f"reseed store must not be in active C4 ifdef: {lines[idx]}")
            if c4:
                self.assertFalse(c4e, f"C4 store unexpectedly in C4 else branch: {lines[idx]}")
        # R21-C02: both reseed stores must share the same conditional context.
        rs_stores = [(idx, stk) for idx, _a, c4, c4e, rs, stk in shadow_stores if rs]
        self.assertEqual(len(rs_stores), 2)
        self.assertEqual(rs_stores[0][1], rs_stores[1][1],
                         "reseed stores must be in the same conditional context")
        # C4 store: preceded by lda #$00, no A5 nearby.
        c4_idx = [i for i, a, c4, c4e, rs, stk in shadow_stores if a == "2503" and c4][0]
        prev = c4_idx - 1
        while prev >= 0 and (lines[prev].strip() == "" or lines[prev].strip().startswith(";")):
            prev -= 1
        self.assertEqual(lines[prev].strip().lower(), "lda #$00")
        window = "\n".join(lines[max(0, c4_idx - 4):c4_idx + 1]).lower()
        self.assertNotIn("lda #$a5", window)
        # Reseed stores: stz $2502 then lda #$A5 then sta $2503.
        rs_2502 = [i for i, a, c4, c4e, rs, stk in shadow_stores if a == "2502" and rs][0]
        rs_2503 = [i for i, a, c4, c4e, rs, stk in shadow_stores if a == "2503" and rs][0]
        self.assertLess(rs_2502, rs_2503)
        self.assertEqual(lines[rs_2502].strip().lower(), "stz $2502")
        prev = rs_2503 - 1
        while prev >= 0 and (lines[prev].strip() == "" or lines[prev].strip().startswith(";")):
            prev -= 1
        self.assertEqual(lines[prev].strip().lower(), "lda #$a5")
        # No other A5->sta $2503 pair outside the reseed block.
        for i, l in enumerate(lines):
            if re.search(r"\blda\s+#\$A5\b", l, re.I):
                j = i + 1
                while j < len(lines) and (lines[j].strip() == "" or lines[j].strip().startswith(";")):
                    j += 1
                if j < len(lines) and re.search(r"\bsta\s+\$2503\b", lines[j], re.I):
                    # must be the reseed store
                    self.assertTrue(any(k == j and a == "2503" and rs for k, a, c4, c4e, rs, stk in shadow_stores),
                                    f"$A5 seed to $2503 outside reseed block at {i+1}")
        # $2400 appears in loader only as zero-page temps, not proto state.
        self.assertNotIn("ST_LAST", loader)

    @staticmethod
    def _loader_shadow_store_violations(loader_text):
        """R5-01/R20-C05/R21-C02: polarity-aware shadow-store guard.

        Allows only two explicit opt-in shapes in launch, before jmp(R_ENTRY):
          - C4 invalidate (IPL_C4_MARKER_INVALIDATE, active ifdef, not else):
              lda #$00 ; sta $2503   (marker only)
          - CR shadow reseed (IPL_CRSHADOW_RESEED, active ifdef, not else;
            nested inside the else branch of IPL_C4_MARKER_INVALIDATE so the
            two options are mutually exclusive by structure):
              stz $2502 ; lda #$A5 ; sta $2503
        No $2504 store. No other $2502/$2503 store. No other A5->sta $2503.
        """
        violations = []
        lines = loader_text.splitlines()
        # $2504 store is never allowed.
        for i, l in enumerate(lines):
            if re.search(r"\b(sta|stz)\s+\$2504\b", l, re.I):
                violations.append(f"$2504 store at {i+1}: {l.strip()}")
        stack = []  # [(name, kind, in_else)]
        stores = []  # (idx, addr, op, in_c4, in_c4_else, in_reseed, stack_snapshot)
        for i, l in enumerate(lines):
            st = l.strip()
            if st.startswith(".ifdef ") or st.startswith(".ifndef "):
                parts = st.split()
                kind = parts[0][1:]
                name = parts[1] if len(parts) > 1 else ""
                stack.append((name, kind, False))
                continue
            if st.startswith(".if") and not st.startswith(".ifdef ") and not st.startswith(".ifndef "):
                stack.append(("<if>", "if", False))
                continue
            if st.startswith(".else"):
                if not stack:
                    violations.append(f".else without conditional at {i+1}")
                else:
                    name, kind, in_else = stack[-1]
                    stack[-1] = (name, kind, not in_else)
                continue
            if st.startswith(".endif"):
                if not stack:
                    violations.append(f".endif without conditional at {i+1}")
                else:
                    stack.pop()
                continue
            m = re.search(r"\b(sta|stz)\s+\$(2502|2503)\b", l, re.I)
            if m:
                in_c4 = any(n == "IPL_C4_MARKER_INVALIDATE" and k == "ifdef" and not ie
                            for n, k, ie in stack)
                in_c4_else = any(n == "IPL_C4_MARKER_INVALIDATE" and k == "ifdef" and ie
                                 for n, k, ie in stack)
                in_rs = any(n == "IPL_CRSHADOW_RESEED" and k == "ifdef" and not ie
                            for n, k, ie in stack)
                stores.append((i, m.group(2).lower(), m.group(1).lower(), in_c4, in_c4_else, in_rs, list(stack)))
        if stack:
            violations.append(f"unbalanced conditional stack at EOF: {stack}")
        # Exactly 3 stores: C4 sta $2503, reseed stz $2502, reseed sta $2503.
        if len(stores) != 3:
            violations.append(f"expected exactly 3 shadow stores (1 C4 + 2 reseed), got {len(stores)}")
            return violations
        by = [(a, op, c4, rs) for _, a, op, c4, _c4e, rs, _stk in stores]
        if ("2503", "sta", True, False) not in by:
            violations.append("missing C4 invalidate store (sta $2503 in active IPL_C4_MARKER_INVALIDATE)")
        if ("2502", "stz", False, True) not in by:
            violations.append("missing reseed store (stz $2502 in active IPL_CRSHADOW_RESEED)")
        if ("2503", "sta", False, True) not in by:
            violations.append("missing reseed marker store (sta $2503 in active IPL_CRSHADOW_RESEED)")
        launch_i = next((i for i, l in enumerate(lines) if l.strip() == "launch:"), -1)
        jmp_i = next((i for i, l in enumerate(lines) if "jmp (R_ENTRY)" in l), -1)
        for idx, a, op, c4, c4e, rs, _stk in stores:
            if not (launch_i < idx < jmp_i):
                violations.append(f"shadow store not in launch..jmp(R_ENTRY): line {idx+1}")
            if not (c4 or rs):
                violations.append(f"shadow store outside allowed blocks: line {idx+1}")
            if c4 and rs:
                violations.append(f"shadow store in both C4 and reseed blocks: line {idx+1}")
            # R21-C02: reseed must be nested inside C4's else branch, not a
            # sibling/independent ifdef. Require the C4 ifdef frame to be on
            # the stack in else mode at the point of the reseed store.
            if rs and not c4e:
                violations.append(
                    f"reseed store not nested inside C4 else branch (independent/sibling conditional?): line {idx+1}")
            if c4 and c4e:
                violations.append(f"C4 store unexpectedly in C4 else branch: line {idx+1}")
        # R21-C02: both reseed stores must share the same conditional context
        # (same stack snapshot) so they cannot be split across different blocks.
        rs_stores = [(idx, a, op, stk) for idx, a, op, c4, c4e, rs, stk in stores if rs]
        if len(rs_stores) == 2:
            if rs_stores[0][3] != rs_stores[1][3]:
                violations.append(
                    f"reseed stores in different conditional contexts: "
                    f"{rs_stores[0][3]!r} vs {rs_stores[1][3]!r}")
        # C4 store shape.
        c4 = [(i, a, op) for i, a, op, c4f, _c4e, rs, _stk in stores if c4f]
        if len(c4) == 1 and c4[0][1] == "2503":
            idx = c4[0][0]
            prev = idx - 1
            while prev >= 0 and (lines[prev].strip() == "" or lines[prev].strip().startswith(";")):
                prev -= 1
            if prev < 0 or lines[prev].strip().lower() != "lda #$00":
                prev_text = lines[prev].strip() if prev >= 0 else "<BOF>"
                violations.append(f"C4 sta $2503 not immediately preceded by lda #$00: {prev_text}")
            window = "\n".join(lines[max(0, idx - 4):idx + 1]).lower()
            if "lda #$a5" in window:
                violations.append("A5 seed near C4 marker store")
        # Reseed shape.
        rs = [(i, a, op) for i, a, op, c4f, _c4e, rsf, _stk in stores if rsf]
        rs_2502 = [i for i, a, op in rs if a == "2502"]
        rs_2503 = [i for i, a, op in rs if a == "2503"]
        if len(rs_2502) == 1 and len(rs_2503) == 1:
            i2, i3 = rs_2502[0], rs_2503[0]
            if i2 >= i3:
                violations.append("reseed stz $2502 must precede sta $2503")
            if lines[i2].strip().lower() != "stz $2502":
                violations.append(f"reseed $2502 store must be stz $2502: {lines[i2].strip()}")
            prev = i3 - 1
            while prev >= 0 and (lines[prev].strip() == "" or lines[prev].strip().startswith(";")):
                prev -= 1
            if prev < 0 or lines[prev].strip().lower() != "lda #$a5":
                prev_text = lines[prev].strip() if prev >= 0 else "<BOF>"
                violations.append(f"reseed sta $2503 not immediately preceded by lda #$a5: {prev_text}")
        # No other A5->sta $2503 pair outside allowed reseed store.
        allowed_2503 = {i for i, a, op, c4f, _c4e, rsf, _stk in stores if a == "2503" and rsf}
        for i, l in enumerate(lines):
            if re.search(r"\blda\s+#\$A5\b", l, re.I):
                j = i + 1
                while j < len(lines) and (lines[j].strip() == "" or lines[j].strip().startswith(";")):
                    j += 1
                if j < len(lines) and re.search(r"\bsta\s+\$2503\b", lines[j], re.I):
                    if j not in allowed_2503:
                        violations.append(f"$A5 seed to $2503 outside reseed block at {i+1}")
        # Reseed must not be in active C4 ifdef (mutual exclusion).
        for idx, a, op, c4f, _c4e, rsf, _stk in stores:
            if rsf and c4f:
                violations.append("reseed store must not be inside active C4 ifdef")
        return violations

    def test_loader_c4_shadow_store_guard_rejects_anomalies(self):
        # R5-01/R20-C05: guard must reject ifndef/else/out-of-scope mutations.
        loader = (ROOT / "tests" / "integration" / "ipl_loader_rom.s").read_text(encoding="utf-8")
        self.assertEqual(self._loader_shadow_store_violations(loader), [])
        def mutate(old, new, label):
            self.assertIn(old, loader, f"mutation anchor missing: {label}")
            bad = loader.replace(old, new)
            v = self._loader_shadow_store_violations(bad)
            self.assertTrue(v, f"guard must reject: {label}")
        # C4 mutations
        mutate(".ifdef IPL_C4_MARKER_INVALIDATE", ".ifndef IPL_C4_MARKER_INVALIDATE",
               "ifndef C4 inverts default-off (R5-01)")
        mutate("lda #$00\n    sta $2503", "lda #$A5\n    sta $2503", "C4 A5 seed")
        mutate("lda #$00\n    sta $2503", "lda #$00\n    nop\n    sta $2503", "A changed before C4 store")
        # Reseed mutations
        mutate(".ifdef IPL_CRSHADOW_RESEED", ".ifndef IPL_CRSHADOW_RESEED",
               "ifndef reseed inverts default-off")
        mutate("stz $2502\n    lda #$A5\n    sta $2503", "stz $2502\n    lda #$00\n    sta $2503",
               "reseed marker value wrong")
        mutate("stz $2502\n    lda #$A5\n    sta $2503", "lda #$A5\n    sta $2503",
               "reseed missing $2502 clear")
        mutate("stz $2502", "stz $2504", "reseed targets $2504 instead of $2502")
        # Scope/extra-store mutations
        mutate("    sta $2503\n.endif\n.endif", "    sta $2503\n.endif\n.endif\n    lda #$00\n    sta $2503",
               "store outside C4/reseed conditionals")
        mutate("stz $2502", "stz $2502\n    stz $2502", "extra $2502 store")
        # R21-C02: C4 and reseed must not be independent sibling ifdefs.
        # Counterexample: replace C4's .else with .endif and drop the trailing
        # .endif so the structure is well-formed but both blocks execute when
        # both defines are set (C4 invalidate then reseed re-seeds $A5).
        sibling = loader.replace(
            "    sta $2503\n.else\n.ifdef IPL_CRSHADOW_RESEED",
            "    sta $2503\n.endif\n\n.ifdef IPL_CRSHADOW_RESEED",
            1)
        self.assertNotEqual(sibling, loader, "sibling mutation anchor missing")
        sibling = sibling.replace("    sta $2503\n.endif\n.endif", "    sta $2503\n.endif", 1)
        # well-formed (balanced) but semantically wrong: both blocks execute.
        v = self._loader_shadow_store_violations(sibling)
        self.assertTrue(v, "guard must reject: R21-C02 C4/reseed independent sibling ifdefs")
        # R21-C02: reseed nested inside C4 active branch (not else) must be rejected.
        inside_c4 = loader.replace(
            "    sta $2503\n.else\n.ifdef IPL_CRSHADOW_RESEED",
            "    sta $2503\n.ifdef IPL_CRSHADOW_RESEED",
            1)
        self.assertNotEqual(inside_c4, loader, "C4-active mutation anchor missing")
        inside_c4 = inside_c4.replace(
            "    sta $2503\n.endif\n.endif",
            "    sta $2503\n.endif\n.else\n.endif",
            1)
        v = self._loader_shadow_store_violations(inside_c4)
        self.assertTrue(v, "guard must reject: reseed inside C4 active branch")

    def test_4a_stays_stub_in_public_loader(self):
        # $4A (KEY_BIOS/EX_MEMOPEN) has no override; its table entry must stay
        # a fallback stub. Immediate-RTS is a separate SIMULATED control
        # (tools/build_slot02_return_loader.py), never wired here.
        target = _read_table_target(self.public_rom, 0x4A)
        off = target - 0xE000
        self.assertEqual(self.public_rom[off:off + 2], bytes((0xA2, 0x4A)))


@requires_cc65
class IplLoaderG5BuilderTest(unittest.TestCase):
    """Part B: PUBLIC loader + experimental $02/$03/$33 (RED before builder)."""

    @classmethod
    def setUpClass(cls):
        if not ORIGINAL.is_file():
            raise unittest.SkipTest("needs make dev-rom output (CI build step)")
        from build_ipl_loader_g5 import build_ipl_loader_g5_rom  # noqa: E402
        tmp = tempfile.TemporaryDirectory(prefix="pce-800-g5-")
        cls.addClassCleanup(tmp.cleanup)
        cls.out = Path(tmp.name)
        cls.base = build(cls.out / "base", root=ROOT)
        cls.normal = cls.base.read_bytes()
        cls.normal_excluded = _normal_dev_rom_with_excluded(
            cls.out / "noexcl",
            {s for s in overrides(ROOT)
             if s in (G5_EXCLUDABLE_API_SLOTS | g5_fail_closed_slots(ROOT))})
        cls.build = build_ipl_loader_g5_rom
        rom, syms = cls.build(ORIGINAL, cls.out / "g5", SEL, "debug", "t800")
        cls.rom_path = rom
        cls.g5 = rom.read_bytes()
        cls.syms = syms
        cls.manifest = json.loads(
            (cls.out / "g5" / "manifest-t800-g5.json").read_text(encoding="utf-8"))

    def test_partial_exclusion_keeps_still_referenced_banks(self):
        # The all-removed set above leaves an empty slot table, so the bankN
        # reference pruning is never exercised there. With {0x33, 0x3F} the
        # remaining bank6 slots ($41, $43, $4F) still map to bank6 and bank6
        # must survive (the strict loader rejects a slot naming an undeclared
        # bank). The second set removes the whole bank6 group and $42 too
        # ($42 imports the div16u_finish tail that $43 owns), so banks 4 and 6
        # are pruned instead. A subset of one bank is not used: bodies are
        # linked in declared body_start order, so dropping one shifts the
        # others out of their map body_start (strict verifier refusal).
        for excluded in ({0x33, 0x3F}, {0x33, 0x3F, 0x41, 0x42, 0x43, 0x4F}):
            with self.subTest(excluded=sorted(excluded)):
                name = "partial-" + "-".join(f"{s:02X}" for s in sorted(excluded))
                data = _normal_dev_rom_with_excluded(self.out / name, excluded)
                self.assertEqual(len(data), IMAGE_BYTES)

    def test_output_files(self):
        self.assertTrue(self.rom_path.name.endswith(".pce"))
        self.assertEqual(len(self.g5), IMAGE_BYTES)
        # Bank0 layout: first 8 KiB + 248 KiB FF padding (same as other loaders).
        self.assertEqual(self.g5[8192:], b"\xff" * (IMAGE_BYTES - 8192))

    def test_42_is_excluded_from_bank0_only_g5(self):
        # $42 is a bank0 dispatcher to bank4 in the normal DEV map. A G5 image
        # is bank0 plus $FF padding in every other bank, so linking that
        # dispatcher would JSR $C000 into $FF with no return guarantee. The G5
        # contract excludes $42: its table entry is the fallback stub and the
        # bank4 window stays padding.
        target = _read_table_target(self.g5, 0x42)
        off = target - 0xE000
        self.assertEqual(self.g5[off:off + 3], bytes((0xA2, 0x42, 0x4C)))
        normal = _read_table_target(self.normal, 0x42)
        self.assertNotEqual(self.g5[off:off + 3],
                            self.normal[normal - 0xE000:normal - 0xE000 + 3],
                            "normal DEV $42 must not be a fallback stub")
        bank4 = 4 * 8192  # bank4 file offset in the 256 KiB image
        self.assertEqual(self.g5[bank4:bank4 + 8192], b"\xff" * 8192)

    def test_normal_dev_rom_untouched(self):
        # The profile build must not mutate its normal input: verify the
        # captured bytes and rebuild byte-identical.
        verify_dev_rom(self.normal)
        with tempfile.TemporaryDirectory() as tmp:
            fresh = build(Path(tmp) / "fresh", root=ROOT)
            self.assertEqual(fresh.read_bytes(), self.normal)

    def test_api_area_diff_is_exactly_three_windows(self):
        from build_ipl_loader_g5 import api_windows_for  # noqa: E402
        # G5 excludes the DEV-only OVERRIDES_HI bodies ($33, $47), so the
        # no-wiring baseline is the DEV ROM linked without them (the same
        # excluded layout the builder pins as its API-only reference), not the
        # PUBLIC loader's $33/$47-present layout. The equality is asserted
        # here so the pin cannot drift to a different layout.
        reference = (self.out / "g5" / "api-area-t800-g5.bin").read_bytes()
        self.assertEqual(self.normal_excluded[:0x1000], reference[:0x1000])
        base = self.normal_excluded
        windows = api_windows_for(self.manifest["labels"]["api_slot_02"])
        diff = [i for i in range(0x1000) if base[i] != self.g5[i]]
        self.assertTrue(diff, "experimental wiring must take effect (no silent no-op)")
        self.assertTrue(set(diff) <= windows,
                        f"API-area diff outside three windows: {[hex(i) for i in diff if i not in windows][:8]}")
        for name in ("slot02", "slot33", "slot03"):
            window = {"slot02": set(range(self.manifest["labels"]["api_slot_02"] - 0xE000,
                                          self.manifest["labels"]["api_slot_02"] - 0xE000 + 5)),
                      "slot33": set(range(3 * 0x33, 3 * 0x33 + 3)),
                      "slot03": set(range(3 * 0x03, 3 * 0x03 + 3))}[name]
            self.assertTrue(set(diff) & window, f"{name} window took no effect")

    def test_wired_entries_are_jmp_to_boot(self):
        for slot, key in ((0x03, "cd_read_link_entry"),
                          (0x33, "experimental_slot_33")):
            with self.subTest(slot=hex(slot)):
                at = 3 * slot
                self.assertEqual(self.g5[at], 0x4C)
                target = self.g5[at + 1] | (self.g5[at + 2] << 8)
                self.assertEqual(target, self.manifest["labels"][key])
                self.assertGreaterEqual(target, 0xF000)
        # Slot $02 keeps the documented two-stage wiring.
        at = 3 * 0x02
        self.assertEqual(self.g5[at], 0x4C)
        stage1 = self.g5[at + 1] | (self.g5[at + 2] << 8)
        self.assertEqual(stage1, self.manifest["labels"]["api_slot_02"])
        proto = self.manifest["labels"]["cd_base_proto_entry"]
        second = bytes(self.g5[stage1 - 0xE000:stage1 - 0xE000 + 5])
        self.assertEqual(second, bytes((0x4C, proto & 0xFF, (proto >> 8) & 0xFF, 0xEA, 0xEA)))

    def test_eighteen_overrides_kept_and_4a_stub(self):
        # Baseline excludes the same slots as the G5 build: every other
        # override keeps its table entry, and excluded slots ($33, $47) keep
        # their fallback stubs.
        for slot in sorted(overrides(ROOT)):
            if slot in (0x02, 0x03, 0x33):
                continue
            with self.subTest(slot=hex(slot)):
                self.assertEqual(self.g5[3 * slot:3 * slot + 3],
                                 self.normal_excluded[3 * slot:3 * slot + 3])
        # $4A must NOT be patched (SIMULATED control stays separate).
        target = _read_table_target(self.g5, 0x4A)
        off = target - 0xE000
        self.assertEqual(self.g5[off:off + 2], bytes((0xA2, 0x4A)))

    def test_manifest_gates(self):
        m = self.manifest
        self.assertEqual(m["ipl_format"], "public")
        self.assertEqual(m["ipl_sel_lba"], SEL)
        self.assertFalse(m["release_eligible"])
        self.assertFalse(m["dev_callable"])
        self.assertEqual(m["system_card_abi"], "NO_CLAIM")
        self.assertEqual(m["experimental_slots"], ["$02", "$03", "$33"])
        self.assertEqual(m["reference_jsr"], "0/81")
        self.assertEqual(m["abi_verified"], "0/81")
        self.assertFalse(m["private_media_used"])

    def test_rejects_bad_sel_before_any_write(self):
        from build_ipl_loader_g5 import build_ipl_loader_g5_rom as build_g5  # noqa: E402
        for bad in (-1, 0x10000, True, "265", None):
            with self.subTest(bad=repr(bad)):
                with self.assertRaisesRegex(ValueError, "IPL_SEL"):
                    build_g5(ORIGINAL, self.out / "bad", bad, "debug", "bad")

    def test_release_mode_keeps_loader_labels(self):
        # Major review fix: the loader/proto/link/glue objects always carry
        # -g so `reset`/`irq_stub`/etc. survive in the -Ln file in release
        # mode too (ROM bytes unchanged, only labels). Without this the
        # release build raises missing-symbol errors.
        from build_ipl_loader_g5 import build_ipl_loader_g5_rom as build_g5  # noqa: E402
        rom, syms = build_g5(ORIGINAL, self.out / "g5rel", SEL, "release", "t800rel")
        data = rom.read_bytes()
        self.assertEqual(len(data), IMAGE_BYTES)
        for name in ("reset", "irq_stub", "cd_halt_fail",
                     "cd_unexpected_interrupt", "api_unimplemented",
                     "cd_base_proto_entry", "cd_read_link_entry",
                     "experimental_slot_33"):
            self.assertIn(name, syms, f"release symbols missing {name}")
        # Release image still wires the three windows (no silent no-op).
        self.assertEqual(data[3 * 0x03], 0x4C)
        self.assertEqual(data[3 * 0x33], 0x4C)

    def test_public_defines_forms_classified(self):
        # `-D IPL_PUBLIC=1` still selects PUBLIC behavior in ca65, so the
        # whitelist normalizes it to the canonical PUBLIC argv; the manifest
        # classifies exactly the normalized argv (MEDIUM-1: no substring
        # guessing, so ["-I", "IPL_PUBLIC"] can never read as PUBLIC).
        from build_ipl_loader_g5 import _normalize_defines  # noqa: E402
        self.assertEqual(_normalize_defines(None), (["-D", "IPL_PUBLIC"], True))
        self.assertEqual(_normalize_defines([]), ([], False))
        self.assertEqual(_normalize_defines(["-D", "IPL_PUBLIC"]),
                         (["-D", "IPL_PUBLIC"], True))
        self.assertEqual(_normalize_defines(["-D", "IPL_PUBLIC=1"]),
                         (["-D", "IPL_PUBLIC"], True))
        self.assertEqual(_normalize_defines(("-D", "IPL_PUBLIC")),
                         (["-D", "IPL_PUBLIC"], True))
        for bad in (["-I", "IPL_PUBLIC"], ["-D", "IPL_PUBLIC", "-l", "/tmp/x.lst"],
                    ["-o", "/tmp/evil.o"], ["--create-dep", "/tmp/x.d"],
                    ["-I", "/tmp/inc"], ["-D", "IPL_SEL=1234"],
                    ["-D", "EXP_SELECTED_TRACK=02"], ["-D", "FOO"],
                    ["-D"], "IPL_PUBLIC", 0, True, [b"-D"], [["-D"]]):
            with self.subTest(defines=repr(bad)):
                with self.assertRaises(ValueError):
                    _normalize_defines(bad)

    def test_defines_injection_refused_before_any_write(self):
        # MAJOR-1: extra ca65 options must never reach the assembler. Each
        # refused input leaves no output directory and no sentinel behind.
        # Everything lives in disposable temp dirs (never the real tree).
        from build_ipl_loader_g5 import build_ipl_loader_g5_rom as build_g5  # noqa: E402
        import shutil as _shutil
        bad_list = [["-D", "IPL_PUBLIC", "-l", "/tmp/x.lst"],
                    ["-o", "/tmp/evil.o"],
                    ["--create-dep", "/tmp/x.d"],
                    ["-I", "IPL_PUBLIC"],
                    ["-I", "/tmp/inc"],
                    ["-D", "IPL_SEL=1234"],
                    ["-D", "EXP_SELECTED_TRACK=02"],
                    ["-D", "EXP_SELECTED_LBA_LO=09"],
                    ["-D", "FOO"],
                    ["-D", "IPL_PUBLIC", "-D", "IPL_PUBLIC"]]
        for i, bad in enumerate(bad_list):
            with self.subTest(defines=repr(bad)):
                scratch = Path(tempfile.mkdtemp(prefix="pce-800-defrej-"))
                self.addCleanup(_shutil.rmtree, str(scratch), ignore_errors=True)
                out = scratch / "out"
                sentinel = scratch / "sentinel.bin"
                sentinel.write_bytes(b"SENTINEL-800-defines")
                with self.assertRaises(ValueError):
                    build_g5(ORIGINAL, out, SEL, "debug", f"defrej{i:02d}", bad)
                self.assertFalse(out.exists(),
                                 f"refused defines {bad!r} must not create output")
                self.assertEqual(sentinel.read_bytes(), b"SENTINEL-800-defines")

    def test_normalized_public_rom_bytes_identical_and_manifest_public(self):
        # The value form must assemble exactly the canonical PUBLIC image
        # and classify as PUBLIC (MEDIUM-1: manifest matches the real build).
        from build_ipl_loader_g5 import build_ipl_loader_g5_rom as build_g5  # noqa: E402
        out1 = self.out / "norm-a"
        out2 = self.out / "norm-b"
        rom1, _ = build_g5(ORIGINAL, out1, SEL, "debug", "normpub",
                           ["-D", "IPL_PUBLIC"])
        rom2, _ = build_g5(ORIGINAL, out2, SEL, "debug", "normpub",
                           ["-D", "IPL_PUBLIC=1"])
        self.assertEqual(rom1.read_bytes(), rom2.read_bytes())
        for out in (out1, out2):
            manifest = json.loads((out / "manifest-normpub-g5.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["ipl_format"], "public")
            self.assertIn("PUBLIC-IPL-FORMAT", manifest["status"])
            self.assertEqual(manifest["defines"], ["-D", "IPL_PUBLIC"])

    def test_dev_build_manifest_matches_real_build(self):
        # defines=[] keeps the existing DEV contract and classifies as DEV.
        from build_ipl_loader_g5 import build_ipl_loader_g5_rom as build_g5  # noqa: E402
        out = self.out / "norm-dev"
        rom, _ = build_g5(ORIGINAL, out, SEL, "debug", "normdev", [])
        self.assertEqual(len(rom.read_bytes()), IMAGE_BYTES)
        manifest = json.loads((out / "manifest-normdev-g5.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["ipl_format"], "dev")
        self.assertIn("DEV-IPL-FORMAT", manifest["status"])
        self.assertEqual(manifest["defines"], [])

    def test_rejects_tampered_base(self):
        from build_ipl_loader_g5 import build_ipl_loader_g5_rom as build_g5  # noqa: E402
        tamper_dir = self.out / "tampered"
        tamper_dir.mkdir(exist_ok=True)
        bad = tamper_dir / ORIGINAL.name
        raw = bytearray(self.normal)
        raw[0x009] ^= 0xFF
        bad.write_bytes(bytes(raw))
        (tamper_dir / "manifest.json").write_text(
            (self.out / "base" / "manifest.json").read_text(encoding="utf-8")
            if (self.out / "base" / "manifest.json").exists()
            else json.dumps({"rom_sha256": hashlib.sha256(self.normal).hexdigest()}))
        with self.assertRaises(ValueError):
            build_g5(bad, self.out / "bad2", SEL, "debug", "bad2")


@requires_cc65
class IplLoaderG52BaseWhitelistTest(unittest.TestCase):
    """R2-03: 2base builder whitelist boundary regression coverage."""

    @classmethod
    def setUpClass(cls):
        if not ORIGINAL.is_file():
            raise unittest.SkipTest("needs make dev-rom output (CI build step)")
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-800-2bwl-")
        cls.out = Path(cls._tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_normalize_defines_2base_contract(self):
        from build_ipl_loader_g5_2base import _normalize_defines  # noqa: E402
        # Existing PUBLIC canonical forms
        self.assertEqual(_normalize_defines(None), (["-D", "IPL_PUBLIC"], True))
        self.assertEqual(_normalize_defines([]), ([], False))
        self.assertEqual(_normalize_defines(["-D", "IPL_PUBLIC"]),
                         (["-D", "IPL_PUBLIC"], True))
        self.assertEqual(_normalize_defines(["-D", "IPL_PUBLIC=1"]),
                         (["-D", "IPL_PUBLIC"], True))
        self.assertEqual(_normalize_defines(("-D", "IPL_PUBLIC")),
                         (["-D", "IPL_PUBLIC"], True))
        # Allowed DEV-only test-only L5_SNAPSHOT
        self.assertEqual(_normalize_defines(["-D", "IPL_L5_SNAPSHOT"]),
                         (["-D", "IPL_L5_SNAPSHOT"], False))
        # Rejected: PUBLIC+L5_SNAPSHOT (R2-03 restrict to DEV)
        with self.assertRaises(ValueError):
            _normalize_defines(["-D", "IPL_PUBLIC", "-D", "IPL_L5_SNAPSHOT"])
        with self.assertRaises(ValueError):
            _normalize_defines(["-D", "IPL_PUBLIC=1", "-D", "IPL_L5_SNAPSHOT"])
        # Rejected: direct C4 injection, duplicates, reorder, unknown, injection
        for bad in (
            ["-D", "IPL_C4_MARKER_INVALIDATE"],
            ["-D", "IPL_PUBLIC", "-D", "IPL_C4_MARKER_INVALIDATE"],
            ["-D", "IPL_L5_SNAPSHOT", "-D", "IPL_L5_SNAPSHOT"],
            ["-D", "IPL_PUBLIC", "-D", "IPL_PUBLIC"],
            ["-D", "IPL_L5_SNAPSHOT", "-D", "IPL_PUBLIC"],
            ["-D", "IPL_PUBLIC", "-D", "IPL_L5_SNAPSHOT", "-D", "IPL_L5_SNAPSHOT"],
            ["-D", "UNKNOWN"], ["-I", "IPL_PUBLIC"],
            ["-D", "IPL_PUBLIC", "-l", "/tmp/x.lst"],
            ["-o", "/tmp/evil.o"], ["--create-dep", "/tmp/x.d"],
            ["-D", "IPL_SEL=1234"], ["-D", "EXP_SELECTED_TRACK=02"],
            "IPL_PUBLIC", 0, True, [b"-D"], [["-D"]],
        ):
            with self.subTest(defines=repr(bad)):
                with self.assertRaises(ValueError):
                    _normalize_defines(bad)

    def test_2base_rejected_defines_no_output_writes(self):
        import shutil as _shutil
        from build_ipl_loader_g5_2base import build_ipl_loader_g5_rom as build_g5  # noqa: E402
        bad_list = [
            ["-D", "IPL_C4_MARKER_INVALIDATE"],
            ["-D", "IPL_PUBLIC", "-D", "IPL_C4_MARKER_INVALIDATE"],
            ["-D", "IPL_PUBLIC", "-D", "IPL_L5_SNAPSHOT"],
            ["-D", "IPL_L5_SNAPSHOT", "-D", "IPL_L5_SNAPSHOT"],
            ["-D", "UNKNOWN"],
            ["-D", "IPL_PUBLIC", "-l", "/tmp/x.lst"],
            ["-o", "/tmp/evil.o"],
        ]
        for i, bad in enumerate(bad_list):
            with self.subTest(defines=repr(bad)):
                scratch = Path(tempfile.mkdtemp(prefix="pce-800-2bdef-"))
                self.addCleanup(_shutil.rmtree, str(scratch), ignore_errors=True)
                out = scratch / "out"
                sentinel = scratch / "sentinel.bin"
                sentinel.write_bytes(b"SENTINEL-800-2bdefines")
                with self.assertRaises(ValueError):
                    build_g5(ORIGINAL, out, SEL, "debug", f"bad2b{i:02d}", bad)
                self.assertFalse(out.exists(), f"refused {bad!r} must not create output")
                self.assertEqual(sentinel.read_bytes(), b"SENTINEL-800-2bdefines")
        # Bad c4_marker_invalidate must also refuse before output.
        scratch = Path(tempfile.mkdtemp(prefix="pce-800-2bc4-"))
        self.addCleanup(_shutil.rmtree, str(scratch), ignore_errors=True)
        out = scratch / "out"
        with self.assertRaises(ValueError):
            build_g5(ORIGINAL, out, SEL, "debug", "badc4", ["-D", "IPL_PUBLIC"],
                     c4_marker_invalidate="bogus")
        self.assertFalse(out.exists())

    def test_2base_manifest_defines_and_c4_consistency(self):
        from build_ipl_loader_g5_2base import build_ipl_loader_g5_rom as build_g5  # noqa: E402
        # default off
        out1 = self.out / "2bdef"
        build_g5(ORIGINAL, out1, SEL, "debug", "2bdef", ["-D", "IPL_PUBLIC"],
                 track=1, private_input=False, cd_2b="experimental")
        m1 = json.loads((out1 / "manifest-2bdef-g5.json").read_text())
        self.assertEqual(m1["defines"], ["-D", "IPL_PUBLIC"])
        self.assertEqual(m1["c4_marker_invalidate"], "off")
        self.assertNotIn("IPL_C4_MARKER_INVALIDATE", str(m1.get("loader_defines")))
        self.assertEqual(m1["release_eligible"], False)
        # explicit on
        out2 = self.out / "2bc4on"
        build_g5(ORIGINAL, out2, SEL, "debug", "2bc4on", ["-D", "IPL_PUBLIC"],
                 track=1, private_input=False, cd_2b="experimental",
                 c4_marker_invalidate="experimental")
        m2 = json.loads((out2 / "manifest-2bc4on-g5.json").read_text())
        self.assertEqual(m2["defines"], ["-D", "IPL_PUBLIC"])
        self.assertEqual(m2["c4_marker_invalidate"], "experimental")
        self.assertIn("IPL_C4_MARKER_INVALIDATE", str(m2.get("loader_defines")))
        self.assertEqual(m2["release_eligible"], False)
        # mismatched effective defines rejected by manifest builder
        from build_ipl_loader_g5_2base import g5_manifest  # noqa: E402
        with self.assertRaises(ValueError):
            g5_manifest(SEL, 1, "debug", "v", ["-D", "IPL_PUBLIC"], b"\x00" * 0x40000,
                        {}, {}, "rom.pce", c4_marker_invalidate="off",
                        loader_defines=["-D", "IPL_PUBLIC", "-D", "IPL_C4_MARKER_INVALIDATE"])


class IplLoaderG5ManifestFlagValidationTest(unittest.TestCase):
    """R11 follow-up: g5_manifest validates experimental flag values itself.

    build_ipl_loader_g5_rom pre-checks these values, but g5_manifest is also
    called directly by tests/tools; an invalid value there must fail closed
    instead of being recorded verbatim in the manifest.
    """

    def test_g5_manifest_rejects_unknown_experimental_flags(self):
        from build_ipl_loader_g5_2base import g5_manifest
        for flag_kwargs in ({"c4_marker_invalidate": "bogus"},
                            {"crshadow_reseed": "bogus"}):
            with self.subTest(flag_kwargs=flag_kwargs):
                with self.assertRaises(ValueError):
                    g5_manifest(SEL, 1, "debug", "v", ["-D", "IPL_PUBLIC"],
                                b"\x00" * 0x40000, {}, {}, "rom.pce", **flag_kwargs)


@requires_cc65
class IplLoaderG5OutputSafetyTest(unittest.TestCase):
    """R1-R3 + MEDIUM variant: output-symlink / leaf-symlink / normal-dir / variant guards.

    Follow-up to Issue #800 (PR #801 review): mirrors the PR #799 output-safety
    policy (lstat without following, refuse before any write, realpath
    same-directory, no ancestor checks, documented TOCTOU limit). Every test
    uses an isolated fake normal DEV ROM in a temp dir; the real build tree
    and ./rom are never touched (commercial media: NOT_RUN, no probing).
    """

    VARIANT = "t800"

    @classmethod
    def setUpClass(cls):
        from build_ipl_loader_g5 import build_ipl_loader_g5_rom  # noqa: E402
        # staticmethod: a plain function stored as a class attribute would
        # become a bound method via self.build (shifting every argument).
        cls.build = staticmethod(build_ipl_loader_g5_rom)
        tmp = tempfile.TemporaryDirectory(prefix="pce-800-g5safe-")
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name)
        cls.fake_normal_dir = cls.work / "fakenormal"
        cls.fake_base = build(cls.fake_normal_dir, root=ROOT)
        cls.fake_normal = cls.fake_base.read_bytes()

    def _sentinel_dir(self, name):
        ext = self.work / name
        ext.mkdir(exist_ok=True)
        sentinel = ext / "sentinel.bin"
        sentinel.write_bytes(b"SENTINEL-800:" + name.encode() + b":" + b"x" * 64)
        return ext, sentinel

    def _assert_untouched(self, ext, sentinel):
        self.assertTrue(sentinel.is_file())
        self.assertEqual(sentinel.read_bytes(),
                         b"SENTINEL-800:" + ext.name.encode() + b":" + b"x" * 64)

    def test_output_symlink_refused(self):
        ext, sentinel = self._sentinel_dir("ext-out")
        before_children = sorted(p.name for p in ext.iterdir())
        link = self.work / "outlink"
        link.symlink_to(ext, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.build(self.fake_base, link, SEL, "debug", self.VARIANT)
        self._assert_untouched(ext, sentinel)
        self.assertEqual(sorted(p.name for p in ext.iterdir()), before_children)

    def test_output_dangling_symlink_refused(self):
        ext, sentinel = self._sentinel_dir("ext-dangle")
        before_children = sorted(p.name for p in ext.iterdir())
        link = self.work / "outdangle"
        link.symlink_to(ext / "missing-target", target_is_directory=True)
        self.assertFalse(link.exists())
        self.assertTrue(os.path.lexists(link))
        with self.assertRaises(ValueError):
            self.build(self.fake_base, link, SEL, "debug", self.VARIANT)
        self._assert_untouched(ext, sentinel)
        self.assertEqual(sorted(p.name for p in ext.iterdir()), before_children)

    def test_output_plain_file_refused(self):
        blocker = self.work / "planfile"
        blocker.write_bytes(b"BLOCKER")
        with self.assertRaises((ValueError, OSError)):
            self.build(self.fake_base, blocker, SEL, "debug", self.VARIANT)
        self.assertEqual(blocker.read_bytes(), b"BLOCKER")

    def test_pce_leaf_symlink_refused(self):
        ext, sentinel = self._sentinel_dir("ext-pce")
        out = self.work / "leaf-pce"
        out.mkdir()
        (out / f"dev-ipl-loader-g5-not-compatible-{self.VARIANT}.pce").symlink_to(sentinel)
        with self.assertRaises(ValueError):
            self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
        self._assert_untouched(ext, sentinel)

    def test_manifest_and_trace_leaf_symlinks_refused(self):
        for leaf in (f"manifest-{self.VARIANT}-g5.json",
                     f"trace-labels-{self.VARIANT}-g5.txt"):
            with self.subTest(leaf=leaf):
                ext, sentinel = self._sentinel_dir(f"ext-{leaf[:12]}")
                out = self.work / f"leaf-{leaf[:12]}"
                out.mkdir()
                (out / leaf).symlink_to(sentinel)
                with self.assertRaises(ValueError):
                    self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
                self._assert_untouched(ext, sentinel)

    def test_intermediate_leaf_symlinks_refused(self):
        leaves = (f"ipl_loader_{self.VARIANT}.o",
                  f"bank0-{self.VARIANT}-g5.bin",
                  f"ipl-loader-g5-{self.VARIANT}.lbl",
                  f"cd_base_proto_{self.VARIANT}.o",
                  "api_table.s",
                  "api_table.o")
        for i, leaf in enumerate(leaves):
            with self.subTest(leaf=leaf):
                ext, sentinel = self._sentinel_dir(f"ext-leafi-{i:02d}")
                out = self.work / f"leaf-i-{i:02d}"
                out.mkdir()
                (out / leaf).symlink_to(sentinel)
                with self.assertRaises(ValueError):
                    self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
                self._assert_untouched(ext, sentinel)

    def _snapshot_dir_files(self, directory):
        return {p.name: p.read_bytes() for p in sorted(directory.iterdir())
                if p.is_file()}

    def test_normal_dev_dir_output_refused(self):
        before = self._snapshot_dir_files(self.fake_normal_dir)
        self.assertIn(self.fake_base.name, before)
        with self.assertRaises(ValueError):
            self.build(self.fake_base, self.fake_normal_dir, SEL, "debug", self.VARIANT)
        self.assertEqual(self._snapshot_dir_files(self.fake_normal_dir), before)

    def test_normal_dev_dir_spellings_refused(self):
        before = self._snapshot_dir_files(self.fake_normal_dir)
        spellings = [
            self.fake_normal_dir / "." / ".." / self.fake_normal_dir.name,
            self.fake_normal_dir / "sub" / "..",
        ]
        alias = self.work / "normalias"
        alias.symlink_to(self.fake_normal_dir, target_is_directory=True)
        spellings.append(alias)
        for spelling in spellings:
            with self.subTest(spelling=str(spelling)):
                with self.assertRaises(ValueError):
                    self.build(self.fake_base, spelling, SEL, "debug", self.VARIANT)
        self.assertEqual(self._snapshot_dir_files(self.fake_normal_dir), before)
        self.assertTrue(alias.is_symlink())

    def _mock_canonical_dir(self, name):
        # Isolated stand-in for ROOT/build/<mode>/bios-dev. The real tree is
        # never touched: only the lookup is mocked, never the filesystem.
        canon = self.work / name / "build" / "debug" / "bios-dev"
        canon.mkdir(parents=True)
        (canon / "sentinel.txt").write_bytes(b"CANONICAL-SENTINEL")
        return canon

    def test_canonical_dev_dir_output_refused(self):
        # MAJOR-1: a temp copy used as input must not re-open the canonical
        # normal DEV tree. Mock only the canonical-dir lookup.
        from unittest import mock
        canon = self._mock_canonical_dir("canon")
        before = self._snapshot_dir_files(canon)
        with mock.patch("build_ipl_loader_g5._canonical_dev_dir",
                         return_value=canon, create=True):
            with self.assertRaises(ValueError):
                self.build(self.fake_base, canon, SEL, "debug", self.VARIANT)
        self.assertEqual(self._snapshot_dir_files(canon), before)
        self.assertEqual((canon / "sentinel.txt").read_bytes(), b"CANONICAL-SENTINEL")

    def test_canonical_dev_dir_spellings_refused(self):
        # MAJOR-1 spellings: relative path, ".", ".." and symlink alias
        # of the canonical dir are refused without creating anything.
        from unittest import mock
        canon = self._mock_canonical_dir("canonspell")
        before = self._snapshot_dir_files(canon)
        rel = Path(os.path.relpath(str(canon), str(Path.cwd())))
        spellings = [
            rel,
            canon / "." / ".." / canon.name,
            canon / "sub" / "..",
        ]
        alias = self.work / "canonalias"
        alias.symlink_to(canon, target_is_directory=True)
        spellings.append(alias)
        with mock.patch("build_ipl_loader_g5._canonical_dev_dir",
                         return_value=canon, create=True):
            for spelling in spellings:
                with self.subTest(spelling=str(spelling)):
                    with self.assertRaises(ValueError):
                        self.build(self.fake_base, spelling, SEL, "debug", self.VARIANT)
        self.assertEqual(self._snapshot_dir_files(canon), before)
        self.assertEqual((canon / "sentinel.txt").read_bytes(), b"CANONICAL-SENTINEL")
        self.assertTrue(alias.is_symlink())

    def test_foreign_part_like_files_preserved(self):
        # MEDIUM-2: only this run's own temp files may be cleaned. A foreign
        # file (or link) that merely matches the part pattern must survive
        # a successful build byte-identical.
        out = self.work / "foreign-part"
        out.mkdir()
        foreign = out / f"dev-ipl-loader-g5-not-compatible-{self.VARIANT}.pce.part-foreign.tmp"
        foreign.write_bytes(b"FOREIGN-NOT-OURS")
        ext, sentinel = self._sentinel_dir("ext-partlink")
        link = out / f"manifest-{self.VARIANT}-g5.json.part-link.tmp"
        link.symlink_to(sentinel)
        rom, _ = self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
        self.assertTrue(rom.is_file())
        self.assertEqual(foreign.read_bytes(), b"FOREIGN-NOT-OURS")
        self.assertTrue(link.is_symlink())
        self._assert_untouched(ext, sentinel)

    def test_unsafe_variants_refused_before_any_write(self):
        bad = ["../outside", "a/b", "a\\b", "/tmp/outside.pce",
               "C:\\outside", "C:/outside", "\\\\server\\share",
               "", ".", "..", "bad\x00name", "manifest.json",
               "trace-labels.txt", "x" * 65, "a b", ".hidden"]
        for i, variant in enumerate(bad):
            with self.subTest(variant=repr(variant)):
                out = self.work / f"variant-{i:02d}"
                with self.assertRaises(ValueError):
                    self.build(self.fake_base, out, SEL, "debug", variant)
                self.assertFalse(out.exists(),
                                 f"refused variant {variant!r} must not create output")

    def test_safe_variants_still_usable(self):
        for variant in ("main", "t800", "t800rel"):
            with self.subTest(variant=variant):
                out = self.work / f"ok-{variant}"
                rom, _syms = self.build(self.fake_base, out, SEL, "debug", variant)
                self.assertTrue(rom.is_file())
                self.assertEqual(len(rom.read_bytes()), IMAGE_BYTES)

    def test_rebuild_in_place_is_stable(self):
        out = self.work / "stable"
        rom1, _ = self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
        sha1 = hashlib.sha256(rom1.read_bytes()).hexdigest()
        rom2, _ = self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
        self.assertEqual(rom2.read_bytes(), rom1.read_bytes())
        self.assertEqual(hashlib.sha256(rom2.read_bytes()).hexdigest(), sha1)

    def test_failed_verification_leaves_no_rom(self):
        # MEDIUM-2/MEDIUM-1: the final image is verified in memory before any
        # disk write. Corrupt the RESET symbol (a check that runs AFTER the
        # ROM write in the old implementation) and prove that no .pce,
        # manifest or trace labels are published (RED on code that writes
        # the ROM first and verifies afterwards).
        from unittest import mock
        from build_dev_ipl_loader_bios import parse_labels as real_parse  # noqa: E402

        def bad_parse(labels_path, names):
            syms = dict(real_parse(labels_path, names))
            syms["reset"] = 0xE000
            return syms

        out = self.work / "romfail-fresh"
        with mock.patch("build_ipl_loader_g5.parse_labels", side_effect=bad_parse):
            with self.assertRaises(ValueError):
                self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
        for leaf in (f"dev-ipl-loader-g5-not-compatible-{self.VARIANT}.pce",
                     f"manifest-{self.VARIANT}-g5.json",
                     f"trace-labels-{self.VARIANT}-g5.txt"):
            self.assertFalse((out / leaf).exists(),
                             f"{leaf} must not be published when verification fails")
        self.assertEqual(self._part_files(out), [])

    def test_failed_verification_preserves_existing_rom(self):
        # MEDIUM-2 (+MEDIUM-1 injection): a failed rebuild must not destroy
        # the previous good ROM/manifest/trace labels. The corrupted RESET
        # symbol fails the vector/RESET contract check -- after the ROM
        # write in the old implementation, before any write in the new one.
        from unittest import mock
        from build_dev_ipl_loader_bios import parse_labels as real_parse  # noqa: E402

        def bad_parse(labels_path, names):
            syms = dict(real_parse(labels_path, names))
            syms["reset"] = 0xE000
            return syms

        out = self.work / "romfail-keep"
        rom1, _ = self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
        self.assertTrue(rom1.is_file())
        finals = self._final_names()
        before = {name: (out / name).read_bytes() for name in finals}
        with mock.patch("build_ipl_loader_g5.parse_labels", side_effect=bad_parse):
            with self.assertRaises(ValueError):
                self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
        for name in finals:
            self.assertEqual((out / name).read_bytes(), before[name],
                             f"{name} must survive a failed rebuild")
        self.assertEqual(self._part_files(out), [])

    def _final_names(self):
        return (f"dev-ipl-loader-g5-not-compatible-{self.VARIANT}.pce",
                f"manifest-{self.VARIANT}-g5.json",
                f"trace-labels-{self.VARIANT}-g5.txt")

    def _part_files(self, out):
        return sorted(p.name for p in out.iterdir()
                      if ".part-" in p.name and p.name.endswith(".tmp"))

    def test_final_publish_atomic_on_replace_failure(self):
        # A mid-publish failure (os.replace raising, e.g. ENOSPC/permission)
        # must leave the previous finals intact and no temp files behind.
        from unittest import mock
        out = self.work / "atomic-keep"
        rom1, _ = self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
        self.assertTrue(rom1.is_file())
        finals = self._final_names()
        before = {name: (out / name).read_bytes() for name in finals}
        with mock.patch.object(os, "replace", side_effect=OSError("ENOSPC")):
            with self.assertRaises(OSError):
                self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
        for name in finals:
            self.assertEqual((out / name).read_bytes(), before[name],
                             f"{name} must survive a failed publish")
        self.assertEqual(self._part_files(out), [])

    def test_final_publish_atomic_on_fresh_dir_replace_failure(self):
        # Same as above but with no previous files: nothing is published.
        from unittest import mock
        out = self.work / "atomic-fresh"
        with mock.patch.object(os, "replace", side_effect=OSError("ENOSPC")):
            with self.assertRaises(OSError):
                self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
        for name in self._final_names():
            self.assertFalse((out / name).exists(),
                             f"{name} must not be published when replace fails")
        self.assertEqual(self._part_files(out), [])

    def test_tmp_cleaned_on_write_failure(self):
        # A failure during the temp-file write (fsync raising) must unlink
        # the partial temp file and preserve the previous finals.
        from unittest import mock
        out = self.work / "atomic-write-fail"
        rom1, _ = self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
        self.assertTrue(rom1.is_file())
        finals = self._final_names()
        before = {name: (out / name).read_bytes() for name in finals}
        with mock.patch.object(os, "fsync", side_effect=OSError("EIO")):
            with self.assertRaises(OSError):
                self.build(self.fake_base, out, SEL, "debug", self.VARIANT)
        for name in finals:
            self.assertEqual((out / name).read_bytes(), before[name],
                             f"{name} must survive a failed temp write")
        self.assertEqual(self._part_files(out), [])


if __name__ == "__main__":
    unittest.main()
