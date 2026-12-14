# 服务器侧镜像：`~/oh-l2`

本地 `OH-L2/` 只有报告、补丁副本和少量分析脚本；
**完整环境（DTB、initramfs、日志、反汇编、cfg 全集）在服务器上**，统一收在 `~/oh-l2/`。

生成时间：2026-12-07　｜　总计约 **83 MB**

---

## 一、目录内容

| 子目录 | 文件数 | 大小 | 内容 |
|---|---:|---:|---|
| `patch/` | 1 | 17 M | `06_compress_pr_noalloc.bin` |
| `dtb/` | 3 | 88 K | `factory_big_1561.dtb`（OH 用）、`camera_big_1561.dtb`、`camera_big_1575.dtb` |
| `initramfs/` | 8 | 35 M | `ohram10–17.cpio.gz`；**17 = 最新**（samgr 双补丁 + /data 骨架预建） |
| `initramfs-src/` | — | — | initramfs 源码树（`init.sh`、`datadirs.txt` 等） |
| `analysis/` | 12 | — | `samgr` / `samgr.patched` / `init` / `sa_main` / `libselinuxadp.z.so` / `libbegetutil.z.so` / `policy.31` / `foundation.json`，以及 `samgr.dis`、`init.dis` |
| `cfgs/` | 137 | — | 从 `system.img` 抽出的全部 `system/etc/init/*.cfg` |
| `data/` | 1 | 8 K | `datadirs.txt`（从 cfg 推出的 120 个 `/data` 父目录） |
| `kernel/` | 2 | 120 K | `selinux.config-delta`、`config.before-selinux` |
| `logs/` | 6 | 7.4 M | 关键轮次的串口日志 |
| `scripts/` | 16 | 64 K | 所有跑过的启动/实验脚本 |

## 二、不在镜像里、但必须知道的

| 东西 | 位置 | 说明 |
|---|---|---|
| 带 SELinux 的内核 | `~/e1p/src/arch/arm64/boot/Image` | 14,475,272 B；留在内核树里以复用 E1′ 构建流程 |
| 内核源码树 | `~/e1p/src/` | 已含 binder/ashmem 补丁 + 本次 SELinux 配置 |
| OH 系统镜像 | `~/oh-emu/sd/sd3.img` | 8 GiB 三分区卡（p1 system / p2 vendor / p3 data） |
| OH 原始镜像 | `~/oh-emu/ohos-r8/ohos-arm64-desktop/images/` | system/vendor/userdata |
| 模拟器 | `~/s5m2-emulator/` | 已加 `S5M2_HIDRAM`（`0x5_` 段 backing，用于测 8 GiB 假值区） |
| 内核原始配置备份 | `~/oh-l2/kernel/config.before-selinux` | 开启 SELinux 前的 `.config` |

## 三、日志对照表

| 日志 | 对应实验 | 关键结论 |
|---|---|---|
| `oh-sel.log` | 首次开 SELinux | `setcon` 归零、`ServiceExec` 431 次、samgr 运行 |
| `oh-sc.log` | + samgr token 类型补丁 | `PERMISSION DENIED` 914 → 0 |
| `oh-sg.log` | + ServiceChecker 补丁 | `selinux permission denied` → 0 |
| `oh-sd.log` | + /data 骨架预建 | mkdir ENOENT 大幅下降；foundation 仍 exit 0 |
| `oh-ps.log` | 进程快照尝试（未成功） | — |
| `oh-big2.log` | OH 在大内存上跑 450 s | `Memory: 1526960K/1598464K` |

## 四、同步回本地

```powershell
./sync.ps1 -SshHost <主机> -SshUser <账号> -KeyPath <私钥路径>
```

默认拉到 `./mirror/`。脚本不写死任何凭据。

## 五、清理提示

服务器上的 `/tmp` 里可能还留着同批中间文件（`ohram1*.cpio.gz`、`big*.dtb`、
`oh-*.log`、`noalloc.bin` 等）。它们已经复制进 `~/oh-l2/`，`/tmp` 里的可以删。
