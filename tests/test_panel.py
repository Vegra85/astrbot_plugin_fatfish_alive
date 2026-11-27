#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B13（面板：统一骨架 + 体检页 / 花费页 / 哪里不对 + 显示完整号码 + 没回的那几条 + 导出排障信息：alive-ux-02 / alive-ux-14、
统一做法四.1～四.7）的单元测试：python tests/test_panel.py [插件目录 默认上一层]

  1 面板页：没有外网资源（脚本 / 样式 / 图片 / 字体 / fetch）、没有 localStorage / sessionStorage；别的单测写死的 id / 字都在；
    统一骨架那几块在（顶栏版本、显示完整号码、几秒前更新、体检条、今天卡片「今天调模型」、体检页、花费页、哪里不对、页脚）；
    10～20 秒轮询、不在前台暂停、正在填东西不刷、等桥最多 5 秒；内联脚本括号 / 引号配对（node 在就再 node --check）
  2 core/trace（纯逻辑，按文件单独加载）：上限、新的在前、同一个人同一处同一个原因 90 秒内合成一行、原话截到 20 字、长数字换成 #、
    真没回 / 不是没回、按原因数、导出那几行不带人 / 群 / 原话；原因码引用的配置项都真的存在
  3 真 FatfishAlive + 假 AstrBot：各拦截点记的原因码 —— 免打扰、4.30 忙时入口、私聊收尾、省 token 跳过、兜底报错（带类别）/
    私聊换成系统提示 / 插件报错、发消息叫停、攒一攒（撤回 / 并到下一条 / 排队被接走）；没人找它的、4.30 唤醒那一轮不记；
    名字号码打码、原话 ≤ 20 字；最多 80 条；今天真没回的落盘计数
  4 接口：state 顶上 version / astrbot；state / doctor / spend / export 的返回里默认没有 5 位以上数字、测试名字、UMO，full=1 才有 raw_*；
    花费页每一行的字段、决策模型那一路只记次数、主行 token 减掉决策模型按字数估的、7 天 / 30 天
  5 action：老写法照认（m=budget do=… / m=rhythm op=lurk 带 gk 或 ref / m=alive op=selfcheck|checkup）；白名单外的回一句人话；
    reveal / export / tip_off；乱传也不抛
  6 导出：txt 只有结构化的东西（版本、档位、模块、体检、兜底类别、没回的原因码），不带群友原话（前 20 字也不带）、没有号码、名字、编号；
    /活人感 排障：只回一句去面板（AstrBot 管理员 / 群主 / 群管理员；群名片写「群主」不算；30 秒一次）
号码都是编的 5 位数，名字是编的；文件里没有 6 位以上的连续数字。"""

import asyncio
import importlib
import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_panel_root_"))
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


G1, G2 = "70061", "70062"
U1, U2, U3, ADMIN = "30061", "30062", "30063", "30069"
BOT = "20006"
PID = "napcat"
LONG = str(4 * 10**7 + 1234)  # 8 位的「号码」（拼出来的：源码里不出现 6 位以上的数字）
NAMES = ("阿木木", "小橙子", "老王头")
IDS = (G1, G2, U1, U2, U3, ADMIN, LONG)
SECRET = "火锅蘸料放啥好呢"  # 群友说的一句话：导出里一个字都不能有
RUN5 = re.compile(r"\d{5,}")
HTML = (d / "views" / "panel" / "index.html").read_text(encoding="utf-8")
SCHEMA = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))


def strings_of(o):
    if isinstance(o, dict):
        return [s for k, v in o.items() for s in [str(k)] + strings_of(v)]
    if isinstance(o, (list, tuple)):
        return [s for v in o for s in strings_of(v)]
    return [o] if isinstance(o, str) else []


def numbers_of(o):
    if isinstance(o, dict):
        return [n for v in o.values() for n in numbers_of(v)]
    if isinstance(o, (list, tuple)):
        return [n for v in o for n in numbers_of(v)]
    return [o] if isinstance(o, int) and not isinstance(o, bool) else []


def leaks(o):
    """漏出来的：字符串里 5 位以上的连续数字、测试名字的全名、带号码的 UMO、等于测试号码的数"""
    out = []
    for s in strings_of(o):
        out += [f"数字 {x}" for x in RUN5.findall(s)]
        out += [f"名字 {n}" for n in NAMES if n in s]
        if ":GroupMessage:" in s or ":FriendMessage:" in s:
            out.append(f"UMO {s[:40]}")
    ids = {int(x) for x in IDS}
    out += [f"数 {x}" for x in numbers_of(o) if x in ids]
    return out


def raw_keys(o):
    keys = set()

    def walk(x):
        if isinstance(x, dict):
            keys.update(k for k in x if str(k).startswith("raw_"))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(o)
    return keys


# ═══════════════ 1 面板页 ═══════════════
print("[1 面板页：没有外网资源、不用浏览器存储、写死的 id / 字都在、统一骨架、轮询]")
SVG_NS = "http://www.w3.org/2000/svg"  # 画图用的命名空间字符串（不是资源）
no_ns = HTML.replace(SVG_NS, "")
ext = re.findall(r"<(?:script|link|img|iframe|source|video|audio|embed|object)\b[^>]*\b(?:src|href|data)\s*=\s*[\"']?(?:https?:)?//", HTML, re.I)
check(not ext and "https://" not in no_ns and "http://" not in no_ns and "@import" not in HTML
      and not re.search(r"url\(\s*[\"']?(?:https?:)?//", HTML) and "fetch(" not in HTML and "XMLHttpRequest" not in HTML
      and "WebSocket(" not in HTML and "EventSource(" not in HTML,
      "页面没有外网资源（脚本 / 样式 / 图片 / 字体 / 外网请求）：离线能用，也不会把管理员的 IP 发出去", ext)
check(not re.search(r"localStorage|sessionStorage|indexedDB|document\.cookie", HTML),
      "不用浏览器存储（插件页在 sandbox iframe 里一碰就抛）：不记上次的标签页，刷新回到总览")
check("AstrBotPluginView" in HTML and "<script src" not in HTML.lower(), "只用 AstrBot 注入的桥（window.AstrBotPluginView），脚本都是内联的")
OLD_IDS = (  # 别的单测写死的（test_alive 1026-1069、test_preset 266-270 / 341-343、test_quiet 154-156、test_selfcheck 286-288、
             # test_budget2 1011-1013、test_layers 372-373）
    "总览", "攒一攒", "群聊节奏", "省 token", "兜底", "让路", "o-g-draft", "发消息", "o-s-braked", "o-yield-now", "angel_heart",
    "g-n-tail", "g-n-typing", "o-s-halted", "g-n-recall", "r-it-recent", "renderInner", "接话打分", 'id="o-preset"',
    'id="o-preset-rows"', "档位盖住的几项", 'data-tab="f"', "哪里不对", 'id="f-list"', 'id="q-top"', "现在在免打扰", 'id="r-quiet"',
    'data-tab="c"', 'id="c-run"', 'id="c-list"', 'op: "selfcheck"', 'id="b-more"', "renderMore", "cur.symbol",
    'cap: "超了每日上限"', "次调用", "显示全部分组和高级项", "显示这一组的高级项",
)
check(all(x in HTML for x in OLD_IDS), "别的单测写死的面板 id / 字都还在", [x for x in OLD_IDS if x not in HTML])
SKELETON = (
    'id="top-meta"', "AstrBot ", "总开关", 'id="full-sw"', "显示完整号码", 'id="upd"', "秒前更新", 'id="ck-bar"', "体检全过",
    "项错误", "项警告", 'id="alert-bar"', 'id="o-calls"', "今天调模型", 'data-tab="s"', 'id="s-rows"', "到上限", "7 天", "30 天",
    "失败 / 熔断", "估算花费", "<footer", "面板只给 AstrBot 管理员看", "号码和群名默认打码", "README", "反馈",
    "截图前记得关", 'id="o-miss-list"', "最近没回的 @ / 私聊", "卡在", 'id="o-export"', 'download("export"', 'op: "export"',
    'id="o-export-text"', "readonly", 'apiGet("spend")', 'apiGet("doctor")', 'apiGet("state"', "{ full: 1 }", 'op: "tip_off"',
    'id="c-ok"', "去哪改", "怎么改", "影响", 'id="o-s-eff"', "没在管", 'id="o-g-plugin"', 'id="o-g-rescue"', 'id="o-g-cats"',
    "最近 5 分钟说了", "插话过时", "回戳", "跟复读", "观望插话", "为什么等", "a.caps_text", "写错了",
)
check(all(x in HTML for x in SKELETON), "统一骨架那几块都在：顶栏（版本 / AstrBot 版本 / 总开关）、显示完整号码、几秒前更新、体检条、今天卡片、"
      "体检页、花费页、哪里不对、页脚；没回的那几条、导出排障信息；前几批的数据（报错类别、补调、在管 / 没在管、能力那一行、写错的时段…）",
      [x for x in SKELETON if x not in HTML])
pm_ = re.search(r"POLL_MS\s*=\s*(\d+)", HTML)
fm_ = re.search(r"FULL_MS\s*=\s*([\d\s*]+);", HTML)
check(pm_ and 10000 <= int(pm_.group(1)) <= 20000 and "visibilityState" in HTML and "editing()" in HTML
      and "visibilitychange" in HTML,
      "10～20 秒轮询；页面不在前台暂停、回到前台马上刷；正在填东西（输入框 / 文本框）不刷", pm_.group(1) if pm_ else None)
check(fm_ and eval(fm_.group(1)) == 5 * 60 * 1000 and "fullUntil" in HTML,  # noqa: S307  只算「5 * 60 * 1000」这种字面量
      "「显示完整号码」5 分钟自动关（不存：刷新就关）", fm_.group(1) if fm_ else None)
check(re.search(r"i < 50 && !window\.AstrBotPluginView", HTML) and "setTimeout(r, 100)" in HTML
      and "这个页面要在 AstrBot 的插件页面里打开" in HTML, "等桥最多 5 秒（50 × 100 毫秒），等不到写一句「要在 AstrBot 的插件页面里打开」")
check('html[data-theme="dark"]' in HTML and ':root:not([data-theme="light"])' in HTML and "prefers-color-scheme: dark" in HTML
      and re.search(r"body\s*\{[^}]*background:var\(--bg\)", HTML),
      "深色跟 AstrBot 的主题（bridge 设 data-theme），颜色都是变量；body 有底色")
check("overflow-x:auto" in HTML and 'class="scroll"' in HTML, "窄屏：表格外面套横向滚动")
check("navigator.clipboard" not in HTML or ("execCommand" in HTML and 'id="o-export-text"' in HTML and "download(" in HTML),
      "导出不只靠剪贴板（iframe + http 访问时用不了）：bridge 的 download 下载 txt，退回能选中的文本框")


def js_check(src):
    """没装 node 时的粗查：括号 / 引号 / 模板字符串 / 正则 / 注释配对 → 哪里不对 / ""（对的）"""
    stack, i, n, prev = [], 0, len(src), ""
    pairs = {")": "(", "]": "[", "}": "{"}

    def line(k):
        return src.count("\n", 0, k) + 1

    def tmpl(j):
        while j < n:
            ch = src[j]
            if ch == "\\":
                j += 2
                continue
            if ch == "`":
                return j + 1, False
            if src.startswith("${", j):
                return j + 2, True
            j += 1
        return None, False

    while i < n:
        c = src[i]
        if c.isspace():
            i += 1
            continue
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            if j < 0:
                return f"第 {line(i)} 行：注释没收尾"
            i = j + 2
            continue
        if c in "'\"":
            j = i + 1
            while j < n and src[j] != c:
                if src[j] == "\\":
                    j += 1
                elif src[j] == "\n":
                    return f"第 {line(i)} 行：字符串没收尾"
                j += 1
            if j >= n:
                return f"第 {line(i)} 行：字符串没收尾"
            i, prev = j + 1, "a"
            continue
        if c == "`":
            j, inner = tmpl(i + 1)
            if j is None:
                return f"第 {line(i)} 行：模板字符串没收尾"
            if inner:
                stack.append("${")
            i, prev = j, ("(" if inner else "a")
            continue
        if c == "/":
            if prev == "" or prev == "kw" or prev in "(,=:[!&|?{};+-*%<>~^":
                j, cls = i + 1, False
                while j < n:
                    ch = src[j]
                    if ch == "\\":
                        j += 2
                        continue
                    if ch == "\n":
                        return f"第 {line(i)} 行：正则没收尾"
                    if ch == "[":
                        cls = True
                    elif ch == "]":
                        cls = False
                    elif ch == "/" and not cls:
                        break
                    j += 1
                j += 1
                while j < n and src[j].isalpha():
                    j += 1
                i, prev = j, "a"
                continue
            i, prev = i + 1, "/"
            continue
        if c in "([{":
            stack.append(c)
            i, prev = i + 1, c
            continue
        if c in ")]}":
            if not stack:
                return f"第 {line(i)} 行：多了一个「{c}」"
            top = stack.pop()
            if c == "}" and top == "${":
                j, inner = tmpl(i + 1)
                if j is None:
                    return f"第 {line(i)} 行：模板字符串没收尾"
                if inner:
                    stack.append("${")
                i, prev = j, ("(" if inner else "a")
                continue
            if pairs[c] != top:
                return f"第 {line(i)} 行：「{top}」跟「{c}」对不上"
            i, prev = i + 1, c
            continue
        if c.isalnum() or c in "_$":
            j = i
            while j < n and (src[j].isalnum() or src[j] in "_$"):
                j += 1
            word = src[i:j]
            prev = "kw" if word in ("return", "typeof", "case", "in", "of", "void", "delete", "throw", "new", "instanceof") else "a"
            i = j
            continue
        i, prev = i + 1, c
    return f"有 {len(stack)} 个括号没收尾（最后一个「{stack[-1]}」）" if stack else ""


check(js_check("const a = (x) => `${x.y}个` + /[)(]/g.source; if (b / 2) { c([1, 2]); }") == ""
      and js_check("f(1, [2);") != "" and js_check("const s = 'abc;") != "" and js_check("x = `${a`;") != "",
      "粗查本身：对的过、括号对不上 / 字符串没收尾 / 模板没收尾都认得出")
scripts = [b for a, b in re.findall(r"<script\b([^>]*)>(.*?)</script>", HTML, re.S | re.I) if "src=" not in a.lower() and b.strip()]
bad_js = [(k, js_check(s)) for k, s in enumerate(scripts, 1) if js_check(s)]
check(len(scripts) >= 8 and not bad_js, f"{len(scripts)} 段内联脚本：括号 / 引号 / 模板字符串 / 正则都配得上", bad_js)
node = shutil.which("node")
if node:
    with tempfile.TemporaryDirectory() as td:
        errs = []
        for k, s in enumerate(scripts, 1):
            fp = Path(td) / f"s{k}.js"
            fp.write_text(s, encoding="utf-8")
            r = subprocess.run([node, "--check", str(fp)], capture_output=True, text=True)
            if r.returncode:
                errs.append((k, (r.stderr or "").strip()[:200]))
        check(not errs, "node --check：每一段内联脚本语法都对", errs)
else:
    print("  （这台机器没装 node：node --check 跳过，上面的粗查照做）")

# ═══════════════ 2 core/trace（纯逻辑）═══════════════
print("\n[2 core/trace：环形表、合成一行、截短、真没回、导出不带人 / 群 / 原话]")
spec = importlib.util.spec_from_file_location("alive_trace_alone", d / "core" / "trace.py")
TR = importlib.util.module_from_spec(spec)
spec.loader.exec_module(TR)
src_tr = (d / "core" / "trace.py").read_text(encoding="utf-8")
check(not re.search(r"^\s*(from|import)\s+(\.|\S*fishkit|\S*modules|\S*astrbot)", src_tr, re.M),
      "core/trace.py 按文件单独加载得了：不引 fishkit / modules / AstrBot、不引别的 core 文件")
check(50 <= TR.CAP <= 100 and TR.TEXT_MAX == 20, f"最多 {TR.CAP} 条（复核：50～100）、原话最多 20 字")
ring = TR.Ring(cap=5)
for k in range(7):
    ring.add({"code": "quiet", "uk": f"u:{'abcdefg'[k] * 12}", "where": "群#abcd", "text": f"第{k}句"}, now=1000 + k * 200)
rows = ring.list()
check(len(ring) == 5 and [r["text"] for r in rows] == ["第6句", "第5句", "第4句", "第3句", "第2句"],
      "到上限扔最早的；列出来新的在前", [r["text"] for r in rows])
r2 = TR.Ring()
a1 = r2.add({"code": "gather_merged", "uk": "u:" + "m" * 12, "where": "私聊", "text": "一"}, now=5000)
a2 = r2.add({"code": "gather_merged", "uk": "u:" + "m" * 12, "where": "私聊", "text": "二"}, now=5030)
a3 = r2.add({"code": "gather_merged", "uk": "u:" + "m" * 12, "where": "私聊", "text": "三"}, now=5030 + TR.MERGE_SEC + 5)
a4 = r2.add({"code": "budget_skip", "uk": "u:" + "m" * 12, "where": "私聊", "text": "四"}, now=5200)
check(a1 is a2 and a1["n"] == 2 and a1["text"] == "二" and a3 is not a1 and a4["n"] == 1 and len(r2) == 3,
      f"同一个人、同一处、同一个原因 {TR.MERGE_SEC} 秒内合成一行（n 加一、原话换成最新的）；隔久了 / 换了原因另起一行", r2.list())
lng = TR.Ring().add({"code": "quiet", "text": f"我的号是 {LONG} " + "很长" * 30, "why": "x" * 300, "who": "阿木木", "via": "nope"})
check(not RUN5.search(lng["text"]) and len(lng["text"]) <= TR.TEXT_MAX + 1 and len(lng["why"]) <= TR.WHY_MAX + 1 and lng["via"] == "at",
      "兜底：原话截到 20 字、5 位以上的数字换成 #、理由截短、认不出的来路当「@ 它」", lng)
check(TR.Ring().add("坏的") is None and TR.Ring().add({"why": "没有原因码"}) is None, "坏的记录（不是 dict / 没有原因码）：不收")
unk = TR.Ring().add({"code": "new_code_later"})
check(unk is not None and unk["stage"] == "" and unk["real"] is True, "不认识的原因码也收（哪一关空着），当真没回")
check(not TR.is_real("gather_merged") and not TR.is_real("gather_done") and not TR.is_real("gather_late") and TR.is_real("quiet")
      and TR.is_real("guard_error") and TR.is_real("send_halt"),
      "「并到下一条一起回 / 已经回过 / 排队被接走」不算真没回；免打扰、兜底、叫停算")
check(r2.counts() == {"gather_merged": 3, "budget_skip": 1} and r2.counts(real_only=True) == {"budget_skip": 1}
      and r2.since(5100) == 1 and r2.since(0, real_only=False) == 4 and len(r2.list(real_only=True)) == 1,
      "按原因数（合成一行的按 n 算）、只数真没回的、从某个时间以后有几条", (r2.counts(), r2.since(5100)))
el = TR.export_lines([{"t": 1000, "code": "guard_error", "cat": "quota", "via": "private", "who": "阿木木", "where": "群#abcd",
                       "u": "人#wxyz", "text": "秘密的话", "n": 2}, {"t": 1000, "code": "gather_merged", "via": "at"}],
                     {"quota": "余额不足"}, hm=lambda ts: "10:31")
check(el and el[0] == "10:31 · 私聊 · 兜底 · guard_error · 类别 余额不足 · ×2" and "不是没回" in el[1]
      and not any(x in "\n".join(el) for x in ("阿木木", "群#", "人#", "秘密")),
      "导出那几行：只有时间、私聊 / @、哪一关、原因码、报错类别 —— 不带人、不带群、不带原话", el)
cl = TR.count_lines({"quiet": 3, "gather_merged": 5})
check(cl[0].startswith("攒一攒：") and "（不是没回）" in cl[0] and "（quiet）× 3" in cl[1], "按原因数的那几行：多的在前，写哪一关、原因码", cl)
refs = [m[2] for m in TR.REASONS.values() if m[2]]
gone = [r for r in refs if r.split(":", 1)[1].partition(".")[2] not in (SCHEMA.get(r.split(":", 1)[1].partition(".")[0]) or {}).get("items", {})]
check(refs and not gone and all(m[0] in TR.STAGES for m in TR.REASONS.values()) and set(TR.STAGE_NAME) == set(TR.STAGES),
      f"原因码里提到的 {len(refs)} 个配置项都真的存在；每个原因码都有哪一关", gone)
check({x["code"] for x in TR.reason_rows()} == set(TR.REASONS), "原因码说明（面板 / 导出用）一个不少")

# ═══════════════ 3～6 真 FatfishAlive + 假 AstrBot ═══════════════
main = importlib.import_module(f"{PKG}.main")
fk = main.fk
Comp = importlib.import_module("astrbot.api.message_components")


class DecisionError(RuntimeError):
    pass


class Dec:
    """假的决策模型（context.decision）"""

    async def yes_no(self, question, *, state=None, threshold=0.5, provider_id=None, default=None):
        return True

    async def choose(self, question, criteria, *, state=None, provider_id=None):
        return SimpleNamespace(choice=list(criteria)[0], probability=0.9, probabilities={}, confidence=0.9)


class Plat:
    def __init__(self, name):
        self._name = name
        self.status = SimpleNamespace(value="running")

    def meta(self):
        return SimpleNamespace(name=self._name, id=PID)


class FakeCtx:
    """够用的假 AstrBot Context：get_config、平台列表、几个模型、llm_generate（回 AstrBot 的 TokenUsage 写法的用量）"""

    def __init__(self, decision=None, conf=None):
        self.apis = {}
        self.conf = conf or {}
        self.platform_manager = SimpleNamespace(platform_insts=[Plat("aiocqhttp")])
        self.sent = []
        self.persona_manager = SimpleNamespace(get_default_persona_v3=self._persona)
        if decision is not None:
            self.decision = decision

    async def _persona(self, umo=None):
        return {"prompt": ""}

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis[route.rsplit("/", 1)[-1]] = (fn, tuple(methods))

    def get_all_stars(self):
        return []

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return self.conf

    async def get_current_chat_provider_id(self, umo=None):
        return "chat-main"

    def get_provider_by_id(self, pid):
        return SimpleNamespace(id=pid, text_chat=lambda **kw: None) if pid in ("chat-main", "cheap") else None

    def get_llm_tool_manager(self):
        return SimpleNamespace(func_list=[])

    async def llm_generate(self, **kw):
        return SimpleNamespace(role="assistant", completion_text="是", raw_completion=None,
                               usage=SimpleNamespace(input_other=100, input_cached=50, output=20))

    async def send_message(self, umo, chain):
        self.sent.append((umo, chain))
        return True


class Ev:
    """够用的假消息事件。role：QQ 给的群身份；card：群名片；admin：AstrBot 管理员；kind：别的插件写的场合（fatfish_kind）"""

    _mid = 0

    def __init__(self, gid, uid, name, text="在吗", *, at=True, role="", card="", admin=False, kind=None):
        Ev._mid += 1
        self._g, self._u, self._n, self._admin = gid, uid, name, admin
        self.message_str = text
        self.is_at_or_wake_command = at or not gid
        self.call_llm = False
        self._extras = {"activated_handlers": []}
        if kind:
            self._extras["fatfish_kind"] = kind
        self._comps = [Comp.Plain(text=text)] if text else []
        sender = {"user_id": int(uid), "nickname": name, "card": card}
        if role:
            sender["role"] = role
        self.message_obj = SimpleNamespace(message_id=f"m{Ev._mid}", message_str=text, message=self._comps, self_id=BOT,
                                           raw_message={"post_type": "message", "sender": sender})
        self.unified_msg_origin = f"{PID}:GroupMessage:{gid}" if gid else f"{PID}:FriendMessage:{uid}"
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

    def get_result(self):
        return self._result

    def set_result(self, r):
        self._result = r

    def plain_result(self, t):
        return t


def said(ev, text):
    ev.set_result(SimpleNamespace(chain=[Comp.Plain(text=text)], is_model_result=lambda: True, is_llm_result=lambda: True))
    return ev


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
         "budget": {}, "guard": {"rescue_daily_max": 0}, "send": {}, "compat": {}}
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    return c


def make(ctx=None, **groups):
    os.environ["ASTRBOT_ROOT"] = tempfile.mkdtemp(prefix="alive_panel_")
    fk._HOOK_CACHE.clear()
    p = main.FatfishAlive(ctx or FakeCtx(), config(**groups))
    p.sp = False  # 单测里不读 AstrBot 真的 SharedPreferences
    return p


def codes(p):
    return [r["code"] for r in p.trace.list()]


def no_stamp(text):
    """导出的文字去掉「生成时间」那一行（两次调用之间可能跨了一分钟）"""
    return "\n".join(ln for ln in str(text or "").splitlines() if not ln.startswith("生成时间"))


async def cmd(p, ev, sub=""):
    return [r async for r in p.cmd_alive(ev, sub)]


async def call(ctx, name):
    fn, _ = ctx.apis[name]
    return await fn()


async def flow():
    # ═══════════════ 3 各拦截点记的原因码 ═══════════════
    print("\n[3 各拦截点：卡在哪一关；没人找它的 / 4.30 唤醒那一轮不记；打码]")
    ctx = FakeCtx()
    p = make(ctx, alive={"quiet_hours": ["00:00-24:00"], "quiet_at_too": True})
    await p.initialize()
    pm = p.mask
    for e in (Ev(G1, U1, "阿木木", SECRET, at=False), Ev(G1, U2, "小橙子", "小橙子来了", at=False)):
        await p.on_message(e)  # 先说两句：名字认得出来（原话里出现别人的名字也只留第一个字）
    # 免打扰（@ 它、「免打扰时被 @ 也不回」开着）
    eq = Ev(G1, U1, "阿木木", f"小橙子你在吗 {LONG} " + "很长的一句话" * 5)
    check(p._quiet_stop(eq) and eq.is_stopped() and codes(p)[:1] == ["quiet"], "免打扰拦下 @ 它的一条：记「quiet」", codes(p))
    r0 = p.trace.list()[0]
    check(r0["via"] == "at" and r0["where"] == pm.gid(G1) and r0["u"] == pm.uid(U1) and r0["who"] == "阿木木"
          and not RUN5.search(r0["text"]) and "小橙子" not in r0["text"] and len(r0["text"].rstrip("…")) <= 20 and "免打扰" in r0["why"],
          "这一行：@ 它、群#编号、人#编号（原名只在内存里）、原话打码（别人的名字只留首字、长数字换成 #）最多 20 字、写了为什么", r0)
    n0 = len(p.trace)
    eq2 = Ev(G1, U2, "小橙子", "大家好", kind="chat")
    check(p._quiet_stop(eq2) and len(p.trace) == n0, "没人找它的（别的插件 / 群聊节奏让它说的）被免打扰拦下：不记")
    wake = Ev(G1, U3, "老王头", "到点了")
    wake.event_kind = "agent_wakeup"
    check(p.note_miss(wake, "quiet") is False and len(p.trace) == n0, "4.30 的唤醒那一轮（定时任务…）：不记（不是群友说的话）")
    check(p.note_miss(Ev(G1, U3, "老王头", "说话", at=False), "quiet") is False and len(p.trace) == n0,
          "群里没 @ 它的：不记（这张表只管 @ / 私聊）")
    # 4.30：这个会话正在回、免打扰挪到入口
    p.caps = dict(p.caps, steering="any_sender")
    eb = Ev(G1, U2, "小橙子", "你还在吗")
    p.turns.begin(eb.unified_msg_origin, token=1)
    check(p._steer_gate(eb) and codes(p)[0] == "quiet_busy" and "正在回话" in p.trace.list()[0]["why"],
          "4.30 忙时在消息入口拦下（免打扰）：记「quiet_busy」，写明它正在回话", p.trace.list()[:1])
    p.turns.end(eb.unified_msg_origin, token=1)
    p.caps = dict(p.caps, steering="same_sender")
    p.config["alive"]["quiet_hours"] = []
    # 私聊收尾
    pv1 = Ev("", U1, "阿木木", "晚安")
    await p.on_waiting(pv1)
    said(pv1, "晚安好梦～")
    p.rhythm.after_sent(pv1)
    pv2 = Ev("", U1, "阿木木", "嗯嗯晚安～")
    await p.on_waiting(pv2)
    r_cl = p.trace.list()[0]
    check(pv2.is_stopped() and r_cl["code"] == "closing" and r_cl["via"] == "private" and r_cl["where"] == "私聊"
          and r_cl["stage"] == "closing" and "道别" in r_cl["why"],
          "私聊收尾守卫拦下：记「closing」（私聊、写明它已经道过别）", r_cl)
    # 省 token：有人找它也掷（「有人找它就一定回」关了）
    p.config["budget"]["never_skip_sought"] = False
    bm = p.budget
    bm.b.record(10**8, 0, 10**7, t=time.time())
    bm.b.rng = SimpleNamespace(random=lambda: 0.999)
    ebg = Ev(G2, U3, "老王头", "在吗在吗")
    check(bm.gate(ebg) and ebg.is_stopped() and codes(p)[0] == "budget_skip" and "掷骰子没过" in p.trace.list()[0]["why"],
          "省 token 掷骰子没过（@ 它的）：记「budget_skip」，理由里写概率 / 掷出几", p.trace.list()[:1])
    n1 = len(p.trace)
    ech = Ev(G2, U3, "老王头", "随便聊", at=False, kind="chat")
    bm.gate(ech)
    check(len(p.trace) == n1, "省 token 跳过的是它自己想接的（chat）：不记")
    p.config["budget"]["never_skip_sought"] = True
    # 兜底：框架报错（群里拦下，带类别）/ 私聊换成系统提示 / 插件报错
    eg = said(Ev(G1, U2, "小橙子", "帮我看看"), "Error code: 402 - Insufficient Balance")
    check(await p.guard.on_decorate(eg) and eg.is_stopped(), "兜底：余额不足的报错拦下了")
    rg = p.trace.list()[0]
    check(rg["code"] == "guard_error" and rg["cat"] == "quota" and rg["stage"] == "guard",
          "兜底拦下报错：记「guard_error」，带 B4 的报错类别", rg)
    ep = said(Ev("", U3, "老王头", "在吗"), "LLM 响应错误: Error code: 401 - invalid api key")
    await p.guard.on_decorate(ep)
    check(p.trace.list()[0]["code"] == "guard_notice" and p.trace.list()[0]["via"] == "private",
          "私聊里报错换成了一句系统提示：记「guard_notice」（私聊卡在兜底）", p.trace.list()[:1])
    epl = Ev(G2, U1, "阿木木", "@小鱼 帮我查")
    check(p.guard.on_plugin_error(epl, "astrbot_plugin_demo", "on_msg", ValueError("x")) and codes(p)[0] == "guard_plugin",
          "插件报错（群里那句「:(」没发）：记「guard_plugin」")
    # 发消息：叫停（他撤回了 / 说算了）
    es = Ev(G1, U1, "阿木木", "那算了")
    stx = {"i": 1, "sent": ["第一段"], "dropped": [], "braked": None, "halted": None, "group": True,
           "rnd": {"key": es.unified_msg_origin, "uid": U1, "name": "阿木木"}}
    p.send._halt(es, stx, ("word", "阿木木说「算了」"), "后面那段")
    rh = p.trace.list()[0]
    check(rh["code"] == "send_halt" and "剩下的不发" in rh["why"] and "已经发了 1 段" in rh["why"] and "阿木木" not in rh["why"],
          "发消息叫停：记「send_halt」（发了几段、理由里的名字打码）", rh)
    # 攒一攒：撤回 / 并到下一条（_miss 是 gather 停下这一条时调的那个）
    p.gather._miss(Ev("", U2, "小橙子", "我撤回的那句"), "gather_recall", text="")
    p.gather._miss(Ev("", U2, "小橙子", "先发一句"), "gather_merged")
    rr = p.trace.list()
    check(rr[1]["code"] == "gather_recall" and rr[1]["text"] == "" and rr[0]["code"] == "gather_merged" and rr[0]["real"] is False,
          "攒一攒：撤回的不记原话；「并到下一条一起回」记下但标成不是没回", rr[:2])
    gsrc = (d / "modules" / "gather_mod.py").read_text(encoding="utf-8")
    wait_src = gsrc.split("async def _wait(", 1)[-1].split("\n    def ", 1)[0]
    start_src = gsrc.split("def started(", 1)[-1].split("\n    def ", 1)[0]
    check('self._miss(event, "gather_recall", text="")' in wait_src
          and 'self._miss(event, "gather_merged" if verdict == "handoff" else "gather_done")' in wait_src
          and wait_src.find("event.stop_event()") < wait_src.find("self._miss(") and 'self._miss(event, "gather_late")' in start_src,
          "攒一攒停下这一条的三处（撤回 / 并到下一条或已回过 / 排队被后来那句接走）都在停下之后记一笔")
    gdsrc = (d / "modules" / "guard_mod.py").read_text(encoding="utf-8")
    check(all(f'"{c}"' in gdsrc for c in ("guard_error", "guard_notice", "guard_plugin", "guard_safety", "guard_empty", "guard_draft", "guard_dup"))
          and "self._miss(event, code, why=label, cat=cat)" in gdsrc,
          "兜底拦下的几种都记：报错 / 私聊系统提示 / 插件报错 / 内容安全 / 空回补不到 / 整条草稿 / 复读")
    # 打码：整份默认没有原名、原号、UMO；full=1 才有 raw_*
    tr = p.trace_state()
    check(not leaks(tr) and not raw_keys(tr) and all(x["who"] in ("阿*", "小*", "老*", "") for x in tr["rows"]),
          "面板那一份：名字只留首字、人 / 群只有编号，没有 5 位以上数字、没有 UMO、没有 raw_*", leaks(tr)[:5])
    tf = p.trace_state(full=True)
    rf = next((x for x in tf["rows"] if x["code"] == "quiet"), {})
    check(rf.get("raw_id") == U1 and rf.get("raw_name") == "阿木木" and rf.get("raw_gid") == G1,
          "full=1：同一条里多出 raw_id / raw_name / raw_gid（这次运行里见过的才认得出）", rf)
    check(tr["reasons"]["quiet"]["where"].startswith("本插件配置 → 总开关 · 档位 · 免打扰 →「免打扰时被 @ 也不回")
          and tr["reasons"]["budget_skip"]["where"].endswith("（先打开「显示高级项」）"),
          "每种原因写了去哪改（中文名从 _conf_schema.json 现算，高级项带「先打开「显示高级项」」）", tr["reasons"]["quiet"])
    real_now = sum(int(x["n"]) for x in p.trace.list() if x["real"])
    check(tr["today"] == real_now and p.stats.get("miss", 0) == tr["today"] and tr["cap"] == main.TR.CAP,
          "今天真没回的落盘计数（跟「今天收到几条」一样按天清零）", (tr["today"], real_now))

    # ═══════════════ 4 接口 ═══════════════
    print("\n[4 接口：state / doctor / spend / export / action；默认打码，full=1 才有 raw_*]")
    check({"state", "doctor", "spend", "action", "export"} <= set(ctx.apis) and ctx.apis["action"][1] == ("POST",)
          and all(ctx.apis[k][1] == ("GET",) for k in ("state", "doctor", "spend", "export")),
          "统一的五个接口：state / doctor / spend（GET）、action（POST）、export（GET，面板用 download）", {k: v[1] for k, v in ctx.apis.items()})
    st = await call(ctx, "state")
    sd = st.get("data") or {}
    check(st.get("status") == "ok" and sd.get("version") == main.VERSION and sd.get("astrbot") and sd["alive"].get("astrbot") == sd["astrbot"]
          and sd["alive"].get("caps_text") and "网页搜索" not in sd["alive"]["caps_text"],
          "state 顶上带插件版本和 AstrBot 版本（四.7）、能力那一行（活人感不用网页搜索，那一截去掉）",
          (sd.get("version"), sd.get("astrbot"), sd.get("alive", {}).get("caps_text")))
    check(sd["alive"]["trace"]["rows"] and sd["alive"]["tip"]["show"] is True and set(sd["alive"]["ops"]) >= {"reveal", "export"},
          "state 带着没回的那几条、「开始使用」那一行、action 认的操作")
    check(not leaks(sd) and not raw_keys(sd), "state 默认：没有 5 位以上的数字、没有测试名字、没有 UMO、没有 raw_*", leaks(sd)[:6])
    sf = p.snapshot(full=True)
    check(raw_keys(sf.get("alive", {}).get("trace")) >= {"raw_id", "raw_name", "raw_gid"} and sf["alive"]["full"] is True,
          "full=1（state?full=1）：没回的那几条带 raw_id / raw_name / raw_gid")
    check('request.query.get("full")' in (d / "main.py").read_text(encoding="utf-8").split("async def web_state", 1)[-1][:600],
          "state 读 ?full=1（统一做法四.4：只走 state?full=1 / reveal）")
    dc = await call(ctx, "doctor")
    check(dc.get("status") == "ok" and dc["data"]["items"] and not leaks(dc) and not raw_keys(dc), "doctor：体检的结构，没有号码、名字")
    # 花费页
    ctx.decision = Dec()
    p.config["rhythm"]["ask_model"] = True  # 「用哪个模型」那一格：判断在用（留空 → 先问决策模型）
    g1 = await p.spend.llm_generate("judge", provider_id="cheap", prompt="这句是在跟它说吗", daily_max=300, timeout=3, umo=eq.unified_msg_origin)
    g2 = await p.spend.ask_yes_no("judge", "这句是在跟它说吗？" * 20, daily_max=300, timeout=3)
    check(g1.ok and g2.ok and g2.route == "decision", "花费页的数据：判断走了一次选的模型、一次决策模型", (g1, g2))
    sp = await call(ctx, "spend")
    pg = sp.get("data") or {}
    rows = pg.get("rows") or []
    jm = next((r for r in rows if r["feat"] == "judge" and r["route"] == "provider"), {})
    jd = next((r for r in rows if r["feat"] == "judge" and r["route"] == "decision"), {})
    need = {"feat", "route", "name", "model", "used", "max", "tok", "usd", "d7", "d30", "fail", "trip", "after"}
    check(sp.get("status") == "ok" and [r["feat"] for r in rows if r["route"] == "provider"] == ["judge", "tail", "line", "rescue"]
          and all(need <= set(r) for r in rows),
          "花费页：四种用途各一行，每行有 用哪个模型 / 今天次数 / 上限 / token / 估算花费 / 7 天 / 30 天 / 失败 / 熔断 / 到上限以后", rows[:1])
    check(jm.get("used") == 2 and jm.get("max") == 300 and jm.get("calls") == 1 and jm["tok"] == {"in": 100, "hit": 50, "out": 20, "est": 0}
          and jm.get("usd", 0) > 0 and jm["d7"]["calls"] == 1 and jm["d30"]["usd"] >= jm["d7"]["usd"] >= jm["usd"] > 0
          and jm.get("model", "").startswith("留空 → "),
          "主行：今天 2 / 300（两路共用上限）、自己这一路 1 次；token 只算选的模型那一路（决策模型按字数估的减掉了）；钱 = 省 token 按天的账", jm)
    check(jd and jd.get("used") == 1 and jd.get("tok") is None and jd.get("usd") is None and jd.get("no_tok") == "—（只记次数，拿不到 token 数）"
          and jd["d7"]["calls"] == 1 and "共用" in jd.get("after", ""),
          "决策模型那一路单独一行：只记次数，token 和花费写「—（只记次数，拿不到 token 数）」", jd)
    check(all(r.get("after", "").startswith("到上限以后：") for r in rows if r["route"] == "provider")
          and "照常" in jm["after"] and "不含正常回话" in pg.get("head", "") and pg.get("currency", {}).get("symbol")
          and "省 token" in pg.get("note", ""),
          "每行写「到上限以后：X 不做了，Y 照常」；表上一句「今天额外花了约 …（只算活人感自己调的模型，不含正常回话）」；主回复的钱指去省 token 页",
          (pg.get("head"), jm.get("after")))
    check(not leaks(pg) and p.spend.days and importlib.import_module(f"{PKG}.modules.spend_mod").KEEP_DAYS >= 30,
          "花费页没有号码、名字；按天的「今天」留够 30 天", leaks(pg)[:4])
    p.spend.trip["line"] = time.time() + 300
    lr = next(r for r in p.spend_page()["rows"] if r["feat"] == "line")
    check(re.fullmatch(r"\d\d:\d\d", lr["trip"] or ""), "熔断中的写停到几点", lr)
    # 导出
    ex = await call(ctx, "export")
    body = getattr(ex, "body", None)
    text = body.decode("utf-8") if isinstance(body, (bytes, bytearray)) else (ex[0] if isinstance(ex, tuple) else "")
    ctype = str(getattr(ex, "media_type", "") or (ex[2].get("Content-Type") if isinstance(ex, tuple) else ""))
    check(text and "text/plain" in ctype and no_stamp(text) == no_stamp(p.export_text()),
          "GET export：纯文字 txt（面板用 bridge 的 download 下载）", ctype)
    check(f"v{main.VERSION}" in text and "AstrBot：" in text and "档位：" in text and "【体检】" in text and "【兜底拦下的报错（今天）】" in text
          and "余额不足" in text and "guard_error" in text and "budget_skip" in text and "【各模块和让路】" in text and "自动让路" in text,
          "导出带：插件 / AstrBot 版本、档位和盖住的项、模块开关和让路、体检结论、兜底报错类别和次数、没回的原因码", text[:600])
    check(not RUN5.search(text) and not any(n in text for n in NAMES) and SECRET not in text and "很长的一句话" not in text
          and "那算了" not in text and "嗯嗯" not in text and "群#" not in text and "人#" not in text and "GroupMessage" not in text,
          "导出不带任何群友原话（前 20 字也不带）、没有号码、名字、群 / 人编号", [ln for ln in text.splitlines() if RUN5.search(ln)][:3])

    # ═══════════════ 5 action ═══════════════
    print("\n[5 action：老写法照认、白名单外回一句人话、reveal / export / tip_off]")
    b1 = p.do_action({"m": "budget", "do": "reset"})
    b2 = p.do_action({"m": "budget", "do": "爆炸"})
    check(b1.get("status") == "ok" and b2.get("status") == "error" and "不认识的操作" in b2.get("message", ""),
          "老写法 m=budget do=…：照认；不认识的 do 回一句人话", b2)
    gk1 = f"{PID}:{G1}"
    p.rhythm.rh.spoke(gk1, True, time.time())
    gref = pm.gref(G1, "aiocqhttp")
    ra = p.do_action({"m": "rhythm", "op": "lurk", "gk": gk1})
    p.rhythm.rh.spoke(gk1, True, time.time())
    rb = p.do_action({"m": "rhythm", "op": "lurk", "ref": gref})
    check(ra.get("status") == "ok" and rb.get("status") == "ok", "老写法 m=rhythm op=lurk：gk 照认，ref 也认", (ra.get("message"), rb.get("message")))
    sc1 = p.do_action({"m": "alive", "op": "selfcheck"})
    sc2 = p.do_action({"m": "alive", "op": "checkup"})
    sc3 = p.do_action({"op": "checkup"})
    check(all(x.get("status") == "ok" and (x.get("data") or {}).get("alive") for x in (sc1, sc2, sc3)),
          "m=alive op=selfcheck / checkup 照认（回整份状态）；新写法 op=checkup 不带 m 也认")
    bads = [p.do_action({"op": "rm_all"}), p.do_action({"m": "alive", "op": "清空"}), p.do_action({"op": "lurk"}),
            p.do_action({}), p.do_action({"m": "什么"}), p.do_action(None), p.do_action("乱传"), p.do_action({"op": 5})]
    check(all(x.get("status") == "error" and x.get("message") and "Traceback" not in x["message"] and len(x["message"]) < 80 for x in bads)
          and "不认识的操作" in bads[0]["message"] and "刷新" in bads[0]["message"],
          "白名单外的 / 乱传的：回一句人话（不抛、不带堆栈）", [x.get("message") for x in bads])
    check({"reveal", "export", "checkup", "selfcheck", "tip_off", "lurk", "uncool"} == set(main.PANEL_OPS),
          "op 白名单：reveal / export / checkup / selfcheck / tip_off / lurk / uncool", sorted(main.PANEL_OPS))
    rv = p.do_action({"op": "reveal", "refs": [gref, "g:" + "z" * 12]})
    check(rv.get("status") == "ok" and (rv["data"].get("ids") or {}) == {gref: G1}, "reveal：发出去过的 ref 取回原号（fk.panel_reveal）", rv)
    xe = p.do_action({"op": "export"})
    check(xe.get("status") == "ok" and no_stamp(xe["data"]["text"]) == no_stamp(p.export_text()) and xe["data"]["filename"].endswith(".txt"),
          "op=export：回同一份文字（面板的文本框：iframe + http 访问时剪贴板用不了，让人自己选中复制）")
    to = p.do_action({"op": "tip_off"})
    check(to.get("status") == "ok" and p.tip_state()["show"] is False and (p.store.data.get("meta") or {}).get("panel_tip_off"),
          "「开始使用」那一行关掉：记进存档（不用浏览器存储），以后不再显示")
    msrc = (d / "main.py").read_text(encoding="utf-8")
    panel_src = "".join(msrc.split(f"def {fn}(", 1)[-1].split("\n    def ", 1)[0] for fn in
                        ("do_action", "spend_page", "export_text", "web_state", "web_spend", "web_export", "trace_state", "_tip_off"))
    check("save_config" not in panel_src and "config[" not in panel_src, "面板那几条路上没有改配置的代码（四.6：只写去哪改）")
    for k in range(120):
        p.note_miss(Ev("", str(30100 + k), "某人", f"第{k}句"), "budget_skip")
    check(len(p.trace) == main.TR.CAP, f"没回的那几条最多 {main.TR.CAP} 条，多了扔最早的", len(p.trace))

    # ═══════════════ 6 /活人感 排障 ═══════════════
    print("\n[6 /活人感 排障：只回一句去面板]")
    adm = await cmd(p, Ev("", ADMIN, "管理员", "/活人感 排障", admin=True), "排障")
    check(adm == [main.TROUBLE_REPLY] and "导出排障信息" in adm[0] and "面板" in adm[0] and not RUN5.search(adm[0]),
          "AstrBot 管理员：只回一句「去面板点「导出排障信息」」，不把信息贴出来", adm)
    own = await cmd(p, Ev(G1, U2, "小橙子", "/活人感 排障", role="owner"), "排障")
    check(own == [main.TROUBLE_REPLY], "群主在本群：也是这一句", own)
    check(await cmd(p, Ev(G1, U3, "老王头", "/活人感 排障", role="admin"), "排障") == [], "同一个群 30 秒只回一次")
    fake = await cmd(p, Ev(G2, U3, "老王头", "/活人感 排障", role="member", card="群主"), "排障")
    check(fake == [main.TROUBLE_DENY], "群名片写「群主」的普通群友：不行（只认 QQ 给的身份），回一句", fake)
    await p.terminate()

    # 总开关关着：面板照样有东西，导出写明关着
    p2 = make(FakeCtx(), alive={"enabled": False})
    s2 = p2.snapshot()
    check(s2["alive"]["trace"]["rows"] == [] and "总开关：关" in p2.export_text() and not leaks(s2),
          "总开关关着：没回的那几条是空的（面板写空状态），导出写「总开关：关」")
    await p2.terminate()


asyncio.run(flow())
ALOG.removeHandler(CAP)

# ═══════════════ 收尾 ═══════════════
print("\n[收尾：源码、文件]")
msrc = (d / "main.py").read_text(encoding="utf-8")
check(all(f'f"/{{PLUGIN_NAME}}/{x}"' in msrc for x in ("state", "action", "doctor", "spend", "export")),
      "main.py 注册了五个接口（路由都是 /插件名/xxx）")
check('importlib.import_module("astrbot.core.config.default")' in msrc and 'out["version"] = VERSION' in msrc,
      "AstrBot 版本读 astrbot.core.config.default.VERSION（两版都有，读不到退回 astrbot.__version__）")
six = [(f.relative_to(d).as_posix(), m.group(0)[:2] + "…") for f in (d / "tests" / "test_panel.py", d / "core" / "trace.py",
                                                                     d / "main.py", d / "views" / "panel" / "index.html",
                                                                     d / "modules" / "spend_mod.py")
       for m in re.finditer(r"\d{6,}", f.read_text(encoding="utf-8"))]
check(not six, "改过的文件里没有 6 位以上的连续数字", six[:5])
done()
