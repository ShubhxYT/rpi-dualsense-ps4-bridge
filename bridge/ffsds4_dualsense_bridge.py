#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless ffsds4 gadget driven by a Bluetooth DualSense controller.

This integration targets dogtopus/ffsds4 revision
0827203660f59dfa80e36f9accf4aef0ea90a05e and is distributed under the
same GPL-3.0-or-later terms.
"""
from __future__ import annotations

import argparse
import functools
import logging
import os
import re
import struct
import threading
import time
from pathlib import Path

import ffsds4lib
from ffsds4lib import console, ds4
from functionfs.gadget import ConfigFunctionFFSSubprocess, GadgetSubprocessManager


LOG = logging.getLogger("ffsds4.dualsense")
EVENT = struct.Struct("@llHHi")
INPUT_GATE = Path(os.environ.get("PS4_INPUT_GATE", "/run/ps4-bridge/input-enabled"))
EV_SYN = 0
EV_KEY = 1
EV_ABS = 3
SYN_REPORT = 0


class HeadlessConsole:
    """Prevent the upstream interactive console from exiting under systemd."""

    def __init__(self, _function: object) -> None:
        pass

    def cmdloop(self) -> None:
        return


console.Console = HeadlessConsole


def controller_path() -> str | None:
    try:
        blocks = Path("/proc/bus/input/devices").read_text().split("\n\n")
    except OSError:
        return None
    for block in blocks:
        if "DualSense Wireless Controller" not in block:
            continue
        if "Motion Sensors" in block or "Touchpad" in block:
            continue
        match = re.search(r"Handlers=.*\b(event\d+)\b", block)
        if match:
            return "/dev/input/" + match.group(1)
    return None


BUTTONS = {
    304: ds4.ButtonType.cross,
    305: ds4.ButtonType.circle,
    307: ds4.ButtonType.triangle,
    308: ds4.ButtonType.square,
    310: ds4.ButtonType.l1,
    311: ds4.ButtonType.r1,
    312: ds4.ButtonType.l2,
    313: ds4.ButtonType.r2,
    314: ds4.ButtonType.share,
    315: ds4.ButtonType.option,
    316: ds4.ButtonType.ps,
    317: ds4.ButtonType.l3,
    318: ds4.ButtonType.r3,
    330: ds4.ButtonType.touchpad,
}


def dpad_position(x: int, y: int) -> ds4.DPadPosition:
    return {
        (0, -1): ds4.DPadPosition.n,
        (1, -1): ds4.DPadPosition.ne,
        (1, 0): ds4.DPadPosition.e,
        (1, 1): ds4.DPadPosition.se,
        (0, 1): ds4.DPadPosition.s,
        (-1, 1): ds4.DPadPosition.sw,
        (-1, 0): ds4.DPadPosition.w,
        (-1, -1): ds4.DPadPosition.nw,
    }.get((x, y), ds4.DPadPosition.neutral)


class DualSenseReader:
    def __init__(self, tracker: ds4.DS4StateTracker) -> None:
        self.tracker = tracker
        self.axes: dict[int, int] = {0: 128, 1: 128, 2: 0, 3: 128, 4: 128, 5: 0, 16: 0, 17: 0}
        self.buttons: dict[int, int] = {}
        self.input_enabled = True
        # /run is recreated at boot, so every boot intentionally starts ON.
        INPUT_GATE.write_text("1\n")
        INPUT_GATE.chmod(0o660)
        self.thread = threading.Thread(target=self.run, name="DualSenseReader", daemon=True)
        self.gate_thread = threading.Thread(target=self.watch_input_gate, name="PS4InputGate", daemon=True)

    def start(self) -> None:
        self.gate_thread.start()
        self.thread.start()

    def watch_input_gate(self) -> None:
        LOG.info("PS4 USB input gate enabled")
        while True:
            try:
                value = INPUT_GATE.read_text().strip()
                if value not in ("0", "1"):
                    raise ValueError("gate value must be 0 or 1")
                enabled = value == "1"
                if enabled != self.input_enabled:
                    self.input_enabled = enabled
                    self.commit()
                    LOG.info("PS4 USB inputs %s", "enabled" if enabled else "disabled")
            except (OSError, ValueError) as error:
                LOG.warning("cannot read PS4 input gate: %s", error)
            time.sleep(0.1)

    def neutralize(self) -> None:
        self.axes.update({0: 128, 1: 128, 2: 0, 3: 128, 4: 128, 5: 0, 16: 0, 17: 0})
        self.buttons.clear()
        self.commit()

    def commit(self) -> None:
        with self.tracker.start_modify_report() as report:
            if not self.input_enabled:
                report.set_stick(left=(128, 128), right=(128, 128))
                report.set_dpad(ds4.DPadPosition.neutral)
                report.triggers[0] = 0
                report.triggers[1] = 0
                for button in ds4.ButtonType:
                    report.set_button(button, False)
                return
            report.set_stick(
                left=(self.axes[0], self.axes[1]),
                right=(self.axes[3], self.axes[4]),
            )
            report.set_dpad(dpad_position(self.axes[16], self.axes[17]))
            report.triggers[0] = self.axes[2]
            report.triggers[1] = self.axes[5]
            for code, button in BUTTONS.items():
                pressed = bool(self.buttons.get(code, 0))
                if button == ds4.ButtonType.l2:
                    pressed = pressed or self.axes[2] > 0
                elif button == ds4.ButtonType.r2:
                    pressed = pressed or self.axes[5] > 0
                report.set_button(button, pressed)

    def consume(self, device: object) -> None:
        while True:
            raw = device.read(EVENT.size)
            if len(raw) != EVENT.size:
                raise OSError("short evdev read")
            _seconds, _micros, event_type, code, value = EVENT.unpack(raw)
            if event_type == EV_ABS and code in self.axes:
                self.axes[code] = max(-1, min(255, value)) if code in (16, 17) else max(0, min(255, value))
            elif event_type == EV_KEY and code in BUTTONS:
                self.buttons[code] = value
            elif event_type == EV_SYN and code == SYN_REPORT:
                self.commit()

    def run(self) -> None:
        while True:
            path = controller_path()
            if path is None:
                self.neutralize()
                time.sleep(1)
                continue
            try:
                LOG.info("DualSense input connected: %s", path)
                with open(path, "rb", buffering=0) as device:
                    self.consume(device)
            except OSError as error:
                LOG.warning("DualSense input unavailable: %s", error)
                self.neutralize()
                time.sleep(1)


class DualSenseDS4Function(ffsds4lib.DS4Function):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.dualsense_reader = DualSenseReader(self.tracker)
        self.dualsense_reader.start()


def create_gadget(args: argparse.Namespace) -> GadgetSubprocessManager:
    return GadgetSubprocessManager(
        args=args,
        config_list=[{
            "function_list": [functools.partial(
                ConfigFunctionFFSSubprocess,
                getFunction=functools.partial(
                    DualSenseDS4Function,
                    os.path.abspath(args.ds4key),
                    aligned=args.aligned,
                ),
            )],
            "MaxPower": 500,
            "lang_dict": {0x409: {"configuration": "Authenticated PS4 controller"}},
        }],
        # Retain ffsds4's proven third-party-controller USB identity.
        idVendor=0x1D6B,
        idProduct=0x0104,
        lang_dict={0x409: {
            "product": "FFSDS4 composite device",
            "manufacturer": "python-functionfs",
        }},
    )


def parse_args() -> argparse.Namespace:
    parser = GadgetSubprocessManager.getArgumentParser(
        description="Authenticated DS4 FunctionFS bridge driven by DualSense Bluetooth input."
    )
    parser.add_argument("-k", "--ds4key", required=True)
    parser.add_argument("-a", "--aligned", action="store_true")
    parser.add_argument("-l", "--log-level", default="INFO")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logging.basicConfig(level=args.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with create_gadget(args) as gadget:
        LOG.info("ffsds4 USB gadget ready")
        gadget.waitForever()


if __name__ == "__main__":
    main()
