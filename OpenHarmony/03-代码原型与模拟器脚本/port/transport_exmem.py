"""transport_exmem.py — exmem 物理内存/环形记录客户端（OH 接管层 L3）。

只在本文件出现 ``/dev/exmem`` 与 ``0x7003``。

协议依据（399 §4.4 / §5.1，除注明外均为 ◆）：

* ``pvc_mem_open(mode)`` = ``open("/dev/exmem", O_RDWR|O_SYNC|mode)``（libpvc 0x10a8）。
* ``pvc_mmap(offset,len,...)`` = 按页对齐 offset 的 mmap，返回 ``map+(offset&0xfff)``（0x1058）。
* cache flush：``ioctl(fd, 0x7003, &{addr,len})``（0x1488-0x14ac）。
* **RingBufInfo 16 B**：``+0 u32 未知``、``+4 u32 size``、``+8 u64 PA``（0xaa28-0xab54）；
  映射方式 ``mmap(NULL, size+(PA&0xfff), RW, SHARED, fd, PA&~0xfff)``。
* **172 B 记录**：``+0 u32 flags``（bit7 Loss、bit6 LastPacket）、``+4 u32 Pts（大端）``、
  ``+8 u32 哨兵 0xA0000000``、``+0xC..0xAB 160 B 载荷``（0xa3d0/0xa46c/0xa960/0xa5a0）。
* 环容量 = ``size/172``；索引 = ``((Pts-basePts)/900) % 条数``（0xa404-0xa470，魔数 0x384）。

**160 B 载荷按不透明字节处理**：399 §5.1 与 403 §③ 明确"160 B 内部可证字段为 0"，
lvdp 只做 memcpy/readv/send。本模块不解析、不猜 width/height/stride。
"""


from __future__ import annotations

import _bootstrap  # noqa: F401,E402  把 ../prototype 加入 sys.path，复用 busd 而不改它

import struct

from bus_frame import (
    E_BAD_ARG,
    E_IO,
    E_MSG_TOO_LONG,
    E_PROTO,
    E_UNSUPPORTED,
)

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
REC_SIZE = 172                       # ◆ 12 + 160
REC_HDR_SIZE = 12
PAYLOAD_SIZE = 160                   # **不透明**载荷
SENTINEL = 0xA0000000                # ◆ 哨兵；见 parse_record 的语义说明
FLAG_LOSS = 0x80                     # ◆ bit7
FLAG_LAST_PACKET = 0x40              # ◆ bit6
PTS_STEP = 900                       # ◆ 索引步长（0x384）
PAGE_SIZE = 0x1000
IOCTL_FLUSH = 0x7003                 # ◆ cache flush
RING_INFO = struct.Struct("<IIQ")    # +0 u32 未知 | +4 u32 size | +8 u64 PA = 16 B
RING_INFO_SIZE = RING_INFO.size      # 16
OP_MAP, OP_READ_RECORD, OP_READ_RECORDS, OP_STATUS = 1, 2, 3, 4
OP_HDR = struct.Struct(">BBH")
OP_HDR_SIZE = OP_HDR.size
CAP_RING = 1 << 0
CAP_RECORD = 1 << 1


class ExmemError(Exception):
    def __init__(self, code: int, detail: str = "", kind: str = ""):
        from bus_frame import error_name
        super().__init__("%s: %s" % (error_name(code), detail) if detail else error_name(code))
        self.code = int(code)
        self.detail = detail
        self.kind = kind or "general"


class ExmemRecordError(ExmemError):
    """记录不可用。``kind`` ∈ {"length","sentinel","truncated"}。"""


# ---------------------------------------------------------------------------
# RingBufInfo
# ---------------------------------------------------------------------------
class RingBufInfo:
    """16 B 环形缓冲描述符。``+0`` 的 u32 在 399 里是"未知（原样存 mgr+0x1c）"，
    本层原样保留、不解释（○）。"""

    __slots__ = ("unknown", "size", "pa")

    def __init__(self, size: int, pa: int, unknown: int = 0):
        self.unknown = int(unknown)
        self.size = int(size)
        self.pa = int(pa)

    def pack(self) -> bytes:
        if not (0 <= self.size <= 0xFFFFFFFF):
            raise ExmemError(E_BAD_ARG, "size out of u32")
        if not (0 <= self.pa <= 0xFFFFFFFFFFFFFFFF):
            raise ExmemError(E_BAD_ARG, "pa out of u64")
        if not (0 <= self.unknown <= 0xFFFFFFFF):
            raise ExmemError(E_BAD_ARG, "unknown out of u32")
        return RING_INFO.pack(self.unknown, self.size, self.pa)

    @classmethod
    def unpack(cls, buf: bytes) -> "RingBufInfo":
        if len(buf) < RING_INFO_SIZE:
            raise ExmemError(E_PROTO, "short ring info %d < 16" % len(buf), "length")
        unknown, size, pa = RING_INFO.unpack_from(buf, 0)
        return cls(size, pa, unknown)

    # -- 映射算术（◆ pvc_mmap 语义）---------------------------------------
    def page_base(self) -> int:
        return self.pa & ~(PAGE_SIZE - 1)

    def page_offset(self) -> int:
        return self.pa & (PAGE_SIZE - 1)

    def mmap_span(self) -> int:
        return self.size + self.page_offset()

    def record_count(self) -> int:
        """环容量 = size/172（◆）。向下取整：尾部不足一条的字节不可用。"""
        return self.size // REC_SIZE

    def __eq__(self, other) -> bool:
        return (isinstance(other, RingBufInfo) and self.size == other.size
                and self.pa == other.pa and self.unknown == other.unknown)

    def __repr__(self) -> str:
        return "RingBufInfo(size=%d, pa=0x%x, unknown=0x%x)" % (self.size, self.pa, self.unknown)

    def as_dict(self) -> dict:
        return {"size": self.size, "pa": "0x%x" % self.pa, "unknown": "0x%x" % self.unknown,
                "records": self.record_count(), "page_base": "0x%x" % self.page_base(),
                "page_off": self.page_offset()}


# ---------------------------------------------------------------------------
# 172 B 记录
# ---------------------------------------------------------------------------
class FrameRecord:
    """一条 172 B 环记录。``payload`` 是 160 B 不透明字节（不解析）。"""

    __slots__ = ("flags", "pts", "sentinel", "payload", "raw", "index")

    def __init__(self, flags: int, pts: int, payload: bytes = b"",
                 sentinel: int = SENTINEL, index: int = -1):
        self.flags = int(flags)
        self.pts = int(pts)
        self.sentinel = int(sentinel)
        self.payload = bytes(payload)
        self.raw = b""
        self.index = int(index)

    # -- 位标志 ------------------------------------------------------------
    @property
    def loss(self) -> bool:
        return bool(self.flags & FLAG_LOSS)

    @property
    def last_packet(self) -> bool:
        return bool(self.flags & FLAG_LAST_PACKET)

    @property
    def payload_len(self) -> int:
        return len(self.payload)

    def __repr__(self) -> str:
        return ("FrameRecord(idx=%d, flags=0x%02x%s%s, pts=%d, sentinel=0x%08x, payload=%dB)"
                % (self.index, self.flags,
                   " Loss" if self.loss else "", " Last" if self.last_packet else "",
                   self.pts, self.sentinel, len(self.payload)))

    def as_dict(self) -> dict:
        return {"index": self.index, "flags": "0x%08x" % self.flags,
                "loss": self.loss, "last_packet": self.last_packet,
                "pts": self.pts, "sentinel": "0x%08x" % self.sentinel,
                "payload_len": len(self.payload),
                "payload_head": self.payload[:4].hex()}


def pack_record(flags: int, pts: int, payload: bytes = b"",
                sentinel: int = SENTINEL, sentinel_big_endian: bool = False) -> bytes:
    """编码一条 172 B 记录。

    字节序：flags 与哨兵是**本机小端**（AArch64 LE，``orr w0,w0,#0x80`` / ``str w22``）；
    Pts 是**大端**（``rev w0,w0`` / ``rev w1,w20``）。``sentinel_big_endian`` 只用于
    反例测试（证明解析器对字节序敏感、不会静默通过）。
    """
    payload = bytes(payload)
    if len(payload) != PAYLOAD_SIZE:
        raise ExmemError(E_BAD_ARG, "payload must be %d B, got %d" % (PAYLOAD_SIZE, len(payload)),
                         "length")
    sent = struct.pack(">I" if sentinel_big_endian else "<I", int(sentinel) & 0xFFFFFFFF)
    return struct.pack("<I", int(flags) & 0xFFFFFFFF) + struct.pack(">I", int(pts) & 0xFFFFFFFF) + sent + payload


def parse_record(raw: bytes, index: int = -1) -> FrameRecord:
    """解析一条 172 B 记录；不合法**抛异常**，绝不返回"半个记录"。

    哨兵语义说明（409 争议点，见报告 §风险）：399 §5.1 把 ``0xA0000000`` 注为
    "无效/空记录标记（◇）"，但 lvdp 在**写记录**路径也 ``str`` 该值（0xa5a0）。
    本层按验收要求把它当**记录校验标记**：不等于它即报 ``kind="sentinel"``；
    另外若把 4 字节按大端解读恰为 0xA0000000，错误信息会点出"疑似字节序假设错误"，
    便于真机抓包后一次定位（○ 未真机验证）。
    """
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise ExmemRecordError(E_BAD_ARG, "record must be bytes-like", "length")
    raw = bytes(raw)
    if len(raw) < REC_SIZE:
        raise ExmemRecordError(E_PROTO, "short record %d < %d" % (len(raw), REC_SIZE), "length")
    if len(raw) > REC_SIZE:
        raise ExmemRecordError(E_PROTO, "record %d > %d (环偏移算错？)" % (len(raw), REC_SIZE),
                               "length")
    flags = struct.unpack_from("<I", raw, 0)[0]
    pts = struct.unpack_from(">I", raw, 4)[0]
    sent_le = struct.unpack_from("<I", raw, 8)[0]
    if sent_le != SENTINEL:
        sent_be = struct.unpack_from(">I", raw, 8)[0]
        hint = "；该 4 B 按大端解读=0x%08x，若真机如此则字节序假设（◇）需修正" % sent_be \
            if sent_be == SENTINEL else ""
        raise ExmemRecordError(
            E_PROTO,
            "sentinel mismatch: got 0x%08x (raw %s), want 0x%08x%s"
            % (sent_le, raw[8:12].hex(), SENTINEL, hint),
            "sentinel")
    rec = FrameRecord(flags, pts, raw[REC_HDR_SIZE:REC_SIZE], sent_le, index)
    rec.raw = raw
    return rec


def record_index(pts: int, base_pts: int, count: int) -> int:
    """``((Pts-basePts)/900) % count``（◆ 0xa404-0xa470）。count<=0 时抛错。"""
    if count <= 0:
        raise ExmemError(E_BAD_ARG, "ring has no record slot", "length")
    return ((int(pts) - int(base_pts)) // PTS_STEP) % int(count)


# ---------------------------------------------------------------------------
# 驱动接口
# ---------------------------------------------------------------------------
class Region:
    """一段已映射内存的只读视图：``base`` 是 VA（真机）或模拟地址。"""

    def __init__(self, base: int, size: int):
        self.base = int(base)
        self.size = int(size)

    def read_at(self, offset: int, n: int) -> bytes:
        raise NotImplementedError

    def close(self) -> None:
        pass


class ExmemDriver:
    def open_exmem(self, mode: int = 0) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def mmap_pa(self, pa: int, span: int) -> Region:
        raise NotImplementedError

    def flush(self, va: int, length: int) -> int:
        raise NotImplementedError


class PosixExmemDriver(ExmemDriver):
    """真机实现：``open("/dev/exmem", O_RDWR|O_SYNC)`` + 按 PA mmap + 0x7003 flush。"""

    DEV = "/dev/exmem"

    def __init__(self):
        self.fd = None

    def open_exmem(self, mode: int = 0) -> None:
        import os
        flags = os.O_RDWR | getattr(os, "O_SYNC", 0) | int(mode)
        try:
            self.fd = os.open(self.DEV, flags)
        except OSError as err:
            raise ExmemError(E_IO if getattr(err, "errno", 0) != 13 else 6,
                             "open exmem failed: errno=%s" % getattr(err, "errno", "?")) from None

    def close(self) -> None:
        import os
        if self.fd is not None:
            try:
                os.close(self.fd)
            finally:
                self.fd = None

    def mmap_pa(self, pa: int, span: int) -> Region:
        import mmap
        if self.fd is None:
            raise ExmemError(E_IO, "exmem not open")
        base = pa & ~(PAGE_SIZE - 1)
        mm = mmap.mmap(self.fd, int(span), mmap.MAP_SHARED,
                       mmap.PROT_READ | mmap.PROT_WRITE, offset=base)
        return _MmapRegion(mm, span)

    def flush(self, va: int, length: int) -> int:
        import fcntl
        if self.fd is None:
            raise ExmemError(E_IO, "exmem not open")
        arg = struct.pack("<QI", int(va), int(length))   # &{addr,len}，本机序
        fcntl.ioctl(self.fd, IOCTL_FLUSH, arg)
        return 0


class _MmapRegion(Region):
    def __init__(self, mm, span: int):
        self.mm = mm
        base = 0
        try:
            import ctypes
            base = int(ctypes.c_void_p.from_buffer(mm).value)
        except Exception:  # noqa: BLE001
            base = 0
        super().__init__(base, span)

    def read_at(self, offset: int, n: int) -> bytes:
        return bytes(self.mm[int(offset):int(offset) + int(n)])

    def close(self) -> None:
        try:
            self.mm.close()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# 环读取器
# ---------------------------------------------------------------------------
class ExmemRing:
    """一个已映射的环。``read(index)`` / ``iter_records(n)`` / ``read_by_pts(pts)``。"""

    def __init__(self, client: "ExmemClient", info: RingBufInfo):
        self.client = client
        self.info = info
        self.region = None
        self.va = 0
        self.count = info.record_count()
        if self.count <= 0:
            raise ExmemError(E_BAD_ARG, "ring size %d < 172" % info.size, "length")
        if info.mmap_span() > 0x40000000:
            raise ExmemError(E_MSG_TOO_LONG, "ring too large to map", "length")

    def map(self) -> "ExmemRing":
        self.region = self.client.driver.mmap_pa(self.info.pa, self.info.mmap_span())
        self.va = self.region.base + self.info.page_offset()
        self.client.stats["map"] += 1
        return self

    def read_raw(self, index: int) -> bytes:
        if self.region is None:
            raise ExmemError(E_IO, "ring not mapped")
        idx = int(index)
        if not (0 <= idx < self.count):
            raise ExmemError(E_BAD_ARG, "index %d out of 0..%d" % (idx, self.count - 1))
        off = self.info.page_offset() + idx * REC_SIZE
        return self.region.read_at(off, REC_SIZE)

    def read(self, index: int) -> FrameRecord:
        return parse_record(self.read_raw(index), int(index))

    def read_by_pts(self, pts: int, base_pts: int = 0) -> FrameRecord:
        return self.read(record_index(pts, base_pts, self.count))

    def iter_records(self, n: int, start: int = 0):
        n = int(n)
        if n < 0 or n > self.count:
            raise ExmemError(E_BAD_ARG, "n=%d out of 0..%d" % (n, self.count))
        out = []
        for i in range(n):
            out.append(self.read((start + i) % self.count))
        return out

    def flush(self) -> int:
        if self.region is None:
            raise ExmemError(E_IO, "ring not mapped")
        return self.client.driver.flush(self.va, self.info.size)

    def close(self):
        if self.region is not None:
            self.region.close()
            self.region = None


# ---------------------------------------------------------------------------
# 客户端
# ---------------------------------------------------------------------------
class ExmemClient:
    def __init__(self, driver: ExmemDriver | None = None, mode: int = 0, name: str = "exmem"):
        self.driver = driver or PosixExmemDriver()
        self.mode = int(mode)
        self.name = name
        self.opened = False
        self.stats = {"open": 0, "map": 0, "read": 0, "sentinel_errors": 0}

    def open(self) -> "ExmemClient":
        self.driver.open_exmem(self.mode)
        self.opened = True
        self.stats["open"] += 1
        return self

    def close(self) -> None:
        if self.opened:
            self.driver.close()
            self.opened = False

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()
        return False

    def ring(self, info: RingBufInfo) -> ExmemRing:
        return ExmemRing(self, info).map()

    def status(self) -> dict:
        return {"name": self.name, "opened": self.opened, "stats": dict(self.stats),
                "record_size": REC_SIZE, "payload_size": PAYLOAD_SIZE,
                "payload_semantics": "opaque"}


# ---------------------------------------------------------------------------
# busd endpoint
# ---------------------------------------------------------------------------
def _detail(exc) -> str:
    """异常文本：优先用 ``detail``，避免 "E_PROTO: E_PROTO: …" 双重前缀。"""
    return getattr(exc, "detail", "") or str(exc)


class ExmemEndpoint:
    def __init__(self, client: ExmemClient, ring: ExmemRing | None = None):
        self.client = client
        self.ring = ring

    def on_msg(self, msg):
        from bus_core import Err as BusErr
        payload = msg.payload
        if len(payload) < OP_HDR_SIZE:
            return BusErr(E_PROTO, b"short exmem op header")
        op, _flags, arg_len = OP_HDR.unpack(payload[:OP_HDR_SIZE])
        args = payload[OP_HDR_SIZE:]
        if arg_len != len(args):
            return BusErr(E_PROTO, b"arg_len mismatch")
        try:
            if op == OP_MAP:
                self.ring = self.client.ring(RingBufInfo.unpack(args))
                return struct.pack(">QI", self.ring.va, self.ring.count)
            if op == OP_READ_RECORD:
                if self.ring is None:
                    return BusErr(E_IO, b"ring not mapped")
                if len(args) != 4:
                    return BusErr(E_PROTO, b"read_record needs u32 index")
                rec = self.ring.read(struct.unpack(">I", args)[0])
                self.client.stats["read"] += 1
                return rec.raw
            if op == OP_READ_RECORDS:
                if self.ring is None:
                    return BusErr(E_IO, b"ring not mapped")
                if len(args) != 8:
                    return BusErr(E_PROTO, b"read_records needs u32 n + u32 start")
                n, start = struct.unpack(">II", args)
                recs = self.ring.iter_records(n, start)
                self.client.stats["read"] += len(recs)
                return b"".join(r.raw for r in recs)
            if op == OP_STATUS:
                st = self.client.status()
                text = "exmem opened=%s ring=%s count=%s map=%d read=%d" % (
                    st["opened"], "mapped" if self.ring else "none",
                    self.ring.count if self.ring else "-",
                    st["stats"]["map"], st["stats"]["read"])
                return text.encode("ascii")
            return BusErr(E_UNSUPPORTED, ("unknown exmem op %d" % op).encode())
        except ExmemRecordError as exc:
            if exc.kind == "sentinel":
                self.client.stats["sentinel_errors"] += 1
            return BusErr(exc.code, _detail(exc).encode("utf-8"))
        except ExmemError as exc:
            return BusErr(exc.code, _detail(exc).encode("utf-8"))


__all__ = [
    "REC_SIZE", "REC_HDR_SIZE", "PAYLOAD_SIZE", "SENTINEL", "FLAG_LOSS",
    "FLAG_LAST_PACKET", "PTS_STEP", "IOCTL_FLUSH", "RING_INFO", "RING_INFO_SIZE",
    "ExmemError", "ExmemRecordError", "RingBufInfo", "FrameRecord", "pack_record",
    "parse_record", "record_index", "Region", "ExmemDriver", "PosixExmemDriver",
    "ExmemRing", "ExmemClient", "ExmemEndpoint", "OP_MAP", "OP_READ_RECORD",
    "OP_READ_RECORDS", "OP_STATUS", "CAP_RING", "CAP_RECORD",
]
