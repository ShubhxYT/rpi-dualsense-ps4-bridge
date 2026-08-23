from __future__ import annotations

from pathlib import Path
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge"))
from bluetooth_reconnect import ReconnectBackoff, reconnect_paired_dualsense  # noqa: E402


class FakeBluetoothctl:
    def __init__(self, bonded: bool = True, connected: bool = False) -> None:
        self.bonded = bonded
        self.connected = connected
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, *args: str, timeout: float = 20) -> str:
        self.calls.append(args)
        if args == ("devices", "Paired"):
            return "Device 4C:B9:9B:02:D2:D3 DualSense Wireless Controller"
        if args[:1] == ("info",):
            return f"Bonded: {'yes' if self.bonded else 'no'}\nConnected: {'yes' if self.connected else 'no'}"
        if args[:1] == ("connect",):
            return "Connection successful"
        return "ok"


class ReconnectTests(unittest.TestCase):
    def test_connects_a_bonded_disconnected_dualsense(self):
        fake = FakeBluetoothctl()
        outcomes = reconnect_paired_dualsense(fake)
        self.assertIn(("trust", "4C:B9:9B:02:D2:D3"), fake.calls)
        self.assertIn(("connect", "4C:B9:9B:02:D2:D3"), fake.calls)
        self.assertIn("Connection successful", outcomes[0])

    def test_skips_an_unbonded_record(self):
        fake = FakeBluetoothctl(bonded=False)
        outcomes = reconnect_paired_dualsense(fake)
        self.assertNotIn(("connect", "4C:B9:9B:02:D2:D3"), fake.calls)
        self.assertIn("skipped unbonded", outcomes[0])

    def test_does_not_churn_an_existing_connection(self):
        fake = FakeBluetoothctl(connected=True)
        outcomes = reconnect_paired_dualsense(fake)
        self.assertNotIn(("connect", "4C:B9:9B:02:D2:D3"), fake.calls)
        self.assertIn("already connected", outcomes[0])

    def test_backoff_caps_and_resets(self):
        backoff = ReconnectBackoff()
        backoff.attempted(10)
        self.assertFalse(backoff.ready(14))
        self.assertTrue(backoff.ready(15))
        for moment in (15, 25, 45, 75):
            backoff.attempted(moment)
        self.assertEqual(backoff.delay, 30)
        backoff.reset()
        self.assertEqual(backoff.delay, 5)
        self.assertTrue(backoff.ready(0))


if __name__ == "__main__":
    unittest.main()
