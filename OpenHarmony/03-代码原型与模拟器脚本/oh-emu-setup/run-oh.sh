#!/bin/bash
# Launch the OpenHarmony 6.1 arm64 desktop image under QEMU virt/TCG.
# Base image: ~/oh-emu/ohos-r8/ohos-arm64-desktop (third-party prebuilt, see README).
# No root, no network changes. Writable copies are created by the package launcher
# under state/<instance>/ on first run.
set -euo pipefail

BASE="${OH_BASE:-$HOME/oh-emu/ohos-r8/ohos-arm64-desktop}"
MIN_FREE_GB="${OH_MIN_FREE_GB:-8}"

free_gb=$(df -Pk / | awk 'NR==2 { printf "%d", $4/1024/1024 }')
if [ "${free_gb}" -lt "${MIN_FREE_GB}" ]; then
    echo "ERROR: free space ${free_gb}G < ${MIN_FREE_GB}G; refusing to start" >&2
    exit 1
fi

if [ ! -x "${BASE}/run-linux-arm64-tcg.sh" ]; then
    echo "ERROR: image bundle not found at ${BASE}" >&2
    exit 1
fi

cd "${BASE}"
export OHOS_QEMU_DISPLAY="${OHOS_QEMU_DISPLAY:-none}"
export OHOS_CPUS="${OHOS_CPUS:-4}"
export OHOS_MEMORY="${OHOS_MEMORY:-4096M}"
mkdir -p "$HOME/oh-emu/logs"
exec ./run-linux-arm64-tcg.sh "$@"
