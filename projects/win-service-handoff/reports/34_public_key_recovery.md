# S5M2X / S5M2 ECDSA 公钥恢复成功

> 日期：2026-11-30  
> 目标：用多版本固件的签名交叉恢复 S5M2X 的 P-256 验签公钥。  
> 结论：**已唯一恢复并验证 S5M2X、S5M2 的公钥；两者不同，且都不是 S5 一代公钥。**

---

## 1. 方法

### 1.1 签名位置

```text
0x220:0x260 = 64B 签名（r||s）
```

### 1.2 被签消息

```text
message = 内层头(0x2A0..0x2EC) + 组件目录
end = 0x2EC + N×92
```

- S5M2X V2.1：54 项，end=0x1654；
- S5M2X V2.6/V2.7：58 项，end=0x17C4；
- S5M2 V3.1：54 项，end=0x1654；
- S5M2 V3.7：58 项，end=0x17C4。

### 1.3 编码

```text
digest = SHA256(message)
digest 按 reversed 解释
r/s 按 little-endian 解释
曲线 P-256
```

### 1.4 候选交集

每个签名恢复 2 个候选公钥。  
用同机型多个版本的候选做交集，唯一确定公钥。

---

## 2. 结果

### 2.1 S5M2X 公钥

```text
压缩公钥：
0331fd7517b063345036f265b722cbf23a46891108483d5d580d124330c1b08c48

X：
31fd7517b063345036f265b722cbf23a46891108483d5d580d124330c1b08c48

Y：
020d581262287e032b430b7511603c704bb960822b554919e94e2f37a3da926d
```

验证通过：

```text
S5M2X V2.1 (54 项, end 0x1654)
S5M2X V2.6 (58 项, end 0x17C4)
S5M2X V2.7 (58 项, end 0x17C4)
```

### 2.2 S5M2 公钥

```text
压缩公钥：
0372e335c05d276ee6cc236a67a84bf8ce8251be1b703eca0ae08345248082f926

X：
72e335c05d276ee6cc236a67a84bf8ce8251be1b703eca0ae08345248082f926

Y：
f41d0169ab11c8aea0f7483cbcc2ba63bfb196a5ca14ec9097ee694b5bec165b
```

验证通过：

```text
S5M2 V3.1 (54 项, end 0x1654)
S5M2 V3.7 (58 项, end 0x17C4)
```

### 2.3 三个公钥都不同

```text
S5 一代 public key
S5M2 public key
S5M2X public key
```

三者互不相同。

---

## 3. 已保存文件

```text
analysis/keys/s5m2x_public.pem
analysis/keys/s5m2x_public_raw.bin
analysis/keys/s5m2_public.pem
analysis/keys/s5m2_public_raw.bin
analysis/keys/public_keys.json
```

PEM 是标准 SubjectPublicKeyInfo，可直接给 `cryptography`/OpenSSL 用。

---

## 4. 这意味着什么

### 已经确认

1. S5M2X 的验签是 **P-256 ECDSA**；
2. S5M2X 与 S5M2 使用**不同的公钥**；
3. 不能复用 S5 的 public key/验签参数；
4. 用多个版本签名做交集，可以唯一恢复公钥，不需要私钥。

### 不能做什么

- 不能从公钥推私钥；
- 不能解 AES 载荷；
- 不能伪造签名；
- 不能直接绕过验签；
- 不能刷自制固件。

**公钥只说明“谁签的”，不提供签名能力。**

---

## 5. 下一步

### 5.1 用公钥定位验签函数

需要 **解密后的 `program`/`postboot`**：

- 搜公钥 X/Y；
- 找引用它的证书项；
- 定位 ECDSA 验签包装；
- 才能做 RAM patch/换公钥。

### 5.2 若拿到服务模式

- 只读 RAM；
- 找验签函数地址；
- 临时 patch；
- 不写 flash。

### 5.3 版本差分

已拿到：

- S5M2X V2.1 / V2.6 / V2.7；
- S5M2 V3.1 / V3.7。

可以继续做同机型版本差分，判断：

- 组件增删；
- 加密是否随机 IV；
- 哪些组件长期稳定（已知明文候选）。

---

## 6. 结论

> **这是目前固件侧最实质的进展：S5M2X 的 P-256 验签公钥已唯一恢复并跨三个版本验证通过。**  
> 但它不是私钥、不是 AES key，下一步仍需服务模式/RAM/解密后程序。

---

## 7. 新增验签工具

工具：`analysis/fw_verify.py`

功能：

- 自动识别 S5M2 / S5M2X；
- 按目录项数计算消息结束位置；
- 用已恢复公钥验证 0x220 签名；
- 不依赖 AES key，不刷机。

实测：

```text
VALID  fw/S5m2XV21.bin
VALID  fw/S5m2XV26.bin
VALID  dist/lumix_mac/firmware/S5m2XV27.bin
VALID  fw/S5m2_V31.bin
VALID  dist/lumix_mac/firmware/S5m2_V37.bin
```

输出示例：

```text
S5M2X V2.6: entries=58 message_end=6084 VALID
S5M2 V3.7:  entries=58 message_end=6084 VALID
```

用法：

```bash
python analysis/fw_verify.py fw/S5m2XV27.bin
```

---

## 8. 同机型版本差分

按组件名匹配（不是按索引）：

### S5M2X V2.6 → V2.7

12 个组件变化：

```text
loader1
program
compress_pr
postboot1_r ×2
postboot3_r ×2
postboot5_r ×2
eep_fix
osddata
osdover
```

### S5M2X V2.1 → V2.6

21 个组件变化/新增：

```text
compress_pr / grid_data 新增
loader1 / program
postboot1/2/3/4/5_r
eep_adj / eep_fix
osddata / osdover
usbcharge
hm_d_nw_4th/5th/6th/7th
```

### S5M2X V2.7 vs S5M2 V3.7

10 个组件不同：

```text
program
compress_pr
postboot1/3/5_r（两份）
eep_fix
osdover
```

说明：

- 两个平台大部分组件相同；
- AF/PDAF 差异大概率在 `program`；
- `loader1` 在 X27/M37 相同，但 V2.6→V2.7 变了，说明 loader 也会随版本更新。

---

## 9. 本轮的净收获

1. **S5M2X 公钥唯一恢复并跨三版验证**；
2. **S5M2 公钥唯一恢复并跨两版验证**；
3. 三把公钥（S5/S5M2/S5M2X）互不相同；
4. 新增 `fw_verify.py`，可离线验证官方固件签名；
5. 同机型版本差分完成；
6. 仍没有私钥、AES key、服务模式入口。

---

## 10. 下一步

- 用公钥在解密后的 `program` 里定位验签函数；
- 做服务模式只读/RAM dump；
- 找 postboot AES key；
- 不刷机、不写 flash。
