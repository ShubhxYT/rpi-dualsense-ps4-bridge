#!/usr/bin/env python3
"""Decode Linux type-B DualSense touches for DS4 report forwarding."""
from __future__ import annotations

from dataclasses import dataclass


EV_SYN = 0x00
EV_ABS = 0x03
SYN_REPORT = 0x00
ABS_MT_SLOT = 0x2F
ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36
ABS_MT_TRACKING_ID = 0x39

DUALSENSE_TOUCH_MAX_X = 1919
DUALSENSE_TOUCH_MAX_Y = 1079
DS4_TOUCH_MAX_X = 1919
DS4_TOUCH_MAX_Y = 941


@dataclass
class TouchSlot:
    tracking_id: int = -1
    x: int = 0
    y: int = 0


def dualsense_to_ds4_touch(x: int, y: int) -> tuple[int, int]:
    """Map the 1920×1080 DualSense surface onto the 1920×942 DS4 surface."""
    x = max(0, min(DUALSENSE_TOUCH_MAX_X, x))
    y = max(0, min(DUALSENSE_TOUCH_MAX_Y, y))
    return x, round(y * DS4_TOUCH_MAX_Y / DUALSENSE_TOUCH_MAX_Y)


class TypeBTouchDecoder:
    """Track the two slots exposed by Linux's DualSense touchpad device."""

    def __init__(self) -> None:
        self.current_slot = 0
        self.slots = [TouchSlot(), TouchSlot()]

    def reset(self) -> None:
        self.current_slot = 0
        self.slots = [TouchSlot(), TouchSlot()]

    def feed(self, event_type: int, code: int, value: int) -> bool:
        """Consume an event and return true when a complete SYN frame arrives."""
        if event_type == EV_ABS:
            if code == ABS_MT_SLOT:
                self.current_slot = max(0, min(len(self.slots) - 1, value))
                return False
            slot = self.slots[self.current_slot]
            if code == ABS_MT_TRACKING_ID:
                slot.tracking_id = value
            elif code == ABS_MT_POSITION_X:
                slot.x = max(0, min(DUALSENSE_TOUCH_MAX_X, value))
            elif code == ABS_MT_POSITION_Y:
                slot.y = max(0, min(DUALSENSE_TOUCH_MAX_Y, value))
        return event_type == EV_SYN and code == SYN_REPORT

    def ds4_positions(self) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
        return tuple(
            dualsense_to_ds4_touch(slot.x, slot.y) if slot.tracking_id >= 0 else None
            for slot in self.slots
        )  # type: ignore[return-value]
