"""run_tests.py — OH 接管层骨架自测（T0 自检 + E5/E6/E7/E8）。

    cd <workdir>\\openharmony\\port
    python run_tests.py                 # 全部自测
    python run_tests.py --acceptance    # 追加跑 prototype/run_acceptance.py（48 项回归）

只依赖标准库；不联网、不访问相机、不写工作目录以外的文件。
退出码 0 = 全部断言通过；1 = 有失败。
"""

from __future__ import annotations

import _bootstrap  # noqa: F401  把 ../prototype 加入 sys.path，复用 busd 而不改它

import contextlib
import hashlib
import io
import json
import os
import re
import struct
import subprocess
import sys

import demo_loop as demo
import device_config
import transport_exmem as ex
import transport_icc as icc
import transport_icsm as icsm
from bus_frame import E_BAD_ARG, E_MSG_TOO_LONG, E_PROTO
from camera_client import CameraClient, CameraError

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "devices.json")
PROTOTYPE = os.path.join(os.path.dirname(HERE), "prototype")
PY_FILES = ("_bootstrap.py", "transport_icc.py", "transport_icsm.py", "transport_exmem.py",
            "device_config.py", "camera_client.py", "demo_loop.py", "run_tests.py")

#: busd 原型自记录的哈希（prototype/acceptance_results.json 的 e1.hashes）：
#: 用来证明"复用但一个字节都没改"，而不是自说自话。
BUSD_BASELINE = {
    "bus_core.py": "2d89ecf52b63e38d5b1865018dec4405c9c4ef1633cd2e8b24fb358bbf3799c1",
    "bus_frame.py": "37b7ec2999534653aa2069d62e4dfb299336b693ed36a3399eeda5e141af8548",
}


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


def py_hashes() -> dict:
    return {name: sha256(os.path.join(HERE, name)) for name in PY_FILES}


def local_hash(path: str) -> str:
    return sha256(os.path.join(HERE, path))


def raises(fn, code=None, kind=None):
    """返回 (异常或 None, 错误码)。"""
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        return exc, getattr(exc, "code", None)
    return None, None


def new_client(cfg, cam=None, bus=None):
    cam = cam or demo.FakeCamera()
    bus = bus or _new_bus()
    client = CameraClient(cfg, bus=bus, driver_factory=demo.make_driver_factory(cam),
                          timeout=2.0)
    client.open()
    return client, cam, bus


def _new_bus():
    from bus_core import BusCore
    return BusCore(handler_timeout=2.0)


# ---------------------------------------------------------------------------
# T0：环境与硬性约束自检
# ---------------------------------------------------------------------------
def t0(chk: Checker) -> None:
    section("T0 自检：配置可加载 / 分层约束 / 协议常量")
    cfg = device_config.load(CONFIG_PATH)
    chk.info("配置：%d 种传输、%d 个设备、caller=0x%08x"
             % (len(cfg.transports), len(cfg.devices), cfg.caller_id))
    chk.ok("T0.1 devices.json 可加载且无校验错误",
           len(cfg.devices) == 4 and len(cfg.transports) == 3,
           "devices=%d transports=%d" % (len(cfg.devices), len(cfg.transports)))

    src = open(os.path.join(HERE, "camera_client.py"), encoding="utf-8").read()
    chk.ok("T0.2 camera_client 不含设备节点路径", "/dev/" not in src)
    chk.ok("T0.3 camera_client 不含 ioctl 号",
           re.search(r"0x5c0[12]|0x40085d03|0xc0205d01|0x40205d02|0x7003", src, re.I) is None)
    chk.ok("T0.4 camera_client 不 import 任何 transport_* 模块",
           re.search(r"^\s*(?:import|from)\s+transport_", src, re.M) is None)

    chk.ok("T0.5 ICC 8 B 头 / 载荷上限 128 / 帧上限 0x88",
           (icc.ICC_HDR_SIZE, icc.ICC_MAX_PAYLOAD, icc.ICC_MAX_FRAME) == (8, 128, 0x88),
           "8 / 128 / 136")
    chk.ok("T0.6 ICC 单元分配 nwa=1 usbd=2 uha=3",
           (icc.ICC_UNITS["nwa"], icc.ICC_UNITS["usbd"], icc.ICC_UNITS["uha"]) == (1, 2, 3))
    chk.ok("T0.7 ioctl 0x5c01/0x5c02 是 _IO（dir=0,size=0）",
           icc.decode_ioctl(0x5C01)["is_io"] and icc.decode_ioctl(0x5C02)["is_io"])
    chk.ok("T0.8 ICSM 描述符 32 B / RingBufInfo 16 B / 记录 172 B",
           (icsm.ICSM_DESC_SIZE, ex.RING_INFO_SIZE, ex.REC_SIZE) == (32, 16, 172))
    chk.ok("T0.9 记录头 12 B = flags(LE) + Pts(BE) + 哨兵(LE)，载荷 160 B",
           (ex.REC_HDR_SIZE, ex.PAYLOAD_SIZE, ex.SENTINEL, ex.PTS_STEP) == (12, 160, 0xA0000000, 900),
           "sentinel=0x%08x step=%d" % (ex.SENTINEL, ex.PTS_STEP))


def t1(chk: Checker) -> None:
    section("T1 复用 busd 且未改动原型（与原型自记录哈希比对）")
    for name, want in BUSD_BASELINE.items():
        path = os.path.join(PROTOTYPE, name)
        got = sha256(path) if os.path.isfile(path) else ""
        chk.ok("T1.%s 未修改" % name, got == want, "sha256=%s" % got[:16])
    chk.ok("T1.3 原型对照文件存在", os.path.isfile(os.path.join(PROTOTYPE, "run_acceptance.py")))


# ---------------------------------------------------------------------------
# E5：新增设备只改配置
# ---------------------------------------------------------------------------
def e5(chk: Checker) -> dict:
    section("E5 新增设备只改配置（零 .py 改动）")
    before = py_hashes()
    chk.info("改动前 .py 哈希：%d 个文件，camera_client=%s"
             % (len(before), before["camera_client.py"][:16]))

    cfg = device_config.load(CONFIG_PATH)
    chk.ok("E5.1 已发布的 devices.json 里含 exmem.evf（配置式新增）",
           cfg.device("exmem.evf").endpoint_id == 0x00020014,
           "endpoint=0x%08x role=%s" % (cfg.device("exmem.evf").endpoint_id,
                                        cfg.device("exmem.evf").role))
    cam = demo.FakeCamera()
    demo.seed_ring(cam, demo.ring_pa(cfg.device("exmem.evf")), 3)
    client, _cam, bus = new_client(cfg, cam)
    chk.ok("E5.2 exmem.evf 端点被 camera_client 建到总线上",
           bus.has_endpoint(0x00020014), "endpoints=%d" % len(bus.list_endpoints()))
    rec = client.read_liveview_frame(device="exmem.evf", index=0)
    chk.ok("E5.3 能经 evf 端点读到帧", rec.pts == 900 and rec.payload_len == 160,
           "pts=%d payload=%d" % (rec.pts, rec.payload_len))
    client.close()
    bus.stop()

    data = json.loads(open(CONFIG_PATH, encoding="utf-8").read())
    data["devices"].append({
        "name": "exmem.aux", "kind": "exmem", "endpoint_id": "0x00020021",
        "qos": "bulk", "role": "aux", "caps": [0, 1], "mtu": 2048,
        "params": {}, "settings": {"ring_info": {"unknown": 0, "size": 516,
                                                 "pa": "0x40150080"}},
    })
    text = json.dumps(data, ensure_ascii=False)
    cfg2 = device_config.loads(text, source="<内存里的 devices.json+1 条>")
    chk.ok("E5.4 加一条配置后能加载并多出 1 个设备",
           len(cfg2.devices) == len(cfg.devices) + 1,
           "%d -> %d" % (len(cfg.devices), len(cfg2.devices)))

    cam2 = demo.FakeCamera()
    demo.seed_ring(cam2, 0x40150080, 3)
    client2, _c2, bus2 = new_client(cfg2, cam2)
    chk.ok("E5.5 新设备的端点自动建立（无需改代码）", bus2.has_endpoint(0x00020021),
           "role=%s qos=%s" % (cfg2.device("exmem.aux").role, cfg2.device("exmem.aux").qos))
    rec2 = client2.read_liveview_frame(device="exmem.aux", index=2)
    chk.ok("E5.6 新设备能读帧（Pts=2700）", rec2.pts == 2700,
           "pts=%d loss=%s last=%s" % (rec2.pts, rec2.loss, rec2.last_packet))
    client2.close()
    bus2.stop()

    after = py_hashes()
    changed = [n for n in PY_FILES if before[n] != after[n]]
    chk.ok("E5.7 全程 .py 哈希不变", not changed,
           "%d/%d 个 .py 全同；bus_core=未触及" % (len(PY_FILES) - len(changed), len(PY_FILES)))
    chk.info("改动后 camera_client.py sha256=%s" % after["camera_client.py"][:16])

    section("E5b 配置校验：坏配置必须显式报错（不许静默猜默认值）")
    import copy

    def variant(mutate):
        d = copy.deepcopy(data)
        mutate(d)
        return d

    cases = [
        ("kind 未声明", lambda d: d["devices"][0].update(kind="nope")),
        ("endpoint 重复", lambda d: d["devices"][1].update(endpoint_id="0x00020011")),
        ("mtu=0", lambda d: d["devices"][0].update(mtu=0)),
        ("qos 非法", lambda d: d["devices"][0].update(qos="urgent")),
        ("schema 不支持", lambda d: d.update(schema=2)),
        ("缺 params/settings 类型", lambda d: d["devices"][0].update(settings=[1, 2])),
    ]
    for label, mutate in cases:
        exc, _ = raises(lambda: device_config.from_dict(variant(mutate)))
        chk.ok("E5b %s → ConfigError" % label, isinstance(exc, device_config.ConfigError),
               str(exc)[:88])
    return {"hashes": after, "devices_before": len(cfg.devices), "devices_after": len(cfg2.devices)}


# ---------------------------------------------------------------------------
# E6：协议编解码自洽（round-trip + 边界值）
# ---------------------------------------------------------------------------
def e6(chk: Checker) -> None:
    section("E6 ICC 8 B 头 / ICSM 32 B 描述符 编解码自洽（含边界值）")
    ok_rt = True
    cases = 0
    for mtype in (0, 1, 0x8001, 0xFFFF):
        for length in (0, 1, 127, 128):
            hdr = icc.pack_header(mtype, length)
            back = icc.unpack_header(hdr)
            cases += 1
            ok_rt = ok_rt and (len(hdr) == 8) and back == icc.IccHeader(mtype, length)
    chk.ok("E6.1 ICC 头 round-trip 16 组（type 0/1/0x8001/0xFFFF × len 0/1/127/128）",
           ok_rt, "%d 组，编码恒为 8 B" % cases)

    payload = bytes(range(128))
    frame = icc.pack_frame(0x8001, payload)
    hdr, body = icc.decode_frame(frame)
    chk.ok("E6.2 ICC 整帧 round-trip（128 B 载荷 = 上限）",
           hdr.type == 0x8001 and body == payload and len(frame) == icc.ICC_MAX_FRAME,
           "frame=%d B" % len(frame))

    exc, code = raises(lambda: icc.pack_header(0x8001, 129))
    chk.ok("E6.3 载荷 129 B 被拒（E_MSG_TOO_LONG）", code == E_MSG_TOO_LONG and exc is not None,
           str(exc))
    exc, code = raises(lambda: icc.pack_header(0x10000, 0))
    chk.ok("E6.4 type 0x10000 被拒（E_BAD_ARG）", code == E_BAD_ARG, str(exc))
    exc, code = raises(lambda: icc.unpack_header(b"\x00" * 7))
    chk.ok("E6.5 7 B 短头被拒（E_PROTO）", code == E_PROTO, str(exc))
    exc, code = raises(lambda: icc.decode_frame(frame[:-1]))
    chk.ok("E6.6 len 字段与实长不符被拒（E_PROTO）", code == E_PROTO, str(exc))

    units_ok = all(icc.unit_from_arg(icc.open_arg(u)) == u for u in (1, 2, 3, 6))
    bad = [raises(lambda: icc.open_arg(u))[1] for u in (0, 7)]
    chk.ok("E6.7 open 入参 0xFFFFC00n <-> unit 互逆；unit 0/7 被拒",
           units_ok and bad == [E_BAD_ARG, E_BAD_ARG],
           "open_arg(1)=0x%08x" % icc.open_arg(1))

    desc_cases = [
        icsm.IcsmBlock(0, 0, 0, 0, 0),
        icsm.IcsmBlock(1, 0xFFFFFFFFFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF),
        icsm.IcsmBlock(1, 0x40123440, 4128, 1, 0x7F0000000440),
    ]
    chk.ok("E6.8 ICSM 32 B 描述符 round-trip（含全 F 边界）",
           all(icsm.IcsmBlock.unpack(b.pack()) == b for b in desc_cases),
           "3 组，编码恒为 %d B" % icsm.ICSM_DESC_SIZE)
    blk = desc_cases[2]
    chk.ok("E6.9 ICSM 映射算术：PA 非对齐 → span=len+页内偏移",
           (blk.page_base(), blk.page_offset(), blk.mmap_span()) ==
           (0x40123000, 0x440, 4128 + 0x440),
           "pa=0x%x base=0x%x off=0x%x span=%d" % (blk.pa, blk.page_base(),
                                                   blk.page_offset(), blk.mmap_span()))
    exc, code = raises(lambda: icsm.IcsmClient().get_block(2, 4096))
    chk.ok("E6.10 块 id>1 被拒（399 说 id<=1；校验在 get_block 入口）",
           code == E_BAD_ARG and exc is not None, str(exc))
    exc, code = raises(lambda: icsm.IcsmBlock.unpack(b"\x00" * 31))
    chk.ok("E6.11 31 B 描述符被拒（E_PROTO）", code == E_PROTO, str(exc))

    rows = icsm.ioctl_selfcheck()
    chk.ok("E6.12 三个 ICSM ioctl 的 _IOC.size 与结构体大小自洽（8/32/32）",
           all(r["ok"] for r in rows) and [r["size"] for r in rows] == [8, 32, 32],
           " / ".join("0x%08x:size=%d" % (r["nr"] if False else int(r["code"], 16), r["size"])
                      for r in rows))

    ring = ex.RingBufInfo(4128, 0x40123440, 0)
    chk.ok("E6.13 RingBufInfo 16 B round-trip + 槽数",
           ex.RingBufInfo.unpack(ring.pack()) == ring and ring.record_count() == 24,
           "size=4128 pa=0x%x slots=%d" % (ring.pa, ring.record_count()))
    edges = [ex.RingBufInfo(0, 0), ex.RingBufInfo(0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF, 0xFFFFFFFF)]
    chk.ok("E6.14 RingBufInfo 边界值（size 0 / 全 F）round-trip",
           all(ex.RingBufInfo.unpack(b.pack()) == b for b in edges),
           "size=0→slots=0；全 F 不进 record_count")


# ---------------------------------------------------------------------------
# E7：172 B 记录解析
# ---------------------------------------------------------------------------
def e7(chk: Checker) -> None:
    section("E7 172 B 记录解析（flags=0x80|0x40、Pts 大端、哨兵 0xA0000000）")
    payload = bytes([0xA5]) * 160
    sample = (struct.pack("<I", 0x80 | 0x40) + struct.pack(">I", 2700)
              + struct.pack("<I", 0xA0000000) + payload)
    chk.ok("E7.0 样例长度 = 172 B", len(sample) == ex.REC_SIZE, "%d B" % len(sample))

    rec = ex.parse_record(sample, index=7)
    chk.ok("E7.1 解析 flags=0xC0 → Loss+Last 两位置位",
           rec.flags == 0xC0 and rec.loss is True and rec.last_packet is True,
           "Loss=%s Last=%s" % (rec.loss, rec.last_packet))
    chk.ok("E7.2 Pts 按大端解出 2700（原始 4 B = %s）" % sample[4:8].hex(" "),
           rec.pts == 2700, "pts=%d" % rec.pts)
    chk.ok("E7.3 哨兵 = 0xA0000000（原始 4 B = %s）" % sample[8:12].hex(" "),
           rec.sentinel == 0xA0000000)
    chk.ok("E7.4 160 B 载荷逐字节保留（不解释）",
           rec.payload == payload and rec.payload_len == 160,
           "payload[0:4]=%s" % rec.payload[:4].hex(" "))
    chk.ok("E7.5 pack_record 与手写样例逐字节相同",
           ex.pack_record(0xC0, 2700, payload) == sample)

    bad = bytearray(sample)
    bad[8:12] = b"\x00\x00\x00\x00"
    exc, code = raises(lambda: ex.parse_record(bytes(bad)))
    msg = str(exc or "")
    chk.ok("E7.6 哨兵不匹配 → 明确报错（不静默）",
           isinstance(exc, ex.ExmemRecordError) and exc.kind == "sentinel"
           and code == E_PROTO and "sentinel mismatch" in msg,
           msg[:96])
    be = bytearray(sample)
    be[8:12] = struct.pack(">I", 0xA0000000)
    exc2, _ = raises(lambda: ex.parse_record(bytes(be)))
    chk.ok("E7.7 哨兵写成大端（A0 00 00 00）被拒，且提示字节序假设",
           isinstance(exc2, ex.ExmemRecordError) and "大端" in str(exc2),
           str(exc2)[:96])
    exc3, code3 = raises(lambda: ex.parse_record(sample[:171]))
    chk.ok("E7.8 171 B 被拒（kind=length）",
           code3 == E_PROTO and getattr(exc3, "kind", "") == "length", str(exc3))
    chk.ok("E7.9 环索引公式 ((Pts-base)/900)%N：2700→槽 3",
           ex.record_index(2700, 0, 24) == 3 and ex.record_index(900, 0, 24) == 1,
           "idx(2700)=%d idx(900)=%d" % (ex.record_index(2700, 0, 24),
                                          ex.record_index(900, 0, 24)))

    # 端到端错误路径：坏记录经总线读出来必须是 CameraError，而不是"空帧"
    cfg = device_config.load(CONFIG_PATH)
    cam = demo.FakeCamera()
    pa = demo.ring_pa(cfg.device("exmem.liveview"))
    demo.seed_ring(cam, pa, 3)
    bad_rec = bytearray(demo.seed_ring(cam, pa, 1)[0])
    bad_rec[8:12] = b"\xde\xad\xbe\xef"
    cam.write_phys(pa + 5 * ex.REC_SIZE, bytes(bad_rec))
    client, _c, bus = new_client(cfg, cam)
    exc4, code4 = raises(lambda: client.read_liveview_frame(index=5))
    chk.ok("E7.10 经总线路由读坏记录 → CameraError(E_PROTO)，不返回半帧",
           isinstance(exc4, CameraError) and code4 == E_PROTO
           and "sentinel mismatch" in str(exc4),
           str(exc4)[:96])
    sentinel_stats = cam  # 占位，避免未使用变量告警
    chk.info("exmem 传输层统计 sentinel_errors=%s"
             % client.transports["exmem.liveview"].stats.get("sentinel_errors"))
    client.close()
    bus.stop()
    _ = sentinel_stats


# ---------------------------------------------------------------------------
# E8：busd 端到端（demo_loop 打印 3 帧）
# ---------------------------------------------------------------------------
def e8(chk: Checker) -> None:
    section("E8 busd 端到端：demo_loop 跑通并打印 3 帧")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = demo.main([])
    out = buf.getvalue()
    chk.ok("E8.1 demo_loop.main() 退出码 0", rc == 0, "rc=%d" % rc)
    frames = [ln.strip() for ln in out.splitlines() if "槽位=" in ln]
    chk.ok("E8.2 打印 3 帧", len(frames) == 3, "%d 行" % len(frames))
    for line in frames:
        chk.info(line)
    chk.ok("E8.3 Pts 递增 900/1800/2700 且哨兵全为 0xa0000000",
           all(k in out for k in ("Pts=900", "Pts=1800", "Pts=2700"))
           and out.count("哨兵=0xa0000000") >= 3)
    chk.ok("E8.4 Loss/Last 位都出现过（flags 0x40 与 0xc0）",
           "Loss=True" in out and "Last=True" in out)
    chk.ok("E8.5 控制面 1 次往返（send_control / recv_event）",
           "send_control" in out and "recv_event" in out
           and "type_known=True" in out)
    chk.ok("E8.6 全部设备端点经 busd 路由（stats 有 sends/replies）",
           "sends=" in out and "replies=" in out)


# ---------------------------------------------------------------------------
# 可选的 48 项回归
# ---------------------------------------------------------------------------
def acceptance(chk: Checker) -> None:
    section("E8b 回归：prototype/run_acceptance.py（原有 48 项）")
    script = os.path.join(PROTOTYPE, "run_acceptance.py")
    proc = subprocess.run([sys.executable, script], cwd=PROTOTYPE,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    chk.info("exit=%d，输出末 3 行：" % proc.returncode)
    for ln in tail[-3:]:
        chk.info("  " + ln)
    chk.ok("E8b.1 原型 48 项仍全过", proc.returncode == 0, "exit=%d" % proc.returncode)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    chk = Checker()
    print("OH 接管层骨架自测（Python %s，%s）" % (sys.version.split()[0], os.name))
    t0(chk)
    t1(chk)
    e5(chk)
    e6(chk)
    e7(chk)
    e8(chk)
    if "--acceptance" in argv:
        acceptance(chk)

    section("汇总")
    total = len([r for r in chk.rows])
    print("  断言 %d 项，失败 %d 项" % (total, chk.failed))
    print("  结论：%s" % ("全部通过" if chk.failed == 0 else "有失败，见上"))
    return 0 if chk.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
