#!/usr/bin/env python3
"""Authenticated DS4 FunctionFS gadget backed by a Bluetooth DualSense.

Auth framing and feature data follow GP2040-CE commit
b136ec9250c2fd2f9734467c3a3872378aa29f62 (MIT).
"""
from __future__ import annotations

import binascii
import logging
import os
import re
import select
import signal
import struct
import subprocess
import threading
import time
from pathlib import Path

ROOT = Path("/dev/ffs-ps4")
AUTH = Path("/etc/ps4-controller-auth")
UDC = Path("/sys/kernel/config/usb_gadget/ps4_full/UDC")
EVENT = struct.Struct("@llHHi")
REPORT_DESC = Path(__file__).with_name("generated").joinpath("ps4_report_descriptor.bin").read_bytes()
LOG = logging.getLogger("ps4-full-bridge")
TEST_EVENT = threading.Event()

CALIBRATION = bytes.fromhex("feff0e000400d4222addbb225edd812284dd1c021c02851fb0e0c620b5e0b12083df0c00")
DEFINITION = bytes.fromhex(
    "212704ef002c5608003d00e8030400ff7f0d0d000000000d8403000000000000000000000000000000000000000000"
)
MAC = bytes(6) + bytes.fromhex("082500") + bytes(6)
VERSION = b"Jun  9 2017\0\0\0\0\0" + b"12:36:41\0\0\0\0\0\0\0\0" + bytes.fromhex("000108b40100000007a0102000a00200")
RESET = bytes((0, 0x38, 0x38, 0, 0, 0, 0))


def crc32(data: bytes) -> int:
    return binascii.crc32(data) & 0xFFFFFFFF


def controller_path() -> str | None:
    for block in Path("/proc/bus/input/devices").read_text().split("\n\n"):
        if "DualSense Wireless Controller" not in block or "Motion Sensors" in block or "Touchpad" in block:
            continue
        match = re.search(r"Handlers=.*\b(event\d+)\b", block)
        if match:
            return "/dev/input/" + match.group(1)
    return None


def descriptor_blob() -> bytes:
    # FunctionFS v2: header, FS/HS counts, interface + HID + IN/OUT endpoints.
    def group(interval: int) -> bytes:
        interface = struct.pack("<BBBBBBBBB", 9, 4, 0, 0, 2, 3, 0, 0, 0)
        hid = struct.pack("<BBHBBBH", 9, 0x21, 0x0111, 0, 1, 0x22, len(REPORT_DESC))
        endpoint_in = struct.pack("<BBBBHB", 7, 5, 0x81, 3, 64, interval)
        endpoint_out = struct.pack("<BBBBHB", 7, 5, 0x03, 3, 64, interval)
        return interface + hid + endpoint_in + endpoint_out

    body = struct.pack("<II", 4, 4) + group(1) + group(1)
    return struct.pack("<III", 3, 12 + len(body), 3) + body


class Auth:
    def __init__(self) -> None:
        key = AUTH / "key.pem"
        serial = (AUTH / "serial.txt").read_bytes()
        signature = (AUTH / "sig.bin").read_bytes()
        if len(serial) != 16 or len(signature) != 256:
            raise RuntimeError("invalid PS4 auth serial/signature size")
        check = subprocess.run(
            ["openssl", "pkey", "-in", str(key), "-check", "-noout"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if check.returncode:
            raise RuntimeError("invalid PS4 RSA private key")
        modulus_text = subprocess.check_output(
            ["openssl", "rsa", "-in", str(key), "-noout", "-modulus"],
            stderr=subprocess.DEVNULL, text=True,
        ).strip()
        modulus = bytes.fromhex(modulus_text.split("=", 1)[1])
        if len(modulus) != 256:
            raise RuntimeError("PS4 RSA key is not 2048 bits")
        exponent = (65537).to_bytes(256, "big")
        self.key, self.serial, self.signature = key, serial, signature
        self.public = modulus + exponent
        self.nonce = bytearray(256)
        self.nonce_id = 0
        self.response = bytes(1064)
        self.ready = False
        self.chunk = 0
        LOG.info("authentication credentials validated")

    def accept_page(self, payload: bytes) -> None:
        if len(payload) == 64 and payload[0] == 0xF0:
            payload = payload[1:]
        if len(payload) != 63:
            return
        frame = bytes((0xF0,)) + payload
        if crc32(frame[:60]) != int.from_bytes(frame[60:64], "little"):
            return
        nonce_id, page = payload[0], payload[1]
        if page > 4 or (page and nonce_id != self.nonce_id):
            self.ready = False
            return
        if page == 0:
            self.nonce_id, self.chunk, self.ready = nonce_id, 0, False
        count = 32 if page == 4 else 56
        self.nonce[page * 56:page * 56 + count] = frame[4:4 + count]
        if page == 4:
            signed = subprocess.run(
                ["openssl", "dgst", "-sha256", "-sign", str(self.key),
                 "-sigopt", "rsa_padding_mode:pss", "-sigopt", "rsa_pss_saltlen:32"],
                input=bytes(self.nonce), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
            ).stdout
            if len(signed) != 256:
                raise RuntimeError("unexpected RSA signature size")
            self.response = signed + self.serial + self.public + self.signature + bytes(24)
            self.ready = True
            LOG.info("authentication response ready for nonce id %d", self.nonce_id)

    def signing_state(self) -> bytes:
        frame = bytearray((0xF2, self.nonce_id, 0 if self.ready else 16)) + bytearray(9)
        frame += crc32(frame).to_bytes(4, "little")
        return bytes(frame[1:])

    def next_signature(self) -> bytes:
        frame = bytearray((0xF1, self.nonce_id, self.chunk, 0))
        frame += self.response[self.chunk * 56:self.chunk * 56 + 56].ljust(56, b"\0")
        frame += crc32(frame).to_bytes(4, "little")
        self.chunk = (self.chunk + 1) % 19
        if self.chunk == 0:
            self.ready = False
            LOG.info("authentication response delivered for nonce id %d", self.nonce_id)
        return bytes(frame[1:])


def feature(auth: Auth, report_id: int, length: int) -> bytes:
    values = {
        0x02: CALIBRATION, 0x03: DEFINITION, 0x12: MAC,
        0xA3: VERSION, 0xF2: auth.signing_state(), 0xF3: RESET,
    }
    value = auth.next_signature() if report_id == 0xF1 else values.get(report_id, b"")
    # FunctionFS owns raw ep0, so unlike TinyUSB callbacks the report ID must
    # be included in the control-transfer data stage.
    return (bytes((report_id,)) + value)[:length].ljust(length, b"\0")


def gamepad_report(axes: dict[int, int], buttons: dict[int, int], counter: int) -> bytes:
    data = bytearray(64)
    data[0] = 1
    data[1:5] = bytes(max(0, min(255, axes.get(code, 128))) for code in (0, 1, 3, 4))
    hat = {(0, -1): 0, (1, -1): 1, (1, 0): 2, (1, 1): 3, (0, 1): 4,
           (-1, 1): 5, (-1, 0): 6, (-1, -1): 7}.get((axes.get(16, 0), axes.get(17, 0)), 8)
    data[5] = hat | (buttons.get(308, 0) << 4) | (buttons.get(304, 0) << 5) | (buttons.get(305, 0) << 6) | (buttons.get(307, 0) << 7)
    data[6] = (buttons.get(310, 0) | buttons.get(311, 0) << 1 | (axes.get(2, 0) > 0) << 2 |
               (axes.get(5, 0) > 0) << 3 | buttons.get(314, 0) << 4 | buttons.get(315, 0) << 5 |
               buttons.get(317, 0) << 6 | buttons.get(318, 0) << 7)
    data[7] = buttons.get(316, 0) | buttons.get(330, 0) << 1 | ((counter & 0x3F) << 2)
    data[8:10] = bytes((max(0, min(255, axes.get(2, 0))), max(0, min(255, axes.get(5, 0)))))
    data[10:12] = (int(time.monotonic() * 1000) & 0xFFFF).to_bytes(2, "little")
    data[29] = 0x1B  # battery level 11, charging
    data[32] = 0     # no active touch contacts
    # Two released contacts at the DS4 touchpad centre (960, 471).
    data[34:38] = bytes((0x80, 0xC0, 0x73, 0x1D))
    data[38:42] = bytes((0x80, 0xC0, 0x73, 0x1D))
    return bytes(data)


def bind_udc() -> None:
    udcs = list(Path("/sys/class/udc").iterdir())
    if len(udcs) != 1:
        raise RuntimeError("expected exactly one USB device controller")
    UDC.write_text(udcs[0].name)


def drain_output(fd: int) -> None:
    """Consume rumble/light-bar output without blocking the input loop."""
    while True:
        try:
            os.read(fd, 512)
        except OSError:
            time.sleep(0.1)


def emit_probe(
    fd: int,
    axes: dict[int, int],
    buttons: dict[int, int],
    counter: int,
    duration: float,
    interval: float,
    include_report_id: bool = True,
) -> int:
    end = time.monotonic() + duration
    while time.monotonic() < end:
        payload = gamepad_report(axes, buttons, counter)
        os.write(fd, payload if include_report_id else payload[1:])
        counter += 1
        time.sleep(interval)
    return counter


def run_input_probe(fd: int, counter: int) -> int:
    neutral_axes: dict[int, int] = {}
    neutral_buttons: dict[int, int] = {}

    LOG.info("input probe preamble: synthetic PS button")
    counter = emit_probe(fd, neutral_axes, {316: 1}, counter, 0.8, 0.005)
    counter = emit_probe(fd, neutral_axes, neutral_buttons, counter, 4.0, 0.005)

    LOG.info("input probe 1: one RIGHT, normal 64-byte/200Hz")
    counter = emit_probe(fd, {16: 1}, neutral_buttons, counter, 0.30, 0.005)
    counter = emit_probe(fd, neutral_axes, neutral_buttons, counter, 3.0, 0.005)

    LOG.info("input probe 2: two RIGHT, 64-byte/50Hz")
    for _ in range(2):
        counter = emit_probe(fd, {16: 1}, neutral_buttons, counter, 0.20, 0.020)
        counter = emit_probe(fd, neutral_axes, neutral_buttons, counter, 0.35, 0.020)
    counter = emit_probe(fd, neutral_axes, neutral_buttons, counter, 3.0, 0.005)

    LOG.info("input probe 3: one LEFT, sparse two-report hold")
    os.write(fd, gamepad_report({16: -1}, neutral_buttons, counter))
    counter += 1
    time.sleep(0.30)
    os.write(fd, gamepad_report(neutral_axes, neutral_buttons, counter))
    counter += 1
    counter = emit_probe(fd, neutral_axes, neutral_buttons, counter, 3.0, 0.005)

    LOG.info("input probe 4: two LEFT, 63-byte/no-report-ID")
    for _ in range(2):
        counter = emit_probe(fd, {16: -1}, neutral_buttons, counter, 0.25, 0.005, False)
        counter = emit_probe(fd, neutral_axes, neutral_buttons, counter, 0.40, 0.005, False)
    counter = emit_probe(fd, neutral_axes, neutral_buttons, counter, 1.0, 0.005)
    LOG.info("input probe complete")
    return counter


def send_input(fd: int, axes: dict[int, int], buttons: dict[int, int]) -> None:
    counter = 0
    while True:
        try:
            if TEST_EVENT.is_set():
                TEST_EVENT.clear()
                counter = run_input_probe(fd, counter)
            os.write(fd, gamepad_report(axes, buttons, counter))
        except OSError:
            time.sleep(0.1)
            continue
        counter += 1
        time.sleep(0.005)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    signal.signal(signal.SIGUSR1, lambda *_: TEST_EVENT.set())
    auth = Auth()
    ep0 = os.open(ROOT / "ep0", os.O_RDWR)
    os.write(ep0, descriptor_blob())
    strings = b"PS4 Full Bridge\0"
    os.write(ep0, struct.pack("<IIIIH", 2, 18 + len(strings), 1, 1, 0x0409) + strings)
    bind_udc()
    ep_in = ep_out = source = None
    output_thread = input_thread = None
    axes: dict[int, int] = {}
    buttons: dict[int, int] = {}
    while True:
        if ep_in is None:
            try:
                ep_in = os.open(ROOT / "ep1", os.O_WRONLY | os.O_NONBLOCK)
                ep_out = os.open(ROOT / "ep2", os.O_RDONLY)
                output_thread = threading.Thread(target=drain_output, args=(ep_out,), daemon=True)
                output_thread.start()
                input_thread = threading.Thread(target=send_input, args=(ep_in, axes, buttons), daemon=True)
                input_thread.start()
            except OSError:
                time.sleep(0.1)
                continue
        if source is None:
            path = controller_path()
            if path:
                try:
                    source = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                    LOG.info("DualSense input attached: %s", path)
                except OSError:
                    pass
        reads = [ep0] + ([source] if source is not None else [])
        ready, _, _ = select.select(reads, [], [], 0.25)
        if ep0 in ready:
            raw = os.read(ep0, 12 * 8)
            for offset in range(0, len(raw), 12):
                request_type, request, value, _, length, kind = struct.unpack_from("<BBHHHB3x", raw, offset)
                if kind != 4:
                    continue
                report_id = value & 0xFF
                LOG.info(
                    "USB setup bm=%02x request=%02x value=%04x length=%d",
                    request_type, request, value, length,
                )
                if request_type & 0x80:
                    if request == 6 and value >> 8 == 0x22:
                        reply = REPORT_DESC[:length]
                    elif request == 1:
                        reply = feature(auth, report_id, length)
                    else:
                        reply = b""
                    os.write(ep0, reply)
                else:
                    payload = os.read(ep0, length) if length else b""
                    if request == 9 and report_id == 0xF0:
                        auth.accept_page(payload)
        if source is not None and source in ready:
            try:
                raw = os.read(source, EVENT.size * 64)
                for offset in range(0, len(raw) - EVENT.size + 1, EVENT.size):
                    _, _, kind, code, value = EVENT.unpack_from(raw, offset)
                    if kind == 1:
                        buttons[code] = value
                    elif kind == 3:
                        axes[code] = value
            except OSError:
                os.close(source)
                source = None
                axes.clear()
                buttons.clear()
                LOG.info("DualSense input disconnected; sending neutral state")


if __name__ == "__main__":
    main()
