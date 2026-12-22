#!/usr/bin/env bash
# Turnkey QEMU s5m2-emulator verification for Linux 5.10 + RTOS coexistence
# Run on remote Linux server after compiling ~/oh-k510/linux-5.10/arch/arm64/boot/Image
set -euo pipefail

EMU_DIR="${EMU_DIR:-$HOME/s5m2-emulator}"
K510_IMAGE="${K510_IMAGE:-$HOME/oh-k510/linux-5.10/arch/arm64/boot/Image}"
DTB="${DTB:-$HOME/emus5m2x/x27/dtb.bin}"
LOG_DIR="${LOG_DIR:-$HOME/oh-k510/logs}"
mkdir -p "$LOG_DIR"

if [ ! -f "$K510_IMAGE" ]; then
    echo "ERROR: $K510_IMAGE not found. Build Linux 5.10 Image first."
    exit 1
fi

# Clean up any stale QEMU processes owned by current user
pkill -u "$(id -un)" -f qemu-system-aarch64 2>/dev/null || true

cd "$EMU_DIR"
export S5M2_TIMEOUT=180
export S5M2_LOG="$LOG_DIR/k510-rtos-coexist.log"

echo "Launching s5m2-emulator with Linux 5.10 Image + original RTOS (--full)..."
./emulator/run.sh \
    --kernel "$K510_IMAGE" \
    --dtb "$DTB" \
    --args "console=ttyUSI0,115200n8 mem=160M loglevel=7 init=/bin/sh" \
    --full

echo "=== Verification Summary ==="
grep -E "Linux version 5\.10|black-list|GICv3|ttyUSI0|PSM bootup done|Kernel panic|Oops" "$S5M2_LOG" | head -n 40 || true
