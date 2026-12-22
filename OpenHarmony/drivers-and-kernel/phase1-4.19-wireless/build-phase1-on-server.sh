#!/usr/bin/env bash
# Turnkey Phase 1 builder (run on remote Linux build server with ~/e1p/src and aarch64-linux-gnu-gcc)
# Builds:
#   1) Standard QCA Rome Bluetooth modules: bluetooth.ko, btqca.ko, hci_uart.ko (with hci_qca)
#   2) Unlocked SDIO UHS SDR50/104 sdhci-milbeaut.ko
#   3) Open-source RTOS bridge modules: pvc_dfs_lock_oss.ko, iefwcpuicsmdrv_oss.ko, iefwcpuiccdrv_oss.ko
set -euo pipefail

KDIR="${KDIR:-$HOME/e1p/src}"
OUT="${OUT:-$HOME/oh-phase1-out}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BRIDGE_DIR="$(cd "$HERE/../phase1-rtos-bridge-oss" && pwd)"

mkdir -p "$OUT"
cd "$KDIR"

echo "[1/5] Backing up .config and applying 4.19-bt-hci-qca.config-delta..."
cp -n .config .config.bak-before-phase1 || true
cat "$HERE/4.19-bt-hci-qca.config-delta" >> .config
make -f Makefile ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- PVCPF_MTYPE=pvc04v olddefconfig

echo "[2/5] Applying SDIO SDR50/104 unlock patch (idempotent check)..."
if ! grep -q "Unlock UHS-I SDR50/SDR104" drivers/mmc/host/sdhci-milbeaut.c; then
    patch -p1 < "$HERE/01-sdio-unlock-sdr50.patch" || echo "WARN: check hunk offsets in sdhci-milbeaut.c / dts"
fi

echo "[3/5] Building Image + Bluetooth (hci_qca) + unlocked sdhci-milbeaut.ko..."
make -f Makefile ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- PVCPF_MTYPE=pvc04v -j"$(nproc)" \
    Image \
    M=net/bluetooth modules \
    M=drivers/bluetooth modules \
    M=drivers/mmc/host modules

echo "[4/5] Building open-source RTOS bridge modules against 4.19.124..."
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- KDIR="$KDIR" -C "$BRIDGE_DIR" clean all

echo "[5/5] Collecting artifacts to $OUT..."
cp -v arch/arm64/boot/Image "$OUT/Image-4.19-phase1"
cp -v net/bluetooth/bluetooth.ko drivers/bluetooth/btqca.ko drivers/bluetooth/hci_uart.ko \
      drivers/mmc/host/sdhci-milbeaut.ko "$OUT/"
cp -v "$BRIDGE_DIR"/*.ko "$OUT/"
cp -v "$HERE/qcom_cfg.ini_TUNED" "$HERE/bt-qca-start.sh" "$OUT/"

for ko in "$OUT"/*.ko; do
    echo "--- modinfo $(basename "$ko") ---"
    modinfo "$ko" | grep -E "filename|vermagic|license|depends" || true
done
echo "=== PHASE 1 BUILD COMPLETE: $OUT ==="
