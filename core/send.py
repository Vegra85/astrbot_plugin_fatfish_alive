"""
鱼力max · 活人感 · 发消息（v0.2.0 新增）—— 判断逻辑（不依赖 AstrBot，单测能直接用）

三件事，都是「她把话发出去」那一步的：
  打字节奏（默认关）：真人打字有快有慢。每条按「字数 / 每秒几个字」等一会儿再发（每秒 2.5 个字，±20%）；
                    第一条先「读」完对方的话（每秒 15 个字，0.6~2 秒），已经想过的时间扣掉；每条 0.6~7 秒。
  打字刹车（默认关）：她分段发、还没发完，对方又说话了 → 后面没发的段落不发了，等下一轮一起回：
                    · 他把她正在回的那句撤回了 → 停
                    · 他又说了「算了 / 不用了 / 不是问这个…」→ 打到这条的 80% 以前都停
                    · 他又说了一句正经的（会再回他的、不是「嗯 / 哈哈 / 好的」这种）→ 只在这条刚开打（不到 30%）或者两条之间停
                    · 群里她打字的时候又来了好几句（默认 5 句）→ 两条之间停（话题可能已经过去了）
                    · 这条打到 80% 以后，先打完
  叫停（v0.4.0，默认开）：她分段发的时候，他把她在回的那句撤回了，或者明确说了「算了 / 不用了 / 别说了」这类
                    → 这段和后面没发的都不发了（不看打到哪了；第一段已经发出去了也一样）。
                    只是又补了一句（不是叫停）不算，那个归打字刹车（默认关）。
  群里引用：只引用「找她的那一条」（@ 她 / 叫她名字 / 回复她 / 接着跟她聊）——不是那个人后来随手补的一句；
                    好几个人在等她回 → 她这句里提到了谁就引用谁的（没提就引用这一轮在回的那个人），一定引用（分得清回谁）；
                    她自己插话（没人找她）→ 不引用；只有一个人、找她那条之后群里没别人说话（一来一回）→ 不引用；私聊不引用。

B10（发消息：自己分段 + 发送细节）：
  自己分段（alive-send-01 / -02，新装默认开、升级的人保持关）：不靠 AstrBot 的「分段回复」，把一段回话切成两三条（split_reply）——
                    颜文字、括号 / 引号里的、代码块、网址、表格、清单不拆；图单独一条；小黄脸跟着所在那句；@ 跟着它后面那段；
                    引用只在第一段；少于 25 字 / 只有一句 / 超过合并转发阈值的不切。
  段尾句号（alive-send-03 / guard-15，trim_period 默认开）：每条发出去之前去掉段尾的单个「。」和句首孤立的冒号（trim_tail）；
                    「。。。」、1～2 个字的「嗯。」、前面是数字 / 英文 / 网址 / 代码的不动。只改发出去的字，对话记录不改。
  轻节奏（light_delay）：自己分段、又没开打字节奏时，段与段之间按字数等一小会儿（第一段一般不多等）。
  合并转发发不出去（alive-send-06，forward_failed）：只认 QQ 明确回了失败的；超时 / 网络错（可能其实发出去了）不算。

这里只放规则；外壳（modules/send_mod.py）负责在 AstrBot 真发每一段之前调用它们。
"""

import random
import re
import time
import unicodedata
from collections import defaultdict, deque

DEFAULTS = {
    "enable": True,
    "typing_human": False,  # 打字节奏：每条按字数等一会儿再发（默认关：关着跟以前一样）
    "typing_cps": 2.5,  # 每秒打几个字（每条再随机 ±20%）
    "typing_max_sec": 7.0,  # 一条最多「打」几秒
    "typing_brake": False,  # 打字刹车：分段发的时候对方又说话了 → 后面没发的不发了（默认关）
    "brake_flood": 5,  # 群里她打字的时候又来了几句 就不往下发了
    # 群里引用哪条：always = 需要时才引用（活人感自己判断；B10 起新装的默认）；smart = AstrBot 开了「引用回复」才管（老配置存的值不动）；off = 不管
    "quote_mode": "always",
    "halt": True,  # （v0.4.0）叫停：他撤回了她在回的那句 / 明确说「算了 / 不用了 / 别说了」→ 剩下没发的段不发了
    "typing_status": True,  # （B9 alive-C3）私聊等它回的时候显示「对方正在输入」（QQ 的 set_input_status；不花 token）
    "ack_emoji": False,  # （B9 alive-C3）群里 @ 它、等久了给那条贴个表情回应（群里人人看得到：默认关）
    "self_split": True,  # （B10 alive-send-01）自己分段：一段回话切成两三条发（新装开；升级的人第一次加载写成关，见 main._migrate_split）
    "split_max": 3,  # （B10）自己分段最多切成几条（不进档位；1 = 不切）
    "trim_period": True,  # （B10 alive-send-03 / guard-15）段尾的单个「。」、句首孤立的冒号去掉（只改发出去的字）
}

QUOTE_MODES = ("always", "smart", "off")
QUOTE_FALLBACK = "smart"  # 配置里填了认不出的值：退回 smart（跟以前一样只在 AstrBot 开了「引用回复」时管），不退回新装的默认

READ_CPS = 15.0  # 读对方的话：每秒几个字
READ_MIN, READ_MAX = 0.6, 2.0
SEG_MIN = 0.6  # 一条最少「打」几秒

# 对方说了这些 = 不用接着说了（打到这条的 80% 以前都停）
BRAKE_STRONG = re.compile(
    r"算了|不用了|不用回|别回了?|没事了|当我没说|不是问这个|不是这个意思|不是问你|说错了|发错了"
)
# 叫停（v0.4.0）：他明确不要她接着说了。只认开头就是这些的（前面可以有「那 / 哦 / 嗯」这种）：
# 「我算了一下」「不用了解」不算；「不是问这个 / 说错了」这种改口不算叫停（归打字刹车）
HALT = re.compile(
    r"^(?:(?:那|就|哦|噢|嗯|唉|哎|啊|呃|好吧|行吧|哎呀|你)[，,\s]*){0,3}"
    r"(?:算了(?![一下])|算啦|不用了(?!解)|不用回了?|不用说了|别回了?|别说了|别讲了|当我没说|没事了(?![吧吗？?])|不问了|发错了|打住|停停|闭嘴)"
)


def is_halt(text):
    """这句是不是明确叫停（「算了」「不用了」「别说了」…，开头就是）；[图片] 这种标记、开头的空白不算"""
    t = re.sub(r"\[[^\]]*\]", "", str(text or "")).strip()
    return bool(t) and bool(HALT.search(t))


# 这些只是应一声，不算「又说了一句」
BRAKE_ACK = re.compile(
    r"(嗯+|哦+|噢+|好+的?|好吧|行+|ok|收到|哈+|嘿+|嘻+|2333*|666*|6+|草|笑死|确实|是的|对+)[!！。.~～]*",
    re.IGNORECASE,
)


class Conf:
    """读配置：没填 / 填错了就用 DEFAULTS 里的（类型也照 DEFAULTS）"""

    def __init__(self, src=None):
        self.src = src if src is not None else {}

    def __call__(self, key):
        d = DEFAULTS[key]
        try:
            v = self.src.get(key, d)
        except (AttributeError, TypeError):
            v = d
        if v is None:
            return d
        if isinstance(d, bool):
            if isinstance(v, bool):
                return v
            return str(v).strip().lower() in ("1", "true", "yes", "on", "开")
        if isinstance(d, (int, float)):
            try:
                return type(d)(float(v))
            except (TypeError, ValueError):
                return d
        v = str(v).strip()
        if key == "quote_mode" and v not in QUOTE_MODES:
            return QUOTE_FALLBACK
        return v


def chars(text):
    """算字数：空白和 [图片] [[标记]] 这种不算"""
    return len(re.sub(r"\[\[[^\]]*\]\]|\[[^\]]*\]|\s", "", text or ""))


def typing_delay(
    i, seg, lead=0.0, last_in="", cps=2.5, max_sec=7.0, uniform=random.uniform
):
    """第 i 条（从 0 数）要「打」几秒。
    lead：她想这句话已经花了几秒（第一条扣掉，别想完了再干等）；last_in：对方说的话（第一条先读完它）"""
    speed = max(0.8, float(cps) * uniform(0.8, 1.2))
    d = chars(seg) / speed
    if i == 0:
        read = min(READ_MAX, max(READ_MIN, chars(last_in) / READ_CPS))
        d += read - float(lead or 0)
    return min(float(max_sec), max(SEG_MIN, d))


class Ears:
    """她打字的时候，会话里又来了什么（打字刹车看这个）。都只在内存里
    key：会话（AstrBot 的 unified_msg_origin）"""

    def __init__(self, keep=50):
        self.last = {}  # (会话, 人) -> (时间, 说的话, 会不会再回他)
        self.woke = {}  # (会话, 人) -> 他最近一条会再回他的消息的时间
        self.count = defaultdict(int)  # 会话 -> 一共来了几句（不算她自己）
        self.recalled = defaultdict(lambda: deque(maxlen=keep))  # 会话 -> 撤回的消息 id
        self.stops = {}  # （v0.4.0）(会话, 人) -> (时间, 说的话)：他最近一次明确叫停（不是在跟别人说的）

    def heard(self, key, uid, text, woke=False, t=None, to_other=False):
        """有人说了一句（woke = 这句之后会再叫模型回他：私聊、@ 她、接她的话…；to_other = @ 别人 / 引用别人，在跟别人说）"""
        t = float(t or time.time())
        k = (str(key), str(uid))
        self.last[k] = (t, str(text or ""), bool(woke))
        if woke:
            self.woke[k] = t
        if not to_other and is_halt(text):
            self.stops[k] = (t, str(text or ""))
        self.count[str(key)] += 1
        if len(self.last) > 4000:  # 只涨不跌的表：清掉最旧的一半
            for x in sorted(self.last, key=lambda x: self.last[x][0])[:2000]:
                self.last.pop(x, None)
                self.woke.pop(x, None)
                self.stops.pop(x, None)

    def wake(self, key, uid, t):
        """这一句后来决定要回他了（群聊节奏判断完才知道）"""
        k = (str(key), str(uid))
        self.woke[k] = max(self.woke.get(k, 0.0), float(t))
        if k in self.last and self.last[k][0] == float(t):
            self.last[k] = (self.last[k][0], self.last[k][1], True)

    def recall(self, key, mid):
        if mid not in (None, ""):
            self.recalled[str(key)].append(str(mid))

    def heard_n(self, key):
        return self.count.get(str(key), 0)

    def halt_why(self, rnd):
        """叫停了吗（v0.4.0）→ ("recall", 原因) / ("word", 原因) / None。
        他把她在回的那句撤回了；或者她开始想以后，他明确说了「算了 / 不用了 / 别说了」（不是在跟别人说）。
        不看打到哪了：第一段已经发出去了也一样，剩下的都不发。只是又补了一句不算（那个归打字刹车）"""
        key, uid = str(rnd.get("key") or ""), str(rnd.get("uid") or "")
        mids = {str(x) for x in rnd.get("mids") or () if x not in (None, "")}
        if mids and mids & set(self.recalled.get(key, ())):
            return "recall", "他把她在回的那句撤回了"
        st = self.stops.get((key, uid))
        if uid and st and st[0] > float(rnd.get("t0") or 0):
            who = str(rnd.get("name") or "他")[:8]
            return "word", f"{who}说「{st[1][:20]}」"
        return None

    def why(self, rnd, strong=False, boundary=False):
        """要不要刹车 → 原因 / None
        rnd：这一轮 {"key", "uid", "name", "t0"（开始想的时间）, "mids"（她在回的消息 id）, "heard0", "group", "flood"}
        strong=True：这条已经打了一半（30%~80%），只认「算了」这种强信号；boundary=True：两条之间"""
        key, uid = str(rnd.get("key") or ""), str(rnd.get("uid") or "")
        mids = {str(x) for x in rnd.get("mids") or () if x not in (None, "")}
        if mids and mids & set(self.recalled.get(key, ())):
            return "他把她在回的那句撤回了"
        lt = self.last.get((key, uid))
        t0 = float(rnd.get("t0") or 0)
        if uid and lt and lt[0] > t0:
            txt = lt[1]
            who = str(rnd.get("name") or "他")[:8]
            if BRAKE_STRONG.search(txt):
                return f"{who}又说「{txt[:20]}」"
            core = re.sub(r"\[[^\]]*\]|\s", "", txt)
            queued = self.woke.get((key, uid), 0) > t0
            if (
                not strong
                and queued
                and len(core) > 2
                and not BRAKE_ACK.fullmatch(core)
            ):
                return f"{who}又说「{txt[:20]}」（下一轮一起回）"
        if boundary and rnd.get("group"):
            n = self.heard_n(key) - int(rnd.get("heard0") or 0)
            if n >= int(rnd.get("flood") or 5):
                return f"她打字的时候群里又来了 {n} 句（话题可能过去了）"
        return None


def progress_why(ears, rnd, prog):
    """打到这条的 prog（0~1）时要不要停：不到 30% 有值得停的就停；30%~80% 只认强信号；80% 以后先打完"""
    if prog >= 0.8:
        return None
    return ears.why(rnd, strong=prog >= 0.3)


def kept_text(full, sent):
    """刹车停了一半：原来整段话（full）里真发出去的那部分（sent：发出去的几段，按顺序）。
    在原文里按顺序找每一段，截到最后一段的末尾（保留原来的标点和换行）；找不到就把发出去的几段用换行拼起来"""
    full = str(full or "")
    pos = 0
    for seg in sent:
        seg = str(seg or "").strip()
        if not seg:
            continue
        j = full.find(seg, pos)
        if j < 0:
            return "\n".join(str(x).strip() for x in sent if str(x or "").strip())
        pos = j + len(seg)
    return full[:pos].rstrip()


# ═════════════════════ 群里引用哪条 ═════════════════════
def short(name):
    """群名片后面的数字 / 下划线去掉（跟群聊节奏里的一样）"""
    n = re.sub(r"[\d_\-\s]+$", "", name or "").strip()
    return n if len(n) >= 2 else (name or "")


def named_in(name, said):
    name = str(name or "").strip()
    if not name or not said:
        return False
    return any(len(x) >= 2 and x in said for x in {name, short(name)})


def pick_quote(group, head, waiting, said="", timeline=()):
    """这一句引用哪条 → 消息 id / None
    group：是不是群聊；head：这一轮在回的那个人 {"uid", "name", "mid"}（mid = 找她的那一条；她自己插话 → 没有 mid）；
    waiting：同一个群里别的、也在等她回的人 [{"uid", "name", "mid"}]；said：她这一轮要说的话；
    timeline：这个群最近的消息 [(时间, 谁, 消息 id)]，按先后（她自己说的 谁 = "self"），用来看「找她那条之后有没有别人说话」"""
    if not group:
        return None
    who, seen = [], set()
    for p in [head] + list(waiting or []):
        if not p or not p.get("mid") or str(p.get("uid")) in seen:
            continue
        seen.add(str(p.get("uid")))
        who.append(p)
    if not who:
        return None
    pick = None
    if len(who) > 1:
        named = [p for p in who if named_in(p.get("name"), said)]
        if len(named) == 1:
            pick = named[0]
    if pick is None:
        pick = next(
            (p for p in who if head and str(p.get("uid")) == str(head.get("uid"))),
            None,
        )
    if pick is None:
        return None
    mid = str(pick["mid"])
    tl = list(timeline or ())
    idx = next((i for i in range(len(tl) - 1, -1, -1) if str(tl[i][2]) == mid), None)
    if idx is None:
        return mid  # 找不到那条了（太早了）：引用上，免得认错
    between = [x for x in tl[idx + 1 :] if str(x[1]) != str(pick.get("uid"))]
    return mid if (between or len(who) > 1) else None


class Asks:
    """每个群里正在等她回的人（叫模型之前登记、她开始回这个人了就划掉；太久没划掉的自己过期）"""

    def __init__(self, ttl=180.0):
        self.ttl = float(ttl)
        self.g = defaultdict(dict)  # 会话 -> {事件 id: {"uid", "name", "mid", "t"}}

    def add(self, key, ev_id, uid, name, mid, t=None):
        if not mid:
            return
        self.g[str(key)][ev_id] = {
            "uid": str(uid),
            "name": str(name or ""),
            "mid": str(mid),
            "t": float(t or time.time()),
        }

    def done(self, key, ev_id):
        d = self.g.get(str(key))
        if d is not None:
            d.pop(ev_id, None)
            if not d:
                self.g.pop(str(key), None)

    def others(self, key, ev_id, uid, now=None):
        """同一个群里别的人（不是这个事件、不是这个人）还在等的：每人一条（最近那条）"""
        now = float(now or time.time())
        d = self.g.get(str(key)) or {}
        for k in [k for k, v in d.items() if now - v["t"] > self.ttl]:
            d.pop(k, None)
        out = {}
        for k, v in sorted(d.items(), key=lambda kv: kv[1]["t"]):
            if k == ev_id or v["uid"] == str(uid):
                continue
            out[v["uid"]] = v
        return list(out.values())


class Daily:
    KEYS = (
        "typed",
        "braked",
        "quote_kept",
        "quote_moved",
        "quote_dropped",
        "quote_added",
        "halted",  # （v0.4.0）叫停了几轮
        "halt_recall",  # 其中因为他撤回了
        "halt_word",  # 其中因为他说了「算了 / 不用了」
        "halt_segs",  # 一共没发几段
        "typing_shown",  # （B9 alive-C3）私聊里显示过「对方正在输入」的轮数
        "acked",  # （B9）群里等久了贴过表情的轮数
        "halt_stop",  # （B10）叫停里因为他用了 /stop 的
        "split",  # （B10 alive-send-01）自己分段了几轮
        "split_segs",  # 这几轮一共切成了几条（面板算平均几段）
        "split_skip",  # 开着自己分段、这一轮没接管（AstrBot 的分段 / TTS / 文转图 / 回复前缀 / 显示思考）
        "trimmed",  # （B10 alive-send-03）去掉了段尾句号 / 句首冒号的条数
        "renamed",  # （B10 alive-send-06）合并转发的「AstrBot」换成了她自己的名字
        "fwd_fallback",  # 合并转发发不出去、拆成普通消息发的次数
    )

    def __init__(self, d=None):
        self.d = dict(d) if isinstance(d, dict) else {}

    def today(self, day=None):
        day = day or time.strftime("%Y-%m-%d")
        if self.d.get("day") != day:
            self.d = {"day": day}
        for k in self.KEYS:
            if not isinstance(self.d.get(k), int):
                self.d[k] = 0
        return self.d

    def add(self, key, n=1, day=None):
        t = self.today(day)
        t[key] = int(t.get(key, 0)) + n
        return t[key]


# ═════════════════════ 自己分段（B10 alive-send-01 / -02）═════════════════════
SPLIT_MIN_CHARS = 25  # 少于这么多字不切
SPLIT_PER = 40  # 目标段数 = min(最多几条, 有几句, max(2, 1 + 字数 // 40))：字多才多切几条
SPLIT_MAX_CAP = 8  # 「最多几条」最多算到 8 条
SPLIT_TINY = 4  # 不到 4 个字的碎段并到邻段（开头的「哈哈哈」「啊这」这种语气词可以单独一条）
FWD_FALLBACK_MAX = 5  # 合并转发发不出去：最多拆成几条普通消息
FACE_MARK = ""  # 切的时候小黄脸的占位（私用区字符，正文里不会有）：跟着它所在的那句
AT_MARK = ""  # @ 的占位：跟着它后面那段字
_MARKS = FACE_MARK + AT_MARK
_ABSORB_MAX = 12  # 切点后面紧跟着的短括号（颜文字、「（笑）」「[doge]」）并进前一段：最多这么长
_SPAN_MAX = 300  # 成对的括号 / 引号太长（多半是没配上对的）就不当一整块
# 切点 = 一串标点 / 换行的末尾。哪种地方切得最自然：空行 0 > 换行 1 > 。！？!? 2 > …~ 3 > ；; 4 > ，,（只在要均分时才用）5
_CUT_PRI = {"。": 2, "！": 2, "？": 2, "!": 2, "?": 2, "…": 3, "~": 3, "～": 3, "；": 4, ";": 4, "，": 5, ",": 5}
_CUT_CHARS = frozenset(_CUT_PRI) | {"\n"}
_RUN_WS = frozenset(" \t\r　")
_PRI_COST = (0.0, 0.05, 0.1, 0.25, 0.4, 1.2)  # 切在哪种地方的代价（跟「长短不匀」的代价一起比）
_TINY_COST = 5.0  # 切出不到 4 个字的碎段：等于不许
_OPEN = {"(": "p", "（": "p", "「": "j", "『": "jj", "“": "q", "‘": "s", "【": "b", "《": "t", "[": "k"}
_CLOSE = {")": "p", "）": "p", "」": "j", "』": "jj", "”": "q", "’": "s", "】": "b", "》": "t", "]": "k"}
_ABSORB_KINDS = ("p", "k")  # 切点后面紧跟着这两种短括号才并进前一段（颜文字、（笑）、[doge]）；「」『』是下一句的，不并
_FENCE_S = re.compile(r"```.*?(?:```|\Z)", re.S)
_INLINE_S = re.compile(r"`[^`\n]+`")
_THINK_S = re.compile(r"<(think|thinking|reasoning|thought)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.S | re.I)
_URL_S = re.compile(r"(?:https?|ftp)://[^\s　-〿＀-￯一-鿿<>\"'「」『』“”（）]+", re.I)
_DQ_S = re.compile(r'"[^"\n]{0,200}"')
_TABLE_LINE = re.compile(r"^[ \t]*\|.*\|[ \t]*$")
_LIST_LINE = re.compile(
    r"^[ \t]*(?:[-*•·]\s+|\d{1,3}[.、)）]\s*|[一二三四五六七八九十]{1,3}[、.．)）]\s*|[（(]\d{1,3}[)）]\s*)\S"
)
_INTERJ = re.compile(
    r"^(?:哈{2,}|嘿{2,}|嘻{2,}|呵{2,}|啊这|啊+|哇+|哇哦|嗯+|哦+|噢+|喔+|诶+|欸+|唉+|哎+|呜+|好家伙|笑死|草|确实|是的|对的?|"
    r"好的?|行|可以|ok|OK|收到|在的?|来了|稍等)$"
)
_EDGE_PUNCT = re.compile(r"[\s。！？!?…~～，,；;、：:]+$")
_EMO_RANGES = ((0x1F000, 0x1FAFF), (0x2600, 0x27BF), (0xFE00, 0xFE0F), (0x200D, 0x200D))
_PRUNE_AT = 120  # 切点太多（很长的回复）：先只留句末那几种，再均匀抽掉一些（DP 是 段数 × 切点² 的）


def _is_emo(ch):
    o = ord(ch)
    return any(a <= o <= b for a, b in _EMO_RANGES) or unicodedata.category(ch) == "So"


def _inside(spans, pos):
    return any(a < pos < b for a, b in spans)


def _block_spans(s):
    """连着 2 行以上的表格（| 开头结尾）/ 清单（- 1. 一、（1））：当一整块，不从中间切"""
    out, pos, blk = [], 0, None  # blk = [起, 止, 种类, 几行]
    for line in s.split("\n"):
        a, b = pos, pos + len(line)
        pos = b + 1
        kind = "table" if _TABLE_LINE.match(line) else ("list" if _LIST_LINE.match(line) else "")
        if kind and blk and blk[2] == kind:
            blk[1], blk[3] = b, blk[3] + 1
            continue
        if blk and blk[3] >= 2:
            out.append((blk[0], blk[1]))
        blk = [a, b, kind, 1] if kind else None
    if blk and blk[3] >= 2:
        out.append((blk[0], blk[1]))
    return out


def _spans(s):
    """不能从中间切开的区间 [(起, 止)]：代码块、`行内代码`、<think>、网址、"引号"、表格 / 清单、成对的括号和引号（颜文字多半在括号里）"""
    out = []
    for rx in (_FENCE_S, _THINK_S, _INLINE_S, _URL_S, _DQ_S):
        out += [(m.start(), m.end()) for m in rx.finditer(s)]
    out += _block_spans(s)
    stack = []
    for i, ch in enumerate(s):
        k = _OPEN.get(ch)
        if k is not None:
            stack.append((k, i))
            continue
        k = _CLOSE.get(ch)
        if k is None or not stack:
            continue
        j = next((x for x in range(len(stack) - 1, -1, -1) if stack[x][0] == k), None)
        if j is None:  # 「don’t」里的 ’、「1) 」这种：没有配对的开头，不算
            continue
        start = stack[j][1]
        del stack[j:]
        if i + 1 - start <= _SPAN_MAX:
            out.append((start, i + 1))
    return out


def _absorb(s, c, spans):
    """切点 c 后面紧跟着（中间只隔空格）小黄脸 / emoji / 短的圆括号方括号（颜文字、（笑）、[doge]）→ 并进前一段，切点往后挪"""
    n = len(s)
    while c < n:
        k = c
        while k < n and s[k] in " \t　":
            k += 1
        if k >= n:
            return n
        ch = s[k]
        if ch == FACE_MARK or _is_emo(ch):
            c = k + 1
            continue
        if _OPEN.get(ch) in _ABSORB_KINDS:
            sp = next(((a, b) for a, b in spans if a == k), None)
            if sp and sp[1] - sp[0] <= _ABSORB_MAX:
                c = sp[1]
                continue
        break
    return c


def _glued_at(s, c):
    """切点 c 前面（跳过空白和标点）紧挨着的是 @：@ 跟着它后面那段字，这里不能切"""
    k = c - 1
    while k >= 0 and (s[k].isspace() or s[k] in _CUT_CHARS):
        k -= 1
    return k >= 0 and s[k] == AT_MARK


def _cands(s, spans):
    """能切的地方 [(位置, 优先级)]：每一串标点 / 换行的末尾（不在不能切开的区间里；后面紧跟的颜文字并进前一段）"""
    out, n, i = {}, len(s), 0
    while i < n:
        if s[i] not in _CUT_CHARS:
            i += 1
            continue
        j = i
        while j < n and (s[j] in _CUT_CHARS or s[j] in _RUN_WS):
            j += 1
        run, i0, i = s[i:j], i, j
        if _inside(spans, i0):
            continue
        core = run.strip(" \t\r　")
        nl = run.count("\n")
        # 半角的 , ; ! ? 后面紧跟着字母数字（1,000、a?b、x!y）：不是断句
        if not nl and run == core and all(ord(ch) < 128 for ch in core) and j < n and ord(s[j]) < 128 and s[j].isalnum():
            continue
        pri = 0 if nl >= 2 else (1 if nl else min(_CUT_PRI.get(ch, 9) for ch in core if ch in _CUT_PRI))
        c = _absorb(s, j, spans)
        if c >= n or _inside(spans, c) or _glued_at(s, c):
            continue
        out[c] = min(pri, out.get(c, 9))
    return sorted(out.items())


def _prune(cands):
    """切点太多（很长的回复）：先只留句末（空行 / 换行 / 。！？），还多就均匀抽掉一些"""
    if len(cands) <= _PRUNE_AT:
        return cands
    strong = [x for x in cands if x[1] <= 2] or cands
    if len(strong) <= _PRUNE_AT:
        return strong
    step = len(strong) / float(_PRUNE_AT)
    return [strong[int(k * step)] for k in range(_PRUNE_AT)]


def _core_text(piece):
    return _EDGE_PUNCT.sub("", str(piece or "").strip())


def _plan(s, cands, n, prefix):
    """在 cands 里挑 n-1 个切点：长短尽量匀（离「总字数 / n」越近越好）、切在越自然的地方越好、不切出不到 4 个字的碎段
    （开头的语气词例外）→ (代价, [切点])；切不出来 → (inf, [])"""
    pts = [0] + [c for c, _ in cands] + [len(s)]
    pris = [None] + [p for _, p in cands] + [None]
    m = len(pts)
    total = prefix[-1]
    if m - 1 < n or total <= 0:
        return float("inf"), []
    ideal = total / float(n)
    inf = float("inf")
    memo = {}

    def piece(a, b):
        key = (a, b)
        if key in memo:
            return memo[key]
        ln = prefix[pts[b]] - prefix[pts[a]]
        if ln <= 0:
            v = inf
        else:
            v = ((ln - ideal) / ideal) ** 2
            if ln < SPLIT_TINY and not (a == 0 and _INTERJ.match(_core_text(s[pts[a]:pts[b]]))):
                v += _TINY_COST
        memo[key] = v
        return v

    dp = [[inf] * m for _ in range(n + 1)]
    back = [[-1] * m for _ in range(n + 1)]
    dp[0][0] = 0.0
    for k in range(1, n + 1):
        for b in range(k, m):
            if (k == n) != (b == m - 1):
                continue
            best, arg = inf, -1
            for a in range(k - 1, b):
                prev = dp[k - 1][a]
                if prev == inf:
                    continue
                v = prev + piece(a, b) + (_PRI_COST[pris[a]] if a > 0 else 0.0)
                if v < best:
                    best, arg = v, a
            dp[k][b], back[k][b] = best, arg
    cost = dp[n][m - 1]
    if cost == inf:
        return inf, []
    cuts, b = [], m - 1
    for k in range(n, 0, -1):
        a = back[k][b]
        if a > 0:
            cuts.append(pts[a])
        b = a
    return cost, sorted(cuts)


def split_text(text, max_n=3, min_chars=SPLIT_MIN_CHARS):
    """一段字切成几条 → [片段]（原文的连续片段，首尾空白留着；拼起来就是原文）。
    少于 min_chars 字、只有一句（没有句末 / 换行这种切点，光有逗号不算）、max_n < 2 → [原文]。
    切点挑法：见 _plan（目标段数 = min(max_n, 有几句, max(2, 1 + 字数 // 40))；切不匀就少切一条）"""
    s = str(text or "")
    try:
        max_n = max(1, min(SPLIT_MAX_CAP, int(max_n)))
    except (TypeError, ValueError):
        return [s]
    if max_n < 2 or not s.strip() or chars(s) < int(min_chars or 0):
        return [s]
    spans = _spans(s)
    cands = _cands(s, spans)
    sent = sum(1 for _, p in cands if p <= 4)
    if not sent:
        return [s]
    prefix = [0]
    for ch in s:
        prefix.append(prefix[-1] + (0 if ch.isspace() else 1))
    n = min(max_n, sent + 1, max(2, 1 + prefix[-1] // SPLIT_PER))
    cands = _prune(cands)
    for k in range(n, 1, -1):
        cost, cuts = _plan(s, cands, k, prefix)
        if cuts and cost < _TINY_COST:
            pts = [0] + cuts + [len(s)]
            return [s[pts[i]:pts[i + 1]] for i in range(len(pts) - 1)]
    return [s]


def _flatten(run):
    """一串连着的字 / 小黄脸 / @ → (字，小黄脸和 @ 换成占位, [按顺序的小黄脸 / @])"""
    buf, objs = [], []
    for k, v in run:
        if k == "text":
            buf.append(str(v or "").replace(FACE_MARK, "").replace(AT_MARK, ""))
        else:
            buf.append(FACE_MARK if k == "face" else AT_MARK)
            objs.append((k, v))
    return "".join(buf), objs


def _unflatten(piece, it):
    seg, buf = [], []
    for ch in piece:
        if ch in _MARKS:
            if buf:
                seg.append(("text", "".join(buf)))
                buf = []
            obj = next(it, None)
            if obj is not None:
                seg.append(obj)
        else:
            buf.append(ch)
    if buf:
        seg.append(("text", "".join(buf)))
    return seg


def _alloc(sizes, budget):
    """几串字（中间隔着图）一共能切成 budget 条：每串至少一条，多的给「每条最长」的那串"""
    a = [1] * len(sizes)
    left = int(budget) - len(sizes)
    while left > 0 and sizes:
        i = max(range(len(sizes)), key=lambda j: sizes[j] / float(a[j]))
        if sizes[i] / float(a[i] + 1) < SPLIT_TINY:
            break
        a[i] += 1
        left -= 1
    return a


def _has(seg):
    return any(k != "text" or str(v or "").strip() for k, v in seg)


def split_reply(parts, max_n=3, min_chars=SPLIT_MIN_CHARS, forward_at=0):
    """一条回话的消息链 → 切成几条发（B10 alive-send-01；组件归位是 alive-send-02）。
    parts：[(种类, 值)]，种类 text（值是字）/ face（QQ 小黄脸）/ image（图、表情包）/ at / reply（引用）/ other（语音、文件、转发…）。
    → [[(种类, 值), …], …]：每条一份；字是原文的连续片段（首尾空白留着，发的时候再去；按顺序拼回去就是原文）。
    归位：图单独一条（放在它前面那句之后）；小黄脸跟着它所在的那句；@ 跟着它后面那段（开头的 @ 留在第一段）；引用只放第一段。
    不切（→ [parts] 原样一条）：有 other 的；字数超过 forward_at（AstrBot 会包成合并转发，交给它）；
    字少于 min_chars（有图的照样把图单独拿出来）；max_n < 2"""
    parts = [(str(k), v) for k, v in (parts or ())]
    one = [parts]
    if not parts or any(k not in ("text", "face", "image", "at", "reply") for k, _ in parts):
        return one
    try:
        max_n = max(1, min(SPLIT_MAX_CAP, int(max_n)))
    except (TypeError, ValueError):
        return one
    if max_n < 2:
        return one
    try:
        fwd = int(forward_at or 0)
    except (TypeError, ValueError):
        fwd = 0
    if fwd > 0 and sum(len(str(v or "")) for k, v in parts if k == "text") > fwd:
        return one
    replies = [p for p in parts if p[0] == "reply"]
    seq = []
    for p in parts:
        if p[0] == "reply":
            continue
        if p[0] == "image":
            seq.append(("image", p))
        elif seq and seq[-1][0] == "run":
            seq[-1][1].append(p)
        else:
            seq.append(("run", [p]))
    flats = [_flatten(item) for kind, item in seq if kind == "run"]
    n_img = len(seq) - len(flats)
    sizes = [chars(f) for f, _ in flats]
    alloc = _alloc(sizes, max(len(flats), max_n - n_img))
    whole = sum(sizes) >= int(min_chars or 0)
    # （复查 N9）一张图一条、加上字，条数超过 max_n 时：挨着的几张图并成一条（不然 4 张图 + 一句话要发 5 条，比上限还多）
    pack = n_img + len(flats) > max_n
    out, ri = [], 0
    for kind, item in seq:
        if kind == "image":
            if pack and out and out[-1] and all(k == "image" for k, _ in out[-1]):
                out[-1].append(item)
            else:
                out.append([item])
            continue
        flat, objs = flats[ri]
        k = alloc[ri]
        ri += 1
        pieces = split_text(flat, k, min_chars) if whole and k >= 2 else [flat]
        it = iter(objs)
        for pc in pieces:
            out.append(_unflatten(pc, it))
    out = [seg for seg in out if _has(seg)]
    if len(out) < 2:
        return one
    if replies:
        out[0] = replies + out[0]
    return out


# ───── 段尾句号 / 句首冒号（B10 alive-send-03 / guard-15）─────
_TAIL_DOTS = "。．｡."
_TAIL_LONE = "，、；："
_ASCII_KEEP = "/`_-=+*&%$#@^|\\<>:;,.'\""  # 句号前面是这些半角符号（网址、代码、路径）也不动
_LEAD_COLON = re.compile(r"^\s*([：:])\s*")


def trim_head(text):
    """句首孤立的冒号去掉（「：好的」「：\\n就回了个冒号」→ 去掉冒号）；半角冒号后面是英文 / 符号的（「:)」「:D」颜文字）不动 → 新字"""
    s = str(text or "")
    m = _LEAD_COLON.match(s)
    if not m:
        return s
    rest = s[m.end():]
    if not rest.strip() or (m.group(1) == ":" and ord(rest[0]) < 128):
        return s
    return rest


def trim_tail(text, head=True):
    """一条发出去之前：段尾的单个「。」（还有落单的「，、；：」）去掉；head=True 顺带去句首孤立的冒号 → (新字, 改没改)。
    不动：「。。。」「...」这种连写的；整条只有 1～2 个字的（「嗯。」「好的。」故意冷淡）；前面是数字 / 英文 / 网址 / 代码的
    （「1.」「v2.」「```」）；没闭合的代码块。去完什么都不剩 → 原样。只给发出去的字用，对话记录照原文"""
    s = str(text or "")
    t = trim_head(s) if head else s
    body = t.rstrip()
    ws = t[len(body):]
    if body and body[-1] in _TAIL_DOTS + _TAIL_LONE:
        last, rest = body[-1], body[:-1]
        prev = rest.rstrip()[-1:]
        keep = (
            not prev
            or (ord(prev) < 128 and (prev.isalnum() or prev in _ASCII_KEEP))
            or (last in _TAIL_DOTS and prev in _TAIL_DOTS)
            or (last in _TAIL_LONE and prev in _TAIL_LONE)
            or chars(rest) <= 2
            or body.count("```") % 2 == 1
        )
        if not keep:
            body = rest.rstrip()
    out = body + ws
    if out == s or not out.strip():
        return s, False
    return out, True


# ───── 轻节奏（B10：自己分段、又没开打字节奏时）─────
LIGHT_CPS = 6.0  # 每秒几个字：比打字节奏快，只是别一下子全甩出去
LIGHT_MIN, LIGHT_MAX = 0.8, 3.0  # 第二条起每条等这么久
LIGHT_FIRST_MAX = 1.5  # 第一条最多等这么久，再扣掉模型已经想过的时间（一般就不等了）
PIC_WAIT = (0.6, 1.2)  # 单独一条的图：按「找图」算，不按字数


def light_delay(i, seg, lead=0.0, uniform=random.uniform):
    """第 i 条（从 0 数）等几秒：按字数（每秒 6 个字，±15%），第二条起 0.8～3 秒；第一条扣掉模型已经想过的时间"""
    d = chars(seg) / LIGHT_CPS * uniform(0.85, 1.15)
    if i == 0:
        return max(0.0, min(LIGHT_FIRST_MAX, d) - float(lead or 0))
    return min(LIGHT_MAX, max(LIGHT_MIN, d))


def pic_delay(i, uniform=random.uniform):
    """单独一条的图：第一条不等，之后 0.6～1.2 秒（「找图」）"""
    return 0.0 if i == 0 else uniform(*PIC_WAIT)


# ───── 合并转发发不出去（B10 alive-send-06）─────
def retcode_of(exc):
    """OneBot 回执里的 retcode（aiocqhttp 的 ActionFailed：.retcode / .result["retcode"]）→ int / None"""
    rc = None
    try:
        rc = getattr(exc, "retcode", None)
    except Exception:  # noqa: BLE001  ActionFailed.retcode 是 property，result 里没有这一项会抛 KeyError
        rc = None
    if rc is None:
        res = getattr(exc, "result", None)
        if isinstance(res, dict):
            rc = res.get("retcode")
    try:
        return int(rc) if rc is not None else None
    except (TypeError, ValueError):
        return None


def forward_failed(exc):
    """合并转发这一条是不是「明确没发出去」（只有这样降级成普通消息才不会发两遍）：
    QQ 回了失败（OneBot 的 ActionFailed、retcode 不是 0；NapCat 常见 1200）→ True；
    超时、网络错、连接断了（可能其实已经发出去了）→ False；认不出的 → False（照旧抛给 AstrBot，跟以前一样）"""
    if exc is None or isinstance(exc, (TimeoutError, ConnectionError)):
        return False
    name = type(exc).__name__
    if "Timeout" in name or "Network" in name or "Cancelled" in name:
        return False
    rc = retcode_of(exc)
    if rc is not None:
        return rc != 0
    if name == "ActionFailed":
        return True
    msg = str(exc)
    return "forward_msg" in msg and ("fail" in msg.lower() or "失败" in msg)
