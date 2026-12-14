# S1M2 ARRI LogC3 EI 800 录制 Gamma

以下两条记录从 S1M2 解压主程序 `compress_pr_app.bin` 直接切出。V1.4 与 V1.5 的记录逐字节一致；偏移均为该文件内的偏移。

| 文件 | 曲线记录 ID | V1.4 偏移 | V1.5 偏移 | SHA-256 |
|---|---:|---:|---:|---|
| `LogC3-EI800-DR-Boost-off.bin` | `0x65` | `0x1e99c10` | `0x1eae510` | `7c0845dd803e58fa83ae8aa15724bb36c0637fdfd2752ff727defbc5d0afc779` |
| `LogC3-EI800-DR-Boost-on.bin` | `0x66` | `0x1e99b40` | `0x1eae440` | `6aebc38bd9e0368853cdfc99fc053e90bb71e190df35920f43daff7bf1c5fa85` |

每条记录共 208 字节：12 字节头，随后是 49 个小端 `u16` 输入节点及 49 个小端 `u16` 输出节点。`LogC3-EI800-gamma-knots.csv` 逐项列出原始节点。输入节点范围为 `0–16383`；输出零点是这一级 Gamma 表的内部零点，不能把数值直接当作 MOV 文件里的 Y′ 码值。

曲线按 [ARRI EI 800 场景曝光公式](https://www.arri.com/resource/blob/31918/66f56e6abb6e5b6553929edf9aa7483e/2017-03-alexa-logc-curve-in-vfx-data.pdf) 对照：扣除公式黑位并只拟合输入比例，未限幅节点的 RMS 误差分别为 0.068 和 0.159 个 10-bit 码。输出平台分别为 782 和 833；按同一参考模型解释，对应比 ARRI EI 800 高光上限低约 1.30 和 0.63 档，与 [松下 S1M2 手册](https://eww.pavc.panasonic.co.jp/dscoi/DC-S1M2/html/DC-S1M2_DVQP3227_eng/0190.html) 的 DR Boost 关／开说明一致。开关归属由这个对照确定，未通过实机寄存器或录制验证。

这两条记录只包含录制 Gamma。`ARRI 709` 是独立的监看 3D LUT；完整照片格调还涉及色域和其它图像处理参数。固件中找到了 `ARRI 709` 的名称，但没有确认其 3D 节点的来源或文件偏移。
