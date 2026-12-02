#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""省 token 第二批（B11：alive-budget-02 / -05 / -06 / -09 / -11 / -12、alive-ux-06、alive-C4）的单元测试：
python tests/test_budget2.py [插件目录 默认上一层]

前一半只测 core/budget.py（按文件单独加载，跟 test_budget 一样：不引别的文件）：
  1 价格按模型匹配：完全一样 > 开头一样 > 包含、同一档长的优先；厂商前缀、版本号段不算；内置表只用家族级的键
  2 你填的「按模型的价格」覆盖内置表；改过那三个价 = 一律按它们算；都对不上按兜底三价；看不懂的行报出来
  3 峰谷价只乘 DeepSeek 官方接口：api_base 含 deepseek.com 才乘；不知道 api_base 时照旧乘（知道是别家的模型不乘）
  4 分用途记账（reply / judge / tail / line / rescue / other）、主回复的场合；分钟流水格式不变
  5 按天汇总：跨日、今天 / 昨天 / 本月 / 上月、留 90 天；按群按人的只留今天 + 昨天
  6 超过 24 小时的分钟流水压成小时：sums / spent 不变（窗口边上那一小时按比例）、「重新算」的那个小时留着分钟、存档读回来一样
  7 缓存命中率：最近 24 小时、每小时；持续偏低才给建议（这家根本不报命中数 / 量太少 / 命中率不低都不报）
  8 按群 / 按人：记账、最近 24 小时花得最多、每日上限超了只压接话 / 插话 / 冒泡（by=cap），有人找它照回；默认 0 不限
  9 建议（给体检）：没定价的模型、峰谷价开着却没走 DeepSeek 官方接口、命中率偏低
 10 显示货币：core 的 money() 照旧「$」；Budget.fmt / status_text(fmt=…) 能换；配置读法
 11 day_of：今天的数、跳过记录的日期按传进来的分
 12 配置：新键、默认值跟 DEFAULTS 一样、都收进「显示这一组的高级项」、hint ≤ 120 字
 13 老存档 / 坏存档：读得出来的读进来，坏的跳过
后一半用真 main.FatfishAlive + 假 AstrBot（要装 AstrBot；run_py.sh 给单测设了临时 ASTRBOT_ROOT）：
 B1 主回复这一轮用的哪个模型、走的哪个接口（原始返回 → selected_provider → 会话当前的对话模型；60 秒缓存；拿不到退回）
 B2 on_llm_resp 一路：按模型的价记、场合读 fatfish_budget、按群按人的键是打过码的 key
 B3 Anthropic / Gemini 原始结构认不出时退回 TokenUsage（alive-budget-11）
 B4 活人感自己调的：provider_id → 模型名 / 接口、记成 judge、算进那个群
 B5 别的插件经公开的 record_usage 交来的：一律算「别的插件交来的」；老写法照旧、出错返回 0
 B6 关了「开启省 token」照样记账（按用途也记）
 B7 每日上限在模块层：只压它自己想说的、ask() 也管；装了 cost_control / token_controller 让路、强制开又管
 B8 /省token：多的几行、金额按显示货币、没有 5 位以上的数字
 B9 显示货币：新装人民币、升级上来的写成美元（只写一次、跟别的升级一起只存一次配置）
 B10 命中率的原因：回话请求最后一步记人设哈希和对话记录条数（只读不改）、/reset 清掉
 B11 面板：打码、full=1 才有原号、货币、模型名里的长数字换成 #
 B12 让路表（cost_control / token_controller → 按群 / 按人的每日上限）、源码
号码都是编的 5 位数，名字是编的；文件里没有 6 位以上的连续数字。"""

import asyncio
import calendar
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

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_b2_root_"))
d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
PKG = d.name
spec = importlib.util.spec_from_file_location("budget_b2", d / "core" / "budget.py")
bm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bm)
Budget = bm.Budget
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


def utc(y, mo, da, h, mi=0, s=0):
    return float(calendar.timegm((y, mo, da, h, mi, s, 0, 0, 0)))


def near(a, b, eps=1e-12):
    return abs(float(a) - float(b)) <= eps


TUE_OFF = utc(2026, 10, 27, 5)  # 星期二 UTC 05:00：空闲（整点）
TUE_PEAK = utc(2026, 10, 27, 2)  # 星期二 UTC 02:00：高峰
UTCDAY = (lambda t: time.strftime("%Y-%m-%d", time.gmtime(t)))  # 按 UTC 分天（结果跟机器时区无关）
M = 1e6

# ═══════════════ 1 价格按模型匹配 ═══════════════
print("[1 价格按模型匹配：完全一样 > 开头一样 > 包含、长的优先；厂商前缀 / 版本号段不算]")
MP, BI = bm.match_price, bm.BUILTIN_PRICES


def hit(name, table=BI):
    m = MP(name, table)
    return (m[0], m[2]) if m else None


cases = {
    "deepseek-v4-pro": ("deepseek-v4-pro", "exact"),
    "deepseek-chat": ("deepseek", "prefix"),
    "deepseek-ai/DeepSeek-V3.2": ("deepseek", "exact"),  # 去掉 -v3.2 以后的家族名就是 deepseek
    "Pro/deepseek-ai/DeepSeek-R1": ("deepseek", "prefix"),
    "gpt-4o": ("gpt-4o", "exact"),
    "gpt-4o-mini-2024-07-18": ("gpt-4o-mini", "exact"),  # 日期段不算
    "gpt-4o-2024-08-06-x": ("gpt-4o", "prefix"),
    "chatgpt-4o-latest": ("gpt-4o", "contains"),
    "gpt-4.1-mini": ("gpt-4.1-mini", "exact"),
    "gpt-5.5": ("gpt-5", "prefix"),
    "claude-3-5-haiku-latest": ("haiku", "contains"),
    "claude-sonnet-4-5": ("sonnet", "contains"),
    "gemini-2.5-flash": ("gemini-flash", "exact"),
    "gemini-2.5-flash-lite": ("gemini-flash-lite", "exact"),
    "models/gemini-2.5-pro": ("gemini-pro", "exact"),
    "glm-4.5-flash": ("glm-flash", "exact"),
    "glm-4.6": ("glm", "exact"),
    "doubao-1.5-pro-32k": ("doubao-pro", "prefix"),
    "doubao-seed-1-6": ("doubao", "prefix"),
    "qwen-plus-latest": ("qwen-plus", "prefix"),
    "qwen3-max-preview": ("qwen3-max", "prefix"),
    "kimi-k2-turbo-preview": ("kimi", "prefix"),
    "moonshot-v1-8k": ("moonshot", "prefix"),
}
got = {k: hit(k) for k in cases}
bad = {k: (got[k], v) for k, v in cases.items() if got[k] != v}
check(not bad, f"{len(cases)} 个常见写法都对上了该对的那一条（厂商前缀、日期 / 版本号段、大小写不算）", bad)
check(all(hit(x) is None for x in ("fake-model", "o3-mini", "qwen3:8b", "", None, "   ")),
      "对不上的（本地模型、没收的家族、空的）：None（按兜底价）", [hit(x) for x in ("fake-model", "o3-mini", "qwen3:8b")])
T1 = [("gpt-4o-mini", (1, 1, 1)), ("gpt-4o", (2, 2, 2))]
check(MP("gpt-4o-mini", T1)[0] == "gpt-4o-mini" and MP("gpt-4o-mini-x", T1)[0] == "gpt-4o-mini" and MP("gpt-4o-y", T1)[0] == "gpt-4o",
      "同一档里长的关键字优先（gpt-4o-mini 不会被 gpt-4o 抢走）")
T2 = [("gpt", (1, 1, 1)), ("4o-mini-x", (2, 2, 2))]
check(MP("gpt-4o-mini-x", T2)[0] == "gpt" and MP("gpt-4o-mini-x", T2)[2] == "prefix",
      "档位优先于长短：开头一样的（gpt）比包含的（4o-mini-x，更长）先")
T3 = [("foo", (1, 1, 1)), ("foo-bar", (2, 2, 2))]
check(MP("foo", T3)[2] == "exact" and MP("FOO-BAR-2", T3)[0] == "foo-bar", "完全一样最先；不分大小写")
check(bm.family_of("claude-3-5-haiku") == "claude-haiku" and bm.family_of("gemini-2.0-flash-001") == "gemini-flash"
      and bm.family_of("gpt-4o-mini") == "gpt-4o-mini" and bm.norm_model(" DeepSeek-AI/DeepSeek V3 ") == "deepseek-v3",
      "家族名：去掉 -3-5 / -2.0 / -001 这种版本号段（4o 这种不算）；比价时去掉厂商前缀、空白换成 -")
keys = [k for k, _ in BI]
check(len(keys) == len(set(keys)) and 15 <= len(keys) <= 40 and not any(re.search(r"\d{4,}", k) for k in keys)
      and all(len(p) == 3 and all(isinstance(x, float) and x >= 0 for x in p) for _, p in BI),
      f"内置表 {len(keys)} 条：只用家族级的键（不带日期）、每条三个价（美元 / 百万 token）", keys)
check(dict(BI)["deepseek"] == (bm.DEFAULTS["price_miss"], bm.DEFAULTS["price_hit"], bm.DEFAULTS["price_out"]),
      "DeepSeek 那一条跟三个价的默认一样（只用 DeepSeek 的老用户算出来的钱不变）")
check(re.fullmatch(r"20\d\d-\d\d", bm.PRICE_DATE) and bm.PRICE_DATE in bm.PRICE_NOTE and "以服务商账单为准" in bm.PRICE_NOTE,
      "内置表标了按哪个月的价、写了「以服务商账单为准」", bm.PRICE_NOTE)

# ═══════════════ 2 你填的 / 改过的三个价 / 兜底 ═══════════════
print("\n[2 你填的「按模型的价格」覆盖内置；改过三个价一律按它们；对不上用兜底三价]")
pp, badl = bm.parse_prices(["gpt-4o = 2,1,8", "MyModel=0.5，0.1，2", "local-qwen = $0, $0, $0", "two = 1, 3", "坏的一行",
                            "x = a,b,c", "neg = -1,1,1", "four = 1,2,3,4", "# 注释", "gpt-4o = 3, 1, 9"])
ppd = dict(pp)
check(ppd == {"gpt-4o": (3.0, 1.0, 9.0), "mymodel": (0.5, 0.1, 2.0), "local-qwen": (0.0, 0.0, 0.0), "two": (1.0, 1.0, 3.0)},
      "一行「关键字 = 输入,命中,输出」：中文逗号、$ 都认；两个数 = 输入、输出（命中按输入算）；同一个关键字按后面那行；# 开头是注释", ppd)
check(badl == ["坏的一行", "x = a,b,c", "neg = -1,1,1", "four = 1,2,3,4"], "看不懂的行（没有 =、不是数、负数、四个数）报出来", badl)
check(dict(bm.parse_prices("a = 1,1,1\nb = 2,2,2")[0]) == {"a": (1.0, 1.0, 1.0), "b": (2.0, 2.0, 2.0)}
      and bm.parse_prices(None) == ([], []) and bm.parse_prices(5) == ([], []),
      "写成一个字符串也认（按换行拆，不按逗号拆）；不是列表 / 字符串当没填")
b = Budget({"model_prices": ["gpt-4o = 1, 0.5, 4", "gpt = 9,9,9"]})
p1 = b.price_of("gpt-4o-2024-08-06")
check(p1["src"] == "user" and (p1["miss"], p1["hit"], p1["out"]) == (1.0, 0.5, 4.0) and p1["key"] == "gpt-4o",
      "你填的先比：gpt-4o 的变体按你填的那行", p1)
p2 = b.price_of("gpt-4.1-mini")
check(p2["src"] == "user" and p2["key"] == "gpt", "你填的里对上了（gpt）就不看内置表（你写的关键字说了算）", p2)
p3 = b.price_of("claude-haiku-4-5")
check(p3["src"] == "builtin" and p3["key"] == "haiku" and (p3["miss"], p3["out"]) == (1.0, 5.0), "你填的对不上：再比内置表", p3)
p4 = Budget().price_of("fake-model")
check(p4["src"] == "fallback" and (p4["miss"], p4["hit"], p4["out"]) == (0.15, 0.003, 0.6), "都对不上：按兜底三价（默认 DeepSeek）", p4)
check(Budget().price_of(None)["src"] == "unknown" and Budget().price_of("")["src"] == "unknown", "不知道是哪个模型：按兜底三价（老写法）")
bc = Budget({"price_miss": 2.5, "price_hit": 1.25, "price_out": 10})
pc = bc.price_of("deepseek-chat")
check(bc.custom_three() and pc["src"] == "custom" and pc["miss"] == 2.5 and Budget().custom_three() is False,
      "三个价改过（不是默认值）：一律按它们算，内置表不用（老用户按自己的模型填过价，升级后照旧）", pc)
check(Budget({"price_miss": 2.5, "model_prices": ["deepseek = 0.1,0.1,0.1"]}).price_of("deepseek-chat")["src"] == "user",
      "改过三个价也照样先看你填的「按模型的价格」")
um, uh, uo = Budget().cost(M, M, M, TUE_OFF, model="gpt-4o")
check(near(um, 2.5) and near(uh, 1.25) and near(uo, 10.0), "cost 带模型名：按 gpt-4o 的价折钱", (um, uh, uo))
um, uh, uo = Budget().cost(M, M, M, TUE_OFF)
check(near(um, 0.15) and near(uh, 0.003) and near(uo, 0.6), "cost 不带模型名：跟以前一样（三个价）", (um, uh, uo))

# ═══════════════ 3 峰谷价只乘 DeepSeek 官方接口 ═══════════════
print("\n[3 峰谷价：api_base 含 deepseek.com 才乘；不知道 api_base 时照旧乘（知道是别家的模型不乘）]")
b = Budget()


def out_cost(t, **kw):
    return b.cost(0, 0, M, t, **kw)[2]


check(near(out_cost(TUE_PEAK), 1.2) and near(out_cost(TUE_OFF), 0.6), "不带模型 / 接口（老写法）：高峰照旧 ×2")
check(near(out_cost(TUE_PEAK, model="deepseek-chat", api_base="https://api.deepseek.com/v1"), 1.2),
      "DeepSeek 官方接口：高峰 ×2")
check(near(out_cost(TUE_PEAK, model="deepseek-ai/DeepSeek-V3", api_base="https://api.siliconflow.cn/v1"), 0.6),
      "第三方托管的 DeepSeek（硅基流动）：不乘")
check(near(out_cost(TUE_PEAK, model="deepseek-chat"), 1.2) and near(b.cost(0, 0, M, TUE_PEAK, model="gpt-4o")[2], 10.0),
      "不知道接口：模型是 DeepSeek → 照旧乘；知道是别家的（gpt-4o）→ 不乘")
check(Budget.peak_applies(None, "") and Budget.peak_applies("", None) and not Budget.peak_applies("glm-4.6", None)
      and Budget.peak_applies("x", "https://api.deepseek.com") and not Budget.peak_applies("deepseek-chat", "http://127.0.0.1:8080/v1"),
      "peak_applies：接口地址优先；空的接口地址当不知道")
check(near(Budget({"peak_enable": False}).cost(0, 0, M, TUE_PEAK, api_base="https://api.deepseek.com/v1")[2], 0.6),
      "峰谷价关了：官方接口也不乘")
usd = b.record(0, 0, M, TUE_PEAK, model="deepseek-chat", api_base="https://api.siliconflow.cn/v1")
check(near(usd, 0.6), "记账时一样：第三方托管的高峰时段按原价记", usd)

# ═══════════════ 4 分用途记账 ═══════════════
print("\n[4 分用途记账：reply / judge / tail / line / rescue / other；主回复记场合；分钟流水格式不变]")
b = Budget(day_of=UTCDAY)
T = TUE_OFF
b.record(0, 0, M, T, purpose="reply", kind="follow")  # $0.6
b.record(0, 0, M, T + 1, kind="direct")  # 不传 purpose = 主回复
b.record(0, 0, M / 2, T + 2, purpose="judge", kind="chat")  # 场合只记主回复的
b.record(0, 0, M / 4, T + 3, purpose="tail")
b.record(0, 0, M / 4, T + 4, purpose="line")
b.record(0, 0, M / 4, T + 5, purpose="rescue")
b.record(0, 0, M / 4, T + 6, purpose="other")
b.record(0, 0, M / 4, T + 7, purpose="extract")  # 不认识的用途 = 别的插件交来的
r = b.report(T + 10)
pt = r["purposes"]["today"]
check(near(pt["reply"][0], 1.2) and pt["reply"][1] == 2 and near(pt["judge"][0], 0.3) and near(pt["other"][0], 0.3) and pt["other"][1] == 2,
      "按用途记了钱和次数（不认识的用途、别的插件交来的都算 other；不传 = 主回复）", pt)
check(near(r["self_today"]["usd"], 0.75) and near(r["self_today"]["share"], 0.75 / 2.25), "活人感自己（判断 / 尾巴 / 冷场收尾 / 救援）今天花了多少、占多少",
      r["self_today"])
check(set(r["kinds_today"]) == {"follow", "direct"} and near(r["kinds_today"]["follow"][0], 0.6), "场合只记主回复的（判断那次带的 kind 不算）", r["kinds_today"])
check(all(len(v) == bm.SLOTS for v in b.ledger.values()) and all(len(x) == bm.SLOTS + 1 for x in b.dump()["ledger"]),
      "分钟流水的格式没变（一格 7 个数；存档一行 8 个数）")
check(sum(v[6] for v in b.ledger.values()) == 8, "流水的次数照旧算所有调用（判断 / 尾巴…也算一次：B3 的单测按它对）")
lines = b.report_lines(T + 10)
check(any(ln.startswith("活人感自己今天花了 $0.750（占 33%") for ln in lines) and any("主回复 $1.20" in ln for ln in lines),
      "指令多的一行：「活人感自己今天花了 x（占 y%）」", lines)
check(any("接话判断 1 次" in ln and "空回救援 1 次" in ln for ln in lines), "那一行里还有各用途今天几次", lines)

# ═══════════════ 5 按天汇总 ═══════════════
print("\n[5 按天汇总：跨日、今天 / 昨天 / 本月 / 上月、留 90 天；按群按人只留今天 + 昨天]")
b = Budget(day_of=UTCDAY)
spent_on = {}
for day, toks in ((utc(2026, 10, 30, 12), 1000), (utc(2026, 10, 31, 12), 2000), (utc(2026, 11, 1, 12), 3000), (utc(2026, 11, 2, 12), 4000)):
    spent_on[UTCDAY(day)] = b.record(0, 0, toks * 100, day)  # $0.06 / 0.12 / 0.18 / 0.24
r = b.report(utc(2026, 11, 2, 13))
ds = {x["day"]: x["usd"] for x in r["days"]}
check(len(r["days"]) == 30 and r["days"][-1]["day"] == "2026-11-02" and near(ds["2026-10-30"], spent_on["2026-10-30"])
      and near(ds["2026-11-01"], spent_on["2026-11-01"]) and ds.get("2026-10-20") == 0.0,
      "最近 30 天每天一行（老 → 新，没花钱的天是 0）", r["days"][-5:])
check(near(r["today"]["usd"], spent_on["2026-11-02"]) and near(r["yesterday"]["usd"], spent_on["2026-11-01"]) and r["month"]["label"] == "2026-11"
      and near(r["month"]["usd"], spent_on["2026-11-01"] + spent_on["2026-11-02"]) and r["month"]["last_label"] == "2026-10"
      and near(r["month"]["last_usd"], spent_on["2026-10-30"] + spent_on["2026-10-31"]),
      "今天 / 昨天 / 本月 / 上月", (r["today"], r["yesterday"], r["month"]))
check(any(ln == "今天 $0.240 · 昨天 $0.180 · 本月 $0.420 · 上月 $0.180" for ln in b.report_lines(utc(2026, 11, 2, 13))),
      "指令里一行「今天 / 昨天 / 本月」（上月有花才写）", b.report_lines(utc(2026, 11, 2, 13)))
check(bm._month_before("2026-01") == "2025-12" and bm._month_before("2026-11") == "2026-10" and bm._month_before("坏") == "",
      "上月：跨年也对")
b90 = Budget(day_of=UTCDAY)
for i in range(100):
    b90.record(10, 10, 10, utc(2026, 7, 1, 12) + i * 86400)
check(len(b90.days) == 90 and min(b90.days) == time.strftime("%Y-%m-%d", time.gmtime(utc(2026, 7, 1, 12) + 10 * 86400)),
      f"按天的账留 90 天（记了 100 天，剩 {len(b90.days)} 天、最早的 10 天扔了）")
bs = Budget(day_of=UTCDAY)
SG = ("g", "g:aaaaaaaaaaaa", {"g": "群#ab3d"})
for i in range(4):
    bs.record(0, 0, M / 6, utc(2026, 11, 1, 12) + i * 86400, scopes=[SG])
rows = {k: ("g" in v) for k, v in sorted(bs.days.items())}
check(rows == {"2026-11-01": False, "2026-11-02": False, "2026-11-03": True, "2026-11-04": True},
      "按群 / 按人的那一份只留今天 + 昨天（更早的那几天只剩总数）", rows)

# ═══════════════ 6 超过 24 小时的分钟流水压成小时 ═══════════════
print("\n[6 超过 24 小时压成小时：sums / spent 不变、「重新算」那个小时留着分钟、存档读回来一样]")
bw = Budget({"window_hours": 168}, day_of=UTCDAY)
total, tok, n, rec = 0.0, [0, 0, 0], 0, []
t0 = TUE_OFF - 100 * 3600
for i in range(0, 100 * 60, 7):  # 100 个小时里每 7 分钟一笔（跨过工作日的高峰时段：每笔的钱按当时的价，记下来对账）
    t = t0 + i * 60 + 30
    u_ = bw.record(100, 300, 20, t)
    rec.append((t, u_))
    total += u_
    tok = [tok[0] + 100, tok[1] + 300, tok[2] + 20]
    n += 1
bw.trim(TUE_OFF)
s = bw.sums(TUE_OFF)
check(near(bw.spent(TUE_OFF), total, 1e-9) and [int(round(x)) for x in s[3:6]] == tok and int(round(s[6])) == n,
      f"压成小时以后：窗口里的钱、三种 token、次数一点没变（{n} 笔）", (bw.spent(TUE_OFF), total, s[3:]))
check(bw.hours and len(bw.ledger) <= 24 * 60 + 1 and min(bw.ledger) * 60 >= TUE_OFF - 24 * 3600 - 60
      and max(bw.hours) * 3600 < TUE_OFF - 24 * 3600 + 3600,
      f"分钟流水只剩最近 24 小时（{len(bw.ledger)} 格），更早的压成了 {len(bw.hours)} 个小时")
h48 = bw.hourly(TUE_OFF, 48)
exp48 = sum(u_ for t, u_ in rec if t >= TUE_OFF - 47 * 3600)  # 48 根柱子：这个小时（还没开始花）和前面 47 个小时
check(len(h48) == 48 and near(sum(h48), exp48, 1e-9), "看 48 个小时的柱子：压成小时的那几格也算进去", (sum(h48), exp48))
bw2 = Budget({"window_hours": 30}, day_of=UTCDAY)
rec2 = [(t, bw2.record(0, 0, 1000, t)) for t in (TUE_OFF - 40 * 3600 + i * 600 for i in range(240))]  # 40 个小时每 10 分钟一笔
now2 = TUE_OFF + 1800  # 窗口的开头落在一个小时中间
want = sum(u_ for t, u_ in rec2 if t > now2 - 30 * 3600)
one_hour = 6 * max(u_ for _, u_ in rec2)
check(abs(bw2.spent(now2) - want) <= one_hour + 1e-12, "窗口开头落在压过的那一小时中间：按比例算，差不过一小时的量",
      (bw2.spent(now2), want, one_hour))
br = Budget({"window_hours": 168}, day_of=UTCDAY)
tr = TUE_OFF - 30 * 3600 + 20 * 60  # 30 个小时以前那个小时的第 20 分钟点了「重新算」
for k in range(10):
    br.record(0, 0, 1000, tr - 1200 + k * 60)  # 同一个小时里、点之前花的
br.reset_now("面板", tr)
after = sum(br.record(0, 0, 1000, tr + 60 + k * 600) for k in range(30))
br.trim(TUE_OFF)
check(int(tr // 3600) not in br.hours and any(m // 60 == int(tr // 3600) for m in br.ledger)
      and near(br.spent(TUE_OFF), after, 1e-12),
      "「重新算」的那个小时留着分钟（减法要用），曲线照样只算点了以后花的", (br.spent(TUE_OFF), after))
raw = json.loads(json.dumps(bw.dump(), ensure_ascii=False))
bw3 = Budget({"window_hours": 168}, state=raw, day_of=UTCDAY)
check(near(bw3.spent(TUE_OFF), bw.spent(TUE_OFF), 1e-6) and set(bw3.hours) == set(bw.hours) and bw3.days == bw.days,
      "存了再读回来：小时流水、按天的账都在")

# ═══════════════ 7 缓存命中率 ═══════════════
print("\n[7 缓存命中率：最近 24 小时、每小时；持续偏低才给建议]")
bh = Budget(day_of=UTCDAY)
for h in range(6):
    bh.record(8000, 2000, 100, TUE_OFF - (6 - h) * 3600 + 600, model="deepseek-chat", flavor="deepseek")
check(near(bh.hit_rate(TUE_OFF), 0.2) and len(bh.hit_hourly(TUE_OFF)) == 24 and near(bh.hit_hourly(TUE_OFF)[-2], 0.2)
      and bh.hit_hourly(TUE_OFF)[-1] is None, "命中率直接拿流水算：最近 24 小时 20%、每小时一格（没输入的小时是 None）")
lo = bh.hit_low(TUE_OFF)
check(lo and near(lo["rate"], 0.2) and lo["hours"] == 5, "最近 6 个小时格（这个小时还没花）里 5 个小时都只有 20%：偏低", lo)
bh.note_req(True, False, TUE_OFF)
bh.note_req(False, True, TUE_OFF)
adv = {a["id"]: a for a in bh.advice(TUE_OFF)}
ca = adv.get("budget.cache_low") or {}
check(ca.get("status") == "warn" and "system prompt" in ca.get("fix", "") and "人设（system prompt）跟上一轮不一样 1 轮" in ca.get("now", "")
      and "少了一大截 1 轮" in ca.get("now", ""), "给体检的建议：说了常见原因，还带上今天看到的人设变化 / 对话被截断几轮", ca)
check(any("偏低" in ln for ln in bh.report_lines(TUE_OFF)), "指令那一行也写了偏低")
bg = Budget(day_of=UTCDAY)
for h in range(6):
    bg.record(2000, 8000, 100, TUE_OFF - (6 - h) * 3600 + 600)
check(bg.hit_low(TUE_OFF) is None and near(bg.hit_rate(TUE_OFF), 0.8), "命中率 80%：不报")
bn = Budget(day_of=UTCDAY)
for h in range(6):
    bn.record(10000, 0, 100, TUE_OFF - (6 - h) * 3600 + 600, model="some-relay-model")
check(bn.hit_low(TUE_OFF) is None, "这家接口从来不报命中数（又认不出是 DeepSeek 的写法）：不报（免得天天说低）")
bn.record(10000, 0, 100, TUE_OFF - 600, model="deepseek-chat", flavor="deepseek")
check(bn.hit_low(TUE_OFF) is not None, "认得出是 DeepSeek 的用量写法（它一定报命中数）：一直 0% 就报")
bf = Budget(day_of=UTCDAY)
for h in range(2):
    bf.record(8000, 2000, 100, TUE_OFF - (2 - h) * 3600 + 600)
check(bf.hit_low(TUE_OFF) is None and Budget().hit_rate(TUE_OFF) is None, "只有 2 个小时有输入：量太少不报；没输入：命中率 None")
check(bm.usage_flavor({"prompt_cache_hit_tokens": 1}) == "deepseek" and bm.usage_flavor({"prompt_tokens": 1}) == "openai"
      and bm.usage_flavor(SimpleNamespace(input_other=1)) == "astrbot" and bm.usage_flavor(None) == "" and bm.usage_flavor({}) == "",
      "用量是哪家的写法（DeepSeek 的 prompt_cache_* 是它特有的）")

# ═══════════════ 8 按群 / 按人 ═══════════════
print("\n[8 按群 / 按人：记账、最近 24 小时花得最多；每日上限超了只压接话 / 插话 / 冒泡，有人找它照回；默认 0 不限]")
GK, UK, UK2, GK2 = "g:aaaaaaaaaaaa", "u:bbbbbbbbbbbb", "u:cccccccccccc", "g:dddddddddddd"
SC1 = [("g", GK, {"g": "群#ab3d"}), ("u", UK, {"who": "阿*", "u": "人#cd2e"})]
b = Budget({"group_daily_usd": 0.01, "user_daily_usd": 0.02}, day_of=UTCDAY)
b.rng = SimpleNamespace(random=lambda: 0.0)
u0_ = b.record(0, 0, M / 120, TUE_OFF, scopes=SC1)  # 约 $0.005
check(near(b.scope_spent("g", GK, TUE_OFF), u0_) and near(b.scope_spent("u", UK, TUE_OFF), u0_) and b.scope_spent("g", "g:x", TUE_OFF) == 0
      and 0.004 < u0_ < 0.006, "按群、按人各记一份（键是打过码的 key）", u0_)
caps = [(x[0], x[1]) for x in SC1]
dd = b.decide("chat", "c", "1", now=TUE_OFF + 1, scopes=caps)
check(dd["by"] == "roll" and dd["ok"], "还没超：照常掷", dd)
b.record(0, 0, M / 85, TUE_OFF + 2, scopes=SC1)  # 群里一共 ≈ $0.012
for k in ("chat", "follow", "extra"):
    dd = b.decide(k, "c", "1", now=TUE_OFF + 3, scopes=caps)
    check(not dd["ok"] and dd["by"] == "cap" and "这个群今天花了" in dd["why"] and "有人找它照回" in dd["why"],
          f"群超了：{bm.KIND_NAME[k]}不说（by=cap）", dd)
for k in ("direct", "private"):
    dd = b.decide(k, "c", "1", now=TUE_OFF + 4, scopes=caps)
    check(dd["ok"] and dd["by"] == "sought", f"群超了：{bm.KIND_NAME[k]}照回（有人找它一定回）", dd)
b.configure({"never_skip_sought": False})
dd = b.decide("direct", "c", "1", now=TUE_OFF + 5, scopes=caps)
check(dd["by"] == "roll" and dd["ok"], "「有人找它就一定回」关着：找它的照旧掷骰子，上限不管它", dd)
b.configure({"never_skip_sought": True})
check(b.decide("chat", "c", "1", admin=True, now=TUE_OFF + 6, scopes=caps)["by"] == "admin", "管理员 / 不限的人：不管上限")
b.set_full(1, "x", TUE_OFF + 6)
check(b.decide("chat", "c", "1", now=TUE_OFF + 7, scopes=caps)["by"] == "full", "火力全开：不管上限")
b.set_full(0, "", TUE_OFF + 7)
b.configure({"enable": False})
check(b.decide("chat", "c", "1", now=TUE_OFF + 8, scopes=caps)["by"] == "off", "关了「开启省 token」：只记账不拦，上限也不拦")
b.configure({"enable": True})
check(b.decide("chat", "c", "1", now=TUE_OFF + 9)["by"] == "roll", "不传 scopes（老的调用方）：不查上限")
check("c|1" not in b.skips and b.today(TUE_OFF)["skip"].get("chat", 0) >= 1, "超上限压下的：算今天跳过，但不进「被跳过的人」（不开方）", b.skips)
check(b.report(TUE_OFF + 10)["cap_today"] == 3 and b.report(TUE_OFF + 10)["over_today"] == {"g": 1, "u": 0},
      "今天压下几次、超了几个群 / 几个人", b.report(TUE_OFF + 10)["over_today"])
b.record(0, 0, M / 600, TUE_OFF + 11, scopes=[("g", GK2, {"g": "群#ef4g"})])  # 第二个群只花了一点（没超）
b.record(0, 0, M / 60, TUE_OFF + 11, scopes=[("u", UK, {"who": "阿*", "u": "人#cd2e"})])  # 这个人私聊里又花了一些：加起来超了
dd = b.decide("chat", "c2", "1", now=TUE_OFF + 12, scopes=[("g", GK2), ("u", UK)])
check(dd["by"] == "cap" and "这个人今天花了" in dd["why"], "人超了（所有群和私聊加起来）：在没超的群里也压跟他有关的插话", dd)
check(Budget().decide("chat", "c", "1", now=TUE_OFF, roll=0.0, scopes=caps)["by"] == "roll", "默认 0：不限")
top = b.top_scopes("g", TUE_OFF + 20)
check([x["key"] for x in top] == [GK, GK2] and top[1]["s"] == {"g": "群#ef4g"} and top[1]["calls"] == 1 and top[0]["calls"] == 2,
      "最近 24 小时花得最多的群（花得多的在前，带显示用的编号）", top)
check(b.top_scopes("g", TUE_OFF + 25 * 3600) == [] or all(x["usd"] == 0 for x in b.top_scopes("g", TUE_OFF + 25 * 3600)),
      "超过 24 小时的不算")
b.trim(TUE_OFF + 30 * 3600)
check(not b.who, "过了 24 小时：最近 24 小时那一份清掉", b.who)

# ═══════════════ 9 建议（给体检） ═══════════════
print("\n[9 建议：没定价的模型、峰谷价开着却没走 DeepSeek 官方接口]")
b = Budget(day_of=UTCDAY)
b.record(100, 0, 10, TUE_OFF, model="fake-model", api_base="https://api.example.com/v1")
ids = {a["id"]: a for a in b.advice(TUE_OFF + 1)}
un = ids.get("budget.unpriced") or {}
# （v0.7.0 统一做法十.3）价格几项不在配置页显示了：这两条只提示（不亮状态条），不再指去配置页
check(un and "fake-model" in un["now"] and not un["ref"] and not un["where"] and "DeepSeek" in un["title"]
      and un["status"] == "info" and un["scope"] == "global", "有模型没定价：提示一条（说了哪个模型、花费按 DeepSeek 的价估算）", un)
pk = ids.get("budget.peak_unused") or {}
check(pk and pk["status"] == "info" and not pk["ref"] and "DeepSeek 官方接口" in pk["title"], "峰谷价开着、最近没走 DeepSeek 官方接口：提示一条", pk)
check(all(set(a) >= {"id", "group", "status", "title", "now", "why", "fix", "where", "ref", "scope"} for a in b.advice(TUE_OFF + 1)),
      "每一条都是统一做法三.2 的结构（体检直接用）")
b.record(100, 0, 10, TUE_OFF + 2, model="deepseek-chat", api_base="https://api.deepseek.com/v1")
check("budget.peak_unused" not in {a["id"] for a in b.advice(TUE_OFF + 3)}, "有走 DeepSeek 官方接口的：不报峰谷价")
b2_ = Budget({"peak_enable": False, "model_prices": ["fake-model = 1,1,1"]}, day_of=UTCDAY)
b2_.record(100, 0, 10, TUE_OFF, model="fake-model", api_base="https://api.example.com/v1")
check(not b2_.advice(TUE_OFF + 1), "峰谷价关了、模型你填了价：都不报")
b3_ = Budget({"price_miss": 1.0}, day_of=UTCDAY)
b3_.record(100, 0, 10, TUE_OFF, model="fake-model", api_base="https://api.example.com/v1")
check("budget.unpriced" not in {a["id"] for a in b3_.advice(TUE_OFF + 1)}, "三个价你改过：当你按自己的模型填过了，不报没定价")
mr = b.report(TUE_OFF + 3)["models"]
fm = [x for x in mr if x["model"] == "fake-model"]
check(fm and fm[0]["src"] == "fallback" and fm[0]["api"] == "other" and fm[0]["src_text"] == "没定价，按默认价（DeepSeek）"
      and [x for x in mr if x["model"] == "deepseek-chat"][0]["api"] == "deepseek",
      "面板 / 指令：最近 24 小时用到的模型、按什么价算的、走的哪种接口", mr)

# ═══════════════ 10 显示货币 ═══════════════
print("\n[10 显示货币：core 的 money() 照旧「$」；fmt 能换；配置读法]")
check(bm.money(12.345) == "$12.35" and bm.money(0) == "$0", "core 的 money() 还是美元（test_budget 钉着）")
b = Budget()
b.record(0, 0, M * 100, TUE_OFF)
b.fmt = lambda u: f"¥{u * 7.2:.2f}"
dd = b.decide("chat", "c", "1", now=TUE_OFF + 1, roll=0.99)
check("¥" in dd["why"] and "$" not in dd["why"], "理由里的金额按换过的说法写", dd["why"])
st = b.status_text(TUE_OFF + 2, fmt=b.fmt, cnt=lambda n: f"{int(n)}", calls_word="调用")
check("¥" in st and "$" not in st.split("\n")[0] and "1 次调用" in st, "状态：金额按传进来的说法、「N 次调用」", st)
st0 = Budget().status_text(TUE_OFF)
check("$0" in st0 and "次回话" in st0, "不传：跟以前一样（$、次回话）")
c = Budget({"currency": "usd", "fx_rate": 0}).cfg
c2 = Budget({"currency": "乱填", "fx_rate": "7"}).cfg
check(c["currency"] == "USD" and c["fx_rate"] == 7.2 and c2["currency"] == "CNY" and c2["fx_rate"] == 7.0
      and Budget().cfg["currency"] == "CNY",
      "显示货币：USD / 美元 认得出，认不出按人民币；汇率填 0 / 乱填按 7.2")
check(Budget({"group_daily_usd": -3, "user_daily_usd": "x"}).cfg["group_daily_usd"] == 0
      and Budget({"user_daily_usd": "x"}).cfg["user_daily_usd"] == 0.0, "每日上限填负数 / 乱填：按 0（不限）")

# ═══════════════ 11 day_of ═══════════════
print("\n[11 day_of：今天的数、跳过记录的日期按传进来的分]")
b = Budget({"never_skip_sought": False}, day_of=lambda t: "2030-01-01")
b.record(0, 0, M * 100, TUE_OFF)
b.decide("follow", "g", "7", "阿珍", now=TUE_OFF + 1, roll=0.99)
b.trim(TUE_OFF + 2)
check(b.today(TUE_OFF)["day"] == "2030-01-01" and b.skips["g|7"]["day"] == "2030-01-01" and b.skips["g|7"]["n"] == 1
      and "2030-01-01" in b.days, "按传进来的日期分天（跳过记录不会因为跟服务器日期对不上被清零）", (b.today(TUE_OFF), b.skips))


def boom(t):
    raise RuntimeError("x")


check(Budget(day_of=boom).today(TUE_OFF)["day"] == Budget._daykey(TUE_OFF), "给的函数出错：退回服务器时间")

# ═══════════════ 12 配置 ═══════════════
print("\n[12 配置：新键、默认值、分层、hint]")
SCHEMA = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
bi = SCHEMA["budget"]["items"]
want = {"model_prices": ("list", []), "group_daily_usd": ("float", 0), "user_daily_usd": ("float", 0), "currency": ("string", "CNY"),
        "fx_rate": ("float", 7.2)}
gotk = {k: (bi.get(k, {}).get("type"), bi.get(k, {}).get("default")) for k in want}
check(gotk == want and all(bm.DEFAULTS[k] == v[1] for k, v in want.items()), "新键都在、类型和默认值对（跟 core DEFAULTS 一样）", gotk)
check(all(bi[k].get("condition") == {"show_advanced": True} for k in want) and list(bi)[-1] == "show_advanced"
      and list(bi).index("model_prices") == list(bi).index("price_miss") - 1,
      "都收进「显示这一组的高级项」；show_advanced 还在最下面；按模型的价格在三个价前面")
check(all(bi[k].get("description") and 0 < len(bi[k].get("hint", "")) <= 120 for k in want)
      and not any(re.search(r"v\d+\.\d+", bi[k].get("hint", "") + bi[k].get("description", "")) for k in want),
      "每个新键都有说明、提示不超过 120 字、不写版本号")
cu = bi["currency"]
check(cu["options"] == ["CNY", "USD"] and cu["labels"] == ["人民币", "美元"] and len(cu.get("subtitles") or []) == 2
      and "配置里的价格" in cu["hint"], "显示货币：选项 + 短名 + 一句说明；写明配置单位照旧美元", cu)
check("deepseek.com" in bi["peak_enable"]["hint"] and "按模型的价格" in bi["price_miss"]["hint"]
      and "cost_control" in SCHEMA["compat"]["items"]["force_budget"]["hint"],
      "提示改了：峰谷价只乘官方接口、三个价是兜底价、强制开也管每日上限的让路")

# ═══════════════ 13 老存档 / 坏存档 ═══════════════
print("\n[13 老存档 / 坏存档：读得出来的读进来，坏的跳过]")
old = Budget()
old.record(1000, 9000, 200, TUE_OFF)
od = old.dump()
for k in ("hours", "days", "who", "models"):
    od.pop(k)
bo = Budget(state=json.loads(json.dumps(od)))
check(near(bo.spent(TUE_OFF), old.spent(TUE_OFF)) and bo.days == {} and bo.models == {}, "老存档（没有新加的几块）：照常读，新的从零开始")
try:
    bb = Budget(state={"days": {"2026-11-01": {"s": "x", "p": {"reply": ["a", 1], "judge": [0.1, 2]}, "g": {"g:x": [1, 1]}},
                                "不是日期": {"s": [0] * 7}, "2026-11-02": "坏"},
                       "hours": [[1, 2], "x", [5] + [0.0] * 7], "who": {"k": 5, "g:y": {"t": "g", "h": [[1, 2, 3], "x"], "s": 5}},
                       "models": [1]})
    err = None
except Exception as e:  # noqa: BLE001
    bb, err = None, e
check(err is None and list(bb.days) == ["2026-11-01"] and bb.days["2026-11-01"]["p"] == {"judge": [0.1, 2]}
      and bb.days["2026-11-01"]["s"] == [0.0] * 7 and list(bb.hours) == [5] and list(bb.who) == ["g:y"] and bb.models == {},
      "坏的存档：能用的读进来，坏的跳过，不报错", err or (bb.days, bb.hours, bb.who))

# ═══════════════ 后一半：真插件 + 假 AstrBot ═══════════════
sys.path.insert(0, str(d.parent))
main = importlib.import_module(f"{PKG}.main")
fk = main.fk
cpt = importlib.import_module(f"{PKG}.core.compat")
budget_mod = importlib.import_module(f"{PKG}.modules.budget_mod")
try:
    from astrbot.core.provider.entities import TokenUsage  # 两版都有
except Exception:  # noqa: BLE001
    def TokenUsage(input_other=0, input_cached=0, output=0):  # noqa: N802
        return SimpleNamespace(input_other=input_other, input_cached=input_cached, output=output)

G1, G2 = "70061", "70062"
U1, U2 = "30061", "30062"
BOT = "20006"
PID = "napcat"
NAMES = ("阿木木", "小橙子")
RUN5 = re.compile(r"\d{5,}")
KEY = re.compile(r"^[gu]:[a-z]{12}$")


class Prov:
    """假的 provider：get_model() + provider_config（api_base 在合并过 provider 源以后的配置里）"""

    def __init__(self, pid, model, api_base=None):
        self.id = pid
        self.model_name = model
        self.provider_config = {"id": pid, "type": "openai_chat_completion"}
        if api_base is not None:
            self.provider_config["api_base"] = api_base

    def get_model(self):
        return self.model_name


class FakeCtx:
    def __init__(self, using="chat-main", async_using=True):
        self.apis = {}
        self.providers = {
            "chat-main": Prov("chat-main", "gpt-4o", "https://api.openai.com/v1"),
            "ds-official": Prov("ds-official", "deepseek-chat", "https://api.deepseek.com/v1"),
            "ds-relay": Prov("ds-relay", "deepseek-ai/DeepSeek-V3", "https://api.siliconflow.cn/v1"),
            "jp": Prov("jp", "qwen-plus", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
            "odd": Prov("odd", "ep-12345-abc", "https://ark.example.com/api/v3"),
        }
        self.using = using
        self.using_calls = 0
        self.stars = []
        self.calls = []
        self.persona_manager = SimpleNamespace(get_default_persona_v3=self._persona)
        if async_using:
            self.get_using_provider_async = self._using

    async def _persona(self, umo=None):
        return {"prompt": "你是小鱼"}

    async def _using(self, umo=None, *, locale="zh-CN"):
        self.using_calls += 1
        return self.providers.get(self.using)

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis[route.rsplit("/", 1)[-1]] = fn

    def get_all_stars(self):
        return list(self.stars)

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return {}

    async def get_current_chat_provider_id(self, umo=None):
        return self.using

    def get_provider_by_id(self, pid):
        return self.providers.get(pid)

    async def llm_generate(self, **kw):
        self.calls.append(dict(kw))
        return SimpleNamespace(role="assistant", completion_text="是", usage=TokenUsage(input_other=1000, input_cached=0, output=100),
                               raw_completion=None)


class Ev:
    _mid = 0

    def __init__(self, gid, uid, name, text, at=False):
        Ev._mid += 1
        self._g, self._u, self._n = gid, uid, name
        self.message_str = text
        self.is_at_or_wake_command = at or not gid
        self._extras = {}
        self.message_obj = SimpleNamespace(message_id=f"m{Ev._mid}", raw_message={}, message_str=text, message=[])
        self.unified_msg_origin = f"{PID}:GroupMessage:{gid}" if gid else f"{PID}:FriendMessage:{uid}"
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
        return []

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


CAP = Cap()
ALOG = logging.getLogger("astrbot")
ALOG.addHandler(CAP)
ALOG.setLevel(logging.DEBUG)


class Cfg(dict):
    saved = 0

    def save_config(self):
        Cfg.saved += 1


def config(cls=dict, **groups):
    c = cls({"alive": {"preset": "custom", "enabled": True, "quiet_hours": []}, "gather": {}, "rhythm": {}, "budget": {},
             "guard": {}, "send": {}, "compat": {}})
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    return c


def make(ctx=None, root=None, cls=dict, **groups):
    os.environ["ASTRBOT_ROOT"] = root or tempfile.mkdtemp(prefix="alive_b2_")
    fk._DECISION_OFF.clear()
    p = main.FatfishAlive(ctx or FakeCtx(), config(cls, **groups))
    p.sp = False
    p._test_root = os.environ["ASTRBOT_ROOT"]
    return p


def resp_of(model=None, usage=None, raw_usage=None, role="assistant", raw=True):
    rc = None
    if raw:
        rc = SimpleNamespace(model=model, usage=raw_usage) if model or raw_usage is not None else None
    return SimpleNamespace(role=role, completion_text="好", usage=usage or TokenUsage(input_other=0, input_cached=0, output=0),
                           raw_completion=rc, tools_call_name=None, result_chain=None)


def strings_of(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield str(k)
            yield from strings_of(v)
    elif isinstance(o, (list, tuple)):
        for v in o:
            yield from strings_of(v)
    elif isinstance(o, str):
        yield o


def leaks(o):
    out = []
    for s in strings_of(o):
        out += [f"数字 {x}" for x in RUN5.findall(s)]
        out += [f"名字 {n}" for n in NAMES if n in s]
        if ":GroupMessage:" in s or ":FriendMessage:" in s:
            out.append(f"UMO {s[:40]}")
    return out


def has_raw(o):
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
    return keys & {"raw_id", "raw_name", "raw_gid"}


def star(name, display=""):
    return SimpleNamespace(name=name, root_dir_name=name, display_name=display, activated=True, star_cls=None)


async def flow():
    # ═══════════════ B1 这一轮用的哪个模型 ═══════════════
    print("\n[B1 主回复：模型名先看原始返回，再看 selected_provider、会话当前的对话模型；接口地址从 provider 配置读]")
    ctx = FakeCtx()
    p = make(ctx)
    bmod = p.budget
    ev = Ev(G1, U1, "阿木木", "在吗", at=True)
    info = await bmod.turn_model(ev, resp_of(model="gpt-4o-2024-08-06"))
    check(info == ("gpt-4o-2024-08-06", "https://api.openai.com/v1") and ctx.using_calls == 1,
          "原始返回里有 model：用它；接口地址是会话当前对话模型的（get_using_provider_async）", info)
    info2 = await bmod.turn_model(ev, resp_of())
    check(info2 == ("gpt-4o", "https://api.openai.com/v1") and ctx.using_calls == 1,
          "原始返回里没有：用会话当前对话模型的 get_model()；同一个会话 60 秒内不重复问 AstrBot", (info2, ctx.using_calls))
    ev2 = Ev(G1, U1, "阿木木", "在吗", at=True)
    ev2.set_extra("selected_provider", "ds-official")
    info3 = await bmod.turn_model(ev2, resp_of())
    check(info3 == ("deepseek-chat", "https://api.deepseek.com/v1"), "这一轮指定了 selected_provider（别的插件换了模型）：按它", info3)
    gem = SimpleNamespace(role="assistant", usage=TokenUsage(input_other=1, input_cached=0, output=1),
                          raw_completion=SimpleNamespace(model_version="gemini-2.5-flash"))
    check(bmod._raw_model(gem) == "gemini-2.5-flash" and bmod._raw_model(resp_of(raw=False)) == "",
          "Gemini 的原始返回写在 model_version；Anthropic 那一路没有原始返回")
    await p.terminate()
    ctx = FakeCtx(async_using=False)
    p = make(ctx)
    info = await p.budget.turn_model(Ev(G1, U1, "阿木木", "x", at=True), resp_of())
    check(info == ("gpt-4o", "https://api.openai.com/v1"), "没有 get_using_provider_async：退 get_current_chat_provider_id + get_provider_by_id", info)
    await p.terminate()

    class BadCtx(FakeCtx):
        async def _using(self, umo=None, *, locale="zh-CN"):
            raise ValueError("类型不对")

        async def get_current_chat_provider_id(self, umo=None):
            raise RuntimeError("没有")

    p = make(BadCtx())
    info = await p.budget.turn_model(Ev(G1, U1, "阿木木", "x", at=True), resp_of(model="glm-4.6"))
    check(info == ("glm-4.6", None), "两条路都出错：只用原始返回里的、不知道接口（峰谷价照旧那条规矩）", info)
    await p.terminate()

    # ═══════════════ B2 on_llm_resp 一路 ═══════════════
    print("\n[B2 on_llm_resp：按模型的价记、场合读 fatfish_budget、按群按人的键打过码]")
    ctx = FakeCtx()
    p = make(ctx)
    b = p.budget.b
    ev = Ev(G1, U1, "阿木木", "在吗", at=True)
    raw_u = SimpleNamespace(prompt_tokens=1000, completion_tokens=100, prompt_tokens_details=SimpleNamespace(cached_tokens=200))
    await p.on_llm_resp(ev, resp_of(model="gpt-4o-2024-08-06", usage=TokenUsage(input_other=800, input_cached=200, output=100), raw_usage=raw_u))
    want = (800 * 2.5 + 200 * 1.25 + 100 * 10.0) / M
    m = b.models.get("gpt-4o-2024-08-06") or {}
    check(near(b.spent(), want, 1e-12) and m.get("src") == "builtin" and m.get("key") == "gpt-4o" and m.get("api") == "other" and m.get("peak") == 0,
          "按 gpt-4o 的价记（不是 DeepSeek 的默认价）、不是 DeepSeek 官方接口不乘峰谷", (b.spent(), want, m))
    r = b.report()
    check(r["purposes"]["today"]["reply"][1] == 1 and set(r["kinds_today"]) == {"direct"}, "记成主回复、场合是「找它」（被 @）", r["kinds_today"])
    ev3 = Ev(G1, U2, "小橙子", "接着说", at=False)
    ev3.set_extra("fatfish_budget", {"ok": True, "p": 0.5, "kind": "follow", "by": "roll"})
    await p.on_llm_resp(ev3, resp_of(model="gpt-4o", usage=TokenUsage(input_other=100, input_cached=0, output=10)))
    check("follow" in b.report()["kinds_today"], "场合读 gate 写好的 fatfish_budget（接话）")
    check(all(KEY.match(k) for k in b.who) and len(b.who) == 3 and {w["t"] for w in b.who.values()} == {"g", "u"},
          "按群按人的键是打过码的 key（12 个字母，没有数字）：1 个群、2 个人", list(b.who))
    dstr = list(strings_of(b.dump()))  # 只看字符串（键和值）：钱、时间这些数不算
    check(not any(x in s_ for s_ in dstr for x in (G1, U1, U2) + NAMES) and "阿*" in dstr and any(s_.startswith("群#") for s_ in dstr),
          "省 token 的存档里没有原号、没有名字全名（显示用的也是打过码的）", [s_ for s_ in dstr if any(x in s_ for x in (G1, U1, U2) + NAMES)])
    ds_ev = Ev(G2, U1, "阿木木", "x", at=True)
    ds_ev.set_extra("selected_provider", "ds-relay")
    await p.on_llm_resp(ds_ev, resp_of(usage=TokenUsage(input_other=0, input_cached=0, output=1000)))
    mr = b.models.get("deepseek-ai/DeepSeek-V3") or {}
    check(mr.get("api") == "other" and mr.get("peak") == 0 and mr.get("key") == "deepseek",
          "第三方托管的 DeepSeek：按 DeepSeek 的价、不乘峰谷（不管现在是不是高峰）", mr)
    dbg = [ln for ln in CAP.lines if "[省token] 记账" in ln and "gpt-4o" in ln]
    check(dbg and "按内置价" in dbg[0] and not RUN5.search(dbg[0]), "调试日志里写了哪个模型、按什么价（没有长数字）", dbg[:1])
    await p.terminate()

    # ═══════════════ B3 Anthropic / Gemini ═══════════════
    print("\n[B3 Anthropic / Gemini 的原始结构认不出：退回 AstrBot 的 TokenUsage（alive-budget-11）]")
    an_raw = SimpleNamespace(input_tokens=900, output_tokens=50, cache_read_input_tokens=3000, cache_creation_input_tokens=100)
    gm_meta = SimpleNamespace(prompt_token_count=5000, cached_content_token_count=4000, candidates_token_count=200)
    check(main.fk is fk and budget_mod.parse_usage(an_raw) is None and budget_mod.parse_usage(gm_meta) is None,
          "这两种原始结构 parse_usage 认不出（不会乱记）")
    ctx = FakeCtx()
    p = make(ctx)
    b = p.budget.b
    an = SimpleNamespace(role="assistant", completion_text="好", tools_call_name=None, result_chain=None,
                         raw_completion=SimpleNamespace(model="claude-haiku-4-5", usage=an_raw),
                         usage=TokenUsage(input_other=1000, input_cached=3000, output=50))
    ev = Ev(G1, U1, "阿木木", "x", at=True)
    p.budget.on_resp(ev, an, info=await p.budget.turn_model(ev, an))
    s = b.sums()
    check([int(s[3]), int(s[4]), int(s[5])] == [1000, 3000, 50] and near(b.spent(), (1000 * 1.0 + 3000 * 0.1 + 50 * 5.0) / M, 1e-12),
          "Anthropic：按 TokenUsage 记（没命中 1000 = 输入 + 写缓存、命中 3000、输出 50），按 haiku 的价", (s[3:6], b.spent()))
    gm = SimpleNamespace(role="assistant", completion_text="好", tools_call_name=None, result_chain=None,
                         raw_completion=SimpleNamespace(model_version="gemini-2.5-flash", usage_metadata=gm_meta),
                         usage=TokenUsage(input_other=1000, input_cached=4000, output=200))
    u0 = b.spent()
    usd = p.budget.record_usage(gm)
    check(near(usd, (1000 * 0.3 + 4000 * 0.03 + 200 * 2.5) / M, 1e-12) and near(b.spent() - u0, usd, 1e-12),
          "Gemini：原始返回只有 usage_metadata → 退回 TokenUsage；模型名从 model_version 拿，按 gemini-flash 的价", usd)
    await p.terminate()

    # ═══════════════ B4 活人感自己调的 ═══════════════
    print("\n[B4 活人感自己调的：provider_id → 模型名 / 接口，记成 judge，算进那个群]")
    ctx = FakeCtx()
    p = make(ctx)
    b = p.budget.b
    g = await p.spend.llm_generate("judge", provider_id="jp", prompt="x", daily_max=300, timeout=3, umo=f"{PID}:GroupMessage:{G1}")
    gkey = p.mask.key("g", G1, "aiocqhttp")
    check(g.ok and near(b.spent(), (1000 * 0.111 + 100 * 0.278) / M, 1e-12) and (b.models.get("qwen-plus") or {}).get("api") == "other",
          "判断用的 qwen-plus：按它的价（get_provider_by_id(pid).get_model()）", (b.spent(), b.models))
    r = b.report()
    check(r["purposes"]["today"]["judge"][1] == 1 and near(r["self_today"]["usd"], b.spent(), 1e-12) and near(r["self_today"]["share"], 1.0),
          "记成「接话判断」、算活人感自己花的", r["purposes"]["today"]["judge"])
    check(near(b.scope_spent("g", gkey), b.spent(), 1e-12), "算进那个群的账（键跟主回复的一样）")
    await p.spend.llm_generate("line", provider_id="chat-main", prompt="x", daily_max=60, timeout=3, route="chat",
                               umo=f"{PID}:FriendMessage:{U1}")
    check(near(b.scope_spent("u", p.mask.key("u", U1, "aiocqhttp")), (1000 * 2.5 + 100 * 10) / M, 1e-12),
          "私聊里调的：算进那个人的账")
    await p.terminate()

    # ═══════════════ B5 别的插件交来的 ═══════════════
    print("\n[B5 别的插件经公开的 record_usage 交来的：一律算「别的插件交来的」]")
    p = make(FakeCtx())
    b = p.budget.b
    ru = resp_of(usage=TokenUsage(input_other=1000, input_cached=0, output=0), raw=False)
    u1 = p.record_usage(ru)
    u2 = p.record_usage(ru, purpose="judge")
    u3 = p.record_usage(ru, model="gpt-4o", umo=f"{PID}:GroupMessage:{G2}")
    pt = b.report()["purposes"]["today"]
    check(u1 > 0 and near(u2, u1) and pt["other"][1] == 3 and pt["judge"][1] == 0,
          "老写法 record_usage(resp) 照旧；purpose 写 judge 也算别的插件的（不冒充活人感自己）", pt)
    check(near(u3, 1000 * 2.5 / M, 1e-12) and near(b.scope_spent("g", p.mask.key("g", G2, "aiocqhttp")), u3, 1e-12),
          "可选的 model / umo：按模型的价、算进那个群", u3)
    check(p.record_usage(object()) == 0.0 and p.record_usage(None) == 0.0, "交来的东西认不出：返回 0，不抛")
    await p.terminate()

    # ═══════════════ B6 关了「开启省 token」照样记账 ═══════════════
    print("\n[B6 关了「开启省 token」：照样记账（按用途也记），只是不拦]")
    p = make(FakeCtx(), budget={"enable": False})
    await p.on_llm_resp(Ev(G1, U1, "阿木木", "x", at=True), resp_of(model="gpt-4o", usage=TokenUsage(input_other=10, input_cached=0, output=10)))
    p.record_usage(resp_of(usage=TokenUsage(input_other=10, input_cached=0, output=10), raw=False))
    await p.spend.llm_generate("tail", provider_id="jp", prompt="x", daily_max=200, timeout=3)
    pt = p.budget.b.report()["purposes"]["today"]
    check(pt["reply"][1] == 1 and pt["other"][1] == 1 and pt["tail"][1] == 1, "主回复 / 别的插件 / 自己调的都照记", pt)
    eg = Ev(G1, U2, "小橙子", "随便聊")
    eg.set_extra("fatfish_kind", "chat")
    p.budget.b.record(10 ** 8, 0, 10 ** 7)
    check(p.budget.gate(eg) is False and not eg.is_stopped(), "不拦（花得再多也照回）")
    await p.terminate()

    # ═══════════════ B7 每日上限在模块层 ═══════════════
    print("\n[B7 每日上限：只压它自己想说的；ask() 也管；装了 cost_control / token_controller 让路]")
    ctx = FakeCtx()
    p = make(ctx, budget={"group_daily_usd": 0.001, "half_usd": 1000})
    p.budget.b.rng = SimpleNamespace(random=lambda: 0.0)
    await p.on_llm_resp(Ev(G1, U1, "阿木木", "x", at=True), resp_of(model="gpt-4o", usage=TokenUsage(input_other=1000, input_cached=0, output=0)))
    ec = Ev(G1, U2, "小橙子", "随便聊")
    ec.set_extra("fatfish_kind", "chat")
    check(p.budget.gate(ec) is True and ec.is_stopped() and (ec.get_extra("fatfish_budget") or {}).get("by") == "cap",
          "这个群今天超了：它自己插话不说（stop_event）", ec.get_extra("fatfish_budget"))
    ea = Ev(G1, U2, "小橙子", "在吗", at=True)
    check(p.budget.gate(ea) is False and not ea.is_stopped(), "有人 @ 它：照回")
    eo = Ev(G2, U2, "小橙子", "随便聊")
    eo.set_extra("fatfish_kind", "chat")
    check(p.budget.gate(eo) is False, "别的群没超：照常（掷骰子）")
    ok_, why = p.ask("extra", conv=f"{PID}:GroupMessage:{G1}")
    check(not ok_ and "这个群今天花了" in why and not RUN5.search(why), "别的插件 ask() 主动冒泡：这个群超了也说不行", why)
    cut_log = [ln for ln in CAP.lines if "这次不回" in ln and "每日上限" in ln]
    check(cut_log and not RUN5.search(cut_log[-1]) and "阿木木" not in cut_log[-1] and "小橙子" not in cut_log[-1],
          "日志写了为什么（打过码）", cut_log[-1:])
    ctx.stars = [star("astrbot_plugin_cost_control", "Token成本控制")]
    p._yield_at = 0.0
    ec2 = Ev(G1, U2, "小橙子", "随便聊")
    ec2.set_extra("fatfish_kind", "chat")
    check(p.yield_reason("budget_cap") and p.budget.gate(ec2) is False and not ec2.is_stopped(),
          "装了 cost_control：按群按人的上限让给它（这一句照常掷骰子），账照记", p.yield_reason("budget_cap"))
    st = p.budget.status_text()
    check("让给它管" in st and p.active("budget"), "/省token 写明让给了谁；省 token 的拦截本身不让路", st[-200:])
    p.config["compat"]["force_budget"] = True
    ec3 = Ev(G1, U2, "小橙子", "随便聊")
    ec3.set_extra("fatfish_kind", "chat")
    check(p.budget.gate(ec3) is True, "「强制开省 token 的拦截」：上限又管了")
    p.config["compat"]["force_budget"] = False
    ctx.stars = [star("astrbot_plugin_token_controller", "Token 流量控制")]
    p._yield_at = 0.0
    check(p.yield_reason("budget_cap") and not p.yield_reason("budget"), "装了 token_controller 也让（只让上限这一块）")
    sline = p.status_text()
    check("省 token 的按群 / 按人每日上限停用了（交给它）" in sline, "/活人感 里写了停用了哪一块", [x for x in sline.split("\n") if "停用" in x])
    await p.terminate()

    # ═══════════════ B8 /省token ═══════════════
    print("\n[B8 /省token：多的几行、金额按显示货币、没有 5 位以上的数字]")
    p = make(FakeCtx(), budget={"group_daily_usd": 0.5})
    for i in range(3):
        await p.on_llm_resp(Ev(G1, U1, "阿木木", "x", at=True),
                            resp_of(model="deepseek-chat", usage=TokenUsage(input_other=2000, input_cached=8000, output=300)))
    await p.spend.llm_generate("judge", provider_id="jp", prompt="x", daily_max=300, timeout=3, umo=f"{PID}:GroupMessage:{G1}")
    st = fk.scrub_digits(p.budget.status_text(), "#")
    need = ("活人感自己今天花了", "今天 ¥", "昨天", "本月", "缓存命中率：最近 24 小时 77%", "4 次调用", "金额按人民币显示", "每日上限：每个群 ¥3.60",
            "用到的模型：", "按内置价：deepseek", "回复意愿")  # 命中率：主回复 3 ×（2000 没命中 + 8000 命中）+ 判断 1000 没命中 → 77%
    check(all(x in st for x in need) and "$" not in st.split("\n")[0], "该有的几行都有（新装：金额按人民币，汇率 7.2）",
          [x for x in need if x not in st] or st)
    check(not RUN5.search(st) and "#" not in st, "没有 5 位以上的数字（次数、token 数都写成「1.2万」这种）", st)
    p.config["budget"]["currency"] = "USD"
    st2 = p.budget.status_text()
    check("$" in st2 and "¥" not in st2 and "金额按人民币显示" not in st2, "显示货币改成美元：跟以前一样按 $ 写", st2[:120])
    await p.terminate()

    # ═══════════════ B9 显示货币：新装 / 升级 ═══════════════
    print("\n[B9 显示货币：新装按人民币；升级上来的第一次加载写成美元（只写一次）]")
    Cfg.saved = 0
    p = make(FakeCtx(), cls=Cfg)
    meta = p.store.data.get("meta") or {}
    check(p.budget.b.cfg["currency"] == "CNY" and "currency" not in p.config["budget"] and meta.get("currency_checked") == main.VERSION
          and Cfg.saved == 0, "新装：按默认的人民币显示、配置不动、存档打上标记", (p.config["budget"], meta.get("currency_checked"), Cfg.saved))
    root, data_dir = p._test_root, p.data_dir
    await p.terminate()
    stj = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))
    stj["meta"].pop("currency_checked", None)  # 装成上一个版本留下的存档
    (data_dir / "state.json").write_text(json.dumps(stj, ensure_ascii=False), encoding="utf-8")
    n0 = len(CAP.lines)
    up = make(FakeCtx(), root=root, cls=Cfg, budget={"currency": "CNY"})
    tip = [ln for ln in CAP.lines[n0:] if "[省token] 升级" in ln and "显示货币" in ln]
    check(up.config["budget"]["currency"] == "USD" and Cfg.saved == 1 and up.budget.status_text().split("\n")[0].count("$") >= 1,
          "升级上来（以前就有存档）：写成美元、存一次配置，看到的数跟以前一样", (up.config["budget"], Cfg.saved))
    check(tip and "再点保存会把这一项盖回默认" in tip[0], "日志说一次：怎么换成人民币；WebUI 旧页面再保存会盖回去", tip)
    await up.terminate()
    again = make(FakeCtx(), root=root, cls=Cfg, budget={"currency": "CNY"})  # 他后来自己换成了人民币
    check(again.config["budget"]["currency"] == "CNY" and Cfg.saved == 1, "第二次加载：不再写（他换成人民币就是人民币）")
    await again.terminate()
    stj = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))
    stj["meta"].pop("currency_checked", None)
    (data_dir / "state.json").write_text(json.dumps(stj, ensure_ascii=False), encoding="utf-8")
    keep = make(FakeCtx(), root=root, cls=Cfg, budget={"currency": "USD"})
    check(keep.config["budget"]["currency"] == "USD" and Cfg.saved == 1, "升级时本来就是美元：不动、不存配置")
    await keep.terminate()

    # ═══════════════ B10 命中率的原因 ═══════════════
    print("\n[B10 命中率的原因：回话请求最后一步记人设哈希和对话记录条数（只读不改）；/reset 清掉]")
    p = make(FakeCtx())
    ev = Ev(G1, U1, "阿木木", "x", at=True)
    ctxs = [{"role": "user", "content": f"第 {i} 句"} for i in range(10)]
    req = SimpleNamespace(system_prompt="你是小鱼", contexts=ctxs)
    r1 = p.budget.note_request(ev, req)
    r2 = p.budget.note_request(ev, req)
    req.system_prompt = "你是小鱼\n现在 13:40"
    r3 = p.budget.note_request(ev, req)
    req.contexts = ctxs[:2]
    r4 = p.budget.note_request(ev, req)
    check((r1, r2, r3, r4) == (None, (False, False), (True, False), (False, True)),
          "第一轮不比；一样 → 都没变；人设变了 → 记一轮；对话记录从 10 条掉到 2 条 → 记「少了一大截」", (r1, r2, r3, r4))
    check(req.system_prompt == "你是小鱼\n现在 13:40" and req.contexts == ctxs[:2] and len(ctxs) == 10, "请求原样没动（只读不改）")
    q = p.budget.b.report()["req_today"]
    check(q == {"n": 3, "sp": 1, "cut": 1}, "今天那一行记着：比了几轮、人设变了几轮、少了一大截几轮", q)
    check(p.budget.on_reset(ev) == 1 and p.budget.note_request(ev, req) is None, "/reset 以后：这个会话从头比（重置后本来就是空的，不算被截断）")
    check(len(p.budget._seen) <= budget_mod.MAX_SEEN and budget_mod.MAX_SEEN == 200, "内存里最多记 200 个会话")
    await p.terminate()

    # ═══════════════ B11 面板 ═══════════════
    print("\n[B11 面板：打码、full=1 才有原号、货币、模型名里的长数字换成 #]")
    ctx = FakeCtx()
    p = make(ctx, budget={"group_daily_usd": 0.5, "model_prices": ["ep-12345-abc = 1,1,1"]})
    await p.on_llm_resp(Ev(G1, U1, "阿木木", "x", at=True), resp_of(model="gpt-4o", usage=TokenUsage(input_other=1000, input_cached=0, output=10)))
    ev_odd = Ev(G2, U2, "小橙子", "x", at=True)
    ev_odd.set_extra("selected_provider", "odd")
    await p.on_llm_resp(ev_odd, resp_of(usage=TokenUsage(input_other=10, input_cached=0, output=10)))
    snap = p.snapshot()
    sb = snap["budget"]
    rep = sb["report"]
    check(sb["currency"] == {"code": "CNY", "symbol": "¥", "rate": 7.2} and not sb["cap_yield"], "面板拿得到显示货币（面板按它换算）", sb["currency"])
    tg = rep["top"]["g"]
    tu = rep["top"]["u"]
    check(tg and tg[0]["g"].startswith("群#") and KEY.match(tg[0]["gref"]) and tu and tu[0]["who"] in ("阿*", "小*")
          and tu[0]["uid"].startswith("人#") and KEY.match(tu[0]["uref"]),
          "最近 24 小时花得最多的群 / 人：只有编号、名字首字和 ref", (tg[:1], tu[:1]))
    check(not leaks(sb) and not has_raw(sb), "省 token 这一块：没有 5 位以上的数字、没有名字全名、没有 UMO，默认没有 raw_*", leaks(sb)[:5])
    check(any(x["model"] == "ep-#-abc" and x["src"] == "user" for x in rep["models"]) and rep["price"]["user"] == ["ep-#-abc"],
          "模型名、你填的关键字里 5 位以上的数字换成 #", rep["models"])
    sf = p.snapshot(full=True)["budget"]["report"]["top"]
    check(any(x.get("raw_id") == G1 and x.get("raw_gid") == G1 for x in sf["g"]) and any(x.get("raw_id") == U1 for x in sf["u"]),
          "full=1：同一条里多出 raw_id（群的还有 raw_gid）", (sf["g"][:1], sf["u"][:1]))
    check(set(rep) >= {"days", "purposes", "self_today", "month", "hit", "models", "price", "top", "caps", "advice", "req_today"},
          "面板拿得到：按天 / 用途 / 活人感自己 / 本月 / 命中率 / 模型 / 价表说明 / 按群按人 / 上限 / 建议", sorted(rep))
    html = (d / "views" / "panel" / "index.html").read_text(encoding="utf-8")
    # （v0.7.0 统一做法十.2）面板换成共用外壳：「省 token」折叠块里照旧有这几样
    check(all(x in html for x in ("renderBudget", "今天的钱花在哪", "缓存命中率", "花得最多的群", "d.currency", 'cap: "超了每日上限"', "次调用")),
          "面板：「省 token」折叠块里有钱花在哪 · 按天 · 缓存命中 · 按群按人，金额按显示货币，最近的决定认得 cap")
    await p.terminate()


asyncio.run(flow())
ALOG.removeHandler(CAP)

# ═══════════════ B12 让路表 / 源码 ═══════════════
print("\n[B12 让路表：cost_control / token_controller → 按群按人的每日上限；源码]")
check(cpt.KNOWN["cost_control"][1] == ("budget_cap",) and cpt.KNOWN["token_controller"][1] == ("budget_cap",)
      and all(len(cpt.WHY[k]) == 2 and all(cpt.WHY[k]) for k in ("cost_control", "token_controller"))
      and cpt.parent_of("budget_cap") == "budget" and cpt.MOD_NAMES["budget_cap"].startswith("省 token")
      and cpt.SUBS == {"poke": "rhythm", "repeat": "rhythm"},
      "让路表加了两家（只让按群按人的每日上限，强制开跟着「强制开省 token 的拦截」）；群聊节奏的 SUBS 没动")
f = cpt.detect([star("astrbot_plugin_cost_control", "Token成本控制"), star("astrbot_plugin_token_controller", "Token 流量控制")],
               own="astrbot_plugin_fatfish_alive")
check({x[0] for x in f} == {"cost_control", "token_controller"} and all(cpt.yields(x, "budget_cap", p_) for x in f for p_ in (True, False))
      and not any(cpt.yields(x, "budget", False) for x in f), "认得出这两家；群里、私聊都让上限；省 token 的拦截不让", f)
ms = (d / "main.py").read_text(encoding="utf-8")
resp_src = ms.split("async def on_llm_resp(", 1)[-1].split("\n    @", 1)[0]
check("self._hook_ok(event)" in resp_src and resp_src.find("self.budget.turn_model(event, resp)") < resp_src.find("self.budget.on_resp(event, resp, info=info)")
      and resp_src.find("self.note_tool_sends(event)") < resp_src.find("self.budget.turn_model("),
      "main.on_llm_resp：先问这一轮用的哪个模型，再记账（开头照旧问 hook_allows、先记工具发过的话）")
late = ms.split("async def on_llm_req_late(", 1)[-1].split("\n    @", 1)[0]
check(late.find("self.guard.neutralize(") < late.find("self.budget.note_request(event, req)"), "回话请求的最后一步：防伪造之后记一下人设哈希")
check("self.guard, self.budget)" in ms.split("def session_reset(", 1)[-1].split("\n    def ", 1)[0], "/reset：省 token 的那一份也清")
pub = ms.split("def record_usage(", 1)[-1].split("\n    def ", 1)[0]
check('provider_id="", purpose="", model="", umo=""' in pub and "external=True" in pub, "公开的 record_usage：老参数原样、多了可选的 model / umo")
check("self._migrate_config()\n        self._migrate_preset()" in ms
      and "self._migrate_preset()  # 要在搬旧配置之后：搬进来的也算「以前改过的」\n        self._migrate_split()" in ms
      and ms.find("self._migrate_currency()") < ms.find("self._migrate_config()\n"),
      "显示货币的升级在别的升级前面（改了先不存，跟后面几步一起只存一次）；老的几步顺序没动")
sp_src = (d / "modules" / "spend_mod.py").read_text(encoding="utf-8")
check('contexts=None, umo=""' in sp_src and "purpose=feat, umo=umo" in sp_src, "额外调模型的账本：多传 umo 给省 token（按群按人记账）")
rm_src = (d / "modules" / "rhythm_mod.py").read_text(encoding="utf-8")
gm_src = (d / "modules" / "gather_mod.py").read_text(encoding="utf-8")
gd_src = (d / "modules" / "guard_mod.py").read_text(encoding="utf-8")
check(rm_src.count("umo=umo,  # （B11）") == 2 and "umo=getattr(ev, \"unified_msg_origin\", \"\")" in gm_src and "umo=umo,  # （B11）" in gd_src,
      "判断 / 冷场收尾 / 尾巴含糊 / 空回救援四处都传了 umo")
bsrc = (d / "core" / "budget.py").read_text(encoding="utf-8")
imps = re.findall(r"^\s*(?:from|import)\s+(\S+)", bsrc, re.M)
check(sorted(set(imps)) == ["math", "random", "re", "time"], "core/budget.py 只引标准库（单测按文件单独加载）", imps)
six = [m.group(0)[:2] + "…" for m in re.finditer(r"\d{6,}", Path(__file__).read_text(encoding="utf-8"))]
check(not six, "这个文件里没有 6 位以上的连续数字", six)
done()
