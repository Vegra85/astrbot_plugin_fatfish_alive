#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B13（面板：统一骨架 + 体检页 / 花费页 / 哪里不对 + 显示完整号码 + 没回的那几条 + 导出排障信息：alive-ux-02 / alive-ux-14、
统一做法四.1～四.7）的单元测试：python tests/test_panel.py [插件目录 默认上一层]

  1 面板页（v0.7.0 统一做法十.2）：index.html 只引同目录的共用外壳 fishkit_panel.js（跟 _fishkit/panel_shell.js 逐字节一样）、
    调 FishPanel.mount；没有外网资源、没有浏览器存储；没有体检 / 花费 / 哪里不对这些页签，「最有用的那一块」= 最近没回的 @ / 私聊，
    其余是折叠块；省 token 的曲线 / 公式 / 柱状图 / 概率、接话打分默认不显示；给人看的字没有自造词；
    外壳：10～20 秒轮询、不在前台暂停、正在填东西不刷、等桥最多 5 秒、显示完整号码 5 分钟自动关；脚本括号 / 引号配对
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
  7 （v0.7.0 统一做法十一）「这一阵」op hold / unhold：先别主动说话（当成冷却、拦主动回复和 ask()、@ 照回）、临时档位（单个群盖过所有群、
    同一个群再设 = 换掉）、临时免打扰（所有群，并进 quiet_now）；只认 ref（原群号回「没有这个群」）、乱填的时长 / 种类回人话、存档里没有原群号、
    日志打码；新建一个插件实例读同一个数据目录：还在的照样在、过期的没了。面板改配置 op set_conf / conf_ack：只认白名单、按 schema 校验、
    改完马上生效、回执带撤销、被配置弹窗盖回去时 conf_overridden 列出来、审计日志；doctor 每条有 ref 的都带「去改」（白名单里的画控件、
    别的给直达地址）；群里的「/活人感 体检」多列 2 条提示（新手先做的在前）、最后一行写面板在哪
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
print("[1 面板页（v0.7.0 统一做法十.2：共用的面板外壳 fishkit_panel.js + 本插件的几块）：没有外网资源、不用浏览器存储、骨架、轮询]")
SVG_NS = "http://www.w3.org/2000/svg"  # 画图用的命名空间字符串（不是资源）
SHELL_P = d / "views" / "panel" / "fishkit_panel.js"
SHELL = SHELL_P.read_text(encoding="utf-8") if SHELL_P.is_file() else ""
BOTH = HTML + SHELL
no_ns = BOTH.replace(SVG_NS, "")
ext = re.findall(r"<(?:script|link|img|iframe|source|video|audio|embed|object)\b[^>]*\b(?:src|href|data)\s*=\s*[\"']?(?:https?:)?//", BOTH, re.I)
check(not ext and "https://" not in no_ns and "http://" not in no_ns and "@import" not in BOTH
      and not re.search(r"url\(\s*[\"']?(?:https?:)?//", BOTH) and "fetch(" not in BOTH and "XMLHttpRequest" not in BOTH
      and "WebSocket(" not in BOTH and "EventSource(" not in BOTH,
      "页面没有外网资源（脚本 / 样式 / 图片 / 字体 / 外网请求）：离线能用，也不会把管理员的 IP 发出去", ext)
check(not re.search(r"localStorage|sessionStorage|indexedDB|document\.cookie", BOTH),
      "不用浏览器存储（插件页在 sandbox iframe 里一碰就抛）：不记点开了哪块，刷新回到默认")
srcs = re.findall(r"<script\b[^>]*\bsrc\s*=\s*[\"']([^\"']+)[\"']", HTML, re.I)
check(srcs == ["fishkit_panel.js"] and SHELL and "AstrBotPluginView" in SHELL and "FishPanel.mount(" in HTML,
      "index.html 只引同目录的 fishkit_panel.js（相对路径：两个版本都按带 token 的路径发页面），调 FishPanel.mount；桥只用 AstrBotPluginView", srcs)
MASTER = d.parent / "_fishkit" / "panel_shell.js"
if MASTER.is_file():
    check(MASTER.read_bytes() == SHELL_P.read_bytes(), "fishkit_panel.js 跟 _fishkit/panel_shell.js 逐字节一样（插件里不改它）")
else:
    print("  （旁边没有 _fishkit 主副本：插件单独的仓库里正常）")
check(all(f'apiGet("{e}"' in SHELL for e in ("state", "doctor", "spend")) and 'apiPost("action"' in SHELL and "download(" in SHELL,
      "外壳用 state / doctor / spend / action 四个接口，导出走桥的 download")
check('name: "活人感"' in HTML and 'repo: "github.com/Vegra85/astrbot_plugin_fatfish_alive"' in HTML and re.search(r"poll:\s*15\b", HTML)
      and "isState" in HTML and 'endpoint: "export"' in HTML,
      "FishPanel.mount：中文名、仓库地址、15 秒轮询、action 回的是新 state 就直接画、排查用里导出排障信息（export 接口）")
check(not re.search(r"data-tab=|哪里不对|>体检<|>花费<", HTML) and "tabs:" not in HTML,
      "没有「体检 / 花费 / 哪里不对 / 攒一攒 / 群聊节奏 / 省 token」页签：只剩总览（只有总览时外壳不画页签栏）")
check('main: { title: "最近没回的 @ / 私聊（卡在哪一关）"' in HTML and "renderMiss" in HTML and "卡在「" in HTML and "只看真没回的" in HTML,
      "「最有用的那一块」= 最近没回的 @ / 私聊（卡在哪一关），能只看真没回的")
FOLDS = ('key: "groups"', 'key: "gather"', 'key: "rhythm"', 'key: "budget"', 'key: "guard"', 'key: "send"', 'key: "preset"', 'key: "modules"')
check(all(x in HTML for x in FOLDS) and "debug:" in HTML,
      "折叠块：各个群现在、等他说完再回、接话和插话、省 token、发出去前检查、分段和引用、档位盖住的几项、各块现在；排查用", [x for x in FOLDS if x not in HTML])
check(all(x in HTML for x in ("今天回了 ", " 条没回", "现在在免打扰")), "状态块第二行：今天回了几次、几条没回（免打扰时多一句）；额外调模型那一项外壳按 spend 的 brief 自己加")
check('P.fold("b:more", "看细节：各场合现在回的概率、意愿曲线和公式、每小时花了多少"' in HTML and "curveSvg(d, m)" in HTML and "hoursSvg(d, m)" in HTML,
      "省 token 的曲线 / 公式 / 每小时柱状图 / 各场合概率：默认不显示，在「省 token」折叠块里再点开「看细节」（十.7）")
check('P.fold("d:inner", "接话打分（实验功能' in HTML and "renderDebug" in HTML,
      "接话打分（实验功能）：面板那块默认不显示，收在「排查用」里再点开（十.7）")
check(all(x in HTML for x in ('m: "rhythm", op: "lurk"', 'm: "rhythm", op: "uncool"', 'm: "budget", do: "full"', 'm: "budget", do: "reset"',
                              'm: "budget", do: "reset_clear"', 'op: "export"')),
      "按钮：让一个群不再主动说话 / 清掉「聊完先歇一会儿」、火力全开 / 关掉 / 重新算 / 恢复、在页面里显示排障信息（后端白名单里的老写法照用）")
WORDS = re.compile("攒一攒|尾巴含糊|兜底|让路|没接管|观望|挑着接|收尾冷却|熔断")
vis = re.sub(r"//[^\n]*", "", HTML)  # 注释里写的不算（给人看的字没有自造词）
check(not WORDS.findall(vis.replace('"观望"', "").replace('"收尾冷却"', "")),
      "面板上给人看的字没有自造词（十.4；后端给的状态名「观望」「收尾冷却」在页面里换成「不主动说话」「聊完先歇一会儿」）", WORDS.findall(vis)[:6])
check("显示完整号码" in SHELL and "截图前记得关" in SHELL and "秒前更新" in SHELL and "号码和群名默认打码；面板只给 AstrBot 管理员看" in SHELL
      and "配置：左侧「插件」→「鱼力max · " in SHELL and "卡片底部的齿轮（插件配置）" in SHELL and "常见问题：README「常见问题」" in SHELL,
      "外壳：顶栏「显示完整号码」「x 秒前更新」、黄条、页脚那几句")
check("visibilityState" in SHELL and re.search(r"FULL_SEC\s*=\s*5\s*\*\s*60", SHELL) and re.search(r"i\s*<\s*50", SHELL)
      and re.search(r"Math\.min\(20,\s*Math\.max\(10,", SHELL) and "editing()" in SHELL and "这个页面要在 AstrBot 的插件页面里打开" in SHELL,
      "外壳：轮询夹到 10～20 秒、标签页不在前台 / 正在填东西不刷、「显示完整号码」5 分钟自动关、等桥最多 5 秒（等不到写一句人话）")
check('html[data-theme=\\"dark\\"]' in SHELL and "overflow-x:auto" in SHELL.replace(" ", "") and "var(--fp-" in HTML,
      "颜色跟 html[data-theme=\"dark\"] 走（本插件这几块也只用外壳的颜色变量）；表格外面套横向滚动")
check("navigator.clipboard" not in HTML and "al-export-show" in HTML and "textarea" in HTML,
      "导出不靠剪贴板（iframe + http 访问时用不了）：桥的 download 下载 txt，下载不了就在页面里显示、自己选中复制（外壳 1.3.0 的「复制直达地址」先试剪贴板、不行就选中让人按 Ctrl+C，那是外壳的事）")
check(not re.search(r"\d{6,}", BOTH), "页面里没有 6 位以上的连续数字")
check(HTML.count("<script") == 2 and "</html>" in HTML.strip()[-10:], "两段 <script>：一段引外壳、一段内联的本插件部分")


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
scripts.append(SHELL)  # （v0.7.0）外壳 fishkit_panel.js 也查一遍
bad_js = [(k, js_check(s)) for k, s in enumerate(scripts, 1) if js_check(s)]
check(len(scripts) == 2 and not bad_js, f"{len(scripts)} 段脚本（本插件内联的那段 + 外壳）：括号 / 引号 / 模板字符串 / 正则都配得上", bad_js)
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
check(el and el[0] == "10:31 · 私聊 · 发出去前检查 · guard_error · 类别 余额不足 · ×2" and "不是没回" in el[1]
      and not any(x in "\n".join(el) for x in ("阿木木", "群#", "人#", "秘密")),
      "导出那几行：只有时间、私聊 / @、哪一关、原因码、报错类别 —— 不带人、不带群、不带原话", el)
cl = TR.count_lines({"quiet": 3, "gather_merged": 5})
check(cl[0].startswith("等他说完再回：") and "（不是没回）" in cl[0] and "（quiet）× 3" in cl[1], "按原因数的那几行：多的在前，写哪一关、原因码", cl)
refs = [m[2] for m in TR.REASONS.values() if m[2].startswith("plugin:")]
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
    check(tr["reasons"]["quiet"]["where"] == "插件卡片上的齿轮 →「档位 · 免打扰 · 接话判断用哪个模型」→「免打扰时被 @ 也不回（默认关）」（先打开这一组的「显示高级项」）"
          and tr["reasons"]["budget_skip"]["where"].startswith("插件卡片上的齿轮 →「还要调别的」选「花钱和上限」→「有人找它就一定回")
          and tr["reasons"]["guard_error"]["where"] == "左侧「模型提供商」" and tr["reasons"]["guard_plugin"]["where"] == "数据与日志 →「日志」"
          and all(r.split(":", 1)[1] in fk.ASTR_WHERE for r in (m[2] for m in TR.REASONS.values()) if r.startswith("astrbot:")),
          "（v0.7.0 十一.1）每种原因写了去哪改（fishkit 的位置表：本插件配置写「插件卡片上的齿轮 → …」、中文名一字不差、先开哪个开关；"
          "报错指左侧「模型提供商」、插件报错指日志）",
          (tr["reasons"]["quiet"]["where"], tr["reasons"]["budget_skip"]["where"], tr["reasons"]["guard_error"]["where"]))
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
          and any("省 token" in x for x in pg.get("notes") or []) and pg.get("head") in (pg.get("notes") or []),
          "每行写「到上限以后：X 不做了，Y 照常」；表下面写「今天额外花了约 …（只算活人感自己调的模型，不含正常回话）」、主回复的钱指去「省 token」那一块",
          (pg.get("head"), jm.get("after")))
    # （v0.7.0 统一做法十.2）面板外壳要的：brief（状态块那一项）、每行 use / today_text / paused / tokens_text / d7_text / after_cap、合计「约 ¥x」
    br = pg.get("brief") or {}
    check(br.get("calls") == pg["total"]["used"] and br.get("cap") == pg["total"]["max"] and br.get("off") is False
          and str(br.get("money", "")).startswith(("¥", "<¥")) and pg.get("money", "").startswith("约 ")
          and all({"use", "today_text", "paused", "tokens_text", "d7_text", "after_cap"} <= set(r) for r in rows)
          and jm["today_text"] == "2 / 300" and jm["use"] == "接话判断" and jd["tokens_text"].startswith("—"),
          "spend 给外壳的：brief（额外调模型 n / 上限、约 ¥x）、每行用途 / 今天次数和上限 / token / 近 7 天 / 到上限以后、合计「约 ¥x」",
          (br, {k: jm.get(k) for k in ("use", "today_text", "tokens_text", "d7_text")}))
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
    check({"reveal", "export", "checkup", "selfcheck", "tip_off", "lurk", "uncool", "set_conf", "conf_ack", "hold", "unhold"} == set(main.PANEL_OPS),
          "op 白名单：reveal / export / checkup / selfcheck / tip_off / lurk / uncool + （v0.7.0）set_conf / conf_ack / hold / unhold",
          sorted(main.PANEL_OPS))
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
    conf_src = msrc.split("def _web_conf(", 1)[-1].split("\n    def ", 1)[0]
    check("save_config" not in panel_src and "config[" not in panel_src and ".save_config(" not in conf_src and "config[" not in conf_src
          and "self._confedit().set(" in conf_src,
          "面板那几条路上不直接改配置：改配置只走 fishkit.ConfEdit（白名单 CONF_PANEL、按 schema 校验，十一.3）")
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

async def flow_hold():
    # ═══════════════ 7 这一阵 / 面板改配置 / 去改 ═══════════════
    print("\n[7 「这一阵」（hold / unhold）、面板改配置（set_conf / conf_ack）、体检的「去改」（v0.7.0 统一做法十一）]")
    ctx = FakeCtx()
    p = make(ctx, rhythm={"ask_model": True})  # 接话判断在用（全新安装的默认）：体检那一条才是「没另选模型」的提示
    root_ = os.environ["ASTRBOT_ROOT"]
    await p.initialize()
    pm = p.mask
    gk1, gk2 = f"{PID}:{G1}", f"{PID}:{G2}"
    for e in (Ev(G1, U1, "阿木木", "大家好", at=False), Ev(G2, U2, "小橙子", "在吗", at=False)):
        await p.on_message(e)
    st = p.snapshot()
    seen = {x["show"]: x for x in st.get("seen") or []}
    ref1, ref2 = (seen.get(pm.gid(G1)) or {}).get("ref"), (seen.get(pm.gid(G2)) or {}).get("ref")
    check(ref1 and ref2 and ref1 == pm.gref(G1, "aiocqhttp") and not leaks(st["seen"]) and not raw_keys(st["seen"])
          and st["holds"] == {"rows": [], "n": 0} and st.get("conf_overridden") == [] and isinstance(st.get("at"), int),
          "state：见过的群（选群下拉，ref 跟「各个群」那一行同一个写法，只有编号）、holds 空的、conf_overridden、服务器时间", st.get("seen"))
    sfull = p.snapshot(full=True)
    check({x.get("raw_id") for x in sfull["seen"]} >= {gk1, gk2}, "full=1：见过的群带原来的群键（显示完整号码时用）")

    # ── 先别主动说话 ──
    n0 = len(CAP.lines)
    r = p.do_action({"op": "hold", "kind": "hush", "scope": ref1, "hours": 2})
    dd = r.get("data") or {}
    check(r.get("status") == "ok" and str(dd.get("msg", "")).startswith(f"好了：{pm.gid(G1)} 先别主动说话，到 ") and "照回" in dd.get("msg", "")
          and dd.get("undo") == {"op": "unhold", "id": "hush|" + ref1} and (dd.get("holds") or {}).get("n") == 1 and dd.get("alive"),
          "hold 先别主动说话（一个群 2 小时）：回执说到几点、@ 照回，带撤销；回的就是新的 state（外壳直接画）", dd.get("msg"))
    row = (dd.get("holds") or {}).get("rows", [{}])[0]
    check(row.get("where") == pm.gid(G1) and row.get("what") == "先别主动说话" and row.get("gk") == ref1 and row.get("left", 0) > 7000
          and not leaks(dd.get("holds")), "「现在临时生效的」那一行：群#编号、做了什么、到几点、还剩多久（没有原群号）", row)
    check(p.hush_on(gk1) and p.rhythm.rh.cooling(gk1) and not p.hush_on(gk2) and not p.rhythm.rh.cooling(gk2),
          "这个群当成冷却（群聊节奏看冷却的地方都不主动说）；别的群不受影响")
    p.rhythm.rh.uncool(gk1)
    check(p.rhythm.rh.cooling(gk1), "清掉「聊完先歇一会儿」清不掉面板设的先别主动说话")
    act = Ev(G1, U2, "小橙子", "随便聊聊", at=False)
    act.set_extra("fatfish_kind", None)
    chat = Ev(G1, U2, "小橙子", "插一句", at=True, kind="chat")
    at = Ev(G1, U2, "小橙子", "在吗")
    other = Ev(G2, U2, "小橙子", "插一句", at=True, kind="chat")
    check(p._quiet_stop(act) and act.is_stopped() and p._quiet_stop(chat) and chat.is_stopped(),
          "要叫模型之前：AstrBot 自带的主动回复（没被唤醒）、别的插件 / 群聊节奏让它说的（标了 chat）都拦下")
    check(not p._quiet_stop(at) and not at.is_stopped() and not p._quiet_stop(other), "@ 它的照回；别的群照常")
    ok_, why_ = p.ask("extra", conv=f"{PID}:GroupMessage:{G1}", where="群")
    check(ok_ is False and why_.startswith("面板设了先别主动说话（到") and p.ask("extra", conv=f"{PID}:GroupMessage:{G2}")[0] is True
          and p.ask("private", conv=f"{PID}:FriendMessage:{U1}")[0] is True,
          "别的插件问 ask()：这个群主动冒泡说不行（写到几点）；别的群、私聊照常", why_)
    check(p.quiet_now()["on"] is False, "先别主动说话不并进 quiet_now（Mario 12-01：不告诉兄弟插件）")
    logs = [ln for ln in CAP.lines[n0:] if "[这一阵]" in ln]
    check(any("面板设了「" + pm.gid(G1) + " 先别主动说话」" in ln for ln in logs) and not any(G1 in ln for ln in CAP.lines[n0:]),
          "日志记一行 [这一阵]（打码：只有群#编号，没有原群号）", logs[:3])

    # ── 只认 ref、乱填的回人话 ──
    bad = [p.do_action({"op": "hold", "kind": "hush", "scope": gk1, "hours": 1}),
           p.do_action({"op": "hold", "kind": "hush", "scope": G1, "hours": 1}),
           p.do_action({"op": "hold", "kind": "hush", "scope": "g:" + "z" * 12, "hours": 1})]
    check(all(x.get("status") == "error" and "没有这个群" in x.get("message", "") for x in bad),
          "原群号、「平台:群号」、编的 ref：一律回「没有这个群」（面板只认 ref）", [x.get("message") for x in bad])
    b2 = [p.do_action({"op": "hold", "kind": "nuke", "scope": "*", "hours": 1}), p.do_action({"op": "hold", "kind": "hush", "scope": "*"}),
          p.do_action({"op": "hold", "kind": "hush", "scope": "*", "hours": "两小时"}),
          p.do_action({"op": "hold", "kind": "preset", "scope": "*", "hours": 1, "preset": "default"}),
          p.do_action({"op": "unhold", "id": "x"}), p.do_action({"op": "unhold"})]
    check(all(x.get("status") == "error" and x.get("message") and len(x["message"]) < 80 for x in b2)
          and "不认识" in b2[0]["message"] and "要选多久" in b2[1]["message"] and "时长看不懂" in b2[2]["message"]
          and "「安静」「话多」" in b2[3]["message"],
          "乱填的：不认识的种类、没选时长、时长看不懂、临时档位只有安静 / 话多、撤销认不出那一条 —— 都回一句人话", [x.get("message") for x in b2])
    lg = p.do_action({"op": "hold", "kind": "hush", "scope": ref2, "hours": 500})
    check(lg.get("status") == "ok" and "按最长 72 小时截了" in lg["data"]["msg"], "时长超过 72 小时：按最长截（回执写明）", lg.get("data", {}).get("msg"))
    p.do_action({"op": "unhold", "id": "hush|" + ref2})

    # ── 临时档位 ──
    r = p.do_action({"op": "hold", "kind": "preset", "scope": ref1, "hours": 1, "preset": "quiet"})
    check(r.get("status") == "ok" and p.temp_preset_of(gk1) == "quiet" and p.temp_preset_of(gk2) is None and "临时按「安静」档" in r["data"]["msg"],
          "hold 临时档位（这个群「安静」1 小时）：只这个群", r.get("data", {}).get("msg"))
    with p.preset_scope(gk1):
        q1 = (p.rhythm.conf("reply_prob"), p.rhythm.conf("max_turns"), p.preset_here())
    with p.preset_scope(gk2):
        q2 = (p.rhythm.conf("reply_prob"), p.preset_here())
    check(q1 == (0.1, 3, "quiet") and q2 == (0.3, "custom") and p.rhythm.conf("reply_prob") == 0.3,
          "这个群那一段里档位管的项按「安静」（配置是「自定义」也照样盖），跟着档位的开关看 preset_here；别的群、外面照配置", (q1, q2))
    r = p.do_action({"op": "hold", "kind": "preset", "scope": ref1, "hours": 1, "preset": "chatty"})
    check(r.get("status") == "ok" and "换掉了原来那条" in r["data"]["msg"] and p.temp_preset_of(gk1) == "chatty"
          and sum(1 for x in r["data"]["holds"]["rows"] if x["kind"] == "preset") == 1,
          "同一个群设了安静再设话多 = 换掉（不并存）", r.get("data", {}).get("msg"))
    p.do_action({"op": "hold", "kind": "preset", "scope": "*", "hours": 1, "preset": "quiet"})
    check(p.temp_preset_of(gk1) == "chatty" and p.temp_preset_of(gk2) == "quiet", "所有群「安静」+ 这个群「话多」：单个群的盖过所有群那条，别的群按所有群")
    ev2 = Ev(G2, U2, "小橙子", "在吗")
    check(p.temp_preset_of_event(ev2) == "quiet" and p.temp_preset_of_event(Ev("", U2, "小橙子", "在吗")) is None, "私聊没有临时档位")

    # ── 临时免打扰 ──
    r = p.do_action({"op": "hold", "kind": "dnd", "scope": ref1, "hours": 1})
    q = p.quiet_now()
    check(r.get("status") == "ok" and r["data"]["msg"].startswith("好了：所有群免打扰，到 ") and "照回" in r["data"]["msg"]
          and q["on"] and q.get("temp") and q["span"].startswith("临时到 "),
          "hold 免打扰：一律所有群（带的范围不看），quiet_now 当成在免打扰时段里", (r.get("data", {}).get("msg"), q.get("span")))
    e3 = Ev(G2, U3, "老王头", "插一句", at=True, kind="chat")
    check(p._quiet_stop(e3) and not p._quiet_stop(Ev(G2, U3, "老王头", "在吗")), "免打扰：群里没人找它的拦，@ 照回（「免打扰时被 @ 也不回」关着）")
    stx = p.status_text()
    check(stx.splitlines()[1].startswith("临时 ") and "（面板「这一阵」里能撤销）" in stx and "面板设的" in stx and not RUN5.search(stx),
          "/活人感 第一行下面写现在的临时设置；免打扰那一行写明是面板设的", stx.splitlines()[:2])
    res = p.run_checkup()
    tm = [x for x in res["items"] if x["id"] == "alive.temp"]
    check(tm and tm[0]["status"] == "info" and tm[0]["ref"] == "panel:", "体检：有临时设置时一条提示「这一阵有临时设置」（不亮状态条）", tm)

    # ── 存档里没有原群号；新建一个实例读同一个数据目录：还在的在、过期的没了 ──
    p.holds.add("hush", "*", hours=1, now=time.time() - 3 * 3600, show="所有群")  # 早就过期的一条
    p.store.save(force=True)
    hs = json.dumps(p.store.data.get("holds"), ensure_ascii=False)
    check(G1 not in hs and G2 not in hs and ref1 in hs, "存档 holds 一节：群键是 ref，没有原群号", hs[:200])
    n_before = p.holds.view()["n"]
    await p.terminate()
    os.environ["ASTRBOT_ROOT"] = root_
    fk._HOOK_CACHE.clear()
    p2 = main.FatfishAlive(FakeCtx(), config(rhythm={"ask_model": True}))
    p2.sp = False
    v2 = p2.holds.view()
    check(v2["n"] == n_before and p2.hush_on(gk1) and p2.rhythm.rh.cooling(gk1) and p2.temp_preset_of(gk1) == "chatty"
          and p2.quiet_now()["on"] and not any(x["id"] == "hush|*" for x in v2["rows"]),
          "新建一个插件实例读同一个数据目录（跟重启 / 重载一样）：先别主动说话、临时档位、免打扰都还在（群聊节奏照样当成冷却）；"
          "过期的那条没了", v2)
    check({x["show"] for x in p2.seen.view()} >= {pm.gid(G1), pm.gid(G2)}, "见过的群也还在（重启以后选群下拉不是空的）")
    r = p2.do_action({"op": "unhold", "id": "dnd|*"})
    check(r.get("status") == "ok" and r["data"]["msg"].startswith("撤销了：所有群免打扰（原来到") and not p2.quiet_now()["on"],
          "unhold：撤销以后恢复（quiet_now 不在免打扰了）", r.get("data", {}).get("msg"))
    r = p2.do_action({"op": "unhold", "id": "dnd|*"})
    check(r.get("status") == "ok" and "已经没了" in r["data"]["msg"], "撤过的再撤：照实说「那一条已经没了」")

    # ── 面板改配置 ──
    p = p2
    n0 = len(CAP.lines)
    r = p.do_action({"op": "set_conf", "key": "rhythm.judge_daily_max", "value": 50})
    dd = r.get("data") or {}
    check(r.get("status") == "ok" and dd.get("msg", "").startswith("改好了：「接话：每天最多让模型判断几次」300 → 50，马上生效（不用重载插件）")
          and dd.get("undo") == {"op": "set_conf", "key": "rhythm.judge_daily_max", "value": 300}
          and p.config["rhythm"]["judge_daily_max"] == 50 and p.spend.limit_of("judge") == 50 and dd.get("alive"),
          "set_conf（白名单里的每天上限）：改好了、马上生效（账本读到新值）、回执带撤销、回新的 state", dd.get("msg"))
    check(any("面板里改了配置「接话：每天最多让模型判断几次」：300 → 50" in ln for ln in CAP.lines[n0:]), "审计：日志记一行改了什么、原来是什么")
    p.config["rhythm"]["judge_daily_max"] = 300  # 配置弹窗先开着、后来点了保存：把面板改的盖回去
    ov = p.snapshot().get("conf_overridden") or []
    check(ov and ov[0]["key"] == "rhythm.judge_daily_max" and ov[0]["want"] == 50 and ov[0]["now"] == 300,
          "被配置弹窗盖回去：state.conf_overridden 列出来（外壳顶上挂「再改一次 / 知道了」）", ov)
    r = p.do_action({"op": "conf_ack", "key": "rhythm.judge_daily_max"})
    check(r.get("status") == "ok" and not r["data"].get("conf_overridden"), "conf_ack（知道了）：不再提示")
    bad_ack = [p.do_action({"op": "conf_ack", "key": "rhythm.groups"}), p.do_action({"op": "conf_ack"})]
    check(all(x.get("status") == "error" and "不认识这一项" in x.get("message", "") for x in bad_ack),
          "conf_ack 出错的：白名单外的项、没给项 → 回一句人话、什么都不动", bad_ack)
    good = [p.do_action({"op": "set_conf", "key": "alive.judge_provider_id", "value": "cheap"}),
            p.do_action({"op": "set_conf", "key": "compat.auto_yield", "value": False}),
            p.do_action({"op": "set_conf", "key": "alive.judge_provider_id", "value": ""})]
    check(all(x.get("status") == "ok" for x in good) and p.config["compat"]["auto_yield"] is False and p.config["alive"]["judge_provider_id"] == "",
          "选模型（现有的模型 / 留空）、体检指着的开关：都能改", [x.get("message") for x in good])
    bad = [p.do_action({"op": "set_conf", "key": "rhythm.groups", "value": ["1"]}),
           p.do_action({"op": "set_conf", "key": "budget.half_usd", "value": 0.1}),
           p.do_action({"op": "set_conf", "key": "gather.tail_use_chat_model", "value": True}),
           p.do_action({"op": "set_conf", "key": "alive.preset", "value": "quiet"}),
           p.do_action({"op": "set_conf", "key": "rhythm.judge_daily_max", "value": 99999}),
           p.do_action({"op": "set_conf", "key": "alive.enabled", "value": "yes"}),
           p.do_action({"op": "set_conf", "key": "alive.judge_provider_id", "value": "nope-model"})]
    check(all(x.get("status") == "error" and x.get("message") and len(x["message"]) < 80 for x in bad)
          and all("不能在面板里改" in x["message"] for x in bad[:4]) and "0～9999" in bad[4]["message"]
          and "开或关" in bad[5]["message"] and "找不到模型" in bad[6]["message"]
          and p.config["rhythm"]["judge_daily_max"] == 300 and p.config["alive"]["enabled"] is True,
          "白名单外的（名单、档位管的数、默认关的花钱开关、档位下拉）不改；越界、类型不对、模型不存在：回一句人话，配置不动",
          [x.get("message") for x in bad])

    # ── 体检的「去改」 ──
    dc = p.doctor_data(max_age=0)
    items = dc.get("items") or []
    noref = [x["id"] for x in items if x.get("ref") and not x.get("go")]
    mj = next((x for x in items if x["id"] == "model.judge"), {})
    cz = next((x for x in items if x["id"] == "core.yield"), {})
    check(items and not noref, "doctor：每一条有 ref 的都带 go（「去改」）", noref)
    check(mj.get("status") == "info" and mj.get("first") and (mj.get("go") or {}).get("kind") == "conf"
          and mj["go"].get("special") == "select_provider" and mj["go"].get("key") == "alive.judge_provider_id" and "models" in dc,
          "全新安装：「接话判断没另选模型」是提示、标「新手先做」，go 画选模型的下拉（doctor 带 models）", (mj.get("title"), mj.get("go")))
    links = [x for x in items if (x.get("go") or {}).get("kind") == "link"]
    check(links and all(x["go"].get("hash") or x["go"].get("nav") for x in links)
          and any(x["go"].get("hash") == "/extension?open_config=astrbot_plugin_fatfish_alive" for x in items if (x.get("go") or {}).get("kind") in ("conf", "link")),
          "别的给直达地址 + 点法（本插件的配置复制 #/extension?open_config=<插件目录名>，两版都会直接弹出配置弹窗）", links[:1])
    check(not leaks({k: v for k, v in dc.items() if k != "models"}), "doctor 加了「去改」以后照样没有号码、名字", leaks(dc)[:3])
    p.config["compat"]["auto_yield"] = True

    # ── 群里的「/活人感 体检」 ──
    own = await cmd(p, Ev(G1, U2, "小橙子", "/活人感 体检", role="owner"), "体检")
    t = own[0] if own else ""
    lines_ = t.splitlines()
    check(t and "（新手先做）" in t and lines_[-1] == "面板：WebUI 左侧「扩展功能」→「活人感面板」（最上面点开「体检明细」）"
          and lines_[-2] == "只读，没改任何设置；要改的请 AstrBot 管理员在 WebUI 里改。" and "【提示】" in t and not RUN5.search(t),
          "群里的「/活人感 体检」：要处理 / 建议照列，再加最要紧的 2 条提示（新手先做的在前），最后两行：只读、面板在哪", lines_[-4:])
    await p.terminate()


asyncio.run(flow_hold())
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
