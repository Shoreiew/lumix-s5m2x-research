# SD 卡启动 OpenHarmony Demo —— 可行性评估与实施方案

> 建立：2026-12-07　｜　状态：**已定案 —— SD2 真机 SD；验收线 = 开机动画 + 静态 splash**
> 2026-12-07 补：用户已拍板三问（§⑦），投桩通道与 raw dump 核查结论见 §⑧。
> 目标：开机有鸿蒙开机动画、进得了桌面，且 rootfs/kernel/DTB 从 SD 卡来。
> 前置阅读：`README.md`、`reports/441/442/443`、`demo/PLAN.md`、`server/MANIFEST.md`。
> 口径：◆ = 服务器/日志实证；◇ = 高置信推断；○ = 未闭环。
> 合规：无密钥、口令、序列号、公网 IP、S9 内容。

---

## ⓪ 先厘清"从 SD 卡启动"的三种含义

| 层级 | 含义 | 现状 | 风险 |
|---|---|---|---|
| **L-SD1** | 模拟器里 rootfs 放 SD 卡镜像（`sd3.img` 三分区），内核/initrd 由 QEMU 参数传入 | ✅ **已做通**，每轮实验都是这么跑的（oh-sd.log） | 🟢 无 |
| **L-SD2** | 真机 kernel/DTB/rootfs **全从 SD 读**，但第一阶段仍从 NAND（loader1→RTOS→app→CPU_ON）；用 DRAM 投桩改 U-Boot 的 env/FDT，NAND 一字节不写 | ⏳ 未做，路线已定（443 §⑦） | 🟢 拔电即恢复；每次冷启动要重注入 |
| **L-SD3** | 插卡即开机、Boot ROM 直接读 SD、完全不碰 NAND | ❌ 需改 loader1/Boot ROM | 🔴 **单向门，不建议** |

**本方案默认目标 = L-SD2**（"直接从 SD 卡启动"的合理解释），并规定 **L-SD1 的 D1 demo 是必经前置**——因为 L-SD2 只是把已经在模拟器上跑通的系统搬到真机 SD 上，系统本身不通的话，换介质也白搭。

> 诚实声明：L-SD2 并非"插上卡就开机"。机器仍从 NAND 走第一段引导链，SD 提供 kernel/DTB/rootfs；投桩通道每次冷启动要重注入一次。真正"插卡即开机"属于 L-SD3，不在本方案范围。

---

## ① 家底盘点（本次新发现）

### 1.1 已验证能用（◆）

| 资产 | 位置 | 状态 |
|---|---|---|
| SD 卡镜像 | `~/oh-emu/sd/sd3.img`（8 GiB，12-07 06:56 更新） | p1 system 2G→/usr、p2 vendor 512M、p3 data；`ohos.required_mount` 挂载生效，oh-sd.log 有实证 |
| OH 系统镜像 | `~/oh-emu/ohos-r8/ohos-arm64-desktop/images/` | system 2 GiB / vendor 512 MiB / userdata 2 GiB；第三方预编译 r8（OH 6.1 / NEXT），非官方签名但可作 demo |
| 带 SELinux 内核 | `~/e1p/src/arch/arm64/boot/Image` | 14,475,272 B，SELinux 已开 |
| 内存 DTB | `~/oh-l2/dtb/factory_big_1561.dtb` | 1561 MiB 四节点，已验证 |
| initramfs | `~/oh-l2/initramfs/ohram17.cpio.gz` | 最新；samgr 双补丁 + /data 骨架预建 |
| noalloc 补丁 | `~/oh-l2/patch/06_compress_pr_noalloc.bin` | 腾出 1274 MiB，已验证 |
| 显示帧抓取工具 | `~/oh-emu/disp/`（rsp.py / qmp.py / exp34.py / 多张 PPM） | gdbstub 写 s5m2 DISP 输入缓冲 `0x457C52080`(Y)/`0x457D42080`(C)，960×640、pitch 1536；**能抓到真实帧** |
| 真机 DRAM 投桩通道 | 443 §⑦ 引用 385/430 报告 | 已在真机验证过，可改 DRAM 里的 DTB/cmdline |
| U-Boot SD 补丁 | `work/sdcardrun/uboot_sd_min2.bin`（264 B） | QEMU 三场景全通、无卡自动回退 NAND |

### 1.2 两个容易误判的点

1. **`~/oh-emu/disp/` 的截图不是 OH 自己渲染出来的**：exp34.py 是"通过 gdbstub 往 s5m2 的 DISP 输入缓冲写 YUV 测试图"，属于相机 UI 那条链。它证明的是**模型的显示输出通道可写、可抓**，不等于 OH 的 composer 能把画面送进去。
2. **`~/oh-emu/README.md` 说"`--full` 下 guest 不枚举 mmcblk"是 12-05 的旧结论**：后来模型加了 `S5M2_SDHCI_BASE/SPI/GLUE` 环境变量支持（见 research/rtos-replace-2），12-06/07 的 oh-sd.log 已经跑通三分区挂载。**以最新日志为准，不要被旧说明带偏。**
3. **QEMU virt 上 OH 290 秒进 launcher**（`run-oh.sh`，4 vCPU/4 GB/TCG）——那是标准 virt 机器，不是 s5m2 模型。它证明"这份 OH 镜像本身有开机动画和桌面"，不证明"s5m2 上能出画面"。

---

## ② 两级验收标准

### D1 —— 模拟器 SD demo（本方案主目标，3–7 个工作日）

| # | 验收项 | 判据 |
|---|---|---|
| 1 | SD 启动语义 | kernel/DTB/initrd 由 QEMU 参数给，rootfs 三分区全部来自 `sd3.img`，`ohos.required_mount` 全成功 |
| 2 | 开机动画 | `bootanimation` 实际渲染出动画帧（用 `~/oh-emu/disp/` 的抓帧工具抓到 PPM 且非纯色），不只是进程活着 |
| 3 | 进入系统 | `bootevent.appfwk.ready` 置位 → launcher 起 → `bootevent.launcher.ready` 置位 → 抓到桌面帧 |
| 4 | 提速 | 冷启动到桌面 ≤ 3 分钟（当前 renderservice.ready 已 ~494 s，单核模拟器） |
| 5 | 极简 | 服务集裁剪后无重启风暴、无功能性缺失（除明确砍掉的） |

### D2 —— 真机 SD 会话级 demo（依赖 D1，1–2 人周）

| # | 验收项 | 判据 |
|---|---|---|
| 1 | NAND 零写 | 全程只改 DRAM 副本，program 区一字节不动 |
| 2 | kernel/DTB/rootfs 来自 SD | 真机串口确认 SD 枚举成功、三分区挂载成功、内核 `Memory:` 为 1561 MiB |
| 3 | 开机动画 + 桌面 | 真机屏幕实际出画面（或明确标注降级） |
| 4 | 可重复 | 冷启动重注入后能复现，拔电后 NAND 原样 |

> **A3′ 判决后的验收分层（2026-12-07，见 `reports/445`）**：内核无 fbcon/DRM/simplefb ⇒ 内核 logo 静态 splash 不通（需新写 fb 驱动）；OH composer_host 持续 exit 255 ⇒ 图形栈带伤。因此真机验收改为三层：
> - **S0 保底（B2 硬判据）**：真机串口出现 `Memory: 1526960K/...` + SD 三分区挂载成功 ⇒ SD 启动链通，**不需要屏幕**；
> - **S1 加分**：bootanimation 动画帧（需 composer 活，先靠 A1 hilog 取证拿死因）；
> - **S2 备选**：静态 splash 单帧（需新写 s5m2 DISP fb 驱动，与 B1 相当工作量，暂不启动）。
>
> A1 hilog 取证**升为关键路径**（不只是 foundation，也要拿 composer_host exit 255 的死因）；dump 时点加密到 330/370/415/435 s。

**降级验收**：若 composer 在 s5m2 模型上不可用，开机动画降级为静态 splash（内核 logo / bootanimation 失败后的单帧），**必须诚实标注为降级**，不能算完整 D1。

---

## ③ 路线 A：先做 D1 模拟器 SD demo（推荐先走这条）

核心判断：**挡在"开机动画和界面"前面的不是 SD 卡，是 foundation 死因 + 显示链**。SD 只是载体，已经通了。

### 阶段 A1 —— M1 hilog 取证（半天，唯一硬门槛，零风险）

不做这步就往下猜，后面每一轮都是 10 分钟起步的盲跑。

1. `cp -r ~/oh-l2/initramfs-src /tmp/ohrd18`；
2. 改 `init.sh` 的 PSD 快照块，在 360/450/540 s 三个时点插入：
   ```
   echo "=== HILOG DUMP t=<n>s ==="
   /system/bin/hilog -x > /dev/console 2>&1 || /usr/system/bin/hilog -x > /dev/console 2>&1
   /usr/system/bin/hilog -x >> /data/demo-hilog.log 2>&1
   ```
   （两条路径都试，/data 落一份防串口交错丢失）
3. `cd /tmp/ohrd18 && find . -print0 | cpio -o -H newc | gzip -9 > /tmp/ohram18.cpio.gz`；
4. 复制 `~/oh-l2/scripts/ohsd.sh` → `ohdemo1.sh`，改 `S5M2_LOG=/tmp/oh-demo1.log`、`--initrd /tmp/ohram18.cpio.gz`、`S5M2_TIMEOUT=700`；
5. **必须后台跑**：`ssh_run.py` 单次 120 s 超时，一轮 15–20 min；`pkill -f "qemu-system-aarch64 -M s5m2"` 清场后 `nohup bash ... &`，每分钟轮询输出文件；
6. 归档 `~/oh-l2/logs/oh-demo1.log`，抓 `=== HILOG DUMP ===` 段，关键词：`SAFWK`、`foundation`、`AddSystemProcess`、`failed to add local abilitymanager`、`no right profile`、`ParseSaProfiles`、`waiting for samgr`。

**判据表**：

| hilog 出现 | 结论 | 下一步 |
|---|---|---|
| `failed to add local abilitymanager` | AddSystemProcess 注册失败坐实 | → A2-A samgr 第三补丁（首选） |
| `InitSystemAbilityProfiles no right profile` | profile 解析失败 | → 查 trust json / schema |
| `CheckSystemAbilityManagerReady failed` | binder 未就绪（442 已基本排除） | → 复核 binder |
| `JoinWorkThread stop, will exit` | IPC 框架停止 | → 查 binder 驱动稳定性 |

### 阶段 A2 —— M2 foundation 存活（1–3 天，依赖 A1）

- **A2-A 首选**：照 441 已验证的补丁模式，在 `~/oh-l2/analysis/samgr.dis`（7.7 MB）里定位 `AddSystemProcess` 校验分支，打第三补丁（nop / 恒返 ERR_OK），重打 samgr.patched → ohram19 → 复跑。判据：foundation 寿命 >60 s 或 `appfwk.ready` 置位。
- **A2-B 若死因指向 access token**：写最小 `access_tokenid` 内核驱动。接口已反出：`/dev/access_token_id`、`ioctl 0x40084102`（`_IOW('A',2,u64)`）、open 失败返回 -2；替换 init.sh 里 `mknod c 1 3` 的占位节点。
- **A2-C 若 binder SID 为空**：内核 binder 改造，工作量最大，仅 A/B 都不成立时启动。
- **风险**：foundation 存活后会暴露 appspawn/BMS/WMS 的新一层依赖，按"每轮 hilog → 定位 → 补丁 → 复跑"迭代。

### 阶段 A3 —— M3 显示链判决（1–2 天，**可与 A1/A2 并行，建议尽早做**）

这是"开机动画能不能看见"的关键，别等到最后才发现模型不出画面。

| 待办 | 做法 | 验收 |
|---|---|---|
| A3-a composer_host exit 255 根因 | 读 `~/oh-l2/cfgs/graphic.cfg` 全文 + `~/oh-emu/run-oh.sh` + `disp/`、`bridge/` 既有方案；查 vendor 显示 HDI 线索 | 说清 255 是 HDI 缺库、模型缺显示硬件、还是依赖未就绪 |
| A3-b 模型扫描输出 | 在 `--full` OH 模式下，用 `disp/` 的 gdbstub/QMP 工具读 DISP 缓冲，看 guest 是否写入 | **明确"OH 模式下屏幕有像素"或"不可用"** |
| A3-c bootanimation 依赖面 | 读 `cfgs/bootanimation.cfg`（已确认：uid graphics、once、importance -20、bootevents started/finished）；核对 OH 上游实现是否只依赖 RenderService（renderservice.ready 已置位）不依赖 WMS | 说清 foundation 未通时能否先出开机画面 |

**结论矩阵**：
- A3-a/b/c 全通 → 开机动画可能在 foundation 修好前就先出来，demo 第一里程碑提前达成；
- composer 在模型上不可用 → 降级静态 splash（诚实标注）；
- bootanimation 依赖 WMS → 只能排在 A2 之后。

### 阶段 A4 —— M4 极简服务集与提速（0.5–1 天，可并行）

1. 读 `~/oh-l2/cfgs/_list.txt`（137 个）分四级：A 系统根基必留 / B 图形动画链必留 / C launcher 链必留 / D 其余 ~110 个可砍；
2. 分两档落地 `demo-min` → `demo-tiny`，每砍一轮跑一次看重启风暴；
3. cmdline 加 `audit=0`（441 实测 audit_lost 6000+ 拖慢启动）与 `loglevel=4`；稳定后移除 init.sh 的 PSD 快照块（每轮省 240 s 双份 ps）；
4. 预期：服务数 137 → ~30，renderservice.ready 从 ~500 s 降到 ~180 s（◇ 待实测）。

### 阶段 A5 —— M5 launcher 桌面（0.5–1 天，依赖 A2/A3）

foundation 通后 `appfwk.ready` 应置位 → init 拉 launcher → `bootevent.launcher.ready` → 用 `disp/` 工具抓桌面帧。新暴露问题预期来自 appspawn、BMS 首次真正工作、WMS 对 composer 的依赖。

**备选 F**：若 A2 工作量爆炸，换 OH 小型系统镜像（launcher lite 自带图形，无 foundation/appspawn 重依赖）——需要新的镜像构建线，量级数周，不进主路径。

---

## ④ 路线 B：D1 达成后做 D2 真机 SD demo

### 前置（缺一不可）

1. D1 完整达成（开机动画 + 桌面在模拟器上跑通）；
2. **先做含 OOB/FTL 的完整 NAND raw dump** —— 目前没有，这是唯一兜底；
3. 真机 DRAM 投桩通道可用（385/430 已验证过，需确认当前环境仍可用）；
4. 确认能接受"每次冷启动重注入"这一使用形态。

### 步骤（443 §⑦ 定稿）

1. 把 `work/sdcardrun/uboot_sd_min2.bin`（264 B 补丁，QEMU 三场景全通、无卡自动回退 NAND）改造成 **DRAM 投桩版**：EL3 stub 写 DRAM 里 U-Boot 镜像（`0x4_00180000`）的 env/FDT 偏移，**NAND 一字节不写**；
2. 真机只读确认 SD 时钟门（`0x9B` 读 `0xD150000/0xD1500A0`）；
3. 真机第一次 SD 读验证（KERNEL.BIN/DTB.BI 测试卡）；
4. 会话级 SD 启动 OH：kernel/DTB/rootfs 全从 SD，每次冷启动重注入；
5. 持久化（policy=1 盲刷 309 KB 子范围）是后续决策，**不进零砖险范围**。

### 待证项（真机第一次上电才能定）

- Boot ROM 是否验 loader1（与换 rtos.bin 无关）；
- CPU_ON context 走 x3 还是 x4；
- 原厂 U-Boot 是否带 mmc 驱动（○，决定 SD 上 kernel/DTB 由谁读）；
- 真机显示链路是否可用（模拟器 A3 只证明模型侧，真机屏是另一回事）。

---

## ⑤ 风险与红线

| 风险 | 等级 | 缓解 |
|---|---|---|
| M1 死因指向内核 binder 层（A2-C） | 中 | 预算按 3–7 天弹性；备选 F 兜底 |
| composer 在模型上不可用 | 中 | A3 提前判决；降级静态 splash 并诚实标注 |
| 真机 NAND 变砖 | 🔴 高 | 只走 DRAM 投桩；**B1 改的是 DRAM 里的 U-Boot 副本，断电即复原，最坏是假死（拔电池可救）**；唯一真砖路径是"把补丁刷进 NAND program 区"，禁止；B0 预检须确认 U-Boot 无自动 `saveenv`；新桩 allowlist 按 `0x4_00180000` 最小圈定；H1-OH §六红线不碰真机 NAND |
| 极简裁剪砍断依赖链 | 低 | 分两档 + 每轮复跑 |
| audit=0 影响 hiview 事件 | 低 | 先调大 `audit_backlog_limit` 做温和版 |
| foundation 存活后暴露新一层问题 | 高 | 方法已固化：每轮 hilog → 定位 → 补丁 → 复跑 |
| 服务器实验排队/环境漂移 | 低 | 脚本模板已固化（ohsd.sh 系）；先 pkill 清场 |

---

## ⑥ 工作量与里程碑总表

**按已定案目标（SD2 + splash 验收线）重排的关键路径**：

| 阶段 | 内容 | 前置 | 工作量 | 状态 |
|---|---|---|---|---|
| **B0** | **真机只读预检**（USB 枚举 / switch / SD 时钟门 / U-Boot mmc） | 相机在手、服务模式 | 半天 | ✅ **已完成 2026-12-07，全绿**（见 `reports/444`）；相机仍原厂态 |
| **A3'** | **splash 显示链判决**（内核 framebuffer/simplefb 出单帧；真机优先） | B0 可选 | 0.5–1 天 | ⏳ 关键路径 |
| **B1** | min2 补丁 DRAM 投桩版改造（264 B → 改 U-Boot env/FDT） | B0 + A3' | 2–4 天 | ⏸ **新代码，最大未知** |
| **B2** | 真机会话级 SD 启动：kernel/DTB/rootfs 全从 SD，看到 splash | B1 | 3–5 天 | ⏸ |
| A1 | ohram18 hilog 取证 | — | 半天 | ⏸ 降级为可选（仅bootanimation路线需要） |
| A2 | foundation 存活 | A1 | 1–3 天 | ⏸ 可选增强（完整桌面才需要） |
| A4 | 极简服务集 + 提速 | — | 0.5–1 天 | ⏳ 可选，改善体验 |
| A5 | bootanimation 动画帧 / launcher 桌面 | A2 + A3 | 0.5–1 天 | ⏸ 加分项 |

**工作量**：保底 splash demo（B0+A3'+B1+B2）约 **1–1.5 人周**；加 bootanimation 动画帧 +1–2 天；完整桌面再 +3–7 天。
原 D1 模拟器 demo 不再是硬前置——但**建议 A3 显示链判决在模拟器上先做**（零风险、可复用 `disp/` 工具），能提前排掉"真机不出像素"的风险。

---

## ⑦ 三项决定（2026-12-07 用户已拍板）

1. **目标形态 = L-SD2 真机 SD**（kernel/DTB/rootfs 全从 SD，NAND 零写，每次冷启动重注入）。
2. **验收线 = "开机动画 + 静态 splash"** —— 完整 launcher 桌面不再是硬指标。
3. **投桩通道与 raw dump 条件 = 本次核查，结论见 §⑧**。

### 验收线放宽后的连锁影响（重要）

"开机动画 + 静态 splash 就算过"**大幅改变了技术路线**：

- ✅ **好消息**：开机动画 `bootanimation` 只依赖 RenderService（`bootevent.renderservice.ready` 已在 486 s 置位），**不依赖 foundation**——它可能在 foundation 还没修好时就能单独跑出来（◇，上游实现待核）。静态 splash 更保守，走 U-Boot/内核 logo 或 bootanimation 失败后的单帧，**完全绕开 sa_main 家族**。
- ✅ 所以 **A2（foundation 存活）从"必经前置"降级为"可选增强"**，D1 的关键路径缩短为 **A1 取证（可选）→ A3 显示链判决 → A4 极简提速 → splash/动画落地**。
- ⚠️ 但有一道硬坎没变：**"能不能在屏幕上看到像素"**。模拟器的 `disp/` 只证明**模型侧**可写可抓；真机 composer_host 一直 exit 255，真机显示链路（DDIC/HDMI/SDM）在 OH 模式下**从未验证**。静态 splash 若走内核 framebuffer/simplefb，可能比 OH 图形栈更容易出画面——这是本次方案要优先验证的方向。
- ⇒ 建议验收拆成两档：**splash 单帧（保底，必须先拿到）** → **bootanimation 动画帧（加分）**。

---

## ⑧ 投桩通道 / raw dump 可用性核查（2026-12-07，只读）

### 8.1 结论：投桩通道 ✓ 能用，工具链完整，且是真机验证过的

| 能力 | 报告 | 真机状态 | 工具 |
|---|---|---|---|
| **EL3 读桩**（读物理地址→DRAM 输出块） | `analysis/385` | ✅ **真机四条全 PASS**（DRAM / DISP+HDMI / DISP 通道1 / CE），每条过一次电源开关；`MAGIC/TOKEN/STATUS/COUNT` 全对 | `work/readstub/rs_real.py` + `stub_read_0820c600.bin`(500 B) |
| **EL3 写桩 v4**（改 DRAM 字节） | `analysis/430` | ✅ **真机 1/1 PASS**；`SEQ=1 / STATUS=0 / DONE=0x5A5AA5A5 / APPLIED=2 / SKIPPED=0`，无 mirror、未卡死 | `work/sdsafe/stub_v4_0820c300.bin`(588 B) + `work/el3warm/el3warm.py` |
| **跨 warm boot 存活** | `analysis/331` | ✅ 补丁跨 **2 次 warm boot + 5 种模式切换**全部健在；`magic@0x4_00080C08=0` 证明不是 resume | `work/readesm/` |
| **只读预检 / 装桩 / 验证 / 复原** | 385 §③、430 附 RUNBOOK | ✅ 流程固化，含 `selftest`（52 项离线）、`preflight`、`uninstall` 复原 | `work/readstub/README.md`、`work/sdsafe/RUNBOOK.md` |

**关键判据（真机可复现）**：switch `0xFC64/0x97FF`（原厂）→ `0xFDB5/0x97FF`（写桩）/ `0xFE75`（读桩）；USB `04DA:2370` WinUSB；触发靠服务模式拍照（SD 写 SMC → `0x8200C001` → `bl 0x0820Cxxx`）。安装末尾出现过 USB timeout，拔插后续写即可，不必拔电池（385 §⑥、430 §二）。

### 8.2 但有一个必须先接受的约束

**SRAM 桩过不了电源开关**（385 §⑦.1 实测：电源开关后 `0x0820C600` 全零、邮箱区变 `0xFF`）。
⇒ 每次冷启动都要重走一遍：`preflight → install → stage → arm → 物理触发 → verify`。
⇒ 这正是 L-SD2"会话级 demo、每次冷启动重注入"的含义，**不是缺陷，是设计前提**。

**写桩的目标窗口有限**（`el3warm` 手册 §3）：单描述符 `len ≤ 0x400`、NDESC ≤ 8、两个窗口 allowlist（默认 DRAM app 区）。
→ 用它改 1561 MiB 的 DTB（26 KB）需要分块，或另造专用桩；**改 U-Boot env/FDT 偏移属于新写桩需求，不是现成功能**。

### 8.3 raw dump：官方整包 ✓ 有，OOB/FTL 全片 raw ✗ 没有

| 项 | 状态 |
|---|---|
| 官方整包备份 | ✅ `work/sd_backup/ROBKUP_S5m2XV27.bin`（179,207,168 B）及 `ROBKUP_S5m2XV27_P7_dual.bin`、官方 `.upd`；各 eep 区 A/F/K/U/X 的 TXT 备份齐全 |
| 含 OOB/FTL 的 raw dump | ❌ **没有**。`work/dumpprep/` 工具齐全（probe/readproof/dump + 四种 stub 生成器），但 README 明写"已离线 dry-run 通过，**没有在相机上跑过**" |
| 结论 | 443 的"raw dump 前置"对 **L-SD3（写 NAND）是硬要求**；对 **L-SD2（零 NAND 写）是保险项而非硬前置**——桩只写 SRAM/DRAM，失败唯一恢复是拔电池/断电 |

### 8.4 最终判断

**投桩通道能用、工具链能直接用、raw dump 条件对 L-SD2 不卡脖子 ⇒ L-SD2 可以上真机。**

但必须诚实标注两个"没验证"：

1. **改 U-Boot env/FDT 让 U-Boot 从 SD 读 kernel/DTB** —— 385/430/331 验证的是"改 DRAM 里的数据补丁"，不是"改引导参数换启动介质"。`work/sdcardrun/README.md` 的结论是"**全系统 SD + NAND 不动 = 不可能**（Boot ROM 锁 NAND、loader1 在 NAND、U-Boot 太晚）"，U-Boot 只能换 kernel/DTB。**要落地必须先做 295 §④ 的 264 B min2 补丁 + DRAM 投桩版改造，这是新代码，不是现成脚本。**
2. **真机显示链在 OH 模式下从未验证** —— 静态 splash 走内核 framebuffer 是更稳的第一目标；OH bootanimation 要过 composer，风险更高。

⇒ 建议真机第一步做 **只读预检**（不写任何东西）：服务模式 `04DA:2370` 枚举 → `rs_real.py preflight` / `el3warm.py preflight` 读 switch + anchor → SD 时钟门只读确认（`0xD150000`/`0xD1500A0`，338 §1.2 已降级为保险项）→ 确认 U-Boot mmc 驱动存在与否。预检全绿再谈装桩。

---

## 附：关键文件速查

| 要看什么 | 去哪 |
|---|---|
| 三种 SD 启动含义与风险 | 本文 §⓪ |
| hilog 取证步骤 | `demo/PLAN.md` §② / 本文 A1 |
| foundation 死因证据链 | `reports/442` |
| SELinux + samgr 双补丁 | `reports/441` |
| 真机 SD 启动路线 | `reports/443` §⑦ |
| 显示帧抓取工具 | 服务器 `~/oh-emu/disp/`（rsp.py / qmp.py / exp34.py） |
| OH 镜像与 launcher 判据 | 服务器 `~/oh-emu/README.md` |
| SD 卡镜像 | 服务器 `~/oh-emu/sd/sd3.img` |

*方案完 · 2026-12-07。确认目标形态后可执行 A1。*
