# -*- coding: utf-8 -*-
"""省 token：花得越多回得越少 —— AstrBot 这一层（原 astrbot_plugin_fatfish_budget/main.py，逻辑没变；核心在 core/budget.py）

- 记账：每次模型回完（on_llm_response）按 usage 记 token —— 输入没命中缓存 / 命中缓存、输出，按配置的价格折成美元；
  DeepSeek 峰谷价（工作日 UTC 01–04、06–10 点翻倍）。一轮里调了工具的，前面几次调用从 AstrBot 的累计里补上。
- 拦：要叫模型之前（on_waiting_llm_request，还没排队等会话锁）按场合掷骰子；掷不过就 stop_event()：
  这次不调模型、什么都不发、不报错。场合先看别的插件写的 event.set_extra("fatfish_kind", ...)，没写就私聊 = private、
  群里被 @ / 引用 / 唤醒 = direct。管理员不限；火力全开时谁都不掷。
- 指令（在 main.py 里注册，文字在这里）：/省token（状态）、/省token 火力全开 [小时数|一直]、省着点、重新算
- 隐私打码（alive-03，modules/privacy.py）：日志、面板里的「在哪 谁」只给编号和名字首字；被跳过的人的存档键（会话|QQ 号）功能要用、照留，
  只在面板出口打码；火力全开 / 重新算记下的「谁开的」存的是打过码的；日志里的 token 数用 fishkit 的 fmt_count（「1.2万」不会被当成号码）。
- 记账和拦分开（alive-budget-01）：记账（on_resp、record_usage、各模块自己调模型后的记账）只看 host.recording()（= 活人感总开关），
  关了「开启省 token」照样记 —— 配置说明、面板写的「关掉以后只记账、不拦」现在是真的；掷骰子（gate / ask）照旧看 active("budget")。
- （B4 alive-01）4.30：一轮里调了工具的，前面几次的用量拿不到（on_llm_response 只给不带工具调用的那次，4.29 用来补的内部对象
  _ACTIVE_AGENT_RUNNERS 也没了）→ on_agent_done 里认出「这一轮调过工具」就记一笔 tool_usage_missing（只计数，B12 体检 / B13 面板看，
  不另想办法）。模型报错的那次（role=err，AstrBot 自己包的报错文案）本来就没有用量：不再报「没给 token 用量」。
- （B11）按模型算钱：主回复的模型名先看原始返回里的 model（实际回话的那个），再看这一轮指定的 selected_provider、会话当前的对话模型
  （get_using_provider_async，4.29.4 也有；拿不到退 get_current_chat_provider_id + get_provider_by_id），接口地址（api_base）从
  provider 的配置里读（峰谷价只乘 DeepSeek 官方接口）；活人感自己调的四种按账本传来的 provider_id → get_provider_by_id(pid).get_model()。
  用途：主回复 reply（场合读 gate 写好的 fatfish_budget，没有就现算）、自己调的 judge / tail / line / rescue、别的插件经公开的
  record_usage 交来的 other。按群 / 按人记账的键是打过码的 key（fishkit Masker.key：12 个字母），显示的也是打过码的。
  按群 / 按人的每日上限（默认 0 不限）只压它自己想说的；装了 cost_control / token_controller 时让给它们（compat 的 budget_cap）。
  显示货币（currency / fx_rate）只在这一层换：面板、/省token、日志；core 的 money() 照旧是「$」，配置单位一律美元。
  命中率的原因（alive-budget-09）：回话请求的最后一步每个会话记一个 system prompt 的哈希和对话记录条数（只读不改，内存里最多 200 个会话）。
"""

import hashlib
import inspect
import re
import time
from collections import OrderedDict

from astrbot.api import logger

from .. import fishkit as fk
from ..core import selfcheck as SC
from ..core.angel import release_angel
from ..core.budget import (
    DEFAULTS,
    KIND_NAME,
    PURPOSE_NAME,
    SELF_PURPOSES,
    Budget,
    money,
    parse_hours,
    parse_usage,
    pick_kind,
    usage_flavor,
)
from ..core.conf import truthy
from .privacy import member_names

TAG = "[省token]"
MAX_FULL_HOURS = 72
PROV_TTL = 60.0  # 主回复用的哪个模型：同一个会话 60 秒内不重复问 AstrBot
MAX_SEEN = 200  # 命中率的原因：最多记多少个会话的上一轮
CUT_MIN = 6  # 上一轮对话记录至少这么多条、这一轮少了一半以上，才算「少了一大截」
CUR_SYM = {"CNY": "¥", "USD": "$"}


def money_as(usd, cur="CNY", rate=7.2):
    """（alive-budget-12）显示用的钱：流水、配置都是美元，这里只管怎么写。人民币按手填的汇率折；钱少的时候多留几位"""
    if cur != "CNY":
        return money(usd)
    try:
        v = float(usd or 0) * float(rate or 7.2)
    except (TypeError, ValueError):
        return money(usd)
    if v == 0:
        return "¥0"
    return f"¥{v:.4f}" if v < 0.01 else f"¥{v:.3f}" if v < 1 else f"¥{v:.2f}"


class BudgetMod:
    name = "budget"

    def __init__(self, host):
        self.host = host
        self.config = host.sub("budget")
        # （B11）今天的数、按天的账按 AstrBot 配置的时区分天（fishkit.Clock；拿不到退回服务器时间）
        self.b = Budget(self._cfg(), host.store.get("budget"), day_of=self._day_of)
        self.b.fmt = self.money  # 理由、状态里的金额按显示货币写
        self._warned = {}
        self._prov = {}  # （B11）会话 → (模型名, api_base, 什么时候问的)：主回复用的哪个模型
        self._seen = OrderedDict()  # （B11 alive-budget-09）会话 → (system prompt 的哈希, 对话记录条数, 时间)：只在内存里
        host.store.register("budget", self.b.dump)

    def _day_of(self, ts):
        clock = getattr(self.host, "clock", None)
        if clock is not None:
            return clock.day(ts)
        return time.strftime("%Y-%m-%d", time.localtime(ts))

    def money(self, usd):
        """（alive-budget-12）按显示货币写金额（面板、/省token、日志）：人民币按手填的汇率折，美元跟以前一样"""
        c = self.b.cfg
        return money_as(usd, c.get("currency"), c.get("fx_rate"))

    def currency(self):
        """（B11 / B13）面板换算金额用的：{code, symbol, rate}（人民币按配置里手填的汇率；后端的数一律美元）"""
        c = self.b.cfg
        cur = c["currency"]
        return {"code": cur, "symbol": CUR_SYM.get(cur, "$"), "rate": c["fx_rate"] if cur == "CNY" else 1.0}

    def _save(self, force=False):
        self.host.save(force)

    def _on(self):
        """拦不拦（掷骰子）：总开关 + 「开启省 token」"""
        return self.host.active("budget")

    def _recording(self):
        """记不记账（alive-budget-01）：只看活人感总开关，不看「开启省 token」、也不看让路（老的宿主没有 recording → 记）"""
        fn = getattr(self.host, "recording", None)
        try:
            return bool(fn()) if callable(fn) else True
        except Exception:  # noqa: BLE001
            return True

    def _cfg(self):
        out = {}
        for k in DEFAULTS:
            try:
                if k in self.config:
                    out[k] = self.config.get(k)
            except Exception:
                continue
        return out

    def _warn_once(self, key, msg, every=600):
        now = time.time()
        if now - self._warned.get(key, 0) > every:
            self._warned[key] = now
            logger.warning(f"{TAG} {msg}")

    # ───────── 读消息 ─────────
    def _admins(self):
        try:
            return {
                str(x) for x in (self.host.context.get_config().get("admins_id") or [])
            }
        except Exception:
            return set()

    def _is_admin(self, event, uid):
        try:
            if event.is_admin():
                return True
        except Exception:
            pass
        return bool(uid) and uid in self._admins()

    @staticmethod
    def _private(event):
        try:
            return bool(event.is_private_chat()) or not event.get_group_id()
        except Exception:
            return False

    @staticmethod
    def _where(event):
        try:
            gid = event.get_group_id()
        except Exception:
            gid = ""
        return f"群 {gid}" if gid else "私聊"

    @staticmethod
    def _short(event):
        return re.sub(r"\s+", " ", (getattr(event, "message_str", "") or "")).strip()[
            :20
        ]

    # ───────── （B11）按群 / 按人：打过码的 key ─────────
    def _scopes(self, event):
        """这条消息算在哪个群、哪个人头上 → [(g / u, 打过码的 key, 显示用的)]（key 是 fishkit Masker 的 12 个字母，不存原号）"""
        out = []
        try:
            pm = self.host.mask
            pt = pm.ptype_of(event)
            gid, uid = fk.norm_id(event.get_group_id()), fk.norm_id(event.get_sender_id())
            if gid:
                k = pm.key("g", gid, pt)
                if k:
                    out.append(("g", k, {"g": pm.gid(gid, pt)}))
            if uid:
                k = pm.key("u", uid, pt)
                if k:
                    out.append(("u", k, {"who": pm.name(event.get_sender_name()), "u": pm.uid(uid, pt)}))
        except Exception:  # noqa: BLE001  算不出来就不按群按人记（总账照记）
            return []
        return out

    def _umo_scopes(self, umo, uid=""):
        """没有消息事件的（自己调的模型、别的插件交来的、主动说话前问一下）：从 UMO（和给了的 QQ 号）算群 / 人"""
        out = []
        try:
            pm = self.host.mask
            p = fk.parse_umo(umo)
            pt = pm.pt(p.get("platform_id"))
            gid = fk.norm_id(p.get("group_id")) if p.get("type") == "group" else ""
            u = fk.norm_id(uid) or (fk.norm_id(p.get("user_id")) if p.get("type") == "private" else "")
            if gid:
                k = pm.key("g", gid, pt)
                if k:
                    out.append(("g", k, {"g": pm.gid(gid, pt)}))
            if u:
                k = pm.key("u", u, pt)
                if k:
                    out.append(("u", k, {"who": "", "u": pm.uid(u, pt)}))
        except Exception:  # noqa: BLE001
            return []
        return out

    def _caps_on(self):
        """（alive-C4）按群 / 按人的每日上限要不要查：设了（> 0）、而且没给 cost_control / token_controller 让路"""
        c = self.b.cfg
        if not (c.get("group_daily_usd", 0) > 0 or c.get("user_daily_usd", 0) > 0):
            return False
        fn = getattr(self.host, "yield_reason", None)
        try:
            return not (callable(fn) and fn("budget_cap"))
        except Exception:  # noqa: BLE001  查不了让路：照常查上限
            return True

    # ───────── 要叫模型之前：掷骰子 ─────────
    def gate(self, event):
        """掷不过 → stop_event()：AstrBot 直接 return，不调模型、不发东西、不报错（会话锁之前，不占队）。→ True = 拦下了"""
        if not self._on():
            return False
        try:
            self.b.configure(self._cfg())
            uid = str(event.get_sender_id() or "")
            kind = pick_kind(
                event.get_extra("fatfish_kind"),
                self._private(event),
                bool(getattr(event, "is_at_or_wake_command", False)),
            )
            name = event.get_sender_name() or ""  # 没名字就空着：别退回 QQ 号
            where = self._where(event)
            d = self.b.decide(
                kind,
                conv=event.unified_msg_origin,
                uid=uid,
                name=name,
                admin=self._is_admin(event, uid),
                where=where,
                scopes=[sc[:2] for sc in self._scopes(event)] if self._caps_on() else None,
            )
        except Exception as e:
            self._warn_once("gate", f"掷骰子出错了（这次照常回）：{e!r}"[:200], 60)
            return False
        self._save()
        try:
            event.set_extra(
                "fatfish_budget",
                {"ok": d["ok"], "p": d["p"], "kind": kind, "by": d["by"]},
            )
        except Exception:
            pass
        if d["ok"]:
            if d["by"] == "roll":
                logger.debug(f"{TAG} {self._said(event)}→ 回（{d['why']}）")
            return False
        release_angel(self.host.context, event, "活人感拦下")  # 跟天使之心一起装：替它把这一轮记成结束（v0.4.3）
        event.stop_event()
        logger.info(f"{TAG} {self._said(event)}→ 这次不回（{d['why']}）")
        self._miss(event, d)
        return True

    def _miss(self, event, d):
        """（B13 alive-ux-02）这一条被掷骰子拦下：记进「最近没回的 @ / 私聊」（main.note_miss 自己判是不是有人找它；只在内存里）"""
        fn = getattr(self.host, "note_miss", None)
        if not callable(fn):
            return
        try:
            why = d.get("why") or ""
            fn(event, "budget_skip", why=("省 token 掷骰子没过：" + str(why)) if d.get("by") == "roll" else str(why))
        except Exception:  # noqa: BLE001  记不上只是面板少一行
            pass

    def ungate(self, event):
        """（B9 alive-gather-01）这一轮放行以后又被攒一攒停掉了（排着队时他又补了一句、并进了下一轮）：撤销这次放行记的数
        （今天「回了几次」少一次；管理员 / 火力全开那两样也一样）。只撤一次；跨天了（今天的数里本来就没它）不动。→ True = 撤了"""
        try:
            d = event.get_extra("fatfish_budget")
            if not isinstance(d, dict) or not d.get("ok") or d.get("undone"):
                return False
            day = self.b.today()
            k = str(d.get("kind") or "chat")
            if int(day["pass"].get(k, 0) or 0) <= 0:
                return False
            day["pass"][k] = int(day["pass"][k]) - 1
            if d.get("by") in ("admin", "full") and int(day.get(d["by"], 0) or 0) > 0:
                day[d["by"]] = int(day[d["by"]]) - 1
            event.set_extra("fatfish_budget", dict(d, undone=True))
            self._save()
            return True
        except Exception as e:  # noqa: BLE001  撤不了只是今天的数多一次
            logger.debug(f"{TAG} 撤销放行记数出错：{e!r}"[:200])
            return False

    def _said(self, event):
        """日志里的「在哪 谁「原话」」：「群#k3fa 阿*（人#9c1e）「在吗」」"""
        try:
            lm = self.host.mask.log
            pt = lm.ptype_of(event)
            where = lm.where(self._where(event), pt)
            who = lm.who(event.get_sender_name(), event.get_sender_id(), pt)
            gid = event.get_group_id()
            names = member_names(self.host.shared.recent, f"{event.get_platform_id()}:{gid}", [event.get_sender_name()]) if gid else [event.get_sender_name()]
            return f"{where} {who}「{lm.clean(event.message_str, names, 20)}」"
        except Exception:  # noqa: BLE001  日志出错不能连累拦截
            return "?"

    # ───────── 模型回完：记账 ─────────
    @staticmethod
    def _run_total(event):
        """这一轮（可能调了几次工具）AstrBot 自己累计的用量；拿不到 → None（AstrBot 内部的东西，以后改了就退回只记最后一次）"""
        try:
            from astrbot.core.pipeline.process_stage import follow_up

            r = follow_up._ACTIVE_AGENT_RUNNERS.get(event.unified_msg_origin)
            if (
                r is None
                or getattr(getattr(r.run_context, "context", None), "event", None)
                is not event
            ):
                return None
            return parse_usage(r.stats.token_usage)
        except Exception:
            return None

    def _usages(self, event, resp):
        """→ [(没命中, 命中, 输出), ...]：最后这次调用（DeepSeek 的命中数从原始返回里读）+ 这一轮前面几次（调工具的时候）"""
        out = []
        final = parse_usage(
            getattr(getattr(resp, "raw_completion", None), "usage", None)
        )
        if final is None:
            final = parse_usage(getattr(resp, "usage", None))
        if final is not None:
            out.append(final)
        total = self._run_total(event)
        if total is not None:
            last = parse_usage(getattr(resp, "usage", None)) or (0, 0, 0)
            prev = tuple(max(0, a - b) for a, b in zip(total, last))
            if any(prev):
                out.append(prev)
        return out

    # ───────── （B11 alive-budget-02）这次是哪个模型、走的哪个接口 ─────────
    @staticmethod
    def _raw_model(resp):
        """原始返回里写的模型名（实际回话的那个：OpenAI 兼容的 model、Gemini 的 model_version）；没有 → ""（Anthropic 那一路没有原始返回）"""
        raw = getattr(resp, "raw_completion", None)
        if raw is None:
            return ""
        for k in ("model", "model_version"):
            try:
                v = raw.get(k) if isinstance(raw, dict) else getattr(raw, k, None)
            except Exception:  # noqa: BLE001
                v = None
            if isinstance(v, str) and v.strip():
                return v.strip()[:80]
        return ""

    @staticmethod
    def _prov_info(p):
        """provider 实例 → (模型名, api_base)。api_base 是合并过 provider 源以后的配置里的（两版都是）；没填 / 拿不到 → None（不知道走的哪个接口）"""
        if p is None:
            return "", None
        model, base = "", None
        try:
            fn = getattr(p, "get_model", None)
            model = str((fn() if callable(fn) else "") or "")
        except Exception:  # noqa: BLE001
            model = ""
        try:
            pc = getattr(p, "provider_config", None)
            if isinstance(pc, dict):
                model = model or str(pc.get("model") or (pc.get("model_config") or {}).get("model") or "")
                base = str(pc.get("api_base") or "").strip() or None
        except Exception:  # noqa: BLE001
            pass
        return model.strip()[:80], base

    def _pid_info(self, pid):
        """配置里选的模型 id → (模型名, api_base)（get_provider_by_id 两版都是同步的；拿不到 → ("", None)）"""
        fn = getattr(getattr(self.host, "context", None), "get_provider_by_id", None)
        if not callable(fn) or not pid:
            return "", None
        try:
            p = fn(str(pid))
        except Exception:  # noqa: BLE001
            return "", None
        if inspect.isawaitable(p):  # 以后改成 async 了：这里不等（关掉协程），当拿不到
            try:
                p.close()
            except Exception:  # noqa: BLE001
                pass
            return "", None
        return self._prov_info(p)

    def _sync_model(self, event, resp):
        """不能 await 的时候（老的调用方）：原始返回里的 model + 这一轮指定的 selected_provider（有的话）"""
        model, base = self._raw_model(resp), None
        try:
            sel = event.get_extra("selected_provider")
        except Exception:  # noqa: BLE001
            sel = None
        if sel and isinstance(sel, str):
            m2, base = self._pid_info(sel)
            model = model or m2
        return model, base

    async def _using_provider(self, umo):
        """会话当前的对话模型（provider 实例）：get_using_provider_async（4.29.4 也有）→ 退 get_current_chat_provider_id + get_provider_by_id"""
        ctx = getattr(self.host, "context", None)
        fn = getattr(ctx, "get_using_provider_async", None)
        if callable(fn):
            try:
                r = fn(umo=umo)
                return (await r) if inspect.isawaitable(r) else r
            except Exception:  # noqa: BLE001  这一路出错：退下面那一路
                pass
        fn = getattr(ctx, "get_current_chat_provider_id", None)
        if callable(fn):
            try:
                r = fn(umo)
                pid = (await r) if inspect.isawaitable(r) else r
            except Exception:  # noqa: BLE001
                return None
            get = getattr(ctx, "get_provider_by_id", None)
            if pid and callable(get):
                try:
                    p = get(str(pid))
                    return None if inspect.isawaitable(p) else p
                except Exception:  # noqa: BLE001
                    return None
        return None

    async def turn_model(self, event, resp=None):
        """主回复这一轮用的哪个模型、走的哪个接口 → (模型名, api_base)。模型名先看原始返回里的（实际回话的那个），
        再看这一轮指定的 selected_provider、会话当前的对话模型；同一个会话 60 秒内不重复问。出错 → (原始返回里的, None)"""
        model = self._raw_model(resp)
        try:
            sel = event.get_extra("selected_provider")
            if sel and isinstance(sel, str):
                m2, base = self._pid_info(sel)
                return (model or m2), base
            umo = str(event.unified_msg_origin or "")
            now = time.time()
            hit = self._prov.get(umo)
            if hit and now - hit[2] < PROV_TTL:
                return (model or hit[0]), hit[1]
            m2, base = self._prov_info(await self._using_provider(umo))
            if len(self._prov) > 500:  # 只涨不跌的表：满了清一次
                self._prov.clear()
            self._prov[umo] = (m2, base, now)
            return (model or m2), base
        except Exception:  # noqa: BLE001  拿不到就按原始返回里的、不知道走的哪个接口（峰谷价照旧）
            return model, None

    def _reply_kind(self, event):
        """主回复的场合：gate 写好的 fatfish_budget（掷骰子时算的），没有（省 token 没拦 / 关着）就现算"""
        try:
            d = event.get_extra("fatfish_budget")
            if isinstance(d, dict) and d.get("kind"):
                return str(d["kind"])
            return pick_kind(
                event.get_extra("fatfish_kind"), self._private(event), bool(getattr(event, "is_at_or_wake_command", False))
            )
        except Exception:  # noqa: BLE001
            return ""

    def _model_tag(self, model):
        """日志里的模型那一截：「gpt-4o，按内置价」（模型名里 5 位以上的数字换成 #）"""
        pr = self.b.price_of(model)
        src = {"user": "按你填的价", "custom": "按你改的三个价", "builtin": "按内置价", "fallback": "没定价"}.get(pr["src"], "")
        return fk.clip(fk.scrub_digits(str(model), "#"), 30) + (f"，{src}" if src else "")

    def on_resp(self, event, resp, info=None):
        """模型回完：记账。info（B11）= turn_model 拿到的 (模型名, api_base)；不给就只看原始返回 / selected_provider"""
        if not self._recording():  # 关了「开启省 token」照样记账（只是不拦）；总开关关了才不记
            return
        try:
            self.b.configure(self._cfg())
            parts = self._usages(event, resp)
            if not any(any(p) for p in parts) and str(getattr(resp, "role", "") or "") == "err":
                return  # （B4）模型报错的那次：AstrBot 自己包的报错文案，本来就没有用量（不是接口没给），不记、不报
            if not any(
                any(p) for p in parts
            ):  # 接口没回 usage 时 AstrBot 给的是全 0：别悄悄当成 $0
                self._warn_once(
                    "nousage",
                    "模型这次没给 token 用量（usage），记不了账；一直这样的话花费不涨，省 token 不起作用",
                )
                if not parts:
                    return
            model, base = info if isinstance(info, tuple) and len(info) == 2 else self._sync_model(event, resp)
            model = str(model or "").strip() or None
            kind, scopes = self._reply_kind(event), self._scopes(event)
            fl = usage_flavor(getattr(getattr(resp, "raw_completion", None), "usage", None))
            usd = sum(
                self.b.record(*p, calls=1 if i == 0 else 0, model=model, api_base=base, purpose="reply", kind=kind,
                              scopes=scopes, flavor=fl if i == 0 else None)
                for i, p in enumerate(parts)
            )
            peak = self.b.is_peak() and self.b.peak_applies(model, base)
        except Exception as e:
            self._warn_once("record", f"记账出错了：{e!r}"[:200], 60)
            return
        self._save()
        miss, hit, out = (sum(p[i] for p in parts) for i in range(3))
        logger.debug(  # 数量用 fmt_count：日志兜底会把 5 位以上的数字当成号码换掉
            f"{TAG} 记账：输入 {fk.fmt_count(miss)}（缓存命中另 {fk.fmt_count(hit)}）输出 {fk.fmt_count(out)} → {self.money(usd)}"
            + (f"（{self._model_tag(model)}）" if model else "")
            + ("（高峰价）" if peak else "")
            + ("（含调工具的几次）" if len(parts) > 1 else "")
        )

    @staticmethod
    def _used_tools(run_context, response=None):
        """这一轮（最后一句真人说的话之后）调过工具没有：有 tool 消息、或者助手消息带 tool_calls"""
        try:
            if getattr(response, "tools_call_name", None):
                return True
            msgs = list(getattr(run_context, "messages", None) or [])
        except Exception:  # noqa: BLE001
            return False
        for m in reversed(msgs[-200:]):
            role = str((m.get("role") if isinstance(m, dict) else getattr(m, "role", "")) or "")
            calls = m.get("tool_calls") if isinstance(m, dict) else getattr(m, "tool_calls", None)
            if role == "tool" or (role == "assistant" and calls):
                return True
            if role == "user":
                return False
        return False

    def on_agent_done(self, event, run_context, response=None):
        """（B4 alive-01）这一轮调过工具、而这个 AstrBot 补不上前几次的用量（4.30：没有 _ACTIVE_AGENT_RUNNERS）→ 记一笔 tool_usage_missing。
        4.29 上 _run_total 补得上，不记。只计数，不另想办法（B12 体检 / B13 面板看）→ True = 记了"""
        if not self._recording():
            return False
        try:
            if (getattr(self.host, "caps", None) or {}).get("active_runners", True):
                return False
            if not self._used_tools(run_context, response):
                return False
            self.host.bump("tool_usage_missing")
            return True
        except Exception:  # noqa: BLE001  计数出错不能连累 AstrBot
            return False

    # ───────── 给别的插件 / 本插件别的模块用 ─────────
    def record_usage(self, resp_or_usage, provider_id="", purpose="", *, model="", umo="", external=False) -> float:
        """自己用 context.llm_generate 调了模型、想算进省 token：把返回的 LLMResponse（或 usage）交给这里 → 花了多少美元。
        provider_id / purpose（可选，B3）：哪个模型、做什么用的（本插件自己调的四种：judge / tail / line / rescue）；
        （B11）provider_id 拿来查模型名和接口（按模型的价、峰谷价只乘 DeepSeek 官方接口）；model 直接给模型名；umo 算在哪个群 / 哪个人头上；
        external=True（main 的公开 record_usage：别的插件交来的）一律算「别的插件交来的」。老写法 record_usage(resp) 照旧。
        总开关关着 → 不记（返回 0）"""
        if not self._recording():
            return 0.0
        x = resp_or_usage
        raw_u = getattr(getattr(x, "raw_completion", None), "usage", None)
        u = (
            parse_usage(raw_u)
            or parse_usage(getattr(x, "usage", None))
            or parse_usage(x)
        )
        if not u:
            return 0.0
        try:
            self.b.configure(self._cfg())
        except Exception:  # noqa: BLE001  配置读不出来：按上次的价格算
            pass
        try:
            p = "other" if external else (purpose if purpose in SELF_PURPOSES else "other")
            m, base = self._raw_model(x) or str(model or "").strip(), None
            if provider_id:
                m2, base = self._pid_info(provider_id)
                m = m or m2
            scopes = self._umo_scopes(umo) if umo else []
            fl = usage_flavor(raw_u) or usage_flavor(x)
        except Exception:  # noqa: BLE001  这些算不出来：照老样子只记总账
            p, m, base, scopes, fl = "other", "", None, [], ""
        usd = self.b.record(*u, model=m or None, api_base=base, purpose=p, scopes=scopes, flavor=fl)
        self._save()
        if purpose or provider_id or m:
            logger.debug(
                f"{TAG} 记账（{fk.clip(str(PURPOSE_NAME.get(p) if p != 'other' else (purpose or '别的插件')), 12)}"
                + (f" · {fk.clip(fk.scrub_digits(str(provider_id), '#'), 24)}" if provider_id else "")
                + (f" · {self._model_tag(m)}" if m else "")
                + f"）：输入 {fk.fmt_count(u[0])}（缓存命中另 {fk.fmt_count(u[1])}）输出 {fk.fmt_count(u[2])} → {self.money(usd)}"
            )
        return usd

    def full_on(self) -> bool:
        """火力全开开着没"""
        return bool(self.b.full_state()["on"])

    def ask(self, kind="extra", conv="", uid="", name="", where="") -> tuple:
        """没有消息事件的主动发言（定时冒泡、主动私聊）叫模型之前问一下 → (回不回, 说明)。
        （B11）这个群 / 这个人今天超了每日上限：冒泡也不说（有人找它的不走这里）"""
        uid = str(uid or "")
        self.b.configure(self._cfg())
        d = self.b.decide(
            kind,
            conv=conv,
            uid=uid,
            name=name,
            admin=bool(uid) and uid in self._admins(),
            where=where,
            scopes=[sc[:2] for sc in self._umo_scopes(conv, uid)] if self._caps_on() else None,
        )
        self._save()
        if not d["ok"]:
            logger.info(
                f"{TAG} {self.host.mask.log.where(where or conv)} {KIND_NAME.get(kind, kind)} 这次算了（{d['why']}）"
            )
        return d["ok"], d["why"]

    # ───────── （B11 alive-budget-09）命中率的原因：回话请求的最后一步 ─────────
    def note_request(self, event, req):
        """别的插件都改完请求以后（LATE_PRIORITY）：每个会话记一个 system prompt 的哈希和对话记录条数，跟上一轮比 ——
        人设（system prompt）每轮在变、对话记录少了一大截（被截断 / 压缩），缓存命中率就会掉。只读不改 req，只存哈希、只在内存里。
        → (人设变了没, 少了一大截没)；这个会话第一轮 / 隔了 6 小时以上 / 出错 → None"""
        if not self._recording():
            return None
        try:
            umo = str(event.unified_msg_origin or "")
            sp = str(getattr(req, "system_prompt", "") or "")
            ctx = getattr(req, "contexts", None)
            n = len(ctx) if isinstance(ctx, (list, tuple)) else 0
            h = hashlib.blake2b(sp.encode("utf-8", "ignore"), digest_size=8).hexdigest()
            now = time.time()
            prev = self._seen.pop(umo, None)
            self._seen[umo] = (h, n, now)
            while len(self._seen) > MAX_SEEN:
                self._seen.popitem(last=False)
            if prev is None or now - prev[2] > 6 * 3600:
                return None
            changed, cut = prev[0] != h, prev[1] >= CUT_MIN and n * 2 <= prev[1]
            self.b.note_req(changed, cut, now)
            self._save()
            return changed, cut
        except Exception:  # noqa: BLE001  记不上只是体检少一句原因
            return None

    def on_reset(self, event):
        """（B7 的 /reset 清理）这个会话的上一轮清掉（重置以后对话记录本来就是空的，别当成「被截断」）→ 清了几样"""
        try:
            return 1 if self._seen.pop(str(event.unified_msg_origin or ""), None) is not None else 0
        except Exception:  # noqa: BLE001
            return 0

    # ───────── 管理员指令（返回要回的话）─────────
    def status_text(self):
        """/省token：core 的那几行（金额按显示货币、次数写成「1.2万」）+（B11）钱花在哪、今天 / 昨天 / 本月、命中率、模型、每日上限"""
        self.b.configure(self._cfg())
        lines = [self.b.status_text(fmt=self.money, cnt=fk.fmt_count, calls_word="调用")]
        try:
            lines += self.b.report_lines(fmt=self.money, cnt=fk.fmt_count)
            c = self.b.cfg
            why = self.host.yield_reason("budget_cap") if callable(getattr(self.host, "yield_reason", None)) else ""
            if why and (c["group_daily_usd"] > 0 or c["user_daily_usd"] > 0):
                lines.append(f"（装了 {why}：按群 / 按人的每日上限让给它管，这边只记账）")
            if c["currency"] == "CNY":
                lines.append(f"金额按人民币显示（1 美元 = {c['fx_rate']:g} 元，汇率在 {SC.where_of('plugin:budget.fx_rate')}）；"
                             "配置里的价格、上限照旧按美元填")
        except Exception as e:  # noqa: BLE001  多的这几行出错不能连累状态
            logger.debug(f"{TAG} 状态里多的几行出错：{e!r}"[:200])
        return "\n".join(lines)

    def cmd_full(self, how, unit, by):
        """by：谁开的（main.py 传进来的已经打过码：「阿*（人#9c1e）」）"""
        self.b.configure(self._cfg())
        h = parse_hours(
            f"{how}{unit}", self.b.cfg["full_default_hours"], MAX_FULL_HOURS
        )
        if h is None:
            return (
                "用法：/省token 火力全开 [小时数|一直]，比如「/省token 火力全开 6」「/省token 火力全开 30分钟」"
                f"「/省token 火力全开 一直」（最多 {MAX_FULL_HOURS} 小时，再长就用「一直」）"
            )
        st = self.b.set_full(h, by)
        self._save(force=True)
        logger.info(f"{TAG} 火力全开：{Budget.full_text(st)}（{by} 开的）")
        return f"火力全开！{Budget.full_text(st)}。这段时间所有场合都不省；发「/省token 省着点」就关。"

    def cmd_save(self, by):
        was = self.b.full_state()["on"]
        self.b.set_full(0)
        self._save(force=True)
        self.b.configure(self._cfg())
        w = self.b.curve(self.b.spent())
        if was:
            logger.info(f"{TAG} 火力全开关了（{by}）")
        return (
            "好，火力全开关了，回到省 token。" if was else "本来就没开火力全开。"
        ) + f"现在回复意愿 {w:.0%}。"

    def cmd_reset(self, by):
        self.b.configure(self._cfg())
        self.b.reset_now(by)
        self._save(force=True)
        logger.info(f"{TAG} 回复意愿从现在重新算（{by}）")
        return (
            f"好，花费从现在重新算，回复意愿回到 {self.b.curve(self.b.spent()):.0%}。"
            f"记的账不动；{self.b.cfg['window_hours']:g} 小时后自动恢复按实际花费算。"
        )

    # ───────── 面板 ─────────
    def _skips_out(self, full=False):
        """今天被跳过的人：跟 core 的 snapshot 一样排（最近被跳过的在前、最多 30 个），存档键「会话|QQ 号」只在这里拆开打码"""
        pm, out = self.host.mask, []
        rows = sorted(self.b.skips.items(), key=lambda kv: -int(kv[1].get("last") or 0))[:30]
        for k, v in rows:
            conv, _, uid = str(k).rpartition("|")
            pt = pm.pt(conv.split(":", 1)[0])
            name = str(v.get("name") or "")
            row = {
                **pm.per(uid, "" if name == uid else name, pt, full),
                "where": pm.where(v.get("where") or "", pt),
                "today": v.get("n") or 0,
                "streak": len(v.get("ts") or []),
                "last": int(v.get("last") or 0),
            }
            if full and pm.raw_gid_of(v.get("where")):
                row["raw_gid"] = pm.raw_gid_of(v.get("where"))
            out.append(row)
        return out

    def _recent_out(self, x, full=False):
        """最近的决定：谁（名字首字；没名字时 core 记的是 QQ 号 → 人#…）、在哪（群#… / 私聊）"""
        pm = self.host.mask
        out = dict(x)
        out.update(pm.per_stored(x, full))
        out["where"] = pm.where(x.get("where"))
        if full and pm.raw_gid_of(x.get("where")):
            out["raw_gid"] = pm.raw_gid_of(x.get("where"))
        return out

    def _by_out(self, by):
        """火力全开 / 重新算的「谁开的」：新记的已经打过码；老存档里的名字 / QQ 号在出口打码（「面板」照写）"""
        by = str(by or "")
        if not by or by == "面板" or "*" in by or "#" in by:
            return fk.scrub_digits(by, "#")
        if by.isdigit():
            return self.host.mask.uid(by)
        return self.host.mask.name(by)

    def _top_out(self, typ, x, full=False):
        """（alive-C4）最近 24 小时花得最多的群 / 人 → 面板的一条：只有编号（群#… / 名字首字 + 人#…）和 ref；full=1 才带原号"""
        sh = x.get("s") or {}
        key = str(x.get("key") or "")
        row = {"usd": x.get("usd", 0.0), "calls": x.get("calls", 0)}
        if typ == "g":
            row.update(g=fk.scrub_digits(sh.get("g") or "群#?", "#"), gref=key)
        else:
            row.update(who=fk.scrub_digits(sh.get("who") or "", "#"), uid=fk.scrub_digits(sh.get("u") or "", "#"), uref=key)
        if full:
            raw = self.host.mask.reveal(key)
            if raw:
                raw = raw.rpartition(":")[2] if ":" in raw else raw
                row["raw_id"] = raw
                if typ == "g":
                    row["raw_gid"] = raw
        return row

    def _report_out(self, rep, full=False):
        """（B11）core 的 report → 面板：模型名 / 你填的关键字 / 看不懂的行里 5 位以上的数字换成 #；按群按人换成编号"""
        rep = dict(rep or {})
        rep["models"] = [dict(x, model=fk.scrub_digits(x.get("model"), "#"), key=fk.scrub_digits(x.get("key"), "#"))
                         for x in rep.get("models") or []]
        pr = dict(rep.get("price") or {})
        pr["user"] = [fk.scrub_digits(x, "#") for x in pr.get("user") or []]
        pr["bad"] = [fk.scrub_digits(x, "#") for x in pr.get("bad") or []]
        rep["price"] = pr
        rep["top"] = {typ: [self._top_out(typ, x, full) for x in rows] for typ, rows in (rep.get("top") or {}).items()}
        rep["advice"] = [{k: (fk.scrub_digits(v, "#") if isinstance(v, str) else v) for k, v in a.items()}
                         for a in rep.get("advice") or []]
        return rep

    def snapshot(self, full=False):
        """面板：core 的 snapshot 照旧，出口这里把人和群换成编号（full=True 时同一条里加 raw_id / raw_name / raw_gid）。
        （B11）多了 report（按天 / 用途 / 命中率 / 模型 / 按群按人 / 建议，金额是美元）、currency（显示货币：面板按它换算）、cap_yield"""
        self.b.configure(self._cfg())
        s = self.b.snapshot()
        s["skips"] = self._skips_out(full)
        s["recent"] = [self._recent_out(x, full) for x in s.get("recent") or []]
        if isinstance(s.get("full"), dict):
            s["full"] = dict(s["full"], by=self._by_out(s["full"].get("by")))
        if isinstance(s.get("reset"), dict):
            s["reset"] = dict(s["reset"], by=self._by_out(s["reset"].get("by")))
        try:
            s["report"] = self._report_out(s.get("report"), full)
            s["currency"] = self.currency()
            fn = getattr(self.host, "yield_reason", None)
            s["cap_yield"] = (fn("budget_cap") or "") if callable(fn) else ""
        except Exception as e:  # noqa: BLE001  多的这几块出错不能连累面板
            logger.debug(f"{TAG} 面板多的几块出错：{e!r}"[:200])
            s.pop("report", None)
            s["currency"] = {"code": "USD", "symbol": "$", "rate": 1.0}
            s["cap_yield"] = ""
        return s

    def web_action(self, body):
        if not isinstance(body, dict):
            body = {}
        do = str(body.get("do") or "")
        self.b.configure(self._cfg())
        if do == "full":
            h = body.get("hours")
            try:
                h = (
                    float(h)
                    if h is not None
                    else float(self.b.cfg["full_default_hours"])
                )
            except (TypeError, ValueError):
                return {"status": "error", "message": "小时数不对"}
            h = -1.0 if h < 0 else min(float(MAX_FULL_HOURS), h)
            st = self.b.set_full(h, "面板")
            logger.info(
                f"{TAG} 面板：火力全开 {Budget.full_text(st)}"
                if st["on"]
                else f"{TAG} 面板：火力全开关了"
            )
        elif do == "reset":
            self.b.reset_now("面板")
            logger.info(f"{TAG} 面板：回复意愿从现在重新算")
        elif do == "reset_clear":
            self.b.reset_clear()
            logger.info(f"{TAG} 面板：恢复按实际花费算")
        else:
            return {"status": "error", "message": f"不认识的操作：{fk.clip(do, 20)}"}
        self._save(force=True)
        return {"status": "ok", "data": self.snapshot(full=truthy(body.get("full"), False))}
