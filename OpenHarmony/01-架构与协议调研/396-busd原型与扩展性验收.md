# 396 · busd 原型与扩展性验收

> 394 的统一总线参考原型｜纯主机、只读、未上传｜◆直证 ◇推断 ○未验证｜无密钥/序列号/公网地址/口令/S9
> 2026-12-05｜`work\busd\`｜环境见 E4

## 〇 结论

1. ◆ **Linux 侧满足“新增端点零改核心”**：E1 运行期注册第 5 个端点，核心/消息层 SHA-256 不变，probe 2 次收发；核心源码无设备名。
2. ◆ **版本/QoS 成立**：v1/v1.1/v2 双向 0 崩溃；bulk 灌 18,220 条时 RT P99=**900 µs**（阈值 10 ms）、0 丢弃；深度上界 128/256。
3. ◆ **性能**：36 B×100k=**14.55 µs/条、68,706 条/s**；1 KiB×100k=**14.94 µs/条、68.55 MB/s**；主机 Python 开销主导。
4. ◆ **RTOS 不满足**：只能编译期表+Linux 静态代理；新增端点要改表并重编，表就是核心。**“一套总线覆盖 RTOS”不成立。**
5. **值不值得**：只为 busd 重写 rootfs+`policy=1` 跳签，当前证据下**不值得**；rootfs 本就要重写且只做 Linux 侧，可增量做，MVP 25–40 人日。

## ① 架构与模块

```
调用者 → send(frame)
  bus_core: 注册/版本闸门/rt|bulk 队列/dispatcher
            → 每端点有界 mailbox → worker → on_msg
  bus_frame: 22B 头 + payload + 4B CRC（所有线上字节）
  adapters: psm(36B) dfs(4KiB) usb(usbd+uha) link(link+bt) ipcu(36B+32KiB+IRQ)
```

| 模块 | 职责 | 行 |
|---|---|---:|
| `bus_frame` | 帧/CRC/版本/错误码 | 261 |
| `bus_core` | 注册、版本闸门、两队列、dispatcher、worker、watchdog、统计 | 947 |
| `adapter_psm` | 36 B 邮箱+ACK→消息 | 197 |
| `adapter_dfs` | dfs/sdd→消息（4 KiB 页缓存、errno 映射） | 230 |
| `adapter_usb` | usbd+uha 双栈→一个端点 | 195 |
| `adapter_link` | link+bt→一个端点（500 ms 扫描缓存） | 228 |
| `ipcu_proxy` | 36 B 邮箱+32 KiB 共享内存+中断 | 281 |

验收/演示脚本另计：`adapter_probe` 51、`run_acceptance` 877、`demo` 100 行。

核心不认识 36/128/28 B，也不认识 SD/USB/Wi-Fi；旧格式、缓冲、errno 全留 adapter。帧头 `magic|ver|flags|src|dst|seq|len|type|payload|crc32`；版本 `major<<4|minor`；未知 type 丢弃计数，未知 flags 按 0，CRC/长度错在 handler 前丢弃。QoS 上限：RT ingress 4096（满则阻塞 2 ms，仍满丢新回 `E_BACKPRESSURE`）/mailbox 1024（丢新）；bulk ingress 16384/mailbox 4096（满淘汰最旧）。每端点统计 msg/字节/最大延迟/P99/丢弃/错误/重启；异常/超时只影响该端点，watchdog 重启，连续失败摘除并回 `E_FAULT`/`E_TIMEOUT`。

## ② 四条验收

复现：

```powershell
cd <workdir>\work\busd
python run_acceptance.py    # 退出码 0；原文 acceptance_output.txt
```

**E1 零改核心**（4→5，hash 前后）：

```
[PASS] E1.3 adapter_probe 为第 5 个端点 | endpoints=5
[PASS] E1.4 probe 能收请求并回响应 | reply=b'PONG:hello'
[PASS] E1.6 核心 SHA-256 未变 | bus_core.py=2d89ecf52b63e38d;
        bus_frame.py=37b7ec2999534653
```

运行期 import+register probe；hash 逐字节一致（完整值在 `acceptance_results.json`）；probe recv/sent=2/2；核心对 psm/dfs/usb/link/ipcu 等词 0 命中。

原始输出（`acceptance_output.txt` 节选）：

```
[PASS] E2.6 v2 帧到 v1 端点：明确 E_VERSION，不崩  | send=E_VERSION err_code=E_VERSION
[PASS] E2.8 2001 条畸形输入 0 崩溃  | injected=2000 decode_errors=2000 crashes=0
[PASS] E3.1 realtime P99 <= 10 ms  | p99=900.4 us (baseline 363.0 us) max=1279.2 us sent=666
[PASS] E3.5 bulk 队列深度有界（mailbox<=128, ingress<=256）  | max_mailbox=128/128 max_bulk_ingress=11/256
[PASS] E4.1 36 B x 100k 无丢弃/无错误  | 14.55 us/msg  68706 msg/s  2.47 MB/s(payload)  4.26 MB/s(wire)  (3 轮最好)
[PASS] E4.2 1 KiB x 100k 无丢弃/无错误  | 14.94 us/msg  66938 msg/s  68.55 MB/s(payload)  70.29 MB/s(wire)  (3 轮最好)
```

**E2 版本兼容**：v1→v1 OK；v1.1 尾部多 8 B，v1 取前 8 B、忽略尾部回 `degraded=1`；严格 v1 回 `E_UNSUPPORTED(5)`；v2 收 v1 补默认、收 v2 16 B 正常；v2 帧发 v1 由核心闸门回 `E_VERSION(11)`，不进 handler。2,001 畸形+2,000 v1.1 尾部+2,000 v1→v2 fuzz：**0 崩溃、0 handler 错误、decode_errors=2000**。

**E3 QoS 隔离**（bulk 无 sleep 满速 2 s）：

| 指标 | 实测 |
|---|---|
| realtime P99 / 基线 / max | **900 / 363 / 1,279 µs**（阈值 10,000） |
| realtime 丢弃 / 洪泛段发送 | **0 / 666 条**（全处理） |
| bulk 尝试 / 速率 / 交付 / 丢弃 | 18,220 / 9,110 msg/s / 2,534 / 15,686 |
| bulk 最大 mailbox / ingress | **128/128**、**11/256** |
| 停止 +0.2 s 后丢弃 | 15,686→15,686（不再增长） |

“有界”指队列内存有界（深度不超上限），丢弃总数随供给线性增长但逐条计数；停止即停。P99 依赖把 GIL 切换降到 200 µs；默认 5 ms 时会到数十 ms——主机 Python 不能证明真机实时性，只证明优先级与隔离结构成立。

**E4 性能**（各 100,000 条 ×3 轮取最好，0 丢弃/0 错误；i5-13500H / Windows 10 19045 / Python 3.12.10；每 2,000 条 flush）：

| 负载 | 单条 | 吞吐(payload) | 逐条 flush P50/P99 |
|---|---:|---:|---:|
| 36 B | **14.55 µs** | 68,706 条/s（2.47 MB/s；含帧 4.26 MB/s） | 81.6/341.1 µs |
| 1 KiB | **14.94 µs** | 66,938 条/s（**68.55 MB/s**；含帧 70.29 MB/s） | 83.9/328.7 µs |

36→1 KiB 多 988 B 只多 **0.38 µs**（0.0004 µs/B），说明约 14 µs 主要是 Python 解释器/线程/锁成本，拷贝不是瓶颈；100k 的 P99 约 31 ms 是 2,000 条批量入队的排队延迟，不是处理延迟。

## ③ 与 394 的对应

| 旧机制 | busd 吸收层 | 状态 |
|---|---|---|
| IPCU 36 B+ACK | `ipcu_proxy`+`bus_core` QoS/统计 | ◆ 模拟已测 |
| ICC 16×128 B 环 | adapter：环槽→帧，>128 B 分片 | ○ 仅落点 |
| ipcufs 28 B+32 KiB | `ipcu_proxy` SHM_READ/WRITE；语义待确认 | ◇ 形态模拟 |
| 共享内存 4 区 | adapter 用 mmap 包装 | ○ 未接真机 |

四套旧格式**不强行合并**；核心统一端点/帧/调度/错误/统计，旧格式留 adapter 边界（388 §4.1）。SD/Wi-Fi/BT/USB：`adapter_dfs` 包 dfs+sdd.ko+exFAT；`adapter_link` 合 link+bt；`adapter_usb` 用 target=0/1 合 usbd+uha，保留 512 B 分片/URB；`adapter_psm` 包 PSM。旧路径不删，adapter 管转换、缓冲、错误与生命周期。转换/缓冲/错误示例：psm 固定 36 B+shadow；dfs 12 B 头+4 KiB 页缓存，errno→`E_*`；usb 20 B 头+512 B 分片，stall/timeout→`E_*`；link 4 B 头+500 ms 扫描缓存，busy/auth→`E_*`。

IPCU 代理真机替换：邮箱→`/dev/icc*`（128 B，需分片）或新增 `/dev/ipcu`（36 B）；共享内存→驱动 mmap（32 KiB/768 KiB）；中断→`poll/read/eventfd`。待确认：36 B 字段/端序、ioctl 号、ACK 清除、cache 属性、节点权限、`/dev/ipcu*` 是否存在。

## ④ RTOS：编译期表 + 静态代理（诚实版）

```c
typedef struct { uint32_t magic,ep_id; uint16_t ver,ep_class,mtu,burst,align,name_len,tlv_len;
  uint64_t caps; uint8_t qos,err_model; uint32_t buf_bytes,crc32; const char *name;
  int (*on_msg)(const bus_msg_t*); } bus_ep_desc_t;
static const bus_ep_desc_t g_eps[] = {
  {0x45504431,0x00010001,0x0100,1,36,1,4,3,0,CAP_RW,QOS_RT,ERR_IDEM,4096,0,"psm",psm_on_msg},
  /* 编译期固定，N=sizeof(g_eps)/sizeof(g_eps[0]) */
};
```

新增端点=加一行表+handler+**重编 RTOS 镜像**，并同步 Linux 代理的 STATIC announce。表本身是核心，所以**不满足 E1“零改核心”**；T-Kernel 1.00.01 无动态加载、同 EL1 无 MMU 隔离、`compress_pr` 位置相关且无源码（394 §6 L4）。Linux 代理只能 announce 静态表，不能把新增变成运行期行为。

## ⑤ 主机→相机 Linux 4.19.124 差距

| 项 | 补什么 |
|---|---|
| `/dev` | 121 个静态节点无 `/dev/ipcu*`；可能 `/dev/icc0..6` 或 `/dev/icsm`，也可能需内核 shim ○ |
| 36 B/共享内存 | src/dst/unit/box 位置、端序、ACK 清除；32 KiB ipcufs/768 KiB buf 基址、mmap、cache ○ |
| 中断/调度 | poll/read/eventfd、ACK 状态、`SCHED_FIFO`；不能靠 GIL ○ |
| 权限/rootfs | 0666/root、SELinux、uevent、init；无 systemd、busybox init；C 静态二进制+init+`/run/bus`；Python 不可行 ○ |
| 内存/验证 | C daemon/每端点进程、固定缓冲、页对齐/DMA；先 QEMU s5m2 再真机只读，不写 NAND ○ |

真机应把端点落成独立进程+`SCHED_FIFO`+`SIGKILL` 硬隔离；本原型 Python 线程只能 generation 失效，卡死线程无法强杀。

## ⑥ 扩展性结论

- **Linux 侧：满足**。E1 证明加端点不改核心/消息层；E2 证明新旧共存；E3 证明新 bulk 打不满既有 realtime。满足“以后新增东西加在上面，不用另起一套”的用户态部分。
- **RTOS 侧：不满足**。新增端点必须改编译期表并重编；无源码/无动态加载/无隔离；IPCU/ICC/ipcufs 只能静态代理或 adapter 暴露。
- **整机：不满足“一套总线”**。必须写“Linux 侧满足、RTOS 侧不满足”，不能把原型通过说成整机通过。

## ⑦ 值不值得

**最小范围**：Linux guest 内 C 版 busd（注册/帧/两队列/每端点进程/统计）+4 adapter+IPCU 代理+init/supervisor+回归；不动 RTOS，先影子模式跑 SD 或 link 一条真实链路。

**人日**：C 核心 8–12；adapter 4×3=12；IPCU/真机 `/dev` 5–8；rootfs/init/权限 3–5；测试 3–5 ⇒ **25–40 人日**（不含 rootfs 重建/跳签）。

**代价**：rootfs 重写（394 §7：重打 46.9 MB `program`，2–4 人月；写坏 `program#0`/`compress_pr` 不可救）；`policy=1` 跳签（`eep_fix+0x1801A`）失去签名信任链，需第二台机身/编程器兜底；子范围 UPD ○。

**判定**：只为 busd 付 rootfs+跳签**不值得**——RTOS 仍统一不了，394 已证 Linux 空闲 99.5%，收益是故障隔离/MTTR/开发速度而非成像。若 rootfs 本就要重写、或产品只要 Linux 侧可扩展，则 busd 值得作为增量；否则先做 L2 主机影子总线+一个真实 adapter，再决定。

## ⑧ 边界

纯主机、纯标准库；不碰相机/模拟器/NAND/网络/上传。IPCU 真机 `/dev`、36 B 语义、ICC/ipcufs adapter ○；E3 P99 依赖 GIL 调参，不能外推真机；rootfs/`policy=1` 未执行。E1“零改核心”仅指 `bus_core`/`bus_frame`；新增 adapter 本身仍需写代码。
