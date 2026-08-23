from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("ps4_feedback", ROOT / "bridge" / "ps4_feedback.py")
assert SPEC and SPEC.loader
ps4_feedback = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = ps4_feedback
SPEC.loader.exec_module(ps4_feedback)


class FeedbackReportTests(unittest.TestCase):
    def test_decodes_report_05_motor_and_light_fields(self):
        raw = bytearray(32)
        raw[:11] = bytes([0x05, 0x07, 0, 0, 0x34, 0xA2, 1, 2, 3, 4, 5])

        report = ps4_feedback.parse_ds4_feedback(memoryview(raw))

        self.assertIsNotNone(report)
        self.assertTrue(report.motor_valid)
        self.assertEqual(report.weak_motor, 0x34)
        self.assertEqual(report.strong_motor, 0xA2)
        self.assertEqual((report.led_red, report.led_green, report.led_blue), (1, 2, 3))
        self.assertEqual((report.flash_on, report.flash_off), (4, 5))
        self.assertEqual(report.raw, bytes(raw))

    def test_ignores_other_report_ids_and_wrong_lengths(self):
        self.assertIsNone(ps4_feedback.parse_ds4_feedback(bytes([0x11]) + bytes(31)))
        self.assertIsNone(ps4_feedback.parse_ds4_feedback(bytes([0x05]) + bytes(30)))

    def test_motor_valid_comes_from_low_flag_bit(self):
        raw = bytearray(32)
        raw[0] = 0x05
        raw[1] = 0x02
        report = ps4_feedback.parse_ds4_feedback(raw)
        self.assertIsNotNone(report)
        self.assertFalse(report.motor_valid)


if __name__ == "__main__":
    unittest.main()
