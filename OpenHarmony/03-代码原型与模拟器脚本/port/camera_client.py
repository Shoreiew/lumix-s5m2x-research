"""camera_client.py — 相机服务客户端：四个高层 API。

分层约定（硬要求）：

* 本文件**不出现**设备节点路径与 ioctl 号（它们只在 ``transport_*`` 里，本文件由
  ``run_tests.py`` 的 T0 静态检查强制）；也不 ``import`` 任何 ``transport_*`` 模块。
  传输实现由 ``devices.json`` 的 ``transports`` 段声明，运行期用 ``importlib`` 加载。
  因此**新增设备、甚至新增传输，都不改本文件**。
* 四条 API 只做"RPC 方言"（总线请求头 + 传输端点的 op 码）与结果包装；
  协议字节序、记录布局、长度上限全部留在 ``transport_*``。

两条执行路径共用同一份分发代码：

* 有总线（``bus=BusCore``）：请求发到设备端点，响应回到 caller 端点，按 ``seq`` 匹配
  （与 prototype ``demo.py`` 的 Client 同构）。
* 无总线（``bus=None``）：直接调用设备端点的 ``on_msg``，用于离线单测。

API：

======================  ==================================================
``send_control``        ICC 写：``type`` + **不透明**载荷（32 B 业务结构未还原，399 §5.2 ◇）
``recv_event``          ICC 读：拿到载荷，``type_known`` 可能为 False（◆ 驱动剥头）
``read_liveview_frame`` exmem 环：按索引取一条 172 B 记录并交给传输层解析
``read_status``         各设备传输层健康度（不含未还原的业务语义）
======================  ==================================================
"""


from __future__ import annotations

import _bootstrap  # noqa: F401,E402  把 ../prototype 加入 sys.path，复用 busd 而不改它

import importlib
import struct
import threading
import time

from bus_core import EndpointDesc, Err as BusErr, Reply as BusReply
from bus_frame import (
    E_BAD_ARG,
    E_FAULT,
    E_NOT_FOUND,
    E_PROTO,
    E_TIMEOUT,
    TYPE_CMD,
    TYPE_ERR,
    error_name,
    parse_error_payload,
)
from device_config import ConfigError, DeviceSpec, build_transport

#: RPC 请求头：op u8 | flags u8 | arg_len u16（与 prototype/adapter_link.py 同构）
OP_HDR = struct.Struct(">BBH")
OP_HDR_SIZE = OP_HDR.size

#: 各传输端点约定的 op 码（权威定义在各自 transport 模块里）
OP_ICC_SEND, OP_ICC_RECV, OP_ICC_STATUS = 3, 4, 5
OP_ICSM_GET_BLOCK, OP_ICSM_MAP, OP_ICSM_STATUS = 1, 3, 4
OP_EXMEM_MAP, OP_EXMEM_READ_RECORD, OP_EXMEM_STATUS = 1, 2, 4

ROLE_LIVEVIEW = "liveview"
ROLE_CONTROL = "control"
ROLE_STATUS = "status"


class CameraError(Exception):
    """面向调用方的错误。``code`` 是统一错误码，``detail`` 是文本。"""

    def __init__(self, code: int, detail: str = ""):
        super().__init__("%s: %s" % (error_name(code), detail) if detail else error_name(code))
        self.code = int(code)
        self.detail = detail


class _DirectMsg:
    """无总线路径下模仿 ``bus_core.Message`` 的最小视图。"""

    __slots__ = ("seq", "payload", "src", "dst", "type", "flags", "ver")

    def __init__(self, seq: int, payload: bytes):
        self.seq = int(seq)
        self.payload = bytes(payload)
        self.src = 0
        self.dst = 0
        self.type = TYPE_CMD
        self.flags = 0
        self.ver = 0x10


class CameraClient:
    def __init__(self, config, bus=None, driver_factory=None, timeout: float = 1.0, log=None):
        self.config = config
        self.bus = bus
        self.driver_factory = driver_factory
        self.timeout = float(timeout)
        self.log = log or (lambda text: None)
        self.transports = {}
        self.specs = {}
        self.endpoints = {}
        self._replies = {}
        self._cv = threading.Condition(threading.Lock())
        self._seq = 0
        self._cursor = {}
        self._mapped = set()
        self._ring_slots = {}
        self._va = 0
        self.opened = False
        self.stats = {"calls": 0, "errors": 0, "bus_calls": 0, "direct_calls": 0,
                      "frames": 0, "controls": 0}

    # -- 生命周期 ----------------------------------------------------------
    def open(self) -> "CameraClient":
        if self.opened:
            return self
        for spec in self.config.devices:
            tspec = self.config.transport_for(spec.kind)
            driver = self.driver_factory(spec, tspec) if self.driver_factory else None
            transport = build_transport(self.config, spec, driver)
            opener = getattr(transport, "open", None)
            if callable(opener):
                opener()
            self.transports[spec.name] = transport
            self.specs[spec.name] = spec
            self._cursor[spec.name] = 0
            self.endpoints[spec.name] = tspec.import_endpoint()(transport)
            self.log("设备 %-14s kind=%-5s ep=0x%08x qos=%-8s 已打开"
                     % (spec.name, spec.kind, spec.endpoint_id, spec.qos))
        if self.bus is not None:
            self._install_on_bus()
        self.opened = True
        return self

    def _install_on_bus(self):
        self.bus.register(EndpointDesc(
            id=self.config.caller_id, version=(1, 0), caps=0, qos_class="realtime",
            mtu=4096, on_msg=self._on_reply, name="camera-client",
            queue_cap=4096, handler_timeout=2.0))
        for spec in self.config.devices:
            self.bus.register(EndpointDesc(
                id=spec.endpoint_id, version=spec.version, caps=spec.caps,
                qos_class=spec.qos, mtu=spec.mtu,
                on_msg=self.endpoints[spec.name].on_msg, name=spec.name,
                handler_timeout=2.0))
            self.log("注册端点 0x%08x %-14s mtu=%d" % (spec.endpoint_id, spec.name, spec.mtu))

    def close(self):
        if self.bus is not None and self.opened:
            for spec in self.config.devices:
                try:
                    self.bus.unregister(spec.endpoint_id)
                except Exception:  # noqa: BLE001
                    pass
            try:
                self.bus.unregister(self.config.caller_id)
            except Exception:  # noqa: BLE001
                pass
        for transport in self.transports.values():
            closer = getattr(transport, "close", None)
            if callable(closer):
                try:
                    closer()
                except Exception:  # noqa: BLE001
                    pass
        self.opened = False

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()
        return False

    # -- 总线回调 ----------------------------------------------------------
    def _on_reply(self, msg):
        with self._cv:
            self._replies[msg.seq] = msg
            self._cv.notify_all()
        return None

    # -- 调用核心 ----------------------------------------------------------
    def _next_seq(self) -> int:
        with self._cv:
            self._seq = (self._seq + 1) & 0xFFFFFFFF or 1
            return self._seq

    def call(self, device: str, op: int, args: bytes = b"",
             timeout: float | None = None) -> bytes:
        """发一条 RPC 并等结果。返回响应载荷；失败抛 ``CameraError``。"""
        spec = self.specs.get(device)
        if spec is None:
            raise CameraError(E_NOT_FOUND, "未声明设备 %r" % (device,))
        seq = self._next_seq()
        payload = OP_HDR.pack(op, 0, len(args)) + bytes(args)
        self.stats["calls"] += 1
        if self.bus is None:
            self.stats["direct_calls"] += 1
            return self._consume(self.endpoints[device].on_msg(_DirectMsg(seq, payload)))
        self.stats["bus_calls"] += 1
        result = self.bus.send(self.config.caller_id, spec.endpoint_id, TYPE_CMD, payload,
                               seq=seq, backpressure="block",
                               timeout=max(0.05, timeout or self.timeout))
        if not result.ok:
            self.stats["errors"] += 1
            raise CameraError(result.status, "总线发送失败 dst=0x%08x" % spec.endpoint_id)
        deadline = time.monotonic() + (timeout or self.timeout)
        with self._cv:
            while True:
                msg = self._replies.pop(seq, None)
                if msg is not None:
                    break
                remain = deadline - time.monotonic()
                if remain <= 0:
                    self.stats["errors"] += 1
                    raise CameraError(E_TIMEOUT, "等响应超时 %r op=%d" % (device, op))
                self._cv.wait(min(remain, 0.05))
        if msg.type == TYPE_ERR:
            code, detail = parse_error_payload(msg.payload)
            self.stats["errors"] += 1
            raise CameraError(code, detail.decode("utf-8", "replace"))
        return msg.payload

    def _consume(self, result) -> bytes:
        if isinstance(result, BusErr):
            self.stats["errors"] += 1
            raise CameraError(result.code, bytes(result.detail).decode("utf-8", "replace"))
        if isinstance(result, BusReply):
            return bytes(result.payload)
        if isinstance(result, (bytes, bytearray, memoryview)):
            return bytes(result)
        if isinstance(result, int):
            self.stats["errors"] += 1
            raise CameraError(result, "设备返回错误码")
        raise CameraError(E_FAULT, "设备未返回结果")

    # -- API 1：发控制 -----------------------------------------------------
    def send_control(self, payload: bytes, device: str | None = None,
                     msg_type: int | None = None) -> int:
        """向控制类设备写一条 ICC 消息。

        ``payload`` 是**不透明字节**：399 §5.2 明确 psm 的 RTOS 命令号/结构体语义
        没有还原（◇/○），本层不拆字段、不猜命令码。``msg_type`` 缺省取设备配置里的
        ``params.msg_type``（nwa=0x8001 / usbd=0x1 / uha=0x2，◆ 399 §3.1）。
        """
        spec = self._pick(device, ROLE_CONTROL)
        mtype = spec.settings.get("msg_type", 0) if msg_type is None else int(msg_type)
        if not (0 <= int(mtype) <= 0xFFFF):
            raise CameraError(E_BAD_ARG, "msg_type 0x%x 超出 u16" % int(mtype))
        body = bytes(payload)
        args = struct.pack(">HI", int(mtype), len(body)) + body
        raw = self.call(spec.name, OP_ICC_SEND, args)
        self.stats["controls"] += 1
        return struct.unpack(">I", raw[:4])[0] if len(raw) >= 4 else 0

    # -- API 2：收事件 -----------------------------------------------------
    def recv_event(self, device: str | None = None, timeout_ms: int | None = None) -> dict:
        """读一条 ICC 消息。``type_known`` 为 False 时 ``type`` 无意义（◆ 驱动剥头）。"""
        spec = self._pick(device, ROLE_CONTROL)
        tmo = int(spec.settings.get("timeout_ms", 200)) if timeout_ms is None else int(timeout_ms)
        raw = self.call(spec.name, OP_ICC_RECV, struct.pack(">I", tmo),
                        timeout=tmo / 1000.0 + 1.0)
        if len(raw) < 7:
            raise CameraError(E_PROTO, "ICC 响应短于 7 B")
        known, mtype, length = struct.unpack(">BHI", raw[:7])
        body = raw[7:]
        if len(body) != length:
            raise CameraError(E_PROTO, "ICC 响应长度不符 %d != %d" % (len(body), length))
        return {"type_known": bool(known), "type": mtype if known else None,
                "payload": body, "len": len(body)}

    # -- API 3：读实时取景帧 ------------------------------------------------
    def read_liveview_frame(self, device: str | None = None, index: int | None = None):
        """取一条 172 B 记录并交给传输层解析（160 B 不透明，不解释）。

        首次调用自动按配置里的 RingBufInfo 完成"按 PA 映射"。
        """
        spec = self._pick(device, ROLE_LIVEVIEW)
        name = spec.name
        if name not in self._mapped:
            self._map_ring(spec)
        slots = self._ring_slots[name]
        idx = self._cursor[name] if index is None else int(index)
        if not (0 <= idx < slots):
            raise CameraError(E_BAD_ARG, "index %d 超出环槽数 %d" % (idx, slots))
        raw = self.call(name, OP_EXMEM_READ_RECORD, struct.pack(">I", idx))
        self._cursor[name] = (idx + 1) % slots
        self.stats["frames"] += 1
        return self._parse(spec, raw, idx)

    def _map_ring(self, spec: DeviceSpec):
        info = spec.settings.get("ring_info")
        if not isinstance(info, dict):
            raise ConfigError("devices(%s).settings.ring_info" % spec.name,
                              "缺少 RingBufInfo（离线演示用配置注入；真机由 psm 事件下发，399 §5.1 ◇）")
        pa = info["pa"]
        args = struct.pack("<IIQ", int(info.get("unknown", 0)), int(info["size"]),
                           int(pa, 0) if isinstance(pa, str) else int(pa))
        raw = self.call(spec.name, OP_EXMEM_MAP, args)
        if len(raw) < 12:
            raise CameraError(E_PROTO, "映射响应短于 12 B")
        self._va, self._ring_slots[spec.name] = struct.unpack(">QI", raw[:12])
        self._mapped.add(spec.name)
        self.log("映射环 %-14s VA=0x%x 槽数=%d"
                 % (spec.name, self._va, self._ring_slots[spec.name]))

    def _parse(self, spec: DeviceSpec, raw: bytes, index: int | None = None):
        tspec = self.config.transport_for(spec.kind)
        if not tspec.parser:
            return raw
        module = importlib.import_module(tspec.module)
        try:
            parser = getattr(module, tspec.parser)
        except AttributeError:
            raise ConfigError("transports.%s.parser" % spec.kind,
                              "模块 %s 里没有 %r" % (tspec.module, tspec.parser)) from None
        try:
            return parser(raw, index) if index is not None else parser(raw)
        except Exception as exc:  # noqa: BLE001 - 传输层异常统一折成 CameraError
            self.stats["errors"] += 1
            raise CameraError(getattr(exc, "code", E_PROTO),
                              getattr(exc, "detail", "") or str(exc)) from None

    # -- API 4：读状态（传输层健康度）--------------------------------------
    def read_status(self) -> dict:
        out = {"caller": "0x%08x" % self.config.caller_id, "bus": self.bus is not None,
               "devices": {}, "stats": dict(self.stats)}
        for spec in self.config.devices:
            op = {"icc": OP_ICC_STATUS, "icsm": OP_ICSM_STATUS,
                  "exmem": OP_EXMEM_STATUS}.get(spec.kind)
            if op is None:
                out["devices"][spec.name] = "SKIP 未知 kind"
                continue
            try:
                out["devices"][spec.name] = self.call(spec.name, op).decode("ascii", "replace")
            except CameraError as exc:
                out["devices"][spec.name] = "ERR %s" % exc
        return out

    # -- 辅助 --------------------------------------------------------------
    def _pick(self, device: str | None, role: str) -> DeviceSpec:
        if device is not None:
            spec = self.specs.get(device)
            if spec is None:
                raise CameraError(E_NOT_FOUND, "未声明设备 %r" % (device,))
            return spec
        for spec in self.config.devices:
            if spec.role == role:
                return spec
        raise CameraError(E_NOT_FOUND, "没有 role=%r 的设备" % (role,))

    @property
    def endpoint_table(self) -> list:
        return [{"name": s.name, "kind": s.kind, "id": "0x%08x" % s.endpoint_id,
                 "qos": s.qos, "role": s.role, "mtu": s.mtu} for s in self.config.devices]


__all__ = ["CameraClient", "CameraError", "ROLE_LIVEVIEW", "ROLE_CONTROL", "ROLE_STATUS"]
