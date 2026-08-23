#!/usr/bin/env python3
"""Decode the small useful portion of a PS4 DS4 output report."""
from __future__ import annotations

from dataclasses import dataclass


DS4_FEEDBACK_REPORT_ID = 0x05
DS4_FEEDBACK_REPORT_SIZE = 32


@dataclass(frozen=True)
class DS4Feedback:
    raw: bytes
    flags: int
    weak_motor: int
    strong_motor: int
    led_red: int
    led_green: int
    led_blue: int
    flash_on: int
    flash_off: int

    @property
    def motor_valid(self) -> bool:
        return bool(self.flags & 0x01)


def parse_ds4_feedback(data: bytes | bytearray | memoryview) -> DS4Feedback | None:
    """Return decoded report 0x05 data, or None for another/malformed report."""
    raw = bytes(data)
    if len(raw) != DS4_FEEDBACK_REPORT_SIZE or raw[0] != DS4_FEEDBACK_REPORT_ID:
        return None
    return DS4Feedback(
        raw=raw,
        flags=raw[1],
        weak_motor=raw[4],
        strong_motor=raw[5],
        led_red=raw[6],
        led_green=raw[7],
        led_blue=raw[8],
        flash_on=raw[9],
        flash_off=raw[10],
    )
