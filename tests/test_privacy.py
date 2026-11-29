#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""隐私打码（alive-03）的单元测试：python tests/test_privacy.py [插件目录 默认上一层]

要装 AstrBot（modules/ 一导入就要 astrbot.api；run_py.sh 已给单测设临时 ASTRBOT_ROOT，不会在插件目录里建 data/）。
modules/ 里有相对 import：把插件目录的上一层放进 sys.path、按包名导入。
  1 打码那一层（modules/privacy.py 包 fishkit.Masker）：显示码格式、同号同码、不同平台不同码、key() 12 个字母、
    编码里没有原号码的任何 5 位连续数字；名字首字、原话预览、UMO、报错原文去密钥；日志那一份的排障开关
  2 真插件（main.FatfishAlive + 假 AstrBot）跑一遍：攒一攒 / 群聊节奏 / 省 token / 兜底 / 发消息 / 免打扰都走真代码，
    各模块 snapshot 和日志里没有 5 位以上的连续数字、没有测试用名字的全名、没有带号码的 UMO；full=1 才在同一条里多出 raw_id / raw_name
  3 inner/日期.jsonl：g / uid 是编码、who 只有首字、text ≤ 60 字且长数字换成 #
  4 面板 action：认 ref 也认老的 gk；reveal 只认发出去过的 ref、一次最多 50 个；日志兜底装上 / 摘掉
  5 源码扫描：main.py 和 modules/*.py 的 logger 调用，f-string 里不直接插 gid / uid / UMO / 名字（只能经 mask）
测试里的号码都是编的 5 位数，名字是编的；文件里没有 6 位以上的连续数字。
"""

import ast
import asyncio
import importlib
import json
import logging
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

# astrbot.api 一导入就会在 ASTRBOT_ROOT（没设就是当前目录）下建 data/：没设的话先给一个临时目录，别建进插件目录
os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_privacy_root_"))
d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
PKG = d.name
sys.path.insert(0, str(d.parent))

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


def done():
    ok = sum(1 for c, _ in RES if c)
    bad = [m for c, m in RES if not c]
    print("\n" + "=" * 60)
    print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
    for m in bad:
        print("    -", m)
    print("=" * 60)
    sys.exit(1 if bad else 0)


fk = importlib.import_module(f"{PKG}.fishkit")
privacy = importlib.import_module(f"{PKG}.modules.privacy")
Privacy = privacy.Privacy
Comp = importlib.import_module("astrbot.api.message_components")

# 编的号码（5 位）和名字
G1, G2 = "70021", "70022"
U1, U2, U3 = "30011", "30012", "30013"
BOT = "20001"
LONG = str(3 * 10**7 + 4321)  # 8 位的「号码」（拼出来的：源码里不出现 6 位以上的数字）
NAMES = ("阿木木", "小橙子", "老王头")
IDS = (G1, G2, U1, U2, U3, LONG)
PID = "napcat"  # 平台实例 id（UMO 里的第一段）
UMO1 = f"{PID}:GroupMessage:{G1}"
GK1 = f"{PID}:{G1}"
TMP = Path(tempfile.mkdtemp(prefix="alive_privacy_"))
RUN5 = re.compile(r"\d{5,}")


def subs5(s):
    """一个号码里所有 5 位连续数字"""
    return {s[i : i + 5] for i in range(len(s) - 4)}


def strings_of(o):
    """JSON 里所有的字符串（键和值）"""
    if isinstance(o, dict):
        for k, v in o.items():
            yield str(k)
            yield from strings_of(v)
    elif isinstance(o, (list, tuple, set)):
        for v in o:
            yield from strings_of(v)
    elif isinstance(o, str):
        yield o


def numbers_of(o):
    if isinstance(o, dict):
        for v in o.values():
            yield from numbers_of(v)
    elif isinstance(o, (list, tuple)):
        for v in o:
            yield from numbers_of(v)
    elif isinstance(o, (int, float)) and not isinstance(o, bool):
        yield o


def leaks(o, extra_names=()):
    """o 里漏出来的：字符串里 5 位以上的连续数字、等于测试号码的数、测试名字的全名、带号码的 UMO"""
    out = []
    for s in strings_of(o):
        out += [f"数字 {x}" for x in RUN5.findall(s)]
        out += [f"名字 {n}" for n in NAMES + tuple(extra_names) if n in s]
        if ":GroupMessage:" in s or ":FriendMessage:" in s:
            out.append(f"UMO {s[:40]}")
    ids = {int(x) for x in IDS}
    out += [f"数 {x}" for x in numbers_of(o) if x in ids]
    return out


def has_raw(o):
    """full=1 时：同一条里有 raw_id / raw_name"""
    keys = set()

    def walk(x):
        if isinstance(x, dict):
            keys.update(x.keys())
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(o)
    return keys


# ═══════════════ 1 打码那一层 ═══════════════
print("[1 打码：编号格式、同号同码、不同平台不同码、key、名字首字、预览、UMO、去密钥]")
pd = TMP / "data" / "plugin_data"
pm = Privacy.from_dir(pd / "astrbot_plugin_fatfish_alive")
pm2 = Privacy.from_dir(pd / "astrbot_plugin_fatfish_other")
# （改测试：v0.6.1 插件市场规则 —— 插件只写自己的 data/plugin_data/<插件名>/：盐不再放 plugin_data/fatfish_common/、9 个插件不再共用）
salt = pd / "astrbot_plugin_fatfish_alive" / privacy.SALT_FILE
check(salt.is_file() and (pd / "astrbot_plugin_fatfish_other" / privacy.SALT_FILE).is_file()
      and pm.salt_from == "own" and pm2.salt_from == "own"
      and sorted(x.name for x in pd.iterdir()) == ["astrbot_plugin_fatfish_alive", "astrbot_plugin_fatfish_other"],
      "（v0.6.1）盐放在各插件自己的数据目录（fishkit 默认的文件名）：plugin_data 下除了这两个目录什么也没建（没有 fatfish_common）",
      (salt, pm.salt_from, sorted(x.name for x in pd.iterdir())))
check(not hasattr(privacy, "SALT_DIR") and "本插件的数据目录" in pm.salt_text() and "编号不一样" in pm.salt_text()
      and "共用" not in pm.salt_text(),
      "（v0.6.1）面板 / 导出里盐的说法：存在本插件的数据目录，同一个群在各插件里编号不一样", pm.salt_text())
pdo = TMP / "old" / "data" / "plugin_data"
(pdo / "fatfish_common").mkdir(parents=True)
(pdo / "fatfish_common" / privacy.SALT_FILE).write_text("f" * 32, encoding="utf-8")
pmo = Privacy.from_dir(pdo / "astrbot_plugin_fatfish_alive")
check(pmo.salt_from == "own" and pmo.m.salt != b"f" * 32 and pmo.gid(G1) != fk.Masker("f" * 32).gid(G1)
      and (pdo / "fatfish_common" / privacy.SALT_FILE).read_text(encoding="utf-8") == "f" * 32
      and sorted(x.name for x in (pdo / "fatfish_common").iterdir()) == [privacy.SALT_FILE]
      and (pdo / "astrbot_plugin_fatfish_alive" / privacy.SALT_FILE).is_file(),
      "（v0.6.1）老版本留下的 plugin_data/fatfish_common/ 那份盐：不读（编号换一套）、不删、不改，新盐建在本插件目录",
      (pmo.salt_from, sorted(x.name for x in (pdo / "fatfish_common").iterdir())))
check(Privacy.from_dir(pd / "astrbot_plugin_fatfish_alive").gid(G1) == pm.gid(G1),
      "同一个目录再读一次：还是那份盐（重启后编号不变）")
check(re.fullmatch(r"群#[a-z2-7]{4}", pm.gid(G1)) and re.fullmatch(r"人#[a-z2-7]{4}", pm.uid(U1)),
      "显示码：群#xxxx / 人#xxxx（4 位 base32 小写）", (pm.gid(G1), pm.uid(U1)))
check(pm.gid(G1) == pm.gid(G1) and pm.uid(U1) == pm.uid(U1) and pm.gid(G1) != pm2.gid(G1) and pm.uid(U1) != pm2.uid(U1),
      "同号同码（同一个插件里）；（v0.6.1）两个插件各用各的盐，编号不一样")
check(pm.gid(G1) != pm.gid(G2) and pm.uid(U1) != pm.uid(U2) and pm.gid(G1) != pm.uid(G1),
      "不同的号不同码；群和人分开编（同一个数不撞）")
check(pm.gid(G1, "aiocqhttp") == pm.gid(G1) == pm.m.gid(G1) and pm.gid(G1, "telegram") != pm.gid(G1)
      and pm.uid(U1, "discord") != pm.uid(U1),
      "不同平台不同码：QQ（aiocqhttp）跟 fishkit 默认一样，别的平台加平台名再编",
      (pm.gid(G1), pm.gid(G1, "telegram")))
k = pm.key("u", U1)
check(re.fullmatch(r"u:[a-z]{12}", k) and not re.search(r"\d", k) and pm.gref(G1).startswith("g:"),
      "key()：「u:」+ 12 个字母，没有数字（存档键 / 面板 ref）", k)
outs = [pm.gid(G1), pm.uid(U1), pm.key("g", G1), pm.key("u", LONG), pm.who("阿木木", U1), pm.umo(UMO1),
        pm.umo(f"{PID}:GroupMessage:{U1}_{G1}"), pm.umo(f"{PID}:FriendMessage:{U1}"), pm.where(f"群 {G1}"),
        pm.where(UMO1), pm.where(GK1), pm.gk(GK1), pm.uid(LONG), pm.gid(LONG, "telegram")]
bad5 = [(o, s) for o in outs for raw in (G1, U1, LONG) for s in subs5(raw) if s in o]
check(not bad5 and not any(RUN5.search(o) for o in outs), "编码里没有原号码的任何 5 位连续数字", bad5[:3] or outs)
check(pm.who("阿木木", U1) == f"阿*（{pm.uid(U1)}）" and pm.who("", U1) == pm.uid(U1) and pm.who("", "") == "某人"
      and pm.who(U1, U1) == pm.uid(U1),
      "人：「阿*（人#xxxx）」；没名字只写编号（不退回 QQ 号）；老存档里名字记成 QQ 号的当没名字",
      [pm.who("阿木木", U1), pm.who("", U1), pm.who(U1, U1)])
check(pm.name("小橙子") == "小*" and pm.name("") == "" and pm.name("木") == "*", "名字只留第一个字（一个字的写「*」）")
check(privacy.SALT_FILE == "fishkit_mask_salt.txt" and pm.where("群聊") == "群聊" and pm.where("群里有人") == "群里有人",
      "盐的文件名跟 fishkit 默认一样；「群聊」这种不是群号的说法不当成群号", (privacy.SALT_FILE, pm.where("群聊")))
check(pm.umo(UMO1) == f"{PID}:{pm.gid(G1)}" and pm.umo(f"{PID}:FriendMessage:{U1}") == f"{PID}:私聊·{pm.uid(U1)}"
      and pm.where(f"群 {G1}") == pm.gid(G1) and pm.where("私聊") == "私聊" and pm.where(GK1) == pm.gid(G1)
      and pm.where(pm.gid(G1)) == pm.gid(G1),
      "UMO / 「群 7001」/ 群 key 都换成编号；已经打过码的不再动", [pm.umo(UMO1), pm.where(f"群 {G1}")])
pv = pm.text(f"我的号是{LONG}哈哈哈哈哈哈哈哈哈哈哈哈哈哈哈", 20)
check(not RUN5.search(pv) and "#" in pv and len(pv) <= 21 and not any(s in pv for s in subs5(LONG)),
      "原话预览：5 位以上的数字先换成 # 再截（不会截出号码碎片）", pv)
cl = pm.clean("小橙子你说火锅放啥 我号" + LONG, ["小橙子"], 60)
check(cl.startswith("小*你说") and not RUN5.search(cl), "日志 / 面板的预览：认得出的群友名字也只留第一个字", cl)
check(pm.names_in("跟小橙子刚说的对上了「火锅」多半在回他；开头叫的是「老王头」", ["小橙子", "老王头12"])
      == "跟小*刚说的对上了「火锅」多半在回他；开头叫的是「老*」",
      "理由里的群友名字只留第一个字（群名片后面的数字去掉也认得）",
      pm.names_in("跟小橙子刚说的对上了「火锅」多半在回他；开头叫的是「老王头」", ["小橙子", "老王头12"]))
err = (f"Error occurred: api_key=sk-abcDEF12345xyzQ Authorization: Bearer abcdefghijklmnop "
       f"key=zzzyyyxxx token: tttsss raw sk-qwertyuiop12 group {G1} user {LONG}")
rd = privacy.redact(err, 200)
check("abcDEF" not in rd and "abcdefghijklmnop" not in rd and "zzzyyyxxx" not in rd and "tttsss" not in rd
      and "qwertyuiop" not in rd and "sk-***" in rd and "Bearer ***" in rd and "api_key=***" in rd
      and not RUN5.search(rd),
      "报错原文：去掉 sk- / Bearer / key= / token=，长数字换成 #", rd)
check(pm.reasons("跟老王头刚说的对上了「火锅」多半在回他；开头叫的是「阿木木」多半在跟他说；他在跟小橙子一来一回")
      == "跟老*刚说的对上了「火锅」多半在回他；开头叫的是「阿*」多半在跟他说；他在跟小*一来一回"
      and pm.reasons("阿木木又说「等等」（下一轮一起回）") == "阿*又说「等等」（下一轮一起回）"
      and pm.reasons("他说「算了」") == "他说「算了」" and pm.reasons("跟别人刚说的对上了「x」") == "跟别人刚说的对上了「x」",
      "理由里放名字的位置（跟 X 刚说的 / 开头叫的是「X」/ X 说「…」）不认得名字也只留第一个字",
      pm.reasons("跟老王头刚说的对上了「火锅」多半在回他；开头叫的是「阿木木」多半在跟他说；他在跟小橙子一来一回"))
check(len(privacy.redact("错" * 300, 80)) == 80, "报错原文截到 80 字")
raw_on = {"v": False}
pr = Privacy(fk.Masker("s" * 16), raw=lambda: raw_on["v"])
check(pr.log.gid(G1) == pr.gid(G1) and G1 not in pr.log.who("阿木木", U1), "排障开关关着：日志那一份也只有编号")
raw_on["v"] = True
check(f"({G1})" in pr.log.gid(G1) and f"({U1})" in pr.log.who("阿木木", U1) and G1 not in pr.gid(G1)
      and pr.grp(G1)["g"] == pr.gid(G1),
      "排障开关开着：只有日志那一份在编号后面带原号，面板那一份照样只有编号", pr.log.gid(G1))
sw = fk.TimedSwitch(lambda: True, minutes=30)
check(sw(now=1000.0) and sw(now=1000.0 + 29 * 60) and not sw(now=1000.0 + 31 * 60),
      "排障显示原号用 TimedSwitch：开着超过 30 分钟就当它关了")
st = pm.stamp(U1)
check(st["u"] == pm.uid(U1) and re.fullmatch(r"u:[a-z]{12}", st["uk"]) and U1 not in json.dumps(st),
      "只用来显示的号码存「显示编号 + key」，不存原号", st)
ps = pm.per_stored({"who": "阿木木", "uid": st["uk"], "u": st["u"]}, full=True)
check(ps["uid"] == pm.uid(U1) and ps["who"] == "阿*" and ps.get("raw_id") == U1 and ps.get("raw_name") == "阿木木",
      "存的是 key 的：面板出口给编号；full=1 时从这次运行见过的号里取回原号", ps)
po = pm.per_stored({"who": U2}, full=False)
check(po["uid"] == pm.uid(U2) and po["who"] == "" and U2 not in json.dumps(po, ensure_ascii=False),
      "老存档没名字时记的是 QQ 号：出口照样打码", po)


# ═══════════════ 2 真插件跑一遍（假 AstrBot）═══════════════
class FakeCtx:
    def __init__(self):
        self.apis = {}

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis[route.rsplit("/", 1)[-1]] = fn

    def get_all_stars(self):
        return []

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return {}

    async def get_current_chat_provider_id(self, umo=None):
        return "fake"

    async def llm_generate(self, **kw):
        return SimpleNamespace(completion_text="否", usage=None, raw_completion=None)


class Ev:
    """够用的假消息事件（群聊 / 私聊）"""

    _mid = 0

    def __init__(self, gid, uid, name, text, at=False, comps=None, kind=None):
        Ev._mid += 1
        self._g, self._u, self._n = gid, uid, name
        self.message_str = text
        self.is_at_or_wake_command = at or not gid
        self.call_llm = False
        self._extras = {} if kind is None else {"fatfish_kind": kind}
        self._comps = comps if comps is not None else [Comp.Plain(text=text)]
        self.message_obj = SimpleNamespace(message_id=f"m{Ev._mid}", raw_message={}, message_str=text,
                                           message=self._comps)
        self.unified_msg_origin = f"{PID}:GroupMessage:{gid}" if gid else f"{PID}:FriendMessage:{uid}"
        self.created_at = time.time()
        self._stopped = False
        self._result = None

    def get_group_id(self):
        return self._g

    def get_sender_id(self):
        return self._u

    def get_sender_name(self):
        return self._n

    def get_self_id(self):
        return BOT

    def get_platform_id(self):
        return PID

    def get_platform_name(self):
        return "aiocqhttp"

    def get_messages(self):
        return self._comps

    def is_admin(self):
        return False

    def is_private_chat(self):
        return not self._g

    def set_extra(self, k, v):
        self._extras[k] = v

    def get_extra(self, k, default=None):
        return self._extras.get(k, default)

    def stop_event(self):
        self._stopped = True

    def is_stopped(self):
        return self._stopped

    def get_result(self):
        return self._result

    def set_result(self, r):
        self._result = r


class Cap(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:  # noqa: BLE001
            pass


CONFIG = {
    "alive": {"preset": "custom", "enabled": True, "quiet_hours": [], "quiet_tz": "Asia/Shanghai"},
    "gather": {"base_sec": 0.3, "quick_sec": 0.2, "short_extra_sec": 0.0, "pic_extra_sec": 0.0, "max_sec": 3.0,
               "tail_vague": False, "typing_wait": False, "hold_phrases": False},
    "rhythm": {"bot_names": ["小鱼"], "ask_model": False, "skip_ai": False, "inner_mode": "shadow",
               "inner_log_days": 14},
    "budget": {},
    "guard": {},
    "send": {},
    "compat": {},
}


async def flow():
    main = importlib.import_module(f"{PKG}.main")
    alog = logging.getLogger("astrbot")
    cap = Cap()
    alog.addHandler(cap)
    old_level = alog.level
    alog.setLevel(logging.DEBUG)
    ctx = FakeCtx()
    p = main.FatfishAlive(ctx, json.loads(json.dumps(CONFIG)))
    pm = p.mask  # 插件自己的那一份（v0.6.1 起盐在 ASTRBOT_ROOT 的 plugin_data/astrbot_plugin_fatfish_alive/）
    try:
        await p.initialize()
        check(p._scrub is not None and p.mask.salt_from == "own" and (p.data_dir / privacy.SALT_FILE).is_file()
              and not (p.data_dir.parent / "fatfish_common").exists(),
              "插件加载：日志兜底装上了，盐读到了（v0.6.1：在本插件的数据目录里，没建 fatfish_common）",
              (p._scrub, p.mask.salt_from, p.data_dir))
        now = time.time()
        rm = p.rhythm
        # 机器人刚在群 1 说过话（接话窗口里、在线聊着）
        rm.umo[GK1] = UMO1
        rm.fu.note_turn(GK1, "今晚吃火锅吗", [U1], now - 8, now - 6)
        rm.rh.heard(GK1, now - 7)
        rm.rh.spoke(GK1, True, now - 6)
        rm.buf[GK1].append({"role": "assistant", "text": "今晚吃火锅吗", "ts": now - 6})
        rm.fu.took(GK1, U2, now - 5)  # 小橙子被连着接了一轮（面板「谁连着接了几轮」）
        msgs = [
            Ev(G1, U2, "小橙子", "火锅蘸料放啥好呢"),
            Ev(G1, U1, "阿木木", "小橙子你说火锅蘸料放啥"),
            Ev(G1, U1, "阿木木", f"我的号码是 {LONG} 记一下"),
            Ev(G1, U3, "", "那我也去"),  # 没名字的群友：不退回 QQ 号
        ]
        for e in msgs:
            p.gather.arrive(e)
            await p.on_message(e)
        e_at = Ev(G1, U1, "阿木木", "小鱼你说呢", at=True)
        p.gather.arrive(e_at)
        await p.on_message(e_at)
        # 一条接话判断（理由里带别的群友的名字）+ 一条老存档里的明文
        rm._decide(GK1, U1, "阿木木", "小橙子你说火锅蘸料放啥", 1.5, "跟小橙子刚说的对上了「火锅」多半在回他", "no", False)
        rm.decisions.append({"t": int(now), "g": G1, "who": U2, "uid": U2, "text": f"老存档 {LONG}", "score": 1.0,
                             "verdict": "no", "took": False, "why": "开头叫的是「老王头」多半在跟他说", "kind": "follow"})
        rm.lines.append({"t": int(now), "g": G1, "kind": "probe", "text": f"大家晚上好 {LONG}"})
        check(all(not re.fullmatch(r"\d+", str(x.get("uid") or "x")) for x in list(rm.decisions)[:-1]),
              "接话判断新记的 uid 存的是 key，不是 QQ 号", [x.get("uid") for x in rm.decisions])
        check(len(rm.it_recent) >= 2 and all("_why" not in r for r in rm.it_recent),
              "接话打分（影子）记下来了；原样的理由没进存档", len(rm.it_recent))
        check(any("小橙子" in str(r.get("why")) for r in rm.it_recent) is False,
              "接话打分记下来的理由里，群友名字已经只留第一个字", [r.get("why") for r in rm.it_recent])
        check(all(h.get("name") != U3 for h in rm.buf[GK1]),
              "没名字的群友：最近的群聊里名字空着（给模型看的写「某人」），不放 QQ 号", list(rm.buf[GK1])[-2:])
        # 攒一攒：私聊里连着发两条 → 并成一次回；另一条在等的时候看「正在等的」
        e1 = Ev("", U3, "老王头", "在吗")
        e2 = Ev("", U3, "老王头", f"问你个事 我号 {LONG}")
        for e in (e1, e2):
            p.gather.arrive(e)
            await p.on_message(e)
        stopped = await p.gather.wait(e2)
        check(not stopped and any(x.get("n") == 2 for x in p.gather.recent), "攒一攒：私聊连着两条并成一次回",
              list(p.gather.recent)[-1:])
        check(all(U3 not in json.dumps(x) for x in p.gather.recent),
              "攒一攒新记的「最近合并」不存 QQ 号（存显示编号 + key）", list(p.gather.recent)[-1:])
        e3 = Ev(G2, U2, "小橙子", "等我一下")
        p.gather.arrive(e3)
        await p.on_message(e3)
        e3.is_at_or_wake_command = True
        t3 = asyncio.ensure_future(p.gather.wait(e3))
        await asyncio.sleep(0.1)
        waiting = p.snapshot()["gather"]["waiting"]
        check(waiting and not leaks(waiting), "攒一攒「正在等的」：在哪 / 谁只有编号", waiting)
        await t3
        # 省 token：花了一大堆 → 掷骰子不回（记被跳过的人）
        bm = p.budget
        bm.b.record(10**8, 0, 10**7, t=now)
        bm.b.rng = SimpleNamespace(random=lambda: 0.999)
        eb = Ev(G1, U1, "阿木木", f"在吗在吗 {LONG}", kind="chat")
        check(bm.gate(eb) and eb.is_stopped(), "省 token：掷骰子没过 → 这次不回")
        bm.ask("extra", conv=UMO1, where=f"群 {G1}")
        bm.cmd_full("1", "", p._by(Ev(G1, U1, "阿木木", "/省token 火力全开 1")))
        check("阿木木" not in str(bm.b.full) and U1 not in str(bm.b.full), "火力全开记下的「谁开的」打过码", bm.b.full)
        bm.b.reset = {"ts": now, "base": [0.0] * 7, "by": "小橙子"}  # 老存档：明文名字
        # 兜底：框架报错（带密钥和号码）不发
        eg = Ev(G1, U1, "阿木木", "在吗", at=True)
        eg.set_result(SimpleNamespace(chain=[Comp.Plain(
            text=f"Error occurred during AI execution. api_key=sk-abcdefgh12345 user {LONG} group {G1}")]))
        blocked = await p.guard.on_decorate(eg)
        check(blocked and eg.is_stopped(), "兜底：框架报错拦下了")
        check(all("sk-abcdefgh" not in x.get("text", "") and not RUN5.search(x.get("text", "")) for x in p.guard.recent),
              "兜底记下的报错原文：去掉了密钥、长数字换成 #", list(p.guard.recent)[-1:])
        # 发消息：叫停（他说「算了」）、刹车（又说了一句）
        es = Ev(G1, U1, "阿木木", "那算了")
        stx = {"i": 1, "sent": ["第一段"], "dropped": [], "braked": None, "halted": None, "group": True,
               "rnd": {"key": UMO1, "uid": U1, "name": "阿木木"}}
        p.send._halt(es, stx, ("word", f"阿木木说「算了 我号 {LONG}」"), f"后面那段 小橙子 {LONG}")
        st2 = dict(stx, braked=None, halted=None, dropped=[], rnd={"key": UMO1, "uid": U2, "name": "小橙子"})
        p.send._braked(es, st2, f"小橙子又说「等等 {LONG}」", "第二段")
        es2 = Ev(G1, U1, "阿木木", "那算了")
        es2.set_extra("alive_send", stx)
        p.send.after_sent(es2)
        check(p.send.recent and all(U1 not in json.dumps(x) for x in p.send.recent),
              "发消息新记的刹车 / 叫停：不存 QQ 号", list(p.send.recent)[-1:])
        # 免打扰：全天免打扰，群里没人找它的（别的插件标了 chat）不说
        p.config["alive"]["quiet_hours"] = ["00:00-24:00"]
        eq = Ev(G1, U2, "小橙子", f"大家好 {LONG}", kind="chat")
        check(p._quiet_stop(eq) and eq.is_stopped(), "免打扰：拦下了（日志一条）")
        p.config["alive"]["quiet_hours"] = []
        rm._it_at_after(GK1, U1, time.time())

        # ── 各模块 snapshot：默认只给编号 ──
        snap = p.snapshot()
        lk = leaks(snap)
        check(not lk, "整份面板状态（json.dumps 以后）：没有 5 位以上的连续数字、没有测试名字的全名、没有 UMO", lk[:8])
        for part, path in (("gather", ("recent",)), ("gather", ("waiting",)), ("rhythm", ("groups",)),
                           ("rhythm", ("decisions",)), ("rhythm", ("lines",)), ("rhythm", ("inner", "recent")),
                           ("budget", ("recent",)), ("budget", ("skips",)), ("guard", ("recent",)), ("send", ("recent",))):
            v = snap[part]
            for k_ in path:
                v = v.get(k_) if isinstance(v, dict) else None
            ok_ = isinstance(v, list) and (v or (part, path[-1]) == ("gather", "waiting")) and not leaks(v)
            keys = has_raw(v)
            check(ok_ and not ({"raw_id", "raw_name", "raw_gid", "raw_turns"} & keys),
                  f"{part}.{'.'.join(path)}：有数据、只有编号，默认没有 raw_*", (v[:2] if isinstance(v, list) else v))
        dj = json.dumps(snap, ensure_ascii=False)
        check(pm.gid(G1) in dj and pm.uid(U1) in dj and "阿*" in dj and "小*" in dj,
              "面板里看得到编号（群#xxxx / 人#xxxx）和名字首字", dj[:200])
        gr = snap["rhythm"]["groups"]
        g1 = next((g for g in gr if g.get("g") == pm.gid(G1)), {})
        check(g1.get("gref", "").startswith("g:") and "gk" not in g1, "群聊节奏的群：只给编号和 ref（不给「平台:群号」）", g1)
        check(snap["budget"]["full"]["by"] and "阿木木" not in snap["budget"]["full"]["by"]
              and snap["budget"]["reset"]["by"] == "小*",
              "省 token 的「谁开的」：新记的本来就打过码，老存档里的明文在出口打码",
              (snap["budget"]["full"].get("by"), (snap["budget"].get("reset") or {}).get("by")))

        # （e2e 隐私守护查出来的）热重载 / 重启以后「最近的群聊」是空的，存档里接话打分的原话还在：
        # 原话里提到的群友名字照样只留第一个字（同一个群的打分记录里记着的说话人也算认得）
        saved_buf = dict(rm.buf)
        rm.buf.clear()
        try:
            inn_texts = [str(x.get("text") or "") for x in p.snapshot()["rhythm"]["inner"]["recent"]]
        finally:
            rm.buf.update(saved_buf)
        check(any(t.startswith("小*你说火锅") for t in inn_texts) and not any("小橙子" in t for t in inn_texts),
              "热重载以后（最近的群聊是空的）：面板里接话打分的原话，提到的群友名字照样只留第一个字", inn_texts[:4])

        # ── full=1：同一条里多出 raw_id / raw_name ──
        sf = p.snapshot(full=True)
        dec = [x for x in sf["rhythm"]["decisions"] if x.get("raw_name") == "阿木木"]
        check(dec and dec[0].get("raw_id") == U1 and dec[0].get("raw_gid") == G1 and dec[0].get("uid") == pm.uid(U1),
              "full=1：接话判断那一条多出 raw_id / raw_name / raw_gid（编号照样在）", dec[:1])
        old = [x for x in sf["rhythm"]["decisions"] if x.get("raw_id") == U2]
        check(old and not old[0].get("raw_name"), "full=1：老存档里没名字的那条，原号在 raw_id、不当成名字", old[:1])
        gf = next((g for g in sf["rhythm"]["groups"] if g.get("raw_id") == G1), {})
        check(gf and gf.get("g") == pm.gid(G1) and U2 in (gf.get("raw_turns") or {}),
              "full=1：群那一条多出 raw_id（群号）、raw_turns（谁连着接了几轮）", gf)
        sk = [x for x in sf["budget"]["skips"] if x.get("raw_id") == U1]
        check(sk and sk[0].get("raw_name") == "阿木木" and sk[0].get("uid") == pm.uid(U1),
              "full=1：省 token 被跳过的人多出 raw_id / raw_name", sk[:1])
        gr_full = [x for x in sf["gather"]["recent"] if x.get("raw_name") == "老王头"]
        check(gr_full and gr_full[0].get("raw_id") == U3, "full=1：攒一攒最近合并多出 raw_id / raw_name", gr_full[:1])
        inn = [x for x in sf["rhythm"]["inner"]["recent"] if x.get("raw_id") == U1]
        check(inn and inn[0].get("raw_name") == "阿木木", "full=1：接话打分记录多出 raw_id / raw_name", inn[:1])
        sd = [x for x in sf["send"]["recent"] if x.get("raw_name") == "阿木木"]
        check(sd and sd[0].get("raw_id") == U1 and sd[0].get("raw_gid") == G1, "full=1：发消息的叫停多出 raw_id / raw_name", sd[:1])
        check(sf["alive"]["full"] is True and snap["alive"]["full"] is False, "state 里写着这一份是不是带了原号")
        check(snap["alive"]["privacy"]["scrubber"] is True and "本插件的数据目录" in snap["alive"]["privacy"]["salt"]
              and "shared_salt" not in snap["alive"]["privacy"],
              "面板总览带着打码的情况（盐在哪、日志兜底装上没有；v0.6.1 起没有「共用盐」这一说）", snap["alive"]["privacy"])

        # ── 面板 action：ref / 老 gk / reveal ──
        rm.rh.spoke(GK1, True, time.time())
        ref = g1.get("gref")
        r1 = p.do_action({"m": "rhythm", "op": "lurk", "ref": ref})
        gm = {g["g"]: g for g in (r1.get("data") or {}).get("groups") or []}
        check(r1.get("status") == "ok" and gm.get(pm.gid(G1), {}).get("mode") == "观望" and not leaks(r1),
              "面板「让它回观望」传 ref：后端映射回群；回的状态照样只有编号", r1.get("status"))
        rm.rh.spoke(GK1, True, time.time())
        r2 = p.do_action({"m": "rhythm", "op": "lurk", "gk": GK1})
        check(r2.get("status") == "ok", "老的 gk 参数照认（e2e 在用）", r2.get("message"))
        r3 = p.do_action({"m": "rhythm", "op": "lurk", "ref": "g:" + "q" * 12})
        check(r3.get("status") == "error", "不认识的 ref：没有这个群", r3)
        r4 = p.do_action({"m": "rhythm", "op": "uncool", "ref": ref, "full": 1})
        check(any(g.get("raw_id") == G1 for g in (r4.get("data") or {}).get("groups") or []),
              "action 带 full=1：回的那份带原号")
        u_ref = dec[0].get("uref")
        rv = p.do_action({"op": "reveal", "refs": [ref, u_ref, "u:" + "z" * 12]})
        ids = (rv.get("data") or {}).get("ids") or {}
        check(rv.get("status") == "ok" and ids.get(ref) == G1 and ids.get(u_ref) == U1 and len(ids) == 2,
              "reveal：发出去过的 ref 取回原号，没发过的不认", ids)
        many = [pm.key("u", str(10000 + i)) for i in range(60)]
        for i in range(60):
            p.mask.uid(str(10000 + i))
        rv2 = p.do_action({"op": "reveal", "refs": many})
        check(len((rv2.get("data") or {}).get("ids") or {}) == 50, "reveal 一次最多 50 个", len((rv2.get("data") or {}).get("ids") or {}))
        check(p.do_action({"op": "reveal", "refs": 5}).get("data", {}).get("ok") is False, "reveal 的 refs 不是列表：不认")
        b1 = p.do_action({"m": "budget", "do": "reset"})
        check(b1.get("status") == "ok" and not leaks(b1), "省 token 的按钮：回的状态照样只有编号")
    finally:
        try:
            await p.terminate()
        finally:
            alog.removeHandler(cap)
            alog.setLevel(old_level)
    # ── 日志（本插件打的那些：开头是这几个标签）──
    tags = ("[活人感]", "[节奏]", "[接话]", "[接话打分]", "[攒一攒]", "[省token]", "[兜底]", "[发消息]", "[刹车]", "[叫停]")
    mine = [ln for ln in cap.lines if ln.startswith(tags)]
    lk = leaks(mine)
    check(mine and not lk, f"日志（{len(mine)} 行）里没有 5 位以上的数字、没有测试名字的全名、没有 UMO", lk[:6])
    check(any("[接话打分]" in ln and pm.gid(G1) in ln for ln in mine), "日志里群写成编号（[接话打分] 群#xxxx …）",
          [ln for ln in mine if "[接话打分]" in ln][:2])
    check(any("[省token]" in ln and "这次不回" in ln and pm.uid(U1) in ln for ln in mine),
          "日志里人写成「阿*（人#xxxx）」", [ln for ln in mine if "[省token]" in ln][:2])
    check(any("[免打扰]" in ln and "不回" in ln for ln in mine) and any("[叫停]" in ln for ln in mine)
          and any("框架报错没发出去" in ln for ln in mine) and any("连着发了 2 条" in ln for ln in mine),
          "免打扰 / 叫停 / 兜底 / 攒一攒都写了日志（都打过码）")
    check(any(f"{PID}:{pm.gid(G1)}" in ln for ln in mine), "日志里 UMO 写成「平台:群#xxxx」", [ln for ln in mine if "[叫停]" in ln][:1])
    lg = main.fk._plugin_logger(main.PLUGIN_NAME)
    check(lg is not None and not [f for f in lg.filters if getattr(f, "name", "") == "fishkit_scrub"],
          "terminate：日志兜底摘掉了（热重载不会越装越多）", getattr(lg, "filters", None))
    return p


p = asyncio.run(flow())

# ═══════════════ 3 inner/日期.jsonl ═══════════════
print("\n[3 接话打分每天的文件]")
rows = []
for f in sorted((p.data_dir / "inner").glob("*.jsonl")):
    for ln in f.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            rows.append(json.loads(ln))
check(len(rows) >= 2, f"打分记录写进了 inner/（{len(rows)} 条，terminate 时写完）")
check(all(re.fullmatch(r"群#[a-z2-7]{4}", r.get("g") or "") and re.fullmatch(r"人#[a-z2-7]{4}", r.get("uid") or "")
          for r in rows), "一行里 g / uid 是编码", [(r.get("g"), r.get("uid")) for r in rows][:3])
check(all(len(r.get("who") or "") <= 2 and (not r.get("who") or r["who"].endswith("*")) for r in rows)
      and any(r.get("who") == "阿*" for r in rows), "who 只有首字", [r.get("who") for r in rows])
check(all(len(r.get("text") or "") <= 60 and not RUN5.search(r.get("text") or "") for r in rows)
      and any("#" in (r.get("text") or "") for r in rows), "text ≤ 60 字、长数字换成 #（原文照留，评估要翻）",
      [r.get("text") for r in rows])
check(all("gk" not in r and "ts" not in r and "_why" not in r and "hint" not in r for r in rows),
      "群 key、时间戳小数、原样的理由不进文件")
raw = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
check(not any(x in raw for x in (G1, U1, U2, U3, LONG, UMO1)), "文件里没有原号和 UMO")

# ═══════════════ 5 源码扫描 ═══════════════
print("\n[5 源码扫描：logger 的 f-string 里不直接插号码 / UMO / 名字]")
FORBID = {"gid", "uid", "umo", "unified_msg_origin", "sender_name", "get_sender_name", "get_group_id",
          "get_sender_id", "name", "who", "where", "key", "conv", "gk", "text", "line", "last", "said_raw"}
FORBID_KEYS = {"g", "uid", "who", "gk", "text", "where"}
FORBID_CALLS = {"get_sender_name", "get_group_id", "get_sender_id"}
ALLOW = re.compile(r"^(self\.)?(host\.)?mask\.|^(pm|lm)\.|^self\._l[a-z]*\(|^self\._said\(|^self\._pv\(|^self\._mw\(|^self\._shown\(")
# （复查 M5）redact( 只去密钥和长数字、不管群友名字：日志里只准拿它打异常（repr(e)），模型的原话 / 草稿行走 mask.clean / self._shown
REDACT_OK = re.compile(r"^redact\(\s*repr\(\s*e\s*\)")


def bad_values(src, tree):
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = ast.get_source_segment(src, node.func) or ""
        if "logger" not in fn:
            continue
        for arg in node.args:
            for sub in ast.walk(arg):
                if not isinstance(sub, ast.FormattedValue):
                    continue
                seg = (ast.get_source_segment(src, sub.value) or "").strip()
                if ALLOW.match(seg) or REDACT_OK.match(seg):
                    continue
                if seg.startswith("redact("):  # 原话 / 草稿行拿 redact 打码：名字照样漏
                    out.append((node.lineno, seg[:60]))
                    continue
                funcs = {  # SC.line(f) 这种是函数名（取号码 / 名字的那几个照样算）
                    id(c.func) for c in ast.walk(sub.value) if isinstance(c, ast.Call)
                    and getattr(c.func, "attr", getattr(c.func, "id", "")) not in FORBID_CALLS
                }
                for n in ast.walk(sub.value):
                    if id(n) in funcs:
                        continue
                    hit = (isinstance(n, ast.Name) and n.id in FORBID) or (isinstance(n, ast.Attribute) and n.attr in FORBID) or (
                        isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant) and n.slice.value in FORBID_KEYS)
                    if hit:
                        out.append((node.lineno, seg[:60]))
                        break
    return out


SAMPLE = """
logger.info(f"{TAG} 群{gid} {name}「{text[:30]}」")
logger.info(f"{TAG} {event.get_sender_name()} {x.who} {rec['g']} {event.unified_msg_origin}")
logger.info(f"{TAG} {self.host.mask.gid(gid)} {SC.line(f)} {self._lw(gk, uid, name)} {e!r} {n}")
"""
caught = [seg for _, seg in bad_values(SAMPLE, ast.parse(SAMPLE))]
check(caught == ["gid", "name", "text[:30]", "event.get_sender_name()", "x.who", "rec['g']", "event.unified_msg_origin"],
      "扫描本身认得出直接插的号码 / 名字 / UMO，经 mask 的、函数名、异常不算", caught)
SAMPLE2 = """
logger.info(f"{TAG} 补调了一次 → {redact(new, 30)!r} {redact(drop, 120)}")
logger.warning(f"{TAG} 没发成：{redact(repr(e), 120)} {self._shown(event, new, 20)!r}")
"""
caught2 = [seg for _, seg in bad_values(SAMPLE2, ast.parse(SAMPLE2))]
check(caught2 == ["redact(new, 30)", "redact(drop, 120)"],
      "（复查 M5）日志里拿 redact( 打模型原话 / 草稿行不算打码（它不管群友名字）：只准打异常 repr(e)；self._shown 放行", caught2)
found = {}
for f in [d / "main.py"] + sorted((d / "modules").glob("*.py")):
    src = f.read_text(encoding="utf-8")
    bad = bad_values(src, ast.parse(src))
    if bad:
        found[f.name] = bad
check(not found, "main.py 和 modules/*.py：logger 的 f-string 里群号 / QQ 号 / UMO / 名字 / 原话都经 mask", found)
ms = (d / "main.py").read_text(encoding="utf-8")
check("fk.install_log_scrubber(" in ms.split("def _install_scrubber", 1)[-1][:800]
      and "self._scrub = self._install_scrubber()" in ms.split("async def initialize(self):", 1)[-1].split("\n    def ", 1)[0]
      and "fk.remove_log_scrubber(" in ms.split("async def terminate(self):", 1)[-1].split("\n    def ", 1)[0],
      "日志兜底：initialize 里装、terminate 里摘")
_pv = (d / "modules" / "privacy.py").read_text(encoding="utf-8")
check("fk.Masker.from_dir(data_dir)" in _pv and "shared_dir" not in _pv and "SALT_DIR" not in _pv and ".parent" not in _pv,
      "（v0.6.1）盐：fk.Masker.from_dir(本插件数据目录)，不传 shared_dir、不往上一层找")
core_imp = [f.name for f in (d / "core").glob("*.py")
            if re.search(r"^\s*(from|import)\s+(\.\.|\S*fishkit|\S*modules)", f.read_text(encoding="utf-8"), re.M)]
check(not core_imp, "core/*.py 不引 fishkit、不引 modules（core 要打码的由调用方传参）", core_imp)
six = [(f.relative_to(d).as_posix(), m.group(0)[:2] + "…") for f in [d / "main.py", d / "_conf_schema.json"]
       + sorted((d / "modules").glob("*.py")) + sorted((d / "core").glob("*.py"))
       + [d / "tests" / "test_privacy.py", d / "tests" / "test_budget.py", d / "tests" / "test_preset.py",
          d / "views" / "panel" / "index.html"]
       for m in re.finditer(r"\d{6,}", f.read_text(encoding="utf-8"))]
check(not six, "改过的文件里没有 6 位以上的连续数字", six[:5])
done()
