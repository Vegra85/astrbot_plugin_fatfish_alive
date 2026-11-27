#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配置分层（B2：alive-C5 新手只看见 3 项 / alive-ux-07 第一次加载的引导）的单元测试：python tests/test_layers.py [插件目录 默认上一层]

  1 键只增不减：v0.5.3 那 120 个键都还在、没挪组、类型没变（改名 / 挪组 / 换类型 = 老用户的值丢了）；最外层还是 7 个分组、顺序不变
  2 新手默认能看到几项：照 WebUI（两版 AstrBotConfig.vue 的 shouldShowItem / getValueBySelector）和契约检查同样的算法数 ——
    只有「档位 / 总开关 / 免打扰时段」3 项；‼️ 只有 alive 分组那 1 处
  3 每项都归了类：新手看得到 / 打开「显示全部分组和高级项」看得到 / 再打开组里的「显示这一组的高级项」才看得到；
    档位管的 12 项都在最后一种里；全打开时一项不少（没有永远藏着的项）
  4 condition 只引同层（或「同组键.子键」）、键存在、比较值类型对得上；show_advanced 都是 bool、默认 false、有说明和提示、在那一组最下面
  5 写法：hint ≤ 120 字（档位那项要列 12 项中文名，例外）、说明和提示里不写版本号、labels 只写短名 + subtitles、选模型的写清「留空 = 用对话模型」
  6 「哪里不对」：指向高级项的「怎么改」都写了「先打开「显示高级项」」（README 那张表也一样）；默认看得到的不写
  7 时区：quiet_tz 留空时 main.quiet_now 跟 AstrBot 的 timezone；core make_tz("") 还是「服务器时间」；配置的默认值还是 Asia/Shanghai
  8 第一次加载：日志多三行（面板在哪、发「/活人感」、自检结论），存档 meta.welcomed 记下，第二次不再写
  9 契约检查（找得到 ../_fishkit/contract_check.py 才跑）：0 个错误；新手默认能看到 3 项
要装 AstrBot（第 7、8 节用真 main.FatfishAlive + 假 AstrBot）；run_py.sh 给单测设了临时 ASTRBOT_ROOT，这里也强制换成临时目录。
号码、名字都是编的；文件里没有 6 位以上的连续数字。"""

import asyncio
import importlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

os.environ["ASTRBOT_ROOT"] = tempfile.mkdtemp(prefix="alive_layers_root_")  # 一导入 astrbot.api 就会在这里建 data/
d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
PKG = d.name
sys.path.insert(0, str(d))
sys.path.insert(1, str(d.parent))
from core import conf as cf, doctor, quiet as Q, selfcheck as SC  # noqa: E402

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


SCHEMA = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
SA = "show_advanced"

# ═══════════════ 1 键只增不减 ═══════════════
print("[1 键只增不减：v0.5.3 的 120 个键都在、没挪组、类型没变；最外层 7 个分组]")
TYPES = {"b": "bool", "i": "int", "f": "float", "s": "string", "l": "list"}
V053 = {  # v0.5.3（11-16）的配置：分组 → 「键/类型」
    "alive": "preset/s enabled/b quiet_hours/l quiet_tz/s quiet_at_too/b",
    "gather": (
        "enable/b private/b group/b base_sec/f pic_extra_sec/f short_extra_sec/f short_len/i quick_sec/f "
        "quick_endings/s long_len/i max_sec/f lookback_sec/f max_msgs/i skip_prefixes/l skip_groups/l "
        "hold_phrases/b hold_sec/f tail_vague/b tail_ask/b tail_provider_id/s tail_extra_sec/f tail_ask_max/i "
        "typing_wait/b typing_extra_sec/f recall_drop/b"
    ),
    "rhythm": (
        "enable/b follow_enable/b window_sec/i yes_score/f no_score/f ask_model/b judge_provider_id/s "
        "judge_timeout_sec/f judge_daily_max/i max_turns/i owner_max_turns/i turn_reset_min/f pic_prob/f "
        "rhythm_enable/b online_min/f online_max/f max_minutes/f reply_prob/f pic_factor/f min_gap_sec/i "
        "max_replies/i idle_min/f probe_prob/f probe_wait_min/f exit_line/b exit_line_prob/f "
        "exit_if_chat_within_min/f cooldown_min/f line_provider_id/s lines_per_hour/i bot_names/l skip_ai/b "
        "groups/l closing_skip/b topic_overlap/b topic_penalty/f other_overlap/b other_penalty/f call_other/b "
        "call_other_penalty/f inner_mode/s inner_threshold/f inner_band/f inner_growth/f inner_growth_cap/f "
        "inner_log_days/i"
    ),
    "budget": (
        "enable/b half_usd/f shape/f floor/f window_hours/i power_private/f power_direct/f "
        "never_skip_sought/b power_follow/f power_chat/f power_extra/f skip_window_min/i price_miss/f "
        "price_hit/f price_out/f peak_enable/b peak_mult/f peak_hours_utc/l peak_free_days/l "
        "full_default_hours/f free_users/l"
    ),
    "guard": (
        "enable/b block_errors/b rescue_empty/b rescue_timeout_sec/f strip_draft/b strip_ai_tone/b "
        "fail_notice/b fail_notice_min/i fail_notice_text/s"
    ),
    "send": "enable/b typing_human/b typing_cps/f typing_max_sec/f typing_brake/b brake_flood/i quote_mode/s halt/b",
    "compat": "auto_yield/b force_gather/b force_rhythm/b force_budget/b extra_plugins/l force_send/b",
}
OLD = {(g, kt.split("/")[0]): TYPES[kt.split("/")[1]] for g, s in V053.items() for kt in s.split()}
check(len(OLD) == 120, f"老键清单本身是 120 个（{len(OLD)}）")
check(list(SCHEMA) == list(V053), "最外层还是那 7 个分组、顺序不变（alive 第一；最外层没加 show_advanced）", list(SCHEMA))
check(all(v.get("type") == "object" and isinstance(v.get("items"), dict) for v in SCHEMA.values()), "分组都是 object")
gone = [f"{g}.{k}" for g, k in OLD if k not in (SCHEMA.get(g) or {}).get("items", {})]
check(not gone, "v0.5.3 的键一个不少、都还在原来的分组里（不改名、不挪组）", gone)
moved = [f"{g}.{k}" for g, k in OLD for g2, gv in SCHEMA.items() if g2 != g and k in gv["items"] and (g2, k) not in OLD]
check(not moved, "老键没有在别的分组里多出一份（挪组 = 老值丢了）", moved)
retyped = [f"{g}.{k}" for (g, k), t in OLD.items() if (SCHEMA.get(g) or {}).get("items", {}).get(k, {}).get("type") != t]
check(not retyped, "老键的类型一个没变（要换类型只能新加一个键）", retyped)
ALL = {(g, k) for g, gv in SCHEMA.items() for k in gv["items"]}
NEW_KEYS = sorted(f"{g}.{k}" for g, k in ALL - set(OLD))
print(f"  （比 v0.5.3 多的键：{'、'.join(NEW_KEYS)}）")
check(list(SCHEMA["alive"]["items"])[0] == "preset", "档位还是 alive 分组第一项（整份配置最上面）")

# ═══════════════ 2 新手默认能看到几项 ═══════════════
print("\n[2 新手默认能看到几项：照 WebUI 和契约检查的算法数]")
TYPE_DEFAULT = {"int": 0, "float": 0.0, "bool": False, "string": "", "text": "", "list": [], "file": [],
                "object": {}, "template_list": [], "dict": {}}
MISSING = object()


def same(a, b):
    """照 WebUI 的 !== 比：true 不等于 1，也不等于 "true"；1 等于 1.0（跟契约检查一样）"""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, (list, dict)) or isinstance(b, (list, dict)):
        return False
    return type(a) is type(b) and a == b


def defaults(items):
    """schema → 默认配置（没写 default 按类型补，跟 AstrBot 的 DEFAULT_VALUE_MAP 一样）"""
    out = {}
    for k, v in items.items():
        if v.get("type") == "object":
            out[k] = defaults(v.get("items") or {})
        else:
            out[k] = json.loads(json.dumps(v["default"])) if "default" in v else TYPE_DEFAULT.get(v.get("type"))
    return out


def lookup(values, selector):
    """WebUI 的 getValueBySelector：在这一层的配置值里按点号往下找，找不到 = undefined"""
    cur = values
    for part in str(selector).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return MISSING
    return cur


def shown(cfg, items=None, path="", vis=True, out=None):
    """WebUI 照这份配置画出来的项 → {「分组.键」}（分组本身不算项）。分组的 condition 拿整份配置找，组里的拿这一组的值找"""
    items = SCHEMA if items is None else items
    out = set() if out is None else out
    for k, v in items.items():
        ok = vis and not v.get("invisible")
        for ck, cv in (v.get("condition") or {}).items():
            got = lookup(cfg, ck)
            if got is MISSING or not same(got, cv):
                ok = False
        if v.get("type") == "object":
            shown(cfg.get(k) if isinstance(cfg.get(k), dict) else {}, v.get("items") or {}, path + k + ".", ok, out)
        elif ok:
            out.add(path + k)
    return out


def contract_count(items, path="", visible=True, sh=None, ob=None):
    """契约检查（_fishkit/contract_check.py 的 walk）原样的算法：condition 拿 schema 里的默认值比 → (默认能看到的项, ‼️ 的位置)"""
    sh = [] if sh is None else sh
    ob = [] if ob is None else ob

    def default_of(level, key):
        cur, parts = level, str(key).split(".")
        for i, part in enumerate(parts):
            node = cur.get(part) if isinstance(cur, dict) else None
            if not isinstance(node, dict):
                return MISSING
            if i == len(parts) - 1:
                return node["default"] if "default" in node else TYPE_DEFAULT.get(node.get("type"), MISSING)
            if node.get("type") != "object":
                return MISSING
            cur = node.get("items") or {}
        return MISSING

    for k, v in items.items():
        p = path + k
        vis = visible and not v.get("invisible")
        for ck, cv in (v.get("condition") or {}).items():
            dv = default_of(items, ck)
            if dv is MISSING or not same(dv, cv):
                vis = False
        if vis and v.get("obvious_hint") and v.get("hint"):
            ob.append(p)
        if v.get("type") == "object":
            contract_count(v.get("items") or {}, p + ".", vis, sh, ob)
        elif vis and k != SA:
            sh.append(p)
    return sh, ob


DEF = defaults(SCHEMA)


def with_on(*levels):
    """默认配置，把这几层的 show_advanced 打开（"alive" = 最上面那个「显示全部分组和高级项」）"""
    c = json.loads(json.dumps(DEF))
    for g in levels:
        c[g][SA] = True
    return c


def no_sa(refs):
    return {r for r in refs if r.rpartition(".")[2] != SA}


NEWBIE = {"alive.preset", "alive.enabled", "alive.quiet_hours"}
s0 = no_sa(shown(DEF))
check(s0 == NEWBIE, f"WebUI 默认画出来的（不算 show_advanced）只有 {len(s0)} 项：档位 / 总开关 / 免打扰时段", sorted(s0))
csh, cob = contract_count(SCHEMA)
check(set(csh) == NEWBIE and len(csh) == 3, f"契约检查的算法数：新手默认能看到 {len(csh)} 项（约定 ≤ 8）", csh)
check(cob == ["alive"], f"‼️ 只有 1 处：alive 分组本身（「第一次用」那一句；约定 ≤ 3）", cob)
al = SCHEMA["alive"]
check(al.get("obvious_hint") is True and all(x in al.get("hint", "") for x in ("第一次用", "档位", "活人感面板", "哪里不对")),
      "alive 分组的提示：第一次用只调档位、面板在哪、不对劲看「哪里不对」（带 ‼️）", al.get("hint"))
check(shown(DEF) >= {"alive.show_advanced"} and no_sa(shown(DEF)) == NEWBIE,
      "「显示全部分组和高级项」自己是看得见的（不然打不开）")

# ═══════════════ 3 每项都归了类 ═══════════════
print("\n[3 每项都归了类：常用 / 高级；档位管的都在高级里；新加的默认收着]")
# 打开最上面的开关以后、组里的开关还关着时看得到的（攒一攒 / 群聊节奏 / 省 token 组里的「常用」）
GROUP_COMMON = {
    "gather": {"enable", "private", "group", "skip_groups", "hold_phrases", "tail_vague", "tail_ask", "tail_provider_id",
               "typing_wait", "recall_drop"},
    "rhythm": {"enable", "follow_enable", "ask_model", "judge_provider_id", "rhythm_enable", "exit_line", "line_provider_id",
               "bot_names", "skip_ai", "groups", "closing_skip", "inner_mode"},
    "budget": {"enable", "never_skip_sought", "free_users"},
}
WHOLE = ("guard", "send", "compat")  # 整组收进「显示全部分组和高级项」，组里不再分层
ALL_REFS = {f"{g}.{k}" for g, k in ALL if k != SA}
s1 = no_sa(shown(with_on("alive")))
s2 = no_sa(shown(with_on(*SCHEMA)))
check(s2 == ALL_REFS, f"开关全打开：{len(ALL_REFS)} 项一项不少（没有永远藏着的）", sorted(ALL_REFS - s2))
check(no_sa(shown(with_on("gather", "rhythm", "budget"))) == NEWBIE, "只开组里的开关、不开最上面那个：分组照样藏着")
want1 = NEWBIE | {f"alive.{k}" for k in SCHEMA["alive"]["items"] if k != SA} | {
    f"{g}.{k}" for g, ks in GROUP_COMMON.items() for k in ks} | {f"{g}.{k}" for g in WHOLE for k in SCHEMA[g]["items"] if k != SA}
check(s1 == want1, f"打开「显示全部分组和高级项」：多出 alive 的高级项、六个分组和各组的常用项（共 {len(s1)} 项）",
      (sorted(s1 - want1)[:8], sorted(want1 - s1)[:8]))
for g in GROUP_COMMON:
    got = {r.split(".", 1)[1] for r in s1 if r.startswith(g + ".")}
    adv = {r.split(".", 1)[1] for r in s2 - s1 if r.startswith(g + ".")}
    check(got == GROUP_COMMON[g] and adv and got | adv == set(SCHEMA[g]["items"]) - {SA},
          f"{g}：常用 {len(got)} 项一打开分组就看得到，细项 {len(adv)} 项要再开「显示这一组的高级项」（新加的键要么进细项、要么写进这里的常用表）",
          (sorted(got ^ GROUP_COMMON[g]), len(adv)))
    bad = [k for k in adv if (SCHEMA[g]["items"][k].get("condition") or {}).get(SA) is not True]
    check(not bad, f"{g} 的细项都挂着同组的 {{\"show_advanced\": true}}", bad)
for g in WHOLE:
    gv = SCHEMA[g]
    check(gv.get("condition") == {"alive.show_advanced": True} and gv.get("collapsed") is True
          and not any(SA in (v.get("condition") or {}) for v in gv["items"].values()) and SA not in gv["items"],
          f"{g}：整组挂「alive.show_advanced」+ 默认折叠（4.30 认，4.29.4 照常展开），组里不再分层")
for g in GROUP_COMMON:
    gv = SCHEMA[g]
    check(gv.get("condition") == {"alive.show_advanced": True} and gv.get("collapsed") is True,
          f"{g}：分组本身也挂「alive.show_advanced」+ 默认折叠")
cov = {f"{g}.{k}" for g, k in cf.COVER}
check(len(cov) == 12 and cov <= s2 - s1, "档位管的 12 项都在最里面一层（要开「显示这一组的高级项」才看得到）", sorted(cov - (s2 - s1)))
check(not [r for r in cov if SCHEMA[r.split('.')[0]]["items"][r.split('.')[1]].get("obvious_hint")],
      "档位管的项不加 ‼️（12 个 ‼️ 等于没有）")
new_shown = [r for r in NEW_KEYS if r in s0]
check(not new_shown, "比 v0.5.3 新加的键默认都收着（新手看到的还是那 3 项）", new_shown)
adv_alive = {f"alive.{k}" for k in SCHEMA["alive"]["items"]} - NEWBIE - {"alive.show_advanced"}
check(adv_alive >= {"alive.quiet_tz", "alive.quiet_at_too", "alive.debug_raw_ids"}
      and all(SCHEMA["alive"]["items"][r.split(".")[1]].get("condition") == {SA: True} for r in adv_alive),
      "alive 组里：时区、免打扰时被 @ 也不回、排障挂同组的 show_advanced", sorted(adv_alive))

# ═══════════════ 4 condition / show_advanced 的写法 ═══════════════
print("\n[4 condition 只引同层、键存在；show_advanced 的写法]")
bad_cond, sas = [], []


def walk_cond(items, path):
    for k, v in items.items():
        p = path + k
        cond = v.get("condition")
        if cond is not None:
            if not isinstance(cond, dict) or not cond:
                bad_cond.append((p, "不是非空对象"))
            for ck, cv in (cond or {}).items():
                node, cur = None, items
                for i, part in enumerate(str(ck).split(".")):
                    node = cur.get(part) if isinstance(cur, dict) else None
                    if not isinstance(node, dict):
                        break
                    cur = node.get("items") if node.get("type") == "object" else None
                if not isinstance(node, dict):
                    bad_cond.append((p, f"「{ck}」在同一层找不到"))
                elif node.get("type") == "object":
                    bad_cond.append((p, f"「{ck}」指到了一个分组"))
                elif node.get("type") == "bool" and not isinstance(cv, bool):
                    bad_cond.append((p, f"「{ck}」是开关，比的值却不是 true / false"))
        if k == SA:
            sas.append((p, v))
        if v.get("type") == "object":
            walk_cond(v.get("items") or {}, p + ".")


walk_cond(SCHEMA, "")
check(not bad_cond, "每个 condition 只引同一层（或「同组键.子键」）、引的键都在、比的值类型对得上（WebUI 用 !== 比）", bad_cond)
check(sorted(p for p, _ in sas) == ["alive.show_advanced", "budget.show_advanced", "gather.show_advanced", "rhythm.show_advanced"],
      "show_advanced 有 4 个：alive（管全部分组）+ 攒一攒 / 群聊节奏 / 省 token 组里各一个", [p for p, _ in sas])
badsa = [p for p, v in sas if not (v.get("type") == "bool" and v.get("default") is False and v.get("description")
                                    and "关着只是收起来" in v.get("hint", "") and "照样生效" in v.get("hint", "")
                                    and not v.get("obvious_hint") and not v.get("condition"))]
check(not badsa, "每个 show_advanced：bool、默认 false、有说明、提示写「关着只是收起来：改过的照样生效」、自己不挂条件", badsa)
check(SCHEMA["alive"]["items"][SA]["description"] == "显示全部分组和高级项"
      and all(SCHEMA[g]["items"][SA]["description"] == "显示这一组的高级项" for g in GROUP_COMMON),
      "名字：最上面的叫「显示全部分组和高级项」，组里的叫「显示这一组的高级项」")
notlast = [g for g in ("alive",) + tuple(GROUP_COMMON) if list(SCHEMA[g]["items"])[-1] != SA]
check(not notlast, "show_advanced 都在那一组最下面（组的提示里写的「这组最下面」；以后新加的键放在它前面）", notlast)
check(all("显示这一组的高级项" in SCHEMA[g].get("hint", "") for g in GROUP_COMMON), "攒一攒 / 群聊节奏 / 省 token 分组的提示里说了细项在哪")
check("hint" not in {k for gv in SCHEMA.values() for k in gv["items"]}, "没有叫 hint 的配置项（WebUI 会把它当提示藏掉）")

# ═══════════════ 5 写法：hint 长度、版本号、labels / subtitles、选模型 ═══════════════
print("\n[5 写法：hint ≤ 120 字、不写版本号、labels 短名 + subtitles、选模型]")
long_h = [(p, len(v.get("hint", ""))) for p, v in
          [(g, gv) for g, gv in SCHEMA.items()] + [(f"{g}.{k}", v) for g, gv in SCHEMA.items() for k, v in gv["items"].items()]
          if len(v.get("hint", "")) > 120 and p != "alive.preset"]
check(not long_h, "hint 都不超过 120 字（档位那项要列 12 项中文名，例外；细节写 README）", long_h)
VER = re.compile(r"v\d+\.\d+")
texts = [(g, x) for g, gv in SCHEMA.items() for x in (gv.get("description", ""), gv.get("hint", ""))]
for g, gv in SCHEMA.items():
    for k, v in gv["items"].items():
        texts += [(f"{g}.{k}", x) for x in [v.get("description", ""), v.get("hint", "")] + list(v.get("labels") or [])
                  + list(v.get("subtitles") or [])]
ver = [(p, VER.search(x).group(0)) for p, x in texts if VER.search(str(x))]
check(not ver, "说明、提示、选项里都不写版本号（「v0.3.0」这种写 README / CHANGELOG）", ver[:6])
for g, k in (("alive", "preset"), ("rhythm", "inner_mode"), ("send", "quote_mode")):
    v = SCHEMA[g]["items"][k]
    lb, st = v.get("labels") or [], v.get("subtitles") or []
    check(len(lb) == len(st) == len(v.get("options") or []) and all(len(x) <= 16 and "：" not in x for x in lb)
          and all(st),
          f"{g}.{k}：labels 只写短名（{'/'.join(lb)}），每个选项一句 subtitles（4.29.1 起显示，老版本不报错）", (lb, st))
sp = [(f"{g}.{k}", v) for g, gv in SCHEMA.items() for k, v in gv["items"].items() if v.get("_special") == "select_provider"]
check(len(sp) >= 3 and all("选个便宜的" in v["description"] and "用对话模型（往往最贵）" in v.get("hint", "") for _, v in sp),
      f"选模型的 {len(sp)} 项：说明带「选个便宜的」，提示写「留空 = … 用对话模型（往往最贵）」", [p for p, _ in sp])
oh = [f"{g}.{k}" for g, gv in SCHEMA.items() for k, v in gv["items"].items() if v.get("obvious_hint")]
check(not oh, "组里的项都不加 ‼️（只给 alive 分组那一句）", oh)

# ═══════════════ 6 「哪里不对」：指向高级项写「先打开「显示高级项」」 ═══════════════
print("\n[6 「哪里不对」：指向高级项的「怎么改」都写了「先打开「显示高级项」」]")
ADV = getattr(doctor, "ADV_FIRST", None)
check(ADV == "先打开「显示高级项」", "core/doctor.py 有 ADV_FIRST = 「先打开「显示高级项」」", ADV)
ADV = ADV or "先打开「显示高级项」"
ours = [(e["id"], r, how) for e in doctor.FAQ for r, how in e["fix"] if not r.startswith("astrbot:")]
need = [(i, r) for i, r, how in ours if r not in s0 and ADV not in how]
extra = [(i, r) for i, r, how in ours if r in s0 and ADV in how]
check(ours and not need, f"对照表里指向高级项的 {sum(1 for _, r, _ in ours if r not in s0)} 处，「怎么改」里都写了「{ADV}」", need)
check(not extra, "默认就看得到的（档位、免打扰时段）不写，免得新手以为要先开开关", extra)
check(any(r in s0 for _, r, _ in ours), "对照表里也有新手直接看得到的项（档位）")
rd = (d / "README.md").read_text(encoding="utf-8")
m = re.search(r"\n## (?:[^\w\s]+ )?(?:常见问题|哪里不对 → 改哪项).*?(?=\n## )", rd, re.S)  # （v0.6.0）新模板叫「常见问题」
sec = m.group(0) if m else ""
rd_need, rd_extra = [], []
for ln in sec.splitlines():
    for item in ln.split("<br>"):
        for r in re.findall(r"`([a-z]+\.[a-z_]+)`", item):
            if r not in s0 and ADV not in item:
                rd_need.append(r)
            if r in s0 and ADV in item:
                rd_extra.append(r)
check(sec and not rd_need and not rd_extra, "README「哪里不对 → 改哪项」那张表也一样（同一份数据）", (rd_need, rd_extra))
check("显示全部分组和高级项" in sec and "显示这一组的高级项" in sec, "README 那一节说了「显示高级项」指的是哪两个开关")
html = (d / "views" / "panel" / "index.html").read_text(encoding="utf-8")
check("显示全部分组和高级项" in html and "显示这一组的高级项" in html, "面板「哪里不对」页说了「显示高级项」指的是哪两个开关")
qr = [f for f in SC.check({"platform_settings": {"reply_with_quote": True}}, {"send": True, "quote_mode": "off"}) if f["id"] == "quote_raw"]
check(qr and "显示全部分组和高级项" in qr[0]["fix"], "自检「引用回复」那条：发消息这组收着，改法里先说打开「显示全部分组和高级项」", qr)

# ═══════════════ 7 时区：留空 = 跟 AstrBot ═══════════════
print("\n[7 时区：quiet_tz 留空跟 AstrBot 的 timezone；core 的 make_tz(\"\") 不变]")
check(Q.make_tz("") == (None, "服务器时间", True), "core/quiet.make_tz(\"\")：还是「服务器时间」（core 不认识 AstrBot）")
check(SCHEMA["alive"]["items"]["quiet_tz"]["default"] == "Asia/Shanghai" and "跟 AstrBot" in SCHEMA["alive"]["items"]["quiet_tz"]["hint"],
      "配置的默认值还是 Asia/Shanghai（老用户不变），提示写「留空 = 跟 AstrBot 配置里的时区」")


class FakeCtx:
    def __init__(self, tz=""):
        self.tz = tz
        self.apis = {}

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis[route.rsplit("/", 1)[-1]] = fn

    def get_all_stars(self):
        return []

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return {"timezone": self.tz} if self.tz else {}


class Cap(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:  # noqa: BLE001
            pass


def config(**alive):
    c = json.loads(json.dumps(DEF))
    c["alive"].update(alive)
    return c


# 2026-11-26 03:00 UTC = 东京 12:00 = 北京 11:00；免打扰「11:50-12:20」：按东京在里面，按北京不在
TS = datetime(2026, 11, 26, 3, 0, tzinfo=timezone.utc).timestamp()
SPAN = ["11:50-12:20"]


async def flow():
    main = importlib.import_module(f"{PKG}.main")
    alog = logging.getLogger("astrbot")
    cap = Cap()
    alog.addHandler(cap)
    old_level = alog.level
    alog.setLevel(logging.DEBUG)
    p = p2 = None
    try:
        # ── 第一次加载 ──
        ctx = FakeCtx("Asia/Tokyo")
        p = main.FatfishAlive(ctx, config(quiet_hours=list(SPAN), quiet_tz=""))
        check(not p.store.data.get("meta", {}).get("welcomed"), "新装：存档里还没有 welcomed")
        await p.initialize()
        tips = [ln for ln in cap.lines if "[上手]" in ln]
        check(len(tips) == 3, f"第一次加载：日志多了 3 行 [上手]（{len(tips)} 行）", tips)
        check(len(tips) == 3 and "活人感面板" in tips[0] and "插件" in tips[0] and "/活人感" in tips[1] and "自检结论" in tips[2],
              "三行：面板在哪、发「/活人感」看状态、自检的结论", tips)
        check(any("显示全部分组和高级项" in x and "三项" in x for x in tips), "顺带说了配置页默认只露三项、其余在哪（升级上来的也知道）", tips)
        check(not [x for x in tips if re.search(r"\d{5,}", x)], "引导里没有号码")
        meta = p.store.data.get("meta") or {}
        check(meta.get("welcomed") == main.VERSION, "存档 meta.welcomed 记下了（记的是版本号）", meta)
        disk = json.loads((p.data_dir / "state.json").read_text(encoding="utf-8"))
        check((disk.get("meta") or {}).get("welcomed"), "马上写了盘（重启 / 热重载不会再写一遍）", disk.get("meta"))
        # ── 时区：留空 → 跟 AstrBot ──
        check(p.quiet_tz_name() == ("Asia/Tokyo", "astrbot"), "quiet_tz 留空：用 AstrBot 配置里的 timezone（Asia/Tokyo）", p.quiet_tz_name())
        q = p.quiet_now(TS)
        check(q["on"] and q["tz"] == "Asia/Tokyo" and q["tz_from"] == "astrbot",
              "免打扰按 AstrBot 的时区算：东京 12:00 在「11:50-12:20」里", q)
        notes = [ln for ln in cap.lines if "[免打扰]" in ln and "留空" in ln]
        check(len(notes) == 1 and "AstrBot" in notes[0], "留空又设了时段：开机说一次「现在跟 AstrBot 的时区」", notes)
        p.config["alive"]["quiet_tz"] = "Asia/Shanghai"
        q = p.quiet_now(TS)
        check(not q["on"] and q["tz"] == "北京时间" and q["tz_from"] == "config", "填了 Asia/Shanghai：照填的（北京 11:00 不在里面）", q)
        p.config["alive"]["quiet_tz"] = None
        check(p.quiet_tz_name() == ("Asia/Tokyo", "astrbot"), "填成 null 也当留空")
        ctx.tz = ""
        p.config["alive"]["quiet_tz"] = ""
        q = p.quiet_now(TS)
        check(p.quiet_tz_name() == ("", "server") and q["tz"] == "服务器时间" and q["tz_from"] == "server",
              "AstrBot 也没配时区：跟以前留空一样，按服务器时间", (p.quiet_tz_name(), q.get("tz")))
        del p.config["alive"]["quiet_tz"]
        check(p.quiet_tz_name() == ("Asia/Shanghai", "config"), "配置里压根没有这一项（老配置）：按默认的 Asia/Shanghai")
        ctx.tz = "火星/奥林帕斯"
        p.config["alive"]["quiet_tz"] = ""
        n0 = len(cap.lines)
        q = p.quiet_now(TS)
        check(q["tz"] == "北京时间" and any("认不出 AstrBot 配置里的时区" in ln for ln in cap.lines[n0:]),
              "AstrBot 的时区认不出：按北京时间算，日志说是 AstrBot 那边的时区", cap.lines[n0:])
        await p.terminate()
        p = None
        # ── 第二次加载（同一个数据目录）：不再写 ──
        n0 = len(cap.lines)
        p2 = main.FatfishAlive(FakeCtx("Asia/Tokyo"), config(quiet_hours=list(SPAN), quiet_tz=""))
        await p2.initialize()
        again = [ln for ln in cap.lines[n0:] if "[上手]" in ln or ("[免打扰]" in ln and "留空" in ln)]
        check(not again, "第二次加载：三行引导、时区提示都不再写", again)
        # 总开关关着时第一次加载：引导照写，自检那一行说没查
        p2.store.data["meta"].pop("welcomed", None)
        p2.selfcheck_last = None
        p2.config["alive"]["enabled"] = False
        n0 = len(cap.lines)
        check(p2._welcome() is True, "存档里没有 welcomed（比如删了存档）：再写一次")
        off = [ln for ln in cap.lines[n0:] if "[上手]" in ln]
        check(len(off) == 3 and "总开关关着" in off[2], "总开关关着：自检那一行说这次没查、怎么查", off)
        check(p2._welcome() is False, "写过了就不再写")
    finally:
        for x in (p, p2):
            if x is not None:
                try:
                    await x.terminate()
                except Exception:  # noqa: BLE001
                    pass
        alog.removeHandler(cap)
        alog.setLevel(old_level)


asyncio.run(flow())

# ═══════════════ 8 main.py 接上了 ═══════════════
print("\n[8 main.py：引导写在 initialize 里、跟自检一起；不改 AstrBot 的配置]")
ms = (d / "main.py").read_text(encoding="utf-8")
ini = ms.split("async def initialize(self):", 1)[-1].split("\n    def ", 1)[0]
check("self._welcome()" in ini and ini.find("self.run_selfcheck(log=True)") < ini.find("self._welcome()"),
      "initialize：先自检，再写引导（引导里要用自检的结论）")
wel = ms.split("def _welcome(self):", 1)[-1].split("\n    def ", 1)[0]
check("save_config" not in wel and 'meta["welcomed"]' in wel, "引导只记在插件自己的存档里，不碰配置")
qn = ms.split("def quiet_tz_name(self):", 1)[-1].split("\n    def ", 1)[0]
check("fk.astrbot_tz_name(self.context)" in qn, "留空时读的是 fishkit 的 astrbot_tz_name（跟 AstrBot 给模型「现在」用的同一个时区）")

# ═══════════════ 9 契约检查 ═══════════════
print("\n[9 契约检查（_fishkit/contract_check.py）]")
cc = d.parent / "_fishkit" / "contract_check.py"
if not cc.is_file():
    print("  [跳过] 没找到 ../_fishkit/contract_check.py（插件单独的仓库里没有；CI 里有自己的契约检查）")
else:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, str(cc), str(d)], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=300, env=env)
    out = r.stdout or ""
    errs = [ln for ln in out.splitlines() if ln.startswith("::error")]
    check(not errs, f"契约检查：0 个错误（{len(errs)} 个；v0.6.0 文档阶段把 metadata 的 category 也改好了）", errs[:5] or out[-400:])
    mm = re.search(r"新手默认能看到 (\d+) 项", out)
    check(mm and int(mm.group(1)) == 3, "契约检查数出来：新手默认能看到 3 项", mm.group(0) if mm else out[-300:])
    warns = [ln for ln in out.splitlines() if ln.startswith("::warning") and "_conf_schema.json" in ln]
    check(all("alive.preset：hint" in ln for ln in warns), "配置那块的提醒只剩「档位的 hint 超 120 字」（单测要它列全 12 项）", warns[:4])

done()
