# v3.3 策略对照说明

> 对象：`work/af-tracker-v3` 离线追踪器。日期：2026-12-15。只读离线仿真，未接相机。
> **软件扩展（AF Lab v3.3，身份/遮挡响应）见 V33-README.md 与 822；本文保留 821 的策略对照实验。**
> 报告：821 · 索尼/尼康对焦逻辑对比与 S5M2X 借鉴评估。

## 运行

```bash
node test.js          # 原 v3.2 基础回归
node test-camera.js   # AI 发布块/相机侧回归
node test-v32.js      # 原 800 条序列回归（100 seeds × 8 场景）
node test-v33.js      # 本轮策略对照，输出 v33-results.csv
```

`engine.js` 新增选项默认关闭（`switchHold=0, switchMargin=.06, robustVel=false, blocked=0, holdOnPred=false`），因此 `test.js`、`test-camera.js`、`test-v32.js` 的结果与改动前一致。改动前备份：`engine.v32.bak.js`。

## 选项

| 选项 | 含义 | 来源 |
|---|---|---|
| `switchHold` | 新候选需连续 N 帧以 `switchMargin` 优势胜出才从当前目标切换；0=关闭 | Sony top/PreTop 保持；Nikon BlockedShotAfResponse |
| `switchMargin` | 上述“优势”所需的 affinity 差 | 同上 |
| `blocked` | 1..5 便捷档位，映射 `switchHold = blocked-1` | Nikon `Blocked shot AF response 1–5` |
| `robustVel` | 最近 4 帧原始位置的中位数速度 + 位移显著门（<2 px 置 0） | Sony `HistoryVel` / `Mestimator` / FC motion event |
| `holdOnPred` | 以预测位置而非上一帧原始位置判定“当前目标” | 诊断用；退化为基线行为 |

## 场景

标准 8 场景来自 `scenes.js` / `camera.js`（30 seeds，2001–2030）。6 个新增合成场景由 `makeHard` 生成（30 seeds，1–30）：

| 场景 | 设计 | 用途 |
|---|---|---|
| `cross_equal` | 先锁定 A；600 ms 后同类别、同尺寸、同分数的 B 出现并交叉 | 无身份线索时保持是否错锁 |
| `cross_diff` | 同上，B 类别不同 | 类别/身份线索是否足够 |
| `occl_distractor` | A 在 2000–2800 ms 被遮挡，同类别干扰者 B 出现 | 遮挡响应 / 保持收益 |
| `occl_diff` | 同上，B 类别不同 | 身份线索对照 |
| `fast_stop` | 高速移动 → 急停 → 反向 | 速度预测/过冲 |
| `pan_bg` | 画面内平滑漂移 | 速度滤波对照（无真实 IMU） |

指标：`p95`（主体误差 95 分位）、`missing`、`peak`（相邻焦点峰值步长）、`wrongFrames`（点落在干扰者框内且比真值更近的帧数；含遮挡帧）。

## 结果摘要（30 seeds/场景）

- 标准 8 场景：v3.2 `p95=9.17, missing=6.88, peak=24.40`；`hold2/hold4` 相同；`robustVel` 退化到 `11.56 / 7.76 / 28.12`。
- `cross_equal`：v3.2 `35.43` → hold2 `625.41`、hold4 `687.68`（错跟帧 3.10→59.30/65.20）。
- `cross_diff`：所有策略 `4.31`（基线已正确）。
- `occl_distractor`：v3.2 `45.54` → hold2/4 `32.38`（峰值 59.88→23.97；错跟帧 40.23→30.07）。
- `occl_diff`：所有策略 `4.76`。
- `fast_stop`：v3.2 `5.65`，robustVel `5.47`，但峰值 36.21→44.20。
- `pan_bg`：v3.2 `8.35`，robustVel `6.73`。

完整逐 seed 值见 `v33-results.csv`。
