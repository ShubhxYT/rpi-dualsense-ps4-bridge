#!/bin/sh
set -eu

G=/sys/kernel/config/usb_gadget/ps4_full
M=/dev/ffs-ps4

modprobe libcomposite
mkdir -p "$M"
mkdir -p "$G"
# DualShock 4 hardware is a USB full-speed device.  Advertising high-speed on
# the Pi changes HID polling semantics and does not match the emulated identity.
printf full-speed > "$G/max_speed"
printf 0x054c > "$G/idVendor"
printf 0x09cc > "$G/idProduct"
printf 0x0100 > "$G/bcdDevice"
printf 0x0200 > "$G/bcdUSB"
# Match the pinned GP2040-CE device descriptor: manufacturer/product strings,
# no USB serial number, no configuration string, and 100 mA MaxPower.
rmdir "$G/strings/0x409" 2>/dev/null || true
mkdir -p "$G/strings/0x409"
printf 'Open Stick Community' > "$G/strings/0x409/manufacturer"
printf 'GP2040-CE (PS4)' > "$G/strings/0x409/product"
rmdir "$G/configs/c.1/strings/0x409" 2>/dev/null || true
printf 50 > "$G/configs/c.1/MaxPower"
mkdir -p "$G/functions/ffs.ps4"
mountpoint -q "$M" || mount -t functionfs ps4 "$M"
ln -s "$G/functions/ffs.ps4" "$G/configs/c.1/ffs.ps4" 2>/dev/null || true
