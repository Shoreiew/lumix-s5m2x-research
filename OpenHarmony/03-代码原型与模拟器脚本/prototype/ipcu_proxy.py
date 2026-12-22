"""ipcu_proxy.py — 把“36 B 邮箱 + 共享内存 + 中断”抽象成一个总线 endpoint。

原型里的三件套（纯主机，无第三方依赖）：
  * 邮箱：3 unit × 8 box × 36 B，发送写 src/dst/data[36]，对端 ACK；
  * 共享内存：32 KiB `bytearray`，按 offset/len 读写；
  * 中断：`queue.Queue` 模拟 IRQ，后台 `_remote` 线程在 ACK 延迟后投递 ACK 事件。
    没有真实中断，也没有 `/dev`、ioctl、mmap；这是**刻意的主机替身**。

总线上的操作（请求头见各 op）：

    op=1 MB_SEND   >BBBB36s  unit,box,src,dst,data36   -> >II seq,status
    op=2 MB_READ   >BB       unit,box                  -> >BBBBI36s src,dst,ack,seq,data
    op=3 MB_ACK    >BB       unit,box                  -> >I status
    op=4 WAIT_IRQ  >H        timeout_ms                -> >BBBIQ kind,unit,box,seq,ts_ns
    op=5 SHM_WRITE >IH       off,len + data            -> >I written
    op=6 SHM_READ  >IH       off,len                  -> data
    op=7 SHM_INFO  (空)                               -> >I size
    op=8 STAT      (空)                               -> >IIII 计数

真机 Linux 侧要替换成什么（394 §④/§② 的证据 + 待确认项）：
  1. **36 B 邮箱**：394 记录 IPCU unit0/1/2 在 0x0C851000/20/30，24 个邮箱，
     单条 36 B，发送后等 ACK 中断；但 121 个静态 /dev 节点里没有 `/dev/ipcu*`。
     可能路径有三条，必须先确认哪条真实可用：
       a) iefwcpuiccdrv.ko 的 `/dev/icc0..6`（ICC 是 16 ring×128 B，语义不同，
          不能直接当 36 B 邮箱；要么改 adapter 做 128 B 分片，要么另开节点）；
       b) iefwcpuicsmdrv.ko 的 `/dev/icsm`（共享内存，未必暴露邮箱寄存器）；
       c) 内核内部驱动 + 新增一个 `/dev/ipcu` shim（要改内核/rootfs，属 L3）。
  2. **共享内存**：ipcufs 是 28 B 描述符 + 32 KiB 域 + 8 KiB 页；另有 768 KiB buf /
     96 B sync。真机需要 `mmap` 一块由驱动导出的连续区（或 `/dev/mem`，若
     CONFIG_STRICT_DEVMEM 允许）；要确认物理基址、cache 属性（IPCU 是否非一致）、
     以及 Linux 侧能否直接拿到 RTOS 的 32 KiB 域。
  3. **中断**：真机用 `poll()/read()` 等驱动 fd 可读，或 eventfd/signalfd；
     ACK 中断的清除方式（读状态寄存器还是 ioctl）必须确认，否则会丢中断/重入。
  4. **权限/SELinux**：rootfs 的 /dev 节点多为 0666，但零售机无 shell；新增节点要
     改 init 脚本、uevent 规则、SELinux label（若有），都属 rootfs 重写。
  5. **36 B 布局/端序/所有权**：394 只确认真实宽度，payload 语义未还原（○）。
     `src/dst/unit/box` 是寄存器字段还是 data 内嵌，需要真机/驱动源码确认。
  6. **ACK 超时**：旧 ipcufs 的 `flush_workqueue()` 无超时；代理必须自己加
     deadline，否则一个坏对端会永久占住 worker（本原型用 WAIT_IRQ timeout 表达）。

替换边界：总线只依赖 `IpcuBackend` 的 send/read/ack/wait_irq/shm_read/shm_write
六个方法；真机实现换掉 `IpcuSim` 即可，endpoint 的 op 编号和错误码不变。
"""

from __future__ import annotations

import queue
import struct
import threading
import time
from dataclasses import dataclass

from bus_core import EndpointDesc, Err, QOS_REALTIME
from bus_frame import (
    E_BAD_ARG,
    E_IO,
    E_NOSPC,
    E_PROTO,
    E_TIMEOUT,
    E_TRANSPORT,
    E_UNSUPPORTED,
)

EP_ID = 0x0001_0005
CAP_MAILBOX = 1 << 0
CAP_SHM = 1 << 1
CAP_IRQ = 1 << 2

OP_MB_SEND = 1
OP_MB_READ = 2
OP_MB_ACK = 3
OP_WAIT_IRQ = 4
OP_SHM_WRITE = 5
OP_SHM_READ = 6
OP_SHM_INFO = 7
OP_STAT = 8

UNITS = 3
BOXES = 8
MAILBOX_SIZE = 36
SHM_SIZE = 32 * 1024
IRQ_TX = 1
IRQ_ACK = 2
IRQ_NAMES = {IRQ_TX: "tx", IRQ_ACK: "ack"}


class IpcuError(Exception):
    code = E_TRANSPORT


class IpcuTimeout(IpcuError):
    code = E_TIMEOUT


@dataclass(frozen=True)
class Irq:
    kind: int
    unit: int
    box: int
    seq: int
    ts_ns: int


class IpcuSim:
    """主机替身：邮箱数组 + 共享内存 + 队列化中断。"""

    def __init__(self, ack_delay: float = 0.0005):
        self.ack_delay = ack_delay
        self._lock = threading.RLock()
        self._boxes = [[None for _ in range(BOXES)] for _ in range(UNITS)]
        self._shm = bytearray(SHM_SIZE)
        self._irq_q: queue.Queue = queue.Queue()
        self._tx_q: queue.Queue = queue.Queue()
        self._seq = 0
        self._running = True
        self.counters = {"sent": 0, "acked": 0, "irq_timeouts": 0,
                         "shm_writes": 0, "shm_reads": 0, "errors": 0}
        self._remote = threading.Thread(target=self._remote_loop,
                                        name="ipcu-remote", daemon=True)
        self._remote.start()

    def _bump(self, key: str):
        with self._lock:
            self.counters[key] += 1

    def _validate(self, unit: int, box: int):
        if not (0 <= unit < UNITS and 0 <= box < BOXES):
            raise IpcuError("unit/box out of range %d/%d" % (unit, box))

    def send(self, unit: int, box: int, src: int, dst: int, data: bytes) -> int:
        self._validate(unit, box)
        if len(data) != MAILBOX_SIZE:
            raise IpcuError("IPCU mailbox must be 36 B")
        with self._lock:
            self._seq += 1
            seq = self._seq
            self._boxes[unit][box] = {
                "src": src, "dst": dst, "seq": seq,
                "data": bytes(data), "ack": 0,
            }
            self.counters["sent"] += 1
        self._irq_q.put(Irq(IRQ_TX, unit, box, seq, time.monotonic_ns()))
        self._tx_q.put((unit, box, seq))
        return seq

    def _remote_loop(self):
        while self._running:
            try:
                unit, box, seq = self._tx_q.get(timeout=0.1)
            except queue.Empty:
                continue
            if unit is None:
                return
            time.sleep(self.ack_delay)
            with self._lock:
                rec = self._boxes[unit][box]
                if rec is None or rec["seq"] != seq:
                    continue
                rec["ack"] = 1
                self.counters["acked"] += 1
            self._irq_q.put(Irq(IRQ_ACK, unit, box, seq, time.monotonic_ns()))

    def read_box(self, unit: int, box: int):
        self._validate(unit, box)
        with self._lock:
            rec = self._boxes[unit][box]
            if rec is None:
                return None
            return dict(rec)

    def ack(self, unit: int, box: int) -> int:
        self._validate(unit, box)
        with self._lock:
            rec = self._boxes[unit][box]
            if rec is None:
                return E_BAD_ARG
            rec["ack"] = 1
            return 0

    def wait_irq(self, timeout: float) -> Irq:
        try:
            return self._irq_q.get(timeout=timeout)
        except queue.Empty:
            self._bump("irq_timeouts")
            raise IpcuTimeout("no IRQ in %.3fs" % timeout)

    def shm_write(self, off: int, data: bytes) -> int:
        if off < 0 or off + len(data) > SHM_SIZE:
            raise IpcuError("shm out of range")
        with self._lock:
            self._shm[off:off + len(data)] = data
            self.counters["shm_writes"] += 1
        return len(data)

    def shm_read(self, off: int, n: int) -> bytes:
        if off < 0 or n < 0 or off + n > SHM_SIZE:
            raise IpcuError("shm out of range")
        with self._lock:
            self.counters["shm_reads"] += 1
            return bytes(self._shm[off:off + n])

    def close(self):
        self._running = False
        self._tx_q.put((None, 0, 0))
        self._remote.join(timeout=0.5)


class AdapterIpcu:
    def __init__(self, sim: IpcuSim | None = None):
        self.sim = sim or IpcuSim()
        self._lock = threading.Lock()
        self.counters = {"send": 0, "read": 0, "ack": 0, "irq": 0,
                         "shm_w": 0, "shm_r": 0, "errors": 0}

    def _bump(self, key: str):
        with self._lock:
            self.counters[key] += 1

    def on_msg(self, msg):
        payload = msg.payload
        if not payload:
            return Err(E_PROTO, b"empty ipcu request")
        op = payload[0]
        try:
            if op == OP_MB_SEND:
                if len(payload) != 41:
                    return Err(E_PROTO, b"MB_SEND needs 41 B")
                unit, box, src, dst = struct.unpack(">BBBB", payload[1:5])
                seq = self.sim.send(unit, box, src, dst, payload[5:41])
                self._bump("send")
                return struct.pack(">II", seq, 0)
            if op == OP_MB_READ:
                if len(payload) != 3:
                    return Err(E_PROTO)
                unit, box = payload[1], payload[2]
                rec = self.sim.read_box(unit, box)
                if rec is None:
                    return Err(E_BAD_ARG, b"empty box")
                self._bump("read")
                return struct.pack(">BBBBI36s", rec["src"], rec["dst"],
                                   rec["ack"], rec["seq"], rec["data"])
            if op == OP_MB_ACK:
                if len(payload) != 3:
                    return Err(E_PROTO)
                self._bump("ack")
                return struct.pack(">I", self.sim.ack(payload[1], payload[2]))
            if op == OP_WAIT_IRQ:
                if len(payload) != 3:
                    return Err(E_PROTO)
                (timeout_ms,) = struct.unpack(">H", payload[1:3])
                irq = self.sim.wait_irq(timeout_ms / 1000.0)
                self._bump("irq")
                return struct.pack(">BBBIQ", irq.kind, irq.unit, irq.box,
                                   irq.seq, irq.ts_ns)
            if op == OP_SHM_WRITE:
                if len(payload) < 7:
                    return Err(E_PROTO)
                off, n = struct.unpack(">IH", payload[1:7])
                data = payload[7:]
                if len(data) != n:
                    return Err(E_PROTO, b"shm len mismatch")
                self._bump("shm_w")
                return struct.pack(">I", self.sim.shm_write(off, data))
            if op == OP_SHM_READ:
                if len(payload) != 7:
                    return Err(E_PROTO)
                off, n = struct.unpack(">IH", payload[1:7])
                self._bump("shm_r")
                return self.sim.shm_read(off, n)
            if op == OP_SHM_INFO:
                return struct.pack(">I", SHM_SIZE)
            if op == OP_STAT:
                c = self.sim.counters
                return struct.pack(">IIII", c["sent"], c["acked"],
                                   c["shm_writes"], c["shm_reads"])
            return Err(E_UNSUPPORTED, ("unknown ipcu op %d" % op).encode())
        except IpcuTimeout as exc:
            self._bump("errors")
            return Err(E_TIMEOUT, str(exc).encode())
        except IpcuError as exc:
            self._bump("errors")
            msg = str(exc)
            code = E_BAD_ARG if "range" in msg else E_TRANSPORT
            return Err(code, msg.encode())


def install(bus, sim: IpcuSim | None = None, ep_id: int = EP_ID) -> AdapterIpcu:
    adapter = AdapterIpcu(sim)
    desc = EndpointDesc(
        id=ep_id,
        version=(1, 0),
        caps=CAP_MAILBOX | CAP_SHM | CAP_IRQ,
        qos_class=QOS_REALTIME,
        mtu=4096,
        on_msg=adapter.on_msg,
        name="ipcu_proxy",
        handler_timeout=70.0,   # WAIT_IRQ 最长 65 s；watchdog 只兜底
    )
    bus.register(desc)
    return adapter
