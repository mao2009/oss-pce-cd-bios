"""Machine-checkable promotion conditions for multibank -> normal DEV (Refs #1025 #1020).

Assesses whether a multibank manifest + map + (optional) execution evidence
satisfy the canonical promotion preconditions. This gate NEVER promotes
anything itself: a ready assessment means MATERIALS_COMPLETE at most, and the
actual promotion is a separate PR with owner approval when evidence exists.
Genuine ABI/release gates (VERIFIED 0/81, DEV_CALLABLE 0, JSR permitted 0/81,
release_eligible false, ABI UNVERIFIED) are pinned here and can never be
cleared by this gate.

Fail-closed, explicit ValueError-free assessor: assess_promotion returns
{"ready": bool, "blockers": [...], "abi_release_guarded": True}. No assert
usage so `python -O` cannot disable the gate.
"""
from __future__ import annotations

PROFILE_ID = "multibank-experimental"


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


def assess_promotion(manifest: dict, map_dict: dict, evidence: dict | None = None) -> dict:
    """Return readiness for multibank -> normal DEV promotion.

    Blockers are machine-checkable strings; empty blockers means the
    materials are complete, NOT that promotion is approved (separate PR +
    owner approval required). abi_release_guarded is always True: genuine
    ABI/release gates are never cleared here.
    """
    blockers: list[str] = []
    if not isinstance(manifest, dict):
        return {"ready": False, "blockers": ["manifest is not an object"],
                "abi_release_guarded": True}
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
    if not _is_hex64(manifest.get("bank0_sha256")):
        blockers.append("bank0_sha256 missing or not 64-hex")
    if not _is_hex64(manifest.get("bank1_sha256")):
        blockers.append("bank1_sha256 missing or not 64-hex")
    if manifest.get("variant_sources_sha256") is not None:
        blockers.append("variant build: instrumented, not promotable")
    versions = manifest.get("tool_versions")
    if not isinstance(versions, dict) or not versions.get("ca65") or not versions.get("ld65"):
        blockers.append("tool_versions missing")
    # 4. Multi-API map completeness (structural, machine-checked).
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
    # 5. Structural verification must have passed: recompute via verifier.
    try:
        from build_multibank_experimental import verify_multibank_manifest
        verify_multibank_manifest(manifest)
    except ValueError as e:
        blockers.append(f"structural provenance refused: {e}")
    except Exception as e:  # pragma: no cover
        blockers.append(f"provenance verifier unavailable: {e}")
    # 6. Execution evidence (when supplied): real-core run bound to commit/tree.
    if evidence is not None:
        if not isinstance(evidence, dict):
            blockers.append("evidence is not an object")
        else:
            prov = evidence.get("provenance")
            if not isinstance(prov, dict):
                blockers.append("evidence provenance missing (no real-core run bound to commit/tree)")
            else:
                link = prov.get("manifest_link", {}) if isinstance(prov.get("manifest_link"), dict) else {}
                if link.get("commit_match") is not True:
                    blockers.append("evidence commit not linked")
                if link.get("tree_match") is not True:
                    blockers.append("evidence tree not linked")
            cases = evidence.get("cases")
            if not isinstance(cases, list) or not cases:
                blockers.append("evidence has no real-core cases")
            if evidence.get("failures"):
                blockers.append("evidence reports failures")
    else:
        blockers.append("no execution evidence supplied (promotion requires a bound real-core run)")
    # 7. Genuine ABI/release gates: never promoted by this lane.
    if manifest.get("abi") != "UNVERIFIED":
        blockers.append("abi must stay UNVERIFIED")
    if manifest.get("release_eligible") not in (None, False):
        blockers.append("release_eligible must stay false")
    if isinstance(map_dict, dict) and map_dict.get("profile") == "dev":
        blockers.append("map already claims normal DEV profile (promotion is a separate PR)")
    return {"ready": not blockers, "blockers": blockers, "abi_release_guarded": True}
