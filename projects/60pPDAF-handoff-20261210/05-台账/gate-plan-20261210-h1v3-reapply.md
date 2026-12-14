# 门禁计划：h1v3 五件套数据补丁重放（2026-12-10 14:xx）

> 本次会话 `lumix_test_gate` 插件不可用（unknown tool），按六道门手工留档。

## G1 历史遍历
- `analysis/361-1080p60录制成功_七件套与天然开门.md`：七件套 2026-12-04 成功，含逐件 file/PA/old/new；
- `work/mode7/m7_payload.bin`/`m7_expect.bin`（245B）/`m7_desc.bin`（5 desc）：预构建并与 stock 逐字节校验；
- 今日 12:xx：stock 60p 串口实时采样（pas=0/status=0/mode=99）已作为 A/B 基线；
- 本会话早前教训：代码 hook 在真机触发冷启动丢补丁 ⇒ 本次**只用数据补丁，不装 hook**。
- denylist：无命中（h1v3 数据补丁不属于任何已证伪方法）。

## G2 静态分析
- 五件套：SDM10 struct file 0x20C3F60(PA 0x4_1EAF9F60) 192B；map[10] 0x20BADD2(PA 0x4_1EAF0DD2) 1B；TG(10,5994) linebase 0x20BDB4C(PA 0x4_1EAF3B4C) 4B；VdOut[10] 0x20BB438(PA 0x4_1EAF1438) 44B；T0[46] 0x209E8C8(PA 0x4_1EAD48C8) 4B；
- 输入 → 写桩（EXP==live 才写，FLAGS=1 ic ialluis）→ 输出：60p 走 SDM10 h=1；
- 验证通道：2380 控制台 devmem3 只读 app DRAM（已实测可用）。

## G3 可证伪假设
若补丁生效，则 PA 0x4_1EAF9F5C?（SDM10+0x24）h=1、+0x26 v=3、T0[46]=10、map=3、linebase=200；
若重启后这些仍为 stock（h=1/v=1、T0=7、map=0x23、linebase=320）⇒ 补丁未生效/被清。

## G4 观测设计
- 应用前先读 stock 五处（对照/EXP 自证）；
- 应用后（重启到普通模式，串口）读同五处 + VdOut 三字段；
- 60p 录制期用 `live_pdaf --watch` 采状态块与 pas，并与今日 stock 全 0 基线 Δ 对照；
- 三态区分：字段未变=没触发/未生效；字段变但 PD 全 0=数据面未开；字段先变后消失=被清。

## G5 单变量 + 回滚 + 安全
- 唯一变量：h1v3 五件套数据补丁（5 desc / 245B，MB_FLAGS=1）；不装任何 hook/cave；
- 回滚：拔电池/电源周期即回原厂；必要时用 m7_expect 写回；
- 红线：不写 NAND/loader1/启动区/program#0/compress_pr 持久内容；仅 DRAM。

## G6 上机门
- 服务模式 2370 可见；装桩 `install_resume.py` 必须 PASS；
- staging 后回读 NEW/EXP 与 live 一致才 ARM；触发后先读 DONE/STATUS（如可），异常即拔电池。

## 执行顺序
1. 用户：电源关 → PLAY+AF-ON 进服务模式 → USB；
2. 我：装桩 → 读 stock 五处（EXP 自证）→ stage m7 包 → ARM；
3. 用户：电源关 → 正常开机（USB 插着，等 2380 控制台）→ 我串口验五处；
4. 若生效：60p 录制 + live_pdaf 采样；若不生效：回 G1 复盘（不猜）。
