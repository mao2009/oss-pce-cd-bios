"""Issue #844 / G5 R8: Route A synthetic real-core harness (C4-off baseline).

Formalizes the R7 scratch harness (Route A). Synthetic CUE only, pinned
Geargrafx/cc65, no ./rom access.

Route (payload): $02 -> $33 -> $4A -> $23 -> $25 (JSR through real
jump-table entries $E006,$E099,$E0DE,$E069,$E06F).

Observed (this test, synthetic real-core, C4-off baseline):
- API entry reached 5/5 in order.
- Cold/warm order identical.
- Each call return_matches_caller=true, sp_delta=2.
- halt_confirmed=true, reason=cd_halt_ok.
- APICALL coverage reported complete by probe.

NOT a compatible System Card BIOS. NOT genuine ABI evidence. NOT a
commercial-game compatibility claim. release_eligible=false.
"""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE))

from build_ipl_loader_g5_2base import build_ipl_loader_g5_rom, parse_labels  # noqa: E402
from build_rom import main as build_rom_main  # noqa: E402
from environment import executable, requires_cc65  # noqa: E402
from geargrafx_api import compile_probe  # noqa: E402
from geargrafx_ipl_loader import (  # noqa: E402
    BUDGET,
    PAY_ORIGINS,
    SEL,
    body_for,
    case_disc,
    info_sector,
    make_disc,
)

MODE = "debug"
TRACK_SEL = 1
SECTOR = 2048
ROUTE = [
    {"slot": 0x02, "entry_pc": 0xE006},
    {"slot": 0x33, "entry_pc": 0xE099},
    {"slot": 0x4A, "entry_pc": 0xE0DE},
    {"slot": 0x23, "entry_pc": 0xE069},
    {"slot": 0x25, "entry_pc": 0xE06F},
]


def _build_route_a_payload(out: Path, origin: int, tag: int):
    ca65, ld65 = executable("ca65"), executable("ld65")
    name = f"ipl_route_a_{origin:04x}_{tag:02x}"
    obj = out / f"{name}.o"
    rom = out / f"{name}.bin"
    lbl = out / f"{name}.lbl"
    cfg = out / f"{name}.cfg"
    cfg.write_text(
        f"MEMORY {{\n    RAM: start = ${origin:04X}, size = $0F00, file = %O;\n}}\n"
        f"SEGMENTS {{\n    CODE: load = RAM, type = ro, start = ${origin:04X};\n}}\n",
        encoding="ascii",
    )
    subprocess.run(
        [ca65, str(HERE / "ipl_route_a_payload.s"),
         "-D", f"PAY_TAG=${tag:02X}", "-D", "SEED_CR",
         "-o", str(obj), "-g"],
        check=True,
    )
    subprocess.run([ld65, "-C", str(cfg), "-o", str(rom), "-Ln", str(lbl), str(obj)], check=True)
    code = rom.read_bytes()
    syms = parse_labels(lbl, ("payload_halt", "payload_entry"))
    if syms.get("payload_entry") != origin or not 1 <= len(code) <= SECTOR:
        raise ValueError("route A payload must start at its origin and be 1..2048 bytes")
    return code, syms["payload_halt"]


def _parse_probe_stdout(stdout: str):
    records = {"CAP": [], "HIT": [], "PHASE": [], "RUN": [], "APICALL": []}
    for lineno, line in enumerate(stdout.splitlines(), start=1):
        tag, _, body = line.partition(" ")
        if tag in records:
            try:
                records[tag].append(json.loads(body))
            except Exception as exc:
                raise AssertionError(
                    f"malformed JSON for recognized probe tag {tag!r} at line {lineno}: {line[:200]!r}"
                ) from exc
    return records


def _run_probe(probe, rom, cue, labels, budget, mode="synthetic", max_apicalls=16, vdc_snapshot=1):
    cmd = [str(probe), str(rom), str(cue), str(labels), str(budget), mode,
           str(max_apicalls), str(vdc_snapshot)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if proc.returncode != 0:
        tail = (proc.stdout + "\n" + proc.stderr)[-4000:]
        raise AssertionError(f"api_entry_probe failed rc={proc.returncode}\n{tail}")
    return _parse_probe_stdout(proc.stdout)


def _ensure_dev_rom(out_dir: Path) -> Path:
    """Build DEV ROM into an isolated output dir; never reuse by path existence."""
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
    if target.exists():
        raise RuntimeError(f"stale pre-existing DEV ROM in isolated output dir: {target}")
    old = sys.argv[:]
    sys.argv = ["build_rom.py", "--mode", MODE, "--output", str(out_dir / "bios-dev")]
    try:
        rc = build_rom_main()
    finally:
        sys.argv = old
    if rc != 0 or not target.exists():
        raise RuntimeError(f"build_rom failed rc={rc}")
    return target


class RouteAHelpersNegativeTests(unittest.TestCase):
    def test_parse_probe_stdout_rejects_malformed_json_for_known_tag(self):
        # BB-R21: recognized tag with invalid JSON must fail closed.
        with self.assertRaises(AssertionError) as ctx:
            _parse_probe_stdout('RUN {"cycle":"cold"}\nAPICALL {not-json}\n')
        self.assertIn("malformed JSON", str(ctx.exception))
        self.assertIn("APICALL", str(ctx.exception))

    def test_parse_probe_stdout_accepts_valid_records(self):
        rec = _parse_probe_stdout('RUN {"cycle":"cold"}\nAPICALL {"slot":2}\nIGNORED nope\n')
        self.assertEqual(rec["RUN"], [{"cycle": "cold"}])
        self.assertEqual(rec["APICALL"], [{"slot": 2}])

    def test_ensure_dev_rom_rejects_stale_preexisting_file(self):
        # BB-R20: isolated output dir must not silently reuse a pre-existing ROM.
        with tempfile.TemporaryDirectory(prefix="pce-844-routea-stale-") as td:
            out = Path(td) / "devrom"
            target = out / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"stale")
            with self.assertRaises(RuntimeError) as ctx:
                _ensure_dev_rom(out)
            self.assertIn("stale pre-existing DEV ROM", str(ctx.exception))


@requires_cc65
class RouteAG5RealCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-844-routea-")
        cls.out = Path(cls._tmp.name)
        cls.dev_rom = _ensure_dev_rom(cls.out / "devrom")
        cls.probe = compile_probe(cls.out, "geargrafx_api_entry_probe.cpp", "geargrafx-routea-api-entry")
        # C4-off baseline. Full ExpG combo required by builder when cd_2b is
        # experimental together with 4a/25.
        cls.rom, cls.syms = build_ipl_loader_g5_rom(
            cls.dev_rom, cls.out, SEL, MODE, "routea", ["-D", "IPL_PUBLIC"],
            track=TRACK_SEL, private_input=False,
            cd_4a="experimental", cd_25="experimental", cd_24="experimental",
            cd_36="experimental", cd_35="experimental", cd_2c="experimental",
            cd_2b="experimental",
        )
        cls.labels = parse_labels(
            cls.out / "ipl-loader-g5-routea.lbl",
            ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"),
        )
        origin, tag = PAY_ORIGINS["A"]
        pay_code, cls.pay_halt = _build_route_a_payload(cls.out, origin, tag)
        n, iplblk, sta, entry = 2, 2, 0x3000, 0x3000
        body = body_for(pay_code, n)
        cksum = sum(body) & 0xFFFF
        info = bytearray(info_sector(iplblk, n, sta, entry, [0, 1, 2, 3, 4], 0, cksum))
        frames = {}
        for i in range(n):
            frames[SEL + iplblk + i] = body[i * SECTOR:(i + 1) * SECTOR]
        frames[SEL + 1] = bytes(info)
        cls.disc_dir = cls.out / "disc"
        cls.disc_dir.mkdir(parents=True, exist_ok=True)
        cls.cue = make_disc(cls.disc_dir / "disc", case_disc({"n": n, "iplblk": iplblk}, body, bytes(info)))
        cls.labels_txt = cls.disc_dir / "labels.txt"
        cls.labels_txt.write_text(
            f"cd_halt_ok {cls.pay_halt:04x}\n"
            f"cd_halt_fail {cls.labels['cd_halt_fail']:04x}\n"
            f"cd_unexpected_interrupt {cls.labels['cd_unexpected_interrupt']:04x}\n",
            encoding="ascii",
        )
        cls.rec = _run_probe(cls.probe, cls.rom, str(cls.cue), cls.labels_txt, BUDGET,
                             mode="synthetic", max_apicalls=16, vdc_snapshot=1)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _run_apis(self, cycle):
        run = next((r for r in self.rec.get("RUN", []) if r.get("cycle") == cycle), None)
        self.assertIsNotNone(run, f"missing RUN record for cycle={cycle}")
        apis = [a for a in self.rec.get("APICALL", []) if a.get("cycle") == cycle]
        apis.sort(key=lambda a: a.get("seq", 10**9))
        return run, apis

    def _assert_route(self, cycle):
        run, apis = self._run_apis(cycle)
        self.assertEqual(run.get("reason"), "cd_halt_ok")
        self.assertTrue(run.get("halt_confirmed"))
        self.assertEqual(run.get("apicall_total"), len(ROUTE))
        self.assertEqual(run.get("apicall_coverage"), "complete")
        self.assertTrue(run.get("table_complete"))
        self.assertTrue(run.get("detector_valid_over_full_range"))
        slots = [a.get("slot") for a in apis]
        self.assertEqual(slots, [r["slot"] for r in ROUTE])
        entries = [a.get("entry_pc") for a in apis]
        self.assertEqual(entries, [r["entry_pc"] for r in ROUTE])
        for a, expected in zip(apis, ROUTE):
            self.assertTrue(a.get("return_matches_caller"), (expected, a))
            self.assertEqual(a.get("sp_delta"), 2, (expected, a))
            self.assertIsInstance(a.get("caller_pc"), int)
            # return_pc / A/X/Y/P/S/MPR / return_status may be null depending on
            # probe capture mode; do not overclaim. Core observation is
            # entry+caller+return_match+sp_delta+halt.
        return run, apis

    def test_cold_warm_route_a_c4_off_baseline(self):
        cold_run, cold_apis = self._assert_route("cold")
        warm_run, warm_apis = self._assert_route("warm")
        cold_slots = [a.get("slot") for a in cold_apis]
        warm_slots = [a.get("slot") for a in warm_apis]
        self.assertEqual(cold_slots, warm_slots)
        self.assertEqual(cold_slots, [0x02, 0x33, 0x4A, 0x23, 0x25])
        # Same halt/reason on both cycles.
        self.assertEqual(cold_run.get("reason"), warm_run.get("reason"))
        self.assertEqual(cold_run.get("halt_confirmed"), warm_run.get("halt_confirmed"))
        # Observation is synthetic real-core only; not genuine ABI / retail compat.
        self.assertEqual(len(cold_apis), 5)
        self.assertEqual(len(warm_apis), 5)


if __name__ == "__main__":
    unittest.main()
