# 399 · Linux→RTOS 跨核协议规格与 OH 重写清单

> 对象：DC-S5M2X（MC8223X）｜输入：`work\alldiff\rootfs\v21_r1_x\usr\pvc\bin`（38 个文件）+ `v21_r0_x`/`rootfs0` 的 `nwa`/`dfs` + `rootfs0` 的库与 `.ko`｜只读静态分析，未碰相机、未改其他文件、未上传｜◆直证 ◇合理推断 ○未验证｜不含密钥/序列号/公网地址/口令/敏感机型内容。

## 〇 结论（先看这 9 条）

1. ◆ **跨核不是一条总线，是四层并存**：ICC 邮箱（`/dev/icc1..3`，8 B 头 + ≤128 B 载荷）＋ ICSM 共享块（`/dev/icsm` + `/dev/mem` mmap，32 B 描述符）＋ `/dev/exmem` 物理内存映射（`/dev/exmem`，可带 cache flush ioctl）＋ 进程间 Unix socket 分发。
2. ◆ **ICC 单元是硬分配**：`nwa`=unit 1、`usbd`=unit 2、`uha`=unit 3；写消息的类型字段分别为 `0x8001`、`0x1`、`0x2`。依据见 §3.1。
3. ◆ **ICSM 是“分配块 + 拿物理地址 + mmap”三段式**：`0x40085d03`（分配）→ `0xc0205d01`（取 32 B 块）→ `0x40205d02`（释放）；数据面用 `/dev/mem` 映射物理地址，**不是** `read/write`。
4. ◆ **`lvdp` = Live View Data Player（网络实时取景），不是显示驱动**：数据面是 `/dev/exmem` 环形记录（172 B/条）＋ Unix socket 事件 ＋ `mq_jpeg`/`mq_audio`；全库**没有** ioctl、没有 `/dev/fb`、没有 DISP 字样。
5. ◆ **`frameio` 不是帧 I/O，是 Frame.io 云上传客户端**（`api.frame.io`、OAuth device flow、`/v2/assets`、`image/jpeg`、WebSocket）；`picm` 是 Picmate 云服务。两者都**不碰 RTOS**。
6. ◆ **LCD/EVF 取景不经过 `lvdp`**：Linux 侧无 DRM/fb，DISP ch1 由 RTOS 直接驱动 960×640 面板（387:107、397:23/75）。`lvdp` 只服务手机/网页的网络实时取景。
7. ◆ **172 B 记录里 `lvdp` 只解释 12 B 控制头**：`+0` flags、`+4` Pts（大端）、`+8` 哨兵 `0xA0000000`；`+0xC..+0xAB` 的 160 B 帧信息是**逐字节透传**，`lvdp` 内无 width/height/stride 解析代码 ⇒ 取景左半若出现在**网络**实时取景，病灶在 160 B 的产出端或客户端；若只出现在 **LCD/EVF**，病灶在 RTOS DISP 上游预览缓冲（397 六段空白第一段）。
8. ◇ **帧的产出端是 RTOS 的 NETMW/wlv**（`03_program.bin.str` 有 `NETMW_start_wlv`/`Netmw_nlw_nwa_if_wlv_mjpeg_stream_exit` 等），Linux 侧代理是 `nwa`（ICC unit 1 + ICSM）；`lvdp` 只负责把收到的 56 B+160 B 帧信息转存进环记录并转发网络。
9. **OH 重写清单 14 项，其中 5 项为阻塞项**（USB gadget、USB host、显示、电源、更新），另有 1 项条件阻塞（实时取景 160 B 规格）。

## ① 证据边界（必须先说）

- 全部 36 个 ELF 均为 **AArch64、ET_EXEC、动态链接、已 strip**（`.symtab=0`，只剩 `.dynsym`）；`.ko` 反而**带完整 `.symtab`**，所以驱动侧能读符号、用户态只能靠 PLT/字符串/调用点。
- `v21_r1_x\usr\pvc\bin` 实际是 **38 个文件（36 ELF + `ICC_Test_Config.sh` + `frameio_root_certs.cer`）**；任务书点名的 `dfs`、`nwa` **不在其中**。`v21_r0_x` 有二者但其余 36 个是 0 字节占位，故 `dfs`/`nwa` 取 `v21_r0_x`（同 V2.1 家族），库取 `rootfs0`（V2.7）。版本差异已在此声明，跨版本结论一律降一级。
- 所有“文件偏移”对用户态二进制 = 指令/字符串在文件中的偏移；`libiefwcpu.so`/`libpvc.so` 的 `.text` 文件偏移等于 VA，可直接引用地址。
- 387 的 19 个用户态二进制按 V2.7 统计（`psm` 692,328 B），与本报告的 V2.1 `psm` 647,032 B 不同版本；进程角色一致，字节级结论不跨版本套用。

## ② 清单（38 个文件）

| 二进制 | 大小 | SHA256 前16 | 作用（一句话） | 与 RTOS 服务交互 | 证据 |
|---|---:|---|---|---|---|
| psm | 647032 | F9C3C602848C0E0C | 相机控制/HTTP/事件中枢 | 经 `nwa` 事件、`lvdp`、云进程间接 | 16 个 `/tmp/unix_sockstream*`；`pvc_mem_*` 导入 |
| dfs | 481832 | 882F9FD2E723335A | SD/exFAT 存储服务 | 无直接 RTOS；`/dev/sdd0/1` | dfs 0x6e738、0x74370 |
| link | 220976 | 0C87B3197E53A0CF | Wi-Fi 管理/驱动加载 | 无；`wlan.ko` | link 串 `/dev/exmem`；`NETUTIL_WiFiDrvLoad` 导入 |
| frameio | 68248 | 83286CEC53CCA027 | Frame.io 云上传 | **无** | 0xd5f8 API、0xeb78 `api.frame.io` |
| picm | 64496 | D9CAAED9DAA8A207 | Picmate 云相册 | **无** | 0xd230 `lumixclub.picmate.jp` |
| lvdp | 55944 | 6D6DBAD0C7736D4E | 网络实时取景数据面 | **是**：`/dev/exmem` 环 | 0xbd20、0xc2a0、0xc378 |
| usbd | 44096 | D99DDDF765309947 | USB device gadget | **是**：ICC unit 2 | usbd 0x2494、0x2578 |
| uha | 10328 | FB829E4FCD35CAF1 | USB host | **是**：ICC unit 3 | uha 0x13f8、0x1458 |
| ua | 39288 | 78DEA6DE43446C4E | USB 大容量存储后端 p1 | 无；DFSLib→dfs | `/dev/g_ms`、`/dev/scullp0` |
| ua_p2 | 62376 | 93A0B56E09C9AEB0 | 同上 p2 | 无 | `/dev/g_ms_p2` |
| ptpip | 39520 | 72CFC35D3CFC2B4F | PTP over IP | 无 | psm socket |
| rtsp | 60352 | FE61FBD5FC42180D | RTSP 服务 | 无 | psm/rtp socket |
| rtp | 138120 | 731A09C18CBF9A4A | RTP 打包 | 无 | psm/rtsp socket |
| rtmp | 31320 | 51294D3CB91CC324 | RTMP 推流 | 间接（`/dev/exmem`） | 串 `/dev/exmem` |
| dlna | 992736 | 1437078937C24037 | DLNA 服务 | 间接 | psm socket、`/dev/exmem` |
| nws | 10472 | 48B9D058E2D15501 | 网络设置/统计 | 间接 | `/dev/mem`、多个 socket |
| net | 6208 | E49235D72487F43B | 网络进程启动器（fork） | 无 | 串 `fork exec = %s` |
| nwa | 18912 | 7B6625FA9FF9D4F0 | 网络代理/RTOS 网关 | **是**：ICC unit 1 + ICSM | nwa 0x2f50、0x3000、0x3058 |
| linuxutil | 14600 | 4C21296CE6B900EC | AES/PBKDF2 证书工具 | 无 | `EVP_aes_256_cbc` |
| bt | 118432 | 04104C4395474804 | 蓝牙栈 | 无 | `/dev/ttyUSI0`、nwa socket |
| btapp | 409216 | E89A30D234938E74 | BT HAL 应用 | 无 | `hw_get_module` |
| btconfig | 116856 | 38A8216A8E027DEE | BT 配置 CLI | 无 | `btconfig ... /dev/*tty*` |
| Btdiag | 48064 | 2F1A45A6F8C1C8BA | BT 诊断 | 无 | `Btdiag ... PORT=2390` |
| btproperty | 18656 | 4257443071B28A33 | BT property 服务 | 无 | — |
| CpuTest | 23272 | ABAAA6C4511B70AB | ICC/ICSM 测试 | **是** | `CPU_Icc_*`/`CPU_Icsm_*` |
| CpuTestIF | 10768 | 94EB0E013DB9F2AC | ICC 接口测试 | **是** | 同上 |
| devmem3 | 10264 | 128E61A8704D4EA9 | `/dev/exmem` 读写 | 间接 | `/dev/exmem` |
| devmem3_ioctl | 27080 | 86F54134C9FA6870 | `/dev/exmem` ioctl 测试 | 间接 | 同上 |
| ipdiagDup | 10336 | 6FAA127984CCC401 | IP 诊断 | 无 | socket |
| myftm | 117472 | E6F767E0D8D3A36D | Wi-Fi FTM 测试 | 无 | `libnl` |
| myMsleep | 6064 | 984A69A959D18785 | 测试桩 | 无 | — |
| mySleep | 6064 | CB383AEBAF7C6A96 | 测试桩 | 无 | — |
| myTouch | 6064 | 8C261C1F35BA37FA | 触摸测试桩 | 无 | — |
| xhdmac_drv_test | 18488 | 7BF6650DF75CCDE7 | DMA 驱动测试 | 无 | `/dev/xdmac` |
| hostapd | 1130504 | BF13CA765363E6FD | AP 模式 | 无 | — |
| hostapd_cli | 64064 | 4B3F2ACEF5859B4D | hostapd 客户端 | 无 | — |
| wpa_supplicant | 2068856 | 5CAE37C3DE8DADD4 | Wi-Fi 认证 | 无 | — |
| wpa_cli | 113352 | 5BC74AB6D8018C6B | wpa 客户端 | 无 | — |
| ICC_Test_Config.sh | 1201 | BC7BD8D953139DD4 | ICC/ICSM 装载脚本 | 是（测试） | `/tmp/ipcu/N.q` |
| frameio_root_certs.cer | 1672 | B3C1EA9D1D778E45 | Frame.io 根证书 | 无 | PEM |

## ③ 每个进程的通信机制

### 3.1 ICC（`libiefwcpu.so`，全库已还原）

- **设备**：`open("/dev/icc%d", O_RDWR)`，unit 取 1..6；`CPU_Icc_Open` 先把入参 `& 0xFFFF3FFF`（清 bit14/15）再校验。调用方用 `0xFFFFC00n` 传“标志＋unit”，所以 `-0x3fff`=unit1、`-0x3ffe`=unit2、`-0x3ffd`=unit3（◆ libiefwcpu 0x10f0-0x11f8；nwa 0x2f50、usbd 0x2494、uha 0x13f8）。
- **写**：`CPU_Icc_Write(fd, u16 type, void *buf, int len, int timeout)`。校验 `len≤128` 且 `len+8≤0x88`；在栈上建 **8 B 头**：`+0 u16 type`、`+4 u32 len`，payload 从 `+8`；先 `ioctl(fd,0x5c02,&timeout)` 等待发送窗口，再 `write(fd, hdr, len+8)`（◆ libiefwcpu 0x126c-0x1478，头构造 0x130c-0x1348，ioctl 0x1378）。
- **读**：`CPU_Icc_Read(fd, void *buf, int len, int timeout)`。先 `pthread_mutex_trylock`（忙→`-3`），`ioctl(fd,0x5c01,&timeout)` 等数据，再 `read(fd,buf,len)`；**读不到 8 B 头**（头被驱动剥掉）（◆ 0x147c-0x15f4，ioctl 0x1518）。
- **ioctl 号**：`0x5c01`/`0x5c02` 是 `_IO(0x5c,1/2)`（无 size/dir 位），不是标准 `_IOC`。语义按调用顺序判为“等 RX / 等 TX”，◇（驱动 `iefwcpuiccdrv.ko` 的 `.text` 中未直接搜到 0x5c01 常量，符合 `_IO` 只比 nr 的写法）。
- **超时/错误映射**（◇，按 errno 反推）：`EINVAL→-1`、`EBUSY→-3`、`ENOMEM→-4`、`EIO→-5`、`ENOBUFS→-6`、`ENODATA→-7`、`EPERM→-8`。
- **消息类型**：nwa 写 `0x8001`、32 B 固定结构 `{u16 cmd; u32 arg1; u64 arg2; u32 arg3}`（◆ nwa 0x3000-0x3058、0x3058-0x30a4）；usbd 写 `0x1`、uha 写 `0x2`（◆ usbd 0x2578、uha 0x1458）。
- **阻塞模型**：阻塞式 `read`/`write` + 外部 `select`/线程；`nwa` 有独立 `nwa_recv_thread`（◆ nwa 串 0x34f0）。

### 3.2 ICSM（`libiefwcpu.so`，共享块）

- `CPU_Icsm_Open(ctx)` 打开三个 fd：`/dev/icsm`、`/dev/mem`、`/dev/mem`（后者 `O_SYNC`）；ctx 布局 `+0 fd_mem、+4 fd_mem_sync、+8 fd_icsm`（◆ 0x1698-0x178c）。
- `CPU_Icsm_GetBlock(ctx, blk, u16 id, int len)`：`id≤1`；`ioctl(fd_icsm,0x40085d03,&{u16 id;u32 len})` 分配 → `ioctl(fd_icsm,0xc0205d01,blk)` 取块（◆ 0x1840-0x19e0，0x18e8/0x1950）。
- `CPU_Icsm_FreeBlock`：`ioctl(fd_icsm,0x40205d02,blk)`（◆ 0x19e4-0x1a94）。
- **32 B 块描述符**（◆ 0x1a98-0x1d98）：`+0x00 u16 id`、`+0x08 u64 物理地址`、`+0x10 u32 长度`、`+0x14 u32 方向`、`+0x18 u64 用户虚拟地址`。
- `CPU_Icsm_MemoryMap(ctx, blk, int dir)`：`mmap(NULL, len+页内偏移, PROT_READ|WRITE, MAP_SHARED, dir<0?fd_mem:fd_mem_sync, PA&~0xfff)`，结果 `blk->va=map+(PA&0xfff)`（◆ 0x1a98-0x1bb8）。
- `CPU_Initialize(bool force)`：`mmap` 控制页 `0x400100000`（每 unit 1 字节状态，`+4` 置 3）与 `0x400102000`（`+3` 置 3），`force` 时强写（◆ 0x1d98-0x1f00）。

### 3.3 各进程一览

| 进程 | 设备/内存 | ioctl | 对端 | 模型 |
|---|---|---|---|---|
| nwa | `/dev/icc1`、`/dev/icsm`、`/dev/mem`、`/dev/exmem` | 0x5c01/0x5c02 + ICSM 3 个 | RTOS NETMW；`/tmp/unix_sockstream_nwa` | 阻塞读线程 + 事件分发 |
| usbd | `/dev/icc2`、`/dev/g_ms`、`/dev/usb_mem`、`/dev/ttyGS` | 0x5c01/0x5c02 | RTOS USB device | 阻塞 + select |
| uha | `/dev/icc3`、`/dev/uhadev` | 0x5c01/0x5c02 | RTOS USB host | 阻塞 |
| psm | `/dev/exmem` | 0x7003（cache flush） | 16 个 Unix socket | epoll/select + 线程池 |
| lvdp | `/dev/exmem` | **无** | psm、mq、UDP/TCP | select + timer + 轮询 |
| picm/frameio | `/dev/exmem` | 无 | psm | select + 线程 |
| dfs | `/dev/sdd0/1`、`/dev/exmem` | sdd 私有（未枚举） | libDFSLib socket | poll/线程 |
| ua/ua_p2 | `/dev/g_ms(_p2)`、`/dev/scullp0` | DFSLib ioctl | dfs | SysV msg |
| nws | `/dev/mem` | — | 多个 socket | 轮询 |
| 其余网络进程 | 无 | — | TCP/UDP + psm socket | select/epoll |

> ◇ 说明：`psm` 不导入任何 `CPU_Icc_*`/`CPU_Icsm_*`，只导入 `pvc_mem_*`；它拿到 RTOS 事件靠 `nwa` 转发，不是直接 ICC。

## ④ ipcufs / ICC / IPCU 三套机制在用户态怎么用

### 4.1 ICC（唯一被生产进程直接使用的邮箱）

- 使用者：`nwa`（unit1）、`usbd`（unit2）、`uha`（unit3）；`CpuTest`/`CpuTestIF` 为测试。
- 消息头 8 B：`u16 type | u16 pad | u32 len`，载荷 ≤128 B；`type` 是“通道/服务号”，不是序号。
- **Seq/ACK**：库层没有 seq/ack 字段（◆ 头里只有 type+len）；可靠性靠 `ioctl` 阻塞 + 驱动本地队列。`nwa` 的 32 B 业务结构里 `u16 cmd/u32 arg1/u64 arg2/u32 arg3` 才是业务序号/参数（◇）。
- 环形容量：ICC 为 16 ring × 128 B（394:66）；库把 `len` 上限卡在 128，与之一致（◆）。

### 4.2 ipcufs（28 B 描述符 + 32 KiB）

- 只在 `modules.builtin` 里出现（`kernel/fs/ipcufs.ko`，builtin）；38 个二进制、5 个库、全部 `.ko` 的字符串里 **0 命中** `ipcufs`，也没有 `mount -t ipcufs` 脚本（◆ 否证）。
- ⇒ **用户态没有 ipcufs 消费者**；如果 RTOS 侧 unit0 的 send7/recv6 真在用，它只可能被内核内某个驱动使用，或当前固件未启用。OH 重写不需要用户态 ipcufs 客户端；需要时再按 28 B 描述符另立驱动。

### 4.3 IPCU（24 箱 × 36 B）

- 生产用户态 **0 使用**：38 个二进制无 `ipcu`/`IPCU` 字符串，无对应 `/dev` 打开；`ICC_Test_Config.sh` 的 `ipcu` 分支只是给 gctest 驱动写 `/tmp/ipcu/0..23.q`（◆ 脚本 67-73 行）。
- ⇒ IPCU 是 RTOS 内部/测试通道，OH 不需要实现客户端；若将来要抓 RTOS 邮箱，只能走 `iefw_cpu_gctestdrv.ko` 的调试口（○ 未验证其生产可用性）。

### 4.4 `/dev/exmem`（第四套，实际数据面）

- `pvc_mem_open(mode)` = `open("/dev/exmem", O_RDWR|O_SYNC|mode)`（◆ libpvc 0x10a8-0x10bc）。
- `pvc_mmap(offset,len,prot=3,flags=1,fd)` = 按页对齐 `offset` 的 `mmap`，返回 `map+(offset&0xfff)`（◆ 0x1058-0x108c）。
- cache flush：`ioctl(fd,0x7003,&{addr,len})`（◆ 0x1488-0x14ac）。
- `pvc_memcpy_to_be/from_be` 只是“打开 exmem→mmap→memcpy→munmap”的封装，**没有字节交换**（◆ 0x1358-0x1484）；`pvc_convaddr_be2nw` 在本库是 4 B 的 `ret` 空实现（◆ libpvc 0x1048）——名字里的 “be” 不要按大端理解。

## ⑤ 四个重点进程

### 5.1 lvdp（Live View Data Player）——最详细

**定位** ◆：网络实时取景的数据面；与 `psm` 用 `/tmp/unix_sockstream_psm_lvdp` 收事件（`NET_EVT_*` 共 17 条，含 10 个 `NET_EVT_FNC_LVDP_*`，lvdp 0xbfb8-0xc1e8），用 `/mq_jpeg`、`/mq_audio` 收帧通知（0xc428/0xc438），把 JPEG/音频经 UDP/TCP 发给客户端。**不导入 ioctl，不打开 `/dev/fb`，无 DISP 字符串**。

**环形缓冲描述符（16 B）** ◆（0xaa28-0xab54）：
`+0 u32 未知（原样存 mgr+0x1c）`、`+4 u32 size`、`+8 u64 PA`。
映射：`open("/dev/exmem",O_RDWR|O_SYNC)` → `mmap(NULL, size+(PA&0xfff), RW, SHARED, fd, PA&~0xfff)`；`mgr` 保存 `+0x08 PA`、`+0x10 逻辑基址`、`+0x18 size`、`+0x20 fd`、`+0x58 页内偏移`、`+0x70 PA`。

**PA 来源** ◇：该 16 B 由事件 payload 的 `+0x10` 传入（VA 0x4026e4 / file 0x26e4 `add x1,x19,#0x10`）；事件从 `psm` 来，`psm` 侧对应 `PsmEvt_LiveViewCopySharedMemory`、`Psm_SharedMemCopyJpeg`、`BkkJpegRequestRead ... be_adr`（psm 串 0x74870/0x773b8/0x68930）。`be_adr` 是 RTOS 侧大端地址，经 `nwa` 的 ICSM 块转成 Linux 可映射 PA。**没有固定资源表**，PA 是运行期下发（◆ 机制／◇ 链路）。

**172 B 帧记录** ◆（0xa3d0、0xa46c、0xa960、0xa5a0）：

| 偏移 | 宽度 | 名称/推断 | 依据 |
|---:|---:|---|---|
| 0x00 | 4 | flags：bit7=Loss，bit6=LastPacket | 0xa5a8 `orr w0,w0,#0x80`；0xa82c `orr w5,w5,#0x40` |
| 0x04 | 4 | Pts（**大端**，90 kHz 时基 ◇） | 0xa58c `rev w0,w0`；0xa59c `rev w1,w20`；0xa5ac `stp` |
| 0x08 | 4 | 哨兵 `0xA0000000`（无效/空记录标记 ◇） | 0xa5a0 `str w22`，w22=`-0x60000000` |
| 0x0C | 160 | 帧信息块（JPEG 头/几何，**透传**） | 0xace4 `memcpy(rec+0xC, buf+0x38, 0xA0)`；0xadd0 iovec `{rec+0xC,0xA0}` |
| 0xAC | — | 记录尾（下一条起点） | 0xa470 `madd idx,#0xac`；0xa968 `add x0,#0xac` |

- 环容量 = `size/172` 条；索引 = `((Pts-basePts)/900) % 条数`（◆ 0xa404-0xa470 的魔数除法）。
- **Pts 步长 900**：若 90 kHz 时基，即 10 ms/条（100 fps 上限），实际 fps 由 `NET_DATA_SETTING_TYPE_LIVEVIEW_JPEG_FPS` 配置（psm 0x8baa8）◇。
- **width/height/stride：○ 未找到**。`lvdp` 全库无 `width/height/stride/pitch` 字符串，代码只对 160 B 做 `memcpy`/`readv`/`sendto`，没有任何字段解析。160 B 内部布局只能靠抓 216 B 报文或 RTOS 侧结构体确认；**不能从 lvdp 反推**。

**谁写这个环**：
- ◆ `lvdp` 自己写 `+0/+4/+8`（LossFlag/LastPacket）并把 160 B 拷进 `+0xC`（0xace4）。
- ◇ 160 B 的来源是 216 B 报文（56 B 头 + 160 B 信息）：`recvfrom(fd,buf,0xD8)`（0xac50）或 `recv(0x16)` 后 `readv({56B},{160B})`（0xad58-0xadec）；发送方不在本 bin 集合内（○）。
- ◇ 真正的帧产出者是 RTOS `NETMW/wlv`：`03_program.bin.str` 第 30898-30906 行有 `NETMW_start_wlv`、`Netmw_nlw_nwa_if_wlv_mjpeg_stream_exit`、`NETMW_stop_wlv`；第 30944-30947 行有 `NETMW_set_wlv_info_audio`/`send_wlv_audio`。Linux 侧代理是 `nwa`（ICC unit1 + ICSM）。
- 与录制/预览的关系：`wlv` = wireless live view，**只服务网络实时取景**；录制走 VCL/编码，LCD/EVF 走 DISP，三者不共用这条 172 B 环（◇ 强，依据 RTOS 模块名 + lvdp 输出端只有网络 socket）。

**生命周期/错误处理** ◆：`open exmem` 失败→返回 3，`mmap` 失败→关 fd 返回 3（0xab30-0xab44）；`RP update failure` 打印后返回 2（file 0x8fa0-0x8fc8）；环记录初始化循环把 `+8` 全填 `0xA0000000`（0xa95c-0xa970）；外层由 `psm` 的 `LVDP ReOpen Start/Complete` 监督（psm 0x94668/0x94638）。

**LCD/EVF 问题（明确回答）** ◆/◇：
**不经过 lvdp。** 判据：① `lvdp` 的 `.dynsym` 里没有 `ioctl`，也没有 `/dev/fb`、`/dev/disp`、DISP/LVDS 字符串；② 它的输出只有 UDP/TCP socket + mq；③ 387:107 明说“Linux 无显示/输入，UI 在 RTOS 的 DISP/HDMI”；④ 397:23/75 明说 DISP ch1 直接驱动 960×640 LCD，且 Linux 无 DRM/KMS。⇒ **LCD/EVF 取景 = RTOS DISP 直接驱动；lvdp 只管手机/网页的实时取景。** 若“左半”只在 LCD/EVF 出现，病灶在 397 的“DISP 上游预览缓冲”（六段空白第一段）；若只在网络实时取景出现，病灶在 160 B 帧信息的产出端或客户端。

### 5.2 psm（相机控制主通道）

- ◆ 中枢：16 个 `/tmp/unix_sockstream_psm_*`（nwa、nws、cgi、dlna、frameio、fugu、inside、lldpd、lvdp、overnat、picmate、rtmp、rtp、rtsp、ustream、ptpip），另有 `pvc_mem_*` 9 次 open/mmap、21 次 `memcpy_from_be/to_be`。
- ◆ 对外 API：对每个子进程是 Unix socket 上的 `NET_EVT_*` 事件（`NET_EVT_FNC_*`/`NET_EVT_DATA_*`，psm 0x883b0-0x8a488）；对 RTOS 是 `exmem` 映射 + 结构化拷贝，不直接 ICC。
- ◆ 共享内存访问：通用封装 0x2b880/0x2b8dc（`pvc_mem_open`→`pvc_mmap`），调用方传 `{offset,len}`；psm 的 9 处映射分别对应 liveview/JPEG/音频/文件等缓冲（◇ 按调用点 VA 0x407208、0x423b00、0x423f84、0x436664、0x4615a4、0x46482c、0x4649d4、0x465030）。
- ◇ 生命周期：`psm` 是分发中枢，`frameio`/`picm` 由 psm 的 fork 体系拉起（子进程自身串 `Start Frameio Process [PID:%d]`、`Start Picmate Process [PID:%d]`）；错误处理为 `perror` + 重启子进程。
- ◇ 风险：`psm` 的 RTOS 命令号/结构体语义**没有**从字符串恢复；字符串只给出事件名和少量字段名，数量级 100+。
- ◇ 与 RTOS 的消息格式：psm 自身无 ICC/ICSM，格式由 `nwa` 的 32 B ICC 消息与 exmem 结构体承载；psm 只做 `memcpy_from_be` 的字段级解释（○ 字段表未还原）。

### 5.3 frameio（不是帧 I/O）

- ◆ Frame.io 云：`https://%s:%d/v2/auth/device/code`、`/v2/auth/token`、`/v2/assets`、`api.frame.io`、`image/jpeg`、WebSocket（`pcurl_ws_*`）；OAuth device flow + presigned PUT。
- ◆ 与 psm：`/tmp/unix_sockstream_psm_frameio`；上传 URL 经 `exmem` 传（串 `pvc_memcpy_from_be of uploadUrl failed` 0xf128），文件数据用 `dataAddr/dataSize`（0xf188）。
- ◆ **不碰 RTOS**；删除它不影响取景/录制，只影响 Frame.io 云上传。
- ◇ 生命周期/错误：由 psm 拉起，常驻；错误串 `Err Handling Frameio[%d]->Net[%d]`、`Invalid Upload State (%d)`，失败重试由上传状态机承担。

### 5.4 picm（Picmate 云相册）

- ◆ 云 API：`lumixclub.picmate.jp` 多环境、`/albums/create`、`/albums/getList`、`/uploads/multipost`、登录/注销/退会/条款/图片列表/下载/上传。
- ◆ 与 psm：`/tmp/unix_sockstream_psm_picmate`；证书 `/tmp/picm_rootca.crt`。
- ◆ 不碰 RTOS；纯云服务。
- ◇ 生命周期/错误：由 psm 拉起；错误串 `Err Handling Picm[%d]->Net[%d]`，登录态/证书缓存于 `/tmp/picm_rootca.crt`，失败按命令返回码回 psm。

## ⑥ OH 侧重写清单（核心产出）

| # | OH 组件 | 替代现有进程 | 必须实现的协议 | 工作量级 | 风险 | 类型 |
|---:|---|---|---|---|---|---|
| 1 | OH IPC core（ICC 客户端） | libiefwcpu ICC | `/dev/iccN` + 0x5c01/0x5c02 + 8 B 头/≤128 B | 2–3 人周 | 中 | 只重写客户端 |
| 2 | OH 共享块管理器 | libiefwcpu ICSM | 3 个 ioctl + 32 B 描述符 + `/dev/mem` mmap | 2–4 人周 | 高（/dev/mem 权限） | 只重写客户端 |
| 3 | exmem/ring 框架 | libpvc + lvdp 环 | `/dev/exmem` open/mmap/0x7003 + 172 B 记录 | 3–4 人周 | 中 | 只重写客户端 |
| 4 | 相机控制服务 | psm | 16 个 socket + 事件码 + exmem 命令块 | 20–30 人月 | 极高（语义缺） | 客户端（需逆向补语义） |
| 5 | 实时取景服务 | lvdp | 172 B 环 + 216 B 报文 + 160 B 帧信息 | 6–10 人月 | 高 | 客户端＋**条件阻塞**（160 B 规格） |
| 6 | USB device | usbd | ICC unit2/type1 + gadget | 8–12 人月 | 高 | **阻塞**（◇ UDC 所有权在 RTOS） |
| 7 | USB host | uha | ICC unit3/type2 + URB | 6–8 人月 | 高 | **阻塞**（◇ 主机控制器归 RTOS） |
| 8 | 存储 | dfs + ua/ua_p2 | libDFSLib + `/dev/sdd*` + exFAT | 6–8 人月 | 中 | 客户端 |
| 9 | Wi-Fi/BT | link/bt/wpa | `wlan.ko`/netlink/HCI | 10–15 人月 | 高 | 客户端（锁 4.19） |
| 10 | 流媒体 | rtsp/rtp/rtmp/dlna/ptpip | RTSP/RTP/RTMP/DLNA/PTP-IP | 8–12 人月 | 中 | 客户端 |
| 11 | 云服务 | picm/frameio | HTTPS/OAuth/WS | 4–6 人月 | 低 | 可砍 |
| 12 | 显示/UI | 无（RTOS DISP） | 无 | — | — | **阻塞**（RTOS 不让显示） |
| 13 | 电源/挂起 | nwa | `NET_EVT_LINUX_SUSPEND` + `/sys/power/state` | 2–3 人周 | 中 | **阻塞**（需 RTOS 配合） |
| 14 | 固件更新 | compress_pr | 无（RTOS 私有） | — | — | **阻塞** |

- **只需重写客户端（RTOS 不动）**：1、2、3、4、8、9、10、11。
- **必须 RTOS 配合改（阻塞项）**：6、7、12、13、14；第 5 项在 160 B 规格拿不到时也是阻塞项。
- 最小可行顺序：1→2→3（先把 ICC/ICSM/exmem 跑通）→4（psm 语义）→5（取景）→8/10；6/7/12 在 RTOS 所有权谈定前不要动。

## ⑦ 静态分析做不到的部分 + 最小验证方法

| 语义 | 为什么静态做不到 | 最小验证 |
|---|---|---|
| 0x5c01/0x5c02 的精确等待条件 | 驱动只按 `_IO` nr 比较，无 timeout 结构符号 | 模拟器 `strace -e ioctl -p $(pidof nwa)`，看阻塞时长与返回 |
| ICSM 块大小/数量/复用 | 分配器在驱动 `.text`，无结构名 | `CpuTest` 在模拟器跑，`strace -e ioctl` 记录 3 个 cmd 的入参 |
| psm 的 RTOS 命令号/结构体 | 字符串只有事件名，无 opcode 表 | `strace -f -e trace=sendto,recvfrom,write` 抓 psm↔nwa，按事件名对齐 |
| lvdp 环 PA 的来源 | 运行期事件下发 | `strace -p $(pidof lvdp) -e trace=mmap,openat` + `cat /proc/$(pidof lvdp)/maps` |
| 216 B 报文发送者 / 160 B 字段 | 发送方不在 bin 集合 | `tcpdump -i lo -X 'udp and port <lvdp端口>'`，与 JPEG 宽高做相关性 |
| 取景左半的归属 | 需真机/寄存器 | 397 的 DISP 读桩；先分清“LCD 左半”还是“手机左半” |

## ⑧ 未找到（搜了什么模式）

- `ipcufs` 用户态消费者：38 个二进制 + 5 个库 + 全部 `.ko` 的字符串搜 `ipcufs`、`/dev/ipcufs`、`mount -t ipcufs` → 0；只有 `modules.builtin` 的 `kernel/fs/ipcufs.ko`。
- IPCU 用户态：搜 `ipcu`/`IPCU`/`/tmp/ipcu` → 只有测试脚本；生产二进制 0。
- lvdp 的 width/height/stride：搜 `0xac` 记录的所有读写、全库 `width|height|stride|pitch` → 0；160 B 内部布局 ○。
- psm 的数值 opcode 表：搜 `NET_EVT_` 字符串 100+ 条，但无“id→handler”数值表落盘；○。
- 216 B 报文的发送进程：38 个二进制里无第二处 `0xD8` 接收/发送配对；○（可能在 RTOS 或未列入的 `viana` 类进程）。

---

**一句话给决策**：先把 1/2/3 三块（ICC、ICSM、exmem）在 OH 上跑通，就能在不改 RTOS 的前提下接管“网、存、USB 控制面”；显示、USB 设备/主机、电源、更新这四类必须和 RTOS 谈所有权，谈不下来就只能做“无头 OH 旁路”，不是替代。
