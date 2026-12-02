"""
发消息（v0.2.0 新增）：打字节奏 / 打字刹车 / 群里引用哪条 —— AstrBot 这一层（规则在 core/send.py）

AstrBot 发一轮回话的顺序（4.29，从源码里对的：pipeline/result_decorate、pipeline/respond）：
  发送前钩子（on_decorating_result，本插件在这里「上弦」）→ AstrBot 自己分段（「分段回复」开着时按句子切开）→
  AstrBot 自己加引用（「引用回复」开着时，在最前面插一个 Reply = 触发这一轮的那条消息）→
  一段一段发：每段先睡 AstrBot 的「分段间隔」，再 event.send(这一段) → 都发完 → after_message_sent 钩子
上弦时把这一轮的 event.send 换成一层薄壳，AstrBot 每发一段都先经过它（B10 起还能自己分段：前几段由本插件经这层薄壳发，见下面 B10）：
  - 打字节奏：这一段该「打」多久（core/send.typing_delay），AstrBot 的分段间隔已经睡过的那部分算进去，只补差的（不会两边都等）；
  - 打字刹车：两段之间、补等的时候看一眼对方又说了什么（core/send.Ears），该停就不往下发了；
    已经发的才算她说过的：AstrBot 马上要存进对话记录的那句回话，改成只到发出去的那段为止（下一轮她知道自己没说完）；
  - 引用：第一段发出去之前，把 AstrBot 插的那个 Reply 换成「找她的那一条」（core/send.pick_quote），该不引用的就去掉。
  - 叫停（v0.4.0，默认开）：每一段发之前（第一段也算）、补等的时候都看一眼 —— 他把她在回的那句撤回了，
    或者又明确说了「算了 / 不用了 / 别说了」→ 这段和后面的都不发（第一段已经发出去了也一样）；
    对话记录：发出去几段就只留几段；一段都没发 → 这一轮（他那句 + 没发的回话）都不进对话记录（AstrBot 自己遇到空回也是这样）。
after_message_sent（最高优先级）把 event.send 换回去，别的插件在这之后发的话不受影响。
全都关着 / 流式输出 / 不是模型的回话（指令回复、别的插件发的）→ 不上弦，跟以前完全一样。
隐私打码（alive-03，modules/privacy.py）：日志里的会话写「default:群#k3fa」（不打 UMO 原文），叫停 / 刹车的理由里他的名字只留第一个字，
  原话预览先把长数字换成 #；面板「最近几次刹车」的人只给编号和名字首字（新记的只存显示编号 + key）。
B4（alive-01 / alive-gather-07）：4.30 的唤醒那一轮（定时任务 / 后台任务 / 子代理 / 别的插件 run_turn：host.is_internal）不上弦 ——
  它的消息 id 是 AstrBot 随手编的，引用会挂到一条不存在的消息上；它也不是「他说了一句」，heard 在 main.on_message 入口就跳过了。
  刹车 / 叫停改不成对话记录（4.30 上那个内部对象没了）→ 记一笔 hist_fix_fail（只计数，不整段写回，B12 体检 / B13 面板看）。
B9（alive-C3）「正在输入」：私聊里攒一攒等完、各道闸都放行以后（main.on_waiting 最后一步 typing_start），每 4 秒调一次 QQ 的
  set_input_status（event_type=1），他那边看到「对方正在输入…」，到要发第一段（发送前那一步 arm）、这一轮被停、或者 60 秒为止；
  打字节奏补等的时候同样刷新。只在 QQ（aiocqhttp）上；第一次调不通（报错 / 回执说不行 / 超时）就把这个平台记成不支持、1 小时内不再调。
  群里（ack_emoji，默认关：贴的表情群里人人都看得到）：有人 @ 它、5 秒还没发 → 给找她的那条贴个表情回应，发出第一段 / 停了 / 60 秒就撤掉。
  被拦下的轮次（攒一攒让位、免打扰、省 token、私聊收尾）不调；排着队被后来那句接走的（unwait）马上停。
B10（发消息：自己分段 + 发送细节）：
  - 上弦按结果记（alive-send-19）：st["res"] 是这一轮的结果对象；同一个事件来了新结果（调过工具的最终回答；上一个结果在 AstrBot 的
    RespondStage 提前 return、没走到 after_message_sent）→ 先按旧的卸弦再重新上弦。卸弦先确认 event.send 还是我们这层（is 比较）：
    是就换回去；不是（AstrNa 这类在外面又包了一层）→ 不动它那层，把我们这层标成透传（st["dead"]，薄壳开头看见就直接调原来的）。
  - 自己分段（alive-send-01 / -02，send.self_split；新装开、升级的人第一次加载写成关）：发送前最后一个钩子（main.on_decorate_last，
    -sys.maxsize+200，别的插件都改完了）里切好（core/send.split_reply），前几段自己 event.send（走薄壳：打字节奏 / 刹车 / 叫停 /
    引用照常），最后一段放回 result.chain 交给 AstrBot 发（after_message_sent 照常来）。段与段之间看刹车 / 叫停 / /stop。
    没开打字节奏时用轻节奏（core/send.light_delay）。引用只挂第一段：smart 时把 AstrBot 的「引用回复」开没开当成「AstrBot 要引用」；
    AstrBot 插在最后一段上的 Reply 去掉；开了「回复时 @」的，@ 挪到第一段。发完（after_sent，max-1）把 result.chain 换回整段真发出去的，
    别的插件在 after_message_sent 里读结果照样看得到整段。不接管（照旧交给 AstrBot）：AstrBot 的「分段回复」开着、TTS 会对这一轮生效、
    文转图会把这一轮变成图、填了「回复时的文本前缀」、开着「显示思考内容」、超过合并转发阈值、装了对话分段 Pro / 输出增强 / 智能分段。
  - 段尾句号（alive-send-03 / guard-15，send.trim_period）：每条发出去之前去掉段尾的单个「。」和句首孤立的冒号（只改发出去的字）；
    刹车改对话记录时 kept_text 拿去之前的原文对。
  - 合并转发（alive-send-06 / guard-14）：AstrBot 自己包的那个节点名字是「AstrBot」→ 换成她在这个群的群名片 / QQ 昵称（群聊节奏缓存的，
    没有就 get_login_info 问一次）；发合并转发 QQ 明确回了失败（core/send.forward_failed：retcode 不是 0，NapCat 常见 1200）→
    拆成最多 5 条普通消息发一次（只降一次；超时这种可能已经发出去的不降，照旧抛给 AstrBot）。
  - 让路（alive-send-05）：装了输出增强只让打字节奏（send_pace），装了智能分段让刹车 / 叫停（send_stop）；两家都让自己分段（send_split）。
"""

import asyncio
import copy
import time
from collections import defaultdict, deque

import astrbot.api.message_components as Comp
from astrbot.api import logger

from .. import fishkit as fk
from .guard_mod import tool_same
from .privacy import member_names
from ..core.send import (
    FWD_FALLBACK_MAX,
    SPLIT_MAX_CAP,
    Asks,
    Conf,
    Daily,
    Ears,
    chars,
    forward_failed,
    kept_text,
    light_delay,
    pic_delay,
    pick_quote,
    progress_why,
    retcode_of,
    split_reply,
    trim_head,
    trim_tail,
    typing_delay,
)

TAG = "[发消息]"
TAG_B = "[刹车]"
TAG_H = "[叫停]"
RECALL = ("group_recall", "friend_recall")
# （B9 alive-C3）「正在输入」/ 群里贴表情
TYPING_EVERY = 4.0  # 每几秒刷新一次「对方正在输入」
TYPING_MAX = 60.0  # 一轮最多显示多久
TYPING_TIMEOUT = 3.0  # 调一次最多等几秒（超时当调不通）
TYPING_OFF_SEC = 3600.0  # 调不通：这个平台多久不再调
TYPING_MIN_WAIT = 1.0  # 打字节奏补等不到这么久的不刷新
ACK_AFTER = 5.0  # 群里：@ 它以后多少秒还没发才贴表情
ACK_EMOJI = 212  # 贴哪个表情（QQ 表情「托腮」：在想）
ACK_POLL = 1.0  # 贴上以后多久看一次发没发
# （B10）自己分段 / 合并转发
NICK_TIMEOUT = 3.0  # 问一次自己的 QQ 昵称（get_login_info）最多等几秒
ASTR_NODE_NAME = "AstrBot"  # AstrBot 把长回复包成合并转发时写死的节点名字（两版 result_decorate/stage.py）
SKIP_WHY = {  # 开着自己分段、这一轮不接管的原因（日志一天每种说一次；面板「今天」记 split_skip）
    "astr_seg": "AstrBot 的「分段回复」开着（交给它切，免得切两遍；想用活人感的分段就把它关掉）",
    "prefix": "填了「回复时的文本前缀」（AstrBot 只会加在最后一段前面）",
    "tts": "AstrBot 的「语音回复」（TTS）会对这一轮生效（切了只有最后一段变语音）",
    "t2i": "文转图会把这一轮变成一张图",
    "reasoning": "开着「显示思考内容」（AstrBot 会把思考挂在最后一段前面）",
    # （复查 M3）AstrBot 发送那一步拿整段跟工具发过的比、一样就不发；切了以后最后一段对不上，同一句就会再发一遍
    "tool_same": "这一轮模型已经用工具（send_message_to_user）发过一模一样的一句（AstrBot 会跳过不发；切了就对不上、会再发一遍）",
}


def _on(v, default=False):
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on", "开")


def _int(v, default=0):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _kind(c):
    """消息组件 → 切段时的种类（core/send.split_reply 认的）"""
    if isinstance(c, Comp.Plain):
        return "text"
    if isinstance(c, Comp.Reply):
        return "reply"
    if isinstance(c, Comp.At):
        return "at"
    if isinstance(c, Comp.Face):
        return "face"
    if isinstance(c, Comp.Image):
        return "image"
    return "other"


def _parts_of(chain):
    return [(_kind(c), (c.text or "") if isinstance(c, Comp.Plain) else c) for c in chain or ()]


def _comps_of(seg):
    """切好的一段 [(种类, 值)] → 要发的组件：字换成新的 Plain（整段首尾的空白去掉、空的不要），别的原样"""
    out = [Comp.Plain(text=str(v)) if k == "text" else v for k, v in seg if k != "text" or str(v or "")]
    texts = [i for i, c in enumerate(out) if isinstance(c, Comp.Plain)]
    if texts:
        a, b = texts[0], texts[-1]
        out[a] = Comp.Plain(text=out[a].text.lstrip())
        out[b] = Comp.Plain(text=out[b].text.rstrip())
    return [c for c in out if not (isinstance(c, Comp.Plain) and not c.text)]


def _with_chain(message, chain):
    """同一条消息换一份组件（复制一份，不改原来那条：非分段时 AstrBot 发的就是 result.chain 本身）"""
    m = copy.copy(message)
    m.chain = list(chain)
    return m


def _msg_of(res, comps):
    """从这一轮的结果派生一条要发的消息（照 AstrBot 自己分段的写法 result.derive；老版本没有 derive 就复制一份）"""
    fn = getattr(res, "derive", None)
    if callable(fn):
        try:
            return fn(list(comps))
        except Exception:  # noqa: BLE001
            pass
    return _with_chain(res, comps)


def _model(res):
    fn = getattr(res, "is_model_result", None) or getattr(res, "is_llm_result", None)
    try:
        return bool(fn()) if callable(fn) else False
    except Exception:  # noqa: BLE001
        return False


def receipt_ok(r):
    """QQ 回执算成功吗：没有回执 / 回执里 retcode 是 0（status ok / async）/ NapCat 回的一句「… success」都算；
    明说失败的（retcode 不是 0、status failed、字里带 fail / error）不算"""
    if r is None or r is True:
        return True
    if r is False:
        return False
    if isinstance(r, dict):
        if "retcode" in r and str(r.get("retcode")) not in ("0",):
            return False
        return str(r.get("status") or "ok").lower() in ("ok", "async")
    if isinstance(r, str):
        low = r.lower()
        return "fail" not in low and "error" not in low
    return True


def _plain(comps):
    return "".join(c.text for c in comps or () if isinstance(c, Comp.Plain))


def notice_of(event):
    """这是 QQ 的通知事件（撤回 / 戳一戳…，不是有人说了话）→ 原始的通知 dict；不是 → None"""
    raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
    try:
        if hasattr(raw, "get") and raw.get("post_type") == "notice":
            return raw
    except Exception:  # noqa: BLE001, S110  这一层出错不能连累 AstrBot 发消息
        pass
    return None


class SendMod:
    """打字节奏 + 打字刹车 + 群里只引用找她的那一条"""

    name = "send"

    def __init__(self, host):
        self.host = host
        self.config = host.sub("send")
        self.conf = Conf(self.config)
        st = host.store.get("send")
        self.daily = Daily(st.get("stats"))
        self.recent = deque(st.get("recent") or [], maxlen=20)  # 最近几次刹车
        self.ears = Ears()
        self.asks = Asks()
        # 会话 -> 群里最近的消息 [(时间, 谁, 消息 id)]（她自己说的 谁 = "self"）
        self.timeline = defaultdict(lambda: deque(maxlen=200))
        self._tasks = {}  # （B9 alive-C3）id(事件) -> 「正在输入」/ 贴表情的小任务
        self._acking = set()  # 已经贴上表情、等着自己撤的任务（id）
        self._off = {}  # (平台实例 id, typing / ack) -> 到什么时候之前不再调（调不通过）
        self._nick = {}  # （B10）机器人号 -> 它的 QQ 昵称（合并转发节点改名用；get_login_info 问过一次就记下，问不到记空）
        self._skip_said = {}  # （B10）这一轮不自己分段的原因 -> 哪天在日志里说过了（一天每种说一次）
        self.split_note = ""  # （B10）升级上来、自己分段被写成关了：面板提示的那句（main._migrate_split 设）
        host.store.register("send", self.dump)

    def dump(self):
        return {"stats": self.daily.today(), "recent": list(self.recent)}

    def _on(self):
        return self.host.active("send") and bool(self.conf("enable"))

    # ───────── 每条消息 / 通知：记下来（刹车、引用要看）─────────
    def on_notice(self, event, raw):
        """撤回：记下撤回了哪条（她正在回的就是这条 → 刹车）"""
        if not self._on():
            return
        try:
            if raw.get("notice_type") in RECALL:
                self.ears.recall(event.unified_msg_origin, raw.get("message_id"))
        except Exception:  # noqa: BLE001, S110  这一层出错不能连累 AstrBot 发消息
            pass

    def heard(self, event):
        """有人说了一句：一到就记（群聊节奏可能要等模型判断好几秒，刹车不能等它）。
        这时 is_at_or_wake_command 只认 @ / 引用 / 唤醒词 / 私聊；群聊节奏决定接的，判断完再由 woke() 补上"""
        if not self._on():
            return
        try:
            key = event.unified_msg_origin
            uid, sid = str(event.get_sender_id() or ""), str(event.get_self_id() or "")
            if not uid or uid == sid:
                return
            text = (event.message_str or "").strip()
            now = time.time()
            event.set_extra("alive_heard_t", now)
            self.ears.heard(
                key,
                uid,
                text,
                woke=self._woke(event, text),
                t=now,
                to_other=self._to_other(event),
            )
            if event.get_group_id():
                self.timeline[key].append(
                    (now, uid, str(getattr(event.message_obj, "message_id", "") or ""))
                )
        except Exception as e:  # noqa: BLE001  这一层出错不能连累 AstrBot 发消息
            logger.debug(f"{TAG} 记消息出错：{e!r}")

    @staticmethod
    def _to_other(event):
        """（v0.4.0）@ 了别人、或者引用的是别人的话：在跟那个人说（他这时候说「算了」不是叫她停）"""
        try:
            sid, uid = str(event.get_self_id() or ""), str(event.get_sender_id() or "")
            for c in event.get_messages() or []:
                if isinstance(c, Comp.At):
                    q = str(getattr(c, "qq", "") or "")
                    if q and q not in (sid, "all"):
                        return True
                elif isinstance(c, Comp.Reply):
                    q = str(getattr(c, "sender_id", "") or "")
                    if q and q not in ("0", sid, uid):
                        return True
        except Exception:  # noqa: BLE001  这一层出错不能连累 AstrBot 发消息
            pass
        return False

    @staticmethod
    def _woke(event, text):
        """这条之后会不会再叫模型回他（指令不算）"""
        return bool(getattr(event, "is_at_or_wake_command", False)) and not (
            text or ""
        ).startswith("/")

    def woke(self, event):
        """群聊节奏判断完了：决定接这条（没 @ 但在接她的话 / 挑着接）→ 记成「会再回他」"""
        t = event.get_extra("alive_heard_t")
        if not t or not self._on():
            return
        if self._woke(event, event.message_str):
            self.ears.wake(
                event.unified_msg_origin, str(event.get_sender_id() or ""), t
            )

    # ───────── 要叫模型了：登记「这个人在等她回」─────────
    @staticmethod
    def _ask_of(event):
        """这一轮「找她的那一条」：攒一攒并过的用它记下的；否则 @ / 引用她 / 叫她 / 接她的话 = 这条本身；她自己插话 → None"""
        a = event.get_extra("fatfish_ask")
        if isinstance(a, dict):
            return dict(a) if a.get("mid") else None
        kind = event.get_extra("fatfish_kind")
        if kind in ("follow", "direct") or (  # （B7）direct：群聊节奏认出「句中叫它名字 + 问它」，跟 @ 它一样算有人找它
            not kind and getattr(event, "is_at_or_wake_command", False)
        ):
            mid = getattr(event.message_obj, "message_id", None)
            return {"mid": str(mid)} if mid not in (None, "") else None
        return None

    def waiting(self, event):
        if not self._on():
            return
        try:
            ask = self._ask_of(event) or {}
            if ask:
                ask.update(
                    uid=str(event.get_sender_id() or ""),
                    name=event.get_sender_name() or "",
                )
            event.set_extra("alive_ask", ask)
            if ask and event.get_group_id():
                self.asks.add(
                    event.unified_msg_origin,
                    id(event),
                    ask["uid"],
                    ask["name"],
                    ask["mid"],
                )
        except Exception as e:  # noqa: BLE001  这一层出错不能连累 AstrBot 发消息
            logger.debug(f"{TAG} 登记等回的人出错：{e!r}")

    def unwait(self, event):
        """（B9 alive-gather-01）这一轮被攒一攒停掉了（排着队时他又补了一句、并进了下一轮）：撤销等回登记、停掉「正在输入」"""
        try:
            self.asks.done(event.unified_msg_origin, id(event))
            event.set_extra("alive_ask", None)
        except Exception:  # noqa: BLE001
            pass
        self.typing_stop(event)

    def on_llm_req(self, event):
        event.set_extra("alive_t_req", time.time())

    # ───────── 「正在输入」/ 群里贴表情（B9 alive-C3）─────────
    def _off_now(self, event, kind):
        try:
            until = self._off.get((str(event.get_platform_id() or ""), kind))
        except Exception:  # noqa: BLE001
            return True
        return bool(until) and time.time() < until

    def _mark_off(self, event, kind, why):
        """调不通：这个平台 1 小时内不再调这一样（日志一小时最多一条，不带号码）"""
        try:
            key = (str(event.get_platform_id() or ""), kind)
        except Exception:  # noqa: BLE001
            key = ("", kind)
        if self._off.get(key, 0) > time.time():
            return
        self._off[key] = time.time() + TYPING_OFF_SEC
        what = "「对方正在输入」（set_input_status）" if kind == "typing" else "群里贴表情（set_msg_emoji_like）"
        logger.info(f"{TAG} 这个 QQ 端调不通{what}：{fk.clip(str(why), 40)} → 1 小时内不再调（不影响回话）")

    def typing_start(self, event):
        """main.on_waiting 最后一步（攒一攒等完、免打扰 / 私聊收尾 / 省 token 都放行了）：私聊起「正在输入」的小任务；
        群里 ack_emoji 开着、有人找她（@ / 引用 / 叫她）时起贴表情的小任务。→ 起了的任务 / None。出错一律不管（不影响回话）"""
        try:
            if not self._on() or event.is_stopped() or self.host.is_internal(event):
                return None
            if str(event.get_platform_name() or "") != "aiocqhttp":
                return None
            private = bool(event.is_private_chat()) or not event.get_group_id()
            kind = "typing" if private else "ack"
            if not self.conf("typing_status" if private else "ack_emoji") or self._off_now(event, kind):
                return None
            mid = ""
            if not private:
                mid = str((event.get_extra("alive_ask") or {}).get("mid") or "")
                if not mid:
                    return None  # 她自己插话、没人找她：不贴
            old = self._tasks.pop(id(event), None)  # 同一轮起过的（不该有）：换掉，不设「停」的记号
            if old is not None and not old.done() and id(old) not in self._acking:
                old.cancel()
            coro = self._typing_loop(event) if private else self._ack_loop(event, mid)
            task = asyncio.ensure_future(coro)
            if len(self._tasks) > 200:  # 被别的插件停掉、没走到发送那一步的轮次：做完的任务清掉
                self._tasks = {k: t for k, t in self._tasks.items() if not t.done()}
            self._tasks[id(event)] = task
            return task
        except Exception as e:  # noqa: BLE001
            logger.debug(f"{TAG} 起「正在输入」出错（不影响回话）：{e!r}"[:200])
            return None

    def typing_stop(self, event):
        """停掉这一轮的「正在输入」/ 贴表情任务（要发第一段了、这一轮被停了、发完了）；贴着的表情由任务自己撤"""
        try:
            event.set_extra("alive_typing_done", True)
        except Exception:  # noqa: BLE001
            pass
        t = self._tasks.pop(id(event), None)
        if t is not None and not t.done() and id(t) not in self._acking:  # 已经贴上表情的：让它自己撤（不 cancel）
            t.cancel()

    def _done(self, event, t0):
        try:
            return bool(event.get_extra("alive_typing_done")) or event.is_stopped() or time.time() - t0 >= TYPING_MAX
        except Exception:  # noqa: BLE001
            return True

    async def _call(self, event, kind, action, **params):
        """调一次 QQ 的接口 → True = 成了；调不通 → 记成不支持（1 小时）"""
        bot = fk.bot_of(self.host.context, event=event)
        if bot is None or not callable(getattr(bot, "call_action", None)):
            self._mark_off(event, kind, "拿不到 QQ 的接口")
            return False
        try:
            r = await fk.call_onebot(bot, action, self_id=event.get_self_id(), timeout=TYPING_TIMEOUT, **params)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            self._mark_off(event, kind, type(e).__name__)
            return False
        if not receipt_ok(r):
            self._mark_off(event, kind, "QQ 端说不行")
            return False
        return True

    async def _ping(self, event):
        uid = str(event.get_sender_id() or "")
        return await self._call(event, "typing", "set_input_status", user_id=int(uid) if uid.isdigit() else uid, event_type=1)

    async def _typing_loop(self, event, sec=None):
        """每 4 秒刷新一次「对方正在输入」，到要发第一段 / 这一轮被停 / 60 秒（sec 给了：只刷这么久，打字节奏补等用）"""
        t0, n = time.time(), 0
        try:
            while not (sec is None and self._done(event, t0)) and not (sec is not None and time.time() - t0 >= sec):
                if self._off_now(event, "typing") or not await self._ping(event):
                    return n
                if n == 0 and sec is None:
                    self.daily.add("typing_shown")
                n += 1
                await asyncio.sleep(TYPING_EVERY if sec is None else min(TYPING_EVERY, max(0.05, sec - (time.time() - t0))))
        except asyncio.CancelledError:
            return n
        except Exception as e:  # noqa: BLE001
            logger.debug(f"{TAG} 「正在输入」出错（不影响回话）：{e!r}"[:200])
        return n

    async def _ack_loop(self, event, mid):
        """群里：@ 它以后 5 秒还没发 → 给找她的那条贴个表情；发出第一段 / 这一轮停了 / 60 秒 → 撤掉"""
        t0 = float(event.get_extra("alive_heard_t") or time.time())
        task = asyncio.current_task()
        try:
            await asyncio.sleep(max(0.0, t0 + ACK_AFTER - time.time()))
            if self._done(event, t0) or event.get_extra("alive_sent_any"):
                return False
            mid_v = int(mid) if str(mid).isdigit() else mid
            if not await self._call(event, "ack", "set_msg_emoji_like", message_id=mid_v, emoji_id=ACK_EMOJI, set=True):
                return False
            self.daily.add("acked")
            if task is not None:
                self._acking.add(id(task))  # 贴上了：之后 typing_stop 不再 cancel 它（让它自己把表情撤掉）
            while not (event.get_extra("alive_sent_any") or event.is_stopped() or time.time() - t0 >= TYPING_MAX):
                await asyncio.sleep(ACK_POLL)
            await self._call(event, "ack", "set_msg_emoji_like", message_id=mid_v, emoji_id=ACK_EMOJI, set=False)
            return True
        except asyncio.CancelledError:
            return False
        except Exception as e:  # noqa: BLE001
            logger.debug(f"{TAG} 群里贴表情出错（不影响回话）：{e!r}"[:200])
            return False
        finally:
            if task is not None:
                self._acking.discard(id(task))

    def _typing_during(self, event, sec):
        """（B9）打字节奏补等的时候：私聊接着刷新「正在输入」→ 任务 / None（不到 1 秒、群里、开关关着、调不通过的不刷）"""
        try:
            if sec < TYPING_MIN_WAIT or not self.conf("typing_status") or self._off_now(event, "typing"):
                return None
            if str(event.get_platform_name() or "") != "aiocqhttp" or event.get_group_id():
                return None
            return asyncio.ensure_future(self._typing_loop(event, sec=sec))
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _end(task):
        if task is not None and not task.done():
            task.cancel()

    def close(self):
        """插件关掉 / 热重载：「正在输入」/ 贴表情的小任务都停掉（贴着的表情 QQ 那边过一会儿自己就没了）"""
        for t in list(self._tasks.values()):
            self._end(t)
        self._tasks.clear()

    # ───────── 发送前：上弦 ─────────
    @staticmethod
    def _private(event):
        try:
            return bool(event.is_private_chat()) or not event.get_group_id()
        except Exception:  # noqa: BLE001
            return False

    def _split_max(self):
        return max(1, min(SPLIT_MAX_CAP, _int(self.conf("split_max"), 3)))

    def _split_on(self, event, private):
        """（B10）这一轮自己分段吗（上弦时定）：开关开着、QQ 上、没给对话分段 Pro / 输出增强 / 智能分段让路、最多几条 ≥ 2"""
        if not self.conf("self_split") or self._split_max() < 2:
            return False
        try:
            if str(event.get_platform_name() or "") != "aiocqhttp":
                return False
        except Exception:  # noqa: BLE001
            return False
        return not self.host.yield_reason("send_split", private=private)

    def arm(self, event):
        """发送前钩子的最后一步（兜底、群聊节奏都处理完了）：要管的话，把这一轮的 event.send 换成薄壳。
        （B10 alive-send-19）按结果上弦：同一个事件上一个结果的弦还挂着（AstrBot 提前 return、没走到 after_message_sent）→ 先卸再上"""
        self.typing_stop(event)  # （B9 alive-C3）要发了（或者被停了）：「正在输入」不再刷（发出去的那条自己会把它清掉）
        try:
            if event.is_stopped():
                self.asks.done(event.unified_msg_origin, id(event))
                return
            if not self._on():
                return
            if self.host.is_internal(event):
                return  # （B4）4.30 的唤醒那一轮：不是有人在等她回，消息 id 是编的（引用会挂空）—— 不管
            res = event.get_result()
            if res is None or not res.chain or not res.is_llm_result():
                return  # 流式输出、指令回复、别的插件发的话：不管
            private = self._private(event)
            # （B10 alive-send-05）装了输出增强：只让打字节奏（它自己按字数等）；装了智能分段：刹车 / 叫停让路（它后面几段绕过 event.send）
            pace_y = bool(self.host.yield_reason("send_pace", private=private))
            stop_y = bool(self.host.yield_reason("send_stop", private=private))
            typing = self.conf("typing_human") and not pace_y
            brake = self.conf("typing_brake") and not stop_y
            halt = self.conf("halt") and not stop_y
            mode, trim = self.conf("quote_mode"), self.conf("trim_period")
            split = self._split_on(event, private)
            if not (typing or brake or halt or mode != "off" or trim or split):
                return
            old = event.get_extra("alive_send")
            if isinstance(old, dict):
                if old.get("res") is res:
                    return  # 这个结果已经上过弦了
                self._disarm(event, old)  # 上一个结果没走到发完那一步（调过工具的最终回答 / 被别的插件清空了）
                logger.debug(f"{TAG} 同一个事件来了新的结果：上一个的弦先卸掉再重新上")
            group = bool(event.get_group_id())
            now = time.time()
            t_req = event.get_extra("alive_t_req")
            key = event.unified_msg_origin
            # 她在回的那几条：一般就是这条；攒一攒里最后那条他撤回了、只回前面几条的（v0.4.0）→ 攒一攒记下的那几条
            fm = event.get_extra("fatfish_mids")
            mids = (
                {str(x) for x in fm if x}
                if isinstance(fm, (list, tuple)) and fm
                else {str(getattr(event.message_obj, "message_id", "") or "")}
            )
            ask = event.get_extra("alive_ask") or {}
            if ask.get("mid"):
                mids.add(str(ask["mid"]))
            st = {
                "i": 0,
                "t_last": now,
                "lead": max(0.0, now - float(t_req)) if t_req else 0.0,
                "last_in": event.message_str or "",
                "full": _plain(res.chain),
                "sent": [],
                "dropped": [],
                "braked": None,
                "halted": None,  # （v0.4.0）叫停的原因
                "halt_rec": None,
                "halt": halt,
                "typing": typing,
                "brake": brake,
                "quote": mode,
                "quote_done": mode == "off",
                "group": group,
                "had_send": "send" in event.__dict__,
                "old_send": event.__dict__.get("send"),
                "rnd": {
                    "key": key,
                    "uid": str(event.get_sender_id() or ""),
                    "name": event.get_sender_name() or "",
                    "t0": float(t_req or now),
                    "mids": mids,
                    "heard0": self.ears.heard_n(key),
                    "group": group,
                    "flood": self.conf("brake_flood"),
                },
                # （B10）按结果上弦 / 卸弦先确认还是我们这层 / 自己分段 / 段尾句号 / /stop
                "res": res,
                "shell": None,
                "dead": False,
                "trim": trim,
                "split_on": split,
                "split": False,
                "stop_ok": not stop_y,
                "stop0": bool(event.get_extra("agent_stop_requested")),  # 上弦时就已经是 /stop 过的（AstrBot 在发停下来之前生成的那部分）：不算
            }
            orig = event.send

            async def send(message, _st=st, _orig=orig):
                if _st.get("dead"):  # （B10）卸弦时外面又被别的插件包了一层：我们这层改成直接透传
                    return await _orig(message)
                return await self._send(event, _orig, _st, message)

            st["shell"] = send
            event.send = send
            event.set_extra("alive_send", st)
            if typing:
                self.daily.add("typed")
        except Exception as e:  # noqa: BLE001  这一层出错不能连累 AstrBot 发消息
            logger.warning(
                f"{TAG} 上弦出错（这一轮照 AstrBot 原来的样子发）：{e!r}"[:200]
            )

    def _disarm(self, event, st):
        """（B10 alive-send-19）卸弦：event.send 还是我们这层（is 比较）→ 换回上弦前的样子；
        不是（外面又被别的插件包了一层，比如 AstrNa 的合并转发重试）→ 不动它那层，把我们这层标成透传（薄壳开头看见 dead 直接调原来的）"""
        try:
            event.set_extra("alive_send", None)
        except Exception:  # noqa: BLE001
            pass
        shell = st.get("shell") if isinstance(st, dict) else None
        if shell is None:  # 老格式 / 没装上薄壳的：没有要卸的
            return False
        try:
            cur = event.__dict__.get("send")
            if cur is shell:
                if st.get("had_send"):
                    event.__dict__["send"] = st.get("old_send")
                else:
                    event.__dict__.pop("send", None)
                return True
        except Exception:  # noqa: BLE001, S110  这一层出错不能连累 AstrBot 发消息
            pass
        st["dead"] = True
        return False

    def _stop_new(self, event, st):
        """（B10）上弦以后他用了 /stop（AstrBot 在事件上打 agent_stop_requested，两版都有）：剩下的不发。
        上弦时就已经是 /stop 过的不算（那是 AstrBot 停下来之前生成的那部分，它本来就要发）"""
        if not st.get("stop_ok", True):
            return False
        try:
            return bool(event.get_extra("agent_stop_requested")) and not st.get("stop0")
        except Exception:  # noqa: BLE001
            return False

    def _delay(self, st, i, comps, text):
        """这一段要「打」几秒：打字节奏开着 → typing_delay；自己分段、没开打字节奏 → 轻节奏；单独一条的图按「找图」算"""
        pic = not chars(text) and any(isinstance(c, Comp.Image) for c in comps)
        if st["typing"]:
            if pic and i > 0:
                return pic_delay(i)
            return typing_delay(i, text, st["lead"], st["last_in"], self.conf("typing_cps"), self.conf("typing_max_sec"))
        if st.get("split"):
            return pic_delay(i) if pic else light_delay(i, text, st["lead"])
        return 0.0

    async def _send(self, event, orig, st, message):
        """AstrBot 每发一段都先到这里"""
        try:
            comps = list(getattr(message, "chain", None) or [])
        except Exception:  # noqa: BLE001  这一层出错不能连累 AstrBot 发消息
            comps = []
        text = _plain(comps)
        if st["braked"] or st["halted"]:  # 刹过车 / 叫停了：后面的都不发
            st["dropped"].append(text)
            return None
        if not any(not isinstance(c, (Comp.Reply, Comp.At)) for c in comps):
            return await orig(message)
        if self._stop_new(event, st):  # （B10）他用了 /stop：这段和后面的都不发（第一段也看）
            self._halt(event, st, ("stop", "他用了 /stop"), text)
            return None
        # 叫停（v0.4.0）：每一段发之前都看（第一段也看）
        h = self.ears.halt_why(st["rnd"]) if st["halt"] else None
        if h:
            self._halt(event, st, h, text)
            return None
        i = st["i"]
        st["i"] += 1
        seg_i = i - int(st.get("i0") or 0)  # （B10）自己分段时这是第几段
        why = None
        try:
            if st.get("split") and seg_i > 0:
                self._strip_astr(event, st, message)  # （B10）AstrBot 加在最后一段上的引用 / 回复时 @ 去掉（引用只在第一段，@ 挪到第一段了）
            if not st["quote_done"]:
                self._fix_quote(event, st, message)
            d = self._delay(st, i, comps, text)
            # AstrBot 的分段间隔已经睡过的：算进打字时间，只补差的
            el0 = time.time() - st["t_last"]
            # 第一段一定发；之后每段开打之前（两段之间）、打的时候都看一眼
            if st["brake"] and i > 0:
                why = self.ears.why(st["rnd"], boundary=True)
                if why is None and d > el0:
                    tk = self._typing_during(event, d - el0)  # （B9 alive-C3）补等的时候私聊接着显示「正在输入」
                    try:
                        why = await self._typing_wait(st, d, el0, event)
                    finally:
                        self._end(tk)
            elif d > el0:
                tk = self._typing_during(event, d - el0)
                try:
                    await self._halt_wait(st, d - el0, event)
                finally:
                    self._end(tk)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001  这一层出错不能连累 AstrBot 发消息
            logger.debug(f"{TAG} 打字节奏 / 刹车出错（这段照常发）：{e!r}")
            why = None
        if self._stop_new(event, st):  # （B10）「打字」的时候他用了 /stop
            self._halt(event, st, ("stop", "他用了 /stop"), text)
            return None
        h = self.ears.halt_why(st["rnd"]) if st["halt"] else None
        if h:  # 「打字」的时候他叫停了（v0.4.0）：比打字刹车先算
            self._halt(event, st, h, text)
            return None
        if why:
            self._braked(event, st, why, text)
            return None
        r = await self._deliver(event, orig, st, self._outgoing(st, message))
        st["t_last"] = time.time()
        st["sent"].append(text)  # 记的是去句号之前的原文（刹车改对话记录时 kept_text 拿它对）
        if st.get("split"):
            st.setdefault("sent_idx", []).append(seg_i)
        try:
            event.set_extra("alive_sent_any", True)  # （B9）发出第一段了：群里贴着的表情撤掉
        except Exception:  # noqa: BLE001
            pass
        if st["group"]:
            self.timeline[event.unified_msg_origin].append((st["t_last"], "self", ""))
        return r

    def _outgoing(self, st, message):
        """（B10 alive-send-03 / guard-15）要发出去的这一条：第一个 Plain 去句首孤立的冒号、最后一个 Plain 去段尾的单个句号
        （core/send.trim_tail）→ 复制一份改（不改原来那条：AstrBot 不分段时发的就是 result.chain 本身；对话记录也不改）。没变 → 原样"""
        if not st.get("trim"):
            return message
        try:
            chain = list(getattr(message, "chain", None) or [])
            idx = [k for k, c in enumerate(chain) if isinstance(c, Comp.Plain) and (c.text or "").strip()]
            if not idx:
                return message
            new, changed = list(chain), False
            a, b = idx[0], idx[-1]
            if a != b:
                t = trim_head(new[a].text)
                if t != new[a].text and t.strip():
                    new[a], changed = Comp.Plain(text=t), True
            t, ch = trim_tail(new[b].text, head=(a == b))
            if ch:
                new[b], changed = Comp.Plain(text=t), True
            if not changed:
                return message
            self.daily.add("trimmed")
            return _with_chain(message, new)
        except Exception as e:  # noqa: BLE001  这一步出错：照原样发
            logger.debug(f"{TAG} 去段尾句号出错（这段照原样发）：{e!r}"[:200])
            return message

    async def _typing_wait(self, st, d, el0, event=None):
        """边「打」边看：打了不到 30% 有值得停的就停；30%~80% 只认强信号；80% 以后先打完。
        （v0.4.0）叫停了就马上不等了（叫停在外面算，不算成刹车）；（B10）/stop 也是"""
        t_s = time.time()
        while True:
            el = el0 + (time.time() - t_s)
            if el >= d:
                return None
            if st["halt"] and self.ears.halt_why(st["rnd"]):
                return None
            if event is not None and self._stop_new(event, st):
                return None
            why = progress_why(self.ears, st["rnd"], el / d if d > 0 else 1.0)
            if why:
                return why
            await asyncio.sleep(min(0.25, max(0.02, d - el)))

    async def _halt_wait(self, st, sec, event=None):
        """（v0.4.0）打字节奏要补等的时候（没开刹车）：等着，他叫停了就马上不等了；（B10）/stop 也是"""
        watch_stop = event is not None and st.get("stop_ok", True)
        if not st["halt"] and not watch_stop:
            await asyncio.sleep(sec)
            return
        end = time.time() + sec
        while True:
            left = end - time.time()
            if left <= 0 or (st["halt"] and self.ears.halt_why(st["rnd"])) or (watch_stop and self._stop_new(event, st)):
                return
            await asyncio.sleep(min(0.25, left))

    # ───────── （B10）合并转发：节点改名 / 发不出去时拆成普通消息 ─────────
    def _astr_node(self, event, message):
        """这一条是不是 AstrBot 自己把长回复包成的合并转发（只有一个节点、名字是「AstrBot」、uin 是自己）→ 那个节点 / None"""
        try:
            chain = list(getattr(message, "chain", None) or [])
            if len(chain) != 1 or not isinstance(chain[0], Comp.Node):
                return None
            node = chain[0]
            if str(getattr(node, "name", "") or "") != ASTR_NODE_NAME:
                return None
            if str(getattr(node, "uin", "") or "") != str(event.get_self_id() or ""):
                return None
            return node
        except Exception:  # noqa: BLE001
            return None

    async def _self_name(self, event):
        """她在这个群的群名片 / QQ 昵称：先用群聊节奏缓存的（没填「它的名字」时它会自己问），没有就 get_login_info 问一次（一个号只问一次）"""
        sid, gid = str(event.get_self_id() or ""), str(event.get_group_id() or "")
        rh = getattr(self.host, "rhythm", None)
        if rh is not None:
            if gid:
                n = str((getattr(rh, "cards", None) or {}).get((sid, gid)) or "").strip()
                if n:
                    return n
            n = str((getattr(rh, "bot_nick", None) or {}).get(sid) or "").strip()
            if n:
                return n
        if sid in self._nick:
            return self._nick[sid]
        self._nick[sid] = ""  # 先占上：问不到也不再问
        bot = fk.bot_of(self.host.context, event=event)
        if bot is None or not callable(getattr(bot, "call_action", None)):
            return ""
        try:
            info = await fk.call_onebot(bot, "get_login_info", self_id=event.get_self_id(), timeout=NICK_TIMEOUT)
            self._nick[sid] = str((info or {}).get("nickname") or "").strip()[:30]
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001  问不到：节点名照旧
            logger.debug(f"{TAG} 问自己的 QQ 昵称没问到（合并转发的名字照旧）：{type(e).__name__}")
        return self._nick[sid]

    async def _deliver(self, event, orig, st, message):
        """真发这一条。AstrBot 自己包的合并转发：先把节点名「AstrBot」换成她的名字；发的时候 QQ 明确回了失败（core/send.forward_failed）
        → 拆成最多 5 条普通消息发（这一轮只降一次）。超时这种可能已经发出去了的、不是合并转发的：照旧抛给 AstrBot（跟以前一样只打日志）"""
        node = self._astr_node(event, message)
        if node is not None:
            try:
                name = await self._self_name(event)
                if name and name != node.name:
                    node.name = name
                    self.daily.add("renamed")
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                logger.debug(f"{TAG} 合并转发改名出错（照原样发）：{e!r}"[:200])
        try:
            return await orig(message)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            if node is None or st.get("fwd_done") or not forward_failed(e):
                raise
            st["fwd_done"] = True
            return await self._fwd_fallback(event, orig, st, message, node, e)

    async def _fwd_fallback(self, event, orig, st, message, node, exc):
        """合并转发发不出去：节点里的字按自己分段的规则切成最多 5 条普通消息，按轻节奏（开了打字节奏按打字节奏）一条条发；
        中途叫停 / 刹车 / /stop 了就不往下发。每条发不出去只记日志、接着发下一条（不再重试）"""
        rc = retcode_of(exc)
        segs = split_reply(_parts_of(list(getattr(node, "content", None) or [])), FWD_FALLBACK_MAX, min_chars=0)
        n = 0
        for k, seg in enumerate(segs):
            comps = _comps_of(seg)
            if not comps:
                continue
            if k > 0:
                if st["braked"] or st["halted"] or self._stop_new(event, st):
                    break
                txt = _plain(comps)
                d = (typing_delay(1, txt, cps=self.conf("typing_cps"), max_sec=self.conf("typing_max_sec"))
                     if st["typing"] else light_delay(1, txt))
                if d > 0:
                    await self._halt_wait(st, d, event)
            try:
                await orig(_with_chain(message, comps))
                n += 1
            except asyncio.CancelledError:
                raise
            except Exception as e2:  # noqa: BLE001
                logger.warning(f"{TAG} 合并转发拆开发：第 {k + 1} 条也没发出去（跳过）：{type(e2).__name__}")
        self.daily.add("fwd_fallback")
        self.host.save()
        logger.warning(
            f"{TAG} {self.host.mask.log.umo(event.unified_msg_origin)} 长回复的合并转发发不出去（QQ 回了失败"
            + (f"：retcode {rc}" if rc is not None else "")
            + f"）→ 拆成 {len(segs)} 条普通消息，发出去 {n} 条"
        )
        return None

    def _names(self, event, *extra):
        """这个群最近说过话的人的名字（原话预览、理由里出现的要只留第一个字）"""
        try:
            gid = event.get_group_id()
            gk = f"{event.get_platform_id()}:{gid}" if gid else None
        except Exception:  # noqa: BLE001
            gk = None
        return member_names(self.host.shared.recent, gk, extra) if gk else {x for x in extra if x}

    def _mwhy(self, st, why, event=None):
        """刹车 / 叫停的理由（「老王又说「…」」）：认得出的名字只留第一个字、长数字换成 #"""
        names = self._names(event, st["rnd"].get("name")) if event is not None else [st["rnd"].get("name")]
        return self.host.mask.reasons(self.host.mask.clean(why, names, 0))

    def _stamp(self, event, st):
        """面板「最近几次刹车」里的人：只存显示编号 + key（只用来显示，不存 QQ 号）"""
        pm = self.host.mask
        return pm.stamp(st["rnd"].get("uid"), pm.ptype_of(event))

    def _braked(self, event, st, why, text):
        why = self._mwhy(st, why, event)
        st["braked"] = why
        st["dropped"].append(text)
        sent = " ".join(x for x in st["sent"] if x).strip()
        event.set_extra("alive_sent_text", sent)
        ok = self._trim(event, st["sent"])
        self.daily.add("braked")
        self.recent.append(
            {
                "t": int(time.time()),
                "kind": "brake",
                "where": f"群 {event.get_group_id()}" if st["group"] else "私聊",
                "who": st["rnd"]["name"],
                **self._stamp(event, st),
                "why": why[:60],
                "sent": len(st["sent"]),
                "left": text[:40],
            }
        )
        self.host.save()
        logger.info(
            f"{TAG_B} {self.host.mask.log.umo(event.unified_msg_origin)} 打到第 {st['i']} 段停了：{why}；没发的从「{self.host.mask.clean(text, self._names(event), 30)}」起"
            + ("" if ok else "（对话记录没改成：记下的还是整段）")
        )

    def _halt(self, event, st, h, text):
        """叫停（v0.4.0）：这段和后面的都不发；记数、面板、日志"""
        kind, why = h
        why = self._mwhy(st, why, event)
        st["halted"] = why
        st["dropped"].append(text)
        sent = " ".join(x for x in st["sent"] if x).strip()
        event.set_extra("alive_sent_text", sent)
        ok = self._trim(event, st["sent"])
        self.daily.add("halted")
        self.daily.add("halt_" + kind)
        rec = {
            "t": int(time.time()),
            "kind": "halt",
            "where": f"群 {event.get_group_id()}" if st["group"] else "私聊",
            "who": st["rnd"]["name"],
            **self._stamp(event, st),
            "why": why[:60],
            "sent": len(st["sent"]),
            "left": text[:40],
            "n": 1,
        }
        st["halt_rec"] = rec
        self.recent.append(rec)
        self.host.save()
        n = len(st["sent"])
        try:  # （B13 alive-ux-02）记进「最近没回的 @ / 私聊」（只在内存里；main.note_miss 判是不是有人找它、打码）
            fn = getattr(self.host, "note_miss", None)
            if callable(fn):
                fn(event, "send_halt", why=f"{why[:30]}：剩下的不发（" + (f"已经发了 {n} 段）" if n else "一段都还没发）"))
        except Exception:  # noqa: BLE001
            pass
        logger.info(
            f"{TAG_H} {self.host.mask.log.umo(event.unified_msg_origin)} {why} → 剩下的不发了（"
            + (f"已经发了 {n} 段" if n else "一段都还没发")
            + f"；没发的从「{self.host.mask.clean(text, self._names(event), 30)}」起）"
            + ("" if ok else "（对话记录没改成：记下的还是整段）")
        )

    def _trim(self, event, sent):
        """改对话记录；改不成 → 记一笔 hist_fix_fail（B4：4.30 上那个内部对象没了，改不了；只计数，不整段写回）"""
        ok = self._trim_history(event, sent)
        if not ok:
            try:
                self.host.bump("hist_fix_fail")
            except Exception:  # noqa: BLE001  计数出错不能连累 AstrBot 发消息
                pass
        return ok

    def _trim_history(self, event, sent):
        """AstrBot 马上要把这一轮存进对话记录（存的是模型回的整段）：改成只到发出去的那段为止。
        用的是 AstrBot 内部正在跑的那一轮（pipeline/process_stage/follow_up 里登记的）；对不上就不改。
        （v0.4.0）一段都没发（叫停在第一段之前）：这一轮他那句和她的回话都标成不存（AstrBot 遇到空回也是两句都不存）；
        中间调过工具的（中间还有别的消息）不动，免得记录里剩下没头的工具结果"""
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
                return False
            if not any(x and x.strip() for x in sent):
                prev = msgs[-2] if len(msgs) >= 2 else None
                if getattr(prev, "role", "") != "user":
                    return False
                last._no_save = True
                prev._no_save = True
                return True
            first = next((x.strip() for x in sent if x and x.strip()), "")
            if isinstance(last.content, str):
                if first and first in last.content:
                    last.content = kept_text(last.content, sent)
                    return True
                return False
            for p in last.content or []:
                t = getattr(p, "text", None)
                if getattr(p, "type", "") == "text" and t and first and first in t:
                    p.text = kept_text(t, sent)
                    return True
        except Exception as e:  # noqa: BLE001  这一层出错不能连累 AstrBot 发消息
            logger.debug(f"{TAG_B} 改对话记录出错：{e!r}")
        return False

    def _fix_quote(self, event, st, message):
        """第一段发出去之前：引用换成「找她的那一条」（或者去掉）"""
        st["quote_done"] = True
        chain = getattr(message, "chain", None)
        if not isinstance(chain, list):
            return
        mine = str(getattr(event.message_obj, "message_id", "") or "")
        astr = [c for c in chain if isinstance(c, Comp.Reply) and str(c.id) == mine]
        key = event.unified_msg_origin
        try:
            # smart：AstrBot 开了「引用回复」才管。（B10）自己分段时第一段上还没有 AstrBot 的 Reply（它加在最后一段上）→ 看它的配置
            if st["quote"] == "smart" and not astr and not (st.get("split") and st.get("astr_quote")):
                return  # AstrBot 没开「引用回复」：smart 不管
            head = event.get_extra("alive_ask") or self._ask_of(event) or {}
            head = dict(head, uid=st["rnd"]["uid"], name=st["rnd"]["name"])
            waiting = self.asks.others(key, id(event), st["rnd"]["uid"])
            mid = pick_quote(
                st["group"], head, waiting, st["full"], list(self.timeline[key])
            )
            if mid and mid in {str(x) for x in self.ears.recalled.get(key, ())}:
                mid = None  # （B10 alive-send-04）要引用的那条已经撤回了：不挂（QQ 上会是一个空引用）
            if (
                mid
                and not astr
                and not all(
                    isinstance(c, (Comp.Plain, Comp.Image, Comp.At, Comp.Face)) for c in chain
                )
            ):
                mid = None  # 语音 / 文件这些不挂引用（AstrBot 自己也不挂）
            if astr and mid == mine:
                self.daily.add("quote_kept")
                return
            new = [c for c in chain if not any(c is a for a in astr)]
            if mid:
                new.insert(0, Comp.Reply(id=mid))
            chain[:] = new
            if astr:
                self.daily.add("quote_moved" if mid else "quote_dropped")
            elif mid:
                self.daily.add("quote_added")
            logger.info(
                f"{TAG} {self.host.mask.log.umo(key)} 引用："
                + (
                    "换成找她的那一条"
                    if mid
                    else "这一句不挂引用（私聊 / 一来一回 / 她自己插话）"
                )
            )
        finally:
            self.asks.done(key, id(event))

    # ───────── （B10）自己分段：发送前最后一步 ─────────
    def _astr_cfg(self, event):
        """这个会话生效的 AstrBot 配置（两版 context.get_config(umo)）；拿不到 → {}"""
        ctx = self.host.context
        for args in ({"umo": event.unified_msg_origin}, {}):
            try:
                c = ctx.get_config(**args)
                if c is not None and hasattr(c, "get"):
                    return c
            except Exception:  # noqa: BLE001
                continue
        return {}

    async def _tts_on(self, event, cfg):
        """AstrBot 的语音回复（TTS）会不会对这一轮生效（照它发送前那一步的判断：开着、概率 > 0、这个会话有 TTS 模型；
        4.29 还看会话管理里关没关）。拿不准 → 当会生效（不接管，最安全）"""
        tts = cfg.get("provider_tts_settings") or {}
        if not _on(tts.get("enable")):
            return False
        try:
            if float(tts.get("trigger_probability", 1.0)) <= 0:
                return False
        except (TypeError, ValueError):
            pass
        ctx = self.host.context
        fn = getattr(ctx, "get_using_tts_provider_async", None) or getattr(ctx, "get_using_tts_provider", None)
        if not callable(fn):
            return True
        try:
            prov = fn(event.unified_msg_origin)
            if asyncio.iscoroutine(prov):
                prov = await prov
        except Exception:  # noqa: BLE001
            return True
        if not prov:
            return False
        try:  # 4.29：会话管理里按会话关了 TTS（4.30 删了这个类，读不到就不管）
            from astrbot.core.star.session_llm_manager import SessionServiceManager

            ok = SessionServiceManager.should_process_tts_request(event)
            if asyncio.iscoroutine(ok):
                ok = await ok
            if not ok:
                return False
        except Exception:  # noqa: BLE001, S110
            pass
        return True

    @staticmethod
    def _t2i_on(res, chain, cfg):
        """文转图会不会把这一轮变成一张图（照 AstrBot：结果自己的 use_t2i_ / 配置 t2i，开头连着的字超过 t2i_word_threshold，最少 50）"""
        use = getattr(res, "use_t2i_", None)
        if not ((use is None and _on(cfg.get("t2i"))) or use is True):
            return False
        th = max(50, _int(cfg.get("t2i_word_threshold"), 150))
        n = 0
        for c in chain:
            if not isinstance(c, Comp.Plain):
                break
            n += 2 + len(c.text or "")
        return n > th

    @staticmethod
    def _reasoning_on(event, cfg):
        """开着「显示思考内容」、这一轮又有思考：AstrBot 会把思考插到（最后一段）最前面"""
        try:
            if not event.get_extra("_llm_reasoning_content"):
                return False
            show = (cfg.get("provider_settings") or {}).get("display_reasoning_text", False)
            ov = event.get_extra("enable_reasoning")
            return bool(ov) if ov is not None else _on(show)
        except Exception:  # noqa: BLE001
            return False

    async def _split_skip(self, event, res, chain, cfg):
        """这一轮不自己分段的原因（照旧交给 AstrBot）→ SKIP_WHY 的键 / ""（接管）"""
        if tool_same(event, res):
            return "tool_same"
        ps = cfg.get("platform_settings") or {}
        seg = ps.get("segmented_reply") or {}
        if _on(seg.get("enable")) and (not _on(seg.get("only_llm_result"), True) or _model(res)):
            return "astr_seg"
        if str(ps.get("reply_prefix") or ""):
            return "prefix"
        if await self._tts_on(event, cfg):
            return "tts"
        if self._t2i_on(res, chain, cfg):
            return "t2i"
        if self._reasoning_on(event, cfg):
            return "reasoning"
        return ""

    def _skip_note(self, why):
        """不接管：记一笔（面板 split_skip）；日志一天每种原因说一次"""
        self.daily.add("split_skip")
        day = time.strftime("%Y-%m-%d")
        if self._skip_said.get(why) != day:
            self._skip_said[why] = day
            logger.info(f"{TAG} 这一轮不自己分段：{SKIP_WHY.get(why, why)}（一天说一次）")

    def _with_mention(self, event, comps):
        """AstrBot 的「回复时 @」本来加在整条前面（自己分段以后会落在最后一段）→ 第一段前面加上；跟 AstrBot 一样后面的字换一行"""
        at = Comp.At(qq=event.get_sender_id(), name=event.get_sender_name() or "")
        out = [at] + list(comps)
        if len(out) > 1 and isinstance(out[1], Comp.Plain):
            out[1] = Comp.Plain(text="\n" + (out[1].text or ""))
        return out

    def _strip_astr(self, event, st, message):
        """（B10）自己分段时最后一段交给 AstrBot 发，它在这一段上加的：「引用回复」的 Reply（引用只挂第一段，已经在第一段管过了）、
        「回复时 @」的 At（挪到第一段了；整条本来不该 @ 的 —— 带小黄脸这种 AstrBot 不加 —— 也不该落在最后一段上）连带它补的那个换行 —— 去掉"""
        chain = getattr(message, "chain", None)
        if not isinstance(chain, list):
            return
        mine = str(getattr(event.message_obj, "message_id", "") or "")
        sid = str(event.get_sender_id() or "")
        new, at_gone, nl = [], not (st.get("mention_moved") or st.get("astr_mention")), False
        for c in chain:
            if isinstance(c, Comp.Reply) and str(getattr(c, "id", "")) == mine:
                continue
            if not at_gone and isinstance(c, Comp.At) and str(getattr(c, "qq", "")) == sid and not any(
                not isinstance(x, (Comp.Reply, Comp.At)) for x in new
            ):
                at_gone = nl = True
                continue
            if nl and isinstance(c, Comp.Plain):
                nl = False
                if (c.text or "").startswith("\n"):
                    c = Comp.Plain(text=c.text[1:])
            new.append(c)
        if len(new) != len(chain) or any(a is not b for a, b in zip(new, chain)):
            chain[:] = new

    async def split_send(self, event):
        """（B10 alive-send-01）发送前最后一个钩子（main.on_decorate_last，-sys.maxsize+200：别的插件都改完了）：自己分段。
        前几段自己 event.send（走这一轮的薄壳：打字节奏 / 刹车 / 叫停 / 引用照常），最后一段放回 result.chain 交给 AstrBot 发
        （它的 after_message_sent 照常来）。段与段之间看刹车 / 叫停 / /stop（停了剩下的都不发：最后那段 AstrBot 发的时候薄壳会扔掉）。
        出错：还没发出去一段 → 整条原样交回 AstrBot；发到一半某一段发不出去 → 跟 AstrBot 自己分段一样，记日志、接着发后面的。
        → 切成了几段（0 = 没接管）"""
        try:
            st = event.get_extra("alive_send")
            res = event.get_result()
            if not isinstance(st, dict) or res is None or st.get("res") is not res or st.get("dead"):
                return 0
            if not st.get("split_on") or st.get("split") or st["braked"] or st["halted"] or event.is_stopped():
                return 0
            if "send" not in event.__dict__:  # 薄壳被别的插件换掉了（不是包了一层）：不接管
                return 0
            chain = list(res.chain or [])
            if not chain:
                return 0
            cfg = self._astr_cfg(event)
            why = await self._split_skip(event, res, chain, cfg)
            if why:
                self._skip_note(why)
                return 0
            ps = cfg.get("platform_settings") or {}
            segs = split_reply(_parts_of(chain), self._split_max(), forward_at=_int(ps.get("forward_threshold"), 1500))
            if len(segs) < 2:
                return 0
            outs = [_comps_of(seg) for seg in segs]
            if any(not o for o in outs):
                return 0
            # AstrBot 在钩子之后给整条加的「回复时 @」/「引用回复」（只对纯文字 / 图文）：切了以后会落在最后一段上 →
            # 照它自己分段的做法放到第一段（引用再由引用规则换 / 去；「不管」就原样留着），最后一段上的在薄壳里去掉
            decor = all(isinstance(c, (Comp.Plain, Comp.Image)) for c in chain)
            mention = _on(ps.get("reply_with_mention")) and not self._private(event) and decor
            quote = _on(ps.get("reply_with_quote")) and decor
            if mention:
                outs[0] = self._with_mention(event, outs[0])
            if quote:
                outs[0] = [Comp.Reply(id=str(getattr(event.message_obj, "message_id", "") or ""))] + outs[0]
            st.update(split=True, mention_moved=mention, astr_quote=quote, astr_mention=_on(ps.get("reply_with_mention")),
                      segs=[list(s) for s in segs], i0=st["i"])
        except Exception as e:  # noqa: BLE001  切的这一步出错：整条照 AstrBot 原来的样子发
            logger.warning(f"{TAG} 自己分段出错（这一轮照 AstrBot 原来的样子发）：{e!r}"[:200])
            return 0
        self.daily.add("split")
        self.daily.add("split_segs", len(outs))
        i0, quote0 = st["i"], st["quote_done"]  # （复查 N8）第一段就发不出去、整条交回时恢复成发之前的样子
        for k, out in enumerate(outs[:-1]):
            if st["braked"] or st["halted"] or event.is_stopped():
                break
            try:
                await event.send(_msg_of(res, out))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                if k == 0 and not st["sent"]:  # 第一段就发不出去：别切了，整条原样交回 AstrBot
                    # （复查 N8）薄壳在这一段上已经数过一段（st["i"] +1）、引用可能也算管过了：恢复，不然交回的那条
                    # 被当成第 2 段（打字节奏 / 刹车按第 2 段算），AstrBot 加的引用也没人管
                    st["split"] = False
                    st["i"], st["quote_done"] = i0, quote0
                    try:
                        res.chain = chain
                    except Exception:  # noqa: BLE001, S110
                        pass
                    logger.warning(f"{TAG} 自己分段：第一段就发不出去（整条交回 AstrBot 发）：{e!r}"[:200])
                    return 0
                logger.warning(f"{TAG} 自己分段：第 {k + 1} 段发不出去（跳过，接着发后面的）：{e!r}"[:200])
        try:
            res.chain = outs[-1]
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 自己分段：最后一段放不回结果里（{e!r}）"[:200])
        return len(outs)

    def _restore_chain(self, event, st):
        """（B10 alive-send-01 复核 ②）自己分段发完了：result.chain 换回整段真发出去的（叫停 / 刹车停了的只到发出去的那段）——
        别的插件在 after_message_sent 里读 event.get_result() 照样看得到整段，不用改代码（AstrBot 随后会 clear_result）"""
        try:
            res = event.get_result()
            if res is None or res is not st.get("res"):
                return False
            segs = st.get("segs") or []
            parts = [p for j in sorted(set(st.get("sent_idx") or ())) if 0 <= j < len(segs) for p in segs[j] if p[0] != "reply"]
            merged = []  # 相邻的字拼回去（切的时候是原文的连续片段，拼起来就是原文）
            for k, v in parts:
                if k == "text" and merged and merged[-1][0] == "text":
                    merged[-1] = ("text", merged[-1][1] + str(v))
                else:
                    merged.append((k, v))
            res.chain = _comps_of(merged)
            return True
        except Exception as e:  # noqa: BLE001
            logger.debug(f"{TAG} 自己分段：把整段放回结果出错：{e!r}"[:200])
            return False

    # ───────── 发完：换回去 ─────────
    def after_sent(self, event):
        try:  # （B9 alive-C3）这一轮发完了：「正在输入」停掉、贴着的表情撤掉（没上弦的轮次也一样）
            event.set_extra("alive_sent_any", True)
        except Exception:  # noqa: BLE001
            pass
        self.typing_stop(event)
        st = event.get_extra("alive_send")
        if not st:
            if (
                event.get_group_id() and self._on()
            ):  # 别的插件 / 没上弦的回话：也记一笔「她说了话」（引用看有没有人插话）
                self.timeline[event.unified_msg_origin].append(
                    (time.time(), "self", "")
                )
            return
        if isinstance(st, dict) and st.get("split"):
            self._restore_chain(event, st)
        self._disarm(event, st)  # （B10）先确认还是我们这层才换回去；外面又被包了一层 → 我们这层改成透传
        self.asks.done(event.unified_msg_origin, id(event))
        if st.get("halted"):  # （v0.4.0）叫停了：一共没发几段
            n = len(st["dropped"])
            self.daily.add("halt_segs", n)
            if st.get("halt_rec") is not None:
                st["halt_rec"]["n"] = n
            self.host.save()
            logger.info(
                f"{TAG_H} {self.host.mask.log.umo(event.unified_msg_origin)} 因为{st['halted']}，一共没发 {n} 段："
                + self.host.mask.clean(" / ".join(x for x in st["dropped"] if x), self._names(event), 80)
            )
            return
        if st["braked"] and len(st["dropped"]) > 1:
            logger.info(
                f"{TAG_B} {self.host.mask.log.umo(event.unified_msg_origin)} 一共没发 {len(st['dropped'])} 段："
                + self.host.mask.clean(" / ".join(x for x in st["dropped"] if x), self._names(event), 80)
            )

    def note_self(self, key):
        """她在群里主动说了一句（冷场试探 / 收尾）：引用看「中间有没有人说话」时算上"""
        self.timeline[str(key)].append((time.time(), "self", ""))

    # ───────── 面板 / 指令 ─────────
    def today(self):
        return self.daily.today()

    def _recent_out(self, x, full=False, names=None):
        """面板里的一次刹车 / 叫停：在哪（群#… / 私聊）、谁（名字首字 + 人#…）；理由和没发的那段先打掉长数字。
        names：最近说过话的群友的名字（一次 snapshot 算一次）"""
        pm = self.host.mask
        out = {k: v for k, v in x.items() if k not in ("u", "uk")}
        out.update(pm.per_stored(x, full))
        out["where"] = pm.where(x.get("where"))
        if full and pm.raw_gid_of(x.get("where")):
            out["raw_gid"] = pm.raw_gid_of(x.get("where"))
        names = (member_names(self.host.shared.recent) if names is None else names) | {x.get("who") or ""}
        out["why"] = pm.reasons(pm.clean(x.get("why"), names, 60, ""))
        out["left"] = pm.clean(x.get("left"), names, 40, "")
        return out

    def snapshot(self, full=False):
        """面板：默认只给编号和名字首字；full=True 时同一条里加 raw_id / raw_name（群的原号在 raw_gid）"""
        return {
            "today": dict(self.daily.today()),
            "recent": [
                self._recent_out(x, full, names)
                for names in [member_names(self.host.shared.recent)]
                for x in list(self.recent)[-10:][::-1]
            ],
            "config": {
                k: self.conf(k)
                for k in (
                    "enable",
                    "typing_human",
                    "typing_cps",
                    "typing_max_sec",
                    "typing_brake",
                    "brake_flood",
                    "quote_mode",
                    "halt",
                    "typing_status",  # （B9 alive-C3）
                    "ack_emoji",
                    "self_split",  # （B10）
                    "split_max",
                    "trim_period",
                )
            },
            "typing_off": sorted(  # （B9）调不通、这一小时不再调的（平台实例 id；里面的长数字换成 #）
                fk.scrub_digits(f"{pid}:{kind}", "#") for (pid, kind), until in self._off.items() if until > time.time()
            ),
            # （B10）升级上来、自己分段还关着：面板提示一句（打开以后就不提示了）
            "split_note": self.split_note if self.split_note and not self.conf("self_split") else "",
            # （B10 alive-send-04）「跟着 AstrBot 的引用回复」而 AstrBot 默认那份配置的「引用回复」关着：活人感的引用现在不起作用
            "quote_noop": self._quote_noop(),
            # （B12 alive-send-09）每样「开着 · 在管 / 没在管：原因」（面板 B13 画；体检「发消息」那一项是同一份）
            "effective": self._effective_safe(),
        }

    def _effective_safe(self):
        try:
            return self.effective(self.host.context.get_config())
        except Exception:  # noqa: BLE001  读不到 AstrBot 的配置：按它的默认值算
            try:
                return self.effective({})
            except Exception:  # noqa: BLE001
                return []

    def effective(self, cfg=None):
        """（B12 alive-send-09）发消息每样：开着没（on）、在不在管（live）、没在管的原因和怎么办（体检「发消息」那一项、面板用；只读）。
        cfg：AstrBot 默认那份配置（拿不到 → {}，按 AstrBot 的默认值算）。原因按先后只写一个：整块不工作 → 流式管不到 → 让路 → AstrBot 的设置"""
        cfg = cfg if hasattr(cfg, "get") else {}
        ps = cfg.get("platform_settings") or {}
        prov = cfg.get("provider_settings") or {}
        seg_on = _on((ps.get("segmented_reply") or {}).get("enable"))
        h = self.host
        # （v0.7.0 统一做法十一.1）每个原因带上 ref：体检那一条的「去改」指着真要改的那一项（总开关 / 这一块的开关 / 强制开 / 不走流式），
        # 不再一律指「分段和引用」自己
        FORCE = "要用活人感的：打开「强制开：分段和引用（打字节奏 / 刹车 / 分段）不停用」"
        block, block_fix, block_ref = "", "", ""
        if not h.alive_on():
            block, block_fix, block_ref = "总开关关着", "打开「开启 鱼力max · 活人感」", "plugin:alive.enabled"
        elif not self.conf("enable"):
            block, block_fix, block_ref = "「开启发消息这一块」关着", "打开「开启发消息这一块」", "plugin:send.enable"
        elif h.yield_reason("send"):
            block, block_fix, block_ref = f"装了 {h.yield_reason('send')}，整块交给它", FORCE, "plugin:compat.force_send"
        if not block:
            try:
                streams = fk.streaming_on(prov) and not (h.no_stream_on() and not getattr(h, "_ns_broken", False))
            except Exception:  # noqa: BLE001
                streams = False
            if streams:
                block = "流式输出开着：边生成边发，发消息管不到"
                block_fix = "打开「活人感管的几轮不走流式」（或者关掉 AstrBot 的「流式输出」）"
                block_ref = "plugin:guard.no_stream"
        rows = []

        def add(key, name, on, why="", fix="", yielded=False, ref=""):
            # yielded（v0.7.0 十.1）：没在管只因为自动交给了 AstrBot / 同类插件（体检按提示算）
            yielded = bool(on) and not block and bool(why) and bool(yielded)
            why = (block or why) if on else ""
            rows.append({"key": key, "name": name, "on": bool(on), "live": bool(on) and not why, "why": why,
                         "fix": (block_fix if block else fix) if why else "",
                         "ref": (block_ref if block else (ref or f"plugin:send.{key}")) if why else f"plugin:send.{key}",
                         "yielded": yielded})

        y_split, y_pace, y_stop = h.yield_reason("send_split"), h.yield_reason("send_pace"), h.yield_reason("send_stop")
        split_on = bool(self.conf("self_split"))
        split_why = (f"装了 {y_split}，交给它分" if y_split
                     else "AstrBot 的「分段回复」开着（两个二选一，活人感自动停用自己的）" if seg_on else "")
        add("self_split", "自己分段", split_on, split_why,
            "想用活人感的：关掉 AstrBot 的「分段回复」；用 AstrBot 的就不用管" if seg_on and not y_split else FORCE, yielded=True,
            ref="astrbot:platform_settings.segmented_reply.enable" if seg_on and not y_split else "plugin:compat.force_send")
        split_live = split_on and not split_why and not block
        add("typing_human", "打字节奏", self.conf("typing_human"), f"装了 {y_pace}，交给它管" if y_pace else "",
            FORCE, yielded=True, ref="plugin:compat.force_send")
        brake_why = (f"装了 {y_stop}，交给它管" if y_stop
                     else "" if (split_live or seg_on) else "整段就是一条：自己分段、AstrBot 的分段回复都没开，没段可刹")
        add("typing_brake", "打字刹车", self.conf("typing_brake"), brake_why,
            "打开「自己分段」" if not y_stop else FORCE, yielded=bool(y_stop),
            ref="plugin:send.self_split" if not y_stop else "plugin:compat.force_send")
        add("halt", "撤回 / 算了叫停", self.conf("halt"), f"装了 {y_stop}，交给它管" if y_stop else "",
            FORCE, yielded=True, ref="plugin:compat.force_send")
        qm = self.conf("quote_mode")
        add("quote_mode", "群里引用", qm != "off",
            "AstrBot 的「回复时引用发送人消息」关着：「跟着 AstrBot 的引用回复」等于一条都不挂" if qm == "smart" and not _on(ps.get("reply_with_quote")) else "",
            "「群里引用哪条」改成「需要时才引用」")
        return rows

    def _quote_noop(self):
        if self.conf("quote_mode") != "smart":
            return False
        try:
            ps = (self.host.context.get_config() or {}).get("platform_settings") or {}
            return not _on(ps.get("reply_with_quote"))
        except Exception:  # noqa: BLE001  读不到 AstrBot 的配置：不提示
            return False
