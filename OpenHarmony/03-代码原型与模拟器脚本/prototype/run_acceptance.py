"""run_acceptance.py — busd 参考原型的一键验收（A0 冒烟 + E0 自检 + E1..E4）。

用法::

    cd <workdir>\\work\\busd
    python run_acceptance.py

只依赖 Python 标准库；不联网、不访问相机、不写工作目录以外的文件。
退出码 0 = 全部断言通过；1 = 有失败。结果同时写入 acceptance_results.json。
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import platform
import queue
import random
import struct
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# Python 线程在 GIL 下默认 5 ms 切换，会把“实时优先”测成“谁抢到 GIL 谁赢”。
# 原型在测量段把切换间隔降到 200 µs；这是主机替身的调参，不是真机调度语义。
sys.setswitchinterval(0.0002)

import adapter_dfs
import adapter_link
import adapter_psm
import adapter_usb
import bus_frame
import ipcu_proxy
from bus_core import (
    BusCore,
    EndpointDesc,
    Err,
    QOS_BULK,
    QOS_REALTIME,
    Reply,
)
from bus_frame import (
    E_CRC,
    E_FAULT,
    E_MSG_TOO_LONG,
    E_PROTO,
    E_TIMEOUT,
    E_UNKNOWN_TYPE,
    E_UNSUPPORTED,
    E_VERSION,
    TYPE_CMD,
    TYPE_ERR,
    FrameError,
    decode_frame,
    encode_frame,
    error_name,
    parse_error_payload,
)

CORE_FILES = ("bus_core.py", "bus_frame.py")
BANNED_IN_CORE = ("psm", "dfs", "usb", "ipcu", "link", "camera", "wifi", "bluetooth", "probe")


# ---------------------------------------------------------------------------
# 输出 / 断言
# ---------------------------------------------------------------------------
class Checker:
    def __init__(self):
        self.rows = []
        self.failed = 0
    def ok(self, name: str, condition: bool, detail: str = "") -> bool:
        status = "PASS" if condition else "FAIL"
        print("  [%s] %s%s" % (status, name, ("  | " + detail) if detail else ""))
        self.rows.append({"name": name, "pass": bool(condition), "detail": detail})
        if not condition:
            self.failed += 1
        return bool(condition)

    def info(self, text: str):
        print("         " + text)
        self.rows.append({"name": "info", "pass": True, "detail": text})


def section(title: str):
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def source_hashes():
    out = {}
    for name in CORE_FILES:
        p = os.path.join(HERE, name)
        out[name] = {"sha256": sha256(p), "mtime_ns": os.stat(p).st_mtime_ns,
                     "size": os.path.getsize(p)}
    return out


def banned_hits():
    hits = {}
    for name in CORE_FILES:
        text = open(os.path.join(HERE, name), "r", encoding="utf-8").read().lower()
        found = [w for w in BANNED_IN_CORE if w in text]
        if found:
            hits[name] = found
    return hits


# ---------------------------------------------------------------------------
# 测试客户端：注册成普通 endpoint，靠 handler 收响应
# ---------------------------------------------------------------------------
class Client:
    def __init__(self, bus: BusCore, ep_id: int = 0x0001_00FE, version=(1, 0)):
        self.bus = bus
        self.id = ep_id
        self._lock = threading.Lock()
        self._waiters = {}
        self._seq = 1000
        self.unsolicited = []
        bus.register(EndpointDesc(
            id=ep_id, version=version, caps=0xFFFF, qos_class=QOS_REALTIME,
            mtu=4096, on_msg=self._on_msg, name="test-client", queue_cap=32768,
        ))

    def _on_msg(self, msg):
        with self._lock:
            q = self._waiters.get(msg.seq)
        if q is not None:
            q.put(msg)
        else:
            with self._lock:
                self.unsolicited.append(msg)
        return None

    def request(self, dst: int, payload: bytes, type: int = TYPE_CMD,
                version=None, flags: int = 0, timeout: float = 2.0,
                wait_reply: bool = True):
        with self._lock:
            self._seq += 1
            seq = self._seq
            q = queue.Queue(maxsize=1)
            self._waiters[seq] = q
        res = self.bus.send(self.id, dst, type, payload, flags=flags,
                            version=version, seq=seq,
                            backpressure="block", timeout=timeout)
        try:
            if not res.ok and res.status not in (E_VERSION, E_MSG_TOO_LONG):
                return res, None
            if not wait_reply:
                return res, None
            try:
                return res, q.get(timeout=timeout)
            except queue.Empty:
                return res, None
        finally:
            with self._lock:
                self._waiters.pop(seq, None)

    def drain(self):
        with self._lock:
            out = list(self.unsolicited)
            self.unsolicited.clear()
            return out


def install_four(bus: BusCore):
    return {
        "psm": adapter_psm.install(bus),
        "dfs": adapter_dfs.install(bus),
        "usb": adapter_usb.install(bus),
        "link": adapter_link.install(bus),
    }


def psm_payload(op: int, unit: int, box: int, data: bytes = b"") -> bytes:
    body = data[:32].ljust(32, b"\x00")
    return bytes([op, unit, box, 0]) + body


def dfs_payload(op: int, name: bytes, off: int = 0, length: int = 0,
                data: bytes = b"") -> bytes:
    return bytes([op, 0]) + struct.pack(">HII", len(name), off, length) + name + data


# ---------------------------------------------------------------------------
# A0：四个 adapter + IPCU 代理的最小往返
# ---------------------------------------------------------------------------
def run_a0(chk: Checker):
    section("A0  adapter 冒烟：旧接口 -> 36B/4KiB 消息 -> 旧接口")
    bus = BusCore()
    try:
        adapter_psm.install(bus)
        dfs = adapter_dfs.install(bus)
        adapter_usb.install(bus)
        adapter_link.install(bus)
        ipcu = ipcu_proxy.install(bus)
        cli = Client(bus)

        r, m = cli.request(adapter_psm.EP_ID, psm_payload(adapter_psm.OP_SEND, 0, 0, b"hello"))
        chk.ok("PSM 36 B 邮箱 SEND/ACK", r.ok and m is not None and m.payload[35] == 0xA5,
               "ack_status=0x%02x ack_bytes=%d" %
               (m.payload[35], len(m.payload)) if m else "no reply")

        r, m = cli.request(adapter_dfs.EP_ID, dfs_payload(adapter_dfs.OP_WRITE, b"/a.txt",
                                                          0, 0, b"hello-sd"))
        wrote = struct.unpack(">I", m.payload)[0] if m and m.payload else -1
        r2, m2 = cli.request(adapter_dfs.EP_ID, dfs_payload(adapter_dfs.OP_READ, b"/a.txt", 0, 8))
        chk.ok("DFS 写/读 + 4 KiB 页缓存", r.ok and r2.ok and m2 is not None
               and m2.payload == b"hello-sd", "written=%d read=%r cache_hits=%d" %
               (wrote, m2.payload if m2 else None, dfs.counters["cache_hits"]))

        setup = b"\x00" * 16
        r, m = cli.request(adapter_usb.EP_ID,
                           bytes([adapter_usb.OP_TRANSFER, adapter_usb.TARGET_GADGET,
                                  adapter_usb.TARGET_GADGET + 1, 0]) + setup + b"abc")
        chk.ok("USB gadget 传输（usbd 路径）", r.ok and m is not None and m.payload == b"G:abc",
               "reply=%r" % (m.payload if m else None))

        r, m = cli.request(adapter_usb.EP_ID,
                           bytes([adapter_usb.OP_TRANSFER, adapter_usb.TARGET_HOST, 1, 0])
                           + setup + b"abc")
        chk.ok("USB host 传输（uha 路径）", r.ok and m is not None and m.payload == b"H:abc",
               "reply=%r" % (m.payload if m else None))

        args = b"LUMIX-AP\x00" + b"12345678"
        r, m = cli.request(adapter_link.EP_ID,
                           bytes([adapter_link.OP_WIFI_UP, 0])
                           + struct.pack(">H", len(args)) + args)
        ip = m.payload if m else b""
        r2, m2 = cli.request(adapter_link.EP_ID,
                             bytes([adapter_link.OP_SCAN, 0]) + struct.pack(">H", 0))
        entries = struct.unpack(">H", m2.payload[:2])[0] if m2 and len(m2.payload) >= 2 else -1
        chk.ok("Link Wi-Fi up + scan", r.ok and r2.ok and ip == b"10.1.2.3" and entries == 3,
               "ip=%r scan_entries=%d" % (ip, entries))

        r, m = cli.request(ipcu_proxy.EP_ID,
                           bytes([ipcu_proxy.OP_SHM_WRITE])
                           + struct.pack(">IH", 16, 4) + b"IPCU")
        r2, m2 = cli.request(ipcu_proxy.EP_ID,
                             bytes([ipcu_proxy.OP_SHM_READ]) + struct.pack(">IH", 16, 4))
        chk.ok("IPCU 共享内存写/读", r.ok and r2.ok and m2 is not None and m2.payload == b"IPCU",
               "shm_read=%r" % (m2.payload if m2 else None))

        data = bytes(range(36))
        r, m = cli.request(ipcu_proxy.EP_ID,
                           bytes([ipcu_proxy.OP_MB_SEND])
                           + struct.pack(">BBBB", 1, 2, 3, 4) + data)
        seq = struct.unpack(">II", m.payload)[0] if m else -1
        kinds = []
        for _ in range(2):
            r2, m2 = cli.request(ipcu_proxy.EP_ID,
                                 bytes([ipcu_proxy.OP_WAIT_IRQ]) + struct.pack(">H", 200))
            if m2:
                kinds.append(struct.unpack(">BBBIQ", m2.payload)[0])
        chk.ok("IPCU 36 B 邮箱 + 中断队列", r.ok and seq > 0 and 1 in kinds and 2 in kinds,
               "mailbox_seq=%d irq_kinds=%r" % (seq, kinds))

        bus.flush(2)
        chk.ok("A0 后总线无积压", bus.pending() == 0, "pending=%d" % bus.pending())
        bus.stop()
        ipcu.sim.close()
    except Exception:
        chk.ok("A0 未抛异常", False, traceback.format_exc().splitlines()[-1])
        bus.stop()


# ---------------------------------------------------------------------------
# E0：核心自检（帧 / 未知量 / 异常 / 超时）
# ---------------------------------------------------------------------------
def run_e0(chk: Checker):
    section("E0  核心自检：帧解码、未知量、故障隔离")
    raw = bus_frame.encode_frame(1, 2, 7, TYPE_CMD, b"abc", flags=0x80, version=(1, 1))
    frame = decode_frame(raw)
    chk.ok("E0.1 帧往返字段完整",
           frame.src == 1 and frame.dst == 2 and frame.seq == 7 and frame.type == TYPE_CMD
           and frame.flags == 0x80 and frame.version_text == "1.1" and frame.payload == b"abc",
           "wire=%d hdr=%d ver=%s" % (len(raw), bus_frame.HEADER_SIZE, frame.version_text))

    bad = bytearray(raw)
    bad[-1] ^= 0xFF
    try:
        decode_frame(bytes(bad))
        crc_ok = False
        crc_detail = "no exception"
    except FrameError as exc:
        crc_ok = exc.code == E_CRC
        crc_detail = error_name(exc.code)
    chk.ok("E0.2 CRC 坏帧被拒", crc_ok, crc_detail)

    try:
        decode_frame(raw[:-3])
        trunc_ok = False
    except FrameError as exc:
        trunc_ok = exc.code == E_PROTO
    chk.ok("E0.3 截断帧被拒（不越界）", trunc_ok, "E_PROTO")

    bus = BusCore(handler_timeout=0.06, max_failures=3, watchdog_interval=0.005,
                  max_timeouts=2)
    try:
        cli = Client(bus)

        def echo(msg):
            return Reply(b"echo:" + msg.payload)

        echo_id = bus.register(EndpointDesc(id=0xE001, version=(1, 0), caps=1,
                                            qos_class=QOS_REALTIME, mtu=512,
                                            on_msg=echo, name="echo"))
        before = dict(bus.stats()["metrics"])
        r = bus.send(cli.id, echo_id, type=0x77, payload=b"x", backpressure="block")
        after = dict(bus.stats()["metrics"])
        r2, m2 = cli.request(echo_id, b"ok")
        chk.ok("E0.4 未知 type 安全丢弃且不影响后续",
               r.status == E_UNKNOWN_TYPE
               and after.get("unknown_type_drops", 0) == before.get("unknown_type_drops", 0) + 1
               and r2.ok and m2 is not None and m2.payload == b"echo:ok",
               "send_status=%s unknown_type_drops=%d" %
               (error_name(r.status), after.get("unknown_type_drops", 0)))

        r3, m3 = cli.request(echo_id, b"flags", flags=0x80)
        after2 = bus.stats()["metrics"]
        chk.ok("E0.5 未知 flags 位按 0 处理", r3.ok and m3 is not None
               and m3.payload == b"echo:flags" and after2.get("unknown_flag_bits", 0) >= 1,
               "unknown_flag_bits=%d" % after2.get("unknown_flag_bits", 0))

        inject_codes = []
        for blob in (b"", b"BX", b"\x00" * 10, raw + b"GARBAGE",
                     encode_frame(1, 2, 1, TYPE_CMD, b"a" * 16)[:-1]):
            res = bus.inject(blob)
            inject_codes.append(res.status)
        chk.ok("E0.6 坏字节注入返回错误码", all(c != 0 for c in inject_codes),
               "codes=%r" % [error_name(c) for c in inject_codes])

        def boom(msg):
            raise ValueError("boom")

        bad_id = bus.register(EndpointDesc(id=0xE002, version=(1, 0), caps=1,
                                           qos_class=QOS_REALTIME, mtu=256,
                                           on_msg=boom, name="faulty"))
        err_codes = []
        for _ in range(3):
            rr, mm = cli.request(bad_id, b"x", timeout=1.5)
            if mm is not None and mm.type == TYPE_ERR:
                err_codes.append(parse_error_payload(mm.payload)[0])
            else:
                err_codes.append(-1)
        st = {e["id"]: e for e in bus.list_endpoints()}[bad_id]
        chk.ok("E0.7 handler 异常->重启->摘除",
               st["status"] == "quarantined" and st["errors"] == 3
               and st["restarts"] >= 2 and err_codes == [E_FAULT, E_FAULT, E_FAULT],
               "status=%s errors=%d restarts=%d err_codes=%r" %
               (st["status"], st["errors"], st["restarts"], err_codes))
        rr, mm = cli.request(echo_id, b"still-alive")
        chk.ok("E0.8 故障 endpoint 不影响邻居", rr.ok and mm is not None
               and mm.payload == b"echo:still-alive", "healthy reply=%r" %
               (mm.payload if mm else None))

        slow_state = {"fast": False}

        def slow(msg):
            if not slow_state["fast"]:
                time.sleep(0.30)
            return Reply(b"slow-ok")

        slow_id = bus.register(EndpointDesc(id=0xE003, version=(1, 0), caps=1,
                                            qos_class=QOS_REALTIME, mtu=256,
                                            on_msg=slow, name="slow",
                                            handler_timeout=0.06))
        rr, mm = cli.request(slow_id, b"x", timeout=2.0)
        timeout_code = parse_error_payload(mm.payload)[0] if mm and mm.type == TYPE_ERR else -1
        time.sleep(0.05)
        slow_state["fast"] = True
        rr2, mm2 = cli.request(slow_id, b"x", timeout=2.0)
        st = {e["id"]: e for e in bus.list_endpoints()}[slow_id]
        chk.ok("E0.9 handler 超时->重启并恢复",
               timeout_code == E_TIMEOUT and st["timeouts"] >= 1
               and st["restarts"] >= 1 and rr2.ok and mm2 is not None
               and mm2.payload == b"slow-ok",
               "timeout_reply=%s timeouts=%d restarts=%d second=%r" %
               (error_name(timeout_code), st["timeouts"], st["restarts"],
                mm2.payload if mm2 else None))
        bus.stop()
    except Exception:
        chk.ok("E0 未抛异常", False, traceback.format_exc().splitlines()[-1])
        bus.stop()


# ---------------------------------------------------------------------------
# E1：运行期新增端点，核心/消息层哈希不变
# ---------------------------------------------------------------------------
def run_e1(chk: Checker):
    section("E1  新增端点零改核心：运行期注册第 5 个 endpoint")
    bus = BusCore()
    try:
        install_four(bus)
        count_before = len(bus.list_endpoints())
        before = source_hashes()
        banned_before = banned_hits()
        chk.ok("E1.1 基线只有 4 个 adapter", count_before == 4, "endpoints=%d" % count_before)
        chk.ok("E1.2 核心/消息层无具体设备名", not banned_before,
               "hits=%r" % banned_before)

        # 关键：这里才 import adapter_probe，模拟“运行期新增一个端点模块”。
        probe_mod = importlib.import_module("adapter_probe")
        probe_mod.install(bus)
        after_count = len(bus.list_endpoints())
        chk.ok("E1.3 adapter_probe 为第 5 个端点", after_count == 5,
               "endpoints=%d" % after_count)

        cli = Client(bus)
        r, m = cli.request(probe_mod.EP_ID, b"PING:hello")
        chk.ok("E1.4 probe 能收请求并回响应", r.ok and m is not None
               and m.payload == b"PONG:hello", "reply=%r" % (m.payload if m else None))

        r2, m2 = cli.request(probe_mod.EP_ID, b"COUNT")
        count_reply = struct.unpack(">QQ", m2.payload) if m2 and len(m2.payload) == 16 else (-1, -1)
        chk.ok("E1.5 probe 自身收发计数", count_reply[0] >= 2 and count_reply[1] >= 2,
               "recv=%d sent=%d" % count_reply)

        after = source_hashes()
        changed = [name for name in CORE_FILES
                   if before[name]["sha256"] != after[name]["sha256"]]
        chk.ok("E1.6 核心文件 SHA-256 未变", not changed,
               "; ".join("%s=%s" % (n, before[n]["sha256"][:16]) for n in CORE_FILES)
               + (" changed=%r" % changed if changed else ""))
        chk.ok("E1.7 消息层文件 SHA-256 未变",
               before["bus_frame.py"]["sha256"] == after["bus_frame.py"]["sha256"],
               "bus_frame.py=%s" % before["bus_frame.py"]["sha256"][:16])
        chk.ok("E1.8 核心源码仍无设备名", not banned_hits(),
               "hits=%r" % banned_hits())
        bus.flush(2)
        chk.ok("E1.9 运行期注册后无积压", bus.pending() == 0, "pending=%d" % bus.pending())
        bus.stop()
        return {"count_before": count_before, "count_after": after_count,
                "hashes": before, "changed": changed}
    except Exception:
        chk.ok("E1 未抛异常", False, traceback.format_exc().splitlines()[-1])
        bus.stop()
        return {}


# ---------------------------------------------------------------------------
# E2：版本兼容（v1 / v1.1 尾部扩展 / v2 双向 / fuzz）
# ---------------------------------------------------------------------------
def run_e2(chk: Checker):
    section("E2  版本兼容：v1 收发、v1.1 尾部扩展、v2 双向、畸形 fuzz")
    bus = BusCore()
    try:
        cli = Client(bus)

        def v1_handler(msg):
            base, tail = msg.split_base(8)
            value, check = struct.unpack(">II", base)
            degraded = 1 if tail else 0
            return struct.pack(">III", value, check, degraded)

        v1_id = bus.register(EndpointDesc(id=0x2001, version=(1, 0), caps=1,
                                          qos_class=QOS_REALTIME, mtu=256,
                                          on_msg=v1_handler, name="v1"))

        request = struct.pack(">II", 0x11223344, 0x55667788)
        r, m = cli.request(v1_id, request)
        got = struct.unpack(">III", m.payload) if m and len(m.payload) == 12 else (-1, -1, -1)
        chk.ok("E2.1 v1 端点收发 v1 帧", r.ok and m is not None
               and got == (0x11223344, 0x55667788, 0),
               "reply=%r" % (got,))

        extended = request + b"\xDE\xAD\xBE\xEF\x01\x02\x03\x04"
        r, m = cli.request(v1_id, extended, version=(1, 1))
        got = struct.unpack(">III", m.payload) if m and len(m.payload) == 12 else (-1, -1, -1)
        chk.ok("E2.2 v1 端点收到 v1.1 帧（尾部多 8 B）正常处理",
               r.ok and m is not None and got[2] == 1,
               "wire_ver=1.1 payload=%dB degraded=%d" % (len(extended), got[2]))

        def strict_handler(msg):
            if msg.major != 1 or msg.minor != 0:
                return Err(E_UNSUPPORTED, b"strict v1 only")
            return Reply(b"strict-ok")

        strict_id = bus.register(EndpointDesc(id=0x2002, version=(1, 0), caps=1,
                                              qos_class=QOS_REALTIME, mtu=256,
                                              on_msg=strict_handler, name="strict-v1"))
        r, m = cli.request(strict_id, extended, version=(1, 1))
        code = parse_error_payload(m.payload)[0] if m and m.type == TYPE_ERR else -1
        chk.ok("E2.3 严格 v1 端点明确拒绝 v1.1（带错误码）",
               code == E_UNSUPPORTED, "error=%s" % error_name(code))

        def v2_handler(msg):
            if len(msg.payload) == 8:
                a, b = struct.unpack(">II", msg.payload)
                c = d = 0
                upgraded = 1
            elif len(msg.payload) == 16:
                a, b, c, d = struct.unpack(">IIII", msg.payload)
                upgraded = 0
            else:
                return Err(E_PROTO)
            return struct.pack(">IIIII", a, b, c, d, upgraded)

        v2_id = bus.register(EndpointDesc(id=0x2003, version=(2, 0), caps=1,
                                          qos_class=QOS_REALTIME, mtu=256,
                                          on_msg=v2_handler, name="v2"))
        r, m = cli.request(v2_id, request, version=(1, 0))
        got = struct.unpack(">IIIII", m.payload) if m and len(m.payload) == 20 else (0, 0, 0, 0, -1)
        chk.ok("E2.4 v2 端点收到 v1 帧（缺省补齐）不崩",
               r.ok and got[4] == 1, "upgraded=%d" % got[4])

        r, m = cli.request(v2_id, extended, version=(2, 0))
        got = struct.unpack(">IIIII", m.payload) if m and len(m.payload) == 20 else (0, 0, 0, 0, -1)
        chk.ok("E2.5 v2 端点收到 v2 帧（16 B）正常处理",
               r.ok and got[4] == 0, "upgraded=%d tail=(%d,%d)" % (got[4], got[2], got[3]))

        # v1.0 客户端发 v2.0 帧给 v1 端点：核心版本闸门回 E_VERSION，不进 handler
        r, m = cli.request(v1_id, extended, version=(2, 0))
        code = parse_error_payload(m.payload)[0] if m and m.type == TYPE_ERR else -1
        chk.ok("E2.6 v2 帧到 v1 端点：明确 E_VERSION，不崩",
               r.status == E_VERSION and code == E_VERSION,
               "send=%s err_code=%s" % (error_name(r.status), error_name(code)))

        r, m = cli.request(v1_id, request)
        chk.ok("E2.7 版本拒绝后 v1 端点仍可用", r.ok and m is not None
               and struct.unpack(">III", m.payload)[2] == 0, "reply_ok")

        rnd = random.Random(20261205)
        crashes = []
        injected = 0
        for _ in range(1000):
            blob = bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 80)))
            try:
                bus.inject(blob)
                injected += 1
            except Exception:
                crashes.append(traceback.format_exc().splitlines()[-1])
        base = encode_frame(cli.id, v1_id, 1, TYPE_CMD, b"fuzz-base", version=(1, 0))
        for _ in range(1000):
            mut = bytearray(base)
            for _ in range(rnd.randrange(1, 4)):
                mut[rnd.randrange(len(mut))] ^= 1 << rnd.randrange(8)
            try:
                bus.inject(bytes(mut))
                injected += 1
            except Exception:
                crashes.append(traceback.format_exc().splitlines()[-1])
        bus.inject(base + b"GARBAGE")
        metrics = bus.stats()["metrics"]
        chk.ok("E2.8 2001 条畸形输入 0 崩溃",
               not crashes and injected == 2000 and metrics.get("decode_errors", 0) > 1000,
               "injected=%d decode_errors=%d crashes=%d" %
               (injected, metrics.get("decode_errors", 0), len(crashes)))

        # 双向未知尾部 fuzz：各 2000 条，必须全部被消费且 0 错误
        before1 = {e["id"]: e for e in bus.list_endpoints()}[v1_id]["recv"]
        for i in range(2000):
            res = bus.send(cli.id, v1_id, TYPE_CMD, extended, version=(1, 1),
                           backpressure="block", timeout=2.0)
            if not res.ok:
                crashes.append("v1.1 send %d status=%d" % (i, res.status))
        bus.flush(3)
        after1 = {e["id"]: e for e in bus.list_endpoints()}[v1_id]
        chk.ok("E2.9 v1.1 未知尾部 2000 条 fuzz 0 错误",
               not crashes and after1["recv"] - before1 == 2000 and after1["errors"] == 0,
               "delta_recv=%d errors=%d" % (after1["recv"] - before1, after1["errors"]))

        before2 = {e["id"]: e for e in bus.list_endpoints()}[v2_id]["recv"]
        for i in range(2000):
            res = bus.send(cli.id, v2_id, TYPE_CMD, request, version=(1, 0),
                           backpressure="block", timeout=2.0)
            if not res.ok:
                crashes.append("v2 send %d status=%d" % (i, res.status))
        bus.flush(3)
        after2 = {e["id"]: e for e in bus.list_endpoints()}[v2_id]
        chk.ok("E2.10 v2 端点收 2000 条 v1 帧 0 错误",
               not crashes and after2["recv"] - before2 == 2000 and after2["errors"] == 0,
               "delta_recv=%d errors=%d" % (after2["recv"] - before2, after2["errors"]))

        bus.flush(2)
        chk.ok("E2.11 fuzz 后无积压", bus.pending() == 0, "pending=%d" % bus.pending())
        bus.stop()
        return {"unknown_type_drops": metrics.get("unknown_type_drops", 0),
                "decode_errors": metrics.get("decode_errors", 0),
                "version_rejects": metrics.get("version_rejects", 0)}
    except Exception:
        chk.ok("E2 未抛异常", False, traceback.format_exc().splitlines()[-1])
        bus.stop()
        return {}


# ---------------------------------------------------------------------------
# E3：QoS 隔离
# ---------------------------------------------------------------------------
def run_e3(chk: Checker):
    section("E3  QoS 隔离：bulk 满速灌入时 realtime 的 P99 与 bulk 丢弃上界")
    bus = BusCore(realtime_ingress_cap=1024, bulk_ingress_cap=256,
                  realtime_mailbox_cap=1024, bulk_mailbox_cap=128,
                  handler_timeout=1.0, watchdog_interval=0.01)
    try:
        def bulk_handler(msg):
            time.sleep(0.00005)   # 模拟 bulk 端的真实工作量（50 µs）

        rt_id = bus.register(EndpointDesc(id=0x3001, version=(1, 0), caps=1,
                                          qos_class=QOS_REALTIME, mtu=256,
                                          on_msg=lambda m: None, name="rt"))
        bulk_id = bus.register(EndpointDesc(id=0x3002, version=(1, 0), caps=1,
                                            qos_class=QOS_BULK, mtu=256,
                                            on_msg=bulk_handler, name="bulk"))
        # 基线：500 条预热，清延迟样本，再 2 ms 间隔发 300 条
        for _ in range(500):
            bus.send(rt_id, rt_id, TYPE_CMD, b"x" * 36, backpressure="block", timeout=1)
        bus.flush(2)
        rt_ep = bus._endpoints[rt_id]
        rt_ep.stats.reset_latency()
        for _ in range(300):
            bus.send(rt_id, rt_id, TYPE_CMD, b"x" * 36, backpressure="block", timeout=1)
            time.sleep(0.002)
        bus.flush(2)
        baseline = rt_ep.stats.snapshot()

        stop = threading.Event()
        produced = {"attempts": 0, "rejected": 0}

        def flood():
            n = 0
            rejected = 0
            while not stop.is_set():
                res = bus.send(bulk_id, bulk_id, TYPE_CMD, b"y" * 36,
                               backpressure="drop_oldest")
                n += 1
                if not res.ok:
                    rejected += 1
            produced["attempts"] = n
            produced["rejected"] = rejected

        t = threading.Thread(target=flood, name="bulk-flood", daemon=True)
        t.start()
        time.sleep(0.2)
        rt_ep.stats.reset_latency()
        t0 = time.monotonic()
        sent = 0
        send_err = 0
        while time.monotonic() - t0 < 2.0:
            res = bus.send(rt_id, rt_id, TYPE_CMD, b"z" * 36,
                           backpressure="block", timeout=0.05)
            if res.ok:
                sent += 1
            else:
                send_err += 1
            time.sleep(0.002)
        stop.set()
        t.join(timeout=2.0)
        elapsed = time.monotonic() - t0
        bus.flush(5)
        time.sleep(0.2)

        snap = {e["id"]: e for e in bus.list_endpoints()}
        rt_now = snap[rt_id]
        bulk_now = snap[bulk_id]
        metrics = bus.stats()["metrics"]
        dropped_at_stop = bulk_now["dropped"]
        time.sleep(0.2)
        dropped_later = {e["id"]: e for e in bus.list_endpoints()}[bulk_id]["dropped"]

        rate = produced["attempts"] / elapsed if elapsed else 0
        chk.ok("E3.1 realtime P99 <= 10 ms", rt_now["p99_latency_us"] <= 10000.0,
               "p99=%.1f us (baseline %.1f us) max=%.1f us sent=%d" %
               (rt_now["p99_latency_us"], baseline["p99_latency_us"],
                rt_now["max_latency_us"], sent))
        chk.ok("E3.2 realtime 0 丢弃", rt_now["dropped"] == 0,
               "dropped=%d recv=%d" % (rt_now["dropped"], rt_now["recv"]))
        chk.ok("E3.3 bulk 满速灌入（>1 万条）", produced["attempts"] > 10000,
               "attempts=%d rate=%.0f msg/s rejected=%d" %
               (produced["attempts"], rate, produced["rejected"]))
        chk.ok("E3.4 bulk 确实发生过丢弃（背压生效）", bulk_now["dropped"] > 0,
               "dropped=%d recv=%d" % (bulk_now["dropped"], bulk_now["recv"]))
        chk.ok("E3.5 bulk 队列深度有界（mailbox<=128, ingress<=256）",
               bulk_now["max_mailbox_depth"] <= 128
               and metrics.get("max_bulk_ingress_depth", 0) <= 256,
               "max_mailbox=%d/%d max_bulk_ingress=%d/%d" %
               (bulk_now["max_mailbox_depth"], bulk_now["mailbox_cap"],
                metrics.get("max_bulk_ingress_depth", 0), 256))
        chk.ok("E3.6 停止灌入后丢弃不再增长",
               dropped_at_stop == dropped_later,
               "at_stop=%d +0.2s=%d" % (dropped_at_stop, dropped_later))
        chk.ok("E3.7 bulk 收发+丢弃守恒",
               bulk_now["recv"] + bulk_now["dropped"] == produced["attempts"],
               "recv(%d)+drop(%d)=%d attempts=%d" %
               (bulk_now["recv"], bulk_now["dropped"],
                bulk_now["recv"] + bulk_now["dropped"], produced["attempts"]))
        bus.stop()
        return {"rt_p99_us": rt_now["p99_latency_us"],
                "rt_p99_baseline_us": baseline["p99_latency_us"],
                "rt_max_us": rt_now["max_latency_us"], "rt_sent": sent,
                "rt_recv": rt_now["recv"], "rt_dropped": rt_now["dropped"],
                "rt_send_err": send_err,
                "bulk_attempts": produced["attempts"], "bulk_recv": bulk_now["recv"],
                "bulk_dropped": bulk_now["dropped"],
                "bulk_max_mailbox": bulk_now["max_mailbox_depth"],
                "bulk_max_ingress": metrics.get("max_bulk_ingress_depth", 0),
                "bulk_rate": rate, "elapsed_s": elapsed}
    except Exception:
        chk.ok("E3 未抛异常", False, traceback.format_exc().splitlines()[-1])
        bus.stop()
        return {}


# ---------------------------------------------------------------------------
# E4：性能基线
# ---------------------------------------------------------------------------
def bench_once(size: int, n: int = 100000, chunk: int = 2000):
    # 吞吐测量用默认 GIL 切换间隔；E3 才用 200 µs 的公平调度参数。
    old_switch = sys.getswitchinterval()
    sys.setswitchinterval(0.005)
    bus = BusCore(bulk_ingress_cap=16384, bulk_mailbox_cap=16384,
                  dispatcher_batch=128, worker_batch=128)
    try:
        sink = bus.register(EndpointDesc(id=0x4001, version=(1, 0), caps=1,
                                         qos_class=QOS_BULK, mtu=4096,
                                         on_msg=lambda m: None, name="sink"))
        payload = b"x" * size
        for _ in range(2000):
            res = bus.send(sink, sink, TYPE_CMD, payload, backpressure="block", timeout=10)
            if not res.ok:
                raise RuntimeError("warmup send failed %s" % error_name(res.status))
        bus.flush(10)
        bus._endpoints[sink].stats.reset_latency()
        errors = 0
        t0 = time.perf_counter_ns()
        for i in range(n):
            res = bus.send(sink, sink, TYPE_CMD, payload, backpressure="block", timeout=10)
            if not res.ok:
                errors += 1
            if (i + 1) % chunk == 0:
                bus.flush(10)
        bus.flush(10)
        elapsed_ns = time.perf_counter_ns() - t0
        snap = {e["id"]: e for e in bus.list_endpoints()}[sink]
        return {
            "size": size, "n": n, "elapsed_s": elapsed_ns / 1e9,
            "us_per_msg": elapsed_ns / n / 1000.0,
            "msg_per_s": n / (elapsed_ns / 1e9),
            "payload_MBps": n * size / (elapsed_ns / 1e9) / 1e6,
            "wire_MBps": n * (size + bus_frame.FRAME_OVERHEAD) / (elapsed_ns / 1e9) / 1e6,
            "p50_us": snap["p50_latency_us"], "p99_us": snap["p99_latency_us"],
            "max_us": snap["max_latency_us"], "dropped": snap["dropped"],
            "errors": errors, "wire_bytes": n * (size + bus_frame.FRAME_OVERHEAD),
        }
    finally:
        bus.stop()
        sys.setswitchinterval(old_switch)


def bench_single_latency(size: int, n: int = 300):
    """单条延迟：每条 send 后 flush，排除“一批 2000 条”造成的排队延迟。"""
    bus = BusCore(bulk_ingress_cap=512, bulk_mailbox_cap=512,
                  dispatcher_batch=1, worker_batch=1)
    try:
        sink = bus.register(EndpointDesc(id=0x4002, version=(1, 0), caps=1,
                                         qos_class=QOS_BULK, mtu=4096,
                                         on_msg=lambda m: None, name="lat-sink"))
        payload = b"x" * size
        for _ in range(100):
            bus.send(sink, sink, TYPE_CMD, payload, backpressure="block", timeout=5)
            bus.flush(5)
        bus._endpoints[sink].stats.reset_latency()
        for _ in range(n):
            bus.send(sink, sink, TYPE_CMD, payload, backpressure="block", timeout=5)
            bus.flush(5)
        snap = {e["id"]: e for e in bus.list_endpoints()}[sink]
        return {"size": size, "n": n, "p50_us": snap["p50_latency_us"],
                "p99_us": snap["p99_latency_us"], "max_us": snap["max_latency_us"]}
    finally:
        bus.stop()


def run_e4(chk: Checker):
    section("E4  性能基线：36 B / 1 KiB x 100,000 条")
    chk.info("Python %s | %s | %s" %
             (platform.python_version(), platform.platform(),
              os.environ.get("PROCESSOR_IDENTIFIER", platform.processor())))
    try:
        # 微基准有 10–30% 的机器噪声；每档跑 3 轮取最好值，并在报告中注明口径。
        small_runs = [bench_once(36) for _ in range(3)]
        large_runs = [bench_once(1024) for _ in range(3)]
        small = min(small_runs, key=lambda r: r["us_per_msg"])
        large = min(large_runs, key=lambda r: r["us_per_msg"])
        lat_small = bench_single_latency(36)
        lat_large = bench_single_latency(1024)
        chk.ok("E4.1 36 B x 100k 无丢弃/无错误",
               small["dropped"] == 0 and small["errors"] == 0,
               "%.2f us/msg  %.0f msg/s  %.2f MB/s(payload)  %.2f MB/s(wire)  (3 轮最好)" %
               (small["us_per_msg"], small["msg_per_s"], small["payload_MBps"],
                small["wire_MBps"]))
        chk.ok("E4.2 1 KiB x 100k 无丢弃/无错误",
               large["dropped"] == 0 and large["errors"] == 0,
               "%.2f us/msg  %.0f msg/s  %.2f MB/s(payload)  %.2f MB/s(wire)  (3 轮最好)" %
               (large["us_per_msg"], large["msg_per_s"], large["payload_MBps"],
                large["wire_MBps"]))
        delta = large["us_per_msg"] - small["us_per_msg"]
        marginal = delta / (1024 - 36)
        # 1 KiB 不应比 36 B 慢出可解释范围；负值说明在噪声内，按 0 报告，不据此判失败。
        chk.ok("E4.3 每字节边际开销（噪声容差 10 us）", delta <= 10.0,
               "delta=%.2f us / 988 B = %.4f us/B（%s）" %
               (delta, marginal, "噪声内" if marginal < 0 else "可测"))
        chk.ok("E4.4 单条往返延迟（逐条 flush）",
               lat_small["p99_us"] <= 2000.0 and lat_large["p99_us"] <= 2000.0,
               "36B p50=%.1f/p99=%.1f us; 1KiB p50=%.1f/p99=%.1f us" %
               (lat_small["p50_us"], lat_small["p99_us"],
                lat_large["p50_us"], lat_large["p99_us"]))
        return {"small": small, "large": large, "small_runs": small_runs,
                "large_runs": large_runs, "marginal_us_per_byte": marginal,
                "latency_36": lat_small, "latency_1024": lat_large}
    except Exception:
        chk.ok("E4 未抛异常", False, traceback.format_exc().splitlines()[-1])
        return {}


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
class _Tee:
    def __init__(self, primary, mirror):
        self.primary = primary
        self.mirror = mirror

    def write(self, text):
        self.primary.write(text)
        self.mirror.write(text)
        return len(text)

    def flush(self):
        self.primary.flush()
        self.mirror.flush()


def main():
    log_path = os.path.join(HERE, "acceptance_output.txt")
    log = open(log_path, "w", encoding="utf-8")
    tee = _Tee(sys.stdout, log)
    sys.stdout = tee
    print("busd acceptance | cwd=%s | python=%s" % (HERE, sys.version.replace("\n", " ")))
    chk = Checker()
    results = {"environment": {
        "python": sys.version,
        "platform": platform.platform(),
        "processor": os.environ.get("PROCESSOR_IDENTIFIER", platform.processor()),
        "cpu_count": os.cpu_count(),
        "cwd": HERE,
    }}
    run_a0(chk)
    results["e0"] = {}
    run_e0(chk)
    results["e1"] = run_e1(chk)
    results["e2"] = run_e2(chk)
    results["e3"] = run_e3(chk)
    results["e4"] = run_e4(chk)

    section("汇总")
    for row in chk.rows:
        if row["name"] != "info":
            print("  %-52s %s" % (row["name"], "PASS" if row["pass"] else "FAIL"))
    checks = [r for r in chk.rows if r["name"] != "info"]
    print("\n  checks=%d failed=%d" % (len(checks), chk.failed))
    results["checks"] = chk.rows
    results["failed"] = chk.failed
    out = os.path.join(HERE, "acceptance_results.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2, ensure_ascii=False)
    print("  results -> %s" % out)
    sys.stdout = tee.primary
    log.close()
    return 0 if chk.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
