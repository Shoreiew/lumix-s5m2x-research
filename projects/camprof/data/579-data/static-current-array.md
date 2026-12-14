# current-task A/B 数组静态证据

> 数据：`work/emuirq/rtos_x27.bin`；链接基址 `0x10F926000`。
> A = `0x1_17D2A638`（578 原监听地址）；B = `0x1_17D295A0`（本轮定位的 active/current）。
> 下列 VA 均为 RTOS 运行地址，括号内为 file 偏移。

## 1. 恢复/dispatch 路径读 A，随后把同一 TCB 写到 B

`0x10F959FB0`（file `0x33FB0`）起：

```asm
0x10F959FB0  mrs  x9, mpidr_el1
0x10F959FB4  and  x9, x9, #3
0x10F959FB8  ldr  x5, #0x10F95ACD8   ; 字面量 = A 0x117D2A638
0x10F959FBC  add  x5, x5, x9, lsl #3
0x10F959FC4  ldr  x19, [x5]          ; 读 A[core]
0x10F959FD4  bl   #0x10F982D20
```

`0x10F982D20`（file `0x5CD20`）内：

```asm
0x10F982D48  adrp x0, #0x10F982000
0x10F982D4C  ldr  x0, [x0, #0xDC0]    ; [0x10F982DC0] = A
0x10F982D50  ldr  x20, [x0, x19, lsl #3] ; x20 = A[core]
...
0x10F982D64  adrp x0, #0x10F982000
0x10F982D68  ldr  x0, [x0, #0xDC8]    ; [0x10F982DC8] = B
0x10F982D6C  str  x20, [x0, x19, lsl #3] ; B[core] = A[core]
...
0x10F982D8C  mov  x0, x20             ; 返回待恢复 TCB
```

相关字面量/全局槽实测：

```text
[file 0x34CD8] = 0x117D2A638 = A
[file 0x34CC0] = 0x117D295A0 = B
[file 0x5CDC0] = 0x117D2A638 = A
[file 0x5CDC8] = 0x117D295A0 = B
```

## 2. 异常入口和上下文保存使用 B，不是 A

```asm
; 异常入口取当前 TCB
0x10F959E94  ldr  x4, #0x10F95ACC0    ; 字面量 = B
0x10F959E98  add  x4, x4, x30, lsl #3
0x10F959E9C  ldr  x19, [x4]           ; x19 = B[core]

; 保存当前任务上下文
0x10F959F1C  ldr  x4, #0x10F95ACC0    ; B
0x10F959F20  add  x4, x4, x30, lsl #3
0x10F959F24  ldr  x19, [x4]
0x10F959F28  mov  x4, sp
0x10F959F2C  str  x4, [x19, #0x120]   ; 保存 SP 到当前 TCB +0x120
0x10F959F30  ldr  x4, [x19, #0x138]   ; FP/SIMD 上下文栈指针
```

恢复路径也使用 TCB `+0x120`：

```asm
0x10F95A048  ldr x0, [x19, #0x120]
0x10F95A04C  mov sp, x0
```

## 3. 结论与边界

- **◆ 字节级事实**：A[core] 在激活前被读取；B[core] 在激活时写入；异常入口/保存 SP 使用 B[core]。
- **◆ 机制结论**：A 是 scheduled/next 侧，B 才是 active/current 侧。578 只监听 A，不能据此宣称“每任务精确运行份额”。
- **◇ 待运行期复核**：B 的写入是否始终由属主 vCPU 执行、是否存在 NULL/重复写、跨启动阶段是否有其它写者；由 `prof_current_plugin.c` 单变量实验检查。
- 本发现同时确认 248 的 TCB `+0x120 = saved SP`；它不是运行中任务的实时 SP，更不是高水位。
