#!/bin/bash
cd ~/s5m2-emulator
ARGS="root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh"
(
  sleep 5
  echo ""
  echo "mount -t proc proc /proc"
  echo "mount -t squashfs -o ro /dev/mtdblock1 /mnt/rfs2"
  echo "echo MARK_S02; cat /etc/init.d/S02-mount"
  echo "echo MARK_S03; cat /etc/init.d/S03-modules"
  echo "echo MARK_S10; cat /etc/init.d/S10-ifup"
  echo "echo MARK_END"
  sleep 5
) | timeout 30 ./emulator/run.sh --full --args "$ARGS" 2>&1 | tail -100
