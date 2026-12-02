# -*- coding: utf-8 -*-
"""额外调模型的账本（B3：alive-budget-07 / alive-guard-09 / alive-gather-03 / alive-rhythm-12 / alive-budget-08）

活人感自己调的四种模型 —— 接话判断（judge）、尾巴含糊（tail）、冷场 / 收尾（line）、空回救援（rescue）—— 都过这里：
  - 每日上限落盘：fishkit.CostLedger 存进 state.json 的 ledger 一节，按 AstrBot 配置的时区分天，重启不清零；
    每小时上限 = 每日的四分之一、至少 5 次（fishkit 的默认：一个死循环不至于几分钟烧光一天的额度）。
  - 先占名额再调：reserve 是同步的「查 + 记」，中间没有 await，50 个并发也只放上限那么多。
  - 失败不占名额：超时 / 出错 / 回了报错 → 退回这一次（fishkit 1.1.1 的 guarded_llm / ask_yes_no 失败照占，这里补 refund）。
  - 熔断：同一用途连着失败 5 次停 10 分钟（存进 state.json 的 spend 一节，重启照停）；决策模型那一路单独算
    （「judge.decision」），它坏了只是不先问它，照样走原来的模型。
  - 到上限 / 停着：调用方退回不调模型的老做法（尾巴 → 固定多等、救援 → 不补、判断 → 算「不是」、冷场 / 收尾 → 不说）；
    同一件事日志一天只说一次。
  - 调成了：用量记进省 token 的流水（host.recording() 只看总开关：关了「开启省 token」照样记账）；决策模型那一路拿不到
    token 数，账本只记次数（按字数估的输入标「估」）。
  - 判断 / 尾巴先试 AstrBot 的决策模型：fishkit.has_decision + ask_yes_no（ledger、daily_max 必填，算进各自的上限）。
    4.29.4 起才有 context.decision（4.29.0～4.29.3 没有 → 跳过）；没配（DecisionError）fishkit 记 10 分钟不再试、不占名额。
  - 每种用途记今天：真调了几次、成了几次、超时几次、平均耗时、回答里带思考（reasoning_content / 推理 token / <think>）几次
    —— alive-budget-08：不只靠模型名认推理模型，给体检（B12）、面板（B13）看「判断模型在思考」。
  - 救援的「同一会话多少秒内只补一次」也记在这里（键是打过码的会话 key，不存 UMO 原文）。
（B13 统一做法四.5）面板「花费」页（page()）：每种用途一行 —— 用哪个模型、今天次数 / 上限、token（输入 / 命中缓存 / 输出）、
  估算花费（省 token 按天的账里这一用途的钱，按显示货币）、7 天、30 天、失败 / 熔断、「到上限以后：X 不做了，Y 照常」；
  决策模型那一路单独一行，只记次数（拿不到 token 数）。为此每种用途的「今天」多记决策模型那一路真问了几次、没成几次、
  账本里按字数估的输入多少（_Tap 记下来，主行的 token 减掉它），按天的「今天」留 31 天（30 天那一栏要用）。
"""

import inspect
import re
import time

from astrbot.api import logger

from .. import fishkit as fk
from ..core import selfcheck as SC

TAG = "[额外调用]"
FEATURES = ("judge", "tail", "line", "rescue")
NAMES = {"judge": "接话判断", "tail": "话像没说完", "line": "冷场 / 收尾", "rescue": "空回救援"}
FALLBACK = {  # 到上限 / 停着的时候，这一路退回什么
    "judge": "拿不准的一律当不是、不接",
    "tail": "话像没说完时改成固定多等几秒",
    "line": "冷场试探 / 收尾话不说",
    "rescue": "空回不补调（私聊照旧换成一句系统提示）",
}
LIMIT_KEYS = {  # 每日上限在哪一项：(分组, 键, 默认)
    "judge": ("rhythm", "judge_daily_max", 300),
    "tail": ("gather", "tail_daily_max", 200),
    "line": ("rhythm", "lines_daily_max", 60),
    "rescue": ("guard", "rescue_daily_max", 40),
}
# （复查 S2 / 统一做法一.3）判断、冷场 / 收尾退到对话模型（往往最贵）那一路、每日上限又没改过（还是默认值）时，上限按这个算；
# 用户改过就照他的。尾巴含糊不默认走对话模型（tail_use_chat_model 要自己打开），救援本来就是补对话模型那一轮，不在这里
CHAT_CAPS = {"judge": 60, "line": 20}
DEC = ".decision"  # 决策模型那一路的熔断键后缀
FAIL_TRIP = 5  # 连着失败几次就停
TRIP_SEC = 600  # 停多久
KEEP_DAYS = 31  # 每种用途的「今天」留几天（B13：花费页的「30 天」要用；以前 8 天）
COOL_CAP = 500  # 救援冷却最多记多少个会话
KINDS = ("ok", "limit", "trip", "timeout", "fail", "skip")
AFTER = {  # （B13 统一做法四.5）花费页每一行：到上限 / 停着以后，什么不做了、什么照常
    "judge": "到上限以后：拿不准的那几句不问模型、一律不接；分够的照接，被 @ / 私聊照常回",
    "tail": "到上限以后：话像没说完时不问模型、固定多等几秒；照常等他说完、照常回",
    "line": "到上限以后：冷场试探 / 收尾话不说；接话、被 @ 照常回",
    "rescue": "到上限以后：空回不补调（私聊照旧换成一句系统提示）；正常的回话照常发",
}
DEC_ROUTES = ("judge", "tail")  # 会先问 AstrBot 决策模型的两种用途
NO_TOKENS = "—（只记次数，拿不到 token 数）"


class Got:
    """一次额外调用的结果。kind：
    ok 调成了（value = LLMResponse / 决策模型的 True/False）· limit 今天（或这一小时）到上限了，没调 · trip 连着失败、停着，没调
    timeout / fail 调了没成（名额已退）· skip 这一路调不了（没接口 / 没配决策模型 / 没模型 / 上限是 0），没调、不算失败"""

    __slots__ = ("value", "kind", "why", "route", "pid", "ms")

    def __init__(self, value=None, kind="skip", why="", route="", pid="", ms=0):
        self.value, self.kind, self.why, self.route, self.pid, self.ms = value, kind, why, route, pid, ms

    @property
    def ok(self):
        return self.kind == "ok"

    def __repr__(self):  # 单测里看
        return f"Got({self.kind}, {self.route}, {self.why!r})"


class _Tap:
    """套在账本外面交给 fishkit：记下这一次占没占上名额、fishkit 自己退没退（决策模型没配）、记没记失败。
    fishkit 1.1.1 的 guarded_llm / ask_yes_no 调失败时照占名额 —— 调用方据此退回（fishkit_requests 里写了）"""

    def __init__(self, ledger):
        self._l = ledger
        self.res = None  # reserve 的结果：None = 没走到占名额那一步
        self.refunded = False
        self.failed = False
        self.dec_in = 0  # （B13）决策模型那一路：fishkit 拿不到用量、按问题的字数估了多少输入记进账本（花费页主行的 token 要减掉）
        self.dec_est = 0

    def reserve(self, feature, **kw):
        self.res = self._l.reserve(feature, **kw)
        return self.res

    def refund(self, feature, **kw):
        self.refunded = True
        return self._l.refund(feature, **kw)

    def record(self, feature, **kw):
        if not kw.get("ok", True):
            self.failed = True
        got = self._l.record(feature, **kw)
        if str(kw.get("model") or "") == "decision" and isinstance(got, dict):
            self.dec_in += _int(got.get("in")) + _int(got.get("hit"))
            self.dec_est += 1 if got.get("est") else 0
        return got

    def __getattr__(self, attr):
        return getattr(self._l, attr)


def _get(o, k):
    if o is None:
        return None
    if isinstance(o, dict):
        return o.get(k)
    try:
        v = getattr(o, k, None)
    except Exception:  # noqa: BLE001
        v = None
    if v is None:
        extra = getattr(o, "model_extra", None)  # openai 的 pydantic 对象：多给的字段在这里
        if isinstance(extra, dict):
            v = extra.get(k)
    return v


def _int(v):
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


def reasoning_of(resp):
    """这次回答带没带思考 → 推理 token 数（没给数、但有 reasoning_content / <think> → 1；没有 → 0）。
    alive-budget-08：不靠模型名猜（新的 DeepSeek 默认开思考，名字里没有 reasoner），看实际返回：
    LLMResponse.reasoning_content（两版 provider/entities.py）、原始返回 usage 里的
    completion_tokens_details.reasoning_tokens（OpenAI 兼容）/ reasoning_tokens、正文里漏出来的 <think>"""
    u = _get(_get(resp, "raw_completion"), "usage")
    n = _int(_get(_get(u, "completion_tokens_details"), "reasoning_tokens")) or _int(_get(u, "reasoning_tokens"))
    if n:
        return n
    rc = _get(resp, "reasoning_content")
    if isinstance(rc, str) and rc.strip():
        return 1
    txt = str(_get(resp, "completion_text") or "")
    return 1 if re.search(r"<think(ing)?>", txt, re.I) else 0


def _day_bucket():
    # （B13）dec_n / dec_fail：决策模型那一路真问了几次、没成几次；dec_in / dec_est：那一路账本里按字数估的输入、估了几次
    return {"n": 0, "ok": 0, "timeout": 0, "fail": 0, "ms": 0, "think": 0, "think_tok": 0,
            "decision": 0, "chat": 0, "limit": 0, "trip": 0, "skip": 0,
            "dec_n": 0, "dec_fail": 0, "dec_in": 0, "dec_est": 0}


class SpendMod:
    """活人感自己调模型的那一本账（四种用途共用）。用法：
        g = await host.spend.llm_generate("judge", provider_id=pid, prompt=…, system_prompt=…, daily_max=300, timeout=8)
        if g.ok: resp = g.value
        g = await host.spend.ask_yes_no("tail", 问题, state=…, daily_max=200, timeout=4)   # 决策模型；g.value 是 True/False
    """

    name = "spend"

    def __init__(self, host):
        self.host = host
        self.now = time.time  # 单测换成假的钟（熔断、冷却用它；账本的分天跟 AstrBot 时区，见 clock）
        self.clock = getattr(host, "clock", None) or fk.Clock(getattr(host, "context", None))
        self.ledger = fk.CostLedger(host.store, section="ledger", clock=self.clock)
        st = host.store.get("spend")
        self.trip = {str(k): float(v) for k, v in (st.get("trip") or {}).items() if isinstance(v, (int, float))}
        self.streak = {str(k): _int(v) for k, v in (st.get("streak") or {}).items()}
        days = st.get("days") if isinstance(st.get("days"), dict) else {}
        self.days = {str(d): v for d, v in days.items() if isinstance(v, dict)}
        self.cool = fk.Expiring(st.get("cool") if isinstance(st.get("cool"), dict) else None)
        self._said = {}  # (用途, 什么事) → 哪天在日志里说过（同一件事一天只说一次）
        host.store.register("spend", self.dump)

    def dump(self):
        self.cool.prune(self.now())
        if len(self.cool.d) > COOL_CAP:  # 只涨不跌的表：满了只留最近的
            keep = sorted(self.cool.d.items(), key=lambda kv: -float((kv[1] or {}).get("until") or 0))[:COOL_CAP]
            self.cool.d = dict(keep)
        return {
            "trip": {k: v for k, v in self.trip.items() if v > self.now()},
            "streak": {k: v for k, v in self.streak.items() if v},
            "days": self.days,
            "cool": self.cool.dump(),
        }

    def _mark(self):
        try:
            self.host.store.mark()
        except Exception:  # noqa: BLE001
            pass

    # ───────── 配置 / 上限 ─────────
    def limit_of(self, feat):
        """这一路的每日上限（配置里那一项；填错按默认；0 = 这一路不调）"""
        g, k, d = LIMIT_KEYS.get(feat, ("", "", 0))
        if not g:
            return 0
        try:
            v = self.host.sub(g).get(k, d)
            return max(0, int(float(d if v is None else v)))
        except (TypeError, ValueError):
            return int(d)
        except Exception:  # noqa: BLE001
            return int(d)

    def limit_changed(self, feat):
        """这一路的每日上限用户改过没有（配置里没有 / 还是默认值 = 没改过）"""
        g, k, d = LIMIT_KEYS.get(feat, ("", "", 0))
        if not g:
            return False
        try:
            v = self.host.sub(g).get(k)
            return v is not None and int(float(v)) != int(d)
        except Exception:  # noqa: BLE001  读不懂：当改过（照他填的那一项走，不替他压）
            return True

    def chat_cap(self, feat, daily=None):
        """（复查 S2）这一路退到对话模型时的每日上限：上限没改过 → min(配置, CHAT_CAPS)；改过 → 照他的。不在 CHAT_CAPS 里的照旧"""
        daily = self.limit_of(feat) if daily is None else _int(daily)
        cap = CHAT_CAPS.get(str(feat))
        if cap is None or self.limit_changed(feat):
            return daily
        return min(daily, cap)

    def limit_route(self, feat, route):
        """面板 / 体检用：这一路（provider / chat / decision）实际按几次算"""
        return self.chat_cap(feat) if route == "chat" else self.limit_of(feat)

    def day(self, now=None):
        return self.ledger.day(now)

    def used(self, feat):
        return self.ledger.used(str(feat))

    def blocked(self, feat, daily_max=None):
        """调之前先看一眼（不占名额）：停着 / 今天到上限 → 原因；能调 → ''（真正的「查 + 记」在 reserve 里）。
        今天到上限的，日志一天说一次（跟 reserve 没占上时说的是同一句）"""
        feat = str(feat)
        daily = self.limit_of(feat) if daily_max is None else _int(daily_max)
        if daily <= 0:
            return "每天上限是 0（这一路不调）"
        until = self.tripped(feat)
        if until:
            return f"连着失败 {FAIL_TRIP} 次，停到 {self.clock.hm(until)}"
        if self.used(feat) >= daily:
            why = f"今天已经调了 {fk.fmt_count(daily)} 次（上限）"
            self._say_limit(feat, why)
            self._perf(feat, Got(kind="limit", why=why))
            return why
        return ""

    def _say_limit(self, feat, why):
        """到上限：日志一天说一次（每小时的上限、每天的上限分开说）"""
        hour = "小时" in str(why or "")
        self._say(
            feat, "limit:hour" if hour else "limit:day",
            f"{NAMES.get(feat, feat)}：{self._limit_text(feat, why)}，{'这一小时' if hour else '今天'}{FALLBACK.get(feat, '这一路不调')}"
            + ("" if hour else f"（上限在配置里改：{self._limit_where(feat)}，面板「体检明细」里也能直接改；按{self.clock.label()}分天）"),
        )

    @staticmethod
    def _limit_where(feat):
        """（v0.7.0 十一.1）这一路每天上限是配置里哪一项（fishkit 的位置表：中文名、在哪一组、先开哪个开关）"""
        g, k, _ = LIMIT_KEYS.get(feat, ("", "", 0))
        return SC.where_of(f"plugin:{g}.{k}") if g else "配置里"

    # ───────── 熔断 ─────────
    def tripped(self, brk):
        """→ 停到几点（Unix 秒）/ 0（没停）。到点了自动恢复（日志说一次）"""
        u = float(self.trip.get(brk) or 0)
        if not u:
            return 0.0
        if self.now() < u:
            return u
        self.trip.pop(brk, None)
        self._mark()
        self._say(brk, "back", f"{self._label(brk)}：停够 10 分钟了，恢复调用")
        return 0.0

    def _label(self, brk):
        feat, _, route = str(brk).partition(".")
        return NAMES.get(feat, feat) + ("（决策模型）" if route == "decision" else "")

    def _fail(self, brk, got):
        n = self.streak.get(brk, 0) + 1
        if n >= FAIL_TRIP:
            until = self.now() + TRIP_SEC
            self.trip[brk] = until
            self.streak[brk] = 0
            feat = str(brk).partition(".")[0]
            back = "先不问决策模型、照样走原来的模型" if brk.endswith(DEC) else FALLBACK.get(feat, "这一路不调")
            self._say(
                brk, "trip",
                f"{self._label(brk)}连着失败 {FAIL_TRIP} 次（最后一次：{fk.clip(got.why, 40)}），先停 10 分钟（到 {self.clock.hm(until)}）："
                f"这段时间{back}；一直这样就去看看模型 / 中转站",
                level="warning",
            )
        else:
            self.streak[brk] = n
        self._mark()

    def _ok(self, brk):
        if self.streak.get(brk):
            self.streak[brk] = 0
            self._mark()

    def _say(self, feat, what, msg, level="info"):
        """同一件事日志一天只说一次（msg 由调用方拼好：不带号码、不带名字）"""
        k = (str(feat), str(what))
        day = self.day()
        if self._said.get(k) == day:
            return False
        if len(self._said) > 200:
            self._said.clear()
        self._said[k] = day
        try:
            getattr(logger, level)(f"{TAG} {msg}"[:300])
        except Exception:  # noqa: BLE001
            pass
        return True

    def note_missing(self, feat, pid):
        """配置里选的模型找不到了（删了 / 改了名）：这一路跳过它，日志一天说一次"""
        self._say(feat, "missing:" + str(pid)[:40],
                  f"{NAMES.get(feat, feat)}：配的模型「{fk.clip(fk.scrub_digits(pid, '#'), 24)}」找不到了（删了 / 改了名？），这次跳过它")

    def exists(self, pid):
        """配置里选的模型还在不在（get_provider_by_id 两版都是同步的；拿不到这个接口 → 当它在）"""
        fn = getattr(getattr(self.host, "context", None), "get_provider_by_id", None)
        if not callable(fn):
            return True
        try:
            p = fn(str(pid))
        except Exception:  # noqa: BLE001
            return True
        if inspect.isawaitable(p):  # 以后改成 async 了：这里不等（关掉协程，免得报 never awaited），当它在
            try:
                p.close()
            except Exception:  # noqa: BLE001
                pass
            return True
        return p is not None

    # ───────── 救援冷却 ─────────
    def cool_key(self, conv):
        """会话 → 冷却用的键（打过码的 12 个字母，存档里不放 UMO 原文）"""
        try:
            return self.host.mask.m.key("s", str(conv or ""))
        except Exception:  # noqa: BLE001
            return "s:" + str(abs(hash(str(conv or ""))))[:4]

    def cooling(self, ck):
        """→ 还要冷却几秒（0 = 不在冷却）"""
        if self.cool.get(ck, None, now=self.now()) is None:
            return 0.0
        return max(0.0, self.cool.until(ck) - self.now())

    def cool_put(self, ck, sec):
        if float(sec or 0) > 0:
            self.cool.put(ck, True, ttl=float(sec), now=self.now())
            self._mark()

    # ───────── 今天的数（每种用途）─────────
    def _bucket(self, feat):
        day = self.day()
        if day not in self.days:
            self.days[day] = {}
            for d in sorted(self.days)[:-KEEP_DAYS]:
                self.days.pop(d, None)
        b = self.days[day].setdefault(str(feat), _day_bucket())
        for k, v in _day_bucket().items():  # 存档缺了哪项（老版本 / 手改过）也不会 KeyError
            b.setdefault(k, v)
        return b

    def _perf(self, feat, got, tap=None):
        b = self._bucket(feat)
        if tap is not None and (tap.dec_in or tap.dec_est):  # （B13）决策模型那一路按字数估进账本的输入：花费页主行减掉
            b["dec_in"] += _int(tap.dec_in)
            b["dec_est"] += _int(tap.dec_est)
        if got.kind in ("limit", "trip", "skip"):
            b[got.kind] += 1
        else:
            b["n"] += 1
            b["ms"] += _int(got.ms)
            if got.route == "decision":
                b["dec_n"] += 1
                if got.kind != "ok":
                    b["dec_fail"] += 1
            if got.kind in ("ok", "timeout", "fail"):
                b[got.kind] += 1
            if got.kind == "ok" and got.route == "decision":
                b["decision"] += 1
            elif got.kind == "ok" and got.route == "chat":
                b["chat"] += 1
            if got.kind == "ok" and got.route != "decision":
                t = reasoning_of(got.value)
                if t:
                    b["think"] += 1
                    b["think_tok"] += t if t > 1 else 0
        self._mark()

    def today(self, feat=None):
        """今天的数：{用途: {n 真调了几次, ok, timeout, fail, ms 总耗时, think 回答带思考几次, decision / chat 走哪一路成了几次,
        limit / trip / skip 没调的几次}}（给体检 B12、面板 B13）"""
        out = {f: dict(_day_bucket(), **((self.days.get(self.day()) or {}).get(f) or {})) for f in FEATURES}
        return out.get(feat, _day_bucket()) if feat else out

    # ───────── 结算 ─────────
    def _settle(self, feat, brk, got, tap, value, why, scope=""):
        """fishkit 调完以后：看这一次走到了哪一步 → 填好 got（失败的退名额、记熔断）"""
        if tap.res is None:  # 没走到占名额（没接口 / 没配决策模型 / 没模型 / 上限是 0）
            got.kind, got.why = "skip", str(why or "没调")
        elif not tap.res[0]:
            got.kind = "limit"
            got.why = str(tap.res[1] or why or "到上限了")
            self._say_limit(feat, got.why)
        elif tap.refunded:  # fishkit 自己退了（决策模型没配：10 分钟内不再试）
            got.kind, got.why = "skip", str(why or "没配决策模型")
        elif tap.failed or value is None:
            try:
                self.ledger.refund(feat, scope=scope)  # 失败不占名额（fishkit 1.1.1 照占，这里退回）
            except Exception:  # noqa: BLE001
                pass
            got.kind = "timeout" if "超时" in str(why or "") else "fail"
            got.why = str(why or "模型回了报错")
            self._fail(brk, got)
        else:
            got.kind, got.value = "ok", value
            self._ok(brk)
        self._perf(feat, got, tap)
        return got

    @staticmethod
    def _limit_text(feat, why):
        s = str(why or "")
        if "小时" in s:
            return "最近一小时调够了（每小时上限 = 每天的四分之一、至少 5 次）"
        m = re.search(r"调了\s*(\S+)\s*次", s)
        return f"今天调够了（{m.group(1)} 次）" if m else "今天调够了"

    def _record_budget(self, feat, got, umo=""):
        """调成了：用量也记进省 token 的流水（只看总开关；关了「开启省 token」照样记账）。
        （B11）provider_id 让省 token 查模型名、接口（按模型的价）；umo 让它算在这个群 / 这个人头上（按群按人记账）"""
        b = getattr(self.host, "budget", None)
        rec = getattr(self.host, "recording", None)
        try:
            if b is None or (callable(rec) and not rec()):
                return
            b.record_usage(got.value, provider_id=got.pid, purpose=feat, umo=umo)
        except Exception as e:  # noqa: BLE001  记账出错不影响这次调用
            logger.debug(f"{TAG} 记进省 token 出错：{e!r}"[:200])

    # ───────── 调模型 ─────────
    async def llm_generate(self, feature, *, provider_id, prompt, daily_max, timeout, system_prompt=None,
                           hourly_max=None, scope="", route="provider", contexts=None, umo=""):
        """带上限、带记账的一次 context.llm_generate（fishkit.guarded_llm）→ Got（value = LLMResponse）。
        route：provider（插件配置里选的模型）/ chat（对话模型）—— 只用来记「走哪一路」；
        umo（B11，可选）：这次是为哪个会话调的（省 token 按群 / 按人记账用，不进日志）"""
        feat = str(feature)
        got = Got(route=route, pid=str(provider_id or "").strip())
        if _int(daily_max) <= 0:
            got.why = "每天上限是 0（这一路不调）"
            return self._settle(feat, feat, got, _Tap(self.ledger), None, got.why, scope)
        until = self.tripped(feat)
        if until:
            got.kind, got.why = "trip", f"连着失败 {FAIL_TRIP} 次，停到 {self.clock.hm(until)}"
            self._perf(feat, got)
            return got
        if not got.pid:
            got.why = "没有可用的模型"
            return self._settle(feat, feat, got, _Tap(self.ledger), None, got.why, scope)
        tap = _Tap(self.ledger)
        t0 = time.monotonic()
        try:
            resp, why = await fk.guarded_llm(
                self.host.context, provider_id=got.pid, prompt=prompt, ledger=tap, daily_max=_int(daily_max),
                system_prompt=system_prompt, contexts=contexts, feature=feat, hourly_max=hourly_max, scope=scope,
                timeout=float(timeout),
            )
        except Exception as e:  # noqa: BLE001  fishkit 自己不往外抛；万一抛了也当这一次失败
            resp, why = None, f"出错：{type(e).__name__}"
            if tap.res and tap.res[0]:
                tap.failed = True
        got.ms = int((time.monotonic() - t0) * 1000)
        got = self._settle(feat, feat, got, tap, resp, why, scope)
        if got.ok:
            self._record_budget(feat, got, umo)
        return got

    async def ask_yes_no(self, feature, question, *, daily_max, state=None, timeout=8.0, hourly_max=None, scope=""):
        """先问 AstrBot 的决策模型（fishkit.ask_yes_no，算进这一路的每日上限）→ Got（value = True / False）。
        没有接口（4.29.0～4.29.3）/ 没配（DecisionError：10 分钟内不再试、不占名额）→ kind=skip，调用方走原来的模型"""
        feat = str(feature)
        brk = feat + DEC
        got = Got(route="decision", pid="decision")
        if not fk.has_decision(getattr(self.host, "context", None)):
            got.why = "这个 AstrBot 没有决策模型接口（4.29.4 起才有）"
            return got
        if _int(daily_max) <= 0:
            got.why = "每天上限是 0（这一路不调）"
            return self._settle(feat, brk, got, _Tap(self.ledger), None, got.why, scope)
        until = self.tripped(brk)
        if until:
            got.kind, got.why = "trip", f"决策模型连着失败 {FAIL_TRIP} 次，停到 {self.clock.hm(until)}"
            self._perf(feat, got)
            return got
        tap = _Tap(self.ledger)
        t0 = time.monotonic()
        try:
            ans, why = await fk.ask_yes_no(
                self.host.context, str(question), ledger=tap, daily_max=_int(daily_max), state=state,
                timeout=float(timeout), feature=feat, hourly_max=hourly_max, scope=scope,
            )
        except Exception as e:  # noqa: BLE001
            ans, why = None, f"决策模型出错：{type(e).__name__}"
            if tap.res and tap.res[0] and not tap.refunded:
                tap.failed = True
        got.ms = int((time.monotonic() - t0) * 1000)
        return self._settle(feat, brk, got, tap, ans, why, scope)

    # ───────── 面板 / 体检 ─────────
    def snapshot(self, full=False):
        """面板：每种用途今天用了几次 / 上限、失败、超时、平均耗时、带思考几次、停到几点；按模型分的次数和 token。
        模型名里 5 位以上的数字换成 #（面板里不放长数字）"""
        s = self.ledger.stats()
        by = s.get("by") or {}
        perf = self.today()
        feats = {}
        for f in FEATURES:
            b, p = by.get(f) or {}, perf[f]
            n = p.get("n") or 0
            feats[f] = {
                "name": NAMES[f],
                "used": int(b.get("calls", 0)),
                "max": self.limit_of(f),
                "fail": int(b.get("fail", 0)),
                "tokens": int(b.get("in", 0)) + int(b.get("hit", 0)) + int(b.get("out", 0)),
                "est": bool(b.get("est")),
                "attempts": n,
                "ok": p.get("ok", 0),
                "timeout": p.get("timeout", 0),
                "avg_ms": int(p.get("ms", 0) / n) if n else 0,
                "think": p.get("think", 0),
                "decision": p.get("decision", 0),
                "chat": p.get("chat", 0),
                "skipped": {k: p.get(k, 0) for k in ("limit", "trip", "skip")},
                "trip_until": int(self.trip.get(f) or 0) if self.trip.get(f, 0) > self.now() else 0,
                "decision_trip_until": int(self.trip.get(f + DEC) or 0) if self.trip.get(f + DEC, 0) > self.now() else 0,
            }
        models = {fk.scrub_digits(str(k), "#"): {kk: v.get(kk, 0) for kk in ("calls", "fail", "in", "hit", "out", "est")}
                  for k, v in (s.get("models") or {}).items()}
        return {
            "day": self.day(),
            "tz": self.clock.label(),
            "features": feats,
            "models": models,
            "summary": fk.scrub_digits(self.ledger.summary(names=NAMES), "#"),
            "decision": fk.has_decision(getattr(self.host, "context", None)),
        }

    # ───────── 面板「花费」页（B13 统一做法四.5）─────────
    def _days(self, n, now=None):
        """最近 n 天的日期（按 AstrBot 时区，今天在前、不重复）"""
        now = self.now() if now is None else float(now)
        out = []
        for i in range(int(n) + 1):  # 夏令时 / 时区换过：多看一天，凑够 n 个不同的日期
            d = self.clock.day(now - i * 86400)
            if d not in out:
                out.append(d)
            if len(out) >= n:
                break
        return out

    def _usd(self, feat, days):
        """省 token 按天的账里这一用途的钱（美元；只有选的模型 / 对话模型那一路记钱，决策模型那一路拿不到 token 数、不记）"""
        try:
            bd = self.host.budget.b.days
        except Exception:  # noqa: BLE001  没有省 token 的账：当 0
            return 0.0
        total = 0.0
        for d in days:
            p = ((bd.get(d) or {}).get("p") or {}).get(feat)
            try:
                total += float((p or [0.0])[0] or 0.0)
            except (TypeError, ValueError, IndexError):
                continue
        return total

    def _led(self, feat, days):
        """账本里这一用途这几天的 {calls, fail, in, hit, out, est}（两路加在一起）"""
        out = {"calls": 0, "fail": 0, "in": 0, "hit": 0, "out": 0, "est": 0}
        dd = self.ledger.d.get("days") or {}
        for d in days:
            b = ((dd.get(d) or {}).get("by") or {}).get(feat) or {}
            for k in out:
                out[k] += _int(b.get(k))
        return out

    def _perf_sum(self, feat, days, key):
        return sum(_int(((self.days.get(d) or {}).get(feat) or {}).get(key)) for d in days)

    def page(self, models=None, now=None):
        """花费页的数据（只有数，没有原话；钱是美元，面板按 currency 换算）：
        {day, tz, currency, total, rows: [{feat, route: provider / decision, name, model, used, max, tok, usd, d7, d30, fail, trip, after}], note}
        models：{用途: 「用哪个模型」那一格的字}（main 按配置算好的；没给就不写）"""
        now = self.now() if now is None else float(now)
        models = models or {}
        today, d7, d30 = self._days(1, now), self._days(7, now), self._days(30, now)
        dec_api = fk.has_decision(getattr(self.host, "context", None))
        rows = []
        tot = {"used": 0, "max": 0, "tok": 0, "usd": 0.0, "usd7": 0.0, "usd30": 0.0, "calls7": 0, "calls30": 0}
        for f in FEATURES:
            perf = self.today(f)
            led = self._led(f, today)
            dec_ok = _int(perf.get("decision"))
            tok = {"in": max(0, led["in"] - _int(perf.get("dec_in"))), "hit": led["hit"], "out": led["out"],
                   "est": max(0, led["est"] - _int(perf.get("dec_est")))}
            l7, l30 = self._led(f, d7), self._led(f, d30)
            dec7, dec30 = self._perf_sum(f, d7, "decision"), self._perf_sum(f, d30, "decision")
            until = float(self.trip.get(f) or 0)
            row = {
                "feat": f, "route": "provider", "name": NAMES[f], "model": fk.scrub_digits(str(models.get(f) or ""), "#"),
                "used": self.used(f), "max": self.limit_of(f), "calls": max(0, self.used(f) - dec_ok),
                "tok": tok, "usd": self._usd(f, today),
                "d7": {"calls": max(0, l7["calls"] - dec7), "usd": self._usd(f, d7)},
                "d30": {"calls": max(0, l30["calls"] - dec30), "usd": self._usd(f, d30)},
                "fail": _int(perf.get("fail")) + _int(perf.get("timeout")) - _int(perf.get("dec_fail")),
                "trip": self.clock.hm(until) if until > now else "",
                "after": AFTER.get(f, ""),
                "skipped": {k: _int(perf.get(k)) for k in ("limit", "trip")},
            }
            if f in CHAT_CAPS:  # （复查 S2）留空退到对话模型那一路：上限没改过时按更低的算 —— 花费页写明
                cap = self.chat_cap(f)
                row["chat_cap"] = cap
                if cap < row["max"]:
                    row["after"] += f"；留空退到对话模型（往往最贵）时每天最多 {fk.fmt_count(cap)} 次（上限没改过，按更低的算）"
            row["fail"] = max(0, row["fail"])
            rows.append(row)
            tot["used"] += row["used"]
            tot["max"] += row["max"]
            tot["tok"] += tok["in"] + tok["hit"] + tok["out"]
            tot["usd"] += row["usd"]
            tot["usd7"] += row["d7"]["usd"]
            tot["usd30"] += row["d30"]["usd"]
            tot["calls7"] += row["d7"]["calls"] + dec7
            tot["calls30"] += row["d30"]["calls"] + dec30
            if f in DEC_ROUTES and (dec_api or dec_ok or dec30 or _int(perf.get("dec_n"))):
                du = float(self.trip.get(f + DEC) or 0)
                rows.append({
                    "feat": f, "route": "decision", "name": f"{NAMES[f]} · 先问 AstrBot 决策模型", "model": "AstrBot 的决策模型",
                    "used": dec_ok, "max": self.limit_of(f), "calls": dec_ok, "tok": None, "usd": None, "no_tok": NO_TOKENS,
                    "d7": {"calls": dec7, "usd": None}, "d30": {"calls": dec30, "usd": None},
                    "fail": _int(perf.get("dec_fail")), "trip": self.clock.hm(du) if du > now else "",
                    "after": "跟上面那一行共用每天的上限；决策模型没配 / 没答上：退回上面那一路",
                })
        try:
            cur = self.host.budget.currency()
            spent = self.host.budget.money(tot["usd"])
        except Exception:  # noqa: BLE001  省 token 那边出错：按美元写
            cur, spent = {"code": "USD", "symbol": "$", "rate": 1.0}, f"${tot['usd']:.4f}"
        return {
            "day": self.day(now),
            "tz": self.clock.label(),
            "currency": cur,
            "total": tot,
            "head": f"今天额外花了约 {spent}（只算活人感自己调的模型，不含正常回话）",
            "rows": rows,
            "decision": bool(dec_api),
            "note": "正常回话（主回复）的钱在面板「省 token」那一块：按天 / 按用途 / 缓存命中率 / 花得最多的群和人（打码）",
        }
