#!/bin/bash
# Build build/rfs1_lxmenu.img: the official S5M2X rootfs plus build/lumix-core.elf in /bin.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${1:-$HOME/emu-s5m2x/runtime/x27/rfs1_x27.image}"
ELF="${2:-$HERE/build/lumix-core.elf}"
OUT="${3:-$HERE/build/rfs1_lxmenu.img}"
TREE="$(mktemp -d /tmp/lxmenu-tree.XXXXXX)"
# A normal user cannot create device nodes, so unsquashfs exits 2 here; mksquashfs adds them
# from the -pf list below.
unsquashfs -d "$TREE" "$SRC" >/dev/null 2>&1 || true
cp "$ELF" "$TREE/bin/lumix-core"
chmod 755 "$TREE/bin/lumix-core"
rm -f "$OUT"
mksquashfs "$TREE" "$OUT" -comp lzo -b 131072 -noI -all-root -noappend -no-progress \
    -pf "$HERE/build/rootfs0_devices.pf" >/dev/null 2>&1
rm -rf "$TREE"
ls -l "$OUT"
