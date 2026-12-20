#!/usr/bin/env bash
# Run only in a disposable CI container, with a read-only checkout and Node mount.
set -euo pipefail
test -f /.dockerenv
source /etc/os-release
case "$ID" in
  debian)
    apt-get update
    apt-get install -y --no-install-recommends python3 python3-venv ca-certificates libstdc++6 ;;
  fedora)
    dnf install -y python3 python3-pip libstdc++ ;;
  arch)
    pacman -Syu --noconfirm python python-pip ;;
  opensuse-tumbleweed)
    zypper --non-interactive install python3 python3-pip libstdc++6 ;;
  *) echo "Unknown test image $ID" >&2; exit 1 ;;
esac
export PATH="/opt/node/bin:$PATH"
python3 --version
node --version
python3 packaging/tests/smoke.py
