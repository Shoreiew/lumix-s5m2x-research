#!/bin/bash
# Non-interactive evidence probe for the s5m2 firmware Linux.
# Boots with init=/bin/sh, mounts /proc and the rfs2 squashfs, then prints
# the device nodes and the process list.  It never writes to the repository.
set -euo pipefail

REPO="${S5M2_REPO:-$HOME/s5m2-emulator}"
ARGS="root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh"

cd "${REPO}"
(
    sleep 5
    echo ""
    echo "mount -t proc proc /proc"
    echo "mount -t squashfs -o ro /dev/mtdblock1 /mnt/rfs2"
    echo "echo ==== DEV ===="
    echo "ls /dev"
    echo "echo ==== ICC/ICSM/EXMEM ===="
    echo "ls -l /dev/icc1 /dev/icc2 /dev/icc3 /dev/icsm /dev/exmem 2>&1"
    echo "echo ==== PS (via rfs2 loader) ===="
    echo "/lib/ld-linux-aarch64.so.1 --library-path /mnt/rfs2/lib:/lib /mnt/rfs2/bin/ps.procps 2>&1"
    echo "echo ==== FINIT ===="
    echo "/sbin/finit 2>&1; echo finit_rc=\$?"
    echo "echo ==== DONE ===="
    sleep 8
) | timeout 35 ./emulator/run.sh --full --args "${ARGS}" 2>&1 | tail -80
