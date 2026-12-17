# $42 MA_DIV16S normal-DEV bank4 real-core evidence (PR #1254)

Sanitized output of two real-Geargrafx runs on the pinned core
(`0a74ecf7398a798f8b426818518ef0147fc6eced`), pinned cc65
(`71746c829e77f74c2b601a7d16821170c2610df3`), on top of
`863d84769f56f5231ea4af28c934e5e2afcd3750` plus the PR #1254 review fixes
(the DEV-path ROM bytes are unchanged by those test/doc edits).

- `div16s-evidence.json`:
  `python3 tests/integration/geargrafx_dev_div16s.py --rom build/debug/bios-dev/dev-only-not-compatible-syscard3.pce`
  -- PASS 22 cases (20 at caller SP `$FF`, 2 at the caller SP `$11`
  boundary; dispatcher entry `S >= $0D`, body entry `S >= $07`), with
  quotient, remainder, P (C/Z/I/D/V/N exact, T=0, B ignored), Y, SP and
  MPR1/MPR7 checked. The no-CLD mutant was rejected 3/3 and the 11
  arithmetic mutants 11/11 (including 3 divide-by-zero mutants). The
  evidence records the exact DEV ROM `rom_sha256`
  `432246d178cac63230426aa10b94a6605bd0d87faa872f9c372ca0620cad379f`.
- `multibank42-evidence.json`:
  `python3 tests/integration/geargrafx_multibank_42.py --all` -- PASS,
  17 cases, no failures, MPR6 restored to the caller value, the `$43`
  shared-tail cases pass, and the pre-fix `$210A/$210B` RED variant is
  detected as an MPR6-restore leak. It was run with the review edits
  uncommitted, so its `git.clean` field is false; the trusted experimental
  ROM is bound by `trusted_sha256`
  `85d462e925d77b2a00a8def7572838be1e54a461ea6ca19e79bf4ab7100a2999`.

This is synthetic-fixture evidence on the pinned core, not physical
hardware behavior and not commercial-game compatibility. The `$42` ABI
stays UNVERIFIED (`DEV_CALLABLE 0`, reference JSR 0/81), `approval` is
null and `release_eligible` is false. T=1 entry and IRQ/NMI reentrancy
across the MPR6 window remain UNVERIFIED (#1024).
