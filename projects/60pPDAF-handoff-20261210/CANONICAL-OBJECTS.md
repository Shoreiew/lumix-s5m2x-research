# 60p PDAF 唯一对象字典（强制命名，2026-12-10 独立审计 §4.2A）

> 所有报告、探针、read 脚本**只能**使用本文件名字；出现同名不同义 = 该轮结论作废。

| 名称 | 基址/形态 | 关键字段 | 禁止混淆 |
|---|---|---|---|
| **PD_CTX** | VA `0x1_15C0C1E0`（PA `0x4_15C0C1E0`） | `+0x08` PD 帧序号；`+0x6C` 环 key；`+0xAEAC` PD 主数据；`+0xDF86` 覆盖图 | 不得写成 STATS_CTX 的同名字段；不得用 stats ctx 相对地址读 PD |
| **STATS_CTX[ch]** | VA `0x1_17CDA6F8 + ch*0xA18` | `+0` process id；`+0x318` record 指针；`+0x368` PAS desc 指针 | 不得用于 PD 序号/PD 主数据 |
| **MON_CTX** | 派发器/monitor 栈对象（`sp+0x158` 等） | `+0x3C..0x3F` pas flags；`+0x1B0` drive desc 指针 | 第三套对象，与 STATS_CTX/PD_CTX 都不同 |
| **RECORD** | 0x22B8 ISP 池记录（cmd2 池 `0x1_17B74398+n*0x22B8`） | `+0xC98/CA4/CB0/CBC` pas；`+0x1C68/+0x1C6C` PAS desc/gate；`+0x22B0` 占用 | 不是固定 begin_in 模板 `0x1_0F820000` |
| **CALC_P** | 视频 calc_in 副本 | `+0xE64` **禁作 PAS 使能**（denylist `patch-P-E64-revived`） | 不再作为修复路线 |
| **DRIVE_DESC** | `[MON_CTX+0x1B0]` 指向 | `+0x8E` 门；`+0xA2/+0xB0` 几何门 | 不等于 G2 的临时 desc 缓冲（`sp+0x358`） |

## 关键地址（绑定对象）
| 对象/字段 | 地址 |
|---|---|
| PD_CTX | VA `0x1_15C0C1E0` / PA `0x4_15C0C1E0` |
| STATS_CTX ch0/ch1 | `0x1_17CDA6F8` / `0x1_17CDB110` |
| RECORD 池 | `0x1_17B74398 + n*0x22B8`（n=0..4） |
| PD 环 base | `0x1_0FD61E18`（stride 0x96B8，16 槽，`+0` valid u8，`+4` key） |
| pdobj | `0x1_15C893D8`（`+0x98` 状态需 6；`+0xC0` PD 记录指针；`+0x9C` 0=建区成功） |
| 事件块 | `0x1_160B6654/58/6C`（A6654/A6658/A666C） |
| 模式身份点 | `0x8AE478`（eSM/SDM/h/v） |

## 判据地址（read 脚本必须使用这些绝对地址）
- PD 帧序号：`PD_CTX+0x08 = 0x1_15C0C1E8`
- PD 主数据：`PD_CTX+0xAEAC = 0x1_15C1708C`
- PD key：`PD_CTX+0x6C = 0x1_15C0C24C`
