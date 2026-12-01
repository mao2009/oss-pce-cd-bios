#!/usr/bin/env python3
"""Issue #301 pre-step: callee-side preservation of the project-owned adt_dma_sector routine (synthetic only).

src/adt_dma_routine.s (routine) plus src/adt_dma_preserve_boot.s (boot) are project-owned HuC6280 code.
One fixed case, one INTERNAL JSR (never the slot-$11 jump table, never BIOS): LBA 5 -> ADPCM RAM $0100,
1 sector, DMA armed, result slot 0. The boot records PRE/POST A/X/Y/P/SP/carry/MPR0-7 around the call.
Not AD_TRANS ($11), not a System Card compatibility claim; release_eligible=false.
The internal contract is the routine header of src/adt_dma_routine.s.

Documented callee-side preserved set: MPR0-MPR7 unchanged, P.I=1 and P.D=0 preserved, SP balanced.
A/X/Y are clobbered by contract: recorded in both blocks, required only in PRE (fixed setup) and in
POST for A (result code 0). POST X/Y are observed, never pinned.

Modes (run manually, not wired into the Makefile; TOOLS_DIR must point at the pinned tools):
  python3 tests/integration/geargrafx_ad_trans_preserve.py --out build/ad-trans-preserve
      Build the guest (pinned cc65), run the probe once, judge the raw observation, run the mutation tests, write manifest.json.
  python3 tests/integration/geargrafx_ad_trans_preserve.py --out build/ad-trans-preserve --verify
      Re-judge the saved raw observation and re-run the mutation tests. Makes no call to the core.
  python3 tests/integration/geargrafx_ad_trans_preserve.py --selftest
      Judge and mutation table only, on an observation built from the contract (no cc65, no core). Not evidence of the core.
The raw stdout and the core build are GPL-linked execution outputs: keep them under build/ and never publish them.
"""
import argparse
import copy
import hashlib
import json
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "tools"))
from environment import DEPENDENCIES, executable  # noqa: E402
from geargrafx_api import compile_probe  # noqa: E402
from make_cd_image import BIN_NAME, build_image, sector_payload  # noqa: E402

BANK_BASE, BANK_BYTES, IMAGE_BYTES = 0xE000, 0x2000, 256 * 1024
LBA, SECTOR, RAM_SIZE = 5, 2048, 0x10000
DEST = 0x0100
MAX_STEPS = 30_000_000
# Boot first: cd_entry must land at $F000 (the BOOT segment starts with it), the routine follows.
GUEST_SOURCES = ("src/adt_dma_preserve_boot.s", "src/adt_dma_routine.s")
LINKER_CFG = "tests/fixtures/ad_trans_routine_guest.cfg"
PROBE_SOURCE = "geargrafx_ad_trans_preserve_probe.cpp"
PROBE_TARGET = "ad-trans-preserve-probe"
JUDGE_NAME = "ad-trans-preserve-judge-v1"
SCHEMA = "ad-trans-preserve-manifest-v1"
EXPECTED_OBSERVATION_KIND = "REAL_CORE_DEVICE_LAYER_PROJECT_GUEST_INTERNAL_JSR"
EXPECTED_DISC = "SYNTHETIC"
EXPECTED_SLOT_CONNECTION = "NONE_INTERNAL_JSR_ONLY"
DEFAULT_OUT = ROOT / "build" / "ad-trans-preserve"
DISC_RECIPE = "tools/make_cd_image.py build_image(sectors=16); guest reads LBA 5 = sector_payload(5)"

# 96-byte dump at $2300: result slot 0-7, zeroes 8-63, PRE record 64-79, POST record 80-95.
# Each 16-byte record: [A, X, Y, P, SP, carry, MPR0..MPR7, pad, pad].
DUMP_BYTES, RES_OFF, PRE_OFF, POST_OFF = 96, 0, 64, 80
PRE_A, PRE_X, PRE_Y, PRE_SP = 0xA5, 0x5A, 0x3C, 0xFF
PRE_MPR = (0xFF, 0xF8, 0x01, 0x02, 0x1F, 0x03, 0x04, 0x00)
FLAG_I, FLAG_D = 0x04, 0x08  # HuC6280 P: I=$04 must stay set (SEI), D=$08 must stay clear (CLD)
STAT_WRITE_SLOT_BUSY = 0x04  # ADPCM_STAT bit2: must be clear at return (the DMA drained the sector)
EXPECTED_RESULT = (0, 9, 0, 0, 0, 1, 1)  # code, stage, sst, smsg, dma, bus_ok, arm
WRITE_ADDRESS_END = DEST + SECTOR


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_guest(directory: Path):
    """Assemble and link the boot and the routine with the pinned cc65. Returns (rom_bytes, symbols, ca65_version)."""
    ca65, ld65 = executable("ca65"), executable("ld65")
    version = subprocess.run([ca65, "--version"], check=True, capture_output=True, text=True)
    if DEPENDENCIES["cc65"]["revision"][:9] not in version.stdout + version.stderr:
        raise ValueError("cc65 does not report the pinned build ID")
    directory.mkdir(parents=True, exist_ok=True)
    objects = []
    for source in GUEST_SOURCES:
        obj = directory / (Path(source).stem + ".o")
        subprocess.run([ca65, str(ROOT / source), "-o", str(obj)], check=True)
        objects.append(str(obj))
    bank, labels = directory / "bank0.bin", directory / "guest.lbl"
    subprocess.run([ld65, "-C", str(ROOT / LINKER_CFG), "-o", str(bank), "-Ln", str(labels),
                    "-m", str(directory / "guest.map"), *objects], check=True)
    body = bank.read_bytes()
    if len(body) != BANK_BYTES:
        raise ValueError("guest bank is not 8 KiB")
    symbols = {}
    for address, name in re.findall(r"^al ([0-9A-Fa-f]{6}) \.([A-Za-z_][A-Za-z_0-9]*)$", labels.read_text(), re.M):
        symbols[name] = int(address, 16)
    needed = ("cd_entry", "cd_halt_ok", "cd_halt_fail", "cd_unexpected_interrupt", "adt_dma_sector")
    if any(name not in symbols for name in needed) or symbols["cd_entry"] != 0xF000:
        raise ValueError("guest symbols or placement mismatch")
    (directory / "trace-labels.txt").write_text(
        "".join(f"{name} {symbols[name]:04x}\n" for name in needed), encoding="ascii")
    version_line = version.stdout.splitlines()[0] if version.stdout else version.stderr.splitlines()[0]
    return body + b"\xff" * (IMAGE_BYTES - BANK_BYTES), symbols, version_line


def run_probe(probe: Path, rom: Path, cue: Path, labels: Path, cwd: Path) -> bytes:
    """Run the probe once and return its complete stdout bytes (the raw observation).
    The core echoes the paths it loads into stdout, so they are passed relative to cwd (the artifact directory):
    absolute paths would make the raw bytes, and raw_sha256, depend on where the artifacts were written."""
    args = [str(p.relative_to(cwd)) for p in (rom, cue, labels)]
    result = subprocess.run([str(probe), *args, str(MAX_STEPS)], cwd=cwd, capture_output=True, timeout=3600)
    if result.returncode != 0:
        raise ValueError(f"probe exit {result.returncode}: {result.stderr[-300:].decode('utf-8', 'replace')}")
    return result.stdout


def parse_observation(raw: bytes) -> dict:
    """The raw stdout must contain exactly one line starting with '{'; that line is the observation."""
    lines = [line for line in raw.split(b"\n") if line.startswith(b"{")]
    if len(lines) != 1:
        raise ValueError("probe stdout must contain exactly one observation line")
    return json.loads(lines[0].decode("utf-8"))


class CheckError(ValueError):
    """A judge refusal that names the check which fired. The mutation test asserts this exact id."""

    def __init__(self, check: str, message: str):
        super().__init__(message)
        self.check = check


def _require(condition: bool, check: str, message: str) -> None:
    if not condition:
        raise CheckError(check, message)


def _record(block: bytes) -> dict:
    return {"a": block[0], "x": block[1], "y": block[2], "p": block[3], "sp": block[4],
            "carry": block[5], "mpr": list(block[6:14])}


def judge(obs: dict) -> str:
    """Judge the one observation. The expected values are recomputed here from the contract, not read from the guest."""
    _require(type(obs) is dict and type(obs.get("halt_confirmed")) is bool and type(obs.get("adpcm")) is dict,
             "malformed", "malformed observation")
    result = bytes.fromhex(obs["result_hex"])
    ram = bytes.fromhex(obs["ram_hex"])
    adpcm = obs["adpcm"]
    _require(len(result) == DUMP_BYTES and len(ram) == RAM_SIZE, "block_size", "wrong block sizes")
    _require(obs["ram_pre_nonzero"] == 0, "ram_pre_zero", "ADPCM RAM was not zero before the guest ran")
    _require(type(obs.get("steps")) is int and 0 < obs["steps"] <= MAX_STEPS, "steps_bound",
             f"step count {obs.get('steps')!r} is not within the bound (0, {MAX_STEPS}]")
    _require(obs["reason"] == "cd_halt_ok" and obs["halt_confirmed"], "halt_ok",
             f"guest did not reach cd_halt_ok ({obs['reason']})")
    slot = result[RES_OFF:RES_OFF + 8]
    code, stage, sst, msg, dma, bus_ok, arm = EXPECTED_RESULT
    _require(slot[0] == code, "result_code", f"result code {slot[0]} != {code}")
    _require(slot[1] == stage, "result_stage", f"stage {slot[1]} != {stage}")
    _require(slot[2] == sst and slot[3] == msg, "result_scsi", "SCSI status/message differs")
    _require(slot[4] == dma, "result_dma", f"ADPCM_DMA at return is {slot[4]}")
    _require(slot[6] == bus_ok, "result_bus_ok", f"bus_ok {slot[6]} != {bus_ok}")
    _require(slot[7] == arm, "result_arm", f"arm echo {slot[7]} != {arm}")
    _require((slot[5] & STAT_WRITE_SLOT_BUSY) == 0, "result_stat",
             f"ADPCM_STAT at return is {slot[5]:#04x} (write slot busy)")
    _require(bytes(result[8:PRE_OFF]) == bytes(PRE_OFF - 8), "dump_gap_zero",
             "dump bytes between the result slot and PRE are not zero")
    pre, post = _record(result[PRE_OFF:PRE_OFF + 16]), _record(result[POST_OFF:POST_OFF + 16])
    _require(result[PRE_OFF + 14] == 0 and result[PRE_OFF + 15] == 0
             and result[POST_OFF + 14] == 0 and result[POST_OFF + 15] == 0, "record_pad_zero",
             "record pad bytes are not zero")
    _require(pre["a"] == PRE_A and pre["x"] == PRE_X and pre["y"] == PRE_Y, "pre_regs",
             "PRE A/X/Y differ from the fixed pre-call setup")
    _require(pre["sp"] == PRE_SP, "pre_sp", f"PRE SP {pre['sp']:#04x} != {PRE_SP:#04x}")
    _require(pre["carry"] == 0, "pre_carry", "PRE carry is not 0")
    _require(pre["mpr"] == list(PRE_MPR), "pre_mpr", f"PRE MPRs {pre['mpr']} != {list(PRE_MPR)}")
    _require((pre["p"] & FLAG_I) != 0 and (pre["p"] & FLAG_D) == 0, "pre_p",
             f"PRE P {pre['p']:#04x} does not have I set and D clear")
    _require(post["a"] == 0, "post_a", f"POST A (returned code) {post['a']} != 0")
    _require(post["carry"] == 0, "post_carry", "POST carry is set while the result code is 0")
    _require(post["mpr"] == pre["mpr"], "regs_mpr",
             f"POST MPRs {post['mpr']} differ from PRE {pre['mpr']} (callee must preserve MPR0-7)")
    _require(post["sp"] == pre["sp"], "regs_sp",
             f"POST SP {post['sp']:#04x} != PRE SP {pre['sp']:#04x} (callee stack must balance)")
    _require((post["p"] & FLAG_I) != 0 and (post["p"] & FLAG_D) == 0, "regs_p",
             f"POST P {post['p']:#04x} does not preserve I set and D clear")
    sector = sector_payload(LBA)
    _require(ram[DEST:DEST + SECTOR] == sector, "ram_sector",
             "ADPCM RAM at $0100 differs from the sector image")
    _require(ram[:DEST] == bytes(DEST), "ram_before_zero", "ADPCM RAM changed before $0100")
    _require(ram[DEST + SECTOR:] == bytes(RAM_SIZE - DEST - SECTOR), "ram_tail_zero",
             "ADPCM RAM changed after the transferred sector")
    _require(adpcm["write_address"] == WRITE_ADDRESS_END, "adpcm_write_address",
             f"write pointer {adpcm['write_address']:#x} is not {WRITE_ADDRESS_END:#x}")
    _require(adpcm["dma"] == 0, "adpcm_dma_off", "ADPCM DMA still armed at the end")
    return "PASS_ADT_PRESERVE_SINGLE_CALL"


def _patch_result(offset, value):
    def mutate(obs):
        block = bytearray.fromhex(obs["result_hex"])
        block[RES_OFF + offset] = value
        obs["result_hex"] = block.hex()
    return mutate


def _swap_post_mpr(first, second):
    def mutate(obs):
        block = bytearray.fromhex(obs["result_hex"])
        first_index, second_index = POST_OFF + 6 + first, POST_OFF + 6 + second
        block[first_index], block[second_index] = block[second_index], block[first_index]
        obs["result_hex"] = block.hex()
    return mutate


def _set_pre_mpr(index, value):
    def mutate(obs):
        block = bytearray.fromhex(obs["result_hex"])
        block[PRE_OFF + 6 + index] = value
        obs["result_hex"] = block.hex()
    return mutate


def _flip_post_p(bit):
    def mutate(obs):
        block = bytearray.fromhex(obs["result_hex"])
        block[POST_OFF + 3] ^= bit
        obs["result_hex"] = block.hex()
    return mutate


def _flip_ram(offset):
    def mutate(obs):
        ram = bytearray.fromhex(obs["ram_hex"])
        ram[offset] ^= 0x01
        obs["ram_hex"] = ram.hex()
    return mutate


def _set_ram(offset, value):
    def mutate(obs):
        ram = bytearray.fromhex(obs["ram_hex"])
        ram[offset] = value
        obs["ram_hex"] = ram.hex()
    return mutate


def _set_field(field, value):
    def mutate(obs):
        obs["adpcm"][field] = value
    return mutate


def _set_reason(value):
    def mutate(obs):
        obs["reason"] = value
        obs["halt_confirmed"] = False
    return mutate


# (name, forgery, check id that must refuse it). Each forgery must change the observation and be refused by exactly that check.
MUTATIONS = (
    ("result-code-flip", _patch_result(0, 6), "result_code"),
    ("result-stage-flip", _patch_result(1, 7), "result_stage"),
    ("reg-restore-swap", _swap_post_mpr(1, 2), "regs_mpr"),
    ("pre-mpr-forged", _set_pre_mpr(0, 0x00), "pre_mpr"),
    ("post-p-flags-flip", _flip_post_p(FLAG_I), "regs_p"),
    ("ram-sector-flip", _flip_ram(DEST + 5), "ram_sector"),
    ("ram-tail-write", _set_ram(DEST + SECTOR, 0x5A), "ram_tail_zero"),
    ("write-address-forged", _set_field("write_address", DEST), "adpcm_write_address"),
    ("reason-code-swap", _set_reason("cd_halt_fail"), "halt_ok"),
)


def mutation_test(base: dict) -> dict:
    """Judge the unmodified observation, then require each forgery to be refused by its declared check id."""
    expected = [check for _, _, check in MUTATIONS]
    if len(set(expected)) != len(expected):
        raise ValueError("mutation test invalid: declared check ids are not distinct")
    judge(copy.deepcopy(base))  # sanity: the unmodified observation must pass
    table = {}
    for name, forge, check in MUTATIONS:
        forged = copy.deepcopy(base)
        forge(forged)
        if forged == base:
            raise ValueError(f"mutation test invalid: {name} did not change the observation")
        try:
            judge(forged)
        except CheckError as error:
            if error.check != check:
                raise ValueError(f"mutation test FAILED: {name} refused by {error.check}, expected {check}") from error
            table[name] = check
            continue
        raise ValueError(f"mutation test FAILED: {name} observation accepted")
    return table


def contract_observation() -> dict:
    """Observation built from the contract, for --selftest only. It is not core output."""
    sector = sector_payload(LBA)
    result = bytearray(DUMP_BYTES)
    result[RES_OFF:RES_OFF + 8] = bytes([0, 9, 0, 0, 0, 0, 1, 1])
    pre = bytes([PRE_A, PRE_X, PRE_Y, FLAG_I | 0x20, PRE_SP, 0, *PRE_MPR, 0, 0])
    post = bytes([0, 0x12, 0x34, FLAG_I | 0x20, PRE_SP, 0, *PRE_MPR, 0, 0])
    result[PRE_OFF:PRE_OFF + 16] = pre
    result[POST_OFF:POST_OFF + 16] = post
    ram = bytearray(RAM_SIZE)
    ram[DEST:DEST + SECTOR] = sector
    return {"reason": "cd_halt_ok", "halt_confirmed": True, "steps": 1000, "pc": 0, "ram_pre_nonzero": 0,
            "ram_post_nonzero": SECTOR, "adpcm": {"control": 0, "dma": 0, "status": 0, "playing": 0,
                                                 "address": 0, "write_address": WRITE_ADDRESS_END,
                                                 "read_address": 0, "length": 0},
            "result_hex": bytes(result).hex(), "ram_hex": bytes(ram).hex()}


def selftest() -> int:
    base = contract_observation()
    verdict = judge(base)
    table = mutation_test(base)
    print(f"SELFTEST PASS {verdict}: judge accepts the contract observation; {len(table)} forgeries refused by their declared checks")
    print("LIMIT: judge and mutation table only; no core run, not evidence of the guest.")
    return 0


def run(out: Path, argv: list) -> int:
    raw_dir, rom_dir = out / "raw", out / "rom"
    raw_dir.mkdir(parents=True, exist_ok=True)
    rom_dir.mkdir(parents=True, exist_ok=True)
    rom, symbols, cc65_version = build_guest(out / "guest")
    disc = build_image(out / "disc", sectors=16)
    cue = out / "disc" / "oss-pce-cd-test.cue"
    (out / "probe").mkdir(parents=True, exist_ok=True)
    probe = compile_probe(out / "probe", source_name=PROBE_SOURCE, target_name=PROBE_TARGET)
    labels = out / "guest" / "trace-labels.txt"  # name hex pairs, as the probe reads them
    (rom_dir / "preserve.pce").write_bytes(rom)
    raw = run_probe(probe, rom_dir / "preserve.pce", cue, labels, cwd=out)
    raw_path = raw_dir / "preserve.stdout"
    raw_path.write_bytes(raw)
    obs = parse_observation(raw)
    verdict = judge(obs)
    mutation_checks = mutation_test(obs)
    manifest = {
        "schema": SCHEMA, "judge": JUDGE_NAME, "release_eligible": False,
        "observation_kind": EXPECTED_OBSERVATION_KIND, "disc": EXPECTED_DISC,
        "slot_connection": EXPECTED_SLOT_CONNECTION,
        "verdict": verdict, "reason": obs["reason"], "steps": obs["steps"],
        "raw_file": "raw/preserve.stdout", "raw_sha256": sha256_hex(raw),
        "rom_file": "rom/preserve.pce", "rom_sha256": sha256_hex(rom),
        "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
        "geargrafx_source_sha256": DEPENDENCIES["geargrafx"]["sha256"],
        "probe_binary_sha256": hashlib.sha256(probe.read_bytes()).hexdigest(),
        "probe_source_sha256": sha256_hex((ROOT / "tests/integration" / PROBE_SOURCE).read_bytes()),
        "guest_sources_sha256": {src: sha256_hex((ROOT / src).read_bytes()) for src in GUEST_SOURCES},
        "linker_cfg_sha256": sha256_hex((ROOT / LINKER_CFG).read_bytes()),
        "driver_sha256": sha256_hex(Path(__file__).read_bytes()),
        "cc65": cc65_version, "disc_recipe": DISC_RECIPE, "disc_bin_sha256": disc["bin_sha256"],
        "max_steps": MAX_STEPS,
        "command": "python3 tests/integration/geargrafx_ad_trans_preserve.py " + " ".join(argv),
        "verify_command": "python3 tests/integration/geargrafx_ad_trans_preserve.py --out build/ad-trans-preserve --verify",
        "environment": {"python": sys.version.split()[0], "platform": platform.platform()},
        "mutations": len(MUTATIONS), "mutation_checks": mutation_checks,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print("EVIDENCE " + json.dumps({"verdict": verdict, "raw_sha256": manifest["raw_sha256"],
                                     "reason": obs["reason"], "steps": obs["steps"],
                                     "result_hex": obs["result_hex"][:64], "release_eligible": False}, sort_keys=True))
    print(f"MANIFEST {out / 'manifest.json'} sha256={sha256_hex((out / 'manifest.json').read_bytes())}")
    print(f"PASS issue-301 pre-step preservation: {len(mutation_checks)} forgeries refused by their declared checks")
    print("LIMIT: device-layer observation of the pinned core only; internal JSR, not slot-$11, not AD_TRANS ($11), not BIOS; release_eligible=false.")
    return 0


def _expect(label: str, recorded, recomputed) -> None:
    if recorded != recomputed:
        raise ValueError(f"{label}: recorded {recorded!r} does not match recomputed {recomputed!r}")


def _check_guest_sources(recorded) -> None:
    # R1-2: the key set must be EXACTLY the pinned GUEST_SOURCES. Iterating only the recorded
    # entries lets a deleted entry bypass verification, so missing/extra/wrong-type entries fail here.
    if type(recorded) is not dict:
        raise ValueError(f"guest_sources_sha256 must be an object, got {type(recorded).__name__}")
    if set(recorded.keys()) != set(GUEST_SOURCES):
        raise ValueError(f"guest_sources_sha256 keys {sorted(recorded.keys())} != pinned {sorted(GUEST_SOURCES)}")
    for src in GUEST_SOURCES:
        digest = recorded[src]
        if type(digest) is not str:
            raise ValueError(f"guest_sources_sha256[{src}] must be a hex string")
        _expect(f"guest_sources_sha256[{src}]", digest, sha256_hex((ROOT / src).read_bytes()))


def verify(out: Path) -> int:
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema") != SCHEMA or manifest.get("judge") != JUDGE_NAME:
        raise ValueError("manifest schema or judge mismatch")
    if manifest.get("release_eligible") is not False:
        raise ValueError("manifest must keep release_eligible=false")
    _expect("observation_kind", manifest.get("observation_kind"), EXPECTED_OBSERVATION_KIND)
    _expect("disc", manifest.get("disc"), EXPECTED_DISC)
    _expect("slot_connection", manifest.get("slot_connection"), EXPECTED_SLOT_CONNECTION)
    if manifest["driver_sha256"] != sha256_hex(Path(__file__).read_bytes()):
        raise ValueError("driver_sha256 differs from the working tree")
    _check_guest_sources(manifest.get("guest_sources_sha256"))
    if manifest["linker_cfg_sha256"] != sha256_hex((ROOT / LINKER_CFG).read_bytes()):
        raise ValueError("linker cfg differs from the recorded one")
    if manifest["probe_source_sha256"] != sha256_hex((ROOT / "tests/integration" / PROBE_SOURCE).read_bytes()):
        raise ValueError("probe source differs from the recorded one")
    _expect("geargrafx_revision", manifest.get("geargrafx_revision"), DEPENDENCIES["geargrafx"]["revision"])
    _expect("geargrafx_source_sha256", manifest.get("geargrafx_source_sha256"),
            DEPENDENCIES["geargrafx"]["sha256"])
    _expect("disc_recipe", manifest.get("disc_recipe"), DISC_RECIPE)
    _expect("max_steps", manifest.get("max_steps"), MAX_STEPS)
    # Disc: regenerate the synthetic image from the recipe in a scratch directory (deterministic
    # generation) and compare with both the manifest digest and the on-disk BIN.
    with tempfile.TemporaryDirectory() as scratch:
        regenerated = build_image(Path(scratch), sectors=16)["bin_sha256"]
    _expect("disc_bin_sha256 (recipe)", manifest.get("disc_bin_sha256"), regenerated)
    _expect("disc_bin_sha256 (on disk)", manifest.get("disc_bin_sha256"),
            sha256_hex((out / "disc" / BIN_NAME).read_bytes()))
    if sha256_hex((out / manifest["rom_file"]).read_bytes()) != manifest["rom_sha256"]:
        raise ValueError("ROM does not match its recorded sha256")
    if sha256_hex((out / "probe" / PROBE_TARGET).read_bytes()) != manifest["probe_binary_sha256"]:
        raise ValueError("probe binary does not match its recorded sha256")
    raw = (out / manifest["raw_file"]).read_bytes()
    if sha256_hex(raw) != manifest["raw_sha256"]:
        raise ValueError("raw observation does not match its recorded sha256 (modified?)")
    obs = parse_observation(raw)
    if judge(obs) != manifest["verdict"]:
        raise ValueError("recomputed verdict differs from the manifest")
    mutation_test(obs)
    print(f"VERIFY PASS {out / 'manifest.json'}: sources, core pin, disc recipe+digest, raw observation "
          f"match, verdict re-judged, {len(MUTATIONS)} forgeries refused by their declared checks; no core call")
    return 0


def main(argv=None):
    args_list = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description="Issue #301 pre-step preservation real-core driver")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="artifact directory (default build/ad-trans-preserve)")
    parser.add_argument("--verify", action="store_true", help="re-judge saved raw observation; no core run")
    parser.add_argument("--selftest", action="store_true", help="judge and mutation table only; no cc65, no core")
    args = parser.parse_args(args_list)
    if args.selftest:
        return selftest()
    out = args.out.resolve()
    if args.verify:
        return verify(out)
    return run(out, args_list)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, json.JSONDecodeError) as error:
        print(f"FAIL issue-301 ADPCM preservation: {error}", file=sys.stderr)
        raise SystemExit(1) from error
