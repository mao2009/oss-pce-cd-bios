"""Synthetic fused TABLE zero-rule generator + detector mirror (Issue #913/Wave14).

Synthetic/model only: no Geargrafx execution, no commercial media, no
reference BIOS, no genuine disassembly, no ./rom input. The oracle is the
synthetic generator itself: seeded slot arithmetic below emits K aligned
3-byte TABLE slot calls from watched payload callers, plus N nontable
stub-region transfers. Nothing here measures hardware or firmware.

This fixture owns the fused zero-rule record shape asserted by
tests/host/test_fused_table_zero_rule.py:
  * cap-independent aggregation (aggregate-then-cap, exact-once drain
    assumed present: the record covers the full executed range),
  * the (beta) fused zero verdict,
  * finite step-indexed schedule completion tracking, independent of the
    TABLE verdict,
  * a silence-never-implies-CD helper pinned to UNKNOWN.

Budgets are symbolic step counts (SHORT_STEPS and 2*SHORT_STEPS); cycles
are the strings "cold"/"warm", recorded separately, never summed.
Step indices are NOT frames; no frame-indexed mapping exists here.

Post-cap constructors (R15-3): seeded_transfers_table_after_cap places
TABLE events ONLY after the detail-cap window, and
seeded_transfers_dispersed_table spreads them before/after it, so a
cap-then-aggregate mutant (detail cap applied before TABLE aggregation)
is killed while the real aggregate-then-cap detector still observes the
full total. Same stub-region convention throughout.
"""

TABLE_BASE = 0xE000
TABLE_END = 0xE0F3  # exclusive: $E000..$E0F2 inclusive, 81 aligned entries
N_SLOTS = 81
PAYLOAD_LO = 0x3000
PAYLOAD_HI = 0xE000  # exclusive: eligible caller band

SHORT_STEPS = 64
SHORT2_STEPS = 128
BUDGETS = {"short": SHORT_STEPS, "2xshort": SHORT2_STEPS}
CYCLES = ("cold", "warm")

DETAIL_CAP = 8
SEED = 7
SLOT_STRIDE = 29  # coprime with 81: (seed + stride*i) % 81 distinct for i < 81


def entry_of(slot):
    return TABLE_BASE + slot * 3


def is_table(pc):
    return (isinstance(pc, int) and not isinstance(pc, bool)
            and TABLE_BASE <= pc < TABLE_END
            and (pc - TABLE_BASE) % 3 == 0)


def slot_of(pc):
    if not is_table(pc):
        raise ValueError("not a TABLE entry: %r" % (pc,))
    return (pc - TABLE_BASE) // 3


def is_watched_caller(prev_pc):
    return (isinstance(prev_pc, int) and not isinstance(prev_pc, bool)
            and PAYLOAD_LO <= prev_pc < PAYLOAD_HI)


def seeded_slots(seed, k):
    """K distinct synthetic slots. Pure seeded arithmetic, no genuine bytes."""
    if not isinstance(k, int) or isinstance(k, bool) or k < 0 or k > N_SLOTS:
        raise ValueError("k out of range: %r" % (k,))
    return [(seed + SLOT_STRIDE * i) % N_SLOTS for i in range(k)]


def seeded_transfers(k, nontable, seed=SEED):
    """Synthetic transfer list: K table calls + nontable stub transfers.

    Table calls use seeded aligned slots from watched payload callers
    (JSR/JMP deltas alternate 2/0). Nontable transfers use the stub
    region $E0F3+i (>= TABLE_BASE but explicitly NOT table entries),
    mirroring the sibling silent-run fixture convention.
    """
    transfers = []
    for i, slot in enumerate(seeded_slots(seed, k)):
        caller = PAYLOAD_LO + 0x100 + 2 * i
        transfers.append((caller, entry_of(slot), 2 if i % 2 == 0 else 0))
    for j in range(nontable):
        caller = PAYLOAD_LO + 0x500 + j
        transfers.append((caller, 0xE0F3 + j, 2))
    return transfers


def seeded_transfers_table_after_cap(k, nontable_before, seed=SEED):
    """Synthetic transfer list: TABLE events ONLY after the detail cap.

    Emits nontable_before stub-region transfers first (>= DETAIL_CAP,
    enforced below), then K seeded table calls from watched payload
    callers. Aggregated with a cap <= nontable_before (e.g. the default
    DETAIL_CAP), every TABLE event sits at index >= cap: a
    cap-then-aggregate mutant observes total 0 / all-zero hist, while
    the real aggregate-then-cap detector observes total K.
    Synthetic/model only; same stub-region convention as
    seeded_transfers.
    """
    if (not isinstance(nontable_before, int)
            or isinstance(nontable_before, bool)
            or nontable_before < DETAIL_CAP):
        raise ValueError("nontable_before must be an int >= DETAIL_CAP: %r"
                         % (nontable_before,))
    slots = seeded_slots(seed, k)  # validates k range/type
    transfers = []
    for j in range(nontable_before):
        caller = PAYLOAD_LO + 0x500 + j
        transfers.append((caller, 0xE0F3 + j, 2))
    for i, slot in enumerate(slots):
        caller = PAYLOAD_LO + 0x100 + 2 * i
        transfers.append((caller, entry_of(slot), 2 if i % 2 == 0 else 0))
    return transfers


def seeded_transfers_dispersed_table(k, nontable, seed=SEED):
    """Synthetic transfer list: TABLE events dispersed before/after cap.

    K seeded table calls are spread evenly over the full list (integer
    round-half-up stride: first table at index 0, last at total - 1);
    nontable stub transfers fill the gaps. For k >= 2 with a total
    beyond the detail cap, table events land structurally on both sides
    of any cap in [1, total): aggregate-then-cap still observes total
    K while cap-then-aggregate observes only the retained prefix.
    Synthetic/model only; same stub-region convention.
    """
    if (not isinstance(nontable, int) or isinstance(nontable, bool)
            or nontable < 0):
        raise ValueError("nontable out of range: %r" % (nontable,))
    slots = seeded_slots(seed, k)  # validates k range/type
    total = k + nontable
    if k == 0:
        positions = []
    elif k == 1:
        positions = [0]
    else:
        positions = [((i * (total - 1)) + ((k - 1) // 2)) // (k - 1)
                     for i in range(k)]
    table_at = dict(zip(positions, slots))
    transfers = []
    table_i = 0
    stub_j = 0
    for idx in range(total):
        if idx in table_at:
            slot = table_at[idx]
            caller = PAYLOAD_LO + 0x100 + 2 * table_i
            transfers.append((caller, entry_of(slot),
                              2 if table_i % 2 == 0 else 0))
            table_i += 1
        else:
            caller = PAYLOAD_LO + 0x500 + stub_j
            transfers.append((caller, 0xE0F3 + stub_j, 2))
            stub_j += 1
    return transfers


def aggregate(transfers, cap=DETAIL_CAP):
    """Cap-independent aggregation mirror (aggregate-then-cap).

    Returns (hist, jsr, jmp, table_total, nontable_total, retained, dropped).
    """
    hist = [0] * N_SLOTS
    jsr = [0] * N_SLOTS
    jmp = [0] * N_SLOTS
    table_total = 0
    nontable_total = 0
    retained = []
    dropped = 0
    for caller, entry, delta in transfers:
        if not is_watched_caller(caller):
            continue
        if not (isinstance(entry, int) and not isinstance(entry, bool)
                and entry >= TABLE_BASE):
            continue
        if is_table(entry):
            slot = slot_of(entry)
            hist[slot] += 1
            table_total += 1
            if delta == 2:
                jsr[slot] += 1
            if delta == 0:
                jmp[slot] += 1
        else:
            nontable_total += 1
        if len(retained) < cap:
            retained.append((caller, entry, delta))
        else:
            dropped += 1
    return hist, jsr, jmp, table_total, nontable_total, retained, dropped


def schedule_completion(events, fired_steps):
    """Per-cycle issue tracking: (issued, unissued, complete).

    events: parsed (step, action) list; fired_steps: steps the loop
    actually reached. TABLE completeness is independent: unissued
    events never invalidate acquired TABLE aggregates.
    """
    fired = set(fired_steps)
    issued = sum(1 for (step, _) in events if step in fired)
    unissued = len(events) - issued
    return issued, unissued, (unissued == 0)


def fused_zero_verdict(valid, complete, table_total, hist81,
                       gap_spans, lost_entries, discontinuous):
    """Fused (beta) TABLE verdict on one recorded cycle.

    ZERO_OBSERVED iff valid is True AND complete is True (drain-inclusive
    full-range) AND gap_spans == 0 AND lost_entries == 0 AND
    discontinuous is False AND table_total is a non-bool non-negative int
    AND hist81 is a list of exactly 81 non-bool non-negative ints AND
    sum(hist81) == table_total == 0. TABLE_OBSERVED iff the same strict
    shape holds with sum(hist81) == table_total > 0. Shape/sum mismatch
    is INCONSISTENT (never zero); anything invalid/incomplete/lossy is
    UNOBSERVABLE (never zero) with precedence. Takes NO schedule, halt,
    reason, truncation, nontable, ABI, or RELEASE input: those do not
    move the TABLE verdict.
    """
    if valid is not True or complete is not True:
        return "UNOBSERVABLE"
    if gap_spans != 0 or lost_entries != 0:
        return "UNOBSERVABLE"
    if discontinuous is not False:
        return "UNOBSERVABLE"
    if not isinstance(hist81, list) or len(hist81) != N_SLOTS:
        return "INCONSISTENT"
    if isinstance(table_total, bool) or not isinstance(table_total, int):
        return "INCONSISTENT"
    if table_total < 0:
        return "INCONSISTENT"
    for v in hist81:
        if isinstance(v, bool) or not isinstance(v, int):
            return "INCONSISTENT"
        if v < 0:
            return "INCONSISTENT"
    if sum(hist81) != table_total:
        return "INCONSISTENT"
    if table_total == 0:
        return "ZERO_OBSERVED"
    return "TABLE_OBSERVED"


def cd_activity_of(record):
    """CD-activity inference from a TABLE record: always UNKNOWN.

    A TABLE zero (or nonzero) within the measured window never licenses
    any claim about CD/drive progress. The record argument is accepted
    so callers cannot smuggle a verdict-to-CD inference past the pin:
    every input maps to UNKNOWN.
    """
    _ = record
    return "UNKNOWN"


def run_fused_cycle(cycle, budget_label, k, nontable, seed=SEED,
                    schedule=(), fired_steps=(), cap=DETAIL_CAP):
    """One synthetic fused (cycle, budget) record. No cross-run summing."""
    if cycle not in CYCLES:
        raise ValueError("unknown cycle: %r" % (cycle,))
    if budget_label not in BUDGETS:
        raise ValueError("unknown budget: %r" % (budget_label,))
    max_steps = BUDGETS[budget_label]
    transfers = seeded_transfers(k, nontable, seed)
    hist, _jsr, _jmp, table_total, nontable_total, retained, dropped = \
        aggregate(transfers, cap)
    issued, unissued, complete = schedule_completion(list(schedule),
                                                     list(fired_steps))
    _ = max_steps
    return {
        "cycle": cycle,
        "budget": budget_label,
        "detector_valid_over_full_range": True,
        "table_complete": True,
        "table_total": table_total,
        "hist": hist,
        "gap_spans": 0,
        "lost_entries": 0,
        "discontinuous": False,
        "nontable_total": nontable_total,
        "retained": len(retained),
        "dropped": dropped,
        "reason": "budget",
        "halt_confirmed": False,
        "issued": issued,
        "unissued": unissued,
        "schedule_complete": complete,
        "verdict": fused_zero_verdict(True, True, table_total, hist,
                                      0, 0, False),
    }
