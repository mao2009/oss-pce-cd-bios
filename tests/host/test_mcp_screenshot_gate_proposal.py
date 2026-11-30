"""Proposal scaffolding for the MCP screenshot-gate (Issues #915, #932, #103).

Synthetic-only. Nothing here runs Geargrafx, builds the desktop frontend,
touches ./rom/, or captures a screen. A PASS here is NOT live-frontend or
real-core evidence; frontend-absent work stays BLOCKED_ENV with a reason.

Scope pins (proposal stage):

- #103 baseline: tools/mcp_checkpoint.py REQUIRED covers the PC/MPR/RAM/
  trace checkpoint and deliberately excludes get_screenshot and
  controller_button (the #915 new scope).
- Bounding discipline: MAX_LINE / MAX_QUEUED_BYTES / MAX_REPLY_BYTES stay
  positive integer caps; oversize/overflow is FAIL, never unbounded growth.
- Proposal doc: docs/proposal/mcp-screenshot-gate.md records the pin,
  the BLOCKED-without-binary semantics, and the no-live-evidence boundary.
"""

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import mcp_checkpoint as m  # noqa: E402

PROPOSAL_DOC = REPO_ROOT / "docs" / "proposal" / "mcp-screenshot-gate.md"


class ProposalScopeTests(unittest.TestCase):
    def test_required_excludes_screenshot_tools(self):
        """#915 is new scope: REQUIRED must not silently gain screenshot tools."""
        self.assertNotIn("get_screenshot", m.REQUIRED)
        self.assertNotIn("controller_button", m.REQUIRED)
        for name in ("load_media", "debug_pause", "debug_reset",
                     "debug_continue", "set_breakpoint",
                     "get_huc6280_status", "read_memory", "write_memory",
                     "set_trace_log", "get_trace_log"):
            self.assertIn(name, m.REQUIRED)

    def test_bounding_caps_are_positive_ints(self):
        """Bounding discipline reused by the proposal: finite integer caps."""
        for attr in ("MAX_LINE", "MAX_QUEUED_BYTES", "MAX_REPLY_BYTES"):
            value = getattr(m, attr)
            self.assertIsInstance(value, int)
            self.assertGreater(value, 0)

    def test_missing_binary_maps_to_blocked_exit_3(self):
        """Missing-binary policy: BLOCKED (exit 3 analog), never PASS."""
        status, reason, _ = m.run_session("/nonexistent/geargrafx", "/nonexistent/rom.pce")
        self.assertEqual(status, "BLOCKED")
        self.assertIn("missing", reason)
        # main() maps BLOCKED to exit 3 without reading the ROM when the
        # binary is absent (run_session returns before any ROM access).
        self.assertEqual(m.main(["--binary", "/nonexistent/geargrafx",
                                 "--rom", "/nonexistent/rom.pce"]), 3)

    def test_proposal_doc_records_blocked_boundary(self):
        """Proposal doc exists and records pin, BLOCKED, and no-live-evidence."""
        self.assertTrue(PROPOSAL_DOC.is_file(), f"missing {PROPOSAL_DOC}")
        text = PROPOSAL_DOC.read_text(encoding="utf-8")
        for marker in ("b49ae82a012eade566d72e9d61c9d95a5caa4da3",
                       "BLOCKED_ENV",
                       "PROPOSAL ONLY",
                       "schema_mismatch",
                       "synthetic",
                       "./rom/"):
            self.assertIn(marker, text)


if __name__ == "__main__":
    unittest.main()
