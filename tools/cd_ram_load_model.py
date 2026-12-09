"""Host mirror of the EXPERIMENTAL CD_EXEC RAM-load linkage V1 (Issue #241).

NOT a compatible System Card BIOS. NOT the genuine CD_EXEC ABI. NOT compatibility
evidence. Pure-Python mirror of src/cd_ram_load_link.s for host targeted tests only.

The mirror reuses tools/cd_read_link.py (the CD_READ_LINK_V1 mirror) for the
one-sector transport/error contract and models only what this linkage adds:
media/length/destination validation and the staged copy from $2800.
Genuine CD_EXEC ABI stays UNKNOWN/BLOCKED (docs/cd-exec-contract-ledger.md).
release_eligible=False.
"""
from cd_read_link import SECTOR_BYTES, link

STAGING = 0x2800
ALLOWED_LO = 0x3000
ALLOWED_HI = 0x3800          # inclusive start; dest + 2048 <= 0x4000
WORK_RAM_LO = 0x2000
WORK_RAM_HI = 0x4000

ERR_NO_MEDIA = 0x65
ERR_DEST = 0x66
ERR_LEN = 0x67

RL_RES = 0x2330
RL_FIELDS = ("code", "stage", "bytes_lo", "bytes_hi", "scsi", "msg", "last",
             "dest_lo", "dest_hi", "len_lo", "len_hi")

# RL_STAGE is the wrapper's own progress stage, never the CD_READ link stage.
STAGE_ENTERED = 1
STAGE_TRANSPORT = 2
STAGE_COPY = 3
STAGE_DONE = 4

# Linkage-owned ZP scratch (physical work RAM $2012-$2016):
# cp_src $12-$13, cp_dst $14-$15, cp_pages $16.
ZP_SCRATCH_LO = 0x12
ZP_SCRATCH_HI = 0x16


def _u16(value, name):
    if type(value) is not int or not 0 <= value <= 0xFFFF:
        raise ValueError(f"{name} must be 0..0xFFFF, got {value!r}")
    return value


def validate(media, dest, length):
    """Return None when the request is allowed, else (code, reason).

    Order mirrors the guest: media, then length, then destination.
    """
    _u16(dest, "dest")
    _u16(length, "length")
    if media == 0:
        return ERR_NO_MEDIA, "no media"
    if length != SECTOR_BYTES:
        return ERR_LEN, f"length {length} is not one sector"
    if not ALLOWED_LO <= dest <= ALLOWED_HI or dest + length > WORK_RAM_HI:
        return ERR_DEST, f"destination {dest:#06x} outside the allowed window"
    return None


def ram_load(media=1, dest=0x3000, length=SECTOR_BYTES, **link_kwargs):
    """Mirror one cd_ram_load_entry call.

    link_kwargs are forwarded to cd_read_link.link (base/block/window state and the
    synthetic drive outcome). Returns a dict with A/C/Z, the result block fields,
    whether the transport was called, and how many bytes reached the destination.
    """
    err = validate(media, dest, length)
    result = {
        "a": None, "c": None, "z": None, "issued": False, "copied": None,
        "rl": {"code": 0xFF, "stage": STAGE_ENTERED, "bytes_lo": 0, "bytes_hi": 0,
               "scsi": 0, "msg": 0, "last": 0,
               "dest_lo": dest & 0xFF, "dest_hi": (dest >> 8) & 0xFF,
               "len_lo": length & 0xFF, "len_hi": (length >> 8) & 0xFF},
    }
    if err is not None:
        code = err[0]
        result["rl"]["code"] = code
        result.update(a=code, c=1, z=0)
        return result
    outcome = link(**link_kwargs)
    result["issued"] = True
    result["link"] = outcome
    lr = outcome["link_res"]
    if outcome["a"] != 0 or outcome["c"] != 0:
        result["rl"].update(code=outcome["a"], stage=STAGE_TRANSPORT, bytes_lo=lr["bytes"] & 0xFF,
                            bytes_hi=(lr["bytes"] >> 8) & 0xFF,
                            scsi=lr["scsi_status"], msg=lr["msg"], last=lr["last_bus"])
        result.update(a=outcome["a"], c=1, z=0)
        return result
    result["rl"].update(code=0, stage=STAGE_DONE, bytes_lo=SECTOR_BYTES & 0xFF,
                        bytes_hi=(SECTOR_BYTES >> 8) & 0xFF)
    result.update(a=0, c=0, z=1, copied=SECTOR_BYTES)
    return result
