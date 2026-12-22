# LUMIX DC-S5M2X · Linux 6.6 LTS + OpenHarmony 轻量软总线与无线改造

> 面向 **Panasonic LUMIX DC-S5M2X（Socionext SC2006B / Milbeaut M20V，4× Cortex-A53）** 的开源 Linux 6.6.166 LTS 移植、闭源 RTOS 桥接驱动开源重写、QCA9377 无线解锁、轻量 OpenHarmony 软总线控制面（类 LUMIX Lab API）与 SD 卡直传 WebDAV NAS（含飞牛 fnOS / FN Connect HTTPS）工程仓库。

---

## 1. 核心架构与改造亮点

![原厂 Linux 4.19 与本项目 Linux 6.6.166 + OpenHarmony 轻量软总线对比](images/linux-6.6-vs-4.19-advantages.png)

> 对比图：保留 Core 0–2 原厂 RTOS 影像管线，仅升级 Core 3 Linux。数据来自本 README 与 `drivers-and-kernel/README.md`；均为本地 QEMU / 离线验证，尚未上真机。图源：[SVG](images/linux-6.6-vs-4.19-advantages.svg)。

DC-S5M2X 采用非对称多核架构：**Core 0–2 运行松下原厂 T-Kernel RTOS（负责传感器、PDAF 对焦、防抖与 4K/6K 录制）**，**Core 3 运行 Linux**。本项目**完全保留原厂 Core 0–2 RTOS 影像管线零损**，仅将 Core 3 的陈旧原厂 Linux 4.19.124 升级为**纯净、零垃圾的 Linux 6.6.166 LTS + OpenHarmony 轻量软总线**：

| 维度 | 原厂 Linux 4.19.124（2018） | 本项目 Linux 6.6.166 + OH 软总线 |
|---|---|---|
| **内核与无线栈** | 4.19 旧内核、QCA9377 SDIO 锁死 `44.4 MHz`、私有蓝牙栈 | **Linux 6.6.166 LTS**，主线内置 `ath10k_sdio`（解锁 `200 MHz`）+ `hci_qca`（BT 5.0）+ `USB NCM` |
| **RTOS 跨核桥接** | 3 个闭源 `.ko`（`pvc_dfs_lock` / `icsm` / `icc`） | **100% 开源 GPL C 重写**，完整 16 槽硬件环 + 跨核自旋锁 + **Linux 6.6 原生 GICv3 SGI 15 `percpu-irq`** |
| **系统纯净度与体积** | 25+ 闭源守护进程、2012 年老 OpenSSH 6.1p1、`~48 MB` RAM | **2.57 MB** 纯净 initramfs、仅 **3 个常驻进程**、开机仅占 **12 MB RAM**（72 MB 可用） |
| **SD 卡读取与 NAS 直传** | 绕 `cam.cgi` + `dlna:60606` + `/tmp` 二次拷贝 | 内核内置 `vfat`/`exfat` **严格只读挂载 `/mnt/sd1`**；`s5m2x-nas-sync`（内置 `mbedTLS 3.6.7` TLS 1.3）64 KB 流式 WebDAV 直传局域网 `:5005` / 飞牛 FN Connect `:443` |
| **类 LUMIX Lab 控制面** | 松下私有封闭协议 | 单进程 `oh_dsoftbus_lite`：`UDP:5684` 自动发现 + `TCP:37025` 控制面 + **`HTTP:8080` REST/媒体流**（`SD_GET` / `SHUTTER` / `SET_PARAM` / `LUT_PUT` / `NAS_SYNC`） |

---

## 2. 目录结构

```text
OpenHarmony/
├── README.md                                # 本说明文档
├── LICENSE                                  # GPL-2.0
├── 01-架构与协议调研/                         # OpenHarmony 适配可行性、架构边界与协议调研报告
├── 02-OH-L2主系统与去界面路线/                # OH L2 去界面与双核共存实验记录
├── 03-代码原型与模拟器脚本/                   # 早期 ICC/ICSM/DFS 协议原型与测试脚本
├── 04-外部鸿蒙生态联动/                       # HarmonyOS NEXT 客户端对接与 flow_ptp 方案
├── 05-内核升级与无线驱动重写工程清单.md         # 内核升级与 QCA9377 无线改造工程总表
├── 05-App控制协议与OpenAPI文档.md             # 手机/电脑端类 LUMIX Lab App 控制协议与 OpenAPI 3.0 规范
├── drivers-and-kernel/
│   ├── README.md                            # 阶段 1 & 阶段 2 实测验收总表
│   ├── phase1-4.19-wireless/                # 4.19 SDIO 200MHz 解锁补丁与调优配置
│   ├── phase1-rtos-bridge-oss/              # 3 个开源 RTOS 桥接驱动源码（兼容 4.19 / 5.10 / 6.6）
│   ├── phase1-prebuilt-arm64/               # 4.19 预编译验证产物
│   ├── phase2-kernel-5.10/                  # SC2006B / M20V 平台驱动与参考 DTB
│   ├── phase2-oh-services/                  # oh_dsoftbus_lite.c + s5m2x-nas-sync.c 源码
│   └── phase2-prebuilt-k66-arm64/           # Linux 6.6.166 内核、纯净 DTB、2.57MB initramfs 与预编译组件
├── tools/
    ├── run-k66-emu-nas.sh                   # 本地 QEMU 一键启动脚本（含 SLIRP 联网与 SD1 挂载）
    ├── lumix-oh-ctl.py                      # macOS / Linux / Windows 配套控制端（发现/参数/下片/LUT/NAS同步）
    └── lumix-dbg.py                         # 统一调试工具（QEMU QMP / SSH / HDC）
└── images/                                  # 对比图与说明图（SVG + PNG）
```

---

## 3. 快速体验（本地 QEMU 模拟器，零硬件风险）

### 前置条件
- 已编译带 `libslirp`（`-netdev user`）的定制 `s5m2` QEMU（默认路径 `~/emu-s5m2x`，可通过环境变量 `EMU_DIR` 覆盖）。

### 启动模拟器
```bash
./tools/run-k66-emu-nas.sh
```
启动后（约 1 秒内核启动 + 10 秒密钥就绪）自动开放以下本地端口：
- `UDP 127.0.0.1:5684`：OpenHarmony DSoftBus 局域网发现
- `TCP 127.0.0.1:37025`：控制面协议（`lumix-oh-ctl.py`）
- `HTTP http://127.0.0.1:8080`：内嵌 REST & 媒体流（浏览器可直接打开 `/api/sd/list`、`/api/params`）

### 使用配套控制端联调
```bash
# 1. 自动发现相机 & 查询拍摄参数
python3 tools/lumix-oh-ctl.py --host 127.0.0.1 discover
python3 tools/lumix-oh-ctl.py --host 127.0.0.1 params

# 2. 浏览 SD 卡照片 & 下载原片
python3 tools/lumix-oh-ctl.py --host 127.0.0.1 sd-list
python3 tools/lumix-oh-ctl.py --host 127.0.0.1 sd-get DCIM/100_PANA/P1000001.JPG /tmp/p1.jpg

# 3. 远程改参数、按快门（经 /dev/icc0 + SGI 15）、推送 .cube LUT
python3 tools/lumix-oh-ctl.py --host 127.0.0.1 set-param iso 800
python3 tools/lumix-oh-ctl.py --host 127.0.0.1 shutter press
python3 tools/lumix-oh-ctl.py --host 127.0.0.1 lut-push /path/to/my.cube

# 4. 直传飞牛 NAS（支持局域网 HTTP :5005 与外网 HTTPS FN Connect :443）
python3 tools/lumix-oh-ctl.py --host 127.0.0.1 nas-sync \
  https://dav.<你的FN-ID>.5ddd.com:443/<可见目录>/LUMIX --user <账号>:<密码>
```

---

## 4. 安全与合规声明

- **严禁破坏性真机写入**：本项目全部内核与 rootfs 变更均在 QEMU 模拟器内验证；在无 NAND 编程器整片备份或备机前，**严禁直接向真机 `/dev/nvmd0` 写入或覆盖 `loader1` / `program #0 (RTOS)` / `compress_pr`**。
- **不含私有密钥与厂商固件**：本仓库不包含任何机型 AES 密钥、厂商闭源固件二进制镜像或个人账号/服务器凭证。
- **开源协议**：内核驱动与用户态 C 服务采用 **GPL-2.0** 协议发布，详见 [LICENSE](./LICENSE)。

> 公开副本的删减、脱敏与预编译产物说明见 [PUBLISH-NOTES.md](PUBLISH-NOTES.md)。
