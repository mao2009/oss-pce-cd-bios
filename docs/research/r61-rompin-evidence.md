# Round61 ROM pin evidence (PR #1340 convergence, CR60-04)

Target SHA: 16b38e3eace0a2c5673d028cf395462a32b43aeb (+ Round61 lane commits
that do not change ROM code bytes; bank0.cfg comment-only).
Toolchain: pinned cc65 71746c829e77f74c2b601a7d16821170c2610df3 via
`make setup` (/tmp/oss-pce-cd-bios-tools-1000 cache).
Default DEV ROM sha256 (build/debug/bios-dev/dev-only-not-compatible-syscard3.pce):
54d22dc93625abb94989a8854cc6fde3d18ea32c812113bb2c1919af11294999
bank0 used 5698/8192, headroom_to_overlay 49 B (below the 62 B reserve --
Owner capacity decision, see docs/02-cd-base-dev-contract.md section 4).

Method: tools/rom_pins.py build_entry per spec/rom_pins.json entry
(= `python3 tools/build_rom.py --mode debug` then per-entry builder for
default-ipl-loader sel=0x0109 / g5_ipl_loader variants). Candidate values
below are byte-identical to the Round60-S generation at the same ROM code.

All 18 candidates DIFFER from the currently approved pins. The intended
delta is PR #1340's linked slot_02 DEV override (and its knock-on FALLBACK
layout shift of -5 for later stub addresses, e.g. api_unimplemented
$E227 -> $E222); no other ROM-code delta was introduced by Round60/61
G5 patch fixes (patch windows produce the same JMP+NOP bytes as before).
Re-pin requires explicit Owner approval (O-02); this document proposes,
does not enact, the values.

```
default-ipl-loader 7fdfdfcff70810b217cd0476ff95dd62db5c9713820b4797a315f15577765105 DIFFERS-FROM-PIN
g5-stub-default/stub-stub-stub-stub 1183271eee5a02140c7d59efcaeaca431a25fed75e4a72ec865d8614b4013c2c DIFFERS-FROM-PIN
g5-stub-default/stub-stub-stub-experimental 7ebe4fc48791740bc5202b03421af4bb086b81be492d42c8f2c5bf7c81067a3a DIFFERS-FROM-PIN
g5-stub-default/stub-stub-experimental-stub 46b42050dfe087d5233d3f97a173ab6ed96fdf644f7cc97a7da5ef9712fd0d7f DIFFERS-FROM-PIN
g5-stub-default/stub-stub-experimental-experimental 5097dbc91d85b97fea699f06602ccd995b7572dbc1a9cbd1ff369c029c04c5ad DIFFERS-FROM-PIN
g5-stub-default/stub-experimental-stub-stub 8b8e81ab54a9276b08f75bd55e40f93be7a235358a202afacd1406896e09166e DIFFERS-FROM-PIN
g5-stub-default/stub-experimental-stub-experimental 6a249b30af2d15ad1f38e102f9aeb0cdcd1489b5df3bc4e5f6f72320b2037153 DIFFERS-FROM-PIN
g5-stub-default/stub-experimental-experimental-stub c87e0bc7b49e1f8d35cbee7255c65059d3f441076f39cb521ce0134031c94cc0 DIFFERS-FROM-PIN
g5-stub-default/stub-experimental-experimental-experimental 62955320936ee9acdeab6b7107021c88bf454e3406a7645668609e98ed719e9e DIFFERS-FROM-PIN
g5-stub-default/experimental-stub-stub-stub 42d07ca138ab09c1dddce017aa3e2156f1f3d23043b39d816e8144123e68be15 DIFFERS-FROM-PIN
g5-stub-default/experimental-stub-stub-experimental 4eefd394f6ff1b889c90485eeabf8dbe4991a01430d0930ff0fd6aa60c9a09c8 DIFFERS-FROM-PIN
g5-stub-default/experimental-stub-experimental-stub 6021c840ac807cd7a004c16dfc40b71f6f16d60bdeea8e0dba48d6d04c513a57 DIFFERS-FROM-PIN
g5-stub-default/experimental-stub-experimental-experimental a55e11910e21ee2cf4002e7481fae0d2592a0118a5428e7e9ac95a69d64b93e4 DIFFERS-FROM-PIN
g5-stub-default/experimental-experimental-stub-stub ad42c0cad622116d8f3e5158b4ac5554cdc27a3cd758059d62cfeae1c53cbec9 DIFFERS-FROM-PIN
g5-stub-default/experimental-experimental-stub-experimental c5fd1efa2792aaf5b2436dd0fa534028061598895cc521a7d3117186cadaaec1 DIFFERS-FROM-PIN
g5-stub-default/experimental-experimental-experimental-stub 16f061c77e80fe73ddb9e89c05547271417704dfd1ea67095f661bf15eb0f39e DIFFERS-FROM-PIN
g5-stub-default/experimental-experimental-experimental-experimental 22eeb85327ae9027998f454c3179d59d46b9f3efbea1137a9ddc3877f5223277 DIFFERS-FROM-PIN
g5-expg-full 1be9f822c1769e4eaa5246549f45e5494558a3d1ec8ec5a023fe305dfffdc2f5 DIFFERS-FROM-PIN
```

Reproduction: `make setup && make dev-rom`, then run build_entry for each
id above and sha256 the returned bytes; compare against this list.

## Round62 addendum (final HEAD after CR62-02 LOGO_CALL relocation)

LOGO_CALL now floats after OVERRIDES_HI (above the probe overlay). This
changes only the normal DEV image (and loaders built on it); G5 images do
not link the LOGO_CALL object, so all 17 G5 candidates above are unchanged
(re-measured byte-identical at the integrated HEAD). New values:

- default DEV ROM: ce1c5121d6aaceb354250487cd7e08ff1bf9a2c24fcf265c33ef46ebd1980ed6
  (was 54d22dc93625abb94989a8854cc6fde3d18ea32c812113bb2c1919af11294999)
- default-ipl-loader: 664c872fc81ca77fe74602e32f056203215fb328b4ce4d0f4ed86dde97b33f74
  (was 7fdfdfcff70810b217cd0476ff95dd62db5c9713820b4797a315f15577765105)

Headroom note: OVERRIDES extent itself is unchanged (49 B to the $E800
floor); the relocation fixes the LOGO_CALL placement contract (floor/logo/
E2 suites green) but the 62 B $47 tripwire (test_1020) still requires the
Owner capacity decision. No pin was changed.
