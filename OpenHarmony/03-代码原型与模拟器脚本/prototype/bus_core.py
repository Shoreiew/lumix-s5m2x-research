"""bus_core.py — busd 核心：注册表 + 消息路由 + QoS 调度 + 故障隔离 + 统计。

设计约束（对应任务书 / 394 §5）：
  * 本文件不出现任何具体设备名；端点由 ``register(desc)`` 动态接入。
  * 消息层在 ``bus_frame``；本文件只做路由、排队、版本闸门、故障处理。
  * 两级排队：总线入口按 QoS 分 realtime / bulk 两条队列（realtime 严格优先），
    每个 endpoint 再有一条有界 mailbox；两条路径都有明确的满队列策略。
  * 每个 endpoint 一个 worker 线程：某个 handler 抛异常/卡死只影响它自己，
    不阻塞 dispatcher，也不影响其它 endpoint 的 mailbox。
  * handler 超时由 watchdog 发现，走“重启”；连续失败达阈值走“摘除（quarantine）”。
  * 统计按 endpoint 记 msg 数、payload/线字节、最大延迟、P99、丢弃、错误、重启。

线程模型::

    caller --send()--> ingress[realtime|bulk] --dispatcher--> ep.mailbox
                                                              |
                                                       ep.worker(1 thread)
                                                              |
                                                        desc.on_msg(msg)

Python 线程无法被强制 kill：handler 卡死时旧线程会残留到它自己返回；核心用
generation 让旧线程的迟到结果失效。真机实现应把 endpoint 放进独立进程/seccomp
沙箱，用 SIGKILL 做硬隔离（见报告 §5）。
"""

from __future__ import annotations

import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field

from bus_frame import (
    E_BACKPRESSURE,
    E_BAD_ARG,
    E_FAULT,
    E_MSG_TOO_LONG,
    E_NO_ROUTE,
    E_PROTO,
    E_TIMEOUT,
    E_UNKNOWN_TYPE,
    E_VERSION,
    FLAG_NO_REPLY,
    FRAME_OVERHEAD,
    Frame,
    FrameError,
    KNOWN_FLAGS,
    KNOWN_TYPES,
    MAX_PAYLOAD,
    TYPE_ERR,
    TYPE_RSP,
    decode_frame,
    encode_frame,
    error_name,
    format_version,
    make_error_payload,
    pack_version,
    parse_version,
    unpack_version,
)

QOS_REALTIME = "realtime"
QOS_BULK = "bulk"
QOS_CLASSES = (QOS_REALTIME, QOS_BULK)


# ---------------------------------------------------------------------------
# 描述符 / 统计
# ---------------------------------------------------------------------------
@dataclass
class EndpointDesc:
    """endpoint 描述符。前 6 个字段是任务书要求的；其余是可选调优项。"""

    id: int
    version: tuple = (1, 0)
    caps: int = 0
    qos_class: str = QOS_BULK
    mtu: int = 4096
    on_msg: object = None
    name: str = ""
    queue_cap: int = 0          # 0 = 用总线按 QoS 的默认值
    handler_timeout: float = 0.0  # 0 = 用总线默认值

    def __post_init__(self):
        if not (0 <= int(self.id) <= 0xFFFFFFFF):
            raise ValueError("endpoint id out of u32")
        self.id = int(self.id)
        self.version = parse_version(self.version)
        self.caps = int(self.caps)
        if self.qos_class not in QOS_CLASSES:
            raise ValueError("qos_class must be one of %r" % (QOS_CLASSES,))
        self.mtu = int(self.mtu)
        if not (0 < self.mtu <= MAX_PAYLOAD):
            raise ValueError("mtu out of range")
        if not callable(self.on_msg):
            raise ValueError("on_msg must be callable")
        self.name = self.name or "ep-%08x" % self.id

    @property
    def version_text(self) -> str:
        return format_version(pack_version(*self.version))


@dataclass
class EndpointStats:
    sent: int = 0
    send_bytes: int = 0
    send_wire_bytes: int = 0
    recv: int = 0
    recv_bytes: int = 0
    recv_wire_bytes: int = 0
    replies: int = 0
    dropped: int = 0
    errors: int = 0
    timeouts: int = 0
    restarts: int = 0
    version_rejects: int = 0
    max_latency_ns: int = 0
    _lat: deque = field(default_factory=lambda: deque(maxlen=200000), repr=False)
    _lock: object = field(default_factory=threading.Lock, repr=False)

    def add_sent(self, payload_len: int):
        with self._lock:
            self.sent += 1
            self.send_bytes += payload_len
            self.send_wire_bytes += payload_len + FRAME_OVERHEAD

    def add_recv(self, payload_len: int, latency_ns: int):
        with self._lock:
            self.recv += 1
            self.recv_bytes += payload_len
            self.recv_wire_bytes += payload_len + FRAME_OVERHEAD
            if latency_ns > self.max_latency_ns:
                self.max_latency_ns = latency_ns
            self._lat.append(int(latency_ns))

    def add_drop(self, n: int = 1):
        with self._lock:
            self.dropped += n

    def add_error(self):
        with self._lock:
            self.errors += 1

    def add_timeout(self):
        with self._lock:
            self.timeouts += 1

    def add_restart(self):
        with self._lock:
            self.restarts += 1

    def add_version_reject(self):
        with self._lock:
            self.version_rejects += 1

    def add_reply(self):
        with self._lock:
            self.replies += 1

    def reset_latency(self):
        with self._lock:
            self._lat.clear()
            self.max_latency_ns = 0

    def percentile_ns(self, q: float) -> int:
        with self._lock:
            if not self._lat:
                return 0
            vals = sorted(self._lat)
        if q <= 0:
            return vals[0]
        if q >= 1:
            return vals[-1]
        idx = int(round(q * (len(vals) - 1)))
        return vals[idx]

    def snapshot(self) -> dict:
        with self._lock:
            lat = sorted(self._lat)
            p50 = lat[int(round(0.50 * (len(lat) - 1)))] if lat else 0
            p99 = lat[int(round(0.99 * (len(lat) - 1)))] if lat else 0
            return {
                "sent": self.sent,
                "send_bytes": self.send_bytes,
                "send_wire_bytes": self.send_wire_bytes,
                "recv": self.recv,
                "recv_bytes": self.recv_bytes,
                "recv_wire_bytes": self.recv_wire_bytes,
                "replies": self.replies,
                "dropped": self.dropped,
                "errors": self.errors,
                "timeouts": self.timeouts,
                "restarts": self.restarts,
                "version_rejects": self.version_rejects,
                "max_latency_us": round(self.max_latency_ns / 1000.0, 3),
                "p50_latency_us": round(p50 / 1000.0, 3),
                "p99_latency_us": round(p99 / 1000.0, 3),
                "latency_samples": len(lat),
            }


# ---------------------------------------------------------------------------
# 消息对象 / 返回值
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Message:
    """交给 handler 的只读消息视图。"""

    src: int
    dst: int
    seq: int
    type: int
    flags: int
    ver: int
    payload: bytes

    @property
    def major(self) -> int:
        return unpack_version(self.ver)[0]

    @property
    def minor(self) -> int:
        return unpack_version(self.ver)[1]

    @property
    def version_text(self) -> str:
        return format_version(self.ver)

    def split_base(self, base_len: int):
        from bus_frame import split_base
        return split_base(self.payload, base_len)

    def reply(self, payload: bytes = b"", type: int = TYPE_RSP) -> "Reply":
        return Reply(payload=bytes(payload), type=type)


@dataclass(frozen=True)
class Reply:
    payload: bytes = b""
    type: int = TYPE_RSP


@dataclass(frozen=True)
class Err:
    code: int
    detail: bytes = b""


@dataclass(frozen=True)
class SendResult:
    status: int
    seq: int = 0
    dropped_oldest: bool = False

    @property
    def ok(self) -> bool:
        return self.status == 0

    @property
    def status_name(self) -> str:
        return error_name(self.status)


# ---------------------------------------------------------------------------
# 内部信封
# ---------------------------------------------------------------------------
@dataclass
class _Envelope:
    frame: Frame
    enqueue_ns: int
    qos: str


# ---------------------------------------------------------------------------
# endpoint 运行时
# ---------------------------------------------------------------------------
class _Endpoint:
    def __init__(self, desc: EndpointDesc, bus: "BusCore"):
        self.desc = desc
        self.bus = bus
        self.stats = EndpointStats()
        self.lock = threading.Lock()
        self.cv = threading.Condition(self.lock)
        self.mailbox: deque = deque()
        self.generation = 0
        self.status = "running"          # running / restarted / quarantined / stopped
        self.quarantined = False
        self.stopped = False
        self.worker = None
        self.handler_active = False
        self.handler_start_ns = 0
        self.current_frame = None
        self.inflight = 0
        self.fail_times: deque = deque()
        self.timeout_count = 0
        self.max_mailbox_depth = 0
        self.last_error = ""
        self.queue_cap = int(desc.queue_cap) or bus.mailbox_cap_for(desc.qos_class)

    def start(self, gen: int):
        t = threading.Thread(
            target=self.bus._endpoint_worker,
            args=(self, gen),
            name="bus-ep-%08x-%d" % (self.desc.id, gen),
            daemon=True,
        )
        self.worker = t
        t.start()

    def enqueue(self, env: _Envelope) -> bool:
        """dispatcher 调用：非阻塞入 mailbox。返回 False 表示丢弃。"""
        with self.cv:
            if self.quarantined or self.stopped:
                return False
            if len(self.mailbox) >= self.queue_cap:
                if env.qos == QOS_REALTIME:
                    # realtime 满：丢新消息，绝不淘汰已经在排队的实时消息
                    self.stats.add_drop(1)
                    self.bus._inc("mailbox_drops")
                    return False
                # bulk 满：淘汰最旧，保住新消息（生产者不被阻塞）
                self.mailbox.popleft()
                self.stats.add_drop(1)
                self.bus._inc("mailbox_drops")
            self.mailbox.append(env)
            if len(self.mailbox) > self.max_mailbox_depth:
                self.max_mailbox_depth = len(self.mailbox)
                self.bus._note_depth("max_mailbox_depth", self.max_mailbox_depth)
            self.cv.notify()
            return True

    def snapshot(self) -> dict:
        with self.cv:
            status = self.status
            depth = len(self.mailbox)
            gen = self.generation
            active = self.handler_active
            inflight = self.inflight
            last_error = self.last_error
        d = self.stats.snapshot()
        d.update({
            "id": self.desc.id,
            "name": self.desc.name,
            "version": self.desc.version_text,
            "qos_class": self.desc.qos_class,
            "caps": self.desc.caps,
            "mtu": self.desc.mtu,
            "status": status,
            "generation": gen,
            "mailbox_depth": depth,
            "mailbox_cap": self.queue_cap,
            "max_mailbox_depth": self.max_mailbox_depth,
            "handler_active": active,
            "inflight": inflight,
            "last_error": last_error,
        })
        return d


# ---------------------------------------------------------------------------
# 总线核心
# ---------------------------------------------------------------------------
class BusCore:
    def __init__(
        self,
        realtime_ingress_cap: int = 4096,
        bulk_ingress_cap: int = 16384,
        realtime_mailbox_cap: int = 1024,
        bulk_mailbox_cap: int = 4096,
        handler_timeout: float = 1.0,
        watchdog_interval: float = 0.01,
        max_failures: int = 3,
        failure_window: float = 2.0,
        max_timeouts: int = 2,
        dispatcher_batch: int = 64,
        worker_batch: int = 64,
        log_size: int = 2000,
    ):
        if realtime_ingress_cap <= 0 or bulk_ingress_cap <= 0:
            raise ValueError("queue caps must be positive")
        self._lock = threading.RLock()
        self._endpoints: dict[int, _Endpoint] = {}
        self._ingress = {QOS_REALTIME: deque(), QOS_BULK: deque()}
        self._ingress_cap = {
            QOS_REALTIME: int(realtime_ingress_cap),
            QOS_BULK: int(bulk_ingress_cap),
        }
        self._mailbox_default = {
            QOS_REALTIME: int(realtime_mailbox_cap),
            QOS_BULK: int(bulk_mailbox_cap),
        }
        self._ingress_cv = threading.Condition(self._lock)
        self._running = True
        self._seq = 0
        self._handler_timeout = float(handler_timeout)
        self._watchdog_interval = float(watchdog_interval)
        self._max_failures = int(max_failures)
        self._failure_window = float(failure_window)
        self._max_timeouts = int(max_timeouts)
        self._dispatcher_batch = int(dispatcher_batch)
        self._worker_batch = int(worker_batch)
        self._metrics = Counter()
        self._metrics_lock = threading.Lock()
        self._log = deque(maxlen=int(log_size))
        self._log_lock = threading.Lock()
        self._max_ingress_depth = 0
        self._max_ingress_qos = {QOS_REALTIME: 0, QOS_BULK: 0}
        self._max_mailbox_depth = 0
        self._dispatch_inflight = 0
        self._start_mono = time.monotonic_ns()
        self._dispatcher = threading.Thread(
            target=self._dispatcher_loop, name="bus-dispatcher", daemon=True
        )
        self._dispatcher.start()
        self._watchdog = threading.Thread(
            target=self._watchdog_loop, name="bus-watchdog", daemon=True
        )
        self._watchdog.start()
        self._log_msg("bus started")

    # -- 基本配置 ---------------------------------------------------------
    def mailbox_cap_for(self, qos: str) -> int:
        return self._mailbox_default[qos]

    def _inc(self, key: str, n: int = 1):
        with self._metrics_lock:
            self._metrics[key] += n

    def _note_depth(self, key: str, value: int):
        with self._metrics_lock:
            if value > self._metrics[key]:
                self._metrics[key] = value

    def _log_msg(self, text: str):
        with self._log_lock:
            self._log.append("%d %s" % (time.monotonic_ns(), text))

    def logs(self):
        with self._log_lock:
            return list(self._log)

    # -- 注册 / 注销 -------------------------------------------------------
    def register(self, desc: EndpointDesc) -> int:
        if not isinstance(desc, EndpointDesc):
            raise TypeError("register expects EndpointDesc")
        with self._lock:
            if desc.id in self._endpoints:
                raise ValueError("endpoint 0x%08x already registered" % desc.id)
            ep = _Endpoint(desc, self)
            ep.generation = 1
            ep.start(ep.generation)
            self._endpoints[desc.id] = ep
        self._inc("registrations")
        self._log_msg("register %s id=0x%08x qos=%s ver=%s" %
                      (desc.name, desc.id, desc.qos_class, desc.version_text))
        return desc.id

    def unregister(self, ep_id: int) -> bool:
        with self._lock:
            ep = self._endpoints.pop(ep_id, None)
        if ep is None:
            return False
        with ep.cv:
            ep.stopped = True
            ep.status = "stopped"
            ep.generation += 1
            dropped = len(ep.mailbox)
            ep.mailbox.clear()
            if dropped:
                ep.stats.add_drop(dropped)
            ep.cv.notify_all()
        if ep.worker is not None:
            ep.worker.join(timeout=0.2)
        self._inc("unregistrations")
        self._log_msg("unregister id=0x%08x dropped=%d" % (ep_id, dropped))
        return True

    def has_endpoint(self, ep_id: int) -> bool:
        with self._lock:
            return ep_id in self._endpoints

    def list_endpoints(self):
        with self._lock:
            eps = list(self._endpoints.values())
        return [ep.snapshot() for ep in sorted(eps, key=lambda e: e.desc.id)]

    # -- 发送 / 注入 -------------------------------------------------------
    def _alloc_seq(self) -> int:
        with self._lock:
            self._seq = (self._seq + 1) & 0xFFFFFFFF
            if self._seq == 0:
                self._seq = 1
            return self._seq

    def _ingress_depth(self) -> int:
        return len(self._ingress[QOS_REALTIME]) + len(self._ingress[QOS_BULK])

    def _enqueue_ingress(self, env: _Envelope, mode: str, timeout: float) -> SendResult:
        qos = env.qos
        q = self._ingress[qos]
        cap = self._ingress_cap[qos]
        deadline = None
        if mode == "block" and timeout and timeout > 0:
            deadline = time.monotonic() + timeout
        with self._ingress_cv:
            while True:
                if not self._running:
                    return SendResult(E_BACKPRESSURE, env.frame.seq)
                if len(q) < cap:
                    q.append(env)
                    depth = self._ingress_depth()
                    if depth > self._max_ingress_depth:
                        self._max_ingress_depth = depth
                        self._note_depth("max_ingress_depth", depth)
                    if len(q) > self._max_ingress_qos[qos]:
                        self._max_ingress_qos[qos] = len(q)
                        self._note_depth("max_%s_ingress_depth" % qos, len(q))
                    self._ingress_cv.notify_all()
                    return SendResult(0, env.frame.seq)
                if mode == "drop_oldest":
                    old = q.popleft()
                    old_ep = self._endpoints.get(old.frame.dst)
                    if old_ep is not None:
                        old_ep.stats.add_drop(1)
                    self._inc("ingress_drops")
                    q.append(env)
                    self._ingress_cv.notify_all()
                    return SendResult(0, env.frame.seq, dropped_oldest=True)
                if mode == "block":
                    if deadline is None:
                        self._ingress_cv.wait(0.05)
                    else:
                        remain = deadline - time.monotonic()
                        if remain <= 0:
                            self._inc("ingress_backpressure")
                            return SendResult(E_BACKPRESSURE, env.frame.seq)
                        self._ingress_cv.wait(min(remain, 0.05))
                    continue
                # drop_new
                self._inc("ingress_backpressure")
                return SendResult(E_BACKPRESSURE, env.frame.seq)

    def _check_frame(self, frame: Frame) -> tuple[int, str]:
        """路由前的公共校验。返回 (status, detail)；0 表示可入队。"""
        if frame.type not in KNOWN_TYPES:
            self._inc("unknown_type_drops")
            return E_UNKNOWN_TYPE, "unknown type %d" % frame.type
        if frame.flags & ~KNOWN_FLAGS:
            self._inc("unknown_flag_bits")
        with self._lock:
            ep = self._endpoints.get(frame.dst)
        if ep is None:
            self._inc("no_route_drops")
            return E_NO_ROUTE, "dst 0x%08x not registered" % frame.dst
        emajor, _ = ep.desc.version
        if frame.major > emajor:
            ep.stats.add_version_reject()
            self._inc("version_rejects")
            return E_VERSION, "frame v%s > endpoint v%s" % (
                frame.version_text, ep.desc.version_text)
        if len(frame.payload) > ep.desc.mtu:
            self._inc("oversize_drops")
            return E_MSG_TOO_LONG, "payload %d > mtu %d" % (
                len(frame.payload), ep.desc.mtu)
        return 0, ""

    def _emit_error(self, frame: Frame, code: int, detail: bytes = b""):
        """由目的端回一个 ERR 帧给源端；源端未注册则静默丢弃。"""
        with self._lock:
            src_ep = self._endpoints.get(frame.src)
            dst_ep = self._endpoints.get(frame.dst)
        if src_ep is None or dst_ep is None:
            return
        payload = make_error_payload(code, detail)
        errmajor, errminor = src_ep.desc.version
        try:
            raw = encode_frame(
                src=frame.dst, dst=frame.src, seq=frame.seq, type=TYPE_ERR,
                payload=payload, version=(errmajor, errminor),
            )
            ef = decode_frame(raw)
        except FrameError:
            return
        env = _Envelope(ef, time.perf_counter_ns(), src_ep.desc.qos_class)
        self._enqueue_ingress(env, "drop_new", 0.0)

    def inject(self, raw: bytes, backpressure: str = "drop_new", timeout: float = 0.0) -> SendResult:
        """从字节流注入一帧（真实驱动/测试 fuzz 用）。"""
        try:
            frame = decode_frame(raw)
        except FrameError as e:
            self._inc("decode_errors")
            self._inc("decode_" + error_name(e.code))
            return SendResult(e.code, 0)
        status, detail = self._check_frame(frame)
        if status != 0:
            if status in (E_VERSION, E_MSG_TOO_LONG):
                self._emit_error(frame, status, detail.encode("utf-8"))
            return SendResult(status, frame.seq)
        return self._submit(frame, backpressure=backpressure, timeout=timeout)

    def send(
        self,
        src: int,
        dst: int,
        type: int = 1,
        payload: bytes = b"",
        flags: int = 0,
        version=None,
        seq: int = 0,
        backpressure: str = "",
        timeout: float = 0.0,
    ) -> SendResult:
        if not isinstance(payload, (bytes, bytearray, memoryview)):
            return SendResult(E_BAD_ARG)
        payload = bytes(payload)
        with self._lock:
            src_ep = self._endpoints.get(src)
            dst_ep = self._endpoints.get(dst)
        if dst_ep is None:
            self._inc("no_route_drops")
            return SendResult(E_NO_ROUTE)
        if len(payload) > dst_ep.desc.mtu:
            self._inc("oversize_drops")
            return SendResult(E_MSG_TOO_LONG)
        if src_ep is not None and len(payload) > src_ep.desc.mtu:
            self._inc("oversize_drops")
            return SendResult(E_MSG_TOO_LONG)
        if version is None:
            version = src_ep.desc.version if src_ep is not None else (1, 0)
        if seq == 0:
            seq = self._alloc_seq()
        try:
            raw = encode_frame(src=src, dst=dst, seq=seq, type=type,
                               payload=payload, flags=flags, version=version)
            frame = decode_frame(raw)
        except FrameError as e:
            self._inc("send_encode_errors")
            return SendResult(e.code, seq)
        status, detail = self._check_frame(frame)
        if status != 0:
            if status in (E_VERSION, E_MSG_TOO_LONG):
                self._emit_error(frame, status, detail.encode("utf-8"))
            return SendResult(status, seq)
        if src_ep is not None:
            src_ep.stats.add_sent(len(payload))
        self._inc("sends")
        self._inc("send_bytes", len(payload))
        mode = backpressure or ("block" if dst_ep.desc.qos_class == QOS_REALTIME
                                else "drop_oldest")
        wait = timeout
        if not wait and mode == "block" and dst_ep.desc.qos_class == QOS_REALTIME:
            wait = 0.002
        status = self._enqueue_ingress(
            _Envelope(frame, time.perf_counter_ns(), dst_ep.desc.qos_class),
            mode, wait)
        return status

    def _submit(self, frame: Frame, backpressure: str = "drop_new",
                timeout: float = 0.0) -> SendResult:
        with self._lock:
            dst_ep = self._endpoints.get(frame.dst)
            src_ep = self._endpoints.get(frame.src)
        if dst_ep is None:
            self._inc("no_route_drops")
            return SendResult(E_NO_ROUTE, frame.seq)
        if src_ep is not None:
            src_ep.stats.add_sent(len(frame.payload))
        self._inc("injects")
        mode = backpressure or ("block" if dst_ep.desc.qos_class == QOS_REALTIME
                                else "drop_oldest")
        wait = timeout
        if not wait and mode == "block" and dst_ep.desc.qos_class == QOS_REALTIME:
            wait = 0.002
        return self._enqueue_ingress(
            _Envelope(frame, time.perf_counter_ns(), dst_ep.desc.qos_class),
            mode, wait)

    # -- dispatcher --------------------------------------------------------
    def _dispatcher_loop(self):
        while True:
            with self._ingress_cv:
                while self._running and not self._ingress[QOS_REALTIME] and not self._ingress[QOS_BULK]:
                    self._ingress_cv.wait(0.05)
                if not self._running:
                    return
                qos = QOS_REALTIME if self._ingress[QOS_REALTIME] else QOS_BULK
                q = self._ingress[qos]
                batch = []
                for _ in range(self._dispatcher_batch):
                    if not q:
                        break
                    batch.append(q.popleft())
                self._dispatch_inflight += len(batch)
                self._ingress_cv.notify_all()
            try:
                for env in batch:
                    with self._lock:
                        ep = self._endpoints.get(env.frame.dst)
                    if ep is None:
                        continue
                    if not ep.enqueue(env):
                        self._inc("delivery_drops")
            finally:
                with self._ingress_cv:
                    self._dispatch_inflight -= len(batch)
                    self._ingress_cv.notify_all()

    # -- endpoint worker ---------------------------------------------------
    def _endpoint_worker(self, ep: _Endpoint, gen: int):
        while True:
            with ep.cv:
                while (not ep.stopped and ep.generation == gen and not ep.mailbox):
                    ep.cv.wait(0.1)
                if ep.stopped or ep.generation != gen:
                    return
                batch = []
                for _ in range(self._worker_batch):
                    if not ep.mailbox:
                        break
                    batch.append(ep.mailbox.popleft())
                ep.inflight += len(batch)
            for i, env in enumerate(batch):
                if ep.stopped or ep.generation != gen:
                    with ep.cv:
                        ep.inflight = max(0, ep.inflight - (len(batch) - i))
                    return
                try:
                    self._process_one(ep, env, gen)
                finally:
                    with ep.cv:
                        ep.inflight = max(0, ep.inflight - 1)

    def _process_one(self, ep: _Endpoint, env: _Envelope, gen: int):
        frame = env.frame
        now = time.perf_counter_ns()
        with ep.cv:
            if ep.stopped or ep.generation != gen or ep.quarantined:
                return
            ep.handler_active = True
            ep.handler_start_ns = now
            ep.current_frame = frame
        msg = Message(
            src=frame.src, dst=frame.dst, seq=frame.seq, type=frame.type,
            flags=frame.flags, ver=frame.ver, payload=frame.payload,
        )
        result = None
        try:
            result = ep.desc.on_msg(msg)
        except Exception as exc:  # noqa: BLE001 - 隔离所有 handler 异常
            self._handle_handler_error(ep, gen, exc, frame)
            return
        finally:
            with ep.cv:
                if ep.generation == gen:
                    ep.handler_active = False
                    ep.current_frame = None
        latency = time.perf_counter_ns() - env.enqueue_ns
        ep.stats.add_recv(len(frame.payload), latency)
        self._inc("delivered")
        self._inc("delivered_bytes", len(frame.payload))
        if result is None:
            return
        if isinstance(result, Err):
            self._reply(ep, frame, result.code, bytes(result.detail), TYPE_ERR, gen)
        elif isinstance(result, Reply):
            self._reply(ep, frame, 0, bytes(result.payload), result.type, gen)
        elif isinstance(result, (bytes, bytearray, memoryview)):
            self._reply(ep, frame, 0, bytes(result), TYPE_RSP, gen)
        elif isinstance(result, int):
            self._reply(ep, frame, int(result), b"", TYPE_ERR, gen)
        else:
            self._handle_handler_error(ep, gen, TypeError("bad handler return %r" % (type(result),)))

    def _reply(self, ep: _Endpoint, req: Frame, code: int, payload: bytes,
               rtype: int, gen: int):
        if req.flags & FLAG_NO_REPLY:
            return
        if code:
            payload = make_error_payload(code, payload)
            rtype = TYPE_ERR
        else:
            rtype = rtype or TYPE_RSP
        with ep.cv:
            if ep.generation != gen or ep.stopped:
                return
        # 响应沿用请求的版本，保证老客户端能解；seq 复用请求 seq。
        with self._lock:
            src_ep = self._endpoints.get(req.src)
        if src_ep is None:
            self._inc("reply_no_route")
            return
        try:
            raw = encode_frame(
                src=req.dst, dst=req.src, seq=req.seq, type=rtype,
                payload=payload, version=unpack_version(req.ver),
            )
            rframe = decode_frame(raw)
        except FrameError:
            return
        ep.stats.add_reply()
        ep.stats.add_sent(len(payload))
        self._inc("replies")
        self._enqueue_ingress(
            _Envelope(rframe, time.perf_counter_ns(), src_ep.desc.qos_class),
            "drop_oldest", 0.0,
        )

    # -- 故障处理 ----------------------------------------------------------
    def _handle_handler_error(self, ep: _Endpoint, gen: int, exc: Exception,
                              frame: Frame | None = None):
        ep.stats.add_error()
        self._inc("handler_errors")
        now = time.monotonic()
        action = ""
        with ep.cv:
            if ep.generation != gen:
                return
            ep.handler_active = False
            ep.current_frame = None
            ep.last_error = "%s: %s" % (type(exc).__name__, exc)
            ep.fail_times.append(now)
            while ep.fail_times and now - ep.fail_times[0] > self._failure_window:
                ep.fail_times.popleft()
            n = len(ep.fail_times)
            self._log_msg("handler error id=0x%08x gen=%d n=%d: %s" %
                          (ep.desc.id, gen, n, ep.last_error))
            if n >= self._max_failures:
                self._quarantine_locked(ep, "exceptions=%d/%ds" % (n, self._failure_window))
                action = "quarantine"
            else:
                self._restart_locked(ep, "handler-exception")
                action = "restart"
        if frame is not None:
            self._emit_error(frame, E_FAULT,
                             ("%s: %s" % (action, ep.last_error)).encode("utf-8"))

    def _restart_locked(self, ep: _Endpoint, reason: str):
        """在持有 ep.cv 时调用：作废旧 generation，清空 mailbox，起新 worker。"""
        if ep.quarantined or ep.stopped:
            return
        dropped = len(ep.mailbox)
        ep.mailbox.clear()
        if dropped:
            ep.stats.add_drop(dropped)
        old_gen = ep.generation
        ep.generation += 1
        new_gen = ep.generation
        ep.status = "restarted"
        ep.handler_active = False
        ep.current_frame = None
        ep.stats.add_restart()
        self._inc("restarts")
        self._log_msg("restart id=0x%08x %d->%d reason=%s" %
                      (ep.desc.id, old_gen, new_gen, reason))
        ep.cv.notify_all()
        ep.start(new_gen)

    def _quarantine_locked(self, ep: _Endpoint, reason: str):
        dropped = len(ep.mailbox)
        ep.mailbox.clear()
        if dropped:
            ep.stats.add_drop(dropped)
        ep.quarantined = True
        ep.status = "quarantined"
        ep.generation += 1
        ep.handler_active = False
        ep.current_frame = None
        self._inc("quarantined")
        self._log_msg("quarantine id=0x%08x reason=%s" % (ep.desc.id, reason))
        ep.cv.notify_all()

    def _watchdog_loop(self):
        while self._running:
            time.sleep(self._watchdog_interval)
            now = time.monotonic_ns()
            with self._lock:
                eps = list(self._endpoints.values())
            for ep in eps:
                timeout_ns = int((ep.desc.handler_timeout or self._handler_timeout) * 1e9)
                cur = None
                with ep.cv:
                    if ep.quarantined or ep.stopped or not ep.handler_active:
                        continue
                    if now - ep.handler_start_ns <= timeout_ns:
                        continue
                    cur = ep.current_frame
                    ep.stats.add_timeout()
                    ep.timeout_count += 1
                    self._inc("handler_timeouts")
                    self._log_msg("handler timeout id=0x%08x gen=%d > %.1fms" %
                                  (ep.desc.id, ep.generation, timeout_ns / 1e6))
                    if ep.timeout_count >= self._max_timeouts:
                        self._quarantine_locked(ep, "timeouts=%d" % ep.timeout_count)
                    else:
                        self._restart_locked(ep, "handler-timeout")
                if cur is not None:
                    self._emit_error(cur, E_TIMEOUT, b"handler timeout")

    # -- 排空 / 统计 / 停止 -------------------------------------------------
    def pending(self) -> int:
        with self._ingress_cv:
            n = self._ingress_depth() + self._dispatch_inflight
        with self._lock:
            eps = list(self._endpoints.values())
        for ep in eps:
            with ep.cv:
                n += len(ep.mailbox) + ep.inflight
        return n

    def flush(self, timeout: float = 10.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.pending() == 0:
                return True
            time.sleep(0.0005)
        return self.pending() == 0

    def stats(self) -> dict:
        with self._metrics_lock:
            m = dict(self._metrics)
        with self._ingress_cv:
            ingress = {
                "realtime_depth": len(self._ingress[QOS_REALTIME]),
                "bulk_depth": len(self._ingress[QOS_BULK]),
                "realtime_cap": self._ingress_cap[QOS_REALTIME],
                "bulk_cap": self._ingress_cap[QOS_BULK],
                "max_depth": self._max_ingress_depth,
                "max_realtime_depth": self._max_ingress_qos[QOS_REALTIME],
                "max_bulk_depth": self._max_ingress_qos[QOS_BULK],
            }
        return {
            "uptime_s": round((time.monotonic_ns() - self._start_mono) / 1e9, 3),
            "endpoints": self.list_endpoints(),
            "ingress": ingress,
            "metrics": m,
            "log_tail": self.logs()[-30:],
        }

    def stop(self):
        with self._ingress_cv:
            self._running = False
            self._ingress_cv.notify_all()
        with self._lock:
            eps = list(self._endpoints.values())
        for ep in eps:
            with ep.cv:
                ep.stopped = True
                ep.generation += 1
                ep.cv.notify_all()
        self._dispatcher.join(timeout=1.0)
        self._watchdog.join(timeout=1.0)
        for ep in eps:
            if ep.worker is not None:
                ep.worker.join(timeout=0.2)
        self._log_msg("bus stopped")


__all__ = [
    "QOS_REALTIME", "QOS_BULK", "QOS_CLASSES", "EndpointDesc", "EndpointStats",
    "Message", "Reply", "Err", "SendResult", "BusCore",
]
