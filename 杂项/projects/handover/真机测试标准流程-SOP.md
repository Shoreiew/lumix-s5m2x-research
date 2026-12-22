# 真机测试标准流程 SOP（2026-12-10 定稿，每次改动/上机前先看）

> 目的：把反复踩过的流程错误固化成统一动作序列。
> 配套：`HANDOVER/TASK-PREFLIGHT.md`（六道门）、`HANDOVER/PRE-CHANGE-CHECKLIST.md`（改动前 6 步）、
> `work/el3warm/README.md`（写桩 ABI）、`analysis/297-EL3投送与warmboot施工图.md`（投送机制）、
> `work/test-ledger/denylist.json`（证伪方法禁令）。
> **红线不变**：不写 NAND / loader1 / 启动区 / program#0 / compress_pr；cave/hook 只写 DRAM；
> 回滚 = 拔电池/电源周期；任何写入类上机动作前 `lumix_test_gate` 必须 PASS。

---

## 0. 每轮开工顺序（缺一步不许动手）

1. 读本 SOP + `HANDOVER/TASK-PREFLIGHT.md`；
2. 按"症状 / 地址 / 函数名"搜 `analysis/`、`HANDOVER/`、`work/test-ledger/`（denylist + attempts）；
3. 产出/更新《历史结论清单》表（`| 症状/地址 | 历史结论 | 已证伪? | 与本例异同 |`）；
4. 静态分析：给出"输入→函数→输出"路径 + file 偏移，解释"为什么错"；
5. 写可证伪假设 + 观测判据（能区分：**没触发 / 触发没生效 / 生效被清**）；
6. 单变量 + 回滚 + 安全边界 → 提交 `lumix_test_gate`，**PASS 才上机**；
7. 上机后无论成败，`lumix_attempt_log` 记录（signature 去重，重复 = 停止复盘）。

---

## 1. 关键事实（决定了流程顺序，2026-12-10 实测）

| 事实 | 结论 |
|---|---|
| **电源周期会清掉 EL3 SRAM 写桩**（switch `0xFDB5` → `0xFC64`） | 写桩只在"装桩那个 boot"内有效；**不能**"装桩→电源周期→再触发" |
| 写桩触发 = 真实 SD/DMA 写产生的 SMC（**按快门拍照 / 录像落卡**） | 在装桩同一 boot 内触发；服务模式 UI 仍在运行，可直接拍照 |
| 补丁写进 DRAM 后，**电源周期（电池不拔）通常保留** | 应用成功后电源周期进服务模式读洞/验证 |
| 大包（多 desc / 大 NEW / 大 cave 一次写）在关机 SMC 窗口内可能中途 abort | **小包优先**（见 §3） |
| USB 读超时 ≠ 内容不一致 | 必须区分"读失败"与"读回不同"（见 §5） |

---

## 2. 服务模式与 USB 规范

| 现象 | 含义 | 动作 |
|---|---|---|
| 04DA:**2370** | 服务模式控制台 | 可读写（0x48/0x5C/0x9B/0x9C） |
| 04DA:**2380** | Linux 调试控制台（正常启动） | 不是服务模式；重进服务模式 |
| 04DA:**2382** | FFS/PTP 正常模式 gadget | 不是服务模式；重进服务模式 |
| 无 04DA | 相机未连/已关机 | 检查线/重新进服务模式 |

- 进服务模式：**电源关 → 按住 PLAY+AF-ON 开机**（保持到进入）→ 插 USB。
- 退出/重启：电源开关（会清 SRAM；DRAM 补丁通常保留）。
- USB 超时/掉线：等待 3–6 秒重试；连续失败拔插 USB；仍失败重进服务模式。

---

## 3. 写桩与 staging 规范

### 3.1 写桩
- 槽位：`0x0820C300`（switch 低位 `0xFDB5`），每次服务模式会话**重装一次**：
  `python work/ctl/install_resume.py --stub work/el3warm/stub_write_0820c300.bin`
  必须输出 `RESULT: PASS`；若提示 "switch not stock; 需要先断电清 SRAM" → 电源周期后重进服务模式。
- 写桩 ABI 与缓冲（详见 `work/el3warm/README.md`）：
  - MB `0x08404F00`；DESC `0x08404F40`（≤8×16B）；NEW `0x08405000`（**≤0x400**）；EXP `0x08405400`；
  - 描述符 `{u64 dst, u32 len, u32 src_off}`，`len ≤ 0x400`，必须整段落入窗口 0 或 1；
  - **代码补丁必须 `MB_FLAGS=1`**（ic ialluis；`MB_FLAGS=0` 是历史最大坑）；
  - EXP 必须等于 staging 时从 live 逐字节读到的内容，否则整包 abort。

### 3.2 小包规则（2026-12-10 起强制）
- **每轮 1–2 个描述符，NEW 总计 ≤ 512 B**；>512B 的 cave 必须拆成多轮（每轮一个连续块）。
- 每个包单独走一次 `装桩 → stage → ARM → 同 boot 触发 → 立即读 DONE`；确认 `STATUS=0` 后才进下一包。
- 组包顺序：先 cave（执行体），后 hook（入口），最后清洞；**同一轮不混装"新的策略写"与"观测"**。

### 3.3 staging 前后检查
- staging 前：从 live 读 EXP（分块、带重试），写 MB/DESC/NEW/EXP；
- staging 后：**分块回读** NEW/EXP 与 EXPECT 逐字节比对（≤256B/块，带重试）；不一致先查 USB，不要重复 stage；
- ARM：`REQ=0xA5A55A5A`，回读确认。

---

## 4. 触发与验证顺序（本 SOP 的核心修正）

### 4.1 正确顺序（同 boot 内）
```
①服务模式装桩 PASS
②stage 小包 + ARM
③【同一 boot 内】按快门拍一张（或录 10s 落卡）→ 产生 SD/DMA 写 SMC
④【先别关机】立刻读：REQ/DONE/STATUS/SEQ/APPLIED/SKIPPED/NDESC/FLAGS
   - DONE=0x5A5AA5A5 且 STATUS=0 且 APPLIED=期望数 ⇒ 成功
   - DONE=0 ⇒ 没触发（SMC 没到写桩）→ 再拍一张/换触发，不要关机
   - DONE=magic 且 STATUS=0xFFFFFFFF ⇒ 被拒（EXP 不匹配/越窗/len 超限）→ 查 DESC/EXP，重新 stage
⑤成功后再电源周期 → 服务模式 → 读 live/洞验证
```
- **禁止**：ARM 之后先电源周期再触发（写桩已清，必然失败）。
- **禁止**：触发后不读 DONE 就关机（分不清"没触发/被拒/成功"）。

### 4.2 观测点与判据（三态）
| 判据 | 含义 |
|---|---|
| 洞 magic/计数 = 0 且 live hook 已生效 | 触发后未执行（站点未命中/上下文不对） |
| live hook 未变 | 写桩未执行或包被拒 → 看 DONE/STATUS |
| hook 生效、洞计数 >0、但目标字段无变化 | 触发了没生效（再查下游） |
| 生效后字段恢复原值 | 生效被清（谁覆盖/时序） |

---

## 5. 主机侧读写规范（USB）

- 读任意区间用**独立子进程** `read_range.py`（每进程新 Session，规避 0x48 会话 cap/占用）；
- **单次读取 ≤ 512 B**（≤128 个 4B 请求，远低于 cap 190）；更大区间分块；
- 读超时重试 ≥6–8 次（间隔 ≥0.8 s）；**重试后仍失败 = 读失败，不是内容不一致**；
- 写大缓冲（NEW/EXP）用 el3warm `write_bytes`（0x9C 页校验），写后**必须分块回读校验**；
- 任何"verify FAIL"先判断是否读失败（看首块是否一致/单块是否成功），再决定是否重写。

---

## 6. 失败与异常处理

| 情况 | 处理 |
|---|---|
| 写桩未触发（DONE=0） | 同 boot 内再触发一次（拍第二张/录 10s）；仍 0 则检查 SMC 条件（SD 卡在位、写卡完成） |
| 被拒（STATUS=0xFFFFFFFF） | 读回 live 与 EXP 对比；确认 DESC len/窗口/src_off；重新 stage + ARM |
| 相机重启/黑屏/无响应 | 拔电池 5 s 或电源开关；重进服务模式；**先跑最小包（canary/单 hook）验证通路** |
| USB 掉线 | 拔插 USB；重进服务模式；重新装桩 |
| 补丁导致异常 | 电源周期/拔电池即可恢复（仅 DRAM 改动）；必要时写回原字节 |

---

## 7. 台账与文档

- 每次上机（成功/失败/被拒/未触发）都必须 `lumix_attempt_log`：
  - `signature`：稳定且具体（含包版本/地址/单变量），**重复 signature = 重复杂错误，立即停止复盘**；
  - 必填：goal / method / result / verdict / machine / docs_checked / rollback_done；
- 结论写入 `analysis/` 对应报告（529 改动单 / 534 全链 / 535 复盘）；
- 大规模变更前更新 `work/test-ledger/denylist.json`（只对"有证据证伪"的方法拉黑）。

---

## 8. 每轮上机前自检清单（逐项打勾）

- [ ] 本 SOP + TASK-PREFLIGHT 已读
- [ ] 历史检索完成（denylist/attempts 无同 signature）
- [ ] 静态分析路径 + file 偏移写明
- [ ] 可证伪假设 + 三态判据写明
- [ ] 单变量 + 回滚写明
- [ ] `lumix_test_gate` PASS（代码补丁含 `MB_FLAGS=1`，回滚字段齐）
- [ ] 服务模式 2370 已确认、装桩 PASS
- [ ] 包 ≤2 desc / NEW ≤512B（或已拆包）
- [ ] 触发顺序 = 同 boot 内拍照 → 先读 DONE → 再关机
- [ ] 上机后 `lumix_attempt_log` 已写

---

## 9. 2026-12-10 13:xx 追加实测（重要，优先于 §4）

1. **快门触发后可能"黑屏冷启动"**：一旦发生，EL3 写桩、DRAM 补丁（cave/hook）、洞全部丢失。
   - 观察到：cave-only 小包（R1 284B / R2 280B）触发后相机可留在服务模式、补丁存活；
   - **hook A+B 一起安装后触发 → 黑屏冷启动 → 全丢**（怀疑 hook B / cave 在该上下文执行损坏状态，或该次为冷启动）。
2. **因此**：
   - 每轮先只装 cave（无 hook，不会执行、零崩溃风险），确认存活后再考虑 hook；
   - hook 分批安装、**先跳过 hook B（0x8CB110 thunk，风险最高）**，只上 hook A（StatPas 入口）与 hook D（SDM 几何）；
   - 若触发后相机重启 → **默认全部丢失**，重进服务模式先读 live 复核，不要假设还在。
3. **USB 稳定性**：
   - 单 Cam 长会话（cap48 放大到 4000、pace=0.01）比"每读一个子进程"稳定得多；
   - 一次会话读 ≤120 个 4B 请求最稳；大块分多命令、命令间 sleep 3–6s；
   - 出现 `Access denied` = 有进程占着接口，先 `pkill -f read_range` 并等 5s；仍不行拔插 USB。
4. **减少触发次数**：同一 boot 内可连续"stage→拍照→stage→拍照"（stub 未重启时一直有效），
   直到相机重启为止；重启后从 cave 开始重来。

---

## 10. 串口控制台（2380）只读观测路线（2026-12-10 14:0x 追加）

### 10.1 控制台只在冷启动出现（◆）
- v9.3b S99 在 `/tmp/.dbgacm.lock` 留锁；暖启动看到锁直接跳过接管 ⇒ 只有**拔电池冷启动**后出现
  `04da:2380` + `/dev/cu.usbmodem1102`（root shell）。
- 服务模式（2370）S99 会 SKIP（人格守卫），正常模式只有 `0x2382` 时才接管。
- 工具：`work/ctl/acm.py`（发命令）、`camread.py`（devmem3 批量只读）、`live_pdaf.py`（PDAF 实时读）、
  本次新增 `live60.py`（录制期采样，注意其地址表需复核）。
- `devmem3`：读 `devmem3 <addr> [b|h|w]`；写 `devmem3 <addr> <type> <data>`（b=1B、h=2B、**w=8B**，带 readback）。
  **SRAM 不可读**（0x0820CC2C → Bus error）。
- `devmem3_ioctl` 含 `sync/sync_all/sync_ic/sync_dc`，但交互接口未解出；探测时可能卡死 shell，**谨慎**。

### 10.2 用 devmem3 写 app DRAM 的规则（本次授权范围内，2026-12-10）
- 仅限**易失 DRAM 数据表**（模式表/配置），不得写代码/secrets/持久区；回滚=拔电池；
- **必须先零净变化回写测试**；优先按字段写（避免覆盖运行期易变字节）；
- **写完必须考虑 D-cache 一致性**：无 cache 维护时可能出现"表被采用但画面/行为错乱"（h1v3 花屏案例）；
  历史 EL3 写桩路径自带 `dc civac`，是首选；
- 任何写前用 x25 范围检查式思维：确认目标地址在当前 boot 有效（读回校验）。
