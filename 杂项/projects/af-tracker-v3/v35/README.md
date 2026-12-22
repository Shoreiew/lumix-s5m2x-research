# AF Lab 3.5 · 短时重捕对照

用现代浏览器直接打开 [AF Lab 3.5](../AF-Lab-v3.5.html)。脚本、WebAssembly 和测量表都已内嵌。页面不需要网络、相机或额外安装的软件。文件预览器无法执行脚本时，请在浏览器中打开。

## 先在同一帧看两种结果

1. 打开后停在「原主体返回」的第二次合格观测。紫色菱形是待确认点，橙色加号是对照策略的输出。默认策略还要等一次确认，当前没有向 PD 预检提交这个点。
2. 点击「切换为同轨换人」。回放时间与检测数据不变，只有评分标注改变。对比「遮挡时采纳他框」。此时路径延续也可能已经跟错人。
3. 勾选「实验 · 两次确认重捕」可交换策略。首次锁定仍须满足常规确认次数。实验只在常规确认次数为 3 时生效。点击「恢复默认」退出实验。更改场景可能切换对照组，右侧下拉框显示当前的对照策略。
4. 选择「低分与漏检」，对比首锁前和首锁后的无点帧。下方的时序图可在无点帧、P95 和正确采纳次数之间切换。点击任意格子查看默认与实验的两列数据。图中每格是独立的 30 个合成样本均值，上方参数不会改变这组固定试验。

支持拖动时间轴、逐帧、倍速、点击当前新检测框手动选人、撤销和 CSV 导出。手动操作不会自动重写评分标注。页面默认回放种子为 538。

## 数据和边界

- 支持 `s5-ai204-v1` JSON、连续 516 B B 快照的 BIN 和旧版普通框 JSON。可通过「保存输入」获得样例。单次导入上限为 48 MB 和 30,000 帧。BIN 按导入前的回放频率推算时间，延迟按零计算。正式时序分析应使用带时间戳的 JSON。
- `t` 是消费时刻，`captured` 是图像采集时刻，统一用毫秒表示。`viewport` 是回放像素中的 `[左,上,宽,高]`。请求图像号允许跨帧，发布号在两次重捕观测间须相邻，支持无符号 32 位回绕。丢发布时只撤销提前采纳或预览，常规三次确认仍可继续。来源或时钟重启时分段导入。
- 每次最多 40 条检测记录，排名只显示前三名。候选使用类别、位置、尺寸、检测分，记录序号不是人物身份。`truth`、`distractors`、`sourceTruth` 和 `sourceSlot` 仅用于评分。`sourceSlot` 从 0 开始，-1 代表没有原主体记录。CSV 的候选记录号从 1 开始。
- `TRACK` 表示采纳新观测，`COAST` 表示限时预测，`REACQUIRE` 表示无控制点。页面中的 `PREVIEW` 对应 CSV 的 `REACQUIRE` 和独立的 `preview_x/preview_y`。`x/y` 仍留空，检测框未被采纳。`fast_enabled` 表示实验开关，`early_accept` 表示本帧确实提前采纳。
- P95 仅统计原目标可见且有输出点的帧，包含预测。无点帧单列。重捕耗时从目标重新可见起算，直到首次采纳新框且点落在标注范围内。该指标不能直接等同于镜头合焦时间。

## 从源码复测

从 `v35` 目录执行。复现实验使用过 Node.js 26、Python 3.13、LLVM / LLD 23、Unicorn 2.1.4 和 Edge。随包的 `v34` 目录仅包含冻结基准运行所需的 JS 与 WebAssembly。单页重建及基础检查只需要 Node.js。

```sh
node build.js --page-only
node test.js
node sparse.js
node jitter.js
node adversarial.js
```

修改 C 内核后按下列顺序更新，`LLVM_BIN` 可指定包含 Clang 和 LLD 的目录，编译 WebAssembly 还需要 wasm-ld。仿真与浏览器测试分别需要带 Unicorn 的 Python 及本机 Chromium 系浏览器。可用 `EDGE` 指定浏览器路径。

```sh
node build.js --core
node vectors.js
python3 bench.py
python3 bench.py --optimization Os --output bench-Os.json
python3 bench.py --optimization Oz --output bench-Oz.json
node sparse.js --report
node jitter.js --report
node adversarial.js --report
node test.js --matrix
node build.js --page-only
python3 browser-test.py
```

测试矩阵 覆盖 13 个场景、4 档时序、30 个种子和 3 种策略。独立时序试验 采用另一组种子交叉测试 4 个检测频率及 4 种延迟。干扰负例 单独记录错误首锁与错误采纳。时序抖动回归 用相邻、缺失、重复、回绕和候选竞争检查重捕条件。[改动单](CHANGE.md) 留有失败版本的测试背景。`rejected-first.csv` 与 `jitter-before.csv` 是修改前的历史证据，最终内核不会复现已撤销的行为。

软件包不包含固件、相机连接工具、标定或机内安装文件。A53 仿真只测选择器，不能推算实际识别率、录像负载或镜头响应。
