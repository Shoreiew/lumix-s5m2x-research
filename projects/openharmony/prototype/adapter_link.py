"""adapter_link.py — 旧 link(Wi-Fi QCA9377) + bt(QCA) -> 一个总线 endpoint。

旧路径（原型用 `LegacyLink` 模拟，真机对应 link 进程 + wlan.ko + bt/btapp）::

    link:  ifup/ifdown/scan/connect，直接 insmod QCA wlan.ko，返回 IP 字符串；
    bt:    bt_pair(addr)，QCA 用户态栈。
    两套脚本/进程各自维护状态，没有统一生命周期，也没有统一错误码。

总线消息映射（请求头 4 B）::

    byte 0   op      1=WIFI_UP 2=WIFI_DOWN 3=SCAN 4=CONNECT 5=BT_PAIR 6=STATUS
    byte 1   flags   保留
    byte 2-3 arg_len u16
    byte 4.. args     UTF-8，按 op 解释（SSID\\0key / addr）

    响应：WIFI_UP/CONNECT -> IP 字符串；SCAN -> u16 count + (rssi i8, sec u8,
          len u8, ssid)*；BT_PAIR -> 4 B status；STATUS -> 8 B。

缓冲：
  * 扫描结果缓存 500 ms（`_scan_ttl`），重复 SCAN 直接回缓存，计数 cache_hits；
  * 旧 link 是单实例状态机，adapter 用一把锁串行化 up/down/connect；
  * 不做无限重试：旧脚本的“10 次轮询”由 adapter 显式折算成一次调用，
    失败即把 LinkBusy 映射成 E_BACKPRESSURE，让总线决定是否重排。

错误映射：LinkBusy->E_BACKPRESSURE(14)  LinkNoDev->E_TRANSPORT(2)
          LinkAuth->E_PERMISSION(6)      LinkInvalid->E_BAD_ARG(21)
"""

from __future__ import annotations

import struct
import threading
import time

from bus_core import EndpointDesc, Err, QOS_REALTIME
from bus_frame import (
    E_BACKPRESSURE,
    E_BAD_ARG,
    E_PERMISSION,
    E_PROTO,
    E_TRANSPORT,
    E_UNSUPPORTED,
)

EP_ID = 0x0001_0004
CAP_WIFI = 1 << 0
CAP_BT = 1 << 1
CAP_SCAN = 1 << 2
CAP_STATUS = 1 << 3

OP_WIFI_UP = 1
OP_WIFI_DOWN = 2
OP_SCAN = 3
OP_CONNECT = 4
OP_BT_PAIR = 5
OP_STATUS = 6

HDR = struct.Struct(">BBH")   # 4 B
HDR_SIZE = HDR.size


class LinkError(Exception):
    code = E_TRANSPORT


class LinkBusy(LinkError):
    code = E_BACKPRESSURE


class LinkNoDev(LinkError):
    code = E_TRANSPORT


class LinkAuth(LinkError):
    code = E_PERMISSION


class LinkInvalid(LinkError):
    code = E_BAD_ARG


class LegacyLink:
    """旧 link/bt 的替身：状态机 + 同步调用 + 异常。"""

    def __init__(self):
        self.wifi_up = False
        self.bt_on = False
        self.ip = ""
        self.scan_count = 0
        self._lock = threading.Lock()

    def _split(self, args: bytes):
        parts = args.split(b"\x00")
        if not parts or not parts[0]:
            raise LinkInvalid("empty ssid/addr")
        return [p.decode("utf-8", "replace") for p in parts]

    def ifup(self, args: bytes) -> str:
        ssid, _, key = args.partition(b"\x00")
        if not ssid:
            raise LinkInvalid("empty ssid")
        if len(key) < 8:
            raise LinkAuth("bad key length")
        with self._lock:
            if self.wifi_up:
                raise LinkBusy("wifi already up")
            self.wifi_up = True
            self.ip = "10.1.2.3"
            return self.ip

    def ifdown(self) -> int:
        with self._lock:
            if not self.wifi_up:
                raise LinkBusy("wifi already down")
            self.wifi_up = False
            self.ip = ""
            return 0

    def scan(self):
        with self._lock:
            if not self.wifi_up:
                raise LinkNoDev("wifi down")
            self.scan_count += 1
            return [("LUMIX-AP", -42, 3), ("lab-5g", -61, 2), ("guest", -77, 0)]

    def connect(self, args: bytes) -> str:
        ssid, _, key = args.partition(b"\x00")
        if not ssid:
            raise LinkInvalid("empty ssid")
        if len(key) < 8:
            raise LinkAuth("bad key length")
        with self._lock:
            if not self.wifi_up:
                raise LinkNoDev("wifi down")
            return self.ip

    def bt_pair(self, addr: bytes) -> int:
        if len(addr) < 6:
            raise LinkInvalid("bad bt addr")
        with self._lock:
            self.bt_on = True
            return 0

    def status(self) -> int:
        with self._lock:
            return (1 if self.wifi_up else 0) | ((1 if self.bt_on else 0) << 1)


class AdapterLink:
    def __init__(self, legacy: LegacyLink | None = None, scan_ttl: float = 0.5):
        self.legacy = legacy or LegacyLink()
        self.scan_ttl = scan_ttl
        self._scan_cache = None
        self._scan_ts = 0.0
        self._lock = threading.Lock()
        self.counters = {"wifi_up": 0, "wifi_down": 0, "scans": 0,
                         "connects": 0, "bt_pairs": 0, "cache_hits": 0, "errors": 0}

    def _bump(self, key: str):
        with self._lock:
            self.counters[key] += 1

    def _scan(self) -> bytes:
        now = time.monotonic()
        with self._lock:
            if self._scan_cache is not None and now - self._scan_ts <= self.scan_ttl:
                self.counters["cache_hits"] += 1
                return self._scan_cache
        rows = self.legacy.scan()
        out = bytearray(struct.pack(">H", len(rows)))
        for ssid, rssi, sec in rows:
            raw = ssid.encode("utf-8")
            out.extend(struct.pack(">bBB", rssi, sec, len(raw)))
            out.extend(raw)
        data = bytes(out)
        with self._lock:
            self._scan_cache = data
            self._scan_ts = time.monotonic()
            self.counters["scans"] += 1
        return data

    def on_msg(self, msg):
        if len(msg.payload) < HDR_SIZE:
            return Err(E_PROTO, b"short link header")
        op, flags, arg_len = HDR.unpack(msg.payload[:HDR_SIZE])
        args = msg.payload[HDR_SIZE:]
        if arg_len != len(args):
            return Err(E_PROTO, b"arg_len mismatch")
        try:
            if op == OP_WIFI_UP:
                self._bump("wifi_up")
                return self.legacy.ifup(args).encode("ascii")
            if op == OP_WIFI_DOWN:
                self._bump("wifi_down")
                return struct.pack(">I", self.legacy.ifdown())
            if op == OP_SCAN:
                return self._scan()
            if op == OP_CONNECT:
                self._bump("connects")
                return self.legacy.connect(args).encode("ascii")
            if op == OP_BT_PAIR:
                self._bump("bt_pairs")
                return struct.pack(">I", self.legacy.bt_pair(args))
            if op == OP_STATUS:
                st = self.legacy.status()
                with self._lock:
                    hits = self.counters["cache_hits"]
                return struct.pack(">II", st, hits)
            return Err(E_UNSUPPORTED, ("unknown link op %d" % op).encode())
        except LinkBusy as exc:
            self._bump("errors")
            return Err(LinkBusy.code, str(exc).encode())
        except LinkNoDev as exc:
            self._bump("errors")
            return Err(LinkNoDev.code, str(exc).encode())
        except LinkAuth as exc:
            self._bump("errors")
            return Err(LinkAuth.code, str(exc).encode())
        except LinkInvalid as exc:
            self._bump("errors")
            return Err(LinkInvalid.code, str(exc).encode())


def install(bus, legacy: LegacyLink | None = None, ep_id: int = EP_ID) -> AdapterLink:
    adapter = AdapterLink(legacy)
    desc = EndpointDesc(
        id=ep_id,
        version=(1, 0),
        caps=CAP_WIFI | CAP_BT | CAP_SCAN | CAP_STATUS,
        qos_class=QOS_REALTIME,
        mtu=512,
        on_msg=adapter.on_msg,
        name="adapter_link",
        handler_timeout=1.0,
    )
    bus.register(desc)
    return adapter
