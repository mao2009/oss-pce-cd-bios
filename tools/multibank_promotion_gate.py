"""Machine-checkable promotion conditions for multibank -> normal DEV (Refs #1025 #1020).

Assesses whether a multibank manifest + map + (optional) execution evidence
satisfy the canonical promotion preconditions. This gate NEVER promotes
anything itself: a ready assessment means MATERIALS_COMPLETE at most, and the
actual promotion is a separate PR with owner approval when evidence exists.
Genuine ABI/release gates (VERIFIED 0/81, DEV_CALLABLE 0, JSR permitted 0/81,
release_eligible false, ABI UNVERIFIED) are pinned here and can never be
cleared by this gate.

Fail-closed, explicit ValueError-free assessor: assess_promotion returns
{"ready": bool, "blockers": [...], "abi_release_guarded": True, "readiness": ...}.
No assert usage so `python -O` cannot disable the gate.

Evidence binding (W4-05/W4-06): self-reported manifest_link commit_match /
tree_match flags are NEVER trusted on their own. Every flag must agree with
recomputed equality over real SHAs (manifest source_sha/source_tree/rom_sha256
vs provenance git commit/tree vs provenance rom/probe hashes). Hollow evidence
such as {"provenance": {"manifest_link": {"commit_match": true,
"tree_match": true}}, "cases": [{}]} is refused: per-bank / probe / runner /
variant hashes, manifest-vs-evidence mode match, canonical clean-tree state,
pinned toolchain correspondence, required-case completeness + per-case
results, explicit failure info, and caller-map == canonical-map equality are
all re-verified here. Rule implementations delegate to the canonical
verifiers (verify_multibank_manifest / verify_multibank_map /
link_execution_evidence shape) so this gate cannot diverge from the
build/harness placement checks.
"""
from __future__ import annotations

PROFILE_ID = "multibank-experimental"

# Canonical real-core case set, mirroring tests/integration/geargrafx_multibank_3f.py:
# CASES (7) with y=Y_PRESET sp=0xFF, plus mb-y00, plus two mbsp variants.
_Y_PRESET = 0x56
_BASE_CASES = ((0x00, 0x00), (0x00, 0xFF), (0x01, 0xFF), (0x12, 0x34),
               (0x80, 0x80), (0xFF, 0xFF), (0x10, 0x10))
REQUIRED_EVIDENCE_CASES = frozenset(
    {(a, x, _Y_PRESET, 0xFF) for (a, x) in _BASE_CASES}
    | {(0x12, 0x34, 0x00, 0xFF),
       (0x25, 0x5B, _Y_PRESET, 0x0D),
       (0x25, 0x5B, _Y_PRESET, 0x80)}
)


def _is_hex40(value) -> bool:
    if not isinstance(value, str) or len(value) != 40:
        return False
    try:
        int(value, 16)
    except ValueError:
        return False
    return value == value.lower()


def _is_hex64(value) -> bool:
    if not isinstance(value, str) or len(value) != 64:
        return False
    try:
        int(value, 16)
    except ValueError:
        return False
    return value == value.lower()


def _is_byte(value) -> bool:
    if isinstance(value, bool):
        return False
    return isinstance(value, int) and 0 <= value <= 0xFF


def _expected_product(a: int, x: int) -> tuple[int, int]:
    product = (a & 0xFF) * (x & 0xFF)
    return (product & 0xFF, (product >> 8) & 0xFF)


def _expected_p(a: int) -> int:
    return 0x04 | 0x08 | 0x01 | (0x80 if (a & 0x80) else 0) | (0x02 if a == 0 else 0)


def _check_cases(cases) -> tuple[list[str], set]:
    """Validate per-case shape + results. Returns (blockers, seen_keys)."""
    blockers: list[str] = []
    seen: set = set()
    if not isinstance(cases, list) or not cases:
        return (["evidence has no real-core cases"], seen)
    for idx, case in enumerate(cases):
        prefix = f"evidence case {idx}"
        if not isinstance(case, dict):
            blockers.append(f"{prefix} is not an object")
            continue
        case_ok = True
        for field in ("a", "x", "y", "sp"):
            if field not in case:
                blockers.append(f"{prefix} missing {field}")
                case_ok = False
            elif not _is_byte(case[field]):
                blockers.append(f"{prefix} {field} not a byte")
                case_ok = False
        if "observed" not in case or not isinstance(case.get("observed"), dict):
            blockers.append(f"{prefix} missing observed results")
            case_ok = False
        if not _is_hex64(case.get("variant_sha256")):
            blockers.append(f"{prefix} variant_sha256 missing or not 64-hex")
            case_ok = False
        if not case_ok:
            continue
        a = case["a"]
        x = case["x"]
        y = case["y"]
        sp = case["sp"]
        lo, hi = _expected_product(a, x)
        observed = case["observed"]
        for field in ("a", "x", "y", "sp"):
            if field not in observed:
                blockers.append(f"{prefix} observed missing {field}")
                case_ok = False
            elif not _is_byte(observed[field]):
                blockers.append(f"{prefix} observed {field} not a byte")
                case_ok = False
        if not case_ok:
            continue
        if observed["a"] != lo or observed["x"] != hi:
            blockers.append(
                f"{prefix} observed A/X ${observed['a']:02X}/${observed['x']:02X}"
                f" != product ${lo:02X}/${hi:02X} for inputs"
                f" A=${a:02X} X=${x:02X}")
        if observed["y"] != y:
            blockers.append(f"{prefix} observed Y ${observed['y']:02X} != input Y ${y:02X}")
        if observed["sp"] != sp:
            blockers.append(f"{prefix} observed SP ${observed['sp']:02X} != input SP ${sp:02X}")
        if "s20fe" in observed:
            if not _is_byte(observed["s20fe"]):
                blockers.append(f"{prefix} observed s20fe not a byte")
            elif observed["s20fe"] != 0xA5:
                blockers.append(f"{prefix} observed s20fe ${observed['s20fe']:02X} != $A5 sentinel")
        else:
            blockers.append(f"{prefix} observed missing s20fe sentinel")
        if "p" not in observed:
            blockers.append(f"{prefix} observed missing p")
        elif not _is_byte(observed["p"]):
            blockers.append(f"{prefix} observed p not a byte")
        elif (observed["p"] & 0xCF) != (_expected_p(a) & 0xCF):
            blockers.append(f"{prefix} observed P ${observed['p']:02X} mismatch")
        expected = case.get("expected")
        if expected is not None:
            if not isinstance(expected, dict):
                blockers.append(f"{prefix} expected is not an object")
            else:
                if expected.get("a") != lo or expected.get("x") != hi:
                    blockers.append(f"{prefix} expected A/X does not match product")
        seen.add((a, x, y, sp))
    missing = sorted(REQUIRED_EVIDENCE_CASES - seen)
    for key in missing:
        blockers.append(
            f"missing required case A=${key[0]:02X} X=${key[1]:02X}"
            f" Y=${key[2]:02X} SP=${key[3]:02X}")
    return (blockers, seen)


def assess_promotion(manifest: dict, map_dict: dict, evidence: dict | None = None) -> dict:
    """Return readiness for multibank -> normal DEV promotion.

    Blockers are machine-checkable strings; empty blockers means the
    materials are complete, NOT that promotion is approved (separate PR +
    owner approval required). abi_release_guarded is always True: genuine
    ABI/release gates are never cleared here. readiness is MATERIALS_COMPLETE
    when ready, else BLOCKED -- never VERIFIED, never a release claim.
    """
    blockers: list[str] = []
    if not isinstance(manifest, dict):
        return {"ready": False, "blockers": ["manifest is not an object"],
                "abi_release_guarded": True, "readiness": "BLOCKED"}
    if not isinstance(map_dict, dict):
        blockers.append("map is not an object")
        map_dict = {}
    # 1. Canonical git evidence (T1).
    if manifest.get("source_root_is_git_repo") is not True:
        blockers.append("non-git manifest: diagnostics-only, not canonical evidence")
    if not _is_hex40(manifest.get("source_sha")):
        blockers.append("source_sha missing or not 40-hex")
    if not _is_hex40(manifest.get("source_tree")):
        blockers.append("source_tree missing or not 40-hex")
    if manifest.get("working_tree_dirty") is not False:
        blockers.append("working tree not clean")
    # 2. Mode consistency (T2).
    if manifest.get("mode") not in ("debug", "release"):
        blockers.append("manifest mode invalid")
    run = manifest.get("run_conditions")
    if not isinstance(run, dict):
        blockers.append("run_conditions missing")
        run = {}
    else:
        if run.get("mode") not in ("debug", "release"):
            blockers.append("run_conditions.mode invalid")
        if manifest.get("mode") != run.get("mode"):
            blockers.append("manifest mode != run_conditions.mode")
        if run.get("profile") != PROFILE_ID:
            blockers.append("run_conditions.profile mismatch")
    if manifest.get("profile") != PROFILE_ID:
        blockers.append("manifest profile is not multibank-experimental")
    # 3. Provenance shape: pinned toolchain + per-bank SHAs + required inputs.
    if not _is_hex64(manifest.get("rom_sha256")):
        blockers.append("rom_sha256 missing or not 64-hex")
    if manifest.get("variant_sources_sha256") is not None:
        blockers.append("variant build: instrumented, not promotable")
    versions = manifest.get("tool_versions")
    if not isinstance(versions, dict) or not versions.get("ca65") or not versions.get("ld65"):
        blockers.append("tool_versions missing")
    else:
        pinned_rev = manifest.get("cc65_revision")
        if not _is_hex40(pinned_rev):
            blockers.append("cc65_revision missing or not 40-hex")
        else:
            for tool_name in ("ca65", "ld65"):
                text = versions.get(tool_name)
                if not isinstance(text, str) or not text.strip():
                    blockers.append(f"tool_versions[{tool_name}] missing")
                elif pinned_rev[:9] not in text:
                    blockers.append(
                        f"tool_versions[{tool_name}] does not report the pinned cc65 build ID")
    # 4. Multi-API map completeness (structural, machine-checked) + canonical equality.
    try:
        from build_multibank_experimental import verify_multibank_map
        if isinstance(map_dict, dict) and map_dict:
            verify_multibank_map(map_dict)
        else:
            blockers.append("map empty: multi-API completeness unverifiable")
    except ValueError as e:
        blockers.append(f"map incomplete: {e}")
    except Exception as e:  # pragma: no cover - import failure is a blocker, not a crash
        blockers.append(f"map verifier unavailable: {e}")
    # 4a. Per-bank SHA-256 fields: exactly the map's declared banks (bank0 plus
    # every used extra bank), each a 64-hex digest. Never bank0/bank1 only.
    try:
        from multibank_link import manifest_bank_sha_fields
        bank_fields = manifest_bank_sha_fields(map_dict)
    except (ValueError, ImportError) as e:
        blockers.append(f"per-bank SHA-256 fields unavailable: {e}")
        bank_fields = ()
    for bank_field in bank_fields:
        if not _is_hex64(manifest.get(bank_field)):
            blockers.append(f"{bank_field} missing or not 64-hex")
    overridden = manifest.get("overridden_slots")
    if isinstance(map_dict, dict) and isinstance(map_dict.get("slots"), dict):
        if not isinstance(overridden, list):
            blockers.append("overridden_slots missing")
        else:
            for slot_key in map_dict["slots"]:
                try:
                    slot_num = int(slot_key, 16)
                except ValueError:
                    blockers.append(f"map slot key not 2-hex: {slot_key!r}")
                    continue
                if slot_num not in overridden:
                    blockers.append(f"mapped slot {slot_key} not in overridden_slots")
    # 4b. Caller-passed map must equal the manifest-bound canonical map.
    try:
        from build_multibank_experimental import MAP_FILE as _CANON_MAP_FILE
        import json as _json
        canonical = _json.loads(_CANON_MAP_FILE.read_text(encoding="utf-8"))
        if not isinstance(map_dict, dict) or map_dict != canonical:
            blockers.append("caller map differs from canonical manifest-bound map (substitution refused)")
    except Exception as e:  # pragma: no cover - unreadable canonical map is a blocker
        blockers.append(f"canonical map unavailable: {e}")
    # 5. Structural verification must have passed: recompute via verifier.
    try:
        from build_multibank_experimental import (verify_multibank_manifest,
                                                  ROOT as _MB_ROOT,
                                                  PROFILE_ID as _MB_PROFILE_ID)
        verify_multibank_manifest(manifest, expected_profile=_MB_PROFILE_ID,
                                  root=_MB_ROOT, map_path=_CANON_MAP_FILE)
    except ValueError as e:
        blockers.append(f"structural provenance refused: {e}")
    except Exception as e:  # pragma: no cover
        blockers.append(f"provenance verifier unavailable: {e}")
    # 6. Execution evidence: bound real-core run, never self-reported flags alone.
    if evidence is None:
        blockers.append("no execution evidence supplied (promotion requires a bound real-core run)")
    elif not isinstance(evidence, dict):
        blockers.append("evidence is not an object")
    else:
        # 6a. Explicit failure info is required; missing is NOT ok.
        if "failures" not in evidence:
            blockers.append("evidence failures info missing (must be explicit empty list)")
        elif not isinstance(evidence.get("failures"), list):
            blockers.append("evidence failures is not a list")
        elif evidence.get("failures"):
            blockers.append(f"evidence reports failures: {evidence.get('failures')!r}"[:200])
        # 6b. Required-case completeness + per-case results.
        case_blockers, _seen = _check_cases(evidence.get("cases"))
        blockers.extend(case_blockers)
        # 6c. Provenance binding with recomputed SHA equality.
        prov = evidence.get("provenance")
        if not isinstance(prov, dict):
            blockers.append("evidence provenance missing (no real-core run bound to commit/tree)")
        else:
            git = prov.get("git")
            link = prov.get("manifest_link")
            rom = prov.get("rom")
            tools = prov.get("tools")
            prov_run = prov.get("run")
            prov_probe = prov.get("probe_sha256")
            if not isinstance(git, dict):
                blockers.append("evidence provenance git state missing")
                git = {}
            else:
                if not _is_hex40(git.get("commit")):
                    blockers.append("evidence git commit missing or not 40-hex")
                if not _is_hex40(git.get("tree")):
                    blockers.append("evidence git tree missing or not 40-hex")
                if git.get("clean") is not True:
                    blockers.append("evidence git tree not clean")
            if not isinstance(link, dict):
                blockers.append("evidence manifest_link missing")
                link = {}
            # Real commit/tree/ROM equality, recomputed here (flags alone untrusted).
            manifest_sha = manifest.get("source_sha")
            manifest_tree = manifest.get("source_tree")
            manifest_rom = manifest.get("rom_sha256")
            recomputed_commit = (
                _is_hex40(manifest_sha) and _is_hex40(git.get("commit"))
                and manifest_sha == git.get("commit")
                and link.get("source_sha") == manifest_sha)
            recomputed_tree = (
                _is_hex40(manifest_tree) and _is_hex40(git.get("tree"))
                and manifest_tree == git.get("tree")
                and link.get("source_tree") == manifest_tree)
            if link.get("commit_match") is not True:
                blockers.append("evidence commit not linked")
            if link.get("tree_match") is not True:
                blockers.append("evidence tree not linked")
            if not recomputed_commit:
                blockers.append("evidence commit SHA mismatch (recomputed, flags untrusted)")
            if not recomputed_tree:
                blockers.append("evidence tree SHA mismatch (recomputed, flags untrusted)")
            if link.get("rom_sha256") != manifest_rom:
                blockers.append("evidence ROM SHA-256 mismatch (manifest_link vs manifest)")
            for bank_field in bank_fields:
                if link.get(bank_field) != manifest.get(bank_field):
                    blockers.append(f"evidence {bank_field} mismatch (manifest_link vs manifest)")
            # ROM record: trusted must equal manifest, supplied must equal trusted.
            if not isinstance(rom, dict):
                blockers.append("evidence rom record missing")
            else:
                if rom.get("trusted_sha256") != manifest_rom:
                    blockers.append("evidence trusted ROM SHA-256 mismatch (provenance rom vs manifest)")
                if not _is_hex64(rom.get("trusted_sha256")):
                    blockers.append("evidence trusted ROM SHA-256 missing or not 64-hex")
                if not _is_hex64(rom.get("supplied_sha256")):
                    blockers.append("evidence supplied ROM SHA-256 missing or not 64-hex")
                elif rom.get("supplied_sha256") != rom.get("trusted_sha256"):
                    blockers.append("evidence supplied ROM differs from trusted ROM")
                if rom.get("supplied_is_trusted") is not True:
                    blockers.append("evidence supplied ROM not trusted (supplied_is_trusted != True)")
            # Per-bank evidence: top-level bank_shas must match manifest.
            bank_shas = evidence.get("bank_shas")
            if not isinstance(bank_shas, dict):
                blockers.append("evidence bank_shas missing (per-bank hashes required)")
            else:
                for bank_field in bank_fields:
                    if not _is_hex64(bank_shas.get(bank_field)):
                        blockers.append(f"evidence {bank_field} missing or not 64-hex")
                    elif bank_shas.get(bank_field) != manifest.get(bank_field):
                        blockers.append(f"evidence {bank_field} mismatch (bank_shas vs manifest)")
            # Probe hashes: mandatory 64-hex, top-level must agree.
            if not _is_hex64(prov_probe):
                blockers.append("evidence probe SHA-256 missing or not 64-hex (fail-closed)")
            top_probe = evidence.get("probe_sha256")
            if not _is_hex64(top_probe):
                blockers.append("evidence top-level probe SHA-256 missing or not 64-hex")
            elif _is_hex64(prov_probe) and top_probe != prov_probe:
                blockers.append("evidence probe SHA-256 mismatch (top-level vs provenance)")
            # Runner hash: mandatory 64-hex, top-level must agree, must match the
            # trusted canonical runner script/source used (distinct from probe).
            prov_runner = prov.get("runner_sha256")
            if not _is_hex64(prov_runner):
                blockers.append("evidence runner SHA-256 missing or not 64-hex (fail-closed)")
            top_runner = evidence.get("runner_sha256")
            if not _is_hex64(top_runner):
                blockers.append("evidence top-level runner SHA-256 missing or not 64-hex")
            elif _is_hex64(prov_runner) and top_runner != prov_runner:
                blockers.append("evidence runner SHA-256 mismatch (top-level vs provenance)")
            expected_runner_sha = None
            try:
                from build_multibank_experimental import ROOT as _MB_ROOT
                runner_path = _MB_ROOT / "tests" / "integration" / "geargrafx_multibank_3f.py"
                import hashlib as _hashlib
                expected_runner_sha = _hashlib.sha256(runner_path.read_bytes()).hexdigest()
            except Exception as e:  # pragma: no cover - unreadable canonical runner is a blocker
                blockers.append(f"canonical runner unavailable: {e}")
            if expected_runner_sha is not None and _is_hex64(prov_runner):
                if prov_runner != expected_runner_sha:
                    blockers.append("evidence runner SHA-256 mismatch (stale or untrusted runner evidence)")
            if expected_runner_sha is not None and _is_hex64(top_runner):
                if top_runner != expected_runner_sha:
                    blockers.append("evidence top-level runner SHA-256 mismatch (stale or untrusted runner evidence)")
            # Top-level ROM SHAs, when present, must agree; hollow omissions caught
            # via the provenance rom record above, but a present mismatch is refused.
            for field in ("trusted_sha256", "supplied_sha256"):
                top_val = evidence.get(field)
                if top_val is not None and isinstance(rom, dict):
                    if top_val != rom.get(field):
                        blockers.append(f"evidence top-level {field} mismatch (vs provenance rom)")
            # Mode match: manifest vs evidence vs provenance run.
            prov_mode = prov_run.get("mode") if isinstance(prov_run, dict) else None
            if not isinstance(prov_run, dict):
                blockers.append("evidence provenance run record missing")
            else:
                if prov_mode != manifest.get("mode"):
                    blockers.append("evidence run mode mismatch (provenance run vs manifest)")
                if prov_mode != run.get("mode"):
                    blockers.append("evidence run mode mismatch (provenance run vs run_conditions)")
            top_mode = evidence.get("mode")
            if top_mode is not None and top_mode != manifest.get("mode"):
                blockers.append("evidence mode mismatch (top-level vs manifest)")
            # Canonical clean-tree on both sides.
            if manifest.get("working_tree_dirty") is not False or git.get("clean") is not True:
                if "evidence git tree not clean" not in blockers and "working tree not clean" not in blockers:
                    blockers.append("provenance requires a clean tree (manifest and harness agree)")
                elif git.get("clean") is not True and "evidence git tree not clean" not in blockers:
                    blockers.append("evidence git tree not clean")
            # Pinned toolchain correspondence.
            pinned = manifest.get("cc65_revision")
            pinned_evidence = None
            actual = None
            if isinstance(tools, dict):
                pinned_evidence = tools.get("pinned")
                actual = tools.get("actual")
                if isinstance(pinned_evidence, dict):
                    if pinned_evidence.get("cc65") != pinned:
                        blockers.append("evidence pinned cc65 mismatch (provenance vs manifest)")
                    if not _is_hex40(pinned_evidence.get("cc65")):
                        blockers.append("evidence pinned cc65 missing or not 40-hex")
                else:
                    blockers.append("evidence pinned toolchain record missing")
                if not isinstance(actual, dict):
                    blockers.append("evidence actual toolchain record missing")
                    actual = {}
            else:
                blockers.append("evidence toolchain record missing")
                actual = {}
            if isinstance(actual, dict):
                for tool_name in ("ca65", "ld65"):
                    text = actual.get(tool_name)
                    if not isinstance(text, str) or not text.strip():
                        blockers.append(f"evidence actual {tool_name} version missing")
                    elif isinstance(pinned, str) and pinned[:9] not in text:
                        blockers.append(
                            f"evidence actual {tool_name} does not report the pinned cc65 build ID")
                if not isinstance(actual.get("python"), str) or not actual.get("python"):
                    blockers.append("evidence actual python version missing")
                if not isinstance(actual.get("platform"), str) or not actual.get("platform"):
                    blockers.append("evidence actual platform missing")
                if isinstance(run, dict):
                    if run.get("python") != actual.get("python"):
                        blockers.append("evidence python mismatch (run_conditions vs actual)")
                    if run.get("platform") != actual.get("platform"):
                        blockers.append("evidence platform mismatch (run_conditions vs actual)")
                if isinstance(prov_run, dict):
                    if prov_run.get("python") != actual.get("python"):
                        blockers.append("evidence python mismatch (provenance run vs actual)")
                    if prov_run.get("platform") != actual.get("platform"):
                        blockers.append("evidence platform mismatch (provenance run vs actual)")
    # 7. Genuine ABI/release gates: never promoted by this lane.
    if manifest.get("abi") != "UNVERIFIED":
        blockers.append("abi must stay UNVERIFIED")
    if manifest.get("release_eligible") not in (None, False):
        blockers.append("release_eligible must stay false")
    if isinstance(map_dict, dict) and map_dict.get("profile") == "dev":
        blockers.append("map already claims normal DEV profile (promotion is a separate PR)")
    ready = not blockers
    return {"ready": ready, "blockers": blockers, "abi_release_guarded": True,
            "readiness": "MATERIALS_COMPLETE" if ready else "BLOCKED"}
