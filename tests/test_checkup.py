#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B12（体检：「/活人感 体检」+ 统一结构 + 新规则 + 哪里不对：alive-gather-06 / alive-budget-10 / alive-send-09 / alive-send-13 /
alive-guard-12 / alive-ux-04、统一做法三.1～三.6、二.3、一.8）的单元测试：python tests/test_checkup.py [插件目录 默认上一层]

  1 新加的 AstrBot 设置规则，各一正一反：输出工具调用信息（冲突）、合并 Agent 中间消息（真有工具才报）、第三方执行器（两版键名都试）、
    群聊图片转述（group_icl + image_caption + 填了模型才报）、上下文压缩用对话模型（两版键名都试、今天真压缩过才报）、
    报错私信却没有 QQ 管理员、文转图 / TTS（自己分段关着时；开着时照旧 split_t2i / split_tts，不重复）；
    新规则的 keys 都在装好的 AstrBot 默认配置里，两版不一样的放 VKEYS（装的哪一版就对哪一版的键）
  2 体检的每一项（纯函数）：触发 / 不触发各一例；一项出错变 skip、别的照常；三.2 的字段一个不少；排序 错误 → 警告 → 查不了 → 正常
  3 每个 plugin: 引用在 _conf_schema.json 里真有、「去哪改」里的中文名一字不差、高级项带「（先打开「显示高级项」）」
  4 聊天 / 日志的样子（三.3）：群里最多 6 条 +「还有 N 条，去面板看」、正常合成一行、最后一句只读；日志只写问题行，AstrBot 设置那几条
    留给 [自检]；/活人感 第一行那一截
  5 真 FatfishAlive + 假 AstrBot：权限（AstrBot 管理员哪里都行；群主 / 群管理员只在本群、只看全局 + 本群；群名片写「群主」的普通群友不行；
    私聊里群主不算）；同一个群 30 秒只回一次；回话里没有 5 位以上的数字；群里不列别的群；非管理员看状态不行；/活人感 自检：管理员照旧
    老的那段、群主当成体检；AstrBot 关了「没权限时回一句」就不回
  6 事实从哪来：选的模型找不到（fk.provider_exists）、名单外的群、会话开关、QQ 连没连上 / 开机宽限、QQ 通知、工具个数、
    档位盖住改过的项（二.3）、4.30（没有 _ACTIVE_AGENT_RUNNERS）改不了记录只在今天真碰上时标黄、发消息每样在不在管
  7 开机 / 平台加载好：日志一行汇总 + 问题行、同一行只写一次；面板：alive.checkup、doctor 接口、op=checkup 重查、超过 10 分钟就重查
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

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_ck_root_"))
d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
PKG = d.name
sys.path.insert(0, str(d.parent))

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:900]}"))


def done():
    ok = sum(1 for c, _ in RES if c)
    bad = [m for c, m in RES if not c]
    print("\n" + "=" * 60)
    print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
    for m in bad:
        print("    -", m)
    print("=" * 60)
    sys.exit(1 if bad else 0)


main = importlib.import_module(f"{PKG}.main")
fk = main.fk
SC = importlib.import_module(f"{PKG}.core.selfcheck")
DR = importlib.import_module(f"{PKG}.core.doctor")
SCHEMA = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
RUN5 = re.compile(r"\d{5,}")
G1, G2, G3 = "70051", "70052", "70053"
U1, U2, U3, ADMIN = "30051", "30052", "30053", "30059"
BOT = "20005"
PID = "napcat"
NOW = 2 * 10**9  # 假的「现在」（纯函数那几节用）
ALL_ITEMS = []  # 各节跑出来的每一条（第 3 节拿去对 plugin: 引用）


def clean(desc):
    return str(desc or "").replace("（档位管）", "").strip()


# ═══════════════ 1 新加的 AstrBot 设置规则 ═══════════════
print("[1 新加的 AstrBot 设置规则：一正一反、两版键名]")
MODS = {"rhythm": True, "gather": True, "send": True, "guard": True, "typing_human": False, "typing_brake": False, "quote_mode": "smart"}
NEW = ("tool_status", "buffer_off", "third_party", "image_caption", "compress_llm", "admin_qq", "t2i_long", "tts_on")


def ids(cfg, **mods):
    return [f["id"] for f in SC.check(cfg, dict(MODS, **mods))]


def hit(cfg, rid, **mods):
    return next((f for f in SC.check(cfg, dict(MODS, **mods)) if f["id"] == rid), None)


check(all(r in SC.RULES for r in NEW) and set(SC.VKEYS) == {"third_party", "compress_llm"}
      and not SC.RULES["third_party"]["keys"] and not SC.RULES["compress_llm"]["keys"],
      "八条新规则都在 RULES 里；两版键名不一样的两条（第三方执行器、上下文压缩）不放 keys、放 VKEYS")
check(all(set(SC.VKEYS[r]) == {"4.29", "4.30"} for r in SC.VKEYS)
      and SC.VKEYS["third_party"]["4.29"] == ("agent_runner.runner_type",) and SC.VKEYS["third_party"]["4.30"] == ("agent.runtime",)
      and SC.VKEYS["compress_llm"]["4.30"][0] == "agent.config.compression.overflow_strategy",
      "VKEYS：4.29 读 agent_runner.*，4.30 读 agent.*（根键改了名）", SC.VKEYS)
ts = hit({"provider_settings": {"show_tool_use_status": True}}, "tool_status")
check(ts and ts["level"] == "冲突" and "兜底拦不到" in ts["why"] and ts["where"].endswith("「输出工具调用信息」")
      and "tool_status" not in ids({"provider_settings": {"show_tool_use_status": False}})
      and "tool_status" not in ids({"provider_settings": {"show_tool_use_status": True}}, guard=False, send=False),
      "「输出工具调用信息」开着 → 冲突（「调用工具」那句直接发、兜底拦不到）；关着 / 兜底和发消息都关着不报", ts)
check("🔨" not in json.dumps([ts], ensure_ascii=False), "说明里不靠 emoji")
bo = hit({"provider_settings": {"buffer_intermediate_messages": False}}, "buffer_off", tools=3)
check(bo and bo["level"] == "建议" and "3 个" in bo["now"] and "并成一条" in bo["fix"]
      and "buffer_off" not in ids({"provider_settings": {"buffer_intermediate_messages": False}})
      and "buffer_off" not in ids({"provider_settings": {"buffer_intermediate_messages": False}}, tools=0)
      and "buffer_off" not in ids({"provider_settings": {"buffer_intermediate_messages": True}}, tools=3)
      and "buffer_off" not in ids({"provider_settings": {"buffer_intermediate_messages": False, "streaming_response": True}}, tools=3),
      "「合并 Agent 中间消息」关着、真注册了工具 → 建议打开（AstrBot 自带的合并）；没工具 / 已经开了 / 流式开着（它不管）不报", bo)
tp29 = hit({"agent_runner": {"runner_type": "dify"}}, "third_party")
tp30 = hit({"agent": {"runtime": "coze"}}, "third_party")
check(tp29 and tp29["level"] == "冲突" and "Dify" in tp29["now"] and "攒一攒不等" in tp29["why"]
      and tp30 and "Coze" in tp30["now"]
      and "third_party" not in ids({"agent_runner": {"runner_type": "local"}})
      and "third_party" not in ids({"agent": {"runtime": "astrbot"}})
      and "third_party" not in ids({"agent": {"runtime": "astrbot"}, "agent_runner": {"runner_type": "dify"}})
      and "third_party" not in ids({"agent_runner": {"runner_type": "dify"}}, gather=False, rhythm=False),
      "第三方执行器：4.29 的 runner_type 不是 local、4.30 的 runtime 是 dify / coze… → 冲突；两个键都试（4.30 的先，残留的老键不算）；"
      "local / astrbot、攒一攒和群聊节奏都关着不报", (tp29, tp30))
IC = {"provider_ltm_settings": {"group_icl_enable": True, "image_caption": True, "image_caption_provider_id": "cheap-vision"}}
ic = hit(IC, "image_caption")
icx = copy.deepcopy(IC)
icx["provider_ltm_settings"]["image_caption_provider_id"] = ""
icy = copy.deepcopy(IC)
icy["provider_ltm_settings"]["group_icl_enable"] = False
check(ic and ic["level"] == "建议" and "活人感的账" in ic["why"] and "image_caption" not in ids(icx) and "image_caption" not in ids(icy),
      "群聊图片转述：群聊上下文开着、自动理解图片开着、而且填了转述模型 → 建议（每张图一次调用、谁的账都记不到）；没填模型 / 群聊上下文关着不报", ic)
C29 = {"agent_runner": {"config": {"compression": {"overflow_strategy": "llm_compress", "provider_id": ""}}}}
C30 = {"agent": {"config": {"compression": {"overflow_strategy": "llm_compress", "provider_id": ""}}}}
cc29, cc30 = hit(C29, "compress_llm", cut=2), hit(C30, "compress_llm", cut=2)
C30b = copy.deepcopy(C30)
C30b["agent"]["config"]["compression"]["provider_id"] = "cheap"
C29b = copy.deepcopy(C29)
C29b["agent_runner"]["config"]["compression"]["overflow_strategy"] = "truncate_by_turns"
check(cc29 and cc30 and cc29["level"] == "建议" and "今天有 2 轮" in cc29["now"]
      and "compress_llm" not in ids(C29) and "compress_llm" not in ids(C29, cut=0)
      and "compress_llm" not in ids(C30b, cut=2) and "compress_llm" not in ids(C29b, cut=2),
      "上下文压缩：由 LLM 压缩、压缩模型留空、今天真有记录被压缩 / 截断 → 建议；两版键名都认；没压缩过 / 选了压缩模型 / 按轮数截断不报", (cc29, cc30))
aq = hit({"admins_id": ["astrbot"]}, "admin_qq", notify_admin=True)
check(aq and aq["level"] == "建议" and "QQ 号" in aq["fix"] and "admin_qq" not in ids({"admins_id": ["astrbot", "30059"]}, notify_admin=True)
      and "admin_qq" not in ids({"admins_id": ["astrbot"]}),
      "报错私信开着、管理员 ID 里没有 QQ 号 → 建议；有一个 QQ 号 / 没开报错私信不报", aq)
T2I = {"t2i": True, "t2i_word_threshold": 100}
tl = hit(T2I, "t2i_long", send_live=True, typing_brake=True)
check(tl and "超过 100 字" in tl["now"] and "t2i_long" not in ids(T2I, send_live=True)
      and "t2i_long" not in ids(T2I, send_live=True, typing_brake=True, self_split=True)
      and "split_t2i" in ids(T2I, send_live=True, typing_brake=True, self_split=True),
      "文转图 + 打字刹车（自己分段关着）→ 建议；刹车关着不报；自己分段开着时由 split_t2i 报、不重复", tl)
TTS = {"provider_tts_settings": {"enable": True, "trigger_probability": 1.0}}
tt = hit(TTS, "tts_on", send_live=True, quote_mode="always")
check(tt and "引用" in tt["why"] and "tts_on" not in ids(TTS, send_live=True, quote_mode="off")
      and "tts_on" not in ids({"provider_tts_settings": {"enable": True, "trigger_probability": 0}}, send_live=True, quote_mode="always")
      and "tts_on" not in ids(TTS, send_live=True, quote_mode="always", self_split=True)
      and "split_tts" in ids(TTS, send_live=True, quote_mode="always", self_split=True)
      and "tts_on" not in ids(TTS, quote_mode="always"),
      "TTS 开着（引用要挂 / 刹车开着）→ 建议；不管引用、概率 0、自己分段开着（由 split_tts 报）、发消息没在干活都不报", tt)
check(SC.check({}, dict(MODS)) == [x for x in SC.check({}, dict(MODS)) if x["id"] not in NEW]
      and not set(NEW) & set(ids({"provider_settings": {}, "admins_id": ["astrbot"]})),
      "不带新键的老 MODS：新规则一条都不出（老的调用方 / 老单测照旧）")


def astrbot_defaults():
    """装好的 AstrBot 的默认配置（DEFAULT_CONFIG）：临时目录里起子进程读（import astrbot.core 会在当前目录建 data/）"""
    if importlib.util.find_spec("astrbot") is None:
        return None
    code = "import json; from astrbot.core.config.default import DEFAULT_CONFIG as D; print(json.dumps(D, default=str))"
    try:
        with tempfile.TemporaryDirectory(prefix="alive-ck-") as tmp:
            r = subprocess.run([sys.executable, "-c", code], cwd=tmp, env=dict(os.environ, ASTRBOT_ROOT=tmp),
                               capture_output=True, text=True, timeout=180)
        return json.loads([x for x in r.stdout.splitlines() if x.startswith("{")][-1])
    except Exception:  # noqa: BLE001
        return None


DEF = astrbot_defaults()
if DEF is None:
    print("  （没装 AstrBot：跳过「拿装好的 AstrBot 默认配置对键名」）")
else:
    keys = sorted({k for r in NEW for k in SC.RULES[r]["keys"]})
    miss = [k for k in keys if SC._get(DEF, k, "∅") == "∅"]
    check(not miss, f"新规则 keys 里的 {len(keys)} 个键都在装好的 AstrBot 默认配置里", miss)
    ver = "4.30" if isinstance(DEF.get("agent"), dict) else "4.29"
    vmiss = [k for r in SC.VKEYS for k in SC.VKEYS[r][ver] if SC._get(DEF, k, "∅") == "∅"]
    other = "4.29" if ver == "4.30" else "4.30"
    check(not vmiss and SC._get(DEF, SC.VKEYS["third_party"][other][0]) is None,
          f"装的是 {ver}：VKEYS 里 {ver} 那一组键都在它的默认配置里，另一版的不在（所以要两个都试）", vmiss)
    check(not set(NEW) & set(ids(DEF)), "AstrBot 真的默认配置 + 老 MODS：新规则一条都不报", ids(DEF))
    check("compress_llm" in ids(DEF, cut=1) and "third_party" not in ids(DEF),
          f"真的默认配置（{ver}）：LLM 压缩 + 压缩模型留空，今天压缩过 → 报（按版本取到了键）；执行器是自带的 → 不报")
    d2 = copy.deepcopy(DEF)
    if ver == "4.30":
        d2["agent"]["runtime"] = "dify"
    else:
        d2["agent_runner"]["runner_type"] = "dify"
    check("third_party" in ids(d2), f"真的默认配置（{ver}）把执行器换成 dify：报")

# ═══════════════ 2 体检的每一项（纯函数）═══════════════
print("\n[2 体检的每一项：触发 / 不触发、出错变 skip、字段齐、排序]")
FEATS = ("judge", "tail", "line", "rescue")


def base_F(**over):
    """一份「什么都正常」的事实（main._checkup_facts 给的那种）"""
    F = {
        "plugin": "astrbot_plugin_fatfish_alive", "name": "鱼力max · 活人感", "version": "0.5.3", "tested": ("4.29.4", "4.30.0"),
        "astrbot": "4.29.4", "at": NOW, "schema": SCHEMA, "enabled": True, "uptime": 3600, "cross": True,
        "caps": {"steering": "same_sender", "hooks": {"on_agent_begin": True, "on_agent_done": True}, "active_runners": True},
        "stats": {},
        "sessions": {"n": 2, "off": []},
        "store": {"readonly": False, "from": "ok", "health": "", "saved_at": NOW - 30},
        "platforms": [{"name": "aiocqhttp", "status": "running", "connected": 1}, {"name": "webchat", "status": "running", "connected": None}],
        "boot": False,
        "tz": {"spans": [], "quiet_ok": True, "quiet_name": "Asia/Shanghai", "quiet_from": "config", "quiet_label": "北京时间",
               "clock": "北京时间", "clock_note": ""},
        "yield": {"auto": True, "found": []},
        "family": [],
        "caps_rows": [{"id": "astrbot", "name": "AstrBot 版本", "level": "ok", "how": "4.29.4"},
                      {"id": "history", "name": "改对话记录", "level": "ok", "how": "能改"},
                      {"id": "tool_usage", "name": "一轮调工具的前几次用量", "level": "ok", "how": "补得上"}],
        "models": {f: {"used": True, "pid": "cheap", "exists": True, "fallback": "chat", "today": {}} for f in FEATS},
        "spend": {f: {"used": 1, "max": 100, "trip_hm": ""} for f in FEATS},
        "budget_advice": [],
        "astr": {"profiles": ["默认"], "findings": [], "rules": len(SC.RULES), "error": ""},
        "preset": {"key": "default", "name": "默认", "changed": []},
        "quiet": {"spans": [], "bad": [], "tz": "北京时间"},
        "groups": {"listed": 0},
        "send": [{"key": "self_split", "name": "自己分段", "on": True, "live": True, "why": "", "fix": "", "ref": "plugin:send.self_split"}],
        "notices": {"qq": True, "uptime": 3600, "recall": NOW - 120, "typing": 0, "poke": 0},
        "here": None,
        "skip_ai": False,
    }
    for k, v in over.items():
        F[k] = v
    return F


def run(F, checks=None):
    res = SC.checkup(F, checks)
    ALL_ITEMS.extend(res["items"])
    return res


def by_id(F):
    return {x["id"]: x for x in run(F)["items"]}


def st(F, iid):
    it = by_id(F).get(iid)
    return it["status"] if it else None


r0 = run(base_F())
check(r0["summary"]["error"] == 0 and r0["summary"]["warn"] == 0 and r0["summary"]["ok"] >= 15,
      f"什么都正常：0 错误 0 警告（{r0['summary']['ok']} 项正常）", [(x["id"], x["status"], x["title"]) for x in r0["items"] if x["status"] != "ok"])
need = set(SC.FIELDS)
check(set(r0) >= {"plugin", "name", "version", "astrbot", "at", "summary", "items"} and r0["version"] == "v0.5.3"
      and set(r0["summary"]) == {"error", "warn", "ok", "skip"} and all(need <= set(x) for x in r0["items"])
      and all(x["status"] in SC.STATUSES and x["group"] in SC.GROUPS and x["scope"] for x in r0["items"]),
      "三.2 的结构：plugin / name / version / astrbot / at / summary，每一条 id / group / status / title / now / why / fix / where / ref / scope",
      [x for x in r0["items"] if not need <= set(x)][:2])
check(len({x["id"] for x in r0["items"]}) == len(r0["items"]), "每一条的 id 不重复")
# 版本
check(st(base_F(), "core.version") == "ok" and st(base_F(astrbot="4.30.0-beta.2"), "core.version") == "ok"
      and st(base_F(astrbot="4.31.0"), "core.version") == "warn" and st(base_F(astrbot=""), "core.version") == "skip",
      "版本：4.29.4 / 4.30.0-beta.2 测过 → 正常；别的版本 → 警告「没测过」；认不出 → 查不了")
v2 = by_id(base_F(astrbot="4.29.2"))["core.version"]
check(v2["status"] == "warn" and "决策模型" in v2["why"] and "决策模型" not in by_id(base_F(astrbot="4.29.10"))["core.version"]["why"],
      "4.29.0～4.29.3 另写「没有决策模型，这一路退回…」（4.29.10 不算）", v2)
# 平台
pf = lambda **kw: by_id(base_F(**kw))["core.platform"]  # noqa: E731
check(pf()["status"] == "ok" and "已连上" in pf()["title"]
      and pf(platforms=[{"name": "webchat"}])["status"] == "warn"
      and pf(platforms=[], boot=True)["status"] == "skip"
      and pf(platforms=None)["status"] == "skip"
      and pf(platforms=[{"name": "aiocqhttp", "connected": 0}], uptime=60)["status"] == "ok"
      and pf(platforms=[{"name": "aiocqhttp", "connected": 0}], uptime=3600)["status"] == "warn"
      and pf(platforms=[{"name": "aiocqhttp", "connected": None}])["status"] == "ok",
      "QQ：连上 → 正常；没有 aiocqhttp → 警告；开机平台还没加载 / 读不到 → 查不了；刚开机还没连上 → 正常（宽限 3 分钟）；"
      "过了宽限还没连上 → 警告；看不出来 → 正常")
check("反向 WebSocket" in pf(platforms=[{"name": "aiocqhttp", "connected": 0}], uptime=3600)["fix"], "没连上：改法写 NapCat 的反向 WebSocket")
# 总开关
check(st(base_F(enabled=False), "core.enabled") == "warn" and by_id(base_F(enabled=False))["core.enabled"]["ref"] == "plugin:alive.enabled"
      and st(base_F(), "core.enabled") == "ok", "总开关关着 → 警告（指到「开启 鱼力max · 活人感」）；开着 → 正常")
# 会话开关（提示：多半是自己关的，算正常，只把数写在标题里）
OFF = {"n": 3, "off": [{"where": "群#abcd", "why": "这个会话里关了本插件"}]}
s1, s2 = by_id(base_F(sessions=OFF))["core.sessions"], by_id(base_F(sessions=OFF, cross=False))["core.sessions"]
check(s1["status"] == "ok" and "1 个会话" in s1["title"] and "群#abcd" in s1["now"] and "群#abcd" not in s2["now"]
      and st(base_F(sessions=None), "core.sessions") == "skip",
      "会话开关：有会话单独关了 → 只提示（标题里写几个、私聊 / 面板列编号，群里只写个数）；没查 → 查不了", (s1, s2))
# 存档
check(st(base_F(store={"readonly": True, "health": "存档读不了"}), "core.store") == "error"
      and st(base_F(store={"readonly": False, "health": "存档坏了，已用备份恢复"}), "core.store") == "warn"
      and "分钟" in by_id(base_F(store={"saved_at": NOW - 600}))["core.store"]["now"] and st(base_F(), "core.store") == "ok",
      "存档：只读 → 错误（重启就丢）；用了备份 → 警告；能写 → 正常（写最近一次写盘多久前）")
# 时区
TZB = {"spans": ["01:00-07:00"], "quiet_ok": False, "quiet_name": "Asia/Beijing", "quiet_from": "config", "clock": "北京时间"}
tz1 = by_id(base_F(tz=TZB))["core.tz"]
check(tz1["status"] == "warn" and tz1["ref"] == "plugin:alive.quiet_tz"
      and st(base_F(tz=dict(TZB, spans=[])), "core.tz") == "ok"
      and st(base_F(tz=dict(base_F()["tz"], clock_note="时区「Mars/Olympus」认不出")), "core.tz") == "warn"
      and st(base_F(tz=dict(base_F()["tz"], clock_note="AstrBot 没配时区：按北京时间算")), "core.tz") == "ok",
      "时区：设了免打扰而时区认不出 → 警告（指到「免打扰按哪个时区」）；没设免打扰不报；AstrBot 的时区认不出 → 警告；只是没配 → 正常", tz1)
# 让路
FOUND = {"auto": True, "found": [{"label": "angel_heart", "text": "攒一攒、群聊节奏"}]}
check(st(base_F(**{"yield": FOUND}), "core.yield") == "ok" and "angel_heart" in by_id(base_F(**{"yield": FOUND}))["core.yield"]["title"]
      and st(base_F(**{"yield": dict(FOUND, auto=False)}), "core.yield") == "warn"
      and by_id(base_F(**{"yield": dict(FOUND, auto=False)}))["core.yield"]["ref"] == "plugin:compat.auto_yield",
      "让路：装了同类插件、在让 → 正常（写让了什么）；关了自动让路还装着 → 警告（两边都管）")
# 鱼力max 一起装的（三.4 #10）：只是提示
fm = by_id(base_F(family=["aiguard", "groupadmin"]))["core.family"]
fn_ = by_id(base_F(family=[], skip_ai=True))["core.family"]
check(fm["status"] == "ok" and "认 AI、群管说了算" in fm["title"] and fn_["status"] == "ok" and "没装「认 AI」" in fn_["title"]
      and "没装「认 AI」" not in by_id(base_F(family=["aiguard"], skip_ai=True))["core.family"]["title"]
      and "core.family" not in by_id(base_F(family=None)),
      "鱼力max 一起装的：列出来；开着「别人家的 AI 不接话」却没装认 AI → 标题里提一句；读不到 → 不出这一项", (fm, fn_))
# 能力：4.30 改不了记录 / 拿不到工具循环用量：今天真碰上才标黄
R430 = [{"id": "history", "name": "改对话记录", "level": "warn", "how": "改不了（4.30）"},
        {"id": "tool_usage", "name": "工具循环用量", "level": "warn", "how": "拿不到（4.30）"},
        {"id": "persona", "name": "人格", "level": "warn", "how": "拿不到人格"}]
c0 = by_id(base_F(caps_rows=R430))
c1 = by_id(base_F(caps_rows=R430, stats={"hist_fix_fail": 2, "tool_usage_missing": 1}))
check(c0["cap.history"]["status"] == "ok" and "改不了" in c0["cap.history"]["title"] and c0["cap.tool_usage"]["status"] == "ok"
      and c1["cap.history"]["status"] == "warn" and c1["cap.tool_usage"]["status"] == "warn" and c1["cap.history"]["fix"]
      and c0["cap.persona"]["status"] == "warn" and "cap.astrbot" not in c0,
      "能力：4.30 改不了对话记录 / 拿不到工具循环前几次用量 → 今天还没碰上算正常（标题照写「改不了」），碰上了才警告；"
      "别的拿不到的照能力那一行标黄；版本那一行不重复")
cb = lambda caps: by_id(base_F(caps=caps))["cap.busy"]["status"]  # noqa: E731
check(cb({"steering": "same_sender", "hooks": {}}) == "ok" and cb({"steering": "any_sender", "hooks": {"on_agent_begin": True, "on_agent_done": True}}) == "ok"
      and cb({"steering": "any_sender", "hooks": {}}) == "warn" and cb({}) == "skip",
      "认「正在回」：4.29 只并同一个人 → 正常；4.30 有 on_agent_begin / done → 正常；4.30 没这两个钩子 → 警告；没探到 → 查不了")
# 模型（四种用途）
for feat, ref in (("judge", "rhythm.judge_provider_id"), ("tail", "gather.tail_provider_id"),
                  ("line", "rhythm.line_provider_id"), ("rescue", "guard.rescue_provider")):
    def M(**kw):
        ms = copy.deepcopy(base_F()["models"])
        ms[feat].update(kw)
        return by_id(base_F(models=ms))[f"model.{feat}"]
    gone = M(pid="gone-model", exists=False)
    check(gone["status"] == "warn" and "找不到" in gone["title"] and gone["ref"] == f"plugin:{ref}"
          and M()["status"] == "ok" and M(exists=None)["status"] == "ok"
          and M(pid="", today={"chat": 3})["status"] == "warn" and M(pid="", today={})["status"] == "ok"
          and M(today={"think": 2})["status"] == "warn" and "思考" in M(today={"think": 2})["title"]
          and M(used=False, off_why="关着")["status"] == "ok",
          f"{feat}：选的模型找不到 → 警告（指到「{clean(SCHEMA[ref.split('.')[0]]['items'][ref.split('.')[1]]['description'])}」）；"
          "还在 / 查不了 → 正常；留空、今天真用了对话模型 → 警告，没用过 → 正常；回答带思考 → 警告；没在用 → 正常")
md = copy.deepcopy(base_F()["models"])
md["judge"].update(pid="", fallback="decision_chat", today={"decision": 4})
check(st(base_F(models=md), "model.judge") == "ok" and "决策模型" in by_id(base_F(models=md))["model.judge"]["title"],
      "判断留空、今天问的是 AstrBot 的决策模型 → 正常")
mt = copy.deepcopy(base_F()["models"])
mt["tail"].update(pid="", fallback="fixed", today={"chat": 5})
check(st(base_F(models=mt), "model.tail") == "ok", "尾巴含糊留空 = 固定多等（不调模型）→ 正常")
# 今天额外调模型
SP = {f: {"used": 1, "max": 100, "trip_hm": ""} for f in FEATS}
sp1 = dict(SP, judge={"used": 300, "max": 300, "trip_hm": ""})
sp2 = dict(SP, line={"used": 2, "max": 60, "trip_hm": "13:40"})
check(st(base_F(spend=sp1), "spend.today") == "warn" and by_id(base_F(spend=sp1))["spend.today"]["ref"] == "plugin:rhythm.judge_daily_max"
      and st(base_F(spend=sp2), "spend.today") == "warn" and "13:40" in by_id(base_F(spend=sp2))["spend.today"]["title"]
      and st(base_F(), "spend.today") == "ok" and "接话判断 1/100" in by_id(base_F())["spend.today"]["title"],
      "今天额外调模型：到上限 → 警告（指到上限那一项）；连着失败停着 → 警告（停到几点）；没超 → 正常（每种 次数 / 上限）")
check("1.2万/2万" in by_id(base_F(spend=dict(SP, tail={"used": 12000, "max": 20000, "trip_hm": ""})))["spend.today"]["title"],
      "一万以上写成「1.2万」（群里的回话会把 5 位以上的数字换成 #）")
# 省 token 的建议（B11 的 advice）照搬进来、去哪改按 schema 现算
ADV = [{"id": "budget.unpriced", "group": "省 token", "status": "warn", "scope": "global", "title": "有模型没定价", "now": "x",
        "why": "y", "fix": "z", "where": "本插件配置 → 省 token →「按模型的价格」（先打开「显示高级项」）", "ref": "plugin:budget.model_prices"}]
ad = by_id(base_F(budget_advice=ADV)).get("budget.unpriced")
check(ad and ad["status"] == "warn" and ad["group"] == SC.G_MODEL
      and "「按模型的价格（一行一个：模型名关键字 = 输入,命中,输出）」" in ad["where"] and "budget.unpriced" not in by_id(base_F()),
      "省 token 给的建议（没定价 / 峰谷价 / 命中率）照搬进体检（「去哪改」按配置里的中文名重写，一字不差）", ad)
PK = [dict(ADV[0], id="budget.peak_unused", title="峰谷价开着，但最近没有走 DeepSeek 官方接口的调用", ref="plugin:budget.peak_enable")]
pk = by_id(base_F(budget_advice=PK)).get("budget.peak_unused")
check(pk and pk["status"] == "ok" and "「DeepSeek 峰谷价：高峰时段价格翻倍」" in pk["where"],
      "峰谷价开着却没走 DeepSeek 官方接口：不多花钱、也不会算错（它自己写着不碍事）→ 只提示，不算警告", pk)
# AstrBot 设置
FS = [{"id": "active_reply", "level": "冲突", "title": "AstrBot 自带的「主动回复」开着", "now": "开", "why": "抢", "fix": "关掉", "profile": ""},
      {"id": "at_all", "level": "建议", "title": "@全体成员 也算在叫它", "now": "关", "why": "w", "fix": "打开", "profile": ""},
      {"id": "streaming", "level": "建议", "title": "「流式输出」开着", "now": "开（已自动处理）", "why": "w", "fix": "不用改", "profile": "",
       "handled": True},
      {"id": "quote_noop", "level": "建议", "title": "活人感的引用现在不起作用", "now": "n", "why": "w", "fix": "f", "profile": ""}]
A = by_id(base_F(astr={"profiles": ["默认"], "findings": FS, "rules": len(SC.RULES)}))
check(A["astrbot.active_reply"]["status"] == "error" and A["astrbot.at_all"]["status"] == "warn" and A["astrbot.streaming"]["status"] == "ok"
      and A["astrbot.active_reply"]["ref"] == "astrbot:active_reply"
      and A["astrbot.active_reply"]["where"] == "AstrBot 配置 → 扩展功能 → 群聊上下文感知 →「主动回复」（provider_ltm_settings.active_reply.enable）"
      and A["astrbot.active_reply"]["where_ui"] == SC.RULES["active_reply"]["where"]
      and A["astrbot.quote_noop"]["ref"] == "plugin:send.quote_mode" and "「群里引用哪条」" in A["astrbot.quote_noop"]["where"]
      and "astrbot.settings" not in A,
      "AstrBot 设置：冲突 → 错误、建议 → 警告、流式已经自动处理 → 正常；「去哪改」写 WebUI 位置 + 键名（聊天里不带键名）；"
      "改活人感自己配置的那两条指到「群里引用哪条」", A.get("astrbot.active_reply"))
FS2 = [dict(FS[0], profile="测试专用")]
A2 = by_id(base_F(astr={"profiles": ["默认", "测试专用"], "findings": FS2, "rules": 9}))
check("astrbot.active_reply.2" in A2 and "配置文件「测试专用」" in A2["astrbot.active_reply.2"]["title"]
      and A2["astrbot.active_reply.2"]["profile"] == "测试专用",
      "几份配置文件：写明是哪一份（id 带第几份，不重复）", list(A2))
A3 = by_id(base_F(astr={"profiles": ["默认"], "findings": [], "rules": 26}))
check(A3["astrbot.settings"]["status"] == "ok" and "查了 26 项" in A3["astrbot.settings"]["title"]
      and st(base_F(astr={"error": "坏了"}), "astrbot.settings") == "skip" and st(base_F(astr=None), "astrbot.settings") == "skip",
      "AstrBot 设置没打架 → 一条正常（查了几项）；读不出来 / 没查 → 查不了")
TV = [{"id": "vk", "keys": SC.astr_keys("compress_llm")}]
check(SC.astr_keys("compress_llm") == "4.29：agent_runner.config.compression.provider_id；4.30：agent.config.compression.provider_id"
      and SC.astr_keys("third_party") == "4.29：agent_runner.runner_type；4.30：agent.runtime"
      and SC.astr_where("icl_many").endswith("（provider_ltm_settings.group_message_max_cnt）"),
      "两版键名不一样的，「去哪改」两个都写（三.2 / 三.5）", TV)
# 档位盖住了你改过的项（二.3）
CH = [{"ref": "rhythm.yes_score", "name": "接话：多少分直接接", "mine": 5.5, "value": 4.0}]
pz = by_id(base_F(preset={"key": "default", "name": "默认", "changed": CH}))["alive.preset"]
check(pz["status"] == "warn" and "你改过「接话：多少分直接接」，但现在档位是「默认」，这项不生效" in pz["now"]
      and "把「档位」改成「自定义」" in pz["fix"] and pz["ref"] == "plugin:alive.preset"
      and st(base_F(preset={"key": "custom", "name": "自定义", "changed": CH}), "alive.preset") == "ok"
      and st(base_F(), "alive.preset") == "ok",
      "档位不是「自定义」、档位管的项里有改过的 → 警告（照二.3 的原话：要生效把「档位」改成「自定义」）；自定义 / 没改过 → 正常", pz)
# 免打扰写错
qb = by_id(base_F(quiet={"spans": [], "bad": ["25:00-26:00"], "tz": "北京时间"}))["alive.quiet"]
check(qb["status"] == "warn" and "「25:00-26:00」" in qb["now"] and qb["ref"] == "plugin:alive.quiet_hours"
      and st(base_F(quiet={"spans": ["01:00-07:00"], "bad": [], "tz": "北京时间"}), "alive.quiet") == "ok",
      "免打扰时段写错的那段 → 警告（写出是哪段、指到「免打扰时段」）；写对了 → 正常", qb)
# 名单外的群
GO = {"listed": 2, "inside": 0, "outside": [{"g": "群#wxyz", "n": 40}]}
g1, g2 = by_id(base_F(groups=GO))["alive.groups"], by_id(base_F(groups=GO, cross=False))["alive.groups"]
g3 = by_id(base_F(groups=dict(GO, inside=1)))["alive.groups"]
check(g1["status"] == "warn" and "群#wxyz" in g1["now"] and "群#wxyz" not in g2["now"] and "1 个群" in g2["now"]
      and g3["status"] == "ok" and "名单外还有 1 个群" in g3["title"]
      and st(base_F(groups={"listed": 2, "inside": 1, "outside": []}), "alive.groups") == "ok"
      and st(base_F(groups={"listed": 0, "off": True}), "alive.groups") == "ok",
      "「只在这些群里用」：名单里的都没消息、名单外的倒有 → 警告（多半填错了）；名单里也有消息 → 只提示；群里不列别的群的编号", (g1, g2))
# 发消息每样在不在管
SD = [{"key": "self_split", "name": "自己分段", "on": True, "live": True, "why": "", "ref": "plugin:send.self_split"},
      {"key": "typing_brake", "name": "打字刹车", "on": True, "live": False, "why": "整段就是一条", "fix": "打开「自己分段」",
       "ref": "plugin:send.typing_brake"},
      {"key": "quote_mode", "name": "群里引用", "on": False, "live": False, "why": "", "ref": "plugin:send.quote_mode"}]
sd = by_id(base_F(send=SD))["alive.send"]
check(sd["status"] == "warn" and "自己分段 · 在管" in sd["now"] and "打字刹车 · 没在管：整段就是一条" in sd["now"] and "群里引用" not in sd["now"]
      and sd["ref"] == "plugin:send.typing_brake" and st(base_F(send=SD[:1]), "alive.send") == "ok" and st(base_F(send=None), "alive.send") == "skip",
      "发消息：开着的每样写「在管 / 没在管：原因」，有没在管的 → 警告（指到第一样）；都在管 → 正常；读不到 → 查不了", sd)
# QQ 通知：只给一行信息，再久没收到也不打 ⚠（复核）
n1 = by_id(base_F(notices={"qq": True, "uptime": 600, "recall": 0, "typing": 0}))["alive.notices"]
n2 = by_id(base_F(notices={"qq": True, "uptime": 30 * 86400, "recall": 0, "typing": 0}))["alive.notices"]
check(n1["status"] == "ok" and "可能只是还没人撤回" in n1["title"] and n2["status"] == "ok" and "还没收到过" in n2["title"]
      and "最近一次 2 分钟前" in by_id(base_F())["alive.notices"]["title"] and "alive.notices" not in by_id(base_F(notices={"qq": False})),
      "QQ 通知：最近一次多久前 / 还没收到过（开机不满一天说可能只是没人撤回）；开机一个月没收到也不算问题；没有 QQ 不出这一项", (n1, n2))
# 这个群自己的几项（scope = group:群#…）
HERE = {"g": "群#qrst", "blocked": "", "rhythm_listed": True, "rhythm_in": False, "gather_skip": True}
H = by_id(base_F(here=HERE, cross=False))
check(H["here.rhythm"]["status"] == "warn" and H["here.rhythm"]["scope"] == "group:群#qrst" and H["here.gather"]["status"] == "warn"
      and "here.session" not in H and by_id(base_F(here=dict(HERE, blocked="这个会话关了 AI")))["here.session"]["status"] == "warn"
      and st(base_F(here=dict(HERE, rhythm_in=True, gather_skip=False)), "here.ok") == "ok" and "here.ok" not in by_id(base_F()),
      "这个群：不在「只在这些群里用」里 / 在「这些群不攒」里 / 单独关了 AI → 警告（scope 是这个群）；都没有 → 一条正常；不是群里发的没有这几项")
# 一项出错 → skip，别的照常
boom = SC.CHECKS[:3] + (("core.boom", SC.G_COMMON, lambda F: 1 / 0),) + SC.CHECKS[3:]
rb = run(base_F(), boom)
bi = {x["id"]: x for x in rb["items"]}
check(bi["core.boom"]["status"] == "skip" and "这一项查不了：ZeroDivisionError" in bi["core.boom"]["title"]
      and len(rb["items"]) == len(r0["items"]) + 1 and rb["summary"]["ok"] == r0["summary"]["ok"],
      "一项出错：这一项变成 skip「这一项查不了：原因」，别的项照常", bi.get("core.boom"))
check(run(base_F(models=None, spend="坏的", astr=[1, 2], preset=7, here="x"))["summary"]["error"] == 0,
      "事实缺了 / 类型不对：那几项变查不了，不崩")
mix = run(base_F(enabled=False, store={"readonly": True}, platforms=None))
order = [x["status"] for x in mix["items"]]
check(order == sorted(order, key=SC.STATUSES.index) and order[0] == "error",
      "排序：错误 → 警告 → 查不了 → 正常（面板体检页的顺序）", order[:6])

# ═══════════════ 3 plugin: 引用 ═══════════════
print("\n[3 每个 plugin: 引用在 _conf_schema.json 里真有、中文名一字不差]")
src = (d / "core" / "selfcheck.py").read_text(encoding="utf-8") + (d / "core" / "budget.py").read_text(encoding="utf-8")
src_refs = set(re.findall(r"plugin:([a-z]+\.[a-z_]+)", src)) | {r for _, r, _, _ in SC.FEATS.values()} | {r for _, _, r, _ in SC.FEATS.values()}
item_refs = {x["ref"].split(":", 1)[1] for x in ALL_ITEMS if str(x.get("ref")).startswith("plugin:")}
refs = sorted(src_refs | item_refs)
gone = [r for r in refs if r.partition(".")[2] not in (SCHEMA.get(r.partition(".")[0]) or {}).get("items", {})]
check(len(refs) >= 15 and not gone, f"体检里提到的 {len(refs)} 个活人感配置项都真的存在", gone)
badw = []
for x in ALL_ITEMS:
    ref = str(x.get("ref") or "")
    if not ref.startswith("plugin:"):
        continue
    g, _, k = ref[7:].partition(".")
    it = SCHEMA[g]["items"][k]
    name = clean(it["description"])
    adv = bool(SCHEMA[g].get("condition") or it.get("condition"))
    if f"「{name}」" not in x["where"] or (SC.ADV_TAIL in x["where"]) != adv or not x["where"].startswith("本插件配置 → "):
        badw.append((x["id"], x["where"]))
check(not badw and any(SC.ADV_TAIL in x["where"] for x in ALL_ITEMS) and any(
    str(x.get("ref")) == "plugin:alive.quiet_hours" and SC.ADV_TAIL not in x["where"] for x in ALL_ITEMS),
      "「去哪改」= 本插件配置 → 分组 →「中文名（一字不差）」，高级项（分组或这一项挂着 condition）才带「（先打开「显示高级项」）」", badw[:4])
check(all(SC.plugin_where("plugin:" + r, SCHEMA) for r in refs) and SC.plugin_where("plugin:nope.x", SCHEMA) == "",
      "plugin_where：每个引用都算得出来；不存在的 → 空")
astr_refs = sorted({x["ref"] for x in ALL_ITEMS if str(x.get("ref")).startswith("astrbot:")} | set(r for r in DR.refs() if r.startswith("astrbot:")))
check(all(r.split(":", 1)[1] in SC.RULES for r in astr_refs), "astrbot: 引用都是 SC.RULES 里的 id（体检、哪里不对都一样）", astr_refs)

# ═══════════════ 4 聊天 / 日志 ═══════════════
print("\n[4 聊天里怎么显示（三.3）、日志只写问题行]")
WARN8 = [{"id": "at_all", "level": "建议", "title": f"建议{i}", "now": "n", "why": "w", "fix": "f", "profile": ""} for i in range(8)]
big = run(base_F(astr={"profiles": ["默认"], "findings": [FS[0]] + WARN8, "rules": 9}, enabled=False))
tg, tp = SC.chat_text(big, group=True), SC.chat_text(big)
check(tg.startswith("鱼力max · 活人感 v0.5.3 体检（AstrBot 4.29.4）：1 项错误、9 项警告") and tg.count("【") == 6
      and tg.index("【错误】1.") < tg.index("【警告】2.") and "还有 4 条，去面板看" in tg
      and "  影响：" in tg and "  改：" in tg and tg.rstrip().endswith("只读，没改任何设置。全部明细：面板「体检」页。"),
      "群里：头一行汇总、最多列 6 条（错误在前）、多的写「还有 N 条，去面板看」、每条写影响和改、最后一句只读", tg[:400])
check(tp.count("【") == 10 and "还有" not in tp, "私聊（AstrBot 管理员）：全列出来", tp.count("【"))
check(re.search(r"正常：[^\n]+（共 \d+ 项）", tg) and "🔨" not in tg and "✓" not in tg, "正常的合成一行（共 N 项）；不靠 emoji")
ar_ln = [x for x in tg.splitlines() if x.startswith("  改：AstrBot 配置")]
check(ar_ln and "provider_ltm_settings" not in ar_ln[0], "聊天里的「去哪改」不带键名（面板那份带）", ar_ln[:1])
t430 = SC.chat_text(run(base_F(caps_rows=R430, stats={"hist_fix_fail": 1})))
check("  怎么办：不用改：只是这个 AstrBot 版本的限制" in t430 and "改：不用改" not in t430,
      "改不了的（这个 AstrBot 版本的限制）写「怎么办：不用改…」，不写「改：不用改」", [x for x in t430.splitlines() if "不用改" in x][:2])
ll = SC.log_lines(big)
check(ll[0].startswith("体检：1 项错误、9 项警告") and "见上面的 [自检]" in ll[0] and len(ll) == 2 and ll[1].startswith("警告：总开关关着")
      and all("\n" not in x for x in ll),
      "日志：一行汇总 + 每个问题一行；AstrBot 设置那几条留给 [自检]（汇总里说一句），正常的不写", ll)
check(SC.log_lines(r0) == ["体检：" + SC.summary_text(r0)] and SC.summary_text(r0).startswith("没有问题"),
      "都正常：日志只有一行汇总「没有问题」")
check(SC.status_line(big) == "体检：1 项错误、9 项警告（发 /活人感 体检 看）" and SC.status_line(r0) == "体检：没有问题"
      and SC.status_line(None).startswith("体检：还没查"),
      "/活人感 第一行那一截：「体检：x 项错误、y 项警告（发 /活人感 体检 看）」")
vh = SC.view(run(base_F(here=HERE, cross=False)), "群#qrst")
vx = SC.view(run(base_F(here=HERE, cross=False)), "群#zzzz")
check(any(x["id"] == "here.rhythm" for x in vh["items"]) and not any(x["id"].startswith("here.") for x in vx["items"])
      and vh["summary"]["warn"] == sum(1 for x in vh["items"] if x["status"] == "warn"),
      "群里看：只留全局的和这个群的（别的群的 scope 不出），汇总按留下的重算")
vp = SC.view(run(base_F(astr={"profiles": ["默认", "测试专用"], "findings": FS2, "rules": 9})), "", profile="默认")
check(not any(x["id"].startswith("astrbot.active_reply") for x in vp["items"]),
      "几份配置文件时按这个群用的那份筛（别的配置文件的不出）")

# ═══════════════ 5～7 真 FatfishAlive + 假 AstrBot ═══════════════
Comp = importlib.import_module("astrbot.api.message_components")


class Prov:
    def __init__(self, pid):
        self.id = pid

    async def text_chat(self, **kw):  # fk.provider_exists 看它在不在
        return None


class Bot:
    def __init__(self, n):
        self._wsr_api_clients = {f"2000{i}": object() for i in range(n)}


class Plat:
    def __init__(self, name, n=1):
        self._name, self._bot = name, Bot(n)
        self.status = SimpleNamespace(value="running")

    def meta(self):
        return SimpleNamespace(name=self._name, id=PID)

    def get_client(self):
        return self._bot


class Tool:
    def __init__(self, name, active=True):
        self.name, self.active = name, active


class FakeCtx:
    """够用的假 AstrBot Context：get_config 按 umo 给（"*" = 别的都给这个）、平台列表、函数工具、模型"""

    def __init__(self, conf=None, qq=1, tools=()):
        self.apis = {}
        self.conf = conf or {"*": {}}
        self.platform_manager = SimpleNamespace(platform_insts=[Plat("aiocqhttp", qq), Plat("webchat", 0)])
        self.tools = SimpleNamespace(func_list=list(tools))
        self.sent = []

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis[route.rsplit("/", 1)[-1]] = fn

    def get_all_stars(self):
        return []

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return self.conf.get(umo, self.conf.get("*", {})) if umo else self.conf.get("*", {})

    async def get_current_chat_provider_id(self, umo=None):
        return "chat-main"

    def get_provider_by_id(self, pid):
        return Prov(pid) if pid in ("chat-main", "cheap") else None

    def get_llm_tool_manager(self):
        return self.tools

    async def send_message(self, umo, chain):
        self.sent.append((umo, chain))
        return True


class Ev:
    """够用的假消息事件。role：QQ 给的群身份（OneBot 原始消息里的 sender.role）；card：群名片；admin：AstrBot 管理员。
    走过 AstrBot 的唤醒阶段（extra 里有 activated_handlers）：fk.is_astrbot_admin 只信 is_admin()"""

    _mid = 0

    def __init__(self, gid, uid, name, text="", *, role="", card="", admin=False, at=True):
        Ev._mid += 1
        self._g, self._u, self._n, self._admin = gid, uid, name, admin
        self.message_str = text
        self.is_at_or_wake_command = at
        self.call_llm = False
        self._extras = {"activated_handlers": []}
        self._comps = [Comp.Plain(text=text)]
        sender = {"user_id": int(uid), "nickname": name, "card": card}
        if role:
            sender["role"] = role
        self.message_obj = SimpleNamespace(message_id=f"m{Ev._mid}", message_str=text, message=self._comps, self_id=BOT,
                                           raw_message={"post_type": "message", "sender": sender})
        self.unified_msg_origin = f"{PID}:GroupMessage:{gid}" if gid else f"{PID}:FriendMessage:{uid}"
        self.created_at = time.time()
        self.platform_meta = SimpleNamespace(support_streaming_message=False)
        self._stopped = False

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
        return self._admin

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

    def plain_result(self, t):
        return t


class NoticeEv(Ev):
    def __init__(self, gid, uid, raw):
        super().__init__(gid, uid, "", "", at=False)
        self.message_obj.raw_message = dict({"post_type": "notice", "user_id": int(uid), "self_id": int(BOT)}, **raw)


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
    c = {"alive": {"preset": "custom", "enabled": True, "quiet_hours": []}, "gather": {},
         "rhythm": {"bot_names": ["小鱼"], "ask_model": True, "skip_ai": False, "inner_mode": "shadow"},
         "budget": {}, "guard": {}, "send": {}, "compat": {}}
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    return c


def make(ctx=None, **groups):
    os.environ["ASTRBOT_ROOT"] = tempfile.mkdtemp(prefix="alive_ck_")
    fk._HOOK_CACHE.clear()
    p = main.FatfishAlive(ctx or FakeCtx(), config(**groups))
    p.sp = False  # 单测里不读 AstrBot 真的 SharedPreferences
    return p


async def cmd(p, ev, sub=""):
    return [r async for r in p.cmd_alive(ev, sub)]


def lines_since(n0, *keys):
    return [ln for ln in CAP.lines[n0:] if all(k in ln for k in keys)]


def strings_of(o):
    """一份 JSON 里所有的字（键和值）"""
    if isinstance(o, dict):
        return [s for k, v in o.items() for s in [str(k)] + strings_of(v)]
    if isinstance(o, (list, tuple)):
        return [s for v in o for s in strings_of(v)]
    return [o] if isinstance(o, str) else []


async def flow():
    # ═══════════════ 5 权限 / 限频 / 打码 ═══════════════
    print("\n[5 /活人感 体检：权限、30 秒只回一次、群里最多 6 条、没有号码、不列别的群]")
    ctx = FakeCtx({"*": {"platform_settings": {"reply_with_quote": False}}})
    p = make(ctx, rhythm={"groups": [G1, G2]})
    await p.initialize()
    for g in (G1, G2, G3):  # 三个群都有人说过话（G3 不在「只在这些群里用」里）
        p.note_msg(Ev(g, U1, "阿木", "在吗", at=False))
    adm_p = Ev("", ADMIN, "管理员", "/活人感 体检", admin=True)
    said = await cmd(p, adm_p, "体检")
    check(said and said[0].startswith("鱼力max · 活人感 v") and "体检（AstrBot" in said[0] and "只读，没改任何设置" in said[0]
          and not RUN5.search(said[0]),
          "AstrBot 管理员私聊发「/活人感 体检」：回整份体检（三.3 的样子），没有 5 位以上的数字", said[:1])
    owner = Ev(G1, U2, "小橙", "/活人感 体检", role="owner")
    s_owner = await cmd(p, owner, "体检")
    check(s_owner and "体检（AstrBot" in s_owner[0] and not RUN5.search(s_owner[0]), "群主在本群：能看", s_owner[:1])
    ev_rate = Ev(G1, U3, "阿珍", "/活人感 体检", role="admin")
    check(await cmd(p, ev_rate, "体检") == [] and ev_rate.is_stopped() and not owner.is_stopped(),
          "同一个群 30 秒内只回一次（群管理员紧跟着再发：不回，而且停掉这条，免得 AstrBot 拿它叫默认模型 —— 复查 M1）")
    check(await cmd(p, Ev(G2, U3, "阿珍", "/活人感 体检", role="admin"), "体检") != [], "别的群不受影响：群管理员在他自己的群能看")
    for k in list(p._ck_rate):
        p._ck_rate[k] -= 31
    fake = Ev(G1, U3, "阿珍", "/活人感 体检", role="member", card="群主")
    s_fake = await cmd(p, fake, "体检")
    check(s_fake == [main.CK_DENY], "群名片改成「群主」的普通群友：不行（只认 QQ 给的 role），回一句", s_fake)
    ev_deny2 = Ev(G1, U3, "阿珍", "/活人感 体检", role="member", card="管理员")
    check(await cmd(p, ev_deny2, "体检") == [] and ev_deny2.is_stopped(),
          "没权限的那句：同一个群 30 秒也只回一次（不回的这次也停掉这条 —— 复查 M1）")
    check(await cmd(p, Ev("", U2, "小橙", "/活人感 体检", role="owner"), "体检") == [main.CK_DENY],
          "群主在私聊里：没有群身份，不行（私聊只认 AstrBot 管理员）")
    noraw = Ev(G2, U3, "阿珍", "/活人感 体检")
    noraw.message_obj.raw_message = {"sender": {"role": "owner"}}  # 没有 post_type：不是 OneBot 给的（别的插件拼的），不算
    for k in list(p._ck_rate):
        p._ck_rate[k] -= 31
    check(await cmd(p, noraw, "体检") == [main.CK_DENY], "原始消息不是 OneBot 给的（没有 post_type）：里面写的 owner 不算")
    for k in list(p._ck_rate):
        p._ck_rate[k] -= 31
    adm_g = Ev(G1, ADMIN, "管理员", "/活人感 体检", admin=True)
    s_ag = await cmd(p, adm_g, "体检")
    p._ck_cache.clear()
    s_ap = await cmd(p, Ev("", ADMIN, "管理员", "/活人感 体检", admin=True), "体检")
    check(s_ag and s_ap and "群#" not in s_ag[0].split("正常：")[0].replace(p.mask.gid(G1), "")
          and (p.mask.gk(f"{PID}:{G3}") in s_ap[0] or "名单外" not in s_ap[0]),
          "AstrBot 管理员在群里：也只给全局 + 本群（别的群的编号一个都不列）；私聊才列名单外是哪几个群", (s_ag[:1], s_ap[:1]))
    p._ck_cache.clear()
    gview = SC.view(p.checkup_cached(owner), p.mask.gid(G1))
    check(all(x["scope"] in ("global", f"group:{p.mask.gid(G1)}") for x in gview["items"])
          and any(x["scope"] == f"group:{p.mask.gid(G1)}" for x in gview["items"]),
          "群里那一份：每一条的 scope 是 global 或者这个群", sorted({x["scope"] for x in gview["items"]}))
    # 群里最多 6 条
    ctx2 = FakeCtx({"*": {"provider_settings": {"streaming_response": True, "show_tool_use_status": True},
                          "platform_settings": {"unique_session": True, "reply_with_mention": True, "ignore_at_all": False},
                          "wake_prefix": ["/", ""], "provider_ltm_settings": {"active_reply": {"enable": True}}}})
    p2 = make(ctx2, guard={"no_stream": False}, alive={"quiet_hours": ["25:00-26:00"]}, rhythm={"judge_provider_id": "gone"})
    many = await cmd(p2, Ev(G1, U2, "小橙", "/活人感 体检", role="owner"), "体检")
    n_items = many[0].count("【") if many else 0
    check(many and n_items == 6 and "还有" in many[0] and "去面板看" in many[0] and many[0].index("【错误】") < many[0].index("【警告】")
          and not RUN5.search(many[0]),
          "群里最多列 6 条（错误在前），多的写「还有 N 条，去面板看」", many[0][:300] if many else many)
    # /活人感 自检：管理员照旧老的那段；群主当成体检
    for k in list(p2._ck_rate):
        p2._ck_rate[k] -= 31
    old = await cmd(p2, Ev("", ADMIN, "管理员", "/活人感 自检", admin=True), "自检")
    check(old and old[0].startswith("鱼力max · 活人感 自检") and "【冲突】" in old[0] and "为什么：" in old[0]
          and "发「/活人感 体检」" in old[0] and not RUN5.search(old[0]),
          "/活人感 自检（AstrBot 管理员）：照旧老的那段（只读、每份配置文件都查）+ 一句指路去体检", old[:1])
    for k in list(p2._ck_rate):
        p2._ck_rate[k] -= 31
    old2 = await cmd(p2, Ev(G2, U2, "小橙", "/活人感 自检", role="admin"), "自检")
    check(old2 and "体检（AstrBot" in old2[0], "/活人感 自检（群管理员）：当成体检（只看全局 + 本群）", old2[:1])
    # 看状态：只给 AstrBot 管理员；第一行带体检汇总
    st_adm = await cmd(p2, Ev(G1, ADMIN, "管理员", "/活人感", admin=True), "")
    first = st_adm[0].split("\n", 1)[0] if st_adm else ""
    check("档位：" in first and re.search(r"体检：\d+ 项错误、\d+ 项警告（发 /活人感 体检 看）", first) and not RUN5.search(st_adm[0]),
          "/活人感 第一行：档位 + 「体检：x 项错误、y 项警告（发 /活人感 体检 看）」", first)
    st_mem = await cmd(p2, Ev(G1, U3, "阿珍", "/活人感", role="owner"), "")
    check(st_mem == [main.STATUS_DENY] and "权限" in st_mem[0] and "/活人感 体检" in st_mem[0],
          "/活人感（看状态）：群主也不行（照旧只给 AstrBot 管理员），回一句「没有权限」、指到体检", st_mem)
    ev_st2 = Ev(G1, U3, "阿珍", "/活人感", role="owner")
    check(await cmd(p2, ev_st2, "") == [] and ev_st2.is_stopped(), "看状态的那句没权限：同一个群 30 秒也只回一次（不回也停掉 —— 复查 M1）")
    ctx3 = FakeCtx({"*": {"platform_settings": {"no_permission_reply": False}}})
    p3 = make(ctx3)
    ev_np = Ev(G1, U3, "阿珍", "/活人感 体检", role="member")
    check(await cmd(p3, ev_np, "体检") == [] and ev_np.is_stopped(),
          "AstrBot 关了「没权限时回一句」：不回（也停掉这条，不让 AstrBot 叫默认模型 —— 复查 M1）")
    check(main.CHECKUP_WORDS[0] == "体检" and 'in ("自检", "检查", "selfcheck", "check")' in (d / "main.py").read_text(encoding="utf-8"),
          "「体检」另加判断，「自检 / 检查 / selfcheck / check」那串元组留着")
    for x in (p, p2, p3):
        await x.terminate()

    # ═══════════════ 6 事实从哪来 ═══════════════
    print("\n[6 事实从哪来：模型、名单外的群、会话开关、QQ、通知、工具、档位、4.30 能力、发消息]")
    tools = [Tool("web_search"), Tool("memo", active=False)]
    ctx = FakeCtx({"*": {"provider_settings": {"buffer_intermediate_messages": False}, "admins_id": ["astrbot"]},
                   f"{PID}:GroupMessage:{G2}": {"disabled_plugins": [main.PLUGIN_NAME]}}, tools=tools)
    p = make(ctx, rhythm={"judge_provider_id": "gone-model", "line_provider_id": "cheap", "groups": [G1]},
             guard={"notify_admin": True}, send={"typing_brake": True, "self_split": False})
    res = p.run_checkup()
    I = {x["id"]: x for x in res["items"]}
    ALL_ITEMS.extend(res["items"])
    check(I["model.judge"]["status"] == "warn" and "gone-model" in I["model.judge"]["now"] and I["model.line"]["status"] == "ok"
          and "cheap" in I["model.line"]["title"],
          "选的模型找不到（fk.provider_exists）→ 警告；选的还在 → 正常（写用的哪个）", (I["model.judge"], I["model.line"]))
    check(p._llm_tool_count() == 1 and I.get("astrbot.buffer_off", {}).get("status") == "warn" and "1 个" in I["astrbot.buffer_off"]["now"],
          "工具个数只算开着的（插件 / MCP）：有 1 个 → 「合并 Agent 中间消息」那条报了", I.get("astrbot.buffer_off"))
    check(I.get("astrbot.admin_qq", {}).get("status") == "warn", "报错私信开着、管理员 ID 只有 astrbot → 警告")
    check(I["alive.send"]["status"] == "warn" and "打字刹车 · 没在管：整段就是一条" in I["alive.send"]["now"]
          and I["alive.send"]["ref"] == "plugin:send.typing_brake",
          "发消息：打字刹车开着、自己分段和 AstrBot 分段都没开 → 没在管（写原因）", I["alive.send"])
    stx = p.status_text()
    check("开着没在管：打字刹车（原因发 /活人感 体检 看）" in stx and not RUN5.search(stx), "/活人感 发消息那一行也带上「开着没在管：…」",
          [x for x in stx.splitlines() if x.startswith("发消息")])
    eff = {r["key"]: r for r in p.send.effective({"platform_settings": {"segmented_reply": {"enable": True}, "reply_with_quote": False}})}
    check(eff["typing_brake"]["live"] and not eff["self_split"]["on"]
          and p.snapshot()["send"]["effective"] and {r["key"] for r in p.snapshot()["send"]["effective"]} >= {"self_split", "quote_mode"},
          "AstrBot 的分段开着：刹车有段可刹 → 在管；面板 send.effective 是同一份", eff["typing_brake"])
    p.config["send"]["self_split"] = True
    eff = {r["key"]: r for r in p.send.effective({"platform_settings": {"segmented_reply": {"enable": True}}})}
    check(eff["self_split"]["on"] and not eff["self_split"]["live"] and "分段回复" in eff["self_split"]["why"],
          "自己分段开着而 AstrBot 的分段也开着 → 没在管（让着它）", eff["self_split"])
    eff = {r["key"]: r for r in p.send.effective({"provider_settings": {"streaming_response": True}})}
    check(eff["self_split"]["live"], "流式开着、活人感管的几轮会自动关流式 → 照样在管")
    p.config["guard"]["no_stream"] = False
    eff = {r["key"]: r for r in p.send.effective({"provider_settings": {"streaming_response": True}})}
    check(not eff["self_split"]["live"] and "流式" in eff["self_split"]["why"], "流式开着、又关了自动处理 → 都没在管（发消息管不到）")
    p.config["guard"]["no_stream"] = True
    # 名单外的群、会话开关
    for g, n in ((G2, 3), (G3, 1)):
        for _ in range(n):
            p.note_msg(Ev(g, U1, "阿木", "随便聊", at=False))
    await p._refresh_sessions(force=True)
    res = p.run_checkup()
    I = {x["id"]: x for x in res["items"]}
    check(I["alive.groups"]["status"] == "warn" and p.mask.gk(f"{PID}:{G2}") in I["alive.groups"]["now"]
          and not RUN5.search(json.dumps(I["alive.groups"], ensure_ascii=False)),
          "「只在这些群里用」只填了 G1、G1 没消息、名单外的 G2 / G3 有 → 警告（群号打码）", I["alive.groups"])
    p.note_msg(Ev(G1, U1, "阿木", "在吗", at=False))
    I = {x["id"]: x for x in p.run_checkup()["items"]}
    check(I["alive.groups"]["status"] == "ok" and "名单外还有 2 个群" in I["alive.groups"]["title"], "名单里的群也有消息了 → 只提示", I["alive.groups"])
    check(I["core.sessions"]["status"] == "ok" and "1 个会话" in I["core.sessions"]["title"] and p.mask.gid(G2) in I["core.sessions"]["now"],
          "会话开关：G2 的会话里关了本插件（4.30 的会话覆盖 disabled_plugins）→ 提示（群号打码）", I["core.sessions"])
    # 这个群自己的
    gres = p.checkup_cached(Ev(G3, U2, "小橙", "/活人感 体检", role="owner"), max_age=0)
    GI = {x["id"]: x for x in gres["items"]}
    check(GI.get("here.rhythm", {}).get("status") == "warn" and GI["here.rhythm"]["scope"] == f"group:{p.mask.gid(G3)}"
          and gres["here"] == p.mask.gid(G3) and p.mask.gk(f"{PID}:{G2}") not in json.dumps(gres, ensure_ascii=False),
          "群里看（G3 不在名单里）：多一条「这个群不在名单里」；不列别的群", GI.get("here.rhythm"))
    blocked = await p._here_blocked(Ev(G2, U2, "小橙", "x"))
    check(blocked == "这个会话里关了本插件", "这个群单独关了：读得出原因", blocked)
    # QQ 通知
    await p.on_message(NoticeEv(G1, U1, {"notice_type": "group_recall", "message_id": 7, "group_id": int(G1)}))
    I = {x["id"]: x for x in p.run_checkup()["items"]}
    check(p._notice_at.get("recall") and "撤回：最近一次" in I["alive.notices"]["title"] and I["alive.notices"]["status"] == "ok",
          "收到撤回通知：体检那一行写「最近一次 x 前」", I["alive.notices"]["title"])
    # QQ 连没连上 / 开机宽限
    ctx.platform_manager.platform_insts[0] = Plat("aiocqhttp", 0)
    check({x["id"]: x for x in p.run_checkup()["items"]}["core.platform"]["status"] == "ok", "刚开机、NapCat 还没连上：不算问题")
    p._t0 -= 3600
    pl = {x["id"]: x for x in p.run_checkup()["items"]}["core.platform"]
    check(pl["status"] == "warn" and "没连上" in pl["title"], "开机一小时了还没连上 → 警告", pl)
    # 档位盖住了你改过的项（二.3）：用户填的不改、不回写
    p.config["alive"]["preset"] = "default"
    p.config["rhythm"]["yes_score"] = 5.5
    pz = {x["id"]: x for x in p.run_checkup()["items"]}["alive.preset"]
    check(pz["status"] == "warn" and "「接话：多少分直接接」" in pz["now"] and "现在档位是「默认」" in pz["now"]
          and p.config["rhythm"]["yes_score"] == 5.5 and p.config["alive"]["preset"] == "default",
          "档位「默认」、改过「接话：多少分直接接」→ 警告；体检不改配置（填的值、档位都原样）", pz)
    p.config["alive"]["preset"] = "custom"
    check({x["id"]: x for x in p.run_checkup()["items"]}["alive.preset"]["status"] == "ok", "换回「自定义」：不报")
    # 4.30：没有 _ACTIVE_AGENT_RUNNERS
    p.caps = dict(p.caps, active_runners=False, steering="any_sender")
    I = {x["id"]: x for x in p.run_checkup()["items"]}
    check(I["cap.history"]["status"] == "ok" and "改不了" in I["cap.history"]["title"], "4.30 改不了对话记录、今天还没碰上 → 正常（写明改不了）")
    p.bump("hist_fix_fail", 2)
    I = {x["id"]: x for x in p.run_checkup()["items"]}
    check(I["cap.history"]["status"] == "warn" and "2 次" in I["cap.history"]["now"], "今天 2 次没改成 → 警告", I["cap.history"])
    # 压缩：今天真有记录被截断才报
    ctx.conf["*"]["agent_runner"] = {"runner_type": "local", "config": {"compression": {"overflow_strategy": "llm_compress", "provider_id": ""}}}
    check("astrbot.compress_llm" not in {x["id"] for x in p.run_checkup()["items"]}, "压缩用对话模型、今天没压缩过：不报")
    p.budget.b.note_req(False, True)
    check(p._cut_today() == 1 and "astrbot.compress_llm" in {x["id"] for x in p.run_checkup()["items"]},
          "今天有一轮对话记录少了一大截（省 token 记的）→ 报「上下文压缩用的是对话模型」")
    snap = p.snapshot()
    ck = snap["alive"]["checkup"]
    texts = strings_of(snap["alive"])
    check(ck and ck["items"] and ck["summary"] and not [s for s in strings_of(ck) if RUN5.search(s)]
          and not [s for s in texts if any(x in s for x in (G1, G2, G3, U1, ADMIN))],
          "面板 alive.checkup：三.2 的结构，字里没有 5 位以上的数字、没有原号（时间戳是数，不算）",
          [s for s in texts if RUN5.search(s)][:3])
    await p.terminate()

    # ═══════════════ 7 开机 / 平台加载好 / 面板 ═══════════════
    print("\n[7 开机日志只写问题行、平台加载好再查一次、面板接口]")
    n0 = len(CAP.lines)
    ctx = FakeCtx({"*": {"provider_ltm_settings": {"active_reply": {"enable": True}}}}, qq=1)
    ctx.platform_manager.platform_insts = []  # 开机：插件比平台先加载
    p = make(ctx, alive={"quiet_hours": ["25:00-26:00"]})
    await p.initialize()
    ck = lines_since(n0, "[活人感] [体检]")
    sc = lines_since(n0, "[活人感] [自检]")
    check(ck and ck[0].startswith("[活人感] [体检] 体检：") and "见上面的 [自检]" in ck[0]
          and any("免打扰时段有 1 段看不懂" in x for x in ck) and not any("主动回复" in x for x in ck)
          and any("主动回复" in x for x in sc) and not any("QQ" in x and "没连上" in x for x in ck),
          "加载时：[体检] 一行汇总 + 问题行；AstrBot 设置（主动回复）留给 [自检]；平台还没加载的不算问题", ck)
    check(not [x for x in ck[1:] if "正常" in x.split("：", 1)[0]], "正常的不写进日志")
    ctx.platform_manager.platform_insts = [Plat("aiocqhttp", 1)]
    n1 = len(CAP.lines)
    await p.on_platform_ready()
    again = lines_since(n1, "[活人感] [体检]")
    check(p._platform_loaded and not any("免打扰时段有 1 段看不懂" in x for x in again),
          "on_platform_loaded 以后再查一次：同一行这次运行只写一次", again)
    check("doctor" in ctx.apis and "state" in ctx.apis and "action" in ctx.apis, "面板接口：多了 doctor（统一做法四.2）")
    dd = await ctx.apis["doctor"]()
    check(dd["status"] == "ok" and dd["data"]["items"] and dd["data"]["plugin"] == main.PLUGIN_NAME, "GET doctor：三.2 的结构")
    # 看是不是新跑的一份：给旧的那份打个记号（不比时间：WSL 的钟会往回跳）
    p.checkup_last["old"] = 1
    r = p.do_action({"m": "alive", "op": "checkup"})
    check(r["status"] == "ok" and "old" not in p.checkup_last and r["data"]["alive"]["checkup"] is p.checkup_last,
          "面板 op=checkup：重查（只读），回新的状态")
    p.checkup_last["old"] = 1
    r = p.do_action({"m": "alive", "op": "selfcheck"})
    check(r["status"] == "ok" and r["data"]["alive"]["selfcheck"] is not None and "old" not in p.checkup_last,
          "面板 op=selfcheck（老的「重新检查」）照旧，体检一起重查")
    p.checkup_last = dict(p.checkup_last, at=int(time.time()) - main.CK_STALE_SEC - 5, old=1)
    check(p.checkup_stale(), "上次体检超过 10 分钟：该重查了")
    await ctx.apis["state"]()
    check("old" not in p.checkup_last, "打开面板（state）时上次超过 10 分钟 → 重查了")
    p.checkup_last["old"] = 1
    await ctx.apis["state"]()
    check(p.checkup_last.get("old") == 1, "不到 10 分钟：打开面板不重查（用上一次的）")
    check("save_config" not in (d / "main.py").read_text(encoding="utf-8").split("def run_checkup", 1)[-1].split("\n    def ", 1)[0]
          and "save_config" not in (d / "core" / "selfcheck.py").read_text(encoding="utf-8"),
          "体检那条路上没有存配置的代码（只读）")
    await p.terminate()
    # 总开关关着：开机不查
    n2 = len(CAP.lines)
    p = make(FakeCtx(), alive={"enabled": False})
    await p.initialize()
    check(not lines_since(n2, "[活人感] [体检]"), "总开关关着：开机不写体检日志")
    check("体检" in p.status_text().split("\n")[0], "总开关关着：/活人感 第一行照样有体检那一截（会说总开关关着）")
    await p.terminate()


asyncio.run(flow())

# ═══════════════ 收尾 ═══════════════
print("\n[收尾：哪里不对、文件]")
check(10 <= len(DR.FAQ) <= 13, f"「哪里不对」还是 {len(DR.FAQ)} 条（10～13 条，新症状并进已有的行）")
syms = " ".join(e["symptom"] for e in DR.FAQ)
fixes = {r for e in DR.FAQ for r, _ in e["fix"]}
check("群里突然都不回了" in next(e["symptom"] for e in DR.FAQ if e["id"] == "no_reply")
      and "兜底" in next(e["look"] for e in DR.FAQ if e["id"] == "no_reply")
      and {"astrbot:tool_status", "astrbot:buffer_off", "astrbot:third_party", "astrbot:image_caption", "astrbot:compress_llm"} <= fixes
      and "调用工具" in syms and "我去查一下" in syms,
      "新症状并进已有的行：「群里突然都不回了」进「被 @ 了不回」（指面板兜底的类别）、「调用工具」进漏出去那行、「我去查一下」进回两遍那行；"
      "新规则都有人指过去")
six = [(f.relative_to(d).as_posix(), m.group(0)[:2] + "…") for f in (d / "tests" / "test_checkup.py", d / "core" / "selfcheck.py",
                                                                     d / "core" / "doctor.py", d / "main.py", d / "modules" / "send_mod.py")
       for m in re.finditer(r"\d{6,}", f.read_text(encoding="utf-8"))]
check(not six, "改过的文件里没有 6 位以上的连续数字", six[:5])
done()
