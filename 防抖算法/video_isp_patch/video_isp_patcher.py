#!/usr/bin/env python3
"""video_isp_patcher.py — S5M2X V2.7 视频硬件 ISP 四合一离线校验与本地 QEMU 模拟器注入验证

安全声明：
  - 仅用于离线静态校验 (`plan`) 与本地 QEMU 模拟器 RAM 实跑验证 (`emu`)。
  - 绝不写真机 NAND，绝不通过 `/dev/mem` 写入真机 RTOS！
"""
import argparse
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(os.environ.get("LUMIX_ROOT", Path(__file__).resolve().parents[2]))
EMU_ROOT = Path(os.environ.get("EMU_ROOT", Path.home() / "emu-s5m2x"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "谷歌相机算法" / "google_hdr_patch"))
sys.path.insert(0, str(EMU_ROOT / "aux"))
import google_hdr_menu_patch as gmp
import power_run_local as prl

EEP_V27 = ROOT / "work/sdlogic/upd_v27_plain/18_eep_fix.bin"
DATA = Path(__file__).resolve().parent / "data"

# 运行期物理地址 (PA) 与虚拟地址偏移 (VA = PA - 0x300000000)
EEP_BASE_PA     = 0x40F870000
VA_DELTA        = 0x300000000

PDAF_GATE_PA    = EEP_BASE_PA + 0x5C26     # u16: 800 (F8.0) -> 1800 (F18.0)
GYRO_WALK_PA    = EEP_BASE_PA + 0x7240     # 8 B: GyroEIS Walk/Motion gain ramp (100,400 -> 220,850 MAX)
GYRO_FOCAL_PA   = EEP_BASE_PA + 0x7400     # 128 B: BIS+OIS+EIS=1000 全焦段暴力稳配比表
GYRO_FILT_PA    = EEP_BASE_PA + 0x7600     # 96 B: Walk/EIS 滤波千分比表 (3.3x 强平滑)
VLOG_CNR_PA     = EEP_BASE_PA + 0xD800     # 4096 B: V-Log ISO 自适应纯净 CNR 表
TDNR_ISO13_PA   = EEP_BASE_PA + 0x13E3A    # 26 B: 3DNR/TDNR 13 档 ISO 时域降噪强度表
TDL_PLANES      = [(0x41E9018F0, 0), (0x41E9065B4, 1), (0x41E90B278, 2)]

# eis.c 云台阻尼积分常数（MAX LOCK 档，零额外裁切、零画质损失！）
APP_BASE_PA     = 0x41CA36000
EIS_DAMP_A_PA   = APP_BASE_PA + 0x51B0A0   # mov w1, #0x36b (875) -> mov w1, #0x3cf (975)
EIS_DAMP_B_PA   = APP_BASE_PA + 0x51B0A4   # mov w0, #0x2ee (750) -> mov w0, #0x3a2 (930)
EIS_CLAMP_A_PA  = APP_BASE_PA + 0x51B0FC   # mov w8, #0x3d4 (980) -> mov w8, #0x3e5 (997)
EIS_CLAMP_B_PA  = APP_BASE_PA + 0x51B100   # cmp w2, #0x3d4       -> cmp w2, #0x3e5


def build_video_ops():
    ops = [
        (PDAF_GATE_PA,  (DATA / "pdaf_f18.bin").read_bytes(), "PDAF aperture gate: F8.0(800) -> F18.0(1800)"),
        (GYRO_WALK_PA,  (DATA / "gyroeis_walk_ramp.bin").read_bytes(), "GyroEIS Walk/Motion gain ramp: (100,400) -> (220,850) MAX"),
        (GYRO_FOCAL_PA, (DATA / "gyroeis_focal_ratio_128b.bin").read_bytes(), "BIS+OIS+EIS=1000 full-range MAX fusion matrix (16-200mm)"),
        (GYRO_FILT_PA,  (DATA / "gyroeis_filter_96b.bin").read_bytes(), "GyroEIS Walk IIR filter table (3.3x stronger damping, 96 B)"),
        (VLOG_CNR_PA,   (DATA / "vlog_cnr_clean_4k.bin").read_bytes(), "V-Log CNR 4KB: remove 1023 brick-wall blur, LCEN=0, ISO-adaptive"),
        (TDNR_ISO13_PA, (DATA / "tdnr_iso13_table.bin").read_bytes(), "3DNR/TDNR 13-step ISO temporal denoise ramp (0x80->0xA8)"),
        (EIS_DAMP_A_PA, bytes.fromhex("e1798052"), "eis.c MAX-LOCK damping A: 875/1000 -> 975/1000"),
        (EIS_DAMP_B_PA, bytes.fromhex("40748052"), "eis.c MAX-LOCK damping B: 750/1000 -> 930/1000"),
        (EIS_CLAMP_A_PA, bytes.fromhex("a87c8052"), "eis.c MAX-LOCK clamp mov: 980/1000 -> 997/1000"),
        (EIS_CLAMP_B_PA, bytes.fromhex("5f940f71"), "eis.c MAX-LOCK clamp cmp: 980/1000 -> 997/1000"),
    ]
    tdl = (DATA / "tdl_cinema_17x17x17.bin").read_bytes()
    for pa, idx in TDL_PLANES:
        ops.append((pa, tdl[idx * 0x4CC4 : (idx + 1) * 0x4CC4], f"Cinema Rolloff 17^3 hardware TDL plane {idx}"))
    return ops


def cmd_plan():
    eep = EEP_V27.read_bytes()
    assert struct.unpack_from("<H", eep, 0x5C26)[0] == 800, "Static PDAF gate anchor mismatch!"
    assert struct.unpack_from("<H", eep, 0xE6B6 + 21 * 2)[0] == 1, "Static V-Log LCEN anchor mismatch!"
    ops = build_video_ops()
    total = sum(len(d) for _, d, _ in ops)
    print("=== Video Hardware ISP Offline Plan Verified OK (100% static anchors matched) ===")
    print(f"Total ops: {len(ops)}, total bytes: {total}")
    for pa, d, desc in ops:
        print(f"  PA {pa:#011x} (VA {pa-VA_DELTA:#011x}) [{len(d):5d} B] : {desc}")


def qmp_call(qf, cmd, **kw):
    msg = {"execute": cmd}
    if kw:
        msg["arguments"] = kw
    qf.write((json.dumps(msg) + "\n").encode())
    qf.flush()
    while True:
        obj = json.loads(qf.readline())
        if "return" in obj:
            return obj["return"]
        if "error" in obj:
            raise RuntimeError(obj["error"])


def cmd_emu():
    work = Path(tempfile.mkdtemp(prefix="vid-isp-", dir="/tmp"))
    qmp_sock = work / "qmp"
    gdb_sock = work / "gdb"
    uart_log = work / "uart.log"

    profile = work / "micon.bin"
    profile.write_bytes(prl.loader1_micon_profile(EMU_ROOT / "aux/m1/s5m2_sram_08400000.bin"))

    env = {k: v for k, v in os.environ.items() if not k.startswith("S5M2_")}
    env.update(
        S5M2_LOADER1_BOARD="1", S5M2_NAND_CMD="1",
        S5M2_NAND_RAW=str(EMU_ROOT / "aux/boot/s5m2x-loader1-console.raw"),
        S5M2_LOADER1_CONTROL="1", S5M2_LOADER1_DDR="1", S5M2_MICON="1",
        S5M2_LOADER1_MICON=str(profile), S5M2_LOADER1_MICON_STATUS="000000",
        S5M2_DISP="1", S5M2_GPU_VG="gc355", S5M2_I2C="1",
        S5M2_KEYS="1", S5M2_BIS_SPI="1", S5M2_SENSOR_SYNC="1",
        S5M2_BOOTROM="1", S5M2_BOOTROM_STUB=str(EMU_ROOT / "aux/m1/rom_stub.bin"),
        S5M2_BOOT_AREA=str(EMU_ROOT / "aux/boot/loader1.plain"),
    )

    print("[1/4] Launching S5M2X Camera-UI emulator...", flush=True)
    uf = uart_log.open("wb")
    proc = subprocess.Popen([
        str(EMU_ROOT / "build/qemu-system-aarch64"), "-M", "s5m2", "-m", "4041M", "-smp", "4",
        "-display", "none", "-monitor", "none", "-serial", "stdio", "-S", "-no-reboot", "-snapshot",
        "-qmp", f"unix:{qmp_sock},server=on,wait=off",
        "-gdb", f"unix:{gdb_sock},server=on,wait=off",
    ], cwd=str(work), env=env, stdin=subprocess.DEVNULL, stdout=uf, stderr=uf)
    try:
        for _ in range(50):
            if qmp_sock.exists():
                break
            time.sleep(0.1)
        qs = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        qs.connect(str(qmp_sock))
        qf = qs.makefile("rwb", buffering=0)
        qf.readline()
        qmp_call(qf, "qmp_capabilities")
        qmp_call(qf, "cont")

        t0 = time.time()
        while time.time() - t0 < 50:
            if uart_log.exists() and b"bootup done" in uart_log.read_bytes():
                break
            time.sleep(0.4)
        time.sleep(1.5)
        print(f"[2/4] Bootup done ({time.time()-t0:.1f}s). Connecting GDB & verifying live anchors...", flush=True)

        gdb = gmp.GdbStub(str(gdb_sock))
        try:
            # Pre-check live RAM anchors!
            pre_pdaf = struct.unpack("<H", gdb.read_mem(PDAF_GATE_PA - VA_DELTA, 2))[0]
            pre_mc0  = struct.unpack("<4h", gdb.read_mem(VLOG_CNR_PA - VA_DELTA + 2, 8))
            pre_lcen = struct.unpack("<H", gdb.read_mem(VLOG_CNR_PA - VA_DELTA + 0x0EB6 + 42, 2))[0]
            print(f"  [LIVE PRE-CHECK]  PDAF@0x5C26={pre_pdaf} (expect 800) | VLog MCYTH0={pre_mc0} | LCEN={pre_lcen}", flush=True)
            assert pre_pdaf == 800, f"Live PDAF mismatch: {pre_pdaf}"
            assert pre_mc0 == (1023, 768, 512, 256), f"Live VLog CNR mismatch: {pre_mc0}"
            assert pre_lcen == 1, f"Live LCEN mismatch: {pre_lcen}"

            ops = build_video_ops()
            for pa, data, desc in ops:
                gdb.write_mem(pa - VA_DELTA, data)
                rb = gdb.read_mem(pa - VA_DELTA, len(data))
                assert rb == data, f"Readback mismatch @{pa:#x}"

            post_pdaf = struct.unpack("<H", gdb.read_mem(PDAF_GATE_PA - VA_DELTA, 2))[0]
            post_mc0  = struct.unpack("<4h", gdb.read_mem(VLOG_CNR_PA - VA_DELTA + 2, 8))
            post_lcen = struct.unpack("<H", gdb.read_mem(VLOG_CNR_PA - VA_DELTA + 0x0EB6 + 42, 2))[0]
            print(f"  [LIVE POST-CHECK] PDAF@0x5C26={post_pdaf} (F18.0!) | VLog MCYTH0={post_mc0} | LCEN={post_lcen}", flush=True)
            print(f"  [GDB VERIFY] ALL {len(ops)}/{len(ops)} video ISP ops ({sum(len(d) for _,d,_ in ops)} B) written & verified OK!", flush=True)
        finally:
            gdb.close()

        print("[3/4] Resuming QEMU for 5s stability check...", flush=True)
        qmp_call(qf, "cont")
        time.sleep(5.0)
        st = qmp_call(qf, "query-status")
        print(f"  [STABILITY] QEMU status = {st} (running={st.get('running')})", flush=True)
        assert st.get("running") is True

        print("[4/4] Clean shutdown.", flush=True)
        qmp_call(qf, "quit")
        qs.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        uf.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["plan", "emu"])
    args = ap.parse_args()
    if args.mode == "plan":
        cmd_plan()
    else:
        cmd_emu()
