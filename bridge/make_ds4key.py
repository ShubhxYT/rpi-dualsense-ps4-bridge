#!/usr/bin/env python3
"""Build the combined DS4Key blob expected by ffsds4.

The input bundle remains the source of truth.  This utility writes the
derived file atomically and never prints key material.
"""
from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

from Cryptodome.PublicKey import RSA
from Cryptodome.Util.number import inverse


DS4KEY_SIZE = 0x590


def fixed(value: int, size: int) -> bytes:
    return value.to_bytes(size, "big")


def build(auth_dir: Path) -> bytes:
    serial_file = (auth_dir / "serial.txt").read_bytes()
    identity_signature = (auth_dir / "sig.bin").read_bytes()
    key = RSA.import_key((auth_dir / "key.pem").read_bytes())

    if not key.has_private() or key.size_in_bits() != 2048:
        raise ValueError("key.pem must contain a 2048-bit RSA private key")
    # GP2040-CE's three-file format stores the controller serial as exactly
    # 16 hexadecimal ASCII characters. Its uploader left-pads that value to
    # 32 hex characters, then decodes it to the 16-byte binary identity field.
    try:
        serial_text = serial_file.decode("ascii")
        if len(serial_text) != 16:
            raise ValueError
        serial = bytes.fromhex(serial_text.rjust(32, "0"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ValueError(
            "serial.txt must contain exactly 16 hexadecimal ASCII characters"
        ) from error
    if len(identity_signature) != 256:
        raise ValueError("sig.bin must contain exactly 256 bytes")

    # ffsds4's DS4FullKeyBlock stores all RSA integers in big-endian form.
    # Its CRT consistency check specifically expects q^-1 mod p for pq.
    dp = key.d % (key.p - 1)
    dq = key.d % (key.q - 1)
    pq = inverse(key.q, key.p)
    identity = serial + fixed(key.n, 256) + fixed(key.e, 256)
    private = b"".join(fixed(value, 128) for value in (key.p, key.q, dp, dq, pq))
    result = identity + identity_signature + private
    if len(result) != DS4KEY_SIZE:
        raise AssertionError(f"unexpected DS4Key size: {len(result)}")
    return result


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_name, path)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("auth_dir", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    atomic_write(args.output, build(args.auth_dir))
    print(f"validated and wrote DS4Key ({DS4KEY_SIZE} bytes)")


if __name__ == "__main__":
    main()
