"""Zero-dependency WinUSB transport for Panasonic S5M2X Service Mode (04DA:2370).

READ-ONLY BY DESIGN: the RAM write path (opcode 0x9c) has been removed from this
package. Only 0x5c read frames are ever sent to the camera.

Provides:
  - Auto-discovery of USB\\VID_04DA&PID_2370 via SetupAPI DIGCF_PRESENT,
    falling back to the legacy registry DeviceClasses lookup
  - Fast 1 KiB block read (opcode 0x5c, ~1 MiB/s, safe on unmapped addresses)
  - read_mem(addr, size): arbitrary byte range via aligned 1 KiB block reads
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import struct
import time
import winreg

kernel32 = ctypes.windll.kernel32
winusb = ctypes.windll.winusb

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 1
FILE_SHARE_WRITE = 2
OPEN_EXISTING = 3
FILE_FLAG_OVERLAPPED = 0x40000000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

GUID_DEVINTERFACE_USB_DEVICE = "{a5dcbf10-6530-11d2-901f-00c04fb951ed}"


class WINUSB_SETUP_PACKET(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("RequestType", ctypes.c_ubyte),
        ("Request", ctypes.c_ubyte),
        ("Value", ctypes.c_ushort),
        ("Index", ctypes.c_ushort),
        ("Length", ctypes.c_ushort),
    ]


kernel32.CreateFileW.restype = wt.HANDLE
kernel32.CreateFileW.argtypes = [
    wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE
]


def find_dcs5_device_paths():
    """Find all WinUSB device interface paths for VID_04DA&PID_2370.

    Prefers a live SetupAPI enumeration (registry DeviceClasses entries can be stale
    after re-plug / mode switches, yielding ERROR_FILE_NOT_FOUND on CreateFileW).
    """
    live = _find_via_setupapi()
    if live:
        return live
    return _find_via_registry()


def _find_via_setupapi():
    """Enumerate present WinUSB interfaces with SetupDi* and return their real paths."""
    setupapi = ctypes.windll.setupapi
    DIGCF_PRESENT = 0x02
    DIGCF_DEVICEINTERFACE = 0x10
    INVALID_HANDLE = ctypes.c_void_p(-1).value

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD),
                    ("Data4", ctypes.c_ubyte * 8)]

    class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("InterfaceClassGuid", GUID),
                    ("Flags", wt.DWORD), ("Reserved", ctypes.POINTER(ctypes.c_ulong))]

    def guid_from_str(s):
        parts = s.strip("{}").split("-")
        g = GUID()
        g.Data1 = int(parts[0], 16)
        g.Data2 = int(parts[1], 16)
        g.Data3 = int(parts[2], 16)
        tail = bytes.fromhex(parts[3] + parts[4])
        for i in range(8):
            g.Data4[i] = tail[i]
        return g

    guid = guid_from_str(GUID_DEVINTERFACE_USB_DEVICE)
    hdev = setupapi.SetupDiGetClassDevsW(
        ctypes.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE
    )
    if not hdev or hdev == INVALID_HANDLE:
        return []

    paths = []
    try:
        idx = 0
        while True:
            did = SP_DEVICE_INTERFACE_DATA()
            did.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
            if not setupapi.SetupDiEnumDeviceInterfaces(
                hdev, None, ctypes.byref(guid), idx, ctypes.byref(did)
            ):
                break
            idx += 1
            needed = wt.DWORD(0)
            setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdev, ctypes.byref(did), None, 0, ctypes.byref(needed), None
            )
            if not needed.value:
                continue
            buf = (ctypes.c_ubyte * needed.value)()
            # SP_DEVICE_INTERFACE_DETAIL_DATA_W.cbSize: 8 on x64, 6 on x86
            ctypes.cast(buf, ctypes.POINTER(wt.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            if not setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdev, ctypes.byref(did), buf, needed.value, None, None
            ):
                continue
            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            if "vid_04da&pid_2370" in path.lower():
                paths.append(path)
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hdev)
    return paths


def _find_via_registry():
    """Find all WinUSB device interface paths for VID_04DA&PID_2370 (legacy fallback)."""
    paths = []
    reg_key = rf"SYSTEM\CurrentControlSet\Control\DeviceClasses\{GUID_DEVINTERFACE_USB_DEVICE}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_key) as root:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, i)
                    i += 1
                except OSError:
                    break
                if "vid_04da&pid_2370" in sub.lower():
                    # Convert ##?#USB#... to \\?\USB#...
                    cleaned = sub
                    if cleaned.startswith("##?#"):
                        cleaned = r"\\?\\"[:-1] + cleaned[4:]
                    paths.append(cleaned)
    except OSError:
        pass
    return paths


class LumixServiceUSB:
    BLOCK_SIZE = 1024
    FRAME_5C = 1030

    # Vendor control request type used as the phase flag.
    #   S5      : 0x40  (vendor / device recipient)      -- works on DC-S5
    #   S5M2X   : 0x41  (vendor / interface recipient)   -- 0x40 is STALLed
    # Measured 2026-11-30 on DC-S5M2X (fw 2.7): WinUsb_ControlTransfer with
    # 0x40 fails with err=22 (ERROR_BAD_COMMAND = device STALL); 0x41 returns OK.
    CTRL_REQUEST_TYPE = 0x41

    def __init__(self, path=None, timeout_ms=2000, ctrl_recipient=None):
        self.ctrl_request_type = (
            self.CTRL_REQUEST_TYPE if ctrl_recipient is None else ctrl_recipient
        )
        candidates = [path] if path else find_dcs5_device_paths()
        if not candidates:
            raise RuntimeError(
                "No Panasonic S5M2X (04DA:2370) found in DeviceClasses. "
                "Set right dial to P, left dial to Single, hold Playback + AF ON and power on "
                "(右转轮调到P档、左转轮调到单拍，同时按住回放+AF ON键开机进入临时服务模式，否则会一直识别成其他模式)."
            )

        last_err = None
        self.hfile = None
        self.husb = ctypes.c_void_p()
        for cand in candidates:
            hf = kernel32.CreateFileW(
                cand,
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                FILE_FLAG_OVERLAPPED,
                None,
            )
            if hf == INVALID_HANDLE_VALUE or not hf:
                last_err = kernel32.GetLastError()
                continue
            husb = ctypes.c_void_p()
            if winusb.WinUsb_Initialize(wt.HANDLE(hf), ctypes.byref(husb)):
                self.hfile = hf
                self.husb = husb
                self.device_path = cand
                break
            last_err = kernel32.GetLastError()
            kernel32.CloseHandle(wt.HANDLE(hf))

        if not self.hfile:
            raise RuntimeError(
                "Could not open the 04DA:2370 WinUSB interface "
                f"(last_err={last_err}). Either the camera is not in service mode, "
                "or the interface is not bound to WinUSB. "
                "Enter service mode: power off, right dial to P, left dial to Single, "
                "hold Playback + AF ON and power on; then bind WinUSB (Zadig)."
            )

        self.READ_EP = 0x81
        to = wt.ULONG(timeout_ms)
        for ep in (0x01, self.READ_EP):
            winusb.WinUsb_SetPipePolicy(
                self.husb, ctypes.c_ubyte(ep), wt.ULONG(3), wt.ULONG(4), ctypes.byref(to)
            )

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def close(self):
        if getattr(self, "husb", None):
            winusb.WinUsb_Free(self.husb)
            self.husb = None
        if getattr(self, "hfile", None):
            kernel32.CloseHandle(wt.HANDLE(self.hfile))
            self.hfile = None

    def _ctrl(self, wIndex):
        pkt = WINUSB_SETUP_PACKET(self.ctrl_request_type, 0x00, 0, wIndex, 0)
        transferred = wt.ULONG(0)
        if not winusb.WinUsb_ControlTransfer(
            self.husb, pkt, None, 0, ctypes.byref(transferred), None
        ):
            raise RuntimeError(f"ControlTransfer failed: err={kernel32.GetLastError()}")

    def _write(self, data):
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        transferred = wt.ULONG(0)
        if not winusb.WinUsb_WritePipe(
            self.husb, ctypes.c_ubyte(0x01), buf, len(data), ctypes.byref(transferred), None
        ):
            raise RuntimeError(f"WritePipe failed: err={kernel32.GetLastError()}")
        return transferred.value

    def _read(self, size):
        buf = (ctypes.c_ubyte * size)()
        transferred = wt.ULONG(0)
        if not winusb.WinUsb_ReadPipe(
            self.husb, ctypes.c_ubyte(self.READ_EP), buf, size, ctypes.byref(transferred), None
        ):
            raise RuntimeError(f"ReadPipe failed: err={kernel32.GetLastError()}")
        return bytes(buf[: transferred.value])

    def read_block(self, addr, delay=0.0, retries=4):
        """Read 1024 bytes with automatic retry on transient USB failures (err=31 etc.)."""
        last = None
        for attempt in range(retries):
            try:
                return self._read_block_once(addr, delay)
            except RuntimeError as e:
                last = e
                time.sleep(0.05 * (attempt + 1))
        raise RuntimeError(f"0x5c read_block(0x{addr:08x}) failed after {retries} tries: {last}")

    def _read_block_once(self, addr, delay=0.0):
        """Read 1024 bytes from physical address `addr` using safe opcode 0x5c."""
        p = bytearray(self.FRAME_5C)
        p[0] = 0x01
        p[1] = 0x00
        p[2] = 0xFF
        p[3] = 0x5C
        p[4:8] = (addr & 0xFFFFFFFF).to_bytes(4, "little")
        p[8:12] = ((addr + self.BLOCK_SIZE) & 0xFFFFFFFF).to_bytes(4, "little")
        p[self.FRAME_5C - 2] = sum(p[1 : self.FRAME_5C - 2]) & 0xFF
        p[self.FRAME_5C - 1] = 0x00

        self._ctrl(0)
        self._write(bytes(p))
        if delay > 0:
            time.sleep(delay)
        self._ctrl(1)
        t = self._read(1)
        if t != b"\x01":
            raise RuntimeError(f"0x5c unexpected type byte: {t.hex()}")
        self._ctrl(1)
        rx = self._read(self.FRAME_5C)
        if len(rx) != self.FRAME_5C:
            raise RuntimeError(f"0x5c short frame: {len(rx)}")
        chk = sum(rx[1 : self.FRAME_5C - 2]) & 0xFF
        if rx[3] != 0x05 or rx[-2] != chk or rx[-1] != 0:
            raise RuntimeError(f"0x5c bad reply: op={rx[3]:#04x}")
        return rx[4 : 4 + self.BLOCK_SIZE]

    def read_mem(self, addr, size):
        """Read arbitrary byte range using aligned 1 KiB 0x5c block reads."""
        start_blk = addr & ~0x3FF
        end_addr = addr + size
        buf = bytearray()
        for b_addr in range(start_blk, end_addr, self.BLOCK_SIZE):
            buf += self.read_block(b_addr)
        offset = addr - start_blk
        return bytes(buf[offset : offset + size])





