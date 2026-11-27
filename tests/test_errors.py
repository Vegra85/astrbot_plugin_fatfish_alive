#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B4 报错识别（alive-guard-02 / alive-ux-03）的单元测试：python tests/test_errors.py [插件目录 默认上一层]

要装 AstrBot（modules/ 一导入就要 astrbot.api）；第 5～7 节用真 main.FatfishAlive + 假 AstrBot。
  1 ERR_HEAD 新认的：「:(\\n\\n在调用插件」「:(\\n\\nAn error occurred in handler」「LLM response error:」、内容安全那句英文；
    只认开头 —— 正常聊天里提到「出现异常」「Traceback」「在调用插件」不算；老的照认
  2 认报错先问 fishkit：4.30 的 _llm_error_code（带图也算）、人格自定义的报错文案（照发、只记一笔）、ERROR_HEADS（「LLM 请求失败：」）
  3 classify_error：拿完整原文分（insufficient_quota 先于 429；401/403、402/余额、429、5xx/HTML 网关页、timeout/connection、
    404/model_not_found、内容审核、空回、插件报错、内容安全、其他）
  4 打码：先过 AstrBot 自带的 redact_sensitive_text、再过本插件的（sk- / Bearer / key= / token= / 长数字）；AstrBot 的拿不到也照样打
  5 发送前那一步：_note 存类别 + 打码原文、日志带类别；内容安全那句群里私聊都不发、不换系统提示；插件报错 block_plugin_errors 关了照发；
    10 分钟同一类 ≥ 3 次给横条（内容安全那类不给、过了 10 分钟不算、重启后照样在）；/活人感 带类别
  6 on_plugin_error：群里 stop、私聊走「回不上时说一声」、记插件名和异常类型（不记异常原文）、没唤醒的不管
  7 on_agent_done：4.30 的 run_end_reason / 4.29.4 的 role=err → 计数 + 按完整原文分类（同一轮发送前又看到报错不重复算类别）
  8 配置 / 源码：guard.block_plugin_errors、guard.no_stream 默认开；core/guard.py 不引 fishkit
号码都是编的 5 位数，名字是编的；文件里没有 6 位以上的连续数字。"""

import asyncio
import importlib
import json
import logging
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_err_root_"))
d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
PKG = d.name
sys.path.insert(0, str(d.parent))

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


main = importlib.import_module(f"{PKG}.main")
fk = main.fk
G = importlib.import_module(f"{PKG}.core.guard")
guard_mod = importlib.import_module(f"{PKG}.modules.guard_mod")
Comp = importlib.import_module("astrbot.api.message_components")

G1, G2 = "70051", "70052"
U1, U2 = "30051", "30052"
BOT = "20005"
PID = "napcat"
LONG = str(3 * 10**7 + 4321)  # 8 位的「号码」（拼出来的：源码里不出现 6 位以上的数字）
RUN5 = re.compile(r"\d{5,}")
KEY = "sk-" + "abcdefghijklmnopqrstuv"


class Ledger:
    def __init__(self):
        self.done = []

    def complete_work(self, chat_id, work_id, status="done", result_summary=""):
        self.done.append((chat_id, work_id, status, result_summary))


class FakeCtx:
    def __init__(self):
        self.apis = {}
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
        return {}

    async def get_current_chat_provider_id(self, umo=None):
        return "chat-main"

    async def llm_generate(self, **kw):
        return SimpleNamespace(role="assistant", completion_text="", usage=None, raw_completion=None)


class Ev:
    _mid = 0

    def __init__(self, gid, uid, name, text="在吗", at=True):
        Ev._mid += 1
        self._g, self._u, self._n = gid, uid, name
        self.message_str = text
        self.is_at_or_wake_command = at or not gid
        self.call_llm = False
        self._extras = {}
        self._comps = [Comp.Plain(text=text)]
        self.message_obj = SimpleNamespace(message_id=f"m{Ev._mid}", raw_message={"post_type": "message"},
                                           message_str=text, message=self._comps, self_id=BOT)
        self.unified_msg_origin = f"{PID}:GroupMessage:{gid}" if gid else f"{PID}:FriendMessage:{uid}"
        self.created_at = time.time()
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


def said(ev, *comps):
    """要发的结果：只有字的一条（comps 给了就是这几个组件）"""
    ev.set_result(SimpleNamespace(chain=list(comps)))
    return ev


def text_of(ev):
    r = ev.get_result()
    return "".join(getattr(c, "text", "") for c in (getattr(r, "chain", None) or []))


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
    c = {"alive": {"preset": "custom", "enabled": True, "quiet_hours": []}, "gather": {}, "rhythm": {}, "budget": {},
         "guard": {"rescue_daily_max": 0}, "send": {}, "compat": {}}
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    return c


def make(ctx=None, root=None, **groups):
    os.environ["ASTRBOT_ROOT"] = root or tempfile.mkdtemp(prefix="alive_err_")
    fk._HOOK_CACHE.clear()
    p = main.FatfishAlive(ctx or FakeCtx(), config(**groups))
    p.sp = False
    p._test_root = os.environ["ASTRBOT_ROOT"]
    return p


def lines_with(*keys, since=0):
    return [ln for ln in CAP.lines[since:] if all(k in ln for k in keys)]


def strings_of(o):
    """JSON 里所有的字符串（键和值；时间戳这种数不算）"""
    if isinstance(o, dict):
        for k, v in o.items():
            yield str(k)
            yield from strings_of(v)
    elif isinstance(o, (list, tuple)):
        for v in o:
            yield from strings_of(v)
    elif isinstance(o, str):
        yield o


# ═══════════════ 1 ERR_HEAD 新认的 ═══════════════
print("[1 ERR_HEAD：新认插件报错「:(」、英文报错、内容安全那句；只认开头]")
NEW = (
    ":(\n\n在调用插件 astrbot_plugin_x 的处理函数 handle 时出现异常：KeyError('a')",
    ":(\n\nAn error occurred in handler handle of plugin astrbot_plugin_x: boom",
    "LLM response error: All chat models failed: RateLimitError",
    "Your message or the model response contains inappropriate content and has been blocked.",
)
for t in NEW:
    check(G.is_error_text(t), f"认得出：{t[:28]!r}")
check(G.is_plugin_error(NEW[0]) and G.is_plugin_error(NEW[1]) and not G.is_plugin_error(NEW[2]),
      "插件报错那两种（中文 / 英文系统语言）单独认得出")
check(G.plugin_of(NEW[0]) == ("astrbot_plugin_x", "handle") and G.plugin_of(NEW[1]) == ("astrbot_plugin_x", "handle"),
      "从那句里拿出插件名、处理函数名", (G.plugin_of(NEW[0]), G.plugin_of(NEW[1])))
for t in ("我这边出现异常了，你帮我看看", "看到 Traceback 了怎么办", "在调用插件 x 的处理函数 y 时出现异常是啥意思",
          ":( 好难过", ":(在调用插件", "LLM response error 是什么意思", "你的消息包含 inappropriate content 吗",
          "LLM 响应错误是啥意思", "这句 Error occurred during AI execution 什么意思"):
    check(not G.is_error_text(t), f"正常聊天不误拦：{t[:24]!r}")
for t in ("Error occurred during AI execution. Reason: x", "LLM 响应错误: 429", "Traceback (most recent call last):\n  File",
          "Error code: 401 - {...}", "APIConnectionError: Connection error."):
    check(G.is_error_text(t), f"老的照认：{t[:26]!r}")

# ═══════════════ 2 认报错先问 fishkit ═══════════════
print("\n[2 认报错先问 fishkit：_llm_error_code、人格自定义文案、ERROR_HEADS]")
e = Ev(G1, U1, "阿木")
e.set_extra("_llm_error_code", "noProvider")
check(fk.error_reply_reason(e, "随便什么字") == "error_code:noProvider", "fk.error_reply_reason 认 4.30 的 _llm_error_code")
e2 = Ev(G1, U1, "阿木")
e2.set_extra("persona_custom_error_message", "我有点累了，等会儿再聊")
check(fk.error_reply_reason(e2, "我有点累了，等会儿再聊") == "persona_custom_error", "人格自定义的报错文案：整句对上认得出")
check(fk.error_reply_reason(Ev(G1, U1, "阿木"), "LLM 请求失败：未找到任何可用的对话模型") .startswith("core_error:")
      and not G.is_error_text("LLM 请求失败：未找到任何可用的对话模型"),
      "「LLM 请求失败：」只在 fishkit 的 ERROR_HEADS 里（本插件的 ERR_HEAD 不另写这条）")

# ═══════════════ 3 classify_error ═══════════════
print("\n[3 classify_error：拿完整原文分]")
OAI_QUOTA = ("Error occurred during AI execution.\nError Type: RateLimitError\nError Message: Error code: 429 - "
             "{'error': {'message': 'You exceeded your current quota, please check your plan and billing details.', "
             "'type': 'insufficient_quota', 'code': 'insufficient_quota'}}")
TABLE = (
    (OAI_QUOTA, "quota", "OpenAI 余额不足（返回的也是 429）：先认 insufficient_quota"),
    ("LLM 响应错误: All chat models failed: RateLimitError: Error code: 429 - Rate limit reached for model", "rate", "429 限流"),
    ("LLM 响应错误: 429", "rate", "「LLM 响应错误: 429」"),
    ("Error code: 401 - {'error': {'message': 'Incorrect API key provided'}}", "auth", "401"),
    ("All chat models failed: AuthenticationError: Authentication Fails (no such user)", "auth", "认证失败（DeepSeek）"),
    ("Error code: 403 - forbidden", "auth", "403"),
    ("Error code: 402 - {'error': {'message': 'Insufficient Balance'}}", "quota", "402 / 余额"),
    ("LLM 响应错误: 账户余额不足，请充值", "quota", "中文的余额不足"),
    ("Error code: 404 - {'error': {'message': 'The model `gpt-9` does not exist', 'code': 'model_not_found'}}", "model", "404 / model_not_found"),
    ("LLM 请求失败：未找到任何可用的对话模型（提供商）。请先在 WebUI 中配置并启用可用模型。", "model", "AstrBot 自己的「没配模型」"),
    ("Error code: 502 - <html><head><title>502 Bad Gateway</title></head></html>", "server", "5xx 网关页"),
    ("<!DOCTYPE html><html><body>cloudflare</body></html>", "server", "HTML 错误页"),
    ("Error code: 503 - Service Unavailable", "server", "503"),
    ("APIConnectionError: Connection error.", "network", "连不上"),
    ("Request timed out.", "network", "超时"),
    ("LLM 响应错误: 请求超时", "network", "中文的超时"),
    ("Error code: 400 - {'error': {'code': 'data_inspection_failed', 'message': 'Input data may contain inappropriate content.'}}",
     "filter", "服务商审核（阿里云）"),
    ("Error code: 400 - content_filter", "filter", "content_filter"),
    ("LLM 响应错误: All chat models failed: EmptyModelOutputError: OpenAI completion has no usable output", "empty", "空回"),
    (NEW[0], "plugin", "插件报错（中文）"),
    (NEW[1], "plugin", "插件报错（英文）"),
    (NEW[3], "safety", "AstrBot 的内容安全"),
    ("Error occurred during AI execution.\nError Type: ValueError\nError Message: weird", "other", "认不出 → 其他"),
    ("Error code: 400 - max_tokens 512 is too large", "other", "400 而且没别的线索 → 其他（512 不当成 5xx）"),
    ("", "other", "空的 → 其他"),
)
for t, want, label in TABLE:
    cat, why, fix = G.classify_error(t)
    check(cat == want and why.startswith(G.ERR_NAMES[want]) and fix, f"{label} → {G.ERR_NAMES[want]}", (cat, why))
longq = "Error occurred during AI execution.\nError Type: X\nError Message: " + "x" * 100 + " insufficient_quota"
check(G.classify_error(longq)[0] == "quota" and "insufficient" not in guard_mod.scrub_error(longq, 80),
      "关键的字在 80 字以后也分得出（拿完整原文分；面板只存截过的）")
check(set(G.ERR_ORDER) == set(G.ERR_KINDS) and all(len(v) == 3 and all(v) for v in G.ERR_KINDS.values()),
      "每一类都有：短名、一句话原因、去哪改", list(G.ERR_KINDS))
check(G.http_code("status: 503") == 503 and G.http_code('{"code": 401}') == 401 and G.http_code("v4.29.4") == 0
      and G.http_code("504 Gateway Timeout") == 504,
      "认状态码：「status: 503」「\"code\": 401」「504 Gateway Timeout」；版本号不算")

# ═══════════════ 4 打码 ═══════════════
print("\n[4 打码：AstrBot 自带的 + 本插件的]")
raw = (f"Error code: 401 - api_key={KEY} Authorization: Bearer abcdefghijklmnop key=zzzyyyxxxwww "
       f"token=tttsssrrr user {LONG} group {G1}")
s1 = guard_mod.scrub_error(raw, 200)
check(guard_mod.astr_redact() is not None, "这个 AstrBot 有 error_redaction.redact_sensitive_text（两版都有）")
check(KEY not in s1 and "abcdefghijklmnop" not in s1 and "zzzyyy" not in s1 and "tttsss" not in s1 and not RUN5.search(s1)
      and "[REDACTED]" not in s1 and "***" in s1,
      "打码：sk- / Bearer / key= / token= 去掉、5 位以上的数字换成 #（AstrBot 的 [REDACTED] 统一写成 ***）", s1)
saved = list(guard_mod._REDACT)
guard_mod._REDACT[:] = [None]
try:
    s2 = guard_mod.scrub_error(raw, 200)
finally:
    guard_mod._REDACT[:] = saved
check(KEY not in s2 and "abcdefghijklmnop" not in s2 and "zzzyyy" not in s2 and not RUN5.search(s2),
      "AstrBot 的拿不到：本插件的正则照样打掉", s2)
check(len(guard_mod.scrub_error("错" * 300, 80)) == 80, "截到 80 字")


async def flow():
    # ═══════════════ 5 发送前那一步 ═══════════════
    print("\n[5 发送前那一步：类别 + 打码原文、日志带类别、内容安全、插件报错、横条]")
    p = make()
    gd = p.guard
    n0 = len(CAP.lines)
    e = said(Ev(G1, U1, "阿木"), Comp.Plain(text=f"Error code: 402 - Insufficient Balance {KEY} {LONG}"))
    check(await gd.on_decorate(e) and e.is_stopped(), "群里余额不足的报错：拦下")
    rec = gd.recent[-1]
    check(rec.get("cat") == "quota" and rec["kind"] == "errors" and "余额不足" in rec["why"]
          and KEY not in rec["text"] and not RUN5.search(rec["text"]),
          "记下的：类别 quota、理由带「余额不足」、原文打过码", rec)
    ln = lines_with("[兜底]", "框架报错没发出去（余额不足）", since=n0)
    check(ln and KEY not in ln[0] and not RUN5.search(ln[0]), "日志一行带类别（打过码）", ln)
    check(gd.today()["err_cats"].get("quota") == 1 and gd.today()["errors"] == 1, "按类别计数", gd.today())
    pe = said(Ev("", U1, "阿木"), Comp.Plain(text="LLM 响应错误: Error code: 401 - invalid api key"))
    check(await gd.on_decorate(pe) and text_of(pe) == guard_mod.FAIL_NOTICE and not pe.is_stopped(),
          "私聊：换成「回不上时说一声」（照旧）", text_of(pe))
    er0 = gd.today()["errors"]
    se = said(Ev(G1, U2, "小橙"), Comp.Plain(text=NEW[3]))
    check(await gd.on_decorate(se) and se.is_stopped() and gd.today()["safety"] == 1 and gd.today()["errors"] == er0,
          "内容安全那句英文提示（群里）：不发，记 safety，不算「报错」", gd.today())
    fn0 = gd.today()["fail_notice"]
    sp_ = said(Ev("", U2, "小橙"), Comp.Plain(text=NEW[3]))
    check(await gd.on_decorate(sp_) and sp_.is_stopped() and gd.today()["fail_notice"] == fn0,
          "内容安全那句（私聊）：也不发、不换系统提示（不算回不上）")
    ce = said(Ev(G1, U1, "阿木"), Comp.Plain(text="LLM 请求失败：未找到任何可用的对话模型"), Comp.At(qq=BOT))
    ce.set_extra("_llm_error_code", "noProvider")
    check(await gd.on_decorate(ce) and ce.is_stopped() and gd.recent[-1].get("cat") == "model",
          "4.30 的 _llm_error_code：带了别的组件也认（AstrBot 自己记的），分到「模型找不到」", gd.recent[-1])
    ok_at = said(Ev(G1, U1, "阿木"), Comp.Plain(text="Error occurred during AI execution. x"), Comp.At(qq=BOT))
    check(not await gd.on_decorate(ok_at) and not ok_at.is_stopped(), "没有 _llm_error_code 时带 @ / 图的不当报错（照旧）")
    pc = Ev(G1, U1, "阿木")
    pc.set_extra("persona_custom_error_message", "我有点累了，等会儿再聊")
    said(pc, Comp.Plain(text="我有点累了，等会儿再聊"))
    check(not await gd.on_decorate(pc) and not pc.is_stopped() and text_of(pc) == "我有点累了，等会儿再聊"
          and gd.today()["persona_err"] == 1,
          "人格里自定义的报错文案（用户自己写的）：照发，只记一笔（persona_err）", gd.today())
    lr = said(Ev(G1, U1, "阿木"), Comp.Plain(text="LLM 请求失败：Provider API base was blocked"))
    check(await gd.on_decorate(lr) and lr.is_stopped(), "「LLM 请求失败：」开头（fishkit 的 ERROR_HEADS）：拦下")
    pl = said(Ev(G1, U1, "阿木"), Comp.Plain(text=NEW[0]))
    check(await gd.on_decorate(pl) and pl.is_stopped() and gd.today()["plugin_err"] == 1 and gd.recent[-1].get("cat") == "plugin",
          "插件报错那句到了发送前（没挂上 on_plugin_error 的老版本）：群里照样不发，记 plugin_err", gd.recent[-1])
    await p.terminate()
    p = make(guard={"block_plugin_errors": False})
    pl = said(Ev(G1, U1, "阿木"), Comp.Plain(text=NEW[0]))
    check(not await p.guard.on_decorate(pl) and not pl.is_stopped() and text_of(pl) == NEW[0],
          "block_plugin_errors 关了（插件作者调试）：「:(」那句照原样发")
    me = said(Ev(G1, U1, "阿木"), Comp.Plain(text="Error occurred during AI execution. boom"))
    check(await p.guard.on_decorate(me), "关的只是插件报错：模型报错照样拦")
    await p.terminate()

    # 横条
    p = make()
    gd = p.guard
    for i in range(2):
        await gd.on_decorate(said(Ev(G1, U1, "阿木"), Comp.Plain(text=OAI_QUOTA)))
    check(gd.alert() is None and p.snapshot()["guard"]["alert"] is None, "10 分钟里同一类 2 次：不出横条")
    await gd.on_decorate(said(Ev(G1, U1, "阿木"), Comp.Plain(text=OAI_QUOTA)))
    al = p.snapshot()["guard"]["alert"]
    check(al and al["cat"] == "quota" and al["n"] == 3 and al["name"] == "余额不足" and "充值" in al["fix"],
          "同一类 3 次：快照里给一条横条（类别、几次、原因、去哪改）", al)
    st = p.status_text()
    check("（余额不足 3）" in st and "注意：最近 10 分钟「余额不足」3 次" in st and not RUN5.search(st),
          "/活人感：拦下报错那一格带类别、多一行「注意」", [x for x in st.splitlines() if "兜底" in x or "注意" in x])
    snap = p.snapshot()["guard"]
    check(snap["cats"].get("quota") == 3 and snap["names"]["quota"] == "余额不足" and snap["config"]["block_plugin_errors"] is True
          and not [s for s in strings_of(snap) if RUN5.search(s)],
          "面板「兜底」：按类别的计数、中文短名、开关（字符串里没有 5 位以上的数字）", snap["cats"])
    p.store.save(force=True)
    root = p._test_root
    await p.terminate()
    p2 = make(root=root)
    check(p2.guard.alert() and p2.guard.alert()["cat"] == "quota", "重启以后横条照样在（最近几次报错落盘）")
    p2.guard.err_log.clear()
    old = int(time.time()) - guard_mod.ALERT_WIN - 30
    for _ in range(3):
        p2.guard.err_log.append((old, "rate"))
    check(p2.guard.alert() is None, "超过 10 分钟的不算")
    for _ in range(3):
        p2.guard.err_log.append((int(time.time()), "safety"))
    check(p2.guard.alert() is None, "内容安全那类（群友说了会被拦的词）不出横条")
    await p2.terminate()

    # ═══════════════ 6 on_plugin_error ═══════════════
    print("\n[6 on_plugin_error：群里 stop、私聊走「回不上时说一声」、记插件名和异常类型]")
    ctx = FakeCtx()
    led = Ledger()
    ctx.angel = SimpleNamespace(activated=True, star_cls=SimpleNamespace(angel_context=SimpleNamespace(work_ledger=led)))
    p = make(ctx)
    gd = p.guard
    ev = Ev(G1, U1, "阿木", "/x 命令")
    ev.set_extra("angelheart_work_id", "w9")
    n0 = len(CAP.lines)
    await p.on_plugin_err(ev, "astrbot_plugin_x", "handle", KeyError(f"{KEY} {LONG}"), "Traceback ...")
    rec = gd.recent[-1] if gd.recent else {}
    check(ev.is_stopped() and gd.today()["plugin_err"] == 1 and rec.get("cat") == "plugin",
          "群里：stop_event（AstrBot 两版都先看 is_stopped，就不发「:(」那句了），记 plugin_err", rec)
    check(rec.get("text") == "astrbot_plugin_x · handle：KeyError" and KEY not in json.dumps(rec, ensure_ascii=False),
          "记的是插件名、处理函数、异常类型（不记异常原文：可能带号码 / 密钥）", rec)
    ln = lines_with("[兜底]", "插件报错没发到群里", since=n0)
    check(ln and "astrbot_plugin_x" in ln[0] and "KeyError" in ln[0] and KEY not in ln[0] and not RUN5.search(ln[0]),
          "日志写了哪个插件、什么异常（没有异常原文）", ln)
    check(led.done and led.done[0][1] == "w9", "停之前替天使之心把这一轮记成结束", led.done)
    nw = Ev(G1, U2, "小橙", "随便一句", at=False)
    await p.on_plugin_err(nw, "astrbot_plugin_x", "listen", ValueError("x"), "")
    check(not nw.is_stopped() and gd.today()["plugin_err"] == 1, "没唤醒的（AstrBot 本来就不发那句）：不管")
    pv = Ev("", U1, "阿木", "/x 命令")
    await p.on_plugin_err(pv, "astrbot_plugin_x", "handle", KeyError("k"), "")
    check(not pv.is_stopped() and (pv.get_extra("alive_plugin_err") or {}).get("exc") == "KeyError",
          "私聊：不停（那句交给发送前那一步），记下插件名、异常类型", pv._extras)
    said(pv, Comp.Plain(text=":(\n\n在调用插件 astrbot_plugin_x 的处理函数 handle 时出现异常：k"))
    check(await gd.on_decorate(pv) and text_of(pv) == guard_mod.PLUGIN_NOTICE and gd.today()["plugin_err"] == 2,
          "私聊那句「:(」到了发送前：换成「回不上时说一声」（插件报错那句默认话）", text_of(pv))
    pv2 = Ev("", U1, "阿木", "/x 再来")
    await p.on_plugin_err(pv2, "astrbot_plugin_x", "handle", KeyError("k"), "")
    said(pv2, Comp.Plain(text=":(\n\n在调用插件 astrbot_plugin_x 的处理函数 handle 时出现异常：k"))
    check(await gd.on_decorate(pv2) and pv2.is_stopped(), "同一个人隔一阵才再说：这次不发")
    await p.terminate()
    p = make(guard={"block_plugin_errors": False})
    ev = Ev(G1, U1, "阿木", "/x 命令")
    await p.on_plugin_err(ev, "astrbot_plugin_x", "handle", KeyError("k"), "")
    check(not ev.is_stopped() and p.guard.today()["plugin_err"] == 0, "block_plugin_errors 关了：不管（AstrBot 照原样发）")
    await p.terminate()
    p = make(alive={"enabled": False})
    ev = Ev(G1, U1, "阿木", "/x 命令")
    await p.on_plugin_err(ev, "astrbot_plugin_x", "handle", KeyError("k"), "")
    check(not ev.is_stopped(), "总开关关着：不管")
    await p.terminate()

    # ═══════════════ 7 on_agent_done ═══════════════
    print("\n[7 on_agent_done：这一轮报错了 → 计数 + 按完整原文分类（同一轮只算一次类别）]")
    p = make()
    gd = p.guard
    ev = Ev(G1, U1, "阿木")
    rc30 = SimpleNamespace(run_end_reason="error", run_error=f"Error code: 401 - Incorrect API key provided: {KEY}")
    await p.on_agent_done(ev, rc30, SimpleNamespace(role="err", completion_text="Error occurred during AI execution."))
    check(gd.today()["agent_err"] == 1 and gd.today()["err_cats"].get("auth") == 1 and ev.get_extra("alive_run_error"),
          "4.30：run_end_reason == error → agent_err 记一次，按 run_error 分到「Key 无效」", gd.today())
    said(ev, Comp.Plain(text="Error occurred during AI execution."))
    check(await gd.on_decorate(ev) and gd.recent[-1].get("cat") == "auth" and gd.today()["err_cats"].get("auth") == 1
          and gd.today()["errors"] == 1,
          "同一轮发送前又看到那句报错：拦下，类别用 on_agent_done 拿到的完整原因，类别不重复算", gd.today()["err_cats"])
    ev2 = Ev(G1, U1, "阿木")
    r29 = SimpleNamespace(role="err", completion_text="Error occurred during AI execution.\nError Type: RateLimitError\n"
                                                      "Error Message: Error code: 429 - rate limit")
    await p.on_agent_done(ev2, SimpleNamespace(), r29)
    check(gd.today()["agent_err"] == 2 and gd.today()["err_cats"].get("rate") == 1, "4.29.4：runner 抛异常那条（role=err）→ 也记", gd.today())
    ev3 = Ev(G1, U1, "阿木")
    await p.on_agent_done(ev3, SimpleNamespace(run_end_reason="completed", run_error=None),
                          SimpleNamespace(role="assistant", completion_text="好", tools_call_name=None))
    check(gd.today()["agent_err"] == 2, "正常完成：不记")
    ev4 = Ev(G1, U1, "阿木")
    ev4.set_extra("persona_custom_error_message", "我有点累了")
    await p.on_agent_done(ev4, SimpleNamespace(run_end_reason="error", run_error="Error code: 503 - Service Unavailable"), None)
    said(ev4, Comp.Plain(text="我有点累了"))
    check(not await gd.on_decorate(ev4) and text_of(ev4) == "我有点累了" and gd.recent[-1].get("cat") == "server"
          and gd.today()["err_cats"].get("server") == 1,
          "人格自定义文案照发；那一笔的类别用 on_agent_done 拿到的原因（服务商故障），不重复算", gd.recent[-1])
    await p.terminate()
    p = make(guard={"block_errors": False})
    await p.on_agent_done(Ev(G1, U1, "阿木"), rc30, None)
    check(p.guard.today()["agent_err"] == 0, "「框架报错不发出去」关了：不记")
    await p.terminate()


asyncio.run(flow())
ALOG.removeHandler(CAP)

# ═══════════════ 8 配置 / 源码 ═══════════════
print("\n[8 配置 / 源码]")
sch = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))["guard"]["items"]
for k in ("block_plugin_errors", "no_stream"):
    v = sch.get(k) or {}
    check(v.get("type") == "bool" and v.get("default") is True and v.get("description") and 0 < len(v.get("hint", "")) <= 120
          and not re.search(r"v\d+\.\d+", v.get("hint", "") + v.get("description", "")) and "condition" not in v,
          f"guard.{k}：开关、默认开、有说明、提示 ≤ 120 字、不写版本号（兜底整组收着，组里不再分层）", v)
gsrc = (d / "core" / "guard.py").read_text(encoding="utf-8")
check(not re.search(r"^\s*(from|import)\s+(\.|\S*fishkit|\S*astrbot)", gsrc, re.M), "core/guard.py 不引 fishkit、不引 AstrBot、不加跨文件 import")
msrc = (d / "modules" / "guard_mod.py").read_text(encoding="utf-8")
check("fk.error_reply_reason(event, text)" in msrc and "is_error_text(text)" in msrc
      and msrc.find("fk.error_reply_reason(event, text)") < msrc.find('return "err_head" if is_error_text(text)'),
      "发送前先问 fishkit（_llm_error_code / 人格文案 / ERROR_HEADS），再看本插件的 ERR_HEAD")
six = [m.group(0)[:2] + "…" for m in re.finditer(r"\d{6,}", Path(__file__).read_text(encoding="utf-8"))]
check(not six, "这个文件里没有 6 位以上的连续数字", six)
done()
