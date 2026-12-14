# 442 — sa_main 家族集体 exit 0：根因收敛、hilog 取证缺口与难点评估

> 对象：DC-S5M2X 模拟器 + OH 6.1 r8（e1p 4.19 内核 + SELinux + samgr 双补丁 + ohram17）
> 日期：2026-12-07
> 前置：`441`（SELinux 打通、ServiceExec 431 次出现，但 foundation 仍 exit 0）
> 证据：服务器 `~/oh-l2/logs/oh-sd.log`（最新一轮）逐行窗口分析 + OpenHarmony 上游 safwk 源码对照
> 口径：◆ = 日志逐行 / 源码 / 反汇编证实；◇ = 高置信推断；○ = 未闭环
> 合规：无密钥、无序列号、无公网 IP、无口令、无 S9 内容。

---

## ⓪ 一句话结论

**exit 0 不是 foundation 一个进程的事，是整个 sa_main 家族的系统性死法**：所有 `sa_main + profile.json` 宿主服务都在 exec 后 ~7–40 秒内干净退出。它的"静默"是**日志管道假象**——错误全走 `HILOGE` 进 hilogd 内存缓冲（串口看不见），只有 `KHILOGI` 的 "Set process name" 直写内核日志才可见。死点已被源码 + avc 证据收敛到 `LocalAbilityManager` 流程里 **OpenSo(2)（SA 库加载）之前的两个出口**，首选假设是 **`AddSystemProcess()`（向 samgr 注册进程）失败**——与 access token 链断裂高度吻合。

---

## ① 现象重定性：不是 foundation，是 sa_main 家族

### 1.1 集体死亡（◆ oh-sd.log）

`412.283–412.445s`，**11 个进程按 pid 升序在 162 ms 内依次被 init 收尸，全部 `exit with code : 0`**：

```
powermgr(1119) useriam(1126) telecom(1131) security_guard(1139)
av_codec_service(1151) media_service(1157) multimodalinput(1166)
netmanager(1169) resource_schedule_service(1178) foundation(1179) accountmgr(1183)
```

这 11 个的 comm 全部是 `sa_main`（avc 行逐个可见 `comm="sa_main"`，secon 上下文各不相同）。OH 标准系统里几乎所有服务都是 `sa_main + profile.json` 宿主 ⇒ **共同死因在 sa_main 的共享代码路径，不在 foundation 特有逻辑**。

### 1.2 生命周期（◆ 逐轮时间戳）

| foundation 轮次 | pid | exec → exit | 寿命 | name-set → exit |
|---|---|---|---:|---:|
| 第 1 轮 | 874 | 319.9 → 348.75 | 28.9 s | 5.9 s |
| 第 2 轮 | 1037 | 351.05 → 392.72 | 41.7 s | 6.1 s |
| 第 3 轮 | 1179 | 402.44 → 412.42 | 10.0 s | 2.7 s |

寿命不固定、逐轮缩短 ⇒ **不是对齐某 10s 定时器的统一超时**；412.3s 的"同时死亡"是同批启动（402–403s 一批 exec）+ 各自失败时点凑巧重合，不是某个共同事件（见 ④）。

---

## ② "静默退出"是日志管道假象（hilog 取证盲区）◆

对照上游 [safwk/src/main.cpp](https://github.com/openharmony/systemabilitymgr_safwk/blob/master/services/safwk/src/main.cpp)：

- sa_main `main()` 进入即打印 `HILOGI("enter SAFWK main, ...")`、失败全走 `HILOGE` —— **HILOG 系列只进 hilogd 用户态内存缓冲**，不落串口；
- 唯一在串口可见的 `KHILOGI(TAG, "Set process name to %s", ...)` 是 **KLOG 变体（直写内核日志）** ——这正是我们只看得见这一行的原因；
- 串口里的 `SAMGR:` / `StorageDaemon: [main:126]` 是 printf/KLOG 路径，不代表 hilog 可见。

⇒ **441 之前"431 次 ServiceExec 却没有一行错误"的谜团解开：错误一直在打，全被 hilogd 吞了。** hilogd 缓冲默认几百 KB、正好装得下启动期错误——一次 `hilog -x` dump 就能拿到 foundation 的真实死因字符串。

---

## ③ 退出路径被源码钉死到两个候选（◆ 源码 + avc）

### 3.1 main() 的结构（上游 main.cpp，251 行）

```
main(argc, argv)
  → [argc 校验失败 → return -1（非 0，排除）]
  → DoStartSAProcess(argc, argv, saId)
       → SetProcName(...)            ← 串口可见 "Set process name to X"
       → LocalAbilityManager::DoStartSAProcess(profilePath, saId)
  → return 0                          ← ★ 上层函数一返回，进程就以 0 退出
```

### 3.2 `LocalAbilityManager::DoStartSAProcess` 的 5 个出口（上游 local_ability_manager.cpp）

| # | 出口 | HILOGE 字符串（hilog 里） | 时序特征 | 是否符合观测 |
|---|---|---|---|---|
| 1 | `CheckAndGetProfilePath` 失败 | "DoStartSAProcess invalid path" | name-set 后 ~0ms | ✗（gap 2.7–6.1s 太长） |
| 2 | `InitSystemAbilityProfiles` 失败 | "InitSystemAbilityProfiles no right profile" | 秒级 | **可能** |
| 3 | `CheckSystemAbilityManagerReady` 失败 | "CheckSystemAbilityManagerReady failed" | **≥10 s**（50×200ms 重试 + XCollie 10s） | ✗（gap 2.7–6.1s） |
| 4 | `Run()` 失败 = **`AddLocalAbilityManager()` 失败 = `AddSystemProcess()` 非 ERR_OK** | "failed to add local abilitymanager" | 秒级 | **首选** |
| 5 | `JoinWorkThread` 停止 | "JoinWorkThread stop, will exit" | 仅 IPC 框架停止时 | ✗（未见框架停） |

正常路径最后落到 `IPCSkeleton::JoinWorkThread()` **永久阻塞**——进程不该退出。

### 3.3 avc 铁证：死点在 OpenSo(2) 之前（◆）

foundation pid 1179 全程**只有一条 avc**（`ld-musl-namespace-aarch64.ini` 的 getattr，403.396s）。对照同批的 av_codec_service（pid 1151）：有 `libfaultloggerd.z.so`/`libfwmark_client.z.so` 等多条 `map/read/execute` 拒绝（unlabeled 文件必报）。⇒ **foundation 从未 dlopen 任何 SA 库**（libbms/libwms 若被加载必有 unlabeled avc）——死在 `FindAndStartPhaseTasks` → `OpenSo(2)` 之前，即出口 2 或出口 4。

### 3.4 为什么首选出口 4（◇）

- 出口 2 要求 `ParseSaProfiles(foundation.json)` 失败——该 JSON 已人工验证合法、16 个 SA 字段齐全，可能性低；
- 出口 4 的 `AddSystemProcess(procName_, ...)` 是**向 samgr 注册进程**：它的校验依赖进程身份/token——而**每个服务的 access token 链都是断的**（`failed to set access token -1` 无一幸免，init 用 `c 1 3`=/dev/null 顶着 ioctl）；
- 441 §6.2 已提示 samgr 的 `AddSystemAbilityInner`（SA 注册）补丁后畅通，但 **`AddSystemProcess`（进程注册）是另一条未补、未验证的路径**；
- 终审手段：hilog dump 里两条字符串二选一（"no right profile" vs "failed to add local abilitymanager"）。

---

## ④ 已排除项与旁证（◆）

| 项 | 证据 | 结论 |
|---|---|---|
| samgr 死亡/重启 | samgr pid 250 全程存活，`CanRequest` 在 412.178 / 413.501 连续应答；`SAMGR: main called` 仅一次 | ✗ 排除 |
| binder 全坏 | StorageDaemon @118.8s `AddSystemAbility: ret: 0`（oh-sc/oh-sd） | 早期 IPC/注册通，✗ 排除"全坏" |
| 权限拒绝还在拦 | oh-sd `PERMISSION DENIED`=0、`selinux permission denied`=0（双补丁生效） | ✗ 排除 |
| 240s critical 放弃 | 死亡时点与 240 无对齐；每次都是"启动失败 4 次后暂停"的表象 | 现象非原因 |

旁证（顺带发现）：samgr 自己 **132.1s 打出 `set samgr ready ret : failed`**（它也带伤）；init 的 SIGCHLD **uid 报告错乱**（11 个不同服务全部报 `uid:1088`=useriam 的 uid）。

---

## ⑤ 文档勘误（logs/README 两处小出入，◆ 以脚本+日志为准）

1. **"914 次 PERMISSION DENIED" 的出处**：该计数实际在 `oh-ps.log`（ohram14，samgr 未打补丁）；`logs/README` 把它记在 oh-sc 名下。
2. **补丁轮次顺序**：按 initramfs 版本号与日志内容，真实时序是 **ohram15（oh-sg）= 仅 token 类型补丁**（`selinux permission denied! callSid:` 仍在）→ **ohram16（oh-sc）= +ServiceChecker 恒放行**（两种拒绝全消）。`logs/README` 的两行标注互换了。
3. `oh-big2.log` 是 **SELinux 之前**那轮"1561M 跑 OH"的实验（ohbig2.sh 无 `selinux=1`），对应 440 §6.1，不是 441 系列。

---

## ⑥ 难点评估（按"卡住我们"的程度排序）

| # | 难点 | 性质 | 解法 |
|---|---|---|---|
| ① | **观测盲区**：只见内核 console，OH 用户态错误全在 hilogd | 取证设施缺失 | **ohram18：PSD 块加 `/system/bin/hilog -x > /dev/console`（+ hilog persist 落 /data）** |
| ② | 试错成本高：每轮 ≈10 min 模拟器 + 单核 CPU（InitProfile 19 s）+ audit 洪水 | 实验效率 | 观测设施一次建好再进假设-验证循环 |
| ③ | 平台非标组合：缺 access_token_id / cgroup / binder SID / xattr，OH 对这些有硬依赖 | 根因池 | 逐个补内核件（access_tokenid 驱动接口已反出：ioctl 0x40084102） |
| ④ | samgr 自身带伤（`set samgr ready ret : failed`） | 未知 | 与 ① 一并取证 |
| ⑤ | 修复工作量排序：hilog 取证（半天）→ access_tokenid 驱动（1–2 天）→ binder SID（大工程）→ cgroup/bpf → audit | — | 按序 |

---

## ⑦ 下一步（唯一正路）

**ohram18 取证轮**（半天，零真机风险）：
1. init.sh 的 PSD 快照块加 `$T /system/bin/hilog -x > /dev/console`（240s/480s 各一次）；
2. 可选：开 hilog persist，把日志落到 /data（SD p3，停机后服务器侧可读）；
3. 判据：hilog 里若出现 **"failed to add local abilitymanager"** → 出口 4 坐实 → 直奔 access_tokenid 驱动（README 下一步 #2）；若出现 **"InitSystemAbilityProfiles no right profile"** → 查 profile 解析链。

---

## ⑧ 结论表

| 结论 | 等级 |
|---|---|
| exit 0 是 sa_main 家族系统性死法（11 进程同批死亡，comm 全 sa_main） | ◆ |
| "静默"= hilog 盲区：错误走 HILOGE→hilogd，仅 KHILOGI 可见 | ◆ 源码+串口行为 |
| 死点在 OpenSo(2) 之前（foundation 从未 dlopen SA 库，avc 证明） | ◆ |
| 时序排除 samgr-ready 超时出口（≥10s）与 invalid-path 出口（≈0ms） | ◆ |
| 首选假设：`AddSystemProcess` 注册失败（出口 4）；次选 profile 解析（出口 2） | ◇ 待 hilog 终审 |
| samgr 全程存活、binder 早期可用、权限补丁生效 | ◆ |
| hilog dump 一次启动即可终审 | ◇ |

---

## 附：引用

- 服务器 `~/oh-l2/logs/oh-sd.log`（行 4701/6211–6430/11307/11868 窗口）、`oh-sel/sc/sg/ps/big2.log` 指标复核
- 上游源码：[safwk main.cpp](https://github.com/openharmony/systemabilitymgr_safwk/blob/master/services/safwk/src/main.cpp)、[local_ability_manager.cpp](https://github.com/openharmony/systemabilitymgr_safwk/blob/master/services/safwk/src/local_ability_manager.cpp)（DoStartSAProcess/Run/AddLocalAbilityManager/InitializeRunOnCreateSaProfiles）
- 本目录：`441-SELinux打通-setcon归零与ServiceExec出现.md`（前置）、`patch/PATCH.md`
- 服务器侧：`~/oh-l2/analysis/samgr(.patched)`（0xA752C / 0xA84C8 差异字节已复核）、`cfgs/foundation.cfg`、`analysis/foundation.json`

*442 完。合规：无密钥、无序列号、无公网 IP、无口令、无 S9 内容。*
