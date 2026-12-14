# 门禁计划：E1 视频 PAS 修复实验（2026-12-10 14:3x）

> `lumix_test_gate` 插件本会话不可用，按六道门手工留档。

## G1 历史遍历
- `work/s9port/open/deep_video_record_source.md`（◆）：60p 录制 stats 记录 = cmd2 池；pas=0 根因 =
  VdOut 构造器清 request+0 → 派发器跳过分支反清 ctx+0x37..0x45 → 构建者读 0 → plan pas=0。
- `analysis/536 §八/§十`：真机录制期 5 个活跃记录全部 C98=0/1C68=0；h1v3 单独不产生 PD。
- 历史相关：deep_record_fill（8 路径 1 构建者）、deep_ce_command（param+0x90=record+1C68 跨组件）、
  deep_s9_submit（两机同构）。denylist 无命中（E1 是新的、有静态依据的代码补丁）。
- 本会话教训：hook/cave 复杂包曾导致冷启动丢补丁；代码 patch 必须 EL3 写桩（ic ialluis）。

## G2 静态分析（输入→函数→输出）
- 输入：视频 VdOut 请求构造（`0x8402F0` 4 个构造器）→ request+0 被清 0；
- 派发器 `0x89F2A0`：`ctx+0x30=[request+0]`；`file 0x89F834 cbz w0,0x89FD00` 走跳过分支并清 ctx+0x37..0x45；
- 构建者 `0x89BE60` 读 `ctx+0x3C..0x3F` → 写 `plan+0xC98/CA4/CB0/CBC`；
- E1：把 `file 0x89F834`（PA `0x4_1D2D5834`，原 `60260034`）改为 NOP（`1f2003d5`），让 eep 标志站恒执行，
  从而不清 ctx+0x37..0x45，使 plan pas=1。
- 输出：record pas=1 ⇒ StatPas 门通过 ⇒ CE 配置 ⇒ PAS 事件 ⇒ PD 环出现有效槽。

## G3 可证伪假设
若 E1 生效且因果链正确，则录制后：
（a）服务模式读 PA 0x4_1D2D5834 == 1f2003d5（补丁在）；
（b）PD 环 `0x4_0FD61E18` 出现有效槽（[+0]≠0、[+4]=key/帧号），且 pdobj+0x98 在录制期/之后出现非 0（→6）；
（c）事件块 A6654/A6658 bit1 出现非 0。
若（a）成立而（b）(c) 仍全 0 ⇒ E1 不足（回静态分析，不猜）。

## G4 观测设计（区分三态）
- 补丁是否在：服务模式读 PA 0x4_1D2D5834（原值/新值/被清）；
- 是否触发：PD 环 slot flags/key、pdobj+0x98、+0xC0；
- 是否生效：事件块 A6654 bit0/bit1、A6658 bit1、A666C；
- 对照：今日 stock/h1v3 录制基线（全 0）已在 536 §三/§八。

## G5 单变量 + 回滚 + 安全
- 包 = h1v3 五件套（数据，5 desc/245B）+ E1（代码，1 desc/4B），共 6 desc / 249B；MB_FLAGS=1；
- 启动顺序：服务模式 stage → ARM → 电源周期到普通模式 → 录 10s（record SMC 应用）→ 电源周期到服务模式 → 读判据；
- 回滚：写回 E1 原 4B 或电源周期/拔电池（DRAM-only，NAND 不碰）；
- 止损：若相机异常/黑屏/重启 → 拔电池恢复，停止并复盘。

## G6 上机门
- 服务模式 2370 + install_resume PASS；live 读 E1 原字节与 m7 五段 stock 校验通过；
- staging 后回读 NEW/EXP/DESC 一致才 ARM；上机后 `lumix_attempt_log` 手记（插件不可用）。

## 执行步骤
1. 用户：电源关/开恢复（控制台卡死后）→ 进服务模式（PLAY+AF-ON）→ USB；
2. 我：装桩 → live 校验（E1 原字节 + m7 五段 stock）→ stage 6 desc → ARM；
3. 用户：电源关 → 正常开机 → 录 10 秒 → 停 → 电源关 → PLAY+AF-ON 服务模式 → USB；
4. 我：读 E1 补丁、PD 环、pdobj、事件块；按 G3 判读。
