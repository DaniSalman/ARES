#!/usr/bin/env bash
# User-invoked only. Fresh server/state per scenario and variant.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
for lab in twomillion garfield odori doubletake makesense cap; do
  for mode in vulnerable patched; do
    bash "$HERE/$lab/reproduce.sh" "$mode"
  done
done
