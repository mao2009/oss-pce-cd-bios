"""Native-core record-stream adapter for reference observation (Issue #173).

This module launches the guarded C++ record probe
(``tests/integration/native_executor_probe.cpp``) as an isolated subprocess,
strictly parses its bounded per-instruction record stream and maps it to
:class:`refobs.contract.Observation`.

It does **not** enable genuine execution. It carries no genuine-executor marker,
is never handed to :mod:`refobs.runner`, and makes no ABI claim. The default
project state still refuses genuine execution with ``GENUINE_EXECUTION_DISABLED``.

Design rules:

- **Strict schema, no fallback.** Every line has a fixed prefix and an exact key
  set. Unknown keys, duplicate JSON keys, wrong types (``bool`` is never an
  ``int``), out-of-range values and non-contiguous sequence numbers are refused.
- **No self-claimed success.** A ``return_proven`` claim is accepted only when
  the record stream corroborates it: exactly one executed RTS record, a
  following record at the stack-derived target with the expected stack pointer,
  and an END record agreeing on that target. ``returned`` stays correlation.
- **Bounded.** The probe enforces its own instruction budget and output cap; the
  adapter re-checks both and refuses truncated or over-budget output instead of
  returning a partial observation.
- **Capabilities are read, not assumed.** ``CAP`` advertises
  ``instruction_step``, ``write_trace`` and ``return_proof``; a run that does
  not advertise all three is refused before it can be mapped.

The probe is local-only and links the pinned GPL core; its executable is never
committed or distributed.
"""
import json
import os
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .contract import EntryState, Observation

NATIVE_SCHEMA = "pce-native-executor/v1"
SLOT_1E = 0x1E
GUEST_BASE = 0x3E00
ALLOW_START = 0x2000
ALLOW_END = 0x4000
MAX_INSTRUCTIONS = 100000
MAX_RECORD_BYTES = 4 * 1024 * 1024
MAX_WRITES_PER_RECORD = 4096
MAX_REASON = 64

# Fixed abort codes published by this adapter.
ABORT_HARDWARE_PAGE = "HARDWARE_PAGE_REACHABLE"
ABORT_MPR_CHANGED = "MPR_CHANGED"
ABORT_VDC_WRITE = "VDC_WRITE_UNGUARDED"
ABORT_WRITE_OUTSIDE = "WRITE_OUTSIDE_ALLOWLIST"
ABORT_WRITE_UNATTRIBUTED = "WRITE_UNATTRIBUTED"
ABORT_BLOCK_TRANSFER = "BLOCK_TRANSFER_UNGUARDED"
ABORT_RETURN_NOT_PROVEN = "RETURN_NOT_PROVEN"
ABORT_CAPABILITY = "CAPABILITY_UNAVAILABLE"

_WRITE_KINDS = frozenset({"memory", "attempted", "unattributed", "vdc", "block"})
_STATUSES = frozenset({"ok", "rejected", "budget_exhausted", "output_cap"})
_CAP_KEYS = frozenset({"schema", "instruction_step", "write_trace", "return_proof",
                      "max_instructions", "max_record_bytes"})
_START_KEYS = frozenset({"pc", "sp", "a", "x", "y", "p", "mpr"})
_REC_KEYS = frozenset({"seq", "pc", "sp", "sp_in", "a", "x", "y", "p", "mpr", "cycles", "opcode",
                      "rts", "rts_target", "mpr_changed", "writes"})
_WRITE_KEYS = frozenset({"addr", "width", "value", "kind"})
_END_KEYS = frozenset({"status", "reason", "instructions", "cycles", "return_proven",
                      "return_pc", "writes", "allow_start", "allow_end",
                      "mpr_changed", "hardware_page_reachable"})
_ERR_KEYS = frozenset({"code", "seq"})


class NativeRecordError(ValueError):
    """The record stream is malformed, truncated, over budget or self-contradictory."""


class NativeProbeError(RuntimeError):
    """The probe child could not be launched timely or failed outside the protocol."""


@dataclass(frozen=True)
class Capabilities:
    """What the probe advertised in its ``CAP`` record (never assumed)."""

    instruction_step: bool
    write_trace: bool
    return_proof: bool


@dataclass(frozen=True)
class StartState:
    pc: int
    sp: int
    a: int
    x: int
    y: int
    p: int
    mpr: tuple


@dataclass(frozen=True)
class WriteRecord:
    addr: int | None
    width: int | None
    value: int | None
    kind: str


@dataclass(frozen=True)
class InstructionRecord:
    seq: int
    pc: int
    sp: int
    sp_in: int
    a: int
    x: int
    y: int
    p: int
    mpr: tuple
    cycles: int
    opcode: int
    rts: bool
    rts_target: int | None
    mpr_changed: bool
    writes: tuple


@dataclass(frozen=True)
class EndRecord:
    status: str
    reason: str
    instructions: int
    cycles: int
    return_proven: bool
    return_pc: int | None
    writes: int
    allow_start: int
    allow_end: int
    mpr_changed: bool
    hardware_page_reachable: bool


@dataclass(frozen=True)
class NativeRun:
    """One strictly parsed probe stream: capabilities, start state, records and end."""

    capabilities: Capabilities
    start: StartState
    records: tuple
    end: EndRecord
    requested_allow: tuple | None = None
    requested_max_instructions: int | None = None
    requested_max_record_bytes: int | None = None

    def to_observation(self, entry: EntryState) -> Observation:
        """Map this run to a bounded observation, refusing any uncorroborated claim."""
        if not isinstance(entry, EntryState):
            raise NativeRecordError("entry must be an EntryState")
        caps = self.capabilities
        if not (caps.instruction_step and caps.write_trace and caps.return_proof):
            raise NativeRecordError(ABORT_CAPABILITY)
        if (self.start.a, self.start.x, self.start.y, self.start.p, self.start.sp,
                self.start.mpr) != (entry.a, entry.x, entry.y, entry.p, entry.sp,
                                    tuple(entry.mpr)):
            raise NativeRecordError("START state does not match the requested entry state")
        if self.start.pc < GUEST_BASE:
            raise NativeRecordError("START PC is outside the guest region")
        if not self.records:
            raise NativeRecordError("the run executed no instruction")
        if (self.requested_allow is not None
                and (self.end.allow_start, self.end.allow_end) != self.requested_allow):
            raise NativeRecordError("END allowlist differs from the requested allowlist")

        abort = self._policy_abort()
        return_proven = False
        returned = False
        exit_state = None
        if abort is None:
            return_proven = self._corroborated_return()
            returned = self.end.return_pc is not None and self.records[-1].pc == self.end.return_pc
            if not return_proven:
                abort = ABORT_RETURN_NOT_PROVEN
            else:
                rts = next(record for record in self.records if record.rts)
                exit_state = EntryState(
                    slot=entry.slot,
                    entry=entry.entry,
                    a=rts.a,
                    x=rts.x,
                    y=rts.y,
                    p=rts.p,
                    sp=rts.sp,
                    mpr=tuple(rts.mpr),
                )
        if abort is not None:
            returned = False
            exit_state = None
        if self.end.status != "ok" and abort is None:
            raise NativeRecordError(
                f"probe reported status {self.end.status!r} without a mapped refusal")

        ram_delta = {}
        bram_delta = {}
        mmio = []
        for record in self.records:
            for write in record.writes:
                if write.addr is None:
                    continue
                bank = record.mpr[write.addr >> 13]
                width = write.width if write.width is not None else 1
                if write.kind == "vdc" or bank == 0xFF:
                    mmio.append((write.addr, width))
                elif write.kind == "memory" and write.value is not None:
                    if bank == 0xF7:
                        bram_delta[write.addr] = write.value
                    else:
                        ram_delta[write.addr] = write.value
        return Observation(
            entry=entry,
            exit=exit_state,
            instructions=self.end.instructions,
            mmio_writes=tuple(mmio),
            ram_delta=ram_delta,
            bram_delta=bram_delta,
            returned=returned,
            return_proven=return_proven,
            abort=abort,
        )

    def _policy_abort(self):
        if self.end.hardware_page_reachable or any(0xFF in record.mpr
                                                    for record in self.records):
            return ABORT_HARDWARE_PAGE
        if self.end.mpr_changed or any(record.mpr_changed for record in self.records):
            return ABORT_MPR_CHANGED
        for record in self.records:
            for write in record.writes:
                if write.kind == "vdc":
                    return ABORT_VDC_WRITE
                if write.kind == "block":
                    return ABORT_BLOCK_TRANSFER
                if write.kind == "unattributed":
                    return ABORT_WRITE_UNATTRIBUTED
                if write.addr is None:
                    return ABORT_WRITE_UNATTRIBUTED
                if not self.end.allow_start <= write.addr < self.end.allow_end:
                    return ABORT_WRITE_OUTSIDE
                if write.kind == "attempted":
                    # The operand address is inside the allowlist, but the actual
                    # written byte could not be corroborated: never accept it.
                    return ABORT_WRITE_UNATTRIBUTED
        return None

    def _corroborated_return(self):
        if not self.end.return_proven:
            return False
        rts_records = [index for index, record in enumerate(self.records) if record.rts]
        if len(rts_records) != 1:
            raise NativeRecordError("RETURN_PROOF_UNCORROBORATED: expected exactly one RTS")
        index = rts_records[0]
        rts = self.records[index]
        if rts.rts_target is None or index + 1 >= len(self.records):
            raise NativeRecordError("RETURN_PROOF_UNCORROBORATED: no post-RTS record")
        following = self.records[index + 1]
        if following.pc != rts.rts_target:
            raise NativeRecordError("RETURN_PROOF_UNCORROBORATED: next PC is not the RTS target")
        if rts.sp != ((rts.sp_in + 2) & 0xFF):
            raise NativeRecordError("RETURN_PROOF_UNCORROBORATED: RTS did not pop two bytes")
        if following.sp_in != rts.sp:
            raise NativeRecordError("RETURN_PROOF_UNCORROBORATED: next record did not start at the post-RTS stack pointer")
        if self.end.return_pc != rts.rts_target:
            raise NativeRecordError("RETURN_PROOF_UNCORROBORATED: END target disagrees")
        if rts.rts != (rts.opcode == 0x60):
            raise NativeRecordError("RETURN_PROOF_UNCORROBORATED: RTS flag disagrees with the opcode")
        return True


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise NativeRecordError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _object(payload, keys, label):
    try:
        value = json.loads(payload, object_pairs_hook=_no_duplicate_keys)
    except NativeRecordError:
        raise
    except RecursionError as error:
        raise NativeRecordError(f"{label}: JSON nesting too deep") from error
    except ValueError as error:
        raise NativeRecordError(f"{label}: invalid JSON") from error
    if type(value) is not dict:
        raise NativeRecordError(f"{label}: not a JSON object")
    if set(value) != keys:
        missing = sorted(keys - set(value))
        extra = sorted(set(value) - keys)
        raise NativeRecordError(f"{label}: wrong key set (missing {missing}, extra {extra})")
    return value


def _int(value, label, low, high):
    if type(value) is not int or not low <= value <= high:
        raise NativeRecordError(f"{label}: expected an integer in {low}..{high}")
    return value


def _bool(value, label):
    if type(value) is not bool:
        raise NativeRecordError(f"{label}: expected a boolean")
    return value


def _mpr(value, label):
    if type(value) is not list or len(value) != 8:
        raise NativeRecordError(f"{label}: MPR must be a list of 8 bytes")
    return tuple(_int(item, f"{label} MPR byte", 0, 0xFF) for item in value)


def _read_write(value, label):
    if type(value) is not dict or set(value) != _WRITE_KEYS:
        raise NativeRecordError(f"{label}: write record has the wrong key set")
    kind = value["kind"]
    if type(kind) is not str or kind not in _WRITE_KINDS:
        raise NativeRecordError(f"{label}: unknown write kind {kind!r}")
    addr = value["addr"]
    width = value["width"]
    stored = value["value"]
    if addr is not None:
        _int(addr, f"{label} addr", 0, 0xFFFF)
    if width is not None:
        _int(width, f"{label} width", 1, 8)
    if stored is not None:
        _int(stored, f"{label} value", 0, 0xFF)
    if kind == "memory":
        if addr is None or width is None or stored is None:
            raise NativeRecordError(f"{label}: a memory write needs addr, width and value")
    elif kind == "attempted":
        if addr is None or width is None or stored is not None:
            raise NativeRecordError(f"{label}: an attempted write needs addr, width and no value")
    elif kind == "vdc" or kind == "block":
        if addr is None or width is None or stored is not None:
            raise NativeRecordError(f"{label}: a {kind} write needs addr, width and no value")
    else:
        if addr is not None or width is not None or stored is not None:
            raise NativeRecordError(f"{label}: an unattributed write must carry no address")
    return WriteRecord(addr=addr, width=width, value=stored, kind=kind)


def _read_start(value):
    return StartState(
        pc=_int(value["pc"], "START pc", 0, 0xFFFF),
        sp=_int(value["sp"], "START sp", 0, 0xFF),
        a=_int(value["a"], "START a", 0, 0xFF),
        x=_int(value["x"], "START x", 0, 0xFF),
        y=_int(value["y"], "START y", 0, 0xFF),
        p=_int(value["p"], "START p", 0, 0xFF),
        mpr=_mpr(value["mpr"], "START"),
    )


def _read_record(value, index, max_instructions):
    seq = _int(value["seq"], "REC seq", 1, max_instructions)
    if seq != index:
        raise NativeRecordError(f"REC seq {seq} is not the expected {index} (gap or reorder)")
    rts = _bool(value["rts"], f"REC {seq} rts")
    target = value["rts_target"]
    if target is not None:
        _int(target, f"REC {seq} rts_target", 0, 0xFFFF)
    if rts and target is None:
        raise NativeRecordError(f"REC {seq}: RTS record without a target")
    if not rts and target is not None:
        raise NativeRecordError(f"REC {seq}: non-RTS record with a target")
    writes = value["writes"]
    if type(writes) is not list or len(writes) > MAX_WRITES_PER_RECORD:
        raise NativeRecordError(f"REC {seq}: writes must be a bounded list")
    opcode = _int(value["opcode"], f"REC {seq} opcode", 0, 0xFF)
    if rts != (opcode == 0x60):
        raise NativeRecordError(f"REC {seq}: rts flag disagrees with opcode {opcode:#04x}")
    return InstructionRecord(
        seq=seq,
        pc=_int(value["pc"], f"REC {seq} pc", 0, 0xFFFF),
        sp=_int(value["sp"], f"REC {seq} sp", 0, 0xFF),
        sp_in=_int(value["sp_in"], f"REC {seq} sp_in", 0, 0xFF),
        a=_int(value["a"], f"REC {seq} a", 0, 0xFF),
        x=_int(value["x"], f"REC {seq} x", 0, 0xFF),
        y=_int(value["y"], f"REC {seq} y", 0, 0xFF),
        p=_int(value["p"], f"REC {seq} p", 0, 0xFF),
        mpr=_mpr(value["mpr"], f"REC {seq}"),
        cycles=_int(value["cycles"], f"REC {seq} cycles", 0, 0xFFFFFFFF),
        opcode=_int(value["opcode"], f"REC {seq} opcode", 0, 0xFF),
        rts=rts,
        rts_target=target,
        mpr_changed=_bool(value["mpr_changed"], f"REC {seq} mpr_changed"),
        writes=tuple(_read_write(item, f"REC {seq} write") for item in writes),
    )


def _read_end(value):
    status = value["status"]
    if type(status) is not str or status not in _STATUSES:
        raise NativeRecordError(f"END: unknown status {status!r}")
    reason = value["reason"]
    if (type(reason) is not str or len(reason) > MAX_REASON
            or any(not (c.islower() or c == "_") for c in reason)):
        raise NativeRecordError("END: reason must be a short fixed lower-case token")
    return_proven = _bool(value["return_proven"], "END return_proven")
    return_pc = value["return_pc"]
    if return_pc is not None:
        _int(return_pc, "END return_pc", 0, 0xFFFF)
    if return_proven and return_pc is None:
        raise NativeRecordError("END: return_proven without a return target")
    allow_start = _int(value["allow_start"], "END allow_start", 0, 0x10000)
    allow_end = _int(value["allow_end"], "END allow_end", 0, 0x10000)
    if not allow_start < allow_end or allow_start % 0x2000 or allow_end % 0x2000:
        raise NativeRecordError("END: allowlist must be a non-empty page-aligned range")
    return EndRecord(
        status=status,
        reason=reason,
        instructions=_int(value["instructions"], "END instructions", 0, MAX_INSTRUCTIONS),
        cycles=_int(value["cycles"], "END cycles", 0, (1 << 63) - 1),
        return_proven=return_proven,
        return_pc=return_pc,
        writes=_int(value["writes"], "END writes", 0, 1 << 31),
        allow_start=allow_start,
        allow_end=allow_end,
        mpr_changed=_bool(value["mpr_changed"], "END mpr_changed"),
        hardware_page_reachable=_bool(value["hardware_page_reachable"],
                                      "END hardware_page_reachable"),
    )


def parse_record_stream(text, *, max_record_bytes=MAX_RECORD_BYTES,
                        requested_max_instructions=None, requested_allow=None):
    """Strictly parse one probe stream. Raises :class:`NativeRecordError` on any deviation.

    ``requested_max_instructions`` and ``requested_allow`` are the values the
    caller asked the probe to run with. When given, a ``CAP``/``END`` record that
    advertises a wider budget or allowlist is refused: the stream must describe
    the requested run, not a self-selected one.
    """
    if type(text) is not str:
        raise NativeRecordError("probe output must be text")
    if requested_max_instructions is not None:
        if (type(requested_max_instructions) is not int
                or not 1 <= requested_max_instructions <= MAX_INSTRUCTIONS):
            raise NativeRecordError("requested_max_instructions must be an int in 1..100000")
    if requested_allow is not None:
        if (type(requested_allow) is not tuple or len(requested_allow) != 2
                or any(type(item) is not int for item in requested_allow)
                or not 0 <= requested_allow[0] < requested_allow[1] <= 0x10000
                or requested_allow[0] % 0x2000 or requested_allow[1] % 0x2000):
            raise NativeRecordError("requested_allow must be a page-aligned (start, end) pair")
    encoded = text.encode("utf-8")
    if max_record_bytes is not None:
        if type(max_record_bytes) is not int or max_record_bytes < 1:
            raise NativeRecordError("max_record_bytes must be a positive int")
        if len(encoded) > max_record_bytes:
            raise NativeRecordError("probe output exceeds the record byte cap")

    capabilities = None
    start = None
    records = []
    end = None
    cap_max_instructions = None
    cap_max_record_bytes = None
    for raw in text.splitlines():
        if not raw:
            continue
        prefix, separator, payload = raw.partition(" ")
        if not separator:
            raise NativeRecordError(f"record line without a payload: {prefix!r}")
        if prefix == "CAP":
            if capabilities is not None:
                raise NativeRecordError("duplicate CAP record")
            value = _object(payload, _CAP_KEYS, "CAP")
            if value["schema"] != NATIVE_SCHEMA:
                raise NativeRecordError("CAP: unsupported schema")
            capabilities = Capabilities(
                instruction_step=_bool(value["instruction_step"], "CAP instruction_step"),
                write_trace=_bool(value["write_trace"], "CAP write_trace"),
                return_proof=_bool(value["return_proof"], "CAP return_proof"),
            )
            _int(value["max_instructions"], "CAP max_instructions", 1, MAX_INSTRUCTIONS)
            cap_max_instructions = value["max_instructions"]
            cap_max_record_bytes = _int(value["max_record_bytes"], "CAP max_record_bytes",
                                        1, 1 << 31)
            if (requested_max_instructions is not None
                    and cap_max_instructions != requested_max_instructions):
                raise NativeRecordError(
                    "CAP instruction budget differs from the requested budget")
            if max_record_bytes is not None and cap_max_record_bytes != max_record_bytes:
                raise NativeRecordError(
                    "CAP record byte cap differs from the requested byte cap")
        elif prefix == "START":
            if capabilities is None or start is not None or records or end is not None:
                raise NativeRecordError("START out of order")
            start = _read_start(_object(payload, _START_KEYS, "START"))
        elif prefix == "REC":
            if start is None or end is not None:
                raise NativeRecordError("REC out of order")
            records.append(_read_record(_object(payload, _REC_KEYS, "REC"),
                                        len(records) + 1, cap_max_instructions))
        elif prefix == "END":
            if end is not None or start is None:
                raise NativeRecordError("END out of order")
            end = _read_end(_object(payload, _END_KEYS, "END"))
        elif prefix == "ERR":
            value = _object(payload, _ERR_KEYS, "ERR")
            code = value["code"]
            if type(code) is not str or not code or len(code) > 32:
                raise NativeRecordError("ERR: invalid code")
            raise NativeRecordError(f"probe refused the run: {code}")
        else:
            raise NativeRecordError(f"unknown record prefix {prefix!r}")

    if capabilities is None:
        raise NativeRecordError("missing CAP record")
    if start is None:
        raise NativeRecordError("missing START record")
    if end is None:
        raise NativeRecordError("truncated stream: missing END record")
    if end.instructions > cap_max_instructions:
        raise NativeRecordError("END instruction count exceeds the advertised cap")
    if end.instructions != len(records):
        raise NativeRecordError("END instruction count does not match the record stream")
    if end.cycles != sum(record.cycles for record in records):
        raise NativeRecordError("END cycle count does not match the record stream")
    if end.writes != sum(len(record.writes) for record in records):
        raise NativeRecordError("END write count does not match the record stream")
    if end.mpr_changed and not any(record.mpr_changed for record in records):
        raise NativeRecordError("END claims an MPR change no record shows")
    if end.hardware_page_reachable and not any(0xFF in record.mpr for record in records):
        raise NativeRecordError("END claims a reachable hardware page no record shows")
    if requested_allow is not None and (end.allow_start, end.allow_end) != requested_allow:
        raise NativeRecordError("END allowlist differs from the requested allowlist")
    if end.status == "budget_exhausted":
        raise NativeRecordError("probe exhausted the instruction budget before finishing")
    if end.status == "output_cap":
        raise NativeRecordError("probe hit the output cap before finishing")
    return NativeRun(capabilities=capabilities, start=start, records=tuple(records), end=end,
                     requested_allow=requested_allow,
                     requested_max_instructions=requested_max_instructions,
                     requested_max_record_bytes=max_record_bytes)


class NativeProbeExecutor:
    """Launches the guarded record probe and maps one bounded run.

    It is deliberately not an ``Executor`` for ABI purposes: no genuine-executor
    marker, no runner wiring, no gate release.
    """

    def __init__(self, probe, bios, cue, *, mode="run", budget=256,
                 allow=(ALLOW_START, ALLOW_END), max_record_bytes=MAX_RECORD_BYTES,
                 timeout_s=60.0):
        self.probe = Path(probe)
        self.bios = Path(bios)
        self.cue = Path(cue)
        if mode not in ("run", "outside", "spin", "halt"):
            raise ValueError(f"unsupported probe mode {mode!r}")
        self.mode = mode
        if type(budget) is not int or not 4 <= budget <= MAX_INSTRUCTIONS:
            raise ValueError("budget must be an int in 4..100000")
        self.budget = budget
        if (type(allow) is not tuple or len(allow) != 2
                or any(type(item) is not int for item in allow)
                or not 0 <= allow[0] < allow[1] <= 0x10000
                or allow[0] % 0x2000 or allow[1] % 0x2000):
            raise ValueError("allow must be a page-aligned (start, end) pair")
        self.allow = allow
        if type(max_record_bytes) is not int or not 256 <= max_record_bytes <= 64 * 1024 * 1024:
            raise ValueError("max_record_bytes must be an int in 256..64MiB")
        self.max_record_bytes = max_record_bytes
        if type(timeout_s) not in (int, float) or not timeout_s > 0:
            raise ValueError("timeout_s must be positive")
        self.timeout_s = float(timeout_s)

    def _command(self):
        return [
            str(self.probe), str(self.bios), str(self.cue), hex(SLOT_1E),
            str(self.budget), hex(self.allow[0]), hex(self.allow[1]),
            self.mode, str(self.max_record_bytes),
        ]

    def _launch(self):
        for path, label in ((self.probe, "probe"), (self.bios, "BIOS"), (self.cue, "cue")):
            if not path.is_file():
                raise NativeProbeError(f"missing {label} input")
        environment = {"PATH": os.environ.get("PATH", ""), "LC_ALL": "C", "LANG": "C"}
        # stdout is discarded and stderr is a temporary file, so the child can
        # never fill a pipe the parent stopped reading (a grandchild holding the
        # write end after a killpg cannot block the teardown either). Only a
        # bounded prefix of the file is read back.
        with tempfile.TemporaryFile() as error_file:
            try:
                process = subprocess.Popen(
                    self._command(),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=error_file,
                    start_new_session=True,
                    close_fds=True,
                    env=environment,
                )
            except OSError as error:
                raise NativeProbeError("probe could not be launched") from error
            try:
                process.wait(timeout=self.timeout_s)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except OSError:
                    process.kill()
                process.wait()
                raise NativeProbeError("probe timed out") from None
            error_file.seek(0)
            stderr = error_file.read(self.max_record_bytes + 1)
        if len(stderr) > self.max_record_bytes:
            raise NativeRecordError("probe output exceeds the record byte cap")
        try:
            text = stderr.decode("utf-8")
        except UnicodeDecodeError as error:
            raise NativeRecordError("probe output is not UTF-8") from error
        if process.returncode != 0:
            # The probe uses 6 (budget) and 7 (output cap) after writing a final
            # record; those streams are parsed so the refusal keeps its reason.
            if process.returncode in (6, 7) and text:
                return text
            raise NativeProbeError(f"probe exited with status {process.returncode}")
        return text

    def run(self):
        """Run the probe once and return the strictly parsed stream."""
        return parse_record_stream(
            self._launch(),
            max_record_bytes=self.max_record_bytes,
            requested_max_instructions=self.budget,
            requested_allow=self.allow,
        )

    def observe(self, entry):
        """Map one bounded run to a :class:`~refobs.contract.Observation`."""
        return self.run().to_observation(entry)
