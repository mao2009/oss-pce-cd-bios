# Reference-observation safety runtime (Lane D, Issues #173/#1016)

This is the safety runtime around `tools/refobs/contract.py`. It is bookkeeping
and fail-closed control code, not ABI evidence. No path here makes an API
`DEV_CALLABLE`, marks a gate `ALLOWED`, or makes anything release-eligible.
`spec/api_contracts.json` stays the claim authority, and the genuine-ABI count
stays 0/81.

## Modules

- `permit.py` -- one-shot permits bound to slot, entry, run id, ROM sha256,
  disposable-BRAM sha256, execution-environment id, limits and expiry.
  `issue()` validates every binding and `consume()` marks a permit used exactly
  once. A permit has no `ALLOWED` state. The ledger pins one expected
  environment id; when it is unconfigured every issue and consume refuses
  (`PERMIT_ENVIRONMENT_UNPINNED`), and a permit diverted to another environment
  is refused on consume even if the caller passes no environment id.
- `preflight.py` -- requires MPR1 = `$F8`, SP in the work-RAM stack window
  (`$2000-$3FFF`) above `$2100`, the IRQ mask bit set, and entry state matching
  the permit's slot/entry. `EntryState.sp` is the effective 16-bit stack address
  normalized by the host.
- `mmio.py` -- `check_mmio_write()` runs before any write is performed or
  recorded. The allowlist is empty by default; `$1802`, `$1804`, `$1402`,
  `$1403` are always refused (same set as `tools/block_device_predeny.py`,
  Issue #737; monitoring limits in `docs/173-safety-monitor-limits.md`).
- `isolation.py` -- the observation uses a disposable copy, never the original
  save path. The copy and original sha256 are checked before and after the run.
  The copy is pinned by one `O_NOFOLLOW` descriptor opened at `begin()`: the
  pre-run digest and bytes, the post-run digest and the changed-region diff all
  come from that inode, and the path is identity-checked against it. A rename,
  symlink swap or replacement is refused (`BRAM_IMAGE_REPLACED`) instead of
  verifying a different file. A change fails closed (`aborted`) and reports
  only changed-region lengths. The swap window inside an executor's own
  `open()` of the path remains a documented host-model limit.
- `budget.py` -- monotonic-clock call, instruction and wall-clock caps.
  `charge()` refuses on overflow.
- `executors.py` -- the one executor-marker classification used by the runner,
  the envelope and the process-isolation path. Only the exact package-private
  sentinel counts as `SYNTHETIC` or `GENUINE`; a missing marker, a spoofed
  string, a foreign sentinel or a raising attribute is `UNKNOWN` and refused
  with `EXECUTOR_UNMARKED`. It also reads the executor's declared identity
  token (`_refobs_executor_id`), the value an Owner approval can bind.
- `nonce_store.py` -- the durable, atomic replay guard for Owner approvals
  (Issue #1305). SQLite with `synchronous=FULL` and one `BEGIN IMMEDIATE`
  transaction per attempt; `(namespace, nonce)` is the primary key, so exactly
  one concurrent process wins and one approval source cannot consume another's
  nonce. A row is pruned only after its approval's `not_after` (plus an
  optional retention grace). Unconfigured, corrupt, read-only, busy or
  unavailable storage raises a fixed refusal, never a path or nonce.
- `runner.py` -- orders authorize, one-time consume, entry preflight, executor,
  post-checks, finish and sanitize. The post-run BRAM report is validated once
  inside the exception boundary: a malformed report is `BRAM_CHECK_MALFORMED`,
  a raising call or attribute access is `BRAM_CHECK_EXCEPTION`, and neither
  overwrites an abort the executor already produced. `returned` is a RETURN correlation;
  `return_proven` is only ever the executor's identification of an executed
  RTS (or equivalent), never inferred from correlation.
- `sanitize.py` -- fixed report keys and counts only: no paths, hashes, raw
  memory bytes, register values or media identity.
- `process_isolation.py` -- runs one executor callable in a child that leads its
  own session and process group, keeps the deadline in the parent, `SIGKILL`s
  the group on expiry, reaps it and confirms it is gone (`killpg(pgid, 0)` ->
  `ESRCH`), and treats the child result as untrusted JSON validated field by
  field. The child is handed the working image exposed by the BRAM isolation
  guard (`BramIsolation.working_path`), never an independent caller path: a
  mismatched path, a path without a guard, or a guard without a working path is
  refused before any fork. A result observed after the parent's deadline (EOF or
  waitpid) is rejected, not accepted as timely. The leader is never reaped
  before its group is stopped: `waitid(WNOWAIT)` observes the exit while the
  zombie keeps the PID -- and therefore the group id -- reserved, then
  `SIGKILL` goes to the group, then the leader is reaped and the group is only
  queried. A reused PID can therefore never be signalled; a group that
  survives the bounded wait is a fixed abort. A failing close of the parent's
  pipe write end stops and reaps the child and never yields an accepted
  result. The child closes inherited descriptors by `/proc/self/fd`
  enumeration; when that is unavailable (or a close fails), it refuses with
  `PROCESS_FD_SWEEP_UNAVAILABLE` instead of running with an unknown inherited
  set. Before the executor is forked, exclusive wait ownership is verified: a
  `SIGCHLD` disposition that could auto-reap, or a probe child reaped behind
  the parent's back (`SA_NOCLDWAIT`), refuses. The probe is held to the same
  ownership rule it verifies: on a timeout it sends no signal to the numeric
  PID (which may already be reused), only a bounded non-blocking reap, and
  the run refuses. Ownership answers are three
  valued per PID (`done`/`running`/`lost`/`unknown`): `ECHILD` and unreadable
  probes never lead to a signal, not even `SIGSTOP`, and only a `done` leader
  counts as frozen. A stop timeout is distinct from an ownership failure: it
  may still signal because the PID is reserved (the child is unreaped and was
  proven ours), but it is never reported as confirmed cleanup. The parent must
  not carry another non-daemon thread. Daemon threads are accepted as
  background I/O on the assumption that they never wait for children; a
  daemon reaper, like threads created outside Python, cannot be detected and
  is an explicit integration-time obligation. It
  re-checks the pinned BRAM identity immediately before calling
  the executor. Untrusted guard access becomes a fixed abort before any fork.
  No in-process fallback: unsupported platforms/threads refuse.
  The path classifies the executor marker exactly like the runner. With
  `policy` and `permit`, the child additionally enforces entry preflight, the
  `MediatedMachine` MMIO pre-block and the `InstructionMeter` under the budget;
  the parent then validates the record: the entry equals the submitted state
  and the permit's slot/entry, every reported MMIO write is re-checked against
  the parent's allowlist, the reported instruction count is within the limit
  and equal to the child's meter count, unknown child codes collapse to
  `ABORT`, and no return claim survives an abort. A timeout, a swallowed
  exception, an abnormal child exit or a malformed/partial record is never a
  success.
  Limitations: `fork` is an interface boundary, not a secrecy boundary; a
  hostile child that deliberately escapes (`ptrace`, grandchild `setsid`) is
  outside the threat model; `PR_SET_PDEATHSIG` is Linux-only; the parent must
  be single-threaded for a fully safe `fork`.

## Limits and current state

`spec/reference_observation_permits.json` is a ledger, not a permission. It
records slots `$02`, `$1D` and `$4A` as `BLOCKED`, `NOT_ISSUED`,
`release_eligible: false`, with zero issued permits and zero JSRs. The default
project state has no approved executor, so the runtime refuses rather than
executes. Tests use fake executors and synthetic data only; a test double is
never ABI evidence.

Default ceilings: one call, 1,000,000 instructions, 300 seconds per permit.

## Execution envelope (host model)

`envelope.py` composes the primitives above into one host-model execution
path: approval authority -> authorize from the binding -> permit/binding/BRAM
isolation cross-check -> one-time consume -> entry preflight -> isolation
begin -> `MediatedMachine` plus in-flight `InstructionMeter` under a hard
deadline -> post-run cross-checks (permit identity, recorded MMIO writes,
instruction charge and count, exit IRQ mask) -> isolation re-check -> sanitized
report. A refusal, exception or timeout becomes a fixed abort code, and return
claims never survive an abort. The envelope applies the same return
classification as `runner.ReferenceRunner`: a `return_proven` claim without a
RETURN or without an exit record, and a RETURN without an exit record, each
become their fixed abort and clear both return flags. `EnvelopeOutcome.abort`
is always the sanitized abort of `EnvelopeOutcome.report`.

The default authority is `UnconfiguredAuthority`, which refuses with
`TRUSTED_APPROVAL_UNAVAILABLE` before any permit exists; an approval object
alone never authorizes a run.

The hard deadline raises `HardStopTimeout`, a
`BaseException` deliberately not derived from `Exception`, so a callee's
`except Exception` cannot swallow it; the timer is re-armed briefly before
raising, and an expired deadline forces `EXECUTOR_TIMEOUT` even if the callee
swallows the first exception and returns a normal observation. The deadline
covers the executor block only: `HardDeadline.elapsed` is frozen when the block
ends, so the post-run BRAM verification is never reported as an executor
timeout. A `verify_after` result that is not an object with real boolean
integrity flags is aborted (`BRAM_CHECK_MALFORMED`; an exception during
attribute access is `BRAM_CHECK_EXCEPTION`), never an escaping
`AttributeError`.

`ProcessIsolation` can be supplied to the envelope. It then owns the
parent-side deadline and the BRAM begin/verify pair, and the child enforces the
same preflight, MMIO pre-block and instruction meter. The meter, not the
executor's self-report, is the instruction authority for the lines it observes:
clearing tracing through the current `sys.settrace` attribute (even if restored)
is `INSTRUCTION_TRACE_LOST`, an unrestored clear is caught by the missing return
event, a count above the meter is `INSTRUCTION_COUNT_MISMATCH`, and the
published count is the meter's. A `sys.settrace` reference saved before the run
can still hide lines; the meter cannot detect that (documented limitation), so
the process boundary with its parent-owned deadline is the real defense and the
meter is defense-in-depth inside it.

The envelope is a host-model harness. It refuses an executor marked as
`runner.GENUINE_EXECUTOR` with `GENUINE_EXECUTION_DISABLED` before calling it,
and refuses an unmarked (or spoofed) executor with `EXECUTOR_UNMARKED`; the
synthetic callables used by the envelope tests carry the explicit synthetic
marker. The envelope
does not enable genuine execution: `runner.ReferenceRunner` still refuses with
`GENUINE_EXECUTION_DISABLED` pending Issue #173's enablement conditions and
Owner approval. Tests use synthetic executors and a test-double authority; a
test double is never ABI evidence.

## Owner approval authority (Issue #1297)

`approval.py` implements an offline, Ed25519-signed Owner approval source.
`ApprovalRecord` strictly validates its schema, ids, environment token,
key fingerprint, executor identity, slot, entry, run id, ROM and
disposable-BRAM digests, limits, save-data claim, validity window and nonce.
`signing_bytes()` is canonical and domain-separated: a fixed domain prefix plus
sorted, typed JSON, with seconds encoded as integer milliseconds so no float
formatting is ever signed.

`OwnerKeyRegistry` is a strict loader for a reviewed JSON registry. The
production file `tools/refobs/trust/owner_keys.json` has an empty key list, so
no Owner key is configured and `SignedApprovalAuthority` refuses every approval
with `APPROVAL_REGISTRY_UNCONFIGURED`. Tests generate an ephemeral Ed25519
keypair at runtime and build their registry in a temporary directory; no
private key material is stored in the repository, and a test key is never the
production registry. `cryptography` and PyYAML are the host dependencies, pinned in
`requirements-host.txt` and installed by the CI jobs that run the host suite.

Every verification failure is a fixed `Refused` code, never a traceback or
detail: unconfigured registry, unknown/revoked/expired/not-yet-valid key, bad
signature, modified record, expired record, fingerprint mismatch, and
record/binding mismatch (slot, entry, run id, ROM, BRAM image, environment),
limits mismatch and a false save-data claim. A valid signature proves only that
one registered key signed that record; it is not attested-environment
integrity, and the environment id stays an opaque token claimed by the binding.

Replay protection requires an explicit `NonceStore` whose `consume()` marks a
nonce durably and atomically before returning true for its first use. It also
receives the approval's `not_after` and the `now` the authority already used,
so the authority and the store share one clock source and a store can keep the
nonce at least as long as the approval can be valid. The authority consumes the
nonce only after every other check passes, and refuses with
`APPROVAL_NONCE_STORE_UNAVAILABLE` when no store is configured: the production
default cannot accept a replayed approval. `nonce_store.NonceStore` is the
persistent implementation; an in-memory store is a test double only.

The persistent store's retention guarantee is deliberately narrow: a later
attempt for the same nonce can never revive **its own** row (the row is selected
before pruning and its expiry may only grow), but once a row is pruned there is
no tombstone. The durable per-namespace clock high-water mark closes that gap
for the same signed record: an approval whose `not_after` is not after the
highest clock value ever observed is refused even when the supplied clock
rolled back, and a row can only be pruned at a time at or after its
`not_after`. The mark accepts a bounded skew (`clock_skew_seconds`) so
concurrent callers that capture `now` in a different order than they commit
are not refused; a larger step back is `NONCE_STORE_CLOCK_ROLLBACK`. This
holds for every retention and skew setting (including `retention=0` and
`skew=0`). What remains outside the store is the Owner-side invariant that a
nonce is signed for at most one approval, plus storage integrity: **deleting or
rolling back the database file, or restoring an older backup, can resurrect a
pruned nonce**. Those are production-enablement prerequisites (durable,
non-rollback storage), not properties this module can enforce. Pruning and the
clock mark are per namespace. Fixed store refusals (`NONCE_STORE_BUSY`,
`NONCE_STORE_CLOCK_ROLLBACK`) are re-raised unchanged by the authority and are
allowlisted for the sanitized report instead of collapsing to
`APPROVAL_NONCE_STORE_ERROR`.

### Structural binding to the run (Issue #1305)

`SignedApprovalAuthority.verify(binding)` still implements the
`ApprovalAuthority` protocol using the limits/save-data values pinned at
construction. It requires `expected_executor_id` to be pinned: without one it
refuses with `APPROVAL_EXECUTOR_UNBOUND` rather than skipping the executor
binding. It is no longer the strongest entry point: `verify_for(binding,
*, limits, save_data_protected, executor_id)` takes the **actual** run values
and compares them with the signed record before consuming the nonce. The
execution envelope calls `verify_for` whenever the authority provides it, and
falls back to `verify` for other authorities. The limits passed to the
envelope's authorize/consume/deadline are the same object checked against the
record, so a widened run cannot spend the approval.

The envelope derives `save_data_protected` from the configured BRAM isolation
guard (disposable copy at a different path, pinned original digest), not from a
constructor-pinned expectation or from the approval itself. `executor_id` is
the executor's declared identity token: an opaque, strictly shaped string such
as `host-model:synthetic` or `native-probe:geargrafx`, asserted by the executor
(like the environment id, not attested). It distinguishes an executor
implementation and its execution class, so an approval signed for one
executor cannot be used with another. A missing identity is
`EXECUTOR_IDENTITY_MISSING`; a record/run mismatch is
`APPROVAL_EXECUTOR_MISMATCH`.

Failure contract: an approval authorizes at most one attempt. Once the
authority has consumed the nonce, a later refusal (permit, binding, preflight,
executor) does not refund it. Retrying the same approval is refused as
`APPROVAL_REPLAYED`; that is deliberate, so a failed attempt can never be
retried until it succeeds. A nonce is therefore never consumed by a run whose
signed values did not match.

The pinned host dependencies (`cryptography`, `cffi`, `pycparser`, `PyYAML`)
are hash-locked in `requirements-host.txt`; `docs/host-dependencies-audit.md`
records provenance and the upgrade policy.

## Native-core record stream (`native_executor.py`)

`tools/refobs/native_executor.py` is a record-stream adapter, not a genuine
executor. It launches the guarded C++ probe
`tests/integration/native_executor_probe.cpp` as an isolated child process
(own session, no shell, bounded timeout, bounded output), strictly parses its
bounded per-instruction stream and maps it to
`refobs.contract.Observation`. It carries no genuine-executor marker, is never
handed to `refobs.runner`, and does not change
`GENUINE_EXECUTION_DISABLED`.

The probe emits `CAP`, `START`, `REC` and `END` records on stderr (the core logs
to stdout). Each `REC` carries the instruction sequence number, PC, SP before
and after, A/X/Y/P, the MPR snapshot, a cycle delta, the executed opcode, an
explicit RTS flag with its stack-derived target, and every attributed write
(address, width, new value, kind). The probe enforces an instruction budget and
a hard record-byte cap; the adapter re-checks both. A stream whose `CAP`
advertises a different instruction budget or byte cap than the executor
requested, or whose `END` advertises a different allowlist, is refused: the
probe cannot widen its own mandate.

The adapter never assumes a capability: `instruction_step`, `write_trace` and
`return_proof` are read from `CAP`, and a run that does not advertise all three
is refused. `returned` stays a correlation; `return_proven` is accepted only
when the stream corroborates an executed RTS: exactly one RTS record, an RTS
that popped two bytes, a following record at the stack-derived target with the
post-RTS stack pointer, and an `END` record agreeing on that target. A
self-claimed return without those records is refused. Writes are attributed by
diffing the eight mapped physical banks before and after each instruction (a
`Memory::Write` is byte-wide, so width is 1); a write signalled by the
CPU-address breakpoint with no changed byte is recorded as `attempted` (the
disassembled operand address) or `unattributed`. An attempted write is always
refused: outside the allowlist it is `WRITE_OUTSIDE_ALLOWLIST`, and inside it
is `WRITE_UNATTRIBUTED` because the actual written byte was not corroborated.
`ST0/ST1/ST2` are recorded as `vdc`, and block transfers
(`TII/TIN/TDD/TIA/TAI`) as `block`; both are refused.

### Remaining gap to a fully genuine executor

This is not a genuine executor and the gate stays BLOCKED. The exact gaps are:

1. **No individual write identity.** The byte diff proves which bytes changed,
   not how many `Memory::Write` calls produced them. An idempotent write (same
   value) leaves no diff and becomes `attempted`/`unattributed`, which is
   refused rather than accepted.
2. **No pre-side-effect interception.** `ST0/ST1/ST2` reach the VDC through
   `WriteFromCPU()` and `$1802/$1804/$1402/$1403` complete their device write
   before the instruction boundary. The probe detects and refuses these paths;
   it cannot prevent them. `docs/173-safety-monitor-limits.md` records the same
   in-core limit.
3. **No hardware-page tracing.** Any MPR holding `$FF` is a refusal, so writes
   through the memory-mapped I/O page are not observed, only excluded.
4. **No bus-cycle or VDC-side-effect attribution.** The before/after diff
   covers only the eight CPU-mapped banks. VDC/VRAM effects of `ST0/ST1/ST2`
   and block transfers are outside it; those opcodes are recorded as
   `vdc`/`block` and refused, not measured. Even for ordinary stores the diff
   does not attribute effects to individual bus cycles.
5. **No interrupt-return proof.** Only RTS is proven; RTI and IRQ/NMI entry are
   not. A dynamic MPR change rejects the run.
6. **No envelope integration.** The adapter has no permit, approval, BRAM
   isolation or runner wiring, and produces an `Observation` only for an
   explicitly supplied `EntryState`. Connecting it to the safety envelope is a
   separate decision that must not by itself enable execution.
7. **Licensing.** The probe links the pinned GPL-3.0 core. GPL compliance for
   linking, local execution and CI execution is unverified, as recorded in
   `docs/173-safety-monitor-limits.md`.
