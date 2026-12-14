"""demo.py — 启动 busd + 4 个 adapter + IPCU 代理 + 第 5 个 probe，跑几条真实消息。

    python demo.py

输出一张 endpoint 表（类似 busctl list）、三条往返结果和总线统计。
"""

from __future__ import annotations

import struct
import sys
import threading

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import adapter_dfs
import adapter_link
import adapter_psm
import adapter_probe
import adapter_usb
import ipcu_proxy
from bus_core import BusCore, EndpointDesc
from bus_frame import TYPE_CMD


class Client:
    def __init__(self, bus):
        self.bus = bus
        self.replies = {}
        self.lock = threading.Lock()
        self.seq = 100
        bus.register(EndpointDesc(id=0x0001_00FE, version=(1, 0), caps=0,
                                  qos_class="realtime", mtu=4096,
                                  on_msg=self.on_msg, name="demo-client",
                                  queue_cap=1024))

    def on_msg(self, msg):
        with self.lock:
            self.replies[msg.seq] = msg
        return None

    def call(self, dst, payload):
        with self.lock:
            self.seq += 1
            seq = self.seq
        res = self.bus.send(0x0001_00FE, dst, TYPE_CMD, payload, seq=seq,
                            backpressure="block", timeout=2)
        if not res.ok:
            return "send failed: %s" % res.status_name
        import time
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            with self.lock:
                msg = self.replies.pop(seq, None)
            if msg is not None:
                return msg.payload
            time.sleep(0.001)
        return "timeout"


def main():
    bus = BusCore()
    psm = adapter_psm.install(bus)
    adapter_dfs.install(bus)
    adapter_usb.install(bus)
    adapter_link.install(bus)
    ipcu = ipcu_proxy.install(bus)
    adapter_probe.install(bus)
    cli = Client(bus)

    print("%-14s %-10s %-8s %-6s %-6s %s" %
          ("name", "id", "version", "qos", "mtu", "caps"))
    print("-" * 78)
    for e in bus.list_endpoints():
        print("%-14s 0x%08x %-8s %-6s %-6d 0x%08x" %
              (e["name"], e["id"], e["version"], e["qos_class"], e["mtu"], e["caps"]))

    payload = bytes([adapter_psm.OP_SEND, 0, 0, 0]) + b"hello".ljust(32, b"\x00")
    print("\nPSM 36B send/ack ->", cli.call(adapter_psm.EP_ID, payload)[:8])

    print("IPCU shm write/read ->", cli.call(ipcu_proxy.EP_ID,
          bytes([ipcu_proxy.OP_SHM_WRITE]) + struct.pack(">IH", 32, 4) + b"IPCU"))
    print("probe PING ->", cli.call(adapter_probe.EP_ID, b"PING:demo"))

    bus.flush(2)
    snap = bus.stats()
    print("\nbusiness: endpoints=%d delivered=%d replies=%d drops=%d pending=%d" %
          (len(snap["endpoints"]), snap["metrics"].get("delivered", 0),
           snap["metrics"].get("replies", 0),
           snap["metrics"].get("mailbox_drops", 0) +
           snap["metrics"].get("ingress_drops", 0), bus.pending()))
    for e in snap["endpoints"]:
        if e["name"].startswith("adapter_") or e["name"] == "ipcu_proxy":
            print("  %-12s recv=%-4d sent=%-4d drop=%-4d err=%-2d p99=%.1f us" %
                  (e["name"], e["recv"], e["sent"], e["dropped"], e["errors"],
                   e["p99_latency_us"]))
    bus.stop()
    ipcu.sim.close()


if __name__ == "__main__":
    main()
