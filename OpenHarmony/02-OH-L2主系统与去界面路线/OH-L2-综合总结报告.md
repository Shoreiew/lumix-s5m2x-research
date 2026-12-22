# OH-L2 项目综合总结报告

> 生成：2026-12-07　｜　项目状态：**暂停，卡在 M1（hilog 取证）**
> 资料来源：本地 `<workdir>\OH-L2\` 全部文档（README、reports/439–443、demo/PLAN.md、patch/PATCH.md、research/rtos-replace-1..4、server/MANIFEST.md），以及服务器 `~/oh-l2/`（83 MB，SSH 只读核验）。
> 口径：◆ = 实测/反汇编/日志证实；◇ = 高置信推断；○ = 未闭环。
> 合规：本报告不含密钥、口令、序列号、公网 IP、S9 内容；SSH 凭据按项目约定走环境变量，不落盘。

---

## 〇、一页纸看懂（给赶时间的人）

**这个项目在干什么**：把松下 DC-S5M2X 相机（Milbeaut M20V / SC2006B，8 GiB 内存，4 核 A53）从"相机系统里塞了个 Linux"倒过来改成 **"OpenHarmony 当主系统"**，相机功能先放一边（这叫 L2 路线）。最终目标是在模拟器上做出能开机、能进桌面的 OH demo。

**目前走到哪了**：

| 关卡 | 结果 |
|---|---|
| ① 内存不够 | ✅ **已破**：Linux 从 160 MiB 提到 **1561 MiB（9.8 倍）**，稳定跑 5 分钟无异常 |
| ② 服务集体 exit 21 | ✅ **已破**：根因是内核没开 SELinux，打开后 `setcon` 失败归零、`ServiceExec` 从 0 变 431 次、samgr 真正跑起来 |
| ③ launcher 起不来 | ❌ **当前卡点**：所有 `sa_main` 宿主服务在 exec 后几秒到几十秒**干净退出（exit 0）**，不是崩溃，是自己返回，错误被 hilog 吞了看不到 |
| ④ 取证 | ⏳ **下一步**：做一次 `ohram18`，把 hilog 缓冲倒到串口，拿到真实死因字符串 |

**最要紧的一句话**：**内存和 SELinux 两座山已经翻过去了，现在挡在桌面前的只剩一层"看不见的错误日志"。** 不改代码、不碰真机，先花半天做一次 hilog 取证（M1），死因字符串拿到手，后面才有得谈。

---

## 一、背景：原来的系统长什么样，为什么要"倒过来"

原厂启动链是 **RTOS 为主、Linux 为客**（◆）：

```
loader1 → rtos.bin(T-Kernel, 三核 S-EL1) → compress_pr(应用)
        → CPU_ON(3) 把第 4 核交给 U-Boot → Linux（只有 160 MiB 内存）
```

相机本来是主角，Linux 只是给屏幕 UI/存储打杂的配角，所以只分到可怜的 160 MiB。本项目要反过来：让 OH 吃下大部分内存，把相机应用降级成一个"薄启动器"，成像管线留到以后的 L3 再重建。

早期判断（H1 线）认为 Linux 天花板是 248 MiB——因为非安全 2 GiB 似乎排满了，安全半区又搬不动。L2 的突破证明这个天花板是**误判**（见下）。

---

## 二、三座已翻过的山

### 2.1 内存：那 1274 MiB 是"相机应用租的仓库"，不是 RTOS 的命根子（reports/439、440）

以前账本上把 1274.61 MiB 的 SMU 池记成"RTOS 占用"，实际它来自 **compress_pr（应用）** 的分配器（`smuc.c` / `sfw_memory_smu_impl.c` / `smu_handler.c` 都在应用里，7471 MB 池容量常量在 `VA 0x11D34BF6C`）。（◆）

于是做了个很"粗暴但有效"的实验：把 `SMU_AllocMemory` 函数入口改成 `mov x0,#-255; ret`（沿用函数自己的错误码，让调用方走原厂错误处理路径）。结果：

- 应用**没崩**，照样发 PSCI `CPU_ON(3)` 把 U-Boot/Linux 拉起来；
- 池子腾出来了，Linux 拿到 1561 MiB；
- 对照组（大 DTB 但不打补丁）出现 `Bad page map` + `Oops`；打补丁后 5 分钟浸泡 0 panic。（◆）

DTB 分四段拼出 1561 MiB：原厂窗口 160 + 洞 A 32 + 洞 E 56 + SMU 池主体 1313（**跳过池头 15 MiB**——应用即使分配全失败仍会往池头写 13 MB 自己的账本结构）。补丁产物 `06_compress_pr_noalloc.bin`（16 MiB，sha256 `32049b4b…c02b2ff`），用 LZ4HC level 12 重压可与原厂逐字节对齐。

**顺带证伪的一条路**：安全半区（0x4_8–0x4_F，2 GiB）全量 dump 只有 **5 个非零字节**，登记在册的缓冲约 382 MiB。但"没写"是因为没触发真实帧流，**不是不需要**；更要命的是墙是 TrustZone 地址属性，不是使用率——TZASC 入口在所有镜像里 0 命中，loader1/bootmon 写坏不可恢复 ⇒ **安全半区永远给不了 Linux**。所谓"安全世界"其实就是跑在 S-EL1 的那三个 RTOS 核，没有独立 TEE（全镜像 TEE/DRM 字符串 0 命中），墙的目的是保护媒体数据缓冲，不是把 RTOS 关保险箱。（◆）

### 2.2 SELinux：服务 exit 21 是"进门先换工牌，门口没设工牌系统"（reports/441）

服务集体 `exit 21` 盯了很久，根因一句话：**子进程在 `ServiceExec` 之前调 `setcon()`，内核没编 SELinux ⇒ 回 EINVAL(22) ⇒ 子进程直接 `_exit(21)`**。`ServiceExec` 是在 `setcon` 之后才打印的，所以它以前一次都没出现过——这就是"从不打印 ServiceExec"的谜底。（◆）

给 4.19 内核打开 SELinux 并加载 OH 自带的 `policy.31`（版本 31 正好等于 4.19 的 `POLICYDB_VERSION_MAX`，先验证兼容才动手）后：

| 指标 | 前 | 后 |
|---|---:|---:|
| `failed to set secon` | 满屏 | **0** |
| `ServiceExec` | **0** | **431** |
| exit 21 | 大量 | **0** |
| samgr | 起不来 | `SAMGR: main called`、`CanRequest` 正常 |
| `bootevent.samgr.ready` | ❌ | ✅ |
| `bootevent.renderservice.ready` | ❌ | ✅ |

打开后还有两处补丁（都在 `analysis/samgr`）：`0xa84c8` 把 token 类型检查的 `b.ne` 改成 nop；`0xa752c` 把 `ServiceChecker` 包装改成 `mov w0,#1; ret` 恒放行。**这是实验手段不是正式方案**，正式解应该补内核的 token/SID 通路。

### 2.3 内存线到此收口：1561 MiB 下 OH 表现一字不差

把 Linux 从 160 MiB 抬到 1561 MiB 后（`oh-big2.log`，无 SELinux），服务的退出码、退出时机、伴随错误**一个字都没变**：还是 `failed to set access token (-1)`、`failed to set secon ... EINVAL`、foundation exit 21。（◆）

⇒ **内存不是 OH 起不来的原因**，共同失败点在 init 派生子进程的那条路径上（access token + SELinux 适配）。内存这条线可以结案。

---

## 三、当前卡点：sa_main 家族集体 exit 0（reports/442）

### 3.1 不是 foundation 一个进程的病

最新一轮 `oh-sd.log`（ohram17 + /data 骨架预建）里，`412.283–412.448s` 一共 **12 个进程**（不是 442 报告里写的 11 个，我复核时多看到一个 `softbus_server`）在 165 ms 内被 init 依次收尸，全部 `exit with code : 0`（◆ 本次实测）：

```
powermgr / useriam / telecom / security_guard / av_codec_service / media_service
multimodalinput / netmanager / resource_schedule_service / foundation / accountmgr
softbus_server
```

这些进程的 comm 全是 `sa_main`。OH 标准系统里几乎所有服务都是 `sa_main + profile.json` 宿主 ⇒ **共同死因在 sa_main 的共享代码路径，不在 foundation 特有逻辑**。foundation 三轮寿命 28.9s → 41.7s → 10.0s，不固定，所以不是某个 10 秒定时器的统一超时。

### 3.2 "静默退出"是日志管道假象

对照上游 safwk 源码：sa_main 的错误全走 `HILOGE`，只进 hilogd 用户态内存缓冲，**不落串口**；串口里唯一可见的 `Set process name to X` 是 `KHILOGI`（直写内核日志的 KLOG 变体）。（◆）

⇒ 之前"431 次 ServiceExec 却没有一行错误"的谜团解开了：**错误一直在打，全被 hilogd 吞了**。一次 `hilog -x` dump 就能拿到真实死因。

### 3.3 死点已收敛到两个候选

从 `LocalAbilityManager::DoStartSAProcess` 的 5 个出口，按时序（name-set 到 exit 只有 2.7–6.1 秒）排除掉"invalid path"（≈0ms）和"CheckSystemAbilityManagerReady failed"（≥10s）。avc 铁证：foundation 全程只有 1 条 avc（一个 ini 文件的 getattr），对照同批服务有多条库文件 map/read/execute 拒绝 ⇒ **foundation 从未 dlopen 任何 SA 库**，死在 `OpenSo(2)` 之前。（◆）

剩下两个候选：

| 候选 | hilog 里会出现的字符串 | 概率 |
|---|---|---|
| **#4 `AddSystemProcess()` 注册进程失败**（首选） | `failed to add local abilitymanager` | ◇ 高——每个服务的 access token 链都是断的（用 `c 1 3`=/dev/null 顶着 ioctl），而进程注册正依赖身份/token |
| #2 profile 解析失败 | `InitSystemAbilityProfiles no right profile` | ◇ 低——`foundation.json` 已人工验证合法、16 个 SA 字段齐全 |

已排除：samgr 全程存活且 `CanRequest` 连续应答；早期 binder 注册可用（StorageDaemon `AddSystemAbility: ret: 0`）；权限双补丁生效（`PERMISSION DENIED` 与 `selinux permission denied` 均为 0）。（◆）

### 3.4 本次核验发现的文档出入（建议顺手修）

服务器实测与 `logs/README.md` / `server/MANIFEST.md` 的标注对不上——442 §⑤ 其实已经指出过，但两份清单还没改：

| 日志 | README/MANIFEST 写的 | 服务器实测（`grep -c`） |
|---|---|---|
| `oh-ps.log` | "进程快照尝试" | **PERMISSION DENIED = 914**（914 的出处在这，不在 oh-sc） |
| `oh-sg.log` | "+ ServiceChecker 补丁，selinux denial → 0" | **selinux permission denied = 1014**（说明这轮只有 token 类型补丁） |
| `oh-sc.log` | "PERMISSION DENIED 914 → 0" | 两项拒绝都是 0（说明这才是 +ServiceChecker 那轮） |

真实补丁顺序应为：**ohram15(oh-sg) = 仅 token 类型补丁 → ohram16(oh-sc) = +ServiceChecker 恒放行**。另外 `oh-big2.log` 是 SELinux 之前那轮（`Memory: 1526960K/1598464K`），不是 441 系列。

---

## 四、资料资产：本地有什么、服务器有什么

### 4.1 本地 `<workdir>\OH-L2\`（轻量，报告 + 补丁副本 + 脚本）

| 目录 | 内容 |
|---|---|
| `README.md` | 总入口：三条核心结论、复现配方、当前阻塞与下一步 |
| `reports/439–443` | 5 份主报告（安全世界实测、内存突破、SELinux 打通、sa_main 死因收敛、RTOS 替换/存储启动架构） |
| `demo/PLAN.md` | demo 实施计划：M1–M6 六个里程碑、D1/D2 两级验收标准 |
| `patch/` | `06_compress_pr_noalloc.bin` + `PATCH.md`（补丁字节、重打包、回退方法） |
| `research/` | RTOS 替换四路调查报告（引导链/模拟器模型/CPU_ON 逆向/生态） |
| `scripts/` | 本地分析脚本 + 服务器 SSH 执行器（凭据走 `OH_SSH_*` 环境变量） |
| `server/` | 服务器镜像说明 `MANIFEST.md` + `sync.ps1`（不写死主机/账号） |

⚠️ **编号歧义**：本目录的 439/440/441 与 `<workdir>\analysis\` 下同号报告**毫无关系**（那边是另一位同事/另一条线）。引用一律带路径 `OH-L2\reports\440-…`，别只写编号。

### 4.2 服务器 `~/oh-l2/`（83 MB，完整实验环境，本次已逐项核验）

| 子目录 | 大小 | 内容 |
|---|---:|---|
| `analysis/` | 14 MB | `samgr`/`samgr.patched`、`init`、`sa_main`、`libselinuxadp.z.so`、`policy.31`、`foundation.json`，以及 `samgr.dis`(7.7 MB)、`init.dis`(2.9 MB) |
| `initramfs/` | 35 MB | `ohram10–17.cpio.gz`，**17 = 最新**（samgr 双补丁 + /data 骨架预建） |
| `initramfs-src/` | 12 MB | 源码树：`init.sh`（含 PSD 快照块、samgr 替换、/data 120 目录预建）、`init_early`、`toybox`、musl、各类 .so |
| `patch/` | 17 MB | 补丁版 compress_pr |
| `logs/` | 7.4 MB | 6 份串口日志：`oh-sel / oh-sg / oh-sc / oh-sd / oh-ps / oh-big2` |
| `cfgs/` | 656 KB | 从 system.img 抽出的 137 个 `*.cfg`（含 `foundation.cfg`、`graphic.cfg`、`bootanimation.cfg`） |
| `dtb/` | 88 KB | `factory_big_1561.dtb`（OH 用）、`camera_big_1561.dtb`、`camera_big_1575.dtb` |
| `data/` | 8 KB | `datadirs.txt`（120 个 /data 父目录，由 cfg 推导） |
| `kernel/` | 120 KB | `selinux.config-delta`、`config.before-selinux` |
| `scripts/` | 68 KB | 16 个启动/实验脚本（`ohsd.sh` 最新、`hi.sh`/`hi2.sh` 高 4 GiB dump 等） |

**不在镜像里但必须知道的**：带 SELinux 的内核在 `~/e1p/src/arch/arm64/boot/Image`（14,475,272 B）；SD 卡 `~/oh-emu/sd/sd3.img`（8 GiB，p1 system 2G→/usr、p2 vendor 512M、p3 data）；模拟器在 `~/s5m2-emulator/`（已加 `S5M2_HIDRAM`）。

**本次核验结论**：服务器 `/tmp/` 里只到 `ohram17`，**没有 ohram18 / oh-demo1.log**，说明 M1 确实还没执行，项目状态"暂停"属实。

---

## 五、下一步路线图（demo/PLAN.md）

```
M1 取证 ──→ M2 foundation 存活 ──→ M5 launcher 桌面 ──→ D1 达成
  │              │
  └─→ M3 显示链判决（可并行）   └─→ M4 极简裁剪（可并行）
                                        ↓
                                  M6 真机 SD demo（1–2 人周）
```

| 里程碑 | 内容 | 工作量 | 验收信号 | 状态 |
|---|---|---|---|---|
| **M1** | ohram18 hilog 取证 | 半天 | 死因字符串到手 | ⏳ **唯一硬门槛，待执行** |
| M2 | foundation 存活（A: samgr 第三补丁 / B: access_tokenid 驱动 / C: binder SID） | 1–3 天 | foundation 寿命 >60s 或 `appfwk.ready` 置位 | ⏸ 等 M1 |
| M3 | 显示链判决：composer_host exit 255 根因、模型是否有扫描输出、bootanimation 是否依赖 WMS | 1–2 天 | 出像素 or 降级方案明确 | ⏳ 可并行 |
| M4 | 极简服务集：137 个 cfg 分四级裁剪、加 `audit=0` 提速 | 0.5–1 天 | 无重启风暴、启动提速 | ⏳ 可并行 |
| M5 | launcher 桌面 | 0.5–1 天 | `bootevent.launcher.ready` + 屏幕桌面 | ⏸ |
| M6 | 真机 SD 会话级 demo（DRAM 投桩，零 NAND 写） | 1–2 人周 | 真机 SD 启动到桌面 | ⏸ |

**到 D1 合计约 3–7 个工作日**（M2 若落到 binder SID 分支会拉长）。备选 F：若 M2 工作量爆炸，换 OH 小型系统镜像（量级数周，不进主路径）。

### M1 具体怎么做（照 PLAN.md 执行即可）

1. `cp -r ~/oh-l2/initramfs-src /tmp/ohrd18`；
2. 编辑 `init.sh` 的 PSD 块，在 360/450/540s 三个时点插入 `hilog -x > /dev/console`（`/system/bin` 与 `/usr/system/bin` 两条路径都试，同时落一份到 `/data/demo-hilog.log` 防串口交错丢失）；
3. `cpio -o -H newc | gzip -9 > /tmp/ohram18.cpio.gz`；
4. 复制 `ohsd.sh` 成 `ohdemo1.sh`，改日志名和 `--initrd`；
5. **必须后台跑**：`ssh_run.py` 单次 120s 超时，而一轮要 15–20 分钟 ⇒ `nohup ... &` 后每分钟轮询输出文件；
6. 跑完归档日志，抓 `=== HILOG DUMP ===` 段，重点看 `SAFWK`、`AddSystemProcess`、`failed to add local abilitymanager`、`no right profile` 等关键词，按判据表决定 M2 走哪个分支。

---

## 六、风险与红线

| 风险 | 说明 |
|---|---|
| 🔴 **真机 NAND 是单向门** | 救砖引擎在 compress_pr 里（0x988710 / 0x7D12C0 / 0x73F0AC），能救 program #2–#7，**救不了 loader1 / rtos.bin / compress_pr / program 头**。且 rtos 尾与 U-Boot 头共用 NAND 擦除块 17，写相邻组件断电也会带坏它。**改前必须先做含 OOB/FTL 的完整 raw dump，目前没有——H1-OH §六"不碰真机 NAND"红线继续有效。** |
| 🟢 安全做法 | 现阶段全部在模拟器上做；真机 kernel/DTB 走"DRAM 投桩改 DTB/cmdline"（拔电即恢复），rootfs 走 SD；自写 S-EL1 stub 留到 L3，先模拟器 `--rtos` 验证，再考虑 NAND。 |
| 🟡 观测盲区 | 每轮实验前先建好 hilog 取证通道，否则又是 10 分钟跑完两手空空。 |
| 🟡 连锁 exit | foundation 修好后，appspawn/BMS/WMS 的依赖才真正开始被用，预期会暴露新一层问题——按"每轮 hilog → 定位 → 补丁 → 复跑"迭代。 |
| 🟡 ext4 无 security xattr | 所有文件都是 `unlabeled`，permissive 下不阻断，将来改 enforcing 前必须先解决。 |
| 🟡 audit 洪水 | permissive 下 `audit_lost` 6000+，拖慢启动；可加 `audit=0`（注意先确认 hiview 是否依赖 audit 事件）或调大 backlog。 |

---

## 七、最终结论

1. **方向是对的，而且已经证明可行**：OH 在这台机器上能稳定跑在 1561 MiB 上，samgr 和渲染服务都真实就绪——这在半年前"248 MiB 天花板"的判断下是不可能的。
2. **两个大根因已被钉死并有解**：内存瓶颈 = 相机应用的 SMU 池（noalloc 补丁已解）；服务 exit 21 = 内核缺 SELinux（已解）。这两条不会反复。
3. **当前唯一硬阻塞是 sa_main 家族 exit 0，且"看不见"是人为的取证盲区，不是难题本身**。首选假设是 `AddSystemProcess` 注册失败，与 access token 链断裂吻合；次选是 profile 解析。**这两个假设用一次 hilog dump 就能二选一终审。**
4. **不要跳过 M1 去猜、去打补丁**。PLAN.md 把 M1 定为唯一硬门槛是对的：观测设施一次建好，后面的假设-验证循环才跑得动；否则每轮 10 分钟起步的单核模拟实验会把人耗死。
5. **真机 NAND 红线不能破**。所有后续动作先在模拟器闭环，真机只走 DRAM 投桩 + SD 路线。

> 一句话收尾：**路已经铺到门口了，就差把黑匣子（hilog）倒出来看一眼死因。**

---

## 附：关键文件速查

| 要看什么 | 去哪 |
|---|---|
| 全局总览与复现命令 | `OH-L2\README.md` |
| 内存突破完整方法 | `OH-L2\reports\440-L2突破-Linux拿到1561MiB.md` |
| SELinux 根因与前后对比 | `OH-L2\reports\441-SELinux打通-setcon归零与ServiceExec出现.md` |
| 当前阻塞的证据链 | `OH-L2\reports\442-sa_main家族集体exit0-根因收敛与hilog取证缺口.md` |
| 真机/存储/RTOS 路线 | `OH-L2\reports\443-RTOS替换可行性与存储启动架构评估.md` |
| 下一步执行剧本 | `OH-L2\demo\PLAN.md`（M1 在 §②） |
| 补丁字节与重打包 | `OH-L2\patch\PATCH.md` |
| 服务器资产清单 | `OH-L2\server\MANIFEST.md` |
| 服务器最新实验日志 | `~/oh-l2/logs/oh-sd.log` |
| 服务器最新 initramfs 源码 | `~/oh-l2/initramfs-src/init.sh` |
| 带 SELinux 的内核 | `~/e1p/src/arch/arm64/boot/Image` |

*报告完 · 2026-12-07*
