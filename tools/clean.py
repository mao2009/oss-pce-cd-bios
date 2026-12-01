#!/usr/bin/env python3
"""Fail-closed deleter for the ``make clean`` target (issue #584).

The owning checkout's directory is conveyed exclusively through the
``PCE_CLEAN_ANCHOR`` / ``PCE_CLEAN_WORDS`` / ``PCE_CLEAN_ML_ORIGIN``
environment variables, which the Makefile sets with ``override export``
from ``$(MAKEFILE_LIST)``.  This
module is the only place that interprets them, and it never re-parses the
path as shell code: the ``clean`` recipe invokes this file by an absolute
path taken from the protected ``PCE_CLEAN_TOOL`` environment variable
(``"$$PCE_CLEAN_TOOL"`` expands exactly once, so metacharacters stored in
the value are never re-expanded or substituted).

Fail-closed contract (any refusal exits 1 and deletes nothing):

* ``PCE_CLEAN_WORDS != "1"`` -- ``MAKEFILE_LIST`` is whitespace-separated,
  so a checkout path with spaces, or several ``-f`` makefiles, cannot be
  attributed exactly; refuse instead of guessing (``$(lastword ...)`` would
  truncate onto an unrelated directory).
* empty ``PCE_CLEAN_ANCHOR`` -- nothing attributable; refuse.
* ``$`` or a newline in the anchor -- the value is not provably the exact
  invoking path (make interprets ``$`` in its own values), so refuse rather
  than delete from a mangled directory.  All other shell metacharacters
  (quotes, backticks, backslashes, ``;``/``&``/``|``/``*``/``?``/``#``)
  travel intact through the environment into :class:`pathlib.Path` and are
  safe; regression tests prove correct deletion with no shell evaluation.
* the anchor is not absolute, resolves to ``/``, or holds no ``Makefile``
  sentinel -- the anchor does not demonstrably hold this Makefile; refuse.
* ``build`` is a symlink -- refuse instead of following it out of the
  checkout.
* ``PCE_CLEAN_ML_ORIGIN != "file"`` -- ``MAKEFILE_LIST`` is
  command-line- and ``-e``-overridable (``make MAKEFILE_LIST=<alien>/
  clean`` or ``MAKEFILE_LIST=<alien>/ make -e clean`` would otherwise
  redirect the anchor and tool onto the alien checkout), so refuse
  unless the anchor provably came from make reading the file itself.
  Plain invocations (``-f`` or cwd, with or without ``-e`` and an
  unrelated environment) all report the ``file`` origin; only an explicit
  ``MAKEFILE_LIST`` override reports ``command line`` or ``environment
  override``.  The carrier is ``override``-pinned, so the override cannot
  also forge the origin attestation.

``REPO_ROOT`` from the invoking environment or the make command line is
deliberately never consulted: the Makefile pins it with ``override``, so an
external ``REPO_ROOT=<alien>/`` cannot redirect deletion here.
"""
import os
import shutil
import sys
from pathlib import Path


def _refuse(reason):
    print("clean: refusing to remove build: " + reason, file=sys.stderr)
    return 1


def main():
    anchor = os.environ.get("PCE_CLEAN_ANCHOR", "")
    words = os.environ.get("PCE_CLEAN_WORDS", "")
    ml_origin = os.environ.get("PCE_CLEAN_ML_ORIGIN", "")
    if ml_origin != "file":
        return _refuse(
            "MAKEFILE_LIST origin is not provably make-read "
            "(PCE_CLEAN_ML_ORIGIN=" + ml_origin + "; command-line or -e "
            "MAKEFILE_LIST overrides are unsupported)"
        )
    if words != "1":
        return _refuse(
            "owning Makefile is ambiguous "
            "(PCE_CLEAN_WORDS=" + words + "; checkout paths with spaces "
            "or multiple -f makefiles are unsupported)"
        )
    if not anchor:
        return _refuse("PCE_CLEAN_ANCHOR is empty (nothing attributable)")
    if "$" in anchor or "\n" in anchor or "\r" in anchor:
        return _refuse(
            "anchor is not provably exact (contains '$' or a newline, "
            "which make expands before export)"
        )
    root = Path(anchor)
    if not root.is_absolute():
        return _refuse("anchor is not absolute: " + anchor)
    if root.resolve() == Path("/"):
        return _refuse("anchor resolves to / (nothing deletable there)")
    if not (root / "Makefile").is_file():
        return _refuse("anchor does not contain this Makefile: " + anchor)
    target = root / "build"
    if target.is_symlink():
        return _refuse("build is a symlink (refusing to follow it): " + str(target))
    if target.is_dir():
        shutil.rmtree(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
