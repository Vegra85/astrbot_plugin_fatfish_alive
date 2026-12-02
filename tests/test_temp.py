#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""「这一阵」（v0.7.0 统一做法十一.4：面板设的临时设置，到点自己恢复）接到活人感各个判断点上的那几处 —— 纯逻辑，不用装 AstrBot：
python tests/test_temp.py [插件目录 默认上一层]

  1 临时档位（core/conf.temp_preset）：这一段里 Sub 按临时档位给值（配置是「自定义」也照样盖），出了这一段照配置；
    两个异步任务各管各的（不串到别的群）；temp_preset(None) 把外面的临时档位关掉
  2 先别主动说话（core/rhythm.Rhythm.held）：当成冷却 —— cooling() 是真的、被 @ 回了一句也不进「聊着」、uncool 清不掉它；held 出错当没设
  3 临时免打扰（core/quiet.merge_temp）：就当现在在免打扰时段里（span「临时到 09:00」、还有几分钟）；配置的时段更晚结束照配置；
    「免打扰时被 @ 也不回」照配置；过了点的不算
  4 等他说完再回（core/gather）：这条带着这个群临时档位的「基础等几秒」，到点时间按它算；别的群照共用的配置
  5 体检（core/selfcheck）：有临时设置时一条提示「这一阵有临时设置」（指去面板），没有不出；没挂位置表时「去哪改」退回只写名字
号码都是编的；文件里没有 6 位以上的连续数字。"""

import asyncio
import sys
from pathlib import Path

d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(d))
RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:600]}"))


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
    from core import conf as cf  # noqa: E402
    from core import gather as G  # noqa: E402
    from core import quiet as Q  # noqa: E402
    from core import rhythm as R  # noqa: E402
    from core import selfcheck as SC  # noqa: E402
except ImportError as e:
    check(False, "core 的几个文件都在", e)
    done()

# ═══════════════ 1 临时档位 ═══════════════
print("[1 临时档位：这一段里按临时档位，出了这一段照配置；异步任务各管各的]")
check(hasattr(cf, "temp_preset") and hasattr(cf, "effective_preset") and cf.TEMP_PRESETS == ("quiet", "chatty"),
      "core/conf 有 temp_preset / effective_preset，临时档位只有「安静」「话多」两种")
root = {"alive": {"preset": "custom"}, "rhythm": {"reply_prob": 0.2, "max_turns": 7}, "gather": {"base_sec": 2.5}}
rh, ga = cf.Sub(root, "rhythm"), cf.Sub(root, "gather")
check(rh.get("reply_prob") == 0.2 and rh["max_turns"] == 7 and cf.effective_preset(root) == "custom",
      "没有临时档位：照配置（自定义 → 你填的）")
with cf.temp_preset("quiet"):
    check(rh.get("reply_prob") == 0.1 and rh["max_turns"] == 3 and ga.get("base_sec") == 3.0 and cf.effective_preset(root) == "quiet"
          and dict(rh.items())["reply_prob"] == 0.1,
          "临时按「安静」：档位管的项按安静档（配置是「自定义」也照样盖；get / [] / items 都一样）", (rh.get("reply_prob"), rh["max_turns"]))
    with cf.temp_preset(None):
        check(rh.get("reply_prob") == 0.2 and cf.effective_preset(root) == "custom", "temp_preset(None)：把外面的临时档位关掉（照配置）")
    with cf.temp_preset("chatty"):
        check(rh.get("reply_prob") == 0.5 and rh["max_turns"] == 8, "里面再包一层「话多」：按话多")
    check(rh.get("reply_prob") == 0.1, "出了里面那层：回到安静")
check(rh.get("reply_prob") == 0.2 and ga.get("base_sec") == 2.5, "出了这一段：照配置")
with cf.temp_preset("default"):
    check(rh.get("reply_prob") == 0.2, "认不出的临时档位（「默认」不是临时档位）：照配置")
check(cf.Sub({"alive": {"preset": "chatty"}, "rhythm": {}}, "rhythm").get("reply_prob") == 0.5, "没有临时档位时配置的档位照旧管")
with cf.temp_preset("quiet"):
    check(cf.Sub({"alive": {"preset": "chatty"}, "rhythm": {}}, "rhythm").get("reply_prob") == 0.1, "临时档位盖过配置的档位（话多 → 这一阵安静）")
    check(cf.Sub(root, "guard").get("x", 9) == 9, "不归档位管的分组：不受影响")


async def _task(p, out, key):
    with cf.temp_preset(p):
        await asyncio.sleep(0.01)
        out[key] = rh.get("reply_prob")
        await asyncio.sleep(0.01)
        out[key + "2"] = rh.get("reply_prob")


async def _both():
    out = {}
    await asyncio.gather(_task("quiet", out, "a"), _task("chatty", out, "b"), _task(None, out, "c"))
    return out


got = asyncio.run(_both())
check(got == {"a": 0.1, "a2": 0.1, "b": 0.5, "b2": 0.5, "c": 0.2, "c2": 0.2}, "三个群同时在处理（异步交错）：各按各的，不串", got)
check(rh.get("reply_prob") == 0.2, "都处理完了：外面照配置")

# ═══════════════ 2 先别主动说话 ═══════════════
print("\n[2 先别主动说话：当成冷却；被 @ 回了也不进聊着；uncool 清不掉；held 出错当没设]")
held = {"napcat:7001": True}
rr = R.Rhythm(R.Conf({"enable": True, "rhythm_enable": True, "online_min": 5, "online_max": 5, "cooldown_min": 10}),
              held=lambda g, now: held.get(g, False))
check(rr.cooling("napcat:7001", 1000.0) and rr.is_held("napcat:7001") and not rr.cooling("napcat:7002", 1000.0),
      "设了的群：cooling() 是真的；别的群不受影响")
check(rr.spoke("napcat:7001", True, 1000.0) is None and rr.st("napcat:7001")["mode"] == "lurk",
      "被 @ 回了一句：不进「聊着」（跟刚收尾一样）")
check(rr.spoke("napcat:7002", True, 1000.0) == "enter", "别的群照常进「聊着」")
rr.uncool("napcat:7001")
check(rr.cooling("napcat:7001", 1001.0), "uncool（清掉「聊完先歇一会儿」）清不掉面板设的先别主动说话")
held["napcat:7001"] = False
check(not rr.cooling("napcat:7001", 1002.0) and rr.spoke("napcat:7001", True, 1002.0) == "enter", "撤销 / 到点以后：照常")


def _boom(g, now):
    raise RuntimeError("x")


rb = R.Rhythm(R.Conf({"enable": True, "rhythm_enable": True}), held=_boom)
check(not rb.cooling("napcat:7001", 5.0) and not rb.is_held("napcat:7001"), "held 出错：当没设（照常）")
check(not R.Rhythm().cooling("napcat:7001", 5.0), "没给 held（老的调用方）：只看收尾冷却")

# ═══════════════ 3 临时免打扰 ═══════════════
print("\n[3 临时免打扰：就当在免打扰时段里；配置的时段更晚结束照配置；被 @ 回不回照配置]")
check(hasattr(Q, "merge_temp"), "core/quiet 有 merge_temp")
off = {"on": False, "span": "", "left_min": 0, "at_too": False, "spans": []}
mt = Q.merge_temp(off, 1000.0 + 2 * 3600, 1000.0, "16:00")
check(mt["on"] and mt["span"] == "临时到 16:00" and mt["left_min"] == 120 and mt.get("temp") and mt["at_too"] is False
      and off["on"] is False,
      "没在免打扰 + 临时免打扰 2 小时：on、「临时到 16:00」、还有 120 分钟；原来那份不改", mt)
check(Q.stop_why(mt, kind=None, woken=True) == "" and Q.stop_why(mt, kind="follow", woken=True)
      and Q.stop_why(mt, kind=None, woken=False) and Q.stop_why(mt, private=True) == "",
      "跟免打扰时段一样拦：被 @ 照回、接话 / 主动回复拦、私聊不管")
check(Q.stop_why(dict(mt, at_too=True), kind=None, woken=True), "「免打扰时被 @ 也不回」开着：被 @ 也不回（照配置）")
cfg_on = {"on": True, "span": "01:00-07:00", "left_min": 300, "at_too": False}
mk = Q.merge_temp(cfg_on, 1000.0 + 3600, 1000.0, "16:00")
check(mk["span"] == "01:00-07:00" and mk["left_min"] == 300 and mk.get("temp_until") and not mk.get("temp"),
      "配置的时段本来就开着、而且更晚结束：照配置的（多拦的那个）", mk)
check(Q.merge_temp(off, 900.0, 1000.0) == off and Q.merge_temp(off, "乱写", 1000.0) == off, "过了点的、写坏的：不算")
check("临时到" in Q.merge_temp(off, 1000.0 + 600, 1000.0)["span"], "没给钟点也写得出「临时到 HH:MM」")
check(Q.ask_why(mt, "extra", "napcat:GroupMessage:7001").startswith("免打扰时段（临时到 16:00"), "别的插件问 ask()：群里主动说不行（写临时到几点）")

# ═══════════════ 4 等他说完再回：这个群的「基础等几秒」═══════════════
print("\n[4 等他说完再回：这条带着这个群临时档位的「基础等几秒」，别的群照共用的配置]")
gt = G.Gatherer({"base_sec": 2.0}, clock=lambda: 100.0)
m1 = gt.note("napcat:7001|30001", t=100.0, base=3.0)
gt.fill(m1, "好的我想想", state="carrier")
m2 = gt.note("napcat:7002|30002", t=100.0)
gt.fill(m2, "好的我想想", state="carrier")
d1, d2 = gt.deadline(gt.piles["napcat:7001|30001"], m1), gt.deadline(gt.piles["napcat:7002|30002"], m2)
check(m1.base == 3.0 and m2.base is None and abs(d1 - 103.0) < 1e-6 and abs(d2 - 102.0) < 1e-6 and gt.cfg["base_sec"] == 2.0,
      "临时「安静」的群：基础等 3 秒；别的群照配置 2 秒；共用的 cfg 没被改", (d1, d2, gt.cfg["base_sec"]))
m3 = gt.note("napcat:7003|30003", t=100.0, base="乱写")
check(m3.base is None, "写坏的基础秒数：当没给（照配置）")

# ═══════════════ 5 体检 ═══════════════
print("\n[5 体检：有临时设置时一条提示；没有不出]")
got = SC._ck_temp({"temp": {"n": 2, "text": "临时 2 条：所有群先别主动说话（到 16:00）；群#abcd 临时按「安静」档（到 18:00）"}})
check(got and got["id"] == "alive.temp" and got["status"] == "info" and got["ref"] == "panel:" and "撤销" in got["fix"]
      and "先别主动说话" in got["now"],
      "这一阵有临时设置：一条提示（不亮状态条），写着有哪几条、去面板撤销", got)
check(SC._ck_temp({"temp": {"n": 0, "text": ""}}) is None and SC._ck_temp({}) is None, "没有临时设置（全新安装）：不出这一条")
F = {"plugin": "p", "name": "n", "version": "0.7.0", "temp": {"n": 1, "text": "临时 1 条：所有群免打扰（到 16:00）"}}
rep = SC.checkup(F, checks=(("alive.temp", SC.G_ALIVE, SC._ck_temp),))
check(rep["summary"]["info"] == 1 and rep["items"][0]["where"], "体检结构里照样有去哪改（没挂位置表时退回只写名字）", rep["items"][0])
old = SC.WHERE
SC.WHERE = None
check(SC.where_of("plugin:alive.preset", {"alive": {"items": {"preset": {"description": "档位（新手只调这一项）"}}}}) == "「档位（新手只调这一项）」"
      and SC.where_of("astrbot:timezone") == "timezone",
      "没挂 fishkit 的位置表（只读 core 的单测）：本插件配置写中文名、AstrBot 的写键名")
SC.WHERE = old

done()
