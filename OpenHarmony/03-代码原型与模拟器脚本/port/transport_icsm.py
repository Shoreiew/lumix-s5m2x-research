"""transport_icsm.py — ICSM 共享块客户端（OH 接管层 L2）。

只在本文件出现 ``/dev/icsm``、``/dev/mem`` 与三个 ioctl 号。

协议依据（399 §3.2，除注明外均为 ◆）：

* ``CPU_Icsm_Open`` 打开三个 fd：``/dev/icsm``、``/dev/mem``、``/dev/mem``（后者
  ``O_SYNC``）；ctx 布局 ``+0 fd_mem、+4 fd_mem_sync、+8 fd_icsm``（0x1698-0x178c）。
* ``CPU_Icsm_GetBlock(ctx, blk, u16 id, int len)``：``id<=1``；先
  ``ioctl(fd_icsm, 0x40085d03, &{u16 id; u32 len})`` 分配，再
  ``ioctl(fd_icsm, 0xc0205d01, blk)`` 取块（0x1840-0x19e0）。
* ``CPU_Icsm_FreeBlock``：``ioctl(fd_icsm, 0x40205d02, blk)``（0x19e4-0x1a94）。
* **32 B 块描述符**（0x1a98-0x1d98）：``+0x00 u16 id``、``+0x08 u64 物理地址``、
  ``+0x10 u32 长度``、``+0x14 u32 方向``、``+0x18 u64 用户虚拟地址``。
* ``CPU_Icsm_MemoryMap``：``mmap(NULL, len+(PA&0xfff), RW, SHARED,
  dir<0?fd_mem:fd_mem_sync, PA&~0xfff)``，结果 ``blk->va = map + (PA&0xfff)``。

三个 ioctl 号的 ``_IOC`` 位域（本文件 ``decode_ioctl`` 可自检）：size 分别是
8 / 32 / 32，与"分配入参 8 B、描述符 32 B"完全吻合，可作为 399 结论的独立旁证（◆）。
"""


from __future__ import annotations

import _bootstrap  # noqa: F401,E402  把 ../prototype 加入 sys.path，复用 busd 而不改它

import struct

from bus_frame import (
    E_BAD_ARG,
    E_IO,
    E_MSG_TOO_LONG,
    E_NOT_FOUND,
    E_PERMISSION,
    E_PROTO,
    E_UNSUPPORTED,
)

# ---------------------------------------------------------------------------
# 三个命令 + 描述符
# ---------------------------------------------------------------------------
CMD_ALLOC = 0x40085D03       # _IOW (0x5d, 3, 8)  : {u16 id; u32 len}
CMD_GET = 0xC0205D01         # _IOWR(0x5d, 1, 32) : 32 B 描述符
CMD_FREE = 0x40205D02        # _IOW (0x5d, 2, 32) : 32 B 描述符

ALLOC_ARG = struct.Struct("<H2xI")     # u16 id @0 | u32 len @4  = 8 B
ALLOC_ARG_SIZE = ALLOC_ARG.size        # 8
ICSM_DESC = struct.Struct("<H6xQIIQ")  # id@0 pa@8 len@0x10 dir@0x14 va@0x18 = 32 B
ICSM_DESC_SIZE = ICSM_DESC.size        # 32

BLOCK_ID_MAX = 1                       # ◆ 399 §3.2：id<=1
PAGE_SIZE = 0x1000
OP_GET_BLOCK, OP_FREE_BLOCK, OP_MAP, OP_STATUS = 1, 2, 3, 4
OP_HDR = struct.Struct(">BBH")
OP_HDR_SIZE = OP_HDR.size
CAP_BLOCK = 1 << 0
CAP_MAP = 1 << 1

#: 方向字段：``<0`` 走 fd_mem，``>=0`` 走 fd_mem_sync（◆ mmap 选择条件）
DIR_NORMAL = 0
DIR_SYNC = 1


def decode_ioctl(nr: int) -> dict:
    """拆 ``_IOC`` 位域，验证 size 与结构体大小自洽。"""
    nr = int(nr)
    return {
        "nr": nr & 0xFF,
        "type": (nr >> 8) & 0xFF,
        "size": (nr >> 16) & 0x3FFF,
        "dir": (nr >> 30) & 0x3,
        "is_io": ((nr >> 30) & 0x3) == 0 and ((nr >> 16) & 0x3FFF) == 0,
    }


def ioctl_selfcheck() -> list:
    """返回三个命令的位域解读，供测试断言（不猜语义，只报位域）。"""
    rows = []
    for name, code, want in (("alloc", CMD_ALLOC, ALLOC_ARG_SIZE),
                             ("get", CMD_GET, ICSM_DESC_SIZE),
                             ("free", CMD_FREE, ICSM_DESC_SIZE)):
        d = decode_ioctl(code)
        rows.append({"cmd": name, "code": "0x%08x" % code, "nr": d["nr"],
                     "type": "0x%02x" % d["type"], "dir": d["dir"],
                     "size": d["size"], "want_size": want,
                     "ok": d["size"] == want})
    return rows


class IcsmError(Exception):
    def __init__(self, code: int, detail: str = ""):
        from bus_frame import error_name
        super().__init__("%s: %s" % (error_name(code), detail) if detail else error_name(code))
        self.code = int(code)
        self.detail = detail


class IcsmProtocolError(IcsmError):
    pass


class IcsmBlock:
    """32 B 块描述符。字段顺序与偏移严格按 399 §3.2。

    ``va`` 由 ``memory_map`` 填；构造时可为 0（未映射）。
    """

    __slots__ = ("id", "pa", "length", "direction", "va")

    def __init__(self, id: int, pa: int = 0, length: int = 0,
                 direction: int = DIR_NORMAL, va: int = 0):
        self.id = int(id)
        self.pa = int(pa)
        self.length = int(length)
        self.direction = int(direction)
        self.va = int(va)

    # -- 编解码 ------------------------------------------------------------
    def pack(self) -> bytes:
        if not (0 <= self.id <= 0xFFFF):
            raise IcsmProtocolError(E_BAD_ARG, "id out of u16")
        if not (0 <= self.pa <= 0xFFFFFFFFFFFFFFFF):
            raise IcsmProtocolError(E_BAD_ARG, "pa out of u64")
        if not (0 <= self.length <= 0xFFFFFFFF):
            raise IcsmProtocolError(E_BAD_ARG, "length out of u32")
        if not (0 <= self.direction <= 0xFFFFFFFF):
            raise IcsmProtocolError(E_BAD_ARG, "direction out of u32")
        if not (0 <= self.va <= 0xFFFFFFFFFFFFFFFF):
            raise IcsmProtocolError(E_BAD_ARG, "va out of u64")
        return ICSM_DESC.pack(self.id, self.pa, self.length, self.direction, self.va)

    @classmethod
    def unpack(cls, buf: bytes) -> "IcsmBlock":
        if len(buf) < ICSM_DESC_SIZE:
            raise IcsmProtocolError(E_PROTO, "short icsm descriptor %d < 32" % len(buf))
        if len(buf) != ICSM_DESC_SIZE:
            raise IcsmProtocolError(E_PROTO, "descriptor length %d != 32" % len(buf))
        i, pa, ln, d, va = ICSM_DESC.unpack(buf)
        return cls(i, pa, ln, d, va)

    # -- 映射算术 ----------------------------------------------------------
    def page_base(self) -> int:
        """mmap 的 offset = ``PA & ~0xfff``（◆）。"""
        return self.pa & ~(PAGE_SIZE - 1)

    def page_offset(self) -> int:
        """页内偏移，映射后要加回（◆ ``va = map + (PA&0xfff)``）。"""
        return self.pa & (PAGE_SIZE - 1)

    def mmap_span(self) -> int:
        """mmap 的 length = ``len + (PA&0xfff)``（◆）。"""
        return self.length + self.page_offset()

    def __eq__(self, other) -> bool:
        return (isinstance(other, IcsmBlock) and self.id == other.id and self.pa == other.pa
                and self.length == other.length and self.direction == other.direction
                and self.va == other.va)

    def __repr__(self) -> str:
        return ("IcsmBlock(id=%d, pa=0x%x, len=%d, dir=%d, va=0x%x)"
                % (self.id, self.pa, self.length, self.direction, self.va))

    def as_dict(self) -> dict:
        return {"id": self.id, "pa": "0x%x" % self.pa, "len": self.length,
                "dir": self.direction, "va": "0x%x" % self.va,
                "page_base": "0x%x" % self.page_base(), "page_off": self.page_offset()}


# ---------------------------------------------------------------------------
# 驱动接口
# ---------------------------------------------------------------------------
class IcsmDriver:
    def open_block_dev(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def alloc(self, block_id: int, length: int) -> None:
        raise NotImplementedError

    def get(self) -> bytes:
        raise NotImplementedError

    def free(self, desc: bytes) -> None:
        raise NotImplementedError

    def mmap_pa(self, pa: int, length: int, direction: int) -> int:
        """返回"页基址映射"的 VA（尚未加页内偏移）。"""
        raise NotImplementedError


class PosixIcsmDriver(IcsmDriver):
    """真机实现：``/dev/icsm`` + 两个 ``/dev/mem``。只在 Linux 上可用。"""

    def __init__(self):
        self.fd_icsm = None
        self.fd_mem = None
        self.fd_mem_sync = None

    def open_block_dev(self) -> None:
        import os
        try:
            self.fd_icsm = os.open("/dev/icsm", os.O_RDWR)
            self.fd_mem = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
            self.fd_mem_sync = os.open("/dev/mem", os.O_RDWR | os.O_SYNC)
        except OSError as err:
            self.close()
            raise IcsmError(E_PERMISSION if getattr(err, "errno", 0) in (1, 13) else E_IO,
                            "open icsm/mem failed: errno=%s" % getattr(err, "errno", "?")) from None

    def close(self) -> None:
        import os
        for attr in ("fd_icsm", "fd_mem", "fd_mem_sync"):
            fd = getattr(self, attr)
            if fd is not None:
                try:
                    os.close(fd)
                finally:
                    setattr(self, attr, None)

    def alloc(self, block_id: int, length: int) -> None:
        import fcntl
        fcntl.ioctl(self.fd_icsm, CMD_ALLOC, ALLOC_ARG.pack(int(block_id), int(length)))

    def get(self) -> bytes:
        import fcntl
        buf = bytearray(ICSM_DESC_SIZE)
        fcntl.ioctl(self.fd_icsm, CMD_GET, buf, True)
        return bytes(buf)

    def free(self, desc: bytes) -> None:
        import fcntl
        fcntl.ioctl(self.fd_icsm, CMD_FREE, bytearray(desc))

    def mmap_pa(self, pa: int, length: int, direction: int) -> int:
        import mmap
        fd = self.fd_mem if direction < 0 else self.fd_mem_sync
        base = pa & ~(PAGE_SIZE - 1)
        span = length + (pa & (PAGE_SIZE - 1))
        mm = mmap.mmap(fd, span, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=base)
        return _mmap_addr(mm)


def _mmap_addr(mm) -> int:
    """取 Python mmap 对象的首地址（CPython 私有但稳定）；失败返回 0。"""
    try:
        import ctypes
        return int(ctypes.c_void_p.from_buffer(mm).value)
    except Exception:  # noqa: BLE001 - 拿不到地址不是致命错误
        return 0


# ---------------------------------------------------------------------------
# 客户端
# ---------------------------------------------------------------------------
class IcsmClient:
    """三段式：``get_block``（分配+取块）→ ``memory_map`` → ``free_block``。"""

    def __init__(self, driver: IcsmDriver | None = None, name: str = "icsm"):
        self.driver = driver or PosixIcsmDriver()
        self.name = name
        self.opened = False
        self.blocks = {}
        self.stats = {"alloc": 0, "get": 0, "free": 0, "map": 0, "errors": 0}

    def open(self) -> "IcsmClient":
        self.driver.open_block_dev()
        self.opened = True
        return self

    def close(self) -> None:
        if self.opened:
            self.driver.close()
            self.opened = False
        self.blocks.clear()

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()
        return False

    def get_block(self, block_id: int, length: int) -> IcsmBlock:
        if not (0 <= int(block_id) <= BLOCK_ID_MAX):
            raise IcsmProtocolError(E_BAD_ARG, "block id %r > %d" % (block_id, BLOCK_ID_MAX))
        if not (0 < int(length) <= 0xFFFFFFFF):
            raise IcsmProtocolError(E_BAD_ARG, "bad block length %r" % (length,))
        try:
            self.driver.alloc(int(block_id), int(length))
            self.stats["alloc"] += 1
            raw = self.driver.get()
            self.stats["get"] += 1
        except IcsmError:
            self.stats["errors"] += 1
            raise
        blk = IcsmBlock.unpack(raw)
        self.blocks[blk.pa] = blk
        return blk

    def memory_map(self, block: IcsmBlock, direction: int = DIR_NORMAL) -> IcsmBlock:
        block.direction = int(direction)
        if block.length <= 0:
            raise IcsmProtocolError(E_BAD_ARG, "zero-length block cannot be mapped")
        if block.mmap_span() > 0x10000000:
            raise IcsmProtocolError(E_MSG_TOO_LONG, "block too large to map")
        try:
            va = self.driver.mmap_pa(block.pa, block.length, block.direction)
            self.stats["map"] += 1
        except IcsmError:
            self.stats["errors"] += 1
            raise
        block.va = va + block.page_offset()
        return block

    def free_block(self, block: IcsmBlock) -> int:
        try:
            self.driver.free(block.pack())
            self.stats["free"] += 1
        except IcsmError:
            self.stats["errors"] += 1
            raise
        self.blocks.pop(block.pa, None)
        return 0

    def status(self) -> dict:
        return {"name": self.name, "opened": self.opened,
                "blocks": len(self.blocks), "stats": dict(self.stats),
                "ioctl": ioctl_selfcheck()}


# ---------------------------------------------------------------------------
# busd endpoint
# ---------------------------------------------------------------------------
def _detail(exc) -> str:
    """异常文本：优先用 ``detail``，避免 "E_PROTO: E_PROTO: …" 双重前缀。"""
    return getattr(exc, "detail", "") or str(exc)


class IcsmEndpoint:
    def __init__(self, client: IcsmClient):
        self.client = client

    def on_msg(self, msg):
        from bus_core import Err as BusErr
        payload = msg.payload
        if len(payload) < OP_HDR_SIZE:
            return BusErr(E_PROTO, b"short icsm op header")
        op, _flags, arg_len = OP_HDR.unpack(payload[:OP_HDR_SIZE])
        args = payload[OP_HDR_SIZE:]
        if arg_len != len(args):
            return BusErr(E_PROTO, b"arg_len mismatch")
        try:
            if op == OP_GET_BLOCK:
                if len(args) != 6:
                    return BusErr(E_PROTO, b"get_block needs u16 id + u32 len")
                block_id, length = struct.unpack(">HI", args)
                return self.client.get_block(block_id, length).pack()
            if op == OP_FREE_BLOCK:
                blk = IcsmBlock.unpack(args)
                self.client.free_block(blk)
                return struct.pack(">I", 0)
            if op == OP_MAP:
                if len(args) != ICSM_DESC_SIZE + 1:
                    return BusErr(E_PROTO, b"map needs 32B descriptor + u8 dir")
                blk = IcsmBlock.unpack(args[:ICSM_DESC_SIZE])
                direction = args[ICSM_DESC_SIZE]
                self.client.memory_map(blk, direction)
                return blk.pack()
            if op == OP_STATUS:
                st = self.client.status()
                text = "icsm opened=%s blocks=%d alloc=%d get=%d free=%d map=%d" % (
                    st["opened"], st["blocks"], st["stats"]["alloc"], st["stats"]["get"],
                    st["stats"]["free"], st["stats"]["map"])
                return text.encode("ascii")
            return BusErr(E_UNSUPPORTED, ("unknown icsm op %d" % op).encode())
        except IcsmError as exc:
            return BusErr(exc.code, _detail(exc).encode("utf-8"))


__all__ = [
    "CMD_ALLOC", "CMD_GET", "CMD_FREE", "ALLOC_ARG", "ALLOC_ARG_SIZE", "ICSM_DESC",
    "ICSM_DESC_SIZE", "BLOCK_ID_MAX", "PAGE_SIZE", "DIR_NORMAL", "DIR_SYNC",
    "decode_ioctl", "ioctl_selfcheck", "IcsmError", "IcsmProtocolError", "IcsmBlock",
    "IcsmDriver", "PosixIcsmDriver", "IcsmClient", "IcsmEndpoint",
    "OP_GET_BLOCK", "OP_FREE_BLOCK", "OP_MAP", "OP_STATUS", "CAP_BLOCK", "CAP_MAP",
]
