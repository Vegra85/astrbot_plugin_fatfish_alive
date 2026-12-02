#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群聊节奏 B7「该不该接」的单元测试：python tests/test_rhythm2.py [插件目录 默认上一层]
（alive-rhythm-01 / -02 / -03 / -04 / -09 / -11、alive-ux-01）

A 只加载 core/rhythm.py（按文件单独加载，不用装 AstrBot）：
  1 接话 check 的结果多一个 .other（开头叫别人 / 别人刚 @ 了他 / 跟别人的话更像）、.ack（整句应一声）；照旧能拆成三个
  2 「好的谢谢 / 哈哈 / 收到」不接；它上一句在问 / 在提议（？/ 吗 / 要不要 / 好不好）时「好的」照算；「好了睡了」连着说的收尾也认（is_closing 不动）
  3 chat_veto：开头叫别人、别人刚 @ 他、一来一回、跟别人的话更像、整句应一声 → 否掉；普通闲聊不否；三个开关照旧管
  4 句中叫它名字：named / called_kind / Followup.called（窗口外也算、开头叫别人不算、20 秒点名冷却、@ / 引用别人只按 follow、
    名字在称呼的位置 +「你」/ 在问 → direct、轮数上限 / 收尾句照旧、开关）
  5 私聊收尾 closing_loop：它上一句强收尾（30 分钟内、不带问句）/ 他连着道别、这句整句只有收尾 / 致谢 / 应一声 → 不回；带问号照回；晚安循环第二轮不回
  6 rhythm.live：Rhythm / Followup 的 dump_live / load_live（按时间丢过期、在线过了点算收尾冷却、人用 key 不存原文、轮数按 key 认回来）
  7 新提示段只写事实（快照 + 禁用词 + 不放号码）；RESET_FLAG 等常量
B 真 main.FatfishAlive + 假 AstrBot（要装 AstrBot；每节一个新的临时 ASTRBOT_ROOT）：
  1 接话判了「在跟别人说」不再掉进挑着接（挑着接的概率 1 也不接）；普通闲聊照挑；挑着接掷中的进「最近的接话判断」（kind=chat）
  2 在线、窗口外：开头叫别人 / 一来一回 / 整句应一声 → 否掉；否掉的每群每分钟最多记 1 条、理由打码
  3 句中叫名字：窗口外也接（follow / direct）、窗口里照旧走接话、@ / 引用别人只按 follow（提示写事实）、开头叫别人不算、20 秒冷却、
    免打扰 / 别家 AI / 轮数上限照旧不接、开关关了不接；今天的数记 named
  4 私聊互道晚安：第二轮不回（替天使之心收口、记数、日志不带原文）；带问号照回；开关关了照回；on_waiting 里的顺序
  5 只 @ 一下：记 (群, 人)；他下一句当成 @ 了它（提示写「N 秒前单独 @ 了你一下」、不标 fatfish_kind）；别人的话不受影响；只认下一句；
    过期 / @ 别人 / 指令不算；免打扰时按「被 @」算
  6 /reset：carry、这个群的 buf、接话窗口、只 @ 的记忆、私聊上一句都清；回执不算她说过话；轮数留着；拿装好的 AstrBot 源码文本对标记名还在
  7 rhythm.live 真存进 state.json、新实例载回来（在线 / 收尾冷却 / 每小时句数 / 轮数）；存档里没有 QQ 号、没有原话
  8 自检 empty_wait 经 main 的 _sc_mods：群聊节奏在干活才报、让路时不报；inner 从 rhythm 引（同一个对象，行为不变）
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

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_r2_root_"))
d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
PKG = d.name
spec = importlib.util.spec_from_file_location("rhythm_core_b7", d / "core" / "rhythm.py")
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)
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
A, B, C, D = "30071", "30072", "30073", "30074"
BAN = ("你可以说", "比如说", "语气", "口吻", "卖萌", "撒娇", "记得要", "自然")


def user(uid, name, text, ts, **kw):
    return {"role": "user", "uid": uid, "name": name, "text": text, "ts": ts, **kw}


def conf(**kw):
    return rc.Conf(dict(kw))


# ═══════════════ A1 check 多返回「在跟别人说」═══════════════
print("[A1 接话 check：多返回「在跟别人说」（.other）/「只是应一声」（.ack），照旧能拆成三个]")
fx = rc.Followup(conf(topic_overlap=False))
fx.note_turn("g", "收到第3句", [A], t0=T - 12, sent=T - 10)
r = fx.check("g", A, "老王", "小李你来段语音吧", T, [user(B, "小李", "我也在", T - 30)])
v, why, s = r
check(isinstance(r, tuple) and len(r) == 3 and v == "no" and r.other is True and not r.ack and "开头叫的是「小李」" in why,
      "开头叫的是群里别人 → 不接，.other = 在跟别人说（结果照旧能拆成 结论 / 原因 / 分数）", (tuple(r), r.other))
r = fx.check("g", A, "老王", "来啊你说呢", T, [user(C, "阿珍", "@老王 你来不来", T - 3)])
check(r.other and "别人刚 @ 了他" in r[1], "别人刚 @ 了他 → .other", (tuple(r), r.other))
r = fx.check("g", A, "老王", "你已经说过好几遍修好再说了", T, [user(B, "小李", "修吧，弄好再说", T - 6)])
check(r.other and r[0] == "ask" and "多半在回他" in r[1], "跟别人刚说的话更像 → .other（结论是拿不准也带着）", (tuple(r), r.other))
r = fx.check("g", A, "老王", "你刚才说的啥意思", T, [])
check(r[0] == "yes" and not r.other and not r.ack, "正常接它的话：不算在跟别人说", (tuple(r), r.other))
r = rc.Followup(conf()).check("g", A, "老王", "你好", T, [])
check(tuple(r) == ("no", "", 0.0) and not r.other, "它还没在这个群说过话：照旧 (no, \"\", 0)", tuple(r))

# ═══════════════ A2 应一声 / 连着说的收尾 ═══════════════
print("\n[A2 「好的谢谢 / 哈哈 / 收到」不接；它在问 / 在提议时「好的」照算；「好了睡了」连着说的收尾]")
fa = rc.Followup(conf())
fa.note_turn("g", "火锅店九点关门", [A], t0=T - 12, sent=T - 10)
for t in ("好的谢谢", "哈哈", "收到", "嗯嗯", "好的谢谢！", "哈哈哈 草"):
    r = fa.check("g", A, "老王", t, T, [])
    check(r[0] == "no" and "只是应一声" in r[1] and r.ack, f"它刚回的人 30 秒内说「{t}」：不接（理由「只是应一声」）", tuple(r))
for t in ("好的？", "好呀", "好的我这就去"):
    r = fa.check("g", A, "老王", t, T, [])
    check("只是应一声" not in r[1] and not r.ack, f"「{t}」（带问号 / 不是整句应一声）：照常打分", tuple(r))
fa.note_turn("g", "要不要我帮你订个位？", [A], t0=T - 12, sent=T - 10)
r = fa.check("g", A, "老王", "好的", T, [])
check(r[0] != "no" and "只是应一声" not in r[1], "它上一句在提议（要不要…？）：「好的」是正经回答，照算（拿不准 / 分够了）", tuple(r))
for bt in ("你吃了吗", "好不好嘛", "我帮你查一下好不好", "要不要试试这个"):
    fa.note_turn("g", bt, [A], t0=T - 12, sent=T - 10)
    check("只是应一声" not in fa.check("g", A, "老王", "好的", T, [])[1], f"它上一句「{bt}」（在问 / 在提议）：「好的」照算")
check(not rc.Followup(conf(closing_skip=False)).check("g", A, "老王", "好的谢谢", T, [])[1].startswith("只是应一声"),
      "关掉「收尾句不接话」：应一声也不拦（跟同一个开关）")
fo = rc.Followup(conf(closing_skip=False))
fo.note_turn("g", "火锅店九点关门", [A], t0=T - 12, sent=T - 10)
check("只是应一声" not in fo.check("g", A, "老王", "好的谢谢", T, [])[1], "关掉开关：照常打分")
check(rc.is_ack("好的谢谢") and rc.is_ack("哈哈") and rc.is_ack("收到") and rc.is_ack("6666") and rc.is_ack("好的[表情]")
      and not rc.is_ack("好的？") and not rc.is_ack("好的小鱼", ["小鱼"]) and not rc.is_ack("好呀") and not rc.is_ack("[图片]")
      and not rc.is_ack("我觉得还行") and not rc.is_ack(""),
      "is_ack：整句应一声才算（带问号、叫了它名字、只发了图、有别的内容都不算）")
check(rc.bot_asks("要不要我帮你查？") and rc.bot_asks("要不要我帮你查一下") and rc.bot_asks("你吃了吗") and rc.bot_asks("你呢～")
      and rc.bot_asks("这样好不好") and not rc.bot_asks("就这样吧") and not rc.bot_asks("火锅店九点关门") and not rc.bot_asks(""),
      "bot_asks：它上一句在问 / 在提议才算")
check(rc.closing_any("好了睡了") and rc.closing_any("晚安") and not rc.closing_any("好了我们开始吧") and not rc.is_closing("好了睡了")
      and rc.is_closing("好了"),
      "closing_any 认连着说的收尾；is_closing 不动（只认一个词：test_inner / test_alive 写死了）")
fa.note_turn("g", "火锅店九点关门", [A], t0=T - 12, sent=T - 10)
r = fa.check("g", A, "老王", "好了睡了", T, [])
check(r[0] == "no" and "收尾句" in r[1], "接话：「好了睡了」连着说的收尾句也不接", tuple(r))

# ═══════════════ A3 chat_veto ═══════════════
print("\n[A3 在线挑着接之前先过 chat_veto（零成本、不掷骰子）]")
H = [user(B, "小李", "我也在", T - 30), user(C, "阿珍", "嗯", T - 20)]
v1 = rc.chat_veto("小李你来段语音吧", A, "老王", H)
check("开头叫的是「小李」" in v1 and rc.chat_veto("小李你来段语音吧", A, "老王", H, call_other=False) == "",
      "开头叫的是群里别人 → 否掉；关掉 call_other 就不看这一条", v1)
Hat = [user(B, "小李", "@阿珍 晚上吃啥", T - 5)]
check("别人刚 @ 了他" in rc.chat_veto("随便吧", C, "阿珍", Hat) and rc.chat_veto("随便吧", D, "路人", Hat) == "",
      "别人最近 8 句里 @ 了他 → 否掉；@ 的不是他 → 不否")
H10 = [user(B, "小李", "周末去爬山吗", T - 30), user(C, "阿珍", "去哪座山", T - 25),
       user(B, "小李", "就城东那座", T - 20), user(C, "阿珍", "那座太陡了吧", T - 15)]
check("他在跟阿珍一来一回" in rc.chat_veto("还好吧不算陡", B, "小李", H10)
      and rc.chat_veto("还好吧不算陡", B, "小李", H10[:2] + [{"role": "assistant", "text": "爬山好", "ts": T - 22}] + H10[2:3]) == "",
      "他在跟某个人一来一回 → 否掉；它插在中间说过话就不算")
Hov = [user(B, "小李", "修吧，弄好再说", T - 6)]
v2 = rc.chat_veto("修好再说吧你别急", A, "老王", Hov)
check("跟小李刚说的对上了" in v2 and rc.chat_veto("修好再说吧你别急", A, "老王", Hov, other_overlap_on=False) == "",
      "跟别人刚说的话对上两个词（比跟它的多）→ 否掉；关掉 other_overlap 就不看", v2)
check(rc.chat_veto("修好再说吧你别急", A, "老王", Hov, bot_text="好再说再说修好") == "",
      "跟它上一句对上的一样多：不否")
check(rc.chat_veto("好的谢谢", A, "老王", H).startswith("只是应一声") and rc.chat_veto("哈哈", A, "老王", H).startswith("只是应一声")
      and rc.chat_veto("收到", A, "老王", H).startswith("只是应一声")
      and rc.chat_veto("好的", A, "老王", H, bot_text="要不要我帮你订个位？") == ""
      and rc.chat_veto("好的谢谢", A, "老王", H, ack_skip=False) == "",
      "整句应一声 → 否掉；它上一句在提议时「好的」不否；关掉「收尾句不接话」不看这一条")
check(rc.chat_veto("今天食堂的饭真难吃", A, "老王", H) == "" and rc.chat_veto("有人知道明天几点开会吗", D, "路人", H10) == "",
      "普通闲聊、在群里问大家：不否（照常掷骰子）")

# ═══════════════ A4 句中叫它名字 ═══════════════
print("\n[A4 句中叫它名字：named / called_kind / Followup.called]")
check(rc.named("这个问问小鱼", ["小鱼"]) == "小鱼" and rc.named("这个问问小鱼", ["鱼"]) == ""
      and rc.named("小鱼儿你好", ["小鱼", "小鱼儿"]) == "小鱼儿" and rc.named("hey SIRI", ["Siri"]) == "Siri"
      and rc.named("", ["小鱼"]) == "" and rc.named("今天天气不错", ["小鱼"]) == "",
      "named：名字至少两个字、长的先认、英文不分大小写")
kinds = {t: rc.called_kind(t, "小鱼") for t in ("小鱼你觉得呢", "小鱼在吗", "你觉得呢，小鱼", "这个问问小鱼", "小李你问问小鱼",
                                              "小鱼又抽风了", "刚才那题小鱼来答")}
check(kinds == {"小鱼你觉得呢": "direct", "小鱼在吗": "direct", "你觉得呢，小鱼": "direct", "这个问问小鱼": "follow",
                "小李你问问小鱼": "follow", "小鱼又抽风了": "follow", "刚才那题小鱼来答": "follow"}
      and rc.called_kind("小鱼你觉得呢", "小鱼", to_other=True) == "follow",
      "called_kind：名字在称呼的位置 +「你」/ 在问 → direct；「问问小鱼」「小鱼又抽风了」→ follow；@ / 引用别人 → 只按 follow", kinds)
fc = rc.Followup(conf())
r = fc.called("g", A, "老王", "这个问问小鱼", T, [], names=["小鱼"])
check(r and r["v"] == "yes" and r["kind"] == "follow" and r["why"] == "叫了它的名字「小鱼」" and r["name"] == "小鱼",
      "它在这个群还没说过话（不看接话窗口）：句中叫它名字 → 算叫它（只是提到 → follow）", r)
check(fc.called("g", A, "老王", "小鱼你觉得呢", T, [], names=["小鱼"])["kind"] == "direct", "「小鱼你觉得呢」→ direct（有人找它）")
check(fc.called("g", A, "老王", "小李你问问小鱼", T, [user(B, "小李", "嗯", T - 20)], names=["小鱼"]) is None,
      "开头叫的是群里别人（「小李你问问小鱼」，小李最近说过话）：不算叫它")
r = fc.called("g", A, "老王", "你问问小鱼", T, [], names=["小鱼"], to_other=True)
check(r["v"] == "yes" and r["kind"] == "follow" and "引用的是别人" in r["why"], "@ / 引用了别人、又叫了它：只按 follow（不升 direct）", r)
check(fc.called("g", A, "老王", "这个小鱼干好吃", T, [], names=["鱼"]) is None and fc.called("g", A, "老王", "今天好热", T, [],
                                                                                  names=["小鱼"]) is None,
      "名字不到两个字 / 没叫：不算")
fc.note_named("g", T)
r1 = fc.called("g", B, "小李", "小鱼在吗", T + 5, [], names=["小鱼"])
r2 = fc.called("g", B, "小李", "小鱼在吗", T + rc.NAMED_COOL_SEC + 1, [], names=["小鱼"])
check(r1 is None and r2 and r2["v"] == "yes", "点名冷却：同一个群 20 秒内再叫，交给接话照常算；过了 20 秒又算", (r1, r2))
ft = rc.Followup(conf(max_turns=2))
ft.took("g", A, T - 5)
ft.took("g", A, T - 4)
r = ft.called("g", A, "老王", "小鱼在吗", T, [], names=["小鱼"])
check(r["v"] == "no" and "连着接了 2 轮" in r["why"], "同一个人不 @ 连着接到上限：叫名字也不接（防两个机器人对聊）", r)
check(rc.Followup(conf(named_call=False)).called("g", A, "老王", "小鱼在吗", T, [], names=["小鱼"]) is None
      and rc.Followup(conf(enable=False)).called("g", A, "老王", "小鱼在吗", T, [], names=["小鱼"]) is None,
      "关掉「句中叫它名字也算叫它」/ 群聊节奏关着：不算")
r = rc.Followup(conf()).called("g", A, "老王", "拜拜", T, [], names=["拜拜"])
check(r["v"] == "no" and "收尾句" in r["why"], "收尾句照旧不接（名字刚好是收尾词也一样）", r)

# ═══════════════ A5 私聊收尾 ═══════════════
print("\n[A5 私聊收尾 closing_loop：它道过别 / 他连着道别、这句只有收尾 / 致谢 / 应一声 → 不回]")
CL = rc.closing_loop
check(CL("晚安好梦～", T - 600, "晚安", "嗯嗯", T) == "它上一句已经道别了" and CL("拜拜啦", T - 60, "", "好的谢谢", T)
      and CL("我先睡了哦", T - 60, "", "嗯嗯晚安～", T) and CL("晚安🌙", T - 60, "", "谢谢你", T),
      "它上一句强收尾（晚安好梦 / 拜拜啦 / 先睡了 / 带表情），这句只是「嗯嗯 / 好的谢谢 / 谢谢你」→ 不回")
check(CL("晚安～明天还聊吗？", T - 60, "", "嗯嗯", T) == "" and CL("晚安", T - 31 * 60, "", "嗯嗯", T) == "",
      "它上一句带问句 / 道别是 30 分钟以前：照回")
check(CL("晚安好梦", T - 60, "", "晚安？", T) == "" and CL("晚安好梦", T - 60, "", "晚安～对了还有个事", T) == ""
      and CL("晚安好梦", T - 60, "", "明天几点起", T) == "" and CL("晚安好梦", T - 60, "", "", T) == "",
      "这句带问号 / 还有别的内容 / 空的：照回")
check(CL("去吧去吧，记得盖被子", T - 30, "晚安", "晚安啦", T, prev_user_ts=T - 60) == "他连着道别"
      and CL("去吧去吧，记得盖被子", T - 30, "晚安", "嗯嗯", T, prev_user_ts=T - 60) == ""
      and CL("去吧去吧", T - 30, "晚安", "晚安啦", T, prev_user_ts=T - 31 * 60) == "",
      "他上一句道别、这句又道别 → 不回；这句只是「嗯嗯」（它也没道别）/ 他上一句是 30 分钟以前 → 照回")
check(CL("", 0, "", "晚安", T) == "" and CL("今天聊得开心", T - 60, "", "晚安", T) == "", "第一句晚安：照回（它还没道过别）")
check(all(rc.strong_close(x) for x in ("晚安好梦～", "拜拜啦", "我先睡了哦", "88", "明天见！", "晚安🌙", "早点休息吧", "拜拜咯"))
      and not any(rc.strong_close(x) for x in ("好的", "design", "1988", "早点睡觉对身体好吗", "")),
      "strong_close：只认句尾的强收尾（英文 / 数字不误认）")
check(all(rc.closing_only(x) for x in ("嗯嗯晚安～", "好的谢谢", "谢谢你", "晚安[表情]", "晚安😴", "拜拜啦", "好梦", "晚安～我也去睡了",
                                       "那晚安", "了解"))
      and not any(rc.closing_only(x) for x in ("晚安～对了还有个事", "", "明天见到小李跟他说一声", "我也去吃饭了")),
      "closing_only：整句只有收尾 / 致谢 / 应一声")
bot, bt, prev, put, seq = "", 0.0, "", None, []
for i, (says, reply) in enumerate((("晚安", "晚安好梦～"), ("嗯嗯晚安～", "晚安～"), ("晚安？明天几点起", "八点"))):
    now = T + i * 10
    w = CL(bot, bt, prev, says, now, put)
    seq.append(bool(w))
    prev, put = says, now
    if not w:
        bot, bt = reply, now + 2
check(seq == [False, True, False], "私聊晚安循环：第一轮回、第二轮不回、带问号的又回", seq)

# ═══════════════ A6 rhythm.live ═══════════════
print("\n[A6 rhythm.live：dump_live / load_live（按时间丢过期、人用 key、不存原文）]")
rcf = conf(online_min=10, online_max=10, cooldown_min=10, max_minutes=40)
rh = rc.Rhythm(rcf, uniform=lambda a, b: a)
rh.spoke("g1", True, T)  # 在线到 T+600
rh.note_line("g1", T + 10)
rh.note_line("g1", T - 4000)  # 一小时以前的：不算
rh.spoke("g2", True, T - 900)
rh.to_lurk("g2", T - 300)  # 收尾冷却到 T+300
rh.st("g3")  # 什么都没发生过
dump = json.loads(json.dumps(rh.dump_live(T + 60)))
check(set(dump) == {"g1", "g2"} and dump["g1"]["mode"] == "active" and dump["g1"]["lines"] == [T + 10]
      and set(dump["g1"]) == set(rc.Rhythm.LIVE_KEYS),
      "Rhythm.dump_live：只存时间和计数（mode / since / until / cool_until / lines / free / last_me / last_other），空的群不存", dump)
rh2 = rc.Rhythm(rcf)
n = rh2.load_live(dump, T + 120)
check(n == 2 and rh2.is_active("g1") and rh2.st("g1")["until"] == T + 600 and len(rh2.st("g1")["lines"]) == 1
      and rh2.cooling("g2", T + 120) and not rh2.is_active("g2") and rh2.status("g2", T + 120)["mode"] == "收尾冷却",
      "load_live：在线还在线、收尾冷却还在、这小时说过的句数还在", (n, rh2.st("g1"), rh2.st("g2")))
rh3 = rc.Rhythm(rcf)
rh3.load_live(dump, T + 700)
check(not rh3.is_active("g1") and rh3.cooling("g1", T + 700) and rh3.st("g1")["cool_until"] == T + 1200,
      "停机那会儿在线到了点：回观望、按到点那一刻算收尾冷却", rh3.st("g1"))
rh4 = rc.Rhythm(rcf)
check(rh4.load_live(dump, T + 10**4) == 0 and not rh4.g, "过了最长有用时间（这里 40 分钟在线上限 < 1 小时 → 1 小时）：整群丢掉")
check(rc.Rhythm(rcf).load_live({"g1": "坏的", "g2": {"until": "x"}}, T) == 0 and rc.Rhythm(rcf).load_live(None, T) == 0,
      "存档坏了：跳过（不崩）")


def keyer(g, u):
    return "u:" + "".join(chr(97 + int(c)) for c in str(u))


fcf = conf(turn_reset_min=10, window_sec=150)
fu = rc.Followup(fcf, keyer=keyer)
fu.note_turn("g1", "今晚吃火锅吗", [A], T - 5, T - 3)
fu.took("g1", A, T - 3)
fu.took("g1", A, T - 2)
fu.took("g1", B, T - 900)  # 15 分钟以前：过期
fd = json.loads(json.dumps(fu.dump_live(T, coder=lambda g, u: "人#" + keyer(g, u)[2:6])))
txt = json.dumps(fd, ensure_ascii=False)
tr = fd.get("g1", {}).get("turns") or []
check(fd["g1"]["sent"] == T - 3 and len(tr) == 1 and tr[0]["k"] == keyer("g1", A) and tr[0]["n"] == 2 and tr[0]["u"].startswith("人#")
      and A not in txt and B not in txt and "火锅" not in txt and "text" not in fd["g1"] and "answered" not in fd["g1"],
      "Followup.dump_live：存它什么时候说的、每个人连着接了几轮（人用 key + 显示编号，不存 QQ 号、不存原话、不存在回谁）；过期的不存", fd)
fu2 = rc.Followup(fcf, keyer=keyer)
check(fu2.load_live(fd, T + 5) == 1 and fu2.st("g1")["sent"] == T - 3 and fu2.st("g1")["text"] == "" and fu2.st("g1")["kturns"],
      "load_live：接话窗口回来了（原话不存：这次看不到「接了它的词」）；轮数按 key 先放着", fu2.st("g1"))
check(fu2.turns("g1", A, T + 5) == 2 and A in fu2.st("g1")["turns"] and not fu2.st("g1")["kturns"]
      and rc.Followup(conf(max_turns=2, turn_reset_min=10), keyer=keyer).load_live(fd, T + 5) == 1,
      "那个人一来说话：按 key 认回来（连着接了几轮不丢）")
fu3 = rc.Followup(conf(max_turns=2, turn_reset_min=10), keyer=keyer)
fu3.load_live(fd, T + 5)
check(fu3.capped("g1", A, T + 5) and fu3.took("g1", A, T + 6) == 3, "认回来以后轮数上限照旧管、接着往上数")
fu4 = rc.Followup(fcf, keyer=keyer)
fu4.load_live(fd, T + 5)
fu4.reset("g1", A)
check(fu4.turns("g1", A, T + 6) == 0 and not fu4.st("g1")["kturns"], "他 @ 了它（reset）：存档里的轮数也一起清零")
check(fu.dump_live(T + 200)["g1"]["sent"] == 0 and fu.dump_live(T + 200)["g1"]["turns"],
      "接话窗口过了：sent 不存（轮数还在 10 分钟里就照存）")
check(rc.Followup(fcf, keyer=keyer).load_live(fd, T + 11 * 60) == 0, "都过期了（窗口过了、轮数 10 分钟清零）：不载")
fn = rc.Followup(fcf)
fn.took("g1", A, T)
check(not (fn.dump_live(T).get("g1") or {}).get("turns"), "没给 key 的算法：轮数不落盘（不会把 QQ 号写进存档）")
fu.forget("g1")
check(fu.st("g1")["sent"] == 0 and fu.st("g1")["text"] == "" and not fu.st("g1")["answered"] and fu.turns("g1", A, T) == 2,
      "forget（/reset 用）：它上一句、在回谁、接话窗口作废，轮数留着")

# ═══════════════ A7 提示段 / 常量 ═══════════════
print("\n[A7 新提示段只写事实；常量]")
nh = rc.named_hint("小鱼")
nh2 = rc.named_hint("小鱼", ["小李"], "阿珍")
ph = rc.ping_hint(12)
check(nh == "[群聊节奏] 这句没 @ 你，句子里有你的名字「小鱼」。如果其实不是在跟你说，只回 [[不说]]。",
      "叫名字那一轮的提示（快照）", nh)
check(nh2 == "[群聊节奏] 这句没 @ 你，句子里有你的名字「小鱼」。这句 @ 了「小李」。这句引用了「阿珍」的一条消息。"
             "如果其实不是在跟你说，只回 [[不说]]。",
      "叫名字 + @ / 引用了别人：写清 @ / 引用了谁（快照）", nh2)
check(ph == "[群聊节奏] 他12秒前单独 @ 了你一下（那条没有字），这句是他接着发的。", "只 @ 一下那一轮的提示（快照）", ph)
check(not [w for w in BAN for h in (nh, nh2, ph) if w in h] and not re.search(r"\d{5,}", nh + nh2 + ph)
      and all(h.startswith("[群聊节奏]") for h in (nh, nh2, ph)),
      "只写事实：没有示范句 / 语气词（禁用词表）、不放号码；段头照旧「[群聊节奏]」（防伪造靠它）")
check(rc.RESET_FLAG == "_clean_group_context_session" and rc.CALLED_SEC == 60 and rc.NAMED_COOL_SEC == 20
      and rc.DEFAULTS["named_call"] is True and rc.DEFAULTS["private_closing"] is True,
      "常量：/reset 的标记名、只 @ 一下记 60 秒、点名冷却 20 秒；两个新开关默认开")
check({"named", "ping", "veto", "pv_close"} <= set(rc.Daily.KEYS), "今天的数多四样：叫名字接的、只 @ 后接的、挑着接否掉的、私聊收尾没回的")
rsrc = (d / "core" / "rhythm.py").read_text(encoding="utf-8")
check(not re.search(r"^\s*(from|import)\s+(\.inner|\.\.|\S*fishkit|\S*modules|astrbot)", rsrc, re.M),
      "core/rhythm.py 不引 inner（inner 反过来引它）、不引 fishkit / modules / AstrBot")

# ═══════════════ B 真插件 + 假 AstrBot ═══════════════
sys.path.insert(0, str(d.parent))
try:
    main = importlib.import_module(f"{PKG}.main")
    Comp = importlib.import_module("astrbot.api.message_components")
except Exception as e:  # noqa: BLE001  没装 AstrBot：只跑 A
    print(f"\n（没装 AstrBot：B 段跳过 —— {e!r}）")
    done()
fk = main.fk
G1, G2, G3 = "70071", "70072", "70073"
U1, U2, U3, U4 = "30081", "30082", "30083", "30084"
BOT = "20007"
PID = "napcat"


def umo_of(gid):
    return f"{PID}:GroupMessage:{gid}"


def gk_of(gid):
    return f"{PID}:{gid}"


class Ledger:
    def __init__(self):
        self.done = []

    def complete_work(self, chat_id, work_id, status="done", result_summary=""):
        self.done.append((chat_id, work_id, status, result_summary))


class FakeCtx:
    def __init__(self, conf=None):
        self.apis = {}
        self.conf = conf or {}
        self.angel = None

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis[route.rsplit("/", 1)[-1]] = fn

    def get_all_stars(self):
        return []

    def get_registered_star(self, name):
        if name == "astrbot_plugin_angel_heart" and self.angel is not None:
            return self.angel
        return None

    def get_config(self, umo=None):
        return self.conf.get(umo, self.conf.get("*", {})) if umo else self.conf.get("*", {})

    async def get_current_chat_provider_id(self, umo=None):
        return "chat-main"

    def get_provider_by_id(self, pid):
        return SimpleNamespace(id=pid)

    async def send_message(self, umo, chain):
        return True


class Ev:
    _mid = 0

    def __init__(self, gid, uid, name, text="", at=False, comps=None):
        Ev._mid += 1
        self._g, self._u, self._n = gid, uid, name
        self.message_str = text
        self.is_at_or_wake_command = at or not gid
        self.call_llm = False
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
        self.call_llm = bool(v)

    def stop_event(self):
        self._stopped = True

    def is_stopped(self):
        return self._stopped

    def get_result(self):
        return self._result

    def set_result(self, r):
        self._result = r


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


def config(**groups):
    c = {"alive": {"preset": "custom", "enabled": True, "quiet_hours": []}, "gather": {"enable": False},
         "rhythm": {"bot_names": ["小鱼"], "ask_model": False, "skip_ai": False, "inner_mode": "shadow"},
         "budget": {}, "guard": {}, "send": {}, "compat": {}}
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    return c


def make(ctx=None, root=None, **groups):
    os.environ["ASTRBOT_ROOT"] = root or tempfile.mkdtemp(prefix="alive_r2_")
    fk._HOOK_CACHE.clear()
    p = main.FatfishAlive(ctx or FakeCtx(), config(**groups))
    p.sp = False  # 单测里不读 AstrBot 真的 SharedPreferences
    return p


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


async def flow():
    # ═══════════════ B1 在跟别人说：不掉进挑着接 ═══════════════
    print("\n[B1 接话判了「在跟别人说」：不再掉进挑着接；普通闲聊照挑]")
    p = make(rhythm={"reply_prob": 1.0, "min_gap_sec": 0})
    rm, gk = p.rhythm, gk_of(G1)
    warm(p, G1, U1)
    rm.rh.rand = lambda: 0.0  # 挑着接一定掷中
    e0 = Ev(G1, U2, "小李", "晚上吃啥", comps=[Comp.At(qq=U3, name="阿珍"), Comp.Plain(text=" 晚上吃啥")])
    await p.on_message(e0)
    check(e0.get_extra("fatfish_kind") is None, "小李 @ 阿珍：不抢话（照旧）")
    e1 = Ev(G1, U3, "阿珍", "随便吧都行")
    await p.on_message(e1)
    check(e1.get_extra("fatfish_kind") is None and not e1.is_at_or_wake_command,
          "阿珍接着说（别人刚 @ 了她）：接话判了在跟别人说 → 不再掉进挑着接（挑着接的概率 1 也不接）", e1._extras)
    e2 = Ev(G1, U4, "路人", "今天天气真好")
    await p.on_message(e2)
    dec = list(rm.decisions)[-1] if rm.decisions else {}
    check(e2.get_extra("fatfish_kind") == "chat" and dec.get("kind") == "chat" and dec.get("verdict") == "chat_yes" and dec.get("took"),
          "普通闲聊照挑；挑着接掷中了也记进「最近的接话判断」（kind=chat）", (e2._extras, dec))
    await p.terminate()

    # ═══════════════ B2 窗口外、在线：chat_veto ═══════════════
    print("\n[B2 在线、窗口外：开头叫别人 / 一来一回 / 整句应一声 → 否掉；否掉的每群每分钟最多记 1 条、打码]")
    p = make(rhythm={"reply_prob": 1.0, "min_gap_sec": 0})
    rm, gk = p.rhythm, gk_of(G1)
    warm(p, G1, U1, text="随便聊聊", ago=200)  # 接话窗口（150 秒）过了，还在线
    rm.rh.rand = lambda: 0.0
    now = time.time()
    rm.buf[gk].append({"role": "user", "uid": U2, "name": "小李", "text": "我也在", "ts": now - 100})
    e = Ev(G1, U1, "阿木", "小李你来段语音吧")
    await p.on_message(e)
    dec = list(rm.decisions)[-1] if rm.decisions else {}
    check(e.get_extra("fatfish_kind") is None and rm.daily.today().get("veto") == 1, "开头叫的是别人 → 不挑着接（今天的数 veto +1）", e._extras)
    check(dec.get("verdict") == "chat_veto" and dec.get("kind") == "chat" and dec.get("took") is False
          and "开头叫的是「小*」" in dec.get("why", "") and "小李" not in dec.get("why", ""),
          "否掉的记进面板（kind=chat），理由里的群友名字记的时候就打码", dec)
    n_dec = len(rm.decisions)
    e = Ev(G1, U1, "阿木", "好的谢谢")
    await p.on_message(e)
    check(e.get_extra("fatfish_kind") is None and rm.daily.today().get("veto") == 2 and len(rm.decisions) == n_dec,
          "整句应一声 → 否掉；同一个群一分钟内否掉的不再往面板记（不刷屏），数照记")
    now = time.time()
    for i, (u, nm, t) in enumerate(((U2, "小李", "周末去爬山吗"), (U3, "阿珍", "去哪座山"), (U2, "小李", "就城东那座"),
                                    (U3, "阿珍", "那座太陡了吧"))):
        rm.buf[gk].append({"role": "user", "uid": u, "name": nm, "text": t, "ts": now - 20 + i})
    e = Ev(G1, U2, "小李", "还好吧不算陡")
    await p.on_message(e)
    check(e.get_extra("fatfish_kind") is None and rm.daily.today().get("veto") == 3, "他在跟阿珍一来一回 → 否掉", e._extras)
    rm._veto_logged.clear()
    e = Ev(G1, U4, "路人", "今天天气真好")
    await p.on_message(e)
    check(e.get_extra("fatfish_kind") == "chat", "普通闲聊照挑", e._extras)
    snap = p.snapshot()
    ss = " ".join(strings(snap["rhythm"]["decisions"]))
    check(ss and not re.search(r"\d{5,}", ss) and "小李" not in ss and "阿木" not in ss, "面板里的判断：字里没有号码、没有群友全名", ss[:300])
    await p.terminate()

    # ═══════════════ B3 句中叫它名字 ═══════════════
    print("\n[B3 句中叫它名字：窗口外也接、@ / 引用别人只按 follow、开头叫别人不算、20 秒冷却、免打扰 / 别家 AI / 轮数照旧]")
    p = make()
    rm, gk = p.rhythm, gk_of(G1)
    e = Ev(G1, U1, "阿木", "这道题问问小鱼")
    await p.on_message(e)
    dec = list(rm.decisions)[-1] if rm.decisions else {}
    check(e.get_extra("fatfish_kind") == "follow" and e.is_at_or_wake_command and e.get_extra("rhythm_named") == "小鱼"
          and dec.get("verdict") == "named" and dec.get("kind") == "named" and dec.get("took") and dec.get("why") == "叫了它的名字「小*」",
          "它在这个群还没说过话（窗口外）、句中叫它名字：接（只是提到 → follow，照常掷骰子）；面板记 kind=named，叫中的名字打码",
          (e._extras, dec))
    req = SimpleNamespace(extra_user_content_parts=[], prompt="这道题问问小鱼")
    rm.on_llm_req(e, req)
    check(rc.named_hint("小鱼") in hint_texts(req), "这一轮的提示：只写事实（句子里有你的名字「小鱼」）", hint_texts(req))
    said(e, "我看看")
    rm.after_sent(e)
    check(rm.daily.today().get("named") == 1, "说出去了：今天的数记 named", rm.daily.today())
    e2 = Ev(G2, U2, "小李", "小鱼你觉得呢")
    await p.on_message(e2)
    check(e2.get_extra("fatfish_kind") == "direct", "名字在称呼的位置 +「你」→ direct（省 token 算有人找它，一定回）", e2._extras)
    e3 = Ev(G2, U3, "阿珍", "小鱼在吗")
    await p.on_message(e3)
    check(e3.get_extra("fatfish_kind") is None and not e3.get_extra("rhythm_named"),
          "同一个群 20 秒内又有人叫：只接第一句（这句照接话那套算：它还没说话 → 不接）", e3._extras)
    rm.fu.st(gk_of(G2))["named_at"] = 0.0
    e4 = Ev(G2, U1, "阿木", "小李你问问小鱼")
    await p.on_message(e4)
    check(e4.get_extra("fatfish_kind") is None, "「小李你问问小鱼」（小李刚在群里说过话）：开头叫的是别人，不算叫它", e4._extras)
    e5 = Ev(G3, U1, "阿木", "你问问小鱼", comps=[Comp.At(qq=U2, name="小李"), Comp.Plain(text=" 你问问小鱼")])
    await p.on_message(e5)
    req = SimpleNamespace(extra_user_content_parts=[], prompt="你问问小鱼")
    rm.on_llm_req(e5, req)
    check(e5.get_extra("fatfish_kind") == "follow" and rc.named_hint("小鱼", ["小李"]) in hint_texts(req),
          "@ 了别人、又叫了它：只按 follow（不升 direct）；提示写清 @ 了谁", (e5._extras, hint_texts(req)))
    rm.fu.st(gk_of(G3))["named_at"] = 0.0
    e6 = Ev(G3, U4, "路人", "小鱼你说呢", comps=[Comp.Reply(id="9", sender_id=U3, sender_nickname="阿珍"), Comp.Plain(text="小鱼你说呢")])
    await p.on_message(e6)
    req = SimpleNamespace(extra_user_content_parts=[], prompt="小鱼你说呢")
    rm.on_llm_req(e6, req)
    check(e6.get_extra("fatfish_kind") == "follow" and rc.named_hint("小鱼", (), "阿珍") in hint_texts(req),
          "引用了别人的消息、又叫了它：只按 follow；提示写清引用了谁", (e6._extras, hint_texts(req)))
    rm.fu.st(gk)["named_at"] = 0.0
    rm.fu.st(gk)["sent"] = 0.0  # 上面那句说出去开了接话窗口：关掉（窗口里的照旧走接话）
    for _ in range(5):
        rm.fu.took(gk, U1, time.time())
    e7 = Ev(G1, U1, "阿木", "小鱼在吗")
    await p.on_message(e7)
    dec = list(rm.decisions)[-1] if rm.decisions else {}
    check(e7.get_extra("fatfish_kind") is None and dec.get("kind") == "named" and re.search(r"连着接了 \d+ 轮", dec.get("why", "")),
          "同一个人不 @ 连着接到上限：叫名字也不接（理由记进面板）", dec)
    await p.terminate()
    p = make()
    warm(p, G1, U1)
    e = Ev(G1, U1, "阿木", "小鱼你刚才说的啥意思")
    await p.on_message(e)
    check(e.get_extra("fatfish_kind") == "follow" and not e.get_extra("rhythm_named"),
          "接话窗口里叫它名字：照旧走接话（名字 +2 分，结论 follow）", e._extras)
    await p.terminate()
    for label, kw, patch in (("免打扰时段", {"alive": {"quiet_hours": ["00:00-24:00"]}}, None),
                             ("别家 AI（认 AI 认出来的）", {"rhythm": {"skip_ai": True}}, "ai"),
                             ("关掉「句中叫它名字也算叫它」", {"rhythm": {"named_call": False}}, None)):
        p = make(**kw)
        if patch == "ai":
            p.rhythm._is_ai = lambda uid: True
        e = Ev(G1, U1, "阿木", "小鱼你觉得呢")
        await p.on_message(e)
        check(e.get_extra("fatfish_kind") is None and not e.is_at_or_wake_command, f"{label}：只叫名字照旧不算（不接）", e._extras)
        await p.terminate()

    # ═══════════════ B4 应一声（群）═══════════════
    print("\n[B4 群里：它刚回的人说「好的谢谢」→ 不接]")
    p = make(rhythm={"reply_prob": 1.0, "min_gap_sec": 0})
    warm(p, G1, U1)
    p.rhythm.rh.rand = lambda: 0.0
    e = Ev(G1, U1, "阿木", "好的谢谢")
    await p.on_message(e)
    dec = list(p.rhythm.decisions)[-1] if p.rhythm.decisions else {}
    check(e.get_extra("fatfish_kind") is None and "只是应一声" in dec.get("why", "") and p.rhythm.daily.today().get("veto") == 0,
          "接话不接（理由「只是应一声」），挑着接也不掷（没有再记一条否掉）", (e._extras, dec))
    await p.terminate()

    # ═══════════════ B5 私聊收尾 ═══════════════
    print("\n[B5 私聊互道晚安：第二轮不回；带问号照回；开关关了照回]")
    ctx = FakeCtx()
    led = Ledger()
    ctx.angel = SimpleNamespace(activated=True, star_cls=SimpleNamespace(angel_context=SimpleNamespace(work_ledger=led)))
    p = make(ctx)
    pv1 = Ev("", U1, "阿木", "晚安")
    await p.on_waiting(pv1)
    check(not pv1.is_stopped(), "第一句晚安：照回（它还没道过别）")
    said(pv1, "晚安好梦～")
    p.rhythm.after_sent(pv1)
    check((p.rhythm.pv.get(pv1.unified_msg_origin) or {}).get("bot") == "晚安好梦～", "它私聊的上一句记下了（只在内存里）")
    pv2 = Ev("", U1, "阿木", "嗯嗯晚安～")
    pv2._extras["angelheart_work_id"] = "w9"
    n0 = len(CAP.lines)
    await p.on_waiting(pv2)
    gl = lines_with("[收尾]", since=n0)
    check(pv2.is_stopped() and p.rhythm.daily.today().get("pv_close") == 1, "第二轮：它已经说了晚安好梦、他又只是「嗯嗯晚安～」→ 不回（不调模型）")
    check(led.done and led.done[0][1] == "w9", "拦下之前先替天使之心把这一轮记成结束", led.done)
    check(gl and "嗯嗯" not in gl[0] and "阿木" not in gl[0] and not re.search(r"\d{5,}", gl[0]), "日志一行：不带原文、不带号码和全名", gl)
    pv3 = Ev("", U1, "阿木", "晚安？明天几点起")
    await p.on_waiting(pv3)
    check(not pv3.is_stopped(), "带问号 / 别的内容：照回")
    g = Ev(G1, U1, "阿木", "嗯嗯", at=True)
    await p.on_waiting(g)
    check(not g.is_stopped(), "群里的不管（只看私聊）")
    await p.terminate()
    p = make(rhythm={"private_closing": False})
    pv1 = Ev("", U1, "阿木", "晚安")
    await p.on_waiting(pv1)
    said(pv1, "晚安好梦～")
    p.rhythm.after_sent(pv1)
    pv2 = Ev("", U1, "阿木", "嗯嗯")
    await p.on_waiting(pv2)
    check(not pv2.is_stopped(), "关掉「私聊收尾」：照回")
    await p.terminate()
    msrc = (d / "main.py").read_text(encoding="utf-8")
    wait = msrc.split("async def on_waiting(", 1)[-1].split("\n    @filter", 1)[0]
    check(wait.find("self.gather.wait(event)") < wait.find("self._quiet_stop(event)") < wait.find("self.rhythm.closing_stop(event)")
          < wait.find("self.budget.gate(event)"),
          "main.on_waiting：攒一攒 → 免打扰 → 私聊收尾 → 省 token（守卫在 _quiet_stop 之后、budget.gate 之前）")

    # ═══════════════ B6 只 @ 一下 ═══════════════
    print("\n[B6 只 @ 一下：记 (群, 人) 60 秒，他下一句当成找它；别人的话不受影响]")
    p = make()
    rm, gk = p.rhythm, gk_of(G1)
    bare = Ev(G1, U1, "阿木", "", at=True, comps=[Comp.At(qq=BOT, name="小鱼")])
    await p.on_message(bare)
    check((gk, U1) in rm.called, "整条只有 @ 它：记下（群, 人）", rm.called)
    oth = Ev(G1, U2, "小李", "哈哈今天好热")
    await p.on_message(oth)
    check(not oth.is_at_or_wake_command and oth.get_extra("rhythm_ping") is None and (gk, U1) in rm.called,
          "别人的话不受影响（不当成在 @ 它，记的也还在）", oth._extras)
    nxt = Ev(G1, U1, "阿木", "帮我查一下明天的天气")
    await p.on_message(nxt)
    dec = list(rm.decisions)[-1] if rm.decisions else {}
    check(nxt.is_at_or_wake_command and nxt.get_extra("rhythm_ping") is not None and nxt.get_extra("fatfish_kind") is None
          and (gk, U1) not in rm.called and dec.get("verdict") == "ping" and dec.get("took"),
          "他接着发的这句：当成 @ 了它（不标 fatfish_kind：省 token 算找它、免打扰按被 @）；面板记一条", (nxt._extras, dec))
    req = SimpleNamespace(extra_user_content_parts=[], prompt="帮我查一下明天的天气")
    rm.on_llm_req(nxt, req)
    ht = hint_texts(req)
    check(any(t.startswith("[群聊节奏] 他") and "单独 @ 了你一下（那条没有字），这句是他接着发的。" in t for t in ht),
          "这一轮的提示：只写事实（N 秒前单独 @ 了你一下）", ht)
    said(nxt, "明天晴")
    rm.after_sent(nxt)
    check(rm.daily.today().get("ping") == 1, "说出去了：今天的数记 ping", rm.daily.today())
    again = Ev(G2, U1, "阿木", "还有后天的")
    await p.on_message(again)
    check(not again.is_at_or_wake_command, "只认下一句：再下一句（换个群）不算")
    rm.called[(gk, U3)] = {"t": time.time() - rm_called_sec() - 1, "how": "at"}
    late = Ev(G1, U3, "阿珍", "我想问个事")
    await p.on_message(late)
    check(not late.is_at_or_wake_command and (gk, U3) not in rm.called, "过了 60 秒：不算（记的作废）")
    await p.on_message(Ev(G1, U1, "阿木", "", at=True, comps=[Comp.At(qq=BOT, name="小鱼")]))
    to_b = Ev(G1, U1, "阿木", "你来", comps=[Comp.At(qq=U2, name="小李"), Comp.Plain(text=" 你来")])
    await p.on_message(to_b)
    check(not to_b.is_at_or_wake_command and (gk, U1) not in rm.called, "他下一句 @ 了别人：不当成找它（记的作废）")
    await p.on_message(Ev(G1, U1, "阿木", "", at=True, comps=[Comp.At(qq=BOT, name="小鱼")]))
    cmd = Ev(G1, U1, "阿木", "/help")
    await p.on_message(cmd)
    check(not cmd.is_at_or_wake_command and cmd.get_extra("rhythm_ping") is None, "他下一句是指令：不当成找它")
    await p.on_message(Ev(G1, U1, "阿木", "", at=True, comps=[Comp.At(qq=BOT, name="小鱼")]))
    check((gk, U1) in rm.called, "又只 @ 了一下：又记上")
    talk = Ev(G1, U1, "阿木", "在吗", at=True, comps=[Comp.At(qq=BOT, name="小鱼"), Comp.Plain(text=" 在吗")])
    await p.on_message(talk)
    check((gk, U1) not in rm.called, "接着 @ 它的时候带着话：AstrBot 本来就回，记的作废（不会再把下一句也当成找它）")
    await p.terminate()
    for at_too in (False, True):
        p = make(alive={"quiet_hours": ["00:00-24:00"], "quiet_at_too": at_too})
        await p.on_message(Ev(G1, U1, "阿木", "", at=True, comps=[Comp.At(qq=BOT, name="小鱼")]))
        n = Ev(G1, U1, "阿木", "帮我看看这个")
        await p.on_message(n)
        await p.on_waiting(n)
        check(n.is_at_or_wake_command and n.is_stopped() == at_too,
              "免打扰时：只 @ 一下以后接着说的按「被 @」算（" + ("「免打扰时被 @ 也不回」开着 → 不回" if at_too else "照回") + "）")
        await p.terminate()

    # ═══════════════ B7 /reset ═══════════════
    print("\n[B7 /reset、/new：本插件按会话留的都清掉]")
    p = make()
    rm, gk, umo = p.rhythm, gk_of(G1), umo_of(G1)
    warm(p, G1, U1)
    rm.carry[umo] = rc.CARRY_HEAD + "阿木: 重置之前的话"
    rm.fu.took(gk, U1, time.time())
    rm.called[(gk, U2)] = {"t": time.time(), "how": "at"}
    p.shared.note_said(gk, [U1], time.time())
    ev = Ev(G1, U1, "阿木", "/reset", at=True)
    ev.set_extra(rc.RESET_FLAG, True)
    said(ev, "重置成功", model=False)
    await p.after_sent(ev)
    st = rm.fu.st(gk)
    check(umo not in rm.carry and not rm.buf.get(gk) and st["sent"] == 0 and st["text"] == "" and not st["answered"]
          and (gk, U2) not in rm.called and gk not in p.shared.said_to,
          "carry（上次没接话留着的群聊）、这个群的最近群聊、接话窗口、只 @ 的记忆都清了；回执不算她说过话", (st, rm.carry))
    check(rm.fu.turns(gk, U1) == 1, "轮数留着（防两个机器人对聊）")
    e = Ev(G1, U1, "阿木", "你刚才说的啥意思")
    await p.on_message(e)
    req = SimpleNamespace(extra_user_content_parts=[], prompt="x")
    rm.on_llm_req(e, req)
    check(e.get_extra("fatfish_kind") is None and not [t for t in hint_texts(req) if "重置之前的话" in t],
          "重置以后：不再当成在接它的话、上次那段群聊也不补进来")
    pumo = f"{PID}:FriendMessage:{U1}"
    rm.pv[pumo] = {"bot": "晚安", "bt": time.time()}
    pev = Ev("", U1, "阿木", "/new")
    pev.set_extra(rc.RESET_FLAG, True)
    said(pev, "新对话", model=False)
    await p.after_sent(pev)
    check(pumo not in rm.pv, "私聊 /new：私聊的上一句也清了")
    ok = Ev(G2, U1, "阿木", "在吗", at=True)
    said(ok, "在的")
    await p.after_sent(ok)
    check(rm.fu.st(gk_of(G2))["sent"] > 0, "没有重置标记的：照常记她说了什么（开接话窗口）")
    await p.terminate()
    asp = importlib.util.find_spec("astrbot")
    base = Path(list(asp.submodule_search_locations)[0]) if asp and asp.submodule_search_locations else None
    conv = base / "builtin_stars" / "builtin_commands" / "commands" / "conversation.py" if base else None
    amain = base / "builtin_stars" / "astrbot" / "main.py" if base else None
    if conv is not None and conv.is_file() and amain.is_file():
        ctext, mtext = conv.read_text(encoding="utf-8"), amain.read_text(encoding="utf-8")
        check(f'"{rc.RESET_FLAG}"' in ctext and ctext.count(rc.RESET_FLAG) >= 2 and rc.RESET_FLAG in mtext,
              "拿装好的 AstrBot 源码文本对：/reset、/new 打的标记名还是这个（改名了这里第一时间没过）")
        dtext = (base / "core" / "config" / "default.py").read_text(encoding="utf-8")
        check('"empty_mention_waiting": True' in dtext and '"empty_mention_waiting_need_reply": True' in dtext,
              "装好的 AstrBot 默认配置里「只 @ 机器人是否触发等待」两个键都在、默认开（自检 empty_wait 读的）")
    else:
        print("  （找不到装好的 AstrBot 源码文件：跳过标记名核对）")
    check(msrc.split("async def after_sent(", 1)[-1].split("self._hook_ok(event)", 1)[0].count("self.session_reset(event)") == 1,
          "main.after_sent 最前面（问 hook_allows 之前）先看重置标记：总开关关着也清")

    # ═══════════════ B8 rhythm.live 真落盘 ═══════════════
    print("\n[B8 群聊节奏的冷却 / 每小时句数 / 轮数：存进 state.json，重启（改配置热重载）不丢]")
    root = tempfile.mkdtemp(prefix="alive_r2_live_")
    p1 = make(root=root)
    r1, g1, g2 = p1.rhythm, gk_of(G1), gk_of(G2)
    now = time.time()
    r1.rh.spoke(g1, True, now)
    r1.rh.note_line(g1, now - 30)
    r1.rh.spoke(g2, True, now - 900)
    r1.rh.to_lurk(g2, now - 60)
    r1.fu.note_turn(g1, "这句原话不该进存档", [U1], now - 5, now - 3)
    r1.fu.took(g1, U1, now - 3)
    r1.fu.took(g1, U1, now - 2)
    await p1.terminate()
    raw = (Path(root) / "data" / "plugin_data" / main.PLUGIN_NAME / "state.json").read_text(encoding="utf-8")
    live = (json.loads(raw).get("rhythm") or {}).get("live") or {}
    tr = ((live.get("fu") or {}).get(g1) or {}).get("turns") or []
    check(g1 in (live.get("rh") or {}) and g2 in (live.get("rh") or {}) and len(tr) == 1 and tr[0]["n"] == 2,
          "state.json 的 rhythm.live：每群的在线 / 冷却 / 句数、接话的轮数都在", live)
    check(all(set(x) == {"k", "u", "n", "t"} and re.fullmatch(r"u:[a-z]{12}", x["k"]) and x["u"].startswith("人#") for x in tr)
          and "这句原话不该进存档" not in raw and "text" not in ((live.get("fu") or {}).get(g1) or {}),
          "人用 masker 的 key（「u:」+ 12 个字母）+ 显示编号，不存 QQ 号；不存原话", tr)
    p2 = make(root=root)
    r2 = p2.rhythm
    check(r2.live_loaded == (2, 1) and r2.rh.is_active(g1) and r2.rh.cooling(g2) and len(r2.rh.st(g1)["lines"]) == 1,
          "新实例（重启 / 改配置热重载）：在线、收尾冷却、这小时主动说的句数都载回来了", (r2.live_loaded, r2.rh.st(g1), r2.rh.st(g2)))
    snap = p2.snapshot()
    gm = {x["g"]: x for x in snap["rhythm"]["groups"]}
    g1row = gm.get(p2.mask.gid(G1)) or {}
    check(tr[0]["u"] in (g1row.get("turns") or {}), "面板：他还没再来说话，也看得到「连着接了几轮」（显示编号）", g1row)
    check(r2.fu.turns(g1, U1) == 2, "他一来：按 key 认回来，连着接了几轮不丢")
    await p2.terminate()

    # ═══════════════ B9 自检 empty_wait 经 main / inner 从 rhythm 引 ═══════════════
    print("\n[B9 自检 empty_wait 经 main；inner 从 rhythm 引]")
    ctx = FakeCtx(conf={"*": {"platform_settings": {"empty_mention_waiting": True, "empty_mention_waiting_need_reply": True}}})
    p = make(ctx)
    res = p.run_selfcheck()
    check(any(f["id"] == "empty_wait" and f["level"] == "提示" for f in res["findings"]),
          "群聊节奏在干活：自检报「只 @ 机器人是否触发等待」（v0.7.0 起是提示：AstrBot 的出厂设置，建议关掉、交给活人感）",
          [f["id"] for f in res["findings"]])
    p._yield_found = [("group_chat_plus", "astrbot_plugin_group_chat_plus", ("gather", "rhythm"))]
    p._yield_at = time.time()
    res = p.run_selfcheck()
    check(not any(f["id"] == "empty_wait" for f in res["findings"]), "群聊节奏在给同类插件让路（攒一攒也没在干活）：不报",
          [f["id"] for f in res["findings"]])
    await p.terminate()
    inner = importlib.import_module(f"{PKG}.core.inner")
    rhy = importlib.import_module(f"{PKG}.core.rhythm")
    check(inner._exchange is rhy._exchange and inner.ACK is rhy.ACK and inner.CLOSE_ANY is rhy.CLOSE_ANY
          and inner.is_closing("好了睡了") and not rhy.is_closing("好了睡了") and "def _exchange" not in (d / "core" / "inner.py").read_text(encoding="utf-8"),
          "inner 从 rhythm 引 _exchange / ACK / CLOSE_ANY（同一个对象，行为不变）")
    rsrc = (d / "modules" / "rhythm_mod.py").read_text(encoding="utf-8")
    grp = rsrc.split("async def _on_group(", 1)[-1].split("\n    def _quiet_skip(", 1)[0]
    order = [grp.find(x) for x in ("event.is_at_or_wake_command", "self._ping_take(", "self._quiet_skip(", "self._named_take(", "_old_decide(")]
    check(all(x >= 0 for x in order) and order == sorted(order),
          "_on_group 的顺序：@ 它的照常 → 只 @ 一下的下一句 → 免打扰 → 叫名字 → 接话 / 挑着接（test_quiet 要的顺序守住）", order)


def rm_called_sec():
    return rc.CALLED_SEC


asyncio.run(flow())
ALOG.removeHandler(CAP)
six = [m.group(0)[:2] + "…" for m in re.finditer(r"\d{6,}", Path(__file__).read_text(encoding="utf-8"))]
check(not six, "这个文件里没有 6 位以上的连续数字", six)
done()
