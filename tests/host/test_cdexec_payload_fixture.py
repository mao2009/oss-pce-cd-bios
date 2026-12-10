"""Issue #240: 合成 CD_EXEC ロードペイロード fixture の host 検査（エミュレータ・cc65・ROM 不要）。"""
import hashlib
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cdexec_payload_fixture as fx  # noqa: E402


def good_sector():
    return fx.build_sector(fx.PAYLOAD_CODE, 0)


def raw_sector(length, entry_off=0, code=None):
    """長さ・entry を生値で書いたセクタ（build_sector の範囲検査を迂回する負例用）。"""
    body = fx.PAYLOAD_CODE if code is None else code
    header = fx.MAGIC + length.to_bytes(2, "little") + entry_off.to_bytes(2, "little")
    return (header + body).ljust(fx.SECTOR_BYTES, b"\x00")


class PayloadFixturePositiveTests(unittest.TestCase):
    def test_pinned_hashes_match_recomputed_values(self):
        self.assertEqual(hashlib.sha256(fx.PAYLOAD_CODE).hexdigest(), fx.EXPECTED_CODE_SHA256)
        self.assertEqual(hashlib.sha256(good_sector()).hexdigest(), fx.EXPECTED_SECTOR_SHA256)

    def test_code_bytes_are_pinned_literally(self):
        # ハッシュは同じバイト列から導出されるため、符号化の誤りを捕まえるにはリテラル比較が必要
        self.assertEqual(fx.PAYLOAD_CODE, bytes.fromhex("a9a58d003fa95a8d013f60"))

    def test_listing_is_consistent_and_writes_only_marker(self):
        self.assertEqual(len(fx.PAYLOAD_CODE), 11)
        self.assertEqual(fx.PAYLOAD_CODE[-1], 0x60)  # RTS
        # STA abs の宛先は $3F00 / $3F01 のみ（マーカー外へ書かない）
        stores = [code for code, text in fx.LISTING if text.startswith("STA")]
        self.assertEqual([int.from_bytes(s[1:3], "little") for s in stores], [fx.MARKER_ADDR, fx.MARKER_ADDR + 1])

    def test_sector_layout(self):
        s = good_sector()
        self.assertEqual(len(s), fx.SECTOR_BYTES)
        self.assertEqual(s[:4], fx.MAGIC)
        self.assertEqual(int.from_bytes(s[4:6], "little"), len(fx.PAYLOAD_CODE))
        self.assertEqual(int.from_bytes(s[6:8], "little"), 0)
        self.assertEqual(s[fx.HDR_BYTES:fx.HDR_BYTES + len(fx.PAYLOAD_CODE)], fx.PAYLOAD_CODE)
        self.assertEqual(set(s[fx.HDR_BYTES + len(fx.PAYLOAD_CODE):]), {0})

    def test_load_payload_accepts_good_sector(self):
        plan = fx.load_payload(good_sector())
        self.assertEqual(plan.dest, fx.PLACE_BASE)
        self.assertEqual(plan.entry, fx.EXPECTED_ENTRY)
        self.assertEqual(plan.code, fx.PAYLOAD_CODE)

    def test_marker_check(self):
        self.assertTrue(fx.marker_present(b"\xa5\x5a"))
        self.assertFalse(fx.marker_present(b"\x00\x00"))
        self.assertFalse(fx.marker_present(b"\xa5"))

    def test_size_boundaries_for_builder_and_structural_check(self):
        self.assertEqual(len(fx.build_sector(bytes(fx.MAX_PAYLOAD))), fx.SECTOR_BYTES)
        self.assertEqual(fx.plan_load(fx.build_sector(bytes(fx.MAX_PAYLOAD))).code, bytes(fx.MAX_PAYLOAD))
        with self.assertRaises(ValueError):
            fx.build_sector(b"")
        with self.assertRaises(ValueError):
            fx.build_sector(bytes(fx.MAX_PAYLOAD + 1))
        with self.assertRaises(ValueError):
            fx.build_sector(b"\x60", entry_offset=1)


class PayloadFixtureNegativeTests(unittest.TestCase):
    def assertReason(self, reason, fn, *args):
        with self.assertRaises(fx.PayloadError) as ctx:
            fn(*args)
        self.assertEqual(ctx.exception.reason, reason)

    def test_no_media(self):
        self.assertReason("NO_MEDIA", fx.load_payload, None)

    def test_short_or_long_sector(self):
        self.assertReason("BAD_SECTOR_SIZE", fx.load_payload, good_sector()[:-1])
        self.assertReason("BAD_SECTOR_SIZE", fx.load_payload, good_sector() + b"\x00")
        self.assertReason("BAD_SECTOR_SIZE", fx.load_payload, b"")

    def test_bad_magic(self):
        s = bytearray(good_sector())
        s[0] ^= 0xFF
        self.assertReason("BAD_MAGIC", fx.load_payload, bytes(s))

    def test_invalid_length(self):
        for length in (0, fx.MAX_PAYLOAD + 1, 0xFFFF):
            with self.subTest(length=length):
                self.assertReason("BAD_LENGTH", fx.load_payload, raw_sector(length))

    def test_entry_not_inside_payload(self):
        self.assertReason("BAD_ENTRY", fx.load_payload, raw_sector(len(fx.PAYLOAD_CODE), len(fx.PAYLOAD_CODE)))
        self.assertReason("BAD_ENTRY", fx.load_payload, raw_sector(len(fx.PAYLOAD_CODE), 0xFFFF))

    def test_destination_entry_mismatch(self):
        # entry = dest + entry_off が expected entry と一致しない場合（entry 検査で拒否）
        cases = {"entry_shift": 0x3001, "overlaps_marker": 0x3F00, "far_outside": 0xFFF0}
        for name, dest in cases.items():
            with self.subTest(case=name):
                self.assertReason("BAD_DEST", fx.load_payload, good_sector(), dest)

    def test_destination_below_region_reached_by_region_check(self):
        # entry_off=1 なら dest=$2FFF で entry が $3000 に一致するため、領域検査（下限）で拒否される
        s = fx.build_sector(fx.PAYLOAD_CODE, 1)
        self.assertReason("BAD_DEST", fx.plan_load, s, 0x2FFF)

    def test_max_payload_at_base_stays_below_marker(self):
        code = bytes(fx.MAX_PAYLOAD)
        plan = fx.plan_load(fx.build_sector(code, 0), fx.PLACE_BASE)
        self.assertLess(plan.dest + len(plan.code), fx.MARKER_ADDR)

    def test_corrupted_payload_byte_fails_sha(self):
        s = bytearray(good_sector())
        s[fx.HDR_BYTES + 1] ^= 0x01
        self.assertReason("BAD_SHA256", fx.load_payload, bytes(s))

    def test_corrupted_padding_byte_fails_sha(self):
        s = bytearray(good_sector())
        s[-1] ^= 0x01
        self.assertReason("BAD_SHA256", fx.load_payload, bytes(s))

    def test_structural_check_does_not_hide_sha_corruption_as_success(self):
        s = bytearray(good_sector())
        s[fx.HDR_BYTES] ^= 0x80
        fx.plan_load(bytes(s))  # 構造は正しいので通る
        self.assertReason("BAD_SHA256", fx.load_payload, bytes(s))


# 既知扱いの入力には、合成 fixture の設計値（EXPECTED_ENTRY など）を使わず、純正由来ではない別の合成値を使う。
SYNTHETIC_KNOWN_VALUE = 0x1234
# 参照契約のキー集合は fixture モジュールとは独立にここでリテラル固定する。
# fixture 側の定数と参照ケースから同じキーを削除しても、このピンが無ければテストは通ってしまう。
PINNED_REFERENCE_FIELDS = ("entry", "mpr", "stack", "irq", "args", "return", "side_effects", "pc")


class ReferenceCaseTests(unittest.TestCase):
    """安全な非実行参照ケース: 未確定値は UNKNOWN(None)、純正 JSR は実行しない（許可数 0）、判定は常に BLOCKED。"""

    def test_unknown_reference_fields_are_null_not_guessed(self):
        # 観点: 参照値の None 保持（未確定を 0 や既定値で埋めない）と、キー集合の独立ピン
        self.assertEqual(fx.REFERENCE_CONTRACT_FIELDS, PINNED_REFERENCE_FIELDS)
        self.assertEqual(tuple(fx.REFERENCE_CASE), PINNED_REFERENCE_FIELDS)
        self.assertTrue(all(value is None for value in fx.REFERENCE_CASE.values()))

    def test_reference_jsr_allowance_is_zero_policy_not_execution_count(self):
        # REFERENCE_JSR_ALLOWED は許可数（方針の上限）。非実行参照ケースは JSR を実行しないため、
        # 実行回数（0）の測定値と混同しない。
        self.assertEqual(fx.REFERENCE_JSR_ALLOWED, 0)

    def test_every_authorization_combination_stays_blocked(self):
        for authorized in (False, True):
            for monitored in (False, True):
                for known in (False, True):
                    value = SYNTHETIC_KNOWN_VALUE if known else None
                    with self.subTest(authorized=authorized, monitored=monitored, known=known):
                        verdict, reasons = fx.decide_reference_jsr(value, value, value, authorized, monitored)
                        self.assertEqual(verdict, "BLOCKED")
                        self.assertIn("GUARD_173_UNPROVEN", reasons)
                        self.assertEqual("NOT_AUTHORIZED" in reasons, not authorized)
                        self.assertEqual("NOT_MONITORED" in reasons, not monitored)

    def test_unknown_reason_present_exactly_when_value_is_none(self):
        for known in (False, True):
            value = SYNTHETIC_KNOWN_VALUE if known else None
            with self.subTest(known=known):
                _, reasons = fx.decide_reference_jsr(value, value, value, authorized=True, monitored=True)
                for name in ("UNKNOWN_ENTRY", "UNKNOWN_MPR", "UNKNOWN_STACK"):
                    self.assertEqual(name in reasons, not known)

    def test_unknown_fields_are_listed_as_block_reasons(self):
        _, reasons = fx.decide_reference_jsr(None, None, None, authorized=True, monitored=True)
        self.assertEqual(reasons, ["UNKNOWN_ENTRY", "UNKNOWN_MPR", "UNKNOWN_STACK", "GUARD_173_UNPROVEN"])

    def test_reference_case_carries_no_code_material(self):
        # 観点: 命令列・セクタ内容の混入なし（値は None のみで、自作ペイロードのバイト列を含まない）
        self.assertFalse(any(isinstance(v, (bytes, bytearray)) for v in fx.REFERENCE_CASE.values()))
        self.assertNotIn(fx.PAYLOAD_CODE.hex(), repr(fx.REFERENCE_CASE))

    def test_contract_reference_is_blocked_for_every_combination(self):
        for authorized in (False, True):
            for monitored in (False, True):
                with self.subTest(authorized=authorized, monitored=monitored):
                    verdict, reasons = fx.decide_reference_contract(authorized=authorized, monitored=monitored)
                    expected = [f"UNKNOWN_{name.upper()}" for name in PINNED_REFERENCE_FIELDS]
                    expected += [] if authorized else ["NOT_AUTHORIZED"]
                    expected += [] if monitored else ["NOT_MONITORED"]
                    expected += ["GUARD_173_UNPROVEN"]
                    self.assertEqual(verdict, "BLOCKED")
                    self.assertEqual(reasons, expected)

    def test_known_synthetic_values_still_stay_blocked(self):
        # 全項目に既知の合成値を入れても、#173 の遮断未証明があるので許可されない。
        case = {name: SYNTHETIC_KNOWN_VALUE for name in PINNED_REFERENCE_FIELDS}
        verdict, reasons = fx.decide_reference_contract(case, authorized=True, monitored=True)
        self.assertEqual(verdict, "BLOCKED")
        self.assertEqual(reasons, ["GUARD_173_UNPROVEN"])

    def test_missing_reference_keys_fail_closed(self):
        # キーが欠けた参照ケースは、欠けた分を UNKNOWN として列挙し、常に BLOCKED。
        verdict, reasons = fx.decide_reference_contract({}, authorized=True, monitored=True)
        self.assertEqual(verdict, "BLOCKED")
        self.assertEqual(reasons, [f"UNKNOWN_{name.upper()}" for name in PINNED_REFERENCE_FIELDS]
                         + ["GUARD_173_UNPROVEN"])

    def test_contract_reference_lists_each_unknown_field(self):
        _, reasons = fx.decide_reference_contract(authorized=True, monitored=True)
        self.assertEqual(reasons, [f"UNKNOWN_{name.upper()}" for name in PINNED_REFERENCE_FIELDS]
                         + ["GUARD_173_UNPROVEN"])


class PayloadCaseMatrixTests(unittest.TestCase):
    """#240 のケース種別（正常・範囲外・破損/長さ不正・宛先逸脱・媒体無し）の網羅。"""

    def cases(self):
        good = good_sector()
        bad_magic = bytearray(good)
        bad_magic[0] ^= 0xFF
        bad_code = bytearray(good)
        bad_code[fx.HDR_BYTES + 1] ^= 0x01
        bad_padding = bytearray(good)
        bad_padding[-1] ^= 0x01
        return {
            "normal": [(lambda: fx.load_payload(good), None)],
            "out-of-range": [
                (lambda: fx.load_payload(raw_sector(0)), "BAD_LENGTH"),
                (lambda: fx.load_payload(raw_sector(fx.MAX_PAYLOAD + 1)), "BAD_LENGTH"),
                (lambda: fx.load_payload(raw_sector(0xFFFF)), "BAD_LENGTH"),
                (lambda: fx.load_payload(raw_sector(len(fx.PAYLOAD_CODE), len(fx.PAYLOAD_CODE))), "BAD_ENTRY"),
                (lambda: fx.load_payload(raw_sector(len(fx.PAYLOAD_CODE), 0xFFFF)), "BAD_ENTRY"),
            ],
            "corrupt-or-wrong-length": [
                (lambda: fx.load_payload(good[:-1]), "BAD_SECTOR_SIZE"),
                (lambda: fx.load_payload(good + b"\x00"), "BAD_SECTOR_SIZE"),
                (lambda: fx.load_payload(b""), "BAD_SECTOR_SIZE"),
                (lambda: fx.load_payload(bytes(bad_magic)), "BAD_MAGIC"),
                (lambda: fx.load_payload(bytes(bad_code)), "BAD_SHA256"),
                (lambda: fx.load_payload(bytes(bad_padding)), "BAD_SHA256"),
            ],
            "destination-escape": [
                (lambda: fx.load_payload(good, 0x3001), "BAD_DEST"),
                (lambda: fx.load_payload(good, fx.MARKER_ADDR), "BAD_DEST"),
                (lambda: fx.load_payload(good, 0xFFF0), "BAD_DEST"),
                (lambda: fx.load_payload(good, 0), "BAD_DEST"),
                (lambda: fx.plan_load(fx.build_sector(fx.PAYLOAD_CODE, 1), 0x2FFF), "BAD_DEST"),
            ],
            "no-media": [(lambda: fx.load_payload(None), "NO_MEDIA")],
        }

    def test_every_case_kind_has_at_least_one_case(self):
        self.assertEqual(set(self.cases()), set(fx.CASE_KINDS))
        for kind, entries in self.cases().items():
            with self.subTest(kind=kind):
                self.assertTrue(entries)

    def test_cases_produce_expected_reason_or_plan(self):
        for kind, entries in self.cases().items():
            for fn, reason in entries:
                with self.subTest(kind=kind, reason=reason):
                    if reason is None:
                        plan = fn()
                        self.assertEqual((plan.dest, plan.entry, plan.code),
                                         (fx.PLACE_BASE, fx.EXPECTED_ENTRY, fx.PAYLOAD_CODE))
                    else:
                        with self.assertRaises(fx.PayloadError) as ctx:
                            fn()
                        self.assertEqual(ctx.exception.reason, reason)

    def test_every_reason_is_exercised_and_classified(self):
        exercised = {reason for entries in self.cases().values() for _, reason in entries if reason}
        self.assertEqual(exercised, set(fx.REASON_KINDS))
        self.assertEqual(set(fx.REASON_KINDS.values()), set(fx.CASE_KINDS) - {"normal"})

    def test_region_upper_bound_is_unreachable_under_entry_invariant(self):
        # entry_off >= 0 かつ dest + entry_off == EXPECTED_ENTRY なので dest <= EXPECTED_ENTRY。
        # 長さは MAX_PAYLOAD 以下なので、MARKER_ADDR を超える宛先は存在しない（上限検査は防御のみ）。
        self.assertLessEqual(fx.EXPECTED_ENTRY + fx.MAX_PAYLOAD, fx.MARKER_ADDR)


class ContractClassificationTests(unittest.TestCase):
    """CD_EXEC 契約の CONFIRMED / UNCONFIRMED / DEV-ONLY 分類の形式（確度の昇格は台帳テストが検査）。"""

    def entries(self):
        return fx.CONTRACT_CLASSIFICATION

    def test_vocabulary_is_fixed(self):
        self.assertEqual(set(fx.CONTRACT_CLASSES), {"CONFIRMED", "UNCONFIRMED", "DEV-ONLY"})
        self.assertEqual(set(fx.CONTRACT_ASPECTS),
                         {"input", "output", "side-effect", "control-transfer"})

    def test_entries_are_well_formed_and_unique(self):
        ids = [entry["id"] for entry in self.entries()]
        self.assertEqual(len(ids), len(set(ids)))
        for entry in self.entries():
            with self.subTest(id=entry["id"]):
                self.assertIn(entry["classification"], fx.CONTRACT_CLASSES)
                self.assertIn(entry["aspect"], fx.CONTRACT_ASPECTS)
                self.assertTrue(entry["item"])
                self.assertTrue(entry["source"])

    def test_every_class_and_aspect_is_covered(self):
        self.assertEqual({e["classification"] for e in self.entries()}, set(fx.CONTRACT_CLASSES))
        self.assertEqual({e["aspect"] for e in self.entries()}, set(fx.CONTRACT_ASPECTS))

    def test_dev_only_entries_do_not_claim_a_bios_contract_row(self):
        for entry in self.entries():
            with self.subTest(id=entry["id"]):
                if entry["classification"] == "DEV-ONLY":
                    self.assertRegex(entry["id"], r"^DEV-")
                    self.assertTrue(entry["source"].startswith("tests/host/"))
                else:
                    self.assertRegex(entry["id"], r"^[A-Z]\d+$")
                    self.assertTrue(entry["source"].startswith(fx.LEDGER_DOC))


if __name__ == "__main__":
    unittest.main()
