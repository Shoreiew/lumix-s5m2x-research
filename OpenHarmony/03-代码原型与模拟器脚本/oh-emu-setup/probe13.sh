#!/bin/bash
set -e
cd ~/s5m2-emulator
mkdir -p ~/oh-emu/logs
PHOTO=emulator/tests/fixtures/P1000001.JPG
ls -l "$PHOTO" 2>/dev/null || PHOTO=""
if [ -n "$PHOTO" ]; then
  rm -f ~/oh-emu/sd-photo.raw
  python3 emulator/tools/make-sd-card.py --photo "$PHOTO" ~/oh-emu/sd-photo.raw
else
  rm -f ~/oh-emu/sd-empty.raw
  python3 emulator/tools/make-sd-card.py ~/oh-emu/sd-empty.raw
fi
ls -l ~/oh-emu/sd-*.raw
du -h ~/oh-emu/sd-*.raw
ARGS="root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh"
(
  sleep 5
  echo ""
  echo "mount -t proc proc /proc"
  echo "echo MARK_DEV; ls /dev/mmcblk* /dev/sd* 2>&1"
  echo "echo MARK_PART; cat /proc/partitions"
  echo "echo MARK_MOUNT; mount -t vfat /dev/mmcblk0p1 /mnt; echo vfat_rc=\$?"
  echo "echo MARK_LS; ls /mnt/DCIM/100_PANA 2>&1"
  echo "echo MARK_END"
  sleep 8
) | timeout 35 ./emulator/run.sh --full --sd-image ~/oh-emu/sd-photo.raw --args "$ARGS" 2>&1 | tail -90
