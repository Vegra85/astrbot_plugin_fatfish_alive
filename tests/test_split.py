#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B10 发消息：自己分段 + 发送细节（alive-send-19 / -01 / -02 / -03 / guard-15 / -04 / -05 / -06 / guard-14）的单元测试：
python tests/test_split.py [插件目录 默认上一层]

A 纯函数（core/*.py，不用装 AstrBot）
  1 split_text：颜文字、「」里的句号、代码块、网址、3.5 / 1,000、换行、清单、600 字长回复 ≤ 上限且长短均匀、「好呀」/ 少于 25 字 /
    只有一句不切；切出来拼回去就是原文
  2 split_reply 组件归位：字 + 小黄脸 + 字、字 + 表情包图 + 字、@ 在中间、开头的 @ 留第一段、Reply 只在第一段、超过合并转发阈值不切、
    有语音 / 文件不切、最多几条
  3 trim_tail：段尾句号去掉、「。。。」整串留、1～2 字的「嗯。」留、1. / v2. / ``` 结尾不动、句首孤立冒号去掉（「:)」不动）
  4 Conf：quote_mode 新装默认 always、认不出的（「乱写」）退回 smart；split_max；轻节奏 / 找图；forward_failed（1200 / 超时）
  5 让路表：对话分段 Pro 整块让、输出增强只让打字节奏 + 自己分段、智能分段让刹车 / 叫停 + 自己分段；parent_of；SUBS 没动
  6 自检：seg_both / split_tts / split_t2i / split_prefix / quote_noop；seg_off 只在自己分段关着时报；不带新键的老 MODS 照旧；
    新规则读的键都在 AstrBot 默认配置里（装了 AstrBot 才对）
  7 兜底 cap_chars；配置表和 core/send.DEFAULTS 同步；quote_mode 选项；「哪里不对」那一行
B 真插件 + 假 AstrBot（要装 AstrBot；后面几节用真 main.FatfishAlive，假 QQ 只记发了什么）
  8 上弦卸弦（send-19）：同一个 event 两个 result、第一个没触发 after_sent；外面又被别的插件包了一层再卸；被标透传后直接调原来的；
    AstrNa 那样在外面包一层、finally 再装回我们的旧薄壳
  9 自己分段走一遍：前几段自己发、最后一段交回 AstrBot、发完 result.chain 换回整段；组件归位；引用 always 新装生效 / smart 看 AstrBot 配置；
    「回复时 @」挪到第一段；段尾句号；叫停 / /stop / 刹车中途停、对话记录用去句号之前的原文对；轻节奏 / 找图
 10 不接管：AstrBot 分段开着、TTS 生效、文转图超阈值、回复前缀、显示思考、太短、超过合并转发阈值；装了对话分段 Pro / 输出增强 / 智能分段
 11 合并转发：节点名换成群名片 / 昵称（群聊节奏缓存的 / get_login_info 问一次）；retcode 1200 → 拆开发、这一轮只降一次；超时 / 不是转发 → 照旧抛
 12 引用目标已撤回不挂；升级标记（老存档 → 自己分段写成关、只写一次；新装照开）；群里一条最多几个字
 13 源码：钩子和优先级、保留的几处、core 不引 fishkit
号码都是编的 5 位数，名字是编的；文件里没有 6 位以上的连续数字。"""

import asyncio
import copy
import importlib
import importlib.util
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_split_root_"))
d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
PKG = d.name
sys.path.insert(0, str(d))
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


try:
    from core import compat as cpt, doctor, guard as G, selfcheck as SC, send as sd  # noqa: E402
except ImportError as e:  # 旧代码
    check(False, "core/send.py 有自己分段（split_reply / trim_tail）", e)
    done()
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tests/ 里的小工具
import where_hook  # noqa: E402  （v0.7.0 统一做法十一.1）跟 main.py 导入时一样挂上 fishkit 的位置表（「去哪改」由它出）

where_hook.hook(SC, d)
if not hasattr(sd, "split_reply"):
    check(False, "core/send.py 有自己分段（split_reply / trim_tail）", "旧代码：没有")
    done()
SCHEMA = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))


def vis(s):
    return sd.chars(s)


# ═══════════════ A1 split_text ═══════════════
print("[A1 split_text：哪些不拆、切在哪、拼回去就是原文]")
CASES = {
    "kaomoji": "好呀(。・ω・。)我们明天一起去吧。顺便买点吃的回来～(≧▽≦)然后晚上看电影",
    "quote": "他说「今天不行。明天再说。真的忙。」我觉得也是，那就明天吧。好的我们就这么定了",
    "code": "看这个：\n```python\nprint(1)\nprint(2)\n```\n这样就行了。还有别的问题吗？有的话随时问我就好",
    "url": "地址是 https://example.com/a?b=1&c=2 你点开看看。很简单的！就这样弄一下就可以了不难",
    "decimal": "版本是 3.5 的，比 2.0 快多了。你试试看吧！应该能感觉出来差别挺大的",
    "thousand": "价格是 1,000 元一份，挺贵的。不过质量确实不错！你要不要试试看呢",
    "lines": "第一行说点什么\n第二行再说点别的东西\n第三行收个尾巴好了",
    "list": "可以这样：\n1. 先打开设置\n2. 再点关于手机\n3. 连点版本号七次\n就能打开开发者选项了。",
}
OUT = {k: sd.split_text(v, 3) for k, v in CASES.items()}
check(all("".join(OUT[k]) == CASES[k] for k in CASES), "切出来的都是原文的连续片段：拼回去一字不差（首尾空白留着，发的时候再去）")
check(len(OUT["kaomoji"]) == 2 and all(any(x in p for p in OUT["kaomoji"]) for x in ("(。・ω・。)", "(≧▽≦)")),
      "颜文字（括号里带句号的也是）整个留在一段里，不拆", OUT["kaomoji"])
check(len(OUT["quote"]) == 2 and "「今天不行。明天再说。真的忙。」" in OUT["quote"][0], "「」里的句号不切", OUT["quote"])
check(any("```python\nprint(1)\nprint(2)\n```" in p for p in OUT["code"]) and len(OUT["code"]) == 2, "代码块整块不切", OUT["code"])
check(any("https://example.com/a?b=1&c=2" in p for p in OUT["url"]), "网址里的「?」不当句末", OUT["url"])
check("3.5" in OUT["decimal"][0] and "2.0" in OUT["decimal"][0] and len(OUT["decimal"]) == 2, "3.5 / 2.0 这种小数不拆", OUT["decimal"])
check("1,000" in OUT["thousand"][0], "1,000 里的逗号不当切点", OUT["thousand"])
check(len(OUT["lines"]) == 2 and OUT["lines"][0].endswith("\n"), "换行是切点（比句号还优先）", OUT["lines"])
check(any("1. 先打开设置\n2. 再点关于手机\n3. 连点版本号七次" in p for p in OUT["list"]), "清单连着几行当一整块，不从中间切", OUT["list"])
LONG = "".join(f"第{i}句话我们来聊聊今天的天气还有吃什么。" for i in range(30))
lo = sd.split_text(LONG, 3)
sizes = [vis(p) for p in lo]
check(len(LONG) >= 600 and len(lo) == 3 and max(sizes) <= 1.25 * min(sizes), f"600 多字的长回复：不超过 3 条、长短均匀（{sizes}）", sizes)
check(len(sd.split_text(LONG, 8)) == 8 and len(sd.split_text(LONG, 1)) == 1 and len(sd.split_text(LONG, "乱写")) == 1,
      "「最多几条」填 8 就 8 条、填 1 = 不切、填坏了不切")
for t, why in (("好呀", "「好呀」"), ("好的。明天见。", "少于 25 字"),
               ("这是一句很长很长的话，中间只有逗号，没有句号，但是一直在说，说了好多好多，还在继续说着", "只有一句（光有逗号不算）"),
               ("", "空的")):
    check(sd.split_text(t, 3) == [t], f"{why}：不切")
check(sd.split_text("哈哈哈哈。这个太好笑了吧，我都笑出声了。你从哪看到的啊，发我看看", 3)[0].startswith("哈哈哈哈。"),
      "开头的语气词不单独切成碎段也行（不到 4 个字的碎段并到邻段）")
pieces = sd.split_text("好的。😂然后我们明天再一起去看看吧，顺便吃个饭，好不好呀", 3)
check(pieces[0] == "好的。😂", "句末后面紧跟的 emoji 跟着前一句", pieces)
pieces = sd.split_text("我不知道（笑）。真的不知道，你去问别人吧。问问小李说不定他知道", 3)
check(any(p.startswith("我不知道（笑）。") for p in pieces), "「（笑）」这种短括号不拆开", pieces)
t0 = time.time()
sd.split_text("".join(f"第{i}句，聊聊天气，再说说吃的。" for i in range(600)), 5)
check(time.time() - t0 < 2.0, f"很长的回复（9000 字）切起来也快（{time.time() - t0:.2f} 秒）")

# ═══════════════ A2 split_reply ═══════════════
print("\n[A2 split_reply：组件归位]")
F, A, I, R, O = ("face", "F1"), ("at", "A1"), ("image", "IMG"), ("reply", "R1"), ("other", "REC")
s = sd.split_reply([("text", "好的呀我知道了。"), F, ("text", "然后我们明天再一起去看看吧，顺便吃个饭。")], 3)
check(len(s) == 2 and s[0] == [("text", "好的呀我知道了。"), F], "字 + 小黄脸 + 字：小黄脸跟着它所在的那句（不单独一条）", s)
s = sd.split_reply([("text", "这个表情包送给你，看看喜不喜欢。"), I, ("text", "我觉得挺可爱的")], 3)
check(len(s) == 3 and s[1] == [I], "字 + 表情包图 + 字：图单独一条，放在它前面那句之后", s)
s = sd.split_reply([("text", "好呀"), I], 3)
check(s == [[("text", "好呀")], [I]], "字很少也一样：图单独一条（字不切）", s)
s = sd.split_reply([("text", "你问问"), A, ("text", "，他应该知道这件事情的。我也不太清楚具体怎么弄")], 3)
check(len(s) == 2 and A in s[0] and s[0].index(A) < len(s[0]) - 1 and s[0][-1][0] == "text",
      "@ 在中间：跟着它后面那段字（不会切在 @ 后面）", s)
s = sd.split_reply([A, ("text", " 你好呀，今天的作业做完了吗。没做完的话我们一起做吧，我可以帮你")], 3)
check(len(s) == 2 and s[0][0] == A and A not in s[1], "开头的 @ 留在第一段", s)
s = sd.split_reply([R, ("text", "好呀我们明天一起去吧。顺便买点吃的回来，然后晚上看电影")], 3)
check(len(s) == 2 and s[0][0] == R and R not in s[1], "引用（Reply）只放第一段", s)
check(sd.split_reply([("text", "a" * 30 + "。" + "b" * 30)], 3, forward_at=50) == [[("text", "a" * 30 + "。" + "b" * 30)]],
      "超过合并转发阈值（forward_at）：不切，交给 AstrBot 包成合并转发")
check(sd.split_reply([("text", "好的我知道了。然后我们明天再一起去看看吧"), O], 3) == [[("text", "好的我知道了。然后我们明天再一起去看看吧"), O]],
      "有语音 / 文件 / 转发这类（other）：不切")
check(sd.split_reply([("text", LONG)], 1) == [[("text", LONG)]] and len(sd.split_reply([("text", LONG)], 4)) == 4,
      "最多几条：1 = 不切；4 就 4 条")
both = sd.split_reply([("text", LONG[:200]), I, ("text", LONG[200:400])], 3)
check(len(both) == 3 and both[1] == [I], "图占一条：两段字加一张图、最多 3 条 → 字不再切", [len(x) for x in both])

# ═══════════════ A3 trim_tail ═══════════════
print("\n[A3 trim_tail：段尾句号 / 句首孤立冒号]")
for src, want, why in (
    ("我知道了。", "我知道了", "段尾的「。」去掉"),
    ("真的吗？。", "真的吗？", "「？」后面多出来的「。」去掉"),
    ("好的(笑)。", "好的(笑)", "括号后面的「。」也去掉"),
    ("：好的那就这样", "好的那就这样", "句首孤立的冒号去掉"),
    ("：\n就回了个冒号", "就回了个冒号", "冒号 + 换行开头：一起去掉"),
    ("：我知道了。", "我知道了", "开头冒号、结尾句号一起去"),
):
    got = sd.trim_tail(src)
    check(got == (want, True), f"{why}：「{src}」→「{want}」", got)
for src, why in (
    ("嗯。", "1 个字的「嗯。」（故意冷淡）"), ("好的。", "2 个字的「好的。」"), ("。。。", "整串「。。。」"),
    ("好吧。。。", "连写的「。。。」整串留"), ("就这样...", "「...」"), ("1.", "1."), ("v2.", "v2."),
    ("看这段代码```x```。", "代码块结尾"), ("https://x.y/z.", "网址"), (":)", "「:)」颜文字"), (":D 好吧", "「:D」开头"),
    ("好的！", "感叹号"), ("哈哈~", "波浪号"), ("没有句号", "没句号"), ("", "空的"),
):
    check(sd.trim_tail(src) == (src, False), f"{why}：不动", sd.trim_tail(src))
check(sd.trim_tail("：好的我知道了。", head=False) == ("：好的我知道了", True) and sd.trim_head("：好的") == "好的"
      and sd.trim_head(":)") == ":)", "head=False 只去段尾；trim_head 只去开头")

# ═══════════════ A4 Conf / 轻节奏 / forward_failed ═══════════════
print("\n[A4 配置读法、轻节奏、合并转发发不出去怎么认]")
c = sd.Conf({})
check(c("quote_mode") == "always" and c("self_split") is True and c("split_max") == 3 and c("trim_period") is True,
      "新装默认：引用「需要时才引用」（always）、自己分段开、最多 3 条、段尾句号去掉")
check(sd.Conf({"quote_mode": "乱写"})("quote_mode") == "smart" and sd.Conf({"quote_mode": "smart"})("quote_mode") == "smart"
      and sd.Conf({"quote_mode": "off"})("quote_mode") == "off" and sd.QUOTE_FALLBACK == "smart",
      "老配置存的 smart 照旧；认不出的（「乱写」）退回 smart（跟以前一样），不退回新装的默认")
one = lambda a, b: 1.0  # noqa: E731
check(sd.light_delay(1, "一二三四五六", uniform=one) == 1.0 and sd.light_delay(1, "好", uniform=one) == sd.LIGHT_MIN
      and sd.light_delay(1, "字" * 200, uniform=one) == sd.LIGHT_MAX,
      "轻节奏：第二条起按字数（每秒 6 个字），0.8～3 秒")
check(sd.light_delay(0, "一二三四五六", lead=5.0, uniform=one) == 0.0 and sd.light_delay(0, "字" * 60, lead=0.5, uniform=one) == 1.0,
      "轻节奏第一条：最多 1.5 秒、扣掉模型已经想过的时间（一般就不等了）")
check(sd.pic_delay(0) == 0.0 and 0.6 <= sd.pic_delay(1) <= 1.2, "单独一条的图：按「找图」算 0.6～1.2 秒（第一条不等）")


class ActionFailed(Exception):  # 跟 aiocqhttp 的一样：result 里带 retcode，retcode 是 property
    def __init__(self, result):
        super().__init__(str(result))
        self.result = result

    @property
    def retcode(self):
        return self.result["retcode"]


class NetworkError(OSError):
    pass


check(sd.forward_failed(ActionFailed({"status": "failed", "retcode": 1200})) and sd.retcode_of(ActionFailed({"retcode": 1200})) == 1200,
      "QQ 回了失败（ActionFailed，retcode 1200）：算明确没发出去 → 可以降级")
check(sd.forward_failed(ActionFailed({"status": "failed"})) and sd.retcode_of(ActionFailed({"status": "failed"})) is None,
      "ActionFailed 没带 retcode（property 会抛 KeyError）也认")
check(not sd.forward_failed(asyncio.TimeoutError()) and not sd.forward_failed(NetworkError("x")) and not sd.forward_failed(ConnectionError())
      and not sd.forward_failed(RuntimeError("boom")) and not sd.forward_failed(None),
      "超时 / 网络错 / 连接断了（可能其实发出去了）、认不出的：不降级")
check(not sd.forward_failed(ActionFailed({"retcode": 0})), "retcode 0 不算失败")

# ═══════════════ A5 让路表 ═══════════════
print("\n[A5 让路表：输出增强 / 智能分段单列]")


def star(name, display="", activated=True):
    return SimpleNamespace(name=name, root_dir_name=name, display_name=display, activated=activated, star_cls=None)


mine = "astrbot_plugin_fatfish_alive"
f = cpt.detect([star("astrbot_plugin_splitter", "对话分段Pro"), star("astrbot_plugin_outputpro", "输出增强"),
                star("astrbot_plugin_smart_segmentation", "智能分段")], own=mine)
lab = {x[0]: x for x in f}
check(set(lab) == {"splitter_pro", "outputpro", "smart_segmentation"}, "三个分段插件都认得出（对话分段 Pro 认它的目录名 astrbot_plugin_splitter）", f)
check(cpt.mods_of(lab["splitter_pro"]) == ("send",) and cpt.yields(lab["splitter_pro"], "send"),
      "对话分段 Pro：发消息整块让路（它前几段绕过 event.send）")
check(set(cpt.mods_of(lab["outputpro"])) == {"send_pace", "send_split"} and not cpt.yields(lab["outputpro"], "send")
      and cpt.yields(lab["outputpro"], "send_pace") and not cpt.yields(lab["outputpro"], "send_stop"),
      "输出增强：只让打字节奏和自己分段（刹车 / 叫停 / 引用照常：它的前几段走 event.send）")
check(set(cpt.mods_of(lab["smart_segmentation"])) == {"send_stop", "send_split"} and not cpt.yields(lab["smart_segmentation"], "send_pace")
      and cpt.yields(lab["smart_segmentation"], "send_stop", private=True),
      "智能分段：刹车 / 叫停让路（它后面几段走 context.send_message）+ 自己分段；打字节奏不让；私聊群里都让")
check(cpt.detect([star("astrbot_plugin_outputpro")], own=mine)[0][0] == "outputpro",
      "输出增强不再跟对话分段 Pro 归成一类（以前一装就整块让路）")
check(cpt.SUBS == {"poke": "rhythm", "repeat": "rhythm"} and cpt.parent_of("send_pace") == "send" and cpt.parent_of("send_split") == "send"
      and cpt.parent_of("poke") == "rhythm" and cpt.parent_of("gather") == "gather",
      "发消息的小块单独放（SEND_PARTS），群聊节奏的 SUBS 没动；强制开都跟着各自的模块")
check(all(k in cpt.WHY and all(cpt.WHY[k]) for k in ("splitter_pro", "outputpro", "smart_segmentation"))
      and cpt.MOD_NAMES["send_pace"] == "打字节奏" and cpt.MOD_NAMES["send_split"] == "自己分段"
      and "刹车" in cpt.MOD_NAMES["send_stop"],
      "让路表写了为什么 / 去哪关；面板、日志的中文名")
check("打字节奏、自己分段" == cpt.scope_text(cpt.mods_of(lab["outputpro"])), "日志里写「打字节奏、自己分段」让路",
      cpt.scope_text(cpt.mods_of(lab["outputpro"])))

# ═══════════════ A6 自检 ═══════════════
print("\n[A6 自检：两边分段 / 不接管 / 引用不起作用；seg_off 只在自己分段关着时报]")
OLD = {"rhythm": True, "gather": True, "send": True, "guard": True, "typing_human": False, "typing_brake": False, "quote_mode": "smart"}
NEW = dict(OLD, quote_mode="always", self_split=True, send_live=True)
BASE = {"platform_settings": {"reply_prefix": "", "reply_with_quote": False, "segmented_reply": {"enable": False}},
        "provider_tts_settings": {"enable": False, "trigger_probability": 1.0}, "t2i": False, "t2i_word_threshold": 150}


def cfg(**over):
    c_ = copy.deepcopy(BASE)
    for path, v in over.items():
        cur = c_
        ks = path.split("__")
        for k in ks[:-1]:
            cur = cur.setdefault(k, {})
        cur[ks[-1]] = v
    return c_


def ids(c_, mods):
    return [x["id"] for x in SC.check(c_, mods)]


new_ids = ("seg_both", "split_tts", "split_t2i", "split_prefix", "quote_noop")
check(all(k in SC.RULES for k in new_ids) and set(k for r in new_ids for k in SC.RULES[r]["keys"]) <= set(SC.KEYS),
      "五条新规则在 RULES 里，读的键进了 KEYS")
check(not set(new_ids) & set(ids(cfg(), NEW)), "默认配置 + 新装的活人感：一条新规则都不报", ids(cfg(), NEW))
seg = cfg(platform_settings__segmented_reply={"enable": True})
sb = [x for x in SC.check(seg, NEW) if x["id"] == "seg_both"]
check(sb and sb[0]["level"] == "提示" and "关掉 AstrBot 的「分段回复」" in sb[0]["fix"] and "二选一" in sb[0]["fix"]
      and sb[0]["where"].endswith("「启用分段回复」"),
      "两边分段都开 → 提示（v0.7.0 十.7：二选一，活人感已经自动停用自己的），改法写清", sb)
check("seg_both" not in ids(seg, dict(NEW, self_split=False)) and "seg_both" not in ids(seg, OLD),
      "自己分段关着 / 老的 MODS（不带 self_split）：不报两边分段")
check("split_tts" in ids(cfg(provider_tts_settings__enable=True), NEW)
      and "split_tts" not in ids(cfg(provider_tts_settings__enable=True, provider_tts_settings__trigger_probability=0), NEW)
      and "split_tts" not in ids(cfg(provider_tts_settings__enable=True), OLD),
      "TTS 开着（概率 > 0）→ 建议：那几轮不自己分段；概率 0 / 自己分段关着不报")
t2 = [x for x in SC.check(cfg(t2i=True, t2i_word_threshold=30), NEW) if x["id"] == "split_t2i"]
check(t2 and t2[0]["level"] == "提示" and "超过 50 字" in t2[0]["now"],
      "文转图开着 → 提示（那几轮活人感自动不切，十.1；阈值最少按 50 算，跟 AstrBot 一样）", t2)
sp = [x for x in SC.check(cfg(platform_settings__reply_prefix="【小鱼】"), NEW) if x["id"] == "split_prefix"]
check(sp and "「【小鱼】」" in sp[0]["now"], "回复前缀填了 → 建议（前缀只会加在最后一段）", sp)
qn = [x for x in SC.check(cfg(), dict(NEW, quote_mode="smart")) if x["id"] == "quote_noop"]
check(qn and qn[0]["level"] == "建议" and "需要时才引用" in qn[0]["fix"] and "「还要调别的」选「分段和引用」" in qn[0]["where"]
      and qn[0]["ref"] == "plugin:send.quote_mode",
      "smart + AstrBot 引用回复关着 → 建议「活人感的引用现在不起作用」，改成「需要时才引用」", qn)
check("quote_noop" not in ids(cfg(platform_settings__reply_with_quote=True), dict(NEW, quote_mode="smart"))
      and "quote_noop" not in ids(cfg(), NEW) and "quote_noop" not in ids(cfg(), OLD)
      and "quote_noop" not in ids(cfg(), dict(NEW, quote_mode="smart", send_live=False)),
      "AstrBot 引用开着 / 选的是 always / 老的 MODS（不带 send_live）/ 发消息在让路：不报")
check("seg_off" in ids(cfg(), dict(OLD, typing_brake=True)) and "seg_off" not in ids(cfg(), dict(NEW, typing_brake=True))
      and "seg_off" in ids(cfg(), dict(NEW, typing_brake=True, self_split=False)),
      "seg_off（劝开 AstrBot 分段）只在自己分段关着时报；MODS 不带 self_split 当关（老用例照旧）")
check(SC.check(cfg(), OLD) == [x for x in SC.check(cfg(), OLD) if x["id"] not in new_ids], "不带新键的老 MODS：新规则一条都不出")


def astrbot_defaults():
    """装了 AstrBot 的话拿它真的默认配置（在临时目录里起子进程读：import astrbot.core 会在当前目录建 data/）"""
    if importlib.util.find_spec("astrbot") is None:
        return None
    code = "import json; from astrbot.core.config.default import DEFAULT_CONFIG as D; print(json.dumps(D, default=str))"
    try:
        with tempfile.TemporaryDirectory(prefix="alive-split-") as tmp:
            r = subprocess.run([sys.executable, "-c", code], cwd=tmp, env=dict(os.environ, ASTRBOT_ROOT=tmp),
                               capture_output=True, text=True, timeout=180)
        return json.loads([x for x in r.stdout.splitlines() if x.startswith("{")][-1])
    except Exception:  # noqa: BLE001
        return None


DEF = astrbot_defaults()
if DEF is None:
    print("  （没装 AstrBot：跳过「拿 AstrBot 真的默认配置对键名」）")
else:
    keys = sorted({k for r in new_ids for k in SC.RULES[r]["keys"]})
    miss = [k for k in keys if SC._get(DEF, k, "∅") == "∅"]
    check(not miss, f"新规则读的 {len(keys)} 个键（分段回复、TTS、文转图、回复前缀、引用回复）都在 AstrBot 默认配置里", miss)
    check(not set(new_ids) & set(ids(DEF, NEW)) and "quote_noop" in ids(DEF, dict(NEW, quote_mode="smart")),
          "AstrBot 真的默认配置 + 新装：新规则都不报；升级上来还是 smart 的：报「引用不起作用」", ids(DEF, NEW))

# ═══════════════ A7 兜底 cap_chars / 配置表 / 「哪里不对」 ═══════════════
print("\n[A7 群里一条最多几个字；配置表；「哪里不对」]")
TXT = "第一句话说完了。第二句话也说完了！第三句话还没说完呢，后面还有很多很多字"
new, gone = G.cap_chars(TXT, 20)
check(new == "第一句话说完了。第二句话也说完了！" and gone == len(TXT) - len(new), "超了：切到上限以内最后一个句末，后面的不要", (new, gone))
check(G.cap_chars(TXT, 0) == (TXT, 0) and G.cap_chars("短的。", 50) == ("短的。", 0), "0 = 不限；没超不动")
new, _ = G.cap_chars("没有句末只有逗号，一直说一直说，说个不停也不停下来歇一会儿真的是", 20)
check(new.endswith("…") and len(new) <= 21, "上限以内没有句末：切到逗号、补「…」", new)
new, _ = G.cap_chars("「引号里。有句号」" + "字" * 30, 22)
check("。" not in new or new.endswith("…"), "引号里的句号不算句末", new)
check(len(G.cap_chars("四" * 40, 5)[0]) == 21, "填太小（5）按 20 算（一个句末都没有：硬切在 20 个字、补「…」）", G.cap_chars("四" * 40, 5))
si, gi = SCHEMA["send"]["items"], SCHEMA["guard"]["items"]
want = {"self_split": ("bool", True), "split_max": ("int", 3), "trim_period": ("bool", True)}
bad = [k for k, (t, dv) in want.items() if not (si.get(k, {}).get("type") == t and si[k].get("default") == dv
                                                 and sd.DEFAULTS.get(k) == dv and 0 < len(si[k].get("hint", "")) <= 120)]
check(not bad and set(si) == set(sd.DEFAULTS), "发消息组新加 自己分段（开）/ 最多几条（3）/ 段尾句号（开）：配置表和 core/send.DEFAULTS 一致", bad)
check(si["split_max"].get("condition") == {"self_split": True} and si["split_max"].get("slider", {}).get("max") == 8,
      "「最多几条」只在自己分段开着时显示（同组 condition）、1～8 的滑块")
q = si["quote_mode"]
check(q["default"] == "always" and q["options"] == list(sd.QUOTE_MODES) == ["always", "smart", "off"]
      and q["labels"][0] == "需要时才引用" and len(q["subtitles"]) == 3 and "新装默认" in q["subtitles"][0],
      "引用默认「需要时才引用」（只影响新装；老配置存着 smart 不动）", q)
check(gi.get("group_max_chars", {}).get("default") == 0 and gi["group_max_chars"]["type"] == "int"
      and list(gi)[-3:] == ["wash_tool_send", "notify_admin", "notify_gap_min"],
      "兜底组新加「群里一条回复最多几个字」默认 0 = 不限（插在 B6 那三项前面，不挪老键）")
cut = next(e for e in doctor.FAQ if e["id"] == "cut")
check(10 <= len(doctor.FAQ) <= 13 and "一条一大段" in cut["symptom"] and "颜文字被拆开" in cut["symptom"]
      and {r for r, _ in cut["fix"]} >= {"send.self_split", "send.split_max", "astrbot:seg_both"}
      and "那是 AstrBot 的「分段回复」" not in next(e for e in doctor.FAQ if e["id"] == "one_by_one")["look"],
      "「哪里不对」：分段的三种毛病并进「话说到一半停了」那一行（表还是 10～13 条），一条一条回那行不再说分段是 AstrBot 的事")

# ═══════════════ B 真插件 + 假 AstrBot ═══════════════
sys.path.insert(0, str(d.parent))
try:
    main = importlib.import_module(f"{PKG}.main")
    Comp = importlib.import_module("astrbot.api.message_components")
    MER_MOD = importlib.import_module("astrbot.core.message.message_event_result")
except Exception as e:  # noqa: BLE001  没装 AstrBot：只跑 A
    print(f"\n（没装 AstrBot：B 段跳过 —— {e!r}）")
    done()
fk = main.fk
sm = importlib.import_module(f"{PKG}.modules.send_mod")
MER, RCT = MER_MOD.MessageEventResult, MER_MOD.ResultContentType
G1, G2 = "70201", "70202"
U1, U2, U3 = "30201", "30202", "30203"
BOT = "20021"
PID = "napcat"
DELAYS = []
_light, _pic = sm.light_delay, sm.pic_delay


def fake_light(i, seg, lead=0.0, uniform=None):
    DELAYS.append(("light", i, sd.chars(seg)))
    return 0.0


def fake_pic(i, uniform=None):
    DELAYS.append(("pic", i))
    return 0.0


sm.light_delay, sm.pic_delay = fake_light, fake_pic  # 测试里不真等（轻节奏本身在 A4 测过；这里只看调没调）


class FakeCtx:
    def __init__(self, conf=None):
        self.apis, self.stars, self.conf, self.tts = {}, [], conf or {}, None

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis[route.rsplit("/", 1)[-1]] = fn

    def get_all_stars(self):
        return list(self.stars)

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return self.conf

    async def get_using_tts_provider_async(self, umo=None):
        return self.tts


class FakeBot:
    def __init__(self, nick="小鱼本鱼"):
        self.calls, self.nick = [], nick

    async def call_action(self, action, **kw):
        self.calls.append((action, kw))
        if action == "get_login_info":
            if self.nick is None:
                raise RuntimeError("接口不通")
            return {"nickname": self.nick}
        return {}


class Ev:
    _mid = 0

    def __init__(self, gid, uid, name, text="在吗", at=True, bot=None):
        Ev._mid += 1
        self._g, self._u, self._n = gid, uid, name
        self.message_str = text
        self.is_at_or_wake_command = at or not gid
        self._extras = {}
        self._comps = [Comp.Plain(text=text)]
        self.message_obj = SimpleNamespace(message_id=f"m{Ev._mid}", raw_message={"post_type": "message"},
                                           message_str=text, message=self._comps, self_id=BOT)
        self.unified_msg_origin = f"{PID}:GroupMessage:{gid}" if gid else f"{PID}:FriendMessage:{uid}"
        self.created_at = time.time()
        self._stopped = False
        self._result = None
        self.sent = []
        self.bot = bot
        self.fail = None  # (组件) → 要抛的异常 / None
        self.after_send = None  # 每发出去一条之后调一下（测试在这里插「他又说了一句」）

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

    async def send(self, message):
        chain = list(message.chain)
        exc = self.fail(chain) if self.fail else None
        if exc is not None:
            raise exc
        self.sent.append(chain)
        if self.after_send:
            self.after_send(len(self.sent))


def P(text):
    return Comp.Plain(text=text)


def llm(*comps):
    return MER(chain=[P(c) if isinstance(c, str) else c for c in comps], result_content_type=RCT.LLM_RESULT)


def texts(chain):
    return "".join(c.text for c in chain if isinstance(c, Comp.Plain))


def kinds(chain):
    return [type(c).__name__ for c in chain]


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


def make(ctx=None, root=None, **groups):
    c = {"alive": {"preset": "custom", "enabled": True, "quiet_hours": []}, "gather": {}, "rhythm": {}, "budget": {},
         "guard": {"rescue_cooldown_sec": 0}, "send": {}, "compat": {}}
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    os.environ["ASTRBOT_ROOT"] = root or tempfile.mkdtemp(prefix="alive_split_")
    fk._HOOK_CACHE.clear()
    p = main.FatfishAlive(ctx or FakeCtx(), c)
    p.sp = False
    return p


async def astr_after(p, ev, conf=None):
    """AstrBot 在发送前钩子之后、RespondStage（不分段）做的：合并转发（QQ、超阈值）→ 回复时 @ / 引用回复（只对纯文字 / 图文）→
    event.send(整条) → after_message_sent（本插件 max-1 那个）。结果是空的：直接 return，after_message_sent 不来（跟 AstrBot 一样）"""
    ps = (conf if conf is not None else p.context.conf).get("platform_settings") or {}
    res = ev.get_result()
    if res is None or not res.chain:
        return False
    wc = sum(len(c.text) for c in res.chain if isinstance(c, Comp.Plain))
    if wc > int(ps.get("forward_threshold", 1500)):
        res.chain = [Comp.Node(uin=BOT, name="AstrBot", content=[*res.chain])]
    if all(isinstance(c, (Comp.Plain, Comp.Image)) for c in res.chain):
        if ps.get("reply_with_mention") and ev._g:
            res.chain.insert(0, Comp.At(qq=ev._u, name=ev._n))
            if len(res.chain) > 1 and isinstance(res.chain[1], Comp.Plain):
                res.chain[1].text = "\n" + res.chain[1].text
        if ps.get("reply_with_quote"):
            res.chain.insert(0, Comp.Reply(id=ev.message_obj.message_id))
    try:
        await ev.send(res.derive(res.chain))
    except Exception as e:  # noqa: BLE001  AstrBot 只打日志
        ev.set_extra("_test_send_error", e)
    await p.after_sent_first(ev)
    return True


async def round_(p, ev, *comps, conf=None):
    """一整轮：发送前（兜底 / 群聊节奏 / 上弦）→ 发送前最后一步（自己分段）→ AstrBot 后面的 → 发完"""
    ev.set_result(llm(*comps))
    await p.on_decorate(ev)
    await p.on_decorate_last(ev)
    await astr_after(p, ev, conf)
    return ev.get_result()


def heard(p, *evs):
    for e in evs:
        p.send.heard(e)


async def flow():
    # ═══════════════ 8 上弦卸弦 ═══════════════
    print("\n[8 上弦卸弦（send-19）：按结果上弦、卸之前先确认还是我们这层]")
    p = make(send={"self_split": False})
    ev = Ev(G1, U1, "阿木", "在吗")
    r1 = llm("第一个结果，调工具之前说的")
    ev.set_result(r1)
    p.send.arm(ev)
    st1, sh1 = ev.get_extra("alive_send"), ev.__dict__.get("send")
    check(st1 and st1["res"] is r1 and sh1 is st1["shell"], "上弦：st 里记着这一轮的结果对象和我们那层薄壳")
    p.send.arm(ev)
    check(ev.get_extra("alive_send") is st1 and ev.__dict__["send"] is sh1, "同一个结果再上一次弦：不重复包")
    st1["halted"] = "上一个结果被叫停了"  # 旧 st 的状态不该连累下一个结果
    r2 = llm("调完工具以后的最终回答")
    ev.set_result(r2)  # 第一个结果在 RespondStage 提前 return 了：after_message_sent 没来
    p.send.arm(ev)
    st2 = ev.get_extra("alive_send")
    check(st2 is not st1 and st2["res"] is r2 and ev.__dict__["send"] is st2["shell"] and st2["shell"].__defaults__[1] is not sh1,
          "同一个 event 来了第二个结果、第一个没触发 after_sent：先按旧的卸弦（我们那层在最外面 → 换回去）再重新上弦，不套两层")
    await ev.send(r2.derive(list(r2.chain)))
    check(len(ev.sent) == 1 and texts(ev.sent[0]) == "调完工具以后的最终回答", "旧 st 叫停过也不连累：新结果照发", ev.sent)
    await p.after_sent_first(ev)
    check("send" not in ev.__dict__ and ev.get_extra("alive_send") is None, "发完：卸得干干净净（event.send 回到原来的）")

    ev = Ev(G1, U1, "阿木", "在吗")
    r = llm("被包了一层的那一轮")
    ev.set_result(r)
    p.send.arm(ev)
    st, shell = ev.get_extra("alive_send"), ev.__dict__["send"]
    calls = []

    async def outer(message, _inner=shell):
        calls.append("outer")
        return await _inner(message)

    ev.send = outer  # 别的插件（AstrNa 这类）在外面又包了一层
    p.send.after_sent(ev)
    check(ev.__dict__.get("send") is outer and st["dead"] and ev.get_extra("alive_send") is None,
          "外面又被包了一层再卸：不动它那层（以前会把它那层弹掉），我们这层标成透传")
    st["halted"] = "老的叫停"
    await ev.send(r.derive([P("透传的这一句也照发。")]))
    check(calls == ["outer"] and texts(ev.sent[-1]) == "透传的这一句也照发。",
          "被标透传后：薄壳直接调原来的（不看刹车 / 叫停、不改字）", ev.sent[-1:])

    # AstrNa 那样：RespondStage 开头在外面包一层，after_message_sent（我们卸弦）之后它 finally 再把我们的旧薄壳装回去
    ev = Ev(G1, U1, "阿木", "在吗")
    r = llm("第一轮的回复内容")
    ev.set_result(r)
    p.send.arm(ev)
    old_shell = ev.__dict__["send"]
    orig_send = ev.send

    async def astrna(message, _o=orig_send):
        return await _o(message)

    ev.send = astrna
    await ev.send(r.derive(list(r.chain)))
    p.send.after_sent(ev)
    ev.send = orig_send  # AstrNa 的 finally：setattr 回它包之前的那个（我们的旧薄壳）
    check(ev.__dict__["send"] is old_shell and ev.get_extra("alive_send") is None, "AstrNa 的 finally 把我们的旧薄壳装回去了（已标透传）")
    r2 = llm("同一个事件后来的结果。")
    ev.set_result(r2)
    p.send.arm(ev)
    st3 = ev.get_extra("alive_send")
    n0 = len(ev.sent)
    await ev.send(r2.derive(list(r2.chain)))
    check(st3 and st3["shell"].__defaults__[1] is old_shell and len(ev.sent) == n0 + 1 and texts(ev.sent[-1]) == "同一个事件后来的结果",
          "后来的结果：新薄壳包着已透传的旧薄壳 → 只发一遍、只改一遍字（不再「两层薄壳、打字等两遍、旧的刹过车整条不发」）", ev.sent[-1:])
    await p.after_sent_first(ev)
    ev = Ev(G1, U1, "阿木", "在吗")
    ev.set_extra("alive_send", {"i": 1, "sent": ["老格式"], "dropped": [], "braked": None, "halted": None, "group": True,
                                "rnd": {"key": ev.unified_msg_origin, "uid": U1, "name": "阿木"}})
    try:
        p.send.after_sent(ev)
        ok = ev.get_extra("alive_send") is None
    except Exception as e:  # noqa: BLE001
        ok = e
    check(ok is True, "老格式的 st（没有薄壳那一项）：卸弦不出错", ok)
    await p.terminate()

    # ═══════════════ 9 自己分段走一遍 ═══════════════
    print("\n[9 自己分段：前几段自己发、最后一段交回 AstrBot、发完换回整段]")
    ctx = FakeCtx()
    p = make(ctx)
    check(p.send.conf("self_split") and p.send.conf("quote_mode") == "always", "新装（没有老存档）：自己分段开、引用 always")
    ev = Ev(G1, U1, "阿木", "小鱼你说说明天去哪")
    other = Ev(G1, U2, "小橙", "我也想知道")
    heard(p, ev, other)  # 找她的那条之后有别人说话：该挂引用
    TXT = "好呀我们明天一起去吧。顺便买点吃的回来，然后晚上看个电影。你觉得怎么样？"
    DELAYS.clear()
    res = await round_(p, ev, TXT)
    s = ev.sent
    check(len(s) == 2, f"一段 {sd.chars(TXT)} 个字的回话切成 2 条发（{len(s)} 条）", [texts(x) for x in s])
    check(isinstance(s[0][0], Comp.Reply) and str(s[0][0].id) == ev.message_obj.message_id and not any(isinstance(c, Comp.Reply) for c in s[1]),
          "引用 always（新装）：AstrBot 的「引用回复」关着也挂，而且只挂第一段", [kinds(x) for x in s])
    check(texts(s[0]) == "好呀我们明天一起去吧" and texts(s[1]).endswith("你觉得怎么样？"), "段尾的「。」去掉了（「？」留着）",
          [texts(x) for x in s])
    check(texts(res.chain) == TXT and not any(isinstance(c, Comp.Reply) for c in res.chain),
          "发完（after_message_sent，max-1）：result.chain 换回整段真发出去的原文 —— 别的插件在发完那一步读到的是整段", kinds(res.chain))
    td = p.send.daily.today()
    check(td["split"] == 1 and td["split_segs"] == 2 and td["quote_added"] == 1 and td["trimmed"] >= 1,
          "今天的数：自己分段 1 轮、2 段；加了引用；去了句号", {k: td[k] for k in ("split", "split_segs", "quote_added", "trimmed")})
    check([x[:2] for x in DELAYS] == [("light", 0), ("light", 1)], "没开打字节奏：用轻节奏（第一段扣掉想过的时间、第二段按字数）", DELAYS)
    check(ev.get_extra("alive_send") is None and "send" not in ev.__dict__, "发完卸弦")

    # 组件归位
    ev = Ev(G1, U1, "阿木", "小鱼看看这个")
    face = Comp.Face(id=14)
    await round_(p, ev, "好的呀我知道这个了。", face, "然后我们明天再一起去看看吧，顺便吃个饭。")
    check(len(ev.sent) == 2 and any(isinstance(c, Comp.Face) for c in ev.sent[0]) and not any(isinstance(c, Comp.Face) for c in ev.sent[1]),
          "字 + 小黄脸 + 字：小黄脸嵌在它所在那句里（跟第一段一起）", [kinds(x) for x in ev.sent])
    ev = Ev(G1, U1, "阿木", "小鱼来个表情包")
    img = Comp.Image.fromURL("https://example.com/a.png")
    DELAYS.clear()
    res = await round_(p, ev, "这个表情包送给你，看看喜不喜欢。", img, "我觉得挺可爱的")
    check([kinds(x)[-1] for x in ev.sent] == ["Plain", "Image", "Plain"] and kinds(ev.sent[1]) == ["Image"],
          "字 + 表情包图 + 字：图单独一条、放在它前面那句之后", [kinds(x) for x in ev.sent])
    check(("pic", 1) in DELAYS, "单独一条的图：按「找图」等（不按字数）", DELAYS)
    check(kinds(res.chain) == ["Plain", "Image", "Plain"] and texts(res.chain) == "这个表情包送给你，看看喜不喜欢。我觉得挺可爱的",
          "发完换回的整段里图也在原来的位置", kinds(res.chain))
    ev = Ev(G1, U1, "阿木", "小鱼谁知道")
    at = Comp.At(qq=U3, name="小李")
    await round_(p, ev, "你问问", at, "，他应该知道这件事情的。我也不太清楚具体怎么弄的")
    check(len(ev.sent) == 2 and any(isinstance(c, Comp.At) for c in ev.sent[0]) and not any(isinstance(c, Comp.At) for c in ev.sent[1]),
          "@ 在中间：跟着它后面那段字", [kinds(x) for x in ev.sent])
    ev = Ev(G1, U1, "阿木", "小鱼你好")
    await round_(p, ev, Comp.At(qq=U3, name="小李"), " 你好呀，今天的作业做完了吗。没做完的话我们一起做吧，我可以帮你")
    first = [c for c in ev.sent[0] if not isinstance(c, Comp.Reply)]
    check(isinstance(first[0], Comp.At) and not any(isinstance(c, Comp.At) for c in ev.sent[1]), "开头的 @ 留在第一段（引用在它前面）",
          [kinds(x) for x in ev.sent])
    ev = Ev(G1, U1, "阿木", "小鱼看这条")
    heard(p, ev, Ev(G1, U2, "小橙", "插一句"))
    await round_(p, ev, Comp.Reply(id=ev.message_obj.message_id), "好呀我们明天一起去吧。顺便买点吃的回来，然后晚上看电影吧")
    reps = [sum(isinstance(c, Comp.Reply) for c in x) for x in ev.sent]
    check(reps == [1, 0], "别的插件先插了引用：只在第一段、只挂一个（照引用规则换成找她的那条）", reps)
    await p.terminate()

    # 引用 smart：看 AstrBot 的「引用回复」配置；AstrBot 插在最后一段的去掉
    for on in (True, False):
        ctx = FakeCtx({"platform_settings": {"reply_with_quote": on}})
        p = make(ctx, send={"quote_mode": "smart"})
        ev = Ev(G1, U1, "阿木", "小鱼说说")
        heard(p, ev, Ev(G1, U2, "小橙", "我也听听"))
        await round_(p, ev, "好呀我们明天一起去吧。顺便买点吃的回来，然后晚上看电影吧")
        reps = [sum(isinstance(c, Comp.Reply) for c in x) for x in ev.sent]
        if on:
            check(reps == [1, 0], "smart + AstrBot「引用回复」开着：第一段挂引用（找她的那条），AstrBot 插在最后一段上的去掉", reps)
        else:
            check(reps == [0, 0], "smart + AstrBot「引用回复」关着：不挂（跟以前一样；自检会报「引用不起作用」）", reps)
        check(p.send.snapshot()["quote_noop"] is (not on), "面板：smart 而 AstrBot 的「引用回复」关着时写「实际不起作用」", on)
        await p.terminate()
    # 回复时 @：挪到第一段
    ctx = FakeCtx({"platform_settings": {"reply_with_mention": True}})
    p = make(ctx, send={"quote_mode": "off"})
    ev = Ev(G1, U1, "阿木", "小鱼说说")
    await round_(p, ev, "好呀我们明天一起去吧。顺便买点吃的回来，然后晚上看电影吧")
    a0 = [c for c in ev.sent[0] if isinstance(c, Comp.At)]
    check(len(ev.sent) == 2 and a0 and str(a0[0].qq) == U1 and texts(ev.sent[0]).startswith("\n")
          and not any(isinstance(c, Comp.At) for c in ev.sent[1]) and not texts(ev.sent[1]).startswith("\n"),
          "开了「回复时 @」：AstrBot 本来插在最后一段的 @ 挪到第一段（连同它补的换行），最后一段不再 @", [kinds(x) for x in ev.sent])
    ev = Ev(G1, U1, "阿木", "小鱼看看")
    await round_(p, ev, "好的呀我知道这个了。", Comp.Face(id=14), "然后我们明天再一起去看看吧，顺便吃个饭。")
    check(len(ev.sent) == 2 and not any(isinstance(c, Comp.At) for x in ev.sent for c in x),
          "整条带小黄脸（AstrBot 本来不给它加 @）：第一段不加，AstrBot 加在只剩字的最后一段上的 @ 也去掉", [kinds(x) for x in ev.sent])
    await p.terminate()
    ctx = FakeCtx({"platform_settings": {"reply_with_quote": True}})
    p = make(ctx, send={"quote_mode": "off"})
    ev = Ev(G1, U1, "阿木", "小鱼说说")
    await round_(p, ev, "好呀我们明天一起去吧。顺便买点吃的回来，然后晚上看电影吧")
    reps = [[str(c.id) for c in x if isinstance(c, Comp.Reply)] for x in ev.sent]
    check(reps == [[ev.message_obj.message_id], []],
          "「不管」（完全照 AstrBot）+ AstrBot「引用回复」开着：AstrBot 的引用照它自己分段的样子挂在第一段（不是丢了、也不落在最后一段）", reps)
    await p.terminate()

    # 叫停 / /stop / 刹车 中途停；对话记录用去句号之前的原文对
    try:
        fu = importlib.import_module("astrbot.core.pipeline.process_stage.follow_up")
        runners = getattr(fu, "_ACTIVE_AGENT_RUNNERS", None)
    except Exception:  # noqa: BLE001
        runners = None
    ctx = FakeCtx()
    p = make(ctx, send={"quote_mode": "off"})
    S1 = "第一件事是这样的我刚才已经仔细地想过了很久很久真的都说完了。"
    T3 = S1 + "第二件事也挺重要的你一定要认真地听我慢慢地一句一句说完它。第三件事就是最后一件事了我们明天再找个时间好好聊聊吧"
    check(len(sd.split_text(T3, 3)) == 3, "（这一段切成 3 条）", sd.split_text(T3, 3))
    ev = Ev(G1, U1, "阿木", "小鱼说三件事")
    msgs = None
    if isinstance(runners, dict):
        msgs = [SimpleNamespace(role="user", content="小鱼说三件事"), SimpleNamespace(role="assistant", content=T3)]
        runners[ev.unified_msg_origin] = SimpleNamespace(run_context=SimpleNamespace(context=SimpleNamespace(event=ev), messages=msgs))

    def say_stop(n):
        if n == 1:
            p.send.ears.heard(ev.unified_msg_origin, U1, "算了不用说了", t=time.time() + 1)

    ev.after_send = say_stop
    try:
        res = await round_(p, ev, T3)
    finally:
        if isinstance(runners, dict):
            runners.pop(ev.unified_msg_origin, None)
    st_d = p.send.daily.today()
    check(len(ev.sent) == 1 and texts(ev.sent[0]) == S1[:-1] and st_d["halted"] == 1 and st_d["halt_segs"] == 2,
          "发完第一段他说「算了」：剩下两段（包括交回 AstrBot 的最后一段）都不发", ([texts(x) for x in ev.sent], st_d["halt_segs"]))
    check(texts(res.chain) == S1, "发完换回的 result.chain 只到发出去的那段（原文，带句号）", texts(res.chain))
    if msgs is not None:
        check(msgs[1].content == S1,
              "对话记录：只留发出去的那段，kept_text 拿去句号之前的原文对（「。」留着、对得上）", msgs[1].content)
    else:
        print("  （这个 AstrBot 没有 _ACTIVE_AGENT_RUNNERS（4.30）：跳过改对话记录那一项）")
    p.send.ears.stops.clear()  # 上一轮的「算了」（测试里记在「1 秒以后」）别带到下一轮
    ev = Ev(G1, U1, "阿木", "小鱼再说三件事")

    def stop_cmd(n, _ev=ev):
        if n == 1:
            _ev.set_extra("agent_stop_requested", True)

    ev.after_send = stop_cmd
    await round_(p, ev, "这一回第一件事是这样的。第二件事也挺重要的你听我说。第三件事就是最后一件事了吧")
    check(len(ev.sent) == 1 and p.send.daily.today()["halt_stop"] == 1, "发完第一段他用了 /stop：剩下的不发（记 halt_stop）",
          [texts(x) for x in ev.sent])
    ev = Ev(G1, U1, "阿木", "小鱼说吧")
    ev.set_extra("agent_stop_requested", True)  # AstrBot 停下来之前生成的那部分：它本来就要发
    await round_(p, ev, "停之前生成好的第一句话。还有第二句话也生成好了。第三句话也在这里")
    check(len(ev.sent) == 2 and p.send.daily.today()["halt_stop"] == 1,
          "上弦时就已经是 /stop 过的（AstrBot 停下来之前生成的那部分）：照发，不当成又叫停", len(ev.sent))
    await p.terminate()
    p = make(FakeCtx(), send={"quote_mode": "off", "typing_brake": True})
    ev = Ev(G1, U1, "阿木", "小鱼说说")

    def more(n, _ev=ev):
        if n == 1:
            p.send.ears.heard(_ev.unified_msg_origin, U1, "对了还有那个报名表怎么填", woke=True, t=time.time() + 1)

    ev.after_send = more
    await round_(p, ev, "报名的事情是这样的你听好。第一步先去官网注册一个账号。第二步再填表交上去就行")
    check(len(ev.sent) == 1 and p.send.daily.today()["braked"] == 1, "开了打字刹车：发完第一段他又问了一句正经的 → 刹车，剩下的下一轮一起回",
          [texts(x) for x in ev.sent])
    await p.terminate()

    # ═══════════════ 10 不接管 ═══════════════
    print("\n[10 不接管（照 AstrBot 原来的样子发一整条）]")
    TX = "好呀我们明天一起去吧。顺便买点吃的回来，然后晚上看电影吧。看完电影再去吃个夜宵，吃完了再慢慢走回家，你觉得怎么样"
    check(len(TX) + 2 > 50 and len(sd.split_text(TX, 3)) >= 2, "（这一段超过文转图的最小阈值 50 字、能切）")
    for label, conf, extra, why in (
        ("AstrBot 的「分段回复」开着", {"platform_settings": {"segmented_reply": {"enable": True, "only_llm_result": True}}}, None, "astr_seg"),
        ("填了「回复时的文本前缀」", {"platform_settings": {"reply_prefix": "【小鱼】"}}, None, "prefix"),
        ("TTS 会对这一轮生效", {"provider_tts_settings": {"enable": True, "trigger_probability": 1.0}}, "tts", "tts"),
        ("文转图超过阈值", {"t2i": True, "t2i_word_threshold": 20}, None, "t2i"),
        ("开着「显示思考内容」、这一轮有思考", {"provider_settings": {"display_reasoning_text": True}}, "reason", "reasoning"),
    ):
        ctx = FakeCtx(conf)
        if extra == "tts":
            ctx.tts = SimpleNamespace(id="tts-1")
        p = make(ctx, send={"quote_mode": "off"})
        ev = Ev(G1, U1, "阿木", "小鱼")
        if extra == "reason":
            ev.set_extra("_llm_reasoning_content", "想了想")
        n0 = len(CAP.lines)
        await round_(p, ev, TX)
        logged = [x for x in CAP.lines[n0:] if "这一轮不自己分段" in x]
        check(len(ev.sent) == 1 and p.send.daily.today()["split_skip"] == 1 and logged and sm.SKIP_WHY[why][:8] in logged[0],
              f"{label}：不自己分段（整条交给 AstrBot），日志说为什么（一天一次）", ([texts(x) for x in ev.sent], logged))
        await p.terminate()
    ctx = FakeCtx({"provider_tts_settings": {"enable": True, "trigger_probability": 1.0}, "t2i": True, "t2i_word_threshold": 200})
    p = make(ctx, send={"quote_mode": "off"})
    ev = Ev(G1, U1, "阿木", "小鱼")
    await round_(p, ev, TX)
    check(len(ev.sent) >= 2, "TTS 开着但这个会话没有 TTS 模型、文转图开着但没超阈值：照切", len(ev.sent))
    ev = Ev(G1, U1, "阿木", "小鱼")
    await round_(p, ev, "好呀那就这样吧。")
    check(len(ev.sent) == 1 and not p.send.daily.today()["split_skip"], "太短（少于 25 字）：不切、也不算「没接管」")
    await p.terminate()
    for label, st_, want in (
        ("对话分段 Pro", star("astrbot_plugin_splitter", "对话分段Pro"), "send"),
        ("输出增强", star("astrbot_plugin_outputpro", "输出增强"), "pace"),
        ("智能分段", star("astrbot_plugin_smart_segmentation", "智能分段"), "stop"),
    ):
        ctx = FakeCtx()
        ctx.stars = [st_]
        p = make(ctx, send={"quote_mode": "off", "typing_human": True, "typing_brake": True, "typing_max_sec": 0.6})
        p._yield_at = 0
        ev = Ev(G1, U1, "阿木", "小鱼")
        ev.set_result(llm(TX))
        await p.on_decorate(ev)
        st = ev.get_extra("alive_send")
        if want == "send":
            check(st is None and "send" not in ev.__dict__, f"装了{label}：发消息整块让路（不上弦）")
        elif want == "pace":
            check(st and not st["split_on"] and not st["typing"] and st["brake"] and st["halt"],
                  f"装了{label}：只让打字节奏和自己分段（刹车 / 叫停照常）", st and {k: st[k] for k in ("split_on", "typing", "brake", "halt")})
        else:
            check(st and not st["split_on"] and st["typing"] and not st["brake"] and not st["halt"] and not st["stop_ok"],
                  f"装了{label}：刹车 / 叫停 / /stop 让路（它补发的拦不住），自己分段也让；打字节奏照常",
                  st and {k: st[k] for k in ("split_on", "typing", "brake", "halt")})
        await p.on_decorate_last(ev)
        await astr_after(p, ev)
        check(len(ev.sent) == 1, f"装了{label}：活人感不自己分段（免得切两遍）")
        await p.terminate()
    ctx = FakeCtx()
    ctx.stars = [star("astrbot_plugin_outputpro", "输出增强")]
    p = make(ctx, send={"quote_mode": "off"}, compat={"force_send": True})
    p._yield_at = 0
    ev = Ev(G1, U1, "阿木", "小鱼")
    await round_(p, ev, TX)
    check(len(ev.sent) >= 2, "「强制开发消息」：装了输出增强也照样自己分段")
    await p.terminate()

    # ═══════════════ 11 合并转发 ═══════════════
    print("\n[11 合并转发：节点名换成她自己的；明确发不出去 → 拆成普通消息（只降一次）]")

    def long2(tag):  # 每句不一样（一样的句子兜底会折成一遍）
        return "".join(f"{tag}第{i}句话我们慢慢地说下去。" for i in range(8))

    conf = {"platform_settings": {"forward_threshold": 60}}
    p = make(FakeCtx(conf), send={"quote_mode": "off"})
    p.rhythm.cards[(BOT, G1)] = "小鱼的群名片"
    ev = Ev(G1, U1, "阿木", "小鱼讲讲")
    await round_(p, ev, long2("甲"))
    node = ev.sent[0][0] if ev.sent else None
    check(len(ev.sent) == 1 and isinstance(node, Comp.Node) and node.name == "小鱼的群名片" and p.send.daily.today()["renamed"] == 1,
          "超过合并转发阈值：不自己分段（交给 AstrBot 包成合并转发），节点名「AstrBot」换成群聊节奏记下的群名片",
          [kinds(x) for x in ev.sent] + [getattr(node, "name", None)])
    bot = FakeBot("小鱼本鱼")
    ev = Ev(G2, U1, "阿木", "小鱼讲讲", bot=bot)
    await round_(p, ev, long2("乙"))
    check(ev.sent and ev.sent[0][0].name == "小鱼本鱼" and [a for a, _ in bot.calls] == ["get_login_info"],
          "这个群没缓存群名片：get_login_info 问一次 QQ 昵称", bot.calls)
    ev = Ev(G2, U1, "阿木", "小鱼再讲讲", bot=bot)
    await round_(p, ev, long2("丙"))
    check(ev.sent and ev.sent[0][0].name == "小鱼本鱼" and len(bot.calls) == 1, "问过就记下（一个号只问一次）")
    await p.terminate()
    p = make(FakeCtx(conf), send={"quote_mode": "off"})
    ev = Ev(G2, U1, "阿木", "小鱼讲讲", bot=FakeBot(None))
    await round_(p, ev, long2("丁"))
    check(ev.sent and ev.sent[0][0].name == "AstrBot", "问不到昵称：节点名照旧（不影响发）")
    ev = Ev(G1, U1, "阿木", "小鱼讲讲")
    ev.fail = lambda chain: ActionFailed({"status": "failed", "retcode": 1200}) if any(isinstance(c, Comp.Node) for c in chain) else None
    n0 = len(CAP.lines)
    res = await round_(p, ev, long2("戊"))
    check(len(ev.sent) >= 2 and not any(isinstance(c, Comp.Node) for x in ev.sent for c in x) and len(ev.sent) <= sd.FWD_FALLBACK_MAX
          and p.send.daily.today()["fwd_fallback"] == 1 and ev.get_extra("_test_send_error") is None,
          f"合并转发 QQ 回了失败（retcode 1200）：拆成 {len(ev.sent)} 条普通消息发出去（最多 5 条），不往外抛", [texts(x)[:12] for x in ev.sent])
    check("".join(texts(x) for x in ev.sent).replace("\n", "") == long2("戊"),
          "拆开发的拼起来就是原来那段（一个字不少）")
    check(any("合并转发发不出去" in x and "retcode 1200" in x for x in CAP.lines[n0:]), "日志写一笔（retcode）")
    st = {"braked": None, "halted": None, "typing": False, "fwd_done": True, "stop_ok": True}
    msg = res.derive([Comp.Node(uin=BOT, name="AstrBot", content=[P("又一条合并转发")])])
    try:
        await p.send._deliver(ev, ev.send, st, msg)
        raised = None
    except Exception as e:  # noqa: BLE001
        raised = e
    check(isinstance(raised, ActionFailed), "这一轮已经降过一次：再失败就照旧抛给 AstrBot（不重复降级）", raised)
    for label, exc in (("超时", asyncio.TimeoutError()), ("网络错", NetworkError("断了"))):
        ev = Ev(G1, U1, "阿木", "小鱼讲讲")
        ev.fail = lambda chain, _e=exc: _e if any(isinstance(c, Comp.Node) for c in chain) else None
        await round_(p, ev, long2(label))
        check(not ev.sent and isinstance(ev.get_extra("_test_send_error"), type(exc)) and p.send.daily.today()["fwd_fallback"] == 1,
              f"{label}（可能其实已经发出去了）：不降级，照旧抛给 AstrBot", ev.get_extra("_test_send_error"))
    ev = Ev(G1, U1, "阿木", "小鱼")
    ev.fail = lambda chain: ActionFailed({"status": "failed", "retcode": 1200})
    await round_(p, ev, "好的。")
    check(not ev.sent and isinstance(ev.get_extra("_test_send_error"), ActionFailed), "不是合并转发的发送失败：照旧抛（不归这里管）")
    await p.terminate()

    # ═══════════════ 12 撤回 / 升级 / 群里最多几个字 ═══════════════
    print("\n[12 引用目标撤回了不挂；升级标记；群里一条最多几个字]")
    p = make(FakeCtx())
    key = f"{PID}:GroupMessage:{G1}"
    ev = Ev(G1, U1, "阿木", "小鱼你说")
    heard(p, ev)
    p.send.asks.add(key, -1, U2, "小李子", "b9")  # 小李子也在等她回，找她的那条是 b9
    p.send.timeline[key].append((time.time(), U2, "b9"))
    p.send.ears.recall(key, "b9")  # 可小李子把那条撤回了
    await round_(p, ev, "小李子你说的那个我看了，挺好的。明天我们一起去试试看吧，叫上大家")
    check(ev.sent and not any(isinstance(c, Comp.Reply) for x in ev.sent for c in x),
          "她提到小李子、本来该引用他那条，可那条已经撤回了：不挂（不然 QQ 上是个空引用）", [kinds(x) for x in ev.sent])
    ev = Ev(G1, U1, "阿木", "小鱼你说")
    heard(p, ev)
    p.send.asks.add(key, -2, U3, "大橙子", "b10")
    p.send.timeline[key].append((time.time(), U3, "b10"))
    await round_(p, ev, "大橙子你说的那个我又看了一遍。明天我们就一起去试试看吧，叫上大家一起")
    reps = [str(c.id) for x in ev.sent for c in x if isinstance(c, Comp.Reply)]
    check(reps == ["b10"], "没撤回：照常引用他那条", reps)
    meta = p.store.data.get("meta") or {}
    check(meta.get("self_split_checked") == main.VERSION and meta.get("self_split_off") is False and p.config["send"].get("self_split", True),
          "新装：存档打上标记，自己分段照默认开着", meta)
    root = os.environ["ASTRBOT_ROOT"]
    data_dir = p.data_dir
    await p.terminate()
    stj = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))
    stj["meta"].pop("self_split_checked", None)
    stj["meta"].pop("self_split_off", None)  # 装成上一个版本留下的存档
    (data_dir / "state.json").write_text(json.dumps(stj, ensure_ascii=False), encoding="utf-8")

    class Cfg(dict):
        saved = 0

        def save_config(self):
            Cfg.saved += 1

    def cfg_of(**send):
        c = Cfg({"alive": {"preset": "custom", "enabled": True, "quiet_hours": []}, "gather": {}, "rhythm": {}, "budget": {},
                 "guard": {}, "send": dict(send), "compat": {}})
        return c

    os.environ["ASTRBOT_ROOT"] = root
    n0 = len(CAP.lines)
    up = main.FatfishAlive(FakeCtx(), cfg_of(self_split=True))
    up.sp = False
    m2 = up.store.data.get("meta") or {}
    check(up.config["send"]["self_split"] is False and Cfg.saved == 1 and m2.get("self_split_off") is True,
          "升级上来（以前就有存档）：第一次加载把自己分段写成关、存一次配置、存档打标记", (up.config["send"], Cfg.saved, m2))
    tip = [x for x in CAP.lines[n0:] if "[发消息] 升级" in x]
    check(tip and "分段回复" in tip[0] and "再点保存会把这一项盖回默认" in tip[0], "日志提示一次：可以打开，打开后建议关 AstrBot 的分段回复；WebUI 旧页面再保存会盖回去", tip)
    check(up.snapshot()["send"]["split_note"] and "分段回复" in up.snapshot()["send"]["split_note"], "面板也提示（自己分段还关着时）")
    await up.terminate()
    os.environ["ASTRBOT_ROOT"] = root
    again = main.FatfishAlive(FakeCtx(), cfg_of(self_split=True))  # 他后来自己打开了
    again.sp = False
    check(again.config["send"]["self_split"] is True and Cfg.saved == 1 and not again.snapshot()["send"]["split_note"],
          "第二次加载：不再写（他自己打开了就开着），面板也不再提示")
    await again.terminate()
    p = make(FakeCtx(), guard={"group_max_chars": 30}, send={"self_split": False, "quote_mode": "off"})
    ev = Ev(G1, U1, "阿木", "小鱼")
    res = await round_(p, ev, "第一句话说完了。第二句话也说完了！第三句话还没说完呢，后面还有很多很多很多的字")
    check(texts(ev.sent[0]) == "第一句话说完了。第二句话也说完了！" and p.guard.today().get("capped") == 1,
          "群里一条超过 group_max_chars（30）：切到上限以内最后一个句末，后面的不发", [texts(x) for x in ev.sent])
    pv = Ev("", U1, "阿木", "在吗")
    await round_(p, pv, "第一句话说完了。第二句话也说完了！第三句话还没说完呢，后面还有很多很多很多的字")
    check(len(texts(pv.sent[0])) > 30, "私聊不管")
    await p.terminate()
    p = make(FakeCtx(), send={"self_split": False, "quote_mode": "off"})
    ev = Ev(G1, U1, "阿木", "小鱼")
    await round_(p, ev, "这一段字数超过三十个也不会被切掉，因为默认是零也就是不限的意思。")
    check(len(texts(ev.sent[0])) > 30 and not p.guard.today().get("capped"), "默认 0 = 不限")
    await p.terminate()
    main._LIVE = None


asyncio.run(flow())

# ═══════════════ 13 源码 ═══════════════
print("\n[13 源码：钩子和优先级、保留的几处、core 不引 fishkit]")
ms = (d / "main.py").read_text(encoding="utf-8")
smsrc = (d / "modules" / "send_mod.py").read_text(encoding="utf-8")
last = ms.split("async def on_decorate_last(", 1)[-1].split("\n    @", 1)[0]
check("SPLIT_PRIORITY = -sys.maxsize + 200" in ms and "@filter.on_decorating_result(priority=SPLIT_PRIORITY)" in ms
      and "self.send.split_send(event)" in last and "self._hook_ok(event)" in last,
      "main：发送前最后一个钩子（-sys.maxsize+200）里自己分段，开头问 hook_allows")
check("self._migrate_preset()" in ms and "self._migrate_preset()  # 要在搬旧配置之后：搬进来的也算「以前改过的」\n        self._migrate_split()" in ms,
      "升级标记紧跟在档位的升级检查后面（照 _migrate_preset 的先例只写一次配置）")
check('self.ears.halt_why(st["rnd"])' in smsrc and "_no_save = True" in smsrc and "fatfish_mids" in smsrc,
      "send_mod 里每段之前看叫停、一段都没发就整轮不存、攒一攒记下的那几条照旧（test_alive 看的那几处）")
check("cur is shell" in smsrc and 'st["dead"] = True' in smsrc and '_st.get("dead")' in smsrc,
      "卸弦先确认还是我们这层（is 比较），不是就标透传；薄壳开头看透传标记")
core_imp = [f.name for f in (d / "core").glob("*.py")
            if re.search(r"^\s*(from|import)\s+(\.\.|\S*fishkit|\S*modules)", f.read_text(encoding="utf-8"), re.M)]
check(not core_imp, "core/*.py 不引 fishkit、不引 modules", core_imp)
ALOG.removeHandler(CAP)
six = [(f.name, m.group(0)[:2] + "…") for f in [Path(__file__), d / "core" / "send.py", d / "modules" / "send_mod.py"]
       for m in re.finditer(r"\d{6,}", f.read_text(encoding="utf-8"))]
check(not six, "这个文件和改过的 send 两个文件里没有 6 位以上的连续数字", six)
done()
