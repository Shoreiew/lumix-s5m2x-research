# port — OH 接管层协议适配骨架

> 把 399 清点出的三套跨核机制（ICC / ICSM / exmem）做成可运行的**客户端骨架**，
> 用 busd 原型当内部总线，并用一个离线假相机跑通最小闭环。
> 不联网、不碰相机、不依赖第三方包（YAML 可选）；除 `devices.json` 外全部只读运行。

---

## 1. 快速开始

```powershell
cd <workdir>\openharmony\port
python run_tests.py            # 56 项断言（T0 + E5/E5b/E6/E7/E8）
python run_tests.py --acceptance   # 追加跑 prototype/run_acceptance.py 的 48 项回归
python demo_loop.py            # 最小闭环：读 3 条 172 B 帧 + 1 条控制往返
```

三条命令都 exit=0 才算通过。任意工作目录下运行也可以（`_bootstrap.py` 负责把
`../prototype` 加进 `sys.path`）。

---

## 2. 分层（接口与实现分离）

```
devices.json          声明式：有哪些设备、走哪个 transport、参数是什么
      │
device_config.py      加载 + 校验 + build_transport()：唯一把配置接到代码的地方
      │
camera_client.py      ★ 四条高层 API；不含设备节点名/ioctl 号，也不 import transport_*
      │  （RPC 方言：4 B 请求头 >BBH + 各端点 op 码）
      ├── transport_icc.py    /dev/iccN + 0x5c01/0x5c02 + 8 B 头（≤128 B 载荷）
      ├── transport_icsm.py   /dev/icsm + 3 个 ioctl + 32 B 块描述符 + /dev/mem 映射
      └── transport_exmem.py  /dev/exmem + 0x7003 + RingBufInfo 16 B + 172 B 记录
      │
      └── busd（../prototype/bus_core.py + bus_frame.py，**未改一个字节**）
            每个设备注册成一个 endpoint；请求/响应按 seq 匹配
```

**硬规则**（`run_tests.py` T0 会强制）：

* 设备节点路径与 ioctl 号**只**出现在 `transport_*.py`；
* `camera_client.py` 里 "/dev/" 出现 0 次、ioctl 号出现 0 次、`import transport_*` 0 次；
* 传输类由配置里的 `module`/`class` 动态加载，所以**加设备不用改 .py**。

---

## 3. `devices.json` 结构与"加一个设备"

```jsonc
{
  "schema": 1,
  "caller_id": "0x000200FF",          // 客户端自己的总线端点
  "transports": {                      // kind -> 实现（连实现都能用配置换）
    "icc":   {"module": "transport_icc",   "class": "IccClient",   "endpoint": "IccEndpoint"},
    "icsm":  {"module": "transport_icsm",  "class": "IcsmClient",  "endpoint": "IcsmEndpoint"},
    "exmem": {"module": "transport_exmem", "class": "ExmemClient", "endpoint": "ExmemEndpoint",
              "parser": "parse_record"}
  },
  "devices": [
    {"name": "exmem.liveview", "kind": "exmem", "endpoint_id": "0x00020013",
     "qos": "realtime", "role": "liveview", "caps": [0,1], "mtu": 2048,
     "params":   {},                                   // → 传输类构造函数
     "settings": {"ring_info": {"unknown":0,"size":4128,"pa":"0x40123440"}}}  // → 设备数据
  ]
}
```

**加设备的全部步骤**（E5 验的就是这个）：

1. 在 `devices` 数组里加一条：新 `name`、已有的 `kind`、没人用过的 `endpoint_id`；
2. `python run_tests.py`。

`.py` 一行都不用动——`params` 进构造函数、`settings` 给客户端用，端点类由
`transports.<kind>.endpoint` 决定，记录解析器由 `parser` 决定。

字段说明：

| 字段 | 含义 | 约束 |
|---|---|---|
| `kind` | 走哪种传输 | 必须在 `transports` 里声明过 |
| `endpoint_id` | 总线地址 | u32、非 0、不重复、不等于 `caller_id` |
| `qos` | `realtime` / `bulk` | 走 busd 的两级队列 |
| `role` | `control` / `liveview` / `status` / 自定义 | `send_control` 等默认按 role 选设备 |
| `mtu` | 总线单条上限 | 1..1 MiB |
| `params` | 传输构造函数参数 | 例：ICC 的 `unit` |
| `settings` | 设备数据 | 例：ICC 的 `msg_type`、exmem 的 `ring_info` |

> `ring_info` 是**离线演示的注入点**：真机上 RingBufInfo 的 PA 由 psm 事件在运行期下发
> （399 §5.1 ◇，无固定资源表）。真机接入时把它换成"事件回调填 PA"即可，
> 传输层接口不用改。

---

## 4. 复用边界：busd 一个字节都没改

`run_tests.py T1` 把 `prototype/bus_core.py`、`bus_frame.py` 的 SHA256 与
**原型自己记录的哈希**（`prototype/acceptance_results.json` 的 `e1.hashes`）比对：

```
bus_core.py   2d89ecf52b63e38d…   通过
bus_frame.py  37b7ec2999534653…   通过
```

> 跑 `--acceptance` 会让原型按它自己的设计重写 `acceptance_results.json`（原型的输出文件，
> 不是源码）；上面两个源码文件哈希不变。

---

## 5. 从假相机切到真机

只换驱动注入，**不动** `camera_client.py` / `device_config.py`：

| 传输 | 真机驱动 | 假驱动 |
|---|---|---|
| ICC | `transport_icc.PosixIccDriver`（`/dev/iccN` + `fcntl.ioctl`） | `demo_loop.FakeIccDriver` |
| ICSM | `transport_icsm.PosixIcsmDriver`（`/dev/icsm` + 2×`/dev/mem`） | `demo_loop.FakeIcsmDriver` |
| exmem | `transport_exmem.PosixExmemDriver`（`/dev/exmem` + mmap + flush） | `demo_loop.FakeExmemDriver` |

`CameraClient(config, bus, driver_factory=None)`：`driver_factory=None` 时各传输类
自己选 `Posix*` 驱动（Linux 才可用）；离线时传 `demo_loop.make_driver_factory(cam)`。
真机驱动已在代码里写好，但**本阶段没有在真机上执行过**（○）。

---

## 6. 明确"不解释"的东西（不许编语义）

| 对象 | 状态 | 处理 |
|---|---|---|
| 172 B 记录里的 **160 B 载荷** | 399 §5.1 / 403 §③：内部可证字段 **0 个** | 按 `bytes` 原样透传，`FrameRecord.payload`，不解析 |
| nwa 的 **32 B 业务结构** | 399 §3.1、§5.2：命令号/字段语义未还原（◇/○） | `send_control(payload: bytes)` 只透传字节，不拆字段 |
| ICC 读侧的 **消息 type** | ◆ 驱动把 8 B 头剥掉 | 建模为 `type_known=False`；只有驱动额外提供 `peek_type()`（◇ 扩展）才填 |
| `0x5c01/0x5c02` 语义 | ◇ 按调用顺序判为"等 RX / 等 TX" | 抽象成 `IoctlOp.WAIT_RX/WAIT_TX`，换实现只换 `IoctlWording` |
| 哨兵 `0xA0000000` 的**含义** | 399 注为"无效/空记录标记◇"，但 lvdp 写记录时也 `str` 该值 | 按验收要求当**校验标记**：不等即报错；若真机字节序相反，错误信息会提示"疑似大端" |
| RingBufInfo `+0` 的 u32 | 399：未知（原样存 mgr+0x1c） | 原样保留，不解释 |
| ICA/ICSM 块复用策略 | 399 §7 静态做不到 | 不假设；`get_block` 只做三段式 |

---

## 7. 文件清单

| 文件 | 作用 | 关键点 |
|---|---|---|
| `transport_icc.py` | ICC 客户端 | 8 B 头 round-trip、`open_arg=0xFFFFC00n`、errno→统一码、endpoint op 3/4/5 |
| `transport_icsm.py` | ICSM 客户端 | 32 B 描述符、3 个 ioctl 的 `_IOC` 位域自检、PA 页对齐算术 |
| `transport_exmem.py` | exmem 客户端 | RingBufInfo 16 B、按 PA mmap、172 B 记录、哨兵**显式报错** |
| `device_config.py` | 注册表 | 配置校验（fail-fast）、`build_transport`、YAML 可选 |
| `camera_client.py` | 服务客户端 | 4 条 API、总线/直连双路径、零协议常量 |
| `demo_loop.py` | 最小闭环 | 假相机（ICC/ICSM/exmem 服务端）+ 3 帧 + 控制往返 |
| `run_tests.py` | 自测 | T0/T1 + E5/E5b/E6/E7/E8（56 项） |
| `devices.json` | 设备表 | 4 个设备（icc.nwa / icsm.shared / exmem.liveview / exmem.evf） |
| `_bootstrap.py` | 路径引导 | 把 `../prototype` 加入 `sys.path` |

---

## 8. 四条 API

```python
from camera_client import CameraClient
import device_config

cfg = device_config.load("devices.json")
with CameraClient(cfg) as c:                  # bus=None → 直连（离线单测）
    c.send_control(b"\x01" + b"\x00"*31)      # ICC 写（不透明载荷）
    evt = c.recv_event()                      # ICC 读：{"type_known","type","payload","len"}
    rec = c.read_liveview_frame(index=0)      # 172 B → FrameRecord
    st  = c.read_status()                     # 各设备传输层状态
```

`FrameRecord`：`flags` / `pts`（大端已解）/ `sentinel` / `loss` / `last_packet` /
`payload`（160 B 不透明）/ `raw` / `index`。
