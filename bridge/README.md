# ffsds4 DualSense integration

This mode vendors the unmodified upstream `dogtopus/ffsds4` source at commit
`0827203660f59dfa80e36f9accf4aef0ea90a05e`, then supplies a small headless
adapter that feeds Bluetooth DualSense events into its DS4 state tracker.

The upstream project and `ffsds4_dualsense_bridge.py` are licensed
GPL-3.0-or-later. Keep `/opt/ffsds4/LICENSE.md` with every deployed copy.

`make_ds4key.py` converts the existing `key.pem`, `serial.txt`, and `sig.bin`
files into ffsds4's 1,424-byte `DS4FullKeyBlock`. The output and its inputs
must stay root-readable only.

The source `serial.txt` is GP2040-CE's 16-character hexadecimal representation.
The converter pads it to 32 hexadecimal characters and decodes it to the
16-byte binary identity field before combining the files.

The earlier experimental implementation and recovery helper are retained under
`legacy/`. They are not installed on a clean image. Only one USB gadget service
may be enabled or active at a time.
