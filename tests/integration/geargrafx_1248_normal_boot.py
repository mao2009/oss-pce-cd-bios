"""Issue #1248: real-core (pinned Geargrafx) evidence for the normal DEV boot logo.

Reuses the existing geargrafx_api compile_probe/load path and the
geargrafx_1248_logo_probe.cpp stepping pattern (no new emulator framework).
Boots the normal DEV ROM from reset, captures PC/SP/MPR1/MPR6/P at the logo
checkpoints, dumps VRAM (word-addressed) and VCE palette (internal-state
reads via the core's GetVRAM/GetColorTable accessors, not guest readback),
and hashes the framebuffer at stable frames. Also runs D=0/D=1 stub variants
and a D=1 no-CLD mutant (verification-only ROM patches, never committed as
fixtures). No ./rom/ access; no-media HuCARD load only.

Run with TOOLS_DIR pointing at the pinned tool cache.
Exit 0 = all scenarios match their expectations; 3 = BLOCKED (tool missing).
"""
import argparse
import hashlib
import json
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

STUB_ADDR = 0xE800  # $FF overlay window in bank0 (file offset $0800)
WRAPPER_RET_OFF = 13  # JSR $C000 at wrapper+10, returns at wrapper+13


def parse_expected():
    text = (ROOT / "src/branding/logo_data.inc").read_text(encoding="utf-8")
    def section(label):
        body = text.split(label + ":")[1]
        body = re.split(r"\nlogo_|\Z", body)[0]
        return body
    def words(body):
        return [int(w, 16) for m in re.finditer(r"\.word([^\n]*)", body) for w in re.findall(r"\$([0-9A-Fa-f]+)", m.group(1))]
    def byt(body):
        return [int(w, 16) for m in re.finditer(r"\.byte([^\n]*)", body) for w in re.findall(r"\$([0-9A-Fa-f]+)", m.group(1))]
    pal = words(section("logo_palette"))
    tiles_b = byt(section("logo_tiles"))
    bat = words(section("logo_bat"))
    assert len(pal) == 16 and len(tiles_b) == 2816 and len(bat) == 256, (len(pal), len(tiles_b), len(bat))
    exp_tiles = list(struct.unpack("<1408H", bytes(tiles_b)))
    # Display routine biases bare converter tile indices by pattern $100
    # (tiles at VRAM word $1000); padding/clear name the blank tile, also biased.
    bias = 0x100
    exp_bat = []
    for r in range(16):
        exp_bat += [e + bias for e in bat[r * 16:(r + 1) * 16]] + [bias] * 16
    exp_bat += [bias] * 512
    return pal, exp_tiles, exp_bat


def compare_vram(got_bat, got_tiles, exp):
    epal, etiles, ebat = exp
    def cnt(got, want):
        m = sum(1 for a, b in zip(got, want) if a == b)
        return m, len(want) - m
    bm, bx = cnt(got_bat, ebat)
    tm, tx = cnt(got_tiles, etiles)
    def h(words):
        return hashlib.sha256(struct.pack(f"<{len(words)}H", *words)).hexdigest()
    return {"bat_matched": bm, "bat_mismatched": bx, "bat_sha256": h(got_bat), "exp_bat_sha256": h(ebat),
            "tile_matched": tm, "tile_mismatched": tx, "tile_sha256": h(got_tiles), "exp_tile_sha256": h(etiles)}


def judge_scenario(o, exp, want_match, idle_pc, expected_ax):
    """Judge one parsed probe response; return the observation record.

    The rendered image and the CPU stop are judged separately and both must
    hold: exactly one DONE record with reached_idle=true (and the logo
    checkpoints seen), exactly one idle_loop checkpoint at the linked stop
    address, and the expected A/X there. Raises ValueError otherwise.
    """
    done = o.get("DONE")
    if not isinstance(done, list) or len(done) != 1:
        raise ValueError(f"DONE record must be present exactly once: {done!r}")
    done = done[0]
    if done.get("reached_idle") is not True:
        raise ValueError(f"probe did not reach the stop address: {done}")
    for key in ("seen_wrapper", "seen_main", "seen_mainret"):
        if done.get(key) is not True:
            raise ValueError(f"probe missed logo checkpoint {key}: {done}")
    if not o.get("VRAM") or len(o["VRAM"]) != 1:
        raise ValueError(f"VRAM record must be present exactly once: {o.get('VRAM')!r}")
    v = o["VRAM"][0]
    got_bat = [int(v["bat_words_hex"][i:i + 4], 16) for i in range(0, 4096, 4)]
    got_tiles = [int(v["tile_words_hex"][i:i + 4], 16) for i in range(0, 5632, 4)]
    cmp_ = compare_vram(got_bat, got_tiles, exp)
    if not o.get("PALETTE") or len(o["PALETTE"]) != 1:
        raise ValueError(f"PALETTE record must be present exactly once: {o.get('PALETTE')!r}")
    pal_ok = o["PALETTE"][0]["words"] == exp[0]
    frames = o.get("FRAME", [])
    stable = len(frames) == 2 and frames[0]["fnv1a64"] == frames[1]["fnv1a64"]
    ok_vram = cmp_["bat_mismatched"] == 0 and cmp_["tile_mismatched"] == 0
    # mutant (want_match=False) expects only the BAT mismatch: palette and
    # tiles are unaffected by dropping CLD, and its frame must still be stable.
    frame_ok = stable and (not want_match or (frames and frames[0]["nonzero_bytes"] > 0))
    verdict = (ok_vram == want_match) and (pal_ok or not want_match) and frame_ok
    if not verdict:
        raise ValueError(f"logo observation mismatch: vram_ok={ok_vram} want_match={want_match} "
                         f"pal_ok={pal_ok} frame_stable={stable}")
    idle = [c for c in o.get("CKPT", []) if c.get("name") == "idle_loop"]
    if len(idle) != 1:
        raise ValueError(f"idle_loop checkpoint must be present exactly once: {idle!r}")
    idle = idle[0]
    if idle["pc"] != idle_pc:
        raise ValueError(f"stopped at PC ${idle['pc']:04X}, expected ${idle_pc:04X}")
    if expected_ax is not None and (idle["a"], idle["x"]) != expected_ax:
        raise ValueError(f"stop A/X = ${idle['a']:02X}/${idle['x']:02X}, expected "
                         f"${expected_ax[0]:02X}/${expected_ax[1]:02X}")
    return {"verdict": verdict, "cmp": cmp_, "pal_ok": pal_ok, "stable": stable, "idle": idle}


def run_probe(probe, rom_path, wrapper, idle, max_steps=400000):
    frame_path = rom_path.with_suffix(".framebin")
    cmd = [str(probe), str(rom_path), f"{wrapper:04x}", f"{idle:04x}", str(max_steps), "3", str(frame_path)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError(f"probe exit {r.returncode}: {r.stderr[-500:]}")
    out = {}
    for line in r.stdout.splitlines():
        tag, _, body = line.partition(" ")
        if tag in ("CKPT", "FRAME", "VRAM", "PALETTE", "DONE"):
            out.setdefault(tag, []).append(json.loads(body))
    return out


def stub_rom(base, sed):
    """Replace reset vector with stub at $E800: [SED|CLD] SP/MPR1 setup, JSR wrapper, BRA self."""
    rom = bytearray(base)
    labels = {}
    code = bytearray()
    code += bytes([0x78])             # SEI
    code += bytes([0xF8 if sed else 0xD8])  # SED / CLD
    code += bytes([0xA9, 0xF8, 0x53, 0x02])  # LDA #$F8 TAM #$02 (MPR1)
    code += bytes([0xA2, 0xFF, 0x9A])        # LDX #$FF TXS
    # JSR wrapper appended by caller patch; placeholder filled below.
    return rom, code


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", default="debug")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    from geargrafx_api import compile_probe, load_probe_build_record
    from core_provenance import identify_core

    dev = ROOT / "build" / args.mode / "bios-dev"
    rom_path = dev / "dev-only-not-compatible-syscard3.pce"
    base = rom_path.read_bytes()
    lbl = {}
    for m in re.finditer(r"^al ([0-9A-Fa-f]{6}) \.(\w+)$", (dev / "dev.lbl").read_text(), re.M):
        lbl[m.group(2)] = int(m.group(1), 16)
    wrapper = lbl["logo_display_call"]
    reset = int.from_bytes(base[0x1FFE:0x2000], "little")
    # Issue #1274: the normal DEV boot now JMPs to its continuation after the
    # logo, so "reset+11" is no longer a stop loop. Stop at the continuation's
    # safe park (dev_media_halt; this HuCard run has no CD media) instead.
    idle = reset + 11
    if base[reset - 0xE000 + 11] == 0x4C:
        idle = lbl["dev_media_halt"]
    exp = parse_expected()

    outdir = ROOT / "build" / args.mode / "1248-logo-realcore"
    outdir.mkdir(parents=True, exist_ok=True)
    try:
        probe = compile_probe(outdir, source_name="geargrafx_1248_logo_probe.cpp", target_name="geargrafx-1248-logo-probe")
        linked = load_probe_build_record(probe)
    except (OSError, ValueError) as e:
        print(f"BLOCKED: probe build/provenance: {e}")
        return 3
    print("core:", identify_core(core_path=probe, linked_artifacts=linked))
    print(f"ROM sha256={hashlib.sha256(base).hexdigest()} wrapper=${wrapper:04X} reset=${reset:04X} idle=${idle:04X}")

    results = {}

    def scenario(name, rom_bytes, wrap, idle_pc, want_match, expected_ax):
        p = outdir / f"{name}.pce"
        p.write_bytes(rom_bytes)
        o = run_probe(probe, p, wrap, idle_pc)
        j = judge_scenario(o, exp, want_match, idle_pc, expected_ax)
        cmp_, frames = j["cmp"], o.get("FRAME", [])
        print(f"[{name}] verdict_match={j['verdict']} want_match={want_match} bat={cmp_['bat_matched']}/{cmp_['bat_matched']+cmp_['bat_mismatched']} "
              f"tiles={cmp_['tile_matched']}/{cmp_['tile_matched']+cmp_['tile_mismatched']} pal_ok={j['pal_ok']} frame_stable={j['stable']} frame={frames[0]['fnv1a64'] if frames else '-'} nonzero={frames[0]['nonzero_bytes'] if frames else '-'}")
        print(f"[{name}] bat_sha={cmp_['bat_sha256']} exp={cmp_['exp_bat_sha256']}")
        print(f"[{name}] tile_sha={cmp_['tile_sha256']} exp={cmp_['exp_tile_sha256']}")
        for c in o.get("CKPT", []):
            print(f"[{name}] CKPT {c['name']} step={c['step']} pc=${c['pc']:04X} sp=${c['sp']:02X} mpr1=${c['mpr'][1]:02X} mpr6=${c['mpr'][6]:02X} p=${c['p']:02X} a=${c['a']:02X} x=${c['x']:02X} y=${c['y']:02X}")
        print(f"[{name}] DONE {o.get('DONE')}")
        results[name] = {"ok": j["verdict"], "cmp": cmp_, "pal_ok": j["pal_ok"], "stable": j["stable"],
                         "idle": j["idle"], "ckpts": o.get("CKPT"), "frames": frames}
        return j["verdict"]

    all_ok = True
    all_ok &= scenario("normal", base, wrapper, idle, True, (0x03, 0x03))

    # D=0 / D=1 stub variants (stub calls the real wrapper from reset).
    for sed, nm, mutant in ((False, "d0", False), (True, "d1", False), (True, "d1_noCLD_mutant", True)):
        rom, code = stub_rom(base, sed)
        code += bytes([0x20, wrapper & 0xFF, wrapper >> 8])
        idle_pc = STUB_ADDR + len(code)
        code += bytes([0x80, 0xFE])
        rom[0x800:0x800 + len(code)] = code
        rom[0x1FFE:0x2000] = STUB_ADDR.to_bytes(2, "little")
        if mutant:
            off = 7 * 8192 + 1
            assert rom[off] == 0xD8, f"CLD opcode expected at bank7+1, got {rom[off]:02X}"
            rom[off] = 0xEA  # NOP replaces CLD
        all_ok &= scenario(nm, bytes(rom), wrapper, idle_pc, want_match=not mutant, expected_ax=(0xF8, 0xFF))

    print("RESULT:", "PASS" if all_ok else "FAIL")
    print("SUMMARY_JSON:", json.dumps({k: {"ok": v["ok"], "bat_mismatched": v["cmp"]["bat_mismatched"],
          "tile_mismatched": v["cmp"]["tile_mismatched"], "pal_ok": v["pal_ok"], "stable": v["stable"]} for k, v in results.items()}))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
