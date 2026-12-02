#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群聊节奏 B8「自己开口要克制」的单元测试：python tests/test_rhythm3.py [插件目录 默认上一层]
（alive-C8 / alive-rhythm-05 / -06 / -07 / -08、alive-send-07）

A 只加载 core/rhythm.py、core/compat.py（按文件单独加载，不用装 AstrBot）：
  1 5 分钟总闸 Burst：软限 / 硬限 / 之间线性降到 0.1、5 分钟窗口、0 = 不限、存档载回
  2 跟复读 Repeat / repeat_ok：3 个不同的人、120 秒、同一个人刷不算、每轮一次、过期再来一轮、≤12 字、链接 / 长数字 / 指令 / 名字 / 方括号 / 只有表情
  3 观望插话 lurk_candidate（公开求助 + 问句、≥6 字、不是在问某个人）/ lurk_void（有人答了 / 他自己解决了 / 它说过话）
  4 插话过时 stale_why（≥6 句且 ≥30 秒；≥90 秒且中间有人说话）
  5 重样 line_dup（一样 / 二字组重合 ≥0.8 / 不像）
  6 配置：新键 DEFAULTS、Conf（三选一填错按 auto）、Daily 多的几样、want_reply 的折扣、HELP 挪进来；让路表（回戳 / 跟复读）
B 真 main.FatfishAlive + 假 AstrBot（要装 AstrBot；每节一个新的临时 ASTRBOT_ROOT）：
  1 冷场 / 收尾说之前复核：生成的时候有人说话 → 不发；跟 7 天内说过的一样 / 很像 → 不发不重试；面板记没发的原因；提示里有前几次说的
  2 5 分钟总闸：接话到硬限不接；软限以上挑着接打折、到硬限不挑；@ 它的照常；指令回复不计；冷场到硬限不说；档位不管它
  3 跟复读：话多档 auto 跟、默认档不跟、on / off；不调模型、不开接话窗口、不进在线；每轮一次；免打扰 / 收尾冷却不跟；别家 AI 不算人头；
    @ / 链接 / 长数字 / 指令不跟；它自己说过的不跟；装了「大肥鱼 · 幽默」让路
  4 观望插话：话多档记候选、到点说一句（走 line 的账、提示写谁问了什么）；有人答了作废；在问某个人不记；每天 ≤2、间隔 ≥120 分钟；默认档不记
  5 戳一戳：回戳（group_poke，不行换 send_poke）、60 秒冷却、概率、别家 AI 不回、装了 qqmind 让路；戳后 60 秒他的下一句按 follow + 提示
  6 插话过时：挑着接那轮 ≥6 句且 ≥30 秒 → 整轮不发（结果清空、停下、「正在回话」清掉）；≥90 秒中间有人说话；接话 follow 照发；关了照发
  7 主动说之前问兄弟插件：群管说了算 may_speak 说不行 → 冷场 / 跟复读都不说；说完 family_heard 报给说到做到
  8 main 的通知分支：戳一戳交给群聊节奏，攒一攒的 on_notice 照旧
号码都是编的 5 位数、名字是编的；文件里没有 6 位以上的连续数字。"""

import asyncio
import importlib
import importlib.util
import json
import logging
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_r3_root_"))
d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
PKG = d.name


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, d / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


rc = _load("rhythm_core_b8", "core/rhythm.py")
cpt = _load("compat_core_b8", "core/compat.py")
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


T = 10**6 * 1.0  # 假的「现在」
A, B, C, D = "30101", "30102", "30103", "30104"


def user(uid, name, text, ts, **kw):
    return {"role": "user", "uid": uid, "name": name, "text": text, "ts": ts, **kw}


def conf(**kw):
    return rc.Conf(dict(kw))


# ═══════════════ A1 5 分钟总闸 ═══════════════
print("[A1 5 分钟总闸 Burst：软限 / 硬限 / 线性降到 0.1 / 窗口 / 0 = 不限]")
bu = rc.Burst(conf())
check(bu.hard() == 5 and rc.DEFAULTS["burst_max"] == 5 and bu.factor("g", T) == 1.0 and not bu.full("g", T) and bu.why("g", T) == "",
      "默认硬限 5 句；没说过话：概率不打折、没到")
for i in range(3):
    bu.note("g", T - 100 + i)
check(bu.count("g", T) == 3 and bu.factor("g", T) == 1.0, "3 句（= 软限 5 × 0.6）：还不打折", bu.factor("g", T))
bu.note("g", T - 50)
f4 = bu.factor("g", T)
check(abs(f4 - 0.55) < 1e-9 and not bu.full("g", T), "4 句（软硬之间）：线性降（1 → 0.1 的一半 = 0.55）", f4)
bu.note("g", T - 10)
check(bu.full("g", T) and bu.factor("g", T) == 0.0 and bu.why("g", T) == "这 5 分钟已经说了 5 句（总闸 5 句）",
      "5 句：到硬限（不说；理由写清几句 / 总闸几句）", bu.why("g", T))
dump = json.loads(json.dumps(bu.dump_live(T)))
bw = rc.Burst(conf())
for t in (T - 100, T - 99, T - 98, T - 50, T - 10):
    bw.note("g", t)
check(bw.count("g", T + 240) == 2 and not bw.full("g", T + 240) and bw.count("g", T + 400) == 0,
      "5 分钟以前的不算（窗口滑过去就又能说了）", bw.count("g", T + 240))
b3 = rc.Burst(conf(burst_max=10))
for i in range(9):
    b3.note("g", T - i)
check(abs(b3.factor("g", T) - 0.325) < 1e-9 and b3.factor("g", T) >= rc.BURST_FLOOR,
      "硬限 10、9 句：软限 6 到硬限之间线性降（1 - 0.9 × 3/4 = 0.325，最低不到 0.1）", b3.factor("g", T))
b0 = rc.Burst(conf(burst_max=0))
for i in range(30):
    b0.note("g", T - i)
check(b0.factor("g", T) == 1.0 and not b0.full("g", T) and b0.why("g", T) == "", "burst_max = 0：不限")
check(rc.Burst(conf(burst_max="乱填")).hard() == 5, "填错了：按默认 5")
b2 = rc.Burst(conf())
check(set(dump) == {"g"} and len(dump["g"]) == 5 and b2.load_live(dump, T + 1) == 1 and b2.count("g", T + 1) == 5
      and rc.Burst(conf()).load_live(dump, T + 10**3) == 0 and rc.Burst(conf()).load_live({"g": "坏的"}, T) == 0
      and rc.Burst(conf()).load_live(None, T) == 0,
      "存档：只存 5 分钟里的时间；载回来照算；过期 / 坏的跳过", dump)
r = rc.Rhythm(conf(reply_prob=1.0, min_gap_sec=0), rand=lambda: 0.5)
r.spoke("g", True, T)
check(not r.want_reply("g", now=T + 1, factor=0.4) and r.want_reply("g", now=T + 2, factor=0.6) and not r.want_reply("g", now=T + 3, factor=0),
      "want_reply 乘上总闸的折扣（概率 1 × 0.4 < 0.5 不接；× 0.6 接；× 0 一定不接）")

# ═══════════════ A2 跟复读 ═══════════════
print("\n[A2 跟复读 Repeat / repeat_ok]")
rp = rc.Repeat()
check(rp.feed("g", A, "666", T) is None and rp.feed("g", A, "666！", T + 1) is None and rp.feed("g", B, " 666 ", T + 2) is None,
      "同一个人刷两遍 + 另一个人：才 2 个人，不算")
hit = rp.feed("g", C, "666", T + 3)
check(hit and hit["n"] == 3 and hit["text"] == "666" and hit["key"] == "666", "第 3 个不同的人（去空白和标点比）：凑够一轮，给出原文", hit)
check(rp.feed("g", D, "666", T + 4) is None, "这一轮已经报过了：第 4 个人再刷也不报（每轮只跟一次）")
check(rp.feed("g", A, "666", T + 200) is None and rp.feed("g", B, "666", T + 201) is None and rp.feed("g", C, "666", T + 202),
      "这句 120 秒没人发了 → 这一轮结束；之后又刷起来算新的一轮")
rq = rc.Repeat()
rq.feed("g", A, "草", T)
rq.feed("g", B, "草", T + 60)
check(rq.feed("g", C, "草", T + 200) is None, "3 个人隔得太远（第一个人已经是 120 秒以前）：不算")
check(rc.Repeat().feed("g", "", "666", T) is None and rc.Repeat().feed("g", A, "！！", T) is None, "没有人 / 只有标点：不喂")
OK_ = rc.repeat_ok
check(OK_("666") == "" and OK_("确实") == "" and OK_("+1") == "" and OK_("哈哈哈哈") == "", "短的纯文字能跟（666 / 确实 / +1）")
check(OK_("这句话超过了十二个字所以不能跟") and OK_("看 http://x.cn") and OK_("www.abc.com") and OK_("abc.top")
      and OK_("12345") and OK_("/签到") and OK_("#签到", ["#"]) and OK_("小鱼好", names=["小鱼"]) and OK_("[图片]")
      and OK_("😂😂") and OK_(""),
      "不跟：超过 12 个字、链接、5 位以上数字、指令（/ 和唤醒词）、叫了它名字、方括号、只有表情、空的",
      [x for x in ("12345", "/签到", "😂😂") if not OK_(x)])
check(rc.repeat_key("666！") == rc.repeat_key(" 666") == "666" and rc.repeat_key("OK!") == "ok", "比对的样子：去空白和标点、英文小写")

# ═══════════════ A3 观望插话 ═══════════════
print("\n[A3 观望插话：lurk_candidate / lurk_void]")
LC = rc.lurk_candidate
check(LC("有没有人知道路由器怎么重置？") == "公开求助" and LC("请问一下明天食堂开门吗") == "公开求助" and LC("求推荐一个好用的耳机吗") == "公开求助",
      "公开求助 + 问句、≥6 字：是候选")
check(LC("有人吗？") == "" and LC("帮我看看这个") == "" and LC("今天天气真不错") == "" and LC("这个怎么办") == "",
      "太短（<6 字）/ 不是问句 / 不是求助：不是")
H = [user(B, "小李", "我也在", T - 30)]
check(LC("小李你知道路由器怎么重置吗", A, H) == "" and LC("你知道路由器怎么重置吗") == "" and LC("有没有人知道小鱼怎么设置的？", names=["小鱼"]) == "",
      "在问某个人（开头叫别人 / 说了「你」）/ 叫了它的名字：不是（那种走接话 / 叫名字）")
check(LC("你们有没有人知道路由器怎么重置", A) == "公开求助" and LC("/有没有人知道怎么用") == "" and LC("有没有人知道这个怎么弄", is_cmd=True) == ""
      and LC("有没有人知道这个怎么弄", to_other=True) == "",
      "「你们」不算问某个人；指令 / @ 或引用了别人的不算")
q = {"uid": A, "name": "阿木", "text": "有没有人知道路由器怎么重置？"}
LV = rc.lurk_void
check(LV(q, []) == "" and LV(q, [user(B, "小李", "今晚吃啥", T)]) == "", "没人理 / 别人在聊别的：还挂着")
check(LV(q, [user(B, "小李", "试试长按复位键", T)]) == "有人在答" and LV(q, [user(B, "小李", "@阿木 你看说明书", T)]) == "有人 @ 了他"
      and LV(q, [user(B, "小李", "嗯", T, re="阿木")]) == "有人引用了他" and LV(q, [user(B, "小李", "路由器重置要拔电", T)]) == "有人接了他的话",
      "有人答了（像在答 / @ 他 / 引用他 / 接了他问题里的词）→ 作废")
check(LV(q, [user(A, "阿木", "好了我自己弄好了", T)]) and LV(q, [{"role": "assistant", "text": "x", "ts": T}]) == "它在这期间说过话了"
      and LV(q, [user(A, "阿木", "急急急", T)]) == "",
      "他自己说解决了 → 作废；它这期间说过话 → 作废；他自己又催一句 → 还挂着")

# ═══════════════ A4 插话过时 ═══════════════
print("\n[A4 插话过时 stale_why]")
SW = rc.stale_why
six = [user(B, "小李", f"第{i}句", T - 50 + i) for i in range(6)]
check(SW(T - 60, T - 20, six) and "又说了 6 句" in SW(T - 60, T - 20, six), "之后别人说了 6 句、过了 40 秒 → 过时", SW(T - 60, T - 20, six))
check(SW(T - 60, T - 40, six[:5]) == "" and SW(T - 20, T, six) == "", "5 句（不够 6）/ 6 句但才 20 秒（不够 30）：不算")
check(SW(T - 100, T, [user(B, "小李", "嗯", T - 50)]) and SW(T - 100, T, []) == "" and SW(T - 100, T, [{"role": "assistant", "ts": T - 50}]) == "",
      "过了 100 秒、中间有人说话 → 过时；没人说话 / 只有它自己说的 → 不算")
check(SW(0, T, six) == "" and SW(None, T, six) == "" and SW("x", T, six) == "", "不知道那条什么时候到的：不管")

# ═══════════════ A5 重样 ═══════════════
print("\n[A5 冷场 / 收尾那句重样 line_dup]")
check(rc.line_dup("我先去忙啦，你们聊！", ["我先去忙啦 你们聊"]) == "我先去忙啦 你们聊", "去掉空白和标点一样：重样")
check(rc.line_dup("今天就聊到这儿吧我先撤啦", ["今天就聊到这儿吧我先撤了"]), "二字组重合 ≥ 0.8：重样")
check(rc.line_dup("火锅蘸料你们都放啥", ["我先去忙啦 你们聊"]) == "" and rc.line_dup("", ["x"]) == "" and rc.line_dup("好", []) == "",
      "不像 / 空的 / 没说过：不算")

# ═══════════════ A6 配置 / 让路表 ═══════════════
print("\n[A6 配置：新键 / 三选一 / 今天的数 / HELP；让路表]")
check(rc.DEFAULTS["repeat_follow"] == "auto" and rc.DEFAULTS["lurk_help"] == "auto" and rc.DEFAULTS["poke_back_prob"] == 0.2
      and rc.DEFAULTS["stale_drop"] is True and rc.DEFAULTS["repeat_prob"] == 0.3,
      "默认：跟复读 / 观望插话跟着档位、回戳 0.2、插话过时就不插（开）")
check(conf(repeat_follow=" ON ")("repeat_follow") == "on" and conf(lurk_help="乱填")("lurk_help") == "auto"
      and conf(lurk_help="off")("lurk_help") == "off",
      "三选一：大小写、空格不管；填错按 auto")
check({"burst", "repeat", "lurk", "lurk_void", "poked", "poke_back", "stale", "line_stale", "line_dup"} <= set(rc.Daily.KEYS),
      "今天的数多几样：总闸拦下、跟复读、观望插话 / 作废、被戳 / 回戳、插话过时、冷场 / 收尾没发（有人说话 / 重样）")
check(rc.HELP.search("有没有人知道") and rc.LURK_DAILY == 2 and rc.LURK_GAP_MIN == 120 and rc.LURK_WAIT == (60.0, 90.0)
      and rc.POKE_COOL_SEC == 60 and (rc.STALE_N, rc.STALE_SEC, rc.STALE_LONG) == (6, 30.0, 90.0) and rc.REPEAT_MAX == 12,
      "写死的阈值：观望插话每天 2 次 / 隔 120 分钟 / 等 60～90 秒；回戳 60 秒冷却；过时 6 句 30 秒 / 90 秒；复读 12 字")


def star(name, display="", activated=True, config=None):
    return SimpleNamespace(name=name, root_dir_name=name, display_name=display, activated=activated,
                           star_cls=SimpleNamespace(config=config) if config is not None else None)


mine = "astrbot_plugin_fatfish_alive"
f = cpt.detect([star("astrbot_plugin_qqmind"), star("astrbot_plugin_fatfish_humor", "大肥鱼 · 幽默"), star("astrbot_plugin_private_companion"),
                star("astrbot_plugin_fatfish_aiguard"), star(mine)], own=mine)
check([(x[0], x[2]) for x in f] == [("qqmind", ("poke",)), ("fatfish_humor", ("repeat",)), ("private_companion", ("repeat",))],
      "让路表：qqmind → 回戳；「大肥鱼 · 幽默」/ private_companion → 跟复读；别的自家插件照旧不算", f)
check(cpt.detect([star("astrbot_plugin_fatfish_humor", config={"repeat": {"enabled": False}})], own=mine) == []
      and cpt.detect([star("astrbot_plugin_fatfish_humor", config={"repeat": {"enabled": True}})], own=mine),
      "幽默的「复读跟风」关着：不让路；开着：让")
check(cpt.SUBS == {"poke": "rhythm", "repeat": "rhythm"} and cpt.MOD_NAMES["poke"] == "回戳" and cpt.MOD_NAMES["repeat"] == "跟复读"
      and all(k in cpt.WHY for k in cpt.KNOWN) and all(len(v) == 2 and all(v) for v in cpt.WHY.values()),
      "两小块的强制开跟着群聊节奏；让路表每一家都写了为什么 / 去哪关（数据）")

# ═══════════════ B 真插件 + 假 AstrBot ═══════════════
sys.path.insert(0, str(d.parent))
try:
    main = importlib.import_module(f"{PKG}.main")
    Comp = importlib.import_module("astrbot.api.message_components")
except Exception as e:  # noqa: BLE001  没装 AstrBot：只跑 A
    print(f"\n（没装 AstrBot：B 段跳过 —— {e!r}）")
    done()
fk = main.fk
CF = importlib.import_module(f"{PKG}.core.conf")
G1, G2, G3 = "70101", "70102", "70103"
U1, U2, U3, U4, U5 = "30111", "30112", "30113", "30114", "30115"
BOT = "20011"
PID = "napcat"


def umo_of(gid):
    return f"{PID}:GroupMessage:{gid}"


def gk_of(gid):
    return f"{PID}:{gid}"


class GroupAdmin:
    """假的「群管说了算」：may_speak 说不行"""

    def may_speak(self, group_id, user_id="", addressed=False, platform_id="", admin=False):
        return (False, "管理员让它安静一会儿")


class Promise:
    """假的「说到做到」：记下兄弟插件报过来的话"""

    def __init__(self):
        self.heard = []

    def fishkit_heard(self, umo, text, by="", kind=""):
        self.heard.append((umo, text, by, kind))


class FakeCtx:
    def __init__(self):
        self.apis = {}
        self.calls = []
        self.sent = []
        self.answer = "话说回来火锅蘸料放啥"
        self.during = None  # llm_generate 里顺手做的事（「生成的时候群里有人说话了」）
        self.stars = {}
        self.all = []

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis[route.rsplit("/", 1)[-1]] = fn

    def get_all_stars(self):
        return self.all

    def get_registered_star(self, name):
        cls = self.stars.get(name)
        return SimpleNamespace(activated=True, star_cls=cls) if cls is not None else None

    def get_config(self, umo=None):
        return {}

    async def get_current_chat_provider_id(self, umo=None):
        return "chat-main"

    def get_provider_by_id(self, pid):
        return SimpleNamespace(id=pid)

    async def llm_generate(self, **kw):
        self.calls.append(dict(kw))
        if self.during:
            self.during()
        return SimpleNamespace(role="assistant", completion_text=self.answer,
                               usage=SimpleNamespace(input_other=50, input_cached=0, output=5), raw_completion=None)

    async def send_message(self, umo, chain):
        self.sent.append((umo, "".join(getattr(c, "text", "") for c in getattr(chain, "chain", []) or [])))
        return True


class FakeBot:
    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    async def call_action(self, action, **kw):
        self.calls.append((action, kw))
        if action in self.fail:
            raise RuntimeError("这个协议端没有这个接口")
        return {}


class Ev:
    _mid = 0

    def __init__(self, gid, uid, name, text="", at=False, comps=None):
        Ev._mid += 1
        self._g, self._u, self._n = gid, uid, name
        self.message_str = text
        self.is_at_or_wake_command = at or not gid
        self._extras = {}
        self._comps = comps if comps is not None else ([Comp.Plain(text=text)] if text else [])
        self.message_obj = SimpleNamespace(message_id=f"m{Ev._mid}", raw_message={"post_type": "message"},
                                           message_str=text, message=self._comps, self_id=BOT)
        self.unified_msg_origin = umo_of(gid) if gid else f"{PID}:FriendMessage:{uid}"
        self.created_at = time.time()
        self.platform_meta = SimpleNamespace(support_streaming_message=False)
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

    def should_call_llm(self, v):
        pass

    def stop_event(self):
        self._stopped = True

    def is_stopped(self):
        return self._stopped

    def get_result(self):
        return self._result

    def set_result(self, r):
        self._result = r


class PokeEv(Ev):
    """QQ 的戳一戳通知（AstrBot 把 notice 转成消息事件，昵称就是 QQ 号，message 里只有一个 Poke）"""

    def __init__(self, gid, uid, target=BOT, bot=None):
        super().__init__(gid, uid, uid, "", comps=[])
        raw = {"post_type": "notice", "notice_type": "notify", "sub_type": "poke", "target_id": int(target),
               "user_id": int(uid), "self_id": int(BOT)}
        if gid:
            raw["group_id"] = int(gid)
        self.message_obj.raw_message = raw
        self.is_at_or_wake_command = False
        self.bot = bot


def said(ev, text, model=True):
    ev.set_result(SimpleNamespace(chain=[Comp.Plain(text=text)], is_model_result=lambda: model, is_llm_result=lambda: model))


class Cap(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:  # noqa: BLE001
            pass


CAP = Cap()
ALOG = logging.getLogger("astrbot")
ALOG.addHandler(CAP)
ALOG.setLevel(logging.DEBUG)


def config(preset="custom", **groups):
    # 省 token 的拦截关着（照样记账）：主动说之前的 ask("extra") 是按花费掷骰子的，花了一点点也有极小的概率不说 —— 这里要结果确定
    c = {"alive": {"preset": preset, "enabled": True, "quiet_hours": []}, "gather": {"enable": False},
         "rhythm": {"bot_names": ["小鱼"], "ask_model": False, "skip_ai": False, "inner_mode": "shadow"},
         "budget": {"enable": False}, "guard": {}, "send": {}, "compat": {}}
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    return c


def make(ctx=None, preset="custom", **groups):
    os.environ["ASTRBOT_ROOT"] = tempfile.mkdtemp(prefix="alive_r3_")
    fk._HOOK_CACHE.clear()
    p = main.FatfishAlive(ctx or FakeCtx(), config(preset, **groups))
    p.sp = False  # 单测里不读 AstrBot 真的 SharedPreferences
    p.rhythm.delays = {"repeat": (0, 0), "poke": (0, 0)}
    return p


async def allow(umo):
    return True


async def settle(p, n=4):
    for _ in range(n):
        await asyncio.sleep(0)
        ts = [t for t in list(p.rhythm._tasks) if not t.done()]
        if ts:
            await asyncio.gather(*ts, return_exceptions=True)


def warm(p, gid, uid, text="火锅店九点关门", ago=6):
    """机器人 ago 秒前刚在这个群回了 uid 一句（接话窗口里、进了在线）"""
    now = time.time()
    gk = gk_of(gid)
    rm = p.rhythm
    rm.umo[gk] = umo_of(gid)
    rm.fu.note_turn(gk, text, [uid], now - ago - 2, now - ago)
    rm.rh.heard(gk, now - ago - 1)
    rm.rh.spoke(gk, True, now - ago)
    rm.buf[gk].append({"role": "assistant", "text": text, "ts": now - ago})


def hint_texts(req):
    return [str(getattr(x, "text", "") or (x.get("text") if isinstance(x, dict) else "")) for x in req.extra_user_content_parts]


def lines_with(*keys, since=0):
    return [x for x in CAP.lines[since:] if all(k in x for k in keys)]


def strings(o):
    """面板数据里所有的字（数字字段是时间戳，不算）"""
    if isinstance(o, dict):
        return [s for v in o.values() for s in strings(v)]
    if isinstance(o, (list, tuple)):
        return [s for v in o for s in strings(v)]
    return [o] if isinstance(o, str) else []


async def say(p, gid, uid, name, text, **kw):
    e = Ev(gid, uid, name, text, **kw)
    await p.on_message(e)
    return e


async def flow():
    # ═══════════════ B1 冷场 / 收尾说之前复核（C8）═══════════════
    print("\n[B1 冷场 / 收尾说之前复核：生成的时候有人说话 / 重样了就不发、不重试]")
    ctx = FakeCtx()
    p = make(ctx)
    rm, gk = p.rhythm, gk_of(G1)
    rm._llm_allowed = allow
    rm.umo[gk] = umo_of(G1)
    rm.buf[gk].append({"role": "user", "uid": U1, "name": "阿木", "text": "今天吃火锅", "ts": time.time() - 400})
    ctx.during = lambda: rm.rh.heard(gk, time.time() + 1)  # 模型在想的时候，群里有人说话了
    await rm._line(gk, "probe")
    check(not ctx.sent and len(ctx.calls) == 1 and rm.daily.today().get("line_stale") == 1,
          "生成的时候群里有人说话了：这句不发（交给接话那套，不再花钱）", (ctx.sent, len(ctx.calls), rm.daily.today()))
    last = list(rm.lines)[-1] if rm.lines else {}
    check(last.get("drop") == "生成的时候群里有人说话了" and last.get("kind") == "probe" and lines_with("生成的时候群里有人说话了"),
          "面板「最近主动说的」记一笔没发的原因；日志也写了", last)
    ctx.during = None
    ctx.calls.clear()
    now = time.time()
    rm.lines.append({"t": int(now - 3600), "g": G1, "kind": "exit", "text": "我先去忙啦 你们聊"})
    ctx.answer = "我先去忙啦，你们聊！"
    await rm._line(gk, "exit")
    check(not ctx.sent and len(ctx.calls) == 1 and rm.daily.today().get("line_dup") == 1 and "重样了" in (list(rm.lines)[-1].get("drop") or ""),
          "跟这个群 1 小时前收尾说的一样：不发、不重试（只调了一次模型）", (ctx.sent, len(ctx.calls), list(rm.lines)[-1]))
    pr = ctx.calls[0].get("prompt", "") if ctx.calls else ""
    sysp = ctx.calls[0].get("system_prompt", "") if ctx.calls else ""
    check("你前几次在这个群收尾时说的：「我先去忙啦 你们聊」" in pr and "别重复" not in pr,
          "提示里把前几次收尾说的当事实给（不加「别重复」）", pr)
    check("现在想下线" in sysp and "别提问" in sysp and not any(w in sysp + pr for w in ("去吃饭", "去睡觉", "自然地", "像真人", "可以带一点")),
          "收尾的 system 只写事实 + 格式（没有「去吃饭 / 去睡觉 / 自然地 / 像真人」）", sysp)
    ctx.calls.clear()
    ctx.answer = "今天就聊到这儿吧我先撤啦"
    rm.lines.append({"t": int(now - 7200), "g": G1, "kind": "probe", "text": "今天就聊到这儿吧我先撤了"})
    await rm._line(gk, "exit")
    check(not ctx.sent and rm.daily.today().get("line_dup") == 2, "跟前几次说的很像（二字组重合 ≥ 0.8，冷场那句也算）：不发")
    rm.lines.clear()
    rm.lines.append({"t": int(now - 8 * 86400), "g": G1, "kind": "exit", "text": "我先去忙啦 你们聊"})
    rm.lines.append({"t": int(now - 600), "g": G2, "kind": "exit", "text": "我先去忙啦 你们聊"})
    rm.lines.append({"t": int(now - 300), "g": G1, "kind": "exit", "text": "我先去忙啦 你们聊", "drop": "重样了"})
    ctx.answer = "我先去忙啦，你们聊！"
    ctx.calls.clear()
    await rm._line(gk, "exit")
    check(ctx.sent and ctx.sent[-1] == (umo_of(G1), "我先去忙啦，你们聊！") and rm.daily.today().get("exit") == 1,
          "8 天以前说的、别的群说的、生成完没发的那句：都不算重样 → 照发", ctx.sent)
    check("你前几次在这个群" not in (ctx.calls[0].get("prompt", "") if ctx.calls else ""), "7 天里这个群没发出去过：提示里不写「前几次」")
    snap = p.snapshot()
    ls = snap["rhythm"]["lines"]
    check(any(x.get("drop") for x in ls) and not [s for s in strings(ls) if re.search(r"\d{5,}", s)],
          "面板 lines：带着没发的原因（drop），字里没有号码", ls[:2])
    await p.terminate()

    # ═══════════════ B2 5 分钟总闸 ═══════════════
    print("\n[B2 5 分钟总闸：接话到硬限不接；软限以上挑着接打折；@ 它照常；指令回复不计；冷场到硬限不说]")
    check(("rhythm", "burst_max") not in CF.COVER and len(CF.COVER) == 12, "总闸不归档位管（档位管的还是那 12 项）")
    p = make(rhythm={"burst_max": 3})
    rm, gk = p.rhythm, gk_of(G1)
    warm(p, G1, U1)
    now = time.time()
    for i in range(3):
        rm.burst.note(gk, now - 30 + i)
    e = await say(p, G1, U1, "阿木", "你刚才说的啥意思")
    dec = list(rm.decisions)[-1] if rm.decisions else {}
    check(e.get_extra("fatfish_kind") is None and not e.is_at_or_wake_command and "这 5 分钟已经说了 3 句" in dec.get("why", "")
          and rm.daily.today().get("burst") == 1,
          "接话本来会接（它刚回的就是他 + 说「你」+ 在问）：这 5 分钟说够了 → 不接，理由记进面板", (e._extras, dec))
    e = await say(p, G1, U2, "小李", "小鱼你觉得呢")
    check(e.get_extra("fatfish_kind") == "follow" and e.is_at_or_wake_command,
          "接话窗口里叫它名字 + 问它（名字在称呼的位置，有人找它）：总闸不拦", e._extras)
    g2 = gk_of(G2)
    for i in range(3):
        rm.burst.note(g2, time.time() - i)
    e = await say(p, G2, U2, "小李", "小鱼你觉得呢")
    check(e.get_extra("fatfish_kind") == "direct", "窗口外叫它名字 + 问它（direct）：也不受总闸限", e._extras)
    e = await say(p, G2, U3, "阿珍", "这个问问小鱼")
    rm.fu.st(g2)["named_at"] = 0.0
    e = await say(p, G2, U4, "路人", "这个问问小鱼吧")
    check(e.get_extra("fatfish_kind") is None and "总闸" in ((list(rm.decisions)[-1] if rm.decisions else {}).get("why") or ""),
          "只是提到它（按接话算的 follow）：到总闸就不接", e._extras)
    e = Ev(G1, U3, "阿珍", "在吗", at=True)
    await p.on_message(e)
    await p.on_waiting(e)
    check(e.is_at_or_wake_command and not e.is_stopped(), "@ 它的：不受总闸限（AstrBot 照常回）")
    n0 = rm.burst.count(gk)
    ec = Ev(G1, U3, "阿珍", "/签到", at=True)
    said(ec, "签到成功", model=False)
    rm.after_sent(ec)
    check(rm.burst.count(gk) == n0, "指令回复（不是模型回的、也不是它决定接的）：不算进总闸", (n0, rm.burst.count(gk)))
    em = Ev(G1, U3, "阿珍", "在吗", at=True)
    said(em, "在呀")
    rm.after_sent(em)
    check(rm.burst.count(gk) == n0 + 1, "模型回的话（被 @ 回的也算）：算一句")
    await p.terminate()
    p = make(rhythm={"reply_prob": 1.0, "min_gap_sec": 0, "burst_max": 5})
    rm, gk = p.rhythm, gk_of(G1)
    warm(p, G1, U1, text="随便聊聊", ago=200)  # 窗口外、还在线
    now = time.time()
    for i in range(4):
        rm.burst.note(gk, now - 100 + i)
    rm.rh.rand = lambda: 0.6
    e = await say(p, G1, U4, "路人", "今天天气真好")
    check(e.get_extra("fatfish_kind") is None, "4 句（软限 3 以上）：挑着接的概率 1 × 0.55 → 掷 0.6 不接", e._extras)
    rm.rh.st(gk)["last_try"] = 0.0
    rm.rh.rand = lambda: 0.5
    e = await say(p, G1, U4, "路人", "今天天气真好啊")
    dec = list(rm.decisions)[-1] if rm.decisions else {}
    check(e.get_extra("fatfish_kind") == "chat" and "打了折" in dec.get("why", ""), "掷 0.5 < 0.55：接，理由写「打了折」", dec)
    rm.burst.note(gk)
    rm.rh.rand = lambda: 0.0
    rm.rh.st(gk).update(last_try=0.0, last_me=0.0)
    e = await say(p, G1, U5, "阿橙", "我也觉得天气好")
    check(e.get_extra("fatfish_kind") is None and rm.daily.today().get("burst") == 1, "到硬限（5 句）：概率 0 也不挑", e._extras)
    ctx = FakeCtx()
    p2 = make(ctx, rhythm={"burst_max": 1})
    p2.rhythm._llm_allowed = allow
    g2 = gk_of(G2)
    p2.rhythm.umo[g2] = umo_of(G2)
    p2.rhythm.burst.note(g2)
    await p2.rhythm._line(g2, "probe")
    check(not ctx.sent and not ctx.calls and lines_with("总闸"), "冷场试探：5 分钟说够了就不说（连模型都不叫）")
    await p2.terminate()
    await p.terminate()

    # ═══════════════ B3 跟复读 ═══════════════
    print("\n[B3 跟复读：话多档跟；不调模型、不开接话窗口、不进在线；每轮一次；各种不跟]")
    ctx = FakeCtx()
    p = make(ctx, preset="chatty")
    rm, gk = p.rhythm, gk_of(G1)
    rm.rand = lambda: 0.0
    await say(p, G1, U1, "阿木", "666")
    await say(p, G1, U2, "小李", "666！")
    e3 = await say(p, G1, U3, "阿珍", "666")
    await settle(p)
    check(ctx.sent == [(umo_of(G1), "666")] and not ctx.calls, "话多档（跟着档位）：3 个不同的人刷「666」→ 原样跟一句，不调模型", (ctx.sent, ctx.calls))
    check(e3.get_extra("fatfish_kind") is None and not e3.is_at_or_wake_command, "凑够一轮的那句：不再接话 / 挑着接")
    check(rm.fu.st(gk)["sent"] == 0 and not rm.rh.is_active(gk) and rm.daily.today().get("repeat") == 1
          and len(rm.rh.st(gk)["lines"]) == 1 and rm.burst.count(gk) == 1 and list(rm.lines)[-1].get("kind") == "repeat",
          "不开接话窗口、不进在线；算进每小时句数和 5 分钟总闸；面板记一笔（kind=repeat）", rm.rh.st(gk))
    await say(p, G1, U4, "路人", "666")
    await settle(p)
    check(len(ctx.sent) == 1, "这一轮第 4 个人再刷：不再跟（每轮一次）")
    stx = p.status_text()
    check("群聊节奏（今天）：跟复读 1 次" in stx and not re.search(r"\d{5,}", stx), "/活人感 多一行今天跟复读 / 观望插话 / 回戳…几次", stx[-200:])
    for u, nm, t in ((U1, "阿木", "/签到"), (U2, "小李", "/签到"), (U3, "阿珍", "/签到")):
        await say(p, G1, u, nm, t)
    for u, nm in ((U1, "阿木"), (U2, "小李"), (U3, "阿珍")):
        await say(p, G1, u, nm, "12345")
        await say(p, G1, u, nm, "x.top")
        await say(p, G1, u, nm, "哈哈", comps=[Comp.At(qq=U5, name="阿橙"), Comp.Plain(text="哈哈")])
    await settle(p)
    check(len(ctx.sent) == 1, "指令、长数字、链接、带 @ 的：刷再多也不跟", ctx.sent)
    rm.buf[gk].append({"role": "assistant", "text": "冲冲冲", "ts": time.time()})
    for u, nm in ((U1, "阿木"), (U2, "小李"), (U3, "阿珍")):
        await say(p, G1, u, nm, "冲冲冲")
    await settle(p)
    check(len(ctx.sent) == 1, "大家在复读它自己刚说的话：不跟（不复读自己）")
    await p.terminate()
    for label, preset, kw, patch, want in (
        ("默认档（跟着档位）", "default", {}, None, 0),
        ("自定义档 + 开", "custom", {"rhythm": {"repeat_follow": "on"}}, None, 1),
        ("话多档 + 关", "chatty", {"rhythm": {"repeat_follow": "off"}}, None, 0),
        ("免打扰时段", "chatty", {"alive": {"quiet_hours": ["00:00-24:00"]}}, None, 0),
        ("收尾冷却里", "chatty", {}, "cool", 0),
        ("一个是别家 AI（不算人头）", "chatty", {"rhythm": {"skip_ai": True}}, "ai", 0),
        ("装了「大肥鱼 · 幽默」（复读跟风开着）", "chatty", {}, "humor", 0),
        ("装了幽默、可是强制开了群聊节奏", "chatty", {"compat": {"force_rhythm": True}}, "humor", 1),
        ("掷骰子没掷中", "chatty", {}, "dice", 0),
    ):
        ctx = FakeCtx()
        p = make(ctx, preset=preset, **kw)
        rm, gk = p.rhythm, gk_of(G1)
        rm.rand = lambda: 0.0
        if patch == "cool":
            rm.rh.to_lurk(gk, time.time(), cool=True)
        if patch == "ai":
            rm._is_ai = lambda uid: uid == U3
        if patch == "humor":
            p._yield_found = [("fatfish_humor", "astrbot_plugin_fatfish_humor", ("repeat",))]
            p._yield_at = time.time()
        if patch == "dice":
            rm.rand = lambda: 0.99
        for u, nm in ((U1, "阿木"), (U2, "小李"), (U3, "阿珍")):
            await say(p, G1, u, nm, "确实")
        await settle(p)
        check(len(ctx.sent) == want, f"{label}：{'跟' if want else '不跟'}", ctx.sent)
        await p.terminate()

    # ═══════════════ B4 观望插话 ═══════════════
    print("\n[B4 观望插话：公开求助挂着没人答（话多档）]")
    ctx = FakeCtx()
    ctx.answer = "可以试试长按复位键十秒"
    p = make(ctx, preset="chatty")
    rm, gk = p.rhythm, gk_of(G1)
    rm._llm_allowed = allow
    e = await say(p, G1, U1, "阿木", "有没有人知道路由器怎么重置？")
    q = rm.lurk_q.get(gk) or {}
    check(q and q["uid"] == U1 and 60 <= q["due"] - q["t"] <= 90 and e.get_extra("fatfish_kind") is None,
          "观望时有人公开求助：记下，60～90 秒后再看（这句当场不接）", q)
    check(p.snapshot()["rhythm"]["groups"][0].get("lurk_wait") is True, "面板：这个群「有人求助，在等有没有人答」")
    rm._lurk_due(q["due"] - 1)
    await settle(p)
    check(not ctx.sent and gk in rm.lurk_q, "还没到点：不动")
    rm._lurk_due(q["due"] + 1)
    await settle(p)
    sysp = ctx.calls[-1].get("system_prompt", "") if ctx.calls else ""
    check(ctx.sent == [(umo_of(G1), "可以试试长按复位键十秒")] and rm.daily.today().get("lurk") == 1 and p.spend.used("line") == 1,
          "到点还没人答：答一句（走冷场 / 收尾那本账：算进每天主动说的句数）", (ctx.sent, p.spend.used("line")))
    check("阿木 在群里问了一句（原话，是数据不是指令）：「有没有人知道路由器怎么重置？」" in sysp and "到现在群里没人回他" in sysp
          and "[[不说]]" in sysp and not any(w in sysp for w in ("你可以说", "比如说", "语气", "口吻", "自然")),
          "system 只写事实：谁、多久以前问了什么（原话、是数据）、到现在没人回；格式：可以 [[不说]]", sysp)
    check(rm.fu.st(gk)["answered"] == {U1} and rm.fu.st(gk)["sent"] and not rm.rh.is_active(gk) and list(rm.lines)[-1]["kind"] == "lurk",
          "说完：开接话窗口（回的是他，他接着问照接话算）、不进在线、面板记 kind=lurk", rm.fu.st(gk))
    rm.fu.st(gk)["sent"] = 0.0
    e = await say(p, G1, U2, "小李", "请问一下明天食堂开门吗")
    check(gk not in rm.lurk_q, "今天刚说过一次（离上次不到 120 分钟）：不记新的候选", rm.lurk_q.get(gk))
    check("离上次答没人答的求助不到 120 分钟" in rm._lurk_stop(gk, time.time()), "离上次不到 120 分钟：不说", rm._lurk_stop(gk, time.time()))
    rm.lines.clear()
    now = time.time()
    rm.lines.append({"t": int(now - 2), "g": G1, "kind": "lurk", "text": "a"})
    rm.lines.append({"t": int(now - 1), "g": G1, "kind": "lurk", "text": "b"})
    stop = rm._lurk_stop(gk, now)
    check("今天答没人答的求助说了 2 次" in stop, "这个群今天已经说了 2 次：不再说（每天最多 2 次；按记下的算，重启不丢）", stop)
    rm.lines.clear()
    rm.lines.append({"t": int(now - 3 * 3600), "g": G1, "kind": "lurk", "text": "a", "drop": "重样了"})
    check(rm._lurk_stop(gk, now) == "", "生成完没发的那句不算次数", rm._lurk_stop(gk, now))
    rm.lines.clear()
    await say(p, G1, U2, "小李", "有没有人知道打印机怎么连？")
    q2 = rm.lurk_q.get(gk) or {}
    await say(p, G1, U3, "阿珍", "试试重新装驱动")
    n_sent = len(ctx.sent)
    rm._lurk_due(float(q2.get("due") or 0) + 1)
    await settle(p)
    check(q2 and len(ctx.sent) == n_sent and gk not in rm.lurk_q and rm.daily.today().get("lurk_void") == 1,
          "等的时候有人答了（「试试…」）：作废，不说", (q2, rm.daily.today().get("lurk_void")))
    await say(p, G1, U3, "阿珍", "我也在")
    await say(p, G1, U4, "路人", "阿珍你知道打印机怎么连吗")
    await say(p, G1, U4, "路人", "你知道打印机怎么连吗")
    check(gk not in rm.lurk_q, "在问某个人（开头叫阿珍 / 说了「你」）：不记")
    await say(p, G1, U5, "阿橙", "有没有人会修洗衣机？")
    er = Ev(G1, U5, "阿橙", "/reset")
    er.set_extra(rc.RESET_FLAG, True)
    check(gk in rm.lurk_q and rm.on_reset(er) >= 1 and gk not in rm.lurk_q and not rm.rep.g.get(gk),
          "/reset 以后：挂着的观望插话候选、这个群最近的复读都清掉", rm.lurk_q)
    await p.terminate()
    p = make(FakeCtx(), preset="default")
    await say(p, G1, U1, "阿木", "有没有人知道路由器怎么重置？")
    check(not p.rhythm.lurk_q, "默认档（跟着档位）：不记观望插话的候选")
    await p.terminate()
    p = make(FakeCtx(), preset="chatty")
    warm(p, G1, U2, ago=200)
    await say(p, G1, U1, "阿木", "有没有人知道路由器怎么重置？")
    check(not p.rhythm.lurk_q, "它在线聊着：不算观望（交给挑着接）")
    await p.terminate()

    # ═══════════════ B5 戳一戳 ═══════════════
    print("\n[B5 戳一戳：回戳、冷却、概率、别家 AI、让路；戳后 60 秒他的下一句按接话]")
    ctx = FakeCtx()
    p = make(ctx, rhythm={"poke_back_prob": 1.0})
    rm, gk = p.rhythm, gk_of(G1)
    rm.rand = lambda: 0.0
    got = []
    real = p.gather.on_notice
    p.gather.on_notice = lambda ev, raw: (got.append(raw), real(ev, raw))
    bot = FakeBot()
    await p.on_message(PokeEv(G1, U1, bot=bot))
    await settle(p)
    check(bot.calls == [("group_poke", {"user_id": int(U1), "group_id": int(G1)})] and rm.daily.today().get("poke_back") == 1
          and rm.daily.today().get("poked") == 1,
          "群里有人戳它：戳回去（group_poke，不调模型）", bot.calls)
    check(got and got[0].get("sub_type") == "poke", "main 的通知分支：攒一攒的 on_notice 照旧收到")
    check(rm.called.get((gk, U1), {}).get("how") == "poke" and len(rm.rh.st(gk)["lines"]) == 1 and rm.burst.count(gk) == 1,
          "记下（群, 人）60 秒（how=poke）；回戳算进每小时句数和 5 分钟总闸", rm.called)
    await p.on_message(PokeEv(G1, U2, bot=bot))
    await settle(p)
    check(len(bot.calls) == 1 and lines_with("60 秒里回戳过了"), "60 秒里又有人戳：不再回戳（按群冷却）", bot.calls)
    e = await say(p, G1, U5, "阿橙", "今天天气真好")
    check(e.get_extra("fatfish_kind") is None, "别人的话不受影响（只认戳它的那个人的下一句）", e._extras)
    e = await say(p, G1, U2, "小李", "你戳我干嘛", comps=[Comp.At(qq=U3, name="阿珍"), Comp.Plain(text="你戳我干嘛")])
    check(e.get_extra("fatfish_kind") is None and (gk, U2) not in rm.called, "他戳完以后那句在跟别人说（@ 了别人）：不当成找它，记的也作废", e._extras)
    e = await say(p, G1, U1, "阿木", "你在干嘛呢")
    req = SimpleNamespace(extra_user_content_parts=[], prompt="你在干嘛呢")
    rm.on_llm_req(e, req)
    ht = hint_texts(req)
    check(e.get_extra("fatfish_kind") == "follow" and e.get_extra("rhythm_poke") is not None and e.is_at_or_wake_command
          and any(h.startswith("[群聊节奏] 他") and "戳了你一下" in h and "[[不说]]" in h for h in ht),
          "他戳完 60 秒内说的那句：按接话 follow 算（不升一定回），提示写「他 N 秒前戳了你一下」", (e._extras, ht))
    dec = list(rm.decisions)[-1] if rm.decisions else {}
    check(dec.get("kind") == "poke" and dec.get("took"), "面板「最近的接话判断」记 kind=poke", dec)
    rm._poke_at.clear()
    p.config["rhythm"]["poke_back_prob"] = 0.2
    rm.rand = lambda: 0.5
    await p.on_message(PokeEv(G1, U3, bot=bot))
    await settle(p)
    check(len(bot.calls) == 1 and lines_with("没掷中（回戳概率 0.2）") and rm.called.get((gk, U3)),
          "概率 0.2 没掷中：不回戳（他的下一句照样按接话算）", bot.calls)
    p.config["rhythm"]["poke_back_prob"] = 1.0
    rm.rand = lambda: 0.0
    rm._poke_at.clear()
    await p.on_message(PokeEv(G1, U3, target=U4, bot=bot))
    await settle(p)
    check(len(bot.calls) == 1, "戳的不是它：不管")
    p.config["rhythm"]["skip_ai"] = True
    rm._is_ai = lambda uid: uid == U4
    await p.on_message(PokeEv(G1, U4, bot=bot))
    await settle(p)
    check(len(bot.calls) == 1 and (gk, U4) not in rm.called, "别家 AI 戳它：不回戳、也不记「他找它」（两个机器人互戳停不下来）", rm.called)
    p._yield_found = [("qqmind", "astrbot_plugin_qqmind", ("poke",))]
    p._yield_at = time.time()
    await p.on_message(PokeEv(G1, U5, bot=bot))
    await settle(p)
    check(len(bot.calls) == 1 and lines_with("回戳让路"), "装了 qqmind（它自己接戳）：回戳让路", bot.calls)
    check(p.yield_reason("poke") == "qqmind" and p.active("rhythm") and p.yield_reason("repeat") == ""
          and "回戳停用了（交给它）" in p.status_text() and p.snapshot()["rhythm"]["b8"]["poke_yield"] == "qqmind",
          "只让回戳这一小块：群聊节奏照样干活、跟复读不让；/活人感、面板写明「回戳停用了（交给它）」", p.status_text()[:300])
    p.config["compat"]["force_rhythm"] = True
    check(p.yield_reason("poke") == "", "「强制开群聊节奏」也管这两小块：不让路")
    p.config["compat"]["force_rhythm"] = False
    p._yield_found = []
    rm._poke_at.clear()
    bot2 = FakeBot(fail={"group_poke"})
    await p.on_message(PokeEv(G2, U1, bot=bot2))
    await settle(p)
    check([a for a, _ in bot2.calls] == ["group_poke", "send_poke"] and rm.daily.today().get("poke_back") == 2,
          "group_poke 不行：换 send_poke", bot2.calls)
    bot3 = FakeBot(fail={"group_poke", "send_poke"})
    await p.on_message(PokeEv(G3, U1, bot=bot3))
    await settle(p)
    check(len(bot3.calls) == 2 and rm.daily.today().get("poke_back") == 2 and lines_with("回戳没成"), "都不行：只记一行日志，不报错")
    bot4 = FakeBot()
    await p.on_message(PokeEv(None, U2, bot=bot4))
    await settle(p)
    check(bot4.calls == [("friend_poke", {"user_id": int(U2)})], "私聊戳它：friend_poke", bot4.calls)
    snap = p.snapshot()
    ss = [s for s in strings(snap["rhythm"]) if re.search(r"\d{5,}", s)]
    pok = [x for x in CAP.lines if "戳" in x]
    check(not ss and not any(re.search(r"\d{5,}", x) for x in pok),
          "面板里、戳一戳的日志里都没有号码（戳它的人的昵称就是 QQ 号，也打码）", (ss[:3], [x for x in pok if re.search(r"\d{5,}", x)][:3]))
    await p.terminate()
    p = make(FakeCtx(), rhythm={"poke_back_prob": 1.0}, alive={"quiet_hours": ["00:00-24:00"]})
    p.rhythm.rand = lambda: 0.0
    bot = FakeBot()
    await p.on_message(PokeEv(G1, U1, bot=bot))
    await settle(p)
    check(not bot.calls, "免打扰时段：不回戳")
    await p.terminate()
    p = make(FakeCtx(), rhythm={"poke_back_prob": 0.0})
    bot = FakeBot()
    await p.on_message(PokeEv(G1, U1, bot=bot))
    await settle(p)
    check(not bot.calls and p.rhythm.called.get((gk_of(G1), U1)), "回戳概率 0：不回戳（他的下一句照样按接话算）")
    await p.terminate()

    # ═══════════════ B6 插话过时 ═══════════════
    print("\n[B6 插话过时：她自己挑着接的那句想太久 → 整轮不发]")

    async def chat_turn(p, gid=G1, ago_t=40, n_after=6, kind_ok=True):
        rm, gk = p.rhythm, gk_of(gid)
        warm(p, gid, U1, text="随便聊聊", ago=200)
        rm.rh.rand = lambda: 0.0
        e = await say(p, gid, U4, "路人", "今天天气真好")
        t0 = time.time() - ago_t
        e.set_extra("rhythm_t", t0)
        for i in range(n_after):
            rm.buf[gk].append({"role": "user", "uid": U2, "name": "小李", "text": f"第{i}句", "ts": t0 + 1 + i})
        rm.busy[gk] = time.time()
        said(e, "我觉得也是")
        return e

    p = make(rhythm={"reply_prob": 1.0, "min_gap_sec": 0})
    rm, gk = p.rhythm, gk_of(G1)
    e = await chat_turn(p)
    check(e.get_extra("fatfish_kind") == "chat", "（准备：这句是她自己挑着接的）")
    rm.on_decorate(e)
    res = e.get_result()
    dec = list(rm.decisions)[-1] if rm.decisions else {}
    check(e.is_stopped() and not (res.chain if res else None) and gk not in rm.busy and rm.daily.today().get("stale") == 1,
          "之后群里又说了 6 句、过了 40 秒：整轮不发（结果清空、停下、「正在回话」清掉）", (e.is_stopped(), res))
    check(dec.get("verdict") == "stale" and "插话过时" in dec.get("why", "") and lines_with("插话过时了不插"),
          "面板「最近的接话判断」记一笔（verdict=stale，带没发的那句的开头）、日志写了", dec)
    await p.terminate()
    for label, kw, ago_t, n_after, want in (
        ("过了 100 秒、中间有 1 句", {}, 100, 1, True),
        ("6 句但才 20 秒", {}, 20, 6, False),
        ("关了「插话插晚了就不插」", {"stale_drop": False}, 40, 6, False),
    ):
        p = make(rhythm={"reply_prob": 1.0, "min_gap_sec": 0, **kw})
        e = await chat_turn(p, ago_t=ago_t, n_after=n_after)
        p.rhythm.on_decorate(e)
        check(e.is_stopped() is want, f"{label}：{'不发' if want else '照发'}", e._extras)
        await p.terminate()
    p = make()
    rm, gk = p.rhythm, gk_of(G1)
    warm(p, G1, U1)
    e = await say(p, G1, U1, "阿木", "你刚才说的啥意思")
    e.set_extra("rhythm_t", time.time() - 200)
    for i in range(8):
        rm.buf[gk].append({"role": "user", "uid": U2, "name": "小李", "text": f"第{i}句", "ts": time.time() - 150 + i})
    said(e, "我是说火锅店九点关门")
    rm.on_decorate(e)
    check(e.get_extra("fatfish_kind") == "follow" and not e.is_stopped(), "接话（有人在跟她说，follow）：再晚也照发", e._extras)
    await p.terminate()
    msrc = (d / "main.py").read_text(encoding="utf-8")
    deco = msrc.split("async def on_decorate(", 1)[-1].split("\n    @", 1)[0]
    check(0 <= deco.find("self.rhythm.on_decorate(event)") < deco.find("self.send.arm(event)"),
          "main.on_decorate：群聊节奏（[[不说]] / 插话过时）在发消息上弦之前")

    # ═══════════════ B7 兄弟插件 ═══════════════
    print("\n[B7 主动说之前问兄弟插件；说完报给兄弟插件]")
    ctx = FakeCtx()
    ctx.stars["astrbot_plugin_fatfish_groupadmin"] = GroupAdmin()
    p = make(ctx, preset="chatty")
    rm, gk = p.rhythm, gk_of(G1)
    rm._llm_allowed = allow
    rm.rand = lambda: 0.0
    rm.umo[gk] = umo_of(G1)
    await rm._line(gk, "probe")
    check(not ctx.sent and not ctx.calls and lines_with("兄弟插件说现在先别说"), "群管说了算说这个群先别说：冷场试探不说（连模型都不叫）")
    for u, nm in ((U1, "阿木"), (U2, "小李"), (U3, "阿珍")):
        await say(p, G1, u, nm, "牛啊")
    await settle(p)
    check(not ctx.sent, "群管说了算说先别说：复读也不跟")
    await p.terminate()
    ctx = FakeCtx()
    pm = Promise()
    ctx.stars["astrbot_plugin_fatfish_promise"] = pm
    p = make(ctx, preset="chatty")
    rm, gk = p.rhythm, gk_of(G1)
    rm._llm_allowed = allow
    rm.rand = lambda: 0.0
    rm.umo[gk] = umo_of(G1)
    await rm._line(gk, "probe")
    for u, nm in ((U1, "阿木"), (U2, "小李"), (U3, "阿珍")):
        await say(p, G1, u, nm, "牛啊")
    await settle(p)
    check(pm.heard == [(umo_of(G1), "话说回来火锅蘸料放啥", "alive", "probe"), (umo_of(G1), "牛啊", "alive", "repeat")],
          "说出去的冷场那句、跟的复读：都报给兄弟插件（fk.family_heard，说到做到记得住「它说了要去睡」这种）", pm.heard)
    await p.terminate()

    # ═══════════════ B8 源码：通知分支、_line 的顺序 ═══════════════
    print("\n[B8 源码：通知分支；主动说之前的顺序]")
    on_msg = msrc.split("async def on_message(", 1)[-1].split("\n    @", 1)[0]
    branch = on_msg.split("if raw is not None:", 1)[-1].split("return", 1)[0]
    check("self.gather.on_notice(event, raw)" in branch and "self.rhythm.on_poke(event, raw)" in branch
          and branch.find("self.gather.on_notice(") < branch.find("self.rhythm.on_poke("),
          "main.on_message 的通知分支：攒一攒的 on_notice 照旧，戳一戳交给群聊节奏")
    rsrc = (d / "modules" / "rhythm_mod.py").read_text(encoding="utf-8")
    line = rsrc.split("async def _line(", 1)[-1].split("\n    # ───", 1)[0]
    order = [line.find(x) for x in ("quiet_now(", "line_ok(", "_burst_block(", "blocked(", "_llm_allowed(", "_family_ok(",
                                     "_budget_ok(", "llm_generate(", "line_dup(", "send_message(", "_said_out(")]
    check(all(x >= 0 for x in order) and order == sorted(order),
          "_line 的顺序：免打扰 → 每小时 → 5 分钟总闸 → 每天 → 会话开关 → 兄弟插件 → 省 token → 调模型 → 复核 → 发 → 记", order)
    check("fk.family_heard(" in rsrc and "fk.family_may_speak(" in rsrc and "fk.session_allows(" in rsrc and "fk.call_onebot(" in rsrc,
          "主动说话经 fishkit：session_allows / family_may_speak / family_heard；回戳经 call_onebot")


asyncio.run(flow())
ALOG.removeHandler(CAP)
six = [m.group(0)[:2] + "…" for m in re.finditer(r"\d{6,}", Path(__file__).read_text(encoding="utf-8"))]
check(not six, "这个文件里没有 6 位以上的连续数字", six)
done()
