# Host Python dependency audit

`requirements-host.txt` is the only host Python dependency list. It is used by
the `host-tests`, the aggregate `verify` step and the nightly host run, all on
`ubuntu-24.04` x86_64 with the distribution CPython 3.12.

This record exists because the list was previously pinned by version only
(Issue #1305 / F5). It is now hash-locked and installed with
`--require-hashes`.

## Pins

| Requirement | Version | Why this version |
| :-- | :-- | :-- |
| `cryptography` | 41.0.7 | The version the host suite has been verified against. Only the Ed25519 verify primitive is used (`approval.py`). |
| `cffi` | 1.17.1 | The `cryptography` runtime dependency on CPython; pinned so `--require-hashes` has no unpinned dependency. |
| `pycparser` | 2.22 | The `cffi` runtime dependency; pure Python. |
| `PyYAML` | 6.0.1 | Used by the tooling that reads the repository's YAML manifests. |

The exact pins are asserted by
`tests/host/test_refobs_host_dependencies.py`.

## Hashes

Each `--hash=sha256:...` value is the digest published in the PyPI JSON
metadata for that release, for the artifacts the ubuntu-24.04 x86_64 runner can
install under CPython 3.12:

- `cryptography` 41.0.7: the `cp37-abi3` manylinux x86_64 wheels
  (`manylinux_2_17` and `manylinux_2_28`; both are listed because pip's tag
  preference depends on the host glibc).
- `cffi` 1.17.1: the `cp312` manylinux x86_64 wheel.
- `pycparser` 2.22: the `py3-none-any` wheel.
- `PyYAML` 6.0.1: the `cp312` manylinux x86_64 wheel.

A source distribution is deliberately **not** hashed: if no listed wheel
matches (different Python version, different platform, a re-uploaded artifact),
the install fails loudly instead of building an unreviewed artifact. Extending
the list to another runner means adding that runner's wheel hashes in the same
change.

## Audit notes

- `--require-hashes` is a global option in the file, so every install path
  enforces it, including the venv and the `--user` installs in CI.
- No dependency is unhashed or unpinned; `pip` cannot resolve a new transitive
  dependency at install time.
- `cryptography` 41.0.7 is not the newest release. Retaining it is deliberate:
  it is the tested pin, and an upgrade must be a separate change that installs
  the new wheel, re-runs the full host suite and updates these hashes. This
  record makes the pin visible instead of silently stale.
- The repository does not vendor these packages, and no private key or media
  is involved in this audit.
