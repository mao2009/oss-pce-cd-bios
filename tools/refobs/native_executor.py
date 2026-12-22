"""Native-core record-stream adapter for reference observation (Issue #173).

This module launches the guarded C++ record probe
(``tests/integration/native_executor_probe.cpp``) as an isolated subprocess,
strictly parses its bounded per-instruction record stream and maps it to
:class:`refobs.contract.Observation`.

It does **not** enable genuine execution. It carries the explicit
``NATIVE_EXECUTOR`` marker (never the genuine one), and runs only through the
permit/envelope path as a bounded record-stream executor. It makes no ABI claim.
The default project state still refuses genuine execution with
``GENUINE_EXECUTION_DISABLED`` and the JSR gate stays BLOCKED.

Design rules:

- **Strict schema, no fallback.** Every line has a fixed prefix and an exact key
  set. Unknown keys, duplicate JSON keys, wrong types (``bool`` is never an
  ``int``), out-of-range values and non-contiguous sequence numbers are refused.
- **No self-claimed success.** A ``return_proven`` claim is accepted only when
  the record stream corroborates it: exactly one executed return instruction
  (RTS or RTI), a following record at the stack-derived target with the
  expected stack pointer, and an END record agreeing on that target. An IRQ
  entry is captured explicitly and must be matched by a corroborated RTI;
  an unmatched entry is never success. ``returned`` stays correlation.
- **Attribution, not assumption.** When the probe advertises
  ``write_attribution``, every write carries the physical bank and region
  resolved against the MPR mapping in force during the instruction (the
  before/after snapshots must agree for that page) and an origin (``cpu``,
  ``interrupt``, ``block``, ``vdc`` or ``unknown``). The target is classified
  as stack / zero page / work RAM / hardware page / backup RAM / unmapped /
  non-RAM. Only stack, zero page and work RAM are accepted; an unresolved or
  ambiguous destination and an unknown origin are refused, never treated as
  normal RAM.
- **Bounded.** The probe enforces its own instruction budget and output cap; the
  adapter re-checks both and refuses truncated or over-budget output instead of
  returning a partial observation.
- **Capabilities are read, not assumed.** ``CAP`` advertises
  ``instruction_step``, ``write_trace`` and ``return_proof``; a run that does
  not advertise all three is refused before it can be mapped.

The probe is local-only and links the pinned GPL core; its executable is never
committed or distributed.
"""
import hashlib
import json
import math
import os
import signal
import stat
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .contract import EntryState, Limits, Observation, Permit, Refused
from .executors import NATIVE_EXECUTOR, executor_identity
from .hardstop import HardStopTimeout
from .process_isolation import exclusive_wait_ownership

NATIVE_SCHEMA = "pce-native-executor/v1"
SLOT_1E = 0x1E
GUEST_BASE = 0x3E00
ALLOW_START = 0x2000
ALLOW_END = 0x4000
MAX_INSTRUCTIONS = 100000
MAX_RECORD_BYTES = 4 * 1024 * 1024
MAX_WRITES_PER_RECORD = 4096
MAX_REASON = 64
# The probe reports CPU logical addresses: it indexes the eight 8 KiB CPU
# pages and resolves bank = record.mpr[addr >> 13]. On the HuC6280 work RAM
# is mapped at $2000-$3FFF, so zero page is $2000-$20FF and the stack page is
# $2100-$21FF. $0000-$1FFF is whatever MPR0 maps, never the zero page.
ZERO_PAGE_BASE = 0x2000
ZERO_PAGE_TOP = ZERO_PAGE_BASE + 0xFF
# The probe's S register is the low byte of the page-1 stack address. The
# contract's EntryState.sp is the effective 16-bit address (preflight.py).
STACK_BASE = 0x2100
STACK_TOP = STACK_BASE + 0xFF
BRAM_MPR = 0xF7
HARDWARE_MPR = 0xFF

# Fixed abort codes published by this adapter.
ABORT_HARDWARE_PAGE = "HARDWARE_PAGE_REACHABLE"
ABORT_MPR_CHANGED = "MPR_CHANGED"
ABORT_VDC_WRITE = "VDC_WRITE_UNGUARDED"
ABORT_WRITE_OUTSIDE = "WRITE_OUTSIDE_ALLOWLIST"
ABORT_WRITE_UNATTRIBUTED = "WRITE_UNATTRIBUTED"
ABORT_BLOCK_TRANSFER = "BLOCK_TRANSFER_UNGUARDED"
ABORT_RETURN_NOT_PROVEN = "RETURN_NOT_PROVEN"
ABORT_CAPABILITY = "CAPABILITY_UNAVAILABLE"
# END reasons the probe uses for an ST0/ST1/ST2 opcode refused before
# execution. ``blocked`` carries the sentinel CONFIRMATION that the targeted
# VDC state is unchanged; ``unmeasured`` is the same pre-block FACT with no
# readable sentinel, so it is never proof of unchanged state. The adapter
# corroborates each against the record stream.
REASON_VDC_WRITE_BLOCKED = "vdc_write_blocked"
REASON_VDC_WRITE_UNMEASURED = "vdc_write_blocked_unmeasured"
REASON_VDC_SIDE_EFFECT = "vdc_side_effect_observed"
# Boundary codes added when the adapter is connected to the safety envelope.
ABORT_BRAM_UNGUARDED = "NATIVE_BRAM_UNGUARDED"
ABORT_BUDGET_INVALID = "NATIVE_BUDGET_INVALID"
ABORT_BUDGET_MISMATCH = "NATIVE_BUDGET_MISMATCH"
ABORT_MACHINE_UNEXPECTED = "NATIVE_MACHINE_UNEXPECTED"
ABORT_ROM_UNAVAILABLE = "NATIVE_ROM_UNAVAILABLE"
ABORT_ROM_MISMATCH = "NATIVE_ROM_SHA256_MISMATCH"
ABORT_ENTRY_UNSUPPORTED = "NATIVE_ENTRY_UNSUPPORTED"
ABORT_INPUT_NOT_SYNTHETIC = "NATIVE_INPUT_NOT_SYNTHETIC"

# Stable, asserted identity of this executor implementation. It names the kind
# of executor, not an attested environment: a signed approval can bind it only
# once #1307's verify_for is integrated, and the token itself proves nothing
# about the host.
NATIVE_EXECUTOR_ID = "native-probe:geargrafx"

# The only BIOS images this path may execute are the zero-filled synthetic
# fixtures generated by the repository's tests. The registry is a module
# constant derived from the sizes, never a caller argument, so a caller cannot
# declare its own input synthetic. Content, not a filename or the permit digest,
# is what is checked.
SYNTHETIC_BIOS_SIZES = (256, 256 * 1024)
SYNTHETIC_BIOS_SHA256 = frozenset(
    hashlib.sha256(bytes(size)).hexdigest() for size in SYNTHETIC_BIOS_SIZES
)

# The synthetic probe pins exactly this guest entry (native_executor_probe.cpp):
# S=$FF, A=X=Y=0, P=$04 and the page-1 MPR mapping below.
SUPPORTED_MPR = (0x00, 0xF8, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00)
SUPPORTED_ENTRY_P = 0x04
# Absolute CLOCK_MONOTONIC deadline (ns) handed to the probe; it arms its own
# ITIMER_REAL after normalizing the inherited SIGALRM disposition.
DEADLINE_ENV = "REFORS_DEADLINE_NS"

# Return-instruction evidence. RTS and RTI are provable; an IRQ entry without
# a matching, corroborated RTI stays UNKNOWN and is refused.
RETURN_PROOF_RTS = "RTS"
RETURN_PROOF_RTI = "RTI"
RETURN_PROOF_UNKNOWN = "UNKNOWN"

# The probe's documented terminal exit codes (native_executor_probe.cpp): 6
# after an END with status ``budget_exhausted``, 7 after ``output_cap``. Any
# other non-zero exit is an abnormal exit, never a parsed observation.
_EXIT_STATUS_REFUSAL = {
    6: ("budget_exhausted",
        "probe exhausted the instruction budget before finishing"),
    7: ("output_cap", "probe hit the output cap before finishing"),
}

# Bounds for the post-spawn teardown. The real monotonic clock is used on
# purpose: teardown must stay bounded even under an injected clock.
_REAP_SECONDS = 5.0
_GROUP_GONE_SECONDS = 2.0
_POLL_SECONDS = 0.01


def _sigalrm_mask():
    """Current signal mask (or None when the platform cannot mask)."""
    if not hasattr(signal, "pthread_sigmask"):
        return None
    return signal.pthread_sigmask(signal.SIG_BLOCK, set())


def _restore_sigalrm(previous):
    """Restore the mask. A pending deadline is delivered here, after cleanup."""
    if previous is not None:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


_WRITE_KINDS = frozenset({"memory", "attempted", "unattributed", "vdc", "block"})
# Physical-bank regions the probe can name (Memory::GetBankType in the pinned
# core). They are evidence from the child, so the adapter cross-checks them
# against the MPR-resolved bank where that is structurally knowable.
_REGIONS = frozenset({"rom", "bios", "card_ram", "backup_ram", "wram",
                      "cdrom_ram", "hardware", "unused"})
# Who produced a write. ``unknown`` is always refused.
_ORIGINS = frozenset({"cpu", "interrupt", "block", "vdc", "unknown"})
_STATUSES = frozenset({"ok", "rejected", "budget_exhausted", "output_cap"})
_CAP_KEYS = frozenset({"schema", "instruction_step", "write_trace", "return_proof",
                      "max_instructions", "max_record_bytes"})
# Later probe revisions advertise write attribution; older streams stay valid
# and keep the pre-attribution behaviour.
_CAP_OPTIONAL = {"write_attribution": False}
_START_KEYS = frozenset({"pc", "sp", "a", "x", "y", "p", "mpr"})
_REC_KEYS = frozenset({"seq", "pc", "sp", "sp_in", "a", "x", "y", "p", "mpr", "cycles", "opcode",
                      "rts", "rts_target", "mpr_changed", "writes"})
# Later probe revisions add these; older streams without them stay valid.
_REC_OPTIONAL = {"rti": False, "rti_target": None, "p_popped": None, "irq": None,
                 "mpr_in": None, "vdc_sentinel": None}
_IRQ_KEYS = frozenset({"vector", "pc", "pc_to", "sp_in", "sp", "p_in", "p", "p_pushed"})
_WRITE_KEYS = frozenset({"addr", "width", "value", "kind"})
# Per-write attribution added with the attribution capability.
_WRITE_OPTIONAL = {"bank": None, "region": None, "origin": None}
_END_KEYS = frozenset({"status", "reason", "instructions", "cycles", "return_proven",
                      "return_pc", "writes", "allow_start", "allow_end",
                      "mpr_changed", "hardware_page_reachable"})
_ERR_KEYS = frozenset({"code", "seq"})


class NativeRecordError(ValueError):
    """The record stream is malformed, truncated, over budget or self-contradictory."""


class NativeProbeError(RuntimeError):
    """The probe child could not be launched timely or failed outside the protocol."""


class NativeProbeTimeout(NativeProbeError, TimeoutError):
    """The bounded probe wait ran out.

    It is a ``TimeoutError`` as well, so the runner's fixed abort taxonomy maps
    it to ``EXECUTOR_TIMEOUT`` while a direct caller still sees the probe error.
    ``reason`` distinguishes where the refusal came from (the child's own
    kernel deadline, the parent's wait budget, or a post-wait check) without
    changing the fixed abort code.
    """

    def __init__(self, message, *, reason="timeout"):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class Capabilities:
    """What the probe advertised in its ``CAP`` record (never assumed)."""

    instruction_step: bool
    write_trace: bool
    return_proof: bool
    write_attribution: bool = False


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
    bank: int | None = None
    region: str | None = None
    origin: str | None = None


@dataclass(frozen=True)
class WriteAttribution:
    """One write resolved against the mapping in force when it happened.

    ``target`` is the classified destination: ``stack``, ``zero_page``, ``ram``,
    ``hardware_page``, ``backup_ram``, ``unmapped``, ``non_ram``, ``ambiguous``
    (the page mapping changed during the instruction) or ``unknown`` (no
    address). Only ``stack``/``zero_page``/``ram`` are ever accepted.
    """

    seq: int
    addr: int | None
    width: int | None
    value: int | None
    kind: str
    bank: int | None
    region: str | None
    target: str
    origin: str


@dataclass(frozen=True)
class IrqRecord:
    """An interrupt entry observed after one instruction (IRQ/BRK)."""

    vector: int | None
    pc: int
    pc_to: int
    sp_in: int
    sp: int
    p_in: int
    p: int
    p_pushed: int


@dataclass(frozen=True)
class VdcSentinel:
    """The VDC register read before and after a refused ST0/ST1/ST2 opcode.

    ``register`` is the address register for ST0 and the targeted data
    register for ST1/ST2. ``unchanged`` is a real comparison of two reads;
    an unreadable sentinel is represented by the absence of this object
    (``None``), never by two equal placeholders.
    """

    register: int
    before: int
    after: int

    @property
    def unchanged(self):
        return self.before == self.after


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
    rti: bool = False
    rti_target: int | None = None
    p_popped: int | None = None
    irq: IrqRecord | None = None
    mpr_in: tuple | None = None
    vdc_sentinel: VdcSentinel | None = None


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

    @property
    def executed(self):
        """Instructions at the native instruction boundary, not the END self-report."""
        return len(self.records)

    @property
    def return_proof_kind(self):
        """The kind of the observed return instruction, or ``UNKNOWN``.

        A stream with both an RTS and an RTI is ambiguous and reports
        ``UNKNOWN``; the corroboration step refuses it as well.
        """
        kinds = set()
        for record in self.records:
            if record.rts:
                kinds.add(RETURN_PROOF_RTS)
            if record.rti:
                kinds.add(RETURN_PROOF_RTI)
        if kinds == {RETURN_PROOF_RTS}:
            return RETURN_PROOF_RTS
        if kinds == {RETURN_PROOF_RTI}:
            return RETURN_PROOF_RTI
        return RETURN_PROOF_UNKNOWN

    def charge(self, charge):
        """Charge one instruction per executed record, in order.

        The budget is asked for the next instruction *before* that record is
        accepted into the observation, so an over-budget stream is refused at
        the boundary instead of being truncated into a partial success. The
        probe applies the same rule in the child (it checks the budget before
        each step); this is the parent's independent re-charge.
        """
        if not callable(charge):
            raise NativeRecordError("charge must be callable")
        for _record in self.records:
            charge(1)
        return self.executed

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
        if (self.requested_max_instructions is not None
                and self.executed > self.requested_max_instructions):
            raise NativeRecordError(
                "executed instruction count exceeds the requested budget")
        if (self.requested_allow is not None
                and (self.end.allow_start, self.end.allow_end) != self.requested_allow):
            raise NativeRecordError("END allowlist differs from the requested allowlist")

        abort = self._policy_abort()
        return_proven = False
        returned = False
        exit_state = None
        if abort is None:
            return_record = self._corroborated_return()
            return_proven = return_record is not None
            returned = self.end.return_pc is not None and self.records[-1].pc == self.end.return_pc
            if not return_proven:
                abort = ABORT_RETURN_NOT_PROVEN
            else:
                exit_state = EntryState(
                    slot=entry.slot,
                    entry=entry.entry,
                    a=return_record.a,
                    x=return_record.x,
                    y=return_record.y,
                    p=return_record.p,
                    sp=return_record.sp,
                    mpr=tuple(return_record.mpr),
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
        for item in self.attributions():
            if item.addr is None:
                continue
            width = item.width if item.width is not None else 1
            if item.kind == "vdc" or item.target == "hardware_page" or item.bank == 0xFF:
                mmio.append((item.addr, width))
            elif item.kind == "memory" and item.value is not None:
                if item.target == "backup_ram":
                    bram_delta[item.addr] = item.value
                elif item.target in ("stack", "zero_page", "ram"):
                    ram_delta[item.addr] = item.value
        if bram_delta and abort is None:
            # The native path has no disposable BRAM image wired to it, so a
            # write that reached bank $F7 is refused instead of being reported.
            abort = ABORT_BRAM_UNGUARDED
            returned = False
            return_proven = False
            exit_state = None
        return_kind = None
        if return_proven:
            # The corroborated return record is exactly one RTS or one RTI, so
            # the kind is known here instead of being inferred downstream.
            return_kind = RETURN_PROOF_RTS if return_record.rts else RETURN_PROOF_RTI
        return Observation(
            entry=entry,
            exit=exit_state,
            instructions=self.executed,
            mmio_writes=tuple(mmio),
            ram_delta=ram_delta,
            bram_delta=bram_delta,
            returned=returned,
            return_proven=return_proven,
            abort=abort,
            return_kind=return_kind,
        )

    @staticmethod
    def _classify(addr, region):
        """Classify one write target from its CPU address and physical region."""
        if region == "hardware":
            return "hardware_page"
        if region == "backup_ram":
            return "backup_ram"
        if region == "unused":
            return "unmapped"
        if region == "wram":
            if STACK_BASE <= addr <= STACK_TOP:
                return "stack"
            if ZERO_PAGE_BASE <= addr <= ZERO_PAGE_TOP:
                return "zero_page"
            return "ram"
        # ROM/BIOS/card/CD-ROM RAM: mapped, but not the work RAM this path
        # accepts writes to.
        return "non_ram"

    def attributions(self):
        """Resolve every write against the mapping in force when it happened.

        The MPR snapshot before and after the instruction are compared per
        written page. A page whose mapping changed is ``ambiguous`` (or
        ``hardware_page`` when either side is ``$FF``): its bank is never
        guessed. A child-claimed bank or region that contradicts the resolved
        mapping is a record error, not a policy refusal.
        """
        result = []
        for record in self.records:
            mpr_in = record.mpr_in if record.mpr_in is not None else record.mpr
            for write in record.writes:
                origin = write.origin if write.origin is not None else "cpu"
                if write.addr is None:
                    result.append(WriteAttribution(
                        seq=record.seq, addr=None, width=write.width,
                        value=write.value, kind=write.kind, bank=None,
                        region=write.region, target="unknown", origin=origin))
                    continue
                page = write.addr >> 13
                before = mpr_in[page]
                after = record.mpr[page]
                if before != after:
                    target = "hardware_page" if 0xFF in (before, after) else "ambiguous"
                    bank = None
                else:
                    target = None
                    bank = before
                if write.bank is not None:
                    if bank is None:
                        raise NativeRecordError(
                            f"REC {record.seq}: write claims a bank on a changing page")
                    if write.bank != bank:
                        raise NativeRecordError(
                            f"REC {record.seq}: write bank disagrees with the MPR mapping")
                region = write.region
                if region is not None and bank is not None:
                    if (region == "hardware") != (bank == 0xFF):
                        raise NativeRecordError(
                            f"REC {record.seq}: hardware region without the hardware page")
                    if region == "backup_ram" and bank != 0xF7:
                        raise NativeRecordError(
                            f"REC {record.seq}: backup_ram region outside bank $F7")
                if target is None:
                    if region is not None:
                        target = self._classify(write.addr, region)
                    else:
                        # Pre-attribution stream: keep the previous resolution.
                        target = ("hardware_page" if bank == 0xFF
                                  else "backup_ram" if bank == 0xF7 else "ram")
                result.append(WriteAttribution(
                    seq=record.seq, addr=write.addr, width=write.width,
                    value=write.value, kind=write.kind, bank=bank,
                    region=region, target=target, origin=origin))
        return tuple(result)

    def _policy_abort(self):
        if self.end.hardware_page_reachable or any(
                0xFF in record.mpr
                or (record.mpr_in is not None and 0xFF in record.mpr_in)
                for record in self.records):
            return ABORT_HARDWARE_PAGE
        if any(BRAM_MPR in record.mpr
               or (record.mpr_in is not None and BRAM_MPR in record.mpr_in)
               for record in self.records):
            return ABORT_BRAM_UNGUARDED
        if self.end.mpr_changed or any(record.mpr_changed for record in self.records):
            return ABORT_MPR_CHANGED
        if any(record.mpr_in is not None and record.mpr_in != record.mpr
               for record in self.records):
            # A mapping change inside one instruction (even one that reverted)
            # leaves bank attribution ambiguous: refuse, never guess.
            return ABORT_MPR_CHANGED
        for item in self.attributions():
            if item.kind == "vdc":
                return ABORT_VDC_WRITE
            if item.kind == "block":
                return ABORT_BLOCK_TRANSFER
            if item.origin == "unknown":
                return ABORT_WRITE_UNATTRIBUTED
            if item.origin == "block":
                return ABORT_BLOCK_TRANSFER
            if item.origin == "vdc":
                return ABORT_VDC_WRITE
            if item.target == "hardware_page":
                return ABORT_HARDWARE_PAGE
            if item.target == "backup_ram":
                return ABORT_BRAM_UNGUARDED
            if item.target == "ambiguous":
                return ABORT_MPR_CHANGED
            if item.addr is None:
                return ABORT_WRITE_UNATTRIBUTED
            width = item.width if item.width is not None else 1
            if not (self.end.allow_start <= item.addr
                    and item.addr + width <= self.end.allow_end):
                # The whole access span, not just its first byte, must lie
                # inside the allowlist.
                return ABORT_WRITE_OUTSIDE
            if item.target in ("unmapped", "non_ram", "unknown"):
                return ABORT_WRITE_UNATTRIBUTED
            if item.kind == "attempted":
                # The operand address is inside the allowlist, but the actual
                # written byte could not be corroborated: never accept it.
                return ABORT_WRITE_UNATTRIBUTED
        return None

    def _corroborated_return(self):
        """Return the one corroborated return record, or None.

        RTS pops two bytes; RTI pops three (P and PC). Both need the same
        corroboration, and an interrupt entry additionally needs the RTI that
        returns from it.
        """
        if not self.end.return_proven:
            return None
        returns = [index for index, record in enumerate(self.records)
                   if record.rts or record.rti]
        if len(returns) != 1:
            raise NativeRecordError(
                "RETURN_PROOF_UNCORROBORATED: expected exactly one return instruction")
        index = returns[0]
        record = self.records[index]
        if record.rts:
            kind = RETURN_PROOF_RTS
            pop_size = 2
            target = record.rts_target
        else:
            kind = RETURN_PROOF_RTI
            pop_size = 3
            target = record.rti_target
        if index + 1 >= len(self.records):
            raise NativeRecordError(
                f"RETURN_PROOF_UNCORROBORATED: no post-{kind} record")
        following = self.records[index + 1]
        if index != len(self.records) - 2 or following is not self.records[-1]:
            # The probe executes exactly one instruction after the return and
            # then stops. Later instructions would make the proof a partial-run claim.
            raise NativeRecordError(
                f"RETURN_PROOF_UNCORROBORATED: records continue after the {kind}")
        if target is None:
            raise NativeRecordError(
                f"RETURN_PROOF_UNCORROBORATED: {kind} without a target")
        if following.pc != target:
            raise NativeRecordError(
                f"RETURN_PROOF_UNCORROBORATED: next PC is not the {kind} target")
        if record.sp != ((record.sp_in + pop_size) & 0xFF):
            raise NativeRecordError(
                f"RETURN_PROOF_UNCORROBORATED: {kind} did not pop {pop_size} bytes")
        if record.sp != self.start.sp:
            raise NativeRecordError(
                f"RETURN_PROOF_UNCORROBORATED: {kind} did not restore the entry stack")
        if following.sp_in != record.sp:
            raise NativeRecordError(
                "RETURN_PROOF_UNCORROBORATED: next record did not start at the "
                f"post-{kind} stack pointer")
        if self.end.return_pc != target:
            raise NativeRecordError("RETURN_PROOF_UNCORROBORATED: END target disagrees")
        # An abnormal END status is refused by the caller: either a mapped
        # policy abort is present, or the status is refused as unmapped.
        if record.rts != (record.opcode == 0x60):
            raise NativeRecordError(
                "RETURN_PROOF_UNCORROBORATED: RTS flag disagrees with the opcode")
        if record.rti and record.opcode != 0x40:
            raise NativeRecordError(
                "RETURN_PROOF_UNCORROBORATED: RTI flag disagrees with the opcode")
        self._check_irq_return(record, index)
        return record

    def _check_irq_return(self, record, index):
        """An observed interrupt entry must be the one this RTI returns from."""
        entries = [position for position, item in enumerate(self.records)
                   if item.irq is not None]
        if not entries:
            return
        if len(entries) != 1:
            raise NativeRecordError(
                "IRQ_UNCORROBORATED: expected exactly one interrupt entry")
        position = entries[0]
        irq = self.records[position].irq
        if not record.rti:
            raise NativeRecordError("IRQ_UNCORROBORATED: interrupt entry without an RTI")
        if position >= index:
            raise NativeRecordError("IRQ_UNCORROBORATED: interrupt entry after the return")
        handler = self.records[position + 1]
        if handler.pc != irq.pc_to or handler.sp_in != irq.sp:
            raise NativeRecordError(
                "IRQ_UNCORROBORATED: next record is not the vector handler entry")
        if record.sp_in != irq.sp:
            raise NativeRecordError(
                "IRQ_UNCORROBORATED: RTI did not start at the interrupt stack pointer")
        if record.rti_target != irq.pc:
            raise NativeRecordError(
                "IRQ_UNCORROBORATED: RTI target is not the interrupted PC")
        if record.sp != irq.sp_in:
            raise NativeRecordError(
                "IRQ_UNCORROBORATED: RTI did not restore the pre-interrupt stack")


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise NativeRecordError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _object(payload, keys, label, optional=None):
    """Strictly parse one JSON object with an exact key set.

    ``optional`` maps later-added keys to their default: they may be absent
    (older probe revisions) but no other key is ever accepted.
    """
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
    optional = optional or {}
    allowed = keys | set(optional)
    if not keys <= set(value) or not set(value) <= allowed:
        missing = sorted(keys - set(value))
        extra = sorted(set(value) - allowed)
        raise NativeRecordError(f"{label}: wrong key set (missing {missing}, extra {extra})")
    for key, default in optional.items():
        value.setdefault(key, default)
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


def _read_write(value, label, attribution=False):
    if (type(value) is not dict or not _WRITE_KEYS <= set(value)
            or not set(value) <= _WRITE_KEYS | set(_WRITE_OPTIONAL)):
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
    bank = value.get("bank")
    region = value.get("region")
    origin = value.get("origin")
    if bank is not None:
        _int(bank, f"{label} bank", 0, 0xFF)
    if region is not None:
        if type(region) is not str or region not in _REGIONS:
            raise NativeRecordError(f"{label}: unknown write region {region!r}")
    if origin is not None:
        if type(origin) is not str or origin not in _ORIGINS:
            raise NativeRecordError(f"{label}: unknown write origin {origin!r}")
    if (bank is None) != (region is None):
        raise NativeRecordError(f"{label}: bank and region must be given together")
    if kind == "memory":
        if addr is None or width is None or stored is None:
            raise NativeRecordError(f"{label}: a memory write needs addr, width and value")
    elif kind == "attempted":
        if addr is None or width is None or stored is not None:
            raise NativeRecordError(f"{label}: an attempted write needs addr, width and no value")
    elif kind == "vdc":
        if addr is None or width is None or stored is not None:
            raise NativeRecordError(f"{label}: a vdc write needs addr, width and no value")
    elif kind == "block":
        # A block transfer is refused by kind alone, so it stays attributable
        # even when the operand address or width is unknown.
        if stored is not None:
            raise NativeRecordError(f"{label}: a block write carries no value")
    else:
        if addr is not None or width is not None or stored is not None:
            raise NativeRecordError(f"{label}: an unattributed write must carry no address")
    if attribution:
        # The probe that advertises attribution must label every write and
        # resolve every addressable store to a physical bank and region.
        if origin is None:
            raise NativeRecordError(f"{label}: attribution requires an origin")
        if kind in ("memory", "attempted") and addr is not None and bank is None:
            raise NativeRecordError(f"{label}: attribution requires bank and region")
        if kind in ("vdc", "unattributed") and (bank is not None or region is not None):
            raise NativeRecordError(f"{label}: {kind} write cannot claim a bank")
    return WriteRecord(addr=addr, width=width, value=stored, kind=kind,
                       bank=bank, region=region, origin=origin)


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


def _read_irq(value, seq, record_sp_in, record_sp, record_p):
    if type(value) is not dict or set(value) != _IRQ_KEYS:
        raise NativeRecordError(f"REC {seq}: IRQ entry has the wrong key set")
    vector = value["vector"]
    if vector is not None:
        _int(vector, f"REC {seq} IRQ vector", 0, 0xFFFF)
    pc = _int(value["pc"], f"REC {seq} IRQ pc", 0, 0xFFFF)
    pc_to = _int(value["pc_to"], f"REC {seq} IRQ pc_to", 0, 0xFFFF)
    sp_in = _int(value["sp_in"], f"REC {seq} IRQ sp_in", 0, 0xFF)
    sp = _int(value["sp"], f"REC {seq} IRQ sp", 0, 0xFF)
    p_in = _int(value["p_in"], f"REC {seq} IRQ p_in", 0, 0xFF)
    p = _int(value["p"], f"REC {seq} IRQ p", 0, 0xFF)
    p_pushed = _int(value["p_pushed"], f"REC {seq} IRQ p_pushed", 0, 0xFF)
    if sp != ((sp_in - 3) & 0xFF):
        raise NativeRecordError(f"REC {seq}: IRQ entry did not push three bytes")
    if not p & 0x04:
        raise NativeRecordError(f"REC {seq}: IRQ entry did not set the IRQ mask")
    if sp_in != record_sp_in or sp != record_sp or p != record_p:
        raise NativeRecordError(
            f"REC {seq}: IRQ entry disagrees with the instruction record")
    return IrqRecord(vector=vector, pc=pc, pc_to=pc_to, sp_in=sp_in, sp=sp,
                     p_in=p_in, p=p, p_pushed=p_pushed)


def _read_record(value, index, max_instructions, attribution=False):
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
    rti = _bool(value["rti"], f"REC {seq} rti")
    rti_target = value["rti_target"]
    if rti_target is not None:
        _int(rti_target, f"REC {seq} rti_target", 0, 0xFFFF)
    p_popped = value["p_popped"]
    if p_popped is not None:
        _int(p_popped, f"REC {seq} p_popped", 0, 0xFF)
    if rts and rti:
        raise NativeRecordError(f"REC {seq}: record is both RTS and RTI")
    if rti:
        if rti_target is None or p_popped is None:
            raise NativeRecordError(f"REC {seq}: RTI record needs a target and popped P")
    elif rti_target is not None or p_popped is not None:
        raise NativeRecordError(f"REC {seq}: non-RTI record carries RTI fields")
    writes = value["writes"]
    if type(writes) is not list or len(writes) > MAX_WRITES_PER_RECORD:
        raise NativeRecordError(f"REC {seq}: writes must be a bounded list")
    opcode = _int(value["opcode"], f"REC {seq} opcode", 0, 0xFF)
    if rts != (opcode == 0x60):
        raise NativeRecordError(f"REC {seq}: rts flag disagrees with opcode {opcode:#04x}")
    if rti and opcode != 0x40:
        raise NativeRecordError(f"REC {seq}: rti flag disagrees with opcode {opcode:#04x}")
    sp_in = _int(value["sp_in"], f"REC {seq} sp_in", 0, 0xFF)
    sp = _int(value["sp"], f"REC {seq} sp", 0, 0xFF)
    p = _int(value["p"], f"REC {seq} p", 0, 0xFF)
    if rti and p != (p_popped & 0xEF):
        # SetP clears the B flag: the recorded P must be the popped value
        # with that one bit masked.
        raise NativeRecordError(f"REC {seq}: P is not the popped value")
    irq = value["irq"]
    if irq is not None:
        irq = _read_irq(irq, seq, sp_in, sp, p)
    mpr = _mpr(value["mpr"], f"REC {seq}")
    mpr_in = value["mpr_in"]
    if mpr_in is not None:
        mpr_in = _mpr(mpr_in, f"REC {seq} mpr_in")
    elif attribution:
        raise NativeRecordError(f"REC {seq}: attribution requires mpr_in")
    vdc_sentinel = value["vdc_sentinel"]
    if vdc_sentinel is not None:
        if opcode not in (0x03, 0x13, 0x23):
            raise NativeRecordError(
                f"REC {seq}: only an ST0/ST1/ST2 record carries a VDC sentinel")
        if type(vdc_sentinel) is not dict or set(vdc_sentinel) != {
                "register", "before", "after"}:
            raise NativeRecordError(f"REC {seq}: VDC sentinel has the wrong key set")
        vdc_sentinel = VdcSentinel(
            register=_int(vdc_sentinel["register"], f"REC {seq} sentinel register",
                          0, 0x1F),
            before=_int(vdc_sentinel["before"], f"REC {seq} sentinel before",
                        0, 0xFFFF),
            after=_int(vdc_sentinel["after"], f"REC {seq} sentinel after",
                       0, 0xFFFF),
        )
    return InstructionRecord(
        seq=seq,
        pc=_int(value["pc"], f"REC {seq} pc", 0, 0xFFFF),
        sp=sp,
        sp_in=sp_in,
        a=_int(value["a"], f"REC {seq} a", 0, 0xFF),
        x=_int(value["x"], f"REC {seq} x", 0, 0xFF),
        y=_int(value["y"], f"REC {seq} y", 0, 0xFF),
        p=p,
        mpr=mpr,
        cycles=_int(value["cycles"], f"REC {seq} cycles", 0, 0xFFFFFFFF),
        opcode=opcode,
        rts=rts,
        rts_target=target,
        mpr_changed=_bool(value["mpr_changed"], f"REC {seq} mpr_changed"),
        writes=tuple(_read_write(item, f"REC {seq} write", attribution)
                     for item in writes),
        rti=rti,
        rti_target=rti_target,
        p_popped=p_popped,
        irq=irq,
        mpr_in=mpr_in,
        vdc_sentinel=vdc_sentinel,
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


def _parse_stream(text, *, max_record_bytes=MAX_RECORD_BYTES,
                  requested_max_instructions=None, requested_allow=None):
    """Strictly parse one probe stream, without judging the END status.

    The probe's terminal statuses (``budget_exhausted``/``output_cap``) stay in
    the returned :class:`NativeRun`: :func:`parse_record_stream` refuses them
    for a completed run, while the launcher must first compare them with the
    child's documented exit code.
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
            value = _object(payload, _CAP_KEYS, "CAP", _CAP_OPTIONAL)
            if value["schema"] != NATIVE_SCHEMA:
                raise NativeRecordError("CAP: unsupported schema")
            capabilities = Capabilities(
                instruction_step=_bool(value["instruction_step"], "CAP instruction_step"),
                write_trace=_bool(value["write_trace"], "CAP write_trace"),
                return_proof=_bool(value["return_proof"], "CAP return_proof"),
                write_attribution=_bool(value["write_attribution"],
                                        "CAP write_attribution"),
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
            records.append(_read_record(
                _object(payload, _REC_KEYS, "REC", _REC_OPTIONAL),
                len(records) + 1, cap_max_instructions,
                attribution=capabilities.write_attribution))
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
    if end.hardware_page_reachable and not any(
            0xFF in record.mpr
            or (record.mpr_in is not None and 0xFF in record.mpr_in)
            for record in records):
        raise NativeRecordError("END claims a reachable hardware page no record shows")
    if end.reason in (REASON_VDC_WRITE_BLOCKED, REASON_VDC_WRITE_UNMEASURED,
                      REASON_VDC_SIDE_EFFECT):
        # The probe refuses ST0/ST1/ST2 before execution: exactly one zero-cycle
        # vdc record, as the last record, is the pre-block FACT. The sentinel
        # is the separate state-unchanged CONFIRMATION, and an absent sentinel
        # is never accepted as one.
        blocked = [record for record in records
                   if any(write.kind == "vdc" for write in record.writes)]
        if (len(blocked) != 1 or blocked[0] is not records[-1]
                or blocked[0].cycles != 0
                or blocked[0].opcode not in (0x03, 0x13, 0x23)):
            raise NativeRecordError(
                "END claims a pre-blocked VDC write the record stream does not show")
        sentinel = blocked[0].vdc_sentinel
        if end.reason == REASON_VDC_WRITE_BLOCKED:
            if sentinel is None or not sentinel.unchanged:
                raise NativeRecordError(
                    "END claims an unchanged VDC state without a sentinel confirmation")
        elif end.reason == REASON_VDC_WRITE_UNMEASURED:
            if sentinel is not None:
                raise NativeRecordError(
                    "END claims an unmeasured VDC sentinel but the record carries one")
        elif sentinel is None or sentinel.unchanged:
            raise NativeRecordError(
                "END claims a VDC side effect the sentinel does not show")
    if requested_allow is not None and (end.allow_start, end.allow_end) != requested_allow:
        raise NativeRecordError("END allowlist differs from the requested allowlist")
    return NativeRun(capabilities=capabilities, start=start, records=tuple(records), end=end,
                     requested_allow=requested_allow,
                     requested_max_instructions=requested_max_instructions,
                     requested_max_record_bytes=max_record_bytes)


def parse_record_stream(text, *, max_record_bytes=MAX_RECORD_BYTES,
                        requested_max_instructions=None, requested_allow=None):
    """Strictly parse one probe stream. Raises :class:`NativeRecordError` on any deviation.

    ``requested_max_instructions`` and ``requested_allow`` are the values the
    caller asked the probe to run with. When given, a ``CAP``/``END`` record that
    advertises a wider budget or allowlist is refused: the stream must describe
    the requested run, not a self-selected one. A stream whose END reports a
    terminal status is refused as well: it is not a completed run.
    """
    run = _parse_stream(
        text, max_record_bytes=max_record_bytes,
        requested_max_instructions=requested_max_instructions,
        requested_allow=requested_allow)
    if run.end.status == "budget_exhausted":
        raise NativeRecordError("probe exhausted the instruction budget before finishing")
    if run.end.status == "output_cap":
        raise NativeRecordError("probe hit the output cap before finishing")
    return run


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
        if mode not in ("run", "outside", "spin", "halt", "irq", "rti",
                        "vdc0", "vdc1", "vdc2", "vdc_unmeasured"):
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

    def _command(self, bios_path):
        return [
            str(self.probe), bios_path, str(self.cue), hex(SLOT_1E),
            str(self.budget), hex(self.allow[0]), hex(self.allow[1]),
            self.mode, str(self.max_record_bytes),
        ]

    def _open_verified_bios(self, expected_rom_sha256):
        """Verify the BIOS once and return a private descriptor of those bytes.

        The source is opened with ``O_NOFOLLOW`` and hashed from the descriptor.
        After the content passes the synthetic registry (and the permit digest,
        when given), the exact verified bytes are copied into an anonymous
        ``memfd`` and that private descriptor is what the child reads through
        ``/proc/self/fd/<fd>``. A rename, replacement or in-place rewrite of the
        source afterwards cannot change what executes.
        """
        if not hasattr(os, "memfd_create"):
            raise Refused(ABORT_ROM_UNAVAILABLE)
        flags = os.O_RDONLY
        flags |= getattr(os, "O_NOFOLLOW", 0)
        flags |= getattr(os, "O_CLOEXEC", 0)
        # O_NONBLOCK keeps a FIFO or device from blocking before fstat refuses.
        flags |= getattr(os, "O_NONBLOCK", 0)
        try:
            source = os.open(self.bios, flags)
        except OSError:
            raise Refused(ABORT_ROM_UNAVAILABLE) from None
        try:
            info = os.fstat(source)
            if not stat.S_ISREG(info.st_mode):
                raise Refused(ABORT_ROM_UNAVAILABLE)
            # One read: the bytes that are hashed are the bytes copied below.
            data = os.pread(source, info.st_size, 0)
            if len(data) != info.st_size:
                raise Refused(ABORT_ROM_UNAVAILABLE)
        finally:
            os.close(source)
        digest = hashlib.sha256(data).hexdigest()
        if digest not in SYNTHETIC_BIOS_SHA256:
            # Unregistered content is refused even when a permit names it.
            raise Refused(ABORT_INPUT_NOT_SYNTHETIC)
        if expected_rom_sha256 is not None and digest != expected_rom_sha256:
            raise Refused(ABORT_ROM_MISMATCH)
        try:
            private = os.memfd_create(
                "refobs-synthetic-bios", getattr(os, "MFD_CLOEXEC", 0))
        except OSError:
            raise Refused(ABORT_ROM_UNAVAILABLE) from None
        try:
            written = 0
            while written < len(data):
                written += os.write(private, data[written:])
            os.lseek(private, 0, os.SEEK_SET)
        except OSError:
            os.close(private)
            raise Refused(ABORT_ROM_UNAVAILABLE) from None
        except BaseException:
            os.close(private)
            raise
        return private

    def _wait_budget(self, deadline):
        """Seconds the child may still wait: ``min(timeout_s, remaining)``."""
        wait_s = self.timeout_s
        if deadline is not None:
            # Never wait past the approved time, even when timeout_s is larger.
            wait_s = min(wait_s, max(0.0, deadline - time.monotonic()))
        return wait_s

    def _run_owned(self, command, error_file, bios_fd, deadline):
        """Spawn, wait and finalize under one ownership boundary.

        The mask is read before it is changed and restored in a ``finally``
        entered at the block, so an asynchronous exception right after blocking
        cannot leave SIGALRM blocked. The process reference lives inside the
        same boundary: any exception after ``Popen`` enters the finalizer.

        The child arms its own kernel deadline from the absolute monotonic value
        passed in the environment, so the spawn path needs no ``preexec_fn``
        (and therefore no multithread-unsafe child hook).
        """
        if not exclusive_wait_ownership():
            # Without exclusive wait ownership the WNOWAIT PID reservation
            # that makes group signalling safe cannot be guaranteed: refuse
            # before the probe is spawned.
            raise NativeProbeError("probe wait ownership unavailable")
        previous = _sigalrm_mask()
        process = None
        failure = None
        cleanup_error = None
        restore_error = None
        try:
            if previous is not None:
                signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
            environment = {"PATH": os.environ.get("PATH", ""),
                           "LC_ALL": "C", "LANG": "C"}
            if deadline is not None:
                # Absolute CLOCK_MONOTONIC nanoseconds: valid across fork/exec
                # and independent of when the child is scheduled.
                environment[DEADLINE_ENV] = str(round(deadline * 1_000_000_000))
            try:
                try:
                    process = subprocess.Popen(
                        command,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=error_file,
                        start_new_session=True,
                        close_fds=True,
                        pass_fds=(bios_fd,),
                        env=environment,
                    )
                except OSError as error:
                    raise NativeProbeError("probe could not be launched") from error
                except subprocess.SubprocessError as error:
                    # A Popen-internal failure is a fixed probe refusal, never a
                    # raw traceback.
                    raise NativeProbeError("probe could not be launched") from error
                wait_s = self._wait_budget(deadline)
                if wait_s <= 0:
                    raise subprocess.TimeoutExpired(command, 0)
                # Observe the leader's exit without reaping it: the zombie
                # keeps PID/PGID reserved so the group can still be killed
                # safely when descendants outlive the leader.
                self._wait_for_exit(process, wait_s)
            except subprocess.TimeoutExpired:
                raise NativeProbeTimeout("probe timed out", reason="wait_budget") from None
            finally:
                if process is not None:
                    try:
                        cleanup_error = self._finalize_process(process)
                    except BaseException as error:
                        if isinstance(error, (HardStopTimeout, TimeoutError)):
                            # A deadline delivered when the mask was restored
                            # is not a cleanup failure; it keeps its precedence
                            # over an executor-derived exception.
                            restore_error = error
                        else:
                            cleanup_error = error
        except BaseException as error:
            failure = error
        finally:
            try:
                _restore_sigalrm(previous)
            except BaseException as error:
                restore_error = error
        # Precedence: a cleanup failure (unreaped child or surviving group) is
        # never hidden by a timeout, and a delivered deadline still wins over
        # an executor-derived exception.
        if cleanup_error is not None:
            raise NativeProbeError("probe cleanup failed") from cleanup_error
        if restore_error is not None:
            raise restore_error
        if failure is not None:
            raise failure
        error_file.seek(0)
        stderr = error_file.read(self.max_record_bytes + 1)
        return stderr, process.returncode

    @staticmethod
    def _wait_for_exit(process, wait_s):
        """Wait until the leader exits, keeping it unreaped (``WNOWAIT``).

        Returns when the leader is a zombie (or a stopped/exited state is
        observed), so its PID and process-group id stay reserved. Raises
        ``NativeProbeTimeout`` when the bounded wait expires.
        """
        if not hasattr(os, "waitid"):
            raise NativeProbeError("probe ownership probe unavailable")
        end = time.monotonic() + wait_s
        while True:
            try:
                info = os.waitid(
                    os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            except ChildProcessError as error:
                raise NativeProbeError("probe ownership lost") from error
            except InterruptedError:
                continue
            except OSError as error:
                raise NativeProbeError("probe ownership probe failed") from error
            if info is not None:
                return
            remaining = end - time.monotonic()
            if remaining <= 0:
                raise NativeProbeTimeout("probe timed out", reason="wait_budget")
            time.sleep(min(_POLL_SECONDS, remaining))

    def _finalize_process(self, process):
        """Stop and reap the child; return a cleanup error instead of raising it.

        A pending deadline delivered when the mask is restored is not a cleanup
        failure: it propagates unless a real cleanup error must be reported
        first.
        """
        previous = _sigalrm_mask()
        error = None
        try:
            if previous is not None:
                signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})
            try:
                self._stop_and_reap(process)
            except Exception as caught:
                error = caught
        finally:
            try:
                _restore_sigalrm(previous)
            except BaseException:
                if error is None:
                    raise
        return error

    def _stop_and_reap(self, process):
        """Kill the process group, reap the leader, then confirm the group is gone.

        Ownership is probed with ``waitid(WNOWAIT)`` first: while the leader is
        an unreaped zombie its PID/PGID stay reserved, so signalling the group
        is safe. An unowned or unreadable PID is never signalled. The
        single-reaper precondition is checked before the spawn
        (``exclusive_wait_ownership``), not merely documented: a competing
        SIGCHLD handler, auto-reap or non-daemon thread refuses there. The
        residual -- a daemon thread that reaps, or threads created outside
        Python -- is recorded for #1306.
        """
        if process.returncode is None:
            if not hasattr(os, "waitid"):
                raise NativeProbeError("probe ownership probe unavailable")
            try:
                os.waitid(
                    os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            except ChildProcessError as error:
                raise NativeProbeError("probe ownership lost") from error
            except OSError as error:
                raise NativeProbeError("probe ownership probe failed") from error
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                process.kill()
            except OSError:
                pass
            end = time.monotonic() + _REAP_SECONDS
            while process.returncode is None:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise NativeProbeError("probe could not be reaped")
                try:
                    process.wait(timeout=min(_POLL_SECONDS, remaining))
                except subprocess.TimeoutExpired:
                    continue
                except InterruptedError:
                    continue
                except OSError as error:
                    raise NativeProbeError("probe ownership lost") from error
        if not self._await_group_gone(process.pid):
            raise NativeProbeError("probe process group not reaped")

    @staticmethod
    def _await_group_gone(pgid):
        """Query (never signal) the group after the leader was reaped."""
        end = time.monotonic() + _GROUP_GONE_SECONDS
        while True:
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return True
            except OSError:
                return False
            if time.monotonic() >= end:
                return False
            time.sleep(_POLL_SECONDS)

    def _require_verified_input(self, descriptor, expected_rom_sha256):
        """Validate an already verified sealed descriptor without a path open.

        ``descriptor`` was opened and hashed by :mod:`refobs.provenance` and is
        owned by the caller: it is never closed here. Its bytes are re-checked
        against the synthetic registry and the permit digest, so a descriptor
        verified for a different input cannot be executed as this BIOS
        (``NATIVE_ROM_SHA256_MISMATCH``). Only the two registered sizes are
        read, so an arbitrary descriptor cannot force an unbounded read.
        """
        if type(descriptor) is not int or descriptor < 0:
            raise Refused(ABORT_ROM_UNAVAILABLE)
        try:
            info = os.fstat(descriptor)
        except OSError:
            raise Refused(ABORT_ROM_UNAVAILABLE) from None
        if not stat.S_ISREG(info.st_mode):
            raise Refused(ABORT_ROM_UNAVAILABLE)
        if info.st_size not in SYNTHETIC_BIOS_SIZES:
            # Only those sizes can be a registered synthetic fixture, so an
            # arbitrary descriptor is refused before any read.
            raise Refused(ABORT_INPUT_NOT_SYNTHETIC)
        try:
            data = os.pread(descriptor, info.st_size, 0)
        except OSError:
            raise Refused(ABORT_ROM_UNAVAILABLE) from None
        if len(data) != info.st_size:
            raise Refused(ABORT_ROM_UNAVAILABLE)
        digest = hashlib.sha256(data).hexdigest()
        if digest not in SYNTHETIC_BIOS_SHA256:
            raise Refused(ABORT_INPUT_NOT_SYNTHETIC)
        if expected_rom_sha256 is not None and digest != expected_rom_sha256:
            raise Refused(ABORT_ROM_MISMATCH)
        return descriptor

    def _launch(self, expected_rom_sha256=None, deadline=None,
                verified_input_fd=None):
        if deadline is not None and (type(deadline) not in (int, float)
                                     or not math.isfinite(deadline)):
            raise ValueError("deadline must be a finite monotonic timestamp")
        if deadline is not None and not hasattr(signal, "pthread_sigmask"):
            # Without masking, a deadline signal can land in the spawn window
            # where the child exists but is not yet owned: refuse that path.
            raise NativeProbeError("probe deadline unsupported")
        for path, label in ((self.probe, "probe"), (self.cue, "cue")):
            if not path.is_file():
                raise NativeProbeError(f"missing {label} input")
        bios_fd = None
        owns_bios_fd = False
        try:
            if verified_input_fd is None:
                bios_fd = self._open_verified_bios(expected_rom_sha256)
                owns_bios_fd = True
            else:
                # Consume the descriptor provenance verified; never re-open the
                # swappable path. The caller keeps ownership (no close below).
                bios_fd = self._require_verified_input(
                    verified_input_fd, expected_rom_sha256)
            bios_path = f"/proc/self/fd/{bios_fd}"
            if not os.path.exists(bios_path):
                # The fd-passing design is Linux/procfs-specific; refuse rather
                # than fall back to the swappable path.
                raise Refused(ABORT_ROM_UNAVAILABLE)
            if deadline is not None and deadline - time.monotonic() <= 0:
                # Never launch a probe after the approved deadline.
                raise NativeProbeTimeout("probe timed out", reason="deadline_expired")
            # stdout is discarded and stderr is a temporary file, so the child
            # can never fill a pipe the parent stopped reading (a grandchild
            # holding the write end after a killpg cannot block the teardown
            # either). Only a bounded prefix of the file is read back.
            with tempfile.TemporaryFile() as error_file:
                stderr, returncode = self._run_owned(
                    self._command(bios_path), error_file, bios_fd, deadline)
            if returncode == -signal.SIGALRM:
                # The child's own kernel deadline killed it: a timeout, never a
                # clean result.
                raise NativeProbeTimeout("probe timed out", reason="child_sigalrm")
            if deadline is not None and time.monotonic() > deadline:
                # A leader that exited after the approved time is still a
                # timeout, never a clean result.
                raise NativeProbeTimeout("probe timed out", reason="post_wait")
            if len(stderr) > self.max_record_bytes:
                raise NativeRecordError("probe output exceeds the record byte cap")
            try:
                text = stderr.decode("utf-8")
            except UnicodeDecodeError as error:
                raise NativeRecordError("probe output is not UTF-8") from error
            if returncode != 0:
                # The probe uses 6 (budget) and 7 (output cap) after writing a
                # final record. Such a stream is validated and its END status
                # must agree with the exit code; it is always refused, never
                # returned as a normal run -- an exit 6/7 with a NORMAL END is
                # a contradiction, not a clean observation.
                terminal = _EXIT_STATUS_REFUSAL.get(returncode)
                if terminal is not None and text:
                    expected, refusal = terminal
                    run = _parse_stream(
                        text, max_record_bytes=self.max_record_bytes,
                        requested_max_instructions=self.budget,
                        requested_allow=self.allow)
                    if run.end.status != expected:
                        raise NativeRecordError(
                            f"probe exit status {returncode} ({expected}) "
                            f"contradicts END status {run.end.status!r}")
                    raise NativeRecordError(refusal)
                raise NativeProbeError(f"probe exited with status {returncode}")
            return text
        finally:
            if bios_fd is not None and owns_bios_fd:
                os.close(bios_fd)

    def run(self, *, expected_rom_sha256=None, deadline=None,
            verified_input_fd=None):
        """Run the probe once and return the strictly parsed stream.

        ``expected_rom_sha256`` is the permit's ROM digest when called from the
        safety boundary. The BIOS content is checked against the synthetic
        registry first, so a permit that names a non-synthetic image cannot
        make it executable. ``deadline`` is an absolute ``time.monotonic()``
        timestamp: the child wait is clamped to the remaining time and the
        process group is killed and reaped when it expires.

        ``verified_input_fd`` is an already verified, sealed descriptor of the
        launch input (for example the memfd yielded by
        :func:`refobs.provenance.verify_launch`). When given, the BIOS path is
        not opened at all: the descriptor is validated (synthetic registry and
        permit digest) and passed to the child through
        ``/proc/self/fd/<fd>``. The descriptor stays owned by the caller.
        """
        return parse_record_stream(
            self._launch(expected_rom_sha256, deadline,
                         verified_input_fd=verified_input_fd),
            max_record_bytes=self.max_record_bytes,
            requested_max_instructions=self.budget,
            requested_allow=self.allow,
        )

    def observe(self, entry, *, expected_rom_sha256=None, deadline=None,
                verified_input_fd=None):
        """Map one bounded run to a :class:`~refobs.contract.Observation`."""
        return self.run(expected_rom_sha256=expected_rom_sha256,
                        deadline=deadline,
                        verified_input_fd=verified_input_fd).to_observation(entry)


def _check_native_entry(state):
    """Refuse an entry that maps a page the native path cannot isolate.

    The probe only ever writes work RAM (MPR1 = $F8) and rejects any MPR change,
    so a BRAM bank ($F7) or the hardware page ($FF) in the entry mapping would
    be reachable before the first record. BRAM has no disposable image wired to
    this path and the hardware page is never allowed.
    """
    if any(value == HARDWARE_MPR for value in state.mpr):
        raise Refused(ABORT_HARDWARE_PAGE)
    if any(value == BRAM_MPR for value in state.mpr):
        raise Refused(ABORT_BRAM_UNGUARDED)


def _native_entry_view(state):
    """Project a 16-bit effective stack EntryState onto the probe's 8-bit S.

    ``preflight`` requires ``EntryState.sp`` in the page-1 window with the
    effective 16-bit address, while the probe's ``START``/``REC`` records carry
    the HuC6280 S register. Only the low 256 bytes of that window are reachable
    through S, so anything else is refused instead of being guessed.
    """
    if not STACK_BASE <= state.sp <= STACK_TOP:
        raise Refused("SP_OUT_OF_WINDOW")
    if (state.sp != STACK_TOP
            or (state.a, state.x, state.y, state.p) != (0, 0, 0, SUPPORTED_ENTRY_P)
            or tuple(state.mpr) != SUPPORTED_MPR):
        # The probe pins this entry; anything else would surface as a generic
        # record error instead of a fixed refusal, so it is refused up front.
        raise Refused(ABORT_ENTRY_UNSUPPORTED)
    return EntryState(
        slot=state.slot,
        entry=state.entry,
        a=state.a,
        x=state.x,
        y=state.y,
        p=state.p,
        sp=state.sp - STACK_BASE,
        mpr=tuple(state.mpr),
    )


def _normalize_observation(observation, state):
    """Publish the boundary's 16-bit stack view, keeping the record's values."""
    exit_state = observation.exit
    if exit_state is not None:
        exit_state = EntryState(
            slot=exit_state.slot,
            entry=exit_state.entry,
            a=exit_state.a,
            x=exit_state.x,
            y=exit_state.y,
            p=exit_state.p,
            sp=STACK_BASE + exit_state.sp,
            mpr=tuple(exit_state.mpr),
        )
    return Observation(
        entry=state,
        exit=exit_state,
        instructions=observation.instructions,
        mmio_writes=observation.mmio_writes,
        ram_delta=observation.ram_delta,
        bram_delta=observation.bram_delta,
        returned=observation.returned,
        return_proven=observation.return_proven,
        abort=observation.abort,
        return_kind=observation.return_kind,
    )


def require_native_executor_identity(executor):
    """Require the stable native identity token, with fixed refusals.

    The identity is asserted by the executor (like ``environment_id``), not
    attested by the host. When #1307 is integrated, its ``verify_for`` can bind
    the token to a signed Owner approval; this branch asserts the token only
    and does not claim that binding.
    """
    identity = executor_identity(executor)
    if identity is None:
        raise Refused("EXECUTOR_IDENTITY_MISSING")
    if identity != NATIVE_EXECUTOR_ID:
        raise Refused("EXECUTOR_IDENTITY_MISMATCH")
    return identity


class NativeObservationExecutor:
    """Explicitly marked native executor for the permit/envelope path.

    Classification and identity are separate, explicit contracts:

    - ``_refobs_executor_kind`` is the package-private ``NATIVE_EXECUTOR``
      sentinel (never a guessable string); an executor without it is
      ``EXECUTOR_UNMARKED``.
    - ``_refobs_executor_id`` is the stable, strictly shaped token
      ``native-probe:geargrafx`` read by ``executors.executor_identity``. A
      missing or malformed token is ``EXECUTOR_IDENTITY_MISSING`` and a
      different valid token is ``EXECUTOR_IDENTITY_MISMATCH``.

    The identity is *asserted* by this class, not attested environment
    integrity. It is not genuine System Card execution -- the probe runs a
    synthetic guest on the pinned core -- and it never releases the JSR gate.

    ``__call__`` has the envelope executor shape ``(machine, charge, state,
    limits)``. ``machine`` must be ``None``: the native child has its own
    memory surface and records every write, and the parent re-checks those
    records against the permit and policy afterwards.
    """

    _refobs_executor_kind = NATIVE_EXECUTOR
    _refobs_executor_id = NATIVE_EXECUTOR_ID
    #: The envelope may hand a sealed provenance descriptor to this executor.
    #: It is forwarded to the probe launch unchanged and stays caller-owned.
    accepts_verified_input = True

    def __init__(self, probe):
        if not isinstance(probe, NativeProbeExecutor):
            raise ValueError("probe must be a NativeProbeExecutor")
        self._probe = probe

    @property
    def probe(self):
        return self._probe

    def __call__(self, machine, charge, state, limits, permit=None, deadline=None,
                 verified_input_fd=None):
        if machine is not None:
            raise Refused(ABORT_MACHINE_UNEXPECTED)
        if not isinstance(state, EntryState):
            raise Refused("ENTRY_STATE_MALFORMED")
        if not isinstance(limits, Limits):
            raise Refused("PERMIT_LIMITS_INVALID")
        if not callable(charge):
            raise Refused("BUDGET_HOOK_MISSING")
        if not isinstance(permit, Permit):
            raise Refused("PERMIT_MALFORMED")
        require_native_executor_identity(self)
        _check_native_entry(state)
        budget = limits.max_instructions
        if type(budget) is not int or not 4 <= budget <= MAX_INSTRUCTIONS:
            raise Refused(ABORT_BUDGET_INVALID)
        if self._probe.budget != budget:
            # The child budget is the only enforcement that can refuse *before*
            # the next instruction runs, so it must be exactly the permit's.
            raise Refused(ABORT_BUDGET_MISMATCH)
        entry_view = _native_entry_view(state)
        # The BIOS is opened and verified once inside the probe launch: its
        # content must be a registered synthetic fixture *and* match the
        # permit's ROM digest, and the child reads the verified descriptor. A
        # descriptor handed in by the envelope is used instead of opening the
        # path again, so the bytes provenance verified are the bytes executed.
        run = self._probe.run(expected_rom_sha256=permit.rom_sha256,
                              deadline=deadline,
                              verified_input_fd=verified_input_fd)
        run.charge(charge)
        return _normalize_observation(run.to_observation(entry_view), state)


def recheck_native_observation(observation, *, permit, policy, charged_total):
    """Parent-side re-check of the child's record against permit and policy.

    Nothing the record says is trusted on its own: entry/exit identity, the
    instruction count against the charged budget and the permit limit, every
    MMIO write against the parent's own allowlist, the BRAM condition and the
    return-claim consistency are all re-derived here.
    """
    if not isinstance(observation, Observation):
        raise Refused("OBSERVATION_MALFORMED")
    if not isinstance(permit, Permit):
        raise Refused("PERMIT_MALFORMED")
    if not isinstance(observation.entry, EntryState):
        raise Refused("OBSERVATION_MALFORMED")
    if observation.entry.slot != permit.slot or observation.entry.entry != permit.entry:
        raise Refused("OBSERVATION_ENTRY_MISMATCH")
    if observation.exit is not None:
        if not isinstance(observation.exit, EntryState):
            raise Refused("OBSERVATION_MALFORMED")
        if (observation.exit.slot != permit.slot
                or observation.exit.entry != permit.entry):
            raise Refused("OBSERVATION_EXIT_MISMATCH")
        if not observation.exit.p & 0x04:  # preflight.IRQ_MASK_BIT
            raise Refused("IRQ_UNMASKED_AFTER_RUN")
    if type(observation.instructions) is not int or observation.instructions < 0:
        raise Refused("OBSERVATION_MALFORMED")
    if type(charged_total) is not int or observation.instructions != charged_total:
        raise Refused("INSTRUCTION_CHARGE_MISMATCH")
    if observation.instructions > permit.limits.max_instructions:
        raise Refused("INSTRUCTION_LIMIT_EXCEEDED")
    try:
        mmio_writes = tuple(observation.mmio_writes)
    except Exception:
        raise Refused("OBSERVATION_MALFORMED") from None
    for item in mmio_writes:
        if (not isinstance(item, tuple) or len(item) != 2
                or type(item[0]) is not int or type(item[1]) is not int):
            raise Refused("OBSERVATION_MALFORMED")
        try:
            policy.check_mmio_write(item[0], item[1])
        except Refused:
            raise
        except Exception:
            raise Refused("OBSERVATION_MALFORMED") from None
    try:
        bram_bytes = len(observation.bram_delta)
    except Exception:
        raise Refused("OBSERVATION_MALFORMED") from None
    if bram_bytes:
        # No disposable BRAM image is handed to the native path: a write that
        # reached BRAM is refused instead of being reported as an observation.
        raise Refused(ABORT_BRAM_UNGUARDED)
    if permit.save_data_protected is not True:
        raise Refused("BRAM_SAVE_DATA_UNPROTECTED")
    if observation.return_proven and not observation.returned:
        raise Refused("RETURN_PROVEN_WITHOUT_RETURN")
    if observation.return_proven and observation.exit is None:
        raise Refused("RETURN_PROVEN_WITHOUT_EXIT")
    if observation.returned and observation.exit is None:
        raise Refused("RETURN_WITHOUT_EXIT")
