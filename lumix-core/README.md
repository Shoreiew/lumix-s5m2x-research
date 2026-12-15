# S5M2X 功能底座 · 离线原型 v0.1

核心负责注册、能力检查、开关和图层校验。每个插件只处理一种功能，宿主负责提供状态和显示结果。当前实现只在宿主运行，未连接机身，未在模拟器内执行插件。

## 中文菜单改动单

复查了菜单穿透、遮挡、焦点与按键历史，未找到既有菜单实现。443 的显示地址仅作历史对照。现有 `lx_enable` 清空旧图层，`lx_render` 在下一帧生成新列表。此次仅新增离线菜单宿主，沿用原有核心与插件。输入经菜单选择进入绘制，浏览器合成到样片上。先检查焦点与选项值，再比对指令和像素，最后验证关闭后没有残留。无机身地址或配置变更，撤下菜单目录和索引即可回滚。

原厂功能整合改动单：数据来自本机 V2.7 菜单定义和一份真机只读采集，逐字节核对一致。只读这两个文件并生成 `menu/native.json`，菜单页面读取该文件，不写机身、不连相机。判据是条目总数 1140、分类计数、采集值显示、子页面层级和全部条目的说明区适配。回滚方式是撤下 `menu/` 下新增的导入脚本、数据和页面改动。

## 中文菜单预览

[Lumix-Core.html](menu/Lumix-Core.html) 是单文件网页，双击即可打开，不联网、不连相机。按 960×640 屏幕设计，窗口大小不同时等比缩放。

| 操作 | 按键 | 鼠标 |
|---|---|---|
| 选择选项 | ↑ ↓ | 点选项行 |
| 切换开关、调整选项 | ← → | 点选项行 |
| 确认 | Enter | 点选项行 |
| 切换分类 | Tab / Shift+Tab | 点左侧分类 |
| 全屏预览 | 空格 | 点“全屏预览” |
| 返回 | Esc | 点取景画面 |

### 原厂功能

左侧“原厂”下的四个分类来自 S5M2X V2.7 的菜单定义文件，共 1140 项，每项都有官方名称和真实控制命令。

| 分类 | 内部标识 | 顶层功能 | 条目总数 |
|---|---|---:|---:|
| 拍摄菜单 | `record_menu` | 25 | 610 |
| 快捷菜单 | `record_qmenu` | 16 | 296 |
| 顶部栏 | `record_top` | 17 | 223 |
| 触控标签 | `record_tab`、`record_tab2` | 6 | 11 |

- **名称**：299 项有官方简体中文名称，其余只有英文，界面上带 `EN` 标记。分类名是本菜单自己的叫法，不是相机屏幕文字。
- **当前值**：来自 2026-11-30 的一份真机只读采集（SD/MOV 拍摄态），58 项有值。它是历史快照，不是实时状态。
- **子页面**：有选项的功能按 SET 或 → 进入，选项页标出采集时的当前项。AF 设置等子页面可以继续进入。
- **未接入**：所有原厂功能都只能浏览，不能修改，选择时提示“原厂功能未接入，无法修改”。说明区显示每项的控制命令，例如 `setsetting photostyle=standard`。

数据源：`work/alldiff/rootfs/v27_r0_x/etc/menuxml/MC8223X_allmenu.xml`（与 2026-11-30 真机 `cam.cgi` 返回的 `allmenu` 逐字节相同）和 `work/facteth/raw3/curmenu.body.bin`。

### 扩展功能

界面上能用的扩展功能只有两个插件开关、录制状态模拟、全屏预览、主题和强调色。带“规划中”标记的选项只用于展示菜单结构，不能启用。取景画面是一张样片，录制状态由“录制状态模拟”给出，不是相机真实状态。

叠加层由同一份 [core.c](core.c) 和两个插件编译成 WebAssembly 后绘制，页面没有另写一套绘制逻辑。左右键对开关一律切换，与 Lumen 菜单说明一致。

### 主题

外观 → 主题列出全部主题，每行带四色色板，当前主题带“当前”标记。强调色默认用主题自带的颜色，也可以统一指定橙、蓝、绿。

| 主题 | 文件 | 外观 | 面板顺序（左→右） |
|---|---|---|---|
| 深色 | [dark.css](menu/themes/dark.css) | 默认深灰，橙色焦点 | 分类 · 列表 · 预览 |
| 浅色 | [light.css](menu/themes/light.css) | 浅灰白底 | 分类 · 列表 · 预览 |
| 卡通 | [cartoon.css](menu/themes/cartoon.css) | 黄色底、粗描边、错位阴影、圆体字 | 分类 · 预览 · 列表 |
| 海绵宝宝 | [spongebob.css](menu/themes/spongebob.css) | 海底蓝、海绵黄、红领带焦点条；顶部 5 个角色 | 列表 · 预览 · 分类 |
| 胶片 | [film.css](menu/themes/film.css) | 暖棕深色、宋体 | 预览 · 列表 · 分类 |
| 霓虹 | [neon.css](menu/themes/neon.css) | 深蓝底、青色辉光 | 分类 · 列表 · 预览 |
| 薄荷 | [mint.css](menu/themes/mint.css) | 浅绿白底 | 分类 · 列表 · 预览 |
| 极简 | [mono.css](menu/themes/mono.css) | 黑白、无圆角 | 分类 · 列表 · 预览 |

替换或新增主题：每个主题是 `menu/themes/` 下的一个 CSS 文件，文件名就是主题 ID。文件头写名称、顺序和色板，文件内用 `#stage[data-theme="<ID>"]` 定义 11 个基础颜色变量，可选定义圆角、描边、阴影、字体和面板顺序（例如 `#stage[data-theme="cartoon"] #listwrap{order:3}`）。改完运行 `build.py` 重新打包。

海绵宝宝主题的五个角色（海绵宝宝、派大星、章鱼哥、蟹老板、小蜗）是内嵌在 [menu/template.html](menu/template.html) 里的手绘 SVG，只在选中的主题下显示，不使用外部图片素材。

构建时会检查每个主题是否定义完整。验证脚本对每套主题检查文字对比度、面板顺序和全部 1140 项的说明区适配。主题同时影响外观和面板顺序，不改变插件绘制和原厂数据。切换结果不保存，刷新页面回到深色。

### 构建与验证

```sh
# 用系统 clang 和 PATH 中的 wasm-ld 即可；WASM_CC 可指定其他 clang
python3 work/lumix-core/menu/build.py

# 需要 playwright-core 和 Chromium 内核路径
PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core CHROME=/path/to/chrome-headless-shell \
  node work/lumix-core/menu/verify.js
```

`build.py` 先运行 [import_native.py](menu/import_native.py) 重新生成原厂数据，再打包成单文件。

`verify.js` 共 59 项，全部通过，覆盖原厂分类、采集值、子页面层级、拒绝修改、插件开关、录制状态、三种窗口比例和无页面错误，并对每套主题检查文字对比度、面板顺序、角色显示和全部 1140 项的说明区适配。各主题截图是 [menu/shots](menu/shots) 下的 `theme-*.png`。样片来自 Unsplash（`photo-1470770841072-f978cf4d019e`）。

网页版只在浏览器里运行；设备端版本见下一节。原厂功能要真正可调，还需要一条读取当前值和发送 `setsetting` 的通道，以及在相机上的验证。

## 设备端菜单（仅本地模拟器）

设备端代码在 [device/](device/)：C11 实现，编译成不依赖 libc 的 aarch64 静态程序，在本地模拟器 `~/emu-s5m2x` 上运行，**不碰真机、不写 NAND**。

已移植的内容：

- 8 套主题（含海绵宝宝配色与顶部 5 个角色位图），主题表在 [device/src/lxmenu.c](device/src/lxmenu.c)。角色位图由 `device/tools/gen_assets.py` 从 [device/assets/cast](device/assets/cast) 的 PNG 生成。
- 4 种面板布局（标准、卡通、海绵宝宝、胶片），与网页版一致。
- 加宽分类栏、分组标题带数量、选中分类整块高亮、列表顶部固定分类标题。
- 相机界面安全区布局：检测到相机 UI 时自动隐藏页眉/页脚，把三栏面板移到 62–566px，上下暗带留给相机 OSD；纯内核模式和宿主测试仍用原全屏布局。
- 1140 项原厂菜单只读浏览、两个插件开关、录制状态模拟、全屏预览、主题与强调色切换。

仍未接入（离线做不了或只有真机才能验证）：

- 取景预览是黑底占位，屏幕写着“实时画面未接入”，没有相机实时画面；
- 相机界面模式下已能避让待机 OSD，但相机 UI 的弹窗和它自己的菜单仍会盖住菜单；同一组按键也会同时送给相机 UI，输入归属尚未解决（见下）；
- 原厂功能只能浏览，不能修改。

构建与运行（`device/` 下执行；生成字库需要带 Pillow 的 Python）：

```sh
cd work/lumix-core/device
make            # 宿主端 build/lxhost，用于渲染和检查
make check      # 宿主端导航/主题/布局检查
make emu        # 模拟器用 aarch64 程序 build/lumix-core-emu.elf
make dev        # 真机用 aarch64 程序 build/lumix-core.elf（尚未上机）

# 打包带菜单程序的 rootfs（官方 V2.7 rootfs + /bin/lumix-core）
tools/mkrootfs.sh "$HOME/emu-s5m2x/runtime/x27/rfs1_x27.image" \
  "$PWD/build/lumix-core-emu.elf" "$PWD/build/rfs1_lxmenu_emu.img"

# 启动本地模拟器并在屏幕上显示菜单（常驻，可接操作窗口）
python3 tools/drive_local.py run lx1 --no-setup --keys "" \
  --rootfs1 build/rfs1_lxmenu_emu.img --launcher-mode kernel --keep
python3 tools/view_local.py 59701 build/run/lx1/lcd.ppm
```

角色素材从网页 SVG 重新生成：`node tools/render_cast.js`（需要 `PLAYWRIGHT_CORE` 和 `CHROME` 环境变量，见文件头）。设备端主题和布局是 `lxmenu.c` 里的静态表，和网页版 CSS 分开维护。

### 相机界面共存与硬件按键实验（仅模拟器）

[device/tools/ui_overlay.py](device/tools/ui_overlay.py) 在本地模拟器里用相机界面模式（带 SD 卡镜像）验证两件事：

1. 启动到待机页后从 root shell 启动菜单，菜单写 DISP ch1，相机 OSD 保持在上层，退出时恢复 DISP 寄存器。
2. 菜单轮询 S5M2X V2.7 按键状态结构（PA `0x416D29EA0`，指针槽 `0x41D1A7A98` → `0x16D29EA0`，`+0` 为 u32 键位图，见分析报告 360），只读不写。

实测结果（`overlay6`–`overlay8`）：

- 相机界面模式下检测到相机 UI 后自动使用 OSD 安全区（日志 `OSD-safe layout (camera UI present)`）：顶部格式栏和底部曝光信息落在上下暗带里，三栏面板从 62px 到 566px，不再被 OSD 压住；3 秒内菜单 DISP 寄存器保持，退出后原显示恢复。截图 [overlay7/01-menu.png](images/overlay7/01-menu.png)。`overlay6` 是安全区布局之前的对照，OSD 会压到菜单页眉/页脚。
- 机身按键读取：`overlay7` 里 QMP 确认/返回对应日志 `hwkey 16`（`0x10` CENTER）和 `hwkey 8192`（`0x2000` Q_MENU），菜单状态从顶层 25 项进入“照片格调”子页 39 项，再返回顶层；`overlay8` 里 QMP `up` 两次对应 `hwkey 8` ×2，选中行从“照片格调（standard）”移到“测光模式（多点测光）”。安全区模式下菜单仍是 `safe=1`。
- 同一组按键也会送到相机 UI：`overlay7` 的 QMP `down` 和 `overlay8` 的 QMP `up` 都让相机 UI 打开了自己的菜单，把我们的菜单盖住（[overlay7/03-hwkey-center.png](images/overlay7/03-hwkey-center.png)、[overlay8/03-hwkey-nav.png](images/overlay8/03-hwkey-nav.png)）。安全区布局之前的 [overlay6/03-hwkey-center.png](images/overlay6/03-hwkey-center.png) 则是相机 UI 那一次没响应时，菜单子页在 OSD 下可见的样子。输入归属和按键消费仍未解决。
- 模拟器模型里的 QMP 键名与 x27 键名不是一一对应（例如 QMP `down` 在键位图里是 `0x10` CENTER，QMP `spc` 是 `0x1` LEFT）；给菜单测试按键时需要按住更久，并按实际位图选键。真机按键解释仍应以报告 360 的键位表为准，真机按键本身尚未验证。
- 相机界面模式还发现一个模拟器专属现象：启动几秒后低 RAM 里的注入 rootfs 会被覆盖，直接读 `/bin/lumix-core` 会报 SQUASHFS 错误。脚本先挂 rfs2（取得 chmod）和 tmpfs，把菜单复制到 `/tmp/lx` 后启动；真机从 NAND/正常 init 走，不受这个绕行影响。

复跑：

```sh
cd work/lumix-core/device
python3 tools/ui_overlay.py overlay7
# 只做方向键导航、避免相机 UI 打开自己菜单时：
OVERLAY_NAV=up python3 tools/ui_overlay.py overlay8
```

脚本需要本机 `~/emu-s5m2x` 和 `~/emu-s5m2x/runtime/sd/emusd.pristine.raw`。按键状态地址另有 [device/tools/key_probe.py](device/tools/key_probe.py) 用 QMP 直接读回验证。宿主端可用 `./build/lxhost --safe` 检查安全区布局。以上都是离线模拟器结果；真机未验证，所有 README 里的帧缓冲、DISP 和按键地址仍只是 x27 V2.7 的地址假设。

## GitHub 项目取舍

| 参考 | 值得借鉴的做法 | 本项目落点 |
|---|---|---|
| [Lumen](https://github.com/wynnmod/lumen#核心特点)，S5M2 V3.7 | Core ABI v11、统一菜单、照片格调单写者、受保护设置 | 同一资源由一个服务管理。当前先统一绘制，后续再加菜单和设置服务。S5M2X 不能假定与它二进制兼容 |
| [Luminol](https://github.com/LumiMod/Luminol)，S5/S5D V2.90 | 插件列表、连续异常时停止加载。[景深 HUD 案例](https://github.com/LumiMod/Luminol/pull/125) 记录了关机与卸载的清理顺序 | 每插件独立图层，由核心清空。插件返回失败时不提交任何绘制结果，等待手动启用 |
| [Magic Lantern 模块头文件](https://github.com/reticulatedpines/magiclantern_simplified/blob/dev/src/module.h) | 统一按键、按事件分发、限制逐帧工作量 | 本轮帧回调只生成矩形。下一步分开按键、界面和拍摄事件 |
| [Flipper FAP](https://github.com/flipperdevices/flipperzero-firmware/blob/dev/documentation/AppsOnSDCard.md) | 显式 API 版本和可导出符号清单 | 核心先校验 API 与必需能力。插件依赖语义接口，机型和固件差异留给适配层 |
| [rpicam-apps](https://github.com/raspberrypi/rpicam-apps/blob/main/post_processing_stages/post_processing_stage.hpp) | 把配置、开始、逐帧处理、停止和资源释放分开 | 未来直方图、波形图需要独立图像输入和处理预算。合成后的 LCD 截图含原厂 UI，不能代表传感器数据 |
| [Lightbulb](https://github.com/LoredCast/lightbulb)，S5M2 V3.7 | 区分机内程序、桌面工具和研究记录 | 将桌面回放与可移植 C 代码分开，分别记录验证范围 |

## 复跑

在项目根目录执行。编译和 C 测试仅需 C11 编译器与 Make，像素对照另需带 Pillow 的 Python 和下文列出的本地截图。

```sh
make -C work/lumix-core check
work/lumix-core/demo recording thirds rec_border
python3 work/lumix-core/replay.py
```

`demo` 无参数列出插件，状态取 `idle`、`recording` 或 `unknown`，之后列出启用的 ID。无 ID 时没有叠加。输出每行依次为 x、y、宽、高、RGBA。回放工具生成 [三分线](thirds.png)、[红框](rec_border.png)、[组合](both.png)。

## 增加一个功能

1. 参考 [三分线](plugins/thirds.c) 新建 `plugins/<id>.c`，按 [接口](lumix.h) 提供常量描述符、唯一 ID、标题、API、所需能力和绘制函数。每帧最多 16 个矩形，调用者负责写入前检查容量。
2. 在 [演示宿主](demo.c) 声明描述符并加入 `plugins[]`。构建自动包含目录中的 C 源码。注册后默认关闭。用 `lx_enable` 按 ID 启停，按注册顺序叠加。核心当前最多容纳 8 个插件。
3. 在 [测试](test.c) 覆盖关闭、状态未知、开启、关闭后无残留。单线程顺序调用，所有描述符的生命周期应覆盖核心。只接受可信的静态插件，返回值和输出校验无法隔离 C 越界写、崩溃或死循环。

## 本轮结果与后续顺序

宿主 C 测试、ASan/UBSan 和截图像素对照均通过。宿主 `sizeof(LxCore)` 为 1,744 字节，不含栈、插件代码与画面。Clang 以 `aarch64-none-elf -ffreestanding` 分别编译核心与两个插件通过，尚未链接目标运行时。录制状态由测试输入指定。

1. 首先接模拟器状态回放，用带来源和帧号的取景、菜单、回放、录制、未知事件验证切换。只有明确的取景区域才能显示叠加，缺失状态时隐藏对应提示。
2. 再用同一注册表生成菜单。每个选项声明类型、默认值、可选范围和依赖，按插件 ID 隔离配置。由核心处理撤销、故障恢复和版本迁移。
3. 影像类功能按资源分服务。多个色彩预设共享一个格调服务，视频格式按预览、录制、回放分别验收。AF 信息需要独立数据源。机身适配、持久化和动态加载需要各自的兼容性与恢复验证，当前均未实现。

## 设计决策与改动单 · 2026-12-14

本轮只验证一个问题。两个取景功能能否共享一套接口，独立启停且无需改动核心？选 C11 静态注册和离线回放，接口可在宿主直接测试。动态加载、机身接入、设置落盘均留待后续。此目录独立于发布仓库。

### 历史核对

已按症状、显示地址、接口名检索 `analysis/*.md`，查询包括插件冲突、卸载、OSD 回滚、`0x16484000`、`cmd_boot`、`osd_mount` 和 `on_frame`。

| 线索 | 既有结论 | 是否被推翻 | 本轮取舍 |
|---|---|---|---|
| 71 §2，S5 插件架构 | 三层分工可借鉴 | 文中 ABI v2 是历史版本，上游现列 v3 | 自定义源代码接口，不承诺二进制兼容 |
| 170、173，首屏差异 | 设置页电池图标随基线变化 | 否 | 同一张取景图作开关对照，首屏不当取景 |
| 398、412、443，DISP ch1 | 模拟器能合成画面 | 未证明机身可用 | 只用本地副本，不读写地址 |
| 522、535、711，文件与首屏 | 主机可取回画面，厂商 DFS 端到端仍有限制 | 未见可依赖的 DFS 验收 | 复用截图格式，不依赖机身文件系统 |
| 809、810，预览和录制不一致 | 预览、文件和 AF 证据需要分别验证 | 否 | 不从截图推断是否在录制、是否有相位对焦 |

### 输入、观测与回滚

1. 已有 `work/mac/emuctl.py:232–277` 的 `cmd_boot` 可取回首屏。演示另选已有的 `work/s9port/sim/logs/unified_rec_start.png`，960×640，中央 960×540 为本例指定的取景区。无需重新启动模拟器。
2. 宿主给出取景区域和明确的状态。核心校验插件、逐帧分发、核对每个插件提交的绘制命令。宿主在原图副本上合成，本轮只读源图。
3. 用回调次数判定是否触发，用提交命令和像素差判定是否生效。禁用后下一帧重建，全部关闭应与原图逐像素一致。错误插件提交的部分结果应全部丢弃。

| 改动 | 地址及原值 | 新值 | 依据与验收 | 回滚 |
|---|---|---|---|---|
| `work/lumix-core/`，根 `TODO.md` 追加索引 | 无设备地址，原无该目录 | 本地代码、测试、回放和说明 | 上表及开关对照、异常测试 | 停用本地工具，撤去新增目录与索引 |

无需相机会话、远程请求、热启动窗口或固件改动。
