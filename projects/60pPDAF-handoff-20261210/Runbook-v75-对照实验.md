# v7.5 对照 Runbook（PD 数据链自证）· 2026-12-10 22:0x

> 目标：用**录制期自证判据**确认：30p（已知工作）PD 链活；60p(h1v3) PD 链死。
> 包：`work/s9port/probe/v75/`（6 desc/972B，88 PASS；probe_hash `aaa16026c687dfde…`）。
> 前置：**v7.5 不得与 v7.4 同 boot 叠加**；v7.4/v7.1 的 hook 需先清（电池拔插）或恢复。

## 0. 前置：清 DRAM（使 hook/cave 回到 stock）
1. 拔电池 10 秒 → 装回；
2. PLAY+AF-ON 进服务模式；
3. 插 USB；确认枚举 `04da:2370`。

## 1. 30p 正对照（同站点、同判据）
```bash
# 装桩
python work/ctl/install_resume.py --stub work/el3warm/stub_write_0820c300.bin   # 必须 RESULT: PASS
# stage v7.5
python work/s9port/probe/v75/stage_v75.py --min --out /tmp/stage_v75_30p.json
# → 显示 ARMED 后，服务模式按一次快门应用；验证 APPLIED=6
```
4. 电源关→正常开机 → 视频：**FULL 1080p29.97（30p）/ AF-C / F≤2.8** → 录 60 秒（保持 AF 工作）；
5. 停止 → 电源关 → 服务模式 → USB；
6. 读：
```bash
python work/s9port/probe/v75/read_v75.py --label ff30 --patch-state stock --out /tmp/v75_30p.json --raw
```
判据：`PD_ALIVE` = S2 近 4 槽 ≥3 槽 `slot≠0 ∧ u8[slot]==1 ∧ u32[slot+4]==u32[frame+0x6C]` 且 `frame+0xAC` 非 0 递增。
**若 30p 不是 PD_ALIVE ⇒ 停**（先修观测/站点，不进 60p）。

## 2. 60p 目标（h1v3）
7. 服务模式：补 h1v3 五件套 + E1 + E2（顺序、门禁按 539/SOP）：
```bash
python work/mode7/apply_m7.py            # h1v3 五件套（5 desc/245B）
python work/s9port/probe/v62/stage_e1_only.py   # E1（1 desc/4B）
python work/s9port/probe/v54/stage_e2_only.py   # E2（1 desc/4B）
# 每步 ARMED 后按快门应用并验证
```
   *注意：若 stage 因 live 状态不符 abort，说明该补丁已在位，跳过即可；E1/E2 若已应用会 skip。*
8. 电源关→正常开机 → 视频：**FULL 1080p59.94（60p）/ AF-C / F≤2.8** → 录 60 秒 → 停止；
9. 服务模式 → 读：
```bash
python work/s9port/probe/v75/read_v75.py --label ff60h1v3 --patch-state h1v3+E1+E2 --out /tmp/v75_60p.json --raw
```
判据：
- `PD_ALIVE` ⇒ 60p 数据链其实活着，需要重查（与历史矛盾，先复核模式/状态）；
- `PD_DEAD` + S4 `w20=0` ⇒ 上游 AF 未尝试 PD（但注意 af-flag706 说 30p 走 path B、bit2 不是断点，需看 S5 pathB）；
- `PD_DEAD` + S5 pathB>0 ⇒ 已走到 path B 但 PD 数据缺 ⇒ 确认数据生产侧为断点；
- `PD_DEAD` + pathB=0 + w20=1 ⇒ 路径更上游。

## 3. 结果落档
- 把 `/tmp/v75_60p.json`、`/tmp/v75_30p.json` 复制到 `work/s9port/probe/v75/readouts/`；
- 更新 `60pPDAF-交接-20261210/历史数据筛选-可信vs错误.md` 白名单（30p/60p 数据链判据）；
- 更新台账 attempts.jsonl + SNAPSHOT。

## 4. 停止条件（硬性）
- 30p 非 `PD_ALIVE` ⇒ 不解释 60p；
- 连续 2 轮同判据无新证据 ⇒ 停；
- 任何一轮无 raw/live 门禁失败 ⇒ 作废；
- 花屏/黑屏 ⇒ 拔电池，停止写操作。

## 5. 之后的分支（定案后）
- 若确认数据生产侧断点：按 540/538 走 **CE/PAS 数据面**（`pas_info[].address_lsi`、strip/area、`pd_pixel`）只读对照 30p vs 60p，再做一个字段补丁验证；
- 若 60p `PD_ALIVE`：前序结论需要整体复核（模式状态/补丁串扰），停止补丁，先重做干净对照。
