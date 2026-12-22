"""device_config.py — 设备注册表（配置驱动，扩展性关键）。

设计目标：**新增设备只加一条配置，不改任何 .py**。

配置分两段：

1. ``transports``：kind -> {module, class, params}。把"用哪个传输实现"也变成数据，
   所以连新增一种传输都不必改本文件（只要那个模块能被 import）。
2. ``devices``：设备清单。每条声明 ``kind``（走哪个传输）、``endpoint_id``（总线地址）、
   ``qos``、``role``、``caps`` 与 ``params``（传给传输层的构造参数）。

校验一律**显式报错**（``ConfigError`` 带 JSON 路径），不做"缺参数就猜默认值"。

兼容 ``.json`` 与 ``.yaml/.yml``；YAML 需要环境里已有 PyYAML（不装包，缺了就明确报错，
提示改用 JSON）。
"""


from __future__ import annotations

import _bootstrap  # noqa: F401,E402  把 ../prototype 加入 sys.path，复用 busd 而不改它

import importlib
import json
import os
from dataclasses import dataclass, field

from bus_frame import MAX_PAYLOAD

QOS_CLASSES = ("realtime", "bulk")
SCHEMA_VERSION = 1
DEFAULT_CALLER_ID = 0x0002_00FF
DEFAULT_MTU = 2048

#: 传输类必须接受的构造关键字（契约，写进 README）
REQUIRED_KWARGS = ("driver", "name")


class ConfigError(Exception):
    """配置非法。``path`` 是出错位置，便于一条命令定位。"""

    def __init__(self, path: str, detail: str):
        super().__init__("%s: %s" % (path, detail))
        self.path = path
        self.detail = detail


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def parse_u32(value, path: str) -> int:
    """接受 int / 十进制串 / ``0x`` 串；越界或非数字都报 ConfigError。"""
    if isinstance(value, bool):
        raise ConfigError(path, "bool 不是合法整数")
    if isinstance(value, int):
        n = value
    elif isinstance(value, str):
        try:
            n = int(value, 0)
        except ValueError:
            raise ConfigError(path, "无法解析为整数：%r" % (value,)) from None
    else:
        raise ConfigError(path, "期望 int 或字符串，得到 %s" % type(value).__name__)
    if not (0 <= n <= 0xFFFFFFFF):
        raise ConfigError(path, "超出 u32：%d" % n)
    return n


def parse_u64(value, path: str) -> int:
    """u64 版本；``0x`` 串与十进制串都接受。"""
    if isinstance(value, bool):
        raise ConfigError(path, "bool 不是合法整数")
    if isinstance(value, int):
        n = value
    elif isinstance(value, str):
        try:
            n = int(value, 0)
        except ValueError:
            raise ConfigError(path, "无法解析为整数：%r" % (value,)) from None
    else:
        raise ConfigError(path, "期望 int 或字符串，得到 %s" % type(value).__name__)
    if not (0 <= n <= 0xFFFFFFFFFFFFFFFF):
        raise ConfigError(path, "超出 u64：%d" % n)
    return n


def _expect_dict(node, path: str) -> dict:
    if not isinstance(node, dict):
        raise ConfigError(path, "期望对象，得到 %s" % type(node).__name__)
    return node


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TransportSpec:
    kind: str
    module: str
    cls: str
    endpoint: str = ""
    parser: str = ""
    params: dict = field(default_factory=dict)

    def _module(self):
        try:
            return importlib.import_module(self.module)
        except ImportError as exc:
            raise ConfigError("transports.%s.module" % self.kind,
                              "import %r 失败：%s" % (self.module, exc)) from None

    def import_class(self):
        mod = self._module()
        try:
            obj = getattr(mod, self.cls)
        except AttributeError:
            raise ConfigError("transports.%s.class" % self.kind,
                              "模块 %s 里没有 %r" % (self.module, self.cls)) from None
        if not callable(obj):
            raise ConfigError("transports.%s.class" % self.kind, "%r 不可调用" % (self.cls,))
        return obj

    def import_endpoint(self):
        if not self.endpoint:
            raise ConfigError("transports.%s.endpoint" % self.kind,
                              "设备要挂总线就必须声明端点类")
        mod = self._module()
        try:
            obj = getattr(mod, self.endpoint)
        except AttributeError:
            raise ConfigError("transports.%s.endpoint" % self.kind,
                              "模块 %s 里没有 %r" % (self.module, self.endpoint)) from None
        return obj


@dataclass(frozen=True)
class DeviceSpec:
    name: str
    kind: str
    endpoint_id: int
    qos: str = "bulk"
    role: str = "generic"
    caps: int = 0
    mtu: int = DEFAULT_MTU
    version: tuple = (1, 0)
    params: dict = field(default_factory=dict)    # 传给传输构造函数的参数
    settings: dict = field(default_factory=dict)  # 设备数据/策略（msg_type、ring_info…）

    def as_dict(self) -> dict:
        return {"name": self.name, "kind": self.kind, "endpoint_id": "0x%08x" % self.endpoint_id,
                "qos": self.qos, "role": self.role, "caps": self.caps, "mtu": self.mtu,
                "params": dict(self.params), "settings": dict(self.settings)}


@dataclass
class DeviceConfig:
    schema: int
    caller_id: int
    transports: dict = field(default_factory=dict)   # kind -> TransportSpec
    devices: list = field(default_factory=list)      # [DeviceSpec]
    source: str = "<memory>"

    # -- 查询 --------------------------------------------------------------
    def transport_for(self, kind: str) -> TransportSpec:
        try:
            return self.transports[kind]
        except KeyError:
            raise ConfigError("devices", "未知 transport kind=%r，已声明 %s"
                              % (kind, sorted(self.transports))) from None

    def device(self, name: str) -> DeviceSpec:
        for spec in self.devices:
            if spec.name == name:
                return spec
        raise ConfigError("devices", "未知设备 %r，已声明 %s"
                          % (name, [d.name for d in self.devices]))

    def devices_by_role(self, role: str) -> list:
        return [d for d in self.devices if d.role == role]

    def endpoint_ids(self) -> list:
        return [d.endpoint_id for d in self.devices]

    # -- 报告 --------------------------------------------------------------
    def summary(self) -> str:
        lines = ["配置 %s  schema=%d  caller=0x%08x  传输=%d 种  设备=%d 个"
                 % (self.source, self.schema, self.caller_id, len(self.transports),
                    len(self.devices))]
        head = "  %-16s %-6s %-10s %-9s %-10s %s" % ("设备", "kind", "endpoint", "qos", "role", "params")
        lines.append(head)
        for d in self.devices:
            lines.append("  %-16s %-6s 0x%08x %-9s %-10s %s"
                         % (d.name, d.kind, d.endpoint_id, d.qos, d.role, d.params))
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# 加载 / 校验
# ---------------------------------------------------------------------------
def _parse_transports(node, path: str = "transports") -> dict:
    node = _expect_dict(node, path)
    out = {}
    for kind, body in node.items():
        p = "%s.%s" % (path, kind)
        body = _expect_dict(body, p)
        for key in ("module", "class"):
            if not isinstance(body.get(key), str) or not body.get(key):
                raise ConfigError("%s.%s" % (p, key), "必填且为非空字符串")
        params = body.get("params") or {}
        _expect_dict(params, p + ".params")
        endpoint = body.get("endpoint", "")
        parser = body.get("parser", "")
        for key, val in (("endpoint", endpoint), ("parser", parser)):
            if not isinstance(val, str):
                raise ConfigError("%s.%s" % (p, key), "期望字符串")
        out[kind] = TransportSpec(kind=kind, module=body["module"], cls=body["class"],
                                  endpoint=endpoint, parser=parser, params=dict(params))
    if not out:
        raise ConfigError(path, "至少要声明一种传输")
    return out


def _parse_device(idx: int, body, transports: dict) -> DeviceSpec:
    path = "devices[%d]" % idx
    body = _expect_dict(body, path)
    if not isinstance(body.get("name"), str) or not body["name"]:
        raise ConfigError(path + ".name", "必填且为非空字符串")
    name = body["name"]
    p = "devices[%d](%s)" % (idx, name)
    kind = body.get("kind")
    if not isinstance(kind, str) or not kind:
        raise ConfigError(p + ".kind", "必填")
    if kind not in transports:
        raise ConfigError(p + ".kind", "未在 transports 声明：%r" % (kind,))
    if "endpoint_id" not in body:
        raise ConfigError(p + ".endpoint_id", "必填（总线地址）")
    ep = parse_u32(body["endpoint_id"], p + ".endpoint_id")
    if ep == 0:
        raise ConfigError(p + ".endpoint_id", "0 是保留值")
    qos = body.get("qos", "bulk")
    if qos not in QOS_CLASSES:
        raise ConfigError(p + ".qos", "必须是 %s" % (QOS_CLASSES,))
    mtu = body.get("mtu", DEFAULT_MTU)
    if not isinstance(mtu, int) or isinstance(mtu, bool) or not (0 < mtu <= MAX_PAYLOAD):
        raise ConfigError(p + ".mtu", "必须在 1..%d" % MAX_PAYLOAD)
    caps = body.get("caps", 0)
    if isinstance(caps, list):
        caps = sum(1 << int(x) for x in caps)
    if not isinstance(caps, int) or caps < 0:
        raise ConfigError(p + ".caps", "期望非负 int 或位号列表")
    role = body.get("role", "generic")
    if not isinstance(role, str):
        raise ConfigError(p + ".role", "期望字符串")
    params = body.get("params") or {}
    _expect_dict(params, p + ".params")
    settings = body.get("settings") or {}
    _expect_dict(settings, p + ".settings")
    return DeviceSpec(name=name, kind=kind, endpoint_id=ep, qos=qos, role=role,
                      caps=caps, mtu=mtu, params=dict(params), settings=dict(settings))


def from_dict(data, source: str = "<memory>") -> DeviceConfig:
    data = _expect_dict(data, "$")
    schema = data.get("schema", SCHEMA_VERSION)
    if schema != SCHEMA_VERSION:
        raise ConfigError("$.schema", "不支持 schema=%r（本版支持 %d）" % (schema, SCHEMA_VERSION))
    caller = parse_u32(data.get("caller_id", DEFAULT_CALLER_ID), "$.caller_id")
    transports = _parse_transports(data.get("transports") or {}, "$.transports")
    raw_devices = data.get("devices")
    if not isinstance(raw_devices, list) or not raw_devices:
        raise ConfigError("$.devices", "必须是至少含一条设备的数组")
    devices = []
    seen_name, seen_id = {}, {}
    for i, body in enumerate(raw_devices):
        spec = _parse_device(i, body, transports)
        if spec.name in seen_name:
            raise ConfigError("devices[%d].name" % i, "设备名重复：%r" % (spec.name,))
        if spec.endpoint_id in seen_id:
            raise ConfigError("devices[%d].endpoint_id" % i,
                              "endpoint 0x%08x 与 %r 冲突" % (spec.endpoint_id, seen_id[spec.endpoint_id]))
        if spec.endpoint_id == caller:
            raise ConfigError("devices[%d].endpoint_id" % i, "与 caller_id 冲突")
        seen_name[spec.name] = i
        seen_id[spec.endpoint_id] = spec.name
        devices.append(spec)
    return DeviceConfig(schema=schema, caller_id=caller, transports=transports,
                        devices=devices, source=source)


def loads(text: str, fmt: str = "", source: str = "<string>") -> DeviceConfig:
    """从字符串加载（测试用，不需要落盘）。"""
    if not fmt:
        fmt = "json" if text.lstrip()[:1] in ("{", "[") else "yaml"
    if fmt == "json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ConfigError("$", "JSON 解析失败：%s (line %d col %d)"
                              % (exc.msg, exc.lineno, exc.colno)) from None
        return from_dict(data, source)
    if fmt in ("yaml", "yml"):
        try:
            import yaml  # type: ignore
        except ImportError:
            raise ConfigError("$", "环境无 PyYAML，无法读 YAML；请改用 JSON 配置") from None
        try:
            data = yaml.safe_load(text)
        except Exception as exc:  # noqa: BLE001
            raise ConfigError("$", "YAML 解析失败：%s" % (exc,)) from None
        return from_dict(data, source)
    raise ConfigError("$", "未知格式 %r（只支持 json/yaml）" % (fmt,))


def load(path: str, fmt: str = "") -> DeviceConfig:
    if not os.path.isfile(path):
        raise ConfigError("$", "配置文件不存在：%s" % path)
    if not fmt:
        ext = os.path.splitext(path)[1].lower()
        fmt = "yaml" if ext in (".yaml", ".yml") else "json"
    with open(path, "r", encoding="utf-8-sig") as fh:
        text = fh.read()
    return loads(text, fmt=fmt, source=os.path.abspath(path))


# ---------------------------------------------------------------------------
# 构造传输（唯一把配置接到代码的地方；新增设备不经过这里）
# ---------------------------------------------------------------------------
def build_transport(config: DeviceConfig, spec: DeviceSpec, driver=None):
    """按配置实例化一个传输对象。

    契约：传输类必须接受 ``driver=`` 与 ``name=`` 关键字。其余关键字**只**来自
    ``transports.<kind>.params`` 与 ``devices[].params``，因此"加设备只加配置"。
    ``settings`` 不进构造函数（那是设备数据/策略，由 camera_client 读）。
    """
    tspec = config.transport_for(spec.kind)
    cls = tspec.import_class()
    kwargs = dict(tspec.params)
    kwargs.update(spec.params)
    kwargs["name"] = spec.name
    kwargs["driver"] = driver
    try:
        return cls(**kwargs)
    except TypeError as exc:
        raise ConfigError("devices(%s).params" % spec.name,
                          "构造 %s 失败：%s（提示：非构造函数参数请放 settings）"
                          % (tspec.cls, exc)) from None


__all__ = [
    "ConfigError", "TransportSpec", "DeviceSpec", "DeviceConfig", "QOS_CLASSES",
    "SCHEMA_VERSION", "DEFAULT_CALLER_ID", "DEFAULT_MTU", "REQUIRED_KWARGS",
    "parse_u32", "parse_u64", "from_dict", "loads", "load", "build_transport",
]
