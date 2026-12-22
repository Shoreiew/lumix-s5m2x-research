#!/bin/bash
echo "=== DL ==="
ps aux | grep -E 'curl .*ohos-arm64' | grep -v grep | wc -l
ls -l ~/oh-emu/images/
tail -6 ~/oh-emu/logs/download.log 2>&1
echo "=== TOOLS ==="
command -v unsquashfs || echo NO_UNSQUASHFS
command -v mksquashfs || echo NO_MKSQUASHFS
echo "=== EXTRACT ==="
cd ~/oh-emu
rm -rf rootfs1 rootfs2
unsquashfs -q -d rootfs1 ~/s5m2-emulator/artifacts/ram/rfs1.image >/dev/null 2>&1 && echo rfs1_ok || echo rfs1_fail
unsquashfs -q -d rootfs2 ~/s5m2-emulator/artifacts/ram/rfs2.image >/dev/null 2>&1 && echo rfs2_ok || echo rfs2_fail
echo "=== INITTAB ==="
cat rootfs1/etc/inittab 2>&1
echo "=== INIT.D ==="
ls -la rootfs1/etc/init.d/ 2>&1 | head -30
echo "=== RCS ==="
cat rootfs1/etc/init.d/rcS 2>&1 | head -80
echo "=== BINS ==="
ls -l rootfs1/bin/sh rootfs1/bin/busybox rootfs2/usr/pvc/bin 2>&1 | head -20
