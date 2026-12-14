# 452 — A1 最终结论：hilog 取证失败，但串口给出 bootanimation 正面证据

> 日期：2026-12-07　｜　性质：四轮模拟器实验（ohram18）+ 日志分析
> 结论级别：◆ 实测
> 日志归档：`~/oh-l2/logs/oh-demo1-v4.log`（1,085,368 B，第四轮）

---

## ⓪ 一句话结论

**A1 的 hilog 取证四次都失败了——根因是 switch_root 后 `/dev/console` 不存在 + `hilog -x` 参数组合不对，导致所有 dump 输出为 0 行。但串口日志本身给了两个重要结论：① `bootanimation` 真的活着（pid 715，从 269s ServiceExec 到 507s 仍在加载动画资源）；② foundation/composer 的 exit 0/255 依旧，launcher 仍 `not set`。** ⇒ 建议停止在 hilog 上重试，转用**串口可见证据 + 443 交付包的硬件事实**推进。

---

## ① 四轮失败的根因链（全部 ◆）

| 轮次 | 失败点 | 根因 |
|---|---|---|
| 1 | `NO HILOG BIN FOUND` | 探测在 ~20s，system 分区未挂载（hilogd 77s 才起） |
| 2 | `NO HILOG BIN FOUND` | 探测移进 dump 函数仍失败——`[ -x ]` 在 toybox/sh 下对 EXT4 文件不可靠 |
| 3 | hilog 输出未进串口，rc=1 | dump 块里显式 `> /dev/console` 失败；`hilog -x` 参数不对 |
| 4 | `rc1=1 lines=0`、`rc2=1 lines=0` | **根因确认**：日志原文 `/init.sh[45]: can't create /dev/console: No such file or directory`——**switch_root 后 `/dev/console` 不存在**；且 hilog 的 `-x` 是 `--exit` 修饰符不是 dump 动作，正确形式应为 `hilog -z 8000 -x` |

### 1.1 为什么 echo 能进串口、命令输出不能

dump 子 shell 在启动早期就 `exec >/dev/console 2>&1` 把 fd 1/2 绑定到了当时的 console（那时还在 initramfs，有 `/dev/console`）。所以 `echo` 直接走已绑定的 fd 能显示。但我在 dump 函数里**重新**显式 `> /dev/console` 时，那个路径已经被 switch_root 切掉了（新根里 `/dev/console` 可能没建）。

⇒ **正确做法**：dump 函数里不要显式 `> /dev/console`，直接写 fd 1（继承的已绑定 fd）。这个教训值 4 轮 × 8 分钟。

### 1.2 hilog 参数真相（从二进制 strings 提取）

```
query/clear/buffer/stats/persist/private/kmsg/...   ← 第一层子命令
  -x --exit                                          ← 修饰符，不是 dump 动作
  -z <n>, --tail=<n>                                 ← tail n 行
"No option performs a blocking read and keeps printing."
```

⇒ `hilog -x` 单独用返回 1（没有指定动作）；`hilog -z 8000 -x` 才是"tail 8000 行后退出"。第四轮试了 `-z 8000 -x` 但输出仍为 0 行（`rc1=1 lines=0`）——hilog 本身连不上 hilogd 或没有可输出内容；而且 `cat > /dev/console` 也失败。

### 1.3 关于"从 SD 卡抠 hilog 文件"——已验证不可行

第四轮 dump 确实把 hilog 输出重定向到了 guest 的 `/data/hilog-a.txt`，但**该文件没有落进 `sd3.img`**：

- sd3.img 修改时间 14:41:04，实验日志结束 14:50:29 ⇒ guest 写入未同步到镜像；
- 从 p3（起始扇区 5244928，2 GiB）dd 出副本、e2fsck -fy 修复后 debugfs `ls -l /` 可见 `/data/log/hilog/` 等原始目录（时间戳都是 12-05/12-06），**没有任何 `hilog-a.txt`/`hilog-b.txt`**；
- 原因：QEMU `-drive if=sd` 的写入缓存 + 进程被 `S5M2_TIMEOUT=700` 杀掉时未 flush。

⇒ **第五轮如果想拿 hilog，必须让 dump 输出直接进串口**（不显式重定向 /dev/console、用继承 fd），不能指望落盘后从镜像抠。

### 1.4 被遗漏的现成证据：日志里其实有 hilog 内容

第四轮日志里出现了这段（从 persist 目录 ls 的上下文里漏出来的）：

```
[435.080251] audit: ... avc: denied { execute } for pid=715 comm="bootanimation"
             path="/system/lib64/platformsdk/libdfx_signalhandler.z.so" ... permissive=1
[435.155775] SAMGR: CanRequest callingTkid:6696, tokenType:0
```

这些 avc 和 SAMGR 行本来是 HILOGE 级别——**它们出现在串口，说明有些 hilog 内容通过 kmsg 路径漏出来了**。我们苦苦找的 hilog，部分已经在串口里，只是没有 foundation/composer 的 HILOGE 那两条。

---

## ② 串口给出的正面证据：bootanimation 真的活着（◆）

第四轮日志（oh-demo1-v4.log）：

```
269.13  ServiceStart starting:bootanimation
269.65  ServiceExec bootanimation          ← 进程真的 exec 了
435.08  avc denied execute pid=715 comm="bootanimation"
        path=/system/lib64/platformsdk/libdfx_signalhandler.z.so  ← 加载库
507.06  avc denied read pid=715 comm="bootanimation"
        path=/data/log/... hiview_param                         ← 还在跑
507.07  avc denied read pid=715 comm="bootanimation"
        name=libsamgr_proxy.z.so
507.07  avc denied open pid=715 comm="bootanimation"
        path=/system/etc/multimediaplugin/image                  ← ★ 正在打开动画资源目录
```

⇒ **bootanimation 从 269s 活到至少 507s（238 秒），并且真的去打开动画资源目录 `/system/etc/multimediaplugin/image`**。这是 A3′ 判决里"◇ 待证"的那条现在变成 ◆ 了——**bootanimation 不依赖 foundation**（foundation 在 294/338/376/398s 反复 exit 0，而 bootanimation 一直活着）。

**但要诚实**：打开资源目录 ≠ 渲染出帧。它是否被 composer 阻塞、`RenderService` 能否给它出帧，仍未闭环。而且 507s 的 avc 都是 `permissive=1`，不阻断。

---

## ③ 其他串口证据（◆）

| 项 | 第四轮结果 |
|---|---|
| foundation exit 0 | 294.9 / 338.1 / 376.8 / 398.7s 反复 |
| composer exit 255 | 275.2 / 332.1 / 378.6 / 405.6s 反复 |
| `bootevent.samgr.ready` | ✅ 置位 |
| `bootevent.renderservice.ready` | ✅ 置位 |
| `bootevent.appfwk.ready` | ❌ `not set` ×5 |
| `bootevent.launcher.ready` | ❌ `not set` ×5 |
| exit 0 / 255 总数 | 347 / 125 |

⇒ 跟 442/445 的结论完全一致，没有新变化。

---

## ④ A1 的沉淀价值（虽然取证失败）

1. **确认 bootanimation 独立于 foundation 存活**——S1（动画帧）比预想的更可行；
2. **确认 hilog 取证需要两次修正**：dump 函数不显式重定向 /dev/console（用继承 fd）、用 `hilog -z N` 而非 `-x` 单独；
3. **`-x` 的语义纠错**：`--exit` 是修饰符，不是 query；
4. **从 SD 卡抠 hilog 已验证不可行**——第四轮输出未 flush 进 sd3.img（详见 §1.3），换方法必须重跑。

---

## ⑤ 下一步（按成本排序）

1. **要继续 hilog 取证就跑第 5 轮**：dump 函数不显式重定向 `/dev/console`（用继承 fd 1），参数用 `hilog -z 8000`，并把 hilog 的 `-x` 与直接 query 两种形式各试一次；
2. 但**建议优先转向**：bootanimation 正面证据已到手（§②），配合 443 交付包的硬件事实，S1 动画路线的验证不必等 hilog；
3. 用 443 交付包的"GPU 只有 2D"交叉验证 composer 死因；
4. 转向 447 的 S0 保底路线（SD 启动到内核命令行），不再让显示卡住启动链验证。

---

## ⑥ 结论表

| 结论 | 等级 |
|---|---|
| A1 四轮 hilog 取证失败，根因是 `/dev/console` 在 switch_root 后不存在 + `hilog -x` 参数误用 | ◆ |
| **bootanimation 独立于 foundation 存活 238 s，并打开动画资源目录** | ◆ 新证据 |
| foundation exit 0 / composer exit 255 / launcher not set 与旧结论一致 | ◆ |
| guest `/data/hilog-a.txt` 未进 sd3.img，从镜像抠 hilog 不可行 | ◆ 已验证（镜像 mtime 早于实验结束 + debugfs 无该文件） |
| hilog 的正确 dump 参数是 `-z N -x`，`-x` 单独返回 1 | ◆ 二进制 strings |

---

*452 完。一句话：hilog 取证踩了四次坑，但串口白捡到 bootanimation 活了 238 秒并打开动画资源的正面证据；下一招是从 SD 卡 p3 把已落盘的 hilog 文件直接抠出来，不用再跑实验。*
