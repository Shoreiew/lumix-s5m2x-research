# 60p PDAF 真机测试 Runbook · v3.30（已过门禁，2026-12-10 04:0x）

> 门禁状态：`lumix_test_gate` = **PASS**（六道门全过，已核对 6 个文档路径）。
> 唯一变量：代码补丁标志位由低改高（v3.29→v3.30 只新增纯观测字段）。
> 回滚：仅 DRAM，电源周期/拔电池即原厂；不改任何持久分区。

## 前置检查（本地）
1. 相机：服务模式（**PLAY+AF-ON 开机**），USB 04da:2370 可见；
2. 本地：`source work/mac/env.sh`；本轮唯一包 `work/s9port/probe/v330/`；
3. 若曾断电：先 `python work/ctl/install_resume.py --stub work/el3warm/stub_write_0820c300.bin`
   （必须 `RESULT: PASS`；提示 switch not stock ⇒ 先电源周期清 SRAM）。

## 步骤
### A. 安装写桩 + 应用包
```bash
source work/mac/env.sh
python work/ctl/install_resume.py --stub work/el3warm/stub_write_0820c300.bin   # 必须 PASS
python work/s9port/probe/v330/install_v330.py                                    # 必须 ARMED（FLAGS=1）
```
USB 超时：`usb.core.USBError` ⇒ 拔插 USB 或 `python -c "import usb.core;usb.core.find(idVendor=0x04da,idProduct=0x2370).reset()"` 后重试。

### B. 触发应用（SMC）
正常模式：**电源关→开 → 录 10 秒视频 → 停**（或按快门）→ 触发写桩。
验证：`python work/s9port/probe/v330/read_v330.py` ⇒ hook `bde0f117`、cave OK。

### C. 正式录制（视频期采样）
1. 电源关 → 开（普通模式）→ 切视频模式：**FHD 59.94p / AF-C**、镜头盖打开、对着有景物方向；
2. **录 10 秒**（确认红色录制指示/计时），近→远扫焦 → 停止；
3. 电源关 → PLAY+AF-ON 服务模式 → 插 USB；
4. 读判读：`python work/s9port/probe/v330/read_v330.py`。

### D. 判读
- `seq>0` ⇒ **补丁在视频期真正生效**（MB_FLAGS 根因成立）→ 看 `A6658 bit1`、
  `pdobj+0x98`、`pdobj+0xC0`、`ctx+8`、`active_ptr` 及其实例 `+0xB64/+0xC98` 的真实视频期值；
- `seq=0`（magic 也没有）⇒ 站点/执行问题未解：停止，回到 ① 重查历史（不得直接换站点乱试）；
- 成功后：`lumix_attempt_log` 记账（signature: 真机 v3.30 FLAGS=1 视频期观测）。

### E. 回滚
电源周期即可；异常时写回 `0x389ACC=f4ecff34`、`0x33C444=d3330194`；或拔电池。
