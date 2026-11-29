"""Shared command vocabulary for the staging dev path (Issue #895, R2-2).

One contract, imported by both tools/ci_staging_floor.py (plan usability)
and tools/ci_staging_execute.py (argv resolution and handoff validation).
A command entry is executable iff it renders to exactly one of the
canonical selector shapes (tools/test_staging_select.py ``_command_argv``):

* ``["make", TARGET]`` with TARGET in KNOWN_MAKE_TARGETS;
* ``["python3", "-m", "unittest", "discover", "-s",
  "tests/host"|"tests/integration", "-p", PATTERN, "-v"]``
  with PATTERN a safe ``.py`` filename or glob (no separators);
* ``["python3", "tests/integration/<name>.py"]`` (exactly two elements;
  the canonical map never emits script args, so any extra arg is rejected).

Anything else -- an unknown binary (``["true"]``), an unknown make
target, a script outside ``tests/integration/``, extra/traversal args --
is unexecutable (fail-closed, never guessed). Execution stays
``subprocess.run(argv)`` without a shell, and every argv element must be
a non-empty string with no NUL/newline, so hostile text stays data.
"""

import re
import sys
from pathlib import Path

# Manual-only L4 extension (Issue #895, R3). The mul16s sweep is never
# part of the normal L0-L3 vocabulary: normal validation rejects it
# unless the caller passes the explicit L4 gate (allow_l4=True). One
# contract, one gate -- the floor and the executor share it.

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from test_staging_select import KNOWN_MAKE_TARGETS  # noqa: E402 (read-only vocabulary)

_LIVE_TARGETS = None


def _allowed_make_targets():
    """Make targets the staging path may execute (cached).

    The canonical selector's enforced vocabulary is the live Makefile
    (CanonicalJsonMapLoader validates every map dev_target against it),
    which is wider than the prototype KNOWN_MAKE_TARGETS frozenset, so
    both are accepted here. Leading-dot pseudo-targets (``.PHONY``) are
    excluded: executing one would be a vacuous GREEN. An unreadable
    Makefile fails closed to KNOWN_MAKE_TARGETS only (fewer allowed is
    the safe direction: unknown entries fall back to full L3 / fail).
    """
    global _LIVE_TARGETS
    if _LIVE_TARGETS is None:
        allowed = {x for x in KNOWN_MAKE_TARGETS
                   if x and not x.startswith(".")}
        try:
            from test_staging_select import _makefile_targets
            repo = Path(__file__).resolve().parents[1]
            for target in _makefile_targets(repo):
                if target and not target.startswith("."):
                    allowed.add(target)
        except Exception:
            pass
        _LIVE_TARGETS = frozenset(allowed)
    return _LIVE_TARGETS

L4_SWEEP_TARGET = "dev-mul16s-sweep"
L4_SWEEP_ARGV = ["make", L4_SWEEP_TARGET]

UNittest_SUITES = ("tests/host", "tests/integration")
SCRIPT_PREFIX = "tests/integration/"

# Safe unittest -p pattern: a flat .py filename or glob (what the
# canonical loader emits: dotted modules rendered as "mod.py" and
# slash-form globs such as "test_*.py"). No path separators, no
# traversal, no whitespace, no shell metacharacters.
_PATTERN_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.*+?\[\]{}-]*\.py$")
# Safe script path: exactly tests/integration/<flat .py name>.
_SCRIPT_RE = re.compile(r"^tests/integration/[A-Za-z0-9_][A-Za-z0-9_.-]*\.py$")

_DESCRIPTOR_KEYS = frozenset({"make", "unittest", "suite", "script", "env", "argv"})


def _clean_str(part):
    return (isinstance(part, str) and bool(part)
            and "\0" not in part and "\n" not in part and "\r" not in part)


def is_canonical_argv(argv):
    """True iff argv is exactly one canonical selector rendering."""
    if not isinstance(argv, list) or not argv:
        return False
    if not all(_clean_str(part) for part in argv):
        return False
    if len(argv) == 2 and argv[0] == "make":
        return argv[1] in _allowed_make_targets()
    if len(argv) == 2 and argv[0] == "python3":
        if not _SCRIPT_RE.match(argv[1]) or ".." in argv[1]:
            return False
        return _script_exists(argv[1])
    if (len(argv) == 9 and argv[:4] == ["python3", "-m", "unittest", "discover"]
            and argv[4] == "-s" and argv[6] == "-p" and argv[8] == "-v"):
        if argv[5] not in UNittest_SUITES:
            return False
        pattern = argv[7]
        return bool(_PATTERN_RE.match(pattern)) and ".." not in pattern
    return False


def _script_exists(script):
    """Lexically-valid scripts must also exist in the checkout.

    An unlisted (nonexistent) script is unexecutable. Read-only probe;
    refusal defaults to False on any abnormal filesystem response.
    """
    try:
        candidate = Path(script)
        if candidate.is_absolute():
            return False
        target = (Path(__file__).resolve().parents[1] / candidate)
        return target.is_file() and not target.is_symlink()
    except (OSError, ValueError):
        return False


def is_l4_sweep(command):
    """True iff the entry is the manual-only L4 sweep in any form.

    Both the raw ``{"make": "dev-mul16s-sweep"}`` shape and the
    rendered ``{"argv": ["make", "dev-mul16s-sweep"]}`` shape (with
    or without descriptor keys) count, so an argv-form entry cannot
    bypass the L4 gate. Malformed sweep-adjacent entries (sweep make
    with a mismatched argv) also count: they are L4 attempts and still
    need the gate, then fail strict resolution."""
    if not isinstance(command, dict):
        return False
    if command.get("make") == L4_SWEEP_TARGET:
        return True
    argv = command.get("argv")
    return (isinstance(argv, list) and argv == L4_SWEEP_ARGV)


def _argv_matches_descriptor(argv, command):
    """True iff argv is the canonical rendering of the entry's keys."""
    if "make" in command:
        return argv == ["make", command["make"]]
    if "unittest" in command:
        suite = command.get("suite", "host")
        return argv == ["python3", "-m", "unittest", "discover",
                        "-s", f"tests/{suite}", "-p",
                        command["unittest"], "-v"]
    if "script" in command:
        return argv == ["python3", command["script"]]
    return True


def resolve_argv(command, *, allow_l4=False):
    """argv for one effective-plan entry, or None when unexecutable.

    Rendered entries carry argv already: it must be canonical AND match
    the entry's own descriptor keys (a ``{"make": "check"}`` entry cannot
    smuggle ``["true"]``). Raw single-key ``{"make": target}`` entries
    resolve to ``["make", target]`` when the target is known. Anything
    else is unexecutable (fail-closed, never guessed).

    The manual-only L4 sweep (``dev-mul16s-sweep`` in raw or argv form)
    additionally requires the explicit gate ``allow_l4=True``; with the
    default ``allow_l4=False`` it is unexecutable even though its argv
    shape is canonical. Malformed sweep entries stay unexecutable even
    with the gate (strict resolution, never guessed).
    """
    if not isinstance(command, dict):
        return None
    if is_l4_sweep(command) and not allow_l4:
        return None
    argv = command.get("argv")
    if argv is not None:
        if not is_canonical_argv(argv):
            return None
        if not set(command).issubset(_DESCRIPTOR_KEYS):
            return None
        if not _argv_matches_descriptor(list(argv), command):
            return None
        return list(argv)
    if (len(command) == 1 and isinstance(command.get("make"), str)
            and command["make"] in _allowed_make_targets()):
        return ["make", command["make"]]
    return None


def is_executable(command, *, allow_l4=False):
    """True iff the executor could run this entry without guessing.

    Normal L0-L3 validation uses the default ``allow_l4=False``, which
    rejects the manual-only L4 sweep; pass ``allow_l4=True`` only for
    the single explicitly opted-in trailing sweep."""
    return resolve_argv(command, allow_l4=allow_l4) is not None
