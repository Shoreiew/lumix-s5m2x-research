"""adapter_psm.py — 旧 PSM 控制面 -> 总线 endpoint 的 adapter（独立文件，只调 register）。

旧路径（原型用 `LegacyPsmMailbox` 模拟，真机对应 psm 进程 / IPCU 控制面）::

    legacy: psm_send(unit, box, data[36])  -> 等 ACK -> ack[36]
            固定 36 B 邮箱；unit 0..2，box 0..7；ACK 由对端中断触发。
            错误只有三种：超时、忙、I/O 错；无帧头、无 seq、无版本。

总线消息映射（请求 payload 固定 36 B，与旧邮箱等长，避免二次分片）::

    byte 0   op      1=SEND  2=READ_SHADOW  3=SYNC  4=STATUS
    byte 1   unit    0..2
    byte 2   box     0..7
    byte 3   flags   保留，未知位忽略
    byte 4..35 data  32 B 业务数据（SEND 时与 unit/box 一起组成 36 B 邮箱）

    响应：SEND -> ack[36]；READ_SHADOW -> 36 B 影子；SYNC/STATUS -> 4 B u32。

缓冲：
  * `shadow[unit][box]` 保存最近一次 ACK 的 36 B，READ_SHADOW 可无锁回读；
  * 复用 `_outbox` 36 B，避免每条消息新建 bytes；
  * 旧邮箱自身只有 8 个槽，adapter 不做额外排队，满即由核心 QoS/背压处理。

错误映射：
    PsmTimeout -> E_TIMEOUT(1)     PsmBusy -> E_BACKPRESSURE(14)
    PsmIO      -> E_TRANSPORT(2)   PsmInvalid -> E_PROTO(3)
"""

from __future__ import annotations

import struct
import threading

from bus_core import EndpointDesc, Err, QOS_REALTIME
from bus_frame import (
    E_BACKPRESSURE,
    E_MSG_TOO_LONG,
    E_PROTO,
    E_TIMEOUT,
    E_TRANSPORT,
    E_UNSUPPORTED,
)

EP_ID = 0x0001_0001
CAP_MAILBOX = 1 << 0
CAP_ACK_IRQ = 1 << 1
CAP_SHADOW = 1 << 2

OP_SEND = 1
OP_READ_SHADOW = 2
OP_SYNC = 3
OP_STATUS = 4

MAILBOX_SIZE = 36
UNITS = 3
BOXES = 8


class PsmError(Exception):
    code = E_TRANSPORT


class PsmTimeout(PsmError):
    code = E_TIMEOUT


class PsmBusy(PsmError):
    code = E_BACKPRESSURE


class PsmIO(PsmError):
    code = E_TRANSPORT


class PsmInvalid(PsmError):
    code = E_PROTO


class LegacyPsmMailbox:
    """旧接口的替身：固定 36 B、同步等 ACK、错误是异常而不是错误码。"""

    def __init__(self, ack_delay: float = 0.0001, fail_mode: str = ""):
        self.ack_delay = ack_delay
        self.fail_mode = fail_mode
        self.shadow = [[bytearray(MAILBOX_SIZE) for _ in range(BOXES)]
                       for _ in range(UNITS)]
        self.sent = 0
        self.timeouts = 0
        self.busy = 0
        self.sync_word = 0
        self._lock = threading.Lock()

    def _check(self, unit: int, box: int):
        if not (0 <= unit < UNITS and 0 <= box < BOXES):
            raise PsmInvalid("unit/box out of range: %d/%d" % (unit, box))

    def send(self, unit: int, box: int, data: bytes, timeout: float = 0.05) -> bytes:
        self._check(unit, box)
        if len(data) != MAILBOX_SIZE:
            raise PsmInvalid("mailbox payload must be 36 B, got %d" % len(data))
        with self._lock:
            self.sent += 1
            if self.fail_mode == "timeout":
                self.timeouts += 1
                raise PsmTimeout("no ACK from unit %d box %d" % (unit, box))
            if self.fail_mode == "busy":
                self.busy += 1
                raise PsmBusy("mailbox busy")
            if self.fail_mode == "io":
                raise PsmIO("mailbox I/O error")
            # 模拟对端处理 + ACK：ACK 的最后一个字节写状态 0xA5。
            ack = bytearray(data)
            ack[35] = 0xA5
            self.shadow[unit][box][:] = ack
            return bytes(ack)

    def read_shadow(self, unit: int, box: int) -> bytes:
        self._check(unit, box)
        with self._lock:
            return bytes(self.shadow[unit][box])

    def sync(self) -> int:
        with self._lock:
            self.sync_word = 0xBEEFCAFE
            return self.sync_word

    def status(self) -> int:
        with self._lock:
            return (self.sent & 0xFFFF) | ((self.timeouts & 0xFF) << 16) | ((self.busy & 0xFF) << 24)


class AdapterPsm:
    def __init__(self, legacy: LegacyPsmMailbox | None = None):
        self.legacy = legacy or LegacyPsmMailbox()
        self._outbox = bytearray(MAILBOX_SIZE)
        self._lock = threading.Lock()
        self.counters = {
            "mailbox_sent": 0,
            "acks": 0,
            "timeouts": 0,
            "busy": 0,
            "io_errors": 0,
            "bad_requests": 0,
        }

    def _pack_status(self, value: int) -> bytes:
        return struct.pack(">I", value & 0xFFFFFFFF)

    def on_msg(self, msg):
        payload = msg.payload
        if len(payload) != MAILBOX_SIZE:
            with self._lock:
                self.counters["bad_requests"] += 1
            # 旧邮箱是定长 36 B；短了是协议错，长了是总线层应拦下的 mtu 错。
            return Err(E_MSG_TOO_LONG if len(payload) > MAILBOX_SIZE else E_PROTO)
        op = payload[0]
        unit, box = payload[1], payload[2]
        if op == OP_SEND:
            with self._lock:
                self._outbox[:] = payload
                self.counters["mailbox_sent"] += 1
            try:
                ack = self.legacy.send(unit, box, bytes(self._outbox))
            except PsmTimeout:
                with self._lock:
                    self.counters["timeouts"] += 1
                return Err(E_TIMEOUT, b"psm mailbox ack timeout")
            except PsmBusy:
                with self._lock:
                    self.counters["busy"] += 1
                return Err(E_BACKPRESSURE, b"psm mailbox busy")
            except PsmIO:
                with self._lock:
                    self.counters["io_errors"] += 1
                return Err(E_TRANSPORT, b"psm mailio error")
            except PsmInvalid:
                with self._lock:
                    self.counters["bad_requests"] += 1
                return Err(E_PROTO)
            with self._lock:
                self.counters["acks"] += 1
            return ack
        if op == OP_READ_SHADOW:
            try:
                return self.legacy.read_shadow(unit, box)
            except PsmInvalid:
                return Err(E_PROTO)
        if op == OP_SYNC:
            return self._pack_status(self.legacy.sync())
        if op == OP_STATUS:
            return self._pack_status(self.legacy.status())
        return Err(E_UNSUPPORTED, ("unknown psm op %d" % op).encode())


def install(bus, legacy: LegacyPsmMailbox | None = None, ep_id: int = EP_ID) -> AdapterPsm:
    adapter = AdapterPsm(legacy)
    desc = EndpointDesc(
        id=ep_id,
        version=(1, 0),
        caps=CAP_MAILBOX | CAP_ACK_IRQ | CAP_SHADOW,
        qos_class=QOS_REALTIME,
        mtu=MAILBOX_SIZE,
        on_msg=adapter.on_msg,
        name="adapter_psm",
        handler_timeout=0.5,
    )
    bus.register(desc)
    return adapter
