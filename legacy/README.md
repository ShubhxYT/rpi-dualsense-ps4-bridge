# Legacy implementations

This directory preserves the earlier experimental FunctionFS bridge, gadget
setup scripts, generated DS4 descriptor assets, and the multi-mode recovery
helper. These files are retained for troubleshooting and comparison, but they
are not installed by the supported `./install.sh` workflow.

The active implementation is `bridge/ffsds4_dualsense_bridge.py`. New users
should follow the repository root README and use the interactive installer.

Use `ps4-mode` only on a system that already has the corresponding legacy
systemd services installed. Only one USB gadget implementation may own the
device controller at a time.
