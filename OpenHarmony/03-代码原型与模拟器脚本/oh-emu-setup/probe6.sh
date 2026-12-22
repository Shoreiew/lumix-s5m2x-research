#!/bin/bash
cd ~/s5m2-emulator
ARGS="root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh"
(
  sleep 6
  echo ""
  echo "echo GUEST_MARK_START"
  echo "id"
  echo "cat /proc/version"
  echo "echo DEV_LIST; ls /dev | head -40"
  echo "echo ICC; ls -l /dev/icc1 /dev/icc2 /dev/icc3 /dev/icsm /dev/exmem 2>&1"
  echo "echo MOUNTS; cat /proc/mounts"
  echo "echo PROC; ls /proc | head -30"
  echo "echo GUEST_MARK_END"
  sleep 10
) | timeout 40 ./emulator/run.sh --full --args "$ARGS" 2>&1 | tail -100
echo "=== RC=$? ==="
