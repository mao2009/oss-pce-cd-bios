"""Generic multibank linker helpers (Wave4 Lane A, experimental only).

The Wave2 PoC (Issue #1021) hard-codes one extra bank: slot ``$3F`` in
bank1. This module is the small generic core the experimental profile
uses instead: slot->bank planning from ``spec/multibank_map.json``,
fixed-size image assembly with physical position verification, per-bank
placement/usage reporting, and hard overflow rejection.

Scope: experimental profile only (``tools/build_multibank_experimental.py``).
The normal DEV ROM path (``tools/build_rom.py`` ``build()``) is untouched.
Image geometry is fixed: 32 banks x 8 KiB = 256 KiB, ``$FF`` padding for
undeclared banks. Bank0 keeps the API table, BOOT and VECTORS; extra
banks hold API bodies or explicitly declared data-only banks (see
``docs/1020-multibank-formal.md``).

No ``assert`` in this module: every violation raises ``ValueError`` so the
gates survive ``python -O``.
"""
from __future__ import annotations

import hashlib

BANK_BYTES = 8192
IMAGE_BYTES = 256 * 1024
NUM_BANKS = 32
LAST_SLOT = 0x50
OVERLAY_FLOOR = 0xE800

BANK0_SEGMENTS = ("APITABLE", "FALLBACK", "OVERRIDES", "BOOT", "VECTORS")
# Optional bank0 tail segment for NEW API bodies (above the probe overlay).
BANK0_OPTIONAL_SEGMENTS = ("OVERRIDES_HI", "LOGO_CALL")


def parse_window(text) -> tuple[int, int]:
    """Parse a ``"0xC000-0xDFFF"`` window into ``(start, exclusive_end)``."""
    if not isinstance(text, str) or "-" not in text:
        raise ValueError(f"bank window is not a 'start-end' string: {text!r}")
    lo, _, hi = text.partition("-")
    try:
        start = int(lo.strip(), 0)
        end = int(hi.strip(), 0) + 1
    except (TypeError, ValueError) as error:
        raise ValueError(f"bank window unreadable: {text!r}") from error
    if not (0x0000 <= start < end <= 0x10000):
        raise ValueError(f"bank window out of range: {text!r}")
    if end - start != BANK_BYTES:
        raise ValueError(
            f"bank window {text!r} is {end - start} bytes, expected {BANK_BYTES}")
    return start, end


def plan_banks(map_dict: dict) -> dict[int, list[int]]:
    """Group slot->bank declarations from a ``multibank_map.json`` dict.

    Returns ``{bank_id: [slot, ...]}`` with slots sorted. Validates slot
    range (``0x00``-``0x50``), bank range (``0``-``31``) and entry shape.
    Bank0 may appear in ``banks`` (role ``common``) but must never own a
    slot body: bodies live in extra banks only.
    """
    if not isinstance(map_dict, dict):
        raise ValueError("multibank map is not a JSON object")
    slots = map_dict.get("slots")
    banks = map_dict.get("banks")
    if not isinstance(slots, dict) or not slots:
        raise ValueError("multibank map has no slots table")
    if not isinstance(banks, dict) or not banks:
        raise ValueError("multibank map has no banks table")
    for bank_key in banks:
        try:
            bank_id = int(str(bank_key), 0) if isinstance(bank_key, str) else int(bank_key)
        except (TypeError, ValueError) as error:
            raise ValueError(f"multibank map has unreadable bank id: {bank_key!r}") from error
        if not 0 <= bank_id < NUM_BANKS:
            raise ValueError(f"multibank map bank {bank_id} outside 0-{NUM_BANKS - 1}")
        window = banks[bank_key].get("window") if isinstance(banks[bank_key], dict) else None
        parse_window(window)
    plan: dict[int, list[int]] = {}
    for slot_key, record in slots.items():
        try:
            slot = int(str(slot_key), 16)
        except (TypeError, ValueError) as error:
            raise ValueError(f"multibank map has unreadable slot id: {slot_key!r}") from error
        if not 0 <= slot <= LAST_SLOT:
            raise ValueError(f"multibank map slot ${slot:02X} outside 81-slot table")
        if not isinstance(record, dict):
            raise ValueError(f"multibank map slot {slot_key!r} record is not an object")
        bank = record.get("bank")
        if isinstance(bank, str):
            try:
                bank = int(bank, 0)
            except ValueError as error:
                raise ValueError(
                    f"multibank map slot {slot_key!r} bank unreadable") from error
        if not isinstance(bank, int) or isinstance(bank, bool):
            raise ValueError(f"multibank map slot {slot_key!r} bank is not an integer")
        if not 0 <= bank < NUM_BANKS:
            raise ValueError(f"multibank map slot {slot_key!r} bank {bank} outside 0-{NUM_BANKS - 1}")
        if bank == 0:
            raise ValueError(
                f"multibank map slot {slot_key!r} targets bank0 (bodies live in extra banks only)")
        if str(bank) not in {str(k) for k in banks} and bank not in banks:
            raise ValueError(f"multibank map slot {slot_key!r} bank {bank} has no banks[] entry")
        plan.setdefault(bank, []).append(slot)
    for bank_id in plan:
        plan[bank_id] = sorted(plan[bank_id])
    return plan


def bank_image_offset(bank: int) -> int:
    """File offset of a bank image (bank ``N`` starts at ``N * 8 KiB``)."""
    if not isinstance(bank, int) or isinstance(bank, bool) or not 0 <= bank < NUM_BANKS:
        raise ValueError(f"bank {bank!r} outside 0-{NUM_BANKS - 1}")
    return bank * BANK_BYTES


def bank_sha_field_bank(field) -> int | None:
    """Bank number of a canonical ``bank<N>_sha256`` field, or None.

    Only the unpadded spelling (``bank0``, ``bank2``, ...) inside the
    32-bank image geometry is canonical; ``bank02_sha256`` is ambiguous
    and is never accepted.
    """
    if not isinstance(field, str) or not field.startswith("bank") \
            or not field.endswith("_sha256"):
        return None
    digits = field[len("bank"):-len("_sha256")]
    if not digits.isascii() or not digits.isdigit():
        return None
    bank = int(digits)
    if str(bank) != digits or not 0 <= bank < NUM_BANKS:
        return None
    return bank


def manifest_bank_sha_fields(map_dict: dict) -> tuple[str, ...]:
    """Canonical per-bank manifest SHA-256 field names for a multibank map.

    Every bank the map declares plus bank0 (the common bank), sorted by
    bank number. Field spelling is ``bank<N>_sha256`` with no zero padding.
    Raises ``ValueError`` for a non-object map, a missing/empty banks table,
    or an unreadable/out-of-range bank id.
    """
    if not isinstance(map_dict, dict):
        raise ValueError("multibank map is not an object")
    banks = map_dict.get("banks")
    if not isinstance(banks, dict) or not banks:
        raise ValueError("multibank map has no banks table")
    bank_ids = {0}
    for key in banks:
        try:
            bank = int(key)
        except (TypeError, ValueError) as error:
            raise ValueError(f"multibank map has unreadable bank id: {key!r}") from error
        if isinstance(key, bool) or not 0 <= bank < NUM_BANKS:
            raise ValueError(f"multibank map bank {key!r} outside 0-{NUM_BANKS - 1}")
        bank_ids.add(bank)
    return tuple(f"bank{bank}_sha256" for bank in sorted(bank_ids))


def recorded_bank_sha_fields(manifest: dict) -> tuple[str, ...]:
    """Per-bank SHA-256 field names present in a manifest, numerically sorted.

    Non-bank keys are ignored. A ``bank..._sha256``-shaped key that is not
    canonical (zero-padded, non-numeric, out of range) is refused rather
    than silently dropped, so a malformed field can never hide from the
    exact-set checks.
    """
    if not isinstance(manifest, dict):
        raise ValueError("multibank manifest is not an object")
    fields = []
    for key in manifest:
        if not isinstance(key, str) or not key.startswith("bank") \
                or not key.endswith("_sha256"):
            continue
        if bank_sha_field_bank(key) is None:
            raise ValueError(f"manifest per-bank SHA-256 field is malformed: {key!r}")
        fields.append(key)
    return tuple(sorted(fields, key=bank_sha_field_bank))


def verify_bank_sha_bindings(image, manifest: dict, map_dict: dict) -> dict[str, str]:
    """Bind every map-declared per-bank manifest SHA-256 to the linked image.

    ``image`` is the fixed 256 KiB multibank layout: bank ``N`` occupies
    file bytes ``[N*8KiB, (N+1)*8KiB)``. The manifest's per-bank field set
    must equal ``manifest_bank_sha_fields(map_dict)`` exactly (no missing,
    no undeclared bank), each value must be a SHA-256 hex digest, and each
    digest must equal the SHA-256 of its own image slice. Raises
    ``ValueError`` on any shape, field-set or content mismatch and returns
    ``{field: recomputed digest}`` otherwise.
    """
    if not isinstance(image, (bytes, bytearray)):
        raise ValueError("multibank image is not bytes")
    if len(image) != IMAGE_BYTES:
        raise ValueError(f"multibank image size {len(image)} != {IMAGE_BYTES}")
    declared = manifest_bank_sha_fields(map_dict)
    recorded = recorded_bank_sha_fields(manifest)
    undeclared = [field for field in recorded if field not in set(declared)]
    if undeclared:
        raise ValueError(
            "manifest has undeclared per-bank SHA-256 fields: "
            f"{undeclared}")
    bound: dict[str, str] = {}
    for field in declared:
        value = manifest.get(field)
        if not _expected_hash_valid(value):
            raise ValueError(
                f"manifest {field} is missing or not a 64-hex SHA-256 digest")
        bank = bank_sha_field_bank(field)
        offset = bank_image_offset(bank)
        actual = hashlib.sha256(bytes(image[offset:offset + BANK_BYTES])).hexdigest()
        if actual != value.lower():
            raise ValueError(
                f"manifest {field} does not match linked image bank {bank} "
                f"(manifest {value[:12]}.. != image {actual[:12]}..)")
        bound[field] = actual
    return bound


def check_overflow(bank: int, used: int, capacity: int = BANK_BYTES) -> None:
    """Hard reject when a bank's linked size exceeds its capacity."""
    if not isinstance(used, int) or isinstance(used, bool) or used < 0:
        raise ValueError(f"bank {bank} usage {used!r} is not a byte count")
    if used > capacity:
        raise ValueError(
            f"bank {bank} overflow: used {used} bytes exceeds capacity {capacity} "
            f"(over by {used - capacity} bytes)")


def link_multibank_image(bank_bins: dict[int, bytes]) -> bytes:
    """Assemble the fixed 256 KiB image from per-bank binaries.

    ``bank_bins`` maps ``bank_id -> 8 KiB binary``. Every value must be
    exactly ``BANK_BYTES``; undeclared banks are ``$FF`` padding. Bank0
    must be present (table/BOOT/VECTORS live there). Returns the image
    with each bank physically verified at ``bank * 8 KiB``.
    """
    if not isinstance(bank_bins, dict) or not bank_bins:
        raise ValueError("link_multibank_image needs at least one bank binary")
    if 0 not in bank_bins:
        raise ValueError("link_multibank_image needs bank0 (table/BOOT/VECTORS)")
    for bank, blob in bank_bins.items():
        if not isinstance(bank, int) or isinstance(bank, bool) or not 0 <= bank < NUM_BANKS:
            raise ValueError(f"bank {bank!r} outside 0-{NUM_BANKS - 1}")
        if len(blob) != BANK_BYTES:
            raise ValueError(f"bank {bank} size {len(blob)} != {BANK_BYTES} (overflow or short link)")
    image = bytearray(b"\xFF" * IMAGE_BYTES)
    for bank in sorted(bank_bins):
        offset = bank_image_offset(bank)
        image[offset:offset + BANK_BYTES] = bank_bins[bank]
    # Total-vs-per-bank consistency: verify the assembled image against the
    # same per-bank binaries that were just linked (exact placement+contents).
    verify_physical_positions(bytes(image), dict(bank_bins))
    return bytes(image)


def _expected_hash_valid(text: str) -> bool:
    """True when ``text`` is a 64-character lowercase/uppercase hex SHA-256."""
    if not isinstance(text, str) or len(text) != 64:
        return False
    for char in text.lower():
        if char not in "0123456789abcdef":
            return False
    return True


def verify_physical_positions(data: bytes, expected_banks: dict) -> None:
    """Verify fixed image geometry with content binding to linked output.

    ``expected_banks`` maps ``bank_id -> expected 8 KiB binary`` (``bytes``
    or ``bytearray``) or ``bank_id -> trusted SHA-256 hex digest`` of that
    binary. Every declared bank's file slice ``[N*8KiB, (N+1)*8KiB)`` must
    equal its expected binary (or digest); every other bank must remain
    all ``$FF`` padding. This pins both placement and contents: bank ``N``
    occupies file bytes ``[N*8KiB, (N+1)*8KiB)`` with exactly the linked
    bytes.

    Callers must pass the same per-bank binaries they verified per-bank
    (``verify_bank`` on bank0, instruction-boundary decode on extra banks
    in ``build_multibank_experimental.verify_multibank``), so the ROM-total
    check is consistent with the per-bank checks. A bare ``set`` of bank
    ids, a missing bank0 entry, a short binary, or a malformed digest is
    incomplete expected-bank info and is rejected.
    """
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("multibank image is not bytes")
    if len(data) != IMAGE_BYTES:
        raise ValueError(f"multibank image size {len(data)} != {IMAGE_BYTES}")
    if not isinstance(expected_banks, dict) or not expected_banks \
            or 0 not in expected_banks:
        raise ValueError(
            "expected banks must be a dict {bank: 8 KiB binary or SHA-256 hex} "
            "containing bank0 (incomplete expected-bank info)")
    for bank, expected in expected_banks.items():
        if not isinstance(bank, int) or isinstance(bank, bool) \
                or not 0 <= bank < NUM_BANKS:
            raise ValueError(f"declared bank {bank!r} outside 0-{NUM_BANKS - 1}")
        if isinstance(expected, (bytes, bytearray)):
            if len(expected) != BANK_BYTES:
                raise ValueError(
                    f"bank {bank} expected binary size {len(expected)} != "
                    f"{BANK_BYTES} (incomplete expected-bank info)")
            if bytes(expected) == b"\xFF" * BANK_BYTES:
                raise ValueError(
                    f"bank {bank} expected binary is all padding (no code linked)")
        elif isinstance(expected, str):
            if not _expected_hash_valid(expected):
                raise ValueError(
                    f"bank {bank} expected hash is not a 64-char SHA-256 hex digest "
                    "(incomplete expected-bank info)")
            if expected.lower() == hashlib.sha256(b"\xFF" * BANK_BYTES).hexdigest():
                raise ValueError(
                    f"bank {bank} expected hash is all padding (no code linked)")
        else:
            raise ValueError(
                f"bank {bank} expected content must be 8 KiB bytes or SHA-256 hex "
                "(incomplete expected-bank info)")
    for bank in range(NUM_BANKS):
        segment = bytes(data[bank * BANK_BYTES:(bank + 1) * BANK_BYTES])
        if bank in expected_banks:
            expected = expected_banks[bank]
            if isinstance(expected, (bytes, bytearray)):
                if segment != bytes(expected):
                    raise ValueError(
                        f"bank {bank} contents mismatch at physical offset "
                        f"${bank * BANK_BYTES:05X} (declared placement+contents not verified)")
            else:
                if hashlib.sha256(segment).hexdigest() != expected.lower():
                    raise ValueError(
                        f"bank {bank} contents mismatch (SHA-256) at physical offset "
                        f"${bank * BANK_BYTES:05X} (declared placement+contents not verified)")
            if segment == b"\xFF" * BANK_BYTES:
                raise ValueError(f"bank {bank} declared but all padding (no code linked)")
        else:
            if segment != b"\xFF" * BANK_BYTES:
                raise ValueError(
                    f"bank {bank} not all padding (undeclared-bank data injection)")


def _seg_sizes(dbg: dict) -> dict[str, int]:
    """Linked ``{segment_name: size}`` from ld65 ``--dbgfile`` records."""
    sizes: dict[str, int] = {}
    records = dbg.get("seg", []) if isinstance(dbg, dict) else []
    for record in records:
        name = record.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("debug info has a segment without a name")
        try:
            size = int(record.get("size", ""), 0)
        except (TypeError, ValueError) as error:
            raise ValueError(f"segment {name!r} size unreadable") from error
        if size < 0 or size > BANK_BYTES:
            raise ValueError(f"segment {name!r} size {size} overflows one 8 KiB bank")
        if name in sizes:
            raise ValueError(f"ambiguous duplicated segment record: {name!r}")
        sizes[name] = size
    return sizes


def summarize_bank(bank: int, dbg: dict, window: str, file_offset: int,
                   extra_headroom: int | None = None) -> dict:
    """Per-bank placement + usage record for reports and the manifest.

    ``used`` is the sum of linked segment sizes from the ld65 debug
    records (bank0: table/fallback/overrides/boot/vectors; extra banks:
    body segments such as ``CODE``). ``free`` is ``capacity - used``.
    Raises ``ValueError`` on overflow (hard reject, never wrap).
    """
    start, end = parse_window(window)
    if file_offset != bank_image_offset(bank):
        raise ValueError(
            f"bank {bank} file offset ${file_offset:05X} != physical ${bank_image_offset(bank):05X}")
    sizes = _seg_sizes(dbg)
    if bank == 0:
        wanted = set(BANK0_SEGMENTS)
        missing = wanted - set(sizes)
        if missing:
            raise ValueError(f"bank0 debug info missing segments: {sorted(missing)}")
        used = sum(sizes[name] for name in wanted)
        used += sum(sizes.get(name, 0) for name in BANK0_OPTIONAL_SEGMENTS)
    else:
        if not sizes:
            raise ValueError(f"bank {bank} debug info has no segments")
        used = sum(sizes.values())
    check_overflow(bank, used)
    record: dict = {
        "bank": bank,
        "window": window,
        "window_start": f"${start:04X}",
        "file_offset": f"${file_offset:05X}",
        "capacity": BANK_BYTES,
        "used": used,
        "free": BANK_BYTES - used,
    }
    if extra_headroom is not None:
        if not isinstance(extra_headroom, int) or isinstance(extra_headroom, bool):
            raise ValueError("headroom is not a byte count")
        record["headroom_to_overlay"] = extra_headroom
    return record


def format_usage_report(records: list[dict]) -> str:
    """One human-readable line per bank: placement, used/free, headroom."""
    lines = []
    for record in sorted(records, key=lambda r: r["bank"]):
        line = (
            f"bank{record['bank']}: window {record['window']} "
            f"file {record['file_offset']} "
            f"used {record['used']}/{record['capacity']} "
            f"free {record['free']}"
        )
        if "headroom_to_overlay" in record:
            line += f" headroom_to_overlay {record['headroom_to_overlay']}"
        lines.append(line)
    return "\n".join(lines)
