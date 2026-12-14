# S5M2X 固件研究阶段总结与里程碑

> 日期：2026-11-30  
> 范围：离线优先，不刷机、不拆机、不写 flash。  
> 结论：**L1 容器/差异已通；L2 载荷 key 未拿到；L4 签名很可能是 P-256 ECDSA；下一步必须转服务模式/Postboot/UART/JTAG。**

---

## 1. 已经完成的证据

### L1 容器

- S5M2X V2.7：179,207,168 字节，`MC8223X`；
- 0x7C00 头 + 1367×128KB 块；
- 58 个组件，92B/条；
- `lumix_upd.py` 可解包/重打包，字节级还原；
- 明文组件 SHA-256 可校验。

### 跨机型差异

- S5M2 V3.7 vs S5M2X V2.7：
  - 文件大小完全相同；
  - 58 组件，48 个明文 SHA 相同；
  - loader1 明文 SHA 相同；
  - 只有 10 个组件不同：
    `program`、`compress_pr`、`postboot1/3/5_r`（两份）、`eep_fix`、`osdover`。
- 结论：同一平台的 X 变体，先攻 S5M2 更划算。

### 密钥/加密

- S5M2X 加密区熵≈8.0；
- 同明文不同 IV → 密文不同；
- S5 一代 key 对 S5M2X 全组件无效；
- 测试了 key 反转、IV 偏移、标准 AES，全部不匹配；
- 结论：需要 S5M2/X 平台 key，软件猜不出来。

### 签名

- 0x200 `"panasonic"`；
- 0x220 64B 签名；
- 0x2A0 内层头 + 58 条目录；
- 很可能是 P-256 ECDSA raw r||s；
- S5 的 public key 不能验证 S5M2/X；
- ECDSA 公钥恢复在已尝试消息区/编码下没有找到 S5M2/S5M2X 共同公钥；
- 结论：不能直接复用 S5 的验签参数。

### 服务模式/Postboot

- S5 项目实测：主核只验签，postboot 才 AES 解密；
- AES key 不在主核 program/常规 RAM；
- S5 服务模式：`04DA:2370`，`0x5c` 读、`0x9c` 写；
- S5M2X 是否沿用未验证；
- 已加只读探针 `service_mode_probe.py`。

---

## 2. 工具清单

| 工具 | 用途 |
|---|---|
| `analysis/lumix_upd.py` | UPD 解包/重打包/校验 |
| `analysis/upd_diff.py` | 跨机型/跨版本组件差分 |
| `analysis/fw_key_try.py` | 候选 key 离线验证 |
| `analysis/service_mode_probe.py` | 只读 USB PID 检测 |
| `dist/lumix_mac/analysis/nanotrack_tracker.py` | 跟踪器 |
| `dist/lumix_mac/analysis/mixformer_tracker.py` | MixFormerV2-S 可选跟踪 |

---

## 3. 报告清单

- `01-固件结构取证报告.md`
- `07-结构勘误与解密结论.md`
- `26-固件与更优方案深度分析.md`
- `27-USB-HDMI-WiFi功能深挖清单.md`
- `28-LumiMod与S5逆向项目评估.md`
- `29-S5M2X固件解密研究路线.md`
- `30-S5M2X固件跨机型差分.md`
- `31-S5M2X服务模式与Postboot研究.md`
- 本文件

---

## 4. 当前 Gate

### Gate A：key/明文

- 没有 key；
- 没有 postboot；
- 没有 RAM dump；
- 纯软件不能继续。

### Gate B：服务模式

- S5M2X 服务模式组合键/PID/opcode 未验证；
- 需要相机 + 备份/恢复方案；
- 未进入。

### Gate C：硬件

- UART/JTAG/Flash 需要拆机/备用机身；
- 未进入。

---

## 5. 下一步优先级

1. S5M2X 旧固件 V2.6/V2.1 完整包（同机型差分）；
2. 服务模式只读检查（有相机/备份后）；
3. UART/JTAG 硬件准备；
4. Postboot 分析方法；
5. 不刷机、不写 flash。

---

## 6. 结论

> 离线固件研究已经做到“容器/差分/验签结构/设备/工具链”这一层；  
> 再往下不是继续猜 key，而是 **服务模式 + postboot/UART/JTAG**。  
> 没有硬件/备份能力，不能进入写入阶段。

---

## 7. UPD 头字段速查（当前理解）

| 偏移 | 值/含义 |
|---|---|
| 0x00 | `UPD\0` |
| 0x04 | 0x200 外层头长度 |
| 0x08 | 0x200 内层头长度 |
| 0x0C | 机型码（MC8223 / MC8223X） |
| 0x1C | 版本号（BCD，如 0x7403 / 0x7402） |
| 0x20 | 格式版本 `04 00 01 00` |
| 0x24 | 日期/构建字段 |
| 0x30 | 0x03（加密/容器类型） |
| 0x34 | 0x200（块/头长度） |
| 0x38 | 文件长度 - 0x200（已验证） |
| 0x40 | 4B 未知（可能是构建 ID/校验，CRC32 未匹配） |
| 0x200 | `"panasonic"` 标记 |
| 0x210 | 16B 零 |
| 0x220 | 64B 签名（P-256 ECDSA 候选） |
| 0x260 | 64B 零 |
| 0x2A0 | 内层 UPD 头 |
| 0x2EC | 组件目录（58×92B） |
| 0x7C00 | 镜像区（1367×128KB） |

注：0x40 字段在 S5/S5M2/X 中均不同，且简单 CRC32 未命中；暂不解释为校验。
