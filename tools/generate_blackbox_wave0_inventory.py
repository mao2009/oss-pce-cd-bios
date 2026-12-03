#!/usr/bin/env python3
"""Generate spec/blackbox_wave0_inventory.json - Wave 0 baseline inventory.

Derived from canonical specs; does NOT replace them. Adds Wave 0 assessment
fields required for the pure-System-Card-BIOS 81-API blackbox program.

Deterministic: same inputs -> byte-identical JSON.
"""
from __future__ import annotations

import argparse, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLOTS = ROOT / "spec/api_slots.json"
DEV = ROOT / "spec/dev_implementations.json"
CONTRACTS = ROOT / "spec/api_contracts.json"
JSR = ROOT / "spec/reference_jsr_gate.json"
BB = ROOT / "spec/blackbox_contracts.json"
OUT = ROOT / "spec/blackbox_wave0_inventory.json"

# API group / subsystem heuristic by slot range and name.
def subsystem_for(slot: int, name: str) -> str:
    if 0 <= slot <= 15: return "CD"
    if 16 <= slot <= 23: return "ADPCM"
    if 24 <= slot <= 29: return "BRAM"
    if slot in (30,31,32): return "SYSTEM"
    if slot in (33,34): return "INPUT"
    if 35 <= slot <= 59: return "VIDEO"
    if 60 <= slot <= 71 or slot in (79,80): return "MATH"
    if 72 <= slot <= 78: return "PSG_GRP_KEY_MISC"
    return "UNKNOWN"

# Required observation features by subsystem (baseline; refined in Wave 2).
OBS_BY_SUBSYSTEM = {
    "CD": ["A/X/Y/P/SP/PC","MPR","RAM","zero_page","stack","CD_state","CD_buffer","IRQ","timer","frame_counter","async_completion","error_code"],
    "ADPCM": ["A/X/Y/P/SP/PC","MPR","RAM","zero_page","stack","ADPCM_state","ADPCM_RAM","IRQ","timer","frame_counter","async_completion"],
    "BRAM": ["A/X/Y/P/SP/PC","MPR","RAM","zero_page","stack","BRAM","IRQ","error_code"],
    "SYSTEM": ["A/X/Y/P/SP/PC","MPR","RAM","zero_page","stack","system_state","IRQ"],
    "INPUT": ["A/X/Y/P/SP/PC","MPR","RAM","zero_page","stack","pad_input","IRQ","frame_counter"],
    "VIDEO": ["A/X/Y/P/SP/PC","MPR","RAM","zero_page","stack","VDC","VCE","VRAM","palette","IRQ","VBlank","frame_counter"],
    "MATH": ["A/X/Y/P/SP/PC","MPR","RAM","zero_page","stack"],
    "PSG_GRP_KEY_MISC": ["A/X/Y/P/SP/PC","MPR","RAM","zero_page","stack","PSG","VRAM","pad_input","IRQ","timer","frame_counter"],
    "UNKNOWN": ["A/X/Y/P/SP/PC","MPR","RAM","zero_page","stack"],
}

# Required fixture kinds by subsystem (baseline; refined in Wave 5).
FIXTURE_BY_SUBSYSTEM = {
    "CD": ["synthetic_cd_data","toc_tracks","sector_patterns","disc_absent_or_error","deterministic_audio_none_or_synthetic"],
    "ADPCM": ["adpcm_synthetic_wave","ram_payload","deterministic_buffers"],
    "BRAM": ["isolated_bram_image","bram_patterns","name_data_buffers"],
    "SYSTEM": ["ram_payload","system_init_state"],
    "INPUT": ["pad_input_states","frame_timing"],
    "VIDEO": ["vram_patterns","palette_patterns","vdc_state","frame_timing"],
    "MATH": ["ram_payload","stack_payload","boundary_values"],
    "PSG_GRP_KEY_MISC": ["ram_payload","psg_state","pad_input_states","frame_timing"],
    "UNKNOWN": ["ram_payload"],
}


def load_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def contract_confidence(contract: dict) -> str:
    fields = ["arguments","returns","clobbered","preserved","stack","mpr","ram"]
    statuses = [contract.get(f,{}).get("status","UNKNOWN") for f in fields]
    known = sum(1 for s in statuses if s not in ("UNKNOWN","UNVERIFIED"))
    if known == 0: return "UNKNOWN"
    if known == len(fields): return "KNOWN"
    return "PARTIAL"


def name_certainty(api: dict) -> str:
    obs = api.get("name_observations", [])
    if not obs: return "UNKNOWN"
    names = [o.get("name") for o in obs if o.get("name")]
    statuses = [o.get("status","UNKNOWN") for o in obs]
    if len(set(names)) == 1 and all(s in ("CONFIRMED","PUBLIC_SPEC") for s in statuses):
        return "HIGH"
    if len(set(names)) == 1 and any(s in ("HYPOTHESIS","UNKNOWN") for s in statuses):
        return "MEDIUM_HYPOTHESIS"
    if len(set(names)) > 1:
        return "AMBIGUOUS"
    return "LOW"


def entry_certainty(api: dict) -> str:
    ms = api.get("mapping_status","UNKNOWN")
    if ms == "CONFIRMED": return "HIGH"
    if ms == "HYPOTHESIS": return "MEDIUM_HYPOTHESIS"
    return "UNKNOWN"


def public_spec_presence(api: dict) -> dict:
    sources = api.get("mapping_sources", []) + [o.get("source") for o in api.get("name_observations", [])]
    sources = sorted(set(s for s in sources if s))
    has_huc = any("huc:" in s or "hucc" in s for s in sources)
    has_hugo = any("hugo:" in s for s in sources)
    has_public_doc = any("public" in s.lower() or "doc" in s.lower() for s in sources)
    return {
        "status": "PARTIAL" if sources else "NONE",
        "source_refs": sources,
        "has_huc_caller_source": has_huc,
        "has_hugo_hle_source": has_hugo,
        "has_public_doc_source": has_public_doc,
        "note": "Presence of source refs does not equal verified public contract; Wave 1 must confirm."
    }


def existing_observation_evidence(dev_entry: dict, slot: int) -> dict:
    impl = dev_entry.get("implementation")
    host_ev = dev_entry.get("host_evidence", [])
    rc_ev = dev_entry.get("real_core_evidence", [])
    return {
        "dev_implementation_present": impl is not None,
        "dev_implementation_source": (impl or {}).get("source"),
        "host_evidence": host_ev,
        "real_core_evidence": rc_ev,
        "pure_bios_observation": "NONE",
        "note": "DEV/host/real-core evidence is project-DEV evidence, not pure System Card BIOS blackbox verification."
    }


def execution_permission_state(slot: int, jsr_slots: dict) -> dict:
    rec = jsr_slots.get(str(slot))
    recorded = rec is not None
    exec_state = (rec or {}).get("execution", "BLOCKED")
    return {
        "reference_jsr_gate_recorded": recorded,
        "reference_jsr_execution": exec_state,
        "reference_jsr_release_eligible": (rec or {}).get("release_eligible", False),
        "pure_bios_local_execution_owner_permission": "GRANTED_FOR_SYSCARD3_PCE_LOCAL_READONLY_GEARGRAFX_OBSERVATION_2026-12-03",
        "pure_bios_execution_allowed_now": False,
        "reason": "Owner granted local read-only use of syscard3.pce for blackbox observation, but reference JSR safety gate remains BLOCKED until per-slot evidence/approval procedure is satisfied; no gate bypass."
    }


def unresolved_items(api: dict, dev_entry: dict, slot: int) -> list[str]:
    items = []
    ms = api.get("mapping_status")
    if ms != "CONFIRMED":
        items.append(f"mapping_status={ms}")
    cc = contract_confidence(api.get("contract",{}))
    if cc != "KNOWN":
        items.append(f"contract_confidence={cc}")
    if name_certainty(api) in ("AMBIGUOUS","MEDIUM_HYPOTHESIS","LOW","UNKNOWN"):
        items.append(f"name_certainty={name_certainty(api)}")
    if dev_entry.get("implementation") is None:
        items.append("no_dev_implementation")
    items.append("pure_bios_blackbox_not_executed")
    items.append("reference_jsr_gate_blocked")
    return items


def executability(slot: int, dev_entry: dict, jsr_slots: dict) -> dict:
    rec = jsr_slots.get(str(slot))
    return {
        "wave1_spec_research": "READY",
        "wave2_observation_design": "READY",
        "wave4_test_design": "READY_AFTER_WAVE1",
        "wave5_fixture_design": "READY",
        "pure_bios_execution": "BLOCKED_REFERENCE_JSR_GATE",
        "dev_implementation_present": dev_entry.get("implementation") is not None,
        "note": "Pure BIOS execution requires per-slot safety evidence and normal gate procedure; owner file permission alone is insufficient."
    }


def issue_pr_correspondence(slot: int, name: str) -> list[str]:
    refs = ["#1055","#1056"]
    if slot in (25,28,29): refs.append("#1019")  # $19 BM_FREE, $1C BM_DELETE, $1D BM_FILES
    if slot in (37,28): refs.append("#1019")
    if slot == 74: refs.extend(["#1016","#1019"])
    if slot == 1: refs.append("spec/reference_jsr_gate.json#slot-1")
    return sorted(set(refs))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()

    slots = load_json(SLOTS)["slots"]
    dev = {s["id"]:s for s in load_json(DEV)["slots"]}
    contracts = {a["slot"]:a for a in load_json(CONTRACTS)["apis"]}
    jsr = load_json(JSR).get("slots",{})
    bb = load_json(BB)

    rows = []
    for s in slots:
        sid = s["id"]
        name = s["candidate_name"]
        api = contracts[sid]
        d = dev[sid]
        subsystem = subsystem_for(sid, name)
        rows.append({
            "slot": sid,
            "slot_hex": f"${sid:02X}",
            "candidate_name": name,
            "candidate_entry": f"0xE{sid*3:03X}",
            "name_certainty": name_certainty(api),
            "entry_certainty": entry_certainty(api),
            "public_spec_presence": public_spec_presence(api),
            "existing_observation_evidence": existing_observation_evidence(d, sid),
            "call_contract_certainty": contract_confidence(api.get("contract",{})),
            "execution_permission_state": execution_permission_state(sid, jsr),
            "required_fixtures": FIXTURE_BY_SUBSYSTEM.get(subsystem, FIXTURE_BY_SUBSYSTEM["UNKNOWN"]),
            "required_observation_features": OBS_BY_SUBSYSTEM.get(subsystem, OBS_BY_SUBSYSTEM["UNKNOWN"]),
            "unresolved_items": unresolved_items(api, d, sid),
            "executability": executability(sid, d, jsr),
            "issue_pr_correspondence": issue_pr_correspondence(sid, name),
            "subsystem": subsystem,
            "canonical_refs": {
                "api_slots": "spec/api_slots.json",
                "api_contracts": "spec/api_contracts.json",
                "dev_implementations": "spec/dev_implementations.json",
                "reference_jsr_gate": "spec/reference_jsr_gate.json",
                "blackbox_contracts": "spec/blackbox_contracts.json",
            },
        })

    out = {
        "schema": "oss-pce-cd-bios/blackbox-wave0-inventory/v1",
        "schema_version": 1,
        "generated_from": {
            "api_slots": "spec/api_slots.json",
            "dev_implementations": "spec/dev_implementations.json",
            "api_contracts": "spec/api_contracts.json",
            "reference_jsr_gate": "spec/reference_jsr_gate.json",
            "blackbox_contracts": "spec/blackbox_contracts.json",
        },
        "owner_permission_note": {
            "syscard3_pce_local_readonly_geargrafx_observation": "GRANTED_BY_OWNER_IN_CHAT_2026-12-03",
            "scope": "local read-only access + Geargrafx execution for blackbox external observation only",
            "restrictions": [
                "no modification",
                "no git commit/add of ROM",
                "no external service upload/send",
                "no ROM content publication",
                "no disassembly/decompilation",
                "no commercial game CD use",
                "synthetic CD/diagnostic program external observation only",
            ],
            "not_granted": [
                "reference JSR safety gate blanket allow",
                "genuine ABI VERIFIED promotion",
            ],
        },
        "summary": {
            "total": len(rows),
            "name_certainty": {k: sum(1 for r in rows if r["name_certainty"]==k) for k in sorted(set(r["name_certainty"] for r in rows))},
            "entry_certainty": {k: sum(1 for r in rows if r["entry_certainty"]==k) for k in sorted(set(r["entry_certainty"] for r in rows))},
            "contract_confidence": {k: sum(1 for r in rows if r["call_contract_certainty"]==k) for k in sorted(set(r["call_contract_certainty"] for r in rows))},
            "dev_implementation_present": sum(1 for r in rows if r["existing_observation_evidence"]["dev_implementation_present"]),
            "pure_bios_observation": sum(1 for r in rows if r["existing_observation_evidence"]["pure_bios_observation"] != "NONE"),
            "reference_jsr_gate_recorded": sum(1 for r in rows if r["execution_permission_state"]["reference_jsr_gate_recorded"]),
            "reference_jsr_execution_blocked": sum(1 for r in rows if r["execution_permission_state"]["reference_jsr_execution"] == "BLOCKED"),
        },
        "slots": rows,
    }

    text = json.dumps(out, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    out_path = Path(args.out)
    if args.check:
        old = out_path.read_text(encoding="utf-8") if out_path.exists() else ""
        if old != text:
            print(f"STALE: {out_path}", file=sys.stderr)
            raise SystemExit(2)
        print(f"OK {out_path}")
        return
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
    print(f"WROTE {out_path} ({len(rows)} slots)")


if __name__ == "__main__":
    main()
