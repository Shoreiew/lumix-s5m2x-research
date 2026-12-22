# compress_pr 无分配补丁（06_compress_pr_noalloc.bin）

> 目的：让 `compress_pr` 不去分配 SMU 池，从而把 1274 MiB 让给 Linux。
> 结果：应用**不会崩**，仍然照常通过 PSCI `CPU_ON(3)` 拉起 U-Boot/Linux。

---

## 一、补的是什么

`SMU_AllocMemory`（`255` 记录的地址）：

```
VA 0x11D345340    file offset 0x90F340      （VA − 0x11CA36000）
```

函数自己的两条错误出口返回：

| 出口 | 返回值 |
|---|---|
| `0x11d34542c`（常规失败） | `0xFFFFFFFFFFFFFF01`（-255） |
| `0x11d34543c`（未初始化） | `0xFFFF0000000000FE` |

所以补丁**沿用函数自己的错误码**，调用方走的就是原厂错误处理路径：

```
原: f3 53 b8 a9  43 3c 00 12     stp x19,x20,[sp,#-0x80]! ; and w3,w2,#0xffff
新: c0 1f 80 92  c0 03 5f d6     mov x0,#-255 ; ret
```

---

## 二、怎么重新打包（关键）

`compress_pr` 是 Panasonic 的 LZ4 容器（`work/upd_tools/lz4_pr.py` 已解开）：

```
0x000  u32  uncompressed_size = 36,160,000
0x004  u32  compressed_size
0x008  ..0x7FF   全零
0x800  ..        单个裸 LZ4 块（无 frame 头）
rest             0xFF 填充到 16 MiB
```

**用 LZ4HC level 12 重压与原厂逐字节相同**，所以改完内容可以无损重打包：

```python
import lz4.block, struct
c = open("06_compress_pr.bin","rb").read()
raw, cmp_ = struct.unpack_from("<II", c, 0)
app = bytearray(lz4.block.decompress(c[0x800:0x800+cmp_], uncompressed_size=raw))
app[0x90F340:0x90F348] = bytes.fromhex("c01f8092" "c0035fd6")
block = lz4.block.compress(bytes(app), mode="high_compression", compression=12, store_size=False)
out = struct.pack("<II", len(app), len(block)) + b"\x00"*(0x800-8) + block
out += b"\xff"*(len(c)-len(out))
open("06_compress_pr_noalloc.bin","wb").write(out)
```

本目录的 `scripts/build_noalloc_patch.py` 就是这段，可直接跑。

| 项 | 原厂 | 补丁后 |
|---|---:|---:|
| 解压后 | 36,160,000 | 36,160,000 |
| 压缩块 | 14,783,531 | 14,783,530 |
| 容器 | 16,777,216 | 16,777,216 |

**sha256**（补丁版容器）：`32049b4b21338bcbc92630fa0f88cfda9af941610143a1af7dd41ffa0c02b2ff`

---

## 三、怎么喂给模拟器

```sh
./emulator/run.sh --camera-ui --ram 4041M --rtos-payload /path/to/06_compress_pr_noalloc.bin ...
```

模型的非 raw 路径会读 8 字节头 `{unpacked, packed}`，落在外来容器区间就信任，
不再比对 V3.7 的 stock hash ⇒ 我们的重打包可以直接用。

---

## 四、实测结果

| 配置 | Linux 可用 | 稳定性 |
|---|---:|---|
| 原厂 160 MiB | 116,200 KiB | ✅ |
| 大 DTB 1575 MiB，**不打补丁** | 1,546,084 KiB | ❌ `Bad page map` + `Oops` |
| 大 DTB 1575 MiB，**打补丁** | 1,546,084 KiB | ✅ 0 panic |
| **1561 MiB（跳过池头 15 MiB）+ 补丁** | **1,531,748 KiB** | ✅ **5 分钟浸泡 0 异常** |

---

## 五、副作用（务必知道）

1. **`sdd attach` 不再出现** —— 应用后半段初始化没完成，Linux 侧拿不到 ICC 服务
2. 成像完全不可用（一块缓冲都没分配）—— 这符合 L2 的方向选择
3. 应用**仍然往池头写 13 MB**（它自己的 bank 描述符，与分配成败无关）
   ⇒ DTB 的池节点必须从 `0x4_2DF00000` 起步，避开头部 15 MiB
4. 这是**实验室手段**（fail-all-allocations）。正式版应当只砍大块分配，
   或者干脆换成自写的最小启动器

---

## 六、回退

直接用原厂 `06_compress_pr.bin`（`analysis/comps/06_compress_pr.bin`）替换即可，
不需要改任何别的文件。
