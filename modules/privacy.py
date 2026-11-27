# -*- coding: utf-8 -*-
"""隐私打码（alive-03）—— 活人感这一层对 fishkit.Masker 包的一层

日志、面板接口、指令回复、接话打分记录（inner/日期.jsonl）、兜底记下的报错原文里不出现真实群号 / QQ 号 / 群友全名 / 带号码的 UMO：
  - 群号 →「群#k3fa」、QQ 号 →「人#9c1e」（fishkit 的加盐 HMAC 编号，4 位只给人看）；存档键 / 面板 ref 用 key()（12 个字母，不撞、没有数字）
  - 盐 9 个插件共用一份：plugin_data/fatfish_common/（fishkit 默认的文件名）；写不了退回插件自己的目录，再不行只在内存里（重启后编号会变）
  - 平台：QQ（aiocqhttp）跟 fishkit 一样只按号码编（9 个插件的面板对得上）；别的平台的号码前面加平台名再编（同一个数在不同平台编号不一样）
  - 名字只留第一个字加「*」；原话预览先把 5 位以上的数字换成「#」再截（日志 20 字 / 面板 60 字）
  - 面板 JSON：默认只给编号、ref、名字首字；full=1 时同一条里加 raw_id / raw_name（同一条里既有群又有人时，群的原号在 raw_gid）
  - 排障显示原号（alive.debug_raw_ids，30 分钟自动失效）开着时：日志里编号后面带上原号（.log 这一份），面板照样打码
core/ 不引这个文件，也不引 fishkit：core 要打码的由调用方传参。
"""

import inspect
import re
from pathlib import Path

from .. import fishkit as fk

SALT_DIR = "fatfish_common"  # 9 个插件共用的盐放在 plugin_data/ 下的这个目录（统一做法一.2）
QQ_PLATFORMS = ("", "aiocqhttp")  # 这些平台的号码直接编（跟 fishkit 默认一样）；别的平台加前缀
MAX_PLATFORMS = 50
_WS = re.compile(r"\s+")
_TAIL = re.compile(r"[\d_\-\s]+$")
_GROUP_WHERE = re.compile(r"^群\s*([0-9A-Za-z_\-]+)$")  # 「群 7001」（省 token、发消息记的「在哪」）
_UMO_TYPES = ("GroupMessage", "FriendMessage", "OtherMessage")
_KEY = re.compile(r"^[a-z]:[a-z]{12}$")
# 理由里放名字的那几个位置（core/rhythm.py、core/inner.py、core/send.py 拼的格式）：
# 「跟X刚说的对上了」「跟X的话更像」「他在跟X一来一回」「开头叫的是「X」」「X说「…」」「X又说「…」」
# （B7）「叫了它的名字「X」」（叫中的是它的哪个名字：面板 / 日志里也只留第一个字）
# 名字不在最近的群聊里（老存档、早就不说话的人）也认得出来
_REASON_SLOTS = (
    re.compile(r"(跟)([^「」\s，、；（）]{1,8}?)(刚说的对上了|的话更像|一来一回)"),
    re.compile(r"(开头叫的是「)([^「」]{1,8})(」)"),
    re.compile(r"^()([^「」\s，、；（）]{1,8}?)((?:又)?说「)"),
    re.compile(r"(叫了它的名字「)([^「」]{1,16})(」)"),
)
_NOT_NAMES = ("别人", "他", "她", "它", "某人", "你")
# 报错原文里可能带的密钥：sk-…、Bearer …、key= / token= / secret= 这种（兜底记下的报错要先去掉再存、再写日志）
_SECRETS = (
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{6,}"), "sk-***"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=\-]{6,}", re.I), "Bearer ***"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{10,}"), "AIza***"),
    (
        re.compile(
            r"\b((?:api[_-]?key|access[_-]?token|token|secret|password|passwd|key)\s*[=:]\s*)[\"']?[^\s\"'&,;)}\]]+",
            re.I,
        ),
        r"\1***",
    ),
)


def _salt_file():
    """共用盐的文件名：用 fishkit 的默认（9 个插件一样；fishkit 没定成常量，从它的参数默认值里读）"""
    try:
        return str(inspect.signature(fk.Masker.from_dir).parameters["filename"].default)
    except Exception:  # noqa: BLE001
        return "fishkit_mask_salt.txt"


SALT_FILE = _salt_file()


def short_name(name):
    """群名片后面的数字 / 下划线去掉（跟 core/rhythm.short_name 一样的规则）"""
    n = _TAIL.sub("", name or "").strip()
    return n if len(n) >= 2 else (name or "")


def preview(s, n=20, ell="…"):
    """原话预览：压掉空白、5 位以上的数字先换成「#」（先截再打会截出 4 位号码碎片）、再截到 n 个字"""
    t = fk.scrub_digits(_WS.sub(" ", str(s or "")).strip(), "#")
    if n and len(t) > n:
        t = t[:n] + (ell or "")
    return t


def redact(s, n=80):
    """报错原文：先去掉密钥（sk- / Bearer / key=…），再把 5 位以上的数字换成「#」，再截到 n 个字"""
    t = str(s or "")
    for pat, rep in _SECRETS:
        t = pat.sub(rep, t)
    return preview(t, n, ell="")


def is_key(v):
    """存档里存的是 key（「u:」+ 12 个字母）还是原号"""
    return bool(_KEY.match(str(v or "")))


def member_names(recent, gk=None, extra=()):
    """最近说过话的群友的名字（Shared.recent：群 key → 最近的群聊；gk=None：所有群）+ extra。
    原话预览、理由里出现的这些名字要只留第一个字"""
    try:
        bufs = [recent.get(gk, ())] if gk is not None else list(recent.values())
    except Exception:  # noqa: BLE001
        bufs = []
    out = {h.get("name") for b in bufs for h in b if h.get("role") == "user" and h.get("name")}
    return out | {x for x in extra or () if x}


class Privacy:
    """活人感的打码：所有日志 / 面板出口都经这里。self.log 是日志用的那一份（排障开关开着时编号后面带原号）"""

    def __init__(self, masker=None, raw=None, *, for_log=False, _shared=None):
        self.m = masker if masker is not None else fk.Masker(None)
        self.raw = raw  # 排障显示原号（TimedSwitch）：返回 True = 日志里带原号
        self.for_log = for_log
        self.ptypes = _shared if _shared is not None else {}  # 平台实例 id → 平台类型（从消息事件里学）
        self.salt_from = "memory" if self.m.ephemeral else "own"
        self.log = self if for_log else Privacy(self.m, raw, for_log=True, _shared=self.ptypes)

    @classmethod
    def from_dir(cls, data_dir, raw=None):
        """盐：先用 plugin_data/fatfish_common/ 里共用的（没有就建），写不了退回插件自己目录，再不行只在内存里"""
        shared = Path(data_dir).parent / SALT_DIR if data_dir else None
        try:
            m = fk.Masker.from_dir(data_dir, shared_dir=shared)
        except Exception:  # noqa: BLE001  打码不能连累插件加载
            m = fk.Masker(None)
        p = cls(m, raw)
        if not m.ephemeral and shared is not None:
            try:
                s = (shared / SALT_FILE).read_text(encoding="utf-8").strip()
                p.salt_from = "shared" if s.encode("utf-8") == m.salt else "own"
                p.log.salt_from = p.salt_from
            except Exception:  # noqa: BLE001  读不到共用的：那就是插件自己的
                pass
        return p

    def salt_text(self):
        return {
            "shared": f"共用（plugin_data/{SALT_DIR}）",
            "own": "插件自己的（共用的那份没用上：跟别的鱼力max 插件编号对不上）",
            "memory": "只在内存里（数据目录写不了：重启后编号会变）",
        }.get(self.salt_from, self.salt_from)

    # ───────── 平台 ─────────
    def learn(self, event):
        """记下平台实例 id 是哪种平台（UMO / 群 key 里只有实例 id）"""
        try:
            pid, pn = str(event.get_platform_id() or ""), str(event.get_platform_name() or "")
        except Exception:  # noqa: BLE001
            return
        if pid and self.ptypes.get(pid) != pn and (pid in self.ptypes or len(self.ptypes) < MAX_PLATFORMS):
            self.ptypes[pid] = pn

    @staticmethod
    def ptype_of(event):
        try:
            return str(event.get_platform_name() or "")
        except Exception:  # noqa: BLE001
            return ""

    def pt(self, pid):
        """平台实例 id → 平台类型；没见过的当 QQ（跟 fishkit 默认一样只按号码编）"""
        return self.ptypes.get(str(pid or ""), "")

    @staticmethod
    def _v(num, pt=""):
        s = fk.norm_id(num)
        if not s:
            return ""
        t = str(pt or "")
        return s if t in QQ_PLATFORMS else f"{t}:{s}"

    def _tail(self, num):
        """日志用的那一份、排障开关开着：编号后面带原号"""
        if not self.for_log or self.raw is None:
            return ""
        try:
            on = bool(self.raw())
        except Exception:  # noqa: BLE001  开关自己出错 → 照常打码
            on = False
        s = fk.norm_id(num)
        return f"({s})" if on and s else ""

    # ───────── 显示用的编号 ─────────
    def gid(self, gid, pt=""):
        """群号 →「群#k3fa」；空 →「群#?」"""
        v = self._v(gid, pt)
        return (self.m.gid(v) + self._tail(gid)) if v else "群#?"

    def uid(self, uid, pt=""):
        """QQ 号 →「人#9c1e」；空 →「人#?」"""
        v = self._v(uid, pt)
        return (self.m.uid(v) + self._tail(uid)) if v else "人#?"

    @staticmethod
    def name(name):
        """名字只留第一个字：「阿木」→「阿*」；空 → ""（别退回 QQ 号）"""
        n = _WS.sub("", str(name or ""))
        return fk.mask_name(n) if n else ""

    def who(self, name, uid="", pt=""):
        """「阿*（人#9c1e）」；没名字 →「人#9c1e」；都没有 →「某人」（老存档里没名字时记的是 QQ 号：当没名字）"""
        raw = _WS.sub("", str(name or ""))
        n = "" if raw and raw == fk.norm_id(uid) else self.name(raw)
        u = self.uid(uid, pt) if fk.norm_id(uid) else ""
        if n and u:
            return f"{n}（{u}）"
        return n or u or "某人"

    def gk(self, gk):
        """群聊节奏的群 key（「平台实例:群号」）→「群#k3fa」"""
        pid, sep, gid = str(gk or "").rpartition(":")
        return self.gid(gid, self.pt(pid) if sep else "")

    def umo(self, umo):
        """UMO 打码：「default:群#k3fa」「default:群#k3fa·人#9c1e」（隔离会话）「default:私聊·人#9c1e」"""
        p = fk.parse_umo(umo)
        if not p["platform_id"]:
            return fk.scrub_digits(str(umo or ""), "#")
        pid, t = fk.scrub_digits(p["platform_id"], "#"), self.pt(p["platform_id"])
        if p["type"] == "group":
            s = f"{pid}:{self.gid(p['group_id'], t)}"
            return s + (f"·{self.uid(p['user_id'], t)}" if p["user_id"] else "")
        if p["type"] == "private":
            return f"{pid}:私聊·{self.uid(p['user_id'], t)}"
        return f"{pid}:{fk.scrub_digits(p['session_id'], '#')}"

    def where(self, s, pt=""):
        """场合的说法：「群 7001」/ UMO / 群 key →「群#k3fa」；私聊 →「私聊」/「私聊（人#9c1e）」；别的只打掉长数字"""
        s = str(s or "").strip()
        if not s or s == "私聊":
            return s
        m = _GROUP_WHERE.match(s)
        if m:
            return self.gid(m.group(1), pt)
        parts = s.split(":", 2)
        if len(parts) == 3 and parts[1] in _UMO_TYPES:
            p = fk.parse_umo(s)
            t = self.pt(p["platform_id"])
            if p["type"] == "group":
                return self.gid(p["group_id"], t)
            if p["type"] == "private":
                return f"私聊（{self.uid(p['user_id'], t)}）"
            return fk.scrub_digits(s, "#")[:40]
        if len(parts) == 2 and parts[1].strip().isdigit():
            return self.gk(s)
        return fk.scrub_digits(s, "#")[:40]

    def raw_gid_of(self, s):
        """场合的说法里的群号（「群 7001」/ UMO / 群 key）→ 群号 / ""（面板 full=1 用）"""
        s = str(s or "").strip()
        m = _GROUP_WHERE.match(s)
        if m:
            return m.group(1)
        parts = s.split(":", 2)
        if len(parts) == 3 and parts[1] in _UMO_TYPES:
            return fk.parse_umo(s)["group_id"]
        if len(parts) == 2 and parts[1].strip().isdigit():
            return parts[1].strip()
        return ""

    @staticmethod
    def text(s, n=20, ell="…"):
        return preview(s, n, ell)

    @staticmethod
    def secret(s, n=80):
        return redact(s, n)

    def clean(self, s, names=(), n=20, ell="…"):
        """日志 / 面板里的原话预览：认得出的群友名字只留第一个字、5 位以上的数字换成 #，再截到 n 个字（n=0 不截）"""
        return preview(self.names_in(_WS.sub(" ", str(s or "")), names), n, ell)

    @staticmethod
    def reasons(s):
        """理由（接话判断、打分、刹车 / 叫停）里放名字的那几个位置 → 只留第一个字（不靠认得这个名字）"""
        s = str(s or "")

        def sub(m):
            name = m.group(2)
            if name in _NOT_NAMES or name.endswith("*"):
                return m.group(0)
            return m.group(1) + fk.mask_name(name) + m.group(3)

        for pat in _REASON_SLOTS:
            s = pat.sub(sub, s)
        return s

    @staticmethod
    def names_in(s, names):
        """一段话里出现的群友名字（理由里的「跟阿木刚说的对上了」「开头叫的是「小橙」」）→ 只留第一个字。
        名字至少两个字才换（一个字的换了会误伤别的字）；长的先换"""
        s = str(s or "")
        if not s:
            return s
        cands = {}
        for n in names or ():
            n = _WS.sub("", str(n or ""))
            if len(n) < 2:
                continue
            for v in (n, n[:8], short_name(n)):
                if len(v) >= 2 and v not in cands:
                    cands[v] = fk.mask_name(n)
        for v in sorted(cands, key=len, reverse=True):
            if v in s:
                s = s.replace(v, cands[v])
        return s

    # ───────── 面板 ref / 存档键 ─────────
    def key(self, kind, num, pt=""):
        """存档键 / 面板 ref：「g:」/「u:」+ 12 个字母（不撞、没有数字）；这次运行里见过的才 reveal 得出来"""
        v = self._v(num, pt)
        return self.m.ref(kind, v) if v else ""

    def gref(self, gid, pt=""):
        return self.key("g", gid, pt)

    def uref(self, uid, pt=""):
        return self.key("u", uid, pt)

    def reveal(self, ref):
        """ref → 原号（别的平台的带「平台:」前缀）；不认识 → None。调用方别把返回值写进日志"""
        return self.m.reveal(ref)

    def reveal_body(self, body, limit=50):
        """面板「显示完整号码」：POST {"op": "reveal", "refs": [...]} → {"ok", "ids": {ref: 原号}}；只认发出去过的 ref，一次最多 50 个"""
        return fk.panel_reveal(self.m, body, limit=limit)

    # ───────── 面板里的一条（默认只给编号和名字首字；full=1 才带原号）─────────
    def grp(self, gid, pt="", full=False, main=False):
        """一个群 → {"g": "群#k3fa", "gref": ref}；full：加 raw_gid（main=True：这一条主要说的就是这个群，原号也放 raw_id）"""
        g = fk.norm_id(gid)
        out = {"g": self.gid(g, pt) if g else "", "gref": self.gref(g, pt) if g else ""}
        if full and g:
            out["raw_gid"] = g
            if main:
                out["raw_id"] = g
        return out

    def per(self, uid, name, pt="", full=False):
        """一个人 → {"who": "阿*", "uid": "人#9c1e", "uref": ref}；full：加 raw_id / raw_name"""
        u, n = fk.norm_id(uid), _WS.sub("", str(name or ""))
        if n and n == u:  # 老存档：没名字时记的是 QQ 号
            n = ""
        out = {"who": self.name(n), "uid": self.uid(u, pt) if u else "", "uref": self.uref(u, pt) if u else ""}
        if full:
            if u:
                out["raw_id"] = u
            if n:
                out["raw_name"] = n
        return out

    def stamp(self, uid, pt=""):
        """存档里只用来显示的号码（v0.6.0 起新记的）：不存原号，存显示编号 + key → {"u": "人#9c1e", "uk": "u:…"}"""
        if not fk.norm_id(uid):
            return {"u": "", "uk": ""}
        return {"u": self.uid(uid, pt), "uk": self.uref(uid, pt)}

    def per_stored(self, rec, full=False, uid_field="uid", name_field="who", pt=""):
        """存档里的一条带人的记录 → 面板里的样子。新记的：uid 是 key（「u:」+ 12 个字母）+ u 是显示编号；
        老存档里的明文 uid / 名字退回 QQ 号的：出口照样打码"""
        uid, name = rec.get(uid_field), str(rec.get(name_field) or "")
        if is_key(uid):
            out = {"who": self.name(name), "uid": str(rec.get("u") or ""), "uref": str(uid)}
            if full:
                r = self.reveal(uid)
                if r:
                    out["raw_id"] = r.rpartition(":")[2] if ":" in r else r
                if name:
                    out["raw_name"] = name
            return out
        uk, us = str(rec.get("uk") or ""), str(rec.get("u") or "")
        if uk or us:
            out = {"who": self.name(name), "uid": us, "uref": uk}
            if full:
                r = self.reveal(uk) if uk else None
                if r:
                    out["raw_id"] = r.rpartition(":")[2] if ":" in r else r
                if name:
                    out["raw_name"] = name
            return out
        u = fk.norm_id(uid)
        if not u and name.isdigit():  # 老存档：没名字时记的是 QQ 号
            u, name = name, ""
        return self.per(u, name, pt, full)
