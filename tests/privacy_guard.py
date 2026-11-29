# -*- coding: utf-8 -*-
"""e2e 共用的小工具：隐私守护（统一做法一.2、五.2「最后两条固定」）+ 按测试用的号算出面板 / 日志里的编号。

文件名故意不以 e2e / test 开头：「跑全部 tests/e2e*.py」「跑全部 tests/test_*.py」时不会把它当成一个测试。
e2e 脚本从插件目录跑（python tests/e2e_xxx.py），tests/ 在 sys.path 第一位，直接 import privacy_guard。

- masker(root, plugin_src)：读这次临时 AstrBot 里本插件数据目录里的盐（v0.6.1 起盐只存在这里），按 fishkit.Masker 的同一个算法算编号：
  m.gid(7001) → 「群#xxxx」、m.uid(30001) → 「人#xxxx」：断言里比编号，不读原号。
  不 import fishkit：它一加载就 import astrbot.api，在当前目录（e2e 从插件目录跑）建 data/。算法要是跟 fishkit 对不上，
  e2e 里比编号的那几条马上就会没过（不会悄悄放过）。
- plugin_log(text, pname)：AstrBot 日志里本插件 logger 打的那几条（连同下面的续行，比如堆栈）。
  AstrBot 自己的 [Core] 日志会原样打「老王/30001: …」，那不归插件管，不扫。
- leaks(sources, nums, words)：每个来源（名字 → 文字）里搜测试用过的号码（前后不挨着数字、前面不是小数点）和名字 → 命中的列表。
- tree(root, pname) / strays(root, pname, before, allowed)：（v0.6.1 插件市场规则：插件只写自己的 data/plugin_data/<插件名>/）
  开跑前记一份 data/plugin_data 下本插件目录以外的东西，跑完再比：多出来的（不在一起装的别的插件自己的目录里）就是本插件建到外面去的。
"""

import hashlib
import hmac
import json
import re
from pathlib import Path

_HEAD = re.compile(r"^\[\d{2}:\d{2}:\d{2}(?:\.\d+)?\] \[([^\]]+)\]")
_AZ = "abcdefghijklmnopqrstuvwxyz"
_B32 = _AZ + "".join(map(str, range(2, 8)))  # 跟 fishkit 一样这么写：源码里不出现长数字


class Codes:
    """跟 fishkit.Masker.gid / uid 同一个算法：HMAC-SHA256(盐, 「种类:号码」) 的前 80 bit，按 base32 小写写成 4 个字"""

    def __init__(self, salt):
        self.salt = salt.encode("utf-8") if isinstance(salt, str) else salt

    def code(self, kind, value, n=4):
        mac = hmac.new(self.salt, f"{kind}:{str(value).strip()}".encode("utf-8"), hashlib.sha256).digest()
        bits, out = int.from_bytes(mac[:10], "big"), []
        for _ in range(n):
            bits, r = divmod(bits, len(_B32))
            out.append(_B32[r])
        return "".join(out)

    def gid(self, group_id):
        return "群#" + self.code("g", group_id)

    def uid(self, user_id):
        return "人#" + self.code("u", user_id)


def _salt_name(plugin_src):
    """fishkit.Masker.from_dir 的盐文件名（参数默认值；从源码里读，不 import）"""
    try:
        src = (Path(plugin_src) / "fishkit.py").read_text(encoding="utf-8")
        m = re.search(r"def from_dir\(.*?filename=\"([^\"]+)\"", src, re.S)
        if m:
            return m.group(1)
    except OSError:
        pass
    return "fishkit_mask_salt.txt"


def masker(root, plugin_src, pname=None):
    """临时 AstrBot 里插件用的那份盐 → Codes（v0.6.1 起只在插件自己的数据目录里找：plugin_data/<插件名>/）"""
    fn = _salt_name(plugin_src)
    p = Path(root) / "data" / "plugin_data" / (pname or Path(plugin_src).name) / fn
    if p.is_file():
        s = p.read_text(encoding="utf-8").strip()
        if len(s) >= 16:
            return Codes(s)
    raise RuntimeError(f"找不到盐文件 {fn}（插件还没加载？）")


def tree(root, pname):
    """data/plugin_data 下本插件目录以外的所有文件和目录（相对路径，/ 分隔）"""
    pd = Path(root) / "data" / "plugin_data"
    out = set()
    try:
        for x in pd.rglob("*"):
            rel = x.relative_to(pd).as_posix()
            if rel.split("/", 1)[0] != pname:
                out.add(rel)
    except OSError:
        pass
    return out


def strays(root, pname, before=(), allowed=()):
    """跑完以后 data/plugin_data 下多出来的、本插件目录以外的东西 → 排好序的列表（空 = 干净）。
    before：开跑前 tree() 记的（测试自己摆的旧存档）；allowed：一起装的别的插件的目录名（它们自己建的不算）"""
    ok = set(allowed or ())
    return sorted(x for x in tree(root, pname) - set(before or ()) if x.split("/", 1)[0] not in ok)


def plugin_log(text, pname):
    """日志里本插件 logger 打的记录（[时:分:秒] [插件名] 开头的那条 + 下面不带时间头的续行）"""
    out, keep = [], False
    for line in str(text or "").splitlines():
        m = _HEAD.match(line)
        if m:
            keep = m.group(1) == pname
        if keep:
            out.append(line)
    return "\n".join(out)


def _num_re(n):
    return re.compile(rf"(?<![0-9.]){re.escape(str(n))}(?![0-9])")


def find(text, nums=(), words=()):
    """一段文字里命中的测试号码 / 名字 → [(命中的东西, 前后 40 字)]"""
    text = str(text or "")
    hits = []
    for n in nums:
        for m in _num_re(n).finditer(text):
            hits.append((str(n), text[max(0, m.start() - 40): m.end() + 40]))
    for w in words:
        i = text.find(w) if w else -1
        while i >= 0:
            hits.append((w, text[max(0, i - 40): i + len(w) + 40]))
            i = text.find(w, i + 1)
    return hits


def as_text(x):
    """接口返回（dict / list / str）→ 一段文字（JSON 不转义中文，名字才搜得到）"""
    if isinstance(x, str):
        return x
    try:
        return json.dumps(x, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        return str(x)


def decoded(text):
    """接口返回的原文 → 能搜的文字：JSON 先解开再按 ensure_ascii=False 写回（AstrBot 回的 JSON 里中文可能是 \\uXXXX），不是 JSON 原样"""
    try:
        return as_text(json.loads(text))
    except Exception:  # noqa: BLE001
        return str(text or "")


async def panel_texts(session, api, hdr, paths=("state", "doctor", "spend", "export")):
    """面板几个接口（都不带 full=1）→ {「面板 state」: 文字, …}；api = …/api/v1/plugins/extensions/<插件名>"""
    out = {}
    for path in paths:
        try:
            async with session.get(f"{api}/{path}", headers=hdr) as r:
                out[f"面板 {path}（{r.status}）"] = decoded(await r.text())
        except Exception as e:  # noqa: BLE001
            out[f"面板 {path}（出错）"] = repr(e)
    return out


def leaks(sources, nums=(), words=()):
    """sources：{来源名: 文字或 JSON}；返回 ["来源：命中「x」…前后文…", …]（空 = 干净）"""
    out = []
    for name, x in (sources or {}).items():
        for what, ctx in find(as_text(x), nums, words):
            out.append(f"{name}：「{what}」…{ctx}…")
    return out
