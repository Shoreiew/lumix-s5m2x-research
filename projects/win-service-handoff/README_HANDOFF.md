# S5M2X 服务模式只读验证包（Windows / WinUSB）

> 版本：2026-11-30  
> 目的：在 Windows 上验证 S5M2X 的 `04da:2370` 服务模式能否通过 WinUSB 只读 RAM。  
> 原则：**只读、不写、不刷机、不 reset。**  
> 状态：**已执行（2026-11-30）→ 读不到**。结论与证据见文末「附录 A」及 `analysis/35-S5M2X服务模式USB协议实证.md`。

---

## 1. 为什么要在 Windows 上试

S5 的经验：

- 在 macOS 上，S5 的 `2370` 服务通道测试全部 STALL；
- 但 S5 项目后来在 **Windows + WinUSB** 上，用 `0x5c` 读到了 RAM；
- 所以“macOS 打不通”不等于“相机通道死了”。

S5M2X 在 macOS 上：

```text
PID 2370 能枚举
0x5c 一次只读尝试 → USBError(5, Input/Output Error)
相机 USB 随后掉线，已正常恢复
```

因此需要在 Windows 上复核：是主机栈问题，还是 S5M2X 通道本身关闭。

---

## 2. 包内容

```text
win_service_probe.py      只读服务模式探针（Windows）
usb_link_win.py           Windows WinUSB 只读传输层（已移除写方法）
driver/                   WinUSB 驱动 INF + 安装/卸载脚本
tools/fw_verify.py        用已恢复公钥验证固件签名
tools/upd_diff.py         UPD 容器差分
tools/lumix_upd.py        UPD 解包/重打包
analysis/keys/            S5M2X / S5M2 公钥（只含公钥）
reports/                  固件研究/公钥恢复/服务模式报告
```

不包含：

- 相机固件大包；
- 私钥；
- AES payload key；
- 任何 `0x9c` 写工具。

---

## 3. Windows 前置

- Windows 10/11 64-bit；
- Python 3.10+ 64-bit；
- 数据 USB 线；
- 相机满电；
- 关闭会占用相机的软件（图片导入、Tether 等）。

---

## 4. 进入服务模式

1. 相机**关机**；
2. 右转轮拨到 **P 档**；
3. 左转轮拨到 **单拍**；
4. 按住 **PLAY（回放） + AF-ON**；
5. 保持按住，开机；
6. 接 USB。

设备管理器应出现 `04DA:2370`（可能是未知设备/复合设备）。

正常模式是 `04DA:2382`，不是我们要的。

---

## 5. 绑定 WinUSB

### 方案 A：Zadig（推荐，简单）

1. 下载 https://zadig.akeo.ie/ ；
2. 运行 `zadig.exe`；
3. Options → **List All Devices**；
4. 选择 `04DA:2370`（Interface 0）；
5. 目标驱动选 **WinUSB**；
6. 点击 **Install Driver / Replace Driver**；
7. 设备管理器 → 驱动程序 → 提供程序应为 **WinUSB**。

### 方案 B：随包 PowerShell 脚本（管理员）

在 `driver/` 目录，用**管理员** PowerShell：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ./install-driver.ps1 -ResultPath "$env:TEMP/lumixtool-install.json"
```

注意：脚本会创建本机自签名代码签名证书；如果 Windows 驱动策略拒绝，改用 Zadig。

---

## 6. 只读测试

相机保持服务模式，USB 连接，运行：

```bash
python win_service_probe.py --read 0x80000000 --len 64
```

预期：

```text
device \\?\usb#vid_04da&pid_2370...
read 0x5c addr=0x80000000 len=64 ep=0x81
OK 64
xxxxxxxx...
```

### 如果 `0x81` 失败

S5 的 bulk IN 是 `0x82`，S5M2X 描述符是：

```text
0x81 bulk IN
0x82 interrupt IN
```

可以只再试一次：

```bash
python win_service_probe.py --read 0x80000000 --len 64 --ep 0x82
```

如果两次都失败，**停止**，不要连续试。

---

## 7. 结果怎么判断

### 成功

- 返回 64 字节；
- 说明 Windows/WinUSB 路线可用；
- 下一步：只读更大范围，搜公钥 X/Y、找验签函数；
- 仍然**不写**。

### 失败

- `OPEN_FAILED`：驱动没绑定/WinUSB 不对；
- `READ_FAILED`：通道不应答；
- 相机掉线：和 macOS 一样，通道关闭；
- 停止，改 UART/JTAG。

---

## 8. 安全红线

- **只发 0x5c 读帧**；
- **绝不发 0x9c 写**；
- **绝不发 0x70**（S5 记录会冻结机身）；
- 不刷固件、不 reset；
- 相机异常：正常关机；必要时拔电池（前提是没写入）；
- 不把相机留在服务模式过夜。

---

## 9. 需要回传的信息

1. `win_service_probe.py` 完整输出；
2. 设备管理器 PID/驱动提供程序；
3. 相机是 `2370` 还是 `2382`；
4. 如果成功，`--len 1024` 的输出（前 64 字节即可）。

---

## 10. 当前固件结论

- UPD 容器：已通；
- 跨机型/跨版本差分：已做；
- S5M2X P-256 公钥：已唯一恢复，跨 V2.1/V2.6/V2.7 验证；
- AES payload key：未知；
- 验签函数地址：未知；
- 服务模式 RAM：macOS 失败，待 Windows 复核。

一句话：

> **这个包只验证一件事：Windows + WinUSB 能不能读到 S5M2X 服务模式 RAM。**  
> 读到了，S5 的路线可以继续；读不到，就转 UART/JTAG。

---

## 附录 A：Windows 实测结果（2026-11-30）

> 详版报告：`analysis/35-S5M2X服务模式USB协议实证.md`

### A.1 环境

- DC-S5M2X，序列号 `…XJR2404090055`，服务模式 `04DA:2370` 进入成功；
- WinUSB 由 Zadig 2.9 绑定，`Service=WinUSB`、`Status=OK`；
- Python 3.12.10，纯 `ctypes` 调 WinUSB。

### A.2 结果

| 步骤 | 结果 |
|---|---|
| 设备打开 `WinUsb_Initialize` | ✅ |
| 端点布局 | ✅ `0x01` bulk OUT / `0x81` bulk IN / `0x82` interrupt IN，与假设一致 |
| 标准 `GET_DESCRIPTOR` | ✅ 正常，不影响相机 |
| 控制请求 `0x40`（S5 写法） | ❌ **STALL，err=22** |
| 控制请求 `0x41`（interface） | ✅ 接受 |
| `0x5c` 读帧写入 `0x01` | ✅ 1030 字节被接收 |
| 读 `0x81` / `0x82` | ❌ 无响应 `err=121` |
| PTP `GetDeviceInfo` | ❌ 无响应 |
| vendor IN `0xC1` | ❌ 接受但永不返回数据 |
| **RAM 读取** | ❌ **未达成** |

### A.3 必须修正的一处

本包原实现沿用 S5 的 `WINUSB_SETUP_PACKET(0x40, ...)`。**S5M2X 不接受 `0x40`**，
只接受 `0x41`（vendor / interface recipient）。已在 `usb_link_win.py` 中改为默认 `0x41`，
`win_service_probe.py` 增加 `--recipient` 参数（S5 机型需显式传 `0x40`）。

### A.4 两个容易误判的错误码

| 错误码 | 含义 | 说明 |
|---|---|---|
| `err=22` `ERROR_BAD_COMMAND` | 设备对控制请求回 **STALL** | 该请求不被实现 |
| `err=121` `ERROR_SEM_TIMEOUT` | 设备持续 **NAK** | 请求被接受但没有数据 |

另：`ctrl(0x41)` 有**持久副作用**——调用后 `0x01` 上行通道会锁死，只有重新进入服务模式才能恢复。

### A.5 判定

按第 7 节「失败」分支处理：**通道不应答 → 停止，改 UART/JTAG。**
主机栈因素已排除（macOS 与 Windows+WinUSB 结果一致），瓶颈是 S5M2X 的帧协议未知，
不再是"驱动没绑好"或"端点选错"。

