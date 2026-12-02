# -*- coding: utf-8 -*-
"""单测共用的小工具（文件名故意不以 test / e2e 开头：跑全部单测时不会把它当成一个测试）：

只读 core 的单测（把 core 当顶层包导入，不经过 main.py）照 main.py 导入时的样子，把 fishkit 1.3.0 的位置表挂到
core/selfcheck.WHERE 上（统一做法十一.1：「去哪改」一律由 fishkit 的 where_text 出）。载 fishkit 时不让它 import astrbot
（先把 astrbot 占成 None、载完拿掉：装了 AstrBot 的环境里一 import 就会在当前目录建 data/ —— 统一做法五.1）。"""

import importlib.util
import json
import sys
from pathlib import Path

PLUGIN = "astrbot_plugin_fatfish_alive"
NAME = "鱼力max · 活人感"


def load_fishkit(root):
    root = Path(root)
    block = [k for k in ("astrbot", "astrbot.api") if k not in sys.modules]
    for k in block:
        sys.modules[k] = None
    try:
        spec = importlib.util.spec_from_file_location("fishkit_where_hook", root / "fishkit.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        for k in block:
            sys.modules.pop(k, None)
    return mod


def hook(sc, root):
    """sc = 当顶层包导入的 core.selfcheck；root = 插件目录 → 挂上 WHERE，返回载好的 fishkit"""
    fk = load_fishkit(root)
    schema = json.loads((Path(root) / "_conf_schema.json").read_text(encoding="utf-8"))
    sc.WHERE = lambda ref, s=None, astrbot="": fk.where_text(ref, schema=s or schema, plugin=PLUGIN, name=NAME, astrbot=astrbot)
    return fk
