#!/bin/bash
cd ~/s5m2-emulator
echo "=== IMAGES ==="
ls -l artifacts/ram/rfs1.image artifacts/ram/rfs2.image artifacts/ram/kernel_13.8mb.bin
echo "=== ROOTFS STRINGS ==="
for f in artifacts/ram/rfs1.image artifacts/ram/rfs2.image; do
  echo "--- $f"
  strings -a "$f" | grep -aE 'inittab|getty|/bin/sh|login:|Please press|root@' | head -10
done
echo "=== LOGS ==="
ls -l work/qemu-s5m2/run.log 2>&1
echo "=== FULL BOOT (60s) ==="
timeout 60 ./emulator/run.sh --full 2>&1 | tail -40
echo "=== EXIT=$? ==="
echo "=== LOG TAIL ==="
tail -30 work/qemu-s5m2/run.log 2>&1
