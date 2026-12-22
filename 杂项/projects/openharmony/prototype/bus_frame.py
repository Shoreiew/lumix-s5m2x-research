"""bus_frame.py — 统一消息帧（busd 的消息层，不含任何设备/端点语义）。

线格式（网络字节序，定长头 + 变长载荷 + 尾部 CRC32）::

    offset  field    width  note
    0       magic    2      'BX' = 0x4258
    2       ver      1      major<<4 | minor
    3       flags    1      只定义低 2 位；未知位按 0 处理
    4       src      4      源 endpoint id
    8       dst      4      目的 endpoint id
    12      seq      4      源端单调序号，响应复用请求 seq
    16      len      4      payload 长度（不含头/CRC）
    20      type     2      1=CMD 2=RSP 3=ERR 4=EVT 5=ACK；其余为未知 type
    22      payload  len
    22+len  crc      4      zlib.crc32(offset 0 .. 22+len-1)

兼容规则（与 394 §5.2 / 388 §4.4 对齐）：
  * 只允许在 payload 尾部追加可选字段/TLV，并 bump minor（例如 1.0 -> 1.1）。
    旧端点拿到 ``Frame.payload`` 与 ``frame.minor``，用 :func:`split_base` 切出
    自己认识的前缀；尾部未知字节由端点显式忽略或回 ENOTSUP。
  * 主版本不同：由核心按 endpoint 描述符做版本闸门，旧端点回 E_VERSION。
  * 未知 flags 位、未知尾部字段：不得导致解析异常；本模块只解码定长头。
  * 未知 ``type``：本层不解释，交核心安全丢弃并计数。
  * 长度/CRC/magic 非法：抛 :class:`FrameError`，调用方丢弃，不进入任何 handler。

这个文件是 E1 哈希比对的“消息层文件”之一；测试运行期不得修改。
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

# ---- 线格式常量 ---------------------------------------------------------
MAGIC = 0x4258                      # b"BX"
HEADER_FMT = ">HBBIIIIH"
HEADER_SIZE = struct.calcsize(HEADER_FMT)   # 22
CRC_SIZE = 4
FRAME_OVERHEAD = HEADER_SIZE + CRC_SIZE     # 26
MAX_PAYLOAD = 1 << 20               # 1 MiB，防长度字段炸内存

# ---- 消息类型 -----------------------------------------------------------
TYPE_CMD = 1
TYPE_RSP = 2
TYPE_ERR = 3
TYPE_EVT = 4
TYPE_ACK = 5
KNOWN_TYPES = frozenset({TYPE_CMD, TYPE_RSP, TYPE_ERR, TYPE_EVT, TYPE_ACK})

# ---- flags：只定义 bit0/bit1，其余位未知但可安全忽略 --------------------
FLAG_REPLY_EXPECTED = 0x01
FLAG_NO_REPLY = 0x02
KNOWN_FLAGS = FLAG_REPLY_EXPECTED | FLAG_NO_REPLY

# ---- 统一错误码：0..11 沿用 388 §4.4，12+ 是总线自身错误 ----------------
OK = 0
E_TIMEOUT = 1
E_TRANSPORT = 2
E_PROTO = 3
E_CRC = 4
E_UNSUPPORTED = 5
E_PERMISSION = 6
E_PRECONDITION = 7
E_BUDGET = 8
E_WEDGED = 9
E_NEED_HUMAN = 10
E_VERSION = 11
E_NO_ROUTE = 12
E_MSG_TOO_LONG = 13
E_BACKPRESSURE = 14
E_FAULT = 15
E_UNKNOWN_TYPE = 16
E_QUEUE_FULL = 17
E_NOT_FOUND = 18
E_NOSPC = 19
E_IO = 20
E_BAD_ARG = 21

ERROR_NAMES = {
    OK: "OK",
    E_TIMEOUT: "E_TIMEOUT",
    E_TRANSPORT: "E_TRANSPORT",
    E_PROTO: "E_PROTO",
    E_CRC: "E_CRC",
    E_UNSUPPORTED: "E_UNSUPPORTED",
    E_PERMISSION: "E_PERMISSION",
    E_PRECONDITION: "E_PRECONDITION",
    E_BUDGET: "E_BUDGET",
    E_WEDGED: "E_WEDGED",
    E_NEED_HUMAN: "E_NEED_HUMAN",
    E_VERSION: "E_VERSION",
    E_NO_ROUTE: "E_NO_ROUTE",
    E_MSG_TOO_LONG: "E_MSG_TOO_LONG",
    E_BACKPRESSURE: "E_BACKPRESSURE",
    E_FAULT: "E_FAULT",
    E_UNKNOWN_TYPE: "E_UNKNOWN_TYPE",
    E_QUEUE_FULL: "E_QUEUE_FULL",
    E_NOT_FOUND: "E_NOT_FOUND",
    E_NOSPC: "E_NOSPC",
    E_IO: "E_IO",
    E_BAD_ARG: "E_BAD_ARG",
}


def error_name(code: int) -> str:
    return ERROR_NAMES.get(code, "E_%d" % code)


class FrameError(Exception):
    """解码/编码失败。code 是统一错误码，调用方据此丢弃或回 ERR。"""

    def __init__(self, code: int, detail: str = ""):
        super().__init__("%s: %s" % (error_name(code), detail) if detail else error_name(code))
        self.code = code
        self.detail = detail


# ---- 版本 ---------------------------------------------------------------
def pack_version(major: int, minor: int) -> int:
    if not (0 <= major <= 15 and 0 <= minor <= 15):
        raise ValueError("version nibble out of range")
    return ((major & 0xF) << 4) | (minor & 0xF)


def unpack_version(ver: int) -> tuple[int, int]:
    return ((ver >> 4) & 0xF, ver & 0xF)


def format_version(ver: int) -> str:
    major, minor = unpack_version(ver)
    return "%d.%d" % (major, minor)


def parse_version(value) -> tuple[int, int]:
    """把 (major, minor) / "1.2" / 0x12 统一成 (major, minor)。"""
    if isinstance(value, tuple) and len(value) == 2:
        return int(value[0]), int(value[1])
    if isinstance(value, str):
        a, _, b = value.partition(".")
        return int(a), int(b or 0)
    if isinstance(value, int):
        return unpack_version(value)
    raise ValueError("bad version: %r" % (value,))


# ---- 帧对象 -------------------------------------------------------------
@dataclass(frozen=True)
class Frame:
    src: int
    dst: int
    seq: int
    type: int
    flags: int
    ver: int
    payload: bytes
    crc: int = 0

    @property
    def major(self) -> int:
        return unpack_version(self.ver)[0]

    @property
    def minor(self) -> int:
        return unpack_version(self.ver)[1]

    @property
    def version_text(self) -> str:
        return format_version(self.ver)

    def encode(self) -> bytes:
        return encode_frame(
            src=self.src,
            dst=self.dst,
            seq=self.seq,
            type=self.type,
            payload=self.payload,
            flags=self.flags,
            version=unpack_version(self.ver),
        )


# ---- 编解码 -------------------------------------------------------------
def _crc32(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def encode_frame(
    src: int,
    dst: int,
    seq: int,
    type: int,
    payload: bytes = b"",
    flags: int = 0,
    version=(1, 0),
) -> bytes:
    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise TypeError("payload must be bytes-like")
    payload = bytes(payload)
    if len(payload) > MAX_PAYLOAD:
        raise FrameError(E_MSG_TOO_LONG, "payload %d > %d" % (len(payload), MAX_PAYLOAD))
    if not (0 <= src <= 0xFFFFFFFF and 0 <= dst <= 0xFFFFFFFF):
        raise FrameError(E_BAD_ARG, "endpoint id out of u32")
    if not (0 <= seq <= 0xFFFFFFFF):
        raise FrameError(E_BAD_ARG, "seq out of u32")
    if not (0 <= type <= 0xFFFF):
        raise FrameError(E_BAD_ARG, "type out of u16")
    major, minor = parse_version(version)
    ver = pack_version(major, minor)
    head = struct.pack(
        HEADER_FMT, MAGIC, ver, flags & 0xFF, src, dst, seq, len(payload), type
    )
    crc = _crc32(head + payload)
    return head + payload + struct.pack(">I", crc)


def decode_frame(buf: bytes, max_payload: int = MAX_PAYLOAD) -> Frame:
    if not isinstance(buf, (bytes, bytearray, memoryview)):
        raise FrameError(E_BAD_ARG, "not bytes-like")
    buf = bytes(buf)
    if len(buf) < FRAME_OVERHEAD:
        raise FrameError(E_PROTO, "short frame %d < %d" % (len(buf), FRAME_OVERHEAD))
    magic, ver, flags, src, dst, seq, plen, mtype = struct.unpack(
        HEADER_FMT, buf[:HEADER_SIZE]
    )
    if magic != MAGIC:
        raise FrameError(E_PROTO, "bad magic 0x%04x" % magic)
    if plen > max_payload:
        raise FrameError(E_MSG_TOO_LONG, "declared len %d > %d" % (plen, max_payload))
    total = HEADER_SIZE + plen + CRC_SIZE
    if len(buf) != total:
        raise FrameError(E_PROTO, "len mismatch: got %d want %d" % (len(buf), total))
    payload = buf[HEADER_SIZE:HEADER_SIZE + plen]
    (crc,) = struct.unpack(">I", buf[HEADER_SIZE + plen:total])
    if _crc32(buf[:HEADER_SIZE + plen]) != crc:
        raise FrameError(E_CRC, "crc mismatch")
    return Frame(src=src, dst=dst, seq=seq, type=mtype,
                 flags=flags, ver=ver, payload=payload, crc=crc)


def split_base(payload: bytes, base_len: int) -> tuple[bytes, bytes]:
    """v1/v2 兼容辅助：切出旧端点认识的 base 前缀，返回 (base, 未知尾部)。

    payload 短于 base_len 时抛 E_PROTO（旧端点应回 E_PROTO，不得崩溃）。
    """
    if len(payload) < base_len:
        raise FrameError(E_PROTO, "payload %d < base %d" % (len(payload), base_len))
    return payload[:base_len], payload[base_len:]


# ---- ERR 帧载荷：4B 错误码 + 可选 detail --------------------------------
def make_error_payload(code: int, detail: bytes = b"") -> bytes:
    return struct.pack(">I", code & 0xFFFFFFFF) + bytes(detail)


def parse_error_payload(payload: bytes) -> tuple[int, bytes]:
    if len(payload) < 4:
        return E_PROTO, payload
    return struct.unpack(">I", payload[:4])[0], payload[4:]


__all__ = [
    "MAGIC", "HEADER_SIZE", "CRC_SIZE", "FRAME_OVERHEAD", "MAX_PAYLOAD",
    "TYPE_CMD", "TYPE_RSP", "TYPE_ERR", "TYPE_EVT", "TYPE_ACK", "KNOWN_TYPES",
    "FLAG_REPLY_EXPECTED", "FLAG_NO_REPLY", "KNOWN_FLAGS",
    "OK", "E_TIMEOUT", "E_TRANSPORT", "E_PROTO", "E_CRC", "E_UNSUPPORTED",
    "E_PERMISSION", "E_PRECONDITION", "E_BUDGET", "E_WEDGED", "E_NEED_HUMAN",
    "E_VERSION", "E_NO_ROUTE", "E_MSG_TOO_LONG", "E_BACKPRESSURE", "E_FAULT",
    "E_UNKNOWN_TYPE", "E_QUEUE_FULL", "E_NOT_FOUND", "E_NOSPC", "E_IO", "E_BAD_ARG",
    "ERROR_NAMES", "error_name", "FrameError", "pack_version", "unpack_version",
    "format_version", "parse_version", "Frame", "encode_frame", "decode_frame",
    "split_base", "make_error_payload", "parse_error_payload",
]
