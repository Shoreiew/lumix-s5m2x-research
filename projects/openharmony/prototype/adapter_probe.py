"""adapter_probe.py — 验收专用的第 5 个 endpoint（E1 在运行期 import 并注册）。

它不修改核心，也不被核心 import；只实现一个普通的 ``on_msg``：
  * PING:<x>  -> PONG:<x>
  * COUNT     -> 两个 u64：本 endpoint 收到的消息数、回出的消息数
  * 其它      -> 原样回显（最多 64 B）

注册前 ``bus_core.py`` / ``bus_frame.py`` 的 SHA-256 由 E1 记录，注册后再比对。
"""

from __future__ import annotations

import struct
import threading

from bus_core import EndpointDesc, Reply
from bus_frame import TYPE_CMD

EP_ID = 0x0001_00FF
CAP_ECHO = 1 << 0
CAP_COUNT = 1 << 1


class AdapterProbe:
    def __init__(self):
        self._lock = threading.Lock()
        self.recv = 0
        self.sent = 0

    def on_msg(self, msg):
        payload = msg.payload
        with self._lock:
            self.recv += 1
            self.sent += 1
        if payload.startswith(b"PING:"):
            return Reply(b"PONG:" + payload[5:])
        if payload == b"COUNT":
            with self._lock:
                return Reply(struct.pack(">QQ", self.recv, self.sent))
        return Reply(payload[:64])


def install(bus, ep_id: int = EP_ID) -> AdapterProbe:
    adapter = AdapterProbe()
    desc = EndpointDesc(
        id=ep_id,
        version=(1, 0),
        caps=CAP_ECHO | CAP_COUNT,
        qos_class="realtime",
        mtu=256,
        on_msg=adapter.on_msg,
        name="adapter_probe",
        handler_timeout=0.5,
    )
    bus.register(desc)
    return adapter
