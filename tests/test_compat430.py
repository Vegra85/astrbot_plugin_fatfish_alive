#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B4（AstrBot 4.30 兼容 + 流式降级 + 唤醒事件 + 人格 + 会话开关：alive-01 / alive-C1 / alive-gather-07 / alive-rhythm-10）的单元测试：
python tests/test_compat430.py [插件目录 默认上一层]

要装 AstrBot（modules/ 一导入就要 astrbot.api）；用真 main.FatfishAlive + 假 AstrBot，每一节一个新的临时 ASTRBOT_ROOT。
  1 能力探测：假 follow_up 模块有 / 没有 _ACTIVE_AGENT_RUNNERS → same_sender / any_sender；没有 run_end_reason；context.agent（4.30）；
    人格接口两种签名；caps_rows / caps_line / 面板 compat；新钩子用 getattr 包（没有就不挂）、on_plugin_error 挂最低优先级
  2 4.30 正在回：any_sender + 这个群正在回（群聊节奏记的 / on_agent_begin 记的）→ 接话不触发、理由「它正在回话，这句先不接」；
    4.29（same_sender）照旧接；不忙照旧接；默认链路已经被禁止（default_llm_blocked）→ 不接、不记「接了一轮」
  3 免打扰挪到消息入口：免打扰 +「被 @ 也不回」+ 4.30 正在回 → gate_in_handler 挡上（不 stop_event）、最低优先级收尾 release_if_blocked
    替天使之心收口；不忙 / 4.29 / 私聊 / 没开「被 @ 也不回」不挡；4.29 的等待钩子那道闸照旧
  4 唤醒事件（event_kind=agent_wakeup，source cron / background_task / plugin / 子代理）：不进攒一攒（_Arrive / arrive）、
    不进群聊节奏的最近群聊、不算「他又说了一句」、不上弦；等待钩子不攒不拦；真人的消息不误认
  5 流式降级：force_non_streaming 只在没人设过、这一轮本来会流式时设；设完读回；读回不对 → 自检照旧报冲突；
    被 @ 的在 on_message 里设、群聊节奏决定接的在 _trigger 里设；自检「流式输出」那条：带 no_stream 改成「已自动处理」
  6 人格（fk.session_persona）：4.29 签名（带对话的 persona_id）、4.30 签名、[%None] → 空、出错退回 get_default_persona_v3；
    冷场那句、空回补救都用它
  7 会话开关：_llm_allowed 改 fk.session_allows（provider_settings.enable / id_blacklist / disabled_plugins / sp 的会话设置）；
    钩子开头 fk.hook_allows（4.29.4 会话管理关了本插件 → 发送前那一步不管；4.30 直接管）
  8 计数：hist_fix_fail（刹车 / 叫停 / 去草稿改不成记录）、tool_usage_missing（4.30 调过工具的那轮）、on_agent_begin / done 记「正在回」
号码都是编的 5 位数，名字是编的；文件里没有 6 位以上的连续数字。"""

import asyncio
import dataclasses
import importlib
import json
import logging
import os
import re
import sys
import tempfile
import time
import types
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_c430_root_"))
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
SC = importlib.import_module(f"{PKG}.core.selfcheck")
rhythm_mod = importlib.import_module(f"{PKG}.modules.rhythm_mod")
Comp = importlib.import_module("astrbot.api.message_components")

G1, G2, G3 = "70041", "70042", "70043"
U1, U2, U3 = "30041", "30042", "30043"
BOT = "20004"
PID = "napcat"
RUN5 = re.compile(r"\d{5,}")
FU = "astrbot.core.pipeline.process_stage.follow_up"
RCM = "astrbot.core.agent.run_context"


def umo_of(gid):
    return f"{PID}:GroupMessage:{gid}"


def gk_of(gid):
    return f"{PID}:{gid}"


class Ledger:
    def __init__(self):
        self.done = []

    def complete_work(self, chat_id, work_id, status="done", result_summary=""):
        self.done.append((chat_id, work_id, status, result_summary))


class FakeSP:
    """假的 SharedPreferences：{(scope_id, key): 值}"""

    def __init__(self, data=None):
        self.data = data or {}
        self.reads = 0

    async def get_async(self, scope, scope_id, key, default=None):
        self.reads += 1
        return self.data.get((scope_id, key), default)


class FakeCtx:
    """够用的假 AstrBot Context：get_config 按 umo 给（"*" = 别的都给这个）、llm_generate 记下请求、天使之心可选"""

    def __init__(self, conf=None, persona=None, conv=None, agent=False):
        self.apis = {}
        self.conf = conf or {}
        self.calls = []
        self.sent = []
        self.angel = None
        if persona is not None:
            self.persona_manager = persona
        if conv is not None:
            self.conversation_manager = conv
        if agent:  # 4.30 的 Context 才有 agent（AgentService）
            self.agent = SimpleNamespace()

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis[route.rsplit("/", 1)[-1]] = fn

    def get_all_stars(self):
        return []

    def get_registered_star(self, name):
        if name == "astrbot_plugin_angel_heart" and self.angel is not None:
            return self.angel
        return None

    def get_config(self, umo=None):
        v = self.conf.get(umo, self.conf.get("*", {})) if umo else self.conf.get("*", {})
        if isinstance(v, Exception):
            raise v
        return v

    async def get_current_chat_provider_id(self, umo=None):
        return "chat-main"

    def get_provider_by_id(self, pid):
        return SimpleNamespace(id=pid)

    def get_platform_inst(self, pid):
        return SimpleNamespace(meta=lambda: SimpleNamespace(name="aiocqhttp"))

    async def llm_generate(self, **kw):
        self.calls.append(dict(kw))
        return SimpleNamespace(role="assistant", completion_text="大家怎么都不说话了",
                               usage=SimpleNamespace(input_other=10, input_cached=0, output=5), raw_completion=None)

    async def send_message(self, umo, chain):
        self.sent.append((umo, chain))
        return True


class Ev:
    """够用的假消息事件（OneBot 的原始消息带 post_type=message：fk.event_origin 认成真人）"""

    _mid = 0

    def __init__(self, gid, uid, name, text, at=False):
        Ev._mid += 1
        self._g, self._u, self._n = gid, uid, name
        self.message_str = text
        self.is_at_or_wake_command = at or not gid
        self.call_llm = False
        self._extras = {}
        self._comps = [Comp.Plain(text=text)]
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


class WakeEv(Ev):
    """4.30 的 AgentWakeupEvent 那样的事件：event_kind = agent_wakeup、source、raw_message 是提示词本身、enable_streaming 已经是 False；
    后台任务的唤醒复制了当初那个人的 sender（platform/agent_wakeup_event.py:80-84）"""

    event_kind = "agent_wakeup"

    def __init__(self, gid, text, source="cron", uid=""):
        super().__init__(gid, uid or "astrbot", "阿木" if uid else "System", text, at=True)
        self.message_obj.raw_message = text
        self.message_obj.message_id = "wake" + "ab" * 8
        self.source = "plugin" if source == "subagent" else source
        self.source_id = "subagent" if source == "subagent" else None
        self._extras["enable_streaming"] = False


class NoStreamEv(Ev):
    """set_extra 不认 enable_streaming（读回来还是 None）：模拟不认按轮覆盖的 AstrBot"""

    def set_extra(self, k, v):
        if k != "enable_streaming":
            self._extras[k] = v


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
         "rhythm": {"bot_names": ["小鱼"], "ask_model": False, "skip_ai": False, "inner_mode": "shadow"},
         "budget": {}, "guard": {}, "send": {}, "compat": {}}
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    return c


def make(ctx=None, **groups):
    os.environ["ASTRBOT_ROOT"] = tempfile.mkdtemp(prefix="alive_c430_")
    fk._HOOK_CACHE.clear()
    p = main.FatfishAlive(ctx or FakeCtx(), config(**groups))
    p.sp = False  # 单测里不读 AstrBot 真的 SharedPreferences
    return p


def warm(p, gid, uid):
    """机器人刚在这个群跟 uid 说过话（接话窗口里）"""
    now = time.time()
    gk = gk_of(gid)
    rm = p.rhythm
    rm.umo[gk] = umo_of(gid)
    rm.fu.note_turn(gk, "今晚吃火锅吗", [uid], now - 8, now - 6)
    rm.rh.heard(gk, now - 7)
    rm.rh.spoke(gk, True, now - 6)
    rm.buf[gk].append({"role": "assistant", "text": "今晚吃火锅吗", "ts": now - 6})


def follow_msg(gid=G1, uid=U1):
    return Ev(gid, uid, "阿木", "小鱼你刚才说的火锅是啥意思？")


def lines_with(*keys, since=0):
    return [ln for ln in CAP.lines[since:] if all(k in ln for k in keys)]


async def allow(umo):
    return True


def swap_module(name, mod):
    """临时换掉 sys.modules 里的一个模块（fishkit 按名字 import_module）→ 原来的（None = 原来没有）"""
    old = sys.modules.get(name)
    if mod is None:
        sys.modules.pop(name, None)
    else:
        sys.modules[name] = mod
    return old


def restore_module(name, old):
    if old is None:
        sys.modules.pop(name, None)
    else:
        sys.modules[name] = old


async def flow():
    # ═══════════════ 1 能力探测 ═══════════════
    print("[1 能力探测：运行中追加怎么并、改得了记录没有、报错怎么认、新钩子、人格接口]")
    fake29 = types.ModuleType(FU)
    fake29._ACTIVE_AGENT_RUNNERS = {}
    fake30 = types.ModuleType(FU)
    old = swap_module(FU, fake29)
    try:
        s29 = fk.steering_mode(None)
        p = make()
        c29 = p._probe_caps()
        swap_module(FU, fake30)
        s30 = fk.steering_mode(None)
        c30 = p._probe_caps()
    finally:
        restore_module(FU, old)
    check(s29 == "same_sender" and c29["steering"] == "same_sender" and c29["active_runners"] is True,
          "假 follow_up 模块有 _ACTIVE_AGENT_RUNNERS → same_sender（4.29：只并同一个人），改得了对话记录", (s29, c29.get("active_runners")))
    check(s30 == "any_sender" and c30["steering"] == "any_sender" and c30["active_runners"] is False,
          "没有 _ACTIVE_AGENT_RUNNERS → any_sender（4.30：谁的都并），改不了对话记录", (s30, c30.get("active_runners")))

    @dataclasses.dataclass
    class CW29:
        context: object = None
        messages: list = dataclasses.field(default_factory=list)

    @dataclasses.dataclass
    class CW30:
        context: object = None
        run_end_reason: object = None
        run_error: object = None

    rc29 = types.ModuleType(RCM)
    rc29.ContextWrapper = CW29
    rc30 = types.ModuleType(RCM)
    rc30.ContextWrapper = CW30
    old = swap_module(RCM, rc29)
    try:
        r29 = p._probe_caps()["run_end_reason"]
        swap_module(RCM, rc30)
        r30 = p._probe_caps()["run_end_reason"]
    finally:
        restore_module(RCM, old)
    check(r29 is False and r30 is True, "ContextWrapper 没有 run_end_reason（4.29）→ 按文字认报错；有（4.30）→ 按 run_end_reason", (r29, r30))
    await p.terminate()
    p = make(FakeCtx(agent=True))
    check(p.caps["steering"] == "any_sender" and p.caps["agent_service"] is True and p.steer_any(),
          "context 上有 agent（4.30 的 AgentService）→ any_sender，steer_any() 是真", p.caps.get("steering"))
    p.caps["steering"] = "same_sender"
    check(not p.steer_any(), "same_sender → steer_any() 是假（4.29 的老路）")
    p.caps["steering"] = "unknown"
    check(p.steer_any(), "认不出（unknown）→ 也当谁的都并（最安全：只多管一点）")
    await p.terminate()

    class PM29:
        async def resolve_selected_persona(self, *, umo, conversation_persona_id, platform_name, provider_settings=None):
            return ("default", {"name": "default", "prompt": "你是默认"}, None, False)

    class PM30:
        async def resolve_selected_persona(self, *, umo, platform_name):
            return ("default", {"name": "default", "prompt": "你是默认"}, False)

    class PMOld:
        async def get_default_persona_v3(self, umo=None):
            return {"name": "default", "prompt": "你是默认"}

    kinds = []
    for pm in (PM29(), PM30(), PMOld()):
        p = make(FakeCtx(persona=pm))
        kinds.append(p.caps["persona"])
        await p.terminate()
    check(kinds == ["4.29", "4.30", "default"], "人格接口：4.29 签名（带 conversation_persona_id）/ 4.30 签名 / 只有默认人格", kinds)

    p = make()
    hooks = p.caps.get("hooks") or {}
    check(all(hooks.get(n) for n in ("on_plugin_error", "on_agent_begin", "on_agent_done")),
          "这个 AstrBot 有 on_plugin_error / on_agent_begin / on_agent_done（两版都有）", hooks)
    rows = {r["id"]: r for r in p.caps_rows()}
    check({"astrbot", "steering", "history", "tool_usage", "errors", "plugin_error", "session", "persona", "decision", "no_stream"}
          <= set(rows) and all(r["level"] in ("ok", "warn") and r["how"] for r in rows.values()),
          "caps_rows：体检 / 面板用的几行，每行有级别和说明", sorted(rows))
    p.caps["active_runners"] = False
    rows = {r["id"]: r for r in p.caps_rows()}
    check(rows["history"]["level"] == "warn" and "改不了" in rows["history"]["how"] and rows["tool_usage"]["level"] == "warn",
          "改不了记录 / 拿不到工具循环用量：标黄、写「只计数」", (rows["history"], rows["tool_usage"]))
    snap = p.snapshot()
    comp = snap["alive"]["compat"]
    check(comp["caps"]["steering"] and comp["rows"] and comp["line"].startswith("AstrBot ")
          and set(comp["today"]) >= {"hist_fix_fail", "tool_usage_missing", "steer_gate", "no_stream"}
          and not RUN5.search(json.dumps(comp, ensure_ascii=False)),
          "面板状态 alive.compat：能力、这一版各走哪一路、今天的计数（没有 5 位以上的数字）", comp.get("line"))
    check("AstrBot：" in p.status_text(), "/活人感 多一行「AstrBot：…」（这一版各走的哪一路）")
    await p.terminate()
    reg = importlib.import_module("astrbot.core.star.star_handler").star_handlers_registry
    mods = f"{PKG}.main"
    hs = {h.handler_name: h for h in reg.star_handlers_map.values() if h.handler_module_path == mods}
    pe = hs.get("on_plugin_err")
    others = [h for h in reg.star_handlers_map.values() if getattr(h.event_type, "name", "") == "OnPluginErrorEvent" and h is not pe]
    check(pe is not None and getattr(pe.event_type, "name", "") == "OnPluginErrorEvent"
          and pe.extras_configs.get("priority") == main.ERR_HOOK_PRIORITY
          and all(int(h.extras_configs.get("priority", 0)) >= main.ERR_HOOK_PRIORITY for h in others),
          "on_plugin_error 挂上了、优先级最低（让 AstrNa 这类先拿到）", pe and pe.extras_configs)
    check(getattr(getattr(hs.get("on_agent_begin"), "event_type", None), "name", "") == "OnAgentBeginEvent"
          and getattr(getattr(hs.get("on_agent_done"), "event_type", None), "name", "") == "OnAgentDoneEvent",
          "on_agent_begin / on_agent_done 挂上了", sorted(hs))
    marker = main._hook("on_definitely_not_a_hook", priority=1)

    async def _f(self, event):
        return None

    check(marker(_f) is _f and not any(h.handler_name == "_f" for h in reg.star_handlers_map.values()),
          "filter 上没有的钩子（4.29.0～4.29.3 可能没有）：_hook 原样返回、什么都不注册")

    # ═══════════════ 2 4.30 正在回：接话不触发 ═══════════════
    print("\n[2 4.30 正在回：接话不触发；4.29 照旧；被拦了不接]")
    p = make()
    warm(p, G1, U1)
    p.caps["steering"] = "any_sender"
    p.rhythm.busy[gk_of(G1)] = time.time()
    ev = follow_msg()
    await p.on_message(ev)
    dec = list(p.rhythm.decisions)[-1] if p.rhythm.decisions else {}
    check(ev.get_extra("fatfish_kind") is None and not ev.is_at_or_wake_command,
          "any_sender + 这个群正在回（群聊节奏记的）→ 接话不触发（没标 fatfish_kind、没唤醒）", ev._extras)
    check("它正在回话，这句先不接" in str(dec.get("why")) and dec.get("took") is False and p.rhythm.daily.today().get("busy_skip") == 1,
          "接话判断记一条，理由「它正在回话，这句先不接」；busy_skip 记一次", dec)
    check(lines_with("[接话]", "它正在回话，这句先不接"), "日志写了不接的原因")
    check(p.rhythm.fu.turns(gk_of(G1), U1) == 0, "没接的不算「接了一轮」")
    await p.terminate()
    p = make()
    warm(p, G1, U1)
    p.caps["steering"] = "any_sender"
    p.turns.begin(umo_of(G1), token="run1")  # on_agent_begin 记的（群聊节奏没记）
    ev = follow_msg()
    await p.on_message(ev)
    check(ev.get_extra("fatfish_kind") is None, "正在回是 on_agent_begin 记的（BusyTracker）：照样不接")
    await p.terminate()
    p = make()
    warm(p, G1, U1)
    p.caps["steering"] = "same_sender"
    p.rhythm.busy[gk_of(G1)] = time.time()
    ev = follow_msg()
    await p.on_message(ev)
    check(ev.get_extra("fatfish_kind") == "follow" and ev.is_at_or_wake_command and p.rhythm.fu.turns(gk_of(G1), U1) == 1,
          "4.29（same_sender）正在回：照旧接（行为不变）", ev._extras)
    await p.terminate()
    p = make()
    warm(p, G1, U1)
    p.caps["steering"] = "any_sender"
    ev = follow_msg()
    await p.on_message(ev)
    check(ev.get_extra("fatfish_kind") == "follow", "4.30 不忙：照旧接", ev._extras)
    await p.terminate()
    p = make()
    warm(p, G1, U1)
    p.caps["steering"] = "same_sender"
    ev = follow_msg()
    ev.call_llm = True  # 有人（本插件 / 别的插件）已经禁止了默认链路
    await p.on_message(ev)
    dec = list(p.rhythm.decisions)[-1] if p.rhythm.decisions else {}
    check(ev.get_extra("fatfish_kind") is None and not ev.is_at_or_wake_command and "这条已经被拦了" in str(dec.get("why"))
          and p.rhythm.fu.turns(gk_of(G1), U1) == 0,
          "default_llm_blocked：不接、不记「接了一轮」（理由写「这条已经被拦了」）", dec)
    p.rhythm.rh.spoke(gk_of(G1), True, time.time())
    p.rhythm.rh.rand = lambda: 0.0  # 挑着接一定中
    e2 = Ev(G1, U2, "小橙", "今天天气真好")
    e2.call_llm = True
    await p.on_message(e2)
    check(e2.get_extra("fatfish_kind") is None, "在线聊着、挑着接：被拦了的也不挑（连骰子都不掷）", e2._extras)
    await p.terminate()
    p = make(rhythm={"inner_mode": "live"})
    warm(p, G1, U1)
    p.caps["steering"] = "any_sender"
    p.rhythm.busy[gk_of(G1)] = time.time()
    ev = follow_msg()
    await p.on_message(ev)
    rec = list(p.rhythm.it_recent)[-1] if p.rhythm.it_recent else {}
    check(ev.get_extra("fatfish_kind") is None and "它正在回话" in str(rec.get("block")),
          "接话打分生效（live）：4.30 正在回也不接，记在打分记录的 block 里", rec.get("block"))
    await p.terminate()

    # ═══════════════ 3 免打扰挪到消息入口 ═══════════════
    print("\n[3 免打扰挪到消息入口（4.30 正在回）；收尾替天使之心收口；4.29 的等待钩子照旧]")
    ctx = FakeCtx()
    led = Ledger()
    ctx.angel = SimpleNamespace(activated=True, star_cls=SimpleNamespace(angel_context=SimpleNamespace(work_ledger=led)))
    p = make(ctx, alive={"quiet_hours": ["00:00-24:00"], "quiet_at_too": True})
    p.caps["steering"] = "any_sender"
    p.rhythm.busy[gk_of(G1)] = time.time()
    ev = Ev(G1, U1, "阿木", "小鱼在吗", at=True)
    ev._extras["angelheart_work_id"] = "w1"
    n0 = len(CAP.lines)
    await p.on_message(ev)
    br = fk.block_reasons(ev)
    check(ev.call_llm is True and br and br[0]["plugin"] == main.PLUGIN_NAME and not ev.is_stopped(),
          "免打扰 +「被 @ 也不回」+ 4.30 正在回 → gate_in_handler 挡上（禁止默认链路，不 stop_event：别的插件照样看得到）", (ev.call_llm, br))
    check(p.stats.get("steer_gate") == 1 and p.stats.get("quiet") == 1, "计数：steer_gate、今天免打扰拦下", p.stats)
    gl = lines_with("[免打扰]", "消息入口", since=n0)
    check(gl and not RUN5.search(gl[0]) and "阿木" not in gl[0], "日志一行（打过码：没有号码、没有全名）", gl)
    await p.on_message_tail(ev)
    check(led.done == [(umo_of(G1), "w1", "failed", fk.ANGEL_SUMMARY)],
          "最低优先级收尾 release_if_blocked：替天使之心把这一轮记成结束（只给固定的短状态）", led.done)
    e_not = Ev(G1, U2, "小橙", "随便说一句")
    await p.on_message(e_not)
    check(e_not.call_llm is True and p.stats.get("steer_gate") == 1,
          "没唤醒的也挡上（别的插件后来把它唤醒也会被并进去），但不记数、不写日志", p.stats.get("steer_gate"))
    pr = Ev("", U1, "阿木", "私聊在吗")
    await p.on_message(pr)
    check(pr.call_llm is False, "私聊不管（免打扰不管私聊）")
    await p.terminate()
    for label, kw, steer, busy in (
        ("不忙", {"quiet_hours": ["00:00-24:00"], "quiet_at_too": True}, "any_sender", False),
        ("4.29（same_sender）", {"quiet_hours": ["00:00-24:00"], "quiet_at_too": True}, "same_sender", True),
        ("没开「被 @ 也不回」", {"quiet_hours": ["00:00-24:00"], "quiet_at_too": False}, "any_sender", True),
        ("不在免打扰", {"quiet_hours": []}, "any_sender", True),
    ):
        p = make(alive=kw)
        p.caps["steering"] = steer
        if busy:
            p.rhythm.busy[gk_of(G1)] = time.time()
        ev = Ev(G1, U1, "阿木", "小鱼在吗", at=True)
        await p.on_message(ev)
        check(ev.call_llm is False and not fk.block_reasons(ev), f"{label}：被 @ 的不在入口挡（照旧交给等待钩子）")
        await p.terminate()
    p = make(alive={"quiet_hours": ["00:00-24:00"], "quiet_at_too": True})
    p.caps["steering"] = "same_sender"
    ev = Ev(G1, U1, "阿木", "小鱼在吗", at=True)
    await p.on_message(ev)
    await p.on_waiting(ev)
    check(ev.is_stopped() and ev.call_llm is False, "4.29 的等待钩子那道闸照旧：免打扰 +「被 @ 也不回」→ 停掉这一轮")
    await p.terminate()

    # ═══════════════ 4 唤醒事件 ═══════════════
    print("\n[4 唤醒事件（定时任务 / 后台任务 / 别的插件 run_turn / 子代理）：不攒、不当成群友说话、不上弦]")
    p = make()
    main._LIVE = p
    arrive = main._Arrive()
    for src, uid in (("cron", ""), ("background_task", U1), ("plugin", ""), ("subagent", U1)):
        w = WakeEv(G1, "[定时任务] 提醒大家开会", source=src, uid=uid)
        check(p.is_internal(w), f"source={src}：认成内部的一轮（只看框架自己的标记）", (src, fk.event_origin(w)))
        heard0 = p.send.ears.heard_n(umo_of(G1))
        buf0 = len(p.rhythm.buf[gk_of(G1)])
        msgs0 = p.stats.get("msgs", 0)
        check(arrive.filter(w, None) is True and id(w) not in p.gather.by_ev, f"source={src}：_Arrive 放行、但攒一攒不记（arrive 跳过）")
        p.gather.arrive(w)
        await p.on_message(w)
        check(id(w) not in p.gather.by_ev and len(p.rhythm.buf[gk_of(G1)]) == buf0
              and p.send.ears.heard_n(umo_of(G1)) == heard0 and p.stats.get("msgs", 0) == msgs0,
              f"source={src}：不进攒一攒、不进群聊节奏的最近群聊、不算「他又说了一句」、不算收到一条", (src, p.stats))
        stopped = await p.on_waiting(w)
        check(not w.is_stopped() and p.rhythm._busy(gk_of(G1)), f"source={src}：等待钩子不攒、不拦，记「正在回话」")
        p.rhythm.busy.clear()
    check(p.stats.get("wakeup") == 4, "唤醒那一轮记了数（面板 / 体检看）", p.stats.get("wakeup"))
    w = WakeEv(G1, "[后台任务] 结果出来了", source="background_task", uid=U1)
    w.set_result(SimpleNamespace(chain=[Comp.Plain(text="结果出来了")], is_llm_result=lambda: True))
    p.send.arm(w)
    check("send" not in w.__dict__ and not w.get_extra("alive_send"), "发消息不上弦（唤醒那一轮的消息 id 是编的，引用会挂空）")
    person = Ev(G1, U1, "阿木", "[定时任务] 我自己打的")
    check(not p.is_internal(person) and fk.event_origin(person) == "person", "真人发的（哪怕写了「定时任务」）不误认：不看文字")
    cron29 = Ev(G1, U1, "阿木", "x")
    cron29.get_platform_name = lambda: "cron"
    cron29._extras["cron_job"] = {"id": "j1"}
    check(p.is_internal(cron29), "fk.event_origin 是 cron 的（4.29 的 CronMessageEvent 那种）也算内部的")
    main._LIVE = None
    await p.terminate()

    # ═══════════════ 5 流式降级 ═══════════════
    print("\n[5 流式降级：只在没人设过、本来会流式时设；读回；被 @ / 群聊节奏接的那一轮；自检那一条]")
    on = {"*": {"provider_settings": {"streaming_response": True}}}
    p = make(FakeCtx(conf=on))
    ev = Ev(G1, U1, "阿木", "在吗", at=True)
    check(p.no_stream(ev) is True and ev.get_extra("enable_streaming") is False and p.stats.get("no_stream") == 1,
          "流式开着：这一轮设成不流式（读回是 False），记一次", ev._extras)
    check(lines_with("[流式]", "整段生成完再发"), "日志说一次（一天一次）")
    e2 = Ev(G1, U1, "阿木", "在吗", at=True)
    e2.set_extra("enable_streaming", True)
    check(p.no_stream(e2) is False and e2.get_extra("enable_streaming") is True, "别的插件已经设过（True）：不抢")
    e3 = Ev(G1, U1, "阿木", "在吗", at=True)
    e3.set_extra("enable_streaming", False)
    check(p.no_stream(e3) is False and p.stats.get("no_stream") == 1, "已经是 False（AstrBot 的唤醒事件自己就设了）：不动、不记")
    mods = p._sc_mods()
    f = [x for x in SC.check({"provider_settings": {"streaming_response": True}}, mods) if x["id"] == "streaming"]
    check(mods.get("no_stream") is True and f and f[0]["level"] == "提示" and "已自动处理：活人感管的那几轮不走流式" in f[0]["now"],
          "自检：mods 带 no_stream → 「流式输出」那条改成「已自动处理：活人感管的那几轮不走流式」（v0.7.0 起算提示，不算冲突）", f)
    f0 = [x for x in SC.check({"provider_settings": {"streaming_response": True}}, {}) if x["id"] == "streaming"]
    check(f0 and f0[0]["level"] == "冲突", "mods 不带这个键（test_selfcheck 那样）：照旧是冲突", f0)
    bad = NoStreamEv(G1, U1, "阿木", "在吗", at=True)
    check(p.no_stream(bad) is False and p._ns_broken and p.stats.get("no_stream_fail") == 1 and p._sc_mods()["no_stream"] is False,
          "读回不对（这个 AstrBot 不认按轮覆盖）→ 记一笔、自检照旧报冲突", p.stats)
    check(lines_with("[流式]", "读回来没改上"), "日志警告一次")
    rows = {r["id"]: r for r in p.caps_rows()}
    check(rows["no_stream"]["level"] == "warn", "体检那一行标黄", rows["no_stream"])
    await p.terminate()
    p = make(FakeCtx(conf={"*": {"provider_settings": {"streaming_response": False}}}))
    ev = Ev(G1, U1, "阿木", "在吗", at=True)
    check(p.no_stream(ev) is False and ev.get_extra("enable_streaming") is None, "流式关着：什么都不动")
    await p.terminate()
    p = make(FakeCtx(conf={"*": {"provider_settings": {"streaming_response": True, "unsupported_streaming_strategy": "turn_off"}}}))
    ev = Ev(G1, U1, "阿木", "在吗", at=True)
    check(p.no_stream(ev) is False and ev.get_extra("enable_streaming") is None, "流式开着但 QQ 上选了「关闭流式回复」：本来就不流式，不动")
    await p.terminate()
    for label, kw in (("guard.no_stream 关了", {"guard": {"no_stream": False}}), ("兜底整个关了", {"guard": {"enable": False}})):
        p = make(FakeCtx(conf=on), **kw)
        ev = Ev(G1, U1, "阿木", "在吗", at=True)
        check(p.no_stream(ev) is False and ev.get_extra("enable_streaming") is None and p._sc_mods()["no_stream"] is False,
              f"{label}：不动（自检照旧报冲突）")
        await p.terminate()
    p = make(FakeCtx(conf=on))
    ev = Ev(G1, U1, "阿木", "小鱼在吗", at=True)
    await p.on_message(ev)
    check(ev.get_extra("enable_streaming") is False, "被 @ 的：on_message（消息监听，4.29.4 在 agent 阶段一开头就读）里设上")
    pv = Ev("", U1, "阿木", "私聊在吗")
    await p.on_message(pv)
    check(pv.get_extra("enable_streaming") is False, "私聊的：也设上")
    quiet = Ev(G1, U2, "小橙", "随便说一句")
    await p.on_message(quiet)
    check(quiet.get_extra("enable_streaming") is None, "群里没 @、群聊节奏也没接的：不动")
    warm(p, G2, U1)
    p.caps["steering"] = "same_sender"
    fe = follow_msg(G2, U1)
    await p.on_message(fe)
    check(fe.get_extra("fatfish_kind") == "follow" and fe.get_extra("enable_streaming") is False,
          "群聊节奏决定接的那一轮：_trigger 里设上（可能回 [[不说]]，必须经过发送前那一步）", fe._extras)
    await p.terminate()

    # ═══════════════ 6 人格 ═══════════════
    print("\n[6 人格（fk.session_persona）：4.29 签名 / 4.30 签名 / [%None] / 出错退回默认；冷场、空回补救都用它]")

    class Conv:
        def __init__(self, pid):
            self.pid = pid

        async def get_curr_conversation_id(self, umo):
            return "c1"

        async def get_conversation(self, umo, cid):
            return SimpleNamespace(persona_id=self.pid)

    class PMa:
        """4.29.4 的签名：会话规则 → 对话的 persona_id（/persona 切的）→ 默认；返回 4 元组"""

        def __init__(self):
            self.got = []

        async def resolve_selected_persona(self, *, umo, conversation_persona_id, platform_name, provider_settings=None):
            self.got.append(conversation_persona_id)
            if conversation_persona_id == "[%None]":
                return ("[%None]", None, None, False)
            pid = conversation_persona_id or "default"
            return (pid, {"name": pid, "prompt": {"cat": "你是猫娘", "default": "你是默认"}.get(pid, "")}, None, False)

        async def get_default_persona_v3(self, umo=None):
            return {"name": "default", "prompt": "你是默认"}

    class PMb:
        """4.30 的签名：只认会话生效的配置；返回 3 元组"""

        def __init__(self, pid="dog"):
            self.pid = pid

        async def resolve_selected_persona(self, *, umo, platform_name):
            if self.pid == "[%None]":
                return ("[%None]", None, False)
            return (self.pid, {"name": self.pid, "prompt": "你是狗勾"}, False)

        async def get_default_persona_v3(self, umo=None):
            return {"name": "default", "prompt": "你是默认"}

    class PMboom:
        async def resolve_selected_persona(self, **kw):
            raise RuntimeError("boom")

        async def get_default_persona_v3(self, umo=None):
            return {"name": "default", "prompt": "你是默认"}

    U = umo_of(G1)
    pma = PMa()
    p = make(FakeCtx(persona=pma, conv=Conv("cat")))
    got = await p.rhythm._persona_prompt(U)
    check(got == "你是猫娘" and pma.got == ["cat"], "4.29 签名：把当前对话的 persona_id（/persona 切的）传进去 → 用那个人格", (got, pma.got))
    check(await p.guard._persona(U) == "你是猫娘", "空回补救（guard._persona）用同一个")
    await p.terminate()
    p = make(FakeCtx(persona=PMa(), conv=Conv("[%None]")))
    check(await p.rhythm._persona_prompt(U) == "" and await p.guard._persona(U) == "", "[%None]（这个对话设了不要人格）→ 空提示（以前会被换成默认人格）")
    await p.terminate()
    p = make(FakeCtx(persona=PMa()))
    check(await p.rhythm._persona_prompt(U) == "你是默认", "4.29 签名、拿不到对话：照 AstrBot 的顺序落到配置默认人格（e2e 查的默认人格照常给）")
    await p.terminate()
    p = make(FakeCtx(persona=PMb()))
    check(await p.rhythm._persona_prompt(U) == "你是狗勾", "4.30 签名（只带 umo / platform_name）→ 会话生效的那个")
    await p.terminate()
    p = make(FakeCtx(persona=PMb("[%None]")))
    check(await p.rhythm._persona_prompt(U) == "", "4.30 签名的 [%None] → 空提示")
    await p.terminate()
    p = make(FakeCtx(persona=PMboom()))
    check(await p.rhythm._persona_prompt(U) == "你是默认" and await p.guard._persona(U) == "你是默认",
          "resolve_selected_persona 出错 → 退回 get_default_persona_v3（原来的调用）")
    await p.terminate()
    p = make(FakeCtx())
    check(await p.rhythm._persona_prompt(U) == "", "连 persona_manager 都没有：空（不报错）")
    await p.terminate()
    ctx = FakeCtx(persona=PMa(), conv=Conv("cat"))
    p = make(ctx)
    p.rhythm._llm_allowed = allow
    gk = gk_of(G1)
    p.rhythm.umo[gk] = U
    p.rhythm.buf[gk].append({"role": "user", "uid": U2, "name": "小橙", "text": "嗯", "ts": time.time() - 400})
    await p.rhythm._line(gk, "probe")
    sysp = ctx.calls[0].get("system_prompt", "") if ctx.calls else ""
    check(ctx.sent and "你是猫娘" in sysp, "冷场试探那句：system 里是这个会话真用的人格（/persona 切的猫娘）", sysp[:120])
    ev = Ev(G1, U1, "阿木", "在吗", at=True)
    await p.guard._rescue(ev)
    sysr = ctx.calls[-1].get("system_prompt", "") if ctx.calls else ""
    check(len(ctx.calls) == 2 and "你是猫娘" in sysr, "空回补救：同样带这个会话的人格", sysr[:120])
    await p.terminate()

    # ═══════════════ 7 会话开关 ═══════════════
    print("\n[7 会话开关：_llm_allowed 改 fk.session_allows；钩子开头 fk.hook_allows]")
    cases = (
        ("provider_settings.enable=false（这个会话关了 AI）", {U: {"provider_settings": {"enable": False}}}, None, False),
        ("id_blacklist 里有这个会话（4.30 停用会话）", {U: {"platform_settings": {"id_blacklist": [U]}}}, None, False),
        ("disabled_plugins 里有本插件（4.30 会话里关了本插件）", {U: {"disabled_plugins": [main.PLUGIN_NAME]}}, None, False),
        ("sp 里 session_service_config.session_enabled=false（4.29 停用会话）", {}, {(U, "session_service_config"): {"session_enabled": False}}, False),
        ("sp 里 llm_enabled=false（4.29 关了 AI）", {}, {(U, "session_service_config"): {"llm_enabled": False}}, False),
        ("都没设", {}, {}, True),
        ("读配置出错（当能）", {U: RuntimeError("x")}, None, True),
    )
    for label, conf, spd, want in cases:
        p = make(FakeCtx(conf=conf))
        if spd is not None:
            p.sp = FakeSP(spd)
        got = await p.rhythm._llm_allowed(U)
        check(got is want, f"_llm_allowed：{label} → {'能' if want else '不能'}", got)
        await p.terminate()
    rsrc = (d / "modules" / "rhythm_mod.py").read_text(encoding="utf-8")
    check(not re.search(r"^\s*(from|import)\s+\S*session_llm_manager", rsrc, re.M) and "SessionServiceManager." not in rsrc,
          "rhythm_mod 不再引、不再调 4.30 删掉的 SessionServiceManager")
    sp_off = FakeSP({(U, "session_plugin_config"): {U: {"disabled_plugins": [main.PLUGIN_NAME]}}})

    def err_ev():
        e = Ev(G1, U1, "阿木", "在吗", at=True)
        e.set_result(SimpleNamespace(chain=[Comp.Plain(text="Error occurred during AI execution. boom")]))
        return e

    p = make()
    p.sp = sp_off
    e = err_ev()
    await p.on_decorate(e)
    check(not e.is_stopped() and e.get_result().chain and sp_off.reads >= 1,
          "4.29.4：会话管理里关了本插件（session_plugin_config）→ 发送前那一步不管（钩子照样派发，自己先问一句）")
    fk._HOOK_CACHE.clear()
    p.sp = FakeSP({})
    e = err_ev()
    await p.on_decorate(e)
    check(e.is_stopped(), "没关：照常拦报错")
    await p.terminate()
    p = make(FakeCtx(agent=True))
    p.sp = sp_off
    e = err_ev()
    await p.on_decorate(e)
    check(e.is_stopped(), "4.30（AstrBot 自己按会话过滤钩子）：hook_allows 直接放行、不读 sp")
    await p.terminate()

    # ═══════════════ 8 计数 ═══════════════
    print("\n[8 计数：hist_fix_fail / tool_usage_missing；on_agent_begin / done 记「正在回」]")
    p = make()
    es = Ev(G1, U1, "阿木", "那算了")
    stx = {"i": 1, "sent": ["第一段"], "dropped": [], "braked": None, "halted": None, "group": True,
           "rnd": {"key": umo_of(G1), "uid": U1, "name": "阿木"}}
    p.send._halt(es, stx, ("word", "阿木说「算了」"), "后面那段")
    check(p.stats.get("hist_fix_fail") == 1, "叫停以后改不成对话记录（这里没有正在跑的那一轮）→ hist_fix_fail 记一次", p.stats)
    st2 = dict(stx, braked=None, halted=None, dropped=[])
    p.send._braked(es, st2, "小橙又说「等等」", "第二段")
    check(p.stats.get("hist_fix_fail") == 2, "刹车也一样", p.stats)
    ed = Ev(G1, U1, "阿木", "你好", at=True)
    ed.set_result(SimpleNamespace(chain=[Comp.Plain(text=":\nQuestion: what is he asking about here. Answer: just say hi back. Short.\n\n你好呀 这是正文")]))
    await p.guard.on_decorate(ed)
    check(p.stats.get("hist_fix_fail") == 3 and "Question" not in ed.get_result().chain[0].text,
          "去草稿：发出去的照样去掉，记录改不成 → 再记一次", p.stats)

    class Msg:
        def __init__(self, role, tool_calls=None):
            self.role, self.tool_calls = role, tool_calls

    rc_tools = SimpleNamespace(messages=[Msg("user"), Msg("assistant", [{"id": "t1"}]), Msg("tool"), Msg("assistant")])
    rc_plain = SimpleNamespace(messages=[Msg("user"), Msg("assistant", [{"id": "t0"}]), Msg("tool"), Msg("assistant"),
                                         Msg("user"), Msg("assistant")])
    p.caps["active_runners"] = False
    check(p.budget.on_agent_done(Ev(G1, U1, "阿木", "x"), rc_tools, None) and p.stats.get("tool_usage_missing") == 1,
          "4.30（没有 _ACTIVE_AGENT_RUNNERS）这一轮调过工具 → tool_usage_missing 记一次", p.stats)
    check(not p.budget.on_agent_done(Ev(G1, U1, "阿木", "x"), rc_plain, None) and p.stats.get("tool_usage_missing") == 1,
          "这一轮没调工具（调工具的是上一轮）→ 不记")
    p.caps["active_runners"] = True
    check(not p.budget.on_agent_done(Ev(G1, U1, "阿木", "x"), rc_tools, None) and p.stats.get("tool_usage_missing") == 1,
          "4.29（补得上）→ 不记")
    ev = Ev(G1, U1, "阿木", "在吗", at=True)
    await p.on_agent_begin(ev, SimpleNamespace())
    check(p.busy_now(ev), "on_agent_begin：这个会话记成「正在回」")
    p.caps["active_runners"] = False
    await p.on_agent_done(ev, rc_tools, SimpleNamespace(role="assistant", completion_text="好", tools_call_name=None))
    check(not p.busy_now(ev) and p.stats.get("tool_usage_missing") == 2, "on_agent_done：清掉「正在回」，顺带记工具循环的用量拿不到", p.stats)
    p.turns.begin(umo_of(G3), token="t", now=time.time() - main.BUSY_TTL - 1)
    check(not p.busy_now(Ev(G3, U1, "阿木", "x")), f"on_agent_done 没来（4.29.4 接口报错）：{int(main.BUSY_TTL)} 秒后自动算回完了")
    snap = p.snapshot()
    check(snap["alive"]["compat"]["today"]["hist_fix_fail"] == 3 and snap["alive"]["compat"]["today"]["tool_usage_missing"] == 2,
          "面板 alive.compat.today 看得到这两个计数", snap["alive"]["compat"]["today"])
    await p.terminate()

    # ═══════════════ 9 源码 ═══════════════
    print("\n[9 源码：等待钩子的老顺序没动；入口闸门 / 收尾 / 钩子开关都接上了]")
    src = (d / "main.py").read_text(encoding="utf-8")
    wait = src.split("async def on_waiting(", 1)[-1].split("\n    @filter", 1)[0]
    check(wait.find("self.gather.wait(event)") < wait.find("self._quiet_stop(event)") < wait.find("self.budget.gate(event)")
          and "self._hook_ok(event)" in wait,
          "on_waiting：攒一攒 → 免打扰 → 省 token 的顺序没动；开头问 hook_allows")
    msg = src.split("async def on_message(", 1)[-1].split("\n    @filter", 1)[0]
    check(msg.find("self.is_internal(event)") < msg.find("self._steer_gate(event)") < msg.find("self.rhythm.on_group(event)")
          and "self.no_stream(event" in msg,
          "on_message：先跳过唤醒事件，再入口闸门，再群聊节奏；被 @ 的关流式")
    tail = src.split("async def on_message_tail(", 1)[-1].split("\n    @filter", 1)[0]
    check("fk.release_if_blocked(self.context, event)" in tail, "最低优先级的收尾 handler 里 release_if_blocked")
    rm = (d / "modules" / "rhythm_mod.py").read_text(encoding="utf-8")
    trig = rm.split("def _trigger(", 1)[-1].split("\n    def ", 1)[0]
    check("self.host.no_stream(event" in trig and "fk.default_llm_blocked(event)" in rm and "fk.session_allows(" in rm,
          "群聊节奏：_trigger 里关流式；决定接之前看 default_llm_blocked；会话开关用 fk.session_allows")
    hooked = [n for n in ("on_llm_req", "on_llm_req_late", "on_llm_resp", "on_decorate", "after_sent", "on_waiting")
              if "self._hook_ok(event)" not in src.split(f"async def {n}(", 1)[-1].split("\n    @", 1)[0]]
    check(not hooked, "会改请求 / 改回复 / 记账的钩子开头都问 hook_allows", hooked)


asyncio.run(flow())
ALOG.removeHandler(CAP)
six = [m.group(0)[:2] + "…" for m in re.finditer(r"\d{6,}", Path(__file__).read_text(encoding="utf-8"))]
check(not six, "这个文件里没有 6 位以上的连续数字", six)
done()
