> ⚠️ **2026-12-12 重要更正**：`p1-a/b/c`、`p1-d`、`p1-menu*`、`p1-lv*`、`p1-af*` 这些会话是在**首次开机向导（时区/时钟/镜头提示）未走完**时采集的，不是菜单/取景/AF 基线。
> - B 属主检查、parser、schema、top-N/带宽指标仍有效（与 UI 无关）；
> - 所有**场景任务差异**（TID414/TID433 等）从这些旧会话得出的结论**撤回**；
> - 场景数据只用 `p1-*-ui*` 目录；旧目录已移到 `legacy-wizard/`；`scenario-wizard-invalid.json` 是旧口径留档，不得引用。
> - 旧 `p1-a/b/c` 只能叫“首次开机向导重复性”，不能叫 idle/菜单基线。

# 581-data — P0/P1 camprof 实测数据

2026-12-12，模拟器统一 QEMU `6da54c30…`；B active `0x1_17D295A0`；三次独立会话。

| 目录 | 内容 |
|---|---|
| `p1-a/` | 第一次：`linux.jsonl`（631 条 agent 记录）、`rtos.jsonl`（v2 聚合）、`rtos_tasks.csv`、`manifest.json` |
| `p1-b/` | 第二次：RTOS 聚合 + manifest |
| `p1-c/` | 第三次：RTOS 聚合 + manifest |
| `p1-d/` | top-N agent 会话（Linux 记录 631→75） |
| `legacy-wizard/p1-menu*/`、`p1-lv*/`、`p1-af*/` | **旧口径，向导未走完，场景结论撤回** |
| `scenario-wizard-invalid.json` | 旧口径统计留档，不引用 |
| `p1-menu-ui/`、`p1-lv-ui2/`、`p1-af-ui/` | **有效 UI 场景首轮**（已走完首次开机向导，wizard_done=P 模式 LV） |
| `p1-*-ui-r2/`、`p1-*-ui-r3/` | 有效 UI 场景第二/三轮重复 |
| `scenario-ui-repeat.json` | 有效 UI 三场景各 3 次的中位数/极差/coverage |
| `p1-regression.json` | 向导态三次重复（仅 B/parser 重复性；不是 idle/场景基线） |
| `plugin-overhead.json` | 无插件/A/B boot 开销（各 2 次） |
| `scenario-compare.json` | 三场景每核指标、top 任务、key task 对比 |

三次均：B `writer_mismatch=0`、`cross_vcpu=0`、`negative=0`；真实 JSONL schema 0 错误。
注意：`tb_insn_share_pct` 是指令工作量，不是 busy；`host_event_time_pct` 只作模拟器诊断。
B 原始日志含 NULL/异常区间，v2 parser 记为 `unknown`（3.4–4.6% 指令份额），不并入 idle。
