# OH Demo 实施计划 —— 开机画面 · 进入系统 · 极简 · SD 启动

> 建立：2026-12-07　｜　状态：**计划（M1 待执行）**
> 目标：在 DC-S5M2X 模拟器上做出一个 OpenHarmony demo——上电出开机动画，动画结束进入系统桌面。
> 前置阅读：`reports/442`（foundation 死因收敛）、`reports/443`（RTOS/存储/启动架构）、`reports/441`（SELinux 打通）。
> 口径：◆ = 实测/源码/日志证实；◇ = 高置信推断；○ = 未闭环。
> 合规：无密钥、无序列号、无公网 IP、无口令、无 S9 内容。

---

## ⓪ Demo 的两级验收标准

**D1（模拟器 demo，本计划主目标）**

| # | 验收项 | 判据 |
|---|---|---|
| 1 | 开机画面 | `bootanimation` 在屏幕上实际渲染出动画帧（不只是进程活着） |
| 2 | 进入系统 | `bootevent.appfwk.ready` 置位 → launcher 启动 → `bootevent.launcher.ready` 置位 → 屏幕出现桌面 |
| 3 | 极简 | 服务集裁剪后无重启风暴、无功能性缺失（除被明确砍掉的） |
| 4 | 提速 | 冷启动到桌面 ≤ 3 分钟（当前 renderservice.ready 已 ~494 s，单核模拟器） |
| 5 | SD 启动 | kernel/DTB/rootfs 全部来自 SD 卡（模拟器上即 sd3.img 流程；真机见 M6） |

**D2（真机会话级 demo，后续目标）**：零 NAND 写（DRAM 投桩 U-Boot min2 补丁），kernel/DTB 从 SD 读，OH 从 SD ext4 启动到同等效果；每次冷启动需重注入。路线与预算见 `reports/443` §⑦（1–2 人周）。

> 诚实声明：`foundation` 里住着 WMS/IMS/AppMS/BMS——**没有它就没有窗口系统，launcher 不可能起**。所以 D1 的核心不是"绕过"而是"修复"；绕过路线只有换小型系统镜像（另一个量级的工程，列为备选 F，见 ⑥）。

---

## ① 当前基线（已工作的部分，◆）

| 能力 | 状态 | 证据 |
|---|---|---|
| 内核 4.19 + SELinux + policy.31 | ✅ | `reports/441`，setcon 失败归零 |
| samgr 真实运行 | ✅ | `SAMGR: main called`、`bootevent.samgr.ready` 176 s |
| 图形服务部分就绪 | ✅（部分） | `bootevent.renderservice.ready` 494 s |
| 内存 1561 MiB | ✅ | `reports/440` |
| SD rootfs 挂载语义 | ✅ | 模拟器 sd3 三分区 + `ohos.required_mount` |
| 服务被 exec | ✅ | ServiceExec 431+ 次，exit 21 已消灭 |
| **foundation 存活** | ❌ **阻塞** | `reports/442`：sa_main 家族集体 exit 0 |
| **屏幕出像素** | ❓ 未验证 | composer_host 反复 exit 255；OH 模式下模型是否有扫描输出 ○ |
| **bootanimation 渲染** | ❓ 未验证 | 进程有启动记录，能否独立于 foundation 出画面 ○ |

**关键路径**：`M1 取证 → M2 foundation 修复 → M5 桌面`（串行主线）；`M3 显示链`、`M4 极简化` 可并行推进。**M1 是唯一硬门槛**——没有死因字符串，M2 无法动手。

---

## ② M1 —— hilog 取证（半天，零真机风险，最高优先级）

目的：把 foundation/sa_main 的真实死因从 hilogd 缓冲捞出来，终审 442 的两个候选出口。

### 操作步骤（服务器 <BUILD_SERVER_IP>:22，连接工具 `scripts/ssh_run.py`）

1. `cp -r ~/oh-l2/initramfs-src /tmp/ohrd18`（源树已含 samgr 补丁 + /data 骨架逻辑）；
2. 编辑 `/tmp/ohrd18/init.sh` 的 PSD 快照块（`( exec >/dev/console 2>&1 ... ) &`）：把现有 240/480 结构改为在累计 **360 s / 450 s / 540 s** 三个时点各插入：
   ```
   echo "=== HILOG DUMP t=<n>s ==="
   /system/bin/hilog -x > /dev/console 2>&1 || /usr/system/bin/hilog -x > /dev/console 2>&1
   /usr/system/bin/hilog -x >> /data/demo-hilog.log 2>&1
   echo "=== HILOG DUMP END ==="
   ```
   （/system 与 /usr 两种路径都试，记录哪个能用；/data 落盘一份防串口交错丢失）
3. 重打包：`cd /tmp/ohrd18 && find . -print0 | cpio -o -H newc 2>/dev/null | gzip -9 > /tmp/ohram18.cpio.gz`
4. 新建 `~/oh-l2/scripts/ohdemo1.sh`（模板 `~/oh-l2/scripts/ohsd.sh`）：改 `S5M2_LOG=/tmp/oh-demo1.log`、`--initrd /tmp/ohram18.cpio.gz`、`S5M2_TIMEOUT=700`；
5. **执行方式（重要）**：`ssh_run.py` 单次命令 120 s 超时——必须 `nohup bash ~/oh-l2/scripts/ohdemo1.sh > /tmp/ohdemo1.out 2>&1 &` 后台启动，然后每 ~60 s 轮询输出文件直到完成（全程 ~15–20 min）；先 `pkill -f "qemu-system-aarch64 -M s5m2"` 清场；
6. 跑完 `cp /tmp/oh-demo1.log ~/oh-l2/logs/oh-demo1.log` 归档；
7. 分析：抓出全部 `=== HILOG DUMP ===` 段落；重点关键词：`SAFWK`、`foundation`、`AddSystemProcess`、`local abilitymanager`、`no right profile`、`ParseSaProfiles`、`waiting for samgr`、`ReportSaMainExit`。

### 判据表（死因字符串 → 下一步动作）

| hilog 里出现 | 对应出口 | 下一步 |
|---|---|---|
| `failed to add local abilitymanager` | #4 `AddSystemProcess` 注册失败 | → **M2-A：samgr 第三补丁**（首选） |
| `InitSystemAbilityProfiles no right profile` / `ParseSaProfiles failed` | #2 profile 解析 | → M2-B：查解析链（trust json / schema） |
| `CheckSystemAbilityManagerReady failed` | #3（10 s 量级，442 已基本排除） | → 复核 binder |
| `JoinWorkThread stop, will exit` | #5 IPC 框架停止 | → 查 binder 驱动稳定性 |
| `sa services path config error` / `saId is invalid` | main 早期参数 | → 查 init 传参 |

同时记录：samgr 侧 `AddSystemProcess` 相关日志、composer_host 行为、bootanimation 行为。

---

## ③ M2 —— foundation 存活修复（1–3 天，依赖 M1）

### 分支预案

**M2-A（首选）：samgr 第三补丁。** 若死因是 `AddSystemProcess` 的身份/权限校验，走已验证两次的补丁模式（441：`0xa84c8` token 类型 nop、`0xa752c` ServiceChecker 恒放行——都在 `~/oh-l2/analysis/samgr`，`samgr.patched` 差异字节已复核）。步骤：
1. 用 hilog/反汇编定位 `AddSystemProcess` 处理函数里的校验分支（`~/oh-l2/analysis/samgr.dis` 7.7 MB 已有）；
2. 按"复用原厂路径"原则打第三补丁（nop / 恒返回 ERR_OK）；
3. 重打 samgr.patched → ohram19 → 复跑 → 判据：`foundation` 寿命显著延长或 `bootevent.appfwk.ready` 置位。

**M2-B（若校验源头是 access token）：access_tokenid 驱动（正式解）。** 接口已反出（`analysis/init.dis` 0x5df2c）：`/dev/access_token_id`，ioctl `0x40084102`（`_IOW('A', 2, u64)`），open 失败返回 -2。给 4.19 内核写最小驱动（1–2 天），initramfs 里替换现有 `mknod c 1 3` 的占位节点。

**M2-C（若是 binder SID 空）：** binder 传 SID 改造（441 §6.2 提示 `GetCallingSid()` 返回空）——工作量最大（内核 binder 改造），仅在 A/B 都不成立时启动。

### 风险

- hilog 字符串可能指向内核层（binder 返回 EINVAL 而非 samgr 拒绝）→ 工作量跳升至 M2-C；
- 补丁可能引出新一批连锁 exit（foundation 存活后 appspawn/BMS 的依赖才真正开始被使用）——按轮迭代，每轮 hilog 取证。

---

## ④ M3 —— 显示链与开机画面（1–2 天，可与 M1/M2 并行）

三个待办，全部零风险只读或模拟器实验：

| # | 待办 | 做法 | 验收 |
|---|---|---|---|
| M3-a | composer_host exit 255 根因 | 读 `~/oh-l2/cfgs/graphic.cfg` 全文 + `~/oh-emu/run-oh.sh`、`README.md`、`disp/`、`bridge/`（此前可能已有 OH 显示方案）+ vendor 显示 HDI 线索 | 说清 255 是 HDI 缺库、模型缺显示硬件、还是依赖未就绪 |
| M3-b | 模型扫描输出 | 确认 s5m2 模型在 `--kernel`/`--full` 模式下是否把 guest 显示帧送到宿主窗口（读模型源码显示/合成器部分，对照 `--camera-ui` 的实现） | OH 模式下屏幕有像素 / 明确不可用 |
| M3-c | bootanimation 依赖面 | 读 `~/oh-l2/cfgs/bootanimation.cfg`；web 核对 OH bootanimation 实现（预期：仅依赖 RenderService 的 RSurfaceNode，不依赖 WMS/foundation ◇ 待证）；确认资源文件路径（/system 下动画包） | 说清 foundation 未通时能否先出开机画面 |

**结论矩阵：**
- 若 M3-a/b/c 全通 → 开机画面在 foundation 修复前就能先出来（demo 第一里程碑提前达成）；
- 若 composer 在模型上不可用 → 开机画面降级方案：静态 splash（U-Boot/内核 logo 或 bootanimation 失败后的单帧）——**诚实标注为降级验收**；
- 若 bootanimation 依赖 WMS → 它只能排在 M2 之后。

---

## ⑤ M4 —— 极简服务集与提速（半天–1 天，可并行）

1. **分类调查**：读 `~/oh-l2/cfgs/_list.txt`（137 个）+ 代表性 cfg，按四级分类：
   - A = init 自身/系统根基（console、ueventd、param_watcher、musl_init、hilogd、watchdog…）必留；
   - B = 图形+动画链（graphic.cfg 的 render_service/composer_host/allocator_host、bootanimation）必留；
   - C = 启动器链（foundation、appspawn、及 foundation.json 的依赖——SA 401 depend 3503，查 3503 是谁）必留；
   - D = 其余 ~110 个 → demo 砍单（storage_daemon 等 C 依赖除外）。
2. **保守原则**：分两档落地——`demo-min`（先只砍明显无依赖的）→ `demo-tiny`（再砍第二层）；每砍一轮跑一次，观察重启风暴。
3. **提速手段**：cmdline 加 `audit=0`（压 audit 洪水，441 §6.3；注意确认 hiview 是否依赖 audit 事件）、`loglevel=4`；demo 稳定后移除 init.sh 的 PSD 快照块（每轮省 240 s 双份 ps）。
4. **预期**：服务数 137 → ~30，启动到 renderservice.ready 有望从 ~500 s 降到 ~180 s 内（◇，待实测）。

---

## ⑥ M5 —— launcher 桌面（0.5–1 天，依赖 M2/M3）

- M2 打通后 foundation 应注册成功 → `appfwk.ready` 置位 → init 拉 launcher（`bootevent.launcher.ready`）；
- 新暴露问题的预期来源：appspawn（用户态孵化器）、BMS 首次真正工作、WMS 对 composer 的依赖；
- 方法不变：每轮 hilog 取证 → 定位 → 补丁/驱动 → 复跑。
- **备选 F 路线（仅当 M2 工作量爆炸时启用）**：换 OH 小型系统镜像（无 foundation/appspawn 重依赖，launcher lite 自带图形）——需要新的系统镜像构建线，量级数周，不进本计划主路径。

---

## ⑦ M6 —— 真机 SD 会话级 demo（1–2 人周，依赖 D1 达成）

路线已在 `reports/443` §⑦ 定稿，摘要：
1. `work\sdcardrun\uboot_sd_min2.bin`（264 B 补丁，QEMU 三场景全通、无卡自动回退 NAND）改造成 **DRAM 投桩版**：EL3 stub 写 DRAM 里 U-Boot 镜像（`0x4_00180000`）的 env/FDT 偏移，NAND 一字节不写；
2. 真机只读确认 SD 时钟门（`0x9B` 读 `0xD150000/0xD1500A0`，338 已降级为保险项）；
3. 真机第一次 SD 读验证（KERNEL.BIN/DTB.BI 测试卡）；
4. 会话级 SD 启动 OH：每次冷启动重注入；持久化（policy=1 盲刷 309 KB 子范围）为后续决策，不进零砖险范围。

---

## ⑧ 里程碑总表

| 里程碑 | 内容 | 前置 | 工作量 | 验收信号 | 状态 |
|---|---|---|---|---|---|
| M1 | ohram18 hilog 取证 | — | 半天 | 死因字符串到手 | ⏳ 待执行 |
| M2 | foundation 存活 | M1 | 1–3 天 | foundation 寿命 >60 s 或不退 | ⏸ 等 M1 |
| M3 | 显示链判决 | — | 1–2 天 | OH 模式出像素 / 降级方案明确 | ⏳ 待执行（可并行） |
| M4 | 极简服务集 | — | 0.5–1 天 | 无重启风暴、启动提速 | ⏳ 待执行（可并行） |
| M5 | launcher 桌面 | M2+M3 | 0.5–1 天 | `bootevent.launcher.ready` + 屏幕桌面 | ⏸ |
| M6 | 真机 SD demo | D1 | 1–2 周 | 真机 SD 启动到桌面（会话级） | ⏸ |

**合计到 D1：约 3–7 个工作日（M2 分支风险可能拉长）。**

---

## ⑨ 风险清单

| # | 风险 | 概率 | 缓解 |
|---|---|---|---|
| 1 | M1 死因指向内核 binder 层（M2-C） | 中 | 预算按 3–7 天弹性；备选 F（小型系统）兜底 |
| 2 | composer 在模型上不可用 | 中 | M3 提前判决；降级静态 splash |
| 3 | 极简裁剪砍断依赖链 | 低 | 分两档 + 每轮复跑观察 |
| 4 | audit=0 影响 hiview 事件 | 低 | 先 `audit_backlog_limit` 调大做温和版 |
| 5 | foundation 存活后暴露新一层依赖问题 | 高 | 方法已固化：每轮 hilog → 定位 → 补丁 → 复跑 |
| 6 | 服务器实验排队/环境漂移 | 低 | 脚本模板已固化（ohsd.sh 系）；先 pkill 清场 |

---

## ⑩ 执行环境备忘（踩过的坑）

- 连接：`scripts/ssh_run.py`，凭据走 `OH_SSH_*` 环境变量，**不落盘**；含 `$` 的远程命令必须用 `-f <本地命令文件>` 方式传（PowerShell 嵌套引号会截断命令）；
- `ssh_run.py` 单次 120 s 超时：长任务（启动实验 ≥10 min）必须服务器后台化（`nohup ... &`）+ 每分钟轮询输出文件；
- 起机脚本模板：`~/oh-l2/scripts/ohsd.sh`（最新轮），改 `S5M2_LOG`/`--initrd`/`S5M2_TIMEOUT` 即可；
- 每轮跑完把日志归档到 `~/oh-l2/logs/oh-<tag>.log`；
- 判读日志的固定关键词：`Memory:`、`failed to set secon`、`ServiceExec`、`PERMISSION DENIED`、`bootevent.*.ready`、`exit with code : <n>`。

---

## 附：引用

- `reports/442`：sa_main 家族集体 exit 0 的证据链与两个候选出口
- `reports/441`：SELinux 打通、samgr 双补丁模式、access token 现状
- `reports/443`：SD 启动路线（295 §④ min2 补丁 / 338 §1.1 policy=1 通道 / 331 warm boot 真机证据）
- 服务器：`~/oh-l2/logs/oh-sel|sd|sg|sc.log`、`~/oh-l2/cfgs/`（137 cfg）、`~/oh-l2/analysis/samgr.dis`（7.7 MB）
- 本地：`research/rtos-replace-1..4`（四路调查，443 的证据底座）

*PLAN v1 · 2026-12-07。M1 完成后回填 442 判决结果并升 v2。*
