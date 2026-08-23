from __future__ import annotations

import subprocess
from pathlib import Path
import sys
import unittest
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import mode_switch  # noqa: E402


class ModeSwitchUiTests(unittest.TestCase):
    @mock.patch.object(mode_switch.subprocess, "run")
    def test_uses_fixed_noninteractive_sudo_command(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "queued")
        ok, output = mode_switch.request_mode("mr-star")
        self.assertTrue(ok)
        self.assertEqual(output, "queued")
        self.assertEqual(
            run.call_args.args[0],
            ["sudo", "-n", mode_switch.MODE_COMMAND, "mr-star"],
        )

    def test_rejects_unknown_mode(self):
        with self.assertRaises(ValueError):
            mode_switch.request_mode("anything-else")

    @mock.patch.object(mode_switch.subprocess, "run")
    def test_uses_fixed_ps4_session_wifi_command(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "switching")
        ok, output = mode_switch.request_ps4_network("wifi")
        self.assertTrue(ok)
        self.assertEqual(output, "switching")
        self.assertEqual(
            run.call_args.args[0],
            ["sudo", "-n", mode_switch.MODE_COMMAND, "ps4-wifi"],
        )

    def test_rejects_unknown_network_target(self):
        with self.assertRaises(ValueError):
            mode_switch.request_ps4_network("internet-sharing")


if __name__ == "__main__":
    unittest.main()
