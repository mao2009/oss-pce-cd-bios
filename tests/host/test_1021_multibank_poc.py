import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from environment import ROOT as R, requires_cc65  # noqa


def _code(src):
    return "\n".join(line.split(";")[0] for line in src.splitlines())


DISPATCHER = ROOT / "src" / "trampoline" / "multibank_dispatcher.s"
FAR_CALL_INC = ROOT / "src" / "trampoline" / "far_call.inc"


def _dispatcher_effective_sources():
    """Source files holding the real $3F dispatcher bytes (W4-02 dual-layout).

    Pre-#1050 the body lives inline in multibank_dispatcher.s; post-#1050
    that file is a thin FAR_BANK + .include wrapper and the body lives in
    far_call.inc. Static gates must inspect the include-expanded source,
    never the wrapper alone, and stay green on both layouts: far_call.inc
    bytes are used when present, legacy bytes otherwise.
    """
    paths = [DISPATCHER]
    if FAR_CALL_INC.exists() or "far_call.inc" in DISPATCHER.read_text(encoding="utf-8"):
        if not FAR_CALL_INC.exists():
            raise ValueError(
                "multibank_dispatcher.s references far_call.inc, but "
                "src/trampoline/far_call.inc is missing")
        paths.append(FAR_CALL_INC)
    return paths


def _dispatcher_effective_code():
    """Comment-stripped dispatcher source with the include expanded."""
    return "\n".join(_code(p.read_text(encoding="utf-8"))
                       for p in _dispatcher_effective_sources())


def _dispatcher_effective_text():
    """Raw dispatcher source text with the include expanded (docs/comments kept)."""
    return "\n".join(p.read_text(encoding="utf-8")
                       for p in _dispatcher_effective_sources())


class Test1021MultibankPoc(unittest.TestCase):
    def test_import_does_not_mutate_environ(self):
        before = dict(os.environ)
        import importlib
        import tests.host.test_1021_multibank_poc as mod  # noqa: F401
        self.assertEqual(dict(os.environ), before)

    @requires_cc65
    def test_normal_debug_build_unchanged_path(self):
        # default profile builds
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "normal"
            subprocess.run([sys.executable, str(ROOT / "tools" / "build_rom.py"), "--mode", "debug", "--output", str(out)],
                           check=True, timeout=120, env={**os.environ})
            self.assertTrue((out / "dev-only-not-compatible-syscard3.pce").exists())
            self.assertEqual((out / "dev-only-not-compatible-syscard3.pce").stat().st_size, 262144)
            m = json.loads((out / "manifest.json").read_text())
            self.assertFalse(m["release_eligible"])
            self.assertEqual(m["mode"], "debug")

    @requires_cc65
    def test_multibank_experimental_build(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "mb"
            subprocess.run([sys.executable, str(ROOT / "tools" / "build_rom.py"), "--profile", "multibank-experimental",
                            "--mode", "debug", "--output", str(out)], check=True, timeout=120, env={**os.environ})
            rom = out / "dev-multibank-experimental-not-compatible.pce"
            self.assertTrue(rom.exists())
            data = rom.read_bytes()
            self.assertEqual(len(data), 262144)
            self.assertFalse(data[8192:16384] == b"\xff" * 8192)
            m = json.loads((out / "manifest.json").read_text())
            self.assertFalse(m["release_eligible"])
            self.assertEqual(m.get("profile"), "multibank-experimental")

    def test_spec_map_exists(self):
        p = ROOT / "spec" / "multibank_map.json"
        self.assertTrue(p.exists())
        d = json.loads(p.read_text())
        self.assertEqual(d["slots"]["3F"]["bank"], 1)

    def test_dispatcher_below_e800(self):
        # static: dispatcher file exists
        self.assertTrue((ROOT / "src" / "trampoline" / "multibank_dispatcher.s").exists())




    def test_dispatcher_does_not_clobber_20fe(self):
        # Include-expanded source: the wrapper alone would pass vacuously
        # while the real body in far_call.inc goes unscanned.
        src = _dispatcher_effective_code()
        self.assertNotIn("$20FE", src)

    def test_dispatcher_preserves_mpr6_on_stack(self):
        # Include-expanded source (see test_dispatcher_does_not_clobber_20fe).
        src = _dispatcher_effective_code()
        self.assertIn("tma6", src)
        self.assertIn("tam6", src)
        # MPR6 restore is a second TAM6 (switch + restore on one path).
        self.assertGreaterEqual(src.split().count("tam6"), 2)
        # MPR7 (bank0) is never switched here.
        self.assertNotIn("tam7", src.split())
        self.assertNotIn("tma7", src.split())
        # MPR6 travels on the stack; Y holds caller Y for the body, never MPR6.
        self.assertNotIn("tay", src.split())
        self.assertNotIn("tya", src.split())

    def test_dispatcher_stack_precondition_documented(self):
        # Include-expanded: the $0B floor may live in the instance wrapper
        # or the shared body, never assumed from the wrapper alone.
        src = _dispatcher_effective_text()
        self.assertIn("S >= $0B", src)
        doc = (ROOT / "docs" / "1021-multibank-poc.md").read_text(encoding="utf-8")
        self.assertIn("S >= $0B", doc)
        bank1 = (ROOT / "src" / "bank1" / "slot_3F_bank1.s").read_text(encoding="utf-8")
        self.assertIn("S >= $0B", bank1)

    def test_20fe_before_after_equal_contract(self):
        # Static contract: dispatcher never references $20FE, so its value is
        # identical before and after a multibank call (no restore needed).
        # Include-expanded source (see test_dispatcher_does_not_clobber_20fe).
        src = _dispatcher_effective_code()
        self.assertNotIn("20FE", src.replace("$", ""))

    @requires_cc65
    def test_no_block_transfer_instructions(self):
        # Only block-transfer instructions (TIA/TDD/TII/TIN/TAI) are excluded
        # here. T-sensitive data-path instructions such as ADC are NOT excluded
        # and remain correct only inside the verified T=0 domain (see docs and
        # the real-core harness). T=1 entry and IRQ reentrancy stay in #1024.
        from build_rom import parse_dbg, decode
        from build_multibank_experimental import _dispatcher_spans, _bank1_spans
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "mb"
            subprocess.run([sys.executable, str(ROOT / "tools" / "build_rom.py"),
                            "--profile", "multibank-experimental",
                            "--mode", "debug", "--output", str(out)],
                           check=True, timeout=180, env={**os.environ})
            bank0 = (out / "bank0.bin").read_bytes()
            bank1 = (out / "bank1.bin").read_bytes()
            dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
            b1dbg = parse_dbg((out / "bank1.dbg").read_text(encoding="utf-8"))
            checked = 0
            for address, size in _dispatcher_spans(dbg):
                raw = bytes(bank0[address - 0xE000:address - 0xE000 + size])
                length, mnemonic, _ = decode(raw, address)
                self.assertNotIn(mnemonic, ("tia", "tdd", "tii", "tin", "tai"),
                                 f"T-consuming ${address:04X}")
                checked += 1
            for address, size in _bank1_spans(b1dbg):
                raw = bytes(bank1[address - 0xC000:address - 0xC000 + size])
                length, mnemonic, _ = decode(raw, address)
                self.assertNotIn(mnemonic, ("tia", "tdd", "tii", "tin", "tai"),
                                 f"T-consuming bank1 ${address:04X}")
                checked += 1
            self.assertGreater(checked, 0)

    def test_overrides_extent_fail_closed(self):
        from build_multibank_experimental import _overrides_extent
        good = {"seg": [{"id": "8", "name": "OVERRIDES", "start": "0x00E229",
                            "size": "0x05D3"}]}
        start, end = _overrides_extent(good)
        self.assertEqual((start, end), (0xE229, 0xE7FC))
        # Exact $E800 end is accepted (exclusive bound).
        edge = {"seg": [{"id": "8", "name": "OVERRIDES", "start": "0x00E229",
                            "size": hex(0xE800 - 0xE229)}]}
        _, edge_end = _overrides_extent(edge)
        self.assertEqual(edge_end, 0xE800)
        # Missing / malformed / duplicated records are refused. Floor
        # enforcement lives in verify_multibank (tested below with real dbg).
        with self.assertRaises(ValueError):
            _overrides_extent({"seg": []})
        with self.assertRaises(ValueError):
            _overrides_extent({"seg": [{"id": "8", "name": "OVERRIDES",
                                           "start": "nope", "size": "0x10"}]})
        with self.assertRaises(ValueError):
            _overrides_extent({"seg": [{"id": "8", "name": "OVERRIDES",
                                           "start": "0x00E229", "size": "0x05D3"},
                                          {"id": "9", "name": "OVERRIDES",
                                           "start": "0x00E229", "size": "0x05D3"}]})
        # Pure measurement: a crossing extent is reported, not refused here.
        _, cross_end = _overrides_extent(
            {"seg": [{"id": "8", "name": "OVERRIDES",
                         "start": "0x00E229", "size": "0x05D8"}]})
        self.assertEqual(cross_end, 0xE801)

    @requires_cc65
    def test_evidence_identity_wellformed(self):
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "tests" / "integration"))
        from geargrafx_multibank_3f import git_state, HISTORICAL_RED
        st = git_state()
        self.assertEqual(set(st), {"commit", "tree", "clean"})
        self.assertIsInstance(st["clean"], bool)
        self.assertRegex(st["commit"], r"^[0-9a-f]{40}$")
        self.assertRegex(st["tree"], r"^[0-9a-f]{40}$")
        h = HISTORICAL_RED["rom_sha256"]
        self.assertRegex(h, r"^[0-9a-f]{64}$")

    def test_witness_gate_fail_closed(self):
        # R4-1: explicit branches (no bare assert) for witness validation.
        # Runs identically under `python -O` / PYTHONOPTIMIZE=1.
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "tests" / "integration"))
        from geargrafx_multibank_3f import (
            validate_witness_markers, _apply_witness_body,
            BANK1_WITNESS_OPCODE, BANK1_WITNESS_MARKER, BANK_BYTES)
        off = 0x3C
        marker = {"offset": off, "opcode": BANK1_WITNESS_OPCODE,
                  "operand": BANK1_WITNESS_MARKER}
        pair = bytes([BANK1_WITNESS_OPCODE, BANK1_WITNESS_MARKER])
        bank1 = bytearray(b"\xFF" * BANK_BYTES)
        bank1[off:off + 2] = pair
        bins = {0: b"\xFF" * BANK_BYTES, 1: bytes(bank1),
                2: b"\xFF" * BANK_BYTES}
        good = {"entry_a": 0x12, "entry_x": 0x34,
                "entry_y": 0x56, "entry_bank1_opcode": BANK1_WITNESS_OPCODE,
                "entry_bank1_marker": BANK1_WITNESS_MARKER}
        self.assertEqual(
            validate_witness_markers(dict(good), 0x12, 0x34, marker, bins), good)
        for bad in [dict(good, entry_a=0x00), dict(good, entry_x=0x00),
                    dict(good, entry_y=0x00), dict(good, entry_bank1_marker=0),
                    dict(good, entry_bank1_opcode=0),
                    {}, {"entry_a": 1}, dict(good, entry_a="x"),
                    dict(good, entry_y=86.0), dict(good, entry_bank1_marker=True),
                    dict(good, entry_a=None), dict(good, entry_x=256),
                    dict(good, entry_y=-1), dict(good, entry_bank1_marker="1"),
                    dict(good, entry_bank1_opcode=None)]:
            with self.assertRaises(ValueError):
                validate_witness_markers(bad, 0x12, 0x34, marker, bins)
        # R36-01 counterexample: a bank with `00 5A` at the same offset shares
        # the operand but not the opcode. Even if the linked marker metadata
        # claimed `00`, the observed pair must uniquely identify bank1.
        shadow = dict(bins)
        bank2 = bytearray(bins[2])
        bank2[off:off + 2] = bytes([0x00, BANK1_WITNESS_MARKER])
        shadow[2] = bytes(bank2)
        forged = dict(marker, opcode=0x00)
        with self.assertRaises(ValueError):
            validate_witness_markers(
                dict(good, entry_bank1_opcode=0x00), 0x12, 0x34, forged, shadow)
        # Missing linked marker metadata is refused, never assumed.
        with self.assertRaises(ValueError):
            validate_witness_markers(dict(good), 0x12, 0x34, {}, bins)
        out = _apply_witness_body(".export api_slot_3F\napi_slot_3F:\n    rts\n")
        self.assertIn("sta $2212", out)
        self.assertIn("sta $2215", out)
        self.assertIn("sta $2216", out)
        self.assertNotIn("tma6", _code(out))
        with self.assertRaises(ValueError):
            _apply_witness_body("; moved anchor\n    rts\n")
        with self.assertRaises(ValueError):
            _apply_witness_body(".export api_slot_3F\napi_slot_3F:\n    nop\n")

    @requires_cc65
    def test_witness_variant_builds_through_run_profile(self):
        # R35-D regression: witness instrumentation must pass the real body
        # validator. `tma6` was rejected by _BODY_MPR_ALLOW (slot $3F has no
        # allow entry), so `--all` exited BLOCKED before RED/fault evidence.
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "tests" / "integration"))
        from geargrafx_multibank_3f import (
            witness_variants, locate_bank1_witness_marker)
        from build_multibank_experimental import run_profile, _BODY_MPR_ALLOW
        from build_rom import parse_dbg
        # The validator contract stays default-deny for $3F: never "fix" this
        # by adding an allow entry.
        self.assertNotIn(0x3F, _BODY_MPR_ALLOW)
        variants = witness_variants()
        tokens = set(_code(variants["body"]).split())
        self.assertFalse(tokens & {"tma", "tam", "tma6", "tam6"})
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "witness"
            rom_path = run_profile(out, "debug", variant_sources=variants)
            self.assertTrue(rom_path.exists())
            rom = rom_path.read_bytes()
            bank_bins = {int(p.stem.removeprefix("bank")): p.read_bytes()
                         for p in sorted(out.glob("bank*.bin"))}
            info = locate_bank1_witness_marker(
                parse_dbg((out / "bank1.dbg").read_text(encoding="utf-8")),
                bank_bins, rom)
            # Both bytes the witness reads through MPR6 come from the linked
            # symbol (opcode at +0, operand at +1), not a byte-pattern search.
            self.assertEqual(info["bank"], 1)
            self.assertEqual((info["opcode"], info["operand"]), (0xA9, 0x5A))
            self.assertEqual(
                bank_bins[1][info["offset"]:info["offset"] + 2],
                bytes([0xA9, 0x5A]))
            self.assertEqual(
                rom[8192 + info["offset"]:8192 + info["offset"] + 2],
                bytes([0xA9, 0x5A]))

    def test_witness_marker_linked_evidence_fail_closed(self):
        # R35-D: missing / duplicated / wrong-bank markers must be refused.
        # The old regression searched the first A9 5A and compared only bank0,
        # so a duplicate in another MPR6-mappable bank still passed.
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "tests" / "integration"))
        from geargrafx_multibank_3f import (
            locate_bank1_witness_marker, identify_bank_by_observed_marker,
            WitnessFailure, BANK1_WITNESS_MARKER, BANK_BYTES, IMAGE_BYTES)
        pair = bytes([0xA9, BANK1_WITNESS_MARKER])
        off = 0x3C
        dbg = {"sym": [{"name": "witness_bank1_marker", "type": "lab",
                        "val": hex(0xC000 + off)}]}
        bank1 = bytearray(b"\xFF" * BANK_BYTES)
        bank1[off:off + 2] = pair
        bins = {0: b"\xFF" * BANK_BYTES, 1: bytes(bank1),
                2: b"\xFF" * BANK_BYTES, 3: b"\xFF" * BANK_BYTES}
        info = locate_bank1_witness_marker(dbg, bins)
        self.assertEqual((info["bank"], info["offset"]), (1, off))

        def _image(banks):
            img = bytearray(b"\xFF" * IMAGE_BYTES)
            for b, blob in banks.items():
                img[b * BANK_BYTES:(b + 1) * BANK_BYTES] = blob
            return bytes(img)

        self.assertEqual(
            locate_bank1_witness_marker(dbg, bins, _image(bins))["offset"], off)

        # Missing marker symbol.
        with self.assertRaises(WitnessFailure):
            locate_bank1_witness_marker({"sym": []}, bins)
        # Ambiguous symbol (two linked definitions).
        with self.assertRaises(WitnessFailure):
            locate_bank1_witness_marker(
                {"sym": dbg["sym"] * 2}, bins)
        # Symbol points outside the bank1 window (wrong bank).
        with self.assertRaises(WitnessFailure):
            locate_bank1_witness_marker(
                {"sym": [dict(dbg["sym"][0], val=hex(0xE000 + off))]}, bins)
        # Duplicate marker in another MPR6-mappable bank.
        dup = dict(bins)
        bank2 = bytearray(bins[2])
        bank2[off:off + 2] = pair
        dup[2] = bytes(bank2)
        with self.assertRaises(WitnessFailure):
            locate_bank1_witness_marker(dbg, dup)
        # R36-01: equal operand behind a different opcode (`00 5A`) passes
        # pair-uniqueness and ROM consistency, so the operand alone cannot
        # identify bank1. Identifying from the observed PAIR must reject it.
        shadow = dict(bins)
        bank2 = bytearray(bins[2])
        bank2[off:off + 2] = bytes([0x00, BANK1_WITNESS_MARKER])
        shadow[2] = bytes(bank2)
        self.assertEqual(locate_bank1_witness_marker(dbg, shadow)['offset'], off)
        with self.assertRaises(WitnessFailure):
            identify_bank_by_observed_marker(
                bytes([0x00, BANK1_WITNESS_MARKER]), off, shadow)
        self.assertEqual(identify_bank_by_observed_marker(pair, off, shadow), 1)
        # The same pair at the same offset in two banks is ambiguous.
        both = dict(shadow)
        bank2 = bytearray(both[2])
        bank2[off:off + 2] = pair
        both[2] = bytes(bank2)
        with self.assertRaises(WitnessFailure):
            identify_bank_by_observed_marker(pair, off, both)
        # Wrong bank: bank1 no longer holds the marker at the linked address.
        wrong = dict(bins)
        wrong[1] = bytes(bank1[:off] + b"\xEA\xEA" + bank1[off + 2:])
        with self.assertRaises(WitnessFailure):
            locate_bank1_witness_marker(dbg, wrong)
        # Executed ROM disagrees with the linked bank image.
        bad_rom = bytearray(_image(bins))
        bad_rom[BANK_BYTES + off + 1] ^= 0xFF
        with self.assertRaises(WitnessFailure):
            locate_bank1_witness_marker(dbg, bins, bytes(bad_rom))
        # Non-byte / short bank image is refused, never sliced silently.
        short = dict(bins)
        short[1] = b"\x00"
        with self.assertRaises(WitnessFailure):
            locate_bank1_witness_marker(dbg, short)

    def test_green_variant_hashes_recorded(self):
        # R5-1: every GREEN case records the executed variant ROM sha256.
        # Uses a mocked probe (no Geargrafx needed); fails closed on
        # missing/malformed hash or content mismatch, under -O too.
        import sys as _sys
        import hashlib as _hl
        from unittest import mock as _mock
        _sys.path.insert(0, str(ROOT / "tests" / "integration"))
        import geargrafx_multibank_3f as h
        code_e, _ = h.guest(0xE000, h.ENTRY, 0x12, 0x34)
        self.assertTrue(len(code_e) > 0)
        _, halt_f000 = h.guest(0xF000, h.ENTRY, 0x12, 0x34)
        reset = 0xF000
        base = bytes(256 * 1024)
        variant = bytearray(base)
        variant[reset - 0xE000:reset - 0xE000 + len(code_e)] = code_e
        want_sha = _hl.sha256(bytes(variant)).hexdigest()
        self.assertRegex(want_sha, r"^[0-9a-f]{64}$")
        rows = [{"phase": "loaded"}, {"phase": "cold", "pc": halt_f000,
                "sp": 0xFF,
                "mpr": [0, 0xF8, 0xF2, 0xF3, 0xF4, 0xF5, 0xF8, 0],
                "work_ram_0200_hex": "a8030d56" + "00" + "ff" + "00" + "a5" + "00" * 504}]
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            (folder / "original.bin").write_bytes(bytes(2352 * 32))
            cue = folder / "original.cue"
            cue.write_text("x")
            with _mock.patch.object(h.dev, "run_probe", return_value=rows) as rp:
                _, obs, vsha = h.run_case(object(), bytes(base), folder,
                                          cue, reset, "t", 0x12, 0x34)
                rp.assert_called_once()
                called_rom = rp.call_args[0][1]
                self.assertEqual(Path(str(called_rom)).resolve(),
                                 (folder / "t.pce").resolve())
            self.assertEqual(vsha, want_sha)
            self.assertEqual(_hl.sha256((folder / "t.pce").read_bytes()).hexdigest(),
                             vsha)
            self.assertRegex(vsha, r"^[0-9a-f]{64}$")
            self.assertEqual((obs["a"], obs["x"]), (0xA8, 0x03))
        # R3-1: six untrusted inputs are refused before any probe execution.
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "tests" / "integration"))
        from geargrafx_multibank_3f import verify_input_rom, guest, ENTRY
        from build_multibank_experimental import run_profile
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "trusted"
            run_profile(out, "debug")
            trusted = (out / "dev-multibank-experimental-not-compatible.pce").read_bytes()
            code_len = len(guest(0xE000, ENTRY, 0, 0)[0])
            info = verify_input_rom(trusted, trusted, code_len)
            # Declared entry target matches the trusted table dispatch.
            exp_entry = trusted[3 * 0x3F + 1] | (trusted[3 * 0x3F + 2] << 8)
            self.assertEqual(info["entry"], exp_entry)
            self.assertTrue(0xE100 <= info["entry"] < 0xE800)
            # 1. normal single-bank DEV ROM (same $E0BD contract, no bank1).
            dev = (Path(td) / "normal.pce")
            subprocess.run([_sys.executable, str(ROOT / "tools" / "build_rom.py"),
                            "--mode", "debug", "--output", str(Path(td) / "n")],
                           check=True, timeout=180, env={**os.environ})
            normal = (Path(td) / "n" / "dev-only-not-compatible-syscard3.pce").read_bytes()
            with self.assertRaises(ValueError):
                verify_input_rom(normal, trusted, code_len)
            # 2. tampered byte. 3. foreign synthetic ROM. 4. bad size.
            bad = bytearray(trusted); bad[9000] ^= 0xFF
            with self.assertRaises(ValueError):
                verify_input_rom(bytes(bad), trusted, code_len)
            with self.assertRaises(ValueError):
                verify_input_rom(bytes((i * 37) & 0xFF for i in range(262144)),
                                 trusted, code_len)
            with self.assertRaises(ValueError):
                verify_input_rom(trusted[:-1], trusted, code_len)
            # 5. bad reset vector. 6. guest overflow past $FFF6.
            bad = bytearray(trusted)
            bad[0x1FFE:0x2000] = bytes((0x00, 0x10))
            with self.assertRaises(ValueError):
                verify_input_rom(bytes(bad), trusted, code_len)
            with self.assertRaises(ValueError):
                verify_input_rom(trusted, trusted, 0xFFF6 - 0xE100 + 1)
        from build_multibank_experimental import (verify_multibank,
                                                   load_multibank_map,
                                                   parse_bank0_labels,
                                                   resolve_shared_routines)
        from build_rom import parse_dbg
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "mb"
            subprocess.run([sys.executable, str(ROOT / "tools" / "build_rom.py"),
                            "--profile", "multibank-experimental",
                            "--mode", "debug", "--output", str(out)],
                           check=True, timeout=180, env={**os.environ})
            bank0 = (out / "bank0.bin").read_bytes()
            data = (out / "dev-multibank-experimental-not-compatible.pce").read_bytes()
            dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
            extra_banks = {}
            for p in sorted(out.glob("bank*.bin")):
                n = int(p.stem.replace("bank",""))
                if n == 0:
                    continue
                bdbg = parse_dbg((out / f"bank{n}.dbg").read_text(encoding="utf-8"))
                extra_banks[n] = (p.read_bytes(), bdbg)
            m = json.loads((out / "manifest.json").read_text())
            full_ov = set(m["overridden_slots"])
            ledger = load_multibank_map(ROOT / "spec" / "multibank_map.json")
            labels = parse_bank0_labels((out / "dev.lbl").read_text())
            shared_resolved = resolve_shared_routines(ledger["shared_names"], labels,
                                                      (0xE000, 0x10000))

            def _verify(*args, **kwargs):
                kwargs.setdefault("shared_resolved", shared_resolved)
                return verify_multibank(*args, **kwargs)
            # Baseline accepts.
            _verify(bank0, data, dbg, full_ov, extra_banks=extra_banks)
            # Bad total size.
            with self.assertRaises(ValueError):
                _verify(bank0, data[:-1], dbg, full_ov, extra_banks=extra_banks)
            # Corrupted $E0BD table entry (low byte of JMP target).
            bad = bytearray(bank0)
            bad[3 * 0x3F + 1] ^= 0xFF
            baddata = bytearray(data); baddata[0:8192] = bad
            with self.assertRaises(ValueError):
                _verify(bytes(bad), bytes(baddata), dbg, full_ov, extra_banks=extra_banks)
            # Undeclared bank padding corruption (bank5 is padding in this map).
            bad2 = bytearray(data); bad2[5 * 8192] = 0x00
            with self.assertRaises(ValueError):
                _verify(bank0, bytes(bad2), dbg, full_ov, extra_banks=extra_banks)
            # Dispatcher JSR retargeted out of window ($C000 -> $C001).
            with self.assertRaises(ValueError):
                e = bank0[3 * 0x3F + 1] | (bank0[3 * 0x3F + 2] << 8)
                raw = bytearray(bank0)
                j = bytes(raw).index(bytes([0x20, 0x00, 0xC0]), e - 0xE000)
                raw[j + 1] ^= 0x01
                badb0 = bytes(raw)
                badd = bytearray(data); badd[0:8192] = badb0
                _verify(badb0, bytes(badd), dbg, full_ov, extra_banks=extra_banks)
            # Bank1 reduced to padding.
            with self.assertRaises(ValueError):
                bad1 = b"\xFF" * 8192
                badd = bytearray(data); badd[8192:16384] = bad1
                eb = dict(extra_banks); eb[1] = (bad1, extra_banks[1][1])
                _verify(bank0, bytes(badd), dbg, full_ov, extra_banks=eb)
            # OVERRIDES extent crossing $E800 is refused at verify level.
            import copy as _copy
            cross_dbg = _copy.deepcopy(dbg)
            for s in cross_dbg["seg"]:
                if s.get("name") == "OVERRIDES":
                    s["size"] = hex(0x2000 - 0x229 + 1)  # force end > $E800
            with self.assertRaises(ValueError):
                _verify(bank0, data, cross_dbg, full_ov, extra_banks=extra_banks)
            # Map declares the wrong bank for slot 3F.
            with tempfile.TemporaryDirectory() as maptd:
                import build_multibank_experimental as bmb
                fakemap = Path(maptd) / "multibank_map.json"
                m2 = json.loads((ROOT / "spec" / "multibank_map.json").read_text())
                m2["slots"]["3F"]["bank"] = 2
                fakemap.write_text(json.dumps(m2))
                real_map = bmb.MAP_FILE
                bmb.MAP_FILE = fakemap
                try:
                    with self.assertRaises(ValueError):
                        _verify(bank0, data, dbg, full_ov, extra_banks=extra_banks)
                finally:
                    bmb.MAP_FILE = real_map
if __name__ == "__main__":
    unittest.main()
