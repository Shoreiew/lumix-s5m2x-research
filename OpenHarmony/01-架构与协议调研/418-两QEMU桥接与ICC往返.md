# 418 · 两 QEMU 桥接与 ICC 端到端往返

> 2026-12-05｜对象：`<server>`（Debian 13，24 核 / 62 GB）上的 s5m2 QEMU + OpenHarmony r8｜代码 `~/oh-emu/bridge/`｜只改模拟器，不碰真机、不删服务器原有文件、不上传｜◆直证 ◇推断 ○未验证｜不含公网地址、账号、口令、密钥、序列号。

## 〇 结论（7 条）

1. ◆ **阶段 1 打通**：`slram2` 窗口 + `-device loader` 把静态 aarch64 程序放进 guest 物理内存，guest 从 `/dev/mtdblock2` 拷出、`chmod`、执行。实测 `hello from host: pid=78 uid=0`。
2. ◆ **阶段 2 半通**：shim 能 `open /dev/icc1`、`ioctl(0x5c02)`、`write` 40 B（驱动返回 **32** = 载荷长）；`read` 在 300 ms 后固定 `-1 ENODATA(61)`。unit 1–4 × type 路由位 `0x0001/0x4001/0x8001/0xc001` 全扫，**零回包**。
3. ◆ **阶段 3a 打通**：宿主 Python ↔ QEMU socket chardev ↔ 第二 UART ↔ shim 双向帧通路成立。`0x7e01` ping 收 `0x7e02 "PONG:4"`（14 B），`0x8001` 收 `0x80ff` 状态帧（40 B），8 B 头均合法。
4. ◆ **没拿到真 ICC 回包**：模拟器无 ICC 硬件/中断模型（`s5m2.c` 里 `icc` 0 命中），驱动 RX **只由中断处理函数唤醒**（§②）——这是“一帧 ICC 往返”的唯一硬卡点。
5. ◆ **8 B 头两个字节序面**：设备边界（`/dev/iccN`）是 **native 小端**（`libiefwcpu.so` 直接 `strh/str` 后 `write`），大端头被驱动 `EINVAL`；`transport_icc.py` 的 `>HHI` 只适用于桥接帧，不能直接写 `/dev/iccN`。
6. ◆ **第二 UART 三个坑**：DTB `index` 是**逻辑端口号**（0,1），填硬件号 7 会让 `uart_add_one_port` 失败并把内核打崩；机器模型只给 index 1 挂 chardev；UART TX 模型**丢 0x00** 且 LF→CRLF，桥 UART 必须字节透明。
7. ○ **阶段 3b 未做**：真 OH 要 290 s 启动、镜像内无现成 ICC 客户端；本轮用宿主客户端替代（任务书允许的 3a）。

## ① 判据与结果

| 阶段 | 动手前写下的判据 | 结果 |
|---|---|---|
| 1 | guest 里执行自己的程序并打印 `hello from host` | ◆ 达成 |
| 2 | UART 帧写进 `/dev/icc1` 并读回包；失败给出每步 errno | ◇ 写收 32 B、读 `ENODATA`，errno 全记录 |
| 3a | 宿主打印“发出 X 字节 → 收到 Y 字节”，Y 的 8 B 头自洽 | ◆ 达成（12→14、40→40） |
| 3b | 真 OH `virtio-serial` 发 `0x8001` 收到回包 | ○ 未做 |

## ② 阶段 0：先读代码

**ICC 驱动**（`iefwcpuiccdrv.ko`，30,872 B，符号未剥）：

- `file_operations`：read=`0x1d24`、write=`0x1bcc`、ioctl=`0x1944`、open=`0x16c8`、release=`0x1810`。
- ioctl 只做参数存取：`0x5c01` 把用户 `int` 存到 `file->private_data+4`，`0x5c02` 存到 `+8`，返回 0（◆ 0x1944–0x1a4c）。**等待在 read/write 里**。
- `Cpu_Iccdrv_ReadWait(unit, timeout)` 先查本地接收链表；空则 `schedule_timeout(timeout)` 睡等待队列，**只有中断处理里的 `Cpu_Iccdrv_DoReceiveData` 会唤醒**（◆ 0x1e54–0x1fb4）。
- write：按 `type & 0xc000` 选目标 CPU，按 24 B 描述符表找 ring 写入；返回 **payload 长度**（◆ 0x9c 起，实测 32/40）。
- ioremap 窗口 `0x4_00040000`（+0xac0），另有 24 B 步长的 `iccdrv_iomap` 表；整块在 RAM 里，不是 MMIO 寄存器（◆ init 0x1ff8）。

**QEMU 机器模型**：`grep -i icc emulator/qemu/s5m2.c` = 0；只有 IPCU doorbell（`0xD150000`）与 `snrtos` 区 ⇒ ICC 的“对端+中断”完全没建模（◆）。

**UART 模型**（`s5m2_uart_write`）：`if (s->console && c)` —— **c==0 直接丢**，且 `\n` 无条件转 `\r\n`。桥帧的全零头会被吃掉（◆，阶段 3 首跑即被坑）。

## ③ 阶段 1：注入并执行

**手段评估**（◆）：无 9p/virtio-blk，`--sd-image` 不产生 `/dev/mmcblk*`；`/tmp` 在 `init=/bin/sh` 下**只读**；`/bin/chmod`、`/bin/cp`、`/bin/tar` 都是指向 `/mnt/rfs2/...` 的 symlink，**不挂 rfs2 全 ENOENT**；`ld.so` 跑静态 ELF 段错误（139）。

**方法**：用内核已有的 `slram` 加第三个窗口，再用 QEMU `loader` 预置文件：

```text
append:  slram2,0x40E000000,+0x00400000
qemu:    -device loader,file=<静态程序>,addr=0x40E000000,force-raw=on
```

地址 ◆：Linux `mem=160M` 的 System RAM 是 `0x403880000–0x40d87ffff`（`/proc/iomem`），RTOS 从 `0x40F300000` 起；`0x40E000000` 在两者之间且在 QEMU `-m 256M` RAM 内。

guest 侧（`stage1c.sh`）：

```sh
mount -t proc proc /proc; mount -t tmpfs tmpfs /tmp
mount -t squashfs -o ro /dev/mtdblock1 /mnt/rfs2
cat /dev/mtdblock2 > /tmp/hello; /bin/chmod 755 /tmp/hello; /tmp/hello
```

◆ 输出：`hello from host: pid=78 uid=0`。

## ④ 阶段 2：最小 ICC shim

**协议转换**（`s5m2_icc_shim.c`，静态 aarch64，706 KB）：

```text
宿主/OH --[UART: BE u16 type|u16 pad|u32 len|payload]--> shim
shim    --[/dev/icc1: native LE 同结构, payload<=128]--> ICC 驱动
```

每步 `dprintf` 到 `/dev/console` 并追加 `/tmp/shim.log`。另设纯桥 ping：`0x7e01 → 0x7e02 "PONG:<n>"`，把“桥通”和“ICC 通”分开判。

**ICC 探测**（`iccprobe` + `strace`，◆）：

```text
open("/dev/icc1", O_RDWR)                = 3
ioctl(3, _IOC(0,0x5c,0x2,0), &timeout)   = 0
write(3, "\1\200\0\0 \0\0\0AAAA...", 40) = 32          # LE 头被接受
write(3, "\200\1\0\0\0\0\0 AAAA...", 40) = -1 EINVAL    # BE 头被拒
ioctl(3, _IOC(0,0x5c,0x1,0), &timeout)   = 0
read(3, buf, 160)                        = -1 ENODATA (61)
```

`read` 耗时随 timeout 走：300 ms 设置实测 303–323 ms（◆），等待语义与 399 的 `0x5c01=WAIT_RX` 一致，**不是立刻返回**。

**扫描**（`iccsweep`，◆）：unit 1/2/3/4 × type `0x0001/0x4001/0x8001/0xc001` 共 16 组，`write` 除 `0x0001`（路由位与 unit 不匹配，-1）外均返回 16，`read` **全部** `-1 ENODATA(61)`，耗时 316–319 ms。

**判断**：写真的进了驱动和共享内存；无回包是因为 RX 等待队列永不唤醒——ICC 中断没模型，RTOS 侧也没有 NETMW（408 已证 `--full` 下 nwa 立刻 ASSERT）。shim 因此对 `0x8001` 回 `0x80ff` + ASCII 原因，**不伪造成功**。

## ⑤ 阶段 3：端到端往返

**拓扑（3a）**：`host_bridge.py → unix socket → QEMU s5m2 → 第二 UART ttyUSI1 → shim → /dev/icc1（无对端）`。

**改造**（`qemu-418.patch`，40 行；备份 `s5m2.c.bak-418*`）：

1. `s5m2_create_uarts()`：`if (i == 7) qdev_prop_set_chr(dev, "chardev", serial_hd(1));`
2. `s5m2_uart_write()`：index 7 设 `raw=true`，不丢 `0x00`、不转 CRLF；index 1 不变。
3. DTB：复制 `work/dtb/s5m2-1cpu.dtb` → `s5m2-bridge1.dtb`，`fdtput -t x ... /soc/usio_uart@e700070 index 1`。

◆ **`index` 的坑**：先填 `7`（硬件实例号）→ `Adding port failed: -22` → 失败路径内核 Oops（`loop_init`→`get_device_parent` 空指针）→ panic；改 `1` 后正常 probe 成 `ttyUSI1 at MMIO 0xe700070 (irq = 12)`。⇒ `index` 是**逻辑端口号**，不是 UART 编号。

**s5m2 侧完整命令行**（`run.sh --full --dtb ... --qemu-args ...` 展开后，◆ 实测）：

```text
$QEMU -M s5m2 -m 256M -smp 4 -display none \
 -chardev stdio,id=s5m2-console,logfile=$LOG,logappend=on -serial chardev:s5m2-console \
 -kernel artifacts/ram/kernel_13.8mb.bin -dtb work/dtb/s5m2-bridge1.dtb \
 -append "root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000,slram2,0x40E000000,+0x00400000 rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M init=/bin/sh" \
 -device loader,file=artifacts/ram/rfs1.image,addr=0x4012a0000,force-raw=on \
 -device loader,file=artifacts/ram/rfs2.image,addr=0x4016a0000,force-raw=on \
 -device loader,file=$HOME/oh-emu/bridge/s5m2-icc-shim,addr=0x40E000000,force-raw=on \
 -no-reboot \
 -chardev socket,id=br0,path=/tmp/s5m2-bridge.sock,server=on,wait=off -serial chardev:br0
```

**宿主侧结果**（◆，`host_bridge.py`）：

```text
HOST: sent 12 bytes: type=0x7e01 len=4 payload=b'PING'
HOST: recv 14 bytes: type=0x7e02 pad=0 len=6 payload=b'PONG:4'        -> HEADER-OK
HOST: sent 40 bytes: type=0x8001 len=32 payload=b'AAAA...'
HOST: recv 40 bytes: type=0x80ff pad=0 len=32 payload=b'ICC_NO_REPLY read rc=-1 errno=61'
HOST: sent 40 bytes: type=0x8001 len=32 payload=b'BBBB...'
HOST: recv 40 bytes: type=0x80ff pad=0 len=32 payload=b'ICC_NO_REPLY read rc=-1 errno=61'
```

⇒ **帧级一帧往返拿到了**（12→14、40→40，8 B 头自洽）；**ICC 级一帧往返没拿到**，回的是 shim 生成的状态帧。

**OH 侧（3b，○ 未执行）**：在 408 §4.3 的 OH 命令追加 `-device virtio-serial-pci,id=vser0 -chardev socket,id=ohs5,host=127.0.0.1,port=4444,server=on,wait=off -device virtserialport,chardev=ohs5,name=oh-s5m2`；s5m2 侧 socket 改 `server=off`。未做原因：OH 到 launcher 约 290 s，且 r8 镜像内没有可执行的 ICC 客户端；在 OH 里落客户端需额外 HAP/NAPI 工程（○ 未验证）。

## ⑥ 复现

```bash
cd ~/s5m2-emulator/emulator        # 按 qemu-418.patch 改两处后
./build.sh
cd ~/oh-emu/bridge
aarch64-linux-gnu-gcc -static -O2 -o s5m2-icc-shim s5m2_icc_shim.c
./stage1c.sh      # 期望 hello from host: pid=.. uid=0
./stage2sweep.sh  # 16 组全部 read=-1 errno=61
./stage3d.sh      # 期望 ping 0x7e02、ICC 0x80ff
```

## ⑦ 卡点与下一步

1. **硬卡点（◆）**：ICC 无对端。要真回包有三条路：
   - (a) 给 QEMU 加 **ICC 回环模型**：在 `0x4_00040000` 窗口抓 Linux 的 TX 描述符，把载荷写回 RX ring 并拉一根 GIC SPI。需先从驱动逆出 ring 布局与 IRQ 号（本报告只到“结构 + ioremap 基址”，未做）。
   - (b) guest 里做**内核模块级 peer**（直接操作 ring + `__wake_up`），需要内核头文件，现有 rootfs 没有。
   - (c) 让 RTOS 真正跑到 NETMW 服务（408 的 `--full` 下 nwa 立刻 ASSERT，短期不现实）。
2. **OH 侧**：`transport_icc.py` 的 `>HHI` 与设备边界小端不一致（◆）。OH 直接替代 Linux 跑真机时必须改 native LE；只做桥接客户端则保持 BE 由 shim 转换。
3. **可复用产物**：shim 的“UART 帧 ↔ `/dev/iccN`”分层、`slram2` 注入法、桥 UART 字节透明补丁，可直接给后续 ICSM/exmem 用。

## ⑧ 边界

- 只改模拟器（QEMU 机器模型 + 一份 DTB 副本），未接触真机；未上传；未删服务器原有文件；新增仅 `~/oh-emu/bridge/` 4 MB 与 QEMU 增量编译产物（<5 GB）。
- 改动前已备份：`s5m2.c.bak-418`、`s5m2.c.bak-418b`。
- 所有 QEMU 已停（`pgrep qemu-system` 为空）。