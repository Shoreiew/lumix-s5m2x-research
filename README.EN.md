> **欢迎交流学习！B站：醒目不醒目** / Welcome to learn together! Bilibili: 醒目不醒目

# LUMIX DC-S5M2X Research

[中文版说明（默认）](README.md)

---

## 1. What this project is

This repository documents an **independent, owner-performed** teardown of the S5M2X firmware and its
attack surface: how the update container is built, how the flash is laid out, what the vendor's GPL
kernel source actually contains, and which interfaces are reachable from a PC, a memory card or a USB
device.

It has **two independent write primitives** — arbitrary plaintext to arbitrary flash addresses
through the update container, and a settings-partition write through the camera's own config import,
both verified on hardware — plus a **4-byte read primitive** (`0x48`, ~512 B/s with a 260-word
session), and **DRAM-only code execution on the real body** (one-shot, battery pull reverts it, see
[docs/373](杂项/docs/373-真机文件式调试台首跑成功.md)); persistent / signed execution is still missing.
The second write primitive turned out
to be a **write-policy bypass**: it changes settings that the camera's own `0x9403` write command refuses.

There is also a purely **offline + emulator** branch: the real S5M2X firmware boots to the camera's
first screen in QEMU, and inside the running guest we get a `uid=0` shell — which gives us, for the first
time, a zero-risk way to *validate a patch* (see [§3.10](#310-the-emulator-a-zero-risk-way-to-validate-patches)).

Nothing here is a "jailbreak" for someone else's camera. Every procedure was performed on the authors'
own body, most of it is read-only or fully reversible, and the destructive steps are explicitly marked.

**Current state: L1 + L2 (DRAM-only) + L4 of L5.**

```
L0  download + unpack firmware                      ✅
L1  write arbitrary flash (any address, plaintext)  ✅  ← we are here
L2  execute custom code (on the device)             ◐  DRAM patch only; battery pull reverts (docs/373)
L3  read arbitrary memory (read primitive)          ◐  0x48: 4 B/read, ~512 B/s
L4  fully decrypt the firmware                      ✅  offline; keys withheld (docs/127, docs/199)
```

> **The core conclusion (updated 2026-12-03, late):** *"We now have two independent persistent flash write
> primitives, and a working read primitive."* `0x48` reads 4 bytes at an arbitrary 64-bit physical
> address (~512 B/s measured). The key sits at `window+0xB90`, so **4 KiB / 4 sessions / ≈8 s** is
> enough for a complete key recovery; 16 KiB takes 19 sessions (~26 s) and adds the 414 B
> runtime-vs-static difference. The bottleneck has moved from *"cannot read"* to *"how much to read"*.

---

## 2. Where the project stands

| Dimension | State | Numbers |
|---|---|---|
| Unpack + decrypt | ✅ all 58 components | V2.7: 58 components; **13** S5M2X versions + **14** S5M2 versions = **27 official packages** |
| White-box coverage | ✅ every image | RTOS / U-Boot / Linux kernel / two rootfs / application / NPU models |
| Version comparison | ✅ byte-exact | S5M2X 13 × S5M2 14; core NR and LUT pipelines show **0 differences** |
| Write primitives | ✅ two | arbitrary flash address (policy-gated) + settings partition (no gate) |
| Read primitive | ◐ 4 bytes/read | `0x48`: arbitrary 64-bit physical address, ~512 B/s; 4 KiB / 4 sessions / ≈8 s gets the key |
| Code execution on device | ◐ **DRAM only** | 373 runs a real shell auto-script + `wr` dump on hardware (212 B patch, one-shot, battery pull reverts); persistent execution still missing |
| Emulator | ✅ first screen, live view, subsystems | home-grown QEMU `s5m2` model (9.2.4); boot chain / storage / USB / lens / audio / sensor / ICC lines closed and merged into one unified build; unified binary regresses 5 PASS / 0 FAIL / 1 SKIP; console is ttyUSI0 `0xE700010`, `uid=0` shell |
| Recovery channel | ⚠️ **split** | still none for `compress_pr` / `loader1`; a factory `.upd` early-boot full-partition reflash channel can rescue Linux / rootfs / `program` bricks (`0x11D3BE710`, zero version threshold) |
| Service mode / EL3 | ✅ verified | `0x9B`/`0x9C`/`0x5C` RAM access; **`0x48` 64-bit address read (4 B/read)**; EL3 stub entry `0x0820CC2C`; 55 MiB RTOS-state window mapped |
| **1080p FULL 60p true PDAF** | ✅ **hardware-verified 2026-12-21** | FULL image area · 1920×1080 all rates (59.94p / 50p / 48p / 47.95p / VFR) native phase AF (focus + full frame + tracking); native `ims25` 1×3 + `T0[42..49]=10`, **29 patches / 172 B** → [443 package §121](S5M2X_V27_字节级全量交付包/03_报告/S5M2X_V27_字节级寄存器级全拆解.md); full evidence folder restored: [1080p-full-60p-pdaf/](1080p-full-60p-pdaf/README.md) |
| Reports | ✅ 604 public | 596 main series (`杂项/docs/`: 126–286, 372–379, 442–825; includes handbook 852) + 8 af-research (root `af-research/`: 000–004b + `机内原生精准追焦优化/` 826, 853) + 1 tutorial (ram-patch-tutorial) + **2026-12-21 FULL 1080p 60p true PDAF** (merged into the 443 package: master table +21 rows `PD2121-*`, report §121); 1–125 are earlier internal records, not published |

---

## 3. Key findings

### 3.1 The update container is not encrypted end-to-end — the flash is plaintext

The `.bin` update package (`UPD\0`) wraps a 0x200-byte header, a 58-entry directory and a payload of
components. 43 of them are wrapped in a **5-round AES-128-CBC** variant; the rest are plaintext. What
matters is that the updater **decrypts before writing**: the flash itself holds plaintext. That is why an
unencrypted component (`flags = 2`) can be written to any address without ever knowing the AES key.
→ [132](杂项/docs/132-全固件解包索引.md), [128](杂项/docs/128-program结构与rootfs分析.md), [docs/127](杂项/docs/127-AES密钥收编与组件重建.md)

### 3.2 A one-byte policy flag gates the signature check — and a service menu writes it

`eep_fix + 0x1801A` is a little-endian `u16` policy value. With `1`, the updater skips the outer ECDSA
signature (the per-component SHA-256 is still enforced). The value is reachable through the factory
**ROM BACKUP** menu (`SDALL→DSC(FORCE)`), which copies EEPROM text files from the SD card back into the
camera with no cryptographic check.

> **One correction worth remembering:** the policy flag is **not** in the UPD package header. There is no
> offset for it there. It lives only in the camera's `eep_fix`. → [docs/183](杂项/docs/183-我们的跳过验签方法.md)

### 3.3 "Where does it go" is a directory field — hence arbitrary flash write

Each 92-byte directory entry has a `logical` field at `+0x14`, which the updater treats as the **target
flash address**. Change it, keep `flags = 2`, recompute the entry's SHA-256 over the new payload, fix the
version words and the container CRC32, and the camera will write your bytes to that address. Verified both
ways: a 64 KiB region turned 100 % `0xFF`, and restoring the original dump produced a **0-byte diff**.
→ [183](杂项/docs/183-我们的跳过验签方法.md)

### 3.4 The complete answer to "why did image quality get worse"

This is the most important result of the third batch.

**One change, then nothing for almost three years.** On the S5M2, **V1.1 (released 2023-03-28)** shipped
V-Log chroma noise reduction at `148/111/74/37` (mild); from **V2.0 (released 2023-06-13)** onward it is
`1023/768/512/256` — pinned to the top of the 10-bit range. Across 27 public packages (14 S5M2 + 13 S5M2X),
the mild version's 4 KB block hash appears **exactly once**; the other **26 versions are identical**,
including the latest S5M2 V3.7 and S5M2X V2.7.

**The boundary is known to the minute.** V1.1 was built 03-15 13:43 (mild); V2.0 was built 06-05 11:42 and
S5M2X V1.1 at 06-05 11:45 — **three minutes apart, both already at 1023**. So there was never a gradual
"each generation gets worse"; there was **one shared source change**.

**The vendor calls it an improvement.** The release note says "improved image quality when shooting with
V-Log". What actually happened is that chroma NR was pushed to its ceiling and the edge-preservation
threshold was disabled, leaving a plain low-pass filter.

**The cost is quantifiable.** At ISO 640, V-Log retains about **40 %** of fine chroma structure (−8.0 dB)
and suppresses chroma noise by about **55 %** (45 % remaining, −6.9 dB), with the **luma channel at 0 dB**.
All seven gain nodes are byte-identical — **the strength is independent of ISO, so lowering ISO does not help**.

**It is irreversible.** Boosting fine chroma by +8 dB brings the texture back and brings the old chroma noise
back with it; SNR does not improve. The real loss sits in three places: 4:2:0 chroma Nyquist, the filter's
frequency-domain zero, and 10-bit quantisation.

→ [docs/190](杂项/docs/190-V-Log色度降噪深挖.md), [docs/197](杂项/docs/197-寻找S5M2X-1.0固件.md),
[docs/200](杂项/docs/200-S5M2各版本V-Log-CNR.md), [docs/187](杂项/docs/187-G9M2画质劣化调查.md)

### 3.5 Recovery: what does not exist, and what does (corrected 2026-12-03)

**The conclusion has two halves: there is still no channel that can rescue `loader1` / `compress_pr`; but
the early RTOS boot path contains a factory `.upd` full-partition reflash channel that can rescue Linux /
rootfs / `program` bricks.**

| Channel you might assume | Reality |
|---|---|
| UPD key combo / boot-time button | **Not a general recovery entry.** U-Boot runs `bootdelay = -2`, `bootcmd` is a fixed string with no branches; `fastboot` / `dfu` / `button` / `gpio` / `recovery` match zero strings |
| Bootloader-level USB download | **None.** No DFU, no fastboot, no UMS |
| Service mode | Only an event gate inside psm — **not** an independent recovery entry |
| Physical UART | **The only live debug channel** — and `usio_uart@e700070` is `disabled` in the factory DTB |
| **Factory `.upd` scan during early RTOS boot (new)** | **Exists.** VA `0x11D3BE710` (S5M2X V2.7) scans `a:\%s.upd` / `a:\%se.upd`, calls the full-partition executor and zeroes its version threshold; 154/154 instructions are identical to S5M2 V3.7. Trigger: SD card inserted + drive dial in position 6 + AF-ON + Playback + GPIO `0x89==1` |

**⚠️ The boundary:** the channel itself lives inside `compress_pr`. Corrupt `compress_pr` and the channel
disappears with it; power loss while writing `loader1` is equally fatal. **It is a recovery channel for
"Linux / rootfs / program bricks", not for "compress_pr / loader1 bricks".**
→ [docs/249](杂项/docs/249-原厂upd紧急刷写通道验证.md)

The original consequence still holds: **the updater itself lives inside `compress_pr`**. If that 16 MiB
component's LZ4 container is damaged — while packing, while writing, or on power loss — the RTOS side only
checks "LZ4 is valid and the output length matches the header". Any failure is a silent `b .` spin: no UI,
no update menu, no serial error. **From the user's point of view, that is a brick.** That is exactly what
the emulator shows when `compress_pr` is deliberately corrupted → [docs/177](杂项/docs/177-模拟器剩余验证.md),
[docs/175](杂项/docs/175-真机改动变砖风险评估.md)

**Batch 4 built the SD-boot piece — and then found the bug in it.** The 409 B SD-first U-Boot script was
verified end-to-end in a minimal QEMU machine; its first version loaded `KERNEL.BIN` / `DTB.BI` outside
U-Boot's known DRAM, so `fatload` was rejected and the boot silently fell back to NAND. The corrected
addresses (`0x404000000` / `0x40C000000`) boot. It is still **not** a recovery channel: U-Boot sits on the
same critical path as `compress_pr`, and no one has shown that the update UI survives a dead Linux/PSM.
→ [docs/207](杂项/docs/207-SD卡启动与恢复通道方案.md), [docs/225](杂项/docs/225-U-Boot补丁的独立验证.md), [docs/223](杂项/docs/223-刷自制固件完整方案.md)

### 3.6 Features that exist but are not offered: the gate is in the product, not the silicon

- **5.7K ProRes RAW**: the firmware really contains four modes (`5728×3024`, 2769 / 2310 / 2217 / 2215 Mbps)
  plus the RCM path, but **neither the menu nor PTP exposes them** — `0x06000014` has no RAW family,
  `0x0600001A` has no RAW profile.
- **Bandwidth is not the reason**: the image backend is ≈ **10.6 Gbps**, and 5.7K RAW needs 6.23 Gbps (58 %);
  GH7 runs the same mode at 2.8 Gbps.
- The counter-intuitive one: **1939 Mbps is not a ceiling**. In the same ProRes quality table, C4K60 is
  **1944 Mbps**, five higher — 1939 is just "529 Mpix/s × 3.666 bit/px" converted into bits.
- **The 1080p frame-rate wall is not bandwidth either**: 10.6 Gbps would allow 426 fps on paper, while the
  actual 180 fps already consumes **99 %** of the sensor's row throughput; true 1080-line ceiling is 163–177 fps.

→ [docs/184](杂项/docs/184-带宽极限调研.md), [docs/188](杂项/docs/188-1080p帧率极限.md),
[docs/182](杂项/docs/182-真机只读普查.md), [docs/153](杂项/docs/153-隐藏功能与未实现功能.md)

### 3.7 Autofocus: PDAF first, DFD only when the aperture gate fails (major correction, 2026-12-03)

Report 194 used to say "DFD is primary, same-frame either/or, DFD first". That is wrong. Reports
**285 / 286** overturn it with instruction-level evidence:

- `0x374450` is **not a DFD test**; it maps **lens position → aperture F-number**. The table is 28 entries
  (`100…2200`) = **F1.0–F22 in 1/3 stops**, indexed by `0xC0C0C0C1` + `umull` + `lsr #0x26` (÷85);
- thresholds are `eep+0x5C26 = 800` (**F8.0**) by default and `eep+0x5C7E = 1800` (**F18.0**) on the special path;
- `0x388100` returns early on **"F-number > threshold" (aperture stopped down)**, not on "DFD available";
  there is **no h/SDM predicate anywhere** in the gate;
- the order is therefore **PDAF first; if the PD area cannot be built, the frame falls back to DFD/contrast**;
  a failure does not switch channels, the next frame re-decides;
- 1080p60 has no PDAF because `h=2` merges the phase pixels in-sensor, not because of the AF layer (`h=1` keeps them).
→ [docs/285](杂项/docs/285-S1R2的PDAF优先能否移植.md), [docs/286](杂项/docs/286-对焦模式重大更正的独立复核.md),
[docs/194](杂项/docs/194-协同对焦判定逻辑.md) (errata header added; original text kept for the record)

"Cooperative" only exists **across frames**: PDAF pushes the lens close, and once AF sequence state 3 is
reached, DFD computes a residual and issues one correction request.

A practical corollary: **PIXEL/PIXEL is not "another resolution" but a 1:1 centre crop**, and it uses the
APS-C family's `h=1` readout — so on the full-frame 1080p60 mode that has no PDAF, switching to
PIXEL/PIXEL **gives you PDAF back**. → [docs/189](杂项/docs/189-三种图像区域对比.md)

### 3.8 The SD-card "faster card is slower" behaviour is the camera's own bug

It is not slow reading — it is **full card re-initialisation on the first error**:

- a read/write error does not drop one clock step; it powers the card down, brings it up, and replays
  `CMD0/8/41/2/3/7/9/ACMD51/CMD6/CMD19`;
- initialisation always starts at the highest mode (SDR104) and walks down — **the better the card, the more
  modes it declares, the more failures it collects**;
- a tuning failure does not lower the clock; it pins the sampling phase to 0 and keeps running at high clock;
- the retry ladder **does not reset the current mode**, so the next attempt's first pass still uses the
  previous (too high) clock and the ladder can spin through several full power cycles;
- `pvc_dfs_lock` serialises both slots' re-initialisation — that is the "slow card + two cards = hang".

Practical answer: **a UHS-II card bypasses it** (UHS-II is probed on a separate path).
→ [docs/179](杂项/docs/179-SD卡速度协商BUG分析.md), [docs/180](杂项/docs/180-SD卡BUG深入分析.md),
[docs/181](杂项/docs/181-SD卡为什么会卡.md)

**Batch 4 explains the escape hatch — and its own trap.** Both slots support UHS-II; `sdd.ko` contains the
complete stack (196 `MD_SD*U2_*` functions), and mode 6 bypasses the UHS-I 5→0 ladder. Measured 137 MB/s
is above the 104 MB/s UHS-I ceiling. But one UHS2 transfer error clears bit 6 and silently drops back to
UHS-I. The root cause of the UHS-I bug is only **8 bytes** in `sdd.ko` (`0x31A8`, `0x2DD20`, optional
`0xD3E4`). → [docs/218](杂项/docs/218-SD卡UHS-II补齐分析.md), [docs/229](杂项/docs/229-SD卡检测逻辑可改性调研.md)

### 3.9 Version archaeology and keys

- **No versions are missing.** S5M2X has 13 public versions (V1.1.2–V2.7.4) and S5M2 has 14 (1.1.5–3.7.4);
  we hold all of them. Panasonic's numbering is not monotonic (1.x → 2.0 → 3.0, two jumps), so the assumed
  "missing V1.2–V1.9" never existed.
- **The two bodies were born together.** S5M2 2.0–3.7 maps one-to-one onto S5M2X 1.1–2.7: same-day builds
  (mostly within 5 minutes), 13/13 identical release dates, and 12/12 identical component-change lists
  between adjacent releases.
- **The key is per model, not per body.** One 128-bit key opens all 14 S5M2 packages and all 556/556
  encrypted components (SHA-256 matching the TOC entry by entry, plus 209 all-zero single-block proofs);
  the same key gets **0 hits** on S5M2X and on nine other models. The correct statement is **"one key per
  model"**; whether a separate per-body key exists inside the camera was not tested.

> Neither key is published. Only the first 8 hex digits of `SHA-256(key)` are kept
> (S5M2X `1948cf9f…`, S5M2 `6a813558`).

→ [docs/191](杂项/docs/191-S5M2X固件全版本搜集.md), [docs/192](杂项/docs/192-S5M2X全版本固件对比.md),
[docs/198](杂项/docs/198-S5M2全版本确认与历代对比.md), [docs/199](杂项/docs/199-新密钥测试.md)

### 3.10 The emulator: a zero-risk way to validate patches

The real S5M2X V2.7 firmware boots to the camera's first screen in QEMU in **7/7** combinations. More
useful: enabling the DTB's `disabled` UART makes `finit` hand you a `uid=0` shell on `ttyUSI1`, and that
shell stays alive even when the camera UI is completely dead.

With it, `/dev/exmem` + `devmem3` can write any physical address — so the DFD, SDM and ARRI patches were
written into the **running camera**, read back byte-exact, with the UI pixel-identical to baseline, and
written back to the original bytes afterwards.

It also proves the patched bytes are actually **executed**: after replacing the DFD per-frame service entry
with `mov w0,#0; ret`, the instruction behind it dropped from **84 executions to 0** within four seconds,
and the caller stopped calling it entirely.

**The limits matter too:** the emulator has no lens and no sensor, so AF and imaging behaviour **cannot** be
validated; "it boots" is not "it works".
→ [docs/166](杂项/docs/166-s5m2-emulator部署.md), [docs/172](杂项/docs/172-S5M2X模拟器握手修复.md),
[docs/173](杂项/docs/173-S5M2X模拟器改动验证.md), [docs/185](杂项/docs/185-模拟器能力极限.md)

**Batch 4 pushed it past the first screen.** Six `ret` presses plus one `wheel-up` after cold boot take it
from "Please set the time zone" into live view (3/3), and the DFD per-frame service then runs at ~5 Hz.
But AF still does not start: there is no lens model, the camera stays in MF/BODY, and `IAFPTSK` sits
blocked on an IAF mailbox that nobody posts to. The lens itself was then brought up: toggling
`0x0DFFB000` bit 2 and answering `0x2AB → 0x002A` gets `attached=1` and a live viewfinder, but AF remains
gated on lens type/capability.
→ [docs/221](杂项/docs/221-模拟器过首屏与AF观测.md), [docs/222](杂项/docs/222-镜头模型与AF跑通.md),
[docs/226](杂项/docs/226-镜头协议逆向与AF跑通.md), [docs/227](杂项/docs/227-AF任务创建条件与喂帧.md)

### 3.11 The rest of the surface is local or dead

`ipcufs` is the only live Linux↔RTOS channel; all 24 `/dev/snrtos*` nodes are `status = "disabled"` in the
product DTS; the `pvc_mass_storage` gadget (PID `0x2834`) never matches the service-mode personality
(`0x2370`). The `0x9108` capability surface is exactly 151 objects, no more.
→ [131](杂项/docs/131-当前能力全面盘点.md), [145](杂项/docs/145-icc与usb_mem设备审计.md), [210](杂项/docs/210-服务模式与易失RAM补丁操作手册.md)

### 3.12 Batch 4: EL3, SMC, and where the memory actually is

- `0x0820CC2C` is not a function: it is entry `+0x400` (lower-EL AArch64 synchronous exception) of
  `VBAR_EL3 = 0x0820C800`, and its 12th instruction is the only `bl` to the PSCI/SiP dispatcher. Any SMC passes it.
- "Taking a photo produces an SMC" is false. The RTOS has only three `smc` instructions (PSCI
  `CPU_OFF`/`SYSTEM_OFF`/`CPU_ON`); the SMC stream on hardware comes from Linux `sdd.ko` writing the NoC window
  around SD DMA. The 23:40 test proved "that photo did not write the card", not "the entry is wrong".
- Service mode's 32-bit address field cannot reach DRAM at `0x4_0000_0000`; the practical read path is an EL3
  stub plus `0x5C` block reads at 250–333 KB/s. The RTOS's live state is concentrated in a **54.92 MiB** window
  (`PA 0x4_1464EE20–0x4_17D3A5F0`), so 55 MiB is enough for all TCBs, queues and stacks.
- A 32-bit CPU alias to DRAM is ~85% unlikely; `0x0` reads back as loader SRAM. If the probe hits, a full dump is
  20–25 min; if not, a burst stub gives 22–55 min depending on batch size.
- The GPU is a **Vivante GC355-class 2D/OpenVG** core, not Takumi GV380; there is no 3D and Linux has no
  DRM/`/dev/dri`.

→ [docs/210](杂项/docs/210-服务模式与易失RAM补丁操作手册.md), [docs/212](杂项/docs/212-RTOS观测方案.md),
[docs/224](杂项/docs/224-DRAM别名探针与dump准备.md), [docs/228](杂项/docs/228-EL3入口与SMC触发方式.md),
[docs/219](杂项/docs/219-GPU型号确认.md)

### 3.13 Batch 5: 0x48 reads DRAM, the blind key sweep, and a corrected recovery story

- **`0x48` takes a 64-bit physical address**: bytes `[6:14]` are one little-endian u64 PA, not a page
  number; one transaction returns 4 bytes in ~3.1 ms. On hardware it read `0x08200000` back as
  `0xAA1F03E0` (`mov x0, xzr`). → [docs/240](杂项/docs/240-0x48协议语义解析.md),
  [docs/241](杂项/docs/241-S1R2如何读1.7MB不挂.md), [docs/242](杂项/docs/242-服务模式大块读命令调研.md)
- **16 KiB is enough to find the key**: scanning the `0x4_0F9E6000` window produced 4,093 candidates,
  exactly one hit at `+0xB90` (fingerprint `1948cf9f9517602f`), 58/58 checks passed.
  → [docs/244](杂项/docs/244-盲扫找钥匙方法与通用脚本.md), [docs/246](杂项/docs/246-从零到破解的完整流程.md)
- **The recovery story has two halves**: no channel can rescue `loader1` / `compress_pr`; a factory
  `.upd` full-partition channel during early RTOS boot (VA `0x11D3BE710`, S5M2X V2.7) can rescue
  Linux / rootfs / `program`; 154/154 instructions match S5M2 and the version threshold is zero.
  The channel itself lives inside `compress_pr`. → [docs/249](杂项/docs/249-原厂upd紧急刷写通道验证.md)
- **27 versions did not remove features**: 1,077 components match SHA-256 with 0 FAIL; the only net
  removal is one `420/8-L` quality filter (16 recording modes remain; the format count stays 103→103).
  → [docs/247](杂项/docs/247-版本更新中砍掉的功能.md)
- **510 TCBs**: the hardware dump contains 508 application TCBs plus 2 kernel tasks missed by the
  window; the stack area is 18.809 MiB, with 2.02% used at snapshot time (not a peak).
  → [docs/248](杂项/docs/248-508个TCB的真机实测数据.md)
- **De-Linux-ification is unrealistic**: 30–60 person-months, more than the maintenance it saves;
  keep Linux and fix U-Boot / drivers instead. → [docs/250](杂项/docs/250-去Linux化与重构路线.md)

### 3.14 Batch 6: the DDR training record, the accessibility map, and the EL3 stub post-mortem

- **The DDR training record is `0x65F8` = 26,104 B, not `0x247C` = 9,340 B**: a 0x4BF-entry
  self-describing table at `+0x4000` (8 B each: register index + low/high) maps the anonymous
  0x902 image back to real PHY registers; the save routine ends with `cursor += 0x25F8` and writes
  NAND partition 1 sector 0. → [docs/251](杂项/docs/251-DDR训练结果解析与8GiB定论.md)
- **8 GiB physical, 6 GiB addressable**: the teardown confirms 2×4 GB LPDDR4X-4266; the measured
  boundary is `0x5_80000000`, and one 32-bit read past it aborts on the bus; loader1 only trains
  PHY and does not program DRAM-controller rank / capacity / decode.
  → [docs/251](杂项/docs/251-DDR训练结果解析与8GiB定论.md)
- **Why 0x48 cannot read above `0x4_80000000`: a TrustZone world boundary**. The 0x48 physical read
  is a Linux user-space mmap (`/dev/exmem`), i.e. the non-secure world, which sees only a 2 GiB
  window; video remains at `0x4_C27E0000`, and RTOS/ISP live in secure EL1. What 236-d needs is a
  readability caveat, not an address fix. → [docs/253](杂项/docs/253-DRAM可访问地图重绘.md)
- **The three EL3 stub defects**: the 116 B stub swallows every SMC (the SD DMA window is never
  updated); the 156 B stub uses the SiP arguments as a cache-flush range (2.69e9 iterations,
  matching the observed 4 s / 11 s hangs); the 224 B stub did execute — it wrote the arm magic
  back at the end, so it looked as if it had not. → [docs/230](杂项/docs/230-EL3读flash失败根因分析.md),
  [docs/234](杂项/docs/234-224B-stub不执行原因分析.md)
- **The flash sits on the RTOS side**: no hot-shoe/flash node in the device tree, no `stb_*` in the
  kernel or rootfs; the report triages external flash faults by recognition / settings / protocol /
  exposure. → [docs/231](杂项/docs/231-闪光灯故障分析.md)

### 3.15 Batch 8: 4 KiB to the key, the TrustZone boundary, and the SMU ledger

- **4 KiB / 4 sessions / ≈8 s is enough to recover the key**: the key is at `window+0xB90`
  (2,960 B), so there is no need to read 16 KiB; 16 KiB only adds the 414 B / 115-run
  runtime-vs-static difference. Measured: `blindkey.py fetch` reached 7,004 B in 7 sessions
  (519.1 B/s) before wedging; `d48dump.py` read the full 16 KiB in 19 sessions (512.7 B/s).
  → [docs/244](杂项/docs/244-盲扫找钥匙方法与通用脚本.md) (top addendum), [tools/blindkey](杂项/tools/blindkey/README.md)
- **`0x4_80000000` is a TrustZone boundary, not the DRAM size**: EL3 wrote three `MILBEAUT`
  records plus 384 KiB of `0xFF` above it, so >2 GiB is writable; the non-secure world (and
  therefore 0x48) sees only a 2 GiB window. → [docs/254](杂项/docs/254-安全世界读取方案.md),
  [docs/260](杂项/docs/260-8GiB实际占用审计.md)
- **The SMU ledger has 1000 slots, only 119 used**: 1.73 GiB is registered; "4 GiB non-secure /
  2100.52 MiB free" was a ledger view, not readability. → [docs/255](杂项/docs/255-SMU内存分配完整解析.md)
- **The emulator was synced to `eeb9469`**: 53 commits / 49 files, 15/15 QTests pass; still no
  8 GiB support. → [docs/256](杂项/docs/256-s5m2-emulator更新.md)
- **The factory `.upd` recovery channel returns `0xC201` in QEMU**: the handler can be forced to
  run, but the normal boot path never reaches it and it writes no NAND, so "self-made package
  can be flashed" still has no evidence. → [docs/258](杂项/docs/258-恢复通道QEMU验证.md)
- **S1R2 audit**: removed copied 114-word / 36-session / 928-frame parameters; the recipe is now
  190/260 words, one process per session, no USB reset; `blindkey.py selftest` 15/15.
  → [docs/261](杂项/docs/261-S1R2影响审计与清理.md)
- **SD-card boot has two layers**: at the U-Boot layer it is practical — patch only the U-Boot
  inside `program`, use an MBR+FAT32 rescue card with the official `kernel.gz`/DTB, and QEMU
  reaches `Starting kernel ...`; no card falls back to NAND. At the Boot ROM layer it is still
  unusable: loader1 only reads NAND and has no SD header fields, and the retail MDR is NAND.
  → [docs/262](杂项/docs/262-SD卡启动系统深挖.md)

### 3.16 Batch 9: the 450 MiB low-memory ledger, and the af-research focus series

- **The 450 MiB "unattributed" memory is not hidden memory — it is an address-space complement**:
  the low region `0x4_00000000–0x4_2D0E0000` is 720.875 MiB; seven known owners account for
  325.0237 MiB and six holes for 395.8513 MiB. After 308 hardware `0x48` point reads, real data is
  **≈67.693 MiB (15.0%)**, `0xFA` fill is 9 MiB (2.0%), and ≈374 MiB (83%) is zeros / `0xFF` /
  single-offset pseudo-values / alignment / reserved. → [docs/265](杂项/docs/265-低区450MiB未归因内存真相.md)
- **The SMU pool starts at `0x4_2D0E0000` and never enters the low region**: the lowest non-secure
  allocation is exactly at the pool start; zero allocations below it. → [docs/265](杂项/docs/265-低区450MiB未归因内存真相.md)
- **`0x4_2` is readable**: `0x4_20000000` returned `0x40F1FBE7` (float 7.562), so report 253's
  "secure world" label was wrong; the real wall is `0x4_80000000`. → [docs/265](杂项/docs/265-低区450MiB未归因内存真相.md)
- **1080p60 full-frame has no PDAF because of horizontal merging, not silicon**: mode 18
  (3042×1718, h=2, v=2) adds the left/right half-pixels away; the same sensor already has mode 23
  (6084×1352, h=1, v=3, 60p) with field-identical timing (HD=616 / VD=2600).
  → [af-research/003](af-research/003-四个为什么.md)
- **13×5 is not a 12:1 downsample of the 779 PD points**: `0x3915B0` is a pure geometric leaf
  function (box → rectangle), and S1R2 has an instruction-for-instruction identical copy.
  → [af-research/003](af-research/003-四个为什么.md)
- **The two 4-byte patches are not "PDAF-first"**: they make the PD area get built even when DFD is
  available; `0x374450` itself is not bypassed. → [af-research/003](af-research/003-四个为什么.md)
- **Nikon Z6 3.80**: the eg module is loaded at `0x10000000 + offset`; the dec container is
  `0x20 sig + 0x20 spaces + 0x40 dir + 4×32 B entries + 0xD0 payload`; the task manifest has 277
  entries of 28 B; ex1620 is not the task creator and the PDAF/CONTAF/AFLENS entries remain unfound.
  → [af-research/004](af-research/004-尼康对焦运作逻辑.md),
  [004b](af-research/004b-尼康AF任务入口.md)

### 3.17 Batch 10: the aperture gate, the SD-boot master report, and no software recovery for `compress_pr`

- **Major AF correction (194 overturned)**: `0x374450` is an aperture/F-number gate, not a DFD gate; the
  order is **PDAF first, fall back to DFD when the gate fails**. No h/SDM predicate in the gate;
  1080p60 lost PDAF because of `h=2`.
  → [docs/285](杂项/docs/285-S1R2的PDAF优先能否移植.md), [docs/286](杂项/docs/286-对焦模式重大更正的独立复核.md)
- **All five h=1 patches verified in QEMU**: SDM14 struct, TG record, eSM42→SDM14 (through the real
  selector `0x83CCF0`), and two per-mode constants. That verification report itself carries non-target-model
  values and stays local.
- **Ten AF parameters matched 10/10 on hardware**: the camera takes the default F8 branch
  (`cam+0x14F8=0x101` / `cam+0xBA4=0x400C`).
- **eep write is prepared but not performed**: patch and rollback list ready; preconditions in
  [docs/282](杂项/docs/282-compress_pr变砖的恢复方案.md).
- **Three SD-boot paths**: A patch U-Boot (actionable, 264 B diff for min2), B stub loader1 (external study,
  no ROM dump), C stubby (compiles, but ARMv7 cannot reach the high DRAM window — needs an AArch64
  trampoline + DDR init + signature). → [docs/268](杂项/docs/268-SD启动与救砖总报告.md),
  [docs/269](杂项/docs/269-stubby移植SC2006B.md)
- **A broken `compress_pr` cannot be recovered in software**: RTOS spins at the LZ4 check (`b .`), so the
  service mode / updater / USB never come up. Only the loader1-stage factory `.upd` full-partition channel
  can rescue Linux / rootfs / `program` bricks. → [docs/282](杂项/docs/282-compress_pr变砖的恢复方案.md)
- **CineD quote corrected**: CineD never tested the S5M2/S5M2X; the wording was personal taste, not a proof.
  → [docs/275](杂项/docs/275-CineD的V-Log降噪证据溯源.md), [docs/274](杂项/docs/274-S1M2与G9M2的色彩管线对比.md)

### 3.18 Batch 11: the file-based debug console, the left-half viewfinder, RTOS injection, and four bottom-layer maps

- **HJ Shell has 185 commands, not 35**: 15 built-ins (table at file `0x1D61940`) + 170 externally registered
  commands (table VA `0x11FD25D18`, count `0xAA`), including arbitrary memory/register read-write, VOU/plane/
  AVIO debugging, EEPROM writes and file `wr/rd` — a complete debugger that only lacks a console backend.
  → [docs/372](杂项/docs/372-HJShell能力全图与文件式调试台方案.md)
- **The file-based console works on hardware**: a 212 B / 4-descriptor DRAM patch makes the shell execute
  `AUTO.TXT` from the SD card at boot; both `wr` lines wrote `TEST.BIN` / `DESCB.BIN` and their bytes match
  live memory. The hook sits in shell init, so the UI hangs at "Please wait" and a battery pull is the
  rollback; the next version moves the trigger after live view starts. This is the first usable **DRAM-only
  code-execution** mode. → [docs/373](杂项/docs/373-真机文件式调试台首跑成功.md)
- **The left half is the display end showing a 3042-wide source rectangle 1:1**: `VdOut[18]` is 3042×1718,
  and rewriting it to 6084×1138 changes nothing — the display does not read the VdOut/plan/desc chain. The
  vout register table has 13 physical segments, but `wr` / `0x5C` MMIO reads all fail, so an **EL3 read stub**
  is required. → [docs/375](杂项/docs/375-取景左半机制收敛与VOU寄存器地址.md),
  [docs/376](杂项/docs/376-ConsoleTee补丁定案与读桩状态.md)
- **Console tee is finalised**: `vout` printing is dropped by two printf gates (enable byte 0, global pointer
  0), so the ring stays zero; three patches (write-entry branch, forced printf object, `JTUO` buffer in the
  ring) plus an EL3 write stub recover the text without touching flash.
- **The RTOS is a library-style T-Kernel and the boot chain does not verify signatures**: 510 TCBs, 54.92 MiB
  BSS/heap, all business tasks in `compress_pr` (416 entries) + postboot (92 entries). Three injection paths:
  one-shot SD loader, shell auto-script, persistent postboot; app / `program #0` bricks are unrecoverable.
  → [docs/377](杂项/docs/377-RTOS底层机制与软件注入.md)
- **Colour science at the bottom**: the whole R2Y `0x16300000` register chain; eep offsets of every 13-version
  frozen block; CC2's nine matrices (V-Log `540 −39 11 / −20 591 −59 / 32 −306 786`), gamma's 49 nodes, the
  TDL 17³ LUT; five lowest-level knobs; **ims 181 registers and SDM are not colour surfaces**.
  → [docs/378](杂项/docs/378-色彩科学最低层参数.md)
- **AF / metering / AI at the bottom**: a hard-wired 41×19 PD grid, the `0x374450` aperture gate (default F8,
  special F18), the `0x388100` qualification chain and 16-slot frame ring; metering via CE_STAT_AEAWB +
  RTOS decision; AI only selects the region (320×256 → 7×VPMN → 13×5). **PD sets focus, AE sets exposure,
  AI only sets where to look.** → [docs/379](杂项/docs/379-对焦测光AI最底层逻辑.md)
- **Two corrections along the way**: the README's earlier "ThreadX RTOS" is **T-Kernel 1.00.01** (377 gives
  510 TCBs, TCB stride `0x150`, `tk_cre_tsk`), and 140's "35 shell commands" is **185**.

---

### 3.19 Batch 13 (2026-12-09 – 12-14): the 60p/FULL16:9 campaign, the USB-C debug console, and in-camera native AF

- **USB-C debug console on hardware**: after flashing v9.3a (UPD `0x0361`) the camera enumerates as
  `04da:2380` ("LUMIX S5M2X ACM debug"); opening `/dev/cu.usbmodem1102` gives a root shell (`id` -> `uid=0`).
  This is the first usable console besides UART and the entry point for every later on-device experiment;
  full failure-to-success post-mortem in 503 / 511 / 512. -> [docs/511](杂项/docs/511-真机USB-C调试控制台打通-20261209.md)
- **Emulator: seven lines closed and one unified build**: boot chain (521), storage/SD (522), lens (523),
  audio (524), sensor/3A (525), USB/dwc3 (520/526) and ICC (527) each closed; the unified model
  (12,060 lines / 40 hunks) builds once and regresses **5 PASS / 0 FAIL / 1 SKIP**, with a pixel-identical
  first screen; console confirmed at ttyUSI0 `0xE700010` (the old `0xE700070` is void).
  -> [docs/530](杂项/docs/530-模拟器整体收束与回归-20261210.md), [docs/535](杂项/docs/535-模拟器统一构建与回归-20261210.md)
- **60p / FULL16:9 PDAF campaign (534–808, ~360 reports)**: the earliest break is that the **video request
  layer never asks for PAS/PDAF output** (534); CE is configured but no PD data appears (554); the real path
  is the **w21 bypass** (559); the D1 registration-chain fix makes layer A fully correct for the first time
  (572/601) but recording still corrupts the image; `T0[42]=10` is the error source (603); the fatal mechanism
  is a mixed registered/computed tuple (788). Current state: **FULL16:9+PDAF is not end-to-end** — P6 alone
  produces a FULL16:9 file with PD=0, P3 alone gives live view but recording corrupts, `eSM46->SDM24` fatals in
  1 s; the last candidates are A9b/A10/A7. -> [docs/788](杂项/docs/788-FULL60PDAF全量总文档-20261214.md)
- **Native ARRI LogC3 in firmware**: S1M2's "native ARRI" is one gamma set (set 11) plus two 208 B records,
  and the curve is standard LogC3 EI800; S5M2X already has all required structures (gamma-set stride `0x48`,
  nine V-Log record slots, TDL 17^3 table); what is missing is the data and the switch path.
  -> [docs/544](杂项/docs/544-S5M2X固件原生ARRI-结构与补丁设计-20261211.md)
- **camprof**: host CLI + emulator probe + optional read-only in-camera agent; the emulator B-address route
  (`0x1_17D295A0`) closes for RTOS task observation, but exact per-task CPU time is not attainable under TCG.
  -> [docs/580](杂项/docs/580-camprof完整技术方案与可行性定稿-20261212.md)
- **In-camera native AF N1 / N1-B**: focus smoothing enters factory history and changes later scoring;
  N1-O keeps factory history and smooths only the output (restores the factory score but changes the first
  slot); N1-B inlines the subject-box mapping before the commit point and clamps inside the box, holding
  60 points on the same counter-example, with a four-version diff and a 390-cell regression passing.
  -> [docs/801](杂项/docs/801-S5M2X机内原生追焦研究-20261214.md)
- **Rescue chain closed (this body)**: `loader1=s3` here; PLAY+half-press is a black-screen trap, so the rescue
  chain is dead — no NAND writes without a programmer / second body. -> [docs/468](杂项/docs/468-救援链黑屏定位-20261209.md)

---

### 3.20 Batch 14 (2026-12-15): hardware PDAF positioning, AF Lab, and the feature base

- **A12-W on hardware: FULL 16:9 59.94p recording works** (361 baseline = T0[46]=10 + SDM10 h1v3 16:9 window + map/TG/VdOut):
  live view and recording normal, file is full 1920x1080; C/D batches (eSM63 alias) corrupt the image / fatal on the body.
  -> [docs/809](杂项/docs/809-A12W真机-AB批通过-CD批花屏-20261214.md)
- **True PDAF is still not achieved, but the root-cause chain is complete** (810/811): PD data travels the **fill chain**
  (eSM42/row66/67 -> SDM18 h2), while the 361 patch only changes the **file chain** (eSM46/row109/110 -> SDM10 h1):
  the file is 1080p but PD=0. 810 records 10 paths and 15 hardware failures; 812-820 provide the hardware runbook,
  open-item ledger (L01-L113: 90 closed / 23 need hardware) and offline preflight (848 PASS / 0 FAIL).
  -> [docs/810](杂项/docs/810-真机PDAF定位总报告-20261214.md), [docs/819](杂项/docs/819-上机实测执行单-v2-20261215.md), [docs/820](杂项/docs/820-离线收口与上机就绪清单-20261215.md)
- **443 delivery package gains chapters 119/120**: 119 = PD/PDAF consumer-side chain (f_entry -> product -> End -> StatPas -> CE -> PD -> AF, §119.0-§119.44);
  120 = full parameter review and second deep dive (20,883/20,883 master RIDs, 1,334/1,334 version RIDs; 1,414 functions / 375,694 instructions decompiled;
  59 open, 93 safely skipped, 0 version-open); the standalone review attachment was merged into `S5M2X_V27_字节级全量交付包/37_参数复核20261215/` (merged delivery folder: 5,180 files / ~101.3 MB).
- **AF Lab v3.3-v3.5** (821-824): borrows Sony/Nikon identity holding and blocked-response levels; offline A/B shows hold strategies
  cost heavily in same-class crossing scenarios (v3.2 -> hold2 p95 35 -> 625 px), so outputs are advisory only and do not replace in-camera slot selection.
- **S1M2E comparison** (824/825): S1M2E's "full-width 60p" is **h=1**, not h=2; event 0x11 / state 0x2004 upstream matches S5.
- **Feature base `lumix-core/`** (new top level): offline plugin host + single-file Chinese menu (1140 factory items, 8 themes,
  device-side menu and emulator OSD safe-area experiments). -> [lumix-core/README.md](lumix-core/README.md)
- **`arrilogc3/` extended to 636-664**: S1M2E full-system emulator milestones (first screen, init/finit, PSM, P0 alarm closure)
  and the S5M2X in-camera ARRI LogC3 menu (RAM-injection milestone). -> [arrilogc3/README.md](arrilogc3/README.md)

### 21. Batch 15 (2026-12-17): S5M2X built-in ARRI LogC3 — S1M2E-native 1:1 validated on camera

- **Final data chain**: only gamma **set54 rec27/rec28** are changed to variantC (official rec89 X/Y, Y+95 to
  compensate black0); the 3D LUT is the **S1M2E native LogC3 17³ table** (TDL id9); CC0/CC2 come from S1M2E
  LogC3; UI reuses the hidden `code12=Like2100(HLG)` slot; selection is one byte `+0xE0C=0x0c`. Other 19 visible
  items untouched. -> [665](arrilogc3/665-S5M2X-ARRI-LogC3-原生实现对照与数据缺口-20261217.md),
  [666](arrilogc3/666-S5M2X-ARRI-LogC3-S1M2E原生1比1-可上机包-20261217.md)
- **First end-to-end RAM-only camera run**: probe → Stage A (20 writes) → Stage B (7,558 devmem3 commands,
  60,436 B; rec27/28 + CC10 + TDL read-back PASS) → E0C selection; state
  `(E0C,E1A,E17,E4FF)=(0x0c,0x10,0x0c,0x00)`.
- **Same-exposure tripod Standard→ARRI**: meanY 39.8→83.4, p5 3.0→48.1, relative contrast 2.05→0.64,
  chroma 8.9→4.8, no 255 clipping → consistent with the LogC3 log response. No S1M2E reference photo yet;
  the icon still says HLG 2100 (known UI boundary).
- **New how-to**: [667 tutorial](arrilogc3/667-S5M2X-ARRI-LogC3-改造教程-20261217.md) +
  [`arrilogc3/s1m2e_1to1/`](arrilogc3/s1m2e_1to1/README.md) reproduction pack (`apply_camera.py`,
  `prepare_data.py`, CSV tables, manifest, runbook; `.bin` files are rebuilt from CSV and SHA-256 checked).

### 22. Batch 16 update (2026-12-18): CamTop performance monitor v2.3 — source + runnable app published

- **New top-level folder**: [`CamTop性能监测软件/`](CamTop性能监测软件/README.md) — native macOS 14+ / Apple Silicon **read-only** performance & memory monitor; reads `/dev/exmem` and `/proc` via the USB-C debug console (`04da:2380`); no writes to camera RAM/NAND/firmware/SD. Ships **v2.3 (build 15)**: source (Swift + `build.py` + camera-side `readmem`/`camrec` tool sources & prebuilt binaries), runnable [`CamTop.app`](CamTop性能监测软件/软件/CamTop.app) / [`CamTop-Mac.zip`](CamTop性能监测软件/软件/CamTop-Mac.zip), docs and previews.
- **Features**: Overview (Linux CPU3/memory + RTOS three cores); Task detail (508 tasks, per-core Top10/functional groups/single depth scan + continuous recording); **Sampling** (5/2/1 Hz; same frame collects four cores + Linux RAM + **SMU used/slots/secure split** + **RTOS task stack** + **per-core Top3 tasks**; auto-generates a 1200×1040 chart and 20-column CSV; measured 10 s / 51 samples = 4.98 Hz); **SMU/RTOS memory** panel (1000-slot ledger + RTOS ledger + task stacks); log replay / SD offline recording.
- **Peak Top3 with Chinese business labels**: at each core's peak sample, the top three tasks are shown (TSK name + Chinese business + busy%). Based on 443 delivery-package entry evidence: TSK1042 main event loop (preview/capture state machine), TSK1043 raw-file worker (DNG/CameraIFD), TSK1173/2253/4307 PBLM reduction tasks 1/2/3 (AF phase detection), TSK4285 graphics/display (postboot1), TSK4304 menu/UI (unverified); the rest are "other anonymous task (unverified)". The 443 audit notes anonymous TSKs are not in the 127-template table, the 236-b "subsystem" column is actually TID+155, and the function list covers only 6/310 anonymous entries; 577's AF-context readings came from the next array (corrected by 580), so the old "AF decision chain" label for TSK1042/1043/1019/1021/1022 was withdrawn.
- **SMU/RTOS memory measurements**: SMU 122/1000 slots, 1792.48 MiB (23.99%, non-secure 1295.48 / secure 497.00 MiB), briefly ~4.0 GB under heavy load; RTOS ledger = static 124.74 + fixed 182.27 + dynamic SMU ≈ 2.05 GiB; task stacks 0.32–0.34 MiB / 17.65 MiB. Caveats: only ledger metadata is read (no buffer contents); ledger free ≠ Linux-readable free (`0x48` low-2 GiB window).
- **UI cleanup (since v2.1)**: removed the "manual per-core record" bar and operation markers; removed the "来源 / 模拟器记录" picker and `scenes.json` resource.
- **Verification**: `CamTop.app --offline-check` PASS; public `源码/` rebuilt standalone in a temp dir (v2.3/build 15) PASS; zero broken `.md` links, compliance scan CLEAN; internal test fixtures/memory dumps used by `Tests.swift` are not shipped (see [`PUBLISH-NOTES.md`](CamTop性能监测软件/PUBLISH-NOTES.md)). Docs: [SMU/RTOS memory snapshot](CamTop性能监测软件/文档/smu-rtos-memory-20261217.md), [performance impact analysis](CamTop性能监测软件/文档/perf-impact-analysis-20261217.md), [443 task identity audit](CamTop性能监测软件/文档/task-identity-443-20261217.md); previews: [real sampling chart](CamTop性能监测软件/预览/freq-chart-real-top3-cn-20261217.png), [sampling page](CamTop性能监测软件/预览/sampler-memory.png), [per-core tasks](CamTop性能监测软件/预览/core-task-breakdown.png).
- **2026-12-19 update (v2.4 / build 16)**: added **accelerator / dedicated-module monitoring** (9 task-busy proxies: GPU 5, NPU-AI worker 2, AF-only 5, ISP 76, postboot3 74, postboot1 7, postboot5 11, Sensor 12, Audio 2) + **read-only hardware status probe** (GPU2D HI_IDLE_STATE / CNN CACTIVE / XM6 PSUMON0 via `readmem hw`, experimental) + **wait/ready state sampling** (`readmem states`, 20 Hz, active/current B + TCB queue links → run/ready/wait/other + wake/s) and **non-CPU% (100−busy)**; tightened attribution after the 248/236-b/443 audit (NPU vs AF split; postboot3/1 no longer blanket-labelled VCL/graphics). See [`CamTop性能监测软件/README.md`](CamTop性能监测软件/README.md) and [`文档/task-identity-wait-audit-20261219.md`](CamTop性能监测软件/文档/task-identity-wait-audit-20261219.md). **Real-camera validation on 2026-12-20 passed**: `readmem hw` read GPU2D idle=`0x7FFFFFFF`/model `0x355`, CNN_CTRL1=`0x0000F411` (CACTIVE=1), PSUMON0=`0x00030003`; `readmem states` 100 samples/20 Hz (avg run 3.0 / ready 194.7 / wait 304.8 / other 5.5); 5 Hz sampling 51 samples/10 s, 29-column CSV, 2400×2500 chart; state classification remains inferred.

### 23. Batch 17 (2026-12-21): FULL 1080p 60p true PDAF achieved — native ims25 1×3 reused, 29 patches / 172 B

- **FULL image area · 1920×1080 all rates (59.94p / 50p / 48p / 47.95p / VFR) native phase AF verified on hardware**: focus + full frame + tracking. Merged into the 443 package: [§121](S5M2X_V27_字节级全量交付包/03_报告/S5M2X_V27_字节级寄存器级全拆解.md) + 21 rows `PD2121-*` in `05_数据/master_rows.csv` (20,883→20,904) + `02_总表` XLSX.
- **Why it works**: it no longer ports S9 #19 (S9 TG 851/869/1882 + 888B causes speckle + OSD117 on S5M2X); instead it reuses the native **`ims25` 1×3 phase readout** (`SDM[10]`, `map10→0x03`, `T0[42..49]=10`) and fills the SDM10 descriptor per the S5M2X 7×u16 phase layout (out1/out2, `+0x70=0x11D3B8340` ÷3 callback) + OB(24,8) / VdOut10 OB(24,6) + TG linebase 200 + 12-row param byte7=1; only the two v6 gates (8 B) remain (no nop1/nop2/a1_pick).
- **Merged**: 443 package `03_报告` §121 (29-seg table / SDM10 192B / VdOut10 44B hex / facts / verification), `05_数据/master_rows.csv` `PD2121-*` 21 rows, `02_总表` XLSX.
- **PDAF work concluded for now (2026-12-21).**


### 24. Batch 18 (2026-12-22): new top-level「谷歌相机算法」and「防抖算法」projects, native precision-AF topic, root layout cleanup

- **New top-level folder [谷歌相机算法/](谷歌相机算法/README.md)**: complete C99/NEON computational-photography stack — Google HDR+ Stage 1/2, Night Sight 15-frame, Super Res Zoom 2×, Pixel 5+ bracketed HDR, the LiveComposite `0x4DF4D0` 1:1 streaming kernel, DNG/PPM/`.cube` export and 24MP real-shot results. [`google_hdr_patch/`](谷歌相机算法/google_hdr_patch/) adds a 59-entry additive dual-slot menu (`GHDR Fast` / `GHDR Full`) and a hands-free OSD hint. See [README](谷歌相机算法/README.md).
- **New top-level folder [防抖算法/](防抖算法/README.md)**: 13 in-camera video-ISP / MAX-LOCK stabilisation patches (full-range `BIS+OIS+EIS=1000` matrix, Walk 3.3× IIR, pristine V-Log CNR 4KB, PDAF F18, 13-step 3DNR, cinema-rolloff TDL) + Google L1-Optimal / MeshFlow offline stabiliser + Gyroflow-style quaternion de-jitter + 5-frame 2D DFT video denoising.
- **New topic [af-research/机内原生精准追焦优化/](af-research/机内原生精准追焦优化/README.md)**: 4-module 660 B precision AF stack (`CellHyst` / `MovLock` / `SlotHyst` / `TailZero`) + P0 (60p full-rate 60 Hz PDAF + S1R2 AF-C), B3v2 and ROI2x; includes [report 853](af-research/机内原生精准追焦优化/853-机内原生精准追焦全栈优化与真机验证总报告-20261222.md) and [826](af-research/机内原生精准追焦优化/826-AF移动框历史判分与选槽回归-20261216.md).
- **New document**: [852 · S5M2X full-stack computational photography & video-ISP / super-stabilisation integration handbook](杂项/docs/852-S5M2X全栈影像与超级防抖整合实施总手册-20261222.md).
- **Root layout cleanup**: project folders remain at the repo root (`af-research/`, `ai-recognition/`, `arrilogc3/`, `lumix-core/`, `CamTop性能监测软件/`, `1080p-full-60p-pdaf/`, `S5M2X_V27_字节级全量交付包/`, `谷歌相机算法/`, `防抖算法/`). Shared reference items `docs/`, `projects/`, `images/`, `visual/`, `tools/`, `data/` moved under [杂项/](杂项/README.md). Standard GitHub files stay at the root; all repo-relative links and indexes were synchronised.
- **Delivery package synced**: [S5M2X_V27_字节级全量交付包](S5M2X_V27_字节级全量交付包/README.md) `05_数据/master_rows.csv` gains 60 rows `GC22-*` / `STAB22-*` / `AF22-*` (20,904→20,964); `03_报告` gains chapter 122 (Google HDR+ / video ISP / super stabilisation) and chapter 123 (in-camera precision AF); `02_总表` XLSX details, WF sheets, overview and register/component/evidence indexes were synchronised. ⚠ The Google HDR 17³ TDL and cinema TDL use the same three planes and are mutually exclusive (§122.6).


---

## 4. Two write primitives

| | **Primitive A — update container** | **Primitive B — config import** |
|---|---|---|
| Mechanism | a UPD package with a `flags = 2` record whose `logical` address is redirected | `0x9422 [0x080000A2]` + the 8,969,677-byte CAMSET blob |
| Preconditions | service mode → `ROM BACKUP → SDALL→DSC(FORCE)` sets policy `1` | a normal USB tether session (`0x1002` + `0x9102`) |
| Writes to | **any flash address you name** | **the settings partition only**, at offsets the camera chooses |
| Integrity gate | per-component SHA-256, container CRC32, ECDSA (skipped by policy `1`) | **one additive checksum byte** |
| Granularity in the verified test | a 128 KiB component region | one byte |
| Reversible | only where the camera exports a text backup | **yes** — re-import a saved export |
| Verified | 64 KiB → 100 % `0xFF`; restore = 0-byte diff | photostyle, ISO and five `0x9403`-refused settings applied and confirmed; restore = 0-byte diff |
| API restrictions | n/a — it does not go through the API | **bypassed** — `0x9403` returns `0x201D`, the import returns `0x2001` |
| Coverage | n/a | **the blob's fields only** — AF mode and drive mode diff 0 bytes |
| Risk | **brick** if the target is on the boot path | settings corruption only |
| Detail | [183](杂项/docs/183-我们的跳过验签方法.md), [183](杂项/docs/183-我们的跳过验签方法.md) | [130](杂项/docs/130-松下固件猎奇发现录.md), [156](杂项/docs/156-隐藏色彩与服务菜单.md) |

A is a general-purpose writer behind a high barrier. B is a low-barrier writer confined to one partition —
it cannot name an address, cannot touch `eep_fix`/`program`, and cannot read flash. Neither primitive reads
back the existing contents of flash or RAM.

But B has one property A cannot match: **its reach is not the API's reach.** The settings write command
`0x9403` refuses a group of fields with `0x201D` — `videoformat`, AF mode, drive mode, shutter, aperture,
exposure range, WB colour temperature — and the config importer has no such check. **The policy lives in the
command handler, not in the settings store.**

| Field | Offset | Encoding | Application evidence |
|---|---|---|---|
| `videoformat` | `0x000A06` | format family + 3 | PTP read-back: `0x9408` → `3` |
| WB colour temperature | `0x00D98E` | `u16` LE, Kelvin | **screen** → 5,000 K |
| aperture | `0x00DA83` | `2·log2(N)` — f/8 → 6, f/11 → 7 | **screen** → f/8 |
| shutter speed | `0x00DAA6` | `256 × Tv` — 1/125 → `0x0700`, 1/100 → `0x06AB` | **screen** → 1/100 |
| shutter mode (speed / angle) | `0x002CBA` | `u8`: 0 = speed, 1 = angle | **screen** → unit switched to speed |

Two more are **not in the blob at all**: AF mode (`0x02000071`) and drive mode (`0x02000081`) produce a
0-byte diff when changed in the menu. The config partition is a *subset* of the camera's settings.
→ [156](杂项/docs/156-隐藏色彩与服务菜单.md)

### 4.1 Remaining directions

One piece is missing, and every live path ends at it — **a read primitive**.

| # | Direction | Why it is still open | Detail |
|---|---|---|---|
| 1 | **Direct I/O trigger** | the only known route to arbitrary physical read; blocked by the camera's format-first USB admission | [135](杂项/docs/135-松下固件猎奇发现录II.md) |
| 2 | **`ptpip` 15740 pre-auth overflow** | single packet, `packet_length − 0x1C` into a 220-byte BSS buffer | [137](杂项/docs/137-内核与模块深度分析.md) |
| 3 | **Finish the settings map** | the bypass works and five fields are proven; exposure range is unmapped | [156](杂项/docs/156-隐藏色彩与服务菜单.md) |
| 4 | **Blind `program` tail write** | needs a verified dump first — and there is **no recovery channel** (§3.5) | [175](杂项/docs/175-真机改动变砖风险评估.md) |
| 5 | **The 78 untested opcodes** | `0x9423`, `0x9607`, `0x9902`–`0x9904`, `0x9922`–`0x9924` | [131](杂项/docs/131-当前能力全面盘点.md) |

---

## 5. What we tried and ruled out

| Direction | What we expected | What happened |
|---|---|---|
| SD-card exFAT | a 7.6 KB kernel stack write on card insert | the camera parses the card in ThreadX; the Linux driver never runs |
| USB-stick exFAT | the same parser via the USB host path | the camera refuses a pre-authored filesystem and formats first |
| Wi-Fi `cam.cgi` | a crash in a hand-written HTTP server | 1,560 malformed requests: zero 5xx, zero `err_*`, zero timeouts |
| LDB journal `index` | a 23-bit index used as a write offset | replay works, but the index is bounded |
| Linux↔RTOS IPC | a kernel primitive from PTP / USB / Wi-Fi / SD | real bugs, all behind disabled nodes or local-only paths |
| Service mode / `pvc_mass_storage` | host SCSI → arbitrary DMA | 3-endpoint SuperSpeed composite, not the 2-endpoint gadget |
| `facteth` factory service | open on retail | `err_param`; ports 5325/5326/5327 never open |
| `X-LIGHTTPD-send-file` traversal | arbitrary file read | the chain is real but the path is a model constant; `type` is exact-match |
| Six app-side opcodes over USB | a hidden write surface | `0x9105/06/09/0A/9114/9115` all return `0x2005` — BLE/Wi-Fi only |
| `0x9415` as a settings write | a second write entry | `0x201D`; `0x9403` remains the only working PTP settings write |
| AF mode / drive mode via config import | reachable once the offset was found | a **0-byte** blob diff — they are not in the settings partition |

Every direction had a genuine bug or a genuine code path; every one failed on **reachability**. The distance
between "a vulnerability exists" and "a vulnerability is reachable" was measured in operating systems,
admission policies, transports and device-tree `status` strings — not in exploit mitigations.
→ [453](杂项/docs/453-全库勘误与未闭环总表.md)

---

## 6. Repository layout

```
.
├── README.md                 Chinese main document (default; shown on GitHub home)
├── README.EN.md              English version (this file)
├── README.zh-CN.md           compatibility redirect to README.md
├── LICENSE                   MIT for code, CC BY-NC 4.0 for documentation
├── 谷歌相机算法/             ★ new top-level folder (2026-12-22) | Google Camera computational photography stack
│   ├── README.md             overview, commands and compliance boundary
│   ├── hdrplus_full/         Google HDR+ Stage 1/2, Night Sight 15 frames, Super Res Zoom 2x, LiveComposite streaming kernel (C99/NEON)
│   ├── google_hdr_patch/     GHDR Fast / GHDR Full additive dual-slot menu, OSD hint, hardware Gamma/TDL generators and screenshots
│   └── results/              24MP real-shot comparisons (JPG/DNG), ISP 257×u16 curve tables, Google-look .cube LUT
├── 防抖算法/                 ★ new top-level folder (2026-12-22) | video hardware ISP & super stabilisation
│   ├── video_isp_patch/      13 MAX-LOCK / V-Log CNR / PDAF F18 / 3DNR / cinema-rolloff hardware patches and generators
│   ├── video_stabilize.py    Google L1-Optimal + MeshFlow offline stabiliser
│   ├── gyro_stab.c           Gyroflow-style quaternion de-jitter + .gcsv (Mac / aarch64 builds included)
│   ├── video_denoise.py      5-frame 2D DFT low-light video denoiser
│   └── results/              comparison clips, gyro sample and cinema .cube LUT
├── af-research/              AF research topic (promoted from docs/ on 2026-12-18)
│   ├── README.md / 000–004b  overview, Sony/Nikon comparison, four whys, Nikon AF task entry
│   ├── 机内原生精准追焦优化/  ★ new topic (2026-12-22) | reports 826/853, manifest, src/ assembly, scripts/ validation
│   ├── af-global/            framework / comparison / plan / review documents
│   ├── docs/                 AF series reports and research notes
│   └── visual/ tools/ evidence/ work/   images, read-only scripts, text evidence and working notes
├── ai-recognition/           AI recognition / Sony AF topic (promoted from docs/ on 2026-12-18)
│   ├── README.md / 470–499, 514–516   AI recognition panorama, Sony AF port/simulation/patches
│   ├── 517-外置AI识别-总方案.md   external-AI AF master plan
│   ├── AI识别全景-合订本.md + map HTMLs + 5 XLSX tables
│   └── sections/ data/ evidence/ tools/
├── arrilogc3/                native ARRI LogC3 / S1M2E research (promoted to top level on 2026-12-14)
│   ├── README.md / PUBLISH-NOTES.md   project overview / publish notes
│   ├── 164 / 176 / 543 / 544 / 591..667-*.md  design reports and main project reports
│   └── paired/ s1m2e_1to1/ tools/ images/ emu/   reproduction pack, scripts, screenshots and emulator configs
├── lumix-core/               S5M2X feature base (new top-level project, 2026-12-15)
│   ├── README.md / PUBLISH-NOTES.md   overview / publish notes
│   ├── core.c / plugins/ / Makefile   plugin host, rule-of-thirds and rec-border prototypes
│   ├── menu/                 single-file Chinese menu HTML (1140 factory items + 8 themes)
│   └── device/               device-side menu C sources/tools/font licence, OSD safe-area experiments
├── CamTop性能监测软件/       CamTop read-only performance monitor (new top-level folder, 2026-12-18)
│   ├── README.md             usage / build / safety boundary
│   ├── 源码/                Swift sources, build.py, camera-side read-only tools (source + prebuilt)
│   ├── 软件/                CamTop.app (v2.8 / build 20), CamTop-Mac.zip
│   ├── 文档/                memory, performance impact, task identity and re-check reports
│   └── 预览/                real sampling charts and UI previews
├── 1080p-full-60p-pdaf/     FULL 1080p 60p true-PDAF hardware readout topic (1,724 files; restored 2026-12-21)
├── S5M2X_V27_字节级全量交付包/   the 443 delivery package (~101.5 MB): one full report (ch. 117–123),
│                              one master XLSX (38 sheets), one graph, QA/audit, register dumps, 36_... evidence
│                              └─ 37_参数复核20261215/  full parameter review + decompilation (report/CSV/XLSX, 1,414-function pseudocode)
└── 杂项/                     ★ consolidated 2026-12-22 | shared reference material and historical archive
    ├── README.md             misc folder navigation
    ├── docs/                 596 main-series numbered reports + README / INDEX / UPDATE-CHECKLIST + handbook 852
    ├── projects/             10 project material folders (handover, af-tracker-v3, af-native-s5x27, openharmony, ...)
    ├── images/               report figures (PNG / SVG) and explainer previews
    ├── visual/               single-page HTML explainers (PDAF, V-Log, memory ledger, SD card, system, ...)
    ├── tools/                updfmt / ptp / exfat / pico / blindkey / rtosdump / ddrtrain
    └── data/                 small samples (headers, record layouts, capability descriptors, ...)

```

---

## 7. Reproducing this

Risk is cumulative. **Do not skip a tier.** There is still no recovery channel for `loader1` /
`compress_pr` — corrupting them bricks the camera. Linux / rootfs / `program` bricks can be rescued by
the factory `.upd` early-boot channel described in §3.5.

| Tier | What | Risk | Reversible |
|---|---|---|---|
| **0** | Parse an official update package you downloaded yourself. `tools/updfmt/upd.py info/list/verify`. | none (offline) | n/a |
| **1** | Read-only USB: enumerate PTP, dump capabilities (`tools/ptp`), read Wi-Fi menus. | none | n/a |
| **2** | Reversible settings: `ROM BACKUP → DSC→SD` (export only). | low | yes |
| **3** | Config export → edit one byte → fix the checksum → `0x9422` import. **Export the 8,969,677-byte baseline first**, twice. | low | yes, with a baseline |
| **4** | Write the policy byte: edit `S5M2XF.TXT` (`Hc00`, 14th value → `0001`), then `SDALL→DSC(FORCE)`. | medium | yes, if you kept the originals |
| **5** | Custom package installation with a redirected `logical` field. **Back up the target region first and confirm it is not on the boot path.** | **high** | yes *if* the region is not on the boot path |
| **6** | Anything touching `program` / loaders / bootloader / `compress_pr`. | **brick** | **no** |

**Want to validate a patch without the risk?** Use the emulator path
([docs/185](杂项/docs/185-模拟器能力极限.md)): patch the running guest through `/dev/exmem`, read it back, write
the original bytes back. Flash is never touched.

**Before any Tier ≥ 4 step:** export all five EEPROM regions, store them twice, and make a full-card image.

---

## 8. Changelog

The rule in this repository is: **reports, index and README are updated in the same commit.** The procedure
lives in [docs/UPDATE-CHECKLIST.md](杂项/docs/UPDATE-CHECKLIST.md).

| Date | Added | Notes | Commit |
|---|---|---|---|
| 2026-11-30 | Initial release | 21 English documents (withdrawn 2026-12-10), tooling, both write primitives | `4ffaf38` |
| 2026-12-01 | 127–158 (30) | firmware white-box, AF root cause, colour-pipeline diff, hidden features | `896b4cc` |
| 2026-12-02 | 160–173 (14) | emulator on real firmware, NBG/Acuity toolchain, DFD-off patch, user manual | `d835c41` |
| 2026-12-02 | 174–201 (27) | **image-quality case closed** (V-Log CNR 148→1023), **no recovery channel**, **S5M2 key confirmed**, ≈10.6 Gbps backend, runtime memory patching, DFD/PDAF arbitration, SD-card bug | `a2d67b1` |
| 2026-12-02 | 202–229 (23) | emulator past first screen, lens handshake, **U-Boot SD-boot patch verified and fixed**, **EL3/SMC entry**, 32-bit DRAM alias, EEPROM backup (`policy=1`), 8-byte SD-driver fix, public-work survey | `1fe1b5c` |
| 2026-12-03 | 235–250 (30) | **0x48 64-bit read**, **blind key sweep closed**, **recovery story corrected** (factory `.upd` rescues Linux/rootfs/program), 27-version feature archaeology (0 removals), 510 TCBs, de-Linux-ification study, 12-part system framework | `0caf738` |
| 2026-12-03 | 230 / 231 / 234 / 251–253 (6) | **DDR training record `0x65F8`** (8 GiB physical / 6 GiB address space), **0x48 non-secure 2 GiB window** and redrawn map, three EL3 stub defects, flash-fault triage, batch-5 archive note (public edition) | `1f612e5` |
| 2026-12-03 | 244 update + 254–261 (8) | **4 KiB / 4 sessions / ≈8 s key recovery**, **TrustZone boundary**, 1000-slot SMU ledger, 8 GiB usage audit, emulator `eeb9469`, recovery-channel QEMU (`0xC201`), blindkey hardware run, S1R2 audit; `tools/blindkey` 1.1.0 | `eceea4f` |
| 2026-12-03 | 262 (follow-up) | **SD-card boot deep dive**: loader1 reads NAND only and has no SD header fields; the U-Boot layer can boot from an MBR+FAT32 card with the stock `kernel.gz`/DTB; the Boot ROM SD path is still unproven | `a7ef722` |
| 2026-12-03 | 265 + af-research 000–004b (7) + 2 explainers | **450 MiB "unattributed" memory = address-space complement** (≈68 MiB real data, 308 hardware reads); **mode 18 vs 23** (horizontal merge kills PDAF); **13×5 is a geometric selector, not a downsample**; two patches = "build PD area when DFD is available"; **Nikon Z6 base `0x10000000` and module layout**; `pdaf-explained.html` 18 acts, new `memory-8g-explained.html` 15 acts | `15b11e5` |
| 2026-12-03 | 268–286 (11) + 190 / 194 updates | **major AF correction** (`0x374450` is an aperture/F-number gate; PDAF first, DFD on gate failure); **all five h=1 patches verified in QEMU**; ten AF parameters matched 10/10 on hardware (default F8 branch); **no software recovery for a broken `compress_pr`**; three SD-boot paths and rescue matrix; CineD quote traced (never tested S5M2); S1M2/G9M2 colour pipeline; the 180-shot burst limit | `90b331a` |
| 2026-12-04 | 372–379 (7; 374 stays local) | **HJ Shell 185 commands + file-based debug console on hardware** (212 B DRAM patch, `wr` dumps land, battery pull reverts); **left-half viewfinder** narrows to the display path (changing `VdOut[18]` does nothing; an EL3 read stub is needed) and the 13-segment VOU table; console-tee patch finalised; **library-style T-Kernel + three injection paths**; **bottom layer of colour / AF / metering / AI** (41×19 PD, F8/F18 gate, CC2's nine matrices, AI 13×5) | `3f85c74f65c1d11085d5d2af710acfa71db04ad5` |
| 2026-12-06 | PDAF correction (no new reports) | **Archived the 11/18-act PDAF animation** and replaced `pdaf-explained.html` with a corrected single-page edition; added errata headers to 134/158 (the `DFD-first` claim was overturned by 284/285/286 — real structure is **PDAF first, DFD on aperture-gate/coverage failure**; `0x374450` is an aperture gate, not a DFD test). README/INDEX/zh-CN synced. | `b225ce6` |
| 2026-12-07 | 442–453 (12) + ram-patch-tutorial (1) | **Byte-level/register-level full teardown** (443, 15k lines), V21–V27 diff, DISP/format deep dive (445), **full-library consistency audit with 280 corrections** (446/453), project-wide chain audit (449), MakerNote-197 vs CameraIFD-89 non-correspondence (450), read-only subsystem list (451), SD-first/NAND-fallback plan (452), H1 left-half display-layer exclusion (442). Report 453 renumbered to resolve a 452 collision. | `3605d4f` |
| 2026-12-07 | 444 full report + 454 (2, follow-up) | Backfilled two omitted batch-12 reports: the 3263-line byte-level version-diff full report (444) and the loader1/USB rescue claim check (454, 741 ADRPs, zero USB hits in loader1); fixed Chinese/English README progress-table and tree count mismatches (163/176 -> 178) and added the batch-12 table to `docs/INDEX.md`. Published copies generalise the private-repo name and build-machine usernames per checklist. | `a42fdf8` |
| 2026-12-10 | 443 delivery package (initial 238 files / ~30 MB; fully updated on 2026-12-14 to 500 files / ~47 MB) | **Published the full 443 package** at `S5M2X_V27_字节级全量交付包/`: 48k-line report (incl. the 2026-12-09 §117 runtime workflow), 8022-row master XLSX, 17-workflow interactive map, QA/audit CSVs, the 13-version eep diff table and 43 one-KiB register-page dumps; `docs/443` now points at the full version. Published copies generalise local paths, build-machine usernames and the external-source label; zero key material. | `99f7ad7` |
| 2026-12-10 | Withdrew docs/01–21 (21) | Early English topic docs removed from the public tree; 46 inbound links remapped to the Chinese reports (132/128/183/137/131/130/136/145/210/204/453/161/156); withdrawal recorded in `docs/README`; `UPDATE-CHECKLIST` gains mandatory step 0 (drift / sanitisation / links). | `1ea5a33` |
| 2026-12-10 | 53 drifted reports backfilled | All 53 analysis reports newer than their docs copies re-synced and re-sanitised (drive paths, build accounts, external-study filenames, key paths, proxy exit IP); `docs/INDEX` sizes and totals recomputed; scan CLEAN, zero broken .md links. | `2796d7f` |
| 2026-12-10 | af-research complete set + AI recognition | Published `af-research/af-global/` (51 framework docs), the AF doc series (14/16/18–27, 534/536), `af-research/visual/`, research notes, `ai-recognition/` 470–490 (incl. 589 KB bound volume, 5 XLSX, 4 HTML maps, sections/data/tools) `517-外置AI识别-总方案.md`, plus 127 text-only evidence files under `af-research/work/` (md/txt/csv, 1.6 MB); sanitised, zero broken links. | `a62fb45` |
| 2026-12-10 | Publishing rule (no new reports) | Hard rule: every sync updates the README in the same commit (`publish.py log` helper; `status` warns when docs changed without README); checklist step 0 gains a README check. | `3ea50c9` |
| 2026-12-14 | Full 443 refresh + 9 projects | **443 delivery package fully replaced**: `S5M2X_V27_字节级全量交付包/` (500 files / ~47 MB, incl. the 2026-12-13 deep-dive additions 35/36, chapter 118, 20,883-row canonical table; three EEPROM/firmware/parameter-block files withheld for compliance, see `PUBLISH-NOTES.md`); **project archive** `projects/`: 60pPDAF handoff, arrilogc3, handover, oh-l2, openharmony, camprof, win-service-handoff, v5-package-docs, misc-learning; new `visual/h1_h2_oversampling.gif`. Whole repo re-sanitised (home paths / drive paths / build accounts / public address / external labels); report 808 also re-synced (new section 34: R26 AFPB/STAT.AF attribution experiment); zero broken `.md` links. | `2b9edc8` |
| 2026-12-14 | Deep dive merged into single files | **All 2026-12-13 deep-dive material merged into the three main files**: chapter 118 full text + §118.10 seven-domain text in the single full report (51,592 lines / 3.4 MB); 15 deep-dive sheets merged into the master XLSX (38 sheets total); deep-dive view merged into the single graph HTML (11.3 MB); the three separate supplement files removed; `36_全面深挖20261213/` kept as raw evidence. Published copy: 498 files / ~48.7 MB, zero broken `.md` links, scan CLEAN. | `be6b0f8` |
| 2026-12-14 | arrilogc3 promoted to top level | **All ARRI LogC3 project files consolidated into top-level `arrilogc3/`**: former `projects/arrilogc3/` (86 files) + `analysis/164/176/543/544` reports + `ARRILogC3-安装学习指南.md` + `arrilog-extract/` + `tools/` (arrilogport / post_lut / arrigap scripts and DCTLs) + `emu/` (emulator patch configs). Large LUTs, third-party ARRI packages and `.bin` firmware records stay local (see `arrilogc3/PUBLISH-NOTES.md`); `projects/` goes from 9 to 8 entries. Zero broken `.md` links, scan CLEAN. | `35133ec` |
| 2026-12-15 | 809–825 (17) + 443 update + new projects | **Hardware PDAF positioning dossier (810) and A12-W hardware run (809)**: FULL 16:9 59.94p recording works, PDAF root cause (PD on fill chain vs 361 file chain); runbook/ledger/offline closure (813–820); **AF Lab v3.3–v3.5** and Sony/Nikon comparison (821–824); **S1M2E comparison** (824/825); round11 handover/post-mortem (822/823). **443 package gains chapters 119/120** + `S5M2X_V27_字节级全量交付包/37_参数复核20261215/` (4,682 files / 51.8 MB); `arrilogc3/` adds 636–664; new top-level `lumix-core/` and `projects/af-tracker-v3/`, `projects/af-native-s5x27/`. Whole repo re-sanitised; zero broken `.md` links, scan CLEAN. | `de351fb` |
| 2026-12-15 | 443 merged into a single delivery folder | **The standalone review attachment is merged into the 443 package**: `S5M2X_V27_字节级全量交付包/` (**5,180 files / ~101.3 MB**) is now the only delivery folder, containing `37_参数复核20261215/` (review report, 20,883-RID review CSVs, `参数复核.xlsx`, 114 key corrections, 1,414-function / 375,694-instruction pseudocode); the former `delivery/443-S5M2X_V27-20261214/` and `delivery/443-参数复核-20261215/` folders were merged and removed; package README / receiver guide / report / review README and local docs/scripts updated for the merged layout. Zero broken `.md` links, scan CLEAN. | `f717d4b` |
| 2026-12-14 | 455–808 (407) + 3 updates | **60p/FULL16:9 PDAF campaign** (534–808: earliest break, v7–v8 probes, registration-row / row-identity / fatal chains, P6/P2/P3 hardware runs, full dossier 788 and feasible path 796); **USB-C debug console on hardware** (511/512); **emulator seven lines and unified build** (519–527/530/535); **native ARRI LogC3** (543/544/591/592); camprof (578–581); **in-camera native AF N1/N1-B** (799–806); rescue-chain wrap-up (455–468). Published copies sanitised (home paths, drive paths, build accounts, external IDs); zero key material, zero broken `.md` links. Drift exemption: `analysis/README.md` / `analysis/INDEX.md` are local working indexes (same names, different files, not synced); `443` stays the trimmed public edition with the `S5M2X_V27_字节级全量交付包/` pointer. | `0fac2c9` |
| 2026-12-17 | `arrilogc3` 665–667 + `s1m2e_1to1/` | **S5M2X built-in ARRI LogC3 (S1M2E-native 1:1) validated on camera**: 665 comparison/evidence, 666 runnable pack + camera run/first photos, **667 how-to** + `s1m2e_1to1/` reproduction pack (CSV → prepare_data.py → SHA-checked .bin). Data chain: set54 rec27/28 variantC, S1M2E-native TDL id9, CC0/CC2, 20-item UI, E0C selection. Same-exposure tripod Standard→ARRI confirms log response; no S1M2E reference photo, boundaries (HLG 2100 icon) noted. Zero broken .md links; scan CLEAN. | `4f50fd8` |
| 2026-12-18 | `CamTop性能监测软件/` | **CamTop 2.3 (build 15) source + runnable app published**: native macOS read-only monitor — RTOS CPU0–2 + Linux CPU3, per-task breakdown/508 tasks, SMU 1000-slot ledger + RTOS memory/task stacks, 5 Hz high-frequency sampling with auto chart, per-core peak Top-3 tasks (TSK name + Chinese business + busy%), SMU/RTOS memory panel; `源码/` (Swift + build.py + camera-side readmem/camrec tool sources & prebuilt binaries) + `软件/` (CamTop.app, CamTop-Mac.zip) + docs + previews. Read-only `/dev/exmem`; no firmware/dumps/keys; local test fixtures used by `Tests.swift` are not shipped. Zero broken `.md` links; scan CLEAN. | `64100e0` |
| 2026-12-18 | AF / AI topics promoted to top level + related docs reorganised | **`docs/af-research/` → `af-research/`, `docs/ai-recognition/` → `ai-recognition/`** (243 / 141 files, ~4.3 MB each); `517-外置AI识别-总方案.md` moved from `docs/` into `ai-recognition/`; root README trees/report counts, `docs/README.md`, `docs/INDEX.md`, both topic READMEs, `projects/handover/README.md` and all repo-relative links updated (zero broken `.md` links, scan CLEAN); `docs/` keeps the 596 main-series numbered reports. | `a63c4bf` |
| 2026-12-18 | Delivery package renamed and promoted to repo root | **`delivery/443-S5M2X_V27-20261215/` → root `S5M2X_V27_字节级全量交付包/`**: the `delivery/` level is removed; root README (tree/refs), `docs/README.md`, `docs/INDEX.md`, `docs/UPDATE-CHECKLIST.md`, the 443 report, CamTop docs, `.gitignore` exceptions and 4 cross-level doc links inside the package were updated (zero broken `.md` links, scan CLEAN). | `59eade8` |
| 2026-12-19 | CamTop 2.4 (build 16) | **Accelerator / dedicated modules + wait/ready analysis + task-identity audit**: 9 task-busy proxies (GPU 5 / NPU-AI worker 2 / AF 5 / ISP 76 / postboot3 74 / postboot1 7 / postboot5 11 / Sensor 12 / Audio 2); `readmem mem` ACC 9 columns + 1200×1250 chart; `readmem hw` read-only GPU2D/CNN/XM6 probe (experimental); `readmem states` 20 Hz sampling of active/current B + TCB queue links → run/ready/wait/other + wake/s + non-CPU%; tightened attribution per 248/236-b/443 (NPU vs AF split; postboot3/1 no longer blanket VCL/graphics); app/zip v2.4 build 16; zero broken `.md` links, scan CLEAN; `readmem hw/states` pending real-camera validation (camera offline). | `4aa3168` |
| 2026-12-20 | CamTop 2.4 real-camera validation | **Real-camera tests passed (2026-12-20 08:09–08:12)**: 5 s scan 508/508; 9 accelerator proxies real values (GPU 0.02%, NPU-AI 0.25%, AF 0.67%, ISP 28.69%, postboot1 3.13%…); `readmem hw` OK via `/dev/mem` (GPU2D idle=`0x7FFFFFFF`/model `0x355`, CNN_CTRL1=`0x0000F411`, PSUMON0=`0x00030003`); `readmem states` 100 samples/20 Hz/5 s (avg run 3.0 / ready 194.7 / wait 304.8 / other 5.5), IAFPTSK wait 97.0%; 5 Hz sampling 51 samples/10 s, 29-column CSV, 2400×2500 chart; real chart `预览/freq-chart-real-20261220.png`. State classification remains inferred; histogram A/B not yet run. | `bda1f03` |
| 2026-12-20 | CamTop histogram ON/OFF A/B | **Real-camera ABBA (ON→OFF→OFF→ON; 4 rounds × 5 s scan + 10 s/20 Hz state sampling; 508 tasks)**: no evidence that switching the histogram OFF lowers AF wait or CPU load. Whole-system averages identical (ON ready 194.5–194.8 / wait 304.7–304.8; OFF 194.4–194.5 / 305.0–305.1); TSK1042/1043, ISP front-end and VIF essentially unchanged; IAFPTSK ON mean wait 96.3% vs OFF 98.0%, wake 0.67 vs 0.35/s, but ON1b=98.0%/0.4/s matches OFF (inconsistent within ON); CPU run-to-run variation dominates. Only scheduler/CPU proxies were measured, not actual AF speed/accuracy. Report + raw data: `CamTop性能监测软件/文档/ab-histogram-20261220.md` and `…/ab-histogram-20261220/`. | `b6f891f` |
| 2026-12-20 | CamTop direct-metric plan + video analyzer | **Plan for actual AF-S focus time, AF-C tracking retention, video smoothness, and a D0/D1/D2 display-content matrix**: 1080p60 sharpness dip→recovery (focus-time proxy; AFStatus `0xFFFE→0x0000` if PTP available), tracked-target ROI in-focus frame ratio / out-of-focus runs, `stts` frame intervals / repeated-freeze frames / target step jumps. New `源码/tools/video_focus_analyzer.py` (OpenCV + own MP4/MOV `stts` parser), validated on 1080p60/4K30 samples (510/270 frames, 16.68/33.37 ms) and synthetic AF-S (recovery 983/500 ms) / tracking (in-focus 66.7%, median step 5.00 px). Camera offline, no HDMI capture / SD mounted, PTP unavailable under 2380 debug mode → real-camera data pending; plan: `CamTop性能监测软件/文档/direct-af-video-measurement-plan-20261220.md`. | `7ac9fba` |
| 2026-12-20 | CamTop wait-label correction + CPU occupancy recheck | **The old “ready%” is not CPU-queue waiting**: 5×20 Hz state runs + 5 scans show about **192 tasks with `a_ticks=0`/busy=0 at Q2=100%**, making up most of the old “ready 194.7”; on CPU0 active tasks' old-Q2 sum is 78.6% while idle is 60.9% → impossible as runnable. “ready = waiting for CPU” is withdrawn; AF/AI high wait is object waiting. CPU is not saturated: non-idle **37.5–44.0% / 10.2–18.7% / 30.9–44.0%** (CPU0/1/2; idle 56–90%), no sustained CPU-queue evidence; SCOJTSK/IAFPTSK wait 100/97%. True CPU waiting needs the TCB state word/ready queue or wake→run latency (not yet located). Report `文档/cpu-wait-recheck-20261220.md` + data `文档/ab-histogram-20261220/{analyze_cpu_wait.py,cpu-wait-analysis.txt}`. | `2397e0a` |
| 2026-12-20 | CamTop CPU-peak + multi-core balance recheck | **1008 one-second realtime samples**: CPU0 mean 40.0% (max 55.0), CPU1 15.5% (max 48.8), CPU2 39.7% (**max 82.1%**); CPU2 >60% in 18 samples, >80% once; never >90 / no sustained saturation; **CPU1 was the lowest core in 1005/1008 samples** (affinity 242/141/120/5; GPU multi ~0.2%); when CPU2>60%, CPU1 also rose to mean 28.3% (max 48.8); peak 09:03:21 = 47.2/47.3/82.1 → not “CPU2 maxed while CPU1 idle”; peak windows coincide with display-toggle/SD operations, needs event-marked retest. Report `文档/cpu-wait-recheck-20261220.md` §6. | `3dee775` |
| 2026-12-20 | CamTop 2.5 (build 17) logic fixes | **Q2 semantics + wait export + serial robustness**: old ready→Q2 (`readmem states` emits q2; legacy ready still parsed); UI renamed Q2 (old ready), added active/dormant column, removed “ready = waiting for CPU” text; wait/Q2 export CSV+JSON (508 rows + metadata); console-open retry 20×150 ms + 2.5 s echo probe + clear no-response auto-retry; `readmem` tag `v2.5-q2` forces re-upload; per-core caption notes `core` = affinity mask and core roles; 16 tests PASS, `--offline-check` PASS; real-camera check 21:59–22:00 with all display items ON: scan 508/508 CPU0 63.9/CPU1 55.3/CPU2 82.6%, wait/Q2 100 samples run 3.0/Q2 177.6/wait 311.6/other 15.8 (active 112/dormant 396), 508-row CSV/JSON export OK; zip SHA-256 `1684743516b2d5c02fec3e7a27b9ac7cc43bf0540ebe21ea41824302b693bcb6`. | `f6ea110` |
| 2026-12-21 | 1080p FULL 60p true PDAF (merged into 443) | **FULL image area · 1080p all rates (59.94p/50p/48p/47.95p/VFR) native phase AF verified on hardware**: native `ims25` 1×3, `T0[42..49]=10`, SDM10 7×u16 phase subtable, ÷3 callback, OB (24,8)·VdOut10 OB (24,6), TG linebase 200, 12-row param byte7=1; 29 patches / 172 B. Merged into the 443 package (no new folder): master table +21 rows `PD2121-*` (20,883→20,904), report §121, `02_总表` XLSX. **PDAF work concluded for now.** | — |
| 2026-12-21 17:25 | Restore standalone `1080p-full-60p-pdaf/` evidence folder | Commit `3299ffb` (15:36, merge into 443) removed the whole 1,724-file/~50 MB standalone topic folder, keeping only a small merged subset (§121, 21 rows, 29 patches, etc.); 1,654 files were no longer in HEAD. Restored all 1,724 files verbatim from `6fa59b8` (1,194 experiment data/logs, 246 offline analyses, 192 stage reports, etc.); added a restore note in its README and left the 443 merge intact. | — |
| 2026-12-21 | CamTop 2.8 (build 20) — state43 true states / rdy / tick / HW duty + real-camera verification and D2 correction | **v2.5→v2.8**: `readmem states` now **state43** (`+0x43`: 0 free/1 ready·running/2 wait/4,6 suspended/8 dormant; `+0x18` wait object; `run`=B, `rdy`=state1 not in B = genuine CPU-ready, `wait`=event/IO wait, `other`=0/4/6/8; UI `等CPU%` + wait-object column; legacy Q2 logs still parsed); `readmem rdy` single-process snapshot + auto-retry; `readmem tick [mem]` single-process Linux `/proc` + RTOS clock/idle; `readmem trace` + `trace_analyzer.py`; `readmem hw [ms] [hz]` 500 Hz (GPU2D true engine busy duty; NPU/DSP wake state only, not utilization). **Real camera**: v2.8 verification 13:53–13:54 `tick` CPU 42.6/19.5/34.9%, `states` 60 samples/2.95 s avg 3.0/6.2/306.8/192.0, `rdy` 5/5 consistent, `trace` 3 s 49.5/17.2/35.8%; v2.7 low-load `rdy` 13/30 consistent (one snapshot 13 ready/3 running/10 CPU-waiting), trace 5/8 s; recording raises CPU2 to 88–95%, old D2 (21:59) matches recording-1 r=0.98, but after battery pull 4K30 + all overlays + recording only 38–39/32–36/78–83%, D2 CPU0/1 not reproduced → source unresolved; direct AF not measured; no evidence that disabling overlays improves AF tracking. 16 tests PASS, offline-check PASS; zip `d4ca1b1c…`; details: `CamTop性能监测软件/文档/v28-真机验证与状态口径-20261221.md`. | — |
| 2026-12-22 | Add「谷歌相机算法」「防抖算法」top-level folders + native precision-AF topic + root cleanup | **Added** `谷歌相机算法/` (HDR+ / Night Sight / Super Res 2× / LiveComposite streaming kernel / 59-entry dual-slot menu and OSD), `防抖算法/` (13 video-ISP / MAX-LOCK patches, L1-Optimal + MeshFlow, Gyroflow quaternion core, 5-frame DFT denoiser), `af-research/机内原生精准追焦优化/` (4-module 660 B + P0/B3v2/ROI2x, reports 826/853) and `杂项/docs/852… handbook`; non-project shared folders `docs/projects/images/visual/tools/data` consolidated under `杂项/`, project folders stay at root; repo-relative links synchronised, scan CLEAN. || `fe0e9f1` |
| 2026-12-22 | Delivery package supplement: GC22 / STAB22 / AF22 + §122–§123 | **Delivery package sync**: `master_rows.csv` +60 rows (20,904→20,964; `GC22-*` 22 / `STAB22-*` 16 / `AF22-*` 22); `03_报告` adds chapter 122 (Google HDR+ / video ISP / super stabilisation) and chapter 123 (in-camera native precision AF); `02_总表` XLSX detail/WF/overview/register/component/evidence indexes rebuilt; README, recipient README, PUBLISH-NOTES, modification index and MANIFEST synchronised; ⚠ Google HDR TDL and cinema TDL share the same planes and are mutually exclusive (§122.6) || `ca66d44` |

---

## 9. What is deliberately not here

* **No firmware binaries.** No `.bin` update packages, no decrypted components, no `program`, no kernel `zImage`.
* **No Sony / Nikon firmware content.** The af-research reports cite public download links, file offsets,
  function names and in-firmware strings only; no firmware bytes, no XOR/AES keys, no decrypted images.
  The derived files under the local `work/sonynikon/` directory are not published.
* **No key material.** Both model keys appear only as the first 8 hex digits of `SHA-256(key)`
  (`1948cf9f…` / `6a813558`).
* **No data extracted from a camera.** No LDB contents, no serial numbers, no EEPROM dumps, no Wi-Fi
  credentials, **no config-blob contents**. The samples in `data/` are synthetic and labelled as such.
* **No third-party unpublished material.** Three reports (126 / 129 / 157) are withheld because they analyse
  another researcher's private repository; passages in batch 3 that touch the same work are **paraphrased**,
  with no repository name, internal path, filename or quoted line.
* **No material on non-target bodies.** Sibling-model research stays out of the public tree; reports
  213 / 216 / 208 are trimmed accordingly, and batch-3 report 186 has been withdrawn. Batch-6 reports
  232 and 233 also stay local.
* **No server credentials.** Public IPs, SSH accounts and passwords are replaced with
  `<emulator-host>` / `<user>` / `[REDACTED]`; only RFC1918 lab addresses remain where needed.
* **No turnkey exploitation.** The exFAT generator produces a *verification image* for a camera you own.
* **No instructions for attacking a device you do not own.**

---

## 10. Disclosure and ethics

* This project is **owner-performed research** on personally owned hardware. No device was accessed remotely,
  no third-party data was involved.
* Where a finding corresponds to a known upstream issue, we say so and link the upstream fix:
  * **CVE-2023-4273** (exFAT filename length): fixed upstream in 6.6 by
    [`d42334578eba`](https://github.com/torvalds/linux/commit/d42334578eba1390859012ebb91e1e556d51db49).
    The S5M2X is affected because it vendors **staging 1.3.0**, which was deleted from mainline in 5.7.
  * **CVE-2022-49560**, **CVE-2024-53147**, **CVE-2026-64296**, **CVE-2026-93828**: the same
    "no backports because the driver is gone" argument; mapped in [137](杂项/docs/137-内核与模块深度分析.md).
  * The `CONFIG_USB_MILBEAUT_DIRECT_IO` code is **vendor code** shipped in Panasonic's GPL drop.
    The mitigation is to turn the Kconfig symbol off.
* The **config import path** (`0x9422`) is an undocumented **persistent write path with a 1-byte additive
  checksum and no signature**, carrying a write-policy bypass. Remediation: sign or MAC the config blob and
  apply the same per-field write policy on import that `0x9403` applies on the command path.
* If you are a vendor reading this and want a coordinated note, open an issue.

---

## 11. Contributing

Corrections with a source reference are very welcome — especially:

* **a fast read primitive / bulk-dump path** — `0x48` gives 4 bytes per transaction; anything faster is worth more than a new finding;
* **a recovery channel** — if you know any way to revive a corrupt `compress_pr`, that is worth more than any new finding;
* the exact `ffsReadDir()` stack frame layout for the exFAT overflow,
* whether the production DTS enables any `snrtos*` node,
* the S5M2X `psm` / `cam.fcgi` / `ptpip` binaries,
* the remaining offset map for fields `0x9403` refuses,
* **negative results** — a direction you tested and closed, with the exact steps and data
  ([453](杂项/docs/453-全库勘误与未闭环总表.md) is the format).

Please keep the evidence tags. An untagged claim will be treated as `[inferred]`.

---

## 12. License

Code: **MIT**. Documentation: **CC BY-NC 4.0** (non-commercial, attribution).
See [LICENSE](LICENSE). Research use only; no warranty; you can brick your camera.
