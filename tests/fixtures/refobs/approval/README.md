# TEST_ONLY approval fixtures

These files exist only for `tests/host/test_refobs_approval.py`:

- `TEST_ONLY_owner_signing_seed.hex` -- deterministic Ed25519 seed for a
  throwaway test key. It is not an Owner key and must never sign a real
  approval.
- `test_owner_keys.json` -- registry containing only that test key.

The production registry is `tools/refobs/trust/owner_keys.json` and is empty.
Nothing here may be loaded as the production registry by default.
