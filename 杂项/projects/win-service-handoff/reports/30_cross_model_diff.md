# S5M2X / S5M2 固件跨机型差分（Phase 0）

> 日期：2026-11-30  
> 对象：`S5m2_V37.bin`（S5M2 V3.7）vs `S5m2XV27.bin`（S5M2X V2.7）  
> 工具：`analysis/upd_diff.py`  
> 原始输出：`dist/lumix_mac/analysis/out/fw_diff/`

## 1. 一句话结论

**S5M2 与 S5M2X 是同一平台的两个 SKU：58 个组件中 48 个明文 SHA 完全相同，只有 10 个不同；loader1 明文完全相同。**

这说明：

- 两者共用引导链/大部分固件；
- 很可能共用平台密钥；
- 只要拿到 **S5M2** 的 key/明文，S5M2X 基本可以直接复用；
- S5 一代（MC801）与它们不同，LumiMod 的 S5 key 不能直接解 S5M2X。

---

## 2. 头部差异

| 偏移 | S5M2 V3.7 | S5M2X V2.7 | 含义 |
|---|---|---|---|
| 0x0C–0x13 | `MC8223` | `MC8223X` | 机型码 |
| 0x1C–0x1F | `03 74 03 74` | `02 74 02 74` | 版本号（3.7 / 2.7） |
| 0x24 | `18` | `19` | 日期/构建日 |
| 0x40–0x43 | 4a d4 3e cf | 8d 30 2e 75 | 未知/校验 |
| 0x220–0x25F | 签名块 | 不同 | 包签名/随机块 |

容器结构、大小（179,207,168 字节）、58 条目录完全一致。

---

## 3. 组件差异

### 3.1 48 个相同明文

包括：

- `loader1`（131072 字节）；
- `postboot2_r`、`postboot4_r`；
- `eep_ow_*`、`eep_adj`、`history`、`lens_hist`；
- `music`、`osddata`；
- `wifi_info`、`wifi2_info`、`menu_save`；
- 大量校准/硬件调校组件；
- `grid_data`、`lut_data` 等。

### 3.2 10 个不同明文

| 组件 | 大小 | 说明 |
|---|---:|---|
| `program` | 46,923,776 | 主程序；AF/UI/功能差异集中在这里 |
| `compress_pr` | 16,777,216 | 压缩程序/恢复 |
| `postboot1_r` | 6,553,600 | 启动后模块 |
| `postboot3_r` | 8,257,536 | 启动后模块 |
| `postboot5_r` | 1,835,008 | 启动后模块 |
| `postboot1_r` | 6,160,384 | 第二份 |
| `postboot3_r` | 13,893,632 | 第二份 |
| `postboot5_r` | 1,703,936 | 第二份 |
| `eep_fix` | 131,072 | 修正/配置 |
| `osdover` | 16,252,928 | UI 覆盖/图形 |

**AF/PDAF 差异大概率在 `program` 里。**

---

## 4. 密文/IV 观察

- 对“相同明文 SHA”的加密组件：
  - **33 个 IV 不同，15 个 IV 相同**；
  - 15 个相同 IV 的多为全零/明文组件（`boot`、`wifi_info`、`kizu_data` 等）；
  - 加密组件 IV 随机化，密文不同。
- 说明：
  - 每个组件有独立 IV；
  - 同明文不会产生同密文；
  - 不能用密文搬移/差分直接推明文。

### 一个特例

`eep_fix` 的 SHA 不同但密文相同（工具表中显示）。这可能是：

- 该组件实际未加密/尾部填充差异；
- 或目录 SHA 对应范围与提取范围有差异。

需要后续单独核对，但不影响主结论。

---

## 5. 对解密路线的意义

### 5.1 好消息

- S5M2 与 S5M2X 同平台、loader1 相同；
- 只要拿到 **S5M2 的 key**，S5M2X 的 `loader1` 可以先验证；
- 如果 key 相同，S5M2X 的 `program` 也能直接解；
- 之后改 S5M2X 固件的工作量会大幅下降。

### 5.2 坏消息

- 仍然没有 key；
- S5 一代的 key 不适用；
- 固件内无 key；
- 五轮 AES-128 不能暴力；
- 必须走 RAM dump / JTAG / 服务模式。

### 5.3 下一步最有价值的事

1. **拿到 S5M2 的 key 或解密后的 program**（比 S5M2X 更值得先攻）；
2. 用 S5M2 的 key 验证 S5M2X 的 `loader1`；
3. 如果 loader1 匹配，再解 `program`；
4. 对比 S5M2/S5M2X 的 `program`，定位 AF/PDAF 差异；
5. 再研究 S5M2X 的 AF 函数。

---

## 6. 工具

`analysis/upd_diff.py`：

```bash
python analysis/upd_diff.py \
  dist/lumix_mac/firmware/S5m2_V37.bin \
  dist/lumix_mac/firmware/S5m2XV27.bin \
  --out dist/lumix_mac/analysis/out/fw_diff
```

输出：

- `S5m2_V37__vs__S5m2XV27.md`
- `S5m2_V37__vs__S5m2XV27.json`

后续可扩展到：

- 多版本（V2.1/V2.6/V3.1/V2.0）；
- S9 同代机型；
- 头部字段自动推断；
- 已知明文/密文对整理。

---

## 7. 结论

> **S5M2 与 S5M2X 的差异只有 10 个组件，loader1 明文完全相同。**  
> 这不是“两个完全不同的固件”，而是“同一平台的 X 变体”。  
> 因此，**先攻 S5M2 的 key/明文**，比直接攻 S5M2X 更划算。

---

## 8. 补充实验：S5 一代 key 对 S5M2/S5M2X

用 LumiMod 的 S5 key（五轮 AES-128-CBC）和正确镜像基址 `0x7C00`：

| 目标 | 组件 | 解密后 SHA-256（前 16） | 目录明文 SHA（前 16） | 结果 |
|---|---|---|---|---|
| S5M2X V2.7 | loader1 | `99c31013fb085b46` | `f2fd6cd3d04f30e4` | ✗ |
| S5M2 V3.7 | loader1 | `a545ac55b93ae9f1` | `f2fd6cd3d04f30e4` | ✗ |

结论：

- S5 一代 key 不适用于 S5M2 / S5M2X；
- 不能用“换 offset/IV”解释（已用正确 0x7C00 基址）；
- 但 S5M2 与 S5M2X 的 loader1 明文 SHA 相同，说明二者应共用平台 key。

## 9. 异常记录：eep_fix

- `eep_fix`（131072B，type 3）在 S5M2/S5M2X 中：
  - 目录 SHA 不同；
  - 提取数据 SHA 相同（`fa43239b...`）；
  - 密文/数据相同，IV 不同。
- 说明该组件可能不是完整加密，或目录 SHA 的覆盖范围/尾部填充需要单独核对。
- 不影响主结论，但后续写容器工具时要单独处理。

## 10. 阶段结论

> S5M2X 与 S5M2 只差 10 个组件，loader1 明文相同；  
> 下一步优先拿 S5M2 的 key/明文，而不是继续对 S5M2X 盲试。

---

## 11. 全组件 key 试验（S5 一代 key）

工具：

```bash
python analysis/fw_key_try.py dist/lumix_mac/firmware/S5m2XV27.bin \
  --key 194364775255595d04e48de2b15e5c2c --all
```

结果：

- 对 S5M2X 所有可解密组件逐一尝试；
- 全部 SHA-256 不匹配；
- 包括 `loader1`、`program`、`postboot*`、`eep_*`、`osd*`、`hm_*` 等；
- 日志：
  `dist/lumix_mac/analysis/out/fw_key_try_s5key.log`

另外测试了：

- S5 key 的字节反转/4 字节反转；
- 30 种 IV 偏移；
- 标准 AES-128-CBC（非五轮）。

均不匹配。

**结论：S5 一代 key 不是 S5M2/S5M2X 的平台 key。**  
S5M2 与 S5M2X 很可能共用另一个平台 key，仍需从 RAM dump/服务模式获取。

---

## 12. 签名块结构（新发现）

对 S5M2 V3.7 / S5M2X V2.7 的 0x200 块逐 16 字节查看：

```text
0x200: "panasonic" + 0x00 填充（16B）
0x210: 16B 全零
0x220: 64B 随机值   ← 很可能是 ECDSA P-256 raw signature (r||s)
0x260: 64B 全零
```

S5 一代（LumiMod 包）也是同样的布局：

```text
0x200: "panasonic"
0x210: 16B 零
0x220: 64B 签名
0x260: 64B 零
```

判断：

- 64B 长度与 ECDSA P-256 raw signature 完全吻合；
- LumiMod 的 S5 补丁正是 **ECDSA 跳签**；
- 因此 S5M2X 的 L4 很可能也是 ECDSA 验签；
- 没有私钥，不能伪造签名；
- 只能：
  - 服务模式/更新器跳过验签；
  - 或改 loader/verifier。

**这条信息对后续“回刷/验签”路线很关键。**

## 13. 本轮结论

1. S5 一代 key 对 S5M2X 全部组件无效（已逐组件测试）；
2. S5M2 与 S5M2X 同平台，loader1 明文相同；
3. 签名块很可能是 64B ECDSA P-256；
4. 仍缺 S5M2/X 的平台 key；
5. 下一步优先：
   - 拿 S5M2 的明文/key（比 S5M2X 更值得先攻）；
   - 研究服务模式/验签跳过；
   - 继续找 S5M2X V2.6/V2.1 官方包做同机型差分。

---

## 14. 新增参考：yis2014/Lumix_S5 工具链的启示

仓库：

- https://github.com/yis2014/Lumix_S5
- 目标：DC-S5（MC801，FW2.9）
- 内容：5 轮 AES 解密、P-256 验签、换公钥自签、服务模式 RAM 读写、SD 卡模块化基座。

对本项目的价值：

### 14.1 验签结论与我们的观察一致

- S5 的签名是 **P-256 ECDSA**；
- 签名块就在 `0x220:0x260`；
- 被签消息是 `file[0x2A0:0x142C]`（48 项目录）；
- 验签函数可被 RAM 补丁为恒真；
- 这说明 S5M2X 的 64B 签名块很可能也是 P-256 ECDSA。

### 14.2 更关键的结论：主核不解密载荷

S5 项目实测：

```text
主核：只做 SHA-256 + ECDSA 验签
postboot/引导：才做 AES 解密
AES 密钥不在主核 program，也不在服务模式 RAM 里
```

他们已经：

- 绕过 ECDSA；
- 写 NAND/OSD 验证代码执行；
- 扫描完整 RAM 找 AES key schedule；
- **仍然没拿到机身载荷 AES key**。

这强烈提示 S5M2X 也一样：

> 即使能绕过签名，载荷 key 仍可能在 postboot/硬件 AES 里，  
> 不是在主 program / 服务模式 RAM 中。

### 14.3 对 S5M2X 的路线修正

优先级应改为：

1. **服务模式/早期 postboot**，不是继续在主 program 找 key；
2. **UART boot log**（S5 项目线索：`console=ttyAMA,115200`）；
3. **JTAG/RAM dump**；
4. **NAND/Flash 只读**；
5. 最后才是模块/回刷。

### 14.4 不能直接套用

- S5 的地址、函数、密钥、postboot 结构都是 MC801 的；
- S5M2X 是 MC8223X，程序更大、AF 是 PDAF+DFD；
- S5 的 ECDSA 公钥/地址不能直接用于 S5M2X；
- S5 的自签固件工具不能直接刷 S5M2X。

### 14.5 可复用的方法论

- ECDSA 验签函数定位（公钥/曲线/调用链）；
- 服务模式 RAM 读写；
- 只读 hook/捕获；
- QEMU/Unicorn 离线验证；
- NAND/Flash 结构分析；
- 先绕过验签，再找 postboot key。

## 15. 本轮最终判断

> S5M2X 的签名很可能是 P-256 ECDSA；主核很可能只验签，载荷 key 在 postboot/硬件 AES。  
> 所以纯软件“继续解 program”希望不大；真正的主线是 **服务模式 + postboot/UART/JTAG**。  
> 这与 S5 项目的实测结论完全一致。

---

## 16. ECDSA 公钥恢复尝试

参考 S5 项目的 `ecdsa_recover.py`：

- 用签名 (r,s) + 消息哈希反解候选公钥；
- 只有解析方式/曲线/哈希全对时，不同固件才会解出同一个公钥；
- S5 用 P-256 + little-endian scalar + reversed digest。

对 S5M2 V3.7 / S5M2X V2.7 尝试：

- 曲线：P-256；
- 签名 scalar：big/little；
- digest：正序/倒序；
- 消息区：
  - `0x2A0:0x142C`（S5 用法）
  - `0x2A0:0x1778`
  - `0x2A0:0x17E4`（58 条目录精确结束）
  - `0x2A0:0x1800`
  - `0x2EC:0x17E4`
  - `0x0:0x1800`
  - 等多组。

结果：

- **没有找到 S5M2/S5M2X 共同的候选公钥**；
- S5 项目的已知 public key 也不能验证 S5M2/X 的签名；
- 说明 S5M2 与 S5M2X 很可能使用**不同的签名公钥**，或消息区/编码还未对上。

结论：

- 不能直接复用 S5 的 public key/验签参数；
- 但这不影响“需要绕过验签”的结论；
- 公钥恢复不是拿私钥/解密 key，只是确认信任锚。

## 17. 本轮净收获

1. 确认 S5M2/X 签名块结构；
2. 确认 S5 一代 key 全组件无效；
3. 确认 S5 的 public key 不能复用到 S5M2/X；
4. 服务模式/Postboot 路线文档化；
5. 只读服务模式探针就绪。
