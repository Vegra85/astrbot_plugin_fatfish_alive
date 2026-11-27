# -*- coding: utf-8 -*-
"""
省 token：花得越多 回得越少（不依赖 AstrBot：单测、以后 NapCat 版都能直接用）

  回复意愿  w(u) = 底线 + (1 - 底线) / (1 + (u / u半)^k)

  u     最近 window_hours 小时花了多少钱（美元，按配置的价格折算）
  u半   花到这么多 意愿就掉到一半左右（half_usd，默认 0.45）
  k     形状，小于 1：一开始掉得快，之后越来越慢（shape，默认 0.6）
  底线  再怎么花也留着的意愿（floor，默认 0.1）

  例（half_usd 0.3、shape 0.6、floor 0.1）：花 $0.05 → 77%  $0.1 → 69%  $0.3 → 55%  $1 → 39%  $5 → 24%

不同场合用同一条曲线的不同次方（次方越小越不受影响；0 = 永远回）：
  private 私聊 0 · direct 找它（@ / 引用 / 唤醒词）0.1 · follow 接话 2.5 · chat 插话 3 · extra 冒泡/主动 3
管理员、「不限的人」不掷；火力全开时谁都不掷。
有人找它（私聊 / 群里 @ / 引用 / 唤醒词）默认不掷、一定回（never_skip_sought，v0.4.3，借作者自己的 QQ 机器人 11-07 v1.17.25：
  跳过找它的人 = 对方那边它突然消失了；省 token 只省它自己想插嘴、接话、冒泡的那些）。关掉 = 照旧按上面的次方掷。
同一个人在同一个会话被跳过以后又来找（私聊 / 找它 / 接话）：每被跳过一次 概率开一次平方根（越执着越容易回），回了就清零。
「重新算」：花费只从那一刻算起（流水不动）；过了统计窗口自动失效。

记账：每次模型回完记 token —— 输入（没命中缓存 / 命中缓存）、输出，按价格折成美元；
DeepSeek 峰谷价：工作日 UTC 01:00–04:00、06:00–10:00（北京时间 9–12、14–18 点）价格翻倍（可以关）。
流水按分钟攒成一格，只留统计窗口（至少 24 小时）里的；统计窗口最多 7 天（168 小时），流水最多 7 × 1440 格。

B11（省 token：按模型算钱、钱花在哪、按天看、缓存命中、按群按人）：
  - 按模型查价（alive-budget-02）：record / cost 多了可选的 model（模型名）、api_base（走的哪个接口）。价格先比你填的
    「按模型的价格」（一行「模型名关键字 = 输入,命中,输出」），再看你改没改过那三个价（改过 = 一律按它们算，内置表不用），
    再比内置的家族价表（BUILTIN_PRICES，标了按哪个月的价），都对不上才用那三个价（默认按 DeepSeek，当兜底价）。
    名字比法照 cost_control：完全一样 > 开头一样 > 包含，长的优先；厂商前缀（deepseek-ai/）、版本号段（-2.5、-0905 这种日期）不算。
  - 峰谷价只乘 DeepSeek 官方接口（api_base 含 deepseek.com）；不知道走的哪个接口时：模型也不知道 / 是 DeepSeek → 照旧乘，
    知道是别家的模型 → 不乘。不传 model / api_base 的老写法跟以前一模一样（单测钉着）。
  - 钱花在哪（alive-budget-05）：record 多了可选的 purpose（reply 主回复 / judge 接话判断 / tail 尾巴含糊 / line 冷场收尾 /
    rescue 空回救援 / other 别的插件交来的）和 kind（主回复的场合）；分钟流水的格式不变，用途 / 场合并进按天那一行。
  - 按天的账（alive-budget-06）：每天一行（三种 $、三种 token、次数、用途、场合、超上限压下几次），留 90 天；
    超过 24 小时的分钟流水压成小时（统计窗口开到 7 天时存档小很多），曲线照算（窗口边上那一小时按比例算）。
  - 缓存命中率（alive-budget-09）：直接拿流水算（最近 24 小时、每小时）；持续偏低给一条建议（advice）。
  - 按群、按人（alive-C4）：record 多了可选的 scopes（[(g / u, 打过码的 key, 显示用的)]），每天按群 / 按人记一份（只留今天 + 昨天），
    外加最近 24 小时每小时一份（面板「花得最多的群 / 人」）。两个每日上限默认 0（不限）；超了只压这个群 / 这个人的
    接话、插话、冒泡（decide 的 by=cap），有人找它（私聊 / @ / 引用 / 唤醒词）照回。
  - 显示货币（alive-budget-12）：money() 照旧是「$」；Budget.fmt 可以换成别的说法（模块层按显示货币换），配置单位一律美元。
  - 日期：Budget(day_of=...) 可以传「时间戳 → YYYY-MM-DD」（模块层传 AstrBot 时区的）；不传按服务器时间（跟以前一样）。
"""

import math
import random
import re
import time

KINDS = ("private", "direct", "follow", "chat", "extra")
KIND_NAME = {
    "private": "私聊",
    "direct": "找它",
    "follow": "接话",
    "chat": "插话",
    "extra": "冒泡/主动",
}
SOUGHT_KINDS = ("private", "direct")  # 有人找它：never_skip_sought 开着就不掷（v0.4.3）
BOOST_KINDS = (
    "private",
    "direct",
    "follow",
)  # 这几种是「人来找它」：被跳过以后又来找 → 开方
DEFAULTS = {
    "enable": True,
    "half_usd": 0.45,
    "shape": 0.6,
    "floor": 0.1,
    "window_hours": 24,
    "power_private": 0.0,
    "power_direct": 0.1,
    "power_follow": 2.5,
    "power_chat": 3.0,
    "power_extra": 3.0,
    "never_skip_sought": True,
    "skip_window_min": 15,
    "price_miss": 0.15,
    "price_hit": 0.003,
    "price_out": 0.60,
    "peak_enable": True,
    "peak_mult": 2.0,
    "peak_hours_utc": ["01:00-04:00", "06:00-10:00"],
    "peak_free_days": [],
    "full_default_hours": 3.0,
    "free_users": [],
    # （B11）按模型的价格（一行「模型名关键字 = 输入,命中,输出」，美元 / 百万 token）；按群 / 按人的每日上限（美元，0 = 不限）；
    # 显示货币（只管面板 / 指令 / 日志里的金额怎么写，配置单位照旧美元）和手填的汇率
    "model_prices": [],
    "group_daily_usd": 0.0,
    "user_daily_usd": 0.0,
    "currency": "CNY",
    "fx_rate": 7.2,
    "show_advanced": False,  # 配置页「显示这一组的高级项」：只管 WebUI 里显不显示细项，代码不读（跟 _conf_schema.json 对齐，单测会对）
}
# 一分钟一格的流水：[输入没命中$, 命中$, 输出$, 输入没命中tok, 命中tok, 输出tok, 回话次数]
SLOTS = 7
MAX_SKIP_PEOPLE = 300
MAX_RECENT = 40
MAX_WINDOW_HOURS = 168.0  # 统计窗口最多 7 天：流水一分钟一格，窗口再大存档就太大了（每次存都要整个写一遍）

# ───────── B11：按模型的价格（alive-budget-02）─────────
PRICE_DATE = "2026-11"
PRICE_NOTE = (
    "内置参考价（2026-11 随插件整理，美元 / 百万 token）：DeepSeek 按它 10 月底官方价格页的空闲时段价（高峰 ×2 另算）、"
    "国外模型按官网标价、国内模型按国内站人民币标价 ÷ 7.2；以服务商账单为准，不对就在「按模型的价格」里改"
)
# 模型家族 → (输入没命中缓存, 输入命中缓存, 输出)。只放国内群机器人常用的这些家族；具体版本价差得多的（比如 Gemini 3 代）自己填
BUILTIN_PRICES = (
    ("deepseek", (0.15, 0.003, 0.60)),  # deepseek-flash / chat / reasoner：跟下面三个价的默认一样（¥1 / 0.02 / 4）
    ("deepseek-v4-pro", (0.625, 0.021, 1.875)),  # ¥4.5 / 0.15 / 13.5
    ("gpt-4o-mini", (0.15, 0.075, 0.60)),
    ("gpt-4o", (2.50, 1.25, 10.0)),
    ("gpt-4.1-nano", (0.10, 0.025, 0.40)),
    ("gpt-4.1-mini", (0.40, 0.10, 1.60)),
    ("gpt-4.1", (2.00, 0.50, 8.00)),
    ("gpt-5-nano", (0.05, 0.005, 0.40)),
    ("gpt-5-mini", (0.25, 0.025, 2.00)),
    ("gpt-5", (1.25, 0.125, 10.0)),
    ("haiku", (1.00, 0.10, 5.00)),  # Claude：命中缓存按输入的一折
    ("sonnet", (3.00, 0.30, 15.0)),
    ("opus", (5.00, 0.50, 25.0)),
    ("gemini-flash-lite", (0.10, 0.01, 0.40)),  # Gemini 按 2.5 代
    ("gemini-flash", (0.30, 0.03, 2.50)),
    ("gemini-pro", (1.25, 0.125, 10.0)),
    ("qwen-flash", (0.021, 0.004, 0.208)),  # ¥0.15 / 0.03 / 1.5
    ("qwen-turbo", (0.042, 0.008, 0.083)),  # ¥0.3 / 0.06 / 0.6
    ("qwen-plus", (0.111, 0.022, 0.278)),  # ¥0.8 / 0.16 / 2
    ("qwen-max", (0.333, 0.067, 1.333)),  # ¥2.4 / 0.48 / 9.6
    ("qwen3-max", (0.833, 0.167, 3.333)),  # ¥6 / 1.2 / 24
    ("glm", (0.278, 0.056, 1.111)),  # GLM-4.5 / 4.6 中间那档：¥2 / 0.4 / 8
    ("glm-flash", (0.0, 0.0, 0.0)),  # glm-4-flash / glm-4.5-flash：免费
    ("kimi", (0.556, 0.139, 2.222)),  # K2：¥4 / 1 / 16
    ("moonshot", (1.667, 1.667, 1.667)),  # moonshot-v1-8k：¥12
    ("doubao", (0.111, 0.022, 1.111)),  # Seed 1.6（0-32K）：¥0.8 / 0.16 / 8
    ("doubao-pro", (0.111, 0.022, 0.278)),  # 1.5 Pro：¥0.8 / 2
    ("doubao-lite", (0.042, 0.008, 0.083)),  # 1.5 Lite：¥0.3 / 0.6
)
PRICE_SRC = {
    "user": "按你填的价",
    "custom": "按你改的三个价",
    "builtin": "按内置价",
    "fallback": "没定价，按兜底价",
    "unknown": "不知道是哪个模型，按兜底价",
}
# ───────── B11：钱花在哪（alive-budget-05）─────────
PURPOSES = ("reply", "judge", "tail", "line", "rescue", "other")
PURPOSE_NAME = {
    "reply": "主回复",
    "judge": "接话判断",
    "tail": "尾巴含糊",
    "line": "冷场 / 收尾",
    "rescue": "空回救援",
    "other": "别的插件交来的",
}
SELF_PURPOSES = ("judge", "tail", "line", "rescue")  # 活人感自己额外调的
KEEP_DAYS = 90  # 按天的账留多少天
MINUTE_HOURS = 24  # 分钟流水留多久，更早的压成小时
SCOPE_TYPES = ("g", "u")  # 按群 / 按人
CAP_KINDS = ("follow", "chat", "extra")  # 超了每日上限只压这几种（它自己想说的）；私聊、找它的照回
MAX_SCOPES = 400  # 按群 / 按人最多记多少个（满了扔花得最少的）
MAX_MODELS = 40
LOW_HIT = 0.4  # 缓存命中率低于这个算偏低
_VER = re.compile(r"-v?\d+(?:[._]\d+)*(?=-|$)")  # 模型名里的版本号段：-2.5 / -4 / -v3 / -0905（日期也算）
_MINOR = re.compile(r"-(v?\d+)[._]\d+(?:[._]\d+)*(?=-|$)")  # （复查 N10）带小数点的版本号段：-5.1 → -5
_PRICE_SEP = re.compile(r"\s*[=＝]\s*")
_NUM_SEP = re.compile(r"[\s,，、/；;]+")


def _f(v, d):
    try:
        x = float(v)
        return x if math.isfinite(x) else d
    except (TypeError, ValueError):
        return d


def _list(v):
    if isinstance(v, str):
        v = v.replace("，", ",").replace("、", ",").split(",")
    return [str(x).strip() for x in (v or []) if str(x).strip()]


def _lines(v):
    """一行一条的配置（「按模型的价格」：一行里本来就有逗号，所以字符串只按换行 / 分号拆）"""
    if isinstance(v, str):
        v = re.split(r"[\r\n;；]+", v)
    try:
        return [str(x).strip() for x in (v or []) if str(x).strip()]
    except TypeError:  # 不是列表也不是字符串：当没填
        return []


def _cur(v):
    """显示货币：CNY（人民币）/ USD（美元）；认不出按 CNY"""
    s = str(v or "").strip().lower()
    if s in ("usd", "美元", "$", "us$", "dollar"):
        return "USD"
    return "CNY"


def _add(d, k, usd, calls):
    e = d.setdefault(k, [0.0, 0])
    e[0] += usd
    e[1] += int(calls or 0)
    return e


# ───────── B11：模型名 → 价格（alive-budget-02）─────────
def norm_model(name):
    """模型名比价时的样子：小写、去掉厂商前缀（deepseek-ai/、openai/、models/）、空白换成「-」"""
    s = str(name or "").strip().lower()
    s = s.rsplit("/", 1)[-1]
    return re.sub(r"\s+", "-", s)


def family_of(name):
    """去掉版本号段以后的家族名：gemini-2.5-flash → gemini-flash、claude-3-5-haiku → claude-haiku"""
    return _VER.sub("", norm_model(name))


def major_of(name):
    """（复查 N10）小版本号去掉、主版本留着：gpt-5.1-mini → gpt-5-mini、claude-sonnet-4-5 不变（没有小数点的不动）"""
    return _MINOR.sub(r"-\1", norm_model(name))


def match_price(name, table):
    """模型名在价格表里对上哪一条 → (关键字, (输入, 命中, 输出), 怎么对上的 exact / prefix / contains)；对不上 → None。
    比法照 cost_control：完全一样 > 开头一样 > 包含，同一档里长的关键字优先；原名、去掉版本号的家族名、
    （复查 N10）去掉小版本号的「主版本-后缀」都比（gpt-5.1-mini 对上 gpt-5-mini，不再按 gpt-5 的价算）"""
    raw = norm_model(name)
    if not raw:
        return None
    fam = family_of(name)
    mj = major_of(name)
    rows = [(norm_model(k), p) for k, p in table or () if norm_model(k)]
    tests = (
        ("exact", lambda k: k == raw or k == fam),
        ("prefix", lambda k: raw.startswith(k) or fam.startswith(k) or mj.startswith(k)),
        ("contains", lambda k: k in raw or k in fam or k in mj),
    )
    for how, ok in tests:
        hits = [(k, p) for k, p in rows if ok(k)]
        if hits:
            k, p = max(hits, key=lambda kp: len(kp[0]))
            return k, tuple(p), how
    return None


def parse_prices(lines):
    """「按模型的价格」→ ([(关键字, (输入, 命中, 输出))], [看不懂的行])。一行「模型名关键字 = 输入,命中,输出」（美元 / 百万 token，
    数字之间逗号 / 空格都行，可以带 $）；只写两个数 = 输入、输出（命中缓存按输入算）。同一个关键字写了两行按后面那行"""
    got, bad = {}, []
    for raw in _lines(lines):
        if raw.startswith("#"):
            continue
        parts = _PRICE_SEP.split(raw, 1)
        key = norm_model(parts[0]) if len(parts) == 2 else ""
        nums = [x for x in _NUM_SEP.split(parts[1].replace("$", " ").strip()) if x] if len(parts) == 2 else []
        try:
            vals = [float(x) for x in nums]
        except ValueError:
            vals = []
        if not key or len(vals) not in (2, 3) or any(not math.isfinite(v) or v < 0 for v in vals):
            bad.append(raw[:40])
            continue
        if len(vals) == 2:
            vals = [vals[0], vals[0], vals[1]]
        got[key] = tuple(vals)
    return list(got.items()), bad


def usage_flavor(u):
    """用量是哪家的写法：deepseek（prompt_cache_hit_tokens / miss_tokens：DeepSeek 特有）/ openai / astrbot（TokenUsage）/ ""（认不出）"""
    if u is None:
        return ""
    if _get(u, "prompt_cache_hit_tokens") is not None or _get(u, "prompt_cache_miss_tokens") is not None:
        return "deepseek"
    if _get(u, "prompt_tokens") is not None or _get(u, "completion_tokens") is not None:
        return "openai"
    if any(_get(u, k) is not None for k in ("input_other", "input_cached", "output")):
        return "astrbot"
    return ""


def is_deepseek_api(api_base):
    """这个接口是不是 DeepSeek 官方的（峰谷价只对它）"""
    return "deepseek.com" in str(api_base or "").strip().lower()


def _month_before(month):
    """「2026-11」→「2026-10」；认不出 → ""（不算上月）"""
    try:
        y, m = int(month[:4]), int(month[5:7])
    except (TypeError, ValueError):
        return ""
    y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return f"{y:04d}-{m:02d}"


# ───────────── token 用量：认几种格式 ─────────────
def _get(o, k):
    if o is None:
        return None
    if isinstance(o, dict):
        return o.get(k)
    v = getattr(o, k, None)
    if v is None:
        extra = getattr(
            o, "model_extra", None
        )  # openai 的 pydantic 对象：DeepSeek 多给的字段在这里
        if isinstance(extra, dict):
            v = extra.get(k)
    return v


def _int(v):
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


def parse_usage(u):
    """一次调用的用量 → (输入没命中缓存, 输入命中缓存, 输出)；认不出 → None
    认得：DeepSeek（prompt_cache_hit_tokens / prompt_cache_miss_tokens）、
          OpenAI（prompt_tokens + prompt_tokens_details.cached_tokens）、AstrBot 的 TokenUsage（input_other / input_cached / output）"""
    if u is None:
        return None
    hit, miss = _get(u, "prompt_cache_hit_tokens"), _get(u, "prompt_cache_miss_tokens")
    if hit is not None or miss is not None:
        hit = _int(hit)
        miss = (
            _int(miss)
            if miss is not None
            else max(0, _int(_get(u, "prompt_tokens")) - hit)
        )
        return miss, hit, _int(_get(u, "completion_tokens"))
    if _get(u, "prompt_tokens") is not None or _get(u, "completion_tokens") is not None:
        prompt = _int(_get(u, "prompt_tokens"))
        cached = min(
            prompt, _int(_get(_get(u, "prompt_tokens_details"), "cached_tokens"))
        )
        return prompt - cached, cached, _int(_get(u, "completion_tokens"))
    if any(_get(u, k) is not None for k in ("input_other", "input_cached", "output")):
        return (
            _int(_get(u, "input_other")),
            _int(_get(u, "input_cached")),
            _int(_get(u, "output")),
        )
    return None


def pick_kind(extra_kind=None, private=False, woken=False):
    """这次算哪种场合：别的插件写了 fatfish_kind 就用它；没写 → 私聊 = private，群里被 @ / 引用 / 唤醒 = direct，
    群里没人找它（比如别的插件让它自己接一句）= chat"""
    if isinstance(extra_kind, str) and extra_kind.strip():
        return extra_kind.strip().lower()
    if private:
        return "private"
    return "direct" if woken else "chat"


def parse_hours(s, default=3.0, most=72.0):
    """火力全开开多久：「」→ 默认小时数；「一直」→ -1；「6」「6小时」「1.5h」「30分钟」→ 小时数（最多 most）；看不懂 → None"""
    s = re.sub(r"\s+", "", str(s or ""))
    if not s:
        return min(most, max(0.1, _f(default, 3.0)))
    if s in ("一直", "一直开", "不关", "永久", "always", "forever"):
        return -1.0
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(个?小时|小時|h|H|hr|分钟|分鐘|分|min|m)?", s)
    if not m:
        return None
    h = float(m.group(1))
    if (m.group(2) or "") in ("分钟", "分鐘", "分", "min", "m"):
        h /= 60
    return min(float(most), h) if h > 0 else None


def _ranges(spec):
    """["01:00-04:00", "6-10"] → [(1.0, 4.0), (6.0, 10.0)]（UTC 钟点，前闭后开）；写错的跳过"""
    out = []
    for s in _list(spec):
        m = re.fullmatch(
            r"\s*(\d{1,2})(?::(\d{2}))?\s*[-~～—–到]\s*(\d{1,2})(?::(\d{2}))?\s*", s
        )
        if not m:
            continue
        a = int(m.group(1)) + int(m.group(2) or 0) / 60
        b = int(m.group(3)) + int(m.group(4) or 0) / 60
        if 0 <= a < b <= 24:
            out.append((a, b))
    return out


def money(u):
    """美元的说法：钱少的时候多留几位（一次回话往往才几分之一美分）"""
    u = float(u or 0)
    if u == 0:
        return "$0"
    return f"${u:.4f}" if u < 0.01 else f"${u:.3f}" if u < 1 else f"${u:.2f}"


def _hm(h):
    h = h % 24 if h < 24 else 24
    return f"{int(h):02d}:{int(round(h % 1 * 60)):02d}"


class Budget:
    """花费流水 + 回复意愿 + 掷骰子 + 火力全开 + 重新算。时间、随机数都能传进来（方便测）。
    day_of（B11）：时间戳 → 「YYYY-MM-DD」（今天的数、按天的账按它分天）；不传 = 服务器时间（跟以前一样）"""

    def __init__(self, cfg=None, state=None, rng=None, day_of=None):
        self.cfg = dict(DEFAULTS)
        self.rng = rng or random.Random()
        self.day_of = day_of if callable(day_of) else None
        self.fmt = money  # 金额的说法（理由、状态里用）：模块层换成按显示货币的
        self.ledger = {}  # 分钟 -> [SLOTS 个数]
        self.hours = {}  # （B11）超过 24 小时的流水压成的小时 -> [SLOTS 个数]（统计窗口开到 24 小时以上才有）
        self.days = {}  # （B11）「YYYY-MM-DD」-> {"s": [SLOTS 个数], "p": {用途: [$, 次]}, "k": {场合: [$, 次]}, "cap": 次,
        #                   "req": {"n", "sp", "cut"}, "g" / "u": {打过码的 key: [$, 次]}（按群 / 按人的只留今天 + 昨天）}
        self.who = {}  # （B11）打过码的 key -> {"t": g / u, "s": 显示用的（打过码）, "h": {小时: [$, 次]}, "last"}（最近 24 小时）
        self.models = {}  # （B11）模型名 -> {"n", "usd", "tok", "src", "key", "api", "peak", "ds", "last"}（最近 24 小时）
        self.full = None  # {"until": 时间戳 / -1 一直, "since", "by"}
        self.reset = None  # {"ts", "base": [那一分钟已经花了的], "by"}
        self.day = {}  # 今天：{"day", "pass": {场合: 次}, "skip": {场合: 次}, "admin", "full"}
        self.skips = {}  # "会话|QQ" -> {"name", "where", "ts": [最近被跳过的时间], "day", "n", "last"}
        self.recent = []  # 最近的决定
        self._user_prices, self._bad_prices = [], []
        self._pruned = 0.0
        self.configure(cfg)
        self.load(state)

    # ───────── 配置 ─────────
    def configure(self, cfg=None):
        for k, v in (cfg or {}).items():
            if k not in DEFAULTS or str(k).startswith("_"):
                continue
            d = DEFAULTS[k]
            if k == "model_prices":
                self.cfg[k] = _lines(v)
            elif isinstance(d, bool):
                self.cfg[k] = bool(v)
            elif isinstance(d, (int, float)):
                self.cfg[k] = _f(v, d)
            elif isinstance(d, list):
                self.cfg[k] = _list(v)
            else:
                self.cfg[k] = v
        c = self.cfg
        c["floor"] = min(1.0, max(0.0, c["floor"]))
        c["shape"] = max(0.05, c["shape"])
        c["window_hours"] = min(MAX_WINDOW_HOURS, max(1.0, c["window_hours"]))
        c["skip_window_min"] = max(0.0, c["skip_window_min"])
        c["peak_mult"] = max(0.0, c["peak_mult"])
        for k in ("price_miss", "price_hit", "price_out", "half_usd", "group_daily_usd", "user_daily_usd") + tuple(
            "power_" + x for x in KINDS
        ):
            c[k] = max(0.0, c[k])
        c["currency"] = _cur(c.get("currency"))
        c["fx_rate"] = c["fx_rate"] if 0.01 <= c["fx_rate"] <= 1000 else DEFAULTS["fx_rate"]
        self._peak = _ranges(c["peak_hours_utc"])
        self._user_prices, self._bad_prices = parse_prices(c["model_prices"])
        return self

    # ───────── B11：日期 ─────────
    def _day(self, t):
        """这个时刻算哪天（传了 day_of 按它，不然按服务器时间）"""
        if self.day_of is not None:
            try:
                return str(self.day_of(t))
            except Exception:  # noqa: BLE001  给的函数出错：退回服务器时间
                pass
        return self._daykey(t)

    # ───────── B11：按模型的价格 ─────────
    def custom_three(self):
        """那三个价改过没有（不是默认值 = 你按自己的模型填过：一律按它们算，内置价表不用）"""
        return any(abs(float(self.cfg[k]) - float(DEFAULTS[k])) > 1e-12 for k in ("price_miss", "price_hit", "price_out"))

    def price_of(self, model=None):
        """这个模型按什么价算 → {"miss", "hit", "out", "src", "key", "how"}（美元 / 百万 token）。
        src：user 你填的「按模型的价格」/ custom 你改过的三个价 / builtin 内置价表 / fallback 没定价（按那三个价）/ unknown 不知道是哪个模型"""
        c = self.cfg
        three = (c["price_miss"], c["price_hit"], c["price_out"])
        m = match_price(model, self._user_prices) if model else None
        if m:
            return {"miss": m[1][0], "hit": m[1][1], "out": m[1][2], "src": "user", "key": m[0], "how": m[2]}
        if self.custom_three():
            return {"miss": three[0], "hit": three[1], "out": three[2], "src": "custom", "key": "", "how": ""}
        m = match_price(model, BUILTIN_PRICES) if model else None
        if m:
            return {"miss": m[1][0], "hit": m[1][1], "out": m[1][2], "src": "builtin", "key": m[0], "how": m[2]}
        return {"miss": three[0], "hit": three[1], "out": three[2], "src": "fallback" if model else "unknown", "key": "", "how": ""}

    @staticmethod
    def peak_applies(model=None, api_base=None):
        """峰谷价乘不乘在这次调用上：只乘 DeepSeek 官方接口（api_base 含 deepseek.com）；不知道走的哪个接口时，
        模型也不知道 / 是 DeepSeek → 照旧乘（老写法不变），知道是别家的模型 → 不乘"""
        if str(api_base or "").strip():
            return is_deepseek_api(api_base)
        m = norm_model(model)
        return (not m) or ("deepseek" in m)

    def power(self, kind):
        """这个场合的次方；不认识的场合按 1 算"""
        return self.cfg.get("power_" + str(kind), 1.0) if kind in KINDS else 1.0

    # ───────── 曲线 ─────────
    def curve(self, u, half=None, shape=None, floor=None):
        """回复意愿 0~1"""
        half = self.cfg["half_usd"] if half is None else float(half)
        shape = self.cfg["shape"] if shape is None else float(shape)
        floor = self.cfg["floor"] if floor is None else float(floor)
        u = max(0.0, float(u))
        if half <= 0:
            return 1.0
        try:
            x = (u / half) ** shape
        except OverflowError:
            x = math.inf
        return floor + (1.0 - floor) / (1.0 + x)

    # ───────── 峰谷价 ─────────
    def is_peak(self, t=None):
        """这个时刻是不是 DeepSeek 的高峰（UTC 工作日的那几个钟点；节假日除外）"""
        if not self.cfg["peak_enable"]:
            return False
        g = time.gmtime(time.time() if t is None else t)
        if g.tm_wday > 4 or time.strftime("%Y-%m-%d", g) in self.cfg["peak_free_days"]:
            return False
        h = g.tm_hour + g.tm_min / 60 + g.tm_sec / 3600
        return any(a <= h < b for a, b in self._peak)

    def peak_text(self, t=None):
        t = time.time() if t is None else t
        if not self.is_peak(t):
            return "空闲时段（原价）"
        g = time.gmtime(t)
        h = g.tm_hour + g.tm_min / 60 + g.tm_sec / 3600
        end = next((b for a, b in self._peak if a <= h < b), h)
        return f"高峰时段（价格 ×{self.cfg['peak_mult']:g}，UTC {_hm(end)} 结束）"

    # ───────── 记账 ─────────
    def cost(self, miss, hit, out, t=None, model=None, api_base=None):
        """→ (没命中$, 命中$, 输出$)。model / api_base（B11，可选）：按这个模型的价、峰谷价只乘 DeepSeek 官方接口；不传跟以前一样"""
        m = self.cfg["peak_mult"] if self.is_peak(t) and self.peak_applies(model, api_base) else 1.0
        pr = self.price_of(model)
        return (
            miss * pr["miss"] / 1e6 * m,
            hit * pr["hit"] / 1e6 * m,
            out * pr["out"] / 1e6 * m,
        )

    def record(self, miss, hit, out, t=None, calls=1, *, model=None, api_base=None, purpose=None, kind=None,
               scopes=None, flavor=None):
        """记一次（或一轮）调用 → 花了多少美元。分钟流水的格式不变；B11 多的几个都是可选的：
        model / api_base 按哪个模型的价、峰谷价乘不乘；purpose 用途（reply / judge / tail / line / rescue / other，不传 = reply）；
        kind 主回复的场合；scopes [(g / u, 打过码的 key, 显示用的 dict)] 按群 / 按人记；flavor 用量是哪家的写法（usage_flavor）"""
        t = time.time() if t is None else t
        miss, hit, out = _int(miss), _int(hit), _int(out)
        if not (miss or hit or out or calls):
            return 0.0
        um, uh, uo = self.cost(miss, hit, out, t, model=model, api_base=api_base)
        vals = (um, uh, uo, miss, hit, out, calls)
        b = self.ledger.setdefault(int(t // 60), [0.0] * SLOTS)
        for i, v in enumerate(vals):
            b[i] += v
        usd = um + uh + uo
        self._roll(t, vals, usd, purpose, kind, scopes)
        self._note_model(t, model, api_base, usd, miss + hit + out, calls, flavor)
        self.trim(t)
        return usd

    def _row(self, day):
        r = self.days.get(day)
        if not isinstance(r, dict):
            r = self.days[day] = {"s": [0.0] * SLOTS, "p": {}, "k": {}}
        return r

    def _roll(self, t, vals, usd, purpose, kind, scopes):
        """按天的那一行：总数、用途、场合、按群 / 按人；最近 24 小时按群 / 按人每小时一份"""
        r = self._row(self._day(t))
        for i, v in enumerate(vals):
            r["s"][i] += v
        p = "reply" if purpose is None else (purpose if purpose in PURPOSES else "other")
        calls = vals[6]
        _add(r["p"], p, usd, calls)
        if p == "reply" and kind:
            _add(r["k"], str(kind)[:12], usd, calls)
        for sc in scopes or ():
            try:
                typ, key = str(sc[0]), str(sc[1] or "")
                show = sc[2] if len(sc) > 2 and isinstance(sc[2], dict) else {}
            except (TypeError, IndexError):
                continue
            if typ not in SCOPE_TYPES or not key:
                continue
            _add(r.setdefault(typ, {}), key, usd, calls)
            w = self.who.get(key)
            if not isinstance(w, dict):
                w = self.who[key] = {"t": typ, "s": {}, "h": {}}
            if show:  # （复查 N11）显示用的字典合并：这次没给 / 给了空值的不盖掉以前记的
                s = dict(w.get("s") or {}) if isinstance(w.get("s"), dict) else {}
                s.update({str(a): str(b)[:30] for a, b in show.items() if b not in (None, "")})
                w["s"] = s
            _add(w["h"], int(t // 3600), usd, calls)
            w["last"] = t

    def _note_model(self, t, model, api_base, usd, tok, calls, flavor):
        """最近 24 小时用到的模型：调了几次、花了多少、按什么价算的、走的哪个接口、峰谷价乘了几次、DeepSeek 写法的用量见过几次"""
        name = str(model or "").strip()[:60]
        if not name:
            return
        e = self.models.get(name)
        if not isinstance(e, dict):
            e = self.models[name] = {"n": 0, "usd": 0.0, "tok": 0, "peak": 0, "ds": 0}
        pr = self.price_of(name)
        e.update(src=pr["src"], key=pr["key"], last=t)
        base = str(api_base or "").strip()
        e["api"] = ("deepseek" if is_deepseek_api(base) else "other") if base else ""
        e["n"] = int(e.get("n") or 0) + int(calls or 0)
        e["usd"] = float(e.get("usd") or 0.0) + usd
        e["tok"] = int(e.get("tok") or 0) + int(tok)
        if self.is_peak(t) and self.peak_applies(name, api_base):
            e["peak"] = int(e.get("peak") or 0) + 1
        if flavor == "deepseek":
            e["ds"] = int(e.get("ds") or 0) + 1

    def note_req(self, sp_changed=False, cut=False, now=None):
        """（alive-budget-09）回话请求的最后一步看到的：这一轮人设（system prompt）跟上一轮不一样 / 对话记录少了一大截 → 记进今天那一行"""
        now = time.time() if now is None else now
        r = self._row(self._day(now))
        q = r.setdefault("req", {"n": 0, "sp": 0, "cut": 0})
        q["n"] = int(q.get("n") or 0) + 1
        q["sp"] = int(q.get("sp") or 0) + (1 if sp_changed else 0)
        q["cut"] = int(q.get("cut") or 0) + (1 if cut else 0)
        return q

    def keep_hours(self):
        return max(24.0, self.cfg["window_hours"])

    def trim(self, now=None):
        """流水只留统计窗口（至少 24 小时）里的；过期的火力全开 / 重新算 / 跳过记录也清掉。
        （B11）超过 24 小时的分钟流水压成小时（「重新算」的那个小时留着分钟，减法要用）；按天的账留 90 天，
        按群 / 按人的只留今天 + 昨天；最近 24 小时的模型 / 按群按人每分钟最多理一次"""
        now = time.time() if now is None else now
        cut = int((now - self.keep_hours() * 3600) // 60)
        for m in [m for m in self.ledger if m < cut]:
            del self.ledger[m]
        if self.full and not self.full_state(now)["on"]:
            self.full = None
        if self.reset and not self.reset_state(now):
            self.reset = None
        fold = int((now - MINUTE_HOURS * 3600) // 60)
        r = self.reset_state(now)
        rh = int(r["ts"] // 3600) if r else None
        for m in [m for m in self.ledger if m < fold and m // 60 != rh]:
            hb = self.hours.setdefault(m // 60, [0.0] * SLOTS)
            for i, v in enumerate(self.ledger.pop(m)):
                hb[i] += v
        start = now - self.keep_hours() * 3600
        for h in [h for h in self.hours if (h + 1) * 3600 <= start]:
            del self.hours[h]
        sw = self.cfg["skip_window_min"] * 60
        today = self._day(now)
        for k in list(self.skips):
            s = self.skips[k]
            s["ts"] = [x for x in s.get("ts") or [] if now - x < sw]
            if s.get("day") != today:
                s["day"], s["n"] = today, 0
            if not s["ts"] and not s.get("n"):
                del self.skips[k]
        if len(self.skips) > MAX_SKIP_PEOPLE:
            for k in sorted(self.skips, key=lambda k: self.skips[k].get("last") or 0)[
                : len(self.skips) - MAX_SKIP_PEOPLE
            ]:
                del self.skips[k]
        if abs(now - self._pruned) >= 60:
            self._pruned = now
            self._prune(now)

    def _prune(self, now):
        """按天的账留 90 天、按群 / 按人的只留今天 + 昨天；最近 24 小时的模型、按群按人每小时那一份"""
        for d in sorted(self.days)[:-KEEP_DAYS]:
            del self.days[d]
        keep = {self._day(now), self._day(now - 86400)}
        for d, row in self.days.items():
            if d not in keep:
                for typ in SCOPE_TYPES:
                    row.pop(typ, None)
            else:
                for typ in SCOPE_TYPES:
                    sc = row.get(typ)
                    if isinstance(sc, dict) and len(sc) > MAX_SCOPES:
                        row[typ] = dict(sorted(sc.items(), key=lambda kv: -kv[1][0])[:MAX_SCOPES])
        h0 = int(now // 3600) - 23
        for k in list(self.who):
            w = self.who[k]
            w["h"] = {h: v for h, v in (w.get("h") or {}).items() if h >= h0}
            if not w["h"]:
                del self.who[k]
        if len(self.who) > MAX_SCOPES:
            spent = {k: sum(v[0] for v in w["h"].values()) for k, w in self.who.items()}
            for k in sorted(spent, key=lambda k: spent[k])[: len(self.who) - MAX_SCOPES]:
                del self.who[k]
        old = now - 24 * 3600
        for k in [k for k, e in self.models.items() if float(e.get("last") or 0) < old]:
            del self.models[k]
        if len(self.models) > MAX_MODELS:
            for k in sorted(self.models, key=lambda k: float(self.models[k].get("last") or 0))[: len(self.models) - MAX_MODELS]:
                del self.models[k]

    def sums(self, now=None, hours=None, honor_reset=True):
        """最近 hours 小时（默认统计窗口）的流水加起来：[没命中$, 命中$, 输出$, 没命中tok, 命中tok, 输出tok, 次数]
        honor_reset：点过「重新算」就只算点了以后的（点的那一分钟减掉点的时候已经花了的）。
        （B11）压成小时的那几格：整个小时都在窗口里就全算，窗口的开头落在这一小时中间就按比例算"""
        now = time.time() if now is None else now
        start = now - float(hours or self.cfg["window_hours"]) * 3600
        r = self.reset_state(now) if honor_reset else None
        rm = int(r["ts"] // 60) if r else None
        tot = [0.0] * SLOTS
        for m, b in self.ledger.items():
            if (m + 1) * 60 <= start:
                continue
            if r:
                if m < rm:
                    continue
                if m == rm:
                    b = [max(0.0, x - y) for x, y in zip(b, r["base"])]
            for i in range(SLOTS):
                tot[i] += b[i]
        for h, b in self.hours.items():
            h0, h1 = h * 3600, (h + 1) * 3600
            if h1 <= start or (r and h1 <= r["ts"]):
                continue
            frac = 1.0 if h0 >= start else (h1 - start) / 3600.0
            for i in range(SLOTS):
                tot[i] += b[i] * frac
        return tot

    def spent(self, now=None):
        """曲线用的花费（美元）：统计窗口里的；点过「重新算」只算之后的"""
        s = self.sums(now)
        return s[0] + s[1] + s[2]

    def hourly(self, now=None, hours=24):
        """最近 hours 个小时每小时花了多少（老 → 新；不管「重新算」）"""
        return [x[0] for x in self._per_hour(now, hours)]

    def _per_hour(self, now=None, hours=24):
        """最近 hours 个小时每小时的 [$, 没命中 tok, 命中 tok]（老 → 新；分钟流水 + 压成小时的那几格）"""
        now = time.time() if now is None else now
        top = int(now // 3600)
        n = int(hours)
        out = [[0.0, 0.0, 0.0] for _ in range(n)]
        for m, b in self.ledger.items():
            i = n - 1 - (top - m * 60 // 3600)
            if 0 <= i < n:
                out[i][0] += b[0] + b[1] + b[2]
                out[i][1] += b[3]
                out[i][2] += b[4]
        for h, b in self.hours.items():
            i = n - 1 - (top - h)
            if 0 <= i < n:
                out[i][0] += b[0] + b[1] + b[2]
                out[i][1] += b[3]
                out[i][2] += b[4]
        return out

    # ───────── B11：缓存命中率（alive-budget-09）─────────
    def hit_rate(self, now=None, hours=24):
        """最近 hours 小时输入里命中缓存的比例；这段时间没有输入 → None"""
        s = self.sums(now, hours=hours, honor_reset=False)
        tot = s[3] + s[4]
        return (s[4] / tot) if tot > 0 else None

    def hit_hourly(self, now=None, hours=24):
        """最近 hours 个小时每小时的命中率（老 → 新；那一小时没有输入 → None）"""
        return [(h / (m + h)) if m + h > 0 else None for _, m, h in self._per_hour(now, hours)]

    def hit_low(self, now=None, hours=6, low=LOW_HIT, min_tok=20000, min_hours=3):
        """命中率持续偏低 → {"rate", "best", "hours"}；不低、量太少、这家根本不报命中数 → None。
        「持续」= 最近 hours 小时里至少 min_hours 个小时有输入、加起来至少 min_tok 个输入 token、合起来的命中率低于 low；
        这一天里命中过（或者认得出是 DeepSeek 的用量写法：它一定报命中数）才算数，免得不报命中数的接口天天报低"""
        rows = self._per_hour(now, 24)
        recent = [(m, h) for _, m, h in rows[-int(hours):] if m + h > 0]
        tot = sum(m + h for m, h in recent)
        if len(recent) < min_hours or tot < min_tok:
            return None
        rate = sum(h for _, h in recent) / tot
        if rate >= low:
            return None
        seen = any(h > 0 for _, _, h in rows) or any(int(e.get("ds") or 0) for e in self.models.values())
        if not seen:
            return None
        rates = [h / (m + h) for _, m, h in rows if m + h >= 2000]
        return {"rate": rate, "best": max(rates + [rate]), "hours": len(recent)}

    # ───────── B11：按群 / 按人（alive-C4）─────────
    def scope_spent(self, typ, key, now=None):
        """这个群 / 这个人今天花了多少美元"""
        now = time.time() if now is None else now
        row = self.days.get(self._day(now)) or {}
        e = (row.get(typ) or {}).get(str(key or ""))
        return float(e[0]) if e else 0.0

    def over_cap(self, kind, scopes=None, now=None):
        """超了每日上限 → 原因；没超 / 没设上限 / 不是它自己想说的场合 → ""。scopes：[(g / u, key)]"""
        if kind not in CAP_KINDS or not scopes:
            return ""
        for sc in scopes:
            try:
                typ, key = str(sc[0]), str(sc[1] or "")
            except (TypeError, IndexError):
                continue
            lim = self.cfg.get("group_daily_usd" if typ == "g" else "user_daily_usd" if typ == "u" else "", 0.0) or 0.0
            if lim > 0 and key:
                sp = self.scope_spent(typ, key, now)
                if sp >= lim:
                    who = "这个群" if typ == "g" else "这个人"
                    return (f"{who}今天花了 {self.fmt(sp)}（每日上限 {self.fmt(lim)}）："
                            "它自己接话 / 插话 / 冒泡先不说，有人找它照回")
        return ""

    def top_scopes(self, typ, now=None, n=10):
        """最近 24 小时花得最多的群 / 人 → [{"key", "s": 显示用的, "usd", "calls"}]"""
        now = time.time() if now is None else now
        h0 = int(now // 3600) - 23
        out = []
        for k, w in self.who.items():
            if w.get("t") != typ:
                continue
            hs = [v for h, v in (w.get("h") or {}).items() if h >= h0]
            usd = sum(v[0] for v in hs)
            if usd > 0 or hs:
                out.append({"key": k, "s": dict(w.get("s") or {}), "usd": usd, "calls": int(sum(v[1] for v in hs))})
        out.sort(key=lambda x: (-x["usd"], -x["calls"]))
        return out[: int(n)]

    # ───────── 火力全开 ─────────
    def set_full(self, hours, by="", now=None):
        """hours > 0：开这么多小时；< 0：一直开；0：关"""
        now = time.time() if now is None else now
        h = _f(hours, 0.0)
        self.full = (
            None
            if h == 0
            else {
                "until": -1 if h < 0 else now + h * 3600,
                "since": now,
                "by": str(by)[:20],
            }
        )
        return self.full_state(now)

    def full_state(self, now=None):
        now = time.time() if now is None else now
        f = self.full or {}
        until = _f(f.get("until"), 0.0)
        on = until < 0 or until > now
        return {
            "on": on,
            "until": until if on else 0,
            "since": _f(f.get("since"), 0.0) if on else 0,
            "left": (-1 if until < 0 else int(until - now)) if on else 0,
            "by": (f.get("by") or "") if on else "",
        }

    @staticmethod
    def full_text(st):
        if not st["on"]:
            return "没开"
        if st["left"] < 0:
            return "一直开着（要手动关）"
        m = max(1, int(st["left"]) // 60)
        return f"还剩 {m // 60} 小时 {m % 60} 分钟" if m >= 60 else f"还剩 {m} 分钟"

    # ───────── 重新算 ─────────
    def reset_now(self, by="", now=None):
        now = time.time() if now is None else now
        self.reset = {
            "ts": now,
            "base": list(self.ledger.get(int(now // 60), [0.0] * SLOTS)),
            "by": str(by)[:20],
        }
        return self.reset_state(now)

    def reset_clear(self):
        self.reset = None

    def reset_state(self, now=None):
        """点过「重新算」而且还在统计窗口里 → {"ts", "base", "by"}；否则 None"""
        r = self.reset or {}
        ts = _f(r.get("ts"), 0.0)
        now = time.time() if now is None else now
        if ts <= 0 or now - ts > self.cfg["window_hours"] * 3600:
            return None
        base = (
            r.get("base")
            if isinstance(r.get("base"), list) and len(r.get("base")) == SLOTS
            else [0.0] * SLOTS
        )
        return {"ts": ts, "base": [_f(x, 0.0) for x in base], "by": r.get("by") or ""}

    # ───────── 掷骰子 ─────────
    def probs(self, now=None):
        w = self.curve(self.spent(now))
        return {k: w ** self.power(k) for k in KINDS}

    @staticmethod
    def _daykey(t):
        return time.strftime("%Y-%m-%d", time.localtime(t))

    def today(self, now=None):
        now = time.time() if now is None else now
        day = self._day(now)
        if self.day.get("day") != day:
            self.day = {"day": day, "pass": {}, "skip": {}, "admin": 0, "full": 0}
        return self.day

    def decide(
        self, kind, conv="", uid="", name="", admin=False, now=None, roll=None, where="", scopes=None
    ):
        """这次回不回 → {"ok", "why", "p", "w", "u", "kind", "boost", "roll", "by"}
        by：admin（管理员 / 不限的人）、off（没开）、full（火力全开）、sought（有人找它，v0.4.3）、
        cap（B11：这个群 / 这个人今天超了每日上限，只压接话 / 插话 / 冒泡）、roll（掷的）。
        scopes（B11，可选）：[(g / u, 打过码的 key)]，查每日上限用；不传 = 不查（跟以前一样）"""
        now = time.time() if now is None else now
        uid = str(uid or "")
        kind = str(kind or "chat")
        self.trim(now)
        day = self.today(now)
        d = {
            "kind": kind,
            "p": 1.0,
            "w": 1.0,
            "u": 0.0,
            "boost": 0,
            "roll": None,
            "ok": True,
            "by": "roll",
            "why": "",
        }
        if admin or (uid and uid in self.cfg["free_users"]):
            d.update(by="admin", why="管理员 / 不限的人：不掷")
            day["admin"] = day.get("admin", 0) + 1
        elif not self.cfg["enable"]:
            d.update(by="off", why="省 token 没开：不掷")
        elif self.full_state(now)["on"]:
            d.update(by="full", why="火力全开：不掷")
            day["full"] = day.get("full", 0) + 1
        elif self.cfg["never_skip_sought"] and kind in SOUGHT_KINDS:
            d.update(by="sought", why=f"有人找它（{KIND_NAME.get(kind, kind)}）：不掷，一定回")
        key = f"{conv}|{uid}"
        if d["by"] != "roll":
            day["pass"][kind] = day["pass"].get(kind, 0) + 1
            if key in self.skips:  # 回了就清零
                self.skips[key]["ts"] = []
            self._note(d, now, name or uid, where)
            return d
        cap = self.over_cap(kind, scopes, now)
        if cap:  # （B11 alive-C4）这个群 / 这个人今天超了：它自己想说的这几种不说，不掷、也不算「被跳过」（不开方）
            d.update(ok=False, by="cap", p=0.0, why=cap)
            day["skip"][kind] = day["skip"].get(kind, 0) + 1
            row = self._row(self._day(now))
            row["cap"] = int(row.get("cap") or 0) + 1
            self._note(d, now, name or uid, where)
            return d
        u = self.spent(now)
        w = self.curve(u)
        p = w ** self.power(kind)
        n = (
            len(self.skips.get(key, {}).get("ts") or [])
            if uid and self.cfg["skip_window_min"] > 0
            else 0
        )
        if n and kind in BOOST_KINDS:
            p = p ** (0.5**n)
            d["boost"] = n
        roll = self.rng.random() if roll is None else float(roll)
        ok = roll < p
        win = self.cfg["window_hours"]
        d.update(
            p=p,
            w=w,
            u=u,
            roll=roll,
            ok=ok,
            why=(
                f"最近{win:g}小时花了 {self.fmt(u)}"
                + ("（重新算过）" if self.reset_state(now) else "")
                + f" · 意愿 {w:.0%} · {KIND_NAME.get(kind, kind)} {p:.0%}"
                + (f"（被跳过 {n} 次，开了 {n} 次平方根）" if d["boost"] else "")
                + f" · 掷出 {roll:.2f}"
            ),
        )
        if ok:
            day["pass"][kind] = day["pass"].get(kind, 0) + 1
            if key in self.skips:
                self.skips[key]["ts"] = []
        else:
            day["skip"][kind] = day["skip"].get(kind, 0) + 1
            if uid:
                s = self.skips.setdefault(
                    key, {"ts": [], "day": self._day(now), "n": 0}
                )
                s["ts"] = (s.get("ts") or []) + [now]
                s.update(
                    name=str(name or uid)[:30],
                    where=str(where)[:40],
                    last=now,
                    n=int(s.get("n") or 0) + 1,
                )
        self._note(d, now, name or uid, where)
        return d

    def _note(self, d, now, who, where):
        self.recent.append(
            {
                "t": int(now),
                "kind": d["kind"],
                "ok": d["ok"],
                "by": d["by"],
                "p": round(d["p"], 4),
                "roll": None if d["roll"] is None else round(d["roll"], 3),
                "who": str(who)[:30],
                "where": str(where)[:40],
                "boost": d["boost"],
            }
        )
        del self.recent[:-MAX_RECENT]

    # ───────── 给面板 / 指令看 ─────────
    def snapshot(self, now=None):
        now = time.time() if now is None else now
        self.trim(now)
        s = self.sums(now)
        s_all = self.sums(now, honor_reset=False)
        u = s[0] + s[1] + s[2]
        w = self.curve(u)
        r = self.reset_state(now)
        c = self.cfg
        return {
            "enable": c["enable"],
            "window_hours": c["window_hours"],
            "spent": u,
            "spent_all": s_all[0] + s_all[1] + s_all[2],
            "parts": {
                "miss": {"usd": s_all[0], "tok": int(s_all[3])},
                "hit": {"usd": s_all[1], "tok": int(s_all[4])},
                "out": {"usd": s_all[2], "tok": int(s_all[5])},
                "calls": int(s_all[6]),
            },
            "will": w,
            "probs": {k: w ** self.power(k) for k in KINDS},
            "powers": {k: self.power(k) for k in KINDS},
            "kind_names": dict(KIND_NAME),
            "half_usd": c["half_usd"],
            "shape": c["shape"],
            "floor": c["floor"],
            "full": self.full_state(now),
            "full_text": self.full_text(self.full_state(now)),
            "full_default_hours": c["full_default_hours"],
            "reset": {"ts": r["ts"], "by": r["by"]} if r else None,
            "today": dict(self.today(now)),
            "peak": {
                "now": self.is_peak(now),
                "text": self.peak_text(now),
                "enable": c["peak_enable"],
                "mult": c["peak_mult"],
                "hours": [f"{_hm(a)}-{_hm(b)}" for a, b in self._peak],
            },
            "prices": {
                "miss": c["price_miss"],
                "hit": c["price_hit"],
                "out": c["price_out"],
            },
            "hourly": [round(x, 9) for x in self.hourly(now)],
            "skips": sorted(
                (
                    {
                        "who": v.get("name") or k.split("|")[-1],
                        "where": v.get("where") or "",
                        "today": v.get("n") or 0,
                        "streak": len(v.get("ts") or []),
                        "last": int(v.get("last") or 0),
                    }
                    for k, v in self.skips.items()
                ),
                key=lambda x: -x["last"],
            )[:30],
            "recent": list(reversed(self.recent))[:30],
            "report": self.report(now),  # （B11）按天 / 用途 / 命中率 / 模型 / 按群按人 / 建议（金额都是美元）
        }

    # ───────── B11：按天 / 用途 / 命中率 / 模型 / 按群按人（面板、指令、体检用；金额都是美元）─────────
    def _usd_of(self, day):
        row = self.days.get(day) or {}
        s = row.get("s") or [0.0] * SLOTS
        return float(s[0] + s[1] + s[2]), int(s[6])

    def report(self, now=None):
        now = time.time() if now is None else now
        today, yday = self._day(now), self._day(now - 86400)
        month = today[:7]
        last_month = _month_before(month)
        row = self.days.get(today) or {}
        tu, tc = self._usd_of(today)
        yu, yc = self._usd_of(yday)
        def by_purpose(d_):
            ps = (self.days.get(d_) or {}).get("p") or {}
            return {p: [float((ps.get(p) or [0.0, 0])[0]), int((ps.get(p) or [0.0, 0])[1])] for p in PURPOSES}

        purposes = {"today": by_purpose(today), "yesterday": by_purpose(yday)}
        mine = sum(purposes["today"][p][0] for p in SELF_PURPOSES)
        seen, days = set(), []
        for i in range(30):
            d_ = self._day(now - i * 86400)
            if d_ in seen:
                continue
            seen.add(d_)
            u_, c_ = self._usd_of(d_)
            days.append({"day": d_, "usd": u_, "calls": c_})
        days.reverse()
        mon = sum(self._usd_of(d_)[0] for d_ in self.days if d_.startswith(month))
        lmon = sum(self._usd_of(d_)[0] for d_ in self.days if last_month and d_.startswith(last_month))
        models = []
        for name, e in self.models.items():
            pr = self.price_of(name)
            models.append({
                "model": name, "src": pr["src"], "src_text": PRICE_SRC.get(pr["src"], pr["src"]), "key": pr["key"],
                "how": pr["how"], "price": [pr["miss"], pr["hit"], pr["out"]], "calls": int(e.get("n") or 0),
                "usd": float(e.get("usd") or 0.0), "tok": int(e.get("tok") or 0), "api": str(e.get("api") or ""),
                "peak": int(e.get("peak") or 0), "ds": int(e.get("ds") or 0), "last": int(float(e.get("last") or 0)),
            })
        models.sort(key=lambda x: (-x["usd"], -x["calls"]))
        rate24 = self.hit_rate(now, 24)
        caps = {"g": self.cfg["group_daily_usd"], "u": self.cfg["user_daily_usd"]}
        over = {
            typ: sum(1 for e in (row.get(typ) or {}).values() if caps[typ] > 0 and float(e[0]) >= caps[typ])
            for typ in SCOPE_TYPES
        }
        q = row.get("req") or {}
        return {
            "day": today,
            "today": {"usd": tu, "calls": tc},
            "yesterday": {"usd": yu, "calls": yc},
            "month": {"label": month, "usd": mon, "last_label": last_month, "last_usd": lmon},
            "days": days,
            "purposes": purposes,
            "purpose_names": dict(PURPOSE_NAME),
            "self_today": {"usd": mine, "share": (mine / tu) if tu > 0 else 0.0},
            "kinds_today": {k: [float(v[0]), int(v[1])] for k, v in (row.get("k") or {}).items()},
            "cap_today": int(row.get("cap") or 0),
            "hit": {"rate24": rate24, "hourly": self.hit_hourly(now, 24), "low": self.hit_low(now)},
            "req_today": {"n": int(q.get("n") or 0), "sp": int(q.get("sp") or 0), "cut": int(q.get("cut") or 0)},
            "models": models[:20],
            "price": {
                "date": PRICE_DATE, "note": PRICE_NOTE, "custom": self.custom_three(),
                "user": [k for k, _ in self._user_prices], "bad": list(self._bad_prices),
            },
            "top": {typ: self.top_scopes(typ, now) for typ in SCOPE_TYPES},
            "caps": caps,
            "over_today": over,
            "currency": {"code": self.cfg["currency"], "rate": self.cfg["fx_rate"]},
            "advice": self.advice(now),
        }

    def advice(self, now=None):
        """给体检（B12）的几条建议（统一做法三.2 的结构；只读、纯函数）：
        有模型没定价（按兜底价算的）/ 峰谷价开着但最近没走 DeepSeek 官方接口 / 缓存命中率持续偏低"""
        now = time.time() if now is None else now
        out = []
        where = "本插件配置 → 省 token →「{}」（先打开「显示高级项」）"
        recent = [(k, e) for k, e in self.models.items() if now - float(e.get("last") or 0) < 24 * 3600]
        unpriced = [k for k, _ in recent if self.price_of(k)["src"] == "fallback"]
        if unpriced:
            out.append({
                "id": "budget.unpriced", "group": "省 token", "status": "warn", "scope": "global",
                "title": "有模型没定价：按兜底价（默认是 DeepSeek 的价）算的",
                "now": "最近 24 小时：" + "、".join(x[:30] for x in unpriced[:5]),
                "why": "花费算不准：贵的模型花得快却显得便宜（该少说的时候不少说），便宜的反过来",
                "fix": "在「按模型的价格」里加一行「模型名 = 输入,命中,输出」（美元 / 百万 token，看服务商的价格页）",
                "where": where.format("按模型的价格"), "ref": "plugin:budget.model_prices",
            })
        if self.cfg["peak_enable"] and recent and not any(
            e.get("api") == "deepseek" or (not e.get("api") and "deepseek" in norm_model(k)) for k, e in recent
        ):
            out.append({
                "id": "budget.peak_unused", "group": "省 token", "status": "warn", "scope": "global",
                "title": "峰谷价开着，但最近没有走 DeepSeek 官方接口的调用",
                "now": "峰谷价只乘 DeepSeek 官方接口（api.deepseek.com）的调用：最近 24 小时用到的模型都没走它，所以都没乘",
                "why": "开着不碍事；你用的不是 DeepSeek 官方接口的话可以关掉，省得看着糊涂",
                "fix": "关掉「DeepSeek 峰谷价」", "where": where.format("DeepSeek 峰谷价：高峰时段价格翻倍"),
                "ref": "plugin:budget.peak_enable",
            })
        low = self.hit_low(now)
        if low:
            q = (self.days.get(self._day(now)) or {}).get("req") or {}
            seen = ""
            if int(q.get("n") or 0):
                seen = (f"；今天看到的 {int(q.get('n') or 0)} 轮里，人设（system prompt）跟上一轮不一样 {int(q.get('sp') or 0)} 轮、"
                        f"对话记录比上一轮少了一大截 {int(q.get('cut') or 0)} 轮")
            out.append({
                "id": "budget.cache_low", "group": "省 token", "status": "warn", "scope": "global",
                "title": "缓存命中率偏低",
                "now": f"最近 {low['hours']} 小时命中 {low['rate']:.0%}（这一天里最高 {low['best']:.0%}）{seen}",
                "why": "命中缓存的输入便宜几十倍：命中率掉下来，同样的聊天账单会翻几倍",
                "fix": ("常见原因：别的插件每轮往人设（system prompt）里塞会变的东西（时间、记忆、好感度）；"
                        "AstrBot 截断 / 压缩了对话；刚换了人设或模型。前两种去对应的插件 / AstrBot 配置里改"),
                "where": "别的插件的配置 / AstrBot 配置 → 对话（最多携带对话轮数、上下文压缩）", "ref": "",
            })
        return out

    def report_lines(self, now=None, fmt=None, cnt=None):
        """（B11）/省token 多的几行：今天的钱花在哪、活人感自己花了多少、今天 / 昨天 / 本月、缓存命中率、用到的模型、每日上限"""
        fmt = fmt or self.fmt
        cnt = cnt or (lambda n: str(int(n)))
        r = self.report(now)
        ps = r["purposes"]["today"]
        st = r["self_today"]
        lines = [
            f"今天的钱花在哪：主回复 {fmt(ps['reply'][0])} · 活人感自己 {fmt(st['usd'])} · 别的插件交来的 {fmt(ps['other'][0])}",
            f"活人感自己今天花了 {fmt(st['usd'])}（占 {st['share']:.0%}："
            + " · ".join(f"{PURPOSE_NAME[p]} {cnt(ps[p][1])} 次" for p in SELF_PURPOSES) + "）",
        ]
        m = r["month"]
        lines.append(
            f"今天 {fmt(r['today']['usd'])} · 昨天 {fmt(r['yesterday']['usd'])} · 本月 {fmt(m['usd'])}"
            + (f" · 上月 {fmt(m['last_usd'])}" if m["last_usd"] > 0 else "")
        )
        h = r["hit"]
        if h["rate24"] is None:
            lines.append("缓存命中率：最近 24 小时还没有输入")
        else:
            lines.append(
                f"缓存命中率：最近 24 小时 {h['rate24']:.0%}"
                + (f"（最近 {h['low']['hours']} 小时只有 {h['low']['rate']:.0%}，偏低：面板「省 token」看原因）" if h["low"] else "")
            )
        if r["models"]:
            lines.append(
                "用到的模型："
                + " · ".join(
                    f"{x['model'][:30]}（{x['src_text']}" + (f"：{x['key']}" if x["src"] in ("builtin", "user") and x["key"] else "") + "）"
                    for x in r["models"][:3]
                )
            )
        caps, over = r["caps"], r["over_today"]
        if caps["g"] > 0 or caps["u"] > 0:
            lines.append(
                f"每日上限：每个群 {fmt(caps['g']) if caps['g'] > 0 else '不限'} · 每个人 {fmt(caps['u']) if caps['u'] > 0 else '不限'}；"
                f"今天超了 {cnt(over['g'])} 个群、{cnt(over['u'])} 个人（只压它自己接话 / 插话 / 冒泡，有人找它照回）"
            )
        return lines

    def status_text(self, now=None, fmt=None, cnt=None, calls_word="回话"):
        """给指令回的一段话。fmt（B11）：金额的说法（默认「$」）；cnt：次数的说法；calls_word：「N 次 X」里的 X"""
        fmt = fmt or money
        cnt = cnt or (lambda n: str(int(n)))
        st = self.snapshot(now)
        p, t = st["parts"], st["today"]
        kinds = " · ".join(f"{KIND_NAME[k]} {st['probs'][k]:.0%}" for k in KINDS)
        npass, nskip = sum(t["pass"].values()), sum(t["skip"].values())
        lines = [
            f"最近 {st['window_hours']:g} 小时花了 {fmt(st['spent_all'])}"
            f"（输入 {fmt(p['miss']['usd'])} · 缓存 {fmt(p['hit']['usd'])} · 输出 {fmt(p['out']['usd'])}，{cnt(p['calls'])} 次{calls_word}）"
        ]
        if st["reset"]:
            lines.append(
                f"重新算过：从 {time.strftime('%m-%d %H:%M', time.localtime(st['reset']['ts']))} 起算 {fmt(st['spent'])}"
            )
        lines.append(f"回复意愿 {st['will']:.0%}：{kinds}")
        lines.append(
            f"火力全开：{st['full_text']}"
            + ("" if st["enable"] else "（省 token 没开：只记账不拦）")
        )
        lines.append(f"今天：回了 {npass} 次 · 跳过 {nskip} 次")
        lines.append(
            f"现在是{st['peak']['text']}" if st["peak"]["enable"] else "峰谷价：关了"
        )
        return "\n".join(lines)

    # ───────── 存档 ─────────
    def dump(self):
        """存档（格式只加不改：B11 多了 hours / days / who / models，老版本读到会跳过）"""
        return {
            "v": 1,
            "ledger": [
                [m] + [round(x, 9) for x in b] for m, b in sorted(self.ledger.items())
            ],
            "hours": [[h] + [round(x, 9) for x in b] for h, b in sorted(self.hours.items())],
            "days": self.days,
            "who": {k: {"t": w.get("t"), "s": w.get("s") or {}, "h": [[h] + list(v) for h, v in sorted((w.get("h") or {}).items())],
                        "last": w.get("last")} for k, w in self.who.items()},
            "models": self.models,
            "full": self.full,
            "reset": self.reset,
            "day": self.day,
            "skips": self.skips,
            "recent": self.recent,
        }

    @staticmethod
    def _pair(v):
        """存档里的 [$, 次] → [浮点, 整数]；坏的 → None"""
        if not isinstance(v, (list, tuple)) or len(v) != 2:
            return None
        usd = _f(v[0], None)
        return None if usd is None else [usd, _int(v[1])]

    def _load_b11(self, d):
        """（B11）按小时 / 按天 / 按群按人 / 模型：读得出来的读进来，坏的跳过（老存档没有就从零开始）"""
        for row in d.get("hours") or []:
            try:
                if isinstance(row, list) and len(row) == SLOTS + 1:
                    self.hours[int(row[0])] = [_f(x, 0.0) for x in row[1:]]
            except (TypeError, ValueError):
                continue
        days = d.get("days")
        if isinstance(days, dict):
            for day, r in days.items():
                if not isinstance(r, dict) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day)):
                    continue
                s = r.get("s")
                row = {"s": [_f(x, 0.0) for x in s] if isinstance(s, list) and len(s) == SLOTS else [0.0] * SLOTS,
                       "p": {}, "k": {}}
                for part in ("p", "k") + SCOPE_TYPES:
                    src = r.get(part)
                    if isinstance(src, dict):
                        got = {str(k): self._pair(v) for k, v in src.items()}
                        row[part] = {k: v for k, v in got.items() if v is not None}
                if r.get("cap"):
                    row["cap"] = _int(r.get("cap"))
                q = r.get("req")
                if isinstance(q, dict):
                    row["req"] = {k: _int(q.get(k)) for k in ("n", "sp", "cut")}
                self.days[str(day)] = row
        who = d.get("who")
        if isinstance(who, dict):
            for k, w in who.items():
                if not isinstance(w, dict) or w.get("t") not in SCOPE_TYPES:
                    continue
                hs = {}
                for x in w.get("h") or []:
                    try:
                        if isinstance(x, list) and len(x) == 3:
                            hs[int(x[0])] = [_f(x[1], 0.0), _int(x[2])]
                    except (TypeError, ValueError):
                        continue
                s = w.get("s") if isinstance(w.get("s"), dict) else {}
                self.who[str(k)] = {"t": w["t"], "s": {str(a): str(b)[:30] for a, b in s.items()}, "h": hs,
                                    "last": _f(w.get("last"), 0.0)}
        ms = d.get("models")
        if isinstance(ms, dict):
            for k, e in list(ms.items())[:MAX_MODELS * 2]:
                if not isinstance(e, dict):
                    continue
                self.models[str(k)[:60]] = {
                    "n": _int(e.get("n")), "usd": _f(e.get("usd"), 0.0), "tok": _int(e.get("tok")),
                    "src": str(e.get("src") or ""), "key": str(e.get("key") or "")[:30], "api": str(e.get("api") or ""),
                    "peak": _int(e.get("peak")), "ds": _int(e.get("ds")), "last": _f(e.get("last"), 0.0),
                }

    def load(self, d):
        if not isinstance(d, dict):
            return self
        for row in d.get("ledger") or []:
            try:
                if isinstance(row, list) and len(row) == SLOTS + 1:
                    self.ledger[int(row[0])] = [_f(x, 0.0) for x in row[1:]]
            except (TypeError, ValueError):
                continue
        self._load_b11(d)
        self.full = d.get("full") if isinstance(d.get("full"), dict) else None
        self.reset = d.get("reset") if isinstance(d.get("reset"), dict) else None
        # 下面这些里面的数也要核一遍：哪个数写成了字（手改过、版本不一样），记账 / 掷骰子 / 面板每次都会出错
        day = d.get("day")
        if (
            isinstance(day, dict)
            and isinstance(day.get("pass"), dict)
            and isinstance(day.get("skip"), dict)
        ):
            self.day = {
                "day": str(day.get("day") or ""),
                "pass": {str(k): _int(v) for k, v in day["pass"].items()},
                "skip": {str(k): _int(v) for k, v in day["skip"].items()},
                "admin": _int(day.get("admin")),
                "full": _int(day.get("full")),
            }
        sk = d.get("skips")
        if isinstance(sk, dict):
            self.skips = {}
            for k, v in sk.items():
                if not isinstance(v, dict):
                    continue
                ts = v.get("ts") if isinstance(v.get("ts"), list) else []
                self.skips[str(k)] = {
                    "ts": [x for x in (_f(t, None) for t in ts) if x is not None],
                    "day": str(v.get("day") or ""),
                    "n": _int(v.get("n")),
                    "name": str(v.get("name") or "")[:30],
                    "where": str(v.get("where") or "")[:40],
                    "last": _f(v.get("last"), 0.0),
                }
        rc = d.get("recent")
        if isinstance(rc, list):
            self.recent = [x for x in rc if isinstance(x, dict)][-MAX_RECENT:]
        return self
