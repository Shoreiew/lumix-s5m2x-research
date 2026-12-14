#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sess71.py -- v7.1 真机会话包装（按 fd 重开，规避服务 handler 事务预算）

依据：
  · 240 §⑤：0x48 每会话 190–200 次事务封顶；失步/到限按 **fd 重开**（不是断电）即可续；
  · 385 §⑥：一次会话约 450 请求后 handler wedge；0x48 与 0x9C 共享额度；
  · 298：0x9C 半字写要分块 + 节流 + 断点续写。
本类每 `limit` 次事务 close/reopen 一次 USB 设备（服务模式不变、相机内存不变），
让 read/stage 的大块 0x48/0x9C 序列不必依赖单会话额度。

注意：0x5C 的地址字段是 32 位（240 §①/②），**读不了 0x4_ 开头的 DRAM**；
DRAM（cave/洞/PD_CTX）只能走 0x48。0x5C 仅用于 <4 GiB 的 SRAM 邮箱回读。
"""
import time


class CamBox:
    def __init__(self, limit=150, pace=0.01, cap48=10 ** 7):
        self.limit = int(limit)
        self.pace = pace
        self.cap48 = cap48
        self.n = 0
        self.reopens = 0
        self.cam = self._open()

    def _open(self):
        import el3warm
        last = None
        for _ in range(4):
            try:
                c = el3warm.Cam(cap48=self.cap48)
                c.pace = self.pace
                return c
            except Exception as e:        # noqa: BLE001
                last = e
                time.sleep(0.4)
        raise SystemExit("USB 重开失败（相机是否还在服务模式 04DA:2370？）：%r" % (last,))

    def _tick(self):
        self.n += 1
        if self.n > self.limit:
            self.reopen()

    def reopen(self):
        try:
            self.cam.close()
        except Exception:            # noqa: BLE001
            pass
        time.sleep(0.05)
        self.cam = self._open()
        self.n = 0
        self.reopens += 1

    def read48(self, addr):
        self._tick()
        return self.cam.read48(addr)

    def write16(self, addr, v):
        self._tick()
        return self.cam.write16(addr, v)

    def read_bytes(self, addr, n):
        """0x5C 页读：只允许 <4 GiB（SRAM/MMIO）；DRAM 会返回错误/坏数据。"""
        self._tick()
        pages = max(1, ((addr & 0x3FF) + n + 0x3FF) // 0x400)
        self.n += pages - 1
        return self.cam.read_bytes(addr, n)

    def read32(self, addr):
        self._tick()
        return self.cam.read32(addr)

    def read16(self, addr):
        self._tick()
        return self.cam.read16(addr)

    def write32(self, addr, v):
        self._tick()
        return self.cam.write32(addr, v)

    def write64(self, addr, v):
        self._tick()
        return self.cam.write64(addr, v)

    def write_bytes(self, addr, data):
        if addr & 1:
            raise ValueError("write_bytes needs a halfword address")
        if len(data) & 1:
            data = data + b"\x00"
        for i in range(0, len(data), 2):
            self.write16(addr + i, data[i] | (data[i + 1] << 8))

    def close(self):
        try:
            self.cam.close()
        except Exception:            # noqa: BLE001
            pass
