"""Run diagnostic System Card ROMs with official pinned Geargrafx C++ core.

No CPU simulation, commercial disc or proprietary firmware. Debug instruction
stepping reads PC/X/MPR; synthetic reset JMPs exercise candidate API entries.
The GPL-linked probe executable is local-only and excluded from CI artifacts.
"""
import argparse
from dataclasses import dataclass
import hashlib
import re
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath


class InvalidObservation(ValueError):
    """A probe observation that fails validation (missing, malformed, or not the expected protocol).

    Judged BLOCKED (no valid evidence). A valid observation that contradicts the expectation is a plain
    ValueError and is judged FAIL by the preside probe.
    """


def require_int(value, label, low, high):
    """Raise InvalidObservation unless value is an int (bool is refused) in low..high."""
    if type(value) is not int or not low <= value <= high:
        raise InvalidObservation(f"{label} must be an integer in {low:#x}..{high:#x}, got {value!r}")
    return value


def require_byte(value, label):
    """A byte as read from the emulated machine: an integer 0..0xFF."""
    return require_int(value, label, 0, 0xFF)


def require_word(value, label):
    """A 16-bit value (CPU address, program counter, VDC data word): an integer 0..0xFFFF."""
    return require_int(value, label, 0, 0xFFFF)


def require_count(value, label):
    """A non-negative counter (instructions executed). Only the type and sign are checked here."""
    return require_int(value, label, 0, 0xFFFFFFFF)


def require_bool(value, label):
    if type(value) is not bool:
        raise InvalidObservation(f"{label} must be a boolean, got {value!r}")
    return value


def require_section(row, key, label):
    """The named section of an observation (e.g. "before") must be an object."""
    section = row.get(key)
    if type(section) is not dict:
        raise InvalidObservation(f"{label}: section {key!r} is not an object: {section!r}")
    return section


def require_mpr_bytes(snapshot, label):
    """Raise InvalidObservation unless snapshot is a list of 8 bytes. Returns the snapshot."""
    if type(snapshot) is not list or len(snapshot) != 8:
        raise InvalidObservation(f"{label} MPR snapshot is not a list of 8 bytes: {snapshot!r}")
    for index, value in enumerate(snapshot):
        require_byte(value, f"{label} MPR[{index}]")
    return snapshot



ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from environment import DEPENDENCIES, dependency_dir
from build_rom import verify_dev_rom
from build_inputs import libretro_objects
from core_provenance import (ManifestError, PROBE_BUILD_SUFFIX, reject_duplicate_keys,
                             require_relative_posix_path, require_sha256, sha256_file)

PROBE_BUILD_SCHEMA = 'pce-probe-build-v2'
PROBE_BUILD_TIMEOUT_S = 900
FINAL_DRAIN_TIMEOUT_S = 10  # bounded drain after the timeout kill: a leaked pipe must never block forever
PROBE_BUILD_RECORD_LIMIT = 1 << 20
PROBE_RECORD_KEYS = frozenset({'schema', 'probe_sha256', 'source_root', 'objects', 'objects_order'})


class ProbeBuildError(subprocess.CalledProcessError, ValueError):
    """A probe build command failed: judged BLOCKED (no probe was built), never an uncaught crash.

    Subclasses CalledProcessError (command, return code, stderr) and ValueError, so every caller that
    already catches either keeps working.
    """

    def __init__(self, returncode, cmd, stderr=''):
        super().__init__(returncode, cmd, stderr=stderr)
        self.stderr_tail = '\n'.join((stderr or '').splitlines()[-20:])

    def __str__(self):
        return f"BLOCKED: probe build failed (exit {self.returncode}): {' '.join(map(str, self.cmd))}\n{self.stderr_tail}"


class ProbeBuildTimeout(ProbeBuildError):
    """The bounded probe build did not finish: BLOCKED/TIMEOUT/NOT_RUN, never PASS."""

    def __init__(self, cmd, timeout, stderr=''):
        super().__init__(None, cmd, stderr)
        self.timeout = timeout

    def __str__(self):
        return (f"BLOCKED: probe build TIMEOUT after {self.timeout}s: "
                f"{' '.join(map(str, self.cmd))}\n{self.stderr_tail}")


def _kill_process_group(process):
    """Kill the build and every child it started (the build runs in its own session).

    Popen(start_new_session=True) makes the direct child the session and process-group
    leader, so its pid *is* the PGID. Never re-query getpgid() here: the leader may already
    have exited and been reaped while a descendant still holds the pipes.
    """
    try:
        os.killpg(process.pid, signal.SIGKILL)
        return
    except AttributeError:  # no process groups on this platform
        pass
    except OSError:  # the group is already gone (or not ours): fall back to the leader
        pass
    try:
        process.kill()
    except OSError:  # already-reaped leader: nothing left to kill
        pass


def _drain_after_kill(process):
    """Collect the post-kill output with a finite bound; never block on a leaked pipe."""
    try:
        return process.communicate(timeout=FINAL_DRAIN_TIMEOUT_S)[1]
    except subprocess.TimeoutExpired:
        # A descendant escaped the process group and still holds stdout/stderr.
        for stream in (process.stdout, process.stderr):
            try:
                stream.close()
            except (AttributeError, OSError):
                pass
        try:
            process.wait(timeout=FINAL_DRAIN_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            pass
        return ''


def build_command(cmd, timeout=PROBE_BUILD_TIMEOUT_S, **kwargs):
    """Run one build command with captured output and a finite timeout.

    A non-zero exit raises ProbeBuildError; a timeout kills the whole process group and
    raises ProbeBuildTimeout (never a partial success), after a bounded drain.
    """
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               start_new_session=(os.name == 'posix'), **kwargs)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_process_group(process)
        stderr = _drain_after_kill(process)
        raise ProbeBuildTimeout(cmd, timeout, stderr) from None
    if process.returncode:
        raise ProbeBuildError(process.returncode, cmd, stderr)
    return subprocess.CompletedProcess(cmd, 0, stdout, stderr)


def file_sha256(path):
    """SHA-256 of a file through the one shared streaming implementation (core_provenance)."""
    return sha256_file(path)


def _reject_json_constant(value):
    raise ValueError(f'invalid JSON constant {value!r}')


def _record_json(raw):
    """Strict JSON for the build record: UTF-8, no duplicate keys, no NaN/Infinity, bounded nesting."""
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError as error:
        raise ValueError(f'probe build record is not UTF-8: {error}') from error
    try:
        return json.loads(text, object_pairs_hook=reject_duplicate_keys,
                          parse_constant=_reject_json_constant)
    except (ValueError, RecursionError) as error:
        raise ValueError(f'probe build record is not valid JSON: {error}') from error


def _source_root(value):
    """A normalised absolute real directory, or ValueError (never a path that escapes via .. or symlinks)."""
    if not isinstance(value, str) or not value or '\0' in value or '\\' in value:
        raise ValueError('probe build record source_root must be a non-empty POSIX path')
    if os.path.normpath(value) != value:
        raise ValueError(f'probe build record source_root is not normalised: {value!r}')
    root = Path(value)
    if not root.is_absolute():
        raise ValueError(f'probe build record source_root is not absolute: {value!r}')
    try:
        resolved = root.resolve(strict=True)
    except OSError as error:
        raise ValueError(f'probe build record source_root is unreadable: {error}') from error
    if resolved != root or not root.is_dir():
        raise ValueError(f'probe build record source_root is not a real directory: {value!r}')
    return root


def _object_relative_paths(paths, root):
    """Normalise an ordered $(OBJECTS) list into unique source-root-relative POSIX paths.

    Empty, non-absolute, missing, escaping (.. or symlink), duplicate or non-file entries are
    refused. The order is kept because the canonical Makefile order is part of the record.
    """
    if not isinstance(paths, (list, tuple)) or not paths:
        raise ValueError('linked object set is empty')
    ordered, seen = [], set()
    for raw in paths:
        try:
            path = Path(raw)
        except TypeError as error:
            raise ValueError(f'linked object path is not a path: {raw!r}') from error
        if not path.is_absolute():
            raise ValueError(f'linked object path is not absolute: {raw!r}')
        try:
            actual = path.resolve(strict=True)
        except OSError as error:
            raise ValueError(f'linked object is unreadable: {raw!r}: {error}') from error
        if root != actual and root not in actual.parents:
            raise ValueError(f'linked object escapes the source root: {raw!r}')
        if not actual.is_file():
            raise ValueError(f'linked object is not a file: {raw!r}')
        relative = actual.relative_to(root).as_posix()
        try:
            require_relative_posix_path(relative)
        except ManifestError as error:
            raise ValueError(f'linked object path is unusable: {error}') from error
        if relative in seen:
            raise ValueError(f'duplicate linked object after normalisation: {relative!r}')
        seen.add(relative)
        ordered.append(relative)
    return ordered


def probe_build_record_path(probe):
    return Path(str(probe) + PROBE_BUILD_SUFFIX)


def debugger_root():
    """The trusted instruction-debugger source root: the pinned dependency, resolved."""
    source = dependency_dir('geargrafx')
    return source.with_name(source.name + '-debugger').resolve()


@dataclass(frozen=True)
class ProbeBuildIdentity:
    """The identity load_probe_build_identity actually verified for a generated probe.

    Paths are not identity: a concurrent build can replace the probe and its internally
    consistent build record at the same paths. The probe digest, the ordered linked-object
    digests and the trusted source root are what was verified, so a post-execution check
    compares these, not the path mapping.
    """
    probe_sha256: str
    source_root: str
    objects: tuple  # ((relative posix path, sha256), ...) in canonical Makefile order


def load_probe_build_identity(probe, canonical_objects=None):
    """(ProbeBuildIdentity, {relative path: object path}) of a probe built by compile_probe.

    Refuses (ValueError) a missing/corrupt/malformed record, a probe or object whose bytes no
    longer match, a record source root that is not the trusted instruction-debugger dependency
    root (checked before ``make`` is invoked on it), a linked-input set that is not exactly the
    canonical Makefile ``$(OBJECTS)`` (order included), an escaping or symlinked path, or a
    canonical object query that fails or times out. The probe is generated, so it is identified
    through these bound inputs and never as a normal core binary.
    """
    probe = Path(probe)
    record_path = probe_build_record_path(probe)
    try:
        size = record_path.stat().st_size
        if size > PROBE_BUILD_RECORD_LIMIT:
            raise ValueError(f'probe build record is too large: {size} bytes')
        raw = record_path.read_bytes()
    except OSError as error:
        raise ValueError(f'probe build record unreadable: {error}') from error
    record = _record_json(raw)
    if not isinstance(record, dict) or set(record) != PROBE_RECORD_KEYS:
        raise ValueError(f'probe build record keys must be exactly {sorted(PROBE_RECORD_KEYS)}')
    if record['schema'] != PROBE_BUILD_SCHEMA:
        raise ValueError(f"probe build record schema {record['schema']!r} is not {PROBE_BUILD_SCHEMA!r}")
    try:
        probe_digest = require_sha256(record['probe_sha256'], 'probe_sha256')
    except ManifestError as error:
        raise ValueError(str(error)) from error
    root = _source_root(record['source_root'])
    expected_root = debugger_root()
    if root != expected_root:
        # The record must not choose the tree whose Makefile defines the canonical set: a
        # different tree with a subset Makefile could otherwise validate a subset of inputs.
        raise ValueError(f'probe build record source_root {root} is not the trusted '
                         f'instruction-debugger dependency root {expected_root}')
    objects = record['objects']
    if type(objects) is not dict or not objects:
        raise ValueError('probe build record lists no linked objects')
    for relative, digest in objects.items():
        try:
            require_relative_posix_path(relative)
            require_sha256(digest, f'linked object {relative!r} sha256')
        except ManifestError as error:
            raise ValueError(str(error)) from error
    order = record['objects_order']
    if type(order) is not list or not order or any(type(item) is not str for item in order):
        raise ValueError('probe build record objects_order must be a non-empty string list')
    if len(set(order)) != len(order):
        raise ValueError('probe build record objects_order contains duplicate entries')
    if len(order) != len(objects) or set(order) != set(objects):
        raise ValueError('probe build record objects_order does not exactly match its linked objects')
    if not probe.is_file():
        raise ValueError(f'probe missing: {probe}')
    if file_sha256(probe) != probe_digest:
        raise ValueError('probe sha256 does not match its build record (substituted probe)')
    linked = {}
    for relative in order:
        object_path = root / PurePosixPath(relative)
        try:
            actual = object_path.resolve(strict=True)
        except OSError as error:
            raise ValueError(f'linked object is unreadable: {relative!r}: {error}') from error
        if actual != object_path:
            raise ValueError(f'linked object path is a symlink or not normalised: {relative!r}')
        if root not in actual.parents or not actual.is_file():
            raise ValueError(f'linked object escapes the source root or is not a file: {relative!r}')
        if file_sha256(actual) != objects[relative]:
            raise ValueError(f'linked object changed after the probe was built: {relative}')
        linked[relative] = actual
    if canonical_objects is None:
        try:
            canonical = libretro_objects(root)
        except subprocess.TimeoutExpired as error:
            raise ValueError(f'BLOCKED: TIMEOUT querying canonical Makefile objects: {error}') from error
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            raise ValueError(f'BLOCKED: canonical Makefile objects unavailable: {error}') from error
    else:
        canonical = canonical_objects
    expected = _object_relative_paths(canonical, root)
    if expected != order:
        raise ValueError('probe build record linked-input set does not exactly match the canonical '
                         'Makefile $(OBJECTS) (subset, extra, duplicate or reordered input)')
    identity = ProbeBuildIdentity(probe_digest, str(root),
                                  tuple((relative, objects[relative]) for relative in order))
    return identity, linked


def load_probe_build_record(probe, canonical_objects=None):
    """Manifest-relative linked inputs of a probe built by compile_probe, verified now."""
    return load_probe_build_identity(probe, canonical_objects)[1]


def reload_probe_build_record(probe, identity, canonical_objects=None):
    """Re-verify a probe after execution and refuse a changed identity, not just changed paths.

    ``identity`` is the ProbeBuildIdentity retained from the pre-execution load. A concurrent
    rebuild can install a new probe and a new internally consistent record at the same paths,
    leaving the path mapping equal; comparing the verified identity detects that.
    """
    if not isinstance(identity, ProbeBuildIdentity):
        raise ValueError('probe build identity was never established')
    current, linked = load_probe_build_identity(probe, canonical_objects)
    if current != identity:
        raise ValueError('probe build identity changed during execution (same paths, different '
                         'verified probe or linked-object bytes)')
    return linked


def _atomic_write_json(path, document):
    payload = json.dumps(document, sort_keys=True) + '\n'
    path = Path(path)
    descriptor, temporary = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=str(path.parent))
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _remove(path):
    try:
        Path(path).unlink()
    except FileNotFoundError:
        pass


def _snapshot_object(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    os.chmod(destination, 0o444)
    return file_sha256(destination)


def compile_probe(output, source_name='geargrafx_api_probe.cpp', target_name='geargrafx-api-probe'):
    target = output / target_name
    record_path = probe_build_record_path(target)
    # A failed or aborted build must never leave an older record/probe reusable under this name.
    # Invalidate before the fallible preflight (compiler lookup, canonical object query): a
    # preflight failure produced no probe, so the previous managed pair is stale, not valid.
    _remove(record_path)
    _remove(target)
    if not shutil.which('g++'):
        raise ValueError('BLOCKED: missing g++')
    root = debugger_root()
    make_dir = root / 'platforms/libretro'
    # Ask upstream's pinned Makefile for its object list; do not copy core code.
    try:
        canonical = libretro_objects(root)
    except subprocess.TimeoutExpired as error:
        raise ProbeBuildTimeout(error.cmd or ['make'], error.timeout, '') from error
    except subprocess.CalledProcessError as error:
        raise ProbeBuildError(error.returncode, error.cmd, error.stderr or '') from error
    ordered = _object_relative_paths(canonical, root)
    snapshot_dir = Path(tempfile.mkdtemp(prefix='pce-probe-inputs-'))
    try:
        # Link only from a private snapshot: the record describes the exact bytes handed to the
        # linker, not whatever the live object path holds after the link returns. The setup lock
        # (tools/setup.py) only serialises setup builds; it cannot stop a concurrent rebuild or an
        # unrelated writer, so the snapshot -- not the lock -- is what binds the linked bytes.
        snapshots = []
        for relative in ordered:
            destination = snapshot_dir / PurePosixPath(relative)
            snapshots.append((relative, destination,
                              _snapshot_object(root / PurePosixPath(relative), destination)))
        result = build_command([
            'g++', '-std=c++11', '-O0', '-fno-rtti', '-D__LIBRETRO__',
            '-DGG_DISABLE_VGMRECORDER', '-DGG_ENABLE_CDROM_CUEBIN_READAHEAD',
            '-I' + str(root / 'src'), '-I' + str(make_dir),
            '-I' + str(root / 'platforms/shared/dependencies/miniz'),
            '-I' + str(root / 'platforms/shared/dependencies/json'),
            str(Path(__file__).with_name(source_name)),
            *[str(destination) for _, destination, _ in snapshots],
            '-pthread', '-lm', '-o', str(target)], timeout=PROBE_BUILD_TIMEOUT_S)
        if result.stderr:  # compiler warnings on success stay visible
            sys.stderr.write(result.stderr)
        # Re-verify after the link: the snapshot bytes that were linked are still those hashed.
        for relative, destination, digest in snapshots:
            if file_sha256(destination) != digest:
                raise ProbeBuildError(None, ['probe-inputs'], f'snapshot changed during link: {relative}')
        record = {'schema': PROBE_BUILD_SCHEMA, 'probe_sha256': file_sha256(target),
                  'source_root': str(root),
                  'objects': {relative: digest for relative, _, digest in snapshots},
                  'objects_order': ordered}
        _atomic_write_json(record_path, record)
    except BaseException:
        _remove(record_path)
        _remove(target)
        raise
    finally:
        shutil.rmtree(snapshot_dir, ignore_errors=True)
    return target


def run_probe(probe, rom, cue, count=None, labels=None, traces=False, idle=None):
    command = [str(probe), str(rom), str(cue)]
    if idle is not None:
        # `count` is then a finite step budget: the probe stops cold/warm stepping
        # as soon as PC reaches `idle` (argv[6]); "-" labels means no label file.
        command += [str(count), str(labels) if labels is not None else '-', 'none', str(idle)]
    elif count is not None:
        command.append(str(count))
        if labels is not None:
            command.append(str(labels))
    result = subprocess.run(command, timeout=300 if idle is not None else 30,
                            check=True, capture_output=True, text=True)
    observations = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith('OBS ')]
    trace_rows = [json.loads(line[6:]) for line in result.stdout.splitlines() if line.startswith('TRACE ')]
    caps = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith('CAP ')]
    if len(caps) != 1 or caps[0].get('instruction_step') is not True or caps[0].get('cdrom_hardware') is not True or caps[0].get('cdrom_media') is not True:
        raise ValueError('instruction debugger/System Card capability missing')
    banks = [json.loads(line[5:]) for line in result.stdout.splitlines() if line.startswith('BANK ')]
    if observations and (not observations[0]['p'] & 4 or observations[0]['p'] & 8):
        raise ValueError('reset I/D flags do not match source-backed CPU contract')
    if [r['phase'] for r in observations] != ['loaded', 'cold', 'nonreturning', 'warm'] or len(banks) != 1:
        raise ValueError('missing real core observations')
    return (observations, banks[0], trace_rows) if traces else (observations, banks[0])


# Finite budget for the normal-DEV reset run: the logo call and rendering take
# ~18k instructions to reach the idle loop (geargrafx_1248_normal_boot.py uses
# the same 400k cap); the probe stops at the idle PC, so this bounds only a
# run that never idles.
RESET_IDLE_STEP_BUDGET = 400_000
# Finite budget for the loader-fail checkpoint. On this ROM the measured run
# needs ~800k instructions (READ TOC delays plus bounded phase waits), more
# than the 400k logo budget; 1,000,000 is the probe's cap when an idle PC is
# given (tests/integration/geargrafx_api_probe.cpp), so the run is bounded
# without the budget itself cutting it short. The idle PC is asserted below,
# so exhausting the budget is a FAIL, never a PASS.
LOADER_FAIL_STEP_BUDGET = 1_000_000
# Work-RAM locations judged from the probe's full 8 KiB dump, which starts at
# $2000: the loader result block and its staging/execution areas
# (src/cd_load_exec_probe.s), and the guest READ TOC result block
# (src/cd_toc_select.s).
WORK_RAM_BASE = 0x2000
LOADER_EXEC = 0x3000
TOC_RES = 0x3F60
SECTOR_BYTES = 2048
IPL_RES = 0x2F00          # PUBLIC IPL loader result block (#1279)
IPL_BUF = 0x2200          # PUBLIC IPL loader staging sector
# Linked logo wrapper (src/display/logo_display_call.s): PHP PHA TMA #$40 PHA SEI
# LDA #7 TAM #$40 JSR $C000 PLA TAM #$40 PLA PLP RTS. The JSR $C000 operand is
# part of the byte string, so a retargeted call fails this contract.
LOGO_WRAPPER_BYTES = bytes.fromhex('08 48 43 40 48 78 a9 07 53 40 20 00 c0 68 53 40 68 28 60')

SLOT50 = 0x50
WRAM_AL, WRAM_BL, WRAM_CL, WRAM_DL = 0x20F8, 0x20FA, 0x20FC, 0x20FE


Y_SEED = 0xA5  # nonzero sentinel: a successful PLY restore is visible, not just "unchanged"


def slot50_case(case):
    """Normalize a case: (al, bl) or a dict with optional caller_d/caller_i/caller_sp."""
    if isinstance(case, dict):
        return case['al'], case['bl'], case.get('caller_d', False), case.get('caller_i', True), case.get('caller_sp')
    al, bl = case
    return al, bl, False, True, None


def slot50_wrapper(data, reset_at, al, bl, caller_d=False, caller_i=True, caller_sp=None):
    """Reset-time wrapper that seeds AL/BL, calls the linked $50 body, and stops.

    Returns (code, labels). `before_jsr`/`after_jsr` bracket the JSR so a real-core
    checkpoint compares the caller state immediately before the call with the state
    immediately after the return.

    caller_d/caller_i set the caller's D/I flags for the call; caller_sp sets the
    guest S at the JSR. The wrapper is entered by the reset-vector JMP, not by a
    call, so there is no harness return address on the guest stack: the only return
    address is the 2-byte push of the JSR being tested.
    """
    entry = int.from_bytes(data[SLOT50 * 3 + 1:SLOT50 * 3 + 3], 'little')
    code = bytearray((0x78, 0xA9, 0xF8, 0x53, 0x02))  # SEI; LDA #$F8; TAM #$02 (MPR1 = WRAM)
    for address, value in ((WRAM_AL, al), (WRAM_BL, bl), (WRAM_CL, 0xAA), (WRAM_DL, 0x55)):
        code += bytes((0xA9, value, 0x8D, address & 0xFF, address >> 8))
    code += bytes((0xA0, Y_SEED))  # LDY #$A5: the body must return this exact Y
    if caller_sp is not None:
        code += bytes((0xA2, caller_sp, 0x9A))  # LDX #caller_sp; TXS
    if caller_d:
        code += bytes((0xF8,))  # SED: caller D=1 (the body must CLD internally and restore D)
    if not caller_i:
        code += bytes((0x58,))  # CLI: caller I=0 window (no interrupt source is enabled here)
    before = 0xE000 + reset_at + len(code)
    code += bytes((0x20, entry & 0xFF, entry >> 8))  # JSR api_slot_50
    after = 0xE000 + reset_at + len(code)
    if not caller_i:
        code += bytes((0x78,))  # SEI
    if caller_d:
        code += bytes((0xD8,))  # CLD
    code += bytes((0x80, 0xFE))  # BRA self
    return bytes(code), {'before_jsr': before, 'after_jsr': after}


def check_slot50_wram_execution(probe, data, output, cue, cases, tag_prefix="slot50"):
    """Execute the linked $50 WRAM body on the real core and judge its observable contract.

    Per case the real core proves: the caller S/Y/P/MPR state was actually established
    before the JSR (asserted, not assumed), it is exactly restored after the return,
    A/X hold the expected CL/DL, and the final AL/BL/CL/DL values are correct.

    The RAM judgement is deliberately split by evidence kind:
    - actual write events: bounded statically, not traced here. The source address
      allowlist (tests/host/test_90_ma_div8u_wram_dev.py) shows only $20FC/$20FE are
      stored and $20F8/$20FA are read, and the mutation cases prove a wrong operand or
      branch is detected by the execution check.
    - net changed bytes: the loaded->cold snapshot difference. It is NOT a write-event
      log: a write that restored the original byte is invisible, and it mixes the
      wrapper's own input seeding with the body's output writes.
    - wrapper input writes: the four seeds at AL/BL/CL/DL, known by construction.
    - transient stack writes: push bytes in the stack page ($0100-$01FF), left behind
      after the balanced pulls. They are not part of the routine's data contract.
    """
    reset = int.from_bytes(data[0x1ffe:0x2000], 'little')
    reset_at = reset - 0xe000
    evidence = []
    for case in cases:
        al, bl, caller_d, caller_i, caller_sp = slot50_case(case)
        code, labels = slot50_wrapper(data, reset_at, al, bl,
                                      caller_d=caller_d, caller_i=caller_i, caller_sp=caller_sp)
        variant = bytearray(data)
        variant[reset_at:reset_at + len(code)] = code
        variant_name = ''.join(filter(None, ('d1' if caller_d else '', 'i0' if not caller_i else '',
                                            f'sp{caller_sp:02x}' if caller_sp is not None else '')))
        tag = '-'.join(filter(None, (tag_prefix, variant_name or 'base', f'{al:02x}', f'{bl:02x}')))
        rom = output / f'{tag}.pce'
        rom.write_bytes(variant)
        labels_path = output / f'{tag}.lbl'
        labels_path.write_text(''.join(f'{name} {value:04x}\n' for name, value in labels.items()),
                               encoding='ascii')
        rows, _bank, trace_rows = run_probe(probe, rom, cue, count=400, labels=labels_path, traces=True)
        trace = {}
        for row in trace_rows:
            if row.get('phase') in labels:
                trace.setdefault(row['phase'], row)
        if set(trace) != set(labels):
            raise ValueError(f'{tag}: wrapper checkpoint not reached: {sorted(trace)}')
        before, after = trace['before_jsr'], trace['after_jsr']
        # The requested caller state must really be in effect at the checkpoint.
        if before['pc'] != labels['before_jsr'] or after['pc'] != labels['after_jsr']:
            raise ValueError(f'{tag}: checkpoint PC mismatch: {before["pc"]:04X} / {after["pc"]:04X}')
        if before['mpr'][1] != 0xF8:
            raise ValueError(f'{tag}: MPR1 is ${before["mpr"][1]:02X}, not $F8')
        if before['y'] != Y_SEED:
            raise ValueError(f'{tag}: Y seed $A5 was not set: ${before["y"]:02X}')
        if caller_sp is not None and before['sp'] != caller_sp:
            raise ValueError(f'{tag}: caller SP is ${before["sp"]:02X}, not ${caller_sp:02X}')
        if (before['p'] & 0x08) != (0x08 if caller_d else 0):
            raise ValueError(f'{tag}: caller D was not set to {int(caller_d)}: P=${before["p"]:02X}')
        if (before['p'] & 0x04) != (0x04 if caller_i else 0):
            raise ValueError(f'{tag}: caller I was not set to {int(caller_i)}: P=${before["p"]:02X}')
        # Immediate before/after comparison: nothing may leak through the call.
        if (after['sp'], after['y'], after['p'], after['mpr']) != (before['sp'], before['y'], before['p'], before['mpr']):
            raise ValueError(f'{tag}: S/Y/P/MPR not preserved across $50: {before} -> {after}')
        cl, dl = (0xFF, al) if bl == 0 else divmod(al, bl)
        if (after['a'], after['x']) != (cl, dl):
            raise ValueError(f'{tag}: A/X {after["a"]:02X}/{after["x"]:02X} != CL/DL {cl:02X}/{dl:02X}')
        loaded = next(row for row in rows if row['phase'] == 'loaded')
        cold = next(row for row in rows if row['phase'] == 'cold')
        before_ram = bytes.fromhex(loaded['work_ram_hex'])
        after_ram = bytes.fromhex(cold['work_ram_hex'])
        # Net snapshot delta, NOT write events (see the docstring).
        net_changed = sorted(i for i, (a, b) in enumerate(zip(before_ram, after_ram)) if a != b)
        seed_offsets = {WRAM_AL - 0x2000, WRAM_BL - 0x2000, WRAM_CL - 0x2000, WRAM_DL - 0x2000}
        stack_page = sorted(i for i in net_changed if 0x100 <= i < 0x200)
        unexpected = [i for i in net_changed if i not in seed_offsets and i not in stack_page]
        if unexpected:
            raise ValueError(f'{tag}: unexpected net WRAM changes at {unexpected[:8]}')
        final = {f'${address:04X}': after_ram[address - 0x2000]
                 for address in (WRAM_AL, WRAM_BL, WRAM_CL, WRAM_DL)}
        for address, value in ((WRAM_AL, al), (WRAM_BL, bl), (WRAM_CL, cl), (WRAM_DL, dl)):
            if after_ram[address - 0x2000] != value:
                raise ValueError(f'{tag}: WRAM ${address:04X} != ${value:02X}')
        if caller_sp is not None:
            # S values used by the routine's own pushes: 2 JSR return + PHP + PHY.
            used_s = sorted(i - 0x100 for i in stack_page)
            if any(s < 4 or s > caller_sp for s in used_s):
                raise ValueError(f'{tag}: routine pushes used S={used_s}, outside $04..${caller_sp:02X}')
            if caller_sp == 0x07 and min(used_s, default=0x07) < 0x04:
                raise ValueError(f'{tag}: caller SP=$07 left no 3-byte IRQ frame room: S={used_s}')
        evidence.append({
            'case': tag, 'al': al, 'bl': bl, 'cl': cl, 'dl': dl,
            'caller_d': caller_d, 'caller_i': caller_i,
            'caller_sp': before['sp'], 'returned_sp': after['sp'],
            'y_before': before['y'], 'y_after': after['y'],
            'p_before': before['p'], 'p_after': after['p'],
            'mpr1_before': before['mpr'][1], 'mpr_after': after['mpr'],
            'final_wram': final,
            'net_changed_wram_offsets': net_changed,
            'net_changed_by_kind': {
                'wrapper_seeded_inputs': sorted(seed_offsets.intersection(net_changed)),
                'transient_stack_page': stack_page,
                'other': unexpected,
            },
            'write_events_evidence': 'static instruction/address allowlist (host test); snapshot delta is net bytes',
        })
    return evidence


def check_slot50_mutations(probe, data, output, cue):
    """RED proof for the real-core check: a wrong operand or branch target is detected."""
    entry = int.from_bytes(data[SLOT50 * 3 + 1:SLOT50 * 3 + 3], 'little')
    body_at = entry - 0xE000
    body = data[body_at:body_at + 0x4E]
    mutations = {
        'cmp_operand': (body.index(bytes.fromhex('cd fa 20')), bytes.fromhex('cd fa 20'), bytes.fromhex('cd fb 20')),
        'loop_branch': (body.index(bytes.fromhex('d0 db')), bytes.fromhex('d0 db'), bytes.fromhex('d0 00')),
    }
    detected = []
    for name, (offset, old, new) in mutations.items():
        mutated = bytearray(data)
        mutated[body_at + offset:body_at + offset + len(old)] = new
        try:
            check_slot50_wram_execution(probe, bytes(mutated), output, cue, ((0x07, 0x03),),
                                        tag_prefix=f'slot50-mutant-{name}')
        except ValueError as error:
            detected.append({'mutation': name, 'detected': str(error)[:120]})
        else:
            raise ValueError(f'slot50 mutation {name} was not detected')
    return detected


def linked_label(labels_path, name):
    """One linked bank0 label from the ld65 -Ln file (never a hard-coded address)."""
    for address, label in re.findall(r"^al ([0-9A-Fa-f]{6}) \.([A-Za-z_][A-Za-z0-9_]*)$",
                                     Path(labels_path).read_text(encoding="utf-8"), re.M):
        if label == name:
            return int(address, 16)
    raise ValueError(f'linked label {name!r} missing from {labels_path}')


def assert_execution(observations, expected_pc, expected_x, expected_a=None):
    for row in observations[1:]:
        if row['pc'] != expected_pc or row['x'] != expected_x or row['mpr'][7] != 0 \
                or (expected_a is not None and row['a'] != expected_a):
            raise ValueError(f'diagnostic checkpoint mismatch: {row}')
        if row['physical_pc'] != expected_pc - 0xe000:
            raise ValueError('bank0 physical mapping mismatch')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rom', type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / 'manifest.json')
    output = args.rom.parent
    probe = compile_probe(output)
    evidence = {'scope': 'synthetic-disc System Card diagnostic execution, NOT CD boot/API ABI compatibility',
                'geargrafx_revision': DEPENDENCIES['geargrafx']['revision'],
                'rom_sha256': hashlib.sha256(data).hexdigest(), 'observations': {}, 'negative_cases': [],
                'conditions': {'loader': 'LoadBiosFromBuffer(syscard=true) + LoadMedia(original.cue)',
                               'disc': '32 MODE1/2352 zero-filled sectors', 'instruction_debugger': True,
                               'geargrafx_profile': 'separate debugger-enabled source-identical build',
                               'source_archive_sha256': DEPENDENCIES['geargrafx']['sha256']},
                'api_exit': {'status': 'OBSERVED_ONE_SLOT_ONE_DEV_BODY',
                             'reason': 'slot $1E EX_GETVER returns the DEV-defined contract; slot $50 runs its WRAM DEV body; slots with a linked override run their project bodies; the remaining slots are nonreturning stubs'},
                'nmi': {'status': 'NOT_TESTED', 'reason': 'pinned Geargrafx HuC6280 has no NMI input or $FFFC dispatch'}}
    with tempfile.TemporaryDirectory(prefix='pce-api-probe-') as tmp:
        folder = Path(tmp)
        (folder / 'original.bin').write_bytes(bytes(2352 * 32))
        cue = folder / 'original.cue'
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        reset = int.from_bytes(data[0x1ffe:0x2000], 'little')
        reset_at = reset - 0xe000
        # Normal DEV reset (Issue #1248): SEI LDX #$FF TXS LDA #$F8 TAM #$02
        # JSR logo_display_call, then (Issue #1274) an optional JMP to the boot
        # continuation, then the BRA-self stop loop. Resolve the linked wrapper
        # from the JSR operand (never a hard-coded address).
        if data[reset_at:reset_at + 9] != bytes.fromhex('78 a2 ff 9a a9 f8 53 02 20'):
            raise ValueError('reset diagnostic instruction contract mismatch')
        wrapper = int.from_bytes(data[reset_at + 9:reset_at + 11], 'little')
        idle = reset + 11
        tail_at = reset_at + 11
        continued = data[tail_at:tail_at + 1] == bytes.fromhex('4c')
        if continued:
            # Pre-loader checkpoint: stop at the continuation entry, before it
            # re-establishes its own CPU state, so the state the logo left is
            # judged there. The loader changes MPR6 later, so this is the only
            # place the wrapper's MPR6 restore can be checked.
            idle = linked_label(args.rom.parent / 'dev.lbl', 'boot_cd_continue')
            tail_at += 3
        if data[tail_at:tail_at + 2] != bytes.fromhex('80 fe'):
            raise ValueError('reset diagnostic instruction contract mismatch')
        wrapper_at = wrapper - 0xe000
        if not 0 <= wrapper_at <= len(data) - len(LOGO_WRAPPER_BYTES) \
                or data[wrapper_at:wrapper_at + len(LOGO_WRAPPER_BYTES)] != LOGO_WRAPPER_BYTES:
            raise ValueError('reset diagnostic instruction contract mismatch')
        evidence['reset_contract'] = {'wrapper': wrapper, 'idle': idle,
                                      'step_budget': RESET_IDLE_STEP_BUDGET}
        reset_labels = folder / 'reset-wrapper.lbl'
        reset_labels.write_text(f'wrapper {wrapper:04x}\n', encoding='ascii')
        rows, bank, reset_traces = run_probe(probe, args.rom.resolve(), cue,
                                             count=RESET_IDLE_STEP_BUDGET, labels=reset_labels,
                                             traces=True, idle=idle)
        # Post-logo/pre-loader contract on the real core, cold and warm only:
        # the nonreturning row is 32 instructions past the checkpoint (it leaves
        # it), so it is not part of this judgement. TXS left SP=$FF, TAM #$02
        # left MPR1=$F8, the checkpoint is bank0-mapped, and the logo wrapper
        # restored MPR6 to its wrapper-entry value in the same cycle
        # (ResetMedia re-seeds the MPRs, so cycles cannot be compared to the
        # loaded row).
        for cycle in ('cold', 'warm'):
            row = next(r for r in rows if r['phase'] == cycle)
            entry = [r for r in reset_traces if r['phase'] == 'wrapper' and r['cycle'] == cycle]
            if len(entry) != 1:
                raise ValueError(f'reset wrapper trace missing in the {cycle} cycle')
            if row['pc'] != idle:
                raise ValueError(f'reset checkpoint PC mismatch in the {cycle} cycle: {row}')
            if row['sp'] != 255 or row['mpr'][1] != 0xF8:
                raise ValueError(f'reset idle SP/MPR1 contract mismatch: {row}')
            if row['mpr'][7] != 0 or row['physical_pc'] != row['pc'] - 0xe000:
                raise ValueError(f'reset bank0 physical mapping mismatch: {row}')
            if row['mpr'][6] != entry[0]['mpr'][6]:
                raise ValueError(f'reset wrapper did not restore MPR6 in the {cycle} cycle')
        expected_bank1_byte = data[1 * 0x2000]
        if rows[0]['pc'] != reset or bank != {'mpr7': 1, 'physical_e000': 8192, 'byte_e000': expected_bank1_byte}:
            raise ValueError('reset vector or bank1 mapping mismatch')
        evidence['observations']['reset'] = rows
        evidence['bank1'] = bank
        if continued:
            # Loader-fail checkpoint: for this readable all-zero disc the boot
            # selects the first DATA track (guest READ TOC) and, since #1279,
            # enters the PUBLIC IPL loader. Its information sector (INDEX 01+1)
            # has no IPL signature, so it parks at ipl_halt_fail before any
            # body copy or control transfer.
            loader_park = linked_label(args.rom.parent / 'dev.lbl', 'ipl_halt_fail')
            loader_labels = folder / 'loader.lbl'
            # $3000 is the loader's execution area: a synthetic TRACE label
            # there would prove the payload ran. The judged result block/staging
            # belong to the PUBLIC IPL loader (tests/integration/ipl_loader_rom.s).
            loader_labels.write_text('payload_start 3000\n', encoding='ascii')
            loader_rows, _bank, loader_traces = run_probe(
                probe, args.rom.resolve(), cue, count=LOADER_FAIL_STEP_BUDGET,
                labels=loader_labels, traces=True, idle=loader_park)
            if any(row['phase'] == 'payload_start' for row in loader_traces):
                raise ValueError('payload executed at $3000 despite the loader-fail contract')
            for cycle in ('cold', 'warm'):
                row = next(r for r in loader_rows if r['phase'] == cycle)
                # The IPL loader halts through its JSR chain, so SP is below $FF
                # (the PCEX halt used $FF); it must stay inside the $2100 stack page.
                if row['pc'] != loader_park or row['mpr'][1] != 0xF8 or row['mpr'][7] != 0 \
                        or row['physical_pc'] != row['pc'] - 0xe000 or not 0xC0 <= row['sp'] <= 0xFF:
                    raise ValueError(f'loader-fail checkpoint mismatch in the {cycle} cycle: {row}')
                ram = bytes.fromhex(row['work_ram_hex'])
                toc = ram[TOC_RES - WORK_RAM_BASE:TOC_RES - WORK_RAM_BASE + 8]
                if toc[0] != 0 or toc[1] != 7 or toc[2] != 0x01 or toc[3] != 0x01 \
                        or toc[4:7] != bytes(3) or not toc[7] & 0x04:
                    raise ValueError(f'loader-fail TOC result block mismatch in the {cycle} cycle: {toc.hex()}')
                # PUBLIC IPL loader result block: signature mismatch at
                # validate_info, no body copied, no entry recorded.
                result = ram[IPL_RES - WORK_RAM_BASE:IPL_RES - WORK_RAM_BASE + 16]
                if result[0] != 20 or result[1] != 3 or result[2] != 0 or result[3] != 0 \
                        or result[4] != 0 or result[5] != 0 or result[12] != 0 or result[13] != 0:
                    raise ValueError(f'IPL loader-fail result block mismatch in the {cycle} cycle: {result.hex()}')
                # The information sector at INDEX 01+1 was read into the IPL
                # staging buffer; the exec page must not have been written.
                staging = ram[IPL_BUF - WORK_RAM_BASE:IPL_BUF - WORK_RAM_BASE + SECTOR_BYTES]
                exec_page = ram[LOADER_EXEC - WORK_RAM_BASE:LOADER_EXEC - WORK_RAM_BASE + 0x100]
                if any(staging) or any(exec_page):
                    raise ValueError(f'IPL loader-fail staging/exec mismatch in the {cycle} cycle')
            evidence['observations']['loader_fail'] = loader_rows
        for slot in (0, 0x48, 0x49):  # $4A is a linked DEV override since Round 70; $49 remains a stub
            target = int.from_bytes(data[slot*3+1:slot*3+3], 'little')
            handler = int.from_bytes(data[target-0xe000+3:target-0xe000+5], 'little')
            variant = bytearray(data)
            entry = 0xe000 + slot*3
            variant[reset_at:reset_at+6] = bytes((0x78, 0xa2, 0xff, 0x4c, entry & 255, entry >> 8))
            rom = folder / f'slot-{slot:02x}.pce'
            rom.write_bytes(variant)
            rows, _ = run_probe(probe, rom, cue)
            try:
                assert_execution(rows, handler, slot)
            except ValueError as error:
                raise ValueError(f'slot ${slot:02X}: {error}') from error
            evidence['observations'][f'slot_{slot:02X}'] = rows
            # Wrong target must fail the exact same real-core checkpoint assertion.
            # The control needs a slot that still shares the nonreturning stub
            # (``ldx #slot; jmp api_unimplemented``): an implemented slot no longer
            # reaches that checkpoint, so a fixed neighbour would go stale as
            # slots are implemented.
            bad = bytearray(variant)
            other = next(s for s in range(81) if s != slot
                         and data[int.from_bytes(data[s*3+1:s*3+3], 'little') - 0xe000] == 0xA2
                         and data[int.from_bytes(data[s*3+1:s*3+3], 'little') - 0xe000 + 1] == s
                         and data[int.from_bytes(data[s*3+1:s*3+3], 'little') - 0xe000 + 2] == 0x4C)
            bad[slot*3+1:slot*3+3] = data[other*3+1:other*3+3]
            rom.write_bytes(bad)
            rows, _ = run_probe(probe, rom, cue)
            try:
                assert_execution(rows, handler, other)
            except ValueError as error:
                raise ValueError(f'slot ${slot:02X} wrong-target control: {error}') from error
            try:
                assert_execution(rows, handler, slot)
            except ValueError:
                evidence['negative_cases'].append({'case': f'wrong_slot_target_{slot:02X}', 'observations': rows})
            else:
                raise ValueError('negative wrong-entry ROM unexpectedly passed')
        evidence['slot_50_wram_execution'] = check_slot50_wram_execution(
            probe, data, output, cue,
            ((0x07, 0x03), (0xFF, 0x01), (0xFF, 0x02), (0x00, 0xFF), (0xFF, 0x00),
             (0xFF, 0x81),                              # wide divisor, maximum remainder
             {'al': 0xFF, 'bl': 0x81, 'caller_d': True}, # D=1 caller: binary body, D restored
             {'al': 0x07, 'bl': 0x03, 'caller_i': False},  # I=0 caller: I restored, no masking
             {'al': 0xFF, 'bl': 0x81, 'caller_sp': 0x07}))  # caller SP boundary: 4 pushes + 3-byte IRQ room
        evidence['slot_50_wram_mutations'] = check_slot50_mutations(probe, data, output, cue)
        # Map candidate entry to bank1 FF padding via guest TAM, then bounded real stepping.
        bad = bytearray(data)
        bad[reset_at:reset_at+7] = bytes.fromhex('78 a9 01 53 80 80 fe')
        rom = folder / 'wrong-bank.pce'; rom.write_bytes(bad)
        rows, _ = run_probe(probe, rom, cue)
        if any(row['mpr'][7] != 1 for row in rows[1:]):
            raise ValueError('negative guest TAM did not select bank1')
        try:
            assert_execution(rows, idle, 255)
        except ValueError:
            evidence['negative_cases'].append({'case': 'wrong_guest_mpr7', 'observations': rows})
        else:
            raise ValueError('negative bank ROM unexpectedly passed')
        from geargrafx_contracts import run_contracts
        evidence['cpu_contract_experiments'] = run_contracts(probe, data, output, cue)
    (output / 'geargrafx-api-evidence.json').write_text(json.dumps(evidence, indent=2) + '\n')
    print('PASS real Geargrafx System Card diagnostic: reset/cold/warm, stub slots 00/48/49 + $50 WRAM body, original 4 negatives; '
          '9 CPU/RAM/IRQ1/IRQ2/timer/JSR-slot experiments, 9 loader cases, 2 procedure + 3 interrupt negatives; '
          'slot 1E EX_GETVER returned its DEV-defined contract; A/X/Y/P/SP/MPR/RAM observed; NMI NOT_TESTED')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = 'BLOCKED' if 'BLOCKED:' in str(error) else 'FAIL'
        raise SystemExit(f'API integration {status}: {error}') from error
