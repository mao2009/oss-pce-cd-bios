"""Issue #240: 合成 CD_EXEC ロードペイロード fixture（開発専用・原作・ROM/媒体不要）。

BIOS でも CD_EXEC 実装でもなく、System Card や商用データに由来しない。
命令列は HuC6280（65C02 互換部分集合）を手で符号化した自作コード。

合成セクタ（2048 バイト）のレイアウト:
  0..3  magic b"CDLP"
  4..5  ペイロード長（リトルエンディアン、1..MAX_PAYLOAD）
  6..7  ペイロード内の entry オフセット（リトルエンディアン、< 長さ）
  8..   ペイロード本体、以降は 0 埋めで 2048 バイトへ

配置契約: ペイロードは PLACE_BASE ($3000) へ置かれ、expected entry は EXPECTED_ENTRY ($3000)。
ペイロードは [PLACE_BASE, MARKER_ADDR) に収まり、RTS で戻る（呼び出し側は JSR）。
マーカー: 実行後 $3F00 = $A5, $3F01 = $5A。

負例の reason: NO_MEDIA / BAD_SECTOR_SIZE / BAD_MAGIC / BAD_LENGTH / BAD_ENTRY / BAD_DEST / BAD_SHA256。

本書は CD_EXEC の契約を CONFIRMED / UNCONFIRMED / DEV-ONLY に分類する（CONTRACT_CLASSIFICATION）。
分類は既存の台帳（docs/cd-exec-contract-ledger.md）の確度を昇格させない。callee の項目は CONFIRMED にしない。
非実行参照ケース（REFERENCE_CASE）は全項目 UNKNOWN(None) を保持し、判定は常に BLOCKED。
参照契約のフィールドは caller 側の入力候補と callee の主張を同じキーで持つが、None はどちらも未確定を意味し、
callee の主張を caller の事実として扱わない。
"""
import hashlib

SECTOR_BYTES = 2048
MAGIC = b"CDLP"
HDR_BYTES = 8
MAX_PAYLOAD = SECTOR_BYTES - HDR_BYTES
PLACE_BASE = 0x3000
MARKER_ADDR = 0x3F00
MARKER_BYTES = b"\xa5\x5a"
EXPECTED_ENTRY = 0x3000

# (符号化バイト, ニーモニック)。自作の 11 バイト。
LISTING = (
    (b"\xa9\xa5", "LDA #$A5"),
    (b"\x8d\x00\x3f", "STA $3F00"),
    (b"\xa9\x5a", "LDA #$5A"),
    (b"\x8d\x01\x3f", "STA $3F01"),
    (b"\x60", "RTS"),
)
PAYLOAD_CODE = b"".join(code for code, _ in LISTING)
# 以下の SHA-256 と EXPECTED_ENTRY は合成 fixture の設計値（純正 BIOS・純正 callee 由来ではない）。
EXPECTED_CODE_SHA256 = "7bd3e70e73d178b492c8b3d216b53ab1faaa385cdfa4fc6c1301b0cdaa1392f6"
EXPECTED_SECTOR_SHA256 = "530822389a169917a6ef775b5ddd972556eaf684558436e5b3b143fa5c8e9be2"

# ca65 相互照合用の正準ソース（自作。LISTING と同じ 5 命令のみ。JSR/JMP/BIOS 呼び出しを含まない）。
# tests/host/test_cdexec_payload_cc65_crosscheck.py がピン留め cc65 で組み立て、
# 先頭 len(PAYLOAD_CODE) バイトが PAYLOAD_CODE と一致することを確認する。
CA65_SOURCE = """\
.setcpu "huc6280"
.segment "CODE"
    lda #$A5
    sta $3F00
    lda #$5A
    sta $3F01
    rts
"""
# 上記ソースの link 用最小構成（PLACE_BASE=$3000 配置の検証用。実コア実行の配線ではない）。
CA65_LINK_CFG = """\
MEMORY {
    RAM: start = $3000, size = $0F00, fill = yes, fillval = $00, file = %O;
}
SEGMENTS {
    CODE: load = RAM, type = rw;
}
"""

# 負例 reason -> ケース種別。plan_load / load_payload が返し得る reason をすべて分類する。
# host テストが各種別に最低 1 例あることと、全 reason が実行されることを確認する。
CASE_KINDS = ("normal", "out-of-range", "corrupt-or-wrong-length", "destination-escape", "no-media")
REASON_KINDS = {
    "NO_MEDIA": "no-media",
    "BAD_SECTOR_SIZE": "corrupt-or-wrong-length",
    "BAD_MAGIC": "corrupt-or-wrong-length",
    "BAD_LENGTH": "out-of-range",
    "BAD_ENTRY": "out-of-range",
    "BAD_DEST": "destination-escape",
    "BAD_SHA256": "corrupt-or-wrong-length",
}

# 契約項目の分類語彙。
# CONFIRMED: 出典（呼出側ソースまたは本リポジトリの状態）が直接支える項目。
# UNCONFIRMED: 出典が無い・矛盾する、または実行でしか決まらない callee の振る舞い。
# DEV-ONLY: 本リポジトリの合成 fixture / 非実行参照ケースだけの契約。BIOS の契約ではない。
CONTRACT_CLASSES = ("CONFIRMED", "UNCONFIRMED", "DEV-ONLY")
CONTRACT_ASPECTS = ("input", "output", "side-effect", "control-transfer")
LEDGER_DOC = "docs/cd-exec-contract-ledger.md"
# (id, aspect, classification, item, source)。id が台帳の行 ID なら出典はその行。
# DEV-ONLY の id は "DEV-" で始まり、出典は本リポジトリの fixture・テストだけを指す。
CONTRACT_CLASSIFICATION = (
    {"id": "A1", "aspect": "input", "classification": "CONFIRMED",
     "item": "固定版 HuCC に CD_EXEC の呼出しは無く、呼出側の引数期待も無い",
     "source": f"{LEDGER_DOC} A1"},
    {"id": "A2", "aspect": "control-transfer", "classification": "CONFIRMED",
     "item": "SDK のオーバーレイ実行は $E00F を経由しない",
     "source": f"{LEDGER_DOC} A2"},
    {"id": "A3", "aspect": "input", "classification": "CONFIRMED",
     "item": "SDK が cd_read へ渡す値は CD_EXEC 入力の候補に過ぎない",
     "source": f"{LEDGER_DOC} A3"},
    {"id": "C3", "aspect": "side-effect", "classification": "CONFIRMED",
     "item": "呼出側は読込み後に MPR2-6 を設定して $4000 へ入る（元値へ戻す記述は無い）",
     "source": f"{LEDGER_DOC} C3"},
    {"id": "B1", "aspect": "control-transfer", "classification": "UNCONFIRMED",
     "item": "成功時に CD_EXEC は呼出側へ戻らない（HYPOTHESIS のみ）",
     "source": f"{LEDGER_DOC} B1"},
    {"id": "B2", "aspect": "output", "classification": "UNCONFIRMED",
     "item": "失敗時の戻りの有無と戻り値",
     "source": f"{LEDGER_DOC} B2"},
    {"id": "C1", "aspect": "input", "classification": "UNCONFIRMED",
     "item": "入口時の引数・MPR・SP・IRQ 状態",
     "source": f"{LEDGER_DOC} C1"},
    {"id": "C2", "aspect": "output", "classification": "UNCONFIRMED",
     "item": "戻り時の保存・破壊レジスタ",
     "source": f"{LEDGER_DOC} C2"},
    {"id": "C4", "aspect": "side-effect", "classification": "UNCONFIRMED",
     "item": "読込みエラー時に MPRn が壊れるか",
     "source": f"{LEDGER_DOC} C4"},
    {"id": "D1", "aspect": "control-transfer", "classification": "UNCONFIRMED",
     "item": "成功時の PC と読込み先アドレスの関係",
     "source": f"{LEDGER_DOC} D1"},
    {"id": "D2", "aspect": "input", "classification": "UNCONFIRMED",
     "item": "引数の意味（トラック/セクタ、転送先、個数、$20F8-$20FF）",
     "source": f"{LEDGER_DOC} D2"},
    {"id": "E1", "aspect": "control-transfer", "classification": "UNCONFIRMED",
     "item": "callee を実行して上記を確認することは BLOCKED",
     "source": f"{LEDGER_DOC} E1"},
    {"id": "F1", "aspect": "control-transfer", "classification": "CONFIRMED",
     "item": "slot $05 は本リポジトリの ROM・API テーブルで呼出し可能になっていない",
     "source": f"{LEDGER_DOC} F1"},
    {"id": "DEV-SECTOR", "aspect": "input", "classification": "DEV-ONLY",
     "item": "合成セクタの CDLP ヘッダと 2048 バイト長",
     "source": "tests/host/cdexec_payload_fixture.py (build_sector)"},
    {"id": "DEV-PAYLOAD", "aspect": "side-effect", "classification": "DEV-ONLY",
     "item": "合成 payload は $3F00/$3F01 のマーカーだけを書き、RTS で戻る",
     "source": "tests/host/cdexec_payload_fixture.py (PAYLOAD_CODE, MARKER_ADDR)"},
    {"id": "DEV-ENTRY", "aspect": "control-transfer", "classification": "DEV-ONLY",
     "item": "PLACE_BASE=$3000 と EXPECTED_ENTRY=$3000 の配置契約",
     "source": "tests/host/cdexec_payload_fixture.py (PLACE_BASE, EXPECTED_ENTRY)"},
    {"id": "DEV-HASHES", "aspect": "output", "classification": "DEV-ONLY",
     "item": "EXPECTED_CODE_SHA256 / EXPECTED_SECTOR_SHA256 は合成設計値",
     "source": "tests/host/cdexec_payload_fixture.py (EXPECTED_CODE_SHA256, EXPECTED_SECTOR_SHA256)"},
    {"id": "DEV-REASONS", "aspect": "input", "classification": "DEV-ONLY",
     "item": "負例 reason の集合（REASON_KINDS）",
     "source": "tests/host/cdexec_payload_fixture.py (REASON_KINDS)"},
    {"id": "DEV-REFERENCE", "aspect": "input", "classification": "DEV-ONLY",
     "item": "非実行参照ケースは全項目 None、純正 JSR の許可数は 0（実行回数の測定値ではない）",
     "source": "tests/host/cdexec_payload_fixture.py (REFERENCE_CASE)"},
)

# 安全な非実行参照ケース（純正参照入力を模すが、命令・アドレスは持たない）。未確定値は None（UNKNOWN）。
# 非実行参照ケースは JSR を実行しない（実行回数 0）。REFERENCE_JSR_ALLOWED は許可数（方針の上限）であり、
# 実行回数の測定値ではない。危険な純正 JSR は #173 の実行時遮断が証明されるまで許可しない。
REFERENCE_JSR_ALLOWED = 0
# caller 側の入力候補（entry, mpr, stack, irq, args）と callee の主張（return, side_effects, pc）。
# 値 None は未確定を意味し、callee の主張を caller の事実として扱わない。
REFERENCE_CONTRACT_FIELDS = ("entry", "mpr", "stack", "irq", "args", "return", "side_effects", "pc")
REFERENCE_CASE = {name: None for name in REFERENCE_CONTRACT_FIELDS}


class PayloadError(ValueError):
    def __init__(self, reason, detail=""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


class LoadPlan:
    def __init__(self, dest, entry, code):
        self.dest = dest
        self.entry = entry
        self.code = code


def build_sector(code, entry_offset=0):
    """合成セクタを作る。範囲外の長さ・entry は ValueError（負例の生成元にはテストで raw 改変を使う）。"""
    if not 1 <= len(code) <= MAX_PAYLOAD:
        raise ValueError("payload length out of range")
    if not 0 <= entry_offset < len(code):
        raise ValueError("entry offset out of range")
    header = MAGIC + len(code).to_bytes(2, "little") + entry_offset.to_bytes(2, "little")
    return (header + bytes(code)).ljust(SECTOR_BYTES, b"\x00")


def plan_load(sector, dest=PLACE_BASE):
    """構造検査のみ（SHA は見ない）。媒体・サイズ・magic・長さ・entry・宛先を検査する。"""
    if sector is None:
        raise PayloadError("NO_MEDIA")
    if len(sector) != SECTOR_BYTES:
        raise PayloadError("BAD_SECTOR_SIZE", str(len(sector)))
    if bytes(sector[:4]) != MAGIC:
        raise PayloadError("BAD_MAGIC")
    length = int.from_bytes(sector[4:6], "little")
    entry_off = int.from_bytes(sector[6:8], "little")
    if not 1 <= length <= MAX_PAYLOAD:
        raise PayloadError("BAD_LENGTH", str(length))
    if entry_off >= length:
        raise PayloadError("BAD_ENTRY", str(entry_off))
    if dest + entry_off != EXPECTED_ENTRY:
        raise PayloadError("BAD_DEST", f"entry {dest + entry_off:#06x} != {EXPECTED_ENTRY:#06x}")
    # 防御的検査: 現在の entry 不変条件では dest > PLACE_BASE かつ末尾超過は到達しない
    if dest < PLACE_BASE or dest + length > MARKER_ADDR:
        raise PayloadError("BAD_DEST", f"[{dest:#06x}, {dest + length:#06x}) outside region")
    code = bytes(sector[HDR_BYTES:HDR_BYTES + length])
    return LoadPlan(dest=dest, entry=dest + entry_off, code=code)


def verify_sector_sha256(sector):
    if hashlib.sha256(bytes(sector)).hexdigest() != EXPECTED_SECTOR_SHA256:
        raise PayloadError("BAD_SHA256")


def load_payload(sector, dest=PLACE_BASE):
    """#242 の入口。構造検査の後にセクタ SHA-256 を照合し、成功時に LoadPlan を返す。"""
    plan = plan_load(sector, dest)
    verify_sector_sha256(sector)
    return plan


def marker_present(marker_bytes):
    """$3F00..$3F01 の 2 バイトを受け取り、マーカーと一致するかを返す。"""
    return bytes(marker_bytes) == MARKER_BYTES


def _blocked_reasons(unknown, authorized, monitored):
    reasons = [f"UNKNOWN_{name.upper()}" for name in unknown]
    if not authorized:
        reasons.append("NOT_AUTHORIZED")
    if not monitored:
        reasons.append("NOT_MONITORED")
    reasons.append("GUARD_173_UNPROVEN")
    return reasons


def decide_reference_jsr(entry=None, mpr=None, stack=None, authorized=False, monitored=False):
    """純正参照入力の JSR 判定。実行は一切せず、常に BLOCKED を返す（許可数は REFERENCE_JSR_ALLOWED = 0）。

    許可数は方針の上限で、実行回数の測定値ではない。この関数は許可数を消費するゲートではなく、
    未確定の entry/MPR/stack、未承認、監視不足、および #173 の遮断未証明を理由に列挙する fail-closed の判定である。
    方針スタブであり、許可領域外（RAM・I/O・MPR）の検査は行わない（ゲートではない）。
    """
    unknown = [name for name, value in (("entry", entry), ("mpr", mpr), ("stack", stack)) if value is None]
    return "BLOCKED", _blocked_reasons(unknown, authorized, monitored)


def decide_reference_contract(case=None, authorized=False, monitored=False):
    """契約の全項目（入力・出力・副作用・制御移譲）の参照ケース判定。実行はせず常に BLOCKED。

    REFERENCE_CONTRACT_FIELDS のうち None(UNKNOWN) の項目を列挙する。既知の合成値を与えても
    #173 の遮断未証明が残るため、許可にはならない。
    """
    case = REFERENCE_CASE if case is None else case
    unknown = [name for name in REFERENCE_CONTRACT_FIELDS if case.get(name) is None]
    return "BLOCKED", _blocked_reasons(unknown, authorized, monitored)
