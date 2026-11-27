#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""复查（兜底 / 发消息这一支）修掉的问题的单元测试：python tests/test_fix_guard.py [插件目录 默认上一层]

  M4 思考里写了 ``` 时整条回复被当成思考删光：思考标签配对不受代码块影响；句中 ``` 不把孤儿 </think> 藏起来；老的「代码块 / 引号里的不动」照旧；
     很多对标签也不慢；发送前那一步照发正文、不补调
  M3 模型已经用 send_message_to_user 发过一模一样的一句：自己分段不切（tool_same）、群里按字数切也不切 → AstrBot 发送那一步对得上、跳过，
     只发一遍；没发过的照样切
  M5 补调回来的话、草稿行里的群友名字：日志、面板「兜底（今天）」、snapshot 出口都只留第一个字；老存档里的出口也打；日志预览 ≤ 20 字
  S3 关了「空回复救援」：复读那条不补调（群里不发、私聊照发）
  S4 群里没人找她的那一轮：只剩思考 / 整条草稿 / 什么都没回 → 当她选了不说，不补调；有人找她的照旧补
  S13 流式已经发完的结果（STREAMING_FINISH）：不拦、不洗、不补调，只记数
  S14 别的插件在我们之前存的回复快照（fk.snapshot_reply_text）是没洗的：洗完刷成洗过的；after_sent 不读快照
  S19 「加油！加油！加油！」「冲！冲！冲！」不折；「我也是！×3」照折
  N1 框架报「空输出」后补调回来的那句也洗、群里也按字数切
  N3 停掉的那一轮改不成记录不算「记录没改成」；最后一条不是回话（模型这次没留下话）→ 不算改不成
  N4 同一事件 tool_done 只记一次
  N8 自己分段第一段就发不出去、整条交回：段号、引用恢复成发之前的样子（交回的那条照样挂引用）
  N9 图比上限多：挨着的图并成一条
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

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_fg_root_"))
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
SD = importlib.import_module(f"{PKG}.core.send")
guard_mod = importlib.import_module(f"{PKG}.modules.guard_mod")
sm = importlib.import_module(f"{PKG}.modules.send_mod")
Comp = importlib.import_module("astrbot.api.message_components")
MER_MOD = importlib.import_module("astrbot.core.message.message_event_result")
MER, RCT = MER_MOD.MessageEventResult, MER_MOD.ResultContentType

G1, G2 = "70091", "70092"
U1, U2, U3 = "30091", "30092", "30093"
BOT = "20009"
PID = "napcat"
RUN5 = re.compile(r"\d{5,}")
SENT_KEY = "_send_message_to_user_current_session_plain_texts"  # AstrBot 记工具发到当前会话的字（两版 message_tools.py）

sm.light_delay = lambda i, seg, lead=0.0, uniform=None: 0.0  # 测试里不真等（轻节奏在 test_split 测过）
sm.pic_delay = lambda i, uniform=None: 0.0


# ═══════════════ 纯函数 ═══════════════
print("[M4 思考里写了 ``` / ` 也照样配对（不再整条删光）]")
CASES = (
    ("<reasoning>他要代码，用 ``` 包</reasoning>好的：用 print(1) 就行", "好的：用 print(1) 就行", "复查给的复现串"),
    ('<think type="x">他要代码，用 ``` 包</think>好的：用 print(1) 就行', "好的：用 print(1) 就行", "带属性的开标签"),
    ("<think>用户要代码，我用 ``` 包起来</think>好的，代码如下：\n```python\nprint(1)\n```",
     "好的，代码如下：\n```python\nprint(1)\n```", "思考里有 ```、正文里也有代码块：代码块原样留着"),
    ("<think>他问 `x 是什么</think>x 是变量", "x 是变量", "思考里有落单的 `"),
    ("<think>a ``` b</think>正文一<think>c ``` d</think>正文二", "正文一正文二", "两段思考都带 ```"),
    ("想了很久，用户的意思是让我用 ``` 写代码块，那我照做吧。</think>\n```\ncode\n```", "```\ncode\n```",
     "开标签被吞了、思考里有句中的 ```：孤儿 </think> 不被藏进代码块"),
)
for t, want, why in CASES:
    got = G.strip_think(t)
    check(got == want and G.has_think(t) and not G.think_only(t), f"{why}：→ {want[:16]!r}", got)
for t, why in (
    ("代码：\n```\n<think>x</think>\n```\n好", "行首的 ``` 代码块里"),
    ("代码：\n```\n他说完了</think>\n```\n好", "行首的 ``` 代码块里只有闭合标签"),
    ("用 `<think>` 包起来", "行内代码里"),
    ("他说「</think>」是啥", "「」引号里"),
    ('写成 "<reasoning>" 就行', "英文引号里"),
):
    check(G.strip_think(t) == t.strip() and not G.has_think(t), f"照旧不动：{why}", G.strip_think(t))
check(G.strip_think("你好<reasoning>没闭合的推理 ``` 还有") == "你好", "没闭合的开标签（里面有 ```）：从它到结尾都去")
check(G.drop_think("<reasoning>是不是 ``` 这样</reasoning>是") == "是", "drop_think（判断类）也一样")
t0 = time.time()
big = "<think>想 ``` 想</think>说。" * 400
out = G.strip_think(big)
check(time.time() - t0 < 2.0 and "think" not in out[:200], f"几百对标签：不慢（{time.time() - t0:.2f} 秒）、前面的都去了")

print("\n[S19 刷屏折叠：喊口号的短句不折]")
check(G.collapse_repeats("加油！加油！加油！") == ("加油！加油！加油！", 0) and G.collapse_repeats("冲！冲！冲！") == ("冲！冲！冲！", 0),
      "「加油！加油！加油！」「冲！冲！冲！」：不折", (G.collapse_repeats("加油！加油！加油！"), G.collapse_repeats("冲！冲！冲！")))
check(G.collapse_repeats("我也是！我也是！我也是！") == ("我也是！", 1) and G.collapse_repeats("哈哈哈哈。哈哈哈哈。哈哈哈哈。")[1] == 1,
      "三个字以上的整句连着刷：照折（老规矩不变）")

print("\n[N9 图比上限多：挨着的图并成一条]")
I1, I2, I3, I4 = (("image", f"IMG{k}") for k in range(1, 5))
s = SD.split_reply([("text", "好的"), I1, I2, I3, I4], 3)
check(len(s) == 2 and s[0] == [("text", "好的")] and s[1] == [I1, I2, I3, I4], "一句话 + 4 张图、最多 3 条：4 张图并成一条（共 2 条）", s)
s = SD.split_reply([("text", "这个表情包送给你，看看喜不喜欢。"), I1, ("text", "我觉得挺可爱的")], 3)
check(len(s) == 3 and s[1] == [I1], "没超上限：图照旧单独一条", s)
s = SD.split_reply([("text", "看图"), I1, I2], 3)
check(s == [[("text", "看图")], [I1], [I2]], "正好到上限：不并", s)


# ═══════════════ 真插件 + 假 AstrBot ═══════════════
class FakeCtx:
    def __init__(self, conf=None):
        self.apis, self.calls, self.answer, self.sent = {}, [], {}, []
        self.persona_manager = SimpleNamespace(get_default_persona_v3=self._persona)
        self.conf = conf or {}
        self.tts = None

    async def _persona(self, umo=None):
        return {"prompt": "你是小鱼"}

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis[route.rsplit("/", 1)[-1]] = fn

    def get_all_stars(self):
        return []

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return self.conf

    async def get_current_chat_provider_id(self, umo=None):
        return "chat-main"

    def get_provider_by_id(self, pid):
        return SimpleNamespace(id=pid) if pid == "chat-main" else None

    async def get_using_tts_provider_async(self, umo=None):
        return self.tts

    async def llm_generate(self, **kw):
        self.calls.append(dict(kw))
        ans = self.answer.get("chat-main", "补救：好的")
        return SimpleNamespace(role="assistant", completion_text=ans, usage=None, raw_completion=None)

    async def send_message(self, umo, chain):
        self.sent.append((umo, chain))
        return True


class Ev:
    _mid = 0

    def __init__(self, gid, uid, name, text="在吗", at=True):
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
        self.fail = None  # (组件) → 要抛的异常 / None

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
        chain = list(getattr(message, "chain", None) or [])
        exc = self.fail(chain) if self.fail else None
        if exc is not None:
            raise exc
        self.sent.append(chain)


def P(text):
    return Comp.Plain(text=text)


def llm_res(*comps):
    return MER(chain=[P(c) if isinstance(c, str) else c for c in comps], result_content_type=RCT.LLM_RESULT)


def gen_res(*comps):
    return MER(chain=[P(c) if isinstance(c, str) else c for c in comps])


def said(ev, res):
    ev.set_result(res)
    return ev


def text_of(ev):
    r = ev.get_result()
    return "".join(getattr(c, "text", "") for c in (getattr(r, "chain", None) or []))


def texts(chain):
    return "".join(c.text for c in chain if isinstance(c, Comp.Plain))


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


def make(ctx=None, **groups):
    c = {"alive": {"preset": "custom", "enabled": True, "quiet_hours": []}, "gather": {}, "rhythm": {}, "budget": {"enable": False},
         "guard": {"rescue_cooldown_sec": 0}, "send": {"self_split": False}, "compat": {}}
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    os.environ["ASTRBOT_ROOT"] = tempfile.mkdtemp(prefix="alive_fg_")
    fk._HOOK_CACHE.clear()
    p = main.FatfishAlive(ctx or FakeCtx(), c)
    p.sp = False
    return p


def member(p, gid, name, text="在吗"):
    """群聊节奏记的最近群聊里加一个说过话的群友（打码认名字靠它）"""
    p.shared.recent[f"{PID}:{gid}"].append({"role": "user", "name": name, "text": text, "ts": time.time()})


async def astr_respond(p, ev):
    """AstrBot 在发送前钩子之后做的（两版 respond/stage.py:213-235）：结果的字跟工具发过的一样、链里只有 Plain / Reply / At → 不发；
    不然 event.send(整条) → after_message_sent"""
    res = ev.get_result()
    if res is None or not res.chain or ev.is_stopped():
        return False
    plain = " ".join(c.text for c in res.chain if isinstance(c, Comp.Plain)).strip()
    sent = ev.get_extra(SENT_KEY, []) or []
    if plain and plain in sent and all(isinstance(c, (Comp.Plain, Comp.Reply, Comp.At)) for c in res.chain):
        return False
    try:
        await ev.send(res.derive(list(res.chain)))
    except Exception as e:  # noqa: BLE001  AstrBot 只打日志
        ev.set_extra("_test_send_error", e)
    await p.after_sent_first(ev)
    return True


async def round_(p, ev, res):
    ev.set_result(res)
    await p.on_decorate(ev)
    await p.on_decorate_last(ev)
    await astr_respond(p, ev)
    return ev.get_result()


def rescue_calls(ctx):
    return [c for c in ctx.calls if "上一次没有给出正文" in str(c.get("system_prompt", "")) or "上一条已经发过" in str(c.get("system_prompt", ""))]


LONG = "今天天气真不错啊，我们一起去公园散步吧。顺便买点吃的回来好不好？你觉得怎么样呢，我觉得挺好的。"


async def flow():
    # ═══════════════ M4 发送前那一步 ═══════════════
    print("\n[M4 发送前那一步：思考里有 ``` 的那条照发正文、不补调]")
    ctx = FakeCtx()
    p = make(ctx)
    e = said(Ev(G1, U1, "阿木"), llm_res("<reasoning>他要代码，用 ``` 包</reasoning>好的：用 print(1) 就行"))
    blocked = await p.guard.on_decorate(e)
    check(not blocked and text_of(e) == "好的：用 print(1) 就行" and not ctx.calls and not e.is_stopped(),
          "发出去的是正文（以前整条当思考删光、再补调一次）", (blocked, text_of(e), len(ctx.calls)))
    await p.terminate()

    # ═══════════════ M3 工具发过同一句 ═══════════════
    print("\n[M3 工具已经发过一模一样的一句：自己分段不切、按字数也不切，只发一遍]")
    p = make(FakeCtx(), send={"self_split": True, "quote_mode": "off", "trim_period": False})
    ev = Ev(G1, U1, "阿木", "小鱼出去玩吗")
    ev.set_extra(SENT_KEY, [LONG])  # 模型这一轮已经用 send_message_to_user 发过这句（AstrBot 记的是 strip 过的）
    n0 = len(CAP.lines)
    await round_(p, ev, llm_res(LONG))
    check(ev.sent == [] and texts(ev.get_result().chain) == LONG, "工具发过一样的：不切 → AstrBot 发送那一步对得上、跳过（这一条一段都不再发）",
          [texts(x) for x in ev.sent])
    check(p.send.daily.today()["split_skip"] == 1 and any(sm.SKIP_WHY["tool_same"][:12] in x for x in CAP.lines[n0:]),
          "不接管记一笔 split_skip，日志说原因（tool_same）", p.send.daily.today().get("split_skip"))
    ev2 = Ev(G1, U1, "阿木", "小鱼出去玩吗")
    await round_(p, ev2, llm_res(LONG))
    check(len(ev2.sent) >= 2 and "".join(texts(x) for x in ev2.sent) == LONG, "没用工具发过：照样切成几条", [texts(x) for x in ev2.sent])
    ev3 = Ev(G1, U1, "阿木", "小鱼出去玩吗")
    ev3.set_extra(SENT_KEY, [LONG])
    await round_(p, ev3, llm_res(LONG, Comp.Image(file="https://example.com/a.png")))
    check(len(ev3.sent) >= 2, "带图的（AstrBot 不比，照发）：照样切", [texts(x) for x in ev3.sent])
    check(guard_mod.tool_same(ev, llm_res(LONG)) and not guard_mod.tool_same(ev, llm_res(LONG + "！"))
          and guard_mod.tool_same(ev, llm_res(LONG[:20], LONG[20:])) is False and guard_mod.tool_same(ev, llm_res("  " + LONG + "\n")),
          "tool_same 照 AstrBot 的比法：Plain 之间空格拼、strip 后整句一样才算")
    await p.terminate()
    p = make(FakeCtx(), guard={"group_max_chars": 20})
    ev = said(Ev(G1, U1, "阿木"), llm_res(LONG))
    ev.set_extra(SENT_KEY, [LONG])
    await p.guard.on_decorate(ev)
    check(text_of(ev) == LONG and not p.guard.today().get("capped"), "群里按字数切（group_max_chars）：工具发过同一句也不切", text_of(ev))
    ev = said(Ev(G1, U1, "阿木"), llm_res(LONG))
    await p.guard.on_decorate(ev)
    check(len(text_of(ev)) <= 20 and p.guard.today().get("capped") == 1, "没用工具发过：照切", text_of(ev))
    await p.terminate()

    # ═══════════════ M5 名字打码 ═══════════════
    print("\n[M5 补调回来的话、草稿行里的群友名字：日志 / 面板 / snapshot 都只留第一个字]")
    ctx = FakeCtx()
    p = make(ctx)
    gd = p.guard
    member(p, G1, "小橙子")
    member(p, G2, "阿珍珍")
    NAMES = ("小橙子", "阿木木", "阿珍珍", "橙子", "木木", "珍珍")
    ctx.answer["chat-main"] = "小橙子说她明天来，阿木木和阿珍珍也一起去吃火锅吧"
    n0 = len(CAP.lines)
    e = said(Ev(G1, U1, "阿木木"), llm_res("<think>只想了没说</think>"))
    await gd.on_decorate(e)
    check(text_of(e) == ctx.answer["chat-main"], "补调回来的那句原样发（只在记录 / 日志 / 面板里打码）", text_of(e))
    recs = json.dumps(list(gd.recent), ensure_ascii=False)
    logs = "\n".join(CAP.lines[n0:])
    check(not any(x in recs for x in NAMES) and "小*" in recs, "面板「兜底（今天）」记的补调那句：名字只留第一个字", list(gd.recent)[-1:])
    check(not any(x in logs for x in NAMES), "日志里补调那句：名字只留第一个字", [x for x in CAP.lines[n0:] if "补调" in x])
    rescued = [x for x in CAP.lines[n0:] if "补调了一次模型 →" in x]
    check(rescued and len(rescued[0].split("→", 1)[1].strip().strip("'\"")) <= 21, "日志预览 ≤ 20 字", rescued)
    n0 = len(CAP.lines)
    ctx.answer["chat-main"] = "好的我们下午去"
    e = said(Ev(G1, U2, "阿珍珍"), llm_res("Question: 小橙子 asks whether we will go there this afternoon\n"))
    await gd.on_decorate(e)
    recs = json.dumps(list(gd.recent), ensure_ascii=False)
    logs = "\n".join(CAP.lines[n0:])
    check(text_of(e) == "好的我们下午去" and not any(x in recs for x in NAMES) and not any(x in logs for x in NAMES),
          "整条草稿（草稿行里有群友名字）：面板 / 日志里的草稿行打过码", [x for x in CAP.lines[n0:] if "草稿" in x])
    e = said(Ev(G1, U2, "阿珍珍"), llm_res("Question: 小橙子 asks whether we will go there\n好的下午去"))
    n0 = len(CAP.lines)
    await gd.on_decorate(e)
    check(text_of(e) == "好的下午去" and not any(x in "\n".join(CAP.lines[n0:]) for x in NAMES),
          "开头的草稿行去掉：日志里那几行打过码", [x for x in CAP.lines[n0:] if "草稿" in x])
    gd.recent.append({"t": int(time.time()), "kind": "rescued", "text": "老存档：小橙子说 30091 号", "why": "老的"})
    snap = json.dumps([x["text"] for x in gd.snapshot()["recent"]], ensure_ascii=False)
    check(not any(x in snap for x in NAMES) and not RUN5.search(snap) and all(len(x["text"]) <= guard_mod.NOTE_LEN for x in gd.snapshot()["recent"]),
          "snapshot 出口：老存档里没打码的也打（名字、长数字），≤ 60 字", gd.snapshot()["recent"][:1])
    await p.terminate()

    # ═══════════════ S3 关了空回复救援 ═══════════════
    print("\n[S3 关了「空回复救援」：复读那条不补调]")
    R1 = "今天的火锅真的很好吃呀，大家下次一起去吃吧"
    ctx = FakeCtx()
    p = make(ctx, guard={"rescue_empty": False})
    gd = p.guard
    e1 = said(Ev(G1, U1, "阿木", "火锅好吃吗"), llm_res(R1))
    await gd.on_decorate(e1)
    gd.after_sent(e1)
    e2 = said(Ev(G1, U2, "小橙", "你昨天去哪了"), llm_res(R1))
    check(await gd.on_decorate(e2) and e2.is_stopped() and not ctx.calls, "群里有人 @ 她、回的又重了：不补调，按「补不到」不发", len(ctx.calls))
    pv = said(Ev("", U1, "阿木", "在吗"), llm_res(R1))
    gd.after_sent(pv)
    pv2 = said(Ev("", U1, "阿木", "人呢"), llm_res(R1))
    check(not await gd.on_decorate(pv2) and text_of(pv2) == R1 and not ctx.calls, "私聊：不补调、照发")
    await p.terminate()
    ctx = FakeCtx()
    p = make(ctx)
    gd = p.guard
    gd.after_sent(said(Ev(G1, U1, "阿木", "火锅好吃吗"), llm_res(R1)))
    ctx.answer["chat-main"] = "换个说法：下回我请客"
    e3 = said(Ev(G1, U2, "小橙", "你昨天去哪了"), llm_res(R1))
    await gd.on_decorate(e3)
    check(text_of(e3) == "换个说法：下回我请客" and len(ctx.calls) == 1, "开着的：照旧补调一次", len(ctx.calls))
    await p.terminate()

    # ═══════════════ S4 群里没人找她 ═══════════════
    print("\n[S4 群里没人找她的那一轮：洗空了当她选了不说，不补调]")
    ctx = FakeCtx()
    p = make(ctx)
    gd = p.guard
    e = said(Ev(G1, U1, "阿木", "随便聊聊", at=False), llm_res("<think>要不要接呢</think>"))
    e.set_extra("fatfish_kind", "chat")
    check(await gd.on_decorate(e) and e.is_stopped() and not ctx.calls and gd.today()["quiet_empty"] == 1 and not gd.today()["rescue_failed"],
          "她自己挑着接、只回了思考：不补调、不发，记 quiet_empty（不算补救失败）", (len(ctx.calls), gd.today().get("quiet_empty")))
    e = said(Ev(G1, U1, "阿木", "随便聊聊", at=False), llm_res("Question: should I reply to this message at all here\n"))
    e.set_extra("fatfish_kind", "follow")
    check(await gd.on_decorate(e) and e.is_stopped() and not ctx.calls and gd.today()["quiet_empty"] == 2,
          "接话那一轮整条是草稿：不补调、不发", len(ctx.calls))
    e = Ev(G1, U1, "阿木", "随便聊聊", at=False)
    e.set_extra("fatfish_kind", "chat")
    await gd.on_llm_resp(e, SimpleNamespace(role="assistant", completion_text="", result_chain=None, tools_call_name=None))
    check(not ctx.calls and gd.today()["quiet_empty"] == 3 and not e.sent, "模型什么都没回（没人找她）：不补调（AstrBot 本来就什么都不发）")
    e = said(Ev(G1, U1, "阿木", "小鱼在吗"), llm_res("<think>只想了</think>"))
    await gd.on_decorate(e)
    check(len(ctx.calls) == 1 and text_of(e) == "补救：好的", "有人 @ 她的：照旧补调一次", len(ctx.calls))
    e = said(Ev("", U1, "阿木", "在吗"), llm_res("<think>只想了</think>"))
    await gd.on_decorate(e)
    check(len(ctx.calls) == 2, "私聊：照旧补调")
    ee = said(Ev(G1, U1, "阿木", "随便聊聊", at=False), gen_res("LLM 响应错误: All chat models failed: EmptyModelOutputError: x"))
    ee.set_extra("fatfish_kind", "chat")
    check(await gd.on_decorate(ee) and ee.is_stopped() and len(ctx.calls) == 2, "框架报了空输出（没人找她）：不补调，报错照样不发")
    await p.terminate()

    # ═══════════════ S13 流式已经发完 ═══════════════
    print("\n[S13 流式已经发完（STREAMING_FINISH）：只记数，不拦、不洗、不补调]")
    ctx = FakeCtx()
    p = make(ctx)
    gd = p.guard
    for t in ("Error occurred during AI execution. 出错了", "<think>只想了</think>"):
        e = said(Ev(G1, U1, "阿木"), MER(chain=[P(t)], result_content_type=RCT.STREAMING_FINISH))
        check(not await gd.on_decorate(e) and not e.is_stopped() and text_of(e) == t and not ctx.calls,
              f"{t[:12]}…：不停、不改、不补调", (e.is_stopped(), text_of(e), len(ctx.calls)))
    check(gd.today()["stream_done"] == 2 and not gd.today()["errors"] and not gd.today()["think_stripped"], "只记 stream_done", gd.today())
    await p.terminate()

    # ═══════════════ S14 快照 ═══════════════
    print("\n[S14 别的插件存的回复快照：洗完刷成洗过的；after_sent 不读快照]")
    p = make()
    gd = p.guard
    RAW = "<think>想想</think>好的我知道了"
    e = said(Ev(G1, U1, "阿木"), llm_res(RAW))
    e.set_extra(fk.REPLY_TEXT_KEY, RAW)
    e.set_extra(fk.REPLY_TEXTS_KEY, [RAW])
    await gd.on_decorate(e)
    check(e.get_extra(fk.REPLY_TEXT_KEY) == "好的我知道了" and e.get_extra(fk.REPLY_TEXTS_KEY) == ["好的我知道了"]
          and fk.reply_text(e)[0] == "好的我知道了",
          "别的插件在我们之前存过（没洗的）：洗完刷成洗过的（fk.reply_text 读到的是发出去的字）", e.get_extra(fk.REPLY_TEXT_KEY))
    e = said(Ev(G1, U1, "阿木"), llm_res(RAW))
    await gd.on_decorate(e)
    check(e.get_extra(fk.REPLY_TEXT_KEY) is None, "没人存过：不替别人存（免得盖住后面插件改的字）")
    e = said(Ev(G1, U1, "阿木"), llm_res("好的我知道了，马上就来"))
    e.set_extra(fk.REPLY_TEXT_KEY, "<think>x</think>好的我知道了，马上就来")
    gd.after_sent(e)
    said_ = list(gd._said.get(e.unified_msg_origin) or [])
    check(said_ and said_[-1]["p"] == "好的我知道了，马上就来", "after_sent 记「她最近发过的」：用链里洗过的字，不用快照", said_[-1:])
    e = said(Ev(G1, U1, "阿木"), llm_res("好的我知道了，马上就来再说一遍"))
    e.set_extra("alive_sent_text", "好的我知道了")
    gd.after_sent(e)
    check(gd._said[e.unified_msg_origin][-1]["p"] == "好的我知道了", "刹车后只发了一段：以发消息记的真发出去的为准")
    await p.terminate()

    # ═══════════════ N1 空输出补回来的那句 ═══════════════
    print("\n[N1 框架报「空输出」后补调回来的那句：也洗、群里也按字数切]")
    ctx = FakeCtx()
    p = make(ctx, guard={"group_max_chars": 20})
    ctx.answer["chat-main"] = "好的<｜DSML｜function_calls>abc</｜DSML｜function_calls>我们下午三点在门口见面。然后一起去吃饭吧，吃完再去看电影好不好呀"
    e = said(Ev(G1, U1, "阿木", "小鱼下午去哪"), gen_res("LLM 响应错误: All chat models failed: EmptyModelOutputError: x"))
    check(not await p.guard.on_decorate(e) and "DSML" not in text_of(e) and "｜" not in text_of(e) and len(text_of(e)) <= 20
          and text_of(e).startswith("好的我们下午三点") and p.guard.today()["capped"] == 1,
          "补回来的去掉了工具调用标记、切到 20 字以内的句末", text_of(e))
    await p.terminate()

    # ═══════════════ N3 记录没改成 ═══════════════
    print("\n[N3 停掉的那一轮 / 模型这次没留下话：不算「记录没改成」]")
    ctx = FakeCtx()
    p = make(ctx, guard={"rescue_daily_max": 0})
    e = said(Ev(G1, U1, "阿木"), llm_res("<thought>只想了</thought>"))  # 这里没有正在跑的那一轮（4.30 / 对不上）
    await p.guard.on_decorate(e)
    check(e.is_stopped() and not p.stats.get("hist_fix_fail"), "整条不发、停掉了（AstrBot 停掉的那一轮本来就不存记录）：改不成也不记", p.stats)
    try:
        fu = importlib.import_module("astrbot.core.pipeline.process_stage.follow_up")
        runners = getattr(fu, "_ACTIVE_AGENT_RUNNERS", None)
    except Exception:  # noqa: BLE001
        runners = None

    class Msg:
        def __init__(self, role, content):
            self.role, self.content = role, content

    if not isinstance(runners, dict):
        print("  （这个 AstrBot 没有 _ACTIVE_AGENT_RUNNERS：跳过 4.29 改记录那两项）")
    else:
        def runner_for(ev, msgs):
            runners[ev.unified_msg_origin] = SimpleNamespace(run_context=SimpleNamespace(context=SimpleNamespace(event=ev), messages=msgs))
            return msgs

        e = said(Ev(G1, U1, "阿木"), llm_res("<reasoning>想</reasoning>好的"))
        msgs = runner_for(e, [Msg("user", "在吗")])
        try:
            await p.guard.on_decorate(e)
        finally:
            runners.pop(e.unified_msg_origin, None)
        check(text_of(e) == "好的" and not p.stats.get("hist_fix_fail"), "找到了这一轮、最后一条还是他说的（模型没留下话）：没有要洗的 → 不算改不成", p.stats)
        e = said(Ev("", U1, "阿木", "在吗"), llm_res("<thought>只想了</thought>"))
        msgs = runner_for(e, [Msg("user", "在吗")])
        try:
            await p.guard.on_decorate(e)
        finally:
            runners.pop(e.unified_msg_origin, None)
        check(text_of(e) == guard_mod.FAIL_NOTICE and getattr(msgs[-1], "_no_save", False) and not p.stats.get("hist_fix_fail"),
              "私聊换成系统提示（没停）、模型没留下话：他那句标成不存，不算改不成", (text_of(e), p.stats))
    await p.terminate()

    # ═══════════════ N4 tool_done 只记一次 ═══════════════
    print("\n[N4 同一事件 tool_done 只记一次]")
    p = make()
    gd = p.guard
    e = Ev(G1, U1, "阿木")
    e.set_extra(SENT_KEY, ["我先去看看"])
    await gd.on_llm_resp(e, SimpleNamespace(role="assistant", completion_text="<think>说完了</think>", result_chain=None, tools_call_name=None))
    said(e, llm_res("<think>说完了</think>"))
    await gd.on_decorate(e)
    check(gd.today()["tool_done"] == 1, "模型回完那一步、发送前那一步都走到「已经用工具说过话」：只记 1 次", gd.today()["tool_done"])
    e2 = Ev(G1, U1, "阿木")
    e2.set_extra(SENT_KEY, ["我再看看"])
    said(e2, llm_res("<think>说完了</think>"))
    await gd.on_decorate(e2)
    check(gd.today()["tool_done"] == 2, "另一个事件：照记", gd.today()["tool_done"])
    await p.terminate()

    # ═══════════════ N8 第一段就发不出去 ═══════════════
    print("\n[N8 自己分段第一段就发不出去、整条交回：段号 / 引用恢复]")
    p = make(FakeCtx(), send={"self_split": True, "quote_mode": "always", "trim_period": False})
    ev = Ev(G1, U1, "阿木", "小鱼出去玩吗")
    calls = []

    def fail_first(chain):
        calls.append(1)
        return RuntimeError("第一段发不出去") if len(calls) == 1 else None

    ev.fail = fail_first
    ev.set_result(llm_res(LONG))
    await p.on_decorate(ev)
    st = ev.get_extra("alive_send")
    n = await p.send.split_send(ev)
    check(n == 0 and st["i"] == 0 and st["quote_done"] is False and not st["split"] and texts(ev.get_result().chain) == LONG,
          "整条交回 AstrBot：段号回到 0、引用照样没管过", (n, st["i"], st["quote_done"]))
    await astr_respond(p, ev)
    check(len(ev.sent) == 1 and texts(ev.sent[0]) == LONG and isinstance(ev.sent[0][0], Comp.Reply),
          "交回的那条发出去：是第一段（挂上引用，引用 always）", [type(c).__name__ for c in (ev.sent[0] if ev.sent else [])])
    await p.terminate()


asyncio.run(flow())
src = (d / "tests" / "test_fix_guard.py").read_text(encoding="utf-8")
check(not re.search(r"\d{6,}", src), "这个文件里没有 6 位以上的连续数字")
done()
