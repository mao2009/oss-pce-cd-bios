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
  sentinel counts as `SYNTHETIC`, `GENUINE` or `NATIVE`; a missing marker, a
  spoofed string, a foreign sentinel or a raising attribute is `UNKNOWN` and
  refused with `EXECUTOR_UNMARKED`. `NATIVE` marks the record-stream executor
  only: it is never genuine System Card execution and never releases the gate.
  It also reads the executor's declared identity token
  (`_refobs_executor_id`), the value an Owner approval can bind.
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
- `local_observation.py` -- local-only, unauthenticated authorization path
  (Round 38). A structured `LocalObservationRecord` pins the HEAD sha, the API
  slot/entry, environment id, Limits, ROM sha256 and disposable-BRAM sha256.
  `LocalObservationAuthority` is a distinct type from the signed Owner path
  (no signature, nonce store, key material or trust anchor) and is one-shot and
  expiring; it implements the structural `verify_for` entry point the envelope
  prefers. One-shot is per authority instance plus per `PermitLedger`, with no
  durable cross-process nonce. `LocalObservationEnvelope` reuses the base
  envelope unchanged and labels its outcome `LOCAL_UNAUTHENTICATED`; the label
  is not added to the sanitized report. This path never unseals the permanent
  JSR gate or the release gate.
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
and after, A/X/Y/P, the MPR snapshot before (`mpr_in`) and after (`mpr`) the
instruction, a cycle delta, the executed opcode, an explicit RTS flag with its
stack-derived target, and every attributed write (address, width, new value,
kind, physical bank, bank region, origin). The probe enforces an instruction
budget and a hard record-byte cap; the adapter re-checks both. A stream whose
`CAP` advertises a different instruction budget or byte cap than the executor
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
`ST0/ST1/ST2` are refused before execution and recorded as `vdc`, and block
transfers (`TII/TIN/TDD/TIA/TAI`) as `block`; both are refused.

**Write attribution (Issue #1306).** A probe that advertises the
`write_attribution` capability must label every write and resolve every
addressable store; an older stream without the field keeps the previous
behaviour. For each write the adapter compares `mpr_in` and `mpr` on the written
CPU page. When the page mapping is unchanged, the physical bank is the one
mapped, and the child's `bank`/`region` claim (from the core's
`Memory::GetBankType`) must agree with it: a contradiction is a record error,
never a guess. The target is classified as `stack` (page 1, `$2100-$21FF`),
`zero_page` (page 1, `$2000-$20FF` -- the HuC6280 zero page; `$0000-$1FFF` is
the MPR0-mapped bank, never zero page), `ram` (work RAM), `hardware_page`
(bank `$FF`), `backup_ram` (bank `$F7`), `unmapped` (`unused` bank) or
`non_ram` (ROM/BIOS/card RAM/CD-ROM RAM). Only `stack`, `zero_page` and `ram`
are ever accepted. A page whose mapping changed during the instruction is
ambiguous and refused with
`MPR_CHANGED` -- or `HARDWARE_PAGE_REACHABLE` when either side is `$FF`, so a
transient hardware-page mapping is classified as MMIO instead of a generic MPR
change -- and its bank is never guessed. The write origin is `cpu`, `interrupt`
(the three bytes pushed by an IRQ entry), `block`, `vdc` or `unknown`; an
`unknown` origin is always refused. An RTI pop is a read and produces no write
record, so it has no write origin.

### Boundary connection (4-A/4-B/4-D/4-E)

`NativeObservationExecutor` is the only native object the permit/envelope path
accepts. It carries the package-private `NATIVE_EXECUTOR` sentinel; an unmarked
probe is refused with `EXECUTOR_UNMARKED` before it is launched, and the
`ExecutionEnvelope` still refuses `GENUINE_EXECUTOR` with
`GENUINE_EXECUTION_DISABLED`. The envelope keeps its full order for a native
run: authority -> authorize from the binding -> permit/binding/BRAM-isolation
cross-check -> one-time consume -> entry preflight -> BRAM isolation begin ->
native run under the hard deadline -> parent re-check -> isolation re-check ->
sanitized report. `ReferenceRunner` follows the same permit/preflight/isolation
order for the native marker. Nesting the native executor inside the generic
`ProcessIsolation` fork boundary is refused
(`NATIVE_PROCESS_ISOLATION_UNSUPPORTED`): the child is already a bounded
process and the generic meter counts Python lines, not native instructions.
`ReferenceRunner` requires a BRAM isolation guard for a native run
(`BRAM_ISOLATION_MISSING` otherwise), exactly as the envelope does.

- **Executor identity (R-02).** `NativeObservationExecutor` declares
  `_refobs_executor_id = "native-probe:geargrafx"`, read by
  `executors.executor_identity`. Classification (the `NATIVE_EXECUTOR`
  sentinel) and identity (a strictly shaped token) are separate contracts. A
  missing or malformed token is `EXECUTOR_IDENTITY_MISSING`; a different valid
  token is `EXECUTOR_IDENTITY_MISMATCH`. Both the envelope and the runner
  enforce them. The token is *asserted* by the executor, not attested
  environment integrity, and this branch does not bind it to a signed approval:
  #1307's `verify_for` provides that binding when both changes are integrated,
  and it is verified in the combined integration.
- **Synthetic input identity.** Every launch -- including a direct
  `NativeProbeExecutor.run()` that bypasses the permit path -- opens the BIOS
  once with `O_NOFOLLOW`, hashes that descriptor and refuses unless the digest
  is in the module-constant registry of zero-filled synthetic fixtures
  (`NATIVE_INPUT_NOT_SYNTHETIC`; unreadable is `NATIVE_ROM_UNAVAILABLE`). The
  registry is not a caller argument, and the permit digest is checked
  separately: a permit naming a non-synthetic image cannot make it executable.
  The verified bytes are copied into a private anonymous `memfd`, and the
  child receives `/proc/self/fd/<fd>` with that descriptor passed through, so
  the bytes verified are the bytes executed: a later path swap, replacement or
  in-place rewrite of the source cannot substitute an image. The CD cue/media is loaded but is not an execution input
  of the fixed synthetic guest, so it is outside this registry (documented
  scope, not a synthetic claim).
- **Budget (4-B).** The probe checks the budget before every step, so the next
  instruction is refused rather than truncated. The parent independently
  charges exactly one per record through the permit budget before accepting
  that record; the executed count is `len(records)` from the native
  instruction boundary, never the `END` self-report (the parser additionally
  requires the two to agree). The published observation count must equal the
  charged budget and may not exceed the permit limit; the probe budget must
  equal the permit limit (`NATIVE_BUDGET_MISMATCH` otherwise). Boundary tests
  cover exactly-limit-1, exactly-limit and limit+1.
- **Entry and re-check (4-A).** Preflight runs before the native run. The
  probe's `START`/`exit` identity, IRQ mask, instruction count, every MMIO write
  (against the parent's allowlist), the BRAM condition and the return claims are
  re-derived by the parent (`recheck_native_observation`); the child record is
  never trusted alone. The BIOS file actually handed to the probe is hashed
  before launch and must equal `permit.rom_sha256`
  (`NATIVE_ROM_SHA256_MISMATCH`, `NATIVE_ROM_UNAVAILABLE` if unreadable); the
  probe budget must equal the permit limit. `EntryState.sp` is the 16-bit
  effective stack address; it is projected onto the probe's 8-bit S only inside
  the boundary. The probe pins one entry (S=`$FF`, A=X=Y=0, P=`$04`, MPR1=`$F8`),
  so a different in-window entry is `NATIVE_ENTRY_UNSUPPORTED` and a pointer
  outside `$2100-$21FF` is `SP_OUT_OF_WINDOW` instead of a generic exception.
- **BRAM (4-D).** The native path cannot touch BRAM today: the synthetic guest
  runs with MPR1 = `$F8` (work RAM), any MPR change rejects the run, and no
  BRAM bank `$F7` or hardware page `$FF` may be present at entry
  (`NATIVE_BRAM_UNGUARDED` / `HARDWARE_PAGE_REACHABLE`). A write attributed to
  bank `$F7` is refused, never reported. Because there is no BRAM access to
  isolate, no disposable image is handed to the native child; instead the
  envelope still begins and re-verifies the pinned original/working pair and
  fails closed on any change. The approved save-data condition
  (`save_data_protected is True`) is re-checked at the native boundary.
- **RETURN proof (4-E).** An executed return instruction maps to the formal
  `return_proven` only when: it is the penultimate record, exactly one return
  exists, it popped the right number of bytes (two for RTS, three for RTI), it
  restored the entry stack pointer, the next record starts at the post-return
  stack pointer and at the stack-derived target, `END` agrees on that target,
  the return flag matches its opcode (`$60`/`$40`), and the run did not stop
  abnormally. A faked RETURN, an abnormal stop or a partial run is never
  success. An observed IRQ/BRK entry must be matched by that corroborated RTI
  (handler entry, pre-interrupt stack, interrupted PC, restored stack); an
  unmatched entry stays `UNKNOWN` (`return_proof_kind`) and is refused by the
  return-proof check, not assumed. The native abort codes are registered in
  `sanitize.py`.

### MMIO guarantee scope (4-C)

The native path does not relax the MMIO boundary: the allowlist stays empty by
default and `$1802`, `$1804`, `$1402`, `$1403` stay always refused. The core
itself has no veto: `Memory::Write` calls `CheckMemoryHooks` before dispatching
to a device (`src/memory_inline.h:583` in the pinned core), but that hook only
sets a debugger flag (`src/huc6280.cpp:892`), and `HuC6202::WriteFromCPU`
(`src/huc6202_inline.h:168`) reaches the VDC without passing through
`Memory::Write` at all.

**Pre-blocked: ST0/ST1/ST2.** The probe owns the instruction step, so it refuses
`ST0/ST1/ST2` *before* calling into the core
(`tests/integration/native_executor_probe.cpp`). It emits one zero-cycle `vdc`
record for the refused access -- the pre-block FACT that the opcode was never
stepped -- and separately measures the VDC register that access would have
mutated (address register for ST0, targeted data register for ST1/ST2) before
and after, reported as `vdc_sentinel` on that record. The sentinel is only
reported when both reads resolved; otherwise the field is `null`, so an
unreadable sentinel is never two equal placeholders. The END reason separates
the two claims: `vdc_write_blocked` requires a measured unchanged sentinel,
`vdc_write_blocked_unmeasured` is the same pre-block without that confirmation,
and `vdc_side_effect_observed` means the measured value changed. The adapter
corroborates the reason: it needs exactly one zero-cycle ST-opcode `vdc` record
as the last record, `blocked` needs an unchanged sentinel, `unmeasured` needs an
absent one and a side-effect claim needs a changed one. The existing `vdc`
mapping refuses the run with `VDC_WRITE_UNGUARDED` in every case. The synthetic
fixtures cover ST0 (address-register sentinel `$05`) and ST1/ST2 (data register
`$10`, sentinel `$1234`) and check that the targeted register is unchanged; a
fourth targets an unreadable register and checks the `null`/`unmeasured` marker.

**Still detect-and-refuse or excluded.** Block transfers are recorded as
`block` and refused; an attempted or unattributed store is always refused. The
hardware page is excluded rather than observed: any MPR holding `$FF` is a
refusal, so `$1802/$1804/$1402/$1403`, CD-ROM and the VDC data port cannot be
reached through `Memory::Read/Write` in an accepted run. A write into it is
classified `hardware_page`, never accepted. No native run is accepted as
evidence that a hardware-page device write did not land: the guarantee there is
exclusion by the MPR invariant, not a device-level veto.

### Remaining gap to a fully genuine executor

This is not a genuine executor and the gate stays BLOCKED. The exact gaps are:

1. **No individual write identity.** The byte diff proves which bytes changed,
   not how many `Memory::Write` calls produced them. An idempotent write (same
   value) leaves no diff and becomes `attempted`/`unattributed`, which is
   refused rather than accepted.
2. **Pre-side-effect interception is partial.** `ST0/ST1/ST2` are now refused
   by the probe before execution (sentinel-checked), but that is an
   instruction-level check in the probe, not a core veto: a path that reached a
   device without passing through the probe's step loop would not be caught
   this way. `$1802/$1804/$1402/$1403`, CD-ROM and VDC data-port writes go
   through the hardware page and remain excluded by the MPR invariant rather
   than intercepted. `docs/173-safety-monitor-limits.md` records the in-core
   limit; the memory hook fires before the write but cannot veto it.
3. **No hardware-page tracing.** Any MPR holding `$FF` is a refusal, so writes
   through the memory-mapped I/O page are not observed, only excluded (now
   classified `hardware_page`).
4. **No bus-cycle or VDC-side-effect attribution.** The before/after diff
   covers only the eight CPU-mapped banks. VDC/VRAM effects of `ST0/ST1/ST2`
   and block transfers are outside it; those opcodes are recorded as
   `vdc`/`block` and refused, not measured. The ST sentinel covers only the one
   register the access targets (and is absent when that register is
   unreadable), not the rest of the VDC or VRAM. Even for ordinary stores the
   diff does not attribute effects to individual bus cycles.
5. **Interrupt-return proof covers one entry/return pair.** RTI is proven with
   the same corroboration as RTS (three bytes popped, entry stack restored,
   post-return record at the stack-derived target, `END` agreement), and an
   observed IRQ/BRK entry must be matched by that RTI; an unmatched entry stays
   `UNKNOWN` and is refused. Nested interrupts, or an RTI that restores an
   unmasked I state, are refused rather than modelled. The PC Engine wires no
   NMI source and the pinned core has no NMI execution path; real-hardware NMI
   behavior is `UNKNOWN`. A dynamic MPR change still rejects the run.
6. **Within-instruction MPR change is only visible if it persists.** The
   before/after MPR snapshots (`mpr_in`/`mpr`) expose a mapping change across an
   instruction, including one that is reverted before the next one. A `TAM`
   that changes and restores the mapping inside a single instruction leaves the
   two snapshots equal and is not observable; write attribution would then use
   the unchanged mapping. A `TAM` that changes the mapping also runs before the
   probe's post-instruction check, so an interrupt entry taken in the same step
   can push its frame through the new mapping before the run is refused. No
   such guest exists on this path today (the entry mapping is pinned and any
   MPR change is refused), but it is a real limit of the snapshot method, not a
   guarantee.
7. **No genuine ABI enablement.** The adapter is wired into the permit/envelope
   path as an explicitly marked `NATIVE` executor, but it executes a synthetic
   guest only: there is no System Card ABI claim, the JSR gate stays BLOCKED
   and `GENUINE_EXECUTION_DISABLED` is unchanged. MMIO is pre-blocked for
   `ST0/ST1/ST2` and otherwise detected/refused or excluded by the MPR
   invariant, never accepted.
8. **Licensing.** The probe links the pinned GPL-3.0 core. GPL compliance for
   linking, local execution and CI execution is unverified, as recorded in
   `docs/173-safety-monitor-limits.md`.
