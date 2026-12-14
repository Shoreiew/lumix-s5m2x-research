"""adapter_usb.py — 旧 usbd(gadget) + uha(host) 双栈 -> 一个总线 endpoint。

旧路径（原型用 `LegacyUsbd` / `LegacyUha` 模拟，真机对应 /dev/g_ms 与 /dev/uhadev）::

    usbd:  gadget 侧，g_pvc_mass_storage.ko + 用户态 CBW/CSW，按 512 B 包搬运；
    uha:   host 侧，uhadev.ko + 用户态 URB/描述符解析，按 512 B 包搬运。
    两套 API 不共享模型：一个收 setup，一个收 URB；错误都是异常/负 errno。

总线消息映射（请求头 20 B）::

    byte 0    op      1=TRANSFER 2=ENUM 3=RESET 4=STATUS
    byte 1    target  0=gadget(usbd) 1=host(uha)
    byte 2    ep      端点号（0=控制，1=批量 IN，2=批量 OUT）
    byte 3    flags   保留
    byte 4-19 setup   16 B 控制请求（bmRequestType/bRequest/wValue/wIndex/wLength）
    byte 20.. data    TRANSFER 的净载荷（可 >512 B）

    响应：TRANSFER -> 原始数据；ENUM -> 16 B 描述符摘要；
          RESET -> u32 状态；STATUS -> 4 个 u32 计数。

缓冲：
  * `_packet = bytearray(512)` 复用；TRANSFER 按 512 B 分片循环，模拟旧栈的
    maxpacket 语义（真机由 dwc3/xhci 硬件分片）；
  * 单条总线消息上限 8 KiB，超过回 E_MSG_TOO_LONG，不静默截断。

错误映射：
    UsbTimeout -> E_TIMEOUT(1)       UsbDisconnected -> E_TRANSPORT(2)
    UsbStall   -> E_PROTO(3)         UsbInvalid     -> E_BAD_ARG(21)
"""

from __future__ import annotations

import struct
import threading

from bus_core import EndpointDesc, Err, QOS_BULK
from bus_frame import (
    E_BAD_ARG,
    E_MSG_TOO_LONG,
    E_PROTO,
    E_TIMEOUT,
    E_TRANSPORT,
    E_UNSUPPORTED,
)

EP_ID = 0x0001_0003
CAP_GADGET = 1 << 0
CAP_HOST = 1 << 1
CAP_ENUM = 1 << 2
CAP_RESET = 1 << 3

TARGET_GADGET = 0
TARGET_HOST = 1

OP_TRANSFER = 1
OP_ENUM = 2
OP_RESET = 3
OP_STATUS = 4

HDR = struct.Struct(">BBBB16s")   # 20 B
HDR_SIZE = HDR.size
MAX_DATA = 8 * 1024
PACKET = 512


class UsbError(Exception):
    code = E_TRANSPORT


class UsbStall(UsbError):
    code = E_PROTO


class UsbTimeout(UsbError):
    code = E_TIMEOUT


class UsbDisconnected(UsbError):
    code = E_TRANSPORT


class UsbInvalid(UsbError):
    code = E_BAD_ARG


class _LegacyUsbPort:
    """两套旧用户态协议栈的共同替身，子类只改返回前缀。"""

    prefix = b"?"

    def __init__(self):
        self._lock = threading.Lock()
        self.transfers = 0

    def transfer(self, ep: int, setup: bytes, data: bytes) -> bytes:
        if ep == 0:
            raise UsbStall("control pipe stalled")
        if ep == 9:
            raise UsbTimeout("transfer timeout")
        if data == b"DISC":
            raise UsbDisconnected("device unplugged")
        if ep not in (1, 2):
            raise UsbInvalid("bad ep %d" % ep)
        with self._lock:
            self.transfers += 1
        return self.prefix + bytes(data)

    def enum(self) -> bytes:
        return b"\x12\x01\x00\x02" + self.prefix + b"\x00" * 10

    def reset(self) -> int:
        return 0


class LegacyUsbd(_LegacyUsbPort):
    prefix = b"G:"


class LegacyUha(_LegacyUsbPort):
    prefix = b"H:"


class AdapterUsb:
    def __init__(self, usbd: LegacyUsbd | None = None, uha: LegacyUha | None = None):
        self.ports = {TARGET_GADGET: usbd or LegacyUsbd(),
                      TARGET_HOST: uha or LegacyUha()}
        self._packet = bytearray(PACKET)
        self._lock = threading.Lock()
        self.counters = {"transfers": 0, "enum": 0, "reset": 0,
                         "stalls": 0, "timeouts": 0, "disconnects": 0}

    def _bump(self, key: str):
        with self._lock:
            self.counters[key] += 1

    def _port(self, target: int):
        port = self.ports.get(target)
        if port is None:
            raise UsbInvalid("bad target %d" % target)
        return port

    def _transfer(self, target: int, ep: int, setup: bytes, data: bytes) -> bytes:
        port = self._port(target)
        out = bytearray()
        # 模拟旧栈的 512 B maxpacket：分片、逐片提交、拼接。
        for off in range(0, len(data), PACKET):
            chunk = data[off:off + PACKET]
            if len(chunk) > PACKET:
                raise UsbInvalid("packet too big")
            self._packet[:len(chunk)] = chunk
            out.extend(port.transfer(ep, setup, bytes(self._packet[:len(chunk)])))
        if not data:
            out.extend(port.transfer(ep, setup, b""))
        self._bump("transfers")
        return bytes(out)

    def on_msg(self, msg):
        if len(msg.payload) < HDR_SIZE:
            return Err(E_PROTO, b"short usb header")
        op, target, ep, flags, setup = HDR.unpack(msg.payload[:HDR_SIZE])
        data = msg.payload[HDR_SIZE:]
        try:
            if op == OP_TRANSFER:
                if len(data) > MAX_DATA:
                    return Err(E_MSG_TOO_LONG)
                return self._transfer(target, ep, setup, data)
            if op == OP_ENUM:
                self._bump("enum")
                return self._port(target).enum()
            if op == OP_RESET:
                self._bump("reset")
                return struct.pack(">I", self._port(target).reset())
            if op == OP_STATUS:
                with self._lock:
                    c = self.counters
                    return struct.pack(">IIII", c["transfers"], c["enum"],
                                       c["reset"], c["stalls"])
            return Err(E_UNSUPPORTED, ("unknown usb op %d" % op).encode())
        except UsbStall as exc:
            self._bump("stalls")
            return Err(UsbStall.code, str(exc).encode())
        except UsbTimeout as exc:
            self._bump("timeouts")
            return Err(UsbTimeout.code, str(exc).encode())
        except UsbDisconnected as exc:
            self._bump("disconnects")
            return Err(UsbDisconnected.code, str(exc).encode())
        except UsbInvalid as exc:
            return Err(UsbInvalid.code, str(exc).encode())


def install(bus, usbd: LegacyUsbd | None = None, uha: LegacyUha | None = None,
            ep_id: int = EP_ID) -> AdapterUsb:
    adapter = AdapterUsb(usbd, uha)
    desc = EndpointDesc(
        id=ep_id,
        version=(1, 0),
        caps=CAP_GADGET | CAP_HOST | CAP_ENUM | CAP_RESET,
        qos_class=QOS_BULK,
        mtu=HDR_SIZE + MAX_DATA,
        on_msg=adapter.on_msg,
        name="adapter_usb",
        handler_timeout=1.0,
    )
    bus.register(desc)
    return adapter
