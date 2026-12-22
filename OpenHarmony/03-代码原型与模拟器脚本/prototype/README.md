# busd — 统一总线参考原型（主机、纯标准库）

对应分析报告：`<workdir>\analysis\396-busd原型与扩展性验收.md`。

这个目录只做一件事：用可运行的主机原型回答“新增设备/功能能不能只加一个 endpoint，
不改核心/消息层/调度器”，并把答案变成可复现的测试数字。**不碰相机、不碰模拟器、
不写 flash、不联网。**

## 一键验收

```powershell
cd <workdir>\work\busd
python run_acceptance.py
```

- 退出码 0 = 48 条断言全过；1 = 有失败。
- 终端输出同时写入 `acceptance_output.txt`（UTF-8）。
- 结构化结果写入 `acceptance_results.json`。
- Windows 控制台若显示乱码，先 `chcp 65001`；不影响文件里的 UTF-8 结果。

演示：

```powershell
python demo.py
```

## 文件

| 文件 | 职责 | 行数 |
|---|---|---:|
| `bus_frame.py` | 统一帧编解码、CRC、版本、错误码；无设备语义 | 261 |
| `bus_core.py` | 注册表、版本闸门、两级 QoS 队列、dispatcher、每 endpoint worker、watchdog、统计 | 947 |
| `adapter_psm.py` | 36 B 邮箱旧接口 -> 总线消息 | 197 |
| `adapter_dfs.py` | dfs/sdd 文件接口 -> 总线消息（4 KiB 页缓存） | 230 |
| `adapter_usb.py` | usbd(gadget) + uha(host) 双栈 -> 一个 endpoint | 195 |
| `adapter_link.py` | link(Wi-Fi) + bt -> 一个 endpoint（扫描缓存 500 ms） | 228 |
| `ipcu_proxy.py` | 36 B 邮箱 + 32 KiB 共享内存 + 队列化中断 -> endpoint | 281 |
| `adapter_probe.py` | 仅测试用的第 5 个 endpoint（E1 运行期注册） | 51 |
| `run_acceptance.py` | A0 冒烟 + E0 自检 + E1..E4 | 877 |
| `demo.py` | busctl 风格列表 + 三条往返 | 100 |

## 帧格式（22 B 头 + payload + 4 B CRC）

```
magic u16 | ver u8 | flags u8 | src u32 | dst u32 | seq u32 | len u32 | type u16 | payload | crc32
```

- `ver = major<<4 | minor`；主版本不同由核心按 endpoint 描述符拒绝（`E_VERSION=11`）。
- 兼容扩展只能在 payload 尾部追加字段并 bump minor；旧端点用 `split_base()` 取前缀，
  尾部未知字节忽略或回 `E_UNSUPPORTED`。
- 未知 `type`：核心安全丢弃并计数；未知 `flags` 位：按 0 处理。
- 长度/CRC/magic/截断：`FrameError`，不进任何 handler。
- 错误帧 `type=ERR`，payload 前 4 B 是统一错误码（0..11 沿用 388 §4.4，12+ 为总线错误）。

## QoS 与背压（每个 endpoint 的 `qos_class` 决定）

| 队列 | 默认上限 | 满队列策略 |
|---|---:|---|
| realtime ingress | 4096 | 阻塞最多 2 ms -> 仍满则丢新，回 `E_BACKPRESSURE` |
| bulk ingress | 16384 | 淘汰最旧，保新，计数 |
| realtime mailbox | 1024 | 丢新（不淘汰已排队的实时消息） |
| bulk mailbox | 4096 | 淘汰最旧，保新 |

realtime 在 dispatcher 里严格优先；每个 endpoint 独立 worker，一个 handler 卡死
只阻塞自己的 mailbox，不影响其它 endpoint。超时由 watchdog 重启；连续异常/超时
达到阈值则摘除（`quarantined`），并回 `E_FAULT` / `E_TIMEOUT`。

## 已知边界

- 主机用 Python 线程模拟，GIL 下“实时优先”只能做到毫秒级；真机应改为独立进程 +
  `SCHED_FIFO`（见报告 §5）。
- 真机 `/dev/ipcu*` 是否存在、ICC 128 B 环与 ipcufs 28 B 描述符如何映射，尚未验证
  （报告 §5 给出待确认项）。
- RTOS 侧没有动态注册；只能编译期表 + Linux 静态代理，**不满足零改核心**（报告 §4）。
