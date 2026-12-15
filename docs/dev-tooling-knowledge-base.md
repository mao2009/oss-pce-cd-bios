# Dev tooling: pinned knowledge-base-rs and a read-only MCP pilot (#1238)

Optional developer tooling only. The BIOS build, CI gates and release
eligibility do **not** depend on anything in this document; nothing here is
consumed by `Makefile`, `src/` or `spec/`. Canonical project knowledge stays in
`docs/`, `spec/`, `tools/` and `tests/`; the pilot store is a disposable copy
for evaluation, not a replacement or a migration.

## 1. Pinned upstream

| Field | Value |
| --- | --- |
| Repository | `https://github.com/mao2009/knowledge-base-rs` |
| Pinned commit | `a30b3b6a6160667f9a54bc2aefa94fe301807385` (`refs/heads/main` at registration time) |
| License | MIT (`LICENSE` upstream) |
| Rust | `rust-version = 1.70` (`Cargo.toml` workspace) |
| Lockfile | `Cargo.lock` is committed upstream, so a locked build is reproducible |

Verify the pin before building:

```sh
git ls-remote https://github.com/mao2009/knowledge-base-rs refs/heads/main
git clone https://github.com/mao2009/knowledge-base-rs kb-src
git -C kb-src checkout a30b3b6a6160667f9a54bc2aefa94fe301807385
git -C kb-src rev-parse HEAD   # must print the pinned SHA
```

## 2. Build and install

```sh
cd kb-src
cargo build --locked --release
# binaries: target/release/kb, target/release/kb-mcp, target/release/knowledge-base
```

`--locked` is used because upstream ships `Cargo.lock`; do not regenerate or
commit a lockfile into the upstream tree. Install by copying `kb` and `kb-mcp`
from `target/release/` into a developer-local prefix on `PATH`. No vendored
binaries or upstream sources are stored in this repository.

## 3. Verified CLI surface (observed, `kb 0.1.0` / `kb-mcp 0.1.0`)

`kb --help` subcommands: `init`, `add`, `get`, `list`, `search`, `update`,
`verify`, `dispute`, `invalidate`, `supersede`, `validate`, `reindex`,
`export`, `import`. Global options: `--root <ROOT>` (default `.`),
`--format text|json`.

`kb-mcp --help` options: `--root <ROOT>`, `--read-only`.

The older explainability CLI in the same workspace is `knowledge-base`
(`init`, `validate`, `coverage`, `list`, `explain`, `evidence`, `impact`,
`verify-answers`); it is not used by this pilot.

## 4. Verified MCP tools (`tools/list` over stdio)

Nine tools were observed live, matching the upstream README's count:

| Tool | Purpose | Write |
| --- | --- | --- |
| `search_knowledge` | substring search (query, kind, status, project, tag, limit) | no |
| `get_knowledge` | read one record by id | no |
| `list_knowledge` | list with kind/status/project/tag filters | no |
| `add_knowledge` | add a record (id, kind, title required) | **yes** |
| `update_knowledge` | edit a live record (optional `if_generation`) | **yes** |
| `get_related_knowledge` | record plus related/evidence/referencing entries | no |
| `get_project_context` | project-filtered summary | no |
| `get_known_failures` | records of kind `failure` | no |
| `get_verified_decisions` | verified records of kind `decision` | no |

Transport is line-delimited JSON-RPC 2.0 on stdio (`initialize`,
`notifications/initialized`, `tools/list`, `tools/call`). Tool names and
schemas were read from the live server, not from the README.

## 5. Isolated store

The store location is a CLI option (`--root`), not an environment variable, so
always pass an explicit isolated directory; never point it at a shared or
home-directory store:

```sh
KB=/path/to/isolated-kb-store
kb --root "$KB" init
```

Layout: `$KB/.kb/knowledge/<ID>.md` (canonical), `$KB/.kb/index.json`
(regenerable) and `$KB/.kb/lock`.

## 6. Read-only Agent configuration example

`--read-only` refuses the two write tools while every read tool keeps working:

```json
{
  "mcpServers": {
    "kb-readonly": {
      "command": "kb-mcp",
      "args": ["--root", "/path/to/isolated-kb-store", "--read-only"]
    }
  }
}
```

Give an agent a read-only server when it only needs to consult knowledge. Use
a separate, non-`--read-only` server (or the `kb` CLI) for the rare reviewed
write.

## 7. Read-only / write separation (observed)

- Read-only server: `search_knowledge`, `get_knowledge`,
  `get_related_knowledge`, `get_project_context`, `get_known_failures` and
  `get_verified_decisions` all returned data; `add_knowledge` returned
  JSON-RPC error `-32602` `tool 'add_knowledge' is disabled in --read-only mode`.
  **PASS**
- Write-enabled server: `add_knowledge` created a record at generation 0 and
  `update_knowledge` moved it to generation 1. **PASS**
- Stale write: a second `update_knowledge` with `if_generation: 0` was rejected
  with `generation conflict ... expected 0, found 1`. **PASS**

## 8. Conflict policy

Writes take the `.kb/lock` lockfile and persist atomically (temp file plus
rename); `generation` is the optimistic-concurrency guard and
`--if-generation N` makes a mismatch an error (last writer never silently
wins).

Observed two-writer race on one record (both started at generation 0, same
`--if-generation 0`): one writer was accepted (generation 1) and the other was
rejected with `store locked`. So the second writer is rejected either by the
lock (contended) or by the generation check (stale after the first commit);
both paths were observed.

## 9. Secret exclusion

The store refuses secret-like content on `add`/`update`/`verify` unless
`--allow-secrets` is passed: token prefixes (`AKIA`, `ghp_`, `xoxb-`, ...),
key names (`api_key`, `client_secret`, ...), PEM markers and
`password = ...` assignments. Observed:
`secret-like content detected in record 'SECRET-PROBE': re-run with
--allow-secrets to override` (dummy value used). Do not pass `--allow-secrets`
for project knowledge.

Do not register `./rom/` content, commercial media, firmware, saves, secrets
or non-public operational information. This pilot used only material already
published in this repository.

## 10. Pilot knowledge set

Nine entries were registered in a throwaway isolated store from already-public
canonical sources, all with project `oss-pce-cd-bios` and evidence commit
`23a349859ba81cb00c07b28e4bd9ad0487be450b` (the baseline of the observation).
Each body records the original source document, Issue/PR reference, evidence
commit, observation environment, verification status, open questions and
related knowledge in explicit sections.

| ID | Kind | Original source | Issue/PR | Environment | KB status | Open question |
| --- | --- | --- | --- | --- | --- | --- |
| `SRC-DEPS-PINS` | fact | `tools/dependencies.json` | — | host read | unverified | are all pins still fetchable |
| `EMU-GEARGRAFX-PIN` | fact | `tools/dependencies.json`, `docs/geargrafx.md` | #119, #103 | emulator (pinned core) | verified (provenance only) | core behaviour limits |
| `API-EX-GETVER-30` | contract | `spec/api_contracts.json` slot 30 | #173 | source review | unverified | System Card X/A return values |
| `DEV-CD-READ-SLOT03` | contract | `spec/dev_implementations.json` slot 3 | #188, #389 | host/schema | unverified | callee ABI R4/R5/R7/R9/R10/R11/R12 |
| `BB-CASE-RESULT-STATES` | contract | `docs/1059-blackbox-case-result-states.md` | #1059 | host-only | unverified | per-slot BB state |
| `BANK-MAP-MULTIBANK` | contract | `docs/1020-multibank-formal.md`, `spec/multibank_map*.json` | #1020, #1021, #1106 | build layout | unverified | promotion of experimental slots |
| `OWNER-MULTIBANK-FIRST` | decision | `AGENTS.md` | — | policy text | unverified | none |
| `SAFETY-ST-BOUNDARY` | limitation | `docs/173-safety-monitor-limits.md` | #173, #365, #366, #367, #459 | pinned core (synthetic ROM) | unverified | pre-write blocking without hooks |
| `INV-365-ARBITRARY-PC` | observation | `docs/research/365-arbitrary-pc-reverify-04922be2.md` | #365 | pinned core, synthetic ROM | verified (provenance only) | general interception |

No entry is of kind `failure`, and no `decision` entry is verified, so
`get_known_failures` and `get_verified_decisions` correctly returned `[]` in
the pilot store.

A KB `verified` status means the cited evidence was checked for provenance.
It is **not** ABI VERIFIED, not hardware confirmation, and it does not change
`release_eligible` or any ALLOW/DENY gate.

## 11. Uninstall, disable, removal

- Disable for a session: stop using the MCP server entry; the store is inert
  on disk.
- Remove the tooling: delete the `kb`/`kb-mcp` binaries from the install
  prefix, and delete the source checkout.
- Remove the store: `rm -rf "$KB"` after confirming `$KB` is the isolated
  directory (it contains only `.kb/`). The pilot store was removed after the
  evidence above was captured; no knowledge data was committed.
- Rollback of this repository change: revert the documentation commit on the
  branch; no build input, CI workflow or BIOS source is touched.

## 12. Constraint and residual risk

- Upstream is pre-release (`0.1.0`); CLI flags and MCP tool schemas may change.
  Re-verify `tools/list` against the pinned SHA before relying on tool names.
- The pin is a moving-branch snapshot; re-pin deliberately and record the new
  SHA rather than tracking `main`.
- The MCP server is line-delimited stdio only; do not expose it over a network
  transport.
- The store is local-only; there is no authentication, so `--read-only` is a
  tool-level guard, not a security boundary against a process with filesystem
  access to `$KB`.
- No BIOS build or test depends on this tooling, so there is no effect on
  Required CI or safety gates.
