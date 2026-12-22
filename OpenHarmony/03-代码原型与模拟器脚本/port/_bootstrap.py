"""_bootstrap.py — 把 ``../prototype``（busd 原型）加入 ``sys.path``。

port 层**复用** prototype 的 ``bus_core``/``bus_frame``，但一个字节都不改它们
（见 README「复用边界」）。因为 prototype 不是包（没有 ``__init__.py``），只能靠
``sys.path``。本模块被 port 下每个 .py 首行 import，保证：

* ``python demo_loop.py`` / ``python run_tests.py``（在 port 目录内跑）可工作；
* 从其它工作目录 ``python <workdir>\\openharmony\\port\\demo_loop.py`` 也能工作。

幂等：重复 import 不会重复插路径。
"""

from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROTOTYPE = os.path.abspath(os.path.join(HERE, os.pardir, "prototype"))


def ensure_paths() -> tuple:
    added = []
    for path in (HERE, PROTOTYPE):
        if path not in sys.path:
            sys.path.insert(0, path)
            added.append(path)
    return tuple(added)


ADDED = ensure_paths()
PROTOTYPE_AVAILABLE = os.path.isfile(os.path.join(PROTOTYPE, "bus_core.py"))

__all__ = ["HERE", "PROTOTYPE", "ADDED", "PROTOTYPE_AVAILABLE", "ensure_paths"]
