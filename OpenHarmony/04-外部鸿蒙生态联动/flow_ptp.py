#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow_ptp.py —— LUMIX Flow USB PTP 可复用封装（Mac / HarmonyOS 移植参考）

把已验证的 Flow USB 能力集中在一个类里：
  - 会话：0x9102 LuxOpenSession / 0x1002 StdOpenSession
  - 直播：0x9412 参数 0x0D000010/0x0D000011；0x9706 取帧
  - AF 信息：0x9401 [0x01000010] -> 4936B TLV
  - AF 属性：0x9402 读 / 0x9403 写
  - AF 触发：0x9405 [CtrlID]（OneShot=0x03000024）
  - AF 点：0x9416 [A1/A2/A4/A5] + 数据帧
  - 任意点焦点框读回：0x020001D0/D1

ArkTS 移植时对应关系：
  ptp_client 的 USB bulk 传输 -> @ohos.usbManager bulkTransfer
  同步 send/recv -> Worker/TaskPool 串行队列（同一时间只允许一个 PTP 请求）
  本类的每个方法 -> ArkTS 的 FlowPtp 方法
"""
import struct

from ptp_client import PTP, pick

# ---- PTP opcodes ----
OP_STD_OPEN = 0x1002
OP_STD_CLOSE = 0x1003
OP_LUX_OPEN = 0x9102
OP_LUX_CLOSE = 0x9103
OP_CTRL_LIVEVIEW = 0x9412
OP_GET_LIVEVIEW_DATA = 0x9706
OP_GET_AF_INFO = 0x9401
OP_GET_PROP = 0x9402
OP_SET_PROP = 0x9403
OP_CTRL_REC_AF_AE = 0x9405
OP_EXE_PARAM_INFO = 0x9416

# ---- Live view ----
LV_START = 0x0D000010
LV_STOP = 0x0D000011
AF_GET_ALL = 0x01000010

# ---- AF controls ----
AF_ONESHOT = 0x03000024
AF_LOCK_AF = 0x03000022
AF_LOCK_AE = 0x03000021
AF_LOCK_AFAE = 0x03000023
AF_LOCK_CLEAR = 0x03000025
AF_AREA_START = 0x030000A1
AF_AREA_MOVE = 0x030000A2
AF_AREA_END = 0x030000A4
AF_AREA_CLEAR = 0x030000A5

# 手动对焦驱动（Tether Near/Far 按钮同一接口）
FOCUS_DRIVE = 0x03010011
FOCUS_STOP = 0
FOCUS_FAR_FAST = 1
FOCUS_FAR_SLOW = 2
FOCUS_NEAR_SLOW = 3
FOCUS_NEAR_FAST = 4

# ---- Properties ----
PROP_AFAREA = 0x02000070
PROP_AF_MODE = 0x02000071
PROP_AF_AREA_PARAM = 0x02000072
PROP_AF_FRAME = 0x020001D0
PROP_AF_FRAME_ONEPOINT = 0x020001D1
PROP_AF_FRAME_MULTI = 0x020001D4
PROP_AF_FRAME_FACE_SIZE = 0x020001D8

AF_TAGS = {
    0x01000010: "GetAll", 0x01000011: "AFStatus", 0x01000012: "AFFrameDisplay",
    0x01000013: "AFFace", 0x01000014: "AFTracking", 0x01000015: "AFType",
    0x01000016: "AFEyes", 0x01000017: "AFHumanDetection",
    0x01000018: "AFHumanDetectionFirst", 0x01000019: "ObjectSelectionMode",
    0x0100001A: "PDAF", 0x0100001B: "PDAFFrame",
    0x0100001C: "ContrastAFFrameNum", 0x0100001D: "PDAFFrameNum",
}

AF_STATUS_IDLE = 0xFFFF
AF_STATUS_BUSY = 0xFFFE
AF_STATUS_FOCUSED = 0x0000


def parse_tlv(data):
    """解析 0x9401 返回的 TLV：[(tag, name, bytes), ...]"""
    out = []
    off = 0
    while off + 8 <= len(data):
        tag, size = struct.unpack_from("<II", data, off)
        off += 8
        if size > len(data) - off:
            break
        out.append((tag, AF_TAGS.get(tag, "?"), data[off:off + size]))
        off += size
    return out


class FlowPtp:
    def __init__(self):
        self.p = PTP(pick())

    # ---- session ----
    def open(self):
        try:
            self.p.send(OP_STD_CLOSE, [], timeout=1000)
        except Exception:
            pass
        try:
            self.p.send(0x1001, want_data=True)
        except Exception:
            pass
        self.p.send(OP_LUX_OPEN, [0x00010001], want_data=True, timeout=3000)
        self.p.send(OP_STD_OPEN, [1], want_data=True, timeout=3000)

    def close(self):
        try:
            self.liveview_stop()
        except Exception:
            pass
        for op in (OP_STD_CLOSE, OP_LUX_CLOSE):
            try:
                self.p.send(op, [], timeout=1000)
            except Exception:
                pass

    # ---- live view ----
    def liveview_start(self):
        return self.p.send(OP_CTRL_LIVEVIEW, [LV_START], want_data=True, timeout=3000)[0]

    def liveview_stop(self):
        return self.p.send(OP_CTRL_LIVEVIEW, [LV_STOP], want_data=True, timeout=3000)[0]

    def get_frame(self, retries=30, interval=0.04, timeout=1500):
        """返回完整 PTP 数据块（通常含 JPEG）；未就绪返回 None。"""
        for _ in range(retries):
            try:
                rc, d = self.p.send(OP_GET_LIVEVIEW_DATA, [], want_data=True, timeout=timeout)
            except Exception:
                return None
            if rc == 0x2001 and d:
                return d
            # 0x2015 NoValidObjectInfo / 0x2019 DeviceBusy
            import time
            time.sleep(interval)
        return None

    @staticmethod
    def extract_jpeg(data):
        j = data.find(b"\xff\xd8\xff")
        if j < 0:
            return None
        k = data.rfind(b"\xff\xd9")
        return data[j:k + 2] if k > j else None

    # ---- AF info ----
    def af_info(self):
        rc, d = self.p.send(OP_GET_AF_INFO, [AF_GET_ALL], want_data=True, timeout=2500)
        if rc != 0x2001:
            return rc, []
        return rc, parse_tlv(d)

    def af_status(self):
        rc, tags = self.af_info()
        if rc != 0x2001:
            return None
        for tag, name, val in tags:
            if name == "AFStatus" and len(val) >= 2:
                return int.from_bytes(val[:2], "little")
        return None

    # ---- AF properties ----
    def get_prop(self, code):
        rc, d = self.p.send(OP_GET_PROP, [code], want_data=True, timeout=2000)
        if rc != 0x2001 or len(d) < 10:
            return rc, None
        vsize = struct.unpack_from("<H", d, 4)[0]
        return rc, d[8:8 + vsize]

    def set_prop(self, code, value_bytes):
        data = struct.pack("<IHH", code, len(value_bytes), 0) + value_bytes
        return self.p.send(OP_SET_PROP, [code], data=data, want_data=False, timeout=2500)[0]

    # ---- AF frame (read back) ----
    def af_frame_onepoint(self):
        rc, d = self.p.send(OP_GET_PROP, [PROP_AF_FRAME], want_data=True, timeout=2000)
        if rc != 0x2001:
            return None
        off = 0
        while off + 8 <= len(d):
            c, sz, pad = struct.unpack_from("<IHH", d, off)
            off += 8
            v = d[off:off + sz]
            off += sz
            if c == PROP_AF_FRAME_ONEPOINT and len(v) >= 8:
                x, y, w, h = struct.unpack_from("<HHHH", v, 0)
                return {"x": x, "y": y, "w": w, "h": h}
        return None

    # ---- AF control ----
    def af_oneshot(self):
        return self.p.send(OP_CTRL_REC_AF_AE, [AF_ONESHOT], want_data=True, timeout=2500)[0]

    def focus_drive(self, mode):
        """驱动镜头对焦马达：0 stop / 1 far_fast / 2 far_slow / 3 near_slow / 4 near_fast。
        用于外部 AI 辅助反差对焦（粗调后交给 AF OneShot 细调）。"""
        data = struct.pack("<III", FOCUS_DRIVE, 4, int(mode))
        return self.p.send(OP_EXE_PARAM_INFO, [FOCUS_DRIVE], data=data,
                           want_data=True, timeout=2500)[0]

    def af_lock(self, ctrl=AF_LOCK_AF):
        return self.p.send(OP_CTRL_REC_AF_AE, [ctrl], want_data=True, timeout=2500)[0]

    def _af_area(self, ctrl, x=None, y=None):
        if x is None:
            data = struct.pack("<II", ctrl, 0)
        else:
            data = struct.pack("<IIHH", ctrl, 4, int(x) & 0xFFFF, int(y) & 0xFFFF)
        return self.p.send(OP_EXE_PARAM_INFO, [ctrl], data=data, want_data=True, timeout=2500)[0]

    def af_area_start(self, x, y):
        return self._af_area(AF_AREA_START, x, y)

    def af_area_move(self, x, y):
        return self._af_area(AF_AREA_MOVE, x, y)

    def af_area_end(self):
        return self._af_area(AF_AREA_END)

    def af_area_clear(self):
        return self._af_area(AF_AREA_CLEAR)

    # ---- helpers ----
    def focus_and_confirm(self, timeout=1.5):
        """AF OneShot + 轮询 AFStatus；返回合焦耗时 ms 或 None。"""
        import time
        if self.af_oneshot() != 0x2001:
            return None
        t0 = time.time()
        while time.time() - t0 < timeout:
            st = self.af_status()
            if st == AF_STATUS_FOCUSED:
                return round((time.time() - t0) * 1000, 1)
            time.sleep(0.05)
        return None
