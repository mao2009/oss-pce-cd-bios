"""Direct BIOS API-entry observer for Issue #635 (synthetic + opt-in commercial).

Observation only: reuses the pinned-core single-step probe (geargrafx_api_entry_probe.cpp)
to record WRAM->BIOS transitions (caller PC, entry PC, slot, SP delta, entry regs,
return booleans). Synthetic controls prove the instrument distinguishes JSR-to-table,
JMP-to-table, direct-stub, and no-call.

Commercial mode is opt-in only (explicit --commercial): the probe runs in
"commercial" mode and generates no RAM dumps and no stack bytes at the C++ boundary.
The CUE is auto-detected from ./rom/ (single CUE auto-selected; multiple CUEs
require --commercial-index, never auto-picks the first; zero CUEs is NOT_RUN; only
*.cue files are considered, *.pce and other files are ignored). Media are used
read-only; symlinks, traversal and invalid CUE FILE references are rejected
fail-closed. The harness requires an explicit --commercial-output path outside
the repository (local-only), writes structural JSON only, never logs input/output
paths or media identifiers, and distinguishes API_ENTRY_CONFIRMED from
PRE_API_BLOCKER_OBSERVED / UNKNOWN / INCOMPLETE / BUDGET / FAIL (see classify_commercial).
"""
import argparse
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(Path(__file__).resolve().parent)]
from build_dev_ipl_loader_bios import build_ipl_loader_bios  # noqa: E402
from environment import DEPENDENCIES, executable  # noqa: E402
from geargrafx_api import compile_probe  # noqa: E402
import commercial_media  # noqa: E402
import geargrafx_ipl_loader as L  # noqa: E402


def entry_of(slot: int) -> int:
    return 0xE000 + slot * 3


def build_payload(out: Path, name: str, defines: list, origin: int = 0x3000) -> tuple:
    out.mkdir(parents=True, exist_ok=True)
    obj, rom, lbl, cfg = out / f"{name}.o", out / f"{name}.bin", out / f"{name}.lbl", out / f"{name}.cfg"
    cfg.write_text(f"MEMORY {{\n    RAM: start = ${origin:04X}, size = $0F00, file = %O;\n}}\n"
                   f"SEGMENTS {{\n    CODE: load = RAM, type = ro, start = ${origin:04X};\n}}\n", encoding="ascii")
    subprocess.run([executable("ca65"), str(Path(__file__).resolve().parent / "ipl_api_entry_payload.s"),
                    *defines, "-o", str(obj), "-g"], check=True)
    subprocess.run([executable("ld65"), "-C", str(cfg), "-o", str(rom), "-Ln", str(lbl), str(obj)], check=True)
    code = rom.read_bytes()
    if not 1 <= len(code) <= 2048:
        raise ValueError("payload must fit one sector")
    return code


def run_probe(probe, rom, cue, labels, budget, mode="synthetic", max_apicalls=None, vdc_snapshot=None,
              internal_scope=False):
    # Paths stay local-only: errors are sanitized to fixed codes below (no paths logged).
    # max_apicalls is an optional bounded APICALL capacity (default 8, allowed
    # 1..64); None keeps the historical 6-argument probe invocation unchanged.
    # vdc_snapshot is an optional non-invasive VDC observation flag (default
    # disabled; True/1 enables, False/0/None keeps historical behavior). When
    # enabled, each APICALL record carries vdc_ar/vdc_cr/vdc_rcr/vdc_sr read via
    # GetState() pointers only (no MMIO, no SR-clear, no extra steps). The
    # commercial output stays structural (integer fields only).
    # internal_scope is an optional Python-only opt-in (no CLI flag, like
    # vdc_snapshot) forwarded as the 9th probe argument "internal": the caller
    # scope becomes the EXCLUSIVE BIOS-internal range ($E000-$FFFF outside the
    # TABLE window) instead of the default WRAM payload range. False keeps the
    # historical 6/7/8-argument invocation unchanged.
    if max_apicalls is not None:
        if (isinstance(max_apicalls, bool) or not isinstance(max_apicalls, int)
                or not 1 <= max_apicalls <= 64):
            raise ValueError("max_apicalls must be an int in 1..64")
    if vdc_snapshot is not None:
        if isinstance(vdc_snapshot, bool):
            vdc_flag = 1 if vdc_snapshot else 0
        elif isinstance(vdc_snapshot, int) and vdc_snapshot in (0, 1):
            vdc_flag = vdc_snapshot
        else:
            raise ValueError("vdc_snapshot must be a bool or 0/1")
    else:
        vdc_flag = None
    if not isinstance(internal_scope, bool):
        raise ValueError("internal_scope must be a bool")
    try:
        # One place materializes the positional defaults: argv is always
        # <...mode> [max_apicalls] [vdc_flag] [internal], so a flag can never
        # shift or duplicate another. An explicit cap is never overridden.
        cap = max_apicalls
        vdc = vdc_flag
        if internal_scope:
            cap = 8 if cap is None else cap
            vdc = 0 if vdc is None else vdc
        elif vdc is not None and cap is None:
            cap = 8
        cmd = [str(probe), str(rom), str(cue), str(labels), str(budget), mode]
        if cap is not None:
            cmd.append(str(cap))
        if vdc is not None:
            cmd.append(str(vdc))
        if internal_scope:
            cmd.append("internal")
        result = subprocess.run(cmd,
                                check=True, capture_output=True, text=True, timeout=900)
    except subprocess.CalledProcessError:
        raise ValueError(f"probe execution failed (mode {mode})")
    except subprocess.TimeoutExpired:
        raise ValueError("probe timeout")
    # MEMDELTA is additive and emitted only when the probe's opt-in
    # OSS_PCE_PROBE_MEM_DELTA is enabled; its absence stays an empty list.
    records = {"CAP": [], "HIT": [], "PHASE": [], "RUN": [], "APICALL": [], "RETURN": [], "MEMDELTA": [], "POSCTL": [],
               "STWRITE": [], "APIRETURN": []}
    for raw in result.stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        # A probe record has the strict shape: UPPERCASE_TAG { ... }.
        # Core log chatter lacks this shape and is ignored; a probe-like
        # record with an unknown tag is still rejected (fail closed).
        if not re.match(r"^[A-Z][A-Z0-9_]* \{", line):
            tag = line.split()[0] if line.split() else ""
            # A known tag without its JSON body is never ignored.
            if tag in records:
                raise ValueError("probe output invalid")
            continue
        tag, sep, body = line.partition(" ")
        if tag not in records:
            raise ValueError("probe output invalid tag")
        if not sep or not body.strip():
            raise ValueError("probe output invalid")
        try:
            records[tag].append(json.loads(body))
        except (ValueError, TypeError):
            raise ValueError("probe output invalid")
    if len(records["RUN"]) != 2:
        raise ValueError("probe did not complete cold and warm runs")
    if mode == "commercial":
        assert_commercial_clean(records)
    # Pair RETURN/POSCTL and finalize read-address validity (fail closed).
    records["READADDR"] = finalize_read_addr(records)
    return records


def assert_commercial_clean(records):
    """Fail-closed audit of all commercial probe tags (CAP/HIT/PHASE/RUN/APICALL)."""
    for rows in records.values():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("commercial output row is not an object")
            if any(k.endswith("_hex") for k in row):
                raise ValueError("commercial output contains RAM dump fields")
            if {"stack_b0", "stack_b1", "stack_word"} & set(row):
                raise ValueError("commercial output contains raw stack values")


DEFAULT_PRIVATE_PARENT = Path("/tmp/oss-pce-cd-bios-private/issue635-private")


def list_registered_worktrees(root):
    """Registered worktree absolute paths via `git worktree list --porcelain` (fail-closed)."""
    try:
        result = subprocess.run(["git", "-C", str(root), "worktree", "list", "--porcelain"],
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("worktree enumeration failed") from error
    if result.returncode != 0:
        raise ValueError("worktree enumeration failed")
    paths = []
    for line in result.stdout.splitlines():
        if line.startswith("worktree "):
            wt = Path(line[len("worktree "):].strip())
            if wt.is_absolute():
                paths.append(Path(os.path.realpath(wt)))
    if not paths:
        raise ValueError("worktree enumeration failed")
    return paths


def _is_within(child, parent):
    child = Path(os.path.realpath(child))
    parent = Path(os.path.realpath(parent))
    return child == parent or child.is_relative_to(parent)


def _ancestor_has_git(start):
    """True if any ancestor (including start) contains a .git entry (clone/worktree)."""
    current = Path(os.path.abspath(start))
    while True:
        try:
            os.lstat(current / ".git")
            return True
        except FileNotFoundError:
            pass
        except OSError:
            # Unreadable ancestor: treat as Git-managed (fail-closed).
            return True
        if current.parent == current:
            return False
        current = current.parent


def validate_commercial_output(path, root=ROOT, private_parent=None):
    """Fail-closed validation for the local-only commercial evidence path.

    Output must be a NEW file directly under a dedicated private parent
    (default /tmp/oss-pce-cd-bios-private/issue635-private, 0700 owned), outside the repo
    and every registered worktree, with no Git ancestor. See save function
    for the authoritative fd-pinned write.
    """
    if not path:
        raise ValueError("commercial output must be absolute")
    supplied = Path(path)
    if str(supplied) in ("", "."):
        raise ValueError("commercial output must be absolute")
    if not supplied.is_absolute():
        raise ValueError("commercial output must be absolute")
    out = Path(os.path.abspath(os.fspath(supplied)))
    root_abs = Path(os.path.realpath(root))
    _ = root_abs
    want_parent = Path(os.path.abspath(os.fspath(private_parent))) if private_parent else DEFAULT_PRIVATE_PARENT
    if out == Path("/") or out == Path.home():
        raise ValueError("commercial output must be a file under private parent")
    if out.parent != want_parent:
        raise ValueError("commercial output must be directly under private parent")
    if out == want_parent or out.is_relative_to(root_abs):
        raise ValueError("commercial output must be outside the repository")
    # Registered worktrees (fail-closed on enumeration failure).
    for wt in list_registered_worktrees(root):
        if _is_within(out, wt):
            raise ValueError("commercial output must be outside worktrees")
    # Unknown clones: any Git ancestor of the private parent / output is forbidden.
    if _ancestor_has_git(out.parent):
        raise ValueError("commercial output must be outside worktrees")
    parent = out.parent
    try:
        st = os.lstat(parent)
    except OSError:
        raise ValueError("commercial output parent missing")
    if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
        raise ValueError("commercial output parent is not a directory")
    if Path(os.path.realpath(parent)) != parent:
        raise ValueError("commercial output parent contains symlink")
    if st.st_uid != os.getuid():
        raise ValueError("commercial output parent not owned")
    if stat.S_IMODE(st.st_mode) & 0o077:
        raise ValueError("commercial output parent must be private (0700)")
    try:
        fst = os.lstat(out)
        if stat.S_ISLNK(fst.st_mode):
            raise ValueError("commercial output must not be symlink")
        raise ValueError("commercial output already exists (no overwrite)")
    except FileNotFoundError:
        pass
    return out


def save_commercial_evidence(dest, text, root=ROOT, private_parent=None):
    """Write evidence via the pinned parent directory fd (authoritative TOCTOU check).

    Validates lexically, then opens the private parent with
    O_DIRECTORY|O_NOFOLLOW, re-verifies ownership/permissions via fstat, and
    creates the file with O_CREAT|O_EXCL|O_WRONLY|O_NOFOLLOW mode 0600 through
    dir_fd. On any mid-write failure the partial file is left in place (never
    deleted) and ValueError is raised (never a success).
    """
    out = validate_commercial_output(dest, root=root, private_parent=private_parent)
    if not hasattr(os, "O_NOFOLLOW") or os.O_NOFOLLOW is None:
        raise ValueError("O_NOFOLLOW unavailable (BLOCKED)")
    if not hasattr(os, "O_DIRECTORY"):
        raise ValueError("O_DIRECTORY unavailable (BLOCKED)")
    parent = out.parent
    try:
        parent_fd = os.open(str(parent), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as error:
        raise ValueError("commercial output parent open failed") from error
    try:
        fst = os.fstat(parent_fd)
        if not stat.S_ISDIR(fst.st_mode):
            raise ValueError("commercial output parent is not a directory")
        if fst.st_uid != os.getuid():
            raise ValueError("commercial output parent not owned")
        if stat.S_IMODE(fst.st_mode) & 0o077:
            raise ValueError("commercial output parent must be private (0700)")

        data = text.encode("utf-8")
        try:
            file_fd = os.open(out.name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=parent_fd)
        except FileExistsError as error:
            raise ValueError("commercial output already exists (no overwrite)") from error
        except OSError as error:
            raise ValueError("commercial output create failed") from error
        try:
            info = os.fstat(file_fd)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("commercial output is not a regular file")
            written = 0
            while written < len(data):
                try:
                    n = os.write(file_fd, data[written:])
                except OSError as error:
                    raise ValueError("commercial output write failed") from error
                if n == 0:
                    raise ValueError("commercial output write failed")
                written += n
        finally:
            try:
                os.close(file_fd)
            except OSError as error:
                raise ValueError("commercial output close failed") from error
    finally:
        try:
            os.close(parent_fd)
        except OSError as error:
            raise ValueError("commercial output parent close failed") from error
    return out


def parse_probe_labels(path: Path) -> dict:
    """Map label name -> address from a probe labels file (`name hexaddr` per line)."""
    labels = {}
    for line in path.read_text(encoding="ascii").splitlines():
        parts = line.split()
        if not parts:
            continue
        if len(parts) != 2:
            raise ValueError(f"labels file malformed line: {line!r}")
        name, value = parts
        try:
            address = int(value, 16)
        except ValueError:
            raise ValueError(f"labels file bad address for {name}") from None
        if type(address) is not int or not 0 <= address <= 0xFFFF:
            raise ValueError(f"labels file address out of range for {name}")
        if name in labels and labels[name] != address:
            raise ValueError(f"contradictory addresses for label {name}")
        labels[name] = address
    return labels


def verify_stub_bytes(rom_path: Path, stub_addr: int) -> bool:
    """Verify the label-derived stub against the executed ROM bytes (fail-closed).

    The DEV `api_unimplemented` stub is a nonreturning BRA self-loop (`80 FE`);
    a stale label (or a label from another build) points at bytes that are not
    this loop and must be rejected. The address must lie in the BIOS window
    ($E000-$FFFF, bank-0 file offset `addr - $E000`) and the ROM must be a full
    256 KiB image. Returns True on match; raises ValueError otherwise.
    """
    if type(stub_addr) is not int or not 0xE000 <= stub_addr <= 0xFFFF:
        raise ValueError(f"stub address {stub_addr!r} outside BIOS window $E000-$FFFF")
    try:
        data = Path(rom_path).read_bytes()
    except OSError:
        raise ValueError("stub ROM unreadable") from None
    if len(data) != 256 * 1024:
        raise ValueError("stub ROM is not a 256 KiB image")
    offset = stub_addr - 0xE000
    if offset + 2 > 0x2000:
        raise ValueError("stub address outside bank-0 window")
    if bytes(data[offset:offset + 2]) != bytes((0x80, 0xFE)):
        raise ValueError(f"stub bytes at ${stub_addr:04X} are not the BRA self-loop")
    return True


def resolve_commercial_stub(labels_path, rom_path):
    """Resolve and verify the commercial stub label against the executed ROM.

    Returns the verified api_unimplemented address, or None when the labels
    file parses but carries no api_unimplemented key (observation may proceed
    with facts preserved; confirmation is then capped at UNKNOWN). Raises
    ValueError on an unreadable file, malformed lines, contradictory
    addresses, or a present-but-unverifiable stub (window/bytes mismatch), so
    a bad labels file can never be silently treated as empty.
    """
    try:
        labels = parse_probe_labels(labels_path)
    except OSError as error:
        raise ValueError(f"commercial labels unreadable: {error}") from None
    stub = labels.get("api_unimplemented")
    if stub is None:
        return None
    verify_stub_bytes(rom_path, stub)
    return stub


def check_direct_cycle(call, run, stub_addr, cycle, name):
    """Fail-closed DIRECT positive-control judgment for one cold/warm cycle.

    Verifies the observed classification itself (method == DIRECT), the entry
    PC against the verified stub, strict non-table membership, and the stub
    halt (reason + X). Every field uses .get so a missing key fails instead
    of raising. Returns the list of failures (empty means the cycle passes).
    JSR/JMP/NOCALL/SPIN paths are untouched by this helper.
    """
    fails = []
    method = classify_apicall(call, stub_addr)
    if method != "DIRECT":
        fails.append(f"{cycle}: method {method} != DIRECT (delta {call.get('sp_delta')})")
    if call.get("in_table") is not False:
        fails.append(f"{cycle}: direct stub was classified as table entry")
    if call.get("entry_pc") != stub_addr:
        fails.append(f"{cycle}: entry {call.get('entry_pc')!r} != stub ${stub_addr:04X}")
    if run.get("reason") != "api_unimplemented" or run.get("x") != 2:
        fails.append(f"{cycle}: direct stub halt {run.get('reason')} x={run.get('x')}")
    return fails


def classify_apicall(call, stub_addr):
    """Return JSR/JMP/INTERRUPT/DIRECT/IRQ/OTHER based on SP delta and entry PC.

    stub_addr is the verified loader BIOS api_unimplemented address for the
    executed ROM (explicit, never a stale default). Omission raises TypeError;
    an explicit None means the stub is unknown and never yields DIRECT.
    Table entries (JSR/JMP/INTERRUPT) never consult the stub.
    """
    if stub_addr is not None:
        if type(stub_addr) is not int or not 0xE000 <= stub_addr <= 0xFFFF:
            raise ValueError(f"stub address {stub_addr!r} outside BIOS window $E000-$FFFF")
    if call["in_table"]:
        if call["sp_delta"] == 2:
            return "JSR"
        if call["sp_delta"] == 0:
            return "JMP"
        if call["sp_delta"] == 3:
            return "INTERRUPT"
        return "OTHER"
    # Non-table BIOS entry: stub direct vs interrupt vector vs other.
    # LOW-1: the stub comparison is guarded so stub None + missing entry
    # (None == None) can never be DIRECT; a missing/non-int entry_pc falls
    # through fail-closed to IRQ/OTHER_DIRECT without raising.
    entry = call.get("entry_pc")
    if stub_addr is not None and entry == stub_addr:
        return "DIRECT"
    if call["sp_delta"] == 3 or (type(entry) is int and entry >= 0xFFF0):
        return "IRQ"
    return "OTHER_DIRECT"


def jsr_confirmed(call):
    """True only with table entry + SP delta 2 + internal return MATCH (MPR1 WRAM)."""
    return (call.get("in_table") is True and call.get("sp_delta") == 2
            and call.get("stack_check") == "MATCH"
            and call.get("return_matches_caller") is True
            and isinstance(call.get("mpr"), list) and len(call["mpr"]) == 8
            and call["mpr"][1] == 0xF8)


def classify_commercial(records, stub_addr):
    """Verdict for a commercial run: distinguish confirmed entry from pre-API blocks.

    stub_addr is the verified api_unimplemented address for the executed ROM,
    or None when no usable label exists. An explicit None never yields DIRECT;
    table JSR/JMP confirmation does not consult the stub. CONFIRMED additionally
    requires a verified (non-None) stub and halt PCs at that stub: table JSRs
    with an unverified stub stay UNKNOWN. Returns (verdict,
    detail) where verdict is one of
    API_ENTRY_CONFIRMED / PRE_API_BLOCKER_OBSERVED / UNKNOWN / INCOMPLETE / BUDGET / FAIL.
    Never promotes a budget or a truncated trace to a confirmation.
    """
    runs = records.get("RUN", [])
    apis = records.get("APICALL", [])
    if len(runs) != 2:
        return "FAIL", "missing cold/warm runs"
    if any(r.get("reason") == "budget" or r.get("halt_confirmed") is not True for r in runs):
        return "BUDGET", "no confirmed halt (budget is not a halt)"
    if any(r.get("apicall_truncated") is True for r in runs):
        return "INCOMPLETE", "APICALL trace truncated"
    by_cycle = {}
    for cycle in ("cold", "warm"):
        calls = [c for c in apis if c.get("cycle") == cycle]
        cruns = [r for r in runs if r.get("cycle") == cycle]
        if len(cruns) != 1:
            return "FAIL", f"run count for {cycle}"
        by_cycle[cycle] = (calls, cruns[0])
    cold_calls, cold_run = by_cycle["cold"]
    warm_calls, warm_run = by_cycle["warm"]
    if not cold_calls and not warm_calls:
        if cold_run["reason"] == "cd_halt_fail" and warm_run["reason"] == "cd_halt_fail":
            return "PRE_API_BLOCKER_OBSERVED", "no API entry; IPL validation halt in both cycles"
        return "UNKNOWN", "no API entry and no clear pre-API halt"
    # Confirmed entry needs a table JSR/JMP sequence in both cycles, same
    # slot+method sequence, stub halt. A sequence longer than one is allowed
    # only when earlier calls are JSR (they returned, e.g. to an implemented
    # slot) and the last call leads to the stub halt; JMP is allowed only as
    # the last call (a JMP cannot return to make a further call).
    def entry_sequence(calls):
        if not calls:
            return None
        seq = []
        for idx, call in enumerate(calls):
            method = classify_apicall(call, stub_addr)
            if method == "JSR":
                if not jsr_confirmed(call):
                    return None
            elif method == "JMP":
                if idx != len(calls) - 1:
                    return None
            else:
                return None
            seq.append((call["slot"], method))
        return tuple(seq)
    cold_seq, warm_seq = entry_sequence(cold_calls), entry_sequence(warm_calls)
    if cold_seq is None or warm_seq is None:
        return "UNKNOWN", "entry present without JSR/JMP evidence"
    if cold_seq != warm_seq:
        return "UNKNOWN", "cold/warm entries differ"
    if cold_run["reason"] != "api_unimplemented" or warm_run["reason"] != "api_unimplemented":
        return "UNKNOWN", "entry does not lead to stub halt"
    # MEDIUM-1: CONFIRMED additionally requires a verified stub and halt PCs
    # at that stub. Table JSRs with an unverified stub (or a halt elsewhere
    # that merely names the stub) stay UNKNOWN; observed facts are preserved.
    if stub_addr is None:
        return "UNKNOWN", "stub address unverified; table entry observed but stub halt unconfirmed"
    if cold_run.get("pc") != stub_addr or warm_run.get("pc") != stub_addr:
        return "UNKNOWN", "halt PC is not the verified stub address"
    if len(cold_seq) == 1:
        return "API_ENTRY_CONFIRMED", f"first table entry slot {cold_seq[0][0]} {cold_seq[0][1]} in both cycles"
    return ("API_ENTRY_CONFIRMED",
            f"table entry sequence {list(cold_seq)} in both cycles, stub halt on last call")


def auto_labels_for_rom(rom_path: Path, out_dir: Path) -> Path:
    """Build probe labels from the loader ROM's sibling .lbl (fail-closed).

    rom_path must be a build_ipl_loader_bios ROM
    (dev-ipl-loader-bios-not-compatible-<variant>.pce) with its
    ipl-loader-bios-<variant>.lbl beside it. cd_halt_ok is a dummy reset
    address: the commercial payload halt is unknown, and the dummy never
    holds for 64 steps, so it cannot confirm as a halt. Only DEV BIOS
    addresses are written (no private media data).
    """
    name = rom_path.name
    prefix = "dev-ipl-loader-bios-not-compatible-"
    if not name.startswith(prefix) or not name.endswith(".pce"):
        raise ValueError("cannot derive loader variant for auto labels; supply --commercial-labels")
    variant = name[len(prefix):-len(".pce")]
    lbl_path = rom_path.parent / f"ipl-loader-bios-{variant}.lbl"
    if not lbl_path.is_file():
        raise ValueError("loader labels not found for auto labels; supply --commercial-labels")
    from build_cdload_exec import parse_labels
    stub = parse_labels(lbl_path)
    for needed in ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt", "reset"):
        if needed not in stub:
            raise ValueError("loader labels missing required symbols for auto labels")
    dummy = stub["reset"]
    if dummy in (stub["cd_halt_fail"], stub["cd_unexpected_interrupt"], stub["api_unimplemented"]):
        raise ValueError("loader labels collision for auto labels")
    out_dir.mkdir(parents=True, exist_ok=True)
    labels_path = out_dir / f"commercial-labels-{variant}.labels"
    labels_path.write_text(
        f"cd_halt_ok {dummy:04x}\n"
        f"cd_halt_fail {stub['cd_halt_fail']:04x}\n"
        f"cd_unexpected_interrupt {stub['cd_unexpected_interrupt']:04x}\n"
        f"api_unimplemented {stub['api_unimplemented']:04x}\n", encoding="ascii")
    return labels_path


def resolve_commercial_cue(rom_dir: Path, cue_override, index: int | None) -> Path:
    """Resolve the commercial CUE from ./rom/ with fail-closed selection.

    cue_override (explicit --commercial-cue) must match one of the detected
    candidates; otherwise auto-detection + selection is used. All errors are
    sanitized (no media names or paths in the message).
    """
    candidates = commercial_media.detect_cue_files(rom_dir)
    if not candidates:
        raise ValueError("NOT_RUN: no commercial CUE found in ./rom/")
    if cue_override is not None:
        cue_path = Path(cue_override)
        # Reject traversal spellings fail-closed (realpath alone would allow ..).
        if ".." in cue_path.parts:
            raise ValueError("BLOCKED: CUE not among detected candidates")
        if not cue_path.is_absolute():
            cue_path = Path(rom_dir) / cue_path
        cue_real = Path(os.path.realpath(cue_path))
        matched = None
        for cand in candidates:
            if Path(os.path.realpath(cand)) == cue_real:
                matched = cand
                break
        if matched is None:
            raise ValueError("BLOCKED: CUE not among detected candidates")
        selected = commercial_media.select_cue(candidates, index)
        if Path(os.path.realpath(selected)) != cue_real:
            raise ValueError("BLOCKED: --commercial-cue does not match --commercial-index")
        cue_path = matched
    else:
        cue_path = commercial_media.select_cue(candidates, index)
    commercial_media.validate_cue(cue_path, rom_dir)
    return cue_path


def snapshot_media(cue_path: Path, rom_dir: Path) -> dict:
    """Snapshot validated media identity (dev/ino/size/mtime/ctime) for TOCTOU detection.

    The probe re-opens the CUE by path (path-based API), so validation and use
    cannot be atomic without an fd handoff. This snapshot is recorded before
    the probe and verified after; any swap during the probe is detected and
    the result is discarded as FAIL (never trusted). The narrow pre-probe
    check-then-open window itself cannot be eliminated from Python alone.
    """
    validated = commercial_media.validate_cue(cue_path, rom_dir)
    snap = {}
    for path in [Path(cue_path), *validated]:
        try:
            st = os.lstat(path)
        except OSError:
            raise ValueError("BLOCKED: media changed before probe")
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise ValueError("BLOCKED: media changed before probe")
        snap[str(path)] = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    return snap


def verify_media_unchanged(snap: dict) -> None:
    for path_str, old in snap.items():
        try:
            st = os.lstat(path_str)
        except OSError:
            raise ValueError("FAIL commercial observation: media changed during probe")
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise ValueError("FAIL commercial observation: media changed during probe")
        if (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns) != old:
            raise ValueError("FAIL commercial observation: media changed during probe")


def read_addr_observation_cycles(records):
    """Cycles with a read-address observation, from RETURN/POSCTL records.

    Strict: a read-address RETURN (or any POSCTL) without a string cycle is
    malformed and refused, never skipped into a "no observation" default.
    """
    cycles = set()
    for row in records.get("RETURN", []):
        if isinstance(row, dict) and "read_addr_mode" in row:
            if not isinstance(row.get("cycle"), str):
                raise ValueError("read-addr RETURN missing cycle")
            cycles.add(row["cycle"])
    for row in records.get("POSCTL", []):
        if not isinstance(row, dict) or not isinstance(row.get("cycle"), str):
            raise ValueError("POSCTL missing cycle")
        cycles.add(row["cycle"])
    return cycles


# RUN fields that finalize_read_addr requires for an observation cycle. Kept as
# an explicit allowlist: the whole RUN record is never persisted.
READ_ADDR_RUN_FIELDS = ("read_addr_discarded", "read_addr_cleanup_failed")


def evidence_runs(records):
    """Project persisted per-run evidence (structural ints/bools only).

    Additive schema: each RUN keeps `apicall_truncated` (bool) plus
    `apicall_dropped` (int >= 0); readers use `.get(..., default)` so older
    evidence without the key still loads. Truncation invariant:
    truncated is True iff dropped > 0.

    For a cycle with a read-address observation, the allowlisted cleanup
    fields are required with their exact nonnegative-int types so the saved
    JSON can be re-judged by finalize_read_addr. They are never defaulted to
    zero; a missing or malformed value fails the write.
    """
    observed = read_addr_observation_cycles(records)
    rows = []
    for r in records["RUN"]:
        row = {k: r[k] for k in ("cycle", "reason", "pc", "x", "halt_confirmed", "step")}
        row.update({"apicall_truncated": r.get("apicall_truncated", False),
                    "apicall_dropped": r.get("apicall_dropped", 0)})
        if r["cycle"] in observed:
            for field in READ_ADDR_RUN_FIELDS:
                value = r.get(field)
                if type(value) is not int or isinstance(value, bool) or value < 0:
                    raise ValueError(f"RUN {field} is not a nonnegative int")
                row[field] = value
        rows.append(row)
    return rows


def commercial_evidence(records, verdict, detail):
    """Local-only commercial evidence: structural records, no RAM dumps or paths.

    APICALL/RETURN/POSCTL/READADDR are kept so a watched call's entry state and
    its correlated post-return candidate are reproducible from the saved JSON
    instead of being discarded after the run. RETURN is a stack-correlation
    candidate, not a confirmed executed return (R4.3).
    """
    return {"verdict": verdict, "detail": detail,
            "apicalls": records["APICALL"], "returns": records["RETURN"],
            "posctl": records["POSCTL"], "readaddr": records["READADDR"],
            "runs": evidence_runs(records)}


def finalize_saved_read_addr(evidence):
    """Re-judge a saved commercial evidence object with finalize_read_addr.

    The saved schema uses lowercase group names; map them back explicitly.
    Old evidence without a READADDR field is reported as unverifiable rather
    than treated as a clean observation. Missing groups are never defaulted.
    """
    if not isinstance(evidence, dict):
        raise ValueError("saved evidence is not an object")
    if "readaddr" not in evidence:
        raise ValueError("saved evidence has no READADDR field")
    groups = {}
    for saved, probe in (("returns", "RETURN"), ("posctl", "POSCTL"), ("runs", "RUN")):
        if saved not in evidence:
            raise ValueError(f"saved evidence is missing {saved}")
        groups[probe] = evidence[saved]
    return finalize_read_addr(groups)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def finalize_read_addr(records):
    """Pair RETURN/POSCTL read-address records strictly per (cycle, seq).

    Fail closed on duplicates, orphans (POSCTL without RETURN), unterminated
    observations (RETURN without POSCTL) and malformed fields. Validity is
    finalized here, after the positive control completed, never from RETURN
    alone: it additionally requires the POSCTL pc control to have fired, the
    debugger breakpoints to have been enabled, a non-ambiguous structural
    result, read_addr_valid, target_hits reconciled with the RETURN hit count,
    and a clean cycle cleanup. A zero hit count is never reported as
    "unread": membership stays "unknown" unless a target hit was observed.
    RUN/cleanup evidence is required per observation cycle (no default clean).
    """
    if not isinstance(records, dict):
        raise ValueError("records must be an object")
    returns_list = records.get("RETURN", [])
    controls_list = records.get("POSCTL", [])
    runs_list = records.get("RUN", [])
    if not isinstance(returns_list, list) or not isinstance(controls_list, list) or not isinstance(runs_list, list):
        raise ValueError("record groups must be lists")

    returns = {}
    for row in returns_list:
        if not isinstance(row, dict):
            raise ValueError("read-addr RETURN is not an object")
        if "read_addr_mode" not in row:
            continue
        key = (row.get("cycle"), row.get("seq"))
        _require(isinstance(key[0], str) and type(key[1]) is int,
                 "read-addr RETURN missing cycle/seq")
        _require(key not in returns, "duplicate read-addr RETURN")
        _require(type(row.get("read_addr_hits")) is int and not isinstance(row.get("read_addr_hits"), bool)
                 and row["read_addr_hits"] >= 0,
                 "read-addr RETURN has no nonnegative hit count")
        _require(isinstance(row.get("read_addr_structural_valid"), bool),
                 "read-addr RETURN has no structural validity")
        _require(isinstance(row.get("read_addr_stop_on_breakpoint"), bool),
                 "read-addr RETURN has no stop_on_breakpoint flag")
        _require(row.get("read_addr_pc") in ("pending", "unavailable"),
                 "read-addr RETURN must not finalize before the positive control")
        returns[key] = row

    controls = {}
    for row in controls_list:
        if not isinstance(row, dict):
            raise ValueError("POSCTL is not an object")
        key = (row.get("cycle"), row.get("seq"))
        _require(isinstance(key[0], str) and type(key[1]) is int, "POSCTL missing cycle/seq")
        _require(key in returns, "orphan POSCTL without a matching RETURN")
        _require(key not in controls, "duplicate POSCTL")
        _require(isinstance(row.get("pc_valid"), bool), "POSCTL has no boolean pc_valid")
        _require(isinstance(row.get("read_addr_valid"), bool), "POSCTL has no boolean read_addr_valid")
        _require(isinstance(row.get("stop_on_breakpoint"), bool), "POSCTL has no stop_on_breakpoint")
        _require(isinstance(row.get("state"), str), "POSCTL has no state")
        _require(type(row.get("pc_hits")) is int and not isinstance(row.get("pc_hits"), bool)
                 and row["pc_hits"] >= 0, "POSCTL has no nonnegative pc_hits")
        _require(type(row.get("target_hits")) is int and not isinstance(row.get("target_hits"), bool)
                 and row["target_hits"] >= 0, "POSCTL has no nonnegative target_hits")
        controls[key] = row

    # RUN / cleanup evidence: strict per observation cycle, no default-to-clean.
    # A RUN for a cycle with no read-address observation carries no cleanup
    # evidence (other probes emit RUN records too); only observation cycles are
    # required to prove their cleanup fields.
    obs_cycles = {key[0] for key in returns} | {key[0] for key in controls}
    runs_by_cycle = {}
    for run in runs_list:
        if not isinstance(run, dict):
            raise ValueError("RUN is not an object")
        cycle = run.get("cycle")
        _require(isinstance(cycle, str), "RUN missing cycle")
        _require(cycle not in runs_by_cycle, "duplicate RUN")
        runs_by_cycle[cycle] = run

    for cycle in obs_cycles:
        _require(cycle in runs_by_cycle, "missing RUN for observation cycle")
        run = runs_by_cycle[cycle]
        for field in ("read_addr_discarded", "read_addr_cleanup_failed"):
            value = run.get(field)
            _require(type(value) is int and not isinstance(value, bool) and value >= 0,
                     f"RUN {field} is not a nonnegative int")

    cycle_failed = {cycle for cycle in obs_cycles
                    if runs_by_cycle[cycle]["read_addr_discarded"]
                    or runs_by_cycle[cycle]["read_addr_cleanup_failed"]}

    # Every RETURN must have a paired POSCTL (unterminated refused).
    for key in returns:
        _require(key in controls, "unterminated read-addr observation (RETURN without POSCTL)")

    results = []
    for key, ret in returns.items():
        ctl = controls[key]
        enabled = (ret["read_addr_stop_on_breakpoint"] is True
                   and ctl["stop_on_breakpoint"] is True)
        valid = (ret["read_addr_structural_valid"] is True
                 and ctl["pc_valid"] is True
                 and ctl["read_addr_valid"] is True
                 and enabled
                 and ctl["state"] == "ok"
                 and ctl["pc_hits"] > 0
                 and ctl["target_hits"] == ret["read_addr_hits"]
                 and key[0] not in cycle_failed)
        hits = ret["read_addr_hits"]
        results.append({"cycle": key[0], "seq": key[1], "hits": hits,
                        "pc_hits": ctl["pc_hits"], "pc_valid": ctl["pc_valid"],
                        "target_hits": ctl["target_hits"],
                        "valid": valid, "state": ctl["state"],
                        "membership": "read" if valid and hits > 0 else "unknown"})
    return results


def synthetic_case(tmp: Path, probe, bios, stub, name, defines, expect_slot, expect_method, budget=20_000_000,
                   origin=0x3000, sta=0x3000, entry=None, nsec=1, public=False, max_apicalls=None):
    if entry is None:
        entry = origin
    stub_addr = stub["api_unimplemented"]
    if type(stub_addr) is not int or not 0xE000 <= stub_addr <= 0xFFFF:
        raise ValueError(f"{name}: stub address {stub_addr!r} outside BIOS window $E000-$FFFF")
    # MAJOR-3: the label must describe the executed ROM (stale labels from
    # another build point at bytes that are not the BRA self-loop).
    verify_stub_bytes(bios, stub_addr)
    defines = list(defines)
    if "-DDIRECT_STUB" in defines:
        # The DIRECT payload jumps at the real stub, not a hardcoded address:
        # the loader layout (hence the stub) moves with DEV changes (#744).
        defines.append(f"-DSTUB=${stub_addr:04X}")
    code = build_payload(tmp, name, defines, origin=origin)
    if "-DDIRECT_STUB" in defines:
        # MAJOR-1: the assembled payload must jump at the label-derived stub
        # (JMP absolute at code offset 11: 4C lo hi); a mismatch means the
        # executed ROM and the payload disagree about the stub.
        if len(code) < 14 or code[11] != 0x4C or code[12] != (stub_addr & 0xFF) \
                or code[13] != ((stub_addr >> 8) & 0xFF):
            raise ValueError(f"{name}: payload JMP target does not match label ${stub_addr:04X}")
    if origin == sta:
        body = L.body_for(code, nsec)
    else:
        # Code lives at (entry - sta) inside the loaded image; filler elsewhere.
        # This exercises callers in the $8000-$DFFF PUBLIC regions (entry >= $8000,
        # sta < $8000) without needing IPLSTA itself to be >= $8000.
        total = nsec * L.SECTOR
        filler = bytearray(L.pattern(i, 0x21) for i in range(total))
        off = entry - sta
        if off < 0 or off + len(code) > total:
            raise ValueError(f"{name}: payload code does not fit loaded image at entry")
        filler[off:off + len(code)] = code
        body = bytes(filler)
    mprs = [0, 1, 2, 3, 4] if public else L.MPRS_STD
    info = L.info_sector(2, nsec, sta, entry, mprs, 0, sum(body) & 0xFFFF)
    cue = L.make_disc(tmp / name, L.case_disc({"n": nsec, "iplblk": 2}, body, info))
    labels = tmp / f"{name}.labels"
    labels.write_text(f"cd_halt_ok {stub['payload_halt']:04x}\n" if "payload_halt" in stub else "", encoding="ascii")
    # payload_halt address comes from the payload label file; the loader BIOS does not contain it.
    # The harness maps the payload halt to cd_halt_ok for the probe's halt set.
    # Read it from the build label file written by build_payload.
    import re
    lbl_text = (tmp / f"{name}.lbl").read_text()
    m = re.search(r"^al ([0-9A-Fa-f]{6}) \.payload_halt$", lbl_text, re.M)
    if not m:
        raise ValueError(f"{name}: payload_halt label missing")
    halt = int(m.group(1), 16)
    labels.write_text(f"cd_halt_ok {halt:04x}\n"
                      f"cd_halt_fail {stub['cd_halt_fail']:04x}\n"
                      f"cd_unexpected_interrupt {stub['cd_unexpected_interrupt']:04x}\n"
                      f"api_unimplemented {stub['api_unimplemented']:04x}\n", encoding="ascii")
    records = run_probe(probe, bios, cue, labels, budget, "synthetic",
                        max_apicalls=max_apicalls)
    verdicts = []
    for cycle in ("cold", "warm"):
        calls = [c for c in records["APICALL"] if c["cycle"] == cycle]
        runs = [r for r in records["RUN"] if r["cycle"] == cycle]
        if len(runs) != 1:
            raise ValueError(f"{name} {cycle}: RUN count")
        verdicts.append({"cycle": cycle, "calls": calls, "run": runs[0]})
    # Judge per cycle
    fails = []
    for v in verdicts:
        calls, run = v["calls"], v["run"]
        if expect_method == "SPIN":
            if calls:
                fails.append(f"{v['cycle']}: unexpected APICALL on spin {calls}")
            if run["reason"] != "budget" or run["halt_confirmed"]:
                fails.append(f"{v['cycle']}: spin must be budget, got {run['reason']} {run['halt_confirmed']}")
        elif expect_method == "NOCALL":
            if calls:
                fails.append(f"{v['cycle']}: unexpected APICALL {calls}")
            if run["reason"] != "cd_halt_ok" or not run["halt_confirmed"]:
                fails.append(f"{v['cycle']}: expected cd_halt_ok halt, got {run['reason']} {run['halt_confirmed']}")
        else:
            if len(calls) != 1:
                fails.append(f"{v['cycle']}: expected exactly one APICALL, got {len(calls)}")
                continue
            call = calls[0]
            method = classify_apicall(call, stub["api_unimplemented"])
            if expect_method == "DIRECT":
                # MEDIUM-2: the positive control must verify its own observed
                # classification, entry PC, and non-table membership — not just
                # the halt. A misobserved entry with a stub halt still fails.
                fails.extend(check_direct_cycle(call, run, stub_addr, v["cycle"], name))
            else:
                if not call["in_table"] or call["slot"] != expect_slot:
                    fails.append(f"{v['cycle']}: slot {call} != {expect_slot}")
                if method != expect_method:
                    fails.append(f"{v['cycle']}: method {method} != {expect_method} (delta {call['sp_delta']})")
                if expect_method == "JSR":
                    if call["mpr"][1] != 0xF8:
                        fails.append(f"{v['cycle']}: MPR1 != $F8, stack assumption invalid")
                    elif call.get("stack_check") != "MATCH" or call.get("return_matches_caller") is not True:
                        fails.append(f"{v['cycle']}: JSR return not confirmed by internal check")
                # Entry regs must match preset (JMP case loads MARK into A before jumping).
                if not (call["caller_a"] in (0xAA, 0xAB) and call["caller_x"] == 0x11 and call["caller_y"] == 0x22):
                    fails.append(f"{v['cycle']}: entry regs {call} != preset AA/AB,11,22")
                if run["reason"] != "api_unimplemented" or run["x"] != expect_slot:
                    fails.append(f"{v['cycle']}: halt {run['reason']} x={run['x']}")
    if fails:
        raise ValueError(f"{name} failed: {fails}")
    return verdicts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("debug", "release"), default="debug")
    parser.add_argument("--commercial", action="store_true",
                        help="opt-in commercial measurement from ./rom/ (required for any --commercial-* option)")
    parser.add_argument("--commercial-index", type=int, default=None,
                        help="select detected CUE by sorted index when ./rom/ has multiple CUEs")
    parser.add_argument("--rom-dir", type=Path, default=None,
                        help="test hook: override ./rom location (hosts tests only); default auto-resolves ./rom/")
    parser.add_argument("--commercial-rom", type=Path)
    parser.add_argument("--commercial-cue", type=Path,
                        help="explicit CUE override, must match a detected ./rom/ candidate")
    parser.add_argument("--commercial-labels", type=Path,
                        help="probe labels; auto-derived from the loader ROM when omitted")
    parser.add_argument("--commercial-output", type=Path,
                        help="local-only evidence JSON outside the repo (commercial mode requires this)")
    parser.add_argument("--commercial-auto-loader", action="store_true",
                        help="build the IPL loader ROM locally with the data-track INDEX 01 LBA derived "
                             "stat-only from the selected CUE (mutually exclusive with --commercial-rom)")
    parser.add_argument("--commercial-loader-format", choices=("public", "dev"), default="public",
                        help="IPL loader format for --commercial-auto-loader (default public)")
    parser.add_argument("--max-apicalls", type=int, default=None,
                        help="bounded APICALL capacity 1..64 (default: historical 8; "
                             "forwarded to the probe as argv[6] when explicit)")
    args = parser.parse_args()
    if args.max_apicalls is not None and not 1 <= args.max_apicalls <= 64:
        parser.error("--max-apicalls must be an int in 1..64")

    has_commercial_args = (
        args.commercial_rom is not None or args.commercial_cue is not None
        or args.commercial_labels is not None or args.commercial_output is not None
        or args.commercial_index is not None or args.rom_dir is not None
        or args.commercial_auto_loader or args.commercial_loader_format != "public")
    if has_commercial_args and not args.commercial:
        raise SystemExit("FAIL: commercial options require --commercial")
    # Synthetic runs never touch ./rom/ and never require --commercial.

    original = ROOT / "build" / args.mode / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
    if not original.is_file():
        raise SystemExit("BLOCKED: run make dev-rom first")
    out = ROOT / "build" / args.mode / "api-entry"
    out.mkdir(parents=True, exist_ok=True)

    if args.commercial:
        # Opt-in commercial mode: DEV BIOS + auto-detected ./rom/ CUE + labels + local-only output.
        if args.commercial_auto_loader and args.commercial_rom is not None:
            raise SystemExit("FAIL: --commercial-auto-loader and --commercial-rom are mutually exclusive")
        if not args.commercial_output or (not args.commercial_rom and not args.commercial_auto_loader):
            raise SystemExit("FAIL: commercial mode needs --commercial-rom or --commercial-auto-loader, "
                             "and --commercial-output")
        if args.rom_dir is not None and os.environ.get("OSS_PCE_ALLOW_ROM_DIR") != "1":
            raise SystemExit("FAIL: --rom-dir is a test hook requiring OSS_PCE_ALLOW_ROM_DIR=1")
        try:
            rom_dir = Path(os.path.abspath(args.rom_dir)) if args.rom_dir else commercial_media.resolve_rom_dir(ROOT)
        except ValueError as error:
            raise SystemExit(str(error))
        try:
            cue_path = resolve_commercial_cue(rom_dir, args.commercial_cue, args.commercial_index)
        except ValueError as error:
            raise SystemExit(str(error))
        try:
            dest = validate_commercial_output(args.commercial_output)
        except ValueError as error:
            raise SystemExit(f"FAIL commercial output rejected: {error}")
        # Snapshot before loader build/probe to keep the TOCTOU window narrow.
        try:
            snap = snapshot_media(cue_path, rom_dir)
        except ValueError as error:
            raise SystemExit(str(error))
        commercial_rom = args.commercial_rom
        if args.commercial_auto_loader:
            # Derive the data-track INDEX 01 LBA stat-only (no BIN read, no logging
            # of the value) and build the IPL loader locally in build/ (gitignored).
            try:
                sel = commercial_media.data_track_index01_lba(cue_path, rom_dir)
            except ValueError as error:
                raise SystemExit(str(error))
            try:
                verify_media_unchanged(snap)
            except ValueError as error:
                raise SystemExit(str(error))
            fmt = args.commercial_loader_format
            variant = f"comm-{fmt}"
            defines = ["-D", "IPL_PUBLIC"] if fmt == "public" else []
            try:
                commercial_rom, _symbols = build_ipl_loader_bios(
                    original, out, sel, args.mode, variant, defines, private_input=True)
            except Exception:
                raise SystemExit("FAIL commercial loader build")
            try:
                verify_media_unchanged(snap)
            except ValueError as error:
                raise SystemExit(str(error))
        if args.commercial_labels is not None:
            labels_path = args.commercial_labels
        else:
            try:
                labels_path = auto_labels_for_rom(commercial_rom, out)
            except ValueError as error:
                raise SystemExit(f"FAIL commercial labels: {error}")
        probe = compile_probe(out, "geargrafx_api_entry_probe.cpp", "geargrafx-api-entry-probe")
        # MAJOR-2/3 + MEDIUM-1: the commercial stub comes from the labels for
        # the executed ROM and is verified against its bytes. Malformed files,
        # unreadable files, and present-but-mismatched stubs are refused
        # before the probe runs, so Python and the C++ probe (which reads the
        # same file) can never disagree. A parsed file without
        # api_unimplemented yields explicit None: observation proceeds with
        # facts preserved, but stub reach can never be confirmed.
        try:
            commercial_stub = resolve_commercial_stub(labels_path, commercial_rom)
        except ValueError as error:
            raise SystemExit(f"FAIL commercial labels: {error}")
        budget = 80_000_000
        try:
            records = run_probe(probe, commercial_rom, cue_path, labels_path, budget, "commercial",
                                max_apicalls=args.max_apicalls)
        except ValueError as error:
            raise SystemExit(f"FAIL commercial observation: {error}")
        try:
            verify_media_unchanged(snap)
        except ValueError as error:
            raise SystemExit(str(error))
        verdict, detail = classify_commercial(records, commercial_stub)
        # Structural summary only (no paths/hashes/bytes; no stack values).
        for cycle in ("cold", "warm"):
            calls = [c for c in records["APICALL"] if c["cycle"] == cycle]
            runs = [r for r in records["RUN"] if r["cycle"] == cycle]
            trunc = runs[0].get("apicall_truncated", False) if runs else False
            dropped = runs[0].get("apicall_dropped", 0) if runs else 0
            print(f"cycle={cycle} apicalls={len(calls)} truncated={trunc} dropped={dropped} runs={[(r['reason'], r['halt_confirmed']) for r in runs]}")
            for c in calls:
                print(f"  caller={hex(c['caller_pc'])} entry={hex(c['entry_pc'])} table={c['in_table']} slot={c['slot']} "
                      f"delta={c['sp_delta']} method={classify_apicall(c, commercial_stub)} return={c.get('stack_check')}")
        evidence = commercial_evidence(records, verdict, detail)
        try:
            save_commercial_evidence(args.commercial_output, json.dumps(evidence, indent=2, sort_keys=True) + "\n")
        except ValueError as error:
            raise SystemExit(f"FAIL commercial evidence save failed: {error}")
        if verdict in ("API_ENTRY_CONFIRMED", "PRE_API_BLOCKER_OBSERVED"):
            print(f"OBSERVED commercial API-entry: {verdict} (structural only)")
            return 0
        print(f"NOT-CONFIRMED commercial API-entry: {verdict} ({detail})")
        return 1

    # Synthetic controls
    bios, _ = build_ipl_loader_bios(original, out, L.SEL, args.mode, "main")
    from build_cdload_exec import parse_labels
    stub = parse_labels(out / "ipl-loader-bios-main.lbl")
    for needed in ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"):
        if needed not in stub:
            raise SystemExit(f"BLOCKED: label {needed} missing")
    # The stub address is layout-derived (it moved $E24F -> $E245 with the #744
    # loader growth); pinning a constant here is what staled the harness.
    # synthetic_case re-checks the BIOS-window range per case.
    probe = compile_probe(out, "geargrafx_api_entry_probe.cpp", "geargrafx-api-entry-probe")
    with tempfile.TemporaryDirectory(prefix="pce-api-entry-") as tmp:
        tmp = Path(tmp)
        cases = [
            ("jsr_slot02", [f"-DJSR_SLOT=${entry_of(0x02):04X}"], 0x02, "JSR", 20_000_000),
            ("jsr_slot03", [f"-DJSR_SLOT=${entry_of(0x03):04X}"], 0x03, "JSR", 20_000_000),
            ("jmp_slot02", [f"-DJMP_SLOT=${entry_of(0x02):04X}"], 0x02, "JMP", 20_000_000),
            ("direct_stub", ["-DDIRECT_STUB"], 0x02, "DIRECT", 20_000_000),
            ("nocall", ["-DNOCALL"], None, "NOCALL", 20_000_000),
            ("spin", ["-DSPIN"], None, "SPIN", 500_000),
        ]
        for name, defines, slot, method, budget in cases:
            verdicts = synthetic_case(tmp, probe, bios, stub, name, defines, slot, method, budget,
                                      max_apicalls=args.max_apicalls)
            print(f"PASS {name} cold/warm method={method} slot={slot}")
        # High-region callers (PUBLIC loader, entry >= $8000): the probe must
        # watch the whole PUBLIC load range ($3000-$DFFF), not only $3000-$7FFF.
        # sta stays $3000 so the DEV sta-range check is not the variable under
        # test; entry is the payload origin in the high region.
        pub_bios, _ = build_ipl_loader_bios(original, out, L.SEL, args.mode, "public", ["-D", "IPL_PUBLIC"])
        # The PUBLIC loader is a different build with its own labels: the DEV/PUBLIC
        # stub addresses must not be mixed (each case uses its executed ROM's labels).
        pub_stub = parse_labels(out / "ipl-loader-bios-public.lbl")
        for needed in ("api_unimplemented", "cd_halt_fail", "cd_unexpected_interrupt"):
            if needed not in pub_stub:
                raise SystemExit(f"BLOCKED: public label {needed} missing")
        # nsec covers (entry - $3000) + one payload sector, rounded up.
        high_cases = [
            ("jsr_slot02_at_8000", [f"-DJSR_SLOT=${entry_of(0x02):04X}"], 0x02, "JSR", 0x8000, 11),
            ("jmp_slot02_at_9000", [f"-DJMP_SLOT=${entry_of(0x02):04X}"], 0x02, "JMP", 0x9000, 13),
            ("direct_stub_at_c000", ["-DDIRECT_STUB"], 0x02, "DIRECT", 0xC000, 19),
            ("nocall_at_8000", ["-DNOCALL"], None, "NOCALL", 0x8000, 11),
            ("spin_at_9000", ["-DSPIN"], None, "SPIN", 0x9000, 13),
        ]
        for name, defines, slot, method, origin, nsec in high_cases:
            budget = 500_000 if method == "SPIN" else 20_000_000
            synthetic_case(tmp, probe, pub_bios, pub_stub, name, defines, slot, method, budget,
                           origin=origin, sta=0x3000, entry=origin, nsec=nsec, public=True,
                           max_apicalls=args.max_apicalls)
            print(f"PASS {name} cold/warm method={method} slot={slot} origin=${origin:04X}")
    print("PASS synthetic API-entry controls (JSR/JMP/DIRECT/NOCALL/SPIN distinguished, incl. $8000/$9000/$C000 callers)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
