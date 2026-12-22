# 门禁计划：v5.4 录制中真相探针（2026-12-10 15:xx）

> `lumix_test_gate` 插件本会话不可用，按六道门手工留档；纯离线构建，未连相机。

## G1 历史遍历
- `analysis/537 §五/§七`（◆）：E1/E2 判据用事后易失字段 → 必须录制中采样；视频路径 LR=0x89C55C；
  G2：`0x89C438→0x89B050`，`desc[+0x8E]==0 ⇒ 清 ctx+0x3C..` ⇒ SDM10 全量（+0x8E=1）才是上游修法。
- `analysis/534 §十/§十一`（◆）：构建者 0x89BE60 写 plan+0xC98/CA4/CB0/CBC；8 提交点/thunk 0x8CB110。
- `analysis/529`：事件块 A6658 bit1 = J1；`0x37DCD0` 置 bit1；`A6658=0x40000` 表示未置位。
- denylist：本包 = SDM10 全量数据补丁 + E1 NOP + cave + hook(0x8CB110)，无历史禁用法。

## G2 静态分析
- 输入：60p 录制 → 提交点 0x89C558（BL thunk）→ thunk 0x8CB110（x1=plan）→ 构建者 0x89BE60 写 plan+C98..；
- 输出（洞）：count、LR、plan、plan+0xC98/CA4/+0x10/+0、事件 A6658。

## G3 可证伪假设
若门①②打通（SDM10 全量含 +0x8E=1 + E1），录制中应观测：
（a）count>0；（b）LR 出现 0x89C55C；（c）plan+0xC98 出现 1；（d）A6658 bit1=1。
若（a）真而（c）恒 0 ⇒ 门②/③未通；若（c）=1 而（d）=0 ⇒ 卡在跨组件（④）。

## G4 观测设计
- 录制中 cave 采样入洞（LR/plan/字段），停止后服务模式读洞；三态可区分：
  没触发（count=0）/ 触发未生效（LR 非视频 或 C98=0）/ 生效被清（read 时 live 回滚）；
- 对照：537 §四 的事后读全 0（D1 修正的反面）。

## G5 单变量 + 回滚 + 安全
- 单变量：SDM10 全量（+0x8E=1）+ E1 + 只读探针（cave 采样，不写业务字段）；
- 回滚：电源周期/拔电池；手工写回 hook f353bea9 / E1 60260034 / SDM10 m7_expect[0:192] / 清洞；
- 红线：不写 NAND/loader/启动区；cave 放已验证零区 file 0x1DC0（196B < 0x1EDC cave B 区）。

## G6 上机门
- 服务模式 2370 + 装桩 PASS；staging 前 live 门禁（四段==payload / E1 / hook / cave）PASS；
- 回读 NEW/EXP/DESC 一致再 ARM；同 boot 拍照触发后先读 DONE 再关机；
- 注意 SOP §9：0x8CB110 是历史最高风险 hook，首次建议 `--phase code` 先只验证存活。
