#!/bin/sh
set -eu

G=/sys/kernel/config/usb_gadget/ps4_full
M=/dev/ffs-ps4
if test -e "$G/UDC" && test -n "$(cat "$G/UDC")"; then
  printf '\n' > "$G/UDC"
fi
test ! -L "$G/configs/c.1/ffs.ps4" || unlink "$G/configs/c.1/ffs.ps4"
test ! -d "$G/functions/ffs.ps4" || rmdir "$G/functions/ffs.ps4"
mountpoint -q "$M" && umount "$M" || true
