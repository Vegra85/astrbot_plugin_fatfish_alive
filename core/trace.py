# -*- coding: utf-8 -*-
"""最近没回的 @ / 私聊（B13 alive-ux-02，按复核缩小）：一张只在内存里的环形表。

有人找它（私聊 / @ / 引用 / 唤醒词）的一条消息，在活人感的某一关停下了 —— 攒一攒（撤回了 / 并到下一条）、免打扰、
私聊收尾、省 token 跳过、兜底拦下、发消息叫停 —— 各记一笔「卡在哪一关、为什么」，面板总览列出来。
不做逐步 trace、全文搜索、引用一条查经过（复核砍掉）；不写盘、不调模型，重启就清。

纯逻辑：不引 fishkit / AstrBot / modules。名字、号码、原话由调用方（main.note_miss）先打好码再交进来；
这里只兜底：原话截到 TEXT_MAX 个字、5 位以上的连续数字换成 #、理由截短。
"""

import re
import time
from collections import deque

CAP = 80  # 最多记几条（复核：50～100）
TEXT_MAX = 20  # 原话最多留几个字（调用方已经打过码，这里再截一次）
WHY_MAX = 80
MERGE_SEC = 90  # 同一个人、同一处、同一个原因，这么多秒内的合成一行（n 加一）：私聊连发几条并成一次回时不刷屏
_RUN5 = re.compile(r"\d{5,}")
_WS = re.compile(r"\s+")

STAGES = ("gather", "quiet", "closing", "budget", "guard", "send")
STAGE_NAME = {
    "gather": "等他说完再回",
    "quiet": "免打扰",
    "closing": "私聊收尾",
    "budget": "省 token",
    "guard": "发出去前检查",
    "send": "分段和引用",
}
VIA_NAME = {"private": "私聊", "at": "@ 它"}

# 原因码 → (哪一关, 一句话, 去哪改（ref：plugin:分组.键 / astrbot:地方，main 按 fishkit 的位置表出那句话；空 = 没得改）, 怎么办, 是不是真没回)
# 「真没回」= False 的那几种（并到下一条 / 已经回过）其实回了，只是这一条本身没单独回；面板可以只看真没回的
REASONS = {
    "gather_recall": ("gather", "他把还排着的那条撤回了：这一轮不回", "", "不用改（他自己撤回的）", True),
    "gather_merged": ("gather", "后面他又发了一条：并到下一条一起回", "", "不是没回：看他后来那条的回复", False),
    "gather_done": ("gather", "已经并进前一轮回过了", "", "不是没回", False),
    "gather_late": ("gather", "排着队时他又补了一句：并进他后来那条一起回", "plugin:gather.late_merge", "不是没回", False),
    "quiet": ("quiet", "免打扰时段，「免打扰时被 @ 也不回」开着", "plugin:alive.quiet_at_too", "想被 @ 照回就关掉它", True),
    "quiet_busy": ("quiet", "免打扰时段、它正在回话：4.30 在消息入口就拦了", "plugin:alive.quiet_at_too", "想被 @ 照回就关掉它", True),
    "closing": ("closing", "私聊互道晚安：它已经道过别，这句只是收尾 / 致谢 / 应一声", "plugin:rhythm.private_closing",
                "想一直回就关掉它", True),
    "budget_skip": ("budget", "省 token 掷骰子没过", "plugin:budget.never_skip_sought", "有人找它就想一定回：打开它", True),
    "guard_error": ("guard", "模型报错了：报错没发出去", "astrbot:providers",
                    "看面板「发出去前检查」里的报错类别（Key 无效 / 余额不足就去模型提供商那边改）；发「/活人感 体检」查模型", True),
    "guard_notice": ("guard", "模型没回上：私聊里换成了一句系统提示", "astrbot:providers",
                     "看面板「发出去前检查」里的报错类别（Key 无效 / 余额不足就去模型提供商那边改）；发「/活人感 体检」查模型", True),
    "guard_plugin": ("guard", "插件报错：「:(」那句没发出去", "astrbot:logs", "看日志里是哪个插件报的错，去找那个插件", True),
    "guard_safety": ("guard", "AstrBot 的内容安全拦了：英文提示没发出去", "", "不用改（群友说了会被拦的词）", True),
    "guard_empty": ("guard", "模型只回了思考 / 标记 / 什么都没回，补调也没要到正文", "plugin:guard.rescue_daily_max",
                    "补调到上限了就调大；一直这样就换个对话模型，或者给「空回复救援：补调用哪个模型」选一个", True),
    "guard_draft": ("guard", "整条都是模型的草稿，补调也没要到正文", "plugin:guard.rescue_daily_max",
                    "补调到上限了就调大；一直这样就换个对话模型，或者给「空回复救援：补调用哪个模型」选一个", True),
    "guard_dup": ("guard", "跟她刚发过的几乎一样，补调也没换成别的：不发", "plugin:guard.dedupe", "不想管复读就关掉它", True),
    "send_halt": ("send", "他撤回了 / 说了「算了」：剩下的不发", "plugin:send.halt", "不想这样就关掉它", True),
}


def stage_of(code):
    return (REASONS.get(str(code)) or ("", "", "", "", True))[0]


def is_real(code):
    """这一条是不是真没回（并到下一条一起回 / 已经回过的不算）"""
    return bool((REASONS.get(str(code)) or ("", "", "", "", True))[4])


def _short(s, n):
    """兜底：压掉空白、5 位以上的数字换成 #、截到 n 个字（调用方已经打过码，这里防漏网）"""
    t = _RUN5.sub("#", _WS.sub(" ", str(s or "")).strip())
    return t if len(t) <= n else t[:n] + "…"


class Ring:
    """最近没回的那几条（只在内存里）。add() 进来的记录调用方已经打好码：
    {code, why?, cat?, via: private / at, where: 「群#k3fa」/「私聊」, gref?, who（原名，只在内存里）, u, uk, text（≤20 字）}"""

    def __init__(self, cap=CAP, merge_sec=MERGE_SEC):
        self.cap = max(1, int(cap))
        self.merge_sec = float(merge_sec)
        self.rows = deque(maxlen=self.cap)

    def __len__(self):
        return len(self.rows)

    def clear(self):
        self.rows.clear()

    @staticmethod
    def _key(r):
        return (r.get("code"), r.get("uk") or r.get("u") or r.get("who") or "", r.get("where") or "", r.get("cat") or "")

    def add(self, rec, now=None):
        """记一笔 → 这一行（合进上一行的话是那一行）。不认识的原因码也收（stage 空着）；坏的记录（不是 dict / 没有原因码）→ None"""
        if not isinstance(rec, dict) or not rec.get("code"):
            return None
        now = time.time() if now is None else float(now)
        code = str(rec.get("code"))
        meta = REASONS.get(code) or ("", "", "", "", True)
        r = {
            "t": int(now),
            "code": code,
            "stage": meta[0],
            "why": _short(rec.get("why") or meta[1], WHY_MAX),
            "cat": str(rec.get("cat") or "")[:20],
            "via": rec.get("via") if rec.get("via") in VIA_NAME else "at",
            "where": _short(rec.get("where"), 20),
            "gref": str(rec.get("gref") or ""),
            "who": str(rec.get("who") or "")[:40],
            "u": str(rec.get("u") or ""),
            "uk": str(rec.get("uk") or ""),
            "text": _short(rec.get("text"), TEXT_MAX),
            "real": bool(meta[4]),
            "n": 1,
        }
        if self.rows:
            last = self.rows[-1]
            if self._key(last) == self._key(r) and now - float(last.get("t") or 0) <= self.merge_sec:
                last.update(t=r["t"], text=r["text"] or last.get("text", ""), why=r["why"])
                last["n"] = int(last.get("n") or 1) + 1
                return last
        self.rows.append(r)
        return r

    def list(self, real_only=False, limit=None):
        """新的在前（拷贝）；real_only：只要真没回的"""
        out = [dict(r) for r in reversed(self.rows) if not real_only or r.get("real")]
        return out[: int(limit)] if limit else out

    def since(self, t0, real_only=True):
        """t0 以后记的有几条（合成一行的按 n 算）"""
        return sum(int(r.get("n") or 1) for r in self.rows if float(r.get("t") or 0) >= float(t0) and (r.get("real") or not real_only))

    def counts(self, real_only=False):
        """按原因码数：{原因码: 条数}（合成一行的按 n 算）"""
        out = {}
        for r in self.rows:
            if real_only and not r.get("real"):
                continue
            out[r["code"]] = out.get(r["code"], 0) + int(r.get("n") or 1)
        return out


def reason_rows():
    """面板 / 导出用的原因码说明：[{code, stage, stage_name, why, ref, fix, real}]（去哪改由调用方按 ref 现算）"""
    return [
        {"code": c, "stage": m[0], "stage_name": STAGE_NAME.get(m[0], m[0]), "why": m[1], "ref": m[2], "fix": m[3], "real": m[4]}
        for c, m in REASONS.items()
    ]


def export_lines(rows, cat_names=None, hm=None, limit=20):
    """导出用（只有结构化的东西：时间、私聊 / @、哪一关、原因码、报错类别）：不带人、不带群、不带原话。
    rows：Ring.list() 的样子；hm：时间戳 → 「HH:MM」（不给就按本机时间）"""
    cat_names = cat_names or {}
    hm = hm or (lambda ts: time.strftime("%H:%M", time.localtime(ts)))
    out = []
    for r in list(rows or [])[: int(limit)]:
        code = str(r.get("code") or "")
        cat = str(r.get("cat") or "")
        bits = [hm(float(r.get("t") or 0)), VIA_NAME.get(r.get("via"), "?"), STAGE_NAME.get(stage_of(code), "?"), code]
        if cat:
            bits.append(f"类别 {cat_names.get(cat, cat)}")
        if int(r.get("n") or 1) > 1:
            bits.append(f"×{int(r.get('n') or 1)}")
        if not is_real(code):
            bits.append("（不是没回）")
        out.append(" · ".join(bits))
    return out


def count_lines(counts):
    """按原因码数 → 几行「哪一关：一句话（原因码）× n」，多的在前"""
    out = []
    for code, n in sorted((counts or {}).items(), key=lambda kv: (-kv[1], kv[0])):
        meta = REASONS.get(code) or ("", code, "", "", True)
        out.append(f"{STAGE_NAME.get(meta[0], '?')}：{meta[1]}（{code}）× {int(n)}" + ("" if meta[4] else "（不是没回）"))
    return out
