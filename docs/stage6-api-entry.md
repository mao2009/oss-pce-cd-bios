# Stage-6 entry baseline after the normal DEV IPL handoff (Issue #145 follow-up)

Status: **DEV ONLY / NOT compatible / NOT a BIOS ABI / NOT DEV_CALLABLE /
release_eligible: false**. Synthetic media on the pinned Geargrafx core.
No reference BIOS, no commercial media, no `./rom/` access.

## 1. Question

`#1279` established Stage 5 (IPLJMP control transfer) on the normal DEV boot
path. The next boundary is Stage 6 (game initialization): after the handoff,
does the API jump table dispatch correctly, and which API is the first
blocker? This baseline answers only that, without inventing API behavior.

## 2. Method

`tests/integration/geargrafx_stage6_api_entry.py` runs the real normal DEV
boot path from `#1279` with a synthetic IPL payload at `$3000`:

```
clear sentinels at $2F80/$2F81
JSR <jump-table entry>
write sentinels only if the call returned
bra self
```

- `$1E` (EX_GETVER) is the positive control: its DEV body returns, so both
  sentinels are written. This proves dispatch and return work after the IPL
  handoff.
- `$1D` (BM_FILES) is currently a fail-closed stub. The expected result is a confirmed halt at
- `$02` (CD_BASE) is a linked DEV wrapper and `$4A` (KEY_BIOS / EX_MEMOPEN) is a
  linked preservation-only DEV body; both are returning controls and neither
  claims the genuine ABI.
  `api_unimplemented` with `X` equal to the slot and both sentinels still
  clear, while the IPL result block shows a clean launch (code 0 / stage 8).

Cold and warm runs must agree. A trap result is **not** API success; it records
the current first-call blocker so that a later implementation changes the
baseline deliberately instead of silently.

Run: `make stage6-api-entry-integration` (requires `make setup`).

## 3. Baseline (pinned Geargrafx, synthetic media)

| Slot | API | Entry | Current result |
| --- | --- | --- | --- |
| `$1E` | EX_GETVER (control) | `$E05A` | returns; sentinels `AB CD` |
| `$02` | CD_BASE | `$E006` | returns; sentinels `AB CD` (control, bank2-backed DEV wrapper) |
| `$4A` | KEY_BIOS / EX_MEMOPEN | `$E0DE` | returns; sentinels `AB CD` (control, preservation-only DEV body) |
| `$1D` | BM_FILES | `$E057` | trap `api_unimplemented`, X=`$1D`, sentinels `00 00` |

The exact stub address is link-derived (`api_unimplemented` from `dev.lbl`),
never hardcoded. If a slot gains an override, the test refuses with an explicit
"update this baseline" error rather than passing on a stale expectation.

## 4. What this does not establish

- It is not a contract or implementation for any of the three APIs. Their
  genuine ABI remains UNKNOWN (`#11`, `#84`, `#39`).
- It does not reach a game-specific screen or title screen; the payload is
  synthetic.
- It does not prove commercial-media behavior, real hardware behavior, or a
  second-emulator result.
- MPRs, SP and IRQ state are those of the existing `#1279` loader handoff; this
  test adds no new entry-state contract.
