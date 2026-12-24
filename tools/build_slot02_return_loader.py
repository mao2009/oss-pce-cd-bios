#!/usr/bin/env python3
"""Build the DEV-only slot-$02 RETURNING experiment loader (Issue #756).

NOT a compatible System Card BIOS. NOT CD_BASE. NOT a BIOS ABI.
NOT release eligible. SIMULATED/CONDITIONAL observation only.

Method: build a NORMAL loader BIOS with tools/build_dev_ipl_loader_bios.py
(byte-identical pipeline, same pinned cc65), then binary-patch EXACTLY the
5 fallback bytes of each listed slot (`ldx #slot; jmp api_unimplemented`)
with the assembled experiment stub (immediate RTS + NOP pad). Every
assertion is fail-closed:

- the pre-patch bytes must be exactly the fallback sequence naming the
  label-derived api_unimplemented address (per slot, label-derived) — or,
  for slots since linked as project-own overrides ($02, $33), that
  override's exact 5-byte prologue, accepted only with table-target
  identity and the segment-range guard in patch_preview (fail-closed
  otherwise);
- the assembled stub must start with RTS ($60) and fit in 5 bytes;
- the whole-image diff must be exactly those 5 bytes (all labels, vectors,
  loader code, and every other slot's fallback stay put);
- the patch offset must lie inside bank 0 ($E000-$FFF6).

The base (unpatched) image is kept beside the experiment image as the control:
the same payload on the base image must still halt at api_unimplemented.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

if __package__:
    from .build_dev_ipl_loader_bios import build_ipl_loader_bios, parse_labels
    from .build_rom import BANK_BYTES, IMAGE_BYTES, OVERRIDES_HI_START, ROOT, VECTORS_START
    from .environment import DEPENDENCIES, executable
else:
    from build_dev_ipl_loader_bios import build_ipl_loader_bios, parse_labels
    from build_rom import BANK_BYTES, IMAGE_BYTES, OVERRIDES_HI_START, ROOT, VECTORS_START
    from environment import DEPENDENCIES, executable

STUB_SOURCE = ROOT / "tests" / "integration" / "slot02_return_stub.s"
PATCH_LEN = 5  # `ldx #slot` (2) + `jmp api_unimplemented` (3)
RTS, NOP = 0x60, 0xEA
JMP_ABS = 0x4C
SLOT_33 = 0x33
SLOT_02 = 0x02
OVERRIDES_END = 0xE800  # $E800-$EFFF probe overlay start (src/bank0.cfg)
API_TABLE_START = 0xE000
API_TABLE_ENTRY_LEN = 3
PUBLIC_DEFINES = ["-D", "IPL_PUBLIC"]


def api_table_target(base: bytes, slot: int) -> int:
    """Address the 3-byte `jmp abs` table entry for `slot` actually jumps to.

    The entry lives at $E000 + slot*3 (so $E099 for slot $33). Fail-closed on
    a non-JMP opcode or a truncated image.
    """
    off = slot * API_TABLE_ENTRY_LEN
    entry = API_TABLE_START + off
    if off + API_TABLE_ENTRY_LEN > len(base):
        raise ValueError(f"API table entry for slot {slot:02X} is outside the image")
    if base[off] != JMP_ABS:
        raise ValueError(f"API table entry for slot {slot:02X} at ${entry:04X} is not JMP abs")
    return base[off + 1] | (base[off + 2] << 8)


def resolve_defines(defines) -> list:
    """Map the caller's loader-format choice to ca65 defines (pure).

    None (omitted) means the PUBLIC default; an explicit empty list means DEV
    (no IPL_PUBLIC); a non-empty list is used as-is. The old ``or`` coercion
    silently turned an explicit DEV request ([]) into PUBLIC -- refused now.
    """
    if defines is None:
        return list(PUBLIC_DEFINES)
    return list(defines)

# B-2 allowlist: the ONLY permitted (slots, issue) combinations. This is
# deliberately not a generic any-slot patcher: any other slot set, order,
# duplicate, or issue pairing is refused fail-closed.
ALLOWED_EXPERIMENTS = {
    (0x02,): 756,
    (0x02, 0x33): 758,
    (0x4A,): 793,
    (0x02, 0x33, 0x4A): 793,
}


def assumption_text(slots: tuple) -> str:
    names = ", ".join(f"${s:02X}" for s in slots)
    return (
        f"SIMULATED return: slots {names} return immediately (RTS) preserving "
        "all registers, flags, MPRs and RAM. Post-return behavior is "
        "CONDITIONAL on this fabrication; it is NOT genuine System Card "
        "behavior, NOT an ABI claim, and NOT compatibility evidence."
    )


ASSUMPTION_TEXT = assumption_text((0x02,))


def assemble_stub_bytes(out: Path, mode: str = "debug") -> bytes:
    """Assemble the experiment stub to flat bytes (pinned cc65, fail-closed)."""
    if mode not in ("debug", "release"):
        raise ValueError("MODE must be debug or release")
    ca65, ld65 = executable("ca65"), executable("ld65")
    for tool in (ca65, ld65):
        version = subprocess.run([tool, "--version"], check=True, capture_output=True, text=True)
        if DEPENDENCIES["cc65"]["revision"][:9] not in version.stdout + version.stderr:
            raise ValueError("experiment stub compiler/linker is not the pinned cc65 build")
    out.mkdir(parents=True, exist_ok=True)
    obj = out / "slot02_return_stub.o"
    subprocess.run([ca65, str(STUB_SOURCE), "-o", str(obj), *([] if mode == "release" else ["-g"])],
                   check=True)
    cfg = out / "slot02_return_stub.cfg"
    cfg.write_text("MEMORY { RAM: start = $0000, size = $0100, file = %O; }\n"
                   'SEGMENTS { CODE: load = RAM, type = ro, start = $0000; }\n', encoding="ascii")
    flat = out / "slot02_return_stub.bin"
    subprocess.run([ld65, "-C", str(cfg), "-o", str(flat), str(obj)], check=True)
    code = flat.read_bytes()
    return validate_stub_bytes(code)


def validate_stub_bytes(stub: bytes) -> bytes:
    """Fail-closed stub content check (pure; RTS-first, side-effect-free, fits)."""
    if not stub or stub[0] != RTS:
        raise ValueError("experiment stub must start with RTS ($60)")
    if len(stub) > PATCH_LEN:
        raise ValueError(f"experiment stub ({len(stub)} bytes) does not fit the 5-byte fallback slot")
    if any(b != RTS and b != NOP for b in stub):
        raise ValueError("experiment stub must be side-effect-free (RTS/NOP only)")
    return bytes(stub)


def patch_preview(base: bytes, slot: int, slot_addr: int, unimpl_addr: int,
                  stub: bytes) -> tuple[int, bytes, bytes]:
    """Pure patch computation for one slot: (file offset, before, after). Fail-closed."""
    stub = validate_stub_bytes(stub)
    if type(slot) is not int or not 0 <= slot <= 0x50:
        raise ValueError(f"slot {slot!r} outside the 81-slot table")
    if type(slot_addr) is not int or not 0xE000 <= slot_addr <= 0xFFFF:
        raise ValueError(f"api_slot_{slot:02X} address {slot_addr!r} outside BIOS window $E000-$FFFF")
    if type(unimpl_addr) is not int or not 0xE000 <= unimpl_addr <= 0xFFFF:
        raise ValueError(f"api_unimplemented address {unimpl_addr!r} outside BIOS window $E000-$FFFF")
    if slot_addr < 0xE100 or slot_addr + PATCH_LEN > 0xFFF6:
        raise ValueError(f"api_slot_{slot:02X} is outside the FALLBACK/code area")
    off = slot_addr - 0xE000
    if off + PATCH_LEN > len(base):
        raise ValueError(f"api_slot_{slot:02X} offset is outside the image")
    fallback_before = bytes((0xA2, slot, 0x4C, unimpl_addr & 0xFF, (unimpl_addr >> 8) & 0xFF))
    # Slot $33 is now a linked project-own override (PR #1193); its body does not
    # carry the unimplemented fallback sequence, so accept its override prologue too.
    # The prologue is only a 5-byte identity, so the body is identified by the
    # address the $33 table entry actually links to (not by a fixed $FF7A).
    slot33_override_before = bytes((0x08, 0x48, 0xAD, 0x03, 0x25))
    # Slot $02 is likewise now a linked project-own override (PR #1340,
    # src/overrides/slot_02.s: php; phx; tma #$40; tax). It links into
    # OVERRIDES (below the $E800 probe overlay), not the OVERRIDES_HI tail,
    # so the range guard differs from $33's; identity is again by table
    # target. Round60-S, same root cause as build_experimental_bios_boot.
    slot02_override_before = bytes((0x08, 0xDA, 0x43, 0x40, 0xAA))
    actual = bytes(base[off:off + PATCH_LEN])
    if actual == fallback_before:
        before = fallback_before
    elif slot == SLOT_02 and actual == slot02_override_before:
        table_target = api_table_target(base, slot)
        if slot_addr != table_target:
            raise ValueError(f"api_slot_{slot:02X} target ${slot_addr:04X} is not the "
                             f"table target ${table_target:04X}")
        if not (0xE100 <= slot_addr
                and slot_addr + PATCH_LEN <= OVERRIDES_END):
            raise ValueError(f"api_slot_{slot:02X} ${slot_addr:04X} is outside the "
                             f"$E100-${OVERRIDES_END - 1:04X} region below the $E800 overlay")
        before = slot02_override_before
    elif slot == SLOT_33 and actual == slot33_override_before:
        table_target = api_table_target(base, slot)
        if slot_addr != table_target:
            raise ValueError(f"api_slot_{slot:02X} target ${slot_addr:04X} is not the "
                             f"table target ${table_target:04X}")
        if not (OVERRIDES_HI_START <= slot_addr
                and slot_addr + PATCH_LEN <= VECTORS_START):
            raise ValueError(f"api_slot_{slot:02X} ${slot_addr:04X} is outside the "
                             f"OVERRIDES_HI tail (${OVERRIDES_HI_START:04X}-"
                             f"${VECTORS_START - 1:04X})")
        before = slot33_override_before
    else:
        raise ValueError(f"pre-patch bytes at ${slot_addr:04X} are not the slot-{slot:02X} fallback sequence")
    after = bytes(stub) + bytes((NOP,)) * (PATCH_LEN - len(stub))
    if len(after) != PATCH_LEN:
        raise ValueError("patched sequence length mismatch")
    return off, before, after


def apply_patches(base: bytes, patches: list) -> bytes:
    """Apply verified patches; the total image diff must be exactly their windows."""
    if not patches:
        raise ValueError("no patches supplied")
    for off, before, _after in patches:
        if bytes(base[off:off + len(before)]) != before:
            raise ValueError("base image changed under a verified patch (refusing)")
    patched = bytearray(base)
    for off, _before, after in patches:
        patched[off:off + len(after)] = after
    want = set()
    for off, _before, after in patches:
        want.update(range(off, off + len(after)))
    diffs = [i for i, (a, b) in enumerate(zip(base, patched)) if a != b]
    if len(base) != len(patched) or set(diffs) != want:
        raise ValueError("patched image differs outside the verified windows")
    return bytes(patched)


def apply_patch(base: bytes, off: int, before: bytes, after: bytes) -> bytes:
    """Apply a single verified patch (delegates to apply_patches)."""
    return apply_patches(base, [(off, before, after)])


def experiment_manifest(base_name: str, exp_name: str, data: bytes, symbols: dict, sel_note: str,
                        mode: str, variant: str, defines: list, slots: tuple = (0x02,),
                       issue: int = 756) -> dict:
    """Manifest for the experiment image (pure; host-testable)."""
    return {
        "status": "DEV-ONLY-SLOT02-RETURN-EXPERIMENT-not-compatible-not-a-bios-abi-SIMULATED",
        "issue": issue,
        "parent_tracker": 635,
        "mode": mode, "variant": variant, "rom_name": exp_name,
        "rom_sha256": hashlib.sha256(data).hexdigest(), "rom_bytes": IMAGE_BYTES,
        "base_rom_name": base_name,
        "method": (f"normal loader pipeline (tests/integration/ipl_loader_rom.s + pinned cc65 "
                   f"{DEPENDENCIES['cc65']['revision']}) plus a 5-byte patch of each listed slot "
                   f"fallback to the assembled tests/integration/slot02_return_stub.s (RTS+NOP)"),
        "slots": [f"${s:02X}" for s in slots],
        "patch": {"targets": [f"api_slot_{s:02X}" for s in slots],
                  "length_bytes_each": PATCH_LEN,
                  "before": "ldx #slot; jmp api_unimplemented", "after": "rts + nop pad"},
        "assumption": assumption_text(tuple(slots)),
        "ipl_format": "public" if "IPL_PUBLIC" in defines else "dev",
        "ipl_sel": sel_note,
        "defines": list(defines), "symbols": dict(symbols),
        "pinned_cc65": DEPENDENCIES["cc65"]["revision"],
        "pinned_geargrafx": DEPENDENCIES["geargrafx"]["revision"],
        "system_card_abi": "NO_CLAIM", "release_eligible": False,
        "dev_callable": False, "experiment_only": True,
        "verdict_prefix": "SIMULATED_ (never API_ENTRY_CONFIRMED, never compatibility)",
    }


def _clean_variant_files(output: Path, variant: str) -> None:
    """Remove this variant's regenerable build artifacts (gitignored out dir only).

    The normal pipeline overwrites freely; the experiment keeps a no-overwrite
    guard as a concurrent-run backstop, so stale files from a previous local
    run of the SAME variant are removed up front. Only exact variant filenames
    are touched; anything else (including other variants) is left alone.
    """
    base_variant = f"{variant}-base"
    exp_name = f"dev-ipl-loader-bios-not-compatible-{variant}.pce"
    for name in (f"dev-ipl-loader-bios-not-compatible-{base_variant}.pce",
                 f"ipl-loader-bios-{base_variant}.lbl", f"ipl-loader-bios-{base_variant}.map",
                 f"ipl_loader_{base_variant}.o", f"manifest-{base_variant}.json",
                 exp_name, f"manifest-{variant}-experiment.json"):
        try:
            (output / name).unlink()
        except FileNotFoundError:
            pass
        except OSError as error:
            raise ValueError(f"cannot clean stale {name}: {error}") from None


def build_slot02_return_bios(original_path: Path, output: Path, sel: int, mode: str = "debug",
                             variant: str = "slot02ret", defines=None,
                             private_input: bool = False, slots: tuple = (0x02,),
                             issue: int = 756):
    """Build (base_rom, exp_rom, symbols). `defines` selects the loader format.

    None (default) means PUBLIC; pass [] explicitly for the DEV loader.
    `slots` lists the fallback slots patched to the RTS experiment stub
    (label-derived addresses; hardcoded offsets forbidden). Only allowlisted
    (slots, issue) pairs are built. The whole-image diff must be exactly
    those windows.
    """
    if mode not in ("debug", "release"):
        raise ValueError("MODE must be debug or release")
    if ALLOWED_EXPERIMENTS.get(tuple(slots)) != issue:
        raise ValueError(
            f"slots {tuple(slots)!r} with issue {issue!r} is not an allowlisted experiment "
            f"{sorted(ALLOWED_EXPERIMENTS.items())}")
    defines = resolve_defines(defines)
    output.mkdir(parents=True, exist_ok=True)
    _clean_variant_files(output, variant)
    base_variant = f"{variant}-base"
    base_rom, _ = build_ipl_loader_bios(original_path, output, sel, mode, base_variant, defines,
                                        private_input=private_input)
    base_labels = output / f"ipl-loader-bios-{base_variant}.lbl"
    names = tuple(f"api_slot_{s:02X}" for s in slots) + ("api_unimplemented",)
    addrs = parse_labels(base_labels, names)
    missing = [n for n in names if n not in addrs]
    if missing:
        raise ValueError(f"base labels missing {missing}")
    base = base_rom.read_bytes()
    if len(base) != IMAGE_BYTES:
        raise ValueError("base image is not 256 KiB")
    stub = assemble_stub_bytes(output, mode)
    patches = [patch_preview(base, s, addrs[f"api_slot_{s:02X}"], addrs["api_unimplemented"], stub)
               for s in slots]
    patched = apply_patches(base, patches)
    exp_name = base_rom.name.replace(f"-{base_variant}.pce", f"-{variant}.pce")
    if exp_name == base_rom.name:
        raise ValueError("experiment ROM name did not change (refusing overwrite risk)")
    exp_rom = output / exp_name
    if exp_rom.exists():
        raise ValueError("experiment ROM already exists (no overwrite)")
    exp_rom.write_bytes(patched)
    data = exp_rom.read_bytes()
    if len(data) != IMAGE_BYTES or data[BANK_BYTES:] != base[BANK_BYTES:]:
        raise ValueError("experiment image changed outside bank 0")
    vector_words = [int.from_bytes(data[off_:off_ + 2], "little") for off_ in range(0x1FF6, 0x2000, 2)]
    base_words = [int.from_bytes(base[off_:off_ + 2], "little") for off_ in range(0x1FF6, 0x2000, 2)]
    if vector_words != base_words:
        raise ValueError("experiment patch moved the vectors (refusing)")
    sel_note = "redacted (private media)" if private_input else f"${sel:04X} (synthetic)"
    manifest = experiment_manifest(base_rom.name, exp_name, data, addrs, sel_note, mode, variant,
                                   defines, tuple(slots), issue)
    (output / f"manifest-{variant}-experiment.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    # NOTE: no probe labels are written here. Patching moved nothing, so the
    # runner reuses the base label addresses explicitly per payload/run.
    return base_rom, exp_rom, addrs
