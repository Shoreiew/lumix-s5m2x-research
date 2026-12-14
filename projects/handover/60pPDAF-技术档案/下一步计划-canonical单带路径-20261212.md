> ⏹ **已执行，转历史**：canonical 后 G2 输出修复；后续由 v8.9/v8.10/C2 推进（见 analysis/580/582/583）。

# 下一步计划：canonical 单带路径验证（2026-12-12 12:2x）

> 结论来源：`analysis/579`（四代理汇总）
> 当前唯一实验：**SDM7 特殊参数段恢复 S9 canonical（8/0x0D/8），让 desc+0xC=1 走单带快路**
> 安全：DRAM 易失数据补丁；回滚=--revert 或拔电池；NAND 未动。

## 一、为什么换方向（◆）
- 环里的 v（senStripNum）来自 `SDM+0x8A`，不是 SDM h/v；S9 60p `+0x8A=1` ⇒ senStripNum=1（单带快路）；
- S5 对"录制+senStripNum=1+h=1(PAS开)"完全支持（代码与 S9 同构）；
- 多带（v≥2）两机都没有生产者/数据结构 ⇒ 不可行、无代码可搬。

## 二、补丁（6B）
SDM7 `file 0x20C3A20`：
- `+0xA2` @file `0x20C3AC2`：u16 `0x0004→0x0008`
- `+0xB0` @file `0x20C3AD0`：u16 `0x0004→0x000D`
- `+0xB2` @file `0x20C3AD2`：u16 `0x0004→0x0008`
- 工具：`work/s9port/probe/v88r/stage_canon_tail.py`（ARM 后按快门；`--revert` 回滚）

## 三、上机流程（fresh boot）
1. E1+E2 → 2. G2 NOP → 3. D1 → 4. **canonical 6B** → 5. **v8.8R 探针**；
2. （可选）加 v7.22 CE/PD 计数；
3. 60p 录 60s → 读 v8.8R：`pair_ok`、`last_G.a28`；
4. 若 a28=1/pair_ok>0 ⇒ 加/读 CE/PD 计数；否则转下节。

## 四、判据与决策树
| 结果 | 含义 | 下一步 |
|---|---|---|
| `last_G.a28=1` 且 `pair_ok>0` | 层 A 恢复、senStripNum=1 | 读 CE/PD；若 CE>0 → 冲 PD |
| `last_G.a28=0`（仍零） | G2 上游仍断（实例/驱动/输入） | 转"完整 SDM23 移植"或核对特殊块重排 |
| CE>0 但 PD=0 | 进到 CE 但 PD 数据面缺 | 只读采 `desc+0x90` address_lsi（app 无分配者，需跨组件） |
| 崩溃/花屏 | 数据语义冲突 | 拔电池、回滚、记录 |

## 五、风险与回滚
- SDM7 被 12 个 eSM 共享（S22–29/46–49）⇒ 其它模式可能显示异常；仅测视频档可接受；
- 回滚：`stage_canon_tail.py --revert`（写回 4/4/4）或拔电池；
- 不写 NAND/loader；不改请求指针/映射器。

## 六、成功标准（不变）
60p 下 `0x37DC50` PD 快照增量>0 ∧ PD 环 `valid=1 ∧ key==u32[frame+0x6C]` ∧ AF 消费路径执行 ∧ ≥2 次复现 ∧ 正常模式可复现。
---

## 七、实测结果（2026-12-12 12:2x，v8.8R）
- **last_G（G2 返回）：a28=1、a54=72、a84=72、a0c=6064、a1c=6064、a38=6064 ⇒ 层 A 全对** ✅
- f_entry（fill 入口）：99.6% 仍为 0；pair_ok 仅 +97/25414（首次非 0）
- ⇒ canonical 方向正确（修复 G2 输出），但**G2→fill 的同代/同实例问题仍在**；下一步 v8.9 微探针（把 last_G 快照随配对写入 ring）
- 详见 `analysis/580`

