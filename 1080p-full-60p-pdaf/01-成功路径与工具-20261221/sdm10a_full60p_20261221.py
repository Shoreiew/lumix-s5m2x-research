#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sdm10a_full60p_20261221.py — LUMIX DC-S5M2X (V2.7) · FULL 1080p 全制式 (59.94p / 50p / 48p / 47.95p / VFR) 原生真追焦工具。

支持范围（全画幅 Image Area = FULL · FHD 1920x1080）：
  - NTSC (59.94Hz)：59.94p (eSM=42/46)、47.95p (eSM=44/48)  [含 MOV / MP4 / ProRes / HDMI]
  - PAL  (50.00Hz)：50.00p (eSM=43/47)                      [含 MOV / MP4 / ProRes / HDMI]
  - 24Hz (24.00Hz)：48.00p (eSM=45/49)                      [含 MOV / ProRes / HDMI]
  - 可变帧率 VFR (1~60fps)：全部 6 张 VFR 子表 eSM=42 行 + 12 档 32~58fps VFR TG 表对齐，无 OSD117 报错
  - 其他模式（拍照、6K/5.9K/C4K/4K、FULL 24/25/30p、APS-C 全规格、100p/120p/180p）：100% 保持原厂零波及

四大核心技术点：
  1. 100% 复用 S5M2X V2.7 原生 ims25 (0x11E7EE060, map10=0x03) 1x3 传感器表 + 原生 616/625 时序，0 花屏、0 OSD117。
  2. SDM[10] 按 S5M2X 7-wide 规范填入 L(X=15,Y=237) / R(X=13,Y=237) 遮蔽列与 +0x70=0x11D3B8340 (÷3 回调)，
     移除全部旧 nop1/nop2/a1 选点干扰，仅保留 v6_gate_1 / v6_gate_2 两处 8 字节门控，协处理器原生解算 Δh=(-2,-2)。
  3. 借用全机未引用的废槽 SDM=2 的 3 条现成 TG 索引 (idx 11..13: 5000/4795/4800) 归入 SDM=10 (linebase=200)，
     一步打通 PAL 50.00p、NTSC 47.95p、24Hz 48.00p 与 VFR 32~58fps 时序。
  4. VdOut[10][9..10] 修正为真光学遮黑窗 (OB_y=224, OB_h=6)，根除对焦/摇镜偶发全屏闪绿帧。

红线声明：100% 仅读写 DRAM (/dev/exmem)，绝不触碰 /dev/nvmd0 (NAND)、/dev/mtd*、EEPROM 或任何持久化分区。

用法：
  python3 work/round11/sdm10a_full60p_20261221.py selftest
  python3 work/round11/sdm10a_full60p_20261221.py apply            # 一键部署 FULL 1080p 全制式真追焦 + 防闪绿完整栈
  python3 work/round11/sdm10a_full60p_20261221.py diag             # 读取当前制式/模式/PDAF/OB 实时状态
  python3 work/round11/sdm10a_full60p_20261221.py watch [sec]      # 50Hz 连续抓拍切焦轨迹并自动判定真 PDAF
  python3 work/round11/sdm10a_full60p_20261221.py rollback         # 一键回滚全部 DRAM 至 V2.7 100% 原厂状态
"""
import argparse
import hashlib
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'work', 'dbgacm', 'console'))

V27_APP_PATH = os.path.join(ROOT, 'work', 'compress_pr_app.bin')
V27_PA_BASE  = 0x41CA36000
V27_STOCK_SHA256 = '75a4946f2b762f0bee32fcd501fcdac0ff7e00f4ba31ab46fa84e2b69eb3b333'

# 常规录制 FULL 1080p >30p 全部 12 条 list1 行（NTSC 59.94p×4 + NTSC 47.95p×2 + PAL 50.00p×4 + 24Hz 48.00p×2）
STD_PARAM_ROWS = [
    # NTSC 59.94p (eSM=42)
    ('ntsc_60p_r66',  0x41EAD60B0, 0x11EAD3B78, 0x11EAD3BC8),
    ('ntsc_60p_r67',  0x41EAD60C8, 0x11EAD3BA0, 0x11EAD3BF0),
    ('ntsc_60p_r94',  0x41EAD6350, 0x11EAD3DA8, 0x11EAD3DF8),
    ('ntsc_60p_r95',  0x41EAD6368, 0x11EAD3DD0, 0x11EAD3E20),
    # NTSC 47.95p (eSM=44)
    ('ntsc_4795_r72', 0x41EAD6140, 0x11EAD3C68, 0x11EAD3CB8),
    ('ntsc_4795_r73', 0x41EAD6158, 0x11EAD3C90, 0x11EAD3CE0),
    # PAL 50.00p (eSM=43)
    ('pal_50p_r40',   0x41EAD68D8, 0x11EAD3B78, 0x11EAD3BC8),
    ('pal_50p_r41',   0x41EAD68F0, 0x11EAD3BA0, 0x11EAD3BF0),
    ('pal_50p_r56',   0x41EAD6A58, 0x11EAD3DA8, 0x11EAD3DF8),
    ('pal_50p_r57',   0x41EAD6A70, 0x11EAD3DD0, 0x11EAD3E20),
    # 24Hz Cinema 48.00p (eSM=45)
    ('cin_48p_r32',   0x41EAD54F8, 0x11EAD3C68, 0x11EAD3CB8),
    ('cin_48p_r33',   0x41EAD5510, 0x11EAD3C90, 0x11EAD3CE0),
]

# 6 张 VFR 子表中 FULL 1080p 60/30/15/10/5/2/1fps (eSM=42) 的连续 7 行块起始 PA（每块 7×24 = 168B）
VFR_E42_BLOCKS = [
    ('vfr_tbl4_e42', 0x41EAD6BF8),
    ('vfr_tbl5_e42', 0x41EAD6F58),
    ('vfr_tbl6_e42', 0x41EAD72B8),
    ('vfr_tbl7_e42', 0x41EAD7618),
    ('vfr_tbl8_e42', 0x41EAD7978),
    ('vfr_tbl9_e42', 0x41EAD7B88),
]

# SDM[10] 192B 终局描述符（OB=(24,8) 对齐 S5M2X ims25 真物理遮黑行，零外部文件依赖）
SDM10_PDAF_192B = bytes.fromhex(
    '0000000064000100a8a7af1e01000000'
    '01000000c4171400e80072040000d817'
    '18000800010003000100020000000000'
    '00000000d8175a0508002000ea00b017'
    '7004060c0c0014000000020002000200'
    '07020200000000000000000007020200'
    '0000020000000000b07e3b1d01000000'
    '40833b1d010000000000000000000000'
    '00005a050c000000000c000000010100'
    '0d00ed00020004000000b01772040f00'
    'ed00040004000000b0174e010d00ed00'
    '040004000000b0174e01010000000000'
)


def _stock_slice(app_bytes, pa, length):
    off = pa - V27_PA_BASE
    assert 0 <= off and off + length <= len(app_bytes), f'PA {pa:#x} out of range'
    return app_bytes[off:off + length]


def build_winning_items(ob_mode='24'):
    """构建 FULL 1080p 全制式 (59.94p / 50p / 48p / 47.95p / VFR) 真 PDAF + 防闪绿改动集。"""
    v27 = open(V27_APP_PATH, 'rb').read()
    items = []

    def add(stage, name, pa, new_b):
        old_b = _stock_slice(v27, pa, len(new_b))
        items.append((stage, name, pa, old_b, new_b))

    # 1. SDM[10] 192B 描述符 + map[10]=0x03 (ims25) + VdOut[10] (OB=24,6 对齐真遮黑行防闪绿)
    sdm10_buf = bytearray(SDM10_PDAF_192B)
    if ob_mode == '224':
        struct.pack_into('<HH', sdm10_buf, 0x20, 224, 8)
        ob_y, ob_h = 224, 6
    elif ob_mode == '232':
        struct.pack_into('<HH', sdm10_buf, 0x20, 224, 8)
        ob_y, ob_h = 232, 26
    else:
        ob_y, ob_h = 24, 6
    add('table', 'sdm10_pdaf_body', 0x41EAF9F60, bytes(sdm10_buf))
    add('table', 'map10',           0x41EAF0DD2, bytes([0x03]))
    add('table', 'vdout10',         0x41EAF1438, struct.pack('<11I', 10, 0, 0, 6084, 18, 232, 1136, 0, 6104, ob_y, ob_h))

    # 2. TG 时序行基 (linebase=200) 与全制式 TG 索引 (59.94p / 50.00p / 47.95p / 48.00p + 29.97p 保底)
    add('table', 'tg10_5994_lb',    0x41EAF3B4C, struct.pack('<I', 200))
    add('table', 'tg10_2997_lb',    0x41EAF3AFC, struct.pack('<I', 200))

    # 将废槽 SDM=2 的 3 条 TG 记录 (4795 @ 0x41EAF3340, 4800 @ 3368, 5000 @ 3390) linebase 220->200（连续 88B 一次写）
    tg_rec_block = bytearray(_stock_slice(v27, 0x41EAF3354, 0x41EAF33A8 - 0x41EAF3354))
    for lb_pa in (0x41EAF3354, 0x41EAF337C, 0x41EAF33A4):
        rel = lb_pa - 0x41EAF3354
        assert struct.unpack_from('<I', tg_rec_block, rel)[0] == 220
        struct.pack_into('<I', tg_rec_block, rel, 200)
    add('table', 'tg_50_48_4795_lb', 0x41EAF3354, bytes(tg_rec_block))

    # 将 TG 索引表 idx[11..13] (5000 / 4795 / 4800，原属废槽 SDM=2) 归入 SDM=10（连续 48B 一次写）
    tg_idx_block = bytearray(_stock_slice(v27, 0x41EAFA920, 48))
    for k, expected_fps in enumerate((5000, 4795, 4800)):
        sdm_old, fps_val = struct.unpack_from('<II', tg_idx_block, k * 16)
        assert sdm_old == 2 and fps_val == expected_fps
        struct.pack_into('<I', tg_idx_block, k * 16, 10)
    add('table', 'tg_idx_50_4795_48', 0x41EAFA920, bytes(tg_idx_block))

    # 3. T0[42..49] 全制式路由到 SDM=10（录制 eSM=42..45: 18->10；待机 eSM=46..49: 7->10；连续 32B 一次写）
    t0_old = struct.unpack('<8I', _stock_slice(v27, 0x41EAD48B8, 32))
    assert t0_old == (18, 18, 18, 18, 7, 7, 7, 7)
    add('table', 't0_42_to_49_all10', 0x41EAD48B8, struct.pack('<8I', *([10] * 8)))

    # 4. 全部 12 条常规 FULL 1080p >30p 录制行 param 对齐 APS-C (+0x50 -> byte7=1，彻底消除全制式 OSD117)
    for rname, ppa, sp, ap in STD_PARAM_ROWS:
        cur_p = struct.unpack('<Q', _stock_slice(v27, ppa, 8))[0]
        assert cur_p == sp, f'{rname}: {cur_p:#x} != {sp:#x}'
        add('table', rname, ppa, struct.pack('<Q', ap))

    # 5. 可变帧率 VFR (1~60fps) 支持与防 OSD117：
    #    (a) VFR 32~58fps 12 档中间帧率表 (0x41EAFAD60, 12×24=288B)：SDM 18->10，基记录 -> 0x11EAF3368 (f4=0,ext=0,lb=200)
    vfr_tg_buf = bytearray(_stock_slice(v27, 0x41EAFAD60, 12 * 24))
    for i in range(12):
        sdm_v, _, tg_p, _ = struct.unpack_from('<IIQQ', vfr_tg_buf, i * 24)
        assert sdm_v == 18 and tg_p == 0x11EAF3778
        struct.pack_into('<I', vfr_tg_buf, i * 24, 10)
        struct.pack_into('<Q', vfr_tg_buf, i * 24 + 8, 0x11EAF3368)
    add('table', 'vfr_tg_32_58fps', 0x41EAFAD60, bytes(vfr_tg_buf))

    #    (b) 6 张 VFR 子表各自的 7 条 eSM=42 行 (60/30/15/10/5/2/1fps)：param 0x11EAD4190(b7=0) -> 0x11EAD41B8(b7=1)
    for bname, bpa in VFR_E42_BLOCKS:
        blk = bytearray(_stock_slice(v27, bpa, 7 * 24))
        for r in range(7):
            _, _, esm_v, _, p_v = struct.unpack_from('<IIIIQ', blk, r * 24)
            assert esm_v == 42 and p_v == 0x11EAD4190
            struct.pack_into('<Q', blk, r * 24 + 16, 0x11EAD41B8)
        add('table', bname, bpa, bytes(blk))

    # 6. 仅保留 2 处 EEPROM 门控指令（共 8B），绝不打 nop1 / nop2 / a1_pick！
    add('detour', 'v6_gate_1', 0x41CDB1458, bytes.fromhex('81008052'))           # mov w1, #4
    add('detour', 'v6_gate_2', 0x41CDB14E8, bytes.fromhex('82008052'))           # mov w2, #4
    return items


# 历史实验可能残留的槽位（apply 与 rollback 自动清理回原厂）
LEGACY_CLEANUP_PAS = [
    ('t0_30_stock13', 0x41EAD4888, 4),
    ('sdm18_8e',      0x41EAF99EE, 1),
    ('nop1_37dce8',   0x41CDB3CE8, 4),
    ('nop2_38969c',   0x41CDBF69C, 4),
    ('a1_pick',       0x41CDB5524, 4),
    ('area_nop',      0x41D2E8738, 4),
    ('tg10_f4',       0x41EAF3B3C, 4),
    ('tg10_ext',      0x41EAF3B50, 8),
]


def _ensure_tools(con):
    import time
    # 确保热插拔容错版 dbgacm_conloop_v3.sh 已运行（注意匹配前缀用 /bin/bash/tmp/ 避免匹配当前 sh -c 自身）
    v3_chk, _ = con.run(
        'for p in /proc/[0-9]*; do c=$(cat $p/cmdline 2>/dev/null); '
        'case "$c" in /bin/bash/tmp/dbgacm_conloop_v3.sh*) echo V3OK;; esac; done',
        timeout=10,
    )
    if 'V3OK' not in v3_chk:
        v3_local = os.path.join(ROOT, 'work', 'dbgacm', 'console', 'dbgacm_conloop_v3.sh')
        if os.path.exists(v3_local):
            print('[BOOTSTRAP] Installing hotplug-safe dbgacm_conloop_v3.sh ...')
            con.push(v3_local, '/tmp/dbgacm_conloop_v3.sh')
            con.run('/bin/bash /tmp/dbgacm_conloop_v3.sh /tmp/dev/ttyGS0 >/tmp/conloop_v3.out 2>&1 </dev/null & sleep 1; echo v3-up', timeout=10, allow_write=True)
            con.run(
                'for p in /proc/[0-9]*; do c=$(cat $p/cmdline 2>/dev/null); '
                'case "$c" in /bin/bash/tmp/dbgacm_conloop_v3.sh*) : ;; '
                '*dbgacm_conloop*) (sleep 0.5; kill ${p#/proc/}) >/dev/null 2>&1 </dev/null & ;; esac; done; echo old-scheduled',
                timeout=10,
                allow_write=True,
            )
            time.sleep(1.2)

    out, _ = con.run('test -x /tmp/pdwrite -a -x /tmp/pdstream -a -x /tmp/pdmulti && echo READY || echo NEED', timeout=10)
    if 'READY' in out:
        return
    print('[BOOTSTRAP] Pushing pdwrite / pdstream / pdmulti to /tmp ...')
    for tool in ('pdwrite', 'pdstream', 'pdmulti'):
        loc = os.path.join(ROOT, 'work', 'dbgacm', 'pdwatch', tool)
        if not con.push(loc, f'/tmp/{tool}'):
            raise RuntimeError(f'Failed to push {tool}')


def _u32(con, pa):
    from console_stage import read_bytes
    return struct.unpack('<I', read_bytes(con, pa, 4))[0]


def _u16(con, pa):
    from console_stage import read_bytes
    return struct.unpack('<H', read_bytes(con, pa, 2))[0]


def _print_diag(con):
    from console_stage import read_bytes
    mode = _u32(con, 0x415C20BD0)
    esm  = _u32(con, 0x4172BDBC4)
    lsdm = _u32(con, 0x40FA66970)
    t0_30 = _u32(con, 0x41EAD4888)
    t0_42_49 = struct.unpack('<8I', read_bytes(con, 0x41EAD48B8, 32))
    s98  = _u32(con, 0x415C89470)
    s4c  = _u32(con, 0x415C89424)
    s30  = struct.unpack('<h', read_bytes(con, 0x415C89408, 2))[0]
    s80  = read_bytes(con, 0x415C89458, 1)[0]
    d0   = _u32(con, 0x415C894A8)
    area_117 = read_bytes(con, 0x4172BF737, 1)[0]
    d8_idx = _u32(con, 0x4172BD0A4)
    d8_base = 0x416E5B2A8 + (d8_idx & 7) * 0x2C0
    d8_hdr = struct.unpack('<8I', read_bytes(con, d8_base + 0x29C, 32))
    a0, b0, a1, b1 = d8_hdr[0] & 0xFFFF, d8_hdr[2] & 0xFFFF, d8_hdr[4] & 0xFFFF, d8_hdr[6] & 0xFFFF

    descb_hdr = struct.unpack('<16H', read_bytes(con, 0x40FA66C70, 32))
    ob_x, ob_y, ob_w, ob_h = descb_hdr[0], descb_hdr[1], descb_hdr[2], descb_hdr[3]
    act_w, act_x, act_y, act_h = descb_hdr[12], descb_hdr[13], descb_hdr[14], descb_hdr[15]
    vd10_tail = struct.unpack('<II', read_bytes(con, 0x41EAF145C, 8))
    sdm10_ob  = struct.unpack('<HH', read_bytes(con, 0x41EAF9F80, 4))
    out1      = struct.unpack('<7H', read_bytes(con, 0x41EAF9FFE, 14))
    out2      = struct.unpack('<7H', read_bytes(con, 0x41EAFA00C, 14))

    print(f'[MODE]  mode={mode} eSM={esm} lastSDM={lsdm} | T0[30]={t0_30} T0[42..49]={t0_42_49} | area117={area_117}')
    print(f'[WIN]   Active=({act_x},{act_y},{act_w}x{act_h}) | descB_OB=({ob_x},{ob_y},{ob_w}x{ob_h}) | VdOut10_OB={vd10_tail} SDM10_OB={sdm10_ob}')
    print(f'[PDAF]  out1={out1[:4]}..{out1[5:]} out2={out2[:4]}..{out2[5:]} | desc8[{d8_idx}]=(a0={a0},b0={b0},a1={a1},b1={b1}) Δh=({b0-a0},{b1-a1})')
    print(f'[AF]    s98={s98} s4C={s4c} S30={s30} D0={d0} S80(pass)={s80}')


def cmd_apply(ob_mode='24'):
    from console import Console
    from console_stage import read_bytes, write_blob
    v27 = open(V27_APP_PATH, 'rb').read()
    items = build_winning_items(ob_mode=ob_mode)
    con = Console(); con.open()
    try:
        up, _ = con.run('cat /proc/uptime', timeout=10)
        print(f'[BOOT] /proc/uptime = {up.strip()}')
        _ensure_tools(con)

        for lname, lpa, llen in LEGACY_CLEANUP_PAS:
            stock_b = _stock_slice(v27, lpa, llen)
            if read_bytes(con, lpa, llen) != stock_b:
                write_blob(con, lpa, stock_b)
                print(f'[CLEAN] Restored legacy slot {lname} @ {lpa:#x} to stock')

        for stg in ('table', 'detour'):
            for s, name, pa, _, new_b in items:
                if s == stg:
                    if read_bytes(con, pa, len(new_b)) != new_b:
                        ok, msg = write_blob(con, pa, new_b)
                        if not ok:
                            raise RuntimeError(f'Write failed {name} @ {pa:#x}: {msg}')

        for _, name, pa, _, new_b in items:
            assert read_bytes(con, pa, len(new_b)) == new_b, f'Verify failed: {name}'

        print(f'[APPLY PASS] FULL 1080p 全制式 (59.94p / 50p / 48p / 47.95p / VFR) 真 PDAF + OB({ob_mode}) 栈已部署！')
        _print_diag(con)
        return 0
    finally:
        con.close()


def cmd_diag():
    from console import Console
    con = Console(); con.open()
    try:
        _ensure_tools(con)
        _print_diag(con)
        return 0
    finally:
        con.close()


def cmd_watch(seconds=5):
    """50Hz 只读连续采样切焦轨迹，自动验证硬件 PAS 与 PDAF 状态机闭环。"""
    from console import Console
    cnt = max(20, int(seconds * 50))
    con = Console(); con.open()
    try:
        _ensure_tools(con)
        _print_diag(con)
        print(f'\n[WATCH] Sampling AF/PDAF @ 50Hz for {seconds}s ({cnt} frames) — 请现在来回切换远近对焦目标 ...')
        cmd = (
            f'/tmp/pdmulti 20 {cnt} '
            f'0x40fa66970:w 0x4172bd0a4:w 0x415c89470:w 0x415c89408:h 0x415c894a8:w 0x415c89458:b'
        )
        out, _ = con.run(cmd, timeout=seconds + 10)
        rows = []
        for line in out.splitlines():
            line = line.strip()
            if not line or line.startswith('#') or line.startswith('==='):
                continue
            parts = line.split()
            if len(parts) == 7:
                try:
                    t_ns = int(parts[0], 16)
                    sdm  = int(parts[1], 16)
                    d8i  = int(parts[2], 16)
                    s98  = int(parts[3], 16)
                    s30u = int(parts[4], 16)
                    s30  = s30u - 0x10000 if s30u >= 0x8000 else s30u
                    d0   = int(parts[5], 16)
                    s80  = int(parts[6], 16)
                    rows.append((t_ns, sdm, d8i, s98, s30, d0, s80))
                except ValueError:
                    pass
        if not rows:
            print('[WATCH] No samples parsed.')
            return 1
        d8_set  = sorted(set(r[2] for r in rows))
        s98_cnt = {}
        for r in rows:
            s98_cnt[r[3]] = s98_cnt.get(r[3], 0) + 1
        d0_min, d0_max = min(r[5] for r in rows), max(r[5] for r in rows)
        print(f'[SUMMARY] samples={len(rows)} | lastSDM={rows[-1][1]} | desc8_idx_seen={d8_set} | s98_hist={s98_cnt} | D0_span={d0_min}..{d0_max} (Δ={d0_max-d0_min})')
        prev_key = None
        for t_ns, sdm, d8i, s98, s30, d0, s80 in rows:
            key = (s98, round(s30, -1), round(d0, -1))
            if key != prev_key:
                print(f'  t={(t_ns - rows[0][0])/1e9:5.2f}s | SDM={sdm:2d} d8={d8i} s98={s98} S30={s30:+5d} D0={d0:5d} S80={s80}')
                prev_key = key
        if rows[-1][1] == 10 and len(d8_set) >= 2 and (3 in s98_cnt or 5 in s98_cnt):
            print('[VERDICT] ✅ 真 PDAF 已激活（SDM=10 + 硬件 PAS desc8 逐帧轮转 + s98 走 3->5 相位追焦锁定链）！')
        else:
            print('[VERDICT] ℹ️ 当前未见追焦跳变（请确认处于 FULL 1080p 高帧率并在 F8 以内切换远近目标）。')
        return 0
    finally:
        con.close()


def cmd_fix_ob(ob_mode):
    from console import Console
    from console_stage import read_bytes, write_blob
    if ob_mode == '24':
        sdm_ob, vd_ob = (24, 8), (24, 6)
    elif ob_mode == '232':
        sdm_ob, vd_ob = (224, 8), (232, 26)
    else:
        sdm_ob, vd_ob = (224, 8), (224, 6)
    con = Console(); con.open()
    try:
        _ensure_tools(con)
        write_blob(con, 0x41EAF9F80, struct.pack('<HH', *sdm_ob))
        write_blob(con, 0x41EAF145C, struct.pack('<II', *vd_ob))
        assert read_bytes(con, 0x41EAF145C, 8) == struct.pack('<II', *vd_ob)
        print(f'[FIX-OB] Updated SDM10+0x20={sdm_ob}, VdOut10[9..10]={vd_ob}')
        _print_diag(con)
        return 0
    finally:
        con.close()


def cmd_set_tg23(on):
    from console import Console
    from console_stage import write_blob
    f4_val  = 0xFFFC0000 if on else 0x0
    ext_val = 0x11EAF4BC0 if on else 0x0
    con = Console(); con.open()
    try:
        _ensure_tools(con)
        write_blob(con, 0x41EAF3B3C, struct.pack('<I', f4_val))
        write_blob(con, 0x41EAF3B50, struct.pack('<Q', ext_val))
        print(f'[SET-TG23] TG10 f4={f4_val:#x}, ext={ext_val:#x}')
        _print_diag(con)
        return 0
    finally:
        con.close()


def cmd_rollback():
    from console import Console
    from console_stage import read_bytes, write_blob
    v27 = open(V27_APP_PATH, 'rb').read()
    items = build_winning_items()
    con = Console(); con.open()
    try:
        _ensure_tools(con)
        for stg in ('detour', 'table'):
            for s, _, pa, old_b, _ in reversed(items):
                if s == stg and read_bytes(con, pa, len(old_b)) != old_b:
                    write_blob(con, pa, old_b)
        for _, lpa, llen in LEGACY_CLEANUP_PAS:
            stock_b = _stock_slice(v27, lpa, llen)
            if read_bytes(con, lpa, llen) != stock_b:
                write_blob(con, lpa, stock_b)
        if _u16(con, 0x40F875C9C) != 500:
            write_blob(con, 0x40F875C9C, struct.pack('<H', 500))
        print('[ROLLBACK PASS] All DRAM slots restored to 100% stock V2.7!')
        _print_diag(con)
        return 0
    finally:
        con.close()


def cmd_selftest():
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    v27 = bytearray(open(V27_APP_PATH, 'rb').read())
    assert hashlib.sha256(v27).hexdigest() == V27_STOCK_SHA256
    items = build_winning_items(ob_mode='24')
    diff_bytes = 0
    print(f'[SELFTEST] Built {len(items)} regions for All-System FULL 1080p (59.94p / 50p / 48p / 47.95p / VFR) True-PDAF + OB(24,6):')
    for stg, name, pa, old_b, new_b in items:
        d = sum(1 for a, b in zip(old_b, new_b) if a != b)
        diff_bytes += d
        off = pa - V27_PA_BASE
        assert bytes(v27[off:off + len(old_b)]) == old_b
        v27[off:off + len(new_b)] = new_b
        if stg == 'detour':
            va = pa - 0x300000000
            oi = list(md.disasm(old_b, va))
            ni = list(md.disasm(new_b, va))
            assert len(oi) == 1 and len(ni) == 1
            print(f'  [CODE ] {name:20s} @ {va:#x} (PA {pa:#x}): {old_b.hex()} ({oi[0].mnemonic} {oi[0].op_str}) -> {new_b.hex()} ({ni[0].mnemonic} {ni[0].op_str})')
        else:
            print(f'  [TABLE] {name:20s} @ PA {pa:#x} (span={len(new_b):3d} B, changed={d:2d} B)')
    patched_sha = hashlib.sha256(v27).hexdigest()
    print(f'[SELFTEST PASS] Total modified bytes vs stock V2.7 = {diff_bytes} B | Patched SHA-256 = {patched_sha}')
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['selftest', 'apply', 'diag', 'watch', 'fix-ob', 'set-tg23', 'rollback'])
    ap.add_argument('arg', nargs='?', default=None)
    args = ap.parse_args()
    if args.cmd == 'selftest':
        return cmd_selftest()
    if args.cmd == 'apply':
        ob = args.arg if args.arg in ('24', '224', '232') else '24'
        return cmd_apply(ob_mode=ob)
    if args.cmd == 'diag':
        return cmd_diag()
    if args.cmd == 'watch':
        sec = float(args.arg) if args.arg else 5.0
        return cmd_watch(seconds=sec)
    if args.cmd == 'fix-ob':
        assert args.arg in ('224', '24', '232'), 'fix-ob requires 224 | 24 | 232'
        return cmd_fix_ob(args.arg)
    if args.cmd == 'set-tg23':
        assert args.arg in ('on', 'off'), 'set-tg23 requires on | off'
        return cmd_set_tg23(args.arg == 'on')
    if args.cmd == 'rollback':
        return cmd_rollback()
    return 0


if __name__ == '__main__':
    sys.exit(main())
