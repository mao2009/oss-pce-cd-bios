#!/usr/bin/env python3
"""Generate spec/blackbox_contracts.json from canonical ledgers + BB overlay.

Derived (read-only, from canonical specs): slot id/name/entry, DEV/STUB
classification, dev_implementations state/abi_contract/approval, reference JSR
execution/release_eligible/hazard controls, api_contracts mapping/contract
presence.  BB-specific (from spec/blackbox_contract_overlay.json): verification
state, register/memory/side-effect/termination contracts, fixtures, tags, cost,
blocked reason, cases.

Deterministic: same inputs -> byte-identical JSON.  Fail-closed: unknown slots,
missing overlay entries, invalid states, or canonical drift fail generation.
"""
from __future__ import annotations

import argparse, json, re, sys
from pathlib import Path

from blackbox_case_result import (
    BLOCKED_ABI,
    BLOCKED_ENVIRONMENT,
    BLOCKED_IMPLEMENTATION,
    CASE_RESULT_STATES,
    LEDGER_ACCEPTED_STATES,
    MANIFEST_REQUIRED_STATES,
    PROMOTION_FLAGS,
    CaseResultError,
    validate_ledger_state,
)

ROOT = Path(__file__).resolve().parents[1]
SLOTS = ROOT / "spec/api_slots.json"
DEV = ROOT / "spec/dev_implementations.json"
CONTRACTS = ROOT / "spec/api_contracts.json"
JSR = ROOT / "spec/reference_jsr_gate.json"
OVERLAY = ROOT / "spec/blackbox_contract_overlay.json"
OUT = ROOT / "spec/blackbox_contracts.json"

BB_STATES = {
    "BB_UNTESTED",
    "BB_CONTRACT_DEFINED",
    "BB_DEV_BEHAVIOR_VERIFIED",
    "BB_SYNTHETIC_VERIFIED",
    "BB_STUB_STOP_VERIFIED",
    "BB_BLOCKED_ABI",
    "BB_BLOCKED_DEPENDENCY",
}
ALLOWED_FIXTURE = {"UNKNOWN", "NONE", "SYNTHETIC_CD", "RAM_PAYLOAD", "IPL_LOADER", "MULTIBANK_EXPERIMENTAL", "HOST_ONLY"}
ALLOWED_ENV = {"UNKNOWN", "HOST_ONLY", "GEARGRAFX_REAL_CORE", "GEARGRAFX_SYNTHETIC", "ANY"}
ALLOWED_COST = {"UNKNOWN", "LOW", "MEDIUM", "HIGH", "REAL_CORE"}
ALLOWED_CONTRACT = {"NONE", "DEV_OBSERVED", "SYNTHETIC_CONTRACT", "STUB_STOP_CONTRACT", "BLOCKED"}
ALLOWED_STATUS = {"UNKNOWN", "KNOWN", "PARTIAL", "NOT_APPLICABLE"}
# Ledger-accepted case result states (#1059) come from tools/blackbox_case_result.py:
# PASS/FAIL are modeled for runner evidence but require verified observation
# manifest binding, so the ledger rejects them until that binding exists.
ALLOWED_EVIDENCE_KINDS = {
    "REPO_STATIC", "DEV_HOST", "DEV_REAL_CORE", "SYNTHETIC_OBSERVED",
    "PURE_BIOS_OBSERVED", "TRACK_A_NATURAL", "TRACK_B_GATED_INVESTIGATION",
}
# Evidence kinds that can never by themselves justify BB_*_VERIFIED promotion or
# genuine ABI / reference JSR / release eligibility changes.
NON_PROMOTING_EVIDENCE_KINDS = set(ALLOWED_EVIDENCE_KINDS)
REQUIRED_CASE_KEYS = {
    "case_id", "case_schema_version", "verdict", "evidence_kind",
    "evidence_refs", "sanitization", "promotion", "provenance", "note",
}
REQUIRED_SANITIZATION_KEYS = {
    "no_rom_bytes", "no_private_paths", "no_disassembly", "no_nonpublic_media",
}
# Single source: the case-result model's PROMOTION_FLAGS (never re-declared).
REQUIRED_PROMOTION_KEYS = set(PROMOTION_FLAGS)
# A blocked verdict is only meaningful with its matching blocked-reason code.
BLOCKED_VERDICT_NOTES = {
    BLOCKED_ABI: "blocked-abi",
    BLOCKED_IMPLEMENTATION: "blocked-implementation",
    BLOCKED_ENVIRONMENT: "blocked-environment",
}
# v1: note is restricted to fixed reason codes to prevent arbitrary non-public data leakage.
ALLOWED_CASE_NOTES = {
    "", "not-run", "not-applicable", "blocked-abi", "blocked-implementation",
    "blocked-environment", "repo-static-evidence-only", "synthetic-evidence-only",
    "pending-evidence-schema",
}
REQUIRED_OV_KEYS = [
    "bb_verification_state","input_registers","output_registers","memory_io",
    "allowed_side_effects","forbidden_side_effects","initial_state","termination",
    "timeout_ms","fixture_kind","execution_environment","contract_under_test",
    "provenance","test_selection_tags","execution_cost","blocked_reason","cases",
]
STATUS_FIELD_KEYS = ["input_registers","output_registers","memory_io","allowed_side_effects",
                     "forbidden_side_effects","initial_state","termination"]
# Mapping from Issue #1055 vocabulary to prompt/BB vocabulary (documented, not auto-promoting).
ISSUE_STATE_MAP = {
    "BLACKBOX_PASS": "BB_DEV_BEHAVIOR_VERIFIED|BB_SYNTHETIC_VERIFIED",
    "BLACKBOX_FAIL": "BB_CONTRACT_DEFINED",  # failure keeps contract defined; result tracked in cases
    "STUB_EXPECTED": "BB_STUB_STOP_VERIFIED",
    "BLOCKED_ABI": "BB_BLOCKED_ABI",
    "BLOCKED_IMPLEMENTATION": "BB_BLOCKED_DEPENDENCY",
    "BLOCKED_ENVIRONMENT": "BB_BLOCKED_DEPENDENCY",
    "NOT_RUN": "BB_UNTESTED|BB_CONTRACT_DEFINED",
    "NOT_APPLICABLE": "BB_BLOCKED_DEPENDENCY",
}


def _no_duplicate_keys(pairs):
    keys = [k for k, _ in pairs]
    dup = sorted({k for k in keys if keys.count(k) > 1})
    if dup:
        raise ValueError(f"duplicate JSON keys: {dup}")
    return dict(pairs)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_duplicate_keys)


def fail(msg: str):
    print(f"ERROR: {msg}", file=sys.stderr)
    raise SystemExit(2)


def slot_entry(slot: int) -> str:
    return f"0xE{slot * 3:03X}"



_PRIVATE_PATH_PATTERNS = (
    "/home/", "/Users/", "C:\\", "\\Users\\", "file://", "/tmp/", "/var/tmp/",
    "./rom/", "syscard3.pce", "/etc/", "/var/", "/proc/", "/dev/",
    "/opt/", "/srv/", "/mnt/", "/media/", "/root/", "/run/", "/sys/",
)
# conservative public ref/id allowlist patterns
_ALLOWED_ID_RE = None
_ALLOWED_REF_RE = None

def _get_allowed_res():
    global _ALLOWED_ID_RE, _ALLOWED_REF_RE
    import re
    if _ALLOWED_ID_RE is None:
        _ALLOWED_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z')
        # refs: approved public repo-relative locators or #issue refs only (canonical).
        # Lexical shape is necessary but NOT sufficient as a confidentiality proof;
        # repo-relative file refs must also resolve to an existing repo file (below).
        _ALLOWED_REF_RE = re.compile(
            r'^(?:#\d{1,10}|'
            r'(?:spec|docs|tests|tools|src|include|scripts|\.github)/'
            r'[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*'
            r'(?:#[A-Za-z0-9][A-Za-z0-9._-]{0,63})?)\Z'
        )
    return _ALLOWED_ID_RE, _ALLOWED_REF_RE


def _reject_nonexistent_repo_ref(sid, ci, field, ref, repo_root):
    """Trust boundary: repo-relative file refs must exist in the reviewed repo.

    This prevents arbitrary/confidential-looking locator strings from being
    accepted by lexical screening alone. It is not a confidentiality proof and
    does not replace PR review of committed overlay data.
    """
    if not isinstance(ref, str) or ref.startswith("#"):
        return
    path_part = ref.split("#", 1)[0]
    if not path_part:
        return
    target = (repo_root / path_part).resolve()
    root = repo_root.resolve()
    try:
        target.relative_to(root)
    except ValueError:
        fail(f"slot {sid}: case[{ci}].{field} rejected: ref resolves outside repo root (fail-closed)")
    if not target.exists():
        fail(f"slot {sid}: case[{ci}].{field} rejected: repo-relative ref does not exist (fail-closed)")


def _reject_private_strings(sid, ci, field, value):
    if isinstance(value, str):
        low = value.lower()
        for pat in _PRIVATE_PATH_PATTERNS:
            if pat.lower() in low:
                fail(f"slot {sid}: case[{ci}].{field} rejected: private/path-like content (fail-closed)")
        # reject hex/fingerprint-like tokens (including adjoining alphanumerics)
        if re.search(r'[0-9a-fA-F]{32,}', value):
            fail(f"slot {sid}: case[{ci}].{field} rejected: hash/fingerprint-like token (fail-closed)")
        if value.startswith("/") or re.match(r'^[A-Za-z]:[\\\\/]', value):
            fail(f"slot {sid}: case[{ci}].{field} rejected: absolute path (fail-closed)")
        if "\n" in value or "\r" in value or "\t" in value or "\x00" in value:
            fail(f"slot {sid}: case[{ci}].{field} rejected: control character (fail-closed)")
        if "://" in value or re.match(r'^[A-Za-z][A-Za-z0-9+.-]*:', value):
            fail(f"slot {sid}: case[{ci}].{field} rejected: URL/scheme (fail-closed)")
        # reject private-looking path components case-insensitively
        segments = re.split(r'[\\\\/]+', value)
        private_segs = {"rom", "roms", "home", "users", "private", "secrets", "secret", ".ssh", ".gnupg"}
        for seg in segments:
            seg_l = seg.lower()
            if seg_l in private_segs:
                fail(f"slot {sid}: case[{ci}].{field} rejected: private path component (fail-closed)")
            for priv in private_segs:
                if seg_l == priv or seg_l.startswith(priv + '.') or seg_l.startswith(priv + '_') or seg_l.startswith(priv + '-'):
                    fail(f"slot {sid}: case[{ci}].{field} rejected: private path component (fail-closed)")
        if ".." in segments:
            fail(f"slot {sid}: case[{ci}].{field} rejected: path traversal (fail-closed)")
        if "." in segments:
            fail(f"slot {sid}: case[{ci}].{field} rejected: abnormal path segment (fail-closed)")
        if "//" in value or "\\\\" in value:
            fail(f"slot {sid}: case[{ci}].{field} rejected: abnormal separator (fail-closed)")
        if len(value) > 512:
            fail(f"slot {sid}: case[{ci}].{field} string too long")
        return
    if isinstance(value, list):
        if len(value) > 32:
            fail(f"slot {sid}: case[{ci}].{field} has too many elements")
        for i, v in enumerate(value):
            _reject_private_strings(sid, ci, f"{field}[{i}]", v)
        return
    if isinstance(value, dict):
        if len(value) > 32:
            fail(f"slot {sid}: case[{ci}].{field} has too many keys")
        for k, v in value.items():
            if not isinstance(k, str):
                fail(f"slot {sid}: case[{ci}].{field} key must be string")
            _reject_private_strings(sid, ci, f"{field}.{k}", v)
        return
    if isinstance(value, (bool, int, float)) or value is None:
        # bool/int/float allowed structurally only in specific places; case schema rejects extras anyway
        return
    fail(f"slot {sid}: case[{ci}].{field} has unsupported type {type(value).__name__}")

def validate_case(sid, ci, case, repo_root=ROOT):
    if not isinstance(case, dict):
        fail(f"slot {sid}: case[{ci}] must be object")
    keys = set(case.keys())
    missing = sorted(REQUIRED_CASE_KEYS - keys)
    extra = sorted(keys - REQUIRED_CASE_KEYS)
    if missing:
        fail(f"slot {sid}: case[{ci}] missing keys {missing}")
    if extra:
        fail(f"slot {sid}: case[{ci}] has unexpected keys (fail-closed)")
    csv = case.get("case_schema_version")
    if type(csv) is not int or csv != 1:
        fail(f"slot {sid}: case[{ci}].case_schema_version must be integer 1")
    cid = case.get("case_id")
    if not isinstance(cid, str) or not cid or len(cid) > 128:
        fail(f"slot {sid}: case[{ci}].case_id must be non-empty string <=128")
    if cid.strip() != cid or not cid.strip():
        fail(f"slot {sid}: case[{ci}].case_id must not have leading/trailing whitespace")
    _reject_private_strings(sid, ci, "case_id", cid)
    id_re, ref_re = _get_allowed_res()
    if not id_re.fullmatch(cid):
        fail(f"slot {sid}: case[{ci}].case_id has invalid format (fail-closed)")
    # case_id must be a non-sensitive public case label, not an arbitrary private identifier
    if not re.fullmatch(r'(?:case|slot|bb|obs|syn|dev)-[A-Za-z0-9][A-Za-z0-9._-]{0,120}', cid):
        fail(f"slot {sid}: case[{ci}].case_id must use approved public case prefix (fail-closed)")
    verdict = case.get("verdict")
    if not isinstance(verdict, str):
        fail(f"slot {sid}: case[{ci}] verdict must be string (fail-closed)")
    try:
        validate_ledger_state(verdict)
    except CaseResultError as error:
        fail(f"slot {sid}: case[{ci}] {error}")
    ek = case.get("evidence_kind")
    if not isinstance(ek, str):
        fail(f"slot {sid}: case[{ci}] evidence_kind must be string (fail-closed)")
    if ek not in ALLOWED_EVIDENCE_KINDS:
        fail(f"slot {sid}: case[{ci}] invalid evidence_kind (fail-closed)")
    refs = case.get("evidence_refs")
    if not isinstance(refs, list) or not all(isinstance(x, str) and x for x in refs):
        fail(f"slot {sid}: case[{ci}].evidence_refs must be list of non-empty strings")
    _reject_private_strings(sid, ci, "evidence_refs", refs)
    _, ref_re = _get_allowed_res()
    for ri, rv in enumerate(refs):
        if not isinstance(rv, str) or len(rv) > 255:
            fail(f"slot {sid}: case[{ci}].evidence_refs[{ri}] has invalid format (fail-closed)")
        if "://" in rv or ":" in rv or rv.startswith("/") or ".." in rv or "//" in rv or rv.endswith("/") or rv.endswith("."):
            fail(f"slot {sid}: case[{ci}].evidence_refs[{ri}] has invalid format (fail-closed)")
        if not ref_re.fullmatch(rv):
            fail(f"slot {sid}: case[{ci}].evidence_refs[{ri}] has invalid format (fail-closed)")
        _reject_nonexistent_repo_ref(sid, ci, f"evidence_refs[{ri}]", rv, repo_root)
    prov = case.get("provenance")
    if not isinstance(prov, list) or not prov or not all(isinstance(x, str) and x for x in prov):
        fail(f"slot {sid}: case[{ci}].provenance must be non-empty list of strings")
    _reject_private_strings(sid, ci, "provenance", prov)
    _, ref_re = _get_allowed_res()
    for pi, pv in enumerate(prov):
        if not isinstance(pv, str) or len(pv) > 255:
            fail(f"slot {sid}: case[{ci}].provenance[{pi}] has invalid format (fail-closed)")
        if "://" in pv or ":" in pv or pv.startswith("/") or ".." in pv or "//" in pv or pv.endswith("/") or pv.endswith("."):
            fail(f"slot {sid}: case[{ci}].provenance[{pi}] has invalid format (fail-closed)")
        if not ref_re.fullmatch(pv):
            fail(f"slot {sid}: case[{ci}].provenance[{pi}] has invalid format (fail-closed)")
        _reject_nonexistent_repo_ref(sid, ci, f"provenance[{pi}]", pv, repo_root)
    note = case.get("note")
    if not isinstance(note, str):
        fail(f"slot {sid}: case[{ci}].note must be string (fail-closed)")
    if note not in ALLOWED_CASE_NOTES:
        fail(f"slot {sid}: case[{ci}].note not in allowed reason codes (fail-closed)")
    required_note = BLOCKED_VERDICT_NOTES.get(verdict)
    if required_note is not None and note != required_note:
        fail(f"slot {sid}: case[{ci}] verdict {verdict} requires note "
             f"{required_note!r} (fail-closed)")
    san = case.get("sanitization")
    if not isinstance(san, dict):
        fail(f"slot {sid}: case[{ci}].sanitization must be object")
    if set(san.keys()) != REQUIRED_SANITIZATION_KEYS:
        fail(f"slot {sid}: case[{ci}].sanitization keys must be {sorted(REQUIRED_SANITIZATION_KEYS)}")
    for k in REQUIRED_SANITIZATION_KEYS:
        if san.get(k) is not True:
            fail(f"slot {sid}: case[{ci}].sanitization.{k} must be true (fail-closed)")
    promo = case.get("promotion")
    if not isinstance(promo, dict):
        fail(f"slot {sid}: case[{ci}].promotion must be object")
    if set(promo.keys()) != REQUIRED_PROMOTION_KEYS:
        fail(f"slot {sid}: case[{ci}].promotion keys must be {sorted(REQUIRED_PROMOTION_KEYS)}")
    for k in REQUIRED_PROMOTION_KEYS:
        if promo.get(k) is not False:
            fail(f"slot {sid}: case[{ci}].promotion.{k} must be false (non-promoting)")
    # Fail-closed: no case can claim promotion.
    if ek in NON_PROMOTING_EVIDENCE_KINDS:
        # already enforced by promotion flags all false; keep explicit guard
        pass
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if OUT differs from generated")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    slots_doc = load_json(SLOTS)
    slots = slots_doc["slots"]
    dev_doc = load_json(DEV)
    dev_list = dev_doc["slots"]
    contracts_doc = load_json(CONTRACTS)
    contracts_list = contracts_doc["apis"]
    jsr_doc = load_json(JSR)
    jsr = jsr_doc["slots"]
    overlay = load_json(OVERLAY)
    if not isinstance(overlay, dict):
        fail("overlay root must be an object")
    expected_root = {"schema_version", "schema", "slots"}
    extra_root = sorted(set(overlay.keys()) - expected_root)
    missing_root = sorted(expected_root - set(overlay.keys()))
    if missing_root:
        fail(f"overlay missing root keys {missing_root}")
    if extra_root:
        fail(f"overlay has unexpected root keys {extra_root}")
    sv = overlay.get("schema_version")
    if type(sv) is not int or sv != 1:
        fail(f"overlay schema_version must be integer 1, got {overlay.get('schema_version')!r}")
    if overlay.get("schema") != "oss-pce-cd-bios/blackbox-contract-overlay/v1":
        fail(f"overlay schema mismatch: {overlay.get('schema')!r}")
    ov_slots = overlay.get("slots", {})

    def ensure_unique_int_ids(items, key, label):
        seen = set()
        ids = []
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                fail(f"{label}[{i}] is not an object")
            if key not in item:
                fail(f"{label}[{i}] missing {key}")
            v = item[key]
            if type(v) is not int:
                fail(f"{label}[{i}].{key} must be int")
            if v in seen:
                fail(f"{label} duplicate {key} {v}")
            seen.add(v)
            ids.append(v)
        return ids

    dev_ids = ensure_unique_int_ids(dev_list, "id", "dev_implementations.slots")
    contract_ids = ensure_unique_int_ids(contracts_list, "slot", "api_contracts.apis")
    dev = {s["id"]: s for s in dev_list}
    contracts = {a["slot"]: a for a in contracts_list}

    if len(slots) != 81:
        fail(f"api_slots.json must have 81 slots, got {len(slots)}")
    ids = [s["id"] for s in slots]
    if ids != list(range(81)):
        fail(f"api_slots ids must be 0..80 in order, got {ids[:5]}...{ids[-5:]}")
    if sorted(dev_ids) != list(range(81)):
        fail("dev_implementations.slots must contain ids 0..80 exactly once")
    if sorted(contract_ids) != list(range(81)):
        fail("api_contracts.apis must contain slots 0..80 exactly once")
    if not isinstance(ov_slots, dict):
        fail("overlay slots must be an object")
    ov_keys = sorted(ov_slots.keys(), key=lambda k: int(k) if str(k).isdigit() else -1)
    expected_keys = [str(i) for i in range(81)]
    if ov_keys != expected_keys:
        missing = [k for k in expected_keys if k not in ov_slots]
        extra = [k for k in ov_keys if k not in expected_keys]
        fail(f"overlay slot set mismatch missing={missing[:5]} extra={extra[:5]}")

    rows = []
    for s in slots:
        sid = s["id"]
        key = str(sid)
        if key not in ov_slots:
            fail(f"overlay missing slot {sid}")
        ov = ov_slots[key]
        if not isinstance(ov, dict):
            fail(f"slot {sid}: overlay entry must be object")
        missing = [k for k in REQUIRED_OV_KEYS if k not in ov]
        if missing:
            fail(f"slot {sid}: overlay missing keys {missing}")
        extra = [k for k in ov.keys() if k not in REQUIRED_OV_KEYS]
        if extra:
            fail(f"slot {sid}: overlay has unexpected keys {extra}")
        bb_state = ov.get("bb_verification_state")
        if bb_state not in BB_STATES:
            fail(f"slot {sid}: invalid bb_verification_state {bb_state!r}")
        # R1-2: evidence schema for VERIFIED-equivalent BB states is not yet defined;
        # fail closed to prevent evidence-free promotion.
        if bb_state in {"BB_DEV_BEHAVIOR_VERIFIED", "BB_SYNTHETIC_VERIFIED", "BB_STUB_STOP_VERIFIED"}:
            fail(f"slot {sid}: {bb_state} requires evidence schema (not yet implemented); use BB_CONTRACT_DEFINED/BB_UNTESTED/BLOCKED")
        for fk in STATUS_FIELD_KEYS:
            fv = ov.get(fk)
            if not isinstance(fv, dict) or fv.get("status") not in ALLOWED_STATUS:
                fail(f"slot {sid}: {fk} must be object with valid status")
            if "note" in fv and not isinstance(fv["note"], str):
                fail(f"slot {sid}: {fk}.note must be string when present")
        tm = ov.get("timeout_ms")
        if not isinstance(tm, dict) or tm.get("status") not in {"UNKNOWN", "KNOWN", "NOT_APPLICABLE"}:
            fail(f"slot {sid}: timeout_ms must be object with valid status")
        if "value" in tm and tm["value"] is not None and (type(tm["value"]) is not int or tm["value"] < 0):
            fail(f"slot {sid}: timeout_ms.value invalid")
        if "note" in tm and not isinstance(tm["note"], str):
            fail(f"slot {sid}: timeout_ms.note must be string when present")
        if ov.get("blocked_reason") is not None and not isinstance(ov.get("blocked_reason"), str):
            fail(f"slot {sid}: blocked_reason must be string or null")
        for field, allowed in (("fixture_kind", ALLOWED_FIXTURE), ("execution_environment", ALLOWED_ENV),
                               ("execution_cost", ALLOWED_COST), ("contract_under_test", ALLOWED_CONTRACT)):
            v = ov.get(field)
            if v not in allowed:
                fail(f"slot {sid}: invalid {field} {v!r}")
        prov = ov.get("provenance")
        if not isinstance(prov, list) or not prov or not all(isinstance(x, str) for x in prov):
            fail(f"slot {sid}: provenance must be non-empty list of strings")
        tags = ov.get("test_selection_tags")
        if not isinstance(tags, list) or not all(isinstance(x, str) for x in tags):
            fail(f"slot {sid}: test_selection_tags must be list of strings")
        cases = ov.get("cases")
        if not isinstance(cases, list) or not all(isinstance(x, dict) for x in cases):
            fail(f"slot {sid}: cases must be list of objects")
        seen_case_ids = set()
        for ci, case in enumerate(cases):
            validate_case(sid, ci, case)
            cid = case.get("case_id")
            if isinstance(cid, str):
                if cid in seen_case_ids:
                    fail(f"slot {sid}: duplicate case_id (fail-closed)")
                seen_case_ids.add(cid)
        d = dev.get(sid)
        c = contracts.get(sid)
        j = jsr.get(key) or jsr.get(sid)
        if d is None:
            fail(f"dev_implementations missing slot {sid}")
        if c is None:
            fail(f"api_contracts missing slot {sid}")
        # reference_jsr_gate is sparse: slots without an explicit entry are BLOCKED by default.
        jsr_execution = (j or {}).get("execution", "BLOCKED")
        jsr_release = (j or {}).get("release_eligible", False)
        has_impl = d.get("implementation") is not None
        derived = {
            "slot": sid,
            "slot_hex": f"${sid:02X}",
            "candidate_name": s["candidate_name"],
            "candidate_entry": slot_entry(sid),
            "dev_impl_class": "DEV" if has_impl else "STUB",
            "dev_impl_state": d.get("state"),
            "dev_abi_contract_status": (d.get("abi_contract") or {}).get("status"),
            "dev_implementation_source": (d.get("implementation") or {}).get("source") if has_impl else None,
            "reference_jsr_execution": jsr_execution,
            "reference_jsr_release_eligible": jsr_release,
            "reference_jsr_gate_recorded": j is not None,
            "genuine_abi_verified": False,  # derived invariant: no slot VERIFIED in this project state
            "release_eligible": False,      # derived invariant
        }
        # Invariant checks against canonical sources.
        if derived["reference_jsr_execution"] != "BLOCKED":
            fail(f"slot {sid}: reference JSR unexpectedly not BLOCKED")
        if derived["reference_jsr_release_eligible"] is not False:
            fail(f"slot {sid}: reference JSR release_eligible unexpectedly not false")
        if d.get("state") != "NOT_READY":
            fail(f"slot {sid}: dev_implementations state unexpectedly {d.get('state')!r}")
        # BB-specific fields (overlay-owned).
        bb = {
            "bb_verification_state": bb_state,
            "input_registers": ov.get("input_registers"),
            "output_registers": ov.get("output_registers"),
            "memory_io": ov.get("memory_io"),
            "allowed_side_effects": ov.get("allowed_side_effects"),
            "forbidden_side_effects": ov.get("forbidden_side_effects"),
            "initial_state": ov.get("initial_state"),
            "termination": ov.get("termination"),
            "timeout_ms": ov.get("timeout_ms"),
            "fixture_kind": ov.get("fixture_kind"),
            "execution_environment": ov.get("execution_environment"),
            "contract_under_test": ov.get("contract_under_test"),
            "provenance": ov.get("provenance", []),
            "test_selection_tags": ov.get("test_selection_tags", []),
            "execution_cost": ov.get("execution_cost"),
            "blocked_reason": ov.get("blocked_reason"),
            "cases": ov.get("cases", []),
        }
        rows.append({"derived": derived, "bb": bb})

    out = {
        "schema_version": 1,
        "schema": "oss-pce-cd-bios/blackbox-contract-ledger/v1",
        "generated_from": {
            "api_slots": "spec/api_slots.json",
            "dev_implementations": "spec/dev_implementations.json",
            "api_contracts": "spec/api_contracts.json",
            "reference_jsr_gate": "spec/reference_jsr_gate.json",
            "overlay": "spec/blackbox_contract_overlay.json",
        },
        "state_model": {
            "bb_verification_states": sorted(BB_STATES),
            "issue_1055_state_map": ISSUE_STATE_MAP,
            "case_result_model": {
                "states": list(CASE_RESULT_STATES),
                "ledger_accepted_states": list(LEDGER_ACCEPTED_STATES),
                "manifest_required_states": list(MANIFEST_REQUIRED_STATES),
                "pass_requires": "explicit PASS; unknown/missing is never PASS",
                "promotion_effects": "none; case results never change genuine_abi_verified/reference_jsr_*/release_eligible",
                "scope": "per-case execution result, not bb_verification_state",
            },
            "notes": [
                "BB_* states track blackbox contract/verification only.",
                "BB_PASS-like outcomes must not promote genuine_abi_verified/reference_jsr/release_eligible.",
                "STUB_EXPECTED maps to BB_STUB_STOP_VERIFIED only when stub stop contract is verified.",
                "Case result states are separate from BB_* states and from ABI/JSR/release gates.",
            ],
        },
        "summary": {
            "total": len(rows),
            "dev_impl": sum(1 for r in rows if r["derived"]["dev_impl_class"] == "DEV"),
            "stub_impl": sum(1 for r in rows if r["derived"]["dev_impl_class"] == "STUB"),
            "bb_states": {s: sum(1 for r in rows if r["bb"]["bb_verification_state"] == s) for s in sorted(BB_STATES)},
            "genuine_abi_verified": 0,
            "reference_jsr_allowed": 0,
            "release_eligible": False,
        },
        "slots": rows,
    }

    text = json.dumps(out, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    out_path = Path(args.out)
    if args.check:
        old = out_path.read_text(encoding="utf-8") if out_path.exists() else ""
        if old != text:
            fail(f"{out_path} is stale; run tools/generate_blackbox_contracts.py")
        print(f"OK {out_path}")
        return
    if str(out_path) == "/dev/stdout":
        sys.stdout.write(text)
    else:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        print(f"WROTE {out_path} ({len(rows)} slots)")


if __name__ == "__main__":
    main()
