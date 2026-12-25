#!/usr/bin/env python3
"""Synthetic BM_FILES_DEV_V1 BRAM fixture builder + reference enumerator.

PROJECT-DEFINED DEV format (Round 64). NOT the genuine System Card BRAM
format; genuine $1D ABI remains UNKNOWN. Synthetic media / synthetic BRAM
image only. The 8-byte magic matches Geargrafx-initialized BRAM images
(emulator fact, REFERENCE_ONLY) so fixtures are loadable in the pinned
synthetic harness; directory layout after the magic is project-defined.

Layout (2048 bytes):
  $0000-$0007  magic 48 55 42 4D 00 A0 10 80
  $0008..      14-byte entries: 12-byte NUL-padded name + LE16 size;
               first name byte $00 terminates the list.
"""
from __future__ import annotations

BRAM_BYTES = 2048
DEV_MAGIC = bytes((0x48, 0x55, 0x42, 0x4D, 0x00, 0xA0, 0x10, 0x80))
ENTRY_BYTES = 14
NAME_BYTES = 12
HEADER_BYTES = 8

ERR_NONE = 0
ERR_BAD_MAGIC = 1
ERR_CORRUPT = 2
ERR_BAD_BUF = 3


def _entry(name: bytes, size: int) -> bytes:
    if not (1 <= len(name) <= NAME_BYTES - 1):
        raise ValueError("name must be 1..11 bytes (NUL within 12-byte field)")
    if b"\x00" in name:
        raise ValueError("name must not contain NUL")
    if not (0 <= size <= 0xFFFF):
        raise ValueError("size must fit in u16")
    field = name + b"\x00" * (NAME_BYTES - len(name))
    return field + bytes((size & 0xFF, (size >> 8) & 0xFF))


def build_dev_bram_image(entries=(), *, magic=DEV_MAGIC, terminate=True,
                         corrupt_truncate_last=0) -> bytes:
    """Build a 2048-byte synthetic BRAM image for BM_FILES_DEV_V1.

    entries: iterable of (name_bytes, size). With terminate=False the
    terminator entry is omitted (corrupt-directory fixture). With
    corrupt_truncate_last=k the final entry is cut to k bytes (declared
    past the image end by padding placement near the boundary is the
    caller's responsibility; here it simply truncates the image content
    and zero-fills, used with hand-built corrupt images in tests).
    """
    img = bytearray(BRAM_BYTES)
    img[0:8] = magic
    off = HEADER_BYTES
    for name, size in entries:
        e = _entry(bytes(name), int(size))
        if off + ENTRY_BYTES > BRAM_BYTES:
            raise ValueError("entries exceed DEV BRAM image")
        img[off:off + ENTRY_BYTES] = e
        off += ENTRY_BYTES
    if not terminate:
        # No terminator: fill the rest with nonzero bytes (CR64-05).
        for i in range(off, BRAM_BYTES):
            img[i] = 0xFF
    if corrupt_truncate_last:
        if not entries:
            raise ValueError("corrupt_truncate_last requires at least one entry")
        if not (0 < corrupt_truncate_last <= ENTRY_BYTES):
            raise ValueError("corrupt_truncate_last must be within one entry")
        # Zero only the truncated tail (fixed-length replacement, CR65-03):
        start = off - ENTRY_BYTES + corrupt_truncate_last
        img[start:off] = b"\x00" * (off - start)
        assert len(img) == BRAM_BYTES
    return bytes(img)


def enumerate_dev_bram(image: bytes, buf_addr: int):
    """Reference implementation of BM_FILES_DEV_V1 enumeration semantics.

    Returns (error_code, entries) where entries is a list of
    (name_bytes_without_nul, size) on success, else (error, []). The
    buffer range mirrors the asm (CR64-02): start >= $2200
    (clear of $2000-$20FF param/scratch and $2100-$21FF stack),
    end <= $3F60 (clear of TOC state at $3F60). This mirrors the asm DEV contract for host
    tests; it is not genuine ABI evidence.
    """
    if len(image) != BRAM_BYTES:
        return ERR_CORRUPT, []
    if not (0x2200 <= buf_addr <= 0x3FFF):
        return ERR_BAD_BUF, []
    if image[0:8] != DEV_MAGIC:
        return ERR_BAD_MAGIC, []
    entries = []
    off = HEADER_BYTES
    while True:
        if off >= BRAM_BYTES:
            return ERR_CORRUPT, []
        if image[off] == 0:
            break
        if off + ENTRY_BYTES > BRAM_BYTES:
            return ERR_CORRUPT, []
        name_field = image[off:off + NAME_BYTES]
        nul = name_field.find(b"\x00")
        if nul < 0:
            return ERR_CORRUPT, []
        size = image[off + 12] | (image[off + 13] << 8)
        entries.append((bytes(name_field[:nul]), size))
        off += ENTRY_BYTES
    needed = len(entries) * ENTRY_BYTES
    if buf_addr + needed > 0x3F60:
        return ERR_BAD_BUF, []
    # CR65-01: refuse overlap with CD state $2400-$240F. The asm refuses
    # ANY start inside the reserved range, even with zero entries (R66 review).
    if buf_addr < 0x2410 and (buf_addr >= 0x2400 or buf_addr + needed > 0x2400):
        return ERR_BAD_BUF, []
    return ERR_NONE, entries


def payload_bram_write_asm(image_prefix: bytes) -> list[int]:
    """Bytes a payload must write at BRAM $2000 to stage this fixture.

    Only the prefix up to the terminator is needed for the synthetic
    harness (rest of the emulator BRAM is zero-initialized beyond the
    magic it pre-seeds; tests write the full header+entries anyway).
    """
    return list(image_prefix)
