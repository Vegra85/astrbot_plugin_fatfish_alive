# -*- coding: utf-8 -*-
"""兜底（新）：借 mindscape 的思路。四件事，各一个开关：
  1. 报错拦截：AstrBot 调模型出错时会把「Error occurred during AI execution…」这类报错原样发到聊天里 → 拦下不发（默认开）
  2. 空回复救援：模型只回了 <think> 思考、没有正文 → 补调一次模型要一句正文；还是空就不发（默认开）
  3. 草稿外泄（v0.4.1）：回复开头漏出来模型的英文草稿（「Question: … Answer: … Short.」）→ 去掉；整条都是草稿 → 跟空回一样补调一次，还是没有就不发（默认开）
  4. 去 AI 腔：「作为一个AI」「希望对你有帮助」这类客服腔，提醒模型别用、发出去前再去掉（默认关：语气交给人设自己管）
  5. 私聊回不上时说一声（v0.4.3，借作者自己的 QQ 机器人 11-07 v1.17.25 的「不玩消失」）：私聊里模型报错、空回补救也没要到、
     整条都是草稿 —— 以前什么都不发，对方那边就是它突然不理人了 → 换成一句系统提示（同一个人 30 分钟最多一次；群里照旧不发）
报错拦截 / 草稿外泄 / 去 AI 腔 在发送前拦（on_decorating_result）；空回复救援 两处：发送前（只有 <think> 的那种）、模型回完（什么都没回的那种）
隐私打码（alive-03）：记下的报错原文（面板「兜底（今天）」、日志）先去掉密钥（sk- / Bearer / key=…）、把 5 位以上的数字换成 #，再截；
  补救时给模型看的最近几句：没名字的群友写「某人」（不放 QQ 号）。
补调走额外调用的账本（B3：alive-guard-09，modules/spend_mod.py）：每天最多 rescue_daily_max 次（默认 40，落盘；0 = 不补）、
  同一会话 rescue_cooldown_sec 秒（默认 60）内只补一次、连着失败 5 次停 10 分钟；到上限 / 冷却 / 停着 = 补救失败（私聊照旧换系统提示、
  群里不发）；补调用 rescue_provider（留空 = 当前对话模型），带人设和群里最近几句照旧；用量照样记进省 token。
B4（alive-guard-02 / alive-ux-03 / alive-rhythm-10）：
  - 认报错先问 fishkit（fk.error_reply_reason：4.30 的 _llm_error_code、人格自定义的报错文案、中英俄日的 ERROR_HEADS），再看 ERR_HEAD
    （新认插件报错「:(」、英文「LLM response error:」、内容安全那句英文）。人格里自定义的报错文案是用户自己写的：照发，只记一笔。
  - 插件报错（on_plugin_error，main.py 挂最低优先级）：群里 stop_event（AstrBot 两版都先看 is_stopped，停了就不发那句「:(」）；
    私聊不停，那句到发送前这一步换成「回不上时说一声」；记哪个插件、异常类型（不记异常原文）。block_plugin_errors 关掉就照原样发。
  - 内容安全那句英文提示：群里私聊都不发；不算「回不上」，不换系统提示。
  - 报错按原因分类（core/guard.classify_error，拿完整原文分）：_note 存类别 + 打码的原文；日志那一行带类别；面板按类别计数；
    10 分钟里同一类 ≥ 3 次 → snapshot 里给一条横条（alert，面板 B13 画）。脱敏先试 AstrBot 自带的 redact_sensitive_text，再过本插件的。
  - on_agent_done（两版都有）：这一轮报错了（fk.agent_outcome：4.30 看 run_end_reason，4.29.4 看 role=err）→ 计数、按完整原文分类
    （4.30 上接口报错的原因只有这里拿得全）；同一轮在发送前那一步又看到报错时不重复算类别。
  - 补救带的人设改用 fk.session_persona（这个会话真用的那个：/persona 切的、会话规则指定的；[%None] = 不带人设）。
B5（发出去之前洗干净：alive-guard-05 / -01 / send-08 / C2 / guard-03 / -06 / send-16 / -17 / guard-04 / send-12 / guard-13 / -16）：
  发送前那一步按这个顺序洗（规则都在 core/guard.py，各自一个开关；代码块、引号里的不动）：
    报错（所有结果，照旧）→ 去思考 strip_think（所有结果）→ 工具调用标记 strip_tool_markup（所有结果）
    —— 下面只在 res.is_llm_result() 为真时做（别的插件的指令回复不碰；拿不到这个方法 = 老版本 / 假结果，照旧都做）——
    → 回声 strip_echo → 草稿 → 截断收尾（on_llm_resp 读到 finish_reason=length 才切）→ 去 AI 腔 / 口癖 / emoji（一组开关一个清理函数）
    → 刷屏折叠 → 复读（跟她 10 分钟内发过的最近 5 条比）。
  - 洗完一个字都不剩（只剩思考 / 只剩标记 / 只剩抄来的格式）→ 补调一次（B3 的救援额度：rescue_daily_max / 冷却 / 熔断），
    补不到 → 私聊换系统提示、群里不发；别的插件的指令回复洗空了不补调、直接不发。
  - 复读：有人找她（@ / 唤醒 / 引用她 / 私聊，跟 budget.never_skip_sought 同一口径：pick_kind 是 private / direct）→ 补调一次，
    给模型的只写事实「你上一条已经发过：「前 20 字」」（E1）；还是重的 → 群里不发、私聊照发；她自己挑着接 / 接话的那条 → 直接不发（不补调）。
    她发过的（每个会话最近 5 条、只在内存里）在 after_message_sent 里记（main.after_sent → after_sent）。
  - 改了的对话记录跟着改一次（4.29 用 _ACTIVE_AGENT_RUNNERS 那一轮的最后一条；4.30 改不了 → host.bump("hist_fix_fail")，只计数）：
    一条消息不管洗了几样，只改一次、只记一次。补调换掉的 → 记录换成发出去的那句；整条不发 → 这一轮两句都不存。
  - 去 AI 腔（默认关）不再往提示里加 AI_TONE_RULE（E1：给模型的只写事实，不写示范句 / 语气要求）；on_llm_req 留着、什么都不做。
  - 防伪造 neutralize 多认 AstrBot 自己的段落标记（core/guard.neutral_ctx：system_reminder / END CONTEXT / [DIRECTED AT YOU]，
    按位置认 AstrBot 自己插的；群友打的标成他打的字）；只看他说的话和请求里别人加的段落，系统提示照旧只管「[群聊节奏]」，内部那一轮不管。
B6（兜底：工具发的话 / 补调回路 / 报错通知：alive-guard-07 / -08 / -10）：
  - 模型用 send_message_to_user 发到当前会话（session 留空 / 裸会话号补全后跟当前一样）：这个工具直接 context.send_message、不经过发送前。
    main 挂 on_using_llm_tool → on_tool：plain 段照发送前那一步的同一套开关原地洗（钩子拿到的 dict 就是随后执行用的那个，两版都是；
    原地洗了，AstrBot 发送那一步「最终回复跟工具发的一样就不再发」才对得上）；洗空了 / 是 [[不说]] → fk.block_send_tool（工具报错一次、这次不发）；
    跨会话的、带图 / 语音 / 视频 / 文件的不动。开关 wash_tool_send（默认开）。真发出去的那几句（AstrBot 记的）main.note_tool_sends 记成她说过的话。
  - 这一轮工具已经发过话（tool_spoke）：最终空回 / 只剩思考 / 整条草稿 / 跟刚说的重了 / [[不说]] → 不补调、不说「没回上」、这条不发
    （tool_mute：事件不停，对话记录照存、最后那条换成工具发出去的那句）—— 别双发。
  - 补调（_rescue）：给模型的只写事实（RESCUE_FACT「你上一次没有给出正文」+ 前文 +「这一轮要回的是…」，E1）；私聊带这一轮请求里前面几句
    （on_llm_req 从 req.contexts 读，≤ 6 条 × 200 字、去图；只读不改）。「什么都没回」那种补到了：4.29 写回 resp.completion_text
    （_write_back：探测这个会话正在跑的那一轮就是这个事件、final_llm_resp 就是这个 resp、不是流式），走正常的发送前 → 发消息 → 发完 → 存记录，
    记录里最后那条没有文字段就补一个；4.30 / 探测没过 → 照旧 event.send（host.bump("rescue_direct")）。
  - 报错私信 AstrBot 管理员（notify_admin，默认关）：Key 无效 / 余额不足一出现就发，别的类 10 分钟同一类 ≥ 5 次才发，内容安全不发；
    同一类 notify_gap_min 分钟（默认 360）最多一条、每天所有类最多 10 条（落盘）；只发 admins_id 里的数字 QQ（context.send_message 到
    「QQ 平台:FriendMessage:QQ号」，后台发、失败只记日志）；内容只有类别 / 次数 / 时间 / 打码的会话 / 打码的报错开头 120 字 / 去哪改。
"""

import asyncio
import importlib
import re
import time
from collections import deque

from astrbot.api import logger
from astrbot.api.event import MessageChain, MessageEventResult
import astrbot.api.message_components as Comp

from .. import fishkit as fk
from ..core.angel import release_angel
from ..core.budget import SOUGHT_KINDS, pick_kind
from ..core.conf import truthy
from .privacy import member_names, redact
from ..core.guard import (
    ERR_KINDS,
    ERR_NAMES,
    ERR_ORDER,
    THINK,
    THINK_OPEN,
    TONE_WORDS,
    EXTRA_MIN,
    classify_error,
    collapse_repeats,
    dup_of,
    has_think,
    is_error_text,
    neutral_ctx,
    neutral_marks,
    norm,
    plugin_of,
    strip_ai_tone,
    strip_draft,
    strip_echo,
    strip_emoji,
    strip_extra,
    strip_think,
    strip_tool_markup,
    think_only,
    trim_cut,
    cut_by_length,
    cap_chars,
    DUP_KEEP,
    # （B6）补调给模型看的、报错私信管理员
    ADMIN_WHERE,
    NOTIFY_DAY_MAX,
    NOTIFY_GAP_MIN,
    NOTIFY_HEAD,
    NOTIFY_WIN,
    RESCUE_CTX,
    RESCUE_CTX_LEN,
    RESCUE_FACT,
    context_lines,
    dup_fact,
    notify_text,
    notify_why,
    rescue_prompt,
)
from ..core.rhythm import SILENT

TAG = "[兜底]"
KEYS = (
    "errors", "think_stripped", "rescued", "rescue_failed", "tone", "fake_mark", "draft", "fail_notice",
    "plugin_err",  # （B4）插件报错（「:(」那句）没发到群里 / 私聊换成了系统提示
    "persona_err",  # （B4）模型出错、发的是人格里自定义的报错文案（照发，只记一笔）
    "agent_err",  # （B4）on_agent_done 报这一轮出错（4.30 的 run_end_reason / 4.29.4 的 role=err）
    "safety",  # （B4）AstrBot 内容安全那句英文提示没发出去
    # （B5）发出去之前洗干净
    "tool_markup",  # 去掉了工具调用标记 / [object Object]
    "echo",  # 去掉了抄来的群聊记录格式
    "dup",  # 复读：补调换了一句 / 没发 / 私聊照发
    "repeat",  # 一条里同一句刷了 3 遍以上，折成 1 遍
    "cut",  # 被字数上限截断，切到了句末
    "extra",  # 口癖表里的字从开头 / 结尾删了
    "emoji",  # 去掉了 emoji
    # （B6）工具发的话 / 补调回路 / 报错通知
    "tool_wash",  # 模型用 send_message_to_user 发的话洗过了（原地改）
    "tool_block",  # 模型用工具发的话洗完什么都不剩 / 是 [[不说]]：这次不发（工具报错一次）
    "tool_done",  # 这一轮已经用工具发过话：最后空回 / 只剩思考 / 重了的那条不补调、不发
    "notified",  # 报错私信了管理员几次
    "capped",  # （B10 alive-guard-14）群里一条超过 group_max_chars：切到句末、后面的没发
    "quiet_empty",  # （复查 S4）群里没人找她的那一轮洗空了：当她选了不说，不补调
    "stream_done",  # （复查 S13）流式已经发完的那一轮（STREAMING_FINISH）：只记数，不拦不补
)
NOTE_LEN = 60  # 面板「兜底（今天）」里原话预览最多几个字（统一做法一.2：面板 60 字）
SAID_CAP = 500  # 复读要比的「她最近发过的」最多记多少个会话（只在内存里）
MAX_ADMINS = 5  # 报错私信最多发给几个管理员
_QQ_ID = re.compile(r"[1-9][0-9]{4,11}")  # admins_id 里像 QQ 号的（默认的「astrbot」是网页账号，不算）
FAIL_NOTICE = "（系统提示）这会儿连不上模型，刚才那条没回上，过一会儿再发一次试试。"
PLUGIN_NOTICE = "（系统提示）刚才那条没处理成（插件出错了），过一会儿再试试。"
MAX_NOTICED = 500
RESCUE_DAILY_MAX = 40  # （B3）空回救援每天最多补调几次（配置 rescue_daily_max 的默认；0 = 不补）
RESCUE_COOLDOWN = 60  # （B3）同一个会话多少秒内只补一次（rescue_cooldown_sec 的默认；0 = 不限）
ALERT_WIN = 600  # （B4 ux-03）多少秒里
ALERT_MIN = 3  # 同一类报错出现几次就给面板一条横条
ERR_LOG_MAX = 60  # 记最近几次报错的（时间, 类别）
NO_ALERT = ("safety",)  # AstrBot 自己的内容安全提示：是群友说了会被拦的词，不是服务出了问题，不出横条
_REDACT = []  # AstrBot 自带的 redact_sensitive_text（懒加载一次；拿不到存 None）


def _bare_think(text):
    """模型回完那一步看「什么都没回」用的老规则：只去成对的 <think>/<thinking> 和没闭合的（B5 新认的那几种交给发送前那一步，
    免得两处都补调：这一步补调了会替它直接发出去，发送前那一步再补就是两句）"""
    return THINK_OPEN.sub("", THINK.sub("", str(text or ""))).strip()


def _chain_has_content(chain):
    """消息链里有没有真东西（一个空的 Plain 不算：AstrBot 4.29.3 里模型只回了 <think> 时就是这样一条空链）"""
    items = getattr(chain, "chain", None) if chain is not None else None
    for c in items or ():
        if not isinstance(c, Comp.Plain) or _bare_think(getattr(c, "text", "") or ""):
            return True
    return False


def _plains(res):
    return [c for c in (getattr(res, "chain", None) or []) if isinstance(c, Comp.Plain)]


def _joined(res):
    return "".join(c.text or "" for c in _plains(res))


def _draft0(t):
    return strip_draft(t)[0]


class _Wash:
    """发送前那一步这一条洗了什么：对话记录最后按这个改一次（一条只改一次、改不成只记一次 hist_fix_fail）。
    fns：按顺序要对记录里那条做的变换；replaced：补调换成了别的一句（记录换成发出去的那句）；drop：整条不发（这一轮两句都不存）；
    muted（B6）：这一轮已经用工具发过话、这条不发 —— tool_mute 自己改过记录了，最后别再改"""

    __slots__ = ("llm", "fns", "replaced", "drop", "muted")

    def __init__(self, llm):
        self.llm, self.fns, self.replaced, self.drop, self.muted = bool(llm), [], False, False, False


def _text_part(text):
    """对话记录里的一个文字段（astrbot.core.agent.message.TextPart，两版都有）；拿不到 → None（这时不补，记一次改不成）"""
    try:
        cls = getattr(importlib.import_module("astrbot.core.agent.message"), "TextPart", None)
        return cls(text=str(text)) if cls is not None else None
    except Exception:  # noqa: BLE001
        return None


def _plain_said(res):
    """结果链里的字，照 AstrBot 发送那一步比「跟工具发的一样」的拼法（Plain 之间空格，两版 respond/stage.py:213-235）"""
    return " ".join(getattr(c, "text", "") or "" for c in _plains(res)).strip()


_SAME_OK = (Comp.Plain, Comp.Reply, Comp.At)


def tool_same(event, res=None):
    """（复查 M3）这一轮要发的这条，跟模型刚用 send_message_to_user 发到当前会话的某一句一模一样 → True。
    AstrBot 发送那一步自己会跳过它（两版 respond/stage.py:213-235：Plain 之间空格拼、strip，链里只有 Plain / Reply / At 才比）。
    这时别切段（send_mod.split_send）、别按字数切（_cap_group）：切了以后对不上，同一句就再发一遍"""
    try:
        res = event.get_result() if res is None else res
        chain = list(getattr(res, "chain", None) or [])
        if not chain or not all(isinstance(c, _SAME_OK) for c in chain):
            return False
        said = _plain_said(res)
        return bool(said) and said in [str(x).strip() for x in fk.tool_sent_texts(event)]
    except Exception:  # noqa: BLE001
        return False


def _stream_done(res):
    """（复查 S13）结果是流式已经发完的那一份（STREAMING_FINISH：两版 internal.py 流式跑完以后补一个整段结果过发送前钩子，
    发送那一步看见它直接 return —— 字早就边生成边发出去了）"""
    typ = getattr(res, "result_content_type", None)
    return str(getattr(typ, "name", typ) or "") == "STREAMING_FINISH"


def astr_redact():
    """AstrBot 自带的报错脱敏（astrbot.core.utils.error_redaction.redact_sensitive_text，两版都有）；拿不到 → None（只用本插件的）"""
    if not _REDACT:
        try:
            fn = getattr(importlib.import_module("astrbot.core.utils.error_redaction"), "redact_sensitive_text", None)
        except Exception:  # noqa: BLE001  挪了地方 / 老版本没有
            fn = None
        _REDACT.append(fn if callable(fn) else None)
    return _REDACT[0]


def scrub_error(text, n=80):
    """（B4 ux-03）报错原文打码：先过 AstrBot 自带的脱敏（[REDACTED] 统一写成 ***），再过本插件的（sk- / Bearer / key= / token=…、
    5 位以上的数字换成 #），再截到 n 个字。哪一步出错都退回本插件的"""
    t = str(text or "")
    fn = astr_redact()
    if fn is not None:
        try:
            t = str(fn(t)).replace("[REDACTED]", "***")
        except Exception:  # noqa: BLE001
            t = str(text or "")
    return redact(t, n)


class GuardMod:
    name = "guard"

    def __init__(self, host):
        self.host = host
        self.config = host.sub("guard")
        st = host.store.get("guard")
        self.stats = st.get("stats") or {}
        self.recent = deque(st.get("recent") or [], maxlen=20)
        # （B4 ux-03）最近几次报错的 [时间, 类别]：10 分钟里同一类 ≥ 3 次给面板一条横条（落盘：重启后横条照样在）
        self.err_log = deque(
            [x for x in (st.get("err_log") or []) if isinstance(x, (list, tuple)) and len(x) == 2 and x[1] in ERR_KINDS],
            maxlen=ERR_LOG_MAX,
        )
        self._noticed = {}  # QQ -> 上次「回不上」提示的时间（只在内存里：重启就清）
        self._said = {}  # （B5 复读）会话 → deque([{t, n 规范化的, q 触发那条规范化的, p 前 20 字}])（只在内存里，最近 5 条）
        self._short_warned = set()  # 口癖表里太短、不管的那几项：日志说过了
        # （B6 alive-guard-10）报错私信管理员：每一类上次发的时间、今天发了几条（落盘：重启以后照样 6 小时一条）
        nt = st.get("notified") if isinstance(st.get("notified"), dict) else {}
        self.notified = {str(k): int(v) for k, v in nt.items() if k in ERR_KINDS and isinstance(v, (int, float))}
        nd = st.get("notify_day") if isinstance(st.get("notify_day"), dict) else {}
        self.notify_day = {"day": str(nd.get("day") or ""), "n": int(nd.get("n") or 0)}
        self._ntasks = set()  # 后台在发的私信（单测等它发完）
        self._said_day = {}  # 一天说一次的日志：哪件事 → 哪天说过
        host.store.register("guard", self.dump)

    def dump(self):
        return {"stats": self.stats, "recent": list(self.recent), "err_log": [list(x) for x in self.err_log],
                "notified": dict(self.notified), "notify_day": dict(self.notify_day)}

    def _save(self, force=False):
        self.host.save(force)

    def _on(self, key=None, default=True):
        if not self.host.active("guard"):
            return False
        return True if key is None else truthy(self.config.get(key), default)

    def today(self):
        day = time.strftime("%Y-%m-%d")
        if not isinstance(self.stats, dict) or self.stats.get("day") != day:
            self.stats = {"day": day}
        for k in KEYS:
            if not isinstance(self.stats.get(k), int):
                self.stats[k] = 0
        if not isinstance(self.stats.get("err_cats"), dict):  # （B4）按原因分的今天几次
            self.stats["err_cats"] = {}
        return self.stats

    def _count_cat(self, event, cat, raw=""):
        """这一轮的报错按类别记一次（同一轮 on_agent_done 和发送前那一步都看到了：只算一次）→ True = 这次记了。
        （B6）记了以后看要不要私信管理员（_maybe_notify：默认关）；raw 是报错原文（只拿来打码后取开头）"""
        if cat not in ERR_KINDS:
            cat = "other"
        if event is not None and fk.get_extra(event, "alive_err_cat", ""):
            return False
        if event is not None:
            fk.set_extra(event, "alive_err_cat", cat)
        cats = self.today()["err_cats"]
        cats[cat] = int(cats.get(cat, 0) or 0) + 1
        self.err_log.append((int(time.time()), cat))
        try:
            self._maybe_notify(event, cat, raw)
        except Exception as e:  # noqa: BLE001  私信出错不能连累拦报错
            logger.debug(f"{TAG} 报错私信管理员那一步出错：{e!r}"[:200])
        return True

    def _count(self, kind, n=1):
        """今天的某个数 +n（不进面板「最近几条」）"""
        td = self.today()
        td[kind] = int(td.get(kind, 0) or 0) + int(n)
        self._save()

    def _names_all(self):
        """最近在各个群说过话的群友名字（面板 / 日志里认得出的只留第一个字）"""
        try:
            return member_names(self.host.shared.recent, None)
        except Exception:  # noqa: BLE001
            return set()

    def _clean_note(self, text, n=80):
        """记进面板「兜底（今天）」的字：去密钥、5 位以上的数字换成 #（scrub_error），再把认得出的群友名字只留第一个字（复查 M5：
        补调回来的话、草稿行里会带群友名字），截到 n 个字"""
        t = scrub_error(text, 0)
        try:
            t = self.host.mask.names_in(t, self._names_all())
        except Exception:  # noqa: BLE001
            pass
        return t[:n] if n else t

    def _note(self, kind, text, why="", cat="", event=None):
        """记一笔（面板「兜底（今天）」）。报错原文先去密钥、打掉长数字、认得出的群友名字只留第一个字，再截到 80 字（alive-03、复查 M5）；
        带类别的另外按类别计数（B4）"""
        self.today()[kind] = self.today().get(kind, 0) + 1
        rec = {"t": int(time.time()), "kind": kind, "text": self._clean_note(text, 80), "why": why}
        if cat:
            rec["cat"] = cat if cat in ERR_KINDS else "other"
            self._count_cat(event, rec["cat"], text)
        self.recent.append(rec)
        self._save()

    @staticmethod
    def _private(event):
        try:
            return bool(event.is_private_chat()) or not event.get_group_id()
        except Exception:  # noqa: BLE001
            return False

    def _notice(self, event, res, default=None):
        """私聊里这条回不上（模型报错 / 空回补救也没要到 / 整条都是草稿 / 插件报错）→ 换成一句系统提示（v0.4.3）
        同一个人 fail_notice_min 分钟里只提示一次；群里不提示。default：没自己填那句时用哪句（插件报错另有一句）
        → True = 换成提示了（照常发出去）"""
        if res is None or not self._on("fail_notice", True):
            return False
        try:
            private = self._private(event)
            uid = str(event.get_sender_id() or "")
            if self.host.is_internal(event):  # （B5）4.30 的唤醒那一轮（定时任务…）：不是有人在等她回，不说
                return False
        except Exception:
            return False
        if not private or not uid:
            return False
        try:
            gap = max(0.0, float(self.config.get("fail_notice_min", 30))) * 60
        except (TypeError, ValueError):
            gap = 1800.0
        now = time.time()
        if now - self._noticed.get(uid, 0) < gap:
            return False
        self._noticed[uid] = now
        if len(self._noticed) > MAX_NOTICED:
            for k in sorted(self._noticed, key=self._noticed.get)[: len(self._noticed) - MAX_NOTICED]:
                del self._noticed[k]
        text = str(self.config.get("fail_notice_text") or "").strip() or default or FAIL_NOTICE
        res.chain = [Comp.Plain(text=text)]
        fk.set_extra(event, "alive_noticed", True)  # （B5）发完别记成她说过的话（复读要比的）
        self._note("fail_notice", text, "私聊里这条回不上：换成一句系统提示")
        return True

    def _drop(self, event):
        """这条不发：清空结果、替天使之心把这一轮记成结束（v0.4.3）、停掉"""
        event.set_result(MessageEventResult())
        release_angel(self.host.context, event, "活人感拦下")
        event.stop_event()

    def _miss(self, event, code, why="", cat=""):
        """（B13 alive-ux-02）有人找它的这一条在兜底这一关没发出去 / 换成了系统提示：记进「最近没回的 @ / 私聊」
        （main.note_miss 自己判是不是有人找它、打码；只在内存里）。出错不连累兜底"""
        fn = getattr(self.host, "note_miss", None)
        if callable(fn):
            try:
                fn(event, code, why=why, cat=cat)
            except Exception:  # noqa: BLE001
                pass

    # ───────── 模型用 send_message_to_user 发话（B6 alive-guard-07）─────────
    def wash_text(self, event, text):
        """一段要发的字照发送前那一步的同一套开关、同样的顺序洗一遍 → (新字, [洗掉了什么])：
        去思考 → 工具调用标记 → 回声 → 草稿 → 去 AI 腔 / 口癖 / emoji → 刷屏折叠（截断收尾、复读不在这里：工具那一次没法换一句）。
        跟发送前那一步一样洗，「最终回复跟工具发的一样」两边洗完才还是一样（AstrBot 发送那一步靠这个不再发第二遍）"""
        t, gone = str(text or ""), []
        if self._on("strip_think") and has_think(t):
            t2 = strip_think(t)
            if t2 != t:
                t, gone = t2, gone + ["思考"]
        if self._on("strip_tool_markup"):
            t2, n = strip_tool_markup(t)
            if n:
                t, gone = t2, gone + ["工具调用标记"]
        if self._on("strip_echo"):
            t2, g = strip_echo(t, self._self_names(event))
            if g:
                t, gone = t2, gone + ["抄来的格式"]
        if self._on("strip_draft"):
            t2, g = strip_draft(t)
            if g:
                t, gone = t2, gone + ["草稿"]
        if self._on("strip_ai_tone", False):
            t2, g = strip_ai_tone(t, self._tone_words())
            if g:
                t, gone = t2, gone + ["客服腔"]
        items = self._extra_items()
        if items:
            t2, g = strip_extra(t, items)
            if g:
                t, gone = t2, gone + ["口癖"]
        if self._on("strip_emoji", False):
            t2, n = strip_emoji(t)
            if n:
                t, gone = t2, gone + ["emoji"]
        if self._on("dedupe"):
            t2, n = collapse_repeats(t)
            if n:
                t, gone = t2, gone + ["刷屏"]
        return t, gone

    def on_tool(self, event, tool, args):
        """@filter.on_using_llm_tool（main.on_llm_tool）：模型要调 send_message_to_user 发到当前会话（session 留空 / 裸会话号补全以后跟当前一样：
        fk.send_tool_target）。这个工具直接 context.send_message、不经过发送前那一步 —— 思考、草稿、客服腔会原样进群。
        钩子拿到的 dict 就是随后执行用的那一个（4.29.4 tool_loop_agent_runner.py:1280-1292 | 4.30 :1782-1792），所以原地改：
          - plain 段照 wash_text 洗（fk.edit_send_tool_texts；洗空的那段去掉）；
          - 一个字都不剩 / 里面是 [[不说]] → fk.block_send_tool（工具回模型「messages 是空的」、这次什么都不发；模型多半改成普通回复，
            那条照常走发送前那一步）。不做「同一轮只挡一次」：模型换个说法再调，再洗一遍就是；
          - 跨会话的不动；带图 / 语音 / 视频 / 文件的不动（只记一笔「带图发到当前会话」：发出去了就算她这一轮说过话）。
        → "wash" / "block" / ""（没动）"""
        if not self._on() or fk.tool_name(tool) != fk.SEND_TOOL or not isinstance(args, dict):
            return ""
        try:
            if fk.send_tool_target(event, args) != fk.umo_of(event):
                return ""  # 跨会话（AstrBot 管理员让它发到别的群 / 私聊）：不动
            fk.set_extra(event, "alive_tool_wash", None)  # 上一次调的对照（check_wash）作废
            if fk.send_tool_has_media(args):
                fk.set_extra(event, "alive_tool_media", True)
                return ""
            if not self._on("wash_tool_send", True):
                return ""
            texts = fk.send_tool_texts(args)
            if not texts:
                return ""
            if any(SILENT in t for t in texts):
                fk.block_send_tool(args)
                self._note("tool_block", SILENT, "模型用工具发了「[[不说]]」：这次不发")
                logger.info(f"{TAG} 模型用工具（send_message_to_user）发了「{SILENT}」：这次不发（工具回它一句报错）")
                return "block"
            gone_all = []

            def fn(t):
                new, gone = self.wash_text(event, t)
                if new.strip() and is_error_text(new):
                    new, gone = "", gone + ["报错"]
                gone_all.extend(gone)
                return new

            orig = " ".join(texts)
            n = fk.edit_send_tool_texts(args, fn)
            labels = "、".join(dict.fromkeys(gone_all)) or "空段"
            if not fk.send_tool_texts(args):
                fk.block_send_tool(args)
                self._note("tool_block", labels, "模型用工具发的话洗完什么都不剩：这次不发")
                logger.info(f"{TAG} 模型用工具（send_message_to_user）发的话洗完什么都不剩（{labels}）：这次不发（工具回它一句报错）")
                return "block"
            if n:
                # 工具调完再对一下 AstrBot 记下的是不是洗过的（check_wash：原地改哪天不生效了，日志说一声）
                fk.set_extra(event, "alive_tool_wash", [orig, " ".join(fk.send_tool_texts(args))])
                self._note("tool_wash", labels, "模型用工具发的话洗过了（原地改）")
                logger.info(f"{TAG} 模型用工具（send_message_to_user）发的话：去掉了{labels}（原地改，发出去的是洗过的）")
                return "wash"
        except Exception as e:  # noqa: BLE001  洗的这一步出错：工具照原样发
            logger.debug(f"{TAG} 洗工具要发的话出错（照原样发）：{e!r}"[:200])
        return ""

    @staticmethod
    def tool_spoke(event):
        """这一轮模型已经用 send_message_to_user 往当前会话发过话了：AstrBot 记下的字（fk.tool_sent_texts，两版 message_tools.py 发成功了才记）；
        只发了图 / 语音（没有字）的：工具钩子记了「带图发到当前会话」而且事件上有 _has_send_oper（发出去了 AstrBot 才设）"""
        try:
            if fk.tool_sent_texts(event):
                return True
            return bool(fk.get_extra(event, "alive_tool_media", False)) and bool(getattr(event, "_has_send_oper", False))
        except Exception:  # noqa: BLE001
            return False

    def check_wash(self, event, texts):
        """工具调完（main.note_tool_sends 给的、AstrBot 刚记下的那几句）：on_tool 洗过的那次，AstrBot 记下的却还是没洗的原样 →
        原地改没生效（AstrBot 以后改成先拷贝参数再执行）。日志说一次、记 tool_wash_fail（体检 / 面板看）→ True = 没生效"""
        w = fk.get_extra(event, "alive_tool_wash", None)
        if not isinstance(w, (list, tuple)) or len(w) != 2:
            return False
        fk.set_extra(event, "alive_tool_wash", None)
        orig, new = str(w[0] or ""), str(w[1] or "")
        if not orig or orig == new or not any(str(t or "").strip() == orig for t in texts or ()):
            return False
        try:
            self.host.bump("tool_wash_fail")
        except Exception:  # noqa: BLE001
            pass
        if not self._said_day.get("wash_fail"):
            self._said_day["wash_fail"] = time.strftime("%Y-%m-%d")
            logger.warning(
                f"{TAG} 模型用工具发的话：洗过了，可 AstrBot 发出去的还是原样（这个 AstrBot 先拷贝参数再执行，原地改不生效）——"
                "工具发的话管不到了，只靠 AstrBot 自己的同句去重；兜底别的照常"
            )
        return True

    def _turn_over(self, event):
        """这一轮说完了、最后那条不会发（after_message_sent 不会来）：群聊节奏的「正在回话」现在就清掉"""
        try:
            self.host.rhythm.done_busy(event)
        except Exception:  # noqa: BLE001
            pass

    def tool_mute(self, event, why, wx=None):
        """这一轮她已经用工具说过话了，最后这条（只剩思考 / 整条草稿 / 跟刚说的重了 / [[不说]]）：不发、不补调 —— 别双发。
        事件不停（对话记录照常存：下一轮她记得自己用工具说了什么），只清空结果；替天使之心把这一轮记成结束；
        记录里最后那条换成工具发出去的最后一句（4.29；4.30 改不了只计数 hist_fix_fail）。→ True（这条拦下了）"""
        event.set_result(MessageEventResult())
        release_angel(self.host.context, event, "活人感：这一轮已经用工具发过话")
        if wx is not None:
            wx.fns, wx.replaced, wx.drop, wx.muted = [], False, False, True
        sent = fk.tool_sent_texts(event)
        if sent:
            self._fix(event, sent[-1])
        self._turn_over(event)
        self._tool_done(event)
        logger.info(f"{TAG} 这一轮已经用工具发过话了，最后{why}：这条不发、不补调（别双发）")
        return True

    def _tool_done(self, event):
        """（复查 N4）tool_done 一个事件只记一次（模型回完那一步、发送前那一步都可能走到）"""
        try:
            if fk.get_extra(event, "alive_tool_done", False):
                return False
            fk.set_extra(event, "alive_tool_done", True)
        except Exception:  # noqa: BLE001
            pass
        self._count("tool_done")
        return True

    def _quiet_turn(self, event):
        """（复查 S4）群里没人找她的这一轮（她自己挑着接 / 接话 / 观望插话…：pick_kind 不是 private / direct）"""
        return not self._private(event) and not self._sought(event)

    def _silent(self, event, wx, label):
        """（复查 S4）群里没人找她、这一轮洗完什么都不剩：当她选了不说（跟 [[不说]] 一样：这一轮用掉的群聊留给下一轮），不补调、不发。→ True"""
        if wx is not None:
            wx.drop = True
        try:
            if self.host.active("rhythm", event):
                self.host.rhythm._carry_over(event)
        except Exception:  # noqa: BLE001
            pass
        self._turn_over(event)
        self._drop(event)
        self._count("quiet_empty")
        logger.info(f"{TAG} {label}（群里没人找她的这一轮）：当她选了不说，不补调、不发")
        return True

    # ───────── 回话请求的最后一步：防伪造标记（v0.3.0）─────────
    def neutralize(self, req, skip=(), event=None):
        """他说的话、系统提示、请求里别的段落（AstrBot 群聊上下文、别的插件加的）里手打的「[群聊节奏]」→「[他打的字：群聊节奏]」。
        （B5 alive-guard-16）他说的话和请求里别人加的段落里，手打的 AstrBot 段落标记（<system_reminder>、</system_reminder>、
        --- END CONTEXT ---、[DIRECTED AT YOU]）也标成他打的字：AstrBot 自己插的（最外层那一对、群聊上下文的段头段尾、
        每行行首的前缀和紧跟的 DIRECTED）按位置认、不动（core/guard.neutral_ctx）；系统提示（人格 / 管理员写的）只管「[群聊节奏]」；
        event 是 4.30 的唤醒那一轮（定时任务…，不是群友的话）→ 只管「[群聊节奏]」。
        skip = 本插件自己加的段落（id），不动。→ 改了几处"""
        if not self._on():
            return 0
        n, marks, ctx = 0, 0, 0
        try:
            internal = event is not None and bool(self.host.is_internal(event))
        except Exception:  # noqa: BLE001
            internal = False

        def wash(v, astr):
            nonlocal marks, ctx
            new = neutral_marks(v)
            if new != v:
                marks += 1
            if astr and not internal:
                new2, k = neutral_ctx(new)
                if k:
                    new, ctx = new2, ctx + k
            return new

        try:
            for attr in ("prompt", "system_prompt"):
                v = getattr(req, attr, None)
                if isinstance(v, str) and v:
                    new = wash(v, attr == "prompt")
                    if new != v:
                        setattr(req, attr, new)
                        n += 1
            for part in list(getattr(req, "extra_user_content_parts", None) or []):
                if id(part) in skip:
                    continue
                t = getattr(part, "text", None)
                if isinstance(t, str) and t:
                    new = wash(t, True)
                    if new != t:
                        part.text = new
                        n += 1
        except Exception as e:
            logger.debug(f"{TAG} 防伪造那一步出错（这一轮照常）：{e!r}")
        if marks:
            self._note("fake_mark", "", "群友手打的「[群聊节奏]」标成了他打的字")
            logger.info(
                f"{TAG} 有人在消息里打了「[群聊节奏]」：标成「[他打的字：群聊节奏]」（防伪造）"
            )
        if ctx:
            self._note("fake_mark", "", f"群友手打的 AstrBot 段落标记（system_reminder / END CONTEXT / DIRECTED AT YOU）标成了他打的字：{ctx} 处")
            logger.info(f"{TAG} 有人在消息里打了 AstrBot 自己的段落标记（{ctx} 处）：标成「[他打的字：…]」（防伪造；AstrBot 自己插的按位置留着）")
        return n

    # ───────── 回话前：不再往提示里加话 ─────────
    def on_llm_req(self, event, req):
        """（B5 alive-guard-06，E1）以前开了「去 AI 腔」会往这一轮提示里加一句 AI_TONE_RULE（语气要求 + 示范句）——
        给模型的只写事实、不写示范句 / 语气要求（模型看了反而学会这些词），去掉了；客服腔只在发出去之前按句删。
        方法留着：main 照旧调它（以后要往这一轮加事实段落也从这里加）。
        （B6 alive-guard-08）私聊：把这一轮请求里前面几句对话（req.contexts 最后 6 条的纯文字，每条截 200 字、去图、去 system_reminder）
        记在事件上（alive_ctx），空回补调时带上（不然「那后来呢？」这种接前文的话补出来答非所问）；只读、不改 contexts（E1）。
        群里补调照旧带最近 6 句群聊"""
        if not self._on() or not self._private(event):
            return None
        try:
            rows = context_lines(getattr(req, "contexts", None), RESCUE_CTX, RESCUE_CTX_LEN)
            if rows:
                fk.set_extra(event, "alive_ctx", rows)
        except Exception:  # noqa: BLE001  拿不到前文：补调只带这一句（照旧）
            pass
        return None

    # ───────── 发送前 ─────────
    def error_reason(self, event, text, others=0):
        """（B4 alive-guard-02）要发的这条是不是 AstrBot 的报错 → 原因 / ""（不是）。
        先问 fishkit（fk.error_reply_reason：4.30 的 _llm_error_code、人格自定义的报错文案「persona_custom_error」、ERROR_HEADS），
        再看本插件的 ERR_HEAD（插件报错「:(」、英文「LLM response error:」、内容安全那句英文、接口异常名…）。
        只认开头：正常聊天里说到「出现异常」「Traceback」不算。带图 / 语音这些的不算（_llm_error_code 例外：那是 AstrBot 自己记的）"""
        try:
            why = str(fk.error_reply_reason(event, text) or "")
        except Exception:  # noqa: BLE001  fishkit 出错：只靠本插件的 ERR_HEAD
            why = ""
        if why.startswith("error_code:"):
            return why
        if others:
            return ""
        if why:
            return why
        return "err_head" if is_error_text(text) else ""

    async def on_decorate(self, event):
        """→ True = 这条被拦下了（清空 + 停掉），后面的模块别再处理"""
        if not self._on():
            return False
        res = event.get_result()
        if res is None or not res.chain:
            return False
        if _stream_done(res):  # （复查 S13）流式已经边生成边发完了：拦、洗、补调都晚了（发送那一步看见它直接 return），只记数
            self._count("stream_done")
            return False
        try:
            plain = [c for c in res.chain if isinstance(c, Comp.Plain)]
            text = "".join(c.text for c in plain)
        except Exception:
            return False
        before = _plain_said(res)
        others = len(res.chain) - len(plain)  # 图、@、语音这些
        if self._on("block_errors"):
            why = self.error_reason(event, text, others)
            if why == "persona_custom_error":
                self._persona_err(event, text)  # 人格里自定义的报错文案：用户自己写的，照发，只记一笔
            elif why:
                done = await self._error(event, res, text, why)
                if done is not None:
                    if not done:  # 空回补到了一句：换了要发的字
                        self._refresh_snapshot(event, before)
                    return done
        if not plain:
            return False
        wx = _Wash(self._llm(res))
        blocked = False
        try:
            blocked = await self._clean(event, res, plain, others, text, wx)
        except Exception as e:  # noqa: BLE001  洗的这一步出错不能连累发消息：照现在的样子发
            logger.debug(f"{TAG} 发出去之前洗的那一步出错（这条照发）：{e!r}"[:200])
            blocked = False
        finally:
            self._commit(event, wx)
        if not blocked and wx.llm:
            self._cap_group(event)  # （B10）群里一条太长：切到句末（在改对话记录那一步之后：只改发出去的）
        if not blocked:
            self._refresh_snapshot(event, before)
        return blocked

    @staticmethod
    def _refresh_snapshot(event, before):
        """（复查 S14）别的插件在我们之前（更高优先级）用 fk.snapshot_reply_text 存过这一条的字：那是洗之前的（带思考 / 草稿…）。
        洗过、改过的 → 把它刷成现在要发的（fk.reply_text 在 after_message_sent 里先读它）；没人存过就不存（免得盖住后面插件改的字）"""
        try:
            old = fk.get_extra(event, fk.REPLY_TEXT_KEY, None)
            if not isinstance(old, str) or not old.strip():
                return False
            res = event.get_result()
            now = fk.chain_text(getattr(res, "chain", None) or [])
            if not now or now == old or _plain_said(res) == before:
                return False
            fk.set_extra(event, fk.REPLY_TEXT_KEY, now)
            lst = fk.get_extra(event, fk.REPLY_TEXTS_KEY, None)
            if isinstance(lst, list) and lst and lst[-1] == old:
                fk.set_extra(event, fk.REPLY_TEXTS_KEY, list(lst[:-1]) + [now])
            return True
        except Exception:  # noqa: BLE001
            return False

    def _cap_group(self, event):
        """（B10 alive-guard-14）群里模型的一条回复超过 guard.group_max_chars（默认 0 = 不限）：切到上限以内最后一个句末，
        后面的不发（core/guard.cap_chars）。只改发出去的、对话记录不改；私聊、别的插件的指令回复不管 → True = 切了。
        （复查 M3）跟这一轮工具刚发过的一句一模一样（AstrBot 发送那一步会跳过）→ 不切（切了对不上，就再发一遍）"""
        try:
            n = int(float(self.config.get("group_max_chars", 0) or 0))
        except (TypeError, ValueError):
            n = 0
        try:
            if n <= 0 or not event.get_group_id() or event.is_stopped():
                return False
            if tool_same(event):
                return False
            res = event.get_result()
            chain = list(getattr(res, "chain", None) or [])
            if not chain:
                return False
            left, out, gone = n, [], 0
            for k, c in enumerate(chain):
                if not isinstance(c, Comp.Plain):
                    out.append(c)
                    continue
                t = c.text or ""
                if len(t) <= left:
                    out.append(c)
                    left -= len(t)
                    continue
                rest = sum(len(x.text or "") for x in chain[k + 1:] if isinstance(x, Comp.Plain))
                if left <= 0:  # 前面几段正好用完：这一段和后面的都不要
                    gone = len(t) + rest
                    break
                new, g = cap_chars(t, left)
                gone = g + rest
                if new.strip():
                    out.append(Comp.Plain(text=new))
                break
            if not gone:
                return False
            res.chain = out
        except Exception as e:  # noqa: BLE001  切的这一步出错：照原样发
            logger.debug(f"{TAG} 群里一条太长、切到句末那一步出错（照原样发）：{e!r}"[:200])
            return False
        self._note("capped", f"切掉 {gone} 个字", f"群里一条超过 {n} 个字：切到句末，后面的没发")
        logger.info(f"{TAG} 群里一条回复超过 {n} 个字（「群里一条回复最多几个字」）：切到句末，后面 {gone} 个字没发（对话记录不改）")
        return True

    @staticmethod
    def _llm(res):
        """（B5 alive-guard-05）这条是不是模型的回复（res.is_llm_result()，两版 message_event_result.py:275-277 都有）：
        不是（别的插件的指令回复、AstrBot 自己的提示）→ 只拦报错、去思考 / 工具调用标记，别的不碰。拿不到这个方法 → 照旧当是"""
        fn = getattr(res, "is_llm_result", None)
        if not callable(fn):
            return True
        try:
            return bool(fn())
        except Exception:  # noqa: BLE001
            return True

    def _shown(self, event, s, n=20):
        """面板 / 日志里的原话预览：认得出的群友名字只留第一个字、5 位以上的数字换成 #（alive-03）。
        （复查 M5）认名字用所有群最近说过话的人 + 他自己（模型 / 补调回来的话里会提到别的群的人）"""
        try:
            names = member_names(self.host.shared.recent, None, [event.get_sender_name()])
        except Exception:  # noqa: BLE001
            names = ()
        return self.host.mask.clean(s, names, n)

    async def _clean(self, event, res, plain, others, text, wx):
        """发出去之前洗（B5）→ True = 这条被拦下了。顺序见文件头；每一样改了的都往 wx.fns 里记一个同样的变换（最后改对话记录用）"""
        # ── 去思考（所有结果）──
        if self._on("strip_think") and any(has_think(c.text or "") for c in plain):
            if others == 0 and think_only(text):
                if await self._nothing_left(event, res, text, "只有思考没正文", wx):
                    return True
                plain, others = _plains(res), 0
            else:
                for c in plain:
                    if has_think(c.text or ""):
                        c.text = strip_think(c.text)
                wx.fns.append(strip_think)
                self._note("think_stripped", self._shown(event, text, NOTE_LEN), "思考过程漏出来了：去掉")
                logger.info(f"{TAG} 思考过程漏出来了（<think> / <reasoning> 这类）：去掉，只发正文")
        # ── 工具调用标记（所有结果）──
        if self._on("strip_tool_markup"):
            k = 0
            for c in plain:
                new, n = strip_tool_markup(c.text or "")
                if n:
                    c.text, k = new, k + n
            if k:
                wx.fns.append(lambda t: strip_tool_markup(t)[0])
                self._note("tool_markup", f"{k} 处", "工具调用标记 / [object Object] 漏进正文了：去掉")
                logger.info(f"{TAG} 工具调用标记漏进正文了（DeepSeek 的 <｜DSML｜…> 这类，{k} 处）：去掉")
                if others == 0 and not _joined(res).strip():
                    if await self._nothing_left(event, res, text, "只剩工具调用标记", wx):
                        return True
                    plain, others = _plains(res), 0
        if not wx.llm:
            return False  # 别的插件的指令回复：只拦报错、去思考 / 标记，别的不碰（alive-guard-05）
        # ── 回声：抄来的群聊记录格式 ──
        if self._on("strip_echo"):
            names = self._self_names(event)
            gone_all = []
            for c in plain:
                new, gone = strip_echo(c.text or "", names)
                if gone:
                    c.text = new
                    gone_all += gone
            if gone_all:
                wx.fns.append(lambda t, ns=tuple(names): strip_echo(t, ns)[0])
                labels = "、".join(dict.fromkeys(gone_all))
                self._note("echo", labels, "模型照抄了群聊记录的格式：去掉")
                logger.info(f"{TAG} 模型照抄了群聊记录的格式：去掉（{labels}）")
                if others == 0 and not _joined(res).strip():
                    if await self._nothing_left(event, res, text, "只剩抄来的格式", wx):
                        return True
                    plain, others = _plains(res), 0
        # ── 草稿（v0.4.1）──
        if self._on("strip_draft") and plain and await self._draft(event, res, plain, others, wx):
            return True
        plain = _plains(res)
        # ── 被字数上限截断：切到句末（on_llm_resp 读到 finish_reason=length 才有这个标）──
        if fk.get_extra(event, "alive_cut", False):
            fk.set_extra(event, "alive_cut", False)
            last = next((c for c in reversed(plain) if (c.text or "").strip()), None)
            if last is not None and self._on("trim_truncated"):
                new, k = trim_cut(last.text)
                if k:
                    last.text = new
                    wx.fns.append(lambda t: trim_cut(t)[0])
                    self._note("cut", f"切掉 {k} 个字", "被字数上限截断：切到最近的句末")
                    logger.info(f"{TAG} 回复被字数上限（max_tokens）截断：切到最近的句末（切掉 {k} 个字）")
        # ── 去 AI 腔 / 口癖 / emoji（一组开关、一个清理函数）──
        self._polish(plain, wx)
        # ── 刷屏：同一句连着 3 遍以上折成 1 遍 ──
        if self._on("dedupe"):
            k = 0
            for c in plain:
                new, n = collapse_repeats(c.text or "")
                if n:
                    c.text, k = new, k + n
            if k:
                wx.fns.append(lambda t: collapse_repeats(t)[0])
                self._note("repeat", f"{k} 处", "一条里同一句刷了好几遍：折成 1 遍")
                logger.info(f"{TAG} 一条里同一句连着刷了好几遍：折成 1 遍（{k} 处）")
        # ── 复读：跟她刚发过的几乎一样 ──
        if self._on("dedupe") and not wx.replaced:
            return await self._dedupe(event, res, wx)
        return False

    def _polish(self, plain, wx):
        """去 AI 腔（strip_ai_tone，默认关）、口癖（extra_strip，只删开头结尾）、emoji（strip_emoji，默认关）：一组开关、一个函数"""
        tone = self._on("strip_ai_tone", False)
        items = self._extra_items()
        emo = self._on("strip_emoji", False)
        if not (tone or items or emo):
            return
        if tone:
            words = self._tone_words()
            gone_all = []
            for c in plain:
                new, gone = strip_ai_tone(c.text or "", words)
                if gone:
                    c.text = new
                    gone_all += gone
            if gone_all:
                wx.fns.append(lambda t, ws=tuple(words): strip_ai_tone(t, ws)[0])
                self._note("tone", "、".join(gone_all), "去掉客服腔")
                logger.info(f"{TAG} 去 AI 腔：去掉了 {'、'.join(gone_all)[:60]!r}")
        if items:
            live = [c for c in plain if (c.text or "").strip()]
            gone_all = []
            for c in ([live[0], live[-1]] if len(live) > 1 else live):
                new, gone = strip_extra(c.text, items)
                if gone:
                    c.text = new
                    gone_all += gone
            if gone_all:
                wx.fns.append(lambda t, its=tuple(items): strip_extra(t, its)[0])
                self._note("extra", "、".join(dict.fromkeys(gone_all))[:40], "口癖表里的字：从开头 / 结尾删掉")
                logger.info(f"{TAG} 口癖：从开头 / 结尾删掉了 {'、'.join(dict.fromkeys(gone_all))[:40]!r}")
        if emo:
            k = 0
            for c in plain:
                new, n = strip_emoji(c.text or "")
                if n:
                    c.text, k = new, k + n
            if k:
                wx.fns.append(lambda t: strip_emoji(t)[0])
                self._note("emoji", f"{k} 个", "去掉 emoji")
                logger.debug(f"{TAG} 去掉了 {k} 个 emoji")

    def _tone_words(self):
        v = self.config.get("tone_words")
        if v is None:
            return list(TONE_WORDS)
        return [str(x) for x in (v if isinstance(v, (list, tuple)) else [v]) if str(x or "").strip()]

    def _extra_items(self):
        """口癖表：少于 2 个字的不管（日志说一次）"""
        v = self.config.get("extra_strip")
        out = []
        for x in (v if isinstance(v, (list, tuple)) else ([v] if v else [])):
            s = str(x or "")
            if len(s.strip()) >= EXTRA_MIN:
                out.append(s.strip())
            elif s.strip() and s not in self._short_warned:
                self._short_warned.add(s)
                logger.info(f"{TAG} 口癖表里的「{self.host.mask.text(s, 8)}」少于 {EXTRA_MIN} 个字：不管（太短会误删正文）")
        return out

    def _self_names(self, event):
        """她自己的名字（回声里行首「名字：」那一种用）：群聊节奏记下的（bot_names / QQ 昵称 / 这个群的群名片）+ AstrBot 的唤醒词里像名字的"""
        out = []
        try:
            out += [str(x) for x in (self.host.rhythm._names(str(event.get_self_id() or ""), str(event.get_group_id() or "")) or []) if x]
        except Exception:  # noqa: BLE001
            pass
        try:
            cfg = self.host.context.get_config(umo=event.unified_msg_origin) or {}
            for w in cfg.get("wake_prefix") or []:
                w = str(w or "").strip()
                if 2 <= len(w) <= 16 and w[0].isalnum() and re.search(r"[一-鿿A-Za-z]", w):
                    out.append(w)
        except Exception:  # noqa: BLE001
            pass
        return out

    def _sought(self, event):
        """有人在找她（私聊 / 群里 @ / 引用她 / 唤醒词）：跟省 token 的 never_skip_sought 同一口径（pick_kind 是 private / direct）"""
        try:
            kind = pick_kind(event.get_extra("fatfish_kind"), self._private(event),
                             bool(getattr(event, "is_at_or_wake_command", False)))
        except Exception:  # noqa: BLE001
            return False
        return kind in SOUGHT_KINDS

    async def _dedupe(self, event, res, wx):
        """（B5 alive-guard-04 / alive-send-12）这条跟她 10 分钟内在这个会话发过的最近 5 条几乎一样 →
        有人找她：补调一次（只写事实「你上一条已经发过：…」）；补到不重的 → 换成它；补不到 → 群里不发、私聊照发。
        她自己挑着接 / 接话的那条（群里）：直接不发、不补调。私聊怎么都照发（私聊沉默比重复更糟）。→ True = 拦下了
        （B6）这一轮已经用工具发过话：跟工具发的那句一模一样 → 不管（AstrBot 发送那一步自己跳过：两边洗法一样才对得上）；
        跟工具发的几乎一样、或者跟她前面说过的重了 → 这条不发、不补调（tool_mute：她这一轮已经说过话了，补调就是多发一句）"""
        spoke = False
        try:
            if self.host.is_internal(event):
                return False
            body = _joined(res).strip()
            if not body:
                return False
            now = time.time()
            ask = getattr(event, "message_str", "") or ""
            recent = self._said.get(str(event.unified_msg_origin or "")) or ()
            spoke, hit = self.tool_spoke(event), None
            if spoke:
                sent = fk.tool_sent_texts(event)
                if _plain_said(res) in sent:
                    self._turn_over(event)
                    return False
                own = [{"t": now, "n": norm(self.wash_text(event, s)[0]), "q": "", "p": s[:20]} for s in sent]
                hit = dup_of(body, own, now)
            if hit is None and recent:
                hit = dup_of(body, recent, now, ask)
        except Exception:  # noqa: BLE001
            return False
        if hit is None:
            return False
        if spoke:
            self._note("dup", self._shown(event, body, 20), "这一轮已经用工具发过话，最后这条又重了：不发、不补调")
            return self.tool_mute(event, "这条跟刚说的重了", wx)
        private, sought = self._private(event), self._sought(event)
        shown = self._shown(event, body, 20)
        if sought and self._on("rescue_empty"):  # （复查 S3）关了「空回复救援」= 不补调：按「补不到」处理（群里不发、私聊照发）
            again = await self._rescue(event, hint=dup_fact(hit.get("p")))
            again = self._wash_new(event, again)
            if again and dup_of(again, recent, now, ask) is None:
                res.chain = [Comp.Plain(text=again)]
                wx.replaced = True
                self._note("dup", shown, "跟她刚发过的几乎一样：补调了一次，换了一句")
                logger.info(f"{TAG} 复读：跟她刚发过的几乎一样（{self._shown(event, body, 20)!r}）→ 补调了一次，换成 {self._shown(event, again, 20)!r}")
                return False
        if private:
            self._note("dup", shown, "跟她刚发过的几乎一样，补调也没换成别的：私聊照发")
            logger.info(f"{TAG} 复读：跟她刚发过的几乎一样（{self._shown(event, body, 20)!r}），私聊照发（私聊不回比重复更糟）")
            return False
        if not sought:
            why = "她自己插话的：不发、不补调"
        elif self._on("rescue_empty"):
            why = "补调也没换成别的：不发"
        else:
            why = "空回复救援关着（不补调）：不发"
        self._note("dup", shown, f"跟她刚发过的几乎一样，{why}")
        wx.drop = True
        try:  # 跟「想了想不说」一样：这一轮用掉的群聊上下文留给下一轮
            if self.host.active("rhythm", event):
                self.host.rhythm._carry_over(event)
        except Exception:  # noqa: BLE001
            pass
        self._drop(event)
        logger.info(f"{TAG} 复读：跟她刚发过的几乎一样（{self._shown(event, body, 20)!r}），{why}")
        self._miss(event, "guard_dup", why=f"跟她刚发过的几乎一样，{why}")
        return True

    def _wash_new(self, event, s):
        """补调要来的那句也洗一遍（思考 _rescue 已经去了）：工具调用标记、抄来的格式"""
        t = str(s or "")
        if not t:
            return ""
        try:
            if self._on("strip_tool_markup"):
                t = strip_tool_markup(t)[0]
            if self._on("strip_echo"):
                t = strip_echo(t, self._self_names(event))[0]
        except Exception:  # noqa: BLE001
            pass
        return t.strip()

    async def _nothing_left(self, event, res, raw, label, wx):
        """洗完一个字都不剩（只有思考 / 只剩工具调用标记 / 只剩抄来的格式）→ 模型的回复：补调一次（B3 的救援额度）；
        补到 → 换成补的那句（→ False，接着往下洗）；补不到 → 私聊换成系统提示 / 群里不发（→ True）。
        别的插件的指令回复：不补调、直接不发。模型回完那一步已经补调过、替它发出去了 → 这条不再发"""
        if fk.get_extra(event, "alive_rescue_sent", False):
            wx.drop = True
            self._drop(event)
            logger.info(f"{TAG} {label}：模型回完那一步已经补调过、发出去了，这条不再发")
            return True
        if not wx.llm:
            self._note("rescue_failed", self._shown(event, raw, NOTE_LEN), f"{label}（不是模型的回复，不补调）：不发")
            self._drop(event)
            logger.warning(f"{TAG} {label}（别的插件发的，不补调）：这条不发")
            self._miss(event, "guard_empty", why=f"{label}（别的插件发的回复，不补调）：不发")
            return True
        if self.tool_spoke(event):  # （B6）这一轮已经用工具发过话了：最后这条没东西 = 说完了，不补调（补了就是多发一句）
            return self.tool_mute(event, label, wx)
        if self._quiet_turn(event):  # （复查 S4）群里没人找她：当她选了不说，不花一次补调
            return self._silent(event, wx, label)
        new = await self._rescue(event) if self._on("rescue_empty") else ""
        new = self._wash_new(event, new)
        if new:
            res.chain = [Comp.Plain(text=new)]
            wx.replaced = True
            self._note("rescued", self._shown(event, new, NOTE_LEN), f"{label}：补调了一次")
            logger.info(f"{TAG} {label}：补调了一次模型 → {self._shown(event, new, 20)!r}")
            return False
        self._note("rescue_failed", self._shown(event, raw, NOTE_LEN), f"{label}，补调也没要到正文：不发")
        wx.drop = True
        if self._notice(event, res):
            logger.warning(f"{TAG} {label}，补调一次也没要到：私聊里换成了一句系统提示")
            self._miss(event, "guard_notice", why=f"{label}，补调也没要到正文：私聊里换成了一句系统提示")
            return True
        self._drop(event)
        logger.warning(f"{TAG} {label}，补调一次也没要到：这条不发")
        self._miss(event, "guard_empty", why=f"{label}，补调也没要到正文：不发")
        return True

    def _commit(self, event, wx):
        """这一条洗过的，对话记录跟着改一次（只给模型的回复；别的插件的指令回复不进对话记录）。
        （B6）tool_mute 过的（这一轮已经用工具发过话）：那一步自己改过了，这里不再动"""
        if not wx.llm or wx.muted:
            return
        try:
            if wx.drop:
                # （复查 N3）这条停掉了：两版 AstrBot 停掉的那一轮本来就不存记录（4.29.4 internal.py「事件被停止则不保存历史记录」、
                # 4.30 astr_agent_runtime/session.py 存之前先看 is_stopped）—— 照样标上不存，但改不成也不算「记录没改成」
                self._fix(event, drop_turn=True, count=not event.is_stopped())
            elif wx.replaced:
                res = event.get_result()
                self._fix(event, _joined(res).strip() if res is not None else "")
            elif wx.fns:
                fns = list(wx.fns)

                def fn(t):
                    for f in fns:
                        t = f(t)
                    return t

                self._fix(event, fn=fn)
        except Exception as e:  # noqa: BLE001
            logger.debug(f"{TAG} 改对话记录那一步出错：{e!r}"[:200])

    def after_sent(self, event):
        """（B5 复读）发完一条模型的回复：记进这个会话「她最近发过的」（只在内存里，每个会话最近 5 条）。
        记真发出去的字（打字刹车 / 叫停停了一半的只记发出去的那几段）；报错、系统提示、唤醒那一轮、别的插件的指令回复不记"""
        if not self._on("dedupe"):
            return
        try:
            if self.host.is_internal(event) or fk.get_extra(event, "alive_noticed", False):
                return
            res = event.get_result()
            if res is None or not self._llm(res):
                return
            # （复查 S14）不读 fk.reply_text 里的快照（别的插件在我们洗之前存的、没洗过）：先看发消息记的真发出去的那段，
            # 再看现在链里的字（洗过的；自己分段发完已经换回整段）；是 AstrBot 的报错就不记
            said = fk.get_extra(event, "alive_sent_text", None)
            said = said.strip() if isinstance(said, str) else ""
            if not said:
                said = fk.chain_text(getattr(res, "chain", None) or [])
            if said and not fk.error_reply_reason(event, said):
                self.remember(event, said)
        except Exception:  # noqa: BLE001  记不上只是少比一条
            pass

    def remember(self, event, said):
        """记进这个会话「她最近发过的」（复读要比；只在内存里，每个会话最近 5 条）。发完一条模型的回复（after_sent）、
        （B6）模型用工具发到当前会话的那几句（main.note_tool_sends）都记。关了「不复读自己」不记"""
        said = str(said or "").strip()
        if not said or not self._on("dedupe"):
            return False
        umo = str(event.unified_msg_origin or "")
        dq = self._said.get(umo)
        if dq is None:
            while len(self._said) >= SAID_CAP:
                self._said.pop(next(iter(self._said)))
            dq = self._said[umo] = deque(maxlen=DUP_KEEP)
        dq.append({"t": time.time(), "n": norm(said), "q": norm(getattr(event, "message_str", "") or ""), "p": said[:20]})
        return True

    def _classify(self, event, text):
        """这一轮报错的类别：拿完整原文分；on_agent_done 先拿到了 AstrBot 记的完整原因（4.30 的 run_error）就一起看"""
        extra = str(fk.get_extra(event, "alive_run_error", "") or "")
        full = text if not extra or extra in text else f"{text}\n{extra}"
        return classify_error(full)

    async def _error(self, event, res, text, why):
        """要发的这条是 AstrBot 的报错（why 是 error_reason 给的原因）→ True = 拦下了 / 换成了系统提示；False = 补救到了（照发补的那句）；
        None = 不管（照原样往下走：插件报错而 block_plugin_errors 关着）"""
        cat, reason, _ = self._classify(event, text)
        name = ERR_NAMES.get(cat, "其他")
        if cat == "plugin" and not self._on("block_plugin_errors", True):
            return None  # 插件作者调试时关掉这项：「:(」那句照原样发
        if cat == "safety":  # AstrBot 内容安全那句英文提示：群里私聊都不发；不算「回不上」，不换系统提示
            self._note("safety", text, "AstrBot 内容安全的英文提示没发出去", cat="safety", event=event)
            self._drop(event)
            logger.info(f"{TAG} AstrBot 内容安全的英文提示没发出去（{reason}）")
            self._miss(event, "guard_safety", cat="safety")
            return True
        if cat == "empty" and self.tool_spoke(event):
            # （B6 alive-guard-07）模型用 send_message_to_user 发完话、最后没话了（4.29.4 把空输出当报错：EmptyModelOutputError）：
            # 说完了，不是出错 —— 不补调（补了就是同一句发两遍）、不说「没回上」、不算报错类别；那句报错照样不发
            self._tool_done(event)
            self._drop(event)
            logger.info(f"{TAG} 这一轮已经用工具发过话了，最后模型没话（框架报了空输出）：不补调、报错不发")
            return True
        # 模型空回（框架把它当报错）：补调一次。（复查 S4）群里没人找她的那一轮不补（报错照样不发、照样记）
        if cat == "empty" and self._on("rescue_empty") and not self._quiet_turn(event):
            # （复查 N1）补回来的跟别的补调一样洗一遍（工具调用标记 / 抄来的格式），群里再按「一条最多几个字」切
            new = self._wash_new(event, await self._rescue(event))
            if new:
                res.chain = [Comp.Plain(text=new)]
                self._cap_group(event)
                self._note("rescued", self._shown(event, new, NOTE_LEN), "模型空回（框架报了空输出）：补调了一次")
                logger.info(
                    f"{TAG} 模型空回（框架报了空输出，报错没发出去）：补调了一次 → {self._shown(event, new, 20)!r}"
                )
                return False
            self._note("rescue_failed", text, "模型空回，补调也没要到正文：不发")
        if cat == "plugin":
            plugin, handler = plugin_of(text)
            exc = ""
            seen = fk.get_extra(event, "alive_plugin_err", None)  # on_plugin_error 记下的（插件名、处理函数、异常类型）
            if isinstance(seen, dict) and seen.get("plugin"):
                plugin, handler = str(seen.get("plugin")), str(seen.get("handler") or handler or "?")
                exc = str(seen.get("exc") or "")
            plugin = fk.clip(fk.scrub_digits(plugin or "?", "#"), 40)
            kind, default = "plugin_err", PLUGIN_NOTICE
            label = f"插件报错没发出去（{plugin}{'：' + exc if exc else ''}）"
            body = f"{plugin} · {handler or '?'}：{exc}" if exc else text  # 有异常类型就不记异常原文（可能带号码 / 密钥）
        else:
            kind, default, label, body = "errors", None, f"框架报错没发出去（{name}）", text
        self._note(kind, body, label, cat=cat, event=event)
        shown = scrub_error(body, 80)
        code = "guard_plugin" if cat == "plugin" else "guard_error"
        if self._notice(event, res, default=default):
            logger.warning(f"{TAG} {label}，私聊里换成了一句系统提示：{shown!r}")
            self._miss(event, "guard_notice", why=f"{label}：私聊里换成了一句系统提示", cat=cat)
            return True
        self._drop(event)
        logger.warning(f"{TAG} {label}：{shown!r}")
        self._miss(event, code, why=label, cat=cat)
        return True

    def _persona_err(self, event, text):
        """（B4）模型出错了，AstrBot 发的是人格里自定义的报错文案（用户自己写给人看的）：照发，只记一笔（拿不准从轻）"""
        extra = str(fk.get_extra(event, "alive_run_error", "") or "")
        cat = classify_error(extra)[0] if extra else "other"
        self._note("persona_err", text, "模型出错了，发的是人格里自定义的报错文案（照发）", cat=cat, event=event)
        logger.info(
            f"{TAG} 模型出错了，发的是人格里自定义的报错文案（照发，只记一笔"
            + (f"：{ERR_NAMES.get(cat, '其他')}" if extra else "")
            + "）"
        )

    # ───────── 插件报错（B4 alive-guard-02）─────────
    def on_plugin_error(self, event, plugin_name, handler_name, error):
        """别的插件（也可能是本插件）处理这条消息时抛了异常：AstrBot 在钩子之后会往聊天里发「:(\\n\\n在调用插件 X 的处理函数 Y 时出现异常：…」
        （两版 star_request.py：先跑 on_plugin_error 钩子，事件没被停掉而且是被唤醒的才发）。
        群里：替天使之心收口，然后 stop_event（停了 AstrBot 就不发那句；它自己本来也要停掉这条）；私聊：不停 —— 那句到发送前这一步
        换成「回不上时说一声」（同一个人隔一阵才再说）。没唤醒的 AstrBot 本来就不发，不管。记哪个插件、异常类型，不记异常原文。
        → True = 群里拦下了"""
        if not self._on("block_plugin_errors", True):
            return False
        try:
            if not bool(getattr(event, "is_at_or_wake_command", False)) or event.is_stopped():
                return False
            private = self._private(event)
        except Exception:  # noqa: BLE001
            return False
        plugin = fk.clip(fk.scrub_digits(str(plugin_name or "?"), "#"), 40)
        handler = fk.clip(fk.scrub_digits(str(handler_name or "?"), "#"), 40)
        exc = type(error).__name__ if isinstance(error, BaseException) else fk.clip(str(error or "?"), 30)
        fk.set_extra(event, "alive_plugin_err", {"plugin": plugin, "handler": handler, "exc": exc})
        if private:
            return False  # 交给发送前那一步（换成系统提示 / 不发），在那儿记数
        self._note("plugin_err", f"{plugin} · {handler}：{exc}", "插件报错没发到群里", cat="plugin", event=event)
        self._drop(event)
        logger.warning(f"{TAG} 插件报错没发到群里（{plugin} 的 {handler}：{exc}；详细的看 AstrBot 日志）")
        self._miss(event, "guard_plugin", why=f"插件报错（{plugin}：{exc}）：「:(」那句没发到群里", cat="plugin")
        return True

    # ───────── 这一轮怎么结束的（B4 alive-ux-03）─────────
    def on_agent_done(self, event, run_context, response):
        """on_agent_done：这一轮报错了 → 计数（agent_err）、按完整原文分类（同一轮只算一次类别）。不改任何东西：
        要发的那句报错照旧在发送前那一步拦（4.30 的报错结果是 LLM_RESULT、会经过发送前钩子）。
        fk.agent_outcome：4.30 看 run_context.run_end_reason / run_error；4.29.4 只在 runner 抛异常时带 role=err 来（接口报错根本不来）"""
        if not self._on("block_errors"):
            return False
        try:
            out = fk.agent_outcome(run_context, response, event)
        except Exception:  # noqa: BLE001
            return False
        if out.get("reason") != "error":
            return False
        full = str(getattr(run_context, "run_error", "") or "") or str(getattr(response, "completion_text", "") or "")
        fk.set_extra(event, "alive_run_error", full[:4000])
        cat = classify_error(full)[0]
        if cat == "empty" and self.tool_spoke(event):
            return False  # （B6）用工具发完话、最后没话（空输出）：说完了，不算报错（发送前那一步照样不发那句报错）
        self.today()["agent_err"] += 1
        self._count_cat(event, cat, full)
        self._save()
        logger.debug(f"{TAG} 这一轮模型报错了（{ERR_NAMES.get(cat, '其他')}，{out.get('how')}）：{scrub_error(full, 80)!r}")
        return True

    def alert(self, now=None):
        """（B4 ux-03）10 分钟里同一类报错 ≥ 3 次 → 面板总览顶上一条横条（B13 画）：
        {"cat", "name", "n", "why", "fix", "since"}；没有 → None。内容安全那类不出（是群友说了会被拦的词，不是服务出了问题）"""
        now = float(now or time.time())
        cnt, first = {}, {}
        for t, cat in self.err_log:
            if now - float(t) <= ALERT_WIN and cat not in NO_ALERT:
                cnt[cat] = cnt.get(cat, 0) + 1
                first.setdefault(cat, int(t))
        if not cnt:
            return None
        cat = max(cnt, key=lambda c: (cnt[c], -ERR_ORDER.index(c)))
        if cnt[cat] < ALERT_MIN:
            return None
        name, why, fix = ERR_KINDS[cat]
        return {"cat": cat, "name": name, "n": cnt[cat], "why": why, "fix": fix, "since": first[cat]}

    # ───────── 报错私信 AstrBot 管理员（B6 alive-guard-10，默认关）─────────
    def _notify_gap(self):
        """同一类隔多少秒才再私信（notify_gap_min，默认 360 分钟；最少 10 分钟，填 0 / 乱填也按 10 分钟）"""
        return max(10.0, self._num("notify_gap_min", NOTIFY_GAP_MIN)) * 60

    def _say_once(self, what, msg):
        """一天只说一次的日志（不带号码）"""
        day = time.strftime("%Y-%m-%d")
        if self._said_day.get(what) == day:
            return False
        self._said_day[what] = day
        logger.info(f"{TAG} [报错私信] {msg}")
        return True

    def admin_qq(self, event=None):
        """AstrBot 管理员（admins_id）里是 QQ 号的那几个（纯数字；默认的「astrbot」是网页账号、不算），最多 5 个。
        先读这个会话用的那份配置（多配置档案时管理员可能不一样），读不到读默认的。只用来发，不写进日志"""
        ctx, cfg = self.host.context, None
        try:
            umo = fk.umo_of(event) if event is not None else ""
            cfg = ctx.get_config(umo=umo) if umo else ctx.get_config()
        except Exception:  # noqa: BLE001
            cfg = None
        if not hasattr(cfg, "get"):
            try:
                cfg = ctx.get_config()
            except Exception:  # noqa: BLE001
                cfg = None
        out = []
        for x in ((cfg.get("admins_id") if hasattr(cfg, "get") else None) or []):
            s = str(x or "").strip()
            if _QQ_ID.fullmatch(s) and s not in out:
                out.append(s)
        return out[:MAX_ADMINS]

    def _qq_platform(self, event):
        """私信走哪个平台实例：这条消息就是 QQ（aiocqhttp）来的 → 它；不是 → AstrBot 里第一个 aiocqhttp 平台；都没有 → ''"""
        try:
            if str(event.get_platform_name() or "") == "aiocqhttp" and event.get_platform_id():
                return str(event.get_platform_id())
        except Exception:  # noqa: BLE001
            pass
        try:
            for p in getattr(getattr(self.host.context, "platform_manager", None), "platform_insts", None) or []:
                m = p.meta()
                if str(getattr(m, "name", "") or "") == "aiocqhttp" and getattr(m, "id", ""):
                    return str(m.id)
        except Exception:  # noqa: BLE001
            pass
        return ""

    def _maybe_notify(self, event, cat, raw=""):
        """拦下 / 记下一次报错以后（_count_cat）：要不要私信 AstrBot 管理员（notify_admin，默认关）→ 发的理由 / ""（不发）。
        Key 无效 / 余额不足一出现就发；别的类 10 分钟里同一类 ≥ 5 次才发；内容安全那类不发（core/guard.notify_why）。
        同一类 notify_gap_min 分钟（默认 360）最多一条、每天所有类加起来最多 NOTIFY_DAY_MAX 条（都落盘）；只发 admins_id 里的数字 QQ。
        发是后台发（_spawn_notify），失败只记日志"""
        if event is None or not self._on("notify_admin", False):
            return ""
        now = time.time()
        n_win = sum(1 for t, c in self.err_log if c == cat and now - float(t) <= NOTIFY_WIN)
        why = notify_why(cat, n_win)
        if not why:
            return ""
        if now - float(self.notified.get(cat, 0) or 0) < self._notify_gap():
            return ""
        day = time.strftime("%Y-%m-%d")
        if self.notify_day.get("day") != day:
            self.notify_day = {"day": day, "n": 0}
        if int(self.notify_day.get("n") or 0) >= NOTIFY_DAY_MAX:
            self._say_once("day_max", f"今天已经私信了 {NOTIFY_DAY_MAX} 条报错提醒：今天不再发（面板「发出去前检查」照样记）")
            return ""
        admins = self.admin_qq(event)
        if not admins:
            self._say_once("no_admin", f"开着「报错私信 AstrBot 管理员」，可管理员 ID 里没有 QQ 号（默认的 astrbot 是网页账号）：发不了。"
                                       f"去 {ADMIN_WHERE} 加上你的 QQ 号")
            return ""
        pid = self._qq_platform(event)
        if not pid:
            self._say_once("no_platform", "开着「报错私信 AstrBot 管理员」，可 AstrBot 里没有 QQ（aiocqhttp）平台：发不了")
            return ""
        self.notified[cat] = int(now)
        self.notify_day["n"] = int(self.notify_day.get("n") or 0) + 1
        self.today()["notified"] += 1
        self._spawn_notify(pid, admins, self.notify_body(event, cat, raw, n_win, now), cat)
        self._save()
        return why

    def notify_body(self, event, cat, raw="", n_win=1, now=None):
        """私信正文（core/guard.notify_text）：类别、最近 10 分钟 / 今天几次、第一次和最近一次的时间（AstrBot 的时区）、
        打码的会话（「群#k3fa」/「私聊（人#9c1e）」）、打码的报错开头 120 字、去哪改；没有群友原话和名字，5 位以上的数字一律换成 #"""
        now = float(now or time.time())
        clock = getattr(self.host, "clock", None)

        def hm(ts):
            try:
                return clock.hm(ts) if clock is not None else time.strftime("%H:%M", time.localtime(ts))
            except Exception:  # noqa: BLE001
                return time.strftime("%H:%M", time.localtime(ts))

        day = time.strftime("%Y-%m-%d", time.localtime(now))
        first = min((float(t) for t, c in self.err_log if c == cat
                     and time.strftime("%Y-%m-%d", time.localtime(float(t))) == day), default=now)
        n_today = int((self.today().get("err_cats") or {}).get(cat, 0) or 0)
        extra = str(fk.get_extra(event, "alive_run_error", "") or "")
        head = scrub_error(extra if len(extra) > len(str(raw or "")) else raw, NOTIFY_HEAD)
        try:
            where = self.host.mask.where(fk.umo_of(event))
        except Exception:  # noqa: BLE001
            where = ""
        body = notify_text(cat, n_win=max(1, int(n_win)), n_today=max(1, n_today), first=hm(first), last=hm(now),
                           where=where, head=head, gap_min=int(self._notify_gap() // 60))
        return fk.scrub_digits(body, "#")

    def _spawn_notify(self, pid, admins, text, cat):
        """后台发私信（不拖慢这一轮）；没有事件循环 → 不发"""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None
        t = loop.create_task(self._send_notify(pid, list(admins), text, cat))
        self._ntasks.add(t)
        t.add_done_callback(self._ntasks.discard)
        return t

    async def _send_notify(self, pid, admins, text, cat):
        """context.send_message 到「QQ 平台:FriendMessage:QQ号」（两版都有）；失败只记日志（不带号码）→ 发成了几个"""
        ok = 0
        cname = ERR_NAMES.get(cat, "其他")
        for qq in admins:
            try:
                sent = await self.host.context.send_message(f"{pid}:FriendMessage:{qq}", MessageChain().message(text))
                ok += 0 if sent is False else 1
            except Exception as e:  # noqa: BLE001
                logger.warning(f"{TAG} [报错私信] 「{cname}」没发成：{redact(repr(e), 120)}")
        if ok:
            logger.info(f"{TAG} [报错私信] 「{cname}」提醒发给了 {ok} 个 AstrBot 管理员（同一类 {int(self._notify_gap() // 60)} 分钟内不再发）")
        return ok

    async def notify_flush(self):
        """等后台的私信都发完（单测、退出前用）"""
        if self._ntasks:
            await asyncio.gather(*list(self._ntasks), return_exceptions=True)

    def notify_state(self):
        """面板 / 体检（B12、B13）：报错私信开没开、管理员里有几个 QQ 号（不给号码）、隔多久、今天发了几条、每一类上次发的时间"""
        try:
            n_admin = len(self.admin_qq())
        except Exception:  # noqa: BLE001
            n_admin = 0
        day = time.strftime("%Y-%m-%d")
        return {
            "on": self._on("notify_admin", False),
            "admins": n_admin,
            "gap_min": int(self._notify_gap() // 60),
            "today": int(self.notify_day.get("n") or 0) if self.notify_day.get("day") == day else 0,
            "day_max": NOTIFY_DAY_MAX,
            "last": {k: int(v) for k, v in self.notified.items()},
        }

    async def _draft(self, event, res, plain, others, wx):
        """回复开头漏出来模型的英文草稿（v0.4.1）：去掉草稿行；整条都是草稿 → 跟空回一样补调一次，还是没有就不发
        → True = 这条被拦下了（不发）。对话记录（B5）：记进 wx，发送前那一步最后统一改一次"""
        first = next((c for c in plain if (c.text or "").strip()), None)
        if first is None:
            return False
        new, gone = strip_draft(first.text)
        if not gone:
            return False
        first.text = new
        # （复查 M5）草稿行里会带群友名字：面板 / 日志只给打过码的（认得出的名字只留第一个字、长数字换 #；面板 60 字、日志 20 字）
        raw_drop = " / ".join(gone)
        drop, drop_log = self._shown(event, raw_drop, NOTE_LEN), self._shown(event, raw_drop, 20)
        if "".join(c.text or "" for c in plain).strip() or others:
            wx.fns.append(_draft0)
            self._note("draft", drop, "回复开头是模型的草稿：去掉")
            logger.info(f"{TAG} 草稿外泄：回复开头是模型的草稿 → 去掉：{drop_log!r}")
            return False
        if self.tool_spoke(event):  # （B6）这一轮已经用工具发过话：整条草稿不补调、不发
            self._note("draft", drop, "整条都是模型的草稿（这一轮已经用工具发过话）：不发、不补调")
            return self.tool_mute(event, "整条都是草稿", wx)
        if self._quiet_turn(event):  # （复查 S4）群里没人找她：当她选了不说，不花一次补调
            self._note("draft", drop, "整条都是模型的草稿（群里没人找她）：当她选了不说")
            return self._silent(event, wx, "整条都是模型的草稿")
        again = await self._rescue(event) if self._on("rescue_empty") else ""
        again = self._wash_new(event, strip_draft(again)[0] if again else "")
        if again:
            res.chain = [Comp.Plain(text=again)]
            wx.replaced = True
            self._note("draft", drop, "整条都是模型的草稿：去掉")
            self._note("rescued", self._shown(event, again, NOTE_LEN), "整条都是草稿：补调了一次")
            logger.info(
                f"{TAG} 草稿外泄：整条都是模型的草稿（{drop_log!r}）→ 补调了一次 → {self._shown(event, again, 20)!r}"
            )
            return False
        wx.drop = True
        if self._notice(event, res):
            self._note("draft", drop, "整条都是模型的草稿：私聊里换成了一句系统提示")
            logger.warning(f"{TAG} 草稿外泄：整条都是模型的草稿（{drop_log!r}），补调也没要到正文：私聊里换成了一句系统提示")
            self._miss(event, "guard_notice", why="整条都是模型的草稿，补调也没要到：私聊里换成了一句系统提示")
            return True
        self._drop(event)
        self._note("draft", drop, "整条都是模型的草稿：不发")
        logger.warning(f"{TAG} 草稿外泄：整条都是模型的草稿（{drop_log!r}），补调也没要到正文：这条不发")
        self._miss(event, "guard_draft")
        return True

    def _fix(self, event, text=None, drop_turn=False, fn=None, count=True):
        """改对话记录；改不成 → 记一笔 hist_fix_fail（B4：4.30 上那个内部对象没了，改不了；只计数，B12 体检 / B13 面板看）。
        （B5）找到了这一轮、只是记录里那条本来就不用改（比如 AstrBot 自己已经去掉了）→ 不算改不成。
        count=False（复查 N3）：改不成也不记（停掉的那一轮 AstrBot 本来就不存）"""
        ok = self._fix_history(event, text, drop_turn, fn)
        if ok is False and count:
            try:
                self.host.bump("hist_fix_fail")
            except Exception:  # noqa: BLE001
                pass
        return bool(ok)

    def _fix_history(self, event, text=None, drop_turn=False, fn=None):
        """AstrBot 这一轮还没存进对话记录（存的是模型回的整段）：记录里的那条回话也跟发出去的一样洗一遍。
        fn：发送前那一步做过的变换（去思考 / 标记 / 回声 / 草稿 / 截断 / 去 AI 腔 / 口癖 / emoji / 刷屏，按顺序；没给 = 去开头的草稿）；
        text：补调换了一句 → 记录里换成发出去的那句；drop_turn：整条不发 → 这一轮（他那句 + 回话）都不存（AstrBot 遇到空回也是两句都不存）。
        （B6 alive-guard-08）text 给了、那条却没有文字段（模型只回了思考 / 什么都没回：AstrBot 只存了思考段或空的）→ 补一个文字段
        （TextPart，拿不到 → 改不成）；有空的文字段就填它。
        用的是 AstrBot 内部正在跑的那一轮（跟发消息的「叫停」一样）→ True 改了 / None 找到了、不用改 / False 对不上、改不成"""
        fn = fn or _draft0
        try:
            from astrbot.core.pipeline.process_stage.follow_up import (
                _ACTIVE_AGENT_RUNNERS,
            )

            r = _ACTIVE_AGENT_RUNNERS.get(event.unified_msg_origin)
            ctx = getattr(getattr(r, "run_context", None), "context", None)
            if r is None or getattr(ctx, "event", None) is not event:
                return False
            msgs = r.run_context.messages
            last = msgs[-1]
            if getattr(last, "role", "") != "assistant":
                # （复查 N3）找到了这一轮，可模型这次没留下回话（最后一条还是他说的）：没有要洗的那条 —— 不算改不成。
                # 整条不发的：他那句也别存（不然下一轮像是她没理人）
                if drop_turn and getattr(last, "role", "") == "user":
                    last._no_save = True
                    return True
                return None
            if drop_turn:
                prev = msgs[-2] if len(msgs) >= 2 else None
                if getattr(prev, "role", "") != "user":
                    return False
                last._no_save = True
                prev._no_save = True
                return True
            if isinstance(last.content, str):
                new = text if text is not None else fn(last.content)
                if new != last.content:
                    last.content = new
                    return True
                return None
            if text is not None:  # 换成补的那句：只换第一段字（照旧）；（B6）没有字的空文字段就填它，连文字段都没有就补一个
                texts = [p for p in (last.content or []) if getattr(p, "type", "") == "text"]
                tgt = next((p for p in texts if (getattr(p, "text", None) or "").strip()), None) or (texts[0] if texts else None)
                if tgt is not None:
                    if text != tgt.text:
                        tgt.text = text
                        return True
                    return None
                part = _text_part(text)
                if part is None:
                    return False
                if isinstance(last.content, list):
                    last.content.append(part)
                else:
                    last.content = [part]
                return True
            hit = None
            for p in last.content or []:
                t = getattr(p, "text", None)
                if getattr(p, "type", "") == "text" and t and t.strip():
                    new = fn(t)
                    if new != t:
                        p.text = new
                        hit = True
            return hit
        except Exception as e:  # noqa: BLE001  这一层出错不能连累发消息
            logger.debug(f"{TAG} 改对话记录出错：{e!r}")
        return False

    # ───────── 模型回完：什么都没回的救援 ─────────
    def _note_cut(self, event, resp):
        """（B5 alive-guard-13）这一次回复是不是被字数上限截断的（core/guard.cut_by_length 读 raw_completion 的 finish_reason，
        只认明确写了 length / MAX_TOKENS 的）→ 在事件上打标，发送前那一步切到句末。每次（不带工具调用的）回复都重新打：最后一次算数"""
        if not self._on("trim_truncated"):
            return
        try:
            if getattr(resp, "role", "assistant") != "assistant" or getattr(resp, "tools_call_name", None):
                return
            fk.set_extra(event, "alive_cut", bool(cut_by_length(resp)))
        except Exception:  # noqa: BLE001
            pass

    async def on_llm_resp(self, event, resp):
        """模型回完了、却什么正文都没有（也没有图、没有要调的工具）：AstrBot 什么都不会发 → 补调一次。
        （B5）先看这次是不是被字数上限截断的（_note_cut）。
        （B6 alive-guard-07）这一轮已经用 send_message_to_user 发过话：最后没话 = 说完了，不补调（不然同一轮多发一句）。
        （B6 alive-guard-08）补到了：4.29 写回 resp.completion_text（_write_back），这句走正常的发送前 → 发消息（引用 / 打字节奏 / 叫停）
        → 发完（群聊节奏记她说过）→ 存进对话记录；4.30 / 探测没过 → 照旧直接 event.send"""
        self._note_cut(event, resp)
        if not self._on("rescue_empty"):
            return
        try:
            if getattr(resp, "role", "assistant") != "assistant" or getattr(
                resp, "tools_call_name", None
            ):
                return
            if _chain_has_content(getattr(resp, "result_chain", None)) or _bare_think(
                getattr(resp, "completion_text", "") or ""
            ):
                return
            if event.is_stopped():
                return
            cur = event.get_result()
            if cur is not None and _chain_has_content(
                cur
            ):  # 已经有要发的内容了（工具调用的结果等）
                return
        except Exception:
            return
        if self.tool_spoke(event):
            self._tool_done(event)
            logger.info(f"{TAG} 这一轮已经用工具发过话了，最后模型没话：不补调（说完了）")
            return
        if self._quiet_turn(event):  # （复查 S4）群里没人找她：什么都没回 = 没说，不花一次补调（AstrBot 本来就什么都不发）
            self._count("quiet_empty")
            self._turn_over(event)
            logger.info(f"{TAG} 模型什么都没回（群里没人找她的这一轮）：当她选了不说，不补调")
            return
        new = self._wash_new(event, await self._rescue(event))
        if not new:
            self._note("rescue_failed", "", "模型什么都没回，补调也没要到正文")
            logger.warning(f"{TAG} 模型什么都没回，补调一次也没要到正文：这条不发")
            self._miss(event, "guard_empty", why="模型什么都没回，补调也没要到正文")
            return
        if self._write_back(event, resp, new):
            fk.set_extra(event, "alive_cut", False)  # 截断标是原来那次的（多半是想太久把字数用光了），补的这句不切
            self._note("rescued", self._shown(event, new, NOTE_LEN), "模型什么都没回：补调了一次（写回这一轮的回复，走正常发送）")
            logger.info(f"{TAG} 模型什么都没回：补调了一次，写回这一轮的回复（走正常发送、进对话记录）→ {self._shown(event, new, 20)!r}")
            return
        try:
            await event.send(MessageChain().message(new))
        except Exception as e:
            logger.warning(f"{TAG} 补调要到了正文但发不出去：{e!r}")
            return
        fk.set_extra(event, "alive_rescue_sent", True)  # （B5）发送前那一步要是又看到只剩思考的，别再补一次
        try:
            self.host.bump("rescue_direct")  # （B6）补的那句直接发的（4.30 / 探测没过）：不经过发送前、不进对话记录
        except Exception:  # noqa: BLE001
            pass
        self._note("rescued", self._shown(event, new, NOTE_LEN), "模型什么都没回：补调了一次")
        logger.info(f"{TAG} 模型什么都没回：补调了一次 → {self._shown(event, new, 20)!r}")

    def _write_back(self, event, resp, new):
        """（B6 alive-guard-08）4.29：补到的那句写回 resp.completion_text —— AstrBot 在 on_llm_response 之后接着发的正是这个对象
        （4.29.4 agent/runners/tool_loop_agent_runner.py:925-948：_complete_with_assistant_response 调完钩子再 yield 它的 result_chain /
        completion_text；completion_text 的 setter 会同步 result_chain：provider/entities.py:546-561），这句就走正常的发送前 → 发消息 → 发完；
        这一轮存记录时也不再当空回（internal.py:558-564 看的就是它），记录里最后那条 assistant 没有文字段就补一个（_fix）。
        只在都对得上时这样做：这个会话正在跑的那一轮（_ACTIVE_AGENT_RUNNERS，4.29 才有）就是这个事件、它的 final_llm_resp 就是这个 resp、
        不是流式（流式那一轮 llm_result 不再发）、不是「技能式」工具模式（skills_like 重问那条路先发后调钩子）、
        completion_text 是带 setter 的属性、写进去读回来一样（读回不一样就改回去）。
        → True = 写回了（调用方别再 event.send）；False = 照旧 event.send（4.30 没有那个内部对象 / 对不上）"""
        try:
            from astrbot.core.pipeline.process_stage.follow_up import _ACTIVE_AGENT_RUNNERS
        except Exception:  # noqa: BLE001  4.30：整个重写了，没有这个内部对象
            return False
        try:
            r = _ACTIVE_AGENT_RUNNERS.get(event.unified_msg_origin)
            ctx = getattr(getattr(r, "run_context", None), "context", None)
            if r is None or getattr(ctx, "event", None) is not event:
                return False
            if getattr(r, "final_llm_resp", None) is not resp or bool(getattr(r, "streaming", False)):
                return False
            if str(getattr(r, "tool_schema_mode", "") or "") == "skills_like":
                return False  # 「技能式」工具模式重问的那条路是先发、后调钩子（tool_loop_agent_runner.py:950-990）：写回就来不及了
            prop = getattr(type(resp), "completion_text", None)
            if not isinstance(prop, property) or prop.fset is None:
                return False
            old = resp.completion_text
            resp.completion_text = new
            if str(resp.completion_text or "").strip() != str(new).strip():
                try:
                    resp.completion_text = old
                except Exception:  # noqa: BLE001
                    pass
                return False
        except Exception as e:  # noqa: BLE001  探测这一步出错：照旧直接发
            logger.debug(f"{TAG} 补的那句写回这一轮的回复失败（照旧直接发）：{e!r}"[:200])
            return False
        self._fix(event, new)
        return True

    async def _persona(self, umo):
        """补救带的人设：这个会话真用的那个（B4 alive-rhythm-10：host.persona_prompt → fk.session_persona）"""
        try:
            return await self.host.persona_prompt(umo)
        except Exception:  # noqa: BLE001
            return ""

    def _num(self, key, default):
        try:
            v = self.config.get(key, default)
            return max(0.0, float(default if v is None else v))
        except (TypeError, ValueError):
            return float(default)

    async def _rescue_pid(self, umo):
        """补调用哪个模型（alive-guard-09）：「空回复救援：补调用哪个模型」选了、还在 → 它；留空（或找不到了）→ 这个会话的对话模型"""
        sp = self.host.spend
        pid = str(self.config.get("rescue_provider") or "").strip()
        if pid and sp.exists(pid):
            return pid, "provider"
        if pid:
            sp.note_missing("rescue", pid)
        return str(await self.host.context.get_current_chat_provider_id(umo) or ""), "chat"

    async def _rescue(self, event, hint=""):
        """补调一次模型要一句正文（轻量：人设 + 前面几句 + 这条消息）。要不到 → ''
        走 host.spend 那本账（alive-guard-09）：每天最多 rescue_daily_max 次（落盘；0 = 不补）、同一会话 rescue_cooldown_sec 秒内只补一次、
        连着失败 5 次停 10 分钟；到上限 / 冷却 / 停着 → 当补救失败（私聊照旧换成一句系统提示、群里不发）。复读 / 整条草稿这类补调共用这份额度。
        hint（B5 复读）：给模型的只写事实（「你上一条已经发过：「…」」，E1），换掉「你上一次没有给出正文」那一句。4.30 的唤醒那一轮不补。
        （B6）给模型的只写事实（core/guard.RESCUE_FACT / rescue_prompt，E1）：system = 人设 +「（你上一次没有给出正文。）」；prompt 群里带最近
        6 句群聊、私聊带这一轮请求里前面几句（on_llm_req 记的，≤ 6 条 × 200 字）。这一轮已经用工具发过话 → 不补（补了就是多发一句）"""
        umo = event.unified_msg_origin
        said = (getattr(event, "message_str", "") or "").strip()
        if not said:
            return ""
        try:
            if self.host.is_internal(event):
                return ""
        except Exception:  # noqa: BLE001
            pass
        if self.tool_spoke(event):
            return ""
        sp = self.host.spend
        daily = int(self._num("rescue_daily_max", RESCUE_DAILY_MAX))
        if daily <= 0:
            return ""
        cd = self._num("rescue_cooldown_sec", RESCUE_COOLDOWN)
        ck = sp.cool_key(umo)
        left = sp.cooling(ck) if cd > 0 else 0
        if left:
            logger.debug(f"{TAG} 同一个会话 {cd:g} 秒内补调过了（还要 {left:.0f} 秒）：这次不补")
            return ""
        try:
            pid, route = await self._rescue_pid(umo)
            system = (await self._persona(umo)) + "\n" + (str(hint) if hint else RESCUE_FACT)
            prompt = self._rescue_prompt(event, said)
            timeout = float(self.config.get("rescue_timeout_sec", 25.0) or 25.0)
        except Exception as e:
            logger.debug(f"{TAG} 补调模型失败（还没调）：{e!r}")
            return ""
        g = await sp.llm_generate(
            "rescue", provider_id=pid, prompt=prompt, system_prompt=system, daily_max=daily, timeout=timeout, route=route,
            umo=umo,  # （B11）省 token 按群 / 按人记账
        )
        if g.kind in ("ok", "timeout", "fail") and cd > 0:
            sp.cool_put(ck, cd)  # 真调了（成没成都算）：这个会话 cd 秒内不再补
        if not g.ok:
            logger.debug(f"{TAG} 补调模型没成（{g.kind}：{g.why}）"[:200])
            return ""
        return strip_think(getattr(g.value, "completion_text", "") or "")

    def _rescue_prompt(self, event, said):
        """（B6）补调的 prompt（core/guard.rescue_prompt，只写事实）：群里 = 最近 6 句群聊（群聊节奏记的；最后几句就是他这条的话不重复带），
        私聊 = 这一轮请求里前面几句（on_llm_req 从 req.contexts 记的）。给模型看的：名字照常写，她自己说的写「你」、没名字的写「某人」（不放 QQ 号）"""
        name = str(event.get_sender_name() or "").strip() or "某人"
        gid = event.get_group_id()
        if gid:
            hist = list(self.host.shared.recent.get(f"{event.get_platform_id()}:{gid}", ()))[-RESCUE_CTX:]
            rows = [("你" if h.get("role") == "assistant" else (h.get("name") or "某人"), str(h.get("text") or ""))
                    for h in hist if h.get("text")]
            ns = norm(said)
            while rows and rows[-1][0] != "你" and norm(rows[-1][1]) and norm(rows[-1][1]) in ns:
                rows.pop()  # 他这条（攒一攒并过的几条）已经在最近群聊里了：放在「这一轮要回的」那一句，不重复带
            return rescue_prompt(said, name, rows, "群里")
        ctx = fk.get_extra(event, "alive_ctx", None)
        rows = [("你" if r == "assistant" else name, str(t or "")) for r, t in (ctx if isinstance(ctx, list) else [])
                if isinstance(r, str)]
        return rescue_prompt(said, name, rows, "私聊里")

    def snapshot(self):
        """面板「兜底（今天）」：老存档里记下的报错原文在出口也去一遍密钥和长数字。
        （B4）cats：今天按原因分的几次；names：类别的中文短名；alert：10 分钟里同一类 ≥ 3 次的横条（没有 → None）"""
        c = self.config
        td = dict(self.today())
        td["err_cats"] = dict(td.get("err_cats") or {})
        return {
            "today": td,
            "recent": [  # （复查 M5）出口再过一遍：去密钥 / 长数字、认得出的群友名字只留第一个字、60 字（老存档里的也一样）
                dict(x, text=self._clean_note(x.get("text"), NOTE_LEN)) for x in list(self.recent)[-10:][::-1]
            ],
            "config": {
                "enable": truthy(c.get("enable"), True),
                "block_errors": truthy(c.get("block_errors"), True),
                "rescue_empty": truthy(c.get("rescue_empty"), True),
                "strip_draft": truthy(c.get("strip_draft"), True),
                "strip_ai_tone": truthy(c.get("strip_ai_tone"), False),
                "fail_notice": truthy(c.get("fail_notice"), True),
                "rescue_daily_max": int(self._num("rescue_daily_max", RESCUE_DAILY_MAX)),  # （B3）
                "rescue_cooldown_sec": int(self._num("rescue_cooldown_sec", RESCUE_COOLDOWN)),
                "block_plugin_errors": truthy(c.get("block_plugin_errors"), True),  # （B4）
                "no_stream": truthy(c.get("no_stream"), True),
                # （B5）发出去之前洗干净
                "strip_think": truthy(c.get("strip_think"), True),
                "strip_tool_markup": truthy(c.get("strip_tool_markup"), True),
                "strip_echo": truthy(c.get("strip_echo"), True),
                "dedupe": truthy(c.get("dedupe"), True),
                "trim_truncated": truthy(c.get("trim_truncated"), True),
                "strip_emoji": truthy(c.get("strip_emoji"), False),
                "tone_words": len(self._tone_words()),
                "extra_strip": len([x for x in (c.get("extra_strip") or []) if len(str(x or "").strip()) >= EXTRA_MIN])
                if isinstance(c.get("extra_strip"), (list, tuple)) else 0,
                # （B6）工具发的话 / 报错私信管理员
                "wash_tool_send": truthy(c.get("wash_tool_send"), True),
                "notify_admin": truthy(c.get("notify_admin"), False),
                "notify_gap_min": int(self._notify_gap() // 60),
                "group_max_chars": max(0, int(self._num("group_max_chars", 0))),  # （B10）0 = 不限
            },
            "rescue": self._rescue_state(),  # （B3）今天补调了几次 / 上限
            "cats": dict(td["err_cats"]),
            "names": dict(ERR_NAMES),
            "alert": self.alert(),
            "notify": self.notify_state(),  # （B6）报错私信管理员：开没开、有几个 QQ 号的管理员（不给号码）、今天几条
        }

    def cats_text(self):
        """/活人感 里那一格：今天按原因分的几次（「余额不足 2、限流 1」）；没有 → ""（类别顺序照 ERR_KINDS）"""
        cats = self.today().get("err_cats") or {}
        return "、".join(f"{ERR_NAMES[c]} {int(cats[c])}" for c in ERR_ORDER if int(cats.get(c, 0) or 0) > 0)

    def _rescue_state(self):
        """面板「兜底」：今天补调了几次（账本里的，按 AstrBot 时区分天）/ 上限；停着的话停到几点"""
        try:
            sp = self.host.spend
            return {"used": sp.used("rescue"), "max": int(self._num("rescue_daily_max", RESCUE_DAILY_MAX)),
                    "trip_until": int(sp.tripped("rescue") or 0)}
        except Exception:  # noqa: BLE001
            return {"used": 0, "max": 0, "trip_until": 0}
