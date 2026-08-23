from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "dualsense_rumble", ROOT / "bridge" / "dualsense_rumble.py"
)
assert SPEC and SPEC.loader
dualsense_rumble = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = dualsense_rumble
SPEC.loader.exec_module(dualsense_rumble)


class FakeDevice:
    def __init__(self, path: str):
        self.path = path
        self.effects = []
        self.writes = []
        self.closed = False

    def capabilities(self):
        return {0x15: [0x50]}

    def upload_effect(self, effect):
        self.effects.append(effect)
        return 9

    def write(self, *event):
        self.writes.append(event)

    def close(self):
        self.closed = True


class RumbleOutputTests(unittest.TestCase):
    def setUp(self):
        self.devices = []

        def input_device(path):
            device = FakeDevice(path)
            self.devices.append(device)
            return device

        self.evdev = SimpleNamespace(
            InputDevice=input_device,
            ecodes=SimpleNamespace(EV_FF=0x15, FF_RUMBLE=0x50),
            ff=SimpleNamespace(
                Rumble=lambda **values: SimpleNamespace(**values),
                EffectType=lambda **values: SimpleNamespace(**values),
                Trigger=lambda *values: values,
                Replay=lambda *values: values,
                Effect=lambda *values: SimpleNamespace(values=values),
            ),
        )

    def test_scales_bytes_to_full_16_bit_range(self):
        self.assertEqual(dualsense_rumble.byte_to_magnitude(0), 0)
        self.assertEqual(dualsense_rumble.byte_to_magnitude(1), 257)
        self.assertEqual(dualsense_rumble.byte_to_magnitude(255), 65535)

    def test_updates_one_effect_with_correct_motor_mapping_then_stops(self):
        with mock.patch.object(dualsense_rumble, "evdev", self.evdev):
            output = dualsense_rumble.DualSenseRumbleOutput(lambda: "/dev/input/event0")
            self.assertEqual(output.set_motors(strong=153, weak=245), "/dev/input/event0")
            output.set_motors(strong=65, weak=180)
            output.set_motors(strong=0, weak=0)

        self.assertEqual(len(self.devices), 1)
        self.assertEqual(len(self.devices[0].effects), 2)
        first_rumble = self.devices[0].effects[0].values[-1].ff_rumble_effect
        self.assertEqual(first_rumble.strong_magnitude, 153 * 257)
        self.assertEqual(first_rumble.weak_magnitude, 245 * 257)
        self.assertEqual(self.devices[0].effects[0].values[1], -1)
        self.assertEqual(self.devices[0].effects[1].values[1], 9)
        self.assertEqual(
            self.devices[0].writes,
            [(0x15, 9, 1), (0x15, 9, 1), (0x15, 9, 0)],
        )

    def test_zero_packet_does_not_open_controller(self):
        with mock.patch.object(dualsense_rumble, "evdev", self.evdev):
            output = dualsense_rumble.DualSenseRumbleOutput(lambda: "/dev/input/event0")
            self.assertIsNone(output.set_motors(strong=0, weak=0))
        self.assertEqual(self.devices, [])


if __name__ == "__main__":
    unittest.main()
