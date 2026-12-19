"""Entry-state preflight for a reference observation (Issue #173/#1016).

The checks are structural. They do not claim that any API exists or that the
genuine System Card ABI is known.

``EntryState.sp`` is treated as the effective 16-bit stack address for this
runtime. The HuC6280 stack page lives in work RAM (MPR1 = $F8 maps
$2000-$3FFF); adapters/hosts normalize their register view into this field.
``STACK_FLOOR`` keeps the stack out of the bottom 256 bytes of the window.
"""
from .contract import EntryState, Permit, Refused

WORK_RAM_STACK_WINDOW = (0x2000, 0x4000)
STACK_FLOOR = 0x2100
IRQ_MASK_BIT = 0x04
MPR1_WORK_RAM = 0xF8


def _check_identity(state, permit):
    if state.slot != permit.slot:
        raise Refused("ENTRY_SLOT_MISMATCH")
    if state.entry != permit.entry:
        raise Refused("ENTRY_POINT_MISMATCH")


def _check_mpr1(state, permit):
    if state.mpr[1] != MPR1_WORK_RAM:
        raise Refused("MPR1_NOT_WORK_RAM")


def _check_sp(state, permit):
    low, high = WORK_RAM_STACK_WINDOW
    if not low <= state.sp < high:
        raise Refused("SP_OUT_OF_WINDOW")
    if state.sp < STACK_FLOOR:
        raise Refused("SP_BELOW_FLOOR")


def _check_irq(state, permit):
    if not state.p & IRQ_MASK_BIT:
        raise Refused("IRQ_UNMASKED")


# Ordered checks are separate callables so a host test can disable exactly one.
CHECKS = (_check_identity, _check_mpr1, _check_sp, _check_irq)


def check_entry(state, permit):
    """Refuse unless ``state`` is a masked-IRQ work-RAM entry for ``permit``."""
    if not isinstance(state, EntryState):
        raise Refused("ENTRY_STATE_MALFORMED")
    if not isinstance(permit, Permit):
        raise Refused("PERMIT_MALFORMED")
    for check in CHECKS:
        check(state, permit)
