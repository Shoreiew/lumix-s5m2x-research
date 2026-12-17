#!/bin/sh
# Offline end-to-end test for the SD recorder (plan B), no camera needed.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
TOOLS="$HERE"
APP="$HERE/.."
IMG=/tmp/camtest/camtop-offline.dmg
VOL=/Volumes/CAMTOPOFF

echo "== build host + camrec (aarch64)"
clang -O2 -D_GNU_SOURCE "$TOOLS/camcore.c" "$TOOLS/camhost.c" -o "$TOOLS/camhost"
clang --target=aarch64-linux-gnu -ffreestanding -nostdlib -static -O2 -fno-pie -fno-pic \
  -fno-stack-protector -fno-builtin -c "$TOOLS/camcore.c" -o /tmp/camcore.o
clang --target=aarch64-linux-gnu -ffreestanding -nostdlib -static -O2 -fno-pie -fno-pic \
  -fno-stack-protector -fno-builtin -c "$TOOLS/camrec.c" -o /tmp/camrec.o
/opt/homebrew/bin/ld.lld -static -s -o "$TOOLS/camrec.elf" /tmp/camcore.o /tmp/camrec.o "$TOOLS/start.o"

echo "== create fresh exFAT image + placeholders"
hdiutil detach "$VOL" >/dev/null 2>&1 || true
mkdir -p /tmp/camtest
rm -f "$IMG"
hdiutil create -size 64m -fs ExFAT -volname CAMTOPOFF -ov "$IMG" >/dev/null
hdiutil attach "$IMG" -nobrowse >/dev/null
python3 "$TOOLS/sdprep.py" "$VOL" --force --live-mb 4 --task-mb 8 >/dev/null
python3 "$TOOLS/exfat_resolve.py" "$IMG" CAMRECL.BIN CAMRECT.BIN
hdiutil detach "$VOL" >/dev/null

echo "== run camrec core (host simulation) on the image"
"$TOOLS/camhost" "$IMG" 10 100 1

echo "== import back like a user would"
hdiutil attach "$IMG" -nobrowse >/dev/null
mkdir -p "$APP/sd-fixture"
python3 "$TOOLS/sdimport.py" "$VOL" --out "$APP/sd-fixture" --stamp fixture
hdiutil detach "$VOL" >/dev/null

echo "== CamTop Swift tests (incl. SD fixtures)"
cd "$APP"
swiftc -D TESTING Source.swift CamTop.swift Tests.swift -o test-camtop
./test-camtop | tail -4
echo "OFFLINE SD TEST PASS"
