# Deployment examples

The files under `systemd/` are readable reference examples for manual
deployments. The supported installer does not copy these files verbatim; it
renders account-independent production units using the selected dashboard user,
the `ps4bridge` group, and the `/opt/dualsense-ps4-bridge` installation root.

For a normal Raspberry Pi Zero 2 W installation, run `./install.sh` from the
repository root instead of installing these examples manually.
