#!/usr/bin/env python3
"""Generate the pinned GP2040-CE PS4 HID descriptor include.

This generator intentionally copies only the descriptor data.  Authentication
and USB-gadget logic are implemented by this project, not imported firmware.
"""
from pathlib import Path
import re
import sys

REFERENCE_COMMIT = "b136ec9250c2fd2f9734467c3a3872378aa29f62"


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: generate_reference_assets.py /path/to/PS4Descriptors.h")
    source = Path(sys.argv[1]).read_text()
    block = source.split("static const uint8_t ps4_report_descriptor[] =", 1)[1].split("};", 1)[0]
    block = re.sub(r"//.*", "", block)
    values = [int(value, 16) for value in re.findall(r"0x[0-9A-Fa-f]+", block)]
    if len(values) != 481:
        raise SystemExit(f"unexpected descriptor length: {len(values)}")
    output = Path(__file__).with_name("generated") / "ps4_report_descriptor.h"
    output.parent.mkdir(exist_ok=True)
    lines = [
        "/* Generated from GP2040-CE " + REFERENCE_COMMIT + " (MIT). */",
        "#pragma once",
        "static const unsigned char ps4_report_descriptor[] = {",
    ]
    for index in range(0, len(values), 12):
        lines.append("    " + ", ".join(f"0x{value:02x}" for value in values[index:index + 12]) + ",")
    lines.extend(["};", ""])
    output.write_text("\n".join(lines))
    output.with_name("ps4_report_descriptor.bin").write_bytes(bytes(values))


if __name__ == "__main__":
    main()
