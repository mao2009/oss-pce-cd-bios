"""Unified real-core tests for the experimental $02+$33 BIOS (G5 Agent A+B union).

Pinned cc65 71746c8 + pinned Geargrafx b49ae82a. Synthetic media only.
Runs in `make test-real-core` / `make integration-test`, never in the host stage.

The union image (tools/build_experimental_bios_boot.py) wires BOTH callees as
REAL processing: slot $02 JMPs to cd_base_proto.s, the $E099 table entry JMPs
to the BOOT-region EX_DSPOFF fragment. A test-generated SEQ payload (assembled
at test time with the pinned ca65; no new repo fixtures) runs at $3000 after
the experimental loader boots synthetic media, then:

  JSR $E006 (proto, base == INDEX01) -> A=0, state updated, returns;
  seed VDC shadow + program CR -> JSR $E099 (dspoff) -> C=0, shadow updated,
  returns; order markers prove 02-then-33; JMP (RETVEC) halts at cd_halt_ok.

Checks: real-callee arrival + real return for BOTH slots, NO fake RTS anywhere
in the D path (both table entries are JMP; both bodies start with real
processing), SP/MPR/register integrity, VDC shadow side effects, API call
order, cold/warm repeatability, next real stop position (halt PC), embedded
vs executed selection cross-check (mismatch -> failure), and a test-local
5-gate REAL_SERVICE_RETURN proof mirroring harness-D semantics
(arrived/post-return/SP/MPR/order). The authoritative VDC CR write for $33
stays covered by tests/integration/test_ex_dspoff_real_core.py (debugger
oracle); this file asserts the shadow/VDC-programming side effects visible in
the cd-flow buffer.

Harness-D consumption: the pure validators from tools/g5_progress_model.py at
pinned PR #778 head c4377188 run read-only against this build's
manifest/ROM/medium. That blob is immutable and predates the #1237 re-pin, so
it baked the superseded Geargrafx revision; the test supplies the canonical
pin from tools/dependencies.json as one explicit, verified input (never the
manifest's own claim, never a silent constant patch) and keeps the blob's own
value to prove it is still denied. Validators used:
validate_experimental_manifest, derive_native_slots,
verify_d_rom_bytes, check_embedded_selection_vs_executed with the MEASURED
medium identity, per-slot table-target checks via parse_slot_table_target
and the explicit-expected verifiers for BOTH wiring stages, plus the
whole-manifest verify_d_rom_slot_targets which is two-stage-aware at this pin:
it verifies the intentional two-stage wiring natively
(table $E006 -> api_slot_02 -> cd_base_proto_entry; review 5872009910 fix)
while slot $33 stays a direct table->body redirect. Materialize failure FAILS
closed (BLOCKED); it never SKIP-passes, and integration never passes on
UNRESOLVED provenance.

Commercial media: ./rom/*.cue auto-detect only. Zero cues -> NOT_RUN. Any cue
present -> BLOCKED (no commercial boot path exists; media never opened, read,
or published: status and count only, never bytes/hashes/paths/traces).

NOT a compatible System Card BIOS. NOT an ABI claim. Genuine ABI stays
UNKNOWN/BLOCKED. release_eligible=False, DEV_CALLABLE 0, reference JSR 0/81,
ABI VERIFIED 0/81.
"""
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from tools.environment import cc65_required, cc65_skip_reason, requires_cc65  # noqa: E402

MODE = "debug"
STEP_BUDGET = 12_000_000
BUFFER_BASE = 0x2800
RES_OFF = 0x3100 - BUFFER_BASE
SEQ02 = 0xE006
ENTRY33 = 0xE099
# Immutable historical harness (PR #778 head, full 40-hex SHA), read-only
# D-consumption, never a moving ref. No reviewed immutable commit carries the
# #1237 pin: the only commit that does is this branch's own moving HEAD, which
# would make the harness self-referential. So the pin is supplied explicitly
# by _harness_with_trusted_pin() instead of moving this ref.
HARNESS_REF = "c43771886330cca50c11bea62c5f890b22bc7782"
P_MASK = 0xCF  # PHP pushes B=1/bit5=1; PLP ignores them (same mask as the $33 oracle)

SEQ_PAYLOAD_ASM = r"""
.setcpu "huc6280"
.segment "PAYLOAD"
.export payload_entry, payload_done
RESBASE = $3100
RETVEC = $3F10
SEQ02 = $E006
ENTRY33 = $E099
payload_entry:
    cld
    lda #$00
    ldx #$07
@zst: sta $2400,x
    dex
    bpl @zst
    lda #$FF
    sta $2404
    lda #SELTRACK
    sta $20F8
    lda #$00
    sta $20F9
    sta $20FA
    sta $20FF
    lda #$80
    sta $20FB
    lda #IDXLO
    sta $20FC
    lda #IDXMID
    sta $20FD
    lda #IDXHI
    sta $20FE
    ldx #$FF
    txs
    jsr SEQ02
    sta RESBASE+1
    php
    pla
    sta RESBASE+2
    tsx
    txa
    sta RESBASE+3
    lda #$02
    sta RESBASE+4
    ldx #$07
@cpst: lda $2400,x
    sta RESBASE+8,x
    dex
    bpl @cpst
    lda #CRLOW
    sta $2502
    lda #$A5
    sta $2503
    sei
    tma #$01
    sta RESBASE+35
    lda #$FF
    tam #$01
    lda #$05
    sta a:$0000
    lda #CRLOW
    sta a:$0002
    lda #CRHIGH
    sta a:$0003
    lda RESBASE+35
    tam #$01
    lda #$34
    pha
    plp
    lda #$12
    ldx #$34
    ldy #$56
    jsr ENTRY33
    sta RESBASE+5
    php
    pla
    sta RESBASE+6
    tsx
    txa
    sta RESBASE+7
    lda #$33
    sta RESBASE+16
    lda $2502
    sta RESBASE+17
    lda $2503
    sta RESBASE+18
    tma #$01
    sta RESBASE+19
    tma #$02
    sta RESBASE+20
    tma #$04
    sta RESBASE+21
    tma #$08
    sta RESBASE+22
    tma #$10
    sta RESBASE+23
    tma #$20
    sta RESBASE+24
    tma #$40
    sta RESBASE+25
    tma #$80
    sta RESBASE+26
    ldx #$07
@cpin: lda $20F8,x
    sta RESBASE+27,x
    dex
    bpl @cpin
    lda #$AA
    sta RESBASE
    ; Loader MARK protocol (cd_payload_return): $3F00=$A5, $3F01=$5A,
    ; $3F04=MPR1 ($F8, never remapped here), $3F05=SP ($FF, balanced),
    ; $3F06=$3C. Written last: any imbalance would fail the halt check.
    lda #$A5
    sta $3F00
    lda #$5A
    sta $3F01
    tma #$02
    sta $3F04
    tsx
    txa
    sta $3F05
    lda #$3C
    sta $3F06
payload_done:
    jmp (RETVEC)
"""


def build_seq_payload(out_dir, idx_lo, idx_mid, idx_hi, track, cr_low, cr_high):
    """Assemble the test-owned SEQ payload with the pinned ca65 (no repo fixture)."""
    from environment import executable
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    src = out_dir / "unified_seq_payload.s"
    src.write_text(SEQ_PAYLOAD_ASM, encoding="ascii")
    cfg = out_dir / "seq.cfg"
    cfg.write_text("MEMORY { RAM: start = $3000, size = $0800, file = %O; }\n"
                   "SEGMENTS { PAYLOAD: load = RAM, type = ro, start = $3000; }\n",
                   encoding="ascii")
    obj, bin_path, lbl = out_dir / "seq.o", out_dir / "seq.bin", out_dir / "seq.lbl"
    defines = [f"-DSELTRACK={track}", f"-DIDXLO={idx_lo}", f"-DIDXMID={idx_mid}",
               f"-DIDXHI={idx_hi}", f"-DCRLOW={cr_low}", f"-DCRHIGH={cr_high}"]
    subprocess.run([executable("ca65"), str(src), *defines, "-o", str(obj), "-g"], check=True)
    subprocess.run([executable("ld65"), "-C", str(cfg), "-o", str(bin_path),
                    "-Ln", str(lbl), str(obj)], check=True)
    code = bin_path.read_bytes()
    if not 1 <= len(code) <= 255:
        raise ValueError(f"SEQ payload {len(code)} bytes outside 1..255")
    import re
    found = {}
    for address, name in re.findall(r"^al ([0-9A-Fa-f]{6}) \.([A-Za-z_][A-Za-z_0-9]*)$",
                                    lbl.read_text(encoding="utf-8"), re.M):
        if name in ("payload_entry", "payload_done"):
            found.setdefault(name, int(address, 16))
    if set(found) != {"payload_entry", "payload_done"}:
        raise ValueError("SEQ payload labels missing")
    from build_cdload_exec import EXEC_ADDRESS
    if found["payload_entry"] != EXEC_ADDRESS:
        raise ValueError(f"SEQ payload_entry != ${EXEC_ADDRESS:04X}")
    return code, found


def seq_record(buffer):
    if len(buffer) != 6144:
        raise ValueError(f"RAM dump {len(buffer)} bytes, expected 6144")
    res = buffer[RES_OFF:RES_OFF + 36]
    return {
        "magic": res[0],
        "a1": res[1], "p1": res[2], "sp1": res[3], "order1": res[4],
        "a2": res[5], "p2": res[6], "sp2": res[7],
        "state": list(res[8:16]),
        "order2": res[16],
        "shadow": list(res[17:19]),
        "mpr": list(res[19:27]),
        "inputs": list(res[27:35]),
        "caller_mpr0": res[35],
    }


def _formal_pin_problem(legacy_revision, identity, required):
    """Why recorded pin evidence is not formal, or None (mirrors the smoke gate).

    Same two-part rule as tools/ci_sharding.py::_check_smoke_evidence: the
    identity must be PIN mode with exactly ``required`` (core_provenance owns
    that decision), and the legacy pin field must agree with the identity's
    selection. Candidate, auxiliary, unknown, missing and contradictory
    evidence is refused; nothing is inferred from the legacy field alone.
    """
    from core_provenance import pin_identity_problem
    problem = pin_identity_problem(identity, required)
    if problem:
        return problem
    if legacy_revision != identity.get("selected_revision"):
        return (f"legacy pin {legacy_revision!r} contradicts identity selected "
                f"revision {identity.get('selected_revision')!r}")
    return None


@requires_cc65
class UnifiedRealCoreTests(unittest.TestCase):
    """Real Geargrafx runs of the unified $02+$33 experimental image."""

    @classmethod
    def setUpClass(cls):
        if not sys.platform.startswith("linux"):
            raise unittest.SkipTest("real-core needs Linux-pinned Geargrafx")
        reason = cc65_skip_reason()
        if reason is not None:
            if cc65_required():
                raise AssertionError(f"REQUIRED tool missing: {reason}")
            raise unittest.SkipTest(f"SKIP cc65-dependent: {reason}")
        from build_rom import build
        from build_experimental_bios_boot import build_experimental_bios_boot
        from build_cdload_exec import EXEC_ADDRESS, EXPECTED_MPR, encode_sector
        from experimental_track_selection import selection_from_cue, snapshot_media
        from geargrafx_api import compile_probe
        from geargrafx_cdread import execute
        import make_cd_image
        cls.EXPECTED_MPR = list(EXPECTED_MPR)
        cls.work = Path(tempfile.mkdtemp(prefix="pce-unified-real-core-"))
        cls.addClassCleanup(shutil.rmtree, cls.work, ignore_errors=True)
        normal_path = build(cls.work / "normal", root=ROOT)
        cls.normal = normal_path.read_bytes()
        single_dir = cls.work / "single"
        make_cd_image.build_image(single_dir)
        cue = single_dir / make_cd_image.CUE_NAME
        from make_cd_image import RAW_BYTES
        from build_cdload_exec import USER_OFFSET
        code, pay_syms = build_seq_payload(cls.work / "seq", 0, 0, 0, 1, 0xF2, 0x00)
        cls.payload_code = code
        raw = bytearray((cue.parent / make_cd_image.BIN_NAME).read_bytes())
        raw[0 * RAW_BYTES + USER_OFFSET:0 * RAW_BYTES + USER_OFFSET + 2048] = \
            encode_sector(0, code)
        (cue.parent / make_cd_image.BIN_NAME).write_bytes(bytes(raw))
        cue = snapshot_media(cue, cls.work / "mounted")
        cls.cue = cue
        cls.selected = selection_from_cue(cue, cue)
        if cls.selected["lba"] != 0 or cls.selected["track"] != 1:
            raise ValueError(f"selection mismatch: {cls.selected}")
        out = cls.work / "exp"
        cls.exp_path = build_experimental_bios_boot(normal_path, out, "debug",
                                                     cue, code, pay_syms)
        cls.exp = cls.exp_path.read_bytes()
        # Normal DEV ROM byte invariance: the union build only reads it.
        if normal_path.read_bytes() != cls.normal:
            raise ValueError("BLOCKED: union build mutated the normal DEV ROM input")
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        cls.manifest = manifest
        cls.labels_path = out / "trace-labels.txt"
        # Embedded vs executed selection cross-check: mismatch -> BLOCKED-style failure.
        embedded = manifest.get("selection_contract", {})
        if embedded.get("lba") != cls.selected["lba"]:
            raise ValueError("BLOCKED: embedded selection LBA != executed medium LBA")
        if embedded.get("media_identity") != cls.selected["media_identity"]:
            raise ValueError("BLOCKED: embedded media identity != executed medium identity")
        # NO fake RTS anywhere in the D path: both table entries are JMP.
        if cls.exp[SEQ02 - 0xE000] != 0x4C or cls.exp[ENTRY33 - 0xE000] != 0x4C:
            raise ValueError("BLOCKED: unified table entries are not JMP (fake RTS?)")
        probe_dir = cls.work / "probe"
        probe_dir.mkdir(parents=True, exist_ok=True)
        cls.probe = compile_probe(probe_dir, "geargrafx_cdread_probe.cpp",
                                  "geargrafx-unified-real-core")
        cls.records = execute(cls.probe, cls.exp_path, cue, cls.labels_path, STEP_BUDGET)
        cls.evidence = {
            "scope": ("unified experimental DEV image real-core run "
                      "($02 CD_BASE proto + $33 EX_DSPOFF fragment); NOT an ABI claim"),
            "rom_sha256": manifest["rom_sha256"],
            "slots": ["$02", "$33"],
            "commercial": cls._commercial_status(),
        }

    @classmethod
    def _commercial_status(cls):
        rom_dir = ROOT / "rom"
        cues = []
        if rom_dir.is_dir():
            cues = list(rom_dir.glob("*.cue")) + list(rom_dir.glob("*.CUE"))
        if not cues:
            return {"status": "NOT_RUN",
                    "reason": "./rom carries no CUE; synthetic media only"}
        return {"status": "BLOCKED",
                "reason": "commercial medium present but the union image has no "
                          "commercial boot path; synthetic-only runs",
                "cue_count": len(cues)}

    def check_loader_success(self):
        from cdread_verify import check_halt_confirmation, result_block
        from build_cdload_exec import SECTOR_BYTES, encode_sector
        manifest = self.manifest
        self.assertEqual([r["cycle"] for r in self.records["RUN"]], ["cold", "warm"])
        self.assertFalse(self.records.get("BLOCK"))
        for run in self.records["RUN"]:
            self.assertEqual(run["reason"], "cd_halt_ok")
            self.assertEqual(run["pc"], manifest["trace_symbols"]["cd_halt_ok"])
            check_halt_confirmation(run)
            self.assertEqual(run["sp"], 0xFF)
            block = result_block(run)
            self.assertEqual((block["code"], block["stage"], block["bytes"]),
                             (0, 16, SECTOR_BYTES))
        # First sector intact (results live at $3100, outside $2800-$2FFF).
        for run in self.records["RUN"]:
            buffer = bytes.fromhex(run["buffer_hex"])
            self.assertEqual(buffer[:SECTOR_BYTES], encode_sector(0, self.payload_code))

    def seq_records(self):
        self.check_loader_success()
        recs = [seq_record(bytes.fromhex(run["buffer_hex"])) for run in self.records["RUN"]]
        for rec in recs:
            self.assertEqual(rec["magic"], 0xAA)
        self.assertEqual(recs[0], recs[1])  # cold/warm repeatability
        return recs[0]

    def test_loader_boots_synthetic_medium_cold_and_warm(self):
        self.check_loader_success()

    def test_slot02_real_arrival_and_return(self):
        rec = self.seq_records()
        # Real arrival: only the proto body writes base/generation/last/offset.
        self.assertEqual(rec["a1"], 0)
        self.assertEqual(rec["p1"] & 0x03, 0x02)  # C=0, Z=1 success; other bits are caller P
        self.assertEqual(rec["sp1"], 0xFF)
        self.assertEqual(rec["state"], [0, 0, 0, 1, 0, 0, 0, 0])
        self.assertEqual(rec["inputs"], [1, 0, 0, 0x80, 0, 0, 0, 0])
        # A fake RTS could not produce the state update above.

    def test_slot33_real_arrival_and_return(self):
        rec = self.seq_records()
        # Real arrival: only the fragment writes the shadow update + C=0 ok path.
        self.assertEqual(rec["a2"], 0x12)
        self.assertEqual(rec["p2"] & P_MASK, 0x34 & P_MASK & ~0x01)
        self.assertEqual(rec["p2"] & 0x01, 0)  # C=0 ok (C=1 would be the reject path)
        self.assertEqual(rec["sp2"], 0xFF)
        self.assertEqual(rec["shadow"], [0xF2 & 0x3F, 0xA5])
        self.assertEqual(rec["mpr"], self.EXPECTED_MPR)
        # A fake RTS could not program the shadow or preserve A/X/Y/P like this.
        self.assertEqual(self.manifest["experimental_slot_33"]["table_entry"], "0xE099")

    def test_api_call_order_and_next_stop(self):
        rec = self.seq_records()
        self.assertEqual([rec["order1"], rec["order2"]], [0x02, 0x33])
        for run in self.records["RUN"]:
            self.assertEqual(run["pc"], self.manifest["trace_symbols"]["cd_halt_ok"])
            self.assertEqual(run["sp"], 0xFF)

    def test_five_gate_real_service_proof(self):
        rec = self.seq_records()
        proof = {
            "arrived_at_callee": (rec["state"] == [0, 0, 0, 1, 0, 0, 0, 0]
                                  and rec["shadow"] == [0xF2 & 0x3F, 0xA5]),
            "post_return_position_observed": (
                [rec["order1"], rec["order2"]] == [0x02, 0x33]
                and all(run["pc"] == self.manifest["trace_symbols"]["cd_halt_ok"]
                        for run in self.records["RUN"])),
            "sp_restored": (rec["sp1"] == 0xFF and rec["sp2"] == 0xFF
                             and all(run["sp"] == 0xFF for run in self.records["RUN"])),
            "mpr_consistent": (rec["mpr"] == self.EXPECTED_MPR),
            "order_matches_expected": ([rec["order1"], rec["order2"]] == [0x02, 0x33]),
        }
        self.assertTrue(all(proof.values()), f"5-gate proof failed: {proof}")
        self.assertEqual(self._classify(proof), "REAL_SERVICE_RETURN")

    @staticmethod
    def _classify(proof):
        # Test-local mirror of harness-D semantics: all five gates True (bool)
        # -> REAL_SERVICE_RETURN. Unmeasured/missing/False -> not classified.
        # This names the same verdict; it is NOT a harness-D run by itself.
        if isinstance(proof, dict) and all(proof.get(k) is True for k in
                                           ("arrived_at_callee",
                                            "post_return_position_observed",
                                            "sp_restored", "mpr_consistent",
                                            "order_matches_expected")):
            return "REAL_SERVICE_RETURN"
        return "UNKNOWN"

    def test_harness_d_validators_accept_manifest(self):
        model, trusted_pin, historical_pin = self._harness_with_trusted_pin()
        # The manifest may only declare the canonical pin; the historical
        # harness pin is the superseded one and is never accepted.
        self.assertEqual(self.manifest.get("pinned_geargrafx"), trusted_pin)
        self.assertNotEqual(self.manifest.get("pinned_geargrafx"), historical_pin)
        checked = model.validate_experimental_manifest(self.manifest)
        self.assertEqual(tuple(checked["slots"]), (0x02, 0x33))
        self.assertTrue(checked["native"])
        self.assertEqual(model.derive_native_slots(self.manifest), (0x02, 0x33))
        # Integration never passes on unresolved provenance: every merged head
        # must be an actually-merged 40-hex SHA (shallow-clone UNRESOLVED is
        # evidence-free, never a pass).
        from build_experimental_bios_boot import _MERGED_REFS
        merged = self.manifest.get("merged_heads", {})
        self.assertEqual(set(merged), set(_MERGED_REFS))
        for ref, sha in merged.items():
            self.assertRegex(sha, r"\A[0-9a-f]{40}\Z",
                               f"merged head {ref} unresolved at integration time")
        model.verify_d_rom_bytes(self.exp, self.manifest)
        model.check_embedded_selection_vs_executed(
            self.manifest, {"lba": self.selected["lba"],
                             "identity": self.selected["media_identity"]})
        # Both-stage JMP wiring through the pinned two-stage-aware primitives:
        # stage 1 is the ROM table hop ($E006 -> api_slot_02), stage 2 of slot
        # $02 is the api_slot_02 -> proto body hop (byte-exact JMP+NOP pad),
        # while slot $33 stays a direct table redirect ($E099 -> body).
        labels = self.manifest["labels"]
        api_slot_02 = labels["api_slot_02"]
        proto_entry = labels["cd_base_proto_entry"]
        slot33_body = labels["experimental_slot_33"]
        self.assertEqual(model.parse_slot_table_target(self.exp, 0x02), api_slot_02)
        self.assertEqual(model.parse_slot_table_target(self.exp, 0x33), slot33_body)
        model.verify_slot02_jmp_target(self.exp, 0x02, api_slot_02)
        model.verify_slot33_redirect(self.exp, 0x33, slot33_body)
        second = self.exp[api_slot_02 - 0xE000:api_slot_02 - 0xE000 + 5]
        self.assertEqual(bytes(second), bytes((0x4C, proto_entry & 0xFF,
                                                (proto_entry >> 8) & 0xFF, 0xEA, 0xEA)))
        # Whole-manifest verifier: two-stage-aware at this pin, so the
        # correct unified ROM must be accepted (the stale da0fa4bc pin
        # BLOCKED even the correct ROM here with a direct table->body
        # expectation for slot $02).
        model.verify_d_rom_slot_targets(self.exp, self.manifest)

    def _harness_with_trusted_pin(self):
        """Materialize the immutable #778 harness with one verified pin input.

        Returns ``(model, trusted_pin, historical_pin)``.

        HARNESS_REF is immutable and the blob exposes no pin parameter, so its
        module constant is the only input seam. The substitution is explicit,
        never silent: the blob's own value is read first (never assumed), the
        supplied value is the canonical dependency pin from
        tools/dependencies.json (never the manifest's self-declared pin), both
        must be distinct 40-hex revisions, and nothing else in the blob is
        changed. Callers keep ``historical_pin`` to prove it is still denied;
        when a future HARNESS_REF already carries the canonical pin this
        refuses instead of keeping a no-op patch.
        """
        model_path = self._materialize_harness_model()
        if model_path is None:
            self.fail("BLOCKED: pinned harness ref " + HARNESS_REF[:12] +
                        " not materializable; D validation unmeasured (never SKIP-pass)")
        # Sanity: the materialized blob is the two-stage-aware #778 spec
        # (guards against a wrong-ref mixup with the stale da0fa4bc pin).
        blob = model_path.read_bytes().decode("utf-8", errors="strict")
        self.assertIn("def verify_d_rom_slot_targets", blob)
        self.assertIn("_verify_native_slot02_two_stage", blob)
        spec = importlib.util.spec_from_file_location("g5_progress_model_pinned", model_path)
        model = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(model)
        historical_pin = model.PINNED_GEARGRAFX
        trusted_pin = self._trusted_formal_pin()
        self.assertRegex(historical_pin, r"\A[0-9a-f]{40}\Z")
        self.assertNotEqual(historical_pin, trusted_pin,
                            "historical harness already carries the canonical pin; "
                            "drop the explicit pin input instead of keeping a no-op")
        model.PINNED_GEARGRAFX = trusted_pin
        return model, trusted_pin, historical_pin

    def _trusted_formal_pin(self):
        """The canonical Geargrafx pin, from tools/dependencies.json only.

        Independent of both the manifest's self-declared pin and the
        historical harness constant. A pin is never an auxiliary or candidate
        core (core_provenance owns that taxonomy).
        """
        from core_provenance import AUXILIARY_CORES, CANDIDATE_CORES, required_revision
        pin = required_revision()
        self.assertRegex(pin, r"\A[0-9a-f]{40}\Z")
        self.assertNotIn(pin, AUXILIARY_CORES)
        self.assertNotIn(pin, CANDIDATE_CORES)
        return pin

    def test_harness_d_pin_gate_is_formal_only(self):
        model, trusted_pin, historical_pin = self._harness_with_trusted_pin()
        pin_identity = {"mode": "PIN", "selected_revision": trusted_pin,
                        "label": None, "selector": None}
        # ALLOW: the canonical pin, declared by the manifest and recorded as PIN.
        self.assertEqual(self.manifest.get("pinned_geargrafx"), trusted_pin)
        self.assertIsNone(_formal_pin_problem(trusted_pin, pin_identity, trusted_pin))
        # DENY: the superseded pin, even when identity and legacy field agree.
        old_identity = dict(pin_identity, selected_revision=historical_pin)
        self.assertIn("not the required pin",
                      _formal_pin_problem(historical_pin, old_identity, trusted_pin))
        # DENY: an arbitrary/unknown revision.
        unknown = "f" * 40
        self.assertIn("not the required pin",
                      _formal_pin_problem(unknown, dict(pin_identity,
                                                       selected_revision=unknown),
                                          trusted_pin))
        # DENY: candidate evidence, even when it names the canonical pin.
        candidate = {"mode": "CANDIDATE", "selected_revision": trusted_pin,
                     "label": "candidate",
                     "selector": "GEARGRAFX_CORE_REVISION=" + trusted_pin}
        self.assertIn("candidate identity",
                      _formal_pin_problem(trusted_pin, candidate, trusted_pin))
        # DENY: missing identity (never inferred from the legacy pin field).
        self.assertIn("missing", _formal_pin_problem(trusted_pin, None, trusted_pin))
        # DENY: the legacy field contradicts the identity's selection.
        self.assertIn("contradicts",
                      _formal_pin_problem(historical_pin, pin_identity, trusted_pin))
        # The harness manifest validator refuses every non-canonical pin.
        for bad in (historical_pin, unknown, "", None):
            tampered = dict(self.manifest)
            tampered["pinned_geargrafx"] = bad
            with self.assertRaisesRegex(ValueError, "BLOCKED"):
                model.validate_experimental_manifest(tampered)
        missing = dict(self.manifest)
        missing.pop("pinned_geargrafx", None)
        with self.assertRaisesRegex(ValueError, "BLOCKED"):
            model.validate_experimental_manifest(missing)

    def test_harness_d_rejects_rom_digest_mismatch(self):
        model, _, _ = self._harness_with_trusted_pin()
        mismatched = dict(self.manifest)
        mismatched["rom_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "BLOCKED"):
            model.verify_d_rom_bytes(self.exp, mismatched)
        missing = dict(self.manifest)
        missing.pop("rom_sha256", None)
        with self.assertRaisesRegex(ValueError, "BLOCKED"):
            model.verify_d_rom_bytes(self.exp, missing)

    def test_harness_d_rejects_fake_rts_body(self):
        model, _, _ = self._harness_with_trusted_pin()
        proto = self.manifest["labels"]["cd_base_proto_entry"]
        tampered = bytearray(self.exp)
        tampered[proto - 0xE000] = 0x60  # fabricated immediate return
        with self.assertRaisesRegex(ValueError, "BLOCKED"):
            model.verify_d_rom_slot_targets(bytes(tampered), self.manifest)

    def test_harness_d_rejects_stub_tamper(self):
        model, _, _ = self._harness_with_trusted_pin()
        api_slot_02 = self.manifest["labels"]["api_slot_02"]
        tampered = bytearray(self.exp)
        tampered[api_slot_02 - 0xE000 + 1] ^= 0xFF  # wrong 2nd-hop dest
        with self.assertRaisesRegex(ValueError, "BLOCKED"):
            model.verify_d_rom_slot_targets(bytes(tampered), self.manifest)

    def test_harness_d_rejects_missing_target(self):
        import copy
        model, _, _ = self._harness_with_trusted_pin()
        manifest = copy.deepcopy(self.manifest)
        manifest["cd_base_proto"].pop("proto_entry", None)
        manifest.get("labels", {}).pop("cd_base_proto_entry", None)
        with self.assertRaisesRegex(ValueError, "BLOCKED"):
            model.verify_d_rom_slot_targets(self.exp, manifest)

    def test_harness_d_rejects_manifest_mismatch(self):
        import copy
        model, _, _ = self._harness_with_trusted_pin()
        manifest = copy.deepcopy(self.manifest)
        proto = manifest["labels"]["cd_base_proto_entry"]
        wrong = proto + 0x10 if proto + 0x10 <= 0xFFFF else proto - 0x10
        manifest["cd_base_proto"]["proto_entry"] = "$%04X" % wrong
        with self.assertRaisesRegex(ValueError, "BLOCKED"):
            model.verify_d_rom_slot_targets(self.exp, manifest)

    def _materialize_harness_model(self):
        dest_dir = self.work / "harness-ref"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / "g5_progress_model.py"
        if not dest.exists():
            try:
                out = subprocess.run(
                    ["git", "-C", str(ROOT), "show",
                     f"{HARNESS_REF}:tools/g5_progress_model.py"],
                    capture_output=True, timeout=60)
            except (OSError, subprocess.SubprocessError):
                return None
            if out.returncode != 0:
                return None
            dest.write_bytes(out.stdout)
        return dest

    def test_commercial_media_is_not_run(self):
        status = self.evidence["commercial"]["status"]
        self.assertIn(status, ("NOT_RUN", "BLOCKED"))
        blob = json.dumps(self.evidence["commercial"])
        # Sanitized: no filenames, hashes, images, traces, or absolute paths.
        self.assertNotIn(".cue", blob)
        self.assertNotIn(".CUE", blob)
        self.assertNotRegex(blob, r"[0-9a-f]{64}")
        self.assertNotRegex(blob, r"[A-Za-z]:\\|/home/|/Users/")
        if status == "NOT_RUN":
            self.assertEqual(self.evidence["commercial"]["reason"],
                             "./rom carries no CUE; synthetic media only")


if __name__ == "__main__":
    unittest.main()
