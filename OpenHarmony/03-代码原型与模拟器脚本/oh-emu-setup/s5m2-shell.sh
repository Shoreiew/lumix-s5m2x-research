#!/bin/bash
# Interactive root shell inside the s5m2 firmware Linux.
#
# The stock --full boot starts /sbin/init, which ends at runlevel 5 with no
# getty and no shell.  Overriding init= gives PID 1 a bash shell on ttyUSI0
# (the same UART QEMU connects to stdio).  /dev is read-only in the machine
# model, so /proc and the rfs2 squashfs must be mounted by hand before ps.
#
# Usage:  ./s5m2-shell.sh
# Quit:   Ctrl-A x   (QEMU escape) or Ctrl-D in the shell.
set -euo pipefail

REPO="${S5M2_REPO:-$HOME/s5m2-emulator}"
ARGS="root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh"

cd "${REPO}"
exec ./emulator/run.sh --full --args "${ARGS}" "$@"
