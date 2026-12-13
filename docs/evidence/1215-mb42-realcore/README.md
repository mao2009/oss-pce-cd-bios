# $42 MA_DIV16S real-core evidence (PR #1215)

Sanitized output of `tests/integration/geargrafx_multibank_42.py --all`
(Geargrafx `b49ae82a`, cc65 `71746c82`, experimental profile, debug mode) at
git commit `abf951c95096570e1f9d2af6f608e13047185412`, clean tree.

`evidence.json` records the git commit/tree (the SHA binding), the trusted ROM,
probe and runner SHA-256 values, every bank's SHA-256, all case results and the
RED variant detection. `failures` is empty. Only the absolute output path was
removed from `argv`.

This is synthetic-fixture evidence on the pinned core. It is not physical
hardware behavior, not commercial-game compatibility, and does not promote any
ABI state: reference JSR permitted 0/81, genuine ABI VERIFIED 0/81,
DEV_CALLABLE 0, `release_eligible=false`. The measured domain is I=1, D=1;
I=0/D=0 are in-contract but not measured here, and T=1 entry / IRQ reentrancy
across the MPR6 window remain UNVERIFIED (#1024).
