# 外部工具调研（GitHub，2026-12-05）

> 背景：H2 已打通、H3 的 E3 判负后，用户要求看 GitHub 上有没有现成工具可复用。
> 方法：GitHub API + raw README/源码（web_fetch 后端 404，改用本机 HTTPS）。
> 结论：**没有能直接替代"normal-mode 抓取"的 S5M2X 成品**；有两份值得借鉴/可选复用。

## 1. yis2014/Lumix_S5（★ 最相关，S5 / MC801 / ARM32）

- 仓库：https://github.com/yis2014/Lumix_S5
- 服务模式入口（README 明写，和本项目一致）：
  关机 → 右转轮 `P`、左转轮单拍 → 按住 `PLAYBACK + AF ON` 开机 → `04DA:2370`。
- **`lumix_ml/usb_link.py`**：零依赖 **WinUSB** transport（04DA:2370），
  - **0x5C 1 KiB 块读，~1 MiB/s**（32 位地址，S5 的 RAM 在 0x80000000/0x8F000000）；
  - **0x9C 半字写 + JSON 备份/回滚/校验**；
  - SetupAPI/注册表自动找设备路径。
- **`integrations/s5-unlocker/`**：WebUSB / Android OTG / macOS CLI 的服务模式客户端（19 半字 RAM 补丁档案）。
- **`integrations/lumix-tool/`**：Windows 桌面工具 + **04DA:2370 的 WinUSB 驱动安装向导** + 只读 RAM 诊断。
- **`lumix_ml/boot_exec.py` / `arb_exec.py`**：RAM-only 启动链钩取（`0x800003C4` detour → cave），
  任意 ARM 载荷/读/写，热重启生效、拔电池回原厂；**`sd_toolkit/`** 是 SD 卡 PATCHES.BIN 持久化管理。
- **可用性**：
  - ✅ **服务模式 transport/驱动/入口组合**可直接借鉴；若 pyusb 不稳，可换它的 WinUSB 实现；
  - ❌ 它的 **0x5C 只读 32 位地址**，读不到 S5M2X 的 `0x4_...` 36 位 DRAM —— 我们的 0x5C 魔数补丁仍是必需的；
  - ❌ `boot_exec.py`/`sd_toolkit` 是 **S5 ARM32、不同地址**，**不能**直接搬到 S5M2X；只能借鉴"启动钩 + SD 底座"的架构。

## 2. ShaoCI-Hz/lumix-fullframe-reverse（S5M2X 专用，协议/容器）

- 仓库：https://github.com/ShaoCI-Hz/lumix-fullframe-reverse
- 内容：S5M2X/S5M2/S9/S1/S1H/S5 的 **UPD 容器、ECDSA、loader2/3 目录表、MTP 厂商私有协议**；无固件二进制，只有脚本/文档。
- **`docs/zh/05-厂商私有协议.md`**：通过 WPD/MTP 枚举到 Panasonic 私有 opcode
  **0x9102 / 0x9103 / 0x9104**，0x9102 已能执行（读取上下文，data size 0，buffer 256 KiB）；
  0x9103/0x9104 未测；写通道（`EXECUTE_COMMAND_WITH_DATA_TO_WRITE`）是下一步。
- **可用性**：
  - ✅ 是 **normal-mode host 通道**的唯一新线索（MTP 厂商 opcode），可考虑做只读探测；
  - ❌ 没有现成的内存读/写/执行工具；0x9102 目前是"0 字节读取上下文"，不是 memory dump；
  - ⚠️ 文档自述超时会把 MTP 状态机卡死，需拔插 USB；属于有风险的新方向。

## 3. iampaulc/open-camera-firmware（UPD 通用工具，128 机型）

- 仓库：https://github.com/iampaulc/open-camera-firmware
- 能力：Lumix/Leica/Fuji/Nikon 的 UPD/DAT/bin 解包/重打包、encMode=1/2/3、Ghidra 反编译（companion repos）。
- **S5M2X 不在其 README 的 48 个 Lumix 列表里**（grep S5M2/S5M2X/DC-S5 0 命中）⇒ 对本机型**不直接适用**；
  其 encMode=3 是 Read-Only（ECDSA），与我们的结论一致。

## 4. 其它

- `hypoxic/GoPro-Research/tools/GP2`：同 SoC 家族（Milbeaut/GP2）的固件 section/DTB 提取工具；
  只对"解固件"有用，对运行时抓取无帮助。
- `<external>82/lumix-s1m2-research`：S1M2 研究，不是 S5M2X。

## 5. 结论与建议

1. **没有现成工具能替代 H3 的 normal-mode 抓取**。最接近的是 S5 的 `boot_exec.py`/`sd_toolkit` 架构，
   但 ARM32/不同 SoC，移植成本 ≈ 我们 373/360 已有 machinery，**不建议换**。
2. **值得立刻复用的**：`yis2014/Lumix_S5` 的 **WinUSB transport + 04DA:2370 驱动/入口**；
   若 `pyusb/libusb` 出问题，这是现成替代（但 0x4_ 36 位读仍需我们的魔数补丁）。
3. **值得后续探索的**：ShaoCI 的 **MTP 厂商 opcode 0x9102/0x9103/0x9104**（normal-mode host 通道）；
   先只读 `GetSupportedVendorOpcodes`/0x9102，不要碰写通道；注意 MTP 状态机会卡死。
4. **不要**把 S5 的 RAM 补丁/`boot_exec` 直接搬到 S5M2X（不同 SoC/地址/位宽）。
