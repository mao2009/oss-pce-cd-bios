# Real-core verification: PR #1219 ($44 MA_SQRT in experimental bank5)

- HEAD SHA: 3ad277c407fd57d3457fa342e5f37f90f219d4f6
- Branch: feat/1020-multibank-migration
- ROM: build/debug/bios-dev-multibank/dev-multibank-experimental-not-compatible.pce
- ROM SHA-256: 27e7d8d73867f5cccbf12d100c97986bf5d13b7762a26cf9cd1d1a5f9f65938e
- Pinned tools: cc65 71746c829e77f74c2b601a7d16821170c2610df3; Geargrafx b49ae82a012eade566d72e9d61c9d95a5caa4da3

Exact command:
```
TOOLS_DIR=/tmp/oss-pce-cd-bios-tools-1000 GEARGRAFX_CORE=/tmp/oss-pce-cd-bios-tools-1000/geargrafx-b49ae82a012eade566d72e9d61c9d95a5caa4da3/platforms/libretro/geargrafx_libretro.so \
timeout 1200 python3 tests/integration/geargrafx_dev_sqrt.py \
  --rom build/debug/bios-dev-multibank/dev-multibank-experimental-not-compatible.pce
```
(Build step: `TOOLS_DIR=... timeout 600 python3 tools/build_multibank_experimental.py --mode debug`)

Result: PASS (exit 0). All normal/boundary/P-flag/N-Z cases passed; A/X=isqrt(input); Y, SP restored; MPR1 and MPR7 preserved (measured); MPR6 preservation is structural (far_call.inc); P bit values are core-specific (partial PLP) and are not asserted as preservation-confirmed.

Evidence JSON: docs/evidence/1219-realcore-sqrt/evidence.json (42 cases recorded).

Scope/limits: DEV diagnostic only; not System Card ABI compatibility; not exhaustive 65536 inputs (covered by Python mirror tests/host/test_ma_sqrt_dev.py); sentinel stack-range check not applied to the multibank dispatcher (stack usage differs from bank0); no ABI promotion.
