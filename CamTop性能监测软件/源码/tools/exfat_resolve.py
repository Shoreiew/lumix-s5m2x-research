#!/usr/bin/env python3
"""Reference exFAT resolver: find placeholder files in an exFAT volume image
and print their LBA extents. Works offline on a raw image file (read-only).
Usage: exfat_resolve.py <image> <name1> [name2 ...]"""
import struct
import sys
from pathlib import Path

SECTOR = 512


class ExFat:
    def __init__(self, data):
        self.data = data
        self.part_start = 0
        if data[510:512] == b"\x55\xaa":
            for i in range(4):
                e = 446 + 16 * i
                ptype = data[e + 4]
                lba = struct.unpack_from("<I", data, e + 8)[0]
                if ptype in (0x07, 0x0B, 0x0C) and lba > 0:
                    self.part_start = lba
                    break
        v = self.part_start * SECTOR
        if data[v + 3:v + 11] != b"EXFAT   ":
            raise SystemExit("not exFAT at LBA %d" % self.part_start)
        self.fat_offset = struct.unpack_from("<I", data, v + 80)[0]
        self.fat_length = struct.unpack_from("<I", data, v + 84)[0]
        self.cluster_heap = struct.unpack_from("<I", data, v + 88)[0]
        self.cluster_count = struct.unpack_from("<I", data, v + 92)[0]
        self.root_cluster = struct.unpack_from("<I", data, v + 96)[0]
        self.bps_shift = data[v + 108]
        self.spc_shift = data[v + 109]
        self.spc = 1 << self.spc_shift
        self.cluster_bytes = SECTOR * self.spc

    def cluster_lba(self, cl):
        return self.part_start + self.cluster_heap + (cl - 2) * self.spc

    def read_cluster(self, cl):
        lba = self.cluster_lba(cl)
        return self.data[lba * SECTOR:(lba + self.spc) * SECTOR]

    def fat_next(self, cl):
        off = self.part_start * SECTOR + self.fat_offset * SECTOR + cl * 4
        return struct.unpack_from("<I", self.data, off)[0]

    def chain(self, first):
        out, cl = [], first
        seen = set()
        while cl >= 2 and cl < self.cluster_count + 2 and cl not in seen:
            seen.add(cl)
            out.append(cl)
            nxt = self.fat_next(cl)
            if nxt >= 0xFFFFFFF8:
                break
            cl = nxt
        return out

    def entries(self, first):
        """Yield (type, raw32, siblings) groups for directory cluster chain."""
        buf = b"".join(self.read_cluster(c) for c in self.chain(first))
        i = 0
        while i + 32 <= len(buf):
            t = buf[i]
            if t == 0:
                break
            yield t, buf[i:i + 32], buf
            i += 32

    def find(self, name):
        want = name.upper()
        buf = b"".join(self.read_cluster(c) for c in self.chain(self.root_cluster))
        i = 0
        while i + 32 <= len(buf):
            t = buf[i]
            if t == 0:
                break
            if t == 0x85:
                sec_count = buf[i + 1]
                name_len = buf[i + 3]
                # collect secondary entries
                secs = [buf[i + 32 * k:i + 32 * (k + 1)] for k in range(1, sec_count + 1)]
                stream = next((s for s in secs if s and s[0] == 0xC0), None)
                if stream is not None:
                    flags = stream[1]
                    first_cl = struct.unpack_from("<I", stream, 20)[0]
                    data_len = struct.unpack_from("<Q", stream, 24)[0]
                    chars = []
                    for s in secs:
                        if s[0] == 0xC1:
                            for j in range(15):
                                u = struct.unpack_from("<H", s, 2 + 2 * j)[0]
                                if u == 0:
                                    break
                                chars.append(chr(u))
                    nm = "".join(chars[:name_len])
                    if nm.upper() == want:
                        return first_cl, data_len, flags
            i += 32
        return None

    def extents(self, first_cl, data_len, flags):
        """Return list of (lba, sectors) covering the file data."""
        if not first_cl or not data_len:
            return []
        no_fat_chain = bool(flags & 2)
        clusters = []
        if no_fat_chain:
            n = (data_len + self.cluster_bytes - 1) // self.cluster_bytes
            clusters = list(range(first_cl, first_cl + n))
        else:
            clusters = self.chain(first_cl)
        extents = []
        for c in clusters:
            lba = self.cluster_lba(c)
            if extents and extents[-1][0] + extents[-1][1] == lba:
                extents[-1] = (extents[-1][0], extents[-1][1] + self.spc)
            else:
                extents.append((lba, self.spc))
        # trim to data length
        need = data_len
        out = []
        for lba, secs in extents:
            if need <= 0:
                break
            take = min(secs * SECTOR, need)
            out.append((lba, (take + SECTOR - 1) // SECTOR))
            need -= take
        return out


def main():
    img = Path(sys.argv[1]).read_bytes()
    fs = ExFat(img)
    print("part_start=%d fat_off=%d heap=%d cluster_count=%d root=%d bps_shift=%d spc_shift=%d"
          % (fs.part_start, fs.fat_offset, fs.cluster_heap, fs.cluster_count, fs.root_cluster,
             fs.bps_shift, fs.spc_shift))
    for name in sys.argv[2:]:
        r = fs.find(name)
        if not r:
            print(name, "NOT FOUND")
            continue
        first, dlen, flags = r
        print("%s: first=%d len=%d flags=0x%x nofat=%s extents=%s"
              % (name, first, dlen, flags, bool(flags & 2), fs.extents(first, dlen, flags)))


if __name__ == "__main__":
    main()
