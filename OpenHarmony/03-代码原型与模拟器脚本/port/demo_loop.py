"""demo_loop.py — OH 接管层最小闭环：假相机 + busd + 3 帧 + 1 条控制往返。

    cd <workdir>\\openharmony\\port
    python demo_loop.py

跑通链路::

    配置(devices.json) -> CameraClient -> busd 端点 -> 传输层 -> 假相机服务端
                                                        (ICC / ICSM / exmem)

假相机（``FakeCamera``）模拟 RTOS 侧的三套机制，**只在本文件**：

* ICC：每 unit 一个"RTOS→Linux"队列 + 一个"Linux→RTOS"日志；写消息时按 8 B 头解析，
  并回显一条 32 B 应答（回显，不代表任何真实协议语义）。
* ICSM：按 id 分配物理块，返回 32 B 描述符（含 PA/len/dir）。
* exmem：模拟物理内存（按页）、按 PA 映射、写/读 172 B 环记录。

不联网、不碰相机、不依赖第三方包；只读 ``devices.json`` 与 ``../prototype``。
"""

from __future__ import annotations

import _bootstrap  # noqa: F401  把 ../prototype 加入 sys.path，复用 busd 而不改它

import errno
import json
import os
import struct
import sys
import threading

import device_config
import transport_exmem as ex
import transport_icc as icc
import transport_icsm as icsm
from bus_core import BusCore
from camera_client import CameraClient

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "devices.json")
PAGE = 0x1000
FAKE_VA_BASE = 0x7F0000000000

#: 演示用伪 JPEG 字节（160 B）：SOI + 填充 + EOI。**不是**帧信息语义，仅证明"不透明"。
def demo_payload(seed: int = 1) -> bytes:
    return b"\xff\xd8" + bytes([seed & 0xFF]) * 156 + b"\xff\xd9"


# ---------------------------------------------------------------------------
# 假相机：RTOS 侧三套机制的服务端
# ---------------------------------------------------------------------------
class FakeCamera:
    def __init__(self, auto_reply: bool = True):
        self.lock = threading.RLock()
        self.cv = threading.Condition(self.lock)
        self.pages = {}                       # page_base -> bytearray
        self.icc_rx = {}                      # unit -> [(type, payload)]  RTOS -> Linux
        self.icc_tx = {}                      # unit -> [(type, payload)]  Linux -> RTOS
        self.blocks = {}                      # block_id -> (pa, len)
        self.block_seq = 0
        self.next_pa = 0x40200000
        self.next_va = FAKE_VA_BASE
        self.auto_reply = bool(auto_reply)
        self.stats = {"icc_write": 0, "icc_read": 0, "icsm_alloc": 0,
                      "icsm_free": 0, "mmap": 0, "flush": 0}

    # -- 物理内存（按页）--------------------------------------------------
    def _page(self, base: int) -> bytearray:
        buf = self.pages.get(base)
        if buf is None:
            buf = bytearray(PAGE)
            self.pages[base] = buf
        return buf

    def read_phys(self, pa: int, n: int) -> bytes:
        out = bytearray()
        with self.lock:
            while n > 0:
                base, off = pa & ~(PAGE - 1), pa & (PAGE - 1)
                take = min(n, PAGE - off)
                buf = self.pages.get(base)
                out.extend(bytes(buf[off:off + take]) if buf is not None else b"\x00" * take)
                pa += take
                n -= take
        return bytes(out)

    def write_phys(self, pa: int, data: bytes) -> int:
        with self.lock:
            pa, data = int(pa), bytes(data)
            written, mv = 0, memoryview(data)
            while written < len(data):
                base, off = pa & ~(PAGE - 1), pa & (PAGE - 1)
                take = min(len(data) - written, PAGE - off)
                buf = self._page(base)
                buf[off:off + take] = mv[written:written + take]
                pa += take
                written += take
        return written

    def map_region(self, pa: int, span: int) -> "FakeRegion":
        with self.lock:
            va = self.next_va
            self.next_va += max(span, PAGE) + PAGE
            self.stats["mmap"] += 1
        return FakeRegion(self, pa & ~(PAGE - 1), span, va)

    # -- ICC：RTOS -> Linux ------------------------------------------------
    def icc_push(self, unit: int, msg_type: int, payload: bytes = b"") -> None:
        with self.cv:
            self.icc_rx.setdefault(int(unit), []).append((int(msg_type), bytes(payload)))
            self.cv.notify_all()

    def icc_wait(self, unit: int, timeout: float) -> bool:
        with self.cv:
            q = self.icc_rx.setdefault(int(unit), [])
            if q:
                return True
            self.cv.wait(max(0.0, float(timeout)))
            return bool(q)

    def icc_take(self, unit: int):
        with self.cv:
            q = self.icc_rx.setdefault(int(unit), [])
            return q.pop(0) if q else None

    # -- ICC：Linux -> RTOS（解析 8 B 头，回显一条 32 B 应答）----------------
    def icc_on_write(self, unit: int, raw: bytes) -> int:
        raw = bytes(raw)
        if len(raw) < icc.ICC_HDR_SIZE:
            raise icc.IccProtocolError(3, "短于 8 B 头：%d" % len(raw))
        msg_type, _pad, length = icc.ICC_HDR.unpack_from(raw, 0)
        if length != len(raw) - icc.ICC_HDR_SIZE:
            raise icc.IccProtocolError(3, "len 字段 %d != 实长 %d"
                                       % (length, len(raw) - icc.ICC_HDR_SIZE))
        body = raw[icc.ICC_HDR_SIZE:]
        with self.cv:
            self.icc_tx.setdefault(int(unit), []).append((msg_type, body))
            self.stats["icc_write"] += 1
            if self.auto_reply:
                # 回显：type 原样返回、载荷 32 B 零（非规格，只为证明"收发都通"）
                self.icc_rx.setdefault(int(unit), []).append((msg_type, b"\x00" * 32))
                self.cv.notify_all()
        return len(raw)

    # -- ICSM --------------------------------------------------------------
    def icsm_alloc(self, block_id: int, length: int):
        with self.lock:
            self.next_pa = (self.next_pa + PAGE - 1) & ~(PAGE - 1)
            pa = self.next_pa
            self.next_pa += int(length) + PAGE
            self.blocks[int(block_id)] = (pa, int(length))
            self.block_seq += 1
            self.stats["icsm_alloc"] += 1
            return self.blocks[int(block_id)]

    def icsm_block(self, block_id: int):
        with self.lock:
            if int(block_id) not in self.blocks:
                raise icsm.IcsmError(18, "块 %d 未分配" % int(block_id))
            return self.blocks[int(block_id)]

    def icsm_free(self, desc: bytes) -> None:
        blk = icsm.IcsmBlock.unpack(desc)
        with self.lock:
            for bid, (pa, ln) in list(self.blocks.items()):
                if pa == blk.pa and ln == blk.length:
                    del self.blocks[bid]
                    self.stats["icsm_free"] += 1
                    return
        raise icsm.IcsmError(18, "释放了一个不存在的块 pa=0x%x" % blk.pa)

    def flush(self, va: int, length: int) -> int:
        with self.lock:
            self.stats["flush"] += 1
        return 0


class FakeRegion(ex.Region):
    """假映射：``read_at`` 按物理页读，越界**报错**（不静默返回 0）。"""

    def __init__(self, cam: FakeCamera, page_base: int, span: int, va: int):
        super().__init__(va, span)
        self.cam = cam
        self.page_base = int(page_base)

    def read_at(self, offset: int, n: int) -> bytes:
        off, n = int(offset), int(n)
        if off < 0 or n < 0 or off + n > self.size:
            raise ex.ExmemError(3, "越界读：off=%d n=%d span=%d" % (off, n, self.size))
        return self.cam.read_phys(self.page_base + off, n)


# ---------------------------------------------------------------------------
# 假驱动：实现三个 transport 的驱动接口
# ---------------------------------------------------------------------------
class FakeIccDriver(icc.IccDriver):
    def __init__(self, cam: FakeCamera, unit: int = 1):
        self.cam = cam
        self.unit = int(unit)
        self.last_type = None

    def open_unit(self, unit: int) -> None:
        self.unit = int(unit)

    def close(self) -> None:
        pass

    def wait(self, op: str, timeout_ms: int) -> int:
        if op == icc.IoctlOp.WAIT_TX:
            return 0
        ok = self.cam.icc_wait(self.unit, int(timeout_ms) / 1000.0)
        return 0 if ok else errno.EAGAIN

    def read(self, max_bytes: int) -> bytes:
        got = self.cam.icc_take(self.unit)
        if got is None:
            return b""
        self.cam.stats["icc_read"] += 1
        self.last_type = got[0]
        return got[1][:int(max_bytes)]

    def peek_type(self):
        """◇ 扩展：真机驱动是否提供"消息类型"未验证（399 说头被剥掉）。"""
        return self.last_type

    def write(self, data: bytes) -> int:
        return self.cam.icc_on_write(self.unit, data)


class FakeIccDriverNoPeek(FakeIccDriver):
    """不带 ``peek_type`` 的变体：用于证明 type 未知时上层不猜。"""

    peek_type = None


class FakeIcsmDriver(icsm.IcsmDriver):
    def __init__(self, cam: FakeCamera):
        self.cam = cam
        self.last = None

    def open_block_dev(self) -> None:
        pass

    def close(self) -> None:
        pass

    def alloc(self, block_id: int, length: int) -> None:
        self.last = (int(block_id),) + self.cam.icsm_alloc(block_id, length)

    def get(self) -> bytes:
        if self.last is None:
            raise icsm.IcsmError(18, "还没分配过块")
        bid, pa, length = self.last
        return icsm.IcsmBlock(bid, pa, length, icsm.DIR_NORMAL, 0).pack()

    def free(self, desc: bytes) -> None:
        self.cam.icsm_free(desc)
        self.last = None

    def mmap_pa(self, pa: int, length: int, direction: int) -> int:
        return self.cam.map_region(pa, length + (pa & (PAGE - 1))).base


class FakeExmemDriver(ex.ExmemDriver):
    def __init__(self, cam: FakeCamera):
        self.cam = cam

    def open_exmem(self, mode: int = 0) -> None:
        pass

    def close(self) -> None:
        pass

    def mmap_pa(self, pa: int, span: int) -> FakeRegion:
        return self.cam.map_region(pa, span)

    def flush(self, va: int, length: int) -> int:
        return self.cam.flush(va, length)


def make_driver_factory(cam: FakeCamera):
    """配置的 kind -> 假驱动。新增**同类**设备只加配置，这里不用改。"""

    def factory(spec, tspec):
        if spec.kind == "icc":
            return FakeIccDriver(cam, int(spec.params.get("unit", 1)))
        if spec.kind == "icsm":
            return FakeIcsmDriver(cam)
        if spec.kind == "exmem":
            return FakeExmemDriver(cam)
        raise device_config.ConfigError("devices(%s).kind" % spec.name,
                                       "假相机不支持 kind=%r" % (spec.kind,))

    return factory


# ---------------------------------------------------------------------------
# 造数据
# ---------------------------------------------------------------------------
def ring_pa(spec) -> int:
    info = spec.settings["ring_info"]
    pa = info["pa"]
    return int(pa, 0) if isinstance(pa, str) else int(pa)


def seed_ring(cam: FakeCamera, pa: int, count: int = 3, flags=None) -> list:
    """在 PA 处写 ``count`` 条 172 B 记录（Pts 步长 900，与环索引公式一致）。"""
    flags = flags or [0x00, 0x40, 0xC0]
    out = []
    for i in range(int(count)):
        rec = ex.pack_record(flags[i % len(flags)], 900 * (i + 1), demo_payload(i + 1))
        cam.write_phys(int(pa) + i * ex.REC_SIZE, rec)
        out.append(rec)
    return out


def seed_config_rings(cam: FakeCamera, cfg, count: int = 3) -> dict:
    """按配置给每个 exmem 设备造帧（配置驱动：加设备自动多造一组）。"""
    seeded = {}
    for spec in cfg.devices:
        if spec.kind != "exmem":
            continue
        info = spec.settings.get("ring_info") or {}
        if "pa" not in info:
            continue
        slots = int(info["size"]) // ex.REC_SIZE
        n = min(int(count), slots)
        seeded[spec.name] = seed_ring(cam, ring_pa(spec), n)
    return seeded


# ---------------------------------------------------------------------------
# 演示
# ---------------------------------------------------------------------------
def dump_header(rec) -> str:
    raw = rec.raw
    return ("flags %s (LE) | Pts %s (BE→%d) | 哨兵 %s (LE→0x%08x)"
            % (raw[0:4].hex(" "), raw[4:8].hex(" "), rec.pts,
               raw[8:12].hex(" "), rec.sentinel))


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cfg_path = CONFIG_PATH
    if "--config" in argv:
        cfg_path = argv[argv.index("--config") + 1]
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    print("=" * 78)
    print("OH 接管层最小闭环 demo（离线假相机，不碰真机）")
    print("=" * 78)
    cfg = device_config.load(cfg_path)
    print(cfg.summary())

    cam = FakeCamera()
    seeded = seed_config_rings(cam, cfg, count=3)
    print("\n假相机已造帧：", {k: "%d 条 @%s" % (len(v), cfg.device(k).settings["ring_info"]["pa"])
                              for k, v in seeded.items()})

    bus = BusCore(handler_timeout=2.0)
    client = CameraClient(cfg, bus=bus, driver_factory=make_driver_factory(cam),
                          timeout=2.0, log=lambda t: print("  · " + t))
    print("\n[1] 打开设备 + 注册总线端点")
    client.open()
    rows = bus.list_endpoints()
    print("  总线端点 %d 个：" % len(rows))
    for row in rows:
        print("    0x%08x %-14s qos=%-8s mtu=%-5d ver=%s"
              % (row["id"], row["name"], row["qos_class"], row["mtu"], row["version"]))

    print("\n[2] 读 3 条 172 B 实时取景帧（12 B 控制头 + 160 B 不透明载荷）")
    frames = []
    for i in range(3):
        rec = client.read_liveview_frame()
        frames.append(rec)
        print("  #%d 槽位=%d flags=0x%08x Loss=%-5s Last=%-5s Pts=%-5d 哨兵=0x%08x 载荷=%d B"
              % (i + 1, rec.index, rec.flags, rec.loss, rec.last_packet, rec.pts,
                 rec.sentinel, rec.payload_len))
        print("      %s" % dump_header(rec))
        print("      160 B 头 4 字节 = %s（不透明；399 §5.1 / 403 §③ 未证字段为 0）"
              % rec.payload[:4].hex(" "))

    print("\n[3] 控制面往返（ICC：8 B 头 + ≤128 B 载荷）")
    control = b"\x01" + b"\x00" * 31
    written = client.send_control(control)
    print("  send_control：写入 %d B（8 B 头 + 32 B 不透明载荷，type=0x%04x）"
          % (written, cfg.device("icc.nwa").settings["msg_type"]))
    evt = client.recv_event()
    print("  recv_event：type=%s type_known=%s len=%d payload=%s"
          % ("0x%04x" % evt["type"] if evt["type_known"] else "unknown",
             evt["type_known"], evt["len"], evt["payload"][:8].hex(" ")))

    print("\n[4] ICSM 三段式（分配 → 取 32 B 描述符 → 映射）")
    icsm_transport = client.transports["icsm.shared"]
    blk = icsm_transport.get_block(0, 4096)
    print("  get_block: %s" % (blk,))
    icsm_transport.memory_map(blk, 1)
    print("  memory_map: pa=0x%x page_base=0x%x off=0x%x va=0x%x span=%d"
          % (blk.pa, blk.page_base(), blk.page_offset(), blk.va, blk.mmap_span()))
    icsm_transport.free_block(blk)
    print("  free_block: ok")

    print("\n[5] 各设备传输层状态（健康度，不含未还原的业务语义）")
    st = client.read_status()
    ring_rows = ex.RingBufInfo.unpack(
        struct.pack("<IIQ", 0, 4128, 0x40123440)).as_dict()
    print("  RingBufInfo 示例：%s" % ring_rows)
    for name, text in st["devices"].items():
        print("  %-14s %s" % (name, text))

    bus.flush(2.0)
    metrics = bus.stats()["metrics"]
    print("\n[6] 总线统计：sends=%s delivered=%s replies=%s drops=%s errors=%s"
          % (metrics.get("sends", 0), metrics.get("delivered", 0),
             metrics.get("replies", 0),
             sum(v for k, v in metrics.items() if "drop" in k),
             metrics.get("handler_errors", 0)))
    print("  client.stats = %s" % client.stats)
    print("\n结论：3 帧全部按 172 B 记录解出（12 B 头 + 160 B 不透明），"
          "控制面 1 次往返成功，%d 个设备端点全部经 busd 路由。"
          % len(cfg.devices))

    client.close()
    bus.stop()
    return 0 if len(frames) == 3 else 1


if __name__ == "__main__":
    sys.exit(main())
