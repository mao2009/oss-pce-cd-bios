"""Issue #240: 合成 CD_EXEC ペイロードの ca65 独立照合（ピン留め cc65）。

手符号化の PAYLOAD_CODE が、正準ソース CA65_SOURCE をピン留め ca65/ld65 で
組み立てた結果と一致することを確認する。不一致は手符号化の誤りを意味する。
cc65 不在時は requires_cc65 に従い SKIP（make test の required モードでは FAIL）。
実コア実行・ROM・商用バイトは扱わない。
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests" / "host"))

from tools.environment import executable, requires_cc65  # noqa: E402

import cdexec_payload_fixture as fx  # noqa: E402


def assemble_source(source, cfg):
    """正準ソースを組み立て、出力バイナリの全バイトを返す。"""
    with tempfile.TemporaryDirectory() as tmp:
        src, cfg_path = Path(tmp) / "payload.s", Path(tmp) / "payload.cfg"
        obj, out = Path(tmp) / "payload.o", Path(tmp) / "payload.bin"
        src.write_text(source)
        cfg_path.write_text(cfg)
        subprocess.run([executable("ca65"), str(src), "-o", str(obj)],
                       check=True, capture_output=True, text=True)
        subprocess.run([executable("ld65"), "-C", str(cfg_path), "-o", str(out), str(obj)],
                       check=True, capture_output=True, text=True)
        return out.read_bytes()


@requires_cc65
class Ca65CrossCheckTests(unittest.TestCase):
    def test_assembled_bytes_match_pinned_code(self):
        image = assemble_source(fx.CA65_SOURCE, fx.CA65_LINK_CFG)
        self.assertEqual(image[:len(fx.PAYLOAD_CODE)], fx.PAYLOAD_CODE)

    def test_assembled_length_and_terminator(self):
        image = assemble_source(fx.CA65_SOURCE, fx.CA65_LINK_CFG)
        code = image[:len(fx.PAYLOAD_CODE)]
        self.assertEqual(len(code), 11)
        self.assertEqual(code[-1], 0x60)  # RTS（呼び出し側は JSR、前方参照の JMP は持たない）

    def test_source_covers_every_listing_mnemonic(self):
        # ソースと LISTING の双方向の乖離を捕まえる（照合が空振りしないため）。
        lowered = fx.CA65_SOURCE.lower()
        for _, mnemonic in fx.LISTING:
            parts = mnemonic.split(None, 1)
            self.assertIn(parts[0].lower(), lowered)
            if len(parts) > 1:
                self.assertIn(parts[1].lower(), lowered)

    def test_source_contains_no_genuine_abi_material(self):
        # 自作のみ：純正 ABI/スロット参照・BIOS 呼び出し・分岐による外部移譲を含まない。
        lowered = fx.CA65_SOURCE.lower()
        for token in ("e00f", "57359", "cd_exec", "jsr", "jmp", "bios", "branch", "bra"):
            self.assertNotIn(token, lowered)


if __name__ == "__main__":
    unittest.main()
