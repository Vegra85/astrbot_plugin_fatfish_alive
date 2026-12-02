#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""攒一攒 B9（私聊不被误伤 / 排队补一句 / 前半句 / 正在输入 / 为什么等 / 「正在输入」小任务）的单元测试：
python tests/test_gather2.py [插件目录 默认上一层]
（alive-02 / alive-gather-05 / -01 / -02 / -04 / -08 / alive-C3）

A 只加载 core/gather.py、core/compat.py（按文件单独加载，不用装 AstrBot；真的在等，时间都缩小了）：
  1 预告句整句匹配（「问你个事」算、「我想问一下这个怎么弄」不算）、从句开头表（「如果明天不下雨」算、「因为下雨」不算）
  2 等多久：预告句固定多等、不问模型；从句开头当尾巴含糊（问一次）；「尾巴含糊」/ 各自的开关关了照旧
  3 排队补一句（core）：go 后排队 → 新一条到 → 旧的被停、并进新的（新的上限从自己算）；started 抢先 → 各回各的；
    接走它的那条又被撤回 / 死掉 / 还在等 → 撤销、旧的照回（绝不两条都不回）；接走的又让位给后一条也认；
    开始时补进 quiet / new（不含 aside、不含后面那条要回的之后的），补进来的后来自己来叫模型 → dup；开关关了 / 排太久不接走
  4 为什么等：go 时 m.more 记 rule（跟 wait_for 同一个顺序）/ cap / settle / late
  5 让路表：KNOWN 加两项、PRIVATE_ONLY、WHERE；读对方 enabled / usage_scope、gcp 私信聚合、SpectreCore 私聊回复；读不到按表；
    yields / where_of / mods_of 认新的四元组和老的三元组；rows() 每家都有为什么 / 去哪关
B 真 main.FatfishAlive + 假 AstrBot（要装 AstrBot；每节一个新的临时 ASTRBOT_ROOT）：
  6 装了假天使之心（只管群）：私聊 _wait 照常合并、input_status 照常记、群里照常让路；/活人感、面板写明「私聊照常」
  7 gcp 私信聚合 / SpectreCore 私聊回复开了 → 私聊也让；消息防抖动 / 私聊陪伴只在私聊让；消息防抖按配置文件；on_plugin_load / unload 马上重算
  8 排队补一句（4.29）：旧的停掉（替天使之心收口）、撤销省 token 放行记数 / 群聊节奏「正在回话」/ 发消息等回登记；补不带 @ 的那句进请求；
    4.30（any_sender）、开关关了不走这条
  9 正在输入（状态制，假时钟）：一直在输入就等到新上限（从他最后一条算）、收到停止从停止那刻再等基础、他发出一条就清、晚到的不算、
    只管私聊；老用户改过 typing_extra_sec 照搬；真等一轮：一直显示在输入 → 等到上限
  10 为什么等：等超过 基础 + 1 秒或有额外等待才记、带原因、日志一轮一行（同一门槛）、打码
  11 「正在输入」小任务：各道闸放行后才起、被拦的轮次不调、第一次失败 1 小时不再调、打字节奏补等时刷新；群里贴表情默认关、开了到点贴发完撤
  12 源码 / 配置：on_waiting 顺序（test_quiet 要的不动）、最高优先级 on_llm_request 同步、两处 _on(event)、新键分层、send DEFAULTS 同步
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

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_g2_root_"))
d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
PKG = d.name


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, d / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


G = _load("gather_core_b9", "core/gather.py")
cpt = _load("compat_core_b9", "core/compat.py")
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


# 缩小的时间（跟 test_gather 一样）：基础 0.3 / 只有图多等 0.3 / 很短多等 0.15 / 问句 0.15 / 最多 1.2 / 往回 1.0
FAST = {"base_sec": 0.3, "pic_extra_sec": 0.3, "short_extra_sec": 0.15, "quick_sec": 0.15, "max_sec": 1.2,
        "lookback_sec": 1.0, "settle_sec": 0.5}


def lines(mem):
    return [x.line for x in mem]


async def carrier(g, key, line, pic=False, state="new", data=None):
    m = g.note(key)
    g.fill(m, line, pic=pic, state=state, data=data)
    return m


ALIVE = lambda x: True  # noqa: E731  接走它的那条的事件还活着


# ═══════════════ A1 预告句 / 从句开头 ═══════════════
print("[A1 预告句整句匹配、从句开头表（alive-gather-02）]")
PV_YES = ("问你个事", "问你个事儿", "问你个问题", "问个问题", "问一个问题", "我想问一下", "我想问", "想问一下", "问一下", "问你一下",
          "请教一下", "跟你说个事", "我跟你说", "和你说件事", "有个事", "有件事", "有个问题", "有件事想问你", "帮我个忙", "帮个忙",
          "说个事", "在吗，问你个事", "对了问你个事哈", "嗯 问一下", "那个，跟你说个事呗", "我想问一下，")
PV_NO = ("我想问一下这个怎么弄", "问你个事？", "能问你个问题吗", "我跟你讲", "我也问一下", "你好", "", "[图片]", "在吗",
         "问你个事我明天能请假吗", "跟你说个事情吧我今天碰到一件很离谱的事情", "就是这个", "帮我看看这个")
check(all(G.is_preview(x) for x in PV_YES), "预告句：整句就是开场白（前面可带「嗯 / 那个 / 对了 / 在吗」、后面只带语气词和标点）",
      [x for x in PV_YES if not G.is_preview(x)])
check(not any(G.is_preview(x) for x in PV_NO),
      "不算预告句：后面已经是正事（「我想问一下这个怎么弄」）、问号结尾、「我跟你讲」、「我也问一下」、太长、只有图",
      [x for x in PV_NO if G.is_preview(x)])
CL_YES = ("如果明天不下雨", "虽然他说", "要是他不来", "假如", "等到明天", "只要你开心", "除非你答应我", "那如果明天下雨", "如果是我的话")
CL_NO = ("因为下雨", "既然这样", "如果明天下雨就不去了", "要是他不来呢", "如果你愿意的话，", "等到了", "虽然但是",
         "如果你能帮我改一下", "如果明天下雨怎么办", "我如果去的话", "如果明天不下雨。", "如果你明天有空的话我们一起去吃顿饭吧", "")
check(all(G.clause_open(x) for x in CL_YES), "从句开头没收尾：如果 / 要是 / 假如 / 虽然 / 只要 / 除非 / 等到 开头，后半句还没来",
      [x for x in CL_YES if not G.clause_open(x)])
check(not any(G.clause_open(x) for x in CL_NO),
      "不算：「因为 / 既然」开头（常是完整的回答）、接上了「就 / 呢 / 怎么办」、有逗号 / 句号、「等到了」、客气的请求、不在开头、太长",
      [x for x in CL_NO if G.clause_open(x)])
check(G.DEFAULTS.get("tail_preview") is True and G.DEFAULTS.get("tail_clause") is True and G.DEFAULTS.get("late_merge") is True,
      "三个新开关在 core 的 DEFAULTS 里，默认都开（不花钱 / 只会少回）")
check(all(G.tail_vague(x) is False for x in ("问你个事", "如果明天不下雨")) and G.tail_vague("我想问一下，"),
      "tail_vague 本身没变（预告句、从句是另外两条规则；「我想问一下，」照旧按逗号算尾巴含糊）")


async def section_a2():
    print("\n[A2 等多久：预告句固定多等、不问模型；从句当尾巴含糊；开关]")
    asked = []

    async def asker(m, mem):
        asked.append(m.line)
        return 0.3

    T = dict(FAST, tail_extra_sec=0.4)
    g = G.Gatherer(T)
    g.asker = asker
    t0 = time.time()
    r = await g.hold(await carrier(g, "a|1", "问你个事"))
    took = time.time() - t0
    check(r[0] == "go" and not asked and 0.6 <= took <= 2.5 and r[1][-1].more.get("preview") == 1,
          f"「问你个事」：不问模型，基础 0.3 + 固定多等 0.4（这次 {took:.2f} 秒），记下 preview", (took, asked, r[1][-1].more))
    r = await g.hold(await carrier(g, "a|2", "我想问一下这个怎么弄"))
    check(r[0] == "go" and not asked and not r[1][-1].more.get("preview"), "「我想问一下这个怎么弄」：不多等（后面已经是正事了）", r[1][-1].more)
    t0 = time.time()
    m = await carrier(g, "a|3", "如果明天不下雨")
    r = await g.hold(m)
    took = time.time() - t0
    check(r[0] == "go" and asked == ["如果明天不下雨"] and m.more.get("clause") == 1 and m.more.get("asked") == 1 and took >= 0.5,
          f"「如果明天不下雨」：当尾巴含糊，问一次（模型说等 0.3：{took:.2f} 秒），记下 clause", (asked, m.more, took))
    asked.clear()
    r = await g.hold(await carrier(g, "a|4", "因为下雨"))
    check(not asked and not r[1][-1].more.get("clause"), "「因为下雨」：不问（因为 / 既然开头的常是完整的回答）")
    g2 = G.Gatherer(dict(T, tail_preview=False, tail_clause=False))
    g2.asker = asker
    r1 = await g2.hold(await carrier(g2, "a|5", "问你个事"))
    r2 = await g2.hold(await carrier(g2, "a|6", "如果明天不下雨"))
    check(not asked and not r1[1][-1].more.get("preview") and not r2[1][-1].more.get("asked"),
          "两个新开关关了：预告句不多等、从句开头不问（跟以前一样）", asked)
    g3 = G.Gatherer(dict(T, tail_vague=False))
    g3.asker = asker
    r3 = await g3.hold(await carrier(g3, "a|7", "问你个事"))
    check(not asked and not r3[1][-1].more.get("preview"), "「尾巴含糊：多看一眼再回」关了：预告句也不多等（它是总开关）")
    # 预告句以后他接着说：照常重新计时、并进来
    g4 = G.Gatherer(dict(T, tail_extra_sec=1.5))
    m1 = await carrier(g4, "a|8", "问你个事")
    h = asyncio.ensure_future(g4.hold(m1))
    await asyncio.sleep(0.6)  # 规则 0.3 已过，在固定多等的 1.5 秒里
    q = g4.note("a|8")
    g4.fill(q, "明天几点开会", state="quiet")
    r = await h
    check(r[0] == "go" and lines(r[1]) == ["问你个事", "明天几点开会"], "预告句多等的时候他接着说：并进来一起回", r)


async def section_a3():
    print("\n[A3 排队补一句（core，alive-gather-01）]")
    # 1 go 后排队 → 新一条到 → 旧的被停、并进新的
    g = G.Gatherer(FAST)
    q = await carrier(g, "p|1", "在吗")
    r = await g.hold(q)
    check(r[0] == "go" and g.queue(q) and g.piles["p|1"].queued is q and q.queued_at is not None,
          "go 了、各道闸放行 → queue：记成这一堆「排着」的")
    q.first -= 30  # 排了很久：要是新的那条接着用它的「第一条」，一来就到 15 秒上限、马上回（后面的碎句又被切开）
    await asyncio.sleep(0.05)
    m2 = await carrier(g, "p|1", "问你个事情好不好呀")
    t0 = time.time()
    r2 = await g.hold(m2)
    took = time.time() - t0
    check(r2[0] == "go" and lines(r2[1]) == ["在吗", "问你个事情好不好呀"] and q.late_by is m2 and m2.took is q,
          "他又来一条要回的：接走排着的那一轮（排着的那几条放回来、一起并）", (r2, q.late_by))
    check(0.25 <= took <= 2.5 and m2.first == m2.t, f"接走的那条上限从它自己算（等了一个基础时间 {took:.2f} 秒，不是马上回）", took)
    check(m2.more.get("late") == 1, "m.more 记下 late（面板「为什么等：排队时他又补了一句」）", m2.more)
    check(g.queue(m2) and g.piles["p|1"].queued is m2, "接走的那条也放行了 → 它成了排着的")
    check(g.start(q, alive=ALIVE) == ("late", []), "排着的那一轮开始：已经被接走、接走的那条放行了还活着 → late（停掉，不叫模型）")
    check(g.start(m2, alive=ALIVE) == ("go", []) and g.piles["p|1"].queued is None, "接走的那一轮照常开始")
    check(g.start(q, alive=ALIVE) == ("go", []), "同一轮第二次 start：只算第一次（AstrBot 不会再来，来了也不出事）")

    # 2 started 抢先 → 各回各的
    g = G.Gatherer(FAST)
    q = await carrier(g, "p|2", "在吗")
    await g.hold(q)
    g.queue(q)
    check(g.start(q, alive=ALIVE) == ("go", []) and q.started, "排着的那一轮先开始了")
    m2 = await carrier(g, "p|2", "问你个事情好不好呀")
    r2 = await g.hold(m2)
    check(r2[0] == "go" and lines(r2[1]) == ["问你个事情好不好呀"] and q.late_by is None,
          "他后来补的那句：排着的已经开始了，不接走 → 各回各的（以前的样子）", r2)

    # 3 接走它的那条他撤回了 → 撤销接走，排着的那一轮照回（基础放长：接走的那条要一直「还在等」）
    g = G.Gatherer(dict(FAST, base_sec=1.0))
    q = await carrier(g, "p|3", "帮我查个东西", data={"mid": "a1"})
    await g.hold(q)
    g.queue(q)
    m2 = await carrier(g, "p|3", "就是那个快递", data={"mid": "a2"})
    h2 = asyncio.ensure_future(g.hold(m2))
    await asyncio.sleep(0.05)
    check(q.late_by is m2 and not q.consumed, "接走了：排着的那条放回来了（等着跟新的一起并）")
    g.recall("p|3", "a2")
    r2 = await h2
    check(r2 == ("recalled", []) and q.late_by is None and all(x.consumed for x in q.mem),
          "接走它的那条他撤回了：撤销接走（排着的那几条重新算它自己的），撤回的那条不回", (r2, q.late_by))
    check(g.start(q, alive=ALIVE) == ("go", []), "排着的那一轮开始：照回（绝不两条都不回）")

    # 4 接走它的那条死掉了（放行之前被停：免打扰 / 省 token / 别的插件）→ 排着的照回
    g = G.Gatherer(FAST)
    q = await carrier(g, "p|4", "在吗")
    await g.hold(q)
    g.queue(q)
    m2 = await carrier(g, "p|4", "问你个事情好不好呀")
    r2 = await g.hold(m2)  # 等完了，但外壳没 queue 它（被拦了）
    v = g.start(q, alive=ALIVE)
    check(r2[0] == "go" and v == ("go", []) and q.more.get("late_back") == 1 and q.late_by is None,
          "接走它的那条等完了、没放行（被拦了）：排着的照回，记一笔 late_back", (v, q.more))
    g = G.Gatherer(FAST)
    q = await carrier(g, "p|5", "在吗")
    await g.hold(q)
    g.queue(q)
    m2 = await carrier(g, "p|5", "问你个事情好不好呀")
    await g.hold(m2)
    g.queue(m2)
    check(g.start(q, alive=lambda x: False) == ("go", []), "接走它的那条放行了、后来又被停掉（alive 说死了）：排着的照回")
    g = G.Gatherer(FAST)
    q = await carrier(g, "p|5b", "在吗")
    await g.hold(q)
    g.queue(q)
    m2 = await carrier(g, "p|5b", "问你个事情好不好呀")
    await g.hold(m2)
    g.queue(m2)
    check(g.start(q, alive=lambda x: 1 / 0) == ("go", []) and q.late_by is None, "alive 自己出错：当接走的那条没成（照回，宁可回两遍）")

    # 5 排着的先开始、接走它的那条还在等 → 撤销，各回各的（接走的那条不再带排着的那几条）
    g = G.Gatherer(dict(FAST, base_sec=1.0))
    q = await carrier(g, "p|6", "在吗")
    await g.hold(q)
    g.queue(q)
    m2 = await carrier(g, "p|6", "问你个事情好不好呀")
    h2 = asyncio.ensure_future(g.hold(m2))
    await asyncio.sleep(0.05)
    v = g.start(q, alive=ALIVE)
    r2 = await h2
    check(v == ("go", []) and r2[0] == "go" and lines(r2[1]) == ["问你个事情好不好呀"],
          "接走它的那条还在等、排着的先开始了：撤销接走，排着的照回、后来那条只回它自己（最坏回两遍）", (v, r2))

    # 6 接走的那条又让位给后一条：顺着找到最后接手的
    g = G.Gatherer(dict(FAST, base_sec=1.0))
    q = await carrier(g, "p|7", "在吗")
    await g.hold(q)
    g.queue(q)
    m2 = await carrier(g, "p|7", "问你个事")
    h2 = asyncio.ensure_future(g.hold(m2))
    await asyncio.sleep(0.05)
    m3 = await carrier(g, "p|7", "明天几点开会呀")
    r3 = await g.hold(m3)
    r2 = await h2
    g.queue(m3)
    check(r2 == ("handoff", []) and r3[0] == "go" and lines(r3[1]) == ["在吗", "问你个事", "明天几点开会呀"],
          "接走的那条又让位给后一条：最后那条带上排着的和中间的", (r2, r3))
    check(g.start(q, alive=ALIVE) == ("late", []), "排着的那一轮开始：顺着让位找到最后接手的那条（放行了）→ late")

    # 7 开始时补进他 go 之后说的不叫模型的（quiet / new），不含在跟别人说的（aside）
    g = G.Gatherer(FAST)
    q = await carrier(g, "g|8|A", "帮我看看这个")
    await g.hold(q)
    g.queue(q)
    x1 = await carrier(g, "g|8|A", "就是这张图", state="quiet")
    x2 = g.note("g|8|A")
    g.fill(x2, "@小李 你看")
    g.mark(x2, "aside")
    x3 = await carrier(g, "g|8|A", "还有这个")  # new：还没走到叫不叫模型那一步
    v, extra = g.start(q, alive=ALIVE)
    check(v == "go" and extra == [x1, x3] and x1.consumed and x3.consumed and not x2.consumed,
          "开始时：他 go 之后补的、不叫模型的（quiet / new）补进这一轮；@ 别人那句不补", (v, extra))
    check(await g.hold(x3) == ("dup", []), "补进去的那条后来自己来叫模型：dup（不回两遍）")
    # 后面还有一条他要回的在等：那条之后的归那条
    g = G.Gatherer(dict(FAST, base_sec=1.0))
    q = await carrier(g, "g|9|A", "帮我看看这个", data={"late_ok": False})  # 外壳说这条不能被接走（别的插件自己 request_llm 的）
    await g.hold(q)
    g.queue(q)
    y1 = await carrier(g, "g|9|A", "就是这张图", state="quiet")
    m3 = await carrier(g, "g|9|A", "这个多少钱")
    h3 = asyncio.ensure_future(g.hold(m3))
    await asyncio.sleep(0.05)
    y2 = await carrier(g, "g|9|A", "贵不贵", state="quiet")
    v, extra = g.start(q, alive=ALIVE)
    r3 = await h3
    check(q.late_by is None and extra == [y1] and lines(r3[1]) == ["这个多少钱", "贵不贵"],
          "late_ok=False 的不被接走；开始时只补到后面那条要回的之前，之后的归那条", (extra, r3))

    # 8 开关关了 / 排太久：不接走
    g = G.Gatherer(dict(FAST, late_merge=False))
    q = await carrier(g, "p|10", "在吗")
    await g.hold(q)
    check(not g.queue(q), "late_merge 关了：不记「排着」（跟以前一样各回各的）")
    g = G.Gatherer(FAST)
    q = await carrier(g, "p|11", "在吗")
    await g.hold(q)
    g.queue(q)
    q.queued_at -= G.LATE_TTL + 1
    m2 = await carrier(g, "p|11", "问你个事情好不好呀")
    r2 = await g.hold(m2)
    check(q.late_by is None and lines(r2[1]) == ["问你个事情好不好呀"], f"排了 {G.LATE_TTL:g} 秒以上还没开始的：不接走", r2)
    # 清旧消息的时候，排着的那条和它并走的几条留着
    now = [1000.0]
    g = G.Gatherer(FAST, clock=lambda: now[0])
    q = g.note("p|12")
    g.fill(q, "在吗")
    q.state, q.consumed, q.finished = "carrier", True, True
    q.mem = (q,)
    g.queue(q)
    now[0] += 90  # 超过「往回 / 上限 + 60」：本来会被清掉
    g.note("p|12")
    check(q in g.piles["p|12"].msgs, "清旧消息时，排着还没开始的那条留着（被接走时要放回来）")


async def section_a4():
    print("\n[A4 为什么等：go 时 m.more 记 rule / cap / settle / late（alive-gather-08）]")
    for t, pic, want in (("在吗", False, "short"), ("这是啥？", False, "quick"), ("", True, "pic"), ("稍等", False, "hold"),
                         ("我今天到家了啊", False, "base"), ("我跟你说今天上班的时候碰到一件很离谱的事情", False, "quick")):
        check(G.rule_of(t, pic) == want, f"rule_of「{t or '[图]'}」→ {want}（跟 wait_for 同一个顺序）", G.rule_of(t, pic))
    g = G.Gatherer(FAST)
    r = await g.hold(await carrier(g, "w|1", "在吗"))
    check(r[1][-1].more.get("rule") == "short" and not r[1][-1].more.get("cap"), "「在吗」：rule = short", r[1][-1].more)
    g = G.Gatherer(dict(FAST, hold_sec=0.3))
    r = await g.hold(await carrier(g, "w|2", "稍等"))
    check(r[1][-1].more.get("rule") == "hold", "「稍等」：rule = hold", r[1][-1].more)
    g = G.Gatherer(FAST)
    m = await carrier(g, "w|3", "你看")
    h = asyncio.ensure_future(g.hold(m))
    await asyncio.sleep(0.2)
    slow = g.note("w|3")  # 内容还不知道（图在下载）：一直不到，到点以后最多再等 settle_sec（机器忙也看得到它还没处理完）
    r = await h
    g.fill(slow, "[图片]", pic=True, state="quiet")
    check(r[0] == "go" and m.more.get("settle") is True, "到点了还在等他刚发的那条处理完：settle", m.more)
    g = G.Gatherer(FAST)  # 「一直在发、到上限才回」：不靠真的连发计时（机器忙时间隔会拉长），直接看 _why 怎么算
    m = await carrier(g, "w|4", "第一句话我接着说")
    m.first = m.t - 5  # 这一串第一条要回的是 5 秒前来的（上限 1.2）
    g._why(m, [m], False)
    m2 = await carrier(g, "w|5", "第一句话我接着说")
    g._why(m2, [m2], False)
    check(m.more.get("cap") is True and not m2.more.get("cap") and m2.more.get("rule") == "base",
          "一直在发、到了上限才回：cap（没到上限的不记）", (m.more, m2.more))


# ═══════════════ A5 让路表（core/compat.py）═══════════════
def star(name, display="", activated=True, config=None, root=None):
    return SimpleNamespace(name=name, root_dir_name=root or name, display_name=display, activated=activated,
                           star_cls=SimpleNamespace(config=config) if config is not None else None)


def section_a5():
    print("\n[A5 让路表：只在群里 / 只在私聊 / 读对方配置（alive-02 / alive-gather-05）]")
    mine = "astrbot_plugin_fatfish_alive"
    check("continuous_message" in cpt.KNOWN and cpt.KNOWN["continuous_message"][1] == ("gather",)
          and "消息防抖动" in cpt.KNOWN["continuous_message"][0] and "我会永远陪着你" in cpt.KNOWN["private_companion"][0]
          and cpt.PRIVATE_ONLY == {"continuous_message"},
          "KNOWN 加了消息防抖动（关键字 continuousmessage / 消息防抖动）、私聊陪伴多认显示名「我会永远陪着你」；PRIVATE_ONLY")
    check(all(lb in cpt.KNOWN for lb in cpt.WHERE) and all(set(cpt.KNOWN[lb][1]) <= set(cpt.WHERE.get(lb, {})) or lb not in cpt.WHERE
                                                           for lb in cpt.KNOWN),
          "WHERE 里的每一家都在 KNOWN 里；写了 WHERE 的，KNOWN 那一行的模块都写了在哪让")
    check(all(all(v == "group" for m, v in cpt.WHERE[lb].items() if m in cpt.KNOWN[lb][1]) for lb in cpt.GROUP_ONLY)
          and all(set(cpt.WHERE[lb].values()) == {"private"} for lb in cpt.PRIVATE_ONLY),
          "GROUP_ONLY 那几家 KNOWN 写的模块都只在群里让；PRIVATE_ONLY 只在私聊让（两张表对得上）")
    rows = cpt.rows()
    check(len(rows) == len(cpt.KNOWN) and all(r["why"] and r["how"] and r["mods"] and r["keys"] for r in rows),
          "rows()：每一家都有关键字、让哪几块、在哪让、为什么、去对方哪项关（体检 / README / 单测用同一份）", [r["label"] for r in rows])
    pc = next(r for r in rows if r["label"] == "private_companion")
    check({x["mod"]: x["where"] for x in pc["mods"]} == {"repeat": "只在群里让", "gather": "只在私聊让"},
          "私聊陪伴：群里让跟复读、私聊让攒一攒（它自带私聊防抖）", pc["mods"])

    f = cpt.detect([star("astrbot_plugin_continuous_message", "消息防抖动"), star("astrbot_plugin_private_companion", "我会永远陪着你"),
                    star("astrbot_plugin_angel_heart", "天使之心")], own=mine)
    by = {x[0]: x for x in f}
    check(set(by) == {"continuous_message", "private_companion", "angel_heart"} and all(len(x) == 4 for x in f),
          "detect 给四元组：(标签, 插件名, KNOWN 的模块, 每一块在哪让)", f)
    check(by["private_companion"][2] == ("repeat",) and cpt.mods_of(by["private_companion"]) == ("repeat", "gather"),
          "私聊陪伴：第三项照旧是 KNOWN 的（B8 的单测按它对），mods_of 多出它私聊的那块")
    cm, pcx, ah = by["continuous_message"], by["private_companion"], by["angel_heart"]
    check(cpt.yields(cm, "gather", True) and not cpt.yields(cm, "gather", False), "消息防抖动：私聊让、群里不让")
    check(cpt.yields(pcx, "gather", True) and not cpt.yields(pcx, "gather", False)
          and cpt.yields(pcx, "repeat", False) and not cpt.yields(pcx, "repeat", True),
          "私聊陪伴：攒一攒只在私聊让、跟复读只在群里让")
    check(all(cpt.yields(ah, m, False) and not cpt.yields(ah, m, True) for m in ("gather", "rhythm", "budget")),
          "天使之心：三块都只在群里让（私聊照常）")
    old = ("group_chat_plus", "x", ("gather", "rhythm"))
    check(cpt.yields(old, "gather", False) and not cpt.yields(old, "gather", True) and cpt.where_of(old, "rhythm") == "group"
          and cpt.yields(("smoothchat", "x", ("gather", "rhythm")), "gather", True) and cpt.where_of(old, "send") == "",
          "老的三元组（存档 / 单测里的）也认：按 WHERE 表，没写的两边都让，不在里面的不让")
    check(cpt.scope_text(("repeat", "gather"), cpt._where("private_companion", ("repeat",))) == "跟复读、等他说完再回（只在私聊）"
          and cpt.scope_text(("gather", "rhythm", "budget")) == "等他说完再回、群聊节奏、省 token 的拦截",
          "日志 / 面板的写法：只在私聊让的写「（只在私聊）」，别的照旧")

    def one(st):
        r = cpt.detect([st], own=mine)
        return r[0] if r else None

    gp = one(star("astrbot_plugin_group_chat_plus", config={"enable_private_chat": True, "private_enable_message_aggregator": True}))
    check(cpt.yields(gp, "gather", True) and not cpt.yields(gp, "rhythm", True),
          "group_chat_plus 开了私信 + 私信聚合：攒一攒私聊也让（群聊节奏照旧只在群里）", gp)
    gp2 = one(star("astrbot_plugin_group_chat_plus", config={"enable_private_chat": True, "private_enable_message_aggregator": False}))
    gp3 = one(star("astrbot_plugin_group_chat_plus"))
    check(not cpt.yields(gp2, "gather", True) and not cpt.yields(gp3, "gather", True) and cpt.yields(gp3, "gather", False),
          "只开私信、没开聚合 / 读不到它的配置：私聊不让（它的默认），群里照让")
    sc = one(star("astrbot_plugin_SpectreCore", config={"enabled_private": True}))
    check(cpt.yields(sc, "gather", True) and not cpt.yields(one(star("astrbot_plugin_SpectreCore", config={"enabled_private": False})), "gather", True),
          "SpectreCore 开了私聊回复：私聊也让；关着：私聊不让")
    for scope, grp, prv in (("group", True, False), ("private", False, True), ("both", True, True), ("乱填", True, True)):
        x = one(star("astrbot_plugin_debounce", "消息防抖", config={"enabled": True, "usage_scope": scope}))
        check(cpt.yields(x, "gather", False) is grp and cpt.yields(x, "gather", True) is prv,
              f"消息防抖 usage_scope={scope}：群里{'让' if grp else '不让'}、私聊{'让' if prv else '不让'}")
    check(one(star("astrbot_plugin_debounce", config={"enabled": False})) is None, "消息防抖 enabled 关着：不冲突、不报")
    x = one(star("astrbot_plugin_debounce"))
    check(x and cpt.yields(x, "gather", False) and cpt.yields(x, "gather", True), "读不到消息防抖的配置：两边都让（整块让，以前的样子）")
    rmx = one(star("astrbot_plugin_reply_merge", config={"usage_scope": "private"}))
    check(cpt.yields(rmx, "gather", True) and not cpt.yields(rmx, "gather", False), "思维链防抖 usage_scope=private：只在私聊让")
    check(one(star("astrbot_plugin_continuous_message", config={"basic": {"enable": False}})) is None
          and one(star("astrbot_plugin_continuous_message", config={"enable": False})) is None
          and one(star("astrbot_plugin_continuous_message", config={"basic": {"enable": True}})) is not None,
          "消息防抖动 basic.enable 关着（它实例上摊平的 enable 也认）：不让")
    # （改测试：v0.6.1 插件市场规则 —— 只碰自己的目录：插件实例上看不到配置时不再读 data/config 里它的配置文件，按读不到算）
    x = one(star("astrbot_plugin_debounce"))
    check(x and cpt.yields(x, "gather", True) and cpt.yields(x, "gather", False) and "cfg_dir" not in cpt.detect.__code__.co_varnames,
          "（v0.6.1）插件实例上看不到配置：不读 data/config 里它的配置文件，按读不到（两边都让，以前的样子）")
    check(all(k in cpt.WHY and len(cpt.WHY[k]) == 2 and all(cpt.WHY[k]) for k in cpt.KNOWN),
          "让路表每一家都写了为什么 / 去对方哪项关（B8 的单测照样过）")


async def core_flow():
    await section_a2()
    await section_a3()
    await section_a4()


asyncio.run(core_flow())
section_a5()

# ═══════════════ B 真插件 + 假 AstrBot ═══════════════
sys.path.insert(0, str(d.parent))
try:
    main = importlib.import_module(f"{PKG}.main")
    Comp = importlib.import_module("astrbot.api.message_components")
    send_mod = importlib.import_module(f"{PKG}.modules.send_mod")
    gather_mod = importlib.import_module(f"{PKG}.modules.gather_mod")
except Exception as e:  # noqa: BLE001  没装 AstrBot：只跑 A
    print(f"\n（没装 AstrBot：B 段跳过 —— {e!r}）")
    done()
fk = main.fk
G1, G2 = "70201", "70202"
U1, U2, U3, U4, U5, U6 = "30211", "30212", "30213", "30214", "30215", "30216"
BOT = "20021"
PID = "napcat"
NAMES = ("阿木木", "小橙子", "老王头", "大头鲢")


def umo_of(gid):
    return f"{PID}:GroupMessage:{gid}"


def gk_of(gid):
    return f"{PID}:{gid}"


def pumo(uid):
    return f"{PID}:FriendMessage:{uid}"


class FakeCtx:
    def __init__(self):
        self.apis = {}
        self.all = []

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis[route.rsplit("/", 1)[-1]] = fn

    def get_all_stars(self):
        return self.all

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return {}

    async def get_current_chat_provider_id(self, umo=None):
        return "chat-main"

    async def llm_generate(self, **kw):
        return SimpleNamespace(role="assistant", completion_text="回", usage=None, raw_completion=None)


class FakeBot:
    def __init__(self, fail=(), answer=None):
        self.calls, self.fail, self.answer = [], set(fail), answer

    async def call_action(self, action, **kw):
        self.calls.append((action, kw))
        if action in self.fail:
            raise RuntimeError("这个协议端没有这个接口")
        return {} if self.answer is None else self.answer


class Ev:
    _mid = 0

    def __init__(self, gid, uid, name, text="", at=False, comps=None, bot=None):
        Ev._mid += 1
        self._g, self._u, self._n = gid, uid, name
        self.message_str = text
        self.is_at_or_wake_command = at or not gid
        self.call_llm = False
        self._extras = {}
        self._comps = comps if comps is not None else ([Comp.Plain(text=text)] if text else [])
        self.message_obj = SimpleNamespace(message_id=f"m{Ev._mid}", raw_message={"post_type": "message"},
                                           message_str=text, message=list(self._comps), self_id=BOT)
        self.unified_msg_origin = umo_of(gid) if gid else pumo(uid)
        self.created_at = time.time()
        self.platform_meta = SimpleNamespace(support_streaming_message=False)
        self._stopped = False
        self._result = None
        if bot is not None:
            self.bot = bot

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


class NoticeEv(Ev):
    """QQ 的通知（「正在输入」/ 撤回）：AstrBot 把 notice 转成消息事件，原始的 dict 在 raw_message"""

    def __init__(self, gid, uid, raw):
        super().__init__(gid, uid, "", "", comps=[])
        self.message_obj.raw_message = dict({"post_type": "notice", "user_id": int(uid), "self_id": int(BOT)}, **raw)
        self.is_at_or_wake_command = False


def typing_raw(on=True):
    return {"notice_type": "notify", "sub_type": "input_status", "group_id": 0, "event_type": 1 if on else 2,
            "status_text": "对方正在输入..." if on else ""}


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
FASTG = {"base_sec": 0.6, "short_extra_sec": 0.0, "quick_sec": 0.2, "pic_extra_sec": 0.0, "max_sec": 3.0,
         "tail_vague": False, "hold_phrases": False}


def config(**groups):
    c = {"alive": {"preset": "custom", "enabled": True, "quiet_hours": []}, "gather": dict(FASTG),
         "rhythm": {"enable": False, "bot_names": ["小鱼"], "ask_model": False, "skip_ai": False, "inner_mode": "shadow"},
         "budget": {}, "guard": {}, "send": {}, "compat": {}}
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    return c


def make(ctx=None, steering="same_sender", **groups):
    os.environ["ASTRBOT_ROOT"] = tempfile.mkdtemp(prefix="alive_g2_")
    fk._HOOK_CACHE.clear()
    p = main.FatfishAlive(ctx or FakeCtx(), config(**groups))
    p.sp = False  # 单测里不读 AstrBot 真的 SharedPreferences
    p.caps["steering"] = steering  # 4.29 = same_sender（排队补一句才做）；4.30 = any_sender
    return p


def lines_with(*keys, since=0):
    return [x for x in CAP.lines[since:] if all(k in x for k in keys)]


async def arrive(p, e):
    p.gather.arrive(e)
    await p.on_message(e)
    await p.on_message_tail(e)
    return e


def req_of(e):
    return SimpleNamespace(prompt=e.message_str, image_urls=[], extra_user_content_parts=[])


async def stop_tasks(p):
    for t in list(p.send._tasks.values()):
        t.cancel()
    await asyncio.sleep(0)


RUN5 = re.compile(r"\d{5,}")


def leaks(o):
    out = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(k)
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            out.extend(f"数字 {s}" for s in RUN5.findall(x))
            out.extend(f"名字 {n}" for n in NAMES if n in x)
            if ":GroupMessage:" in x or ":FriendMessage:" in x:
                out.append(f"UMO {x[:30]}")

    walk(o)
    return out


async def section_b6():
    print("\n[B6 装了假天使之心（只管群）：私聊照常攒，群里照常让路（alive-02）]")
    ctx = FakeCtx()
    ctx.all = [star("astrbot_plugin_angel_heart", "天使之心")]
    p = make(ctx)
    check(p.yield_reason("gather") == "angel_heart" and p.yield_reason("gather", private=True) == ""
          and not p.active("gather") and p.active("gather", Ev("", U1, "阿木木", "x")),
          "让路：群里让（装了 angel_heart），私聊不让")
    e1, e2 = Ev("", U1, "阿木木", "在吗"), Ev("", U1, "阿木木", "问你个事情好不好呀")
    for e in (e1, e2):
        await arrive(p, e)
    t1 = asyncio.ensure_future(p.on_waiting(e1))
    await asyncio.sleep(0.05)
    t2 = asyncio.ensure_future(p.on_waiting(e2))
    await asyncio.gather(t1, t2)
    check(e1.is_stopped() and not e2.is_stopped() and e2.message_str == "在吗\n问你个事情好不好呀",
          "私聊连发两条：前一条让位、并成一次回（以前装了天使之心就一条一条回）", (e1.is_stopped(), e2.message_str))
    p.gather.last_msg[f"{pumo(U1)}|{U1}"] -= 5  # 他上一条是 5 秒前发的（刚发完 0.3 秒内来的「正在输入」当成晚到的，不算）
    await p.on_message(NoticeEv("", U1, typing_raw()))
    check(isinstance(p.gather.typing_at.get(f"{pumo(U1)}|{U1}"), dict), "私聊的「正在输入」照常记（on_notice 带 event 问让不让路）",
          p.gather.typing_at)
    p.gather.recalled.clear()
    await p.on_message(NoticeEv("", U1, {"notice_type": "friend_recall", "message_id": "x9"}))
    check("x9" in p.gather.recalled, "私聊的撤回通知照常记")
    g1 = await arrive(p, Ev(G1, U2, "小橙子", "帮我看看这个", at=True))
    await p.on_waiting(g1)
    check(p.gather._msg(g1) is None and not g1.is_stopped() and g1.get_extra("fatfish_ask") is None,
          "群里照常让路：攒一攒不记、不等、不并（交给天使之心）")
    st = p.status_text()
    check("等他说完再回：开（群里停用了，交给 angel_heart；私聊照常）" in st and "装了 angel_heart：" in st,
          "/活人感：写明「群里停用了、私聊照常」（v0.7.0 大白话：让路 → 停用了，交给它）", st[:240])
    snap = p.snapshot()
    gm = snap["alive"]["modules"]["gather"]
    fd = {x["label"]: x for x in snap["alive"]["yield"]["found"]}
    check(gm["yield"] == "angel_heart" and gm["yield_private"] == "" and fd["angel_heart"]["where"]["gather"] == "group"
          and set(fd["angel_heart"]["mods"]) == {"gather", "rhythm", "budget"} and fd["angel_heart"]["why"][0],
          "面板：攒一攒「群里让路、私聊照常」，让路记录里每一块写着在哪让、为什么", (gm, fd.get("angel_heart")))
    await stop_tasks(p)
    await p.terminate()


async def section_b7():
    print("\n[B7 私聊也让 / 只在私聊让 / 读配置文件 / 装上卸载马上重算（alive-02 / alive-gather-05 / 一.6）]")
    ctx = FakeCtx()
    ctx.all = [star("astrbot_plugin_group_chat_plus", config={"enable_private_chat": True, "private_enable_message_aggregator": True})]
    p = make(ctx)
    check(p.yield_reason("gather", private=True) == "group_chat_plus" and p.yield_reason("rhythm", private=True) == "",
          "group_chat_plus 开了私信聚合：攒一攒私聊也让")
    e = await arrive(p, Ev("", U3, "老王头", "在吗"))
    check(p.gather._msg(e) is None, "私聊让路时：攒一攒不记这条（交给它）")
    ctx.all = [star("astrbot_plugin_SpectreCore", config={"enabled_private": True})]
    p._yield_at = 0
    check(p.yield_reason("gather", private=True) == "SpectreCore", "SpectreCore 开了私聊回复：私聊也让")
    ctx.all = [star("astrbot_plugin_continuous_message", "消息防抖动"), star("astrbot_plugin_private_companion", "我会永远陪着你")]
    p._yield_at = 0
    check(p.yield_reason("gather", private=True) == "continuous_message、private_companion" and p.yield_reason("gather") == ""
          and p.yield_reason("repeat") == "private_companion" and p.yield_reason("repeat", private=True) == "",
          "消息防抖动 / 私聊陪伴：攒一攒只在私聊让，群里照常；私聊陪伴的跟复读只在群里让")
    st = p.status_text()
    check("等他说完再回：开（私聊停用了，交给 continuous_message、private_companion；群里照常）" in st
          and "等他说完再回（只在私聊）停用了（交给它）" in st,
          "/活人感：写明「私聊停用了、群里照常」「等他说完再回（只在私聊）停用了」", st[:300])
    check(any("continuous_message → 等他说完再回（只在私聊）" in x for x in lines_with("[兼容]")), "日志：让路那一行写明「（只在私聊）」")
    # （改测试：v0.6.1 起不读 data/config 里别的插件的配置文件 —— 文件里写着只管群，插件实例上看不到配置：按读不到（两边都让）；
    # 实例上的配置写着只管群：只在群里让）
    cfg_dir = p.data_dir.parent.parent / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "astrbot_plugin_debounce_config.json").write_text(json.dumps({"enabled": True, "usage_scope": "group"}), encoding="utf-8")
    ctx.all = [star("astrbot_plugin_debounce", "消息防抖")]
    p._yield_at = 0
    check(p.yield_reason("gather") == "debounce" and p.yield_reason("gather", private=True) == "debounce",
          "（v0.6.1）消息防抖的配置文件写着只管群、实例上看不到：不读那个文件，两边都让")
    ctx.all = [star("astrbot_plugin_debounce", "消息防抖", config={"enabled": True, "usage_scope": "group"})]
    p._yield_at = 0
    check(p.yield_reason("gather") == "debounce" and p.yield_reason("gather", private=True) == "",
          "消息防抖实例上的配置是只管群：只在群里让")
    # 装上 / 卸载：马上重算（不用等 20 秒）
    ah = star("astrbot_plugin_angel_heart", "天使之心")
    ctx.all = []
    p._yield_at = 0
    p.yield_reasons()
    ctx.all = [ah]
    await p.on_plugin_load(ah)
    check(p.yield_reason("gather") == "angel_heart", "on_plugin_loaded：别的插件装上 / 启用了 → 马上让路")
    await p.on_plugin_unload(SimpleNamespace(name="astrbot_plugin_angel_heart"))
    check(p.yield_reason("gather") == "", "on_plugin_unloaded：它在列表里还算启用着（AstrBot 先调钩子再改 activated）→ 按名字先排除，马上恢复")
    await p.on_plugin_load(ah)
    check(p.yield_reason("gather") == "angel_heart", "又装回来（重载）：马上又让路")
    await p.terminate()
    await p.on_plugin_unload(ah)
    check(p.yield_reason("gather") == "angel_heart", "关掉以后的旧实例收到钩子：什么都不做（不拿旧数据写存档）")


async def section_b8():
    print("\n[B8 排队补一句（4.29，alive-gather-01）：旧的停掉、撤销登记；补不带 @ 的那句；4.30 不走]")
    ctx = FakeCtx()
    p = make(ctx)
    e1 = await arrive(p, Ev("", U3, "老王头", "在吗"))
    await p.on_waiting(e1)
    m1 = p.gather._msg(e1)
    bt = p.budget.b.today()["pass"]
    n_pass = int(bt.get("private", 0))
    check(not e1.is_stopped() and m1.queued_at is not None and n_pass == 1, "第一条等完、各道闸放行：记成「排着」（省 token 记了一次放行）")
    e2 = await arrive(p, Ev("", U3, "老王头", "我想请教你一个问题"))
    await p.on_waiting(e2)
    check(not e2.is_stopped() and e2.message_str == "在吗\n我想请教你一个问题" and m1.late_by is p.gather._msg(e2),
          "排着还没轮到，他又补了一句：后来那条接走、并成一条", e2.message_str)
    n0 = len(CAP.lines)
    await p.on_llm_req_first(e1, req_of(e1))
    check(e1.is_stopped() and int(p.budget.b.today()["pass"].get("private", 0)) == 1,
          "排着的那一轮拿到锁：停掉（不叫模型），省 token 的放行记数撤回来（只算一次）", p.budget.b.today()["pass"])
    td = p.gather._today()
    check(td["late_merged"] == 1 and lines_with("[攒一攒]", "排着队还没轮到", since=n0), "今天的数 late_merged、日志一行", td)
    check(p.budget.ungate(e1) is False, "撤一次就够（再撤不动）")
    await p.on_llm_req_first(e2, req_of(e2))
    check(not e2.is_stopped(), "接走的那一轮照常回（只回一次）")
    # 群里：「正在回话」、等回登记都撤销；他补的不带 @ 的那句并进请求
    p2 = make(ctx, rhythm={"enable": True})
    g1 = await arrive(p2, Ev(G1, U1, "阿木木", "帮我看看这个", at=True))
    await p2.on_waiting(g1)
    gk = gk_of(G1)
    t1 = p2.rhythm.busy.get(gk)
    check(t1 and (g1.get_extra("alive_ask") or {}).get("mid") and id(g1) in p2.send.asks.g.get(umo_of(G1), {}),
          "群里 @ 的那条放行了：群聊节奏记了「正在回话」、发消息登记了「他在等她回」")
    g2 = await arrive(p2, Ev(G1, U1, "阿木木", "还有这张图呢", at=True))
    await p2.on_waiting(g2)
    t2 = p2.rhythm.busy.get(gk)
    await p2.on_llm_req_first(g1, req_of(g1))
    check(g1.is_stopped() and id(g1) not in p2.send.asks.g.get(umo_of(G1), {}) and g1.get_extra("alive_ask") is None
          and g1.get_extra("alive_busy") is None and p2.rhythm.busy.get(gk) == t2,
          "被停的那一轮：发消息的等回登记撤掉；「正在回话」只撤自己那一笔（后来那条记的不动）")
    g3 = Ev(G1, U2, "小橙子", "x", at=True)
    p2.rhythm.mark_busy(g3)
    check(p2.rhythm.unmark_busy(g3) and p2.rhythm.busy.get(gk) == t2 and not p2.rhythm.unmark_busy(g3),
          "「正在回话」撤销：退回记之前的那个时间；只撤一次")
    await p2.terminate()
    p3 = make(ctx)
    a1 = await arrive(p3, Ev(G2, U4, "大头鲢", "帮我看看这个", at=True))
    await p3.on_waiting(a1)
    await arrive(p3, Ev(G2, U4, "大头鲢", "就是这张图"))  # 没 @：不叫模型（quiet）
    await arrive(p3, Ev(G2, U4, "大头鲢", "你看", comps=[Comp.At(qq=U5), Comp.Plain(text="你看")]))  # @ 别人：aside
    rq = req_of(a1)
    await p3.on_llm_req_first(a1, rq)
    rows = list(p3.gather.recent)
    check(not a1.is_stopped() and rq.prompt == "帮我看看这个\n就是这张图" and a1.message_str == "帮我看看这个\n就是这张图"
          and p3.gather._today()["late_added"] == 1,
          "排着队的时候他补的不带 @ 的话：并进这一轮的请求（@ 别人那句不并）", (rq.prompt, a1.message_str))
    check(rows and "排队时他又补了 1 句：并进这一轮" in rows[-1].get("why", []) and not leaks(p3.snapshot()["gather"]["recent"]),
          "面板「为什么等」多一条「排队时他又补了 1 句」（打码）", rows[-1:])
    await p3.terminate()
    # 4.30（any_sender）、开关关了：不记「排着」，不接走
    for label, kw in (("4.30（运行中追加谁的话都并）", {"steering": "any_sender"}), ("late_merge 关了", {"gather": dict(FASTG, late_merge=False)})):
        p4 = make(ctx, **kw)
        b1 = await arrive(p4, Ev("", U6, "小橙子", "在吗"))
        await p4.on_waiting(b1)
        b2 = await arrive(p4, Ev("", U6, "小橙子", "我想请教你一个问题"))
        await p4.on_waiting(b2)
        await p4.on_llm_req_first(b1, req_of(b1))
        check(p4.gather._msg(b1).queued_at is None and not b1.is_stopped() and b2.message_str == "我想请教你一个问题",
              f"{label}：不记「排着」、不接走（各回各的，跟以前一样）", b2.message_str)
        await p4.terminate()
    await p.terminate()


async def section_b9():
    print("\n[B9 正在输入：状态制（alive-gather-04）]")
    ctx = FakeCtx()
    p = make(ctx, gather=dict(FASTG, base_sec=0.3, typing_hold_sec=10.0))
    gm = p.gather
    now = [1000.0]
    gm._now = lambda: now[0]
    key = f"{pumo(U4)}|{U4}"
    msg = SimpleNamespace(key=key, t=1000.0)
    gm.last_msg[key] = 1000.0
    now[0] = 1000.2
    gm._typing_note(key, typing_raw())
    check(not gm._typing(msg) and gather_mod.TYPING_STALE_AFTER_MSG <= 0.5,
          "他刚发出一条（0.3 秒内）来的「正在输入」：当成发之前那段晚到的，不算又在打（窗口很短，不漏他马上接着打的）")
    now[0] = 1001.5
    gm._typing_note(key, typing_raw())
    now[0] = 1008.0
    check(gm._typing(msg), "收到「正在输入」以后没停、也没发：一直算在打（不再是 6 秒内才算）")
    now[0] = 1010.5
    check(not gm._typing(msg), "从他最后一条消息算到了上限（10 秒）：不等了")
    now[0] = 1002.0
    gm.typing_at.pop(key, None)
    gm._typing_note(key, typing_raw())
    now[0] = 1003.0
    gm._typing_note(key, typing_raw(False))
    now[0] = 1003.2
    a = gm._typing(msg)
    now[0] = 1003.4
    gm._typing_note(key, typing_raw(False))  # 重复的停止：不往后推
    now[0] = 1003.5
    check(a and not gm._typing(msg) and gm.typing_at[key]["stop"] == 1003.0,
          "收到停止：从停止那一刻再按基础（0.3 秒）等一下；重复的停止通知不往后推")
    now[0] = 1004.0
    gm._typing_note(key, typing_raw())
    check(gm._typing(msg) and not gm.typing_at[key]["stop"], "停了又打：重新算在打")
    now[0] = 1004.5
    gm._typing_note(key, {"event_type": 1, "status_text": ""})
    check(gm.typing_at[key]["stop"] == 1004.5, "带着 status_text 就看字：event_type 还是 1、字是空的 → 停了（NapCat 停的时候发空的那句）")
    gm.typing_at.pop(key, None)
    gm._typing_note(key, {"event_type": 1})
    check(gm._typing(msg), "没带 status_text：看 event_type=1")
    gm._now = time.time
    gm.arrive(Ev("", U4, "大头鲢", "好的"))
    check(key not in gm.typing_at, "他发出一条消息：「正在输入」清掉（只认这条之后新来的通知）")
    await p.on_message(NoticeEv(G1, U4, dict(typing_raw(), group_id=int(G1))))
    check(f"{umo_of(G1)}|{U4}" not in gm.typing_at, "只管私聊：群里的「正在输入」不记")
    check(any("[正在输入]" in x and "event_type" in x for x in CAP.lines), "debug 日志记了通知的节奏（真 NapCat 会不会重复发、停的时候发不发）")
    # 上限：新的 typing_hold_sec；老用户改过 typing_extra_sec、没动新的 → 照搬
    for kw, want in (({}, 25.0), ({"typing_extra_sec": 3.0}, 3.0), ({"typing_hold_sec": 12.0}, 12.0),
                     ({"typing_extra_sec": 3.0, "typing_hold_sec": 12.0}, 12.0), ({"typing_hold_sec": 0}, 8.0)):
        q = make(ctx, gather=kw)
        got = q.gather.typing_cap()
        check(got == want and q.gather._core_cfg()["typing_extra_sec"] == want,
              f"上限换算 {kw or '默认'} → {want:g} 秒（换算成 core 的 typing_extra_sec 传进去，core 的语义不变）", got)
        await q.terminate()
    check(json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))["gather"]["items"]["typing_extra_sec"]["default"] == 8.0,
          "老的 typing_extra_sec 默认还是 8（键只增不减）")
    # 真等一轮：一直显示在输入 → 等到上限（从他最后一条算）就回
    p2 = make(ctx, gather=dict(FASTG, base_sec=1.3, typing_hold_sec=2.2))
    e = await arrive(p2, Ev("", U5, "小橙子", "我跟你讲"))
    t0 = time.time()
    task = asyncio.ensure_future(p2.gather.wait(e))
    await asyncio.sleep(1.1)
    await p2.on_message(NoticeEv("", U5, typing_raw()))
    await task
    took = time.time() - t0
    m = p2.gather._msg(e)
    check(2.0 <= took <= 5.0 and (m.more or {}).get("typed"), f"一直显示在输入（没停也没发）：等到上限 2.2 秒附近就回（这次 {took:.2f} 秒）",
          (took, m.more))
    check(any("他还在输入" in w for w in (p2.gather.recent[-1].get("why") or [])), "面板「为什么等」写着「他还在输入：多等 N 秒」",
          list(p2.gather.recent)[-1:])
    await p2.terminate()
    await p.terminate()


async def section_b10():
    print("\n[B10 为什么等：同一个门槛记面板和日志、带原因、打码（alive-gather-08）]")
    ctx = FakeCtx()
    p = make(ctx, gather=dict(FASTG, tail_vague=True, tail_ask=False, tail_extra_sec=0.4, pic_extra_sec=1.5))
    n0, r0 = len(CAP.lines), len(p.gather.recent)
    for text in ("这是啥？", "在吗", "我今天到家了"):
        e = await arrive(p, Ev("", U1, "阿木木", text))
        await p.gather.wait(e)
    check(len(p.gather.recent) == r0 and not lines_with("[攒一攒]", "才回", since=n0),
          "问句 / 很短 / 普通的一句：没多等，不记、不写日志（群里每次 @ 不刷一行）")
    e = await arrive(p, Ev("", U1, "阿木木", "问你个事"))
    await p.gather.wait(e)
    row = p.gather.recent[-1]
    check(len(p.gather.recent) == r0 + 1 and row["n"] == 1 and any("开场白" in w for w in row["why"]),
          "只有一条、但有额外等待（开场白多等）：记一条，带原因", row)
    check(lines_with("[攒一攒]", "才回（为什么等：", "开场白", since=n0), "日志一轮一行，写着为什么等")
    e = await arrive(p, Ev("", U1, "阿木木", "", comps=[Comp.Image(file="https://example.com/a.png")]))
    await p.gather.wait(e)
    row = p.gather.recent[-1]
    check(row["n"] == 1 and any("只发了图" in w for w in row["why"]) and row["waited"] >= 1.6,
          "只有图多等 1.5 秒：等超过 基础 + 1 秒 → 也记（原因写着只发了图）", row)
    e1, e2 = Ev("", U2, "小橙子", "在吗"), Ev("", U2, "小橙子", "我想请教你一个问题")
    for e in (e1, e2):
        await arrive(p, e)
    await asyncio.gather(p.gather.wait(e1), p.gather.wait(e2))
    row = p.gather.recent[-1]
    check(row["n"] == 2 and "why" in row and lines_with("[攒一攒]", "连着发了 2 条", since=n0), "并过的照样记（日志照旧「连着发了 N 条」）", row)
    snap = p.snapshot()
    sl = snap["gather"]["slow"]
    check(sl["turns"] >= 6 and sl["avg"] > 0 and sl["top"] and sl["top"][0]["waited"] >= sl["top"][-1]["waited"],
          "面板：今天平均等几秒、最慢的 5 次（从慢到快）", sl)
    check(not leaks(snap["gather"]) and not leaks(lines_with("[攒一攒]", since=n0)),
          "面板「最近几轮」「最慢的 5 次」和日志：没有 5 位以上的数字、没有名字全名、没有 UMO", leaks(snap["gather"])[:4])
    check(snap["gather"]["today"]["previewed"] == 1 and snap["gather"]["today"]["slow"] >= 2, "今天的数：开场白多等几次、等得久的几轮",
          snap["gather"]["today"])
    await p.terminate()


async def section_b11():
    print("\n[B11 「正在输入」小任务（alive-C3）]")
    ctx = FakeCtx()
    p = make(ctx)
    bot = FakeBot()
    e = await arrive(p, Ev("", U1, "阿木木", "在吗", bot=bot))
    await p.on_waiting(e)
    await asyncio.sleep(0.05)
    calls = [kw for a, kw in bot.calls if a == "set_input_status"]
    check(calls == [{"user_id": int(U1), "event_type": 1}] and p.send.daily.today()["typing_shown"] == 1,
          "私聊各道闸都放行了：告诉 QQ「对方正在输入」（set_input_status，event_type=1）", bot.calls)
    task = p.send._tasks.get(id(e))
    p.send.arm(e)  # 发送前那一步：要发了
    await asyncio.sleep(0.01)
    check(task is not None and task.done() and id(e) not in p.send._tasks, "要发第一段了（arm）：「正在输入」不再刷")
    # 被拦的轮次：前一条让位（停掉）的不调
    bot2 = FakeBot()
    f1, f2 = Ev("", U2, "小橙子", "在吗", bot=bot2), Ev("", U2, "小橙子", "我想请教你一个问题", bot=bot2)
    for x in (f1, f2):
        await arrive(p, x)
    t1 = asyncio.ensure_future(p.on_waiting(f1))
    await asyncio.sleep(0.05)
    t2 = asyncio.ensure_future(p.on_waiting(f2))
    await asyncio.gather(t1, t2)
    await asyncio.sleep(0.05)
    check(f1.is_stopped() and len([a for a, _ in bot2.calls if a == "set_input_status"]) == 1 and id(f1) not in p.send._tasks,
          "被拦下的那一轮（让位给后一条）不调，只有真要回的那一轮调一次", bot2.calls)
    stopped = await arrive(p, Ev("", U3, "老王头", "在吗", bot=bot2))
    stopped.stop_event()
    check(p.send.typing_start(stopped) is None, "已经被停掉的轮次：不起")
    await stop_tasks(p)
    # 排着队被后来那句接走的：马上停
    bot3 = FakeBot()
    h1 = await arrive(p, Ev("", U4, "大头鲢", "在吗", bot=bot3))
    await p.on_waiting(h1)
    h2 = await arrive(p, Ev("", U4, "大头鲢", "我想请教你一个问题", bot=bot3))
    await p.on_waiting(h2)
    tk = p.send._tasks.get(id(h1))
    await p.on_llm_req_first(h1, req_of(h1))
    await asyncio.sleep(0.01)
    check(h1.is_stopped() and (tk is None or tk.done()), "排着的那一轮被接走、停掉了：它的「正在输入」马上停")
    await stop_tasks(p)
    # 第一次失败：这个平台 1 小时不再调
    n0 = len(CAP.lines)
    bad = FakeBot(fail={"set_input_status"})
    k1 = await arrive(p, Ev("", U5, "小橙子", "在吗", bot=bad))
    await p.on_waiting(k1)
    await asyncio.sleep(0.05)
    k2 = await arrive(p, Ev("", U5, "小橙子", "好的谢谢你", bot=bad))
    await p.on_waiting(k2)
    await asyncio.sleep(0.05)
    check(len(bad.calls) == 1 and p.send._off_now(k2, "typing") and lines_with("[发消息]", "调不通", "1 小时内不再调", since=n0),
          "第一次就调不通：记成不支持，1 小时内不再调（日志一条）", bad.calls)
    check(f"{PID}:typing" in p.send.snapshot()["typing_off"], "面板看得到哪个平台调不通、停着")
    for r, want in ((None, True), ({}, True), ({"retcode": 0, "status": "ok"}, True), ({"retcode": 100, "status": "failed"}, False),
                    ("set input status success", True), ("failed", False), (False, False)):
        check(send_mod.receipt_ok(r) is want, f"回执 {r!r} → {'算成了' if want else '算没成'}")
    await stop_tasks(p)
    # 打字节奏补等的时候：私聊接着刷新
    bot4 = FakeBot()
    w = Ev("", U6, "小橙子", "在吗", bot=bot4)
    check(p.send._typing_during(w, 1.5) is None, "这个平台调不通、停着的那一小时：补等的时候也不刷")
    p.send._off.clear()  # 一小时以后
    tk = p.send._typing_during(w, 1.5)
    await asyncio.sleep(0.05)
    check(tk is not None and [a for a, _ in bot4.calls] == ["set_input_status"], "打字节奏补等的时候：私聊接着显示「正在输入」")
    if tk is not None:
        tk.cancel()
    check(p.send._typing_during(w, 0.5) is None and p.send._typing_during(Ev(G1, U6, "小橙子", "x", bot=bot4), 2.0) is None,
          "补等不到 1 秒、群里：不刷")
    # 群里：贴表情默认关；开了到点贴、发出第一段撤
    gbot = FakeBot()
    gx = await arrive(p, Ev(G1, U1, "阿木木", "帮我看看这个", at=True, bot=gbot))
    await p.on_waiting(gx)
    await asyncio.sleep(0.05)
    check(not gbot.calls and p.send.conf("ack_emoji") is False, "群里：贴表情默认关（群里人人都看得到），也不调「正在输入」", gbot.calls)
    await stop_tasks(p)
    await p.terminate()
    old = (send_mod.ACK_AFTER, send_mod.ACK_POLL)
    send_mod.ACK_AFTER, send_mod.ACK_POLL = 0.05, 0.02
    try:
        p2 = make(ctx, send={"ack_emoji": True})
        gbot = FakeBot()
        gy = await arrive(p2, Ev(G1, U2, "小橙子", "帮我看看这个", at=True, bot=gbot))
        await p2.on_waiting(gy)
        await asyncio.sleep(0.15)
        sets = [kw.get("set") for a, kw in gbot.calls if a == "set_msg_emoji_like"]
        p2.send.arm(gy)  # 要发了：贴着的表情不 cancel（它自己撤）
        gy.set_extra("alive_sent_any", True)
        await asyncio.sleep(0.12)
        sets2 = [kw.get("set") for a, kw in gbot.calls if a == "set_msg_emoji_like"]
        check(sets == [True] and sets2 == [True, False] and gbot.calls[0][1].get("message_id") == gy.message_obj.message_id,
              "ack_emoji 开了：@ 它以后到点还没发 → 给那条贴表情；发出第一段 → 撤掉", gbot.calls)
        await stop_tasks(p2)
        await p2.terminate()
    finally:
        send_mod.ACK_AFTER, send_mod.ACK_POLL = old


def section_b12():
    print("\n[B12 源码 / 配置]")
    src = (d / "main.py").read_text(encoding="utf-8")
    wait = src.split("async def on_waiting(", 1)[-1].split("\n    @filter", 1)[0]
    order = [wait.find(x) for x in ("self.gather.wait(event)", "self._quiet_stop(event)", "self.rhythm.closing_stop(event)",
                                    "self.budget.gate(event)", "self.send.waiting(event)", "self.gather.queued(event)",
                                    "self.send.typing_start(event)")]
    check(all(x >= 0 for x in order) and order == sorted(order),
          "on_waiting：攒一攒 → 免打扰 → 私聊收尾 → 省 token → 正在回话 / 等回登记 → 记「排着」→「正在输入」（各道闸放行后才起）", order)
    first = src.split("async def on_llm_req_first(", 1)[-1].split("\n    @filter", 1)[0]
    check("@filter.on_llm_request(priority=FIRST_PRIORITY)" in src and "FIRST_PRIORITY = sys.maxsize" in src
          and "await " not in first.split('"""', 2)[-1] and "self.gather.started(event, req)" in first
          and first.find("self.budget.ungate(event)") < first.find("self.rhythm.unmark_busy(event)") < first.find("self.send.unwait(event)"),
          "最高优先级的 on_llm_request：同步做完（不 await），停掉以后撤销省 token / 正在回话 / 等回登记")
    check("on_llm_request(priority=LATE_PRIORITY)" in src and '@_hook("on_plugin_loaded")' in src and '@_hook("on_plugin_unloaded")' in src,
          "防伪造那一步没动；装上 / 卸载钩子用 _hook 挂（老版本没有就不挂）")
    gsrc = (d / "modules" / "gather_mod.py").read_text(encoding="utf-8")
    notice = gsrc.split("def on_notice(", 1)[-1].split("\n    def ", 1)[0]
    wsrc = gsrc.split("async def _wait(", 1)[-1].split("\n    def ", 1)[0]
    check("self._on(event)" in notice and "self._on()" not in notice and "self._on(event)" in wsrc and "self._on()" not in wsrc,
          "攒一攒：on_notice（正在输入 / 撤回）和 _wait 都带 event 问让不让路")
    sch = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
    gi, si = sch["gather"]["items"], sch["send"]["items"]
    keys = list(gi)
    new = {"late_merge": True, "tail_preview": True, "tail_clause": True, "typing_hold_sec": 25.0}
    check(all(gi[k]["default"] == v and gi[k].get("condition") == {"show_advanced": True} and keys.index(k) < keys.index("show_advanced")
              and len(gi[k]["hint"]) <= 120 and gi[k]["description"] for k, v in new.items()) and keys[-1] == "show_advanced",
          "攒一攒的四个新键：默认值对、挂「显示这一组的高级项」、在它前面、提示 ≤ 120 字")
    sd = importlib.import_module(f"{PKG}.core.send")
    check(si["typing_status"]["default"] is True and si["ack_emoji"]["default"] is False
          and set(si) == set(sd.DEFAULTS) and all(si[k]["default"] == sd.DEFAULTS[k] for k in si)
          and "condition" not in si["typing_status"] and len(si["ack_emoji"]["hint"]) <= 120,
          "发消息的两个新键：正在输入默认开、群里贴表情默认关；core/send.DEFAULTS 同步（整组收着，不挂 condition）")
    dr = importlib.import_module(f"{PKG}.core.doctor")
    refs = dr.refs()
    check("gather.typing_hold_sec" in refs and "gather.late_merge" in refs and "gather.tail_preview" in refs and 10 <= len(dr.FAQ) <= 13,
          "「哪里不对」：回得太慢 / 回了两遍 两行多了新的几项（没加新行）")
    six = [m.group(0)[:2] + "…" for m in re.finditer(r"\d{6,}", Path(__file__).read_text(encoding="utf-8"))]
    check(not six, "这个文件里没有 6 位以上的连续数字", six)


async def module_flow():
    await section_b6()
    await section_b7()
    await section_b8()
    await section_b9()
    await section_b10()
    await section_b11()


asyncio.run(module_flow())
section_b12()
ALOG.removeHandler(CAP)
done()
