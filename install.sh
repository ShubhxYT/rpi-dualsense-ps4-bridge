#!/bin/sh
set -eu

SOURCE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

# Dry-run and status are deliberately usable without privilege. All other
# actions elevate once, preserving SUDO_USER so the installer can configure
# the correct dashboard account.
case " ${*:-} " in
  *" --dry-run "*) exec python3 "$SOURCE_DIR/installer.py" "$@" ;;
esac

case "${1:-}" in
  -h|--help|status|validate) exec python3 "$SOURCE_DIR/installer.py" "$@" ;;
esac

if [ "$(id -u)" -ne 0 ]; then
  exec sudo --preserve-env=TERM,COLORTERM python3 "$SOURCE_DIR/installer.py" "$@"
fi

exec python3 "$SOURCE_DIR/installer.py" "$@"
