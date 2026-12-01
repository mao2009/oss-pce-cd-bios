"""Host tests for resolve_plp_rts() in tests/integration/geargrafx_dev_mul16u.py (R15-2).

Pure-python (no ./rom, no emulator): every layout is a synthetic ROM blob plus a
dev.map text in the real ld65 format, except ResolverRealMapTests which links the
real DEV ROM (cc65-gated) and checks the resolver against the real linked map.

What is pinned (R15-2): the resolver bounds the slot $41 module from the linked
dev.map Modules list (exact local end) with a 5-byte size floor, requires the whole
code_at..end range inside the OVERRIDES segment, and branches on the exact end
bytes -- inline pla,pla,ply,plp,rts (plain layout) versus a terminal JMP abs
(shared-epilogue diet layout). No blind byte scan runs, so an interior PLP; RTS
decoy, or bytes past the module end, can never satisfy it. A terminal JMP is
followed only when its target equals the mul16s_epilogue export and the FULL
5-byte tail lies inside both bounds: start AND start+len-1 are checked against the
OVERRIDES segment and against the slot $4F module. Every other shape fails closed
(bad maps, boundary-crossing tails, interior decoys), so the PLP-as-PLA mutant
always patches the executed PLP.

GREEN cases (must resolve to the executed PLP): the inline PLP on plain trees and
the shared-tail PLP on diet trees, each with interior-decoy variants.
RED fixtures (each must raise ValueError): size floors, paddings, shifted ends,
module/tail boundary crossings, decoy tails, wrong JMP targets, mutated landings,
past-ROM targets, and missing map entries/exports/segments.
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
             with_segments=True, with_epilogue_export=True, with_slot41=True, with_slot4f=True,
             overrides_end=None, api41_cpu=None):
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
        start = 0xE000
        end = max(body_cpu + size41, body4f_cpu + size4f) - 1
        if overrides_end is not None:
            end = overrides_end
        lines += ["Segment list:",
                  "-------------",
                  "Name                   Start     End    Size  Align",
                  "----------------------------------------------------",
                  f"OVERRIDES             {start:06X}  {end:06X}  {end - start + 1:06X}  00001",
                  "", ""]
    api41 = body_cpu if api41_cpu is None else api41_cpu
    lines += ["Exports list by name:",
              "---------------------",
              f"api_slot_41               {api41:06X} RLA    api_slot_4F               {body4f_cpu:06X} RLA    "]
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


def shared_layout(*, body_size=0x4D, tail_off=0x50, decoys=(), body_cpu=0xE000, corrupt_tail=None,
                  gap_decoys=()):
    """A diet-layout image: slot $41 body ending in JMP abs, sibling tail TAIL at `tail_off`.

    Returns (data, code_at, map_text). `decoys` plants raw 28 60 pairs inside the body,
    `gap_decoys` plants them in the gap between the body end and the tail; `corrupt_tail`
    replaces the tail bytes (e.g. an already-mutated tail).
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
    for at in gap_decoys:
        data[at:at + 2] = b"\x28\x60"
    map_text = make_map(size41=body_size, body_cpu=body_cpu, body4f_cpu=0xE000 + tail_off - 5,
                        epilogue_cpu=epilogue_cpu)
    return bytes(data), 0, map_text


class ResolverGreenTests(unittest.TestCase):
    def test_plain_green_resolves_inline_plp(self):
        blob = plain_blob()
        got = MOD.resolve_plp_rts(blob, 0, make_map(size41=len(blob), with_epilogue_export=False,
                                                    epilogue_cpu=None))
        self.assertEqual(got, len(blob) - 2)
        self.assertEqual(blob[got:got + 2], b"\x28\x60")

    def test_plain_green_ignores_interior_decoys(self):
        # A blind code_at..code_at+120 scan would stop at the first decoy; the exact
        # local end still resolves the inline PLP.
        blob = plain_blob(decoys=(10, 30))
        got = MOD.resolve_plp_rts(blob, 0, make_map(size41=len(blob), with_epilogue_export=False,
                                                    epilogue_cpu=None))
        self.assertEqual(got, len(blob) - 2)

    def test_shared_green_follows_jmp_to_shared_tail(self):
        data, code_at, map_text = shared_layout()
        got = MOD.resolve_plp_rts(data, code_at, map_text)
        self.assertEqual(got, 0x50 + 3)
        self.assertEqual(data[got:got + 2], b"\x28\x60")

    def test_shared_green_ignores_body_and_gap_decoys(self):
        # Interior decoys in the body and in the gap before the tail must not satisfy the resolver.
        data, code_at, map_text = shared_layout(decoys=(10,), gap_decoys=(0x4E,))
        got = MOD.resolve_plp_rts(data, code_at, map_text)
        self.assertEqual(got, 0x50 + 3)
        self.assertEqual(data[got:got + 2], b"\x28\x60")


class ResolverRedTests(unittest.TestCase):
    def test_red_plain_size_below_tail_floor(self):
        blob = plain_blob(size=0x4F)
        tiny = blob[:4]
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(tiny, 0, make_map(size41=len(tiny), with_epilogue_export=False,
                                                  epilogue_cpu=None))

    def test_red_plain_end_is_padding(self):
        blob = bytearray(plain_blob())
        blob[-5:] = b"\xEA" * 5  # same map size, but the end is padding, not an epilogue
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(bytes(blob), 0, make_map(size41=len(blob), with_epilogue_export=False,
                                                          epilogue_cpu=None))

    def test_red_plain_wrong_map_size_shifts_end(self):
        # The map claims one byte less, so the exact end lands mid-tail (no tail, no JMP).
        blob = plain_blob()
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(blob, 0, make_map(size41=len(blob) - 1, with_epilogue_export=False,
                                                  epilogue_cpu=None))

    def test_red_plain_module_crosses_overrides_end(self):
        # The whole code_at..end range must sit inside OVERRIDES; here the last byte sticks out.
        size = 0x4F
        blob = plain_blob(size=size)
        map_text = make_map(size41=size, with_epilogue_export=False, epilogue_cpu=None,
                            overrides_end=0xE000 + size - 2)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(blob, 0, map_text)

    def test_red_missing_slot41_entry(self):
        blob = plain_blob()
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(blob, 0, make_map(size41=len(blob), with_slot41=False))

    def test_red_missing_api_slot41_export(self):
        blob = plain_blob()
        lines = make_map(size41=len(blob), with_epilogue_export=False, epilogue_cpu=None).splitlines()
        lines = [line for line in lines if "api_slot_41" not in line]
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(blob, 0, "\n".join(lines) + "\n")

    def test_red_body_address_mismatch(self):
        blob = plain_blob()
        drifting = make_map(size41=len(blob), body_cpu=0xE010, api41_cpu=0xE010,
                            with_epilogue_export=False, epilogue_cpu=None)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(blob, 0, drifting)

    def test_red_missing_overrides_segment(self):
        data, code_at, map_text = shared_layout()
        bare_lines = [line for line in map_text.splitlines()
                      if "OVERRIDES             00E000" not in line]
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(data, code_at, "\n".join(bare_lines) + "\n")

    def test_red_shared_wrong_jmp_target(self):
        data, code_at, map_text = shared_layout()
        wrong = bytearray(data)
        wrong[len(wrong) - 2] ^= 0x01  # retarget the terminal JMP one byte off the shared tail
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(bytes(wrong), code_at, map_text)

    def test_red_shared_decoy_tail_bytes(self):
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

    def test_red_shared_mutated_tail_landing(self):
        # The JMP equals the export but the shared PLP is already PLA: fail closed, no address.
        data, code_at, map_text = shared_layout(corrupt_tail=bytes((0x68, 0x68, 0x7A, 0x68, 0x60)))
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(data, code_at, map_text)

    def test_red_shared_tail_start_outside_overrides(self):
        # Symbol and JMP agree on $F000 (BOOT), outside the OVERRIDES segment: rejected.
        size = 0x4D
        target = 0xF000
        body = b"\x08\xD8" + b"\xEA" * (size - 5) + bytes((0x4C, target & 0xFF, target >> 8))
        data = body + b"\xFF" * 0x40
        map_text = make_map(size41=size, epilogue_cpu=target)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(data, 0, map_text)

    def test_red_shared_tail_end_crosses_overrides(self):
        # R15-2 boundary cross: the tail start is inside OVERRIDES but start+4 sticks out.
        size, tail_off = 0x4D, 0x60
        target = 0xE000 + tail_off
        body = b"\x08\xD8" + b"\xEA" * (size - 5) + bytes((0x4C, target & 0xFF, target >> 8))
        data = bytearray(b"\xFF" * (tail_off + len(TAIL)))
        data[0:size] = body
        data[tail_off:tail_off + len(TAIL)] = TAIL
        map_text = make_map(size41=size, body4f_cpu=0xE05B, epilogue_cpu=target,
                            overrides_end=target + 2)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(bytes(data), 0, map_text)

    def test_red_shared_tail_start_outside_slot4f(self):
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

    def test_red_shared_tail_end_crosses_slot4f(self):
        # R15-2 boundary cross: the tail start is inside slot $4F but start+4 sticks out.
        size, tail_off = 0x4D, 0x60
        target = 0xE000 + tail_off
        body = b"\x08\xD8" + b"\xEA" * (size - 5) + bytes((0x4C, target & 0xFF, target >> 8))
        data = bytearray(b"\xFF" * (tail_off + len(TAIL)))
        data[0:size] = body
        data[tail_off:tail_off + len(TAIL)] = TAIL
        # Slot $4F starts 2 bytes before the tail with a 5-byte size: start inside, end outside.
        map_text = make_map(size41=size, body4f_cpu=target - 2, size4f=5, epilogue_cpu=target)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(bytes(data), 0, map_text)

    def test_red_shared_missing_epilogue_export(self):
        data, code_at, _map_text = shared_layout()
        bare = make_map(size41=0x4D, with_epilogue_export=False, epilogue_cpu=None)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(data, code_at, bare)

    def test_red_shared_missing_slot4f_entry(self):
        data, code_at, _map_text = shared_layout()
        bare = make_map(size41=0x4D, with_slot4f=False, epilogue_cpu=0xE055)
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(data, code_at, bare)

    def test_red_shared_target_past_rom(self):
        # Inside a wide OVERRIDES segment but past the image bytes: rejected, not wrapped.
        size = 0x4D
        target = 0xE0C0
        body = b"\x08\xD8" + b"\xEA" * (size - 5) + bytes((0x4C, target & 0xFF, target >> 8))
        data = body  # image ends right after the body; the tail bytes are absent
        map_text = (make_map(size41=size, epilogue_cpu=target)
                    .replace("00E0D8", "00FFFF").replace("0000D9", "000100"))
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(data, 0, map_text)

    def test_red_neither_tail_nor_jmp(self):
        blob = bytearray(plain_blob())
        blob[-5:] = b"\xEA" * 5  # same map size, but the end is padding, not an epilogue
        with self.assertRaises(ValueError):
            MOD.resolve_plp_rts(bytes(blob), 0, make_map(size41=len(blob), with_epilogue_export=False,
                                                          epilogue_cpu=None))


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

    def test_real_layout_resolves_executed_plp(self):
        # Layout-aware GREEN on the real linked ROM: the inline PLP on a plain tree,
        # the shared-tail PLP on a diet tree (slot $41 ends with JMP to mul16s_epilogue).
        # Either way it is the PLP the PLP-as-PLA mutant must patch.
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
