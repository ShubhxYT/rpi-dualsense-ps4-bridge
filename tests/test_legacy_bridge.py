#!/usr/bin/env python3
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("legacy_bridge", ROOT / "legacy" / "ps4_full_bridge.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class DescriptorTests(unittest.TestCase):
    def test_reference_descriptor_is_complete(self):
        self.assertEqual(len(bridge.REPORT_DESC), 481)
        self.assertIn(bytes((0x85, 0xF0)), bridge.REPORT_DESC)
        self.assertIn(bytes((0x85, 0xF3)), bridge.REPORT_DESC)

    def test_functionfs_descriptor_length(self):
        blob = bridge.descriptor_blob()
        self.assertEqual(int.from_bytes(blob[4:8], "little"), len(blob))
        self.assertEqual(int.from_bytes(blob[12:16], "little"), 4)
        self.assertEqual(int.from_bytes(blob[16:20], "little"), 4)

    def test_neutral_report(self):
        report = bridge.gamepad_report({}, {}, 0)
        self.assertEqual(len(report), 64)
        self.assertEqual(report[:6], bytes((1, 128, 128, 128, 128, 8)))
        self.assertEqual(report[29], 0x1B)
        self.assertEqual(report[32], 0)
        self.assertEqual(report[34:42], bytes((0x80, 0xC0, 0x73, 0x1D)) * 2)

    def test_feature_response_includes_report_id(self):
        class FakeAuth:
            def signing_state(self): return bytes(15)
            def next_signature(self): return bytes(63)
        response = bridge.feature(FakeAuth(), 0x02, 37)
        self.assertEqual(len(response), 37)
        self.assertEqual(response[0], 0x02)


if __name__ == "__main__":
    unittest.main()
