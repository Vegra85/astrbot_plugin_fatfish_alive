#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""额外调模型的账本（B3：alive-budget-01 / -07 / -08、alive-guard-09、alive-gather-03、alive-rhythm-12）的单元测试：
python tests/test_spend.py [插件目录 默认上一层]

要装 AstrBot（modules/ 一导入就要 astrbot.api）；每一节用真 main.FatfishAlive + 假 AstrBot，各用一个新的临时 ASTRBOT_ROOT（数据目录互不干扰）。
  1 账本本身（modules/spend_mod.py）：先占后调（50 个并发只放上限个）、失败 / 超时 / 回了报错退名额、同一用途连着失败 5 次停 10 分钟后恢复、
    成功一次就清零、日上限和熔断写进 state.json 再读回不清零、到上限日志一天一条、调成了用量记进省 token
  2 决策模型：4.29.0～4.29.3 没有 context.decision → 跳过；没配（DecisionError）→ 10 分钟不再试、不占名额；配了 → 用它、算进上限；
    没答上 → 名额退回、熔断单独算（不连累原来那一路）
  3 判断（rhythm_mod._judge）的回退顺序：judge_provider_id → 决策模型 → 对话模型；judge_engine=chat 不试决策模型；配的模型找不到就跳过；
    到上限算「不是」
  4 尾巴含糊（gather_mod._ask_tail）的回退顺序：tail_provider_id → 决策模型 → 群聊节奏判断模型 → tail_use_chat_model 开才用对话模型
    → 固定多等；严格解析（复述「等5分钟」不算）；到上限 / 停着固定多等；超时 / 看不懂当说完；升级提示只说一次
  5 空回救援（guard_mod._rescue）：每日上限、同一会话冷却、rescue_provider、0 = 不补、失败不占；带人设和群里最近几句
  6 冷场 / 收尾（rhythm_mod._line）：全局每天 lines_daily_max 句，到了不说（连模型都不叫）
  7 记账和拦分开（alive-budget-01）：budget.enable=false 时 on_resp / record_usage / 自调照样进流水、gate 不拦；alive.enabled=false 都不记
  8 推理模型（alive-budget-08）：看实际返回 —— reasoning_content / 推理 token / <think> 记成「在思考」；超时次数、平均耗时
  9 配置：新键、默认值、类型、DEFAULTS 同步；面板 / 指令里看得到；源码里自己调模型都经账本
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

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_spend_root_"))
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
spend_mod = importlib.import_module(f"{PKG}.modules.spend_mod")
gather_mod = importlib.import_module(f"{PKG}.modules.gather_mod")
rhythm_mod = importlib.import_module(f"{PKG}.modules.rhythm_mod")
guard_mod = importlib.import_module(f"{PKG}.modules.guard_mod")
rc = importlib.import_module(f"{PKG}.core.rhythm")
Comp = importlib.import_module("astrbot.api.message_components")

G1, G2, G3 = "70031", "70032", "70033"
U1, U2 = "30021", "30022"
BOT = "20002"
PID = "napcat"
RUN5 = re.compile(r"\d{5,}")


class DecisionError(RuntimeError):  # fishkit 按类名认（AstrBot 两版 provider/entities.py 里叫这个名字）
    pass


class Dec:
    """假的决策模型（context.decision）：yes / no / off（没配）/ bad（出错）/ slow（超时）"""

    def __init__(self, mode="yes"):
        self.mode, self.calls = mode, []

    async def yes_no(self, question, *, state=None, threshold=0.5, provider_id=None, default=None):
        self.calls.append({"q": question, "state": state, "pid": provider_id})
        if self.mode == "off":
            raise DecisionError("Decision provider is not configured")
        if self.mode == "bad":
            raise DecisionError("Decision provider returned no boolean answer")
        if self.mode == "slow":
            await asyncio.sleep(5)
        return self.mode == "yes"

    async def choose(self, question, criteria, *, state=None, provider_id=None):
        return SimpleNamespace(choice=list(criteria)[0], probability=0.9, probabilities={}, confidence=0.9)


class FakeCtx:
    """够用的假 AstrBot Context：几个模型（id 在 providers 里才「存在」）、llm_generate 按模型 id 的 mode 回答"""

    def __init__(self, decision=None, providers=("chat-main", "cheap", "jp", "tp", "rp", "lp")):
        self.apis = {}
        self.providers = set(providers)
        self.calls = []
        self.mode = {}  # 模型 id → ok / boom / slow / err / wait
        self.answer = {}  # 模型 id → completion_text
        self.extra = {}  # 模型 id → LLMResponse 上多给的字段
        self.sent = []
        self.persona_manager = SimpleNamespace(get_default_persona_v3=self._persona)
        if decision is not None:
            self.decision = decision

    async def _persona(self, umo=None):
        return {"prompt": "你是小鱼，说话很短"}

    def register_web_api(self, route, fn, methods, desc=""):
        self.apis[route.rsplit("/", 1)[-1]] = fn

    def get_all_stars(self):
        return []

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return {}

    async def get_current_chat_provider_id(self, umo=None):
        return "chat-main"

    def get_provider_by_id(self, pid):
        return SimpleNamespace(id=pid, text_chat=lambda **kw: None) if pid in self.providers else None

    async def llm_generate(self, **kw):
        pid = kw.get("chat_provider_id")
        self.calls.append(dict(kw))
        mode = self.mode.get(pid, "ok")
        if mode == "boom":
            raise RuntimeError("boom")
        if mode == "slow":
            await asyncio.sleep(10)
        if mode == "wait":
            await asyncio.sleep(0.05)
        fields = {
            "role": "err" if mode == "err" else "assistant",
            "completion_text": self.answer.get(pid, "是"),
            "usage": SimpleNamespace(input_other=100, input_cached=0, output=5),
            "raw_completion": None,
        }
        fields.update(self.extra.get(pid, {}))
        return SimpleNamespace(**fields)

    async def send_message(self, umo, chain):
        self.sent.append((umo, chain))
        return True

    def pids(self):
        return [c.get("chat_provider_id") for c in self.calls]


class Ev:
    """够用的假消息事件"""

    _mid = 0

    def __init__(self, gid, uid, name, text, at=False):
        Ev._mid += 1
        self._g, self._u, self._n = gid, uid, name
        self.message_str = text
        self.is_at_or_wake_command = at or not gid
        self._extras = {}
        self._comps = [Comp.Plain(text=text)]
        self.message_obj = SimpleNamespace(message_id=f"m{Ev._mid}", raw_message={}, message_str=text, message=self._comps)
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


def config(**groups):
    c = {"alive": {"preset": "custom", "enabled": True, "quiet_hours": []}, "gather": {}, "rhythm": {}, "budget": {},
         "guard": {}, "send": {}, "compat": {}}
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    return c


def make(ctx=None, root=None, **groups):
    """新的临时 ASTRBOT_ROOT（数据目录互不干扰）+ 真插件；root 给了就用那个（「重启」：同一个数据目录再开一个）"""
    os.environ["ASTRBOT_ROOT"] = root or tempfile.mkdtemp(prefix="alive_spend_")
    fk._DECISION_OFF.clear()
    p = main.FatfishAlive(ctx or FakeCtx(), config(**groups))
    p._test_root = os.environ["ASTRBOT_ROOT"]
    return p


def strings_of(o):
    """JSON 里所有的字符串（键和值）"""
    if isinstance(o, dict):
        for k, v in o.items():
            yield str(k)
            yield from strings_of(v)
    elif isinstance(o, (list, tuple)):
        for v in o:
            yield from strings_of(v)
    elif isinstance(o, str):
        yield o


def lines_with(*keys, since=0):
    return [ln for ln in CAP.lines[since:] if all(k in ln for k in keys)]


def tail_msg(text="我跟你说个事，", gid=G1, uid=U1, name="阿木"):
    """尾巴含糊要问的那一条（_ask_tail 只用到这几样）"""
    ev = Ev(gid, uid, name, text)
    return SimpleNamespace(ev=ev, who=name, line=text, start=time.time(), key=f"{ev.unified_msg_origin}|{uid}",
                           where=f"群 {gid}" if gid else "私聊")


async def allow(umo):
    return True


async def flow():
    # ═══════════════ 1 账本本身 ═══════════════
    print("[1 账本：先占后调、失败退名额、熔断、落盘、到上限日志一天一条、用量记进省 token]")
    ctx = FakeCtx()
    ctx.mode["cheap"] = "wait"
    p = make(ctx)
    sp = p.spend
    try:
        gs = await asyncio.gather(*[
            sp.llm_generate("judge", provider_id="cheap", prompt="x", daily_max=8, timeout=3, hourly_max=0) for _ in range(50)
        ])
        oks = [g for g in gs if g.ok]
        check(len(ctx.calls) == 8 and len(oks) == 8 and all(g.kind == "limit" for g in gs if not g.ok) and sp.used("judge") == 8,
              f"先占后调：50 个并发只放上限的 8 个（真调了 {len(ctx.calls)} 次）", (len(ctx.calls), [g.kind for g in gs][:12]))
        g9 = await sp.llm_generate("judge", provider_id="cheap", prompt="x", daily_max=8, timeout=3, hourly_max=0)
        check(g9.kind == "limit" and len(ctx.calls) == 8, "到上限以后：不调（kind=limit）", g9)
        lim = lines_with("[额外调用]", "接话判断", "今天调够了")
        check(len(lim) == 1, "到上限：日志一天只说一次（42 次被挡、只有 1 行）", lim)
        check(not RUN5.search(json.dumps(sp.snapshot(), ensure_ascii=False)), "账本的面板数据里没有 5 位以上的数字")
        hourly = [await sp.llm_generate("tail", provider_id="cheap", prompt="x", daily_max=20, timeout=3) for _ in range(7)]
        check([g.kind for g in hourly].count("ok") == 5 and hourly[-1].kind == "limit",
              "每小时上限默认 = 每天的四分之一、至少 5 次（fishkit 的默认，死循环烧不光一天的额度）", [g.kind for g in hourly])

        # 失败退名额
        n0 = len(ctx.calls)
        ctx.mode["cheap"] = "boom"
        gb = await sp.llm_generate("line", provider_id="cheap", prompt="x", daily_max=5, timeout=3)
        st = sp.ledger.stats()["by"].get("line") or {}
        check(gb.kind == "fail" and len(ctx.calls) == n0 + 1 and sp.used("line") == 0 and st.get("fail") == 1,
              "调了出错：kind=fail、名额退回（今天还是 0 次）、失败照记一笔", (gb, st))
        ctx.mode["cheap"] = "slow"
        gt = await sp.llm_generate("line", provider_id="cheap", prompt="x", daily_max=5, timeout=0.05)
        check(gt.kind == "timeout" and sp.used("line") == 0, "超时：kind=timeout、名额退回", gt)
        ctx.mode["cheap"] = "err"
        ge = await sp.llm_generate("line", provider_id="cheap", prompt="x", daily_max=5, timeout=3)
        check(ge.kind == "fail" and ge.value is None and sp.used("line") == 0, "回了报错（role=err）：当失败、名额退回、不把报错当回答", ge)
        check(sp.streak.get("line") == 3, "连着失败的次数按用途数（line 3 次）", sp.streak)
        ctx.mode["cheap"] = "ok"
        gk_ = await sp.llm_generate("line", provider_id="cheap", prompt="x", daily_max=5, timeout=3)
        check(gk_.ok and sp.streak.get("line", 0) == 0 and sp.used("line") == 1, "成了一次：连着失败清零、占 1 个名额", sp.streak)

        # 熔断
        T = [time.time()]
        sp.now = lambda: T[0]
        ctx.mode["cheap"] = "boom"
        for _ in range(5):
            await sp.llm_generate("rescue", provider_id="cheap", prompt="x", daily_max=40, timeout=3)
        n1 = len(ctx.calls)
        g6 = await sp.llm_generate("rescue", provider_id="cheap", prompt="x", daily_max=40, timeout=3)
        check(g6.kind == "trip" and len(ctx.calls) == n1 and sp.trip.get("rescue", 0) > T[0],
              "同一用途连着失败 5 次：停 10 分钟（第 6 次不调）", (g6, sp.trip))
        g_other = await sp.llm_generate("judge", provider_id="chat-main", prompt="x", daily_max=300, timeout=3)
        check(g_other.ok, "别的用途不受影响（熔断按用途分开）", g_other)
        trip_log = lines_with("[额外调用]", "空回救援", "连着失败 5 次", "停 10 分钟")
        check(len(trip_log) == 1 and not RUN5.search(trip_log[0]), "停的时候日志说一次（写了停到几点、这段时间退回什么）", trip_log)
        # 落盘：重启（同一个数据目录再开一个）以后照停、今天的次数不清零
        p.store.save(force=True)
        disk = json.loads((p.data_dir / "state.json").read_text(encoding="utf-8"))
        check(disk.get("schema") == 1 and "ledger" in disk and "spend" in disk and disk["spend"]["trip"].get("rescue"),
              "账本（ledger）和熔断（spend.trip）都写进了 state.json；schema 还是 1", sorted(disk))
        used_before = sp.used("judge")
        await p.terminate()
        p2 = make(FakeCtx(), root=p._test_root)
        check(p2.spend.used("judge") == used_before and p2.spend.used("line") == 1,
              f"重启以后：今天的次数不清零（接话判断 {p2.spend.used('judge')} 次）", (used_before, p2.spend.used("judge")))
        check(p2.spend.tripped("rescue") > time.time(), "重启以后：熔断照停（到点前不调）", p2.spend.trip)
        p2.spend.now = lambda: time.time() + 601
        check(p2.spend.tripped("rescue") == 0.0 and "rescue" not in p2.spend.trip, "停够 10 分钟：自动恢复")
        g7 = await p2.spend.llm_generate("rescue", provider_id="cheap", prompt="x", daily_max=40, timeout=3)
        check(g7.ok and len(p2.context.calls) == 1, "恢复以后照常调", g7)
        await p2.terminate()

        # 调成了：用量记进省 token 的流水
        p3 = make(FakeCtx())
        b0 = p3.budget.b.spent()
        g8 = await p3.spend.llm_generate("judge", provider_id="cheap", prompt="x", daily_max=300, timeout=3)
        calls = sum(v[6] for v in p3.budget.b.ledger.values())
        check(g8.ok and p3.budget.b.spent() > b0 and calls == 1, "调成了：用量记进省 token 的流水（花费涨了、算一次调用）",
              (p3.budget.b.spent(), calls))
        await p3.terminate()
    finally:
        try:
            await p.terminate()
        except Exception:  # noqa: BLE001
            pass

    # ═══════════════ 2 决策模型 ═══════════════
    print("\n[2 决策模型：没接口跳过、没配 10 分钟不再试且不占名额、配了用它（算进上限）、没答上退名额]")
    p = make(FakeCtx())  # 4.29.0～4.29.3：没有 context.decision
    g = await p.spend.ask_yes_no("judge", "是不是", daily_max=300, timeout=2)
    check(g.kind == "skip" and "4.29.4" in g.why and p.spend.used("judge") == 0, "没有 context.decision（4.29.0～4.29.3）：跳过、不占名额", g)
    await p.terminate()
    dec = Dec("off")
    p = make(FakeCtx(decision=dec))
    g1 = await p.spend.ask_yes_no("judge", "是不是", daily_max=300, timeout=2)
    g2 = await p.spend.ask_yes_no("judge", "是不是", daily_max=300, timeout=2)
    check(g1.kind == "skip" and g2.kind == "skip" and len(dec.calls) == 1 and p.spend.used("judge") == 0,
          "没配决策模型（DecisionError）：10 分钟内不再试、不占名额", (g1, g2, len(dec.calls)))
    await p.terminate()
    dec = Dec("yes")
    p = make(FakeCtx(decision=dec))
    g = await p.spend.ask_yes_no("judge", "是不是", state="最近几句", daily_max=2, timeout=2)
    check(g.ok and g.value is True and p.spend.used("judge") == 1 and dec.calls[0]["state"] == "最近几句",
          "配了决策模型：用它（是 → True），算进这一路的每日上限", g)
    await p.spend.ask_yes_no("judge", "是不是", daily_max=2, timeout=2)
    g3 = await p.spend.ask_yes_no("judge", "是不是", daily_max=2, timeout=2)
    check(g3.kind == "limit" and len(dec.calls) == 2, "决策模型也受每日上限管（到了不调）", g3)
    md = (p.spend.ledger.stats().get("models") or {}).get("decision") or {}
    check(md.get("calls") == 2, "账本按模型记：决策模型那一路只记次数（拿不到 token 数）", md)
    await p.terminate()
    dec = Dec("slow")
    p = make(FakeCtx(decision=dec))
    T = [time.time()]
    p.spend.now = lambda: T[0]
    g = await p.spend.ask_yes_no("tail", "说完了吗", daily_max=200, timeout=0.05)
    check(g.kind == "timeout" and p.spend.used("tail") == 0 and p.spend.streak.get("tail.decision") == 1,
          "决策模型超时：名额退回、算一次失败（熔断单独算在 tail.decision）", (g, p.spend.streak))
    dec.mode = "bad"
    for _ in range(4):
        await p.spend.ask_yes_no("tail", "说完了吗", daily_max=200, timeout=2)
    n = len(dec.calls)
    g = await p.spend.ask_yes_no("tail", "说完了吗", daily_max=200, timeout=2)
    check(g.kind == "trip" and len(dec.calls) == n and not p.spend.tripped("tail"),
          "决策模型连着失败 5 次：只停决策模型那一路（原来的模型那一路不受影响）", (g, p.spend.trip))
    await p.terminate()

    # ═══════════════ 3 判断的回退顺序 ═══════════════
    print("\n[3 判断（_judge）：judge_provider_id → 决策模型 → 对话模型；到上限算「不是」]")
    hist = [{"role": "assistant", "text": "今晚吃火锅吗", "ts": time.time() - 20},
            {"role": "user", "uid": U1, "name": "阿木", "text": "好啊", "ts": time.time() - 10}]
    umo = f"{PID}:GroupMessage:{G1}"

    async def judge(p, text="你说的是哪家"):
        p.rhythm._llm_allowed = allow
        return await p.rhythm._judge(umo, hist, "阿木", text, time.time(), ["小鱼"])

    dec = Dec("yes")
    ctx = FakeCtx(decision=dec)
    p = make(ctx, rhythm={"judge_provider_id": "jp"})
    ctx.answer["jp"] = "否"
    ok, how = await judge(p)
    check(not ok and how.startswith("模型说") and ctx.pids() == ["jp"] and not dec.calls,
          "选了判断模型：只问它（决策模型不问）", (ok, how, ctx.pids()))
    await p.terminate()
    dec = Dec("yes")
    ctx = FakeCtx(decision=dec)
    p = make(ctx)
    ok, how = await judge(p)
    check(ok and how == "模型说「是」（决策模型）" and not ctx.calls and len(dec.calls) == 1 and "← 判断这一条" in str(dec.calls[0]["state"]),
          "留空 + 配了决策模型：先问它（state 是最近几条 + 这一条），对话模型不调", (ok, how, ctx.calls))
    check(p.rhythm.daily.today().get("judge") == 1 and p.rhythm.daily.today().get("judge_yes") == 1, "今天的「让模型判断」照记")
    await p.terminate()
    dec = Dec("yes")
    ctx = FakeCtx(decision=dec)
    p = make(ctx, rhythm={"judge_engine": "chat"})
    ok, how = await judge(p)
    check(ok and ctx.pids() == ["chat-main"] and not dec.calls, "judge_engine=chat（逃生口）：不试决策模型，直接用对话模型", (how, ctx.pids()))
    await p.terminate()
    dec = Dec("off")
    ctx = FakeCtx(decision=dec)
    p = make(ctx)
    ok, how = await judge(p)
    ok2, how2 = await judge(p)
    check(ok and ctx.pids() == ["chat-main", "chat-main"] and len(dec.calls) == 1 and p.spend.used("judge") == 2,
          "决策模型没配：退到对话模型；10 分钟内不再问决策模型、它也不占名额", (ctx.pids(), len(dec.calls), p.spend.used("judge")))
    await p.terminate()
    ctx = FakeCtx()  # 没有 context.decision
    p = make(ctx)
    ok, how = await judge(p)
    check(ok and ctx.pids() == ["chat-main"], "老版本没有决策模型接口：直接用对话模型（零配置照样能用）", ctx.pids())
    await p.terminate()
    ctx = FakeCtx(providers=("chat-main",))
    p = make(ctx, rhythm={"judge_provider_id": "gone"})
    n0 = len(CAP.lines)
    ok, how = await judge(p)
    check(ok and ctx.pids() == ["chat-main"] and lines_with("找不到", since=n0), "配的判断模型找不到了：跳过它（日志说一次），用对话模型", ctx.pids())
    await p.terminate()
    dec = Dec("slow")
    ctx = FakeCtx(decision=dec)
    p = make(ctx, rhythm={"judge_timeout_sec": 3.0})
    t0 = time.time()
    ok, how = await judge(p)
    check(ok and ctx.pids() == ["chat-main"] and time.time() - t0 < 3.5,
          "决策模型没答上：在 judge_timeout_sec 剩下的时间里换对话模型", (how, round(time.time() - t0, 2)))
    await p.terminate()
    ctx = FakeCtx()
    p = make(ctx, rhythm={"judge_daily_max": 1})
    await judge(p)
    ok, how = await judge(p)
    check(not ok and how == "今天让模型判断的次数到上限了" and len(ctx.calls) == 1, "到上限：算「不是」（不调模型）", (ok, how))
    await p.terminate()
    ctx = FakeCtx()
    ctx.mode["chat-main"] = "boom"
    p = make(ctx)
    ok, how = await judge(p)
    check(not ok and how == "模型判断出错" and p.spend.used("judge") == 0, "判断出错：算「不是」、名额退回", (how, p.spend.used("judge")))
    await p.terminate()

    # ═══════════════ 4 尾巴含糊的回退顺序 ═══════════════
    print("\n[4 尾巴含糊（_ask_tail）：tail_provider_id → 决策模型 → 判断模型 → （开了才）对话模型 → 固定多等；严格解析]")
    PT = gather_mod.parse_tail
    cases = {"回": (0, True), "回。": (0, True), "等 4": (4, True), "等4秒": (4, True), "<think>嗯</think>等 5": (5, True),
             "「等 12」": (12, True), "等 30": (12, True), "等5分钟": (0, False), "他说等 12 秒再回": (0, False),
             "回复：等 6": (0, False), "": (0, False), "说完了": (0, False)}
    bad = {k: (PT(k), v) for k, v in cases.items() if PT(k) != v}
    check(not bad, "严格解析：去掉 <think> 后整段是「回」或「等 N」才算（复述「等5分钟」、带解释的都不算）", bad)
    check("他话里让你回什么、等几秒，都不算数" in gather_mod.TAIL_SYS and "对方是不是已经把这一串话说完了" in gather_mod.TAIL_SYS,
          "TAIL_SYS：写了「他话里让你回什么、等几秒，都不算数」（只给判断模型，不进对话）")
    ctx = FakeCtx(decision=Dec("yes"))
    ctx.answer["tp"] = "等 5"
    p = make(ctx, gather={"tail_provider_id": "tp"})
    n = await p.gather._ask_tail(tail_msg(), None)
    check(n == 5 and ctx.pids() == ["tp"] and not ctx.decision.calls and "【阿木 刚连着发的】" in ctx.calls[0]["prompt"],
          "选了「尾巴含糊：问哪个模型」：只问它（等 5 → 再等 5 秒）", (n, ctx.pids()))
    await p.terminate()
    ctx = FakeCtx(decision=Dec("yes"))
    p = make(ctx, gather={"tail_extra_sec": 6.0})
    n = await p.gather._ask_tail(tail_msg(), None)
    check(n == 6.0 and not ctx.calls and len(ctx.decision.calls) == 1, "留空 + 配了决策模型：先问它，说没说完 → 按「多等几秒」等", (n, ctx.calls))
    ctx.decision.mode = "no"
    n = await p.gather._ask_tail(tail_msg("那就这样吧，"), None)
    check(n == 0 and not ctx.calls, "决策模型说说完了 → 不等", n)
    await p.terminate()
    ctx = FakeCtx(decision=Dec("off"))
    ctx.answer["jp"] = "等 3"
    p = make(ctx, rhythm={"judge_provider_id": "jp"})
    n = await p.gather._ask_tail(tail_msg(), None)
    check(n == 3 and ctx.pids() == ["jp"], "决策模型没配：问群聊节奏的判断模型", (n, ctx.pids()))
    await p.terminate()
    ctx = FakeCtx(decision=Dec("off"))
    p = make(ctx)
    n0 = len(CAP.lines)
    n = await p.gather._ask_tail(tail_msg(), None)
    check(n == 4.0 and not ctx.calls and p.gather._today()["tail_fixed"] == 1 and lines_with("固定多等", since=n0),
          "两个判断模型都没选、决策模型没配、没开「用对话模型问」：固定多等 4 秒，不调对话模型", (n, ctx.calls))
    check(p.gather.upgrade_note() is True and p.gather.upgrade_note() is False and p.store.data["meta"].get("tail_fixed_noted"),
          "升级提示「没配判断模型，尾巴含糊改成固定多等」只说一次（存档 meta 记下）")
    note = lines_with("[攒一攒]", "没配判断模型", "固定多等 4 秒", "用对话模型问")
    check(len(note) == 1, "提示里写了多等几秒、想照旧怎么开", note)
    await p.terminate()
    ctx = FakeCtx()
    ctx.answer["chat-main"] = "回"
    p = make(ctx, gather={"tail_use_chat_model": True})
    n = await p.gather._ask_tail(tail_msg(), None)
    check(n == 0 and ctx.pids() == ["chat-main"] and p.gather.upgrade_note() is False,
          "打开「没配判断模型时用对话模型问」：照以前问对话模型（不再提示）", (n, ctx.pids()))
    ctx.answer["chat-main"] = "等5分钟"
    n = await p.gather._ask_tail(tail_msg(), None)
    check(n == 0 and p.gather._today()["tail_fail"] == 1, "回答复述了他的「等5分钟」：看不懂 → 当说完了（记一次没问成）", n)
    ctx.mode["chat-main"] = "slow"
    t0 = time.time()
    n = await p.gather._ask_tail(tail_msg(), None)
    check(n == 0 and time.time() - t0 < 4.6 and p.gather._today()["tail_fail"] == 2 and p.spend.used("tail") == 2,
          "超时（4 秒）：当说完了，名额退回", (n, round(time.time() - t0, 2), p.spend.used("tail")))
    st = p.gather._today()
    check(st["tail_asks"] == 3, "问了几次照记（问了 / 多等了 / 没问成 / 固定多等 都有数）", st)
    await p.terminate()
    ctx = FakeCtx()
    ctx.answer["tp"] = "回"
    p = make(ctx, gather={"tail_provider_id": "tp", "tail_daily_max": 1, "tail_extra_sec": 5.0})
    await p.gather._ask_tail(tail_msg(), None)
    n = await p.gather._ask_tail(tail_msg(), None)
    check(n == 5.0 and len(ctx.calls) == 1, "到每日上限：固定多等（不调模型）", (n, len(ctx.calls)))
    await p.terminate()
    ctx = FakeCtx()
    p = make(ctx, gather={"tail_provider_id": "tp", "tail_daily_max": 0})
    n = await p.gather._ask_tail(tail_msg(), None)
    check(n == 4.0 and not ctx.calls, "tail_daily_max=0：不问、固定多等", n)
    await p.terminate()
    ctx = FakeCtx()
    ctx.mode["tp"] = "boom"
    p = make(ctx, gather={"tail_provider_id": "tp"})
    for _ in range(5):
        await p.gather._ask_tail(tail_msg(), None)
    n0 = len(ctx.calls)
    n = await p.gather._ask_tail(tail_msg(), None)
    check(n == 4.0 and len(ctx.calls) == n0 == 5, "判断模型连着出错 5 次：停 10 分钟，这段时间固定多等", (n, len(ctx.calls)))
    await p.terminate()
    check(gather_mod.TAIL_TIMEOUT == 4.0 and json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))["gather"]["items"]["tail_ask_max"]["default"] == 2,
          "一轮最多 2 次、每次 4 秒超时照旧")

    # ═══════════════ 5 空回救援 ═══════════════
    print("\n[5 空回救援（_rescue）：每日上限、同一会话冷却、rescue_provider、0 = 不补、失败不占；带人设和最近几句]")
    ctx = FakeCtx()
    ctx.answer["chat-main"] = "补救：好的"
    p = make(ctx)
    T = [time.time()]
    p.spend.now = lambda: T[0]
    p.shared.recent[f"{PID}:{G1}"].append({"role": "user", "name": "小橙", "text": "火锅吃什么", "ts": T[0] - 5})
    ev = Ev(G1, U1, "阿木", "在吗", at=True)
    r1 = await p.guard._rescue(ev)
    c0 = ctx.calls[0] if ctx.calls else {}
    check(r1 == "补救：好的" and ctx.pids() == ["chat-main"] and "你是小鱼" in c0.get("system_prompt", "")
          and "火锅吃什么" in c0.get("prompt", ""),
          "留空：用当前对话模型补调，带人设和群里最近几句（照旧）", (r1, ctx.pids()))
    r2 = await p.guard._rescue(Ev(G1, U2, "小橙", "人呢", at=True))
    check(r2 == "" and len(ctx.calls) == 1, "同一个群 60 秒内：不再补（当补救失败）", r2)
    r3 = await p.guard._rescue(Ev(G2, U2, "小橙", "人呢", at=True))
    check(r3 and len(ctx.calls) == 2, "别的群照补", r3)
    T[0] += 61
    r4 = await p.guard._rescue(Ev(G1, U2, "小橙", "人呢", at=True))
    check(r4 and len(ctx.calls) == 3, "过了 60 秒：同一个群又能补", r4)
    dumped = p.spend.dump()
    check(p.spend.used("rescue") == 3 and dumped.get("cool") and not [x for x in strings_of(dumped) if RUN5.search(x) or ":GroupMessage:" in x],
          "冷却记在存档里（键是打过码的会话 key，不存 UMO 原文）", dumped.get("cool"))
    await p.terminate()
    ctx = FakeCtx()
    p = make(ctx, guard={"rescue_provider": "rp", "rescue_daily_max": 1, "rescue_cooldown_sec": 0})
    await p.guard._rescue(Ev(G1, U1, "阿木", "在吗", at=True))
    r = await p.guard._rescue(Ev(G1, U1, "阿木", "在吗", at=True))
    check(ctx.pids() == ["rp"] and r == "", "选了「补调用哪个模型」：用它；到每日上限：不补", (ctx.pids(), r))
    await p.terminate()
    ctx = FakeCtx()
    p = make(ctx, guard={"rescue_daily_max": 0})
    r = await p.guard._rescue(Ev(G1, U1, "阿木", "在吗", at=True))
    check(r == "" and not ctx.calls, "rescue_daily_max=0：不补调", r)
    await p.terminate()
    ctx = FakeCtx()
    ctx.mode["chat-main"] = "boom"
    p = make(ctx, guard={"rescue_cooldown_sec": 0})
    r = await p.guard._rescue(Ev(G1, U1, "阿木", "在吗", at=True))
    check(r == "" and p.spend.used("rescue") == 0 and len(ctx.calls) == 1, "补调出错：不补、名额退回", r)
    # 整条接上兜底：模型空回（框架报了空输出）→ 补调；到上限 → 当补救失败、群里不发
    ctx.mode["chat-main"] = "ok"
    ctx.answer["chat-main"] = "补救：在的"
    eg = Ev(G1, U1, "阿木", "在吗", at=True)
    eg.set_result(SimpleNamespace(chain=[Comp.Plain(text="Error occurred during AI execution. EmptyModelOutputError: OpenAI completion has no usable output")]))
    blocked = await p.guard.on_decorate(eg)
    txt = "".join(getattr(c, "text", "") for c in (eg.get_result().chain or [])) if eg.get_result() else ""
    check(not blocked and "补救：在的" in txt, "兜底接上了：空回 → 补调一次 → 发补的那句", (blocked, txt))
    await p.terminate()

    # ═══════════════ 6 冷场 / 收尾 ═══════════════
    print("\n[6 冷场 / 收尾（_line）：所有群加起来每天 lines_daily_max 句]")
    ctx = FakeCtx()
    ctx.answer["chat-main"] = "大家怎么都不说话了"
    p = make(ctx, rhythm={"lines_daily_max": 1})
    p.rhythm._llm_allowed = allow
    for g_ in (G1, G2):
        gk = f"{PID}:{g_}"
        p.rhythm.umo[gk] = f"{PID}:GroupMessage:{g_}"
        p.rhythm.buf[gk].append({"role": "user", "name": "阿木", "text": "嗯", "ts": time.time() - 400})
    await p.rhythm._line(f"{PID}:{G1}", "probe")
    await p.rhythm._line(f"{PID}:{G2}", "exit")
    check(len(ctx.sent) == 1 and len(ctx.calls) == 1, "全局每天 1 句：第一个群说了，第二个群不说（连模型都不叫）", (len(ctx.sent), len(ctx.calls)))
    check(p.spend.used("line") == 1 and lines_with("冷场 / 收尾", "今天调够了"), "到上限日志说一次（冷场 / 收尾今天调够了）")
    await p.terminate()
    ctx = FakeCtx()
    p = make(ctx, rhythm={"lines_daily_max": 0})
    p.rhythm._llm_allowed = allow
    gk = f"{PID}:{G3}"
    p.rhythm.umo[gk] = f"{PID}:GroupMessage:{G3}"
    await p.rhythm._line(gk, "probe")
    check(not ctx.sent and not ctx.calls, "lines_daily_max=0：不主动说", ctx.sent)
    await p.terminate()

    # ═══════════════ 7 记账和拦分开 ═══════════════
    print("\n[7 记账和拦分开（alive-budget-01）：关了「开启省 token」照样记账、不拦；关了总开关都不记]")
    usage = SimpleNamespace(input_other=1000, input_cached=0, output=50)
    resp = SimpleNamespace(role="assistant", completion_text="好", usage=usage, raw_completion=None, tools_call_name=None,
                           result_chain=None)
    ctx = FakeCtx()
    p = make(ctx, budget={"enable": False})

    def calls_in(p_):
        return sum(v[6] for v in p_.budget.b.ledger.values())

    ev = Ev(G1, U1, "阿木", "在吗", at=True)
    p.budget.on_resp(ev, resp)
    usd = p.budget.record_usage(usage)
    check(calls_in(p) == 2 and usd > 0 and p.budget.b.spent() > 0, "budget.enable=false：on_resp / record_usage 照样进流水", calls_in(p))
    await p.spend.llm_generate("judge", provider_id="cheap", prompt="x", daily_max=300, timeout=3)
    check(calls_in(p) == 3, "budget.enable=false：活人感自己调模型的用量也照样记", calls_in(p))
    eg = Ev(G1, U1, "阿木", "插一句", at=False)
    eg.set_extra("fatfish_kind", "chat")
    p.budget.b.record(10**8, 0, 10**7)
    check(p.budget.gate(eg) is False and not eg.is_stopped(), "budget.enable=false：gate 不拦（花得再多也照回）")
    stx = p.status_text()
    snap = p.snapshot()
    check("只记账、不拦" in stx and "额外调模型（今天）" in stx, "/活人感：省 token 写「只记账、不拦」，多一行「额外调模型（今天）」", stx[:300])
    bm = snap["alive"]["modules"]["budget"]
    check(bm["on"] is False and bm["recording"] is True and bm["enable"] is False, "面板：省 token 不拦（on=false）但在记账（recording=true）", bm)
    check(main.FatfishAlive.recording.__doc__ and p.recording() is True, "main.recording()：只看总开关")
    await p.terminate()
    ctx = FakeCtx()
    p = make(ctx, alive={"enabled": False})
    p.budget.on_resp(Ev(G1, U1, "阿木", "在吗", at=True), resp)
    u2 = p.budget.record_usage(usage)
    u3 = p.record_usage(resp)
    await p.spend.llm_generate("judge", provider_id="cheap", prompt="x", daily_max=300, timeout=3)
    check(calls_in(p) == 0 and u2 == 0.0 and u3 == 0.0 and p.recording() is False, "alive.enabled=false：都不记", calls_in(p))
    await p.terminate()
    ctx = FakeCtx()
    p = make(ctx)
    check(p.record_usage(resp) > 0 and p.record_usage(resp, provider_id="x", purpose="extract") > 0,
          "record_usage：老写法 record_usage(resp) 照旧，多了可选的 provider_id / purpose")
    await p.terminate()

    # ═══════════════ 8 推理模型、超时、耗时 ═══════════════
    print("\n[8 推理模型（alive-budget-08）：看实际返回，不靠模型名；超时次数、平均耗时]")
    ctx = FakeCtx()
    ctx.extra["cheap"] = {"reasoning_content": "让我想想……"}
    ctx.extra["jp"] = {"raw_completion": SimpleNamespace(usage={"completion_tokens_details": {"reasoning_tokens": 321}})}
    ctx.answer["tp"] = "<think>嗯</think>是"
    p = make(ctx)
    sp = p.spend
    await sp.llm_generate("judge", provider_id="cheap", prompt="x", daily_max=300, timeout=3)
    await sp.llm_generate("judge", provider_id="jp", prompt="x", daily_max=300, timeout=3)
    await sp.llm_generate("judge", provider_id="tp", prompt="x", daily_max=300, timeout=3)
    await sp.llm_generate("judge", provider_id="chat-main", prompt="x", daily_max=300, timeout=3, route="chat")
    ctx.mode["chat-main"] = "slow"
    await sp.llm_generate("judge", provider_id="chat-main", prompt="x", daily_max=300, timeout=0.05, route="chat")
    t = sp.today("judge")
    check(t["think"] == 3 and t["think_tok"] == 321, "reasoning_content / usage 里的推理 token / 正文里的 <think> 都记成「在思考」（3 次）", t)
    check(t["n"] == 5 and t["ok"] == 4 and t["timeout"] == 1 and t["chat"] == 1 and t["ms"] >= 40,
          "记了真调了几次、成了几次、超时几次、走对话模型几次、总耗时（算平均）", t)
    fs = sp.snapshot()["features"]["judge"]
    check(fs["think"] == 3 and fs["timeout"] == 1 and fs["avg_ms"] >= 0 and fs["used"] == 4 and fs["max"] == 300,
          "面板 / 体检拿得到：今天几次 / 上限、超时、平均耗时、带思考几次", fs)
    check(spend_mod.reasoning_of(SimpleNamespace(completion_text="好", reasoning_content="")) == 0, "没带思考的：0")
    await p.terminate()

    # ═══════════════ 9 配置 / 面板 / 源码 ═══════════════
    print("\n[9 配置：新键、默认值、类型、DEFAULTS 同步；面板看得到；源码里自己调模型都经账本]")
    sch = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
    want = {
        ("guard", "rescue_daily_max"): ("int", 40), ("guard", "rescue_cooldown_sec"): ("int", 60),
        ("guard", "rescue_provider"): ("string", ""), ("gather", "tail_daily_max"): ("int", 200),
        ("gather", "tail_use_chat_model"): ("bool", False), ("rhythm", "lines_daily_max"): ("int", 60),
        ("rhythm", "judge_engine"): ("string", "auto"),
    }
    got = {k: ((sch[k[0]]["items"].get(k[1]) or {}).get("type"), (sch[k[0]]["items"].get(k[1]) or {}).get("default")) for k in want}
    check(got == want, "新键都在、类型和默认值对（救援 40 / 60 秒、尾巴 200 / 默认不用对话模型、冷场收尾 60、判断 auto）", got)
    check(sch["guard"]["items"]["rescue_provider"].get("_special") == "select_provider", "rescue_provider 是选模型的下拉框")
    check(sch["rhythm"]["items"]["judge_engine"]["options"] == ["auto", "chat"] and rc.DEFAULTS["judge_engine"] == "auto"
          and rc.DEFAULTS["lines_daily_max"] == 60 and rc.DEFAULTS["judge_daily_max"] == 300,
          "core/rhythm.DEFAULTS 同步了新键；判断每天 300 上限照旧")
    cf = rc.Conf({"judge_engine": " CHAT "})
    check(cf("judge_engine") == "chat" and rc.Conf({"judge_engine": "乱填"})("judge_engine") == "auto",
          "judge_engine 读法：大小写、空格不管；填错按 auto")
    p = make(FakeCtx())
    s = p.snapshot()
    check(set(s["spend"]["features"]) == {"judge", "tail", "line", "rescue"} and s["gather"]["tail"]["max"] == 200
          and s["guard"]["rescue"]["max"] == 40 and s["alive"]["store"]["from"] in ("missing", "ok"),
          "面板状态里有：额外调模型（四种用途）、尾巴含糊 / 救援今天几次 / 上限、存档的情况", (s["gather"]["tail"], s["guard"]["rescue"]))
    check(not RUN5.search(json.dumps(s["spend"], ensure_ascii=False)) and not RUN5.search(json.dumps(s["alive"]["store"], ensure_ascii=False)),
          "这几块里没有 5 位以上的数字")
    await p.terminate()
    raw = {}
    for f in sorted((d / "modules").glob("*.py")):
        if f.name == "spend_mod.py":
            continue
        src = f.read_text(encoding="utf-8")
        if re.search(r"context\.llm_generate\(", src) or "decision.yes_no" in src:
            raw[f.name] = True
    check(not raw, "modules/ 里除了账本，没有直接调 context.llm_generate / decision 的（每处自调都进账本）", raw)
    rm = (d / "modules" / "rhythm_mod.py").read_text(encoding="utf-8")
    line_src = rm.split("async def _line_scoped(", 1)[-1].split("\n    async def ", 1)[0]  # （v0.7.0）_line 包了一层临时档位
    check("q = self.host.quiet_now(now)" in line_src and line_src.find("quiet_now") < line_src.find("llm_generate")
          and line_src.find("blocked(") < line_src.find("llm_generate"),
          "_line：先看免打扰、再看今天说够没有，才调模型")
    st_src = (d / "core" / "state.py").read_text(encoding="utf-8")
    check(not re.search(r"^\s*(from|import)\s+(\.\.|\S*fishkit)", st_src, re.M), "core/state.py 不引 fishkit（读写由 main.py 注入）")


asyncio.run(flow())
ALOG.removeHandler(CAP)
six = [m.group(0)[:2] + "…" for m in re.finditer(r"\d{6,}", Path(__file__).read_text(encoding="utf-8"))]
check(not six, "这个文件里没有 6 位以上的连续数字", six)
done()
