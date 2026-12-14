"""adapter_dfs.py — 旧文件/SD 访问接口 -> 总线 endpoint 的 adapter（独立文件）。

旧路径（原型用 `LegacyDfs` 模拟，真机对应 dfs 进程 + sdd.ko + exFAT）::

    legacy: open/read/write/stat/list，路径是 8-bit 字节串，错误用 errno。
            没有消息边界、没有 seq、没有 QoS；一次 read 最多 4 KiB 页。

总线消息映射（请求头 12 B）::

    byte 0   op      1=READ 2=WRITE 3=STAT 4=LIST
    byte 1   flags   保留
    byte 2-3 name_len u16
    byte 4-7 off      u32（READ/WRITE 用）
    byte 8-11 length  u32（READ 的期望长度；WRITE 忽略，取剩余）
    byte 12.. name   UTF-8/ASCII 路径
    之后       data  仅 WRITE

    响应：READ -> 原始字节；WRITE -> u32 实际写入；STAT -> u32 size + u32 mode；
          LIST -> u32 count + (u16 len + name)*。

缓冲：
  * 4 KiB 单页读缓存 `_page`，命中同页直接切片（真机对应页缓存/exFAT cluster）；
  * 写穿透并失效缓存，避免旧 FS 缓存与读缓存不一致；
  * 旧接口无队列，adapter 不另建队列；bulk QoS 的满队列策略由核心决定。

错误映射：ENOENT->E_NOT_FOUND(18)  EACCES/EPERM->E_PERMISSION(6)
          ENOSPC->E_NOSPC(19)       EIO->E_IO(20)  EINVAL->E_BAD_ARG(21)
          其它->E_TRANSPORT(2)
"""

from __future__ import annotations

import errno
import struct
import threading

from bus_core import EndpointDesc, Err, QOS_BULK
from bus_frame import (
    E_BAD_ARG,
    E_IO,
    E_NOT_FOUND,
    E_NOSPC,
    E_PERMISSION,
    E_PROTO,
    E_TRANSPORT,
    E_UNSUPPORTED,
)

EP_ID = 0x0001_0002
CAP_READ = 1 << 0
CAP_WRITE = 1 << 1
CAP_STAT = 1 << 2
CAP_LIST = 1 << 3

OP_READ = 1
OP_WRITE = 2
OP_STAT = 3
OP_LIST = 4

HDR = struct.Struct(">BBHII")   # 12 B
HDR_SIZE = HDR.size
PAGE = 4096


class DfsError(Exception):
    def __init__(self, err: int, detail: str = ""):
        super().__init__("%s: %s" % (errno.errorcode.get(err, err), detail))
        self.err = err


class LegacyDfs:
    """内存文件系统，模拟旧 DFS 的 errno 语义和 4 KiB 页边界。"""

    def __init__(self, capacity: int = 64 * 1024):
        self.capacity = capacity
        self.files: dict[str, bytearray] = {}
        self._lock = threading.Lock()

    def _norm(self, path: str) -> str:
        if not path.startswith("/") or ".." in path or "\x00" in path:
            raise DfsError(errno.EINVAL, path)
        return path

    def read(self, path: str, off: int, n: int) -> bytes:
        path = self._norm(path)
        if n < 0 or n > PAGE:
            raise DfsError(errno.EINVAL, "read len")
        with self._lock:
            buf = self.files.get(path)
            if buf is None:
                raise DfsError(errno.ENOENT, path)
            if off > len(buf):
                off = len(buf)
            return bytes(buf[off:off + n])

    def write(self, path: str, off: int, data: bytes) -> int:
        path = self._norm(path)
        if off < 0 or len(data) > PAGE:
            raise DfsError(errno.EINVAL, "write len")
        with self._lock:
            buf = self.files.get(path)
            if buf is None:
                if off + len(data) > self.capacity:
                    raise DfsError(errno.ENOSPC, path)
                buf = bytearray()
                self.files[path] = buf
            used = sum(len(v) for v in self.files.values())
            grow = max(0, off + len(data) - len(buf))
            if used + grow > self.capacity:
                raise DfsError(errno.ENOSPC, "capacity %d" % self.capacity)
            if len(buf) < off:
                buf.extend(b"\x00" * (off - len(buf)))
            if len(buf) < off + len(data):
                buf.extend(b"\x00" * (off + len(data) - len(buf)))
            buf[off:off + len(data)] = data
            return len(data)

    def stat(self, path: str):
        path = self._norm(path)
        with self._lock:
            buf = self.files.get(path)
            if buf is None:
                raise DfsError(errno.ENOENT, path)
            return len(buf), 0o644

    def list(self, prefix: str):
        prefix = self._norm(prefix)
        with self._lock:
            return sorted(p for p in self.files if p.startswith(prefix))[:64]


def _map_err(exc: DfsError) -> int:
    return {
        errno.ENOENT: E_NOT_FOUND,
        errno.EACCES: E_PERMISSION,
        errno.EPERM: E_PERMISSION,
        errno.ENOSPC: E_NOSPC,
        errno.EIO: E_IO,
        errno.EINVAL: E_BAD_ARG,
    }.get(exc.err, E_TRANSPORT)


class AdapterDfs:
    def __init__(self, legacy: LegacyDfs | None = None):
        self.legacy = legacy or LegacyDfs()
        self._page = bytearray(PAGE)
        self._cache_path = None
        self._cache_off = 0
        self._cache_len = 0
        self._lock = threading.Lock()
        self.counters = {"reads": 0, "writes": 0, "stats": 0, "lists": 0,
                         "cache_hits": 0, "errors": 0}

    def _bump(self, key: str, n: int = 1):
        with self._lock:
            self.counters[key] += n

    def _parse(self, payload: bytes):
        if len(payload) < HDR_SIZE:
            raise ValueError("short dfs header")
        op, flags, name_len, off, length = HDR.unpack(payload[:HDR_SIZE])
        if HDR_SIZE + name_len > len(payload):
            raise ValueError("short dfs name")
        name = payload[HDR_SIZE:HDR_SIZE + name_len].decode("utf-8", "replace")
        data = payload[HDR_SIZE + name_len:]
        return op, flags, name, off, length, data

    def _read(self, path: str, off: int, n: int) -> bytes:
        if n > PAGE:
            raise DfsError(errno.EINVAL, "read > page")
        with self._lock:
            if (self._cache_path == path and self._cache_off <= off
                    and off + n <= self._cache_off + self._cache_len):
                start = off - self._cache_off
                self.counters["cache_hits"] += 1
                return bytes(self._page[start:start + n])
        raw = self.legacy.read(path, off, n)
        with self._lock:
            self._page[:len(raw)] = raw
            self._cache_path = path
            self._cache_off = off
            self._cache_len = len(raw)
        return raw

    def _invalidate(self):
        with self._lock:
            self._cache_path = None
            self._cache_off = 0
            self._cache_len = 0

    def on_msg(self, msg):
        try:
            op, flags, name, off, length, data = self._parse(msg.payload)
        except ValueError as exc:
            self._bump("errors")
            return Err(E_PROTO, str(exc).encode())
        try:
            if op == OP_READ:
                self._bump("reads")
                return self._read(name, off, length)
            if op == OP_WRITE:
                self._bump("writes")
                n = self.legacy.write(name, off, data)
                self._invalidate()
                return struct.pack(">I", n)
            if op == OP_STAT:
                self._bump("stats")
                size, mode = self.legacy.stat(name)
                return struct.pack(">II", size, mode)
            if op == OP_LIST:
                self._bump("lists")
                names = self.legacy.list(name)
                out = bytearray(struct.pack(">I", len(names)))
                for item in names:
                    raw = item.encode("utf-8")
                    out.extend(struct.pack(">H", len(raw)))
                    out.extend(raw)
                return bytes(out)
            return Err(E_UNSUPPORTED, ("unknown dfs op %d" % op).encode())
        except DfsError as exc:
            self._bump("errors")
            return Err(_map_err(exc), str(exc).encode())


def install(bus, legacy: LegacyDfs | None = None, ep_id: int = EP_ID) -> AdapterDfs:
    adapter = AdapterDfs(legacy)
    desc = EndpointDesc(
        id=ep_id,
        version=(1, 0),
        caps=CAP_READ | CAP_WRITE | CAP_STAT | CAP_LIST,
        qos_class=QOS_BULK,
        mtu=PAGE + 512,
        on_msg=adapter.on_msg,
        name="adapter_dfs",
        handler_timeout=1.0,
    )
    bus.register(desc)
    return adapter
