"""Host tests for resolve_plp_rts() in tests/integration/geargrafx_dev_mul16u.py.

Pure-python (no cc65, no emulator, no ./rom): every layout is a synthetic ROM blob plus a
dev.map text in the real ld65 format, except ResolverRealMapTests which links the real DEV ROM
(cc65-gated) and checks the resolver against the real linked map.

What is pinned: the resolver bounds the slot $41 module from the linked dev.map Modules list
(exact local end) and branches on the exact end bytes -- inline pla,pla,ply,plp,rts (plain
layout) versus a terminal JMP abs (shared-epilogue diet layout). No blind byte scan runs, so an
interior PLP; RTS decoy, or bytes past the module end, can never satisfy it. A terminal JMP is
followed only when its target equals the mul16s_epilogue export, holds the same five tail bytes
inside the OVERRIDES segment and the slot $4F module; every other shape fails closed, so the
PLP-as-PLA mutant always patches the executed PLP.

RED fixtures (each must raise ValueError): a decoy PLP/RTS pair inside the body (both layouts),
a JMP to the wrong target (with and without decoy tail bytes there), a JMP past the map/ROM, a
missing slot_41 map entry, a missing mul16s_epilogue export, a missing OVERRIDES segment, a body
ending that is neither the tail nor a JMP, and a body address that disagrees with the export.
"""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import requires_cc65  # noqa: E402

TAIL = bytes((0x68, 0x68, 0x7A, 0x28, 0x60))  # pla, pla, ply, plp, rts (must match the probe module)


def _load_probe_mod():
    path = ROOT / "tests" / "integration" / "geargrafx_dev_mul16u.py"
    spec = importlib.util.spec_from_file_location("resolve_plp_rts_probe_mod", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


MOD = _load_probe_mod()


def make_map(*, size41, size4f=0x8A, body_cpu=0xE000, body4f_cpu=0xE050, epilogue_cpu=None,
             with_segments=True, with_epilogue_export=True, with_slot41=True, with_slot4f=True):
    """A dev.map text in the real ld65 layout (Modules / Segment / Exports sections)."""
    lines = ["Modules list:", "-------------"]
    if with_slot41:
        lines += [f"slot_41.o:",
                  f"    OVERRIDES         Offs={(body_cpu - 0xE000):06X}  Size={size41:06X}  Align=00001  Fill=0000"]
    if with_slot4f:
        lines += [f"slot_4F.o:",
                  f"    OVERRIDES         Offs={(body4f_cpu - 0xE000):06X}  Size={size4f:06X}  Align=00001  Fill=0000"]
    lines += ["", ""]
    if with_segments:
        start, end = 0xE000, max(body_cpu + size41, body4f_cpu + size4f) - 1
        lines += ["Segment list:",
                  "-------------",
                  "Name                   Start     End    Size  Align",
                  "----------------------------------------------------",
                  f"OVERRIDES             {start:06X}  {end:06X}  {end - start + 1:06X}  00001",
                  "", ""]
    lines += ["Exports list by name:",
              "---------------------",
              f"api_slot_41               {body_cpu:06X} RLA    api_slot_4F               {body4f_cpu:06X} RLA    "]
    if with_epilogue_export and epilogue_cpu is not None:
        lines[-1] += f"mul16s_epilogue           {epilogue_cpu:06X} RLA    "
    return "\n".join(lines) + "\n"


def plain_blob(size=0x4F, decoys=()):
    """A plain-layout slot $41 body: PHP; CLD, filler, inline tail. `decoys` plants raw 28 60 pairs."""
    blob = bytearray(b"\x08\xD8" + b"\xEA" * (size - 2 - len(TAIL))) + bytearray(TAIL)
    assert len(blob) == size
    for at in decoys:
        blob[at:at + 2] = b"\x28\x60"
    return bytes(blob)


def shared_layout(*, body_size=0x4D, tail_off=0x50, decoys=(), body_cpu=0xE000, corrupt_tail=None):
    """A diet-layout image: slot $41 body ending in JMP abs, sibling tail TAIL at `tail_off`.

    Returns (data, code_at, map_text). `decoys` plants raw 28 60 pairs inside the body;
    `corrupt_tail` replaces the tail bytes (e.g. an already-mutated tail).
    """
    epilogue_cpu = 0xE000 + tail_off
    body = bytearray(b"\x08\xD8" + b"\xEA" * (body_size - 5)) + bytearray((0x4C, epilogue_cpu & 0xFF,
                                                                          epilogue_cpu >> 8))
    assert len(body) == body_size
    for at in decoys:
        body[at:at + 2] = b"\x28\x60"
    tail = bytes(corrupt_tail) if corrupt_tail is not None else TAIL
    total = tail_off + len(TAIL)
    data = bytearray(b"\xFF" * total)
    data[0:body_size] = body
    data[tail_off:tail_off + len(tail)] = tail
    map_text = make_map(size41=body_size, body_cpu=body_cpu, body4f_cpu=0xE000 + tail_off - 5,
                        epilogue_cpu=epilogue_cpu)
    return bytes(data), 0, map_text


class ResolverSyntheticTests(unittest.TestCase):
    def test_plain_layout_resolves_inline_plp(self):
        blob = plain_blob()
        got = MOD.resolve_plp_rts(blob, 0, make_map(size41=len(blob), with_epilogue_export=False,
                                                    epilogue_cpu=None))
        self.assertEqual(got, len(blob) - 2)
        self.assertEqual(blob[got:got + 2], b"\x28\x60")

    def test_plain_layout_ignores_interior_decoys(self):
        # A blind code_at..code_at+120 scan would stop at the first decoy (offset 10); the exact
        # local end still resolves the inline PLP.
        blob = plain_blob(decoys=(10, 30))
        got = MOD.resolve_plp_rts(blob, 0, make_map(size41=len(blob), with_epilogue_export=False,
                                                    epilogue_cpu=None))
        self.assertEqual(got, len(blob) - 2)

    def test_shared_layout_follows_jmp_past_body_decoy(self):
        # Diet shape (body 0x4F - 2, terminal JMP): the interior decoy must not satisfy the resolver.
        data, code_at, map_text = shared_layout(decoys=(10,))
        got = MOD.resolve_plp_rts(data, code_at, map_text)
        self.assertEqual(got, 0x50 + 3)
        self.assertEqual(data[got:got + 2], b"\x28\x60")

    def test_shared_layout_rejects_wrong_jmp_target(self):
        data, code_at, map_text = shared_layout()
        wrong = bytearray(data)
        wrong[len(wrong) - 2] ^= 0x01  # retarget the terminal JMP one byte off the shared tail
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(bytes(wrong), code_at, map_text)

    def test_shared_layout_rejects_decoy_tail_bytes(self):
        # Even a byte-identical tail copy under the JMP is refused: the target must equal the export.
        size, real_off, decoy_off = 0x4D, 0x60, 0x80
        decoy_cpu = 0xE000 + decoy_off
        body = b"\x08\xD8" + b"\xEA" * (size - 5) + bytes((0x4C, decoy_cpu & 0xFF, decoy_cpu >> 8))
        data = bytearray(b"\xFF" * (decoy_off + len(TAIL)))
        data[0:size] = body
        data[real_off:real_off + len(TAIL)] = TAIL  # the real shared tail (the export points here)
        data[decoy_off:decoy_off + len(TAIL)] = TAIL  # decoy copy under the JMP
        map_text = make_map(size41=size, body4f_cpu=0xE05B, epilogue_cpu=0xE000 + real_off)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(bytes(data), 0, map_text)

    def test_shared_layout_rejects_mutated_tail_landing(self):
        # The JMP equals the export but the shared PLP is already PLA: fail closed, no address.
        data, code_at, map_text = shared_layout(corrupt_tail=bytes((0x68, 0x68, 0x7A, 0x68, 0x60)))
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(data, code_at, map_text)

    def test_shared_layout_rejects_out_of_map_target(self):
        # Symbol and JMP agree on $F000 (BOOT), outside the OVERRIDES segment: rejected.
        size = 0x4D
        target = 0xF000
        body = b"\x08\xD8" + b"\xEA" * (size - 5) + bytes((0x4C, target & 0xFF, target >> 8))
        data = body + b"\xFF" * 0x40
        map_text = make_map(size41=size, epilogue_cpu=target)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(data, 0, map_text)

    def test_shared_layout_rejects_target_past_rom(self):
        # Inside a wide OVERRIDES segment but past the image bytes: rejected, not wrapped.
        size = 0x4D
        target = 0xE0C0
        body = b"\x08\xD8" + b"\xEA" * (size - 5) + bytes((0x4C, target & 0xFF, target >> 8))
        data = body  # image ends right after the body; the tail bytes are absent
        map_text = (make_map(size41=size, epilogue_cpu=target)
                    .replace("00E0D8", "00FFFF").replace("0000D9", "000100"))
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(data, 0, map_text)

    def test_missing_slot41_map_entry_rejected(self):
        blob = plain_blob()
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(blob, 0, make_map(size41=len(blob), with_slot41=False))

    def test_missing_epilogue_export_rejected(self):
        data, code_at, map_text = shared_layout()
        bare = make_map(size41=0x4D, with_epilogue_export=False, epilogue_cpu=None)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(data, code_at, bare)

    def test_missing_overrides_segment_rejected(self):
        data, code_at, map_text = shared_layout()
        bare_lines = [line for line in map_text.splitlines()
                      if "OVERRIDES             00E000" not in line]
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(data, code_at, "\n".join(bare_lines) + "\n")

    def test_neither_tail_nor_jmp_rejected(self):
        blob = bytearray(plain_blob())
        blob[-5:] = b"\xEA" * 5  # same map size, but the end is padding, not an epilogue
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(bytes(blob), 0, make_map(size41=len(blob), with_epilogue_export=False,
                                                          epilogue_cpu=None))

    def test_body_address_mismatch_rejected(self):
        blob = plain_blob()
        drifting = make_map(size41=len(blob), body_cpu=0xE010, with_epilogue_export=False,
                            epilogue_cpu=None)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(blob, 0, drifting)

    def test_shared_target_outside_slot4f_rejected(self):
        # Target equals the export and holds the tail inside OVERRIDES, but outside slot $4F
        # (gap between the slot $41 body end and the slot $4F module start).
        size = 0x4D
        target_off, target = 0x60, 0xE060
        body = b"\x08\xD8" + b"\xEA" * (size - 5) + bytes((0x4C, target & 0xFF, target >> 8))
        data = bytearray(b"\xFF" * (target_off + len(TAIL)))
        data[0:size] = body
        data[target_off:target_off + len(TAIL)] = TAIL
        map_text = make_map(size41=size, body4f_cpu=0xE080, epilogue_cpu=target)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(bytes(data), 0, map_text)

    def test_missing_slot4f_entry_rejected(self):
        data, code_at, map_text = shared_layout()
        bare = make_map(size41=0x4D, with_slot4f=False,
                        epilogue_cpu=0xE055)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(data, code_at, bare)


@requires_cc65
class ResolverRealMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import tempfile

        from build_rom import build, verify_dev_rom  # noqa: E402
        cls.tmp = tempfile.TemporaryDirectory()
        out = Path(cls.tmp.name) / "real"
        cls.data = build(out, root=ROOT).read_bytes()
        verify_dev_rom(cls.data, root=ROOT)
        cls.map_text = (out / "dev.map").read_text()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        super().tearDownClass()

    def test_real_plain_layout_resolves_exact_end(self):
        # Layout-aware, two directions (same test: the suite stays at 17).
        # (1) A synthetic plain-layout module/blob (in-memory, same style as
        #     the synthetic tests above) resolves the inline PLP at the exact
        #     module end. (2) The real linked ROM resolves the executed PLP
        #     for THIS tree's layout: the inline PLP on a plain tree, the
        #     shared-tail PLP on a diet tree (slot $41 ends with JMP to
        #     mul16s_epilogue, as the w14g shared-tail test pins). Both are
        #     the PLP the PLP-as-PLA mutant must patch; the resolver is
        #     unchanged (this test's old form assumed a plain real ROM).
        blob = plain_blob()
        got_plain = MOD.resolve_plp_rts(
            blob, 0, make_map(size41=len(blob), with_epilogue_export=False,
                              epilogue_cpu=None))
        self.assertEqual(got_plain, len(blob) - 2)
        self.assertEqual(blob[got_plain:got_plain + 2], b"\x28\x60")

        data = bytes(self.data)
        table = 3 * 0x41
        body = data[table + 1] | data[table + 2] << 8
        code_at = body - 0xE000
        got = MOD.resolve_plp_rts(data, code_at, self.map_text)
        size = MOD._dev_map_module_size(self.map_text, "slot_41.o")
        end = code_at + size
        self.assertEqual(data[code_at:code_at + 2], b"\x08\xD8")
        if bytes(data[end - len(TAIL):end]) == TAIL:
            self.assertEqual(got, end - 2)  # plain layout: inline PLP
        else:
            # Diet layout: terminal JMP abs to the shared tail.
            self.assertEqual(data[end - 3], 0x4C)
            exports = MOD._dev_map_exports(self.map_text)
            self.assertEqual(got, exports["mul16s_epilogue"] - 0xE000 + 3)
        self.assertEqual(data[got:got + 2], b"\x28\x60")

    def test_real_mutant_premises_intact(self):
        # The five Issue #466 mutant sites the integration run patches must exist exactly as expected.
        data = bytes(self.data)
        table = 3 * 0x41
        code_at = (data[table + 1] | data[table + 2] << 8) - 0xE000
        self.assertEqual(data[code_at:code_at + 2], b"\x08\xD8")  # CLD->NOP, PHP->PHA sites
        plp_at = MOD.resolve_plp_rts(data, code_at, self.map_text)
        self.assertEqual(data[plp_at:plp_at + 2], b"\x28\x60")  # PLP->PLA site

        def one(pattern, name):
            hits = [i for i in range(code_at, code_at + 120 - len(pattern) + 1)
                    if data[i:i + len(pattern)] == pattern]
            self.assertEqual(len(hits), 1, f"{name}: pattern {pattern.hex()} found {len(hits)} times")
            return hits[0]

        one(bytes.fromhex("7D0A21"), "41_ADC_as_SBC")
        one(bytes.fromhex("7E0821"), "41_ROR_as_ROL")


if __name__ == "__main__":
    unittest.main()
