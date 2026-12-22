# DC-S5M2X 类 LUMIX Lab 控制协议与 OpenAPI 3.0 文档

> 适用对象：手机端（HarmonyOS NEXT / iOS / Android）与电脑端（macOS / Windows / Flutter / Tauri / Web）App 开发者
> 相机端实现：[oh_dsoftbus_lite.c](drivers-and-kernel/phase2-oh-services/oh_dsoftbus_lite.c)
> 参考客户端：[lumix-oh-ctl.py](tools/lumix-oh-ctl.py)

---

## 1. 端口总览

| 端口 | 协议 | 用途 |
|---|---|---|
| `UDP 5684` | OpenHarmony DSoftBus CoAP 发现 | 局域网广播/单播发送 `OH_DISCOVER`，返回相机 JSON 描述 |
| `TCP 37025` | 轻量控制面（行协议 + 二进制流） | 遥测、SD 列表与原片下载 `SD_GET`、快门/参数 ICC 透传、LUT 上传、触发飞牛 NAS 直传 |
| `TCP 8080` | **内嵌 HTTP REST & 媒体流服务**（带 CORS） | 供手机/电脑 App 直接用标准 HTTP 客户端或 `<img>` 加载照片原片、查参数、按快门 |

---

## 2. 控制面命令集（`TCP 37025`）

每条命令以 `\n` 结尾，支持同一连接发送多条命令，发送 `QUIT\n` 关闭连接：

| 命令 | 请求示例 | 响应格式 |
|---|---|---|
| `PING` | `PING` | `PONG\n` |
| `INFO` | `INFO` | 设备/内核/端口/硬件能力 JSON |
| `CAM_PARAMS` | `CAM_PARAMS` | `{"schema":"flow_ptp_v1","iso":"100","aperture":"2.8","shutter":"1/125","wb":"auto","activeLut":"V-Log","shutterCount":0,"rtosIccOpen":true,"sd1Mounted":true,"sd1FileCount":2,"httpApiPort":8080}` |
| `SD_LIST` | `SD_LIST` | `{"mounted":true,"files":[{"path":"DCIM/100_PANA/P1000001.JPG","size":4132,"url":"/api/sd/file/DCIM/100_PANA/P1000001.JPG"},...]}` |
| `SD_GET <relpath>` | `SD_GET DCIM/100_PANA/P1000001.JPG` | 首行 `OK <bytes>\n`，紧随 `<bytes>` 字节原始文件流（严格禁止 `..` 路径穿越） |
| `SHUTTER [act]` | `SHUTTER press`（支持 `press\|half\|release`） | 写入 `/dev/icc0`（`type=0x1001`）触发 SGI 15，返回 `{"ok":true,"action":"press","iccSent":true,"shutterCount":1}` |
| `SET_PARAM <k> <v>` | `SET_PARAM iso 800`（支持 `iso\|aperture\|shutter\|wb\|lut`） | 写入 `/dev/icc0`（`type=0x1002`）触发 SGI 15，返回 `{"ok":true,"key":"iso","value":"800","iccSent":true}` |
| `LUT_LIST` | `LUT_LIST` | `{"luts":[{"name":"cine_teal.cube","size":1024}]}` |
| `LUT_PUT <name> <bytes>` | `LUT_PUT cine.cube 1024\n<1024B>` | 保存 `.cube/.vlt` 至 `/tmp/luts/<name>` 并设为当前 `activeLut`，返回确认 JSON（上限 4 MB） |
| `NAS_SYNC <url> [u:p]` | `NAS_SYNC https://dav.xxx.5ddd.com:443/Photos/LUMIX user:pass` | 实时流式回传 `s5m2x-nas-sync` 上传日志与汇总 |

---

## 3. OpenAPI 3.0 规范（内嵌 HTTP REST & 媒体接口 `TCP 8080`）

```yaml
openapi: 3.0.3
info:
  title: LUMIX DC-S5M2X OH-DSoftBus Camera API
  version: 1.0.0
  description: 面向手机端与电脑端类 LUMIX Lab App 的轻量相机控制、照片流式下载与 NAS 同步接口。
servers:
  - url: http://127.0.0.1:8080
    description: 本地 QEMU 模拟器（SLIRP 端口转发）
  - url: http://192.168.7.2:8080
    description: USB-C NCM 有线网卡直连
paths:
  /api/info:
    get:
      summary: 获取相机硬件与端口能力描述
      responses:
        '200':
          description: 设备能力 JSON
  /api/params:
    get:
      summary: 获取当前拍摄参数（ISO/光圈/快门/白平衡/LUT/SD状态）
      responses:
        '200':
          description: flow_ptp_v1 遥测 JSON
  /api/sd/list:
    get:
      summary: 枚举 SD1 (/mnt/sd1/DCIM) 全部原片与 RAW 列表
      responses:
        '200':
          description: 含每张照片相对路径、字节数与直接下载 URL
  /api/sd/file/{relpath}:
    get:
      summary: 流式下载原片 JPG / RAW (RW2) / 视频（64 KB 分块零内存拷贝）
      parameters:
        - name: relpath
          in: path
          required: true
          schema:
            type: string
          example: DCIM/100_PANA/P1000001.JPG
      responses:
        '200':
          description: 原始文件内容（JPG 返回 image/jpeg，其余返回 application/octet-stream）
        '404':
          description: 文件不存在
  /api/luts:
    get:
      summary: 列出机内已上传的 .cube / .vlt LUT 文件
      responses:
        '200':
          description: LUT 列表 JSON
  /api/shutter:
    post:
      summary: 通过 RTOS ICC 16 槽环 + SGI 15 触发远程快门
      responses:
        '200':
          description: 快门触发确认 JSON
```
