"""transport_icc.py — ICC 邮箱客户端（OH 接管层 L1）。

本文件是**唯一**允许出现设备节点名与 ioctl 号的地方之一；上层
``camera_client`` 不得感知这两类东西（见 README 的分层规则）。

协议依据（除注明外均出自 399 §3.1）：

* 设备：``open("/dev/icc%d", O_RDWR)``，unit 1..6。调用方用 ``0xFFFFC00n``
  传"标志＋unit"，库先把入参 ``& 0xFFFF3FFF``（清 bit14/15）再校验
  （◆ libiefwcpu 0x10f0-0x11f8；nwa 0x2f50、usbd 0x2494、uha 0x13f8）。
* 写 ``CPU_Icc_Write(fd, u16 type, buf, len, timeout)``：校验 ``len<=128``
  且 ``len+8<=0x88``；8 B 头 ``{+0 u16 type, +2 u16 pad, +4 u32 len}``，
  载荷从 ``+8``；先 ``ioctl(fd,0x5c02,&timeout)`` 等发送窗口，再
  ``write(fd, 头+载荷)``（◆ 0x126c-0x1478，头构造 0x130c-0x1348）。
* 读 ``CPU_Icc_Read``：先 trylock（忙→``-3``），``ioctl(fd,0x5c01,&timeout)``
  等数据，再 ``read(fd,buf,len)``；**读不到 8 B 头**（头被驱动剥掉）
  （◆ 0x147c-0x15f4，ioctl 0x1518）。
* ``0x5c01``/``0x5c02`` 是 ``_IO(0x5c,1/2)``，无 size/dir 位；语义按调用顺序
  判为"等 RX / 等 TX"（◇，驱动里未直接搜到常量）。

由于"读侧拿不到 type"是 ◆ 事实，本模块把 type 显式建模为**可能未知**：
``IccMessage.type_known`` 为 False 时 ``type=None``，调用方不得猜。若某个
驱动额外提供 ``peek_type()``（◇ 扩展，未在真机验证），才填上 type。
"""


from __future__ import annotations

import _bootstrap  # noqa: F401,E402  把 ../prototype 加入 sys.path，复用 busd 而不改它

import errno
import struct

from bus_frame import (
    E_BACKPRESSURE,
    E_BAD_ARG,
    E_IO,
    E_MSG_TOO_LONG,
    E_NOT_FOUND,
    E_PERMISSION,
    E_PROTO,
    E_QUEUE_FULL,
    E_TIMEOUT,
    E_UNSUPPORTED,
)

# ---------------------------------------------------------------------------
# 常量：8 B 头 / 长度上限 / 单元号
# ---------------------------------------------------------------------------
ICC_HDR = struct.Struct(">HHI")      # type u16 | pad u16 | len u32
ICC_HDR_SIZE = ICC_HDR.size          # 8
ICC_MAX_PAYLOAD = 128                # ◆ 库把 len 卡在 128
ICC_MAX_FRAME = 0x88                 # ◆ len+8 <= 0x88（136）
PAD_WORD = 0                         # +2 的 u16 在库的栈帧里是填充位，按 0 发出

# ◆ 399 §3.1：nwa=unit1、usbd=unit2、uha=unit3
ICC_UNITS = {"nwa": 1, "usbd": 2, "uha": 3}
UNIT_NAMES = {v: k for k, v in ICC_UNITS.items()}
UNIT_MIN, UNIT_MAX = 1, 6

# ◆ 调用方 open 入参形态：0xFFFFC000 | unit
OPEN_FLAG_BASE = 0xFFFFC000
OPEN_MASK = 0xFFFF3FFF               # ◆ "先 & 0xFFFF3FFF（清 bit14/15）"


def open_arg(unit: int) -> int:
    """构造 CPU_Icc_Open 的入参（0xFFFFC00n 形态）。"""
    if not (UNIT_MIN <= int(unit) <= UNIT_MAX):
        raise IccProtocolError(E_BAD_ARG, "unit %r out of 1..6" % (unit,))
    return OPEN_FLAG_BASE | int(unit)


def normalize_open_arg(arg: int) -> int:
    """复刻库的做法：先清 bit14/15，再取 unit。"""
    return int(arg) & OPEN_MASK


def unit_from_arg(arg: int) -> int:
    unit = normalize_open_arg(arg) & 0xFFFF
    if not (UNIT_MIN <= unit <= UNIT_MAX):
        raise IccProtocolError(E_BAD_ARG, "bad unit %d in open arg 0x%08x" % (unit, int(arg)))
    return unit


# ---------------------------------------------------------------------------
# ioctl 措辞抽象
# ---------------------------------------------------------------------------
IOCTL_WAIT_RX = 0x5C01
IOCTL_WAIT_TX = 0x5C02


class IoctlOp:
    """把"ioctl 号"抽象成语义名。换 OH 侧传输（HDF ioctl / binder / 门铃）时，
    换掉 ``IoctlWording`` 的映射即可，上层语义不变。"""

    WAIT_RX = "wait_rx"
    WAIT_TX = "wait_tx"


#: 语义名 -> (码, 置信度, 依据)。◇ 表示 399 已声明是推断。
IOCTL_SEMANTICS = {
    IoctlOp.WAIT_RX: (IOCTL_WAIT_RX, "◇", "399 §3.1：读路径先 ioctl 再 read，按调用顺序判为等 RX"),
    IoctlOp.WAIT_TX: (IOCTL_WAIT_TX, "◇", "399 §3.1：写路径先 ioctl 再 write，按调用顺序判为等 TX"),
}


def ioctl_nr_semantics(nr: int) -> str:
    """把码反解成语义名；未知码返回 ``"unknown"``（不猜）。"""
    for name, (code, _lvl, _why) in IOCTL_SEMANTICS.items():
        if code == nr:
            return name
    return "unknown"


def decode_ioctl(nr: int) -> dict:
    """按 ``_IOC`` 位域拆 ioctl 号，用于自检"码与结构体大小自洽"。

    0x5c01/0x5c02 的 dir/size 全 0 ⇒ 是 ``_IO``，与 399 的判断一致（◆ 位域形态）。
    """
    nr = int(nr)
    return {
        "nr": nr & 0xFF,
        "type": (nr >> 8) & 0xFF,
        "size": (nr >> 16) & 0x3FFF,
        "dir": (nr >> 30) & 0x3,
        "is_io": ((nr >> 30) & 0x3) == 0 and ((nr >> 16) & 0x3FFF) == 0,
    }


class IoctlWording:
    """语义 -> 码 的映射表；可被 device_config 的参数覆盖（换驱动不改上层）。"""

    def __init__(self, wait_rx: int = IOCTL_WAIT_RX, wait_tx: int = IOCTL_WAIT_TX):
        self._map = {IoctlOp.WAIT_RX: int(wait_rx), IoctlOp.WAIT_TX: int(wait_tx)}

    def code(self, op: str) -> int:
        try:
            return self._map[op]
        except KeyError:
            raise IccProtocolError(E_BAD_ARG, "unknown ioctl op %r" % (op,)) from None

    def describe(self) -> list:
        return [{"op": k, "code": "0x%04x" % v, "confidence": "◇"} for k, v in sorted(self._map.items())]


# ---------------------------------------------------------------------------
# 错误：errno -> 统一码
# ---------------------------------------------------------------------------
#: ◇ 399 §3.1 按 errno 反推的返回码；本模块同时给出 busd 统一码。
ERRNO_MAP = {
    errno.EINVAL: (-1, E_BAD_ARG),
    errno.EBUSY: (-3, E_BACKPRESSURE),
    errno.ENOMEM: (-4, E_QUEUE_FULL),
    errno.EIO: (-5, E_IO),
    errno.ENOBUFS: (-6, E_QUEUE_FULL),
    errno.ENODATA: (-7, E_NOT_FOUND),
    errno.EPERM: (-8, E_PERMISSION),
    errno.EACCES: (-8, E_PERMISSION),
    errno.EAGAIN: (-1, E_TIMEOUT),
    errno.ETIMEDOUT: (-1, E_TIMEOUT),
}


class IccError(Exception):
    """ICC 传输层错误。``code`` 是 busd 统一码，``legacy_ret`` 是旧库返回码（◇）。"""

    def __init__(self, code: int, detail: str = "", legacy_ret: int = 0):
        super().__init__("%s: %s" % (_name(code), detail) if detail else _name(code))
        self.code = int(code)
        self.detail = detail
        self.legacy_ret = int(legacy_ret)

    @classmethod
    def from_errno(cls, err: OSError) -> "IccError":
        legacy, bus = ERRNO_MAP.get(getattr(err, "errno", None), (-5, E_IO))
        return cls(bus, "errno=%s" % getattr(err, "errno", "?"), legacy)

    @property
    def ret(self) -> int:
        """旧 API 的返回值语义（成功 0，失败 -1..-8）。"""
        return self.legacy_ret


class IccProtocolError(IccError):
    pass


class IccTimeout(IccError):
    def __init__(self, detail: str = "icc wait timeout"):
        super().__init__(E_TIMEOUT, detail)


def _name(code: int) -> str:
    from bus_frame import error_name
    return error_name(code)


# ---------------------------------------------------------------------------
# 8 B 头编解码
# ---------------------------------------------------------------------------
class IccHeader:
    """8 B 头：``+0 u16 type | +2 u16 pad | +4 u32 len``（◆ 399 §3.1/§4.1）。"""

    __slots__ = ("type", "pad", "length")

    def __init__(self, type: int, length: int = 0, pad: int = PAD_WORD):
        self.type = int(type)
        self.pad = int(pad)
        self.length = int(length)

    def pack(self) -> bytes:
        return pack_header(self.type, self.length, self.pad)

    @classmethod
    def unpack(cls, buf: bytes) -> "IccHeader":
        return unpack_header(buf)

    def __eq__(self, other) -> bool:
        return (isinstance(other, IccHeader) and self.type == other.type
                and self.length == other.length and self.pad == other.pad)

    def __repr__(self) -> str:
        return "IccHeader(type=0x%04x, len=%d, pad=%d)" % (self.type, self.length, self.pad)

    def as_dict(self) -> dict:
        return {"type": "0x%04x" % self.type, "len": self.length, "pad": self.pad}


def pack_header(type: int, length: int, pad: int = PAD_WORD) -> bytes:
    if not (0 <= int(type) <= 0xFFFF):
        raise IccProtocolError(E_BAD_ARG, "type 0x%x out of u16" % int(type))
    if not (0 <= int(pad) <= 0xFFFF):
        raise IccProtocolError(E_BAD_ARG, "pad out of u16")
    length = int(length)
    if length < 0:
        raise IccProtocolError(E_BAD_ARG, "negative length")
    if length > ICC_MAX_PAYLOAD:
        raise IccProtocolError(E_MSG_TOO_LONG, "payload %d > %d" % (length, ICC_MAX_PAYLOAD))
    if length + ICC_HDR_SIZE > ICC_MAX_FRAME:
        raise IccProtocolError(E_MSG_TOO_LONG, "frame %d > %d" % (length + ICC_HDR_SIZE, ICC_MAX_FRAME))
    return ICC_HDR.pack(int(type), int(pad), length)


def unpack_header(buf: bytes) -> IccHeader:
    if len(buf) < ICC_HDR_SIZE:
        raise IccProtocolError(E_PROTO, "short icc header %d < 8" % len(buf))
    type, pad, length = ICC_HDR.unpack_from(buf, 0)
    if length > ICC_MAX_PAYLOAD:
        raise IccProtocolError(E_MSG_TOO_LONG, "declared len %d > %d" % (length, ICC_MAX_PAYLOAD))
    return IccHeader(type, length, pad)


def pack_frame(type: int, payload: bytes = b"") -> bytes:
    payload = bytes(payload)
    return pack_header(type, len(payload)) + payload


def decode_frame(raw: bytes):
    """(IccHeader, payload)。长度字段与实长不符 ⇒ E_PROTO（不静默截断）。"""
    hdr = unpack_header(raw)
    total = ICC_HDR_SIZE + hdr.length
    if len(raw) != total:
        raise IccProtocolError(E_PROTO, "len mismatch: got %d want %d" % (len(raw), total))
    return hdr, bytes(raw[ICC_HDR_SIZE:total])


# ---------------------------------------------------------------------------
# 驱动接口（真机 / 假相机各一份实现）
# ---------------------------------------------------------------------------
class IccDriver:
    """字节层接口。真机实现 ``PosixIccDriver``；离线用 demo_loop 里的假驱动。

    只需实现 ``open_unit/close/wait/read/write``；``peek_type`` 可选。
    """

    def open_unit(self, unit: int) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def wait(self, op: str, timeout_ms: int) -> int:
        """执行一次"等 RX / 等 TX"。返回 0 = 就绪，非 0 = 就绪失败（不抛）。"""
        raise NotImplementedError

    def read(self, max_bytes: int) -> bytes:
        raise NotImplementedError

    def write(self, data: bytes) -> int:
        raise NotImplementedError


class PosixIccDriver(IccDriver):
    """Linux 真机实现：``/dev/iccN`` + ``ioctl(0x5c01/0x5c02)``。

    只在真机（Linux）可用；Windows 上 import 本模块不会触发任何设备访问。
    """

    DEV_FMT = "/dev/icc%d"

    def __init__(self, wording: IoctlWording | None = None):
        self.wording = wording or IoctlWording()
        self.fd = None
        self.unit = 0

    def open_unit(self, unit: int) -> None:
        import os
        if not (UNIT_MIN <= int(unit) <= UNIT_MAX):
            raise IccProtocolError(E_BAD_ARG, "unit %r out of 1..6" % (unit,))
        try:
            self.fd = os.open(self.DEV_FMT % int(unit), os.O_RDWR)
        except OSError as err:
            raise IccError.from_errno(err) from None
        self.unit = int(unit)

    def close(self) -> None:
        if self.fd is not None:
            import os
            try:
                os.close(self.fd)
            finally:
                self.fd = None

    def wait(self, op: str, timeout_ms: int) -> int:
        import fcntl
        if self.fd is None:
            raise IccError(E_BAD_ARG, "device not open")
        arg = struct.pack("<i", int(timeout_ms))   # &timeout：驱动按 int 读
        try:
            fcntl.ioctl(self.fd, self.wording.code(op), arg, True)
        except OSError as err:
            return int(getattr(err, "errno", 5) or 5)
        return 0

    def read(self, max_bytes: int) -> bytes:
        import os
        if self.fd is None:
            raise IccError(E_BAD_ARG, "device not open")
        try:
            return os.read(self.fd, int(max_bytes))
        except OSError as err:
            raise IccError.from_errno(err) from None

    def write(self, data: bytes) -> int:
        import os
        if self.fd is None:
            raise IccError(E_BAD_ARG, "device not open")
        try:
            return os.write(self.fd, data)
        except OSError as err:
            raise IccError.from_errno(err) from None


# ---------------------------------------------------------------------------
# 消息对象
# ---------------------------------------------------------------------------
class IccMessage:
    """一条收到的消息。type 可能未知（◆ 驱动剥掉头）。"""

    __slots__ = ("type", "type_known", "payload")

    def __init__(self, payload: bytes, type=None):
        self.payload = bytes(payload)
        self.type_known = type is not None
        self.type = int(type) if type is not None else None

    def __repr__(self) -> str:
        return "IccMessage(type=%s, len=%d)" % (
            "unknown" if not self.type_known else "0x%04x" % self.type, len(self.payload))

    def as_dict(self) -> dict:
        return {"type_known": self.type_known,
                "type": None if self.type is None else "0x%04x" % self.type,
                "len": len(self.payload)}


# ---------------------------------------------------------------------------
# 客户端
# ---------------------------------------------------------------------------
class IccClient:
    """ICC 客户端：open/send/recv/status。参数全部来自 device_config。"""

    def __init__(self, unit: int, wording: IoctlWording | None = None,
                 driver: IccDriver | None = None, name: str = ""):
        self.unit = int(unit)
        self.unit_name = UNIT_NAMES.get(self.unit, "unit%d" % self.unit)
        self.wording = wording or IoctlWording()
        self.driver = driver or PosixIccDriver(self.wording)
        self.name = name or "icc.%s" % self.unit_name
        self.opened = False
        self.stats = {"sent": 0, "send_bytes": 0, "recv": 0, "recv_bytes": 0,
                      "type_unknown": 0, "timeouts": 0, "errors": 0}

    # -- 生命周期 ----------------------------------------------------------
    def open(self) -> "IccClient":
        self.driver.open_unit(self.unit)
        self.opened = True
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

    # -- 收发 --------------------------------------------------------------
    def send(self, msg_type: int, payload: bytes = b"", timeout_ms: int = 200) -> int:
        """发一条：等 TX 窗口 → write(8 B 头 + 载荷)。返回写入字节数。"""
        raw = pack_frame(msg_type, payload)
        rc = self.driver.wait(IoctlOp.WAIT_TX, int(timeout_ms))
        if rc != 0:
            self.stats["timeouts"] += 1
            raise IccTimeout("wait_tx rc=%d" % rc)
        n = self.driver.write(raw)
        self.stats["sent"] += 1
        self.stats["send_bytes"] += max(0, n - ICC_HDR_SIZE)
        return int(n)

    def recv(self, timeout_ms: int = 200) -> IccMessage | None:
        """收一条：等 RX → read。超时返回 None（不是异常，便于轮询）。"""
        rc = self.driver.wait(IoctlOp.WAIT_RX, int(timeout_ms))
        if rc != 0:
            if rc in (errno.EAGAIN, errno.ETIMEDOUT, 11, 110):
                self.stats["timeouts"] += 1
                return None
            raise IccError.from_errno(OSError(rc, "wait_rx"))
        data = self.driver.read(ICC_MAX_FRAME)
        if not data:
            self.stats["timeouts"] += 1
            return None
        # ◆ 头已被驱动剥掉：read 拿到的是纯载荷，这里不再尝试解 8 B 头。
        msg_type = None
        peek = getattr(self.driver, "peek_type", None)
        if callable(peek):
            msg_type = peek()
        if msg_type is None:
            self.stats["type_unknown"] += 1
        self.stats["recv"] += 1
        self.stats["recv_bytes"] += len(data)
        return IccMessage(data, msg_type)

    def status(self) -> dict:
        return {"name": self.name, "unit": self.unit, "unit_name": self.unit_name,
                "opened": self.opened, "stats": dict(self.stats),
                "ioctl": self.wording.describe()}


# ---------------------------------------------------------------------------
# busd endpoint：把 ICC 包成一个总线端点
# ---------------------------------------------------------------------------
OP_OPEN, OP_CLOSE, OP_SEND, OP_RECV, OP_STATUS = 1, 2, 3, 4, 5
OP_HDR = struct.Struct(">BBH")       # 与 prototype/adapter_link.py 的 4 B 请求头一致
OP_HDR_SIZE = OP_HDR.size
CAP_SEND = 1 << 0
CAP_RECV = 1 << 1


def _detail(exc) -> str:
    """异常文本：优先用 ``detail``，避免 "E_PROTO: E_PROTO: …" 双重前缀。"""
    return getattr(exc, "detail", "") or str(exc)


class IccEndpoint:
    """busd 端点：op=3 发、op=4 收。载荷语义见 ``on_msg``。"""

    def __init__(self, client: IccClient):
        self.client = client

    def on_msg(self, msg):
        from bus_core import Err as BusErr
        payload = msg.payload
        if len(payload) < OP_HDR_SIZE:
            return BusErr(E_PROTO, b"short icc op header")
        op, _flags, arg_len = OP_HDR.unpack(payload[:OP_HDR_SIZE])
        args = payload[OP_HDR_SIZE:]
        if arg_len != len(args):
            return BusErr(E_PROTO, b"arg_len mismatch")
        try:
            if op == OP_OPEN:
                if len(args) != 2:
                    return BusErr(E_PROTO, b"open needs u16 unit")
                unit = struct.unpack(">H", args)[0]
                self.client.unit = unit
                self.client.unit_name = UNIT_NAMES.get(unit, "unit%d" % unit)
                self.client.open()
                return struct.pack(">I", 0)
            if op == OP_CLOSE:
                self.client.close()
                return struct.pack(">I", 0)
            if op == OP_SEND:
                if len(args) < 4:
                    return BusErr(E_PROTO, b"send needs u16 type + u32 len")
                msg_type = struct.unpack(">H", args[:2])[0]
                body_len = struct.unpack(">I", args[2:6])[0] if len(args) >= 6 else len(args) - 2
                body = args[6:6 + body_len]
                if len(body) != body_len:
                    return BusErr(E_PROTO, b"body length mismatch")
                n = self.client.send(msg_type, body)
                return struct.pack(">I", n)
            if op == OP_RECV:
                if len(args) != 4:
                    return BusErr(E_PROTO, b"recv needs u32 timeout_ms")
                timeout_ms = struct.unpack(">I", args)[0]
                got = self.client.recv(timeout_ms)
                if got is None:
                    return BusErr(E_TIMEOUT, b"no icc message")
                head = struct.pack(">BHI", 1 if got.type_known else 0,
                                   0 if got.type is None else got.type, len(got.payload))
                return head + got.payload
            if op == OP_STATUS:
                st = self.client.status()
                text = ("unit=%d name=%s opened=%s sent=%d recv=%d unknown=%d"
                        % (st["unit"], st["unit_name"], st["opened"],
                           st["stats"]["sent"], st["stats"]["recv"],
                           st["stats"]["type_unknown"]))
                return text.encode("ascii")
            return BusErr(E_UNSUPPORTED, ("unknown icc op %d" % op).encode())
        except IccError as exc:
            return BusErr(exc.code, _detail(exc).encode("utf-8"))


__all__ = [
    "ICC_HDR", "ICC_HDR_SIZE", "ICC_MAX_PAYLOAD", "ICC_MAX_FRAME", "ICC_UNITS",
    "UNIT_NAMES", "open_arg", "normalize_open_arg", "unit_from_arg",
    "IOCTL_WAIT_RX", "IOCTL_WAIT_TX", "IoctlOp", "IoctlWording", "IOCTL_SEMANTICS",
    "ioctl_nr_semantics", "decode_ioctl", "ERRNO_MAP", "IccError",
    "IccProtocolError", "IccTimeout", "IccHeader", "pack_header", "unpack_header",
    "pack_frame", "decode_frame", "IccDriver", "PosixIccDriver", "IccMessage",
    "IccClient", "IccEndpoint", "OP_OPEN", "OP_CLOSE", "OP_SEND", "OP_RECV",
    "OP_STATUS", "CAP_SEND", "CAP_RECV",
]
