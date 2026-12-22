# HarmonyOS 移植：LUMIX Flow USB PTP 与 AI 对焦状态机

> 配套代码：`dist/lumix_mac/analysis/flow_ptp.py`（Mac 已验证的 PTP 封装）
> 目标：把 Mac 上跑通的"AI 检测 → 相机 AF 点/触发 → 合焦确认"链路，移植到 HarmonyOS NEXT 原生 App。

---

## 1. USB 传输层

| 项目 | Mac 实测 | HarmonyOS 对应 |
|---|---|---|
| 设备 | VID `0x04DA`，PID `0x2384`（LUMIX Flow 模式） | `@ohos.usbManager` 枚举 / `usbManager.getDevices()` 按 VID/PID 过滤 |
| 接口 | class 6/1/1（PTP） | `UsbInterface`，claimInterface |
| 端点 | OUT `0x01`，IN `0x81`，INT-IN `0x82`（bulk） | `UsbEndpoint`，`usbDeviceConnection.bulkTransfer(...)` |
| 权限 | macOS 直接访问 | 申请 USB 设备权限（`requestRight`）+ `ohos.permission.USB_MANAGER`（按 API 版本） |
| 相机模式 | LUMIX Flow | 相机菜单切 LUMIX Flow，USB-C 连手机（OTG Host） |

**PTP 容器（与 Mac 一致）：**

```
Command : 12 字节头 + params（u32×N）
  0..3  length（含头）
  4..5  type=1（Command）
  6..7  code（opcode）
  8..11 transactionID
  12..   params

Data    : 12 字节头 + payload
Response: 12 字节头 + params
```

> 注意：PTP 头 length/transactionID 需按相机实现校验；Mac 端 `ptp_client.py` 已验证可直接复用。

---

## 2. 会话与直播

```text
GetDeviceInfo(0x1001)
LuxOpenSession(0x9102) [0x00010001]
StdOpenSession(0x1002) [1]

0x9412 [0x0D000010]      # 启动直播
0x9706 []                # 取帧，可能返回 0x2015/0x2019，重试
0x9412 [0x0D000011]      # 停止直播

0x1003 / 0x9103          # 关闭会话
```

**帧**：640×432 JPEG（~23.5KB），实测约 18–26fps（取决于轮询/读取开销）。
取帧循环建议：一个 Worker 串行 PTP 请求；UI 只消费最新帧；相机忙时丢弃而不是排队。

---

## 3. AF 控制命令（全部已实机验证）

| 能力 | 命令 | 参数/数据 |
|---|---|---|
| 读 AF 信息 | `0x9401` | `[0x01000010]` → 4936B TLV |
| AF OneShot | `0x9405` | `[0x03000024]` |
| LockAF / LockAE / LockAF+AE / Clear | `0x9405` | `[0x03000022 / 0x03000021 / 0x03000023 / 0x03000025]` |
| AF 点 Start | `0x9416` | `[0x030000A1]` + data `CtrlID,u32 size=4,u16 x,u16 y` |
| AF 点 Move | `0x9416` | `[0x030000A2]` + 同上 |
| AF 点 End | `0x9416` | `[0x030000A4]` + data `CtrlID,u32 size=0` |
| AF 点 Clear | `0x9416` | `[0x030000A5]` + 同上 |
| 读 AF 框 | `0x9402` | `[0x020001D0]`，子属性 `0x020001D1` = x,y,w,h（0–1000） |
| AF 属性读/写 | `0x9402` / `0x9403` | 属性 `0x02000071/72/73`（AF 模式/区域/QuickAF） |

**AFStatus（从 0x9401 TLV 解析）：**

| 值 | 含义 |
|---|---|
| `0xFFFF` | 空闲/未触发 |
| `0xFFFE` | 对焦中 |
| `0x0000` | 已合焦 |

**坐标边界（实测）：**
- x 中心有效约 `56–943`（受 AF 框半宽限制）；
- y 大部分区域可用；
- **人脸附近会被相机原生 Face AF 抢回**（触摸点被重置），人脸目标直接用 OneShot；非人脸目标用 `0x9416` 指点。

---

## 4. AI 对焦状态机（ArkTS 侧）

```
SEARCH
  └─ 连续 N 帧检测到目标 → CANDIDATE
CANDIDATE
  └─ 连续 3 帧稳定 → LOCKED：afAreaStart(x,y) → afAreaEnd() → afOneShot() → 轮询 AFStatus
LOCKED
  ├─ 目标移动 > 死区（3–5% 画面）→ afAreaMove / 重新 Start（5–10Hz 节流）
  ├─ 每 1–2s 触发一次 OneShot + 合焦确认
  └─ 连续 M 帧丢失 → LOST：afAreaClear()，保持最后位置，停止触发
LOST
  └─ 候选重现 + 外观/位置/运动门控 → REACQUIRE
REACQUIRE
  └─ 连续 2–3 帧确认 → LOCKED（RELOCK），记录重锁耗时
```

**防抽动参数（首版建议）：**
- 死区：画面宽/高 3–5%；
- 命令频率：5–10Hz，单请求在途；
- 丢失判定：连续 8–15 帧；
- 重锁确认：连续 2–3 帧；
- 预测：卡尔曼/匀速外推，按 RTT 补偿；预测不可信时停发。

**UI：**
- 灰框=检测，黄实线=锁定，红/虚线=LOST，绿闪=RELOCK；
- "只对焦框内目标"开关：AF 点始终指向用户框中心；丢失时保持、不切换最近目标。

---

## 5. 端侧 AI 选型

| 模块 | 建议 |
|---|---|
| 检测 | YOLO11n-INT8@640 / RT-DETR-R18（NPU 支持时） |
| 跟踪 | ByteTrack（多目标）+ EMA/KF；单目标可用 NanoTrack 补帧 |
| ReID | OSNet-x0.25（丢失重锁） |
| 部署 | MindSpore Lite + NNRt（NPU）；MNN/NCNN（CPU/Vulkan 回退） |
| 线程 | TaskPool/Worker 推理；UI 只更新 overlay |
| 预算 | 解码 2–4ms + 预处理 1–2ms + 检测均摊 4–6ms + 关联 <1ms + ReID <1ms + 控制 <1ms ≈ 13–20ms/帧 |

---

## 6. 可靠性与长时任务

- 单个 PTP 队列，**任何时刻只允许一个请求**；超时/`0x2015`/`0x2019` 重试；连续失败 → 重新枚举/提示重插；
- 相机 busy 时丢弃命令，不排队；
- 前台服务 + `backgroundTaskManager` 防断链；
- 直播停止/启动前置 `stopstream` 保护（若相机已停则忽略错误）；
- 每次模式切换（照片/视频、AF 模式）重新读 AF 信息确认能力。

---

## 7. 手机端验证顺序

1. USB 权限 + 枚举 + OpenSession；
2. 直播取帧（640×432，≥15fps）；
3. 读 AFInfo、解析 AFStatus；
4. `0x9416` Start/Move/End → 读 D1 验证坐标；
5. OneShot → 合焦确认；
6. AI 检测（先 Haar/MediaPipe 或 YOLO-nano）→ 指点 → OneShot；
7. 丢失/重锁状态机 + 长时跑测；
8. 性能/发热/功耗优化。

---

## 8. 已知风险

| 风险 | 说明 |
|---|---|
| 相机 USB 模式 | 必须 LUMIX Flow；切模式/拔插需重新枚举 |
| 单请求限制 | 直播帧 + AF 信息 + AF 点命令共享一个通道，必须串行 |
| 人脸覆盖 | 人脸附近触摸点会被原生 Face AF 抢回，只能用原生 AF |
| 分辨率 | 直播 640×432，小目标检测受限；高分辨率需另找流/HDMI |
| 手机 USB 供电 | 相机可能耗电快；长时间测试注意供电/发热 |
| AF 机械延迟 | 原生对焦响应约 200–350ms，AI 无法绕过 |
