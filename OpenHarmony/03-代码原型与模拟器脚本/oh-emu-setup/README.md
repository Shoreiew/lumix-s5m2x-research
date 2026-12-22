# ~/oh-emu — OpenHarmony 6.1 aarch64 QEMU 试验环境

2026-12-05 建立。只新增文件，未删改服务器上任何现有资产。

## 资产

| 路径 | 内容 |
|---|---|
| `images/ohos-arm64-desktop-r8.tar.zst` | 626,754,457 B；SHA-256 `5787a495…466aa679` |
| `ohos-r8/ohos-arm64-desktop/` | 解包后的 9 个镜像 + 启动脚本（4.7 GB） |
| `ohos-r8/ohos-arm64-desktop/state/` | 首次启动生成的可写副本（约 1.5 GB） |
| `logs/oh-boot.log` | OH 串口启动日志（含 launcher / hdcd 里程碑） |
| `logs/download.log` | 下载与校验记录 |
| `sd-photo.raw` | 4 GiB 稀疏 FAT32 测试卡（216 KB 实际占用） |

镜像来源（第三方预编译，非官方签名）：
`https://gitcode.com/zestylemon/ohos-qemu-images` — `qemu_arm64_linux_full @ OpenHarmony 6.1-Release`，r8。
guest 内实测版本字符串：`compileSdkVersion 6.1.0.31`、API 23、`OpenHarmony NEXT`。

## 用法

```sh
# 只打印 QEMU 命令行，不启动
./run-oh.sh --dry-run

# 启动 OH（无显示，串口日志到 stdout；Ctrl-A x 退出）
./run-oh.sh

# s5m2：交互 root shell（init=/bin/sh）
./s5m2-shell.sh
# 进入后：
#   mount -t proc proc /proc
#   mount -t squashfs -o ro /dev/mtdblock1 /mnt/rfs2
#   /lib/ld-linux-aarch64.so.1 --library-path /mnt/rfs2/lib:/lib /mnt/rfs2/bin/ps.procps

# s5m2：非交互采集设备/进程/finit 证据
./s5m2-probe.sh
```

## 已知边界

- `run-oh.sh` 默认 4 vCPU / 4 GB / TCG；启动到 launcher 约 290 s（x86 主机无 KVM）。
- OH 镜像没有预置 getty，本次未取得交互 shell；用 launcher 进程 + hdcd:5555 判启动成功。
- s5m2 `--full` 只到 runlevel 5，`/dev` 只读导致 `/dev/pts`、`/dev/initctl` 建不出来；finit 提前退出，psm/dfs/usbd/link/lvdp 不启动，nwa 断言。
- s5m2 `--sd-image` 参数存在，但 `--full` 下 guest 不枚举 mmcblk；不要把它当 `--full` 的文件通道。
- 不写公网地址、账号、口令、密钥；本目录脚本不含这些内容。
