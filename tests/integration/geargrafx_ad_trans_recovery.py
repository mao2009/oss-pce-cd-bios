#!/usr/bin/env python3
"""Isolate negative-call bus recovery on synthetic media and pinned Geargrafx.

This diagnostic builds two temporary variants of the project-owned guest: both
skip the routine's entry reset on call C, and one also suppresses the reset
pulse in B's recovery path. The unmodified routine is not a BIOS API. This is
an emulator observation, not a hardware or System Card compatibility claim.
"""
import re
import subprocess
import tempfile
from pathlib import Path

import geargrafx_ad_trans_routine as base
from environment import DEPENDENCIES, executable
from geargrafx_api import compile_probe
from make_cd_image import build_image, sector_payload


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("guest source no longer matches diagnostic transformation")
    return source.replace(old, new, 1)


def variant(source, suppress_recovery):
    entry = "    lda #$02                 ; SCSI bus reset pulse\n"
    source = replace_once(source, entry, "    lda PB_SLOT\n    cmp #16\n    beq :+\n" + entry)
    source = replace_once(source, "    jsr delay\n    lda #PH_MASK\n    sta wmask\n    lda #PH_FREE\n    sta want\n    jsr wait_phase\n    bcc @selecting",
                          "    jsr delay\n:\n    lda #PH_MASK\n    sta wmask\n    lda #PH_FREE\n    sta want\n    jsr wait_phase\n    bcc @selecting")
    if suppress_recovery:
        source = replace_once(source, "recover:\n    lda #0\n    sta ADPCM_DMA\n    lda #$02",
                              "recover:\n    lda #0\n    sta ADPCM_DMA\n    lda #$00")
    return source


def build(directory, source):
    directory.mkdir()
    guest = directory / "routine.s"
    guest.write_text(source, encoding="utf-8")
    objects = []
    for path in (base.ROOT / base.GUEST_SOURCES[0], guest):
        obj = directory / (path.stem + ".o")
        subprocess.run([executable("ca65"), str(path), "-o", str(obj)], check=True)
        objects.append(str(obj))
    bank, labels = directory / "bank.bin", directory / "guest.lbl"
    subprocess.run([executable("ld65"), "-C", str(base.ROOT / base.LINKER_CFG), "-o", str(bank),
                    "-Ln", str(labels), *objects], check=True)
    symbols = {name: int(addr, 16) for addr, name in re.findall(
        r"^al ([0-9A-Fa-f]{6}) \.([A-Za-z_][A-Za-z_0-9]*)$", labels.read_text(), re.M)}
    names = ("cd_entry", "cd_halt_ok", "cd_halt_fail", "cd_unexpected_interrupt", "adt_dma_sector")
    if symbols.get("cd_entry") != 0xF000 or any(name not in symbols for name in names):
        raise ValueError("guest symbols or placement mismatch")
    trace = directory / "trace.txt"
    trace.write_text("".join(f"{name} {symbols[name]:04x}\n" for name in names), encoding="ascii")
    data = bank.read_bytes()
    if len(data) != base.BANK_BYTES:
        raise ValueError("guest bank is not 8 KiB")
    rom = directory / "guest.pce"
    rom.write_bytes(data + b"\xff" * (base.IMAGE_BYTES - len(data)))
    return rom, trace


def judge_mutant(obs):
    """Require the expected failure to occur at the recovery boundary, not elsewhere."""
    block = bytes.fromhex(obs["result_hex"])
    ram = bytes.fromhex(obs["ram_hex"])
    if (obs["reason"] != "cd_halt_ok" or not obs["halt_confirmed"] or
            len(block) != base.OBSERVATION_BYTES or len(ram) != base.RAM_SIZE or
            obs["ram_pre_nonzero"] != 0):
        raise ValueError("mutant did not finish with valid observation")
    if block[8:16] != bytes((11, 7, 0, 0, 0, 1, 0, 0)):
        raise ValueError("mutant B did not report unsuccessful recovery")
    if block[16:24] != bytes((1, 0, 0, 0, 0, 1, 0, 1)):
        raise ValueError("mutant C did not report bus-not-free at entry")
    if (ram[base.DEST_A:base.DEST_A + base.SECTOR] != sector_payload(base.LBA) or
            ram[:base.DEST_A] != bytes(base.DEST_A) or
            ram[base.DEST_A + base.SECTOR:] != bytes(base.RAM_SIZE - base.DEST_A - base.SECTOR)):
        raise ValueError("mutant ADPCM RAM differs from the expected A-only transfer")


def main():
    version = subprocess.run([executable("ca65"), "--version"], capture_output=True, text=True, check=True)
    if DEPENDENCIES["cc65"]["revision"][:9] not in version.stdout + version.stderr:
        raise ValueError("cc65 is not the pinned build")
    source = (base.ROOT / base.GUEST_SOURCES[1]).read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="adt-recovery-") as tmp:
        out = Path(tmp)
        build_image(out / "disc", sectors=16)
        (out / "probe").mkdir()
        probe = compile_probe(out / "probe", source_name=base.PROBE_SOURCE, target_name=base.PROBE_TARGET)
        for name, suppress in (("recovery", False), ("no-recovery-pulse", True)):
            rom, trace = build(out / name, variant(source, suppress))
            obs = base.parse_observation(base.run_probe(probe, rom, out / "disc/oss-pce-cd-test.cue", trace, out))
            if suppress:
                judge_mutant(obs)
            else:
                base.judge(obs)
                base.mutation_test(obs)
            print(f"PASS {name}: steps={obs['steps']}", flush=True)
    print(f"Geargrafx {DEPENDENCIES['geargrafx']['revision']}; synthetic disc, one pinned random seed; "
          "not BIOS ABI or hardware evidence; release_eligible=false")


if __name__ == "__main__":
    main()
