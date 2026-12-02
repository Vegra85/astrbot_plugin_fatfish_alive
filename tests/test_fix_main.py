#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""活人感这一轮复查意见（主线那一支：main.py / 省 token）的单元测试：python tests/test_fix_main.py [插件目录 默认上一层]

  M1  /活人感 的四个分支（体检 / 自检 / 排障 / 看状态）这次不回时（30 秒限频、没权限那句被限频、关了「没权限时回一句」）
      也要 stop_event，不然 AstrBot 拿这条叫默认模型、当聊天回进群；回了的那次不停
  M7  体检结构进面板（state 的 alive.checkup、doctor 接口）出口一律去长数字：配置文件名里带群号的也洗掉
  S1  「排障：日志里临时带上原号」开始时间记进存档：重载 / 重启不重新计 30 分钟；过期了当关；先关再开才重新计时
  S8  没有面板接口（老 AstrBot / 注册出错）：引导、/活人感 排障、体检都不让人去面板；体检多一条「面板打不开」；
      群主 / 群管理员发排障也回「由 AstrBot 管理员在面板导出」
  S9  4.30 唤醒那一轮在等待钩子里记的「正在回话」：回完（on_agent_done）撤掉自己记的那一笔
  S12 公开方法 quiet_now：出错不往外抛、总开关关着 on=False；ask()：出错 → (True, "")
  S15 升级时存配置失败不连累加载；「显示货币」那一步配置真存上了才打标记（存不上下次再试）
  S16 存档读不了（只读）：搬旧配置、档位、自己分段、显示货币都不动配置
  S17 这一轮回完 / 工具已经把话发出去：私聊「正在输入」停掉
  N2  存档是从备份 / 空的恢复来的：一次性升级只打标记、不改配置，日志说一次
  N10 gpt-5.1-mini / nano 按 gpt-5-mini / nano 的价（以前被按 gpt-5 算）
  N11 按群 / 按人的显示字典合并：空值不盖以前记的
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
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_fm_root_"))
d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
PKG = d.name
sys.path.insert(0, str(d.parent))

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:900]}"))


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
B = importlib.import_module(f"{PKG}.core.budget")
Comp = importlib.import_module("astrbot.api.message_components")
SCHEMA = json.loads((d / "_conf_schema.json").read_text(encoding="utf-8"))
RUN5 = re.compile(r"\d{5,}")
G1, G2 = "70061", "70062"
U1, U2, U3, ADMIN = "30061", "30062", "30063", "30069"
BOT = "20006"
PID = "napcat"
TS = datetime(2026, 11, 26, 3, 0, tzinfo=timezone.utc).timestamp()  # 北京 11:00


class Prov:
    def __init__(self, pid):
        self.id = pid

    async def text_chat(self, **kw):
        return None


class Plat:
    def __init__(self, name):
        self._name = name
        self.status = SimpleNamespace(value="running")

    def meta(self):
        return SimpleNamespace(name=self._name, id=PID)

    def get_client(self):
        return SimpleNamespace(_wsr_api_clients={BOT: object()})


class FakeCtx:
    """够用的假 AstrBot Context。profiles：{配置 id: (名字, 配置)}（体检按每份配置文件查）；web_boom：注册面板接口时出错"""

    def __init__(self, conf=None, profiles=None, web_boom=False):
        self.apis = {}
        self.conf = conf or {"*": {}}
        self.platform_manager = SimpleNamespace(platform_insts=[Plat("aiocqhttp")])
        self.web_boom = web_boom
        if profiles:
            confs = {cid: c for cid, (_, c) in profiles.items()}
            names = [{"id": cid, "name": n} for cid, (n, _) in profiles.items()]
            self.astrbot_config_mgr = SimpleNamespace(confs=confs, get_conf_list=lambda: names)

    def register_web_api(self, route, fn, methods, desc=""):
        if self.web_boom:
            raise RuntimeError("no web")
        self.apis[route.rsplit("/", 1)[-1]] = fn

    def get_all_stars(self):
        return []

    def get_registered_star(self, name):
        return None

    def get_config(self, umo=None):
        return self.conf.get(umo, self.conf.get("*", {})) if umo else self.conf.get("*", {})

    async def get_current_chat_provider_id(self, umo=None):
        return "chat-main"

    def get_provider_by_id(self, pid):
        return Prov(pid) if pid == "chat-main" else None

    def get_llm_tool_manager(self):
        return SimpleNamespace(func_list=[])

    async def send_message(self, umo, chain):
        return True


class Ev:
    """够用的假消息事件（照 test_checkup）。role：QQ 给的群身份；card：群名片；admin：AstrBot 管理员"""

    _mid = 0

    def __init__(self, gid, uid, name, text="", *, role="", card="", admin=False, at=True):
        Ev._mid += 1
        self._g, self._u, self._n, self._admin = gid, uid, name, admin
        self.message_str = text
        self.is_at_or_wake_command = at
        self.call_llm = False
        self._extras = {"activated_handlers": []}
        self._comps = [Comp.Plain(text=text)]
        sender = {"user_id": int(uid), "nickname": name, "card": card}
        if role:
            sender["role"] = role
        self.message_obj = SimpleNamespace(message_id=f"m{Ev._mid}", message_str=text, message=self._comps, self_id=BOT,
                                           raw_message={"post_type": "message", "sender": sender})
        self.unified_msg_origin = f"{PID}:GroupMessage:{gid}" if gid else f"{PID}:FriendMessage:{uid}"
        self.created_at = time.time()
        self.platform_meta = SimpleNamespace(support_streaming_message=False)
        self._stopped = False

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
        return self._admin

    def is_private_chat(self):
        return not self._g

    def set_extra(self, k, v):
        self._extras[k] = v

    def get_extra(self, k=None, default=None):
        return self._extras.get(k, default)

    def should_call_llm(self, v):
        self.call_llm = bool(v)

    def stop_event(self):
        self._stopped = True

    def is_stopped(self):
        return self._stopped

    def get_result(self):
        return None

    def plain_result(self, t):
        return t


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


class Cfg(dict):
    """像 AstrBotConfig 一样有 save_config 的配置（数存了几次）"""

    saved = 0

    def save_config(self):
        Cfg.saved += 1


class BadCfg(dict):
    """存配置会出错的（磁盘满 / 没权限）"""

    def save_config(self):
        raise OSError("disk full")


def config(cls=dict, **groups):
    c = cls({"alive": {"preset": "custom", "enabled": True, "quiet_hours": []}, "gather": {},
             "rhythm": {"bot_names": ["小鱼"], "skip_ai": False}, "budget": {}, "guard": {}, "send": {}, "compat": {}})
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    return c


def make(ctx=None, root=None, cls=dict, **groups):
    root = root or tempfile.mkdtemp(prefix="alive_fm_")
    os.environ["ASTRBOT_ROOT"] = root
    fk._HOOK_CACHE.clear()
    p = main.FatfishAlive(ctx or FakeCtx(), config(cls, **groups))
    p.sp = False
    p._test_root = root
    return p


async def cmd(p, ev, sub=""):
    return [r async for r in p.cmd_alive(ev, sub)]


def unrate(p):
    for k in list(p._ck_rate):
        p._ck_rate[k] -= 31


def leaks(o):
    """一份结构里所有的字（键和值；数字不算：时间戳是数）里有没有 5 位以上的数字"""
    if isinstance(o, dict):
        return any(leaks(k) or leaks(v) for k, v in o.items())
    if isinstance(o, (list, tuple)):
        return any(leaks(v) for v in o)
    return isinstance(o, str) and bool(RUN5.search(o))


def since(n0, *keys):
    return [ln for ln in CAP.lines[n0:] if all(k in ln for k in keys)]


async def flow():
    # ═══════════════ M1 指令不回时也停掉这条 ═══════════════
    print("[M1 /活人感 四个分支：这次不回（限频 / 没权限被限频 / 关了没权限回一句）也 stop_event；回了的不停]")
    p = make()
    await p.initialize()
    for sub, kind in (("体检", "ck"), ("自检", "ck"), ("排障", "trouble")):
        unrate(p)
        first = Ev(G1, U2, "小橙", f"/活人感 {sub}", role="owner")
        got = await cmd(p, first, sub)
        check(got and not first.is_stopped(), f"{sub}：群主在本群 → 回了一句，这条不停（回过话 AstrBot 就不会再叫模型）", got[:1])
        again = Ev(G1, U3, "阿珍", f"/活人感 {sub}", role="admin")
        got = await cmd(p, again, sub)
        check(got == [] and again.is_stopped(), f"{sub}：同一个群 30 秒内再发 → 不回，而且停掉这条（不让 AstrBot 拿它叫默认模型）", got)
        unrate(p)
        deny1 = Ev(G2, U3, "阿珍", f"/活人感 {sub}", role="member", card="群主")
        got = await cmd(p, deny1, sub)
        check(len(got) == 1 and not deny1.is_stopped(), f"{sub}：普通群友（名片写群主）→ 回一句没权限，不停", got)
        deny2 = Ev(G2, U1, "阿木", f"/活人感 {sub}", role="member")
        got = await cmd(p, deny2, sub)
        check(got == [] and deny2.is_stopped(), f"{sub}：没权限那句 30 秒内被限频 → 不回，停掉这条", got)
    unrate(p)
    st_ok = Ev("", ADMIN, "管理员", "/活人感", admin=True)
    got = await cmd(p, st_ok, "")
    check(got and got[0].startswith("鱼力max · 活人感 v") and not st_ok.is_stopped(), "看状态：AstrBot 管理员 → 回状态，不停")
    st1 = Ev(G1, U1, "阿木", "/活人感", role="owner")
    got = await cmd(p, st1, "")
    check(got == [main.STATUS_DENY] and not st1.is_stopped(), "看状态：群主 → 回一句没权限，不停", got)
    st2 = Ev(G1, U2, "小橙", "/活人感", role="owner")
    got = await cmd(p, st2, "")
    check(got == [] and st2.is_stopped(), "看状态：没权限那句被限频 → 不回，停掉这条", got)
    await p.terminate()
    p3 = make(FakeCtx({"*": {"platform_settings": {"no_permission_reply": False}}}))
    for sub in ("体检", "自检", "排障", ""):
        unrate(p3)
        ev = Ev(G1, U1, "阿木", f"/活人感 {sub}".strip(), role="member")
        got = await cmd(p3, ev, sub)
        check(got == [] and ev.is_stopped(), f"「{sub or '看状态'}」：AstrBot 关了「没权限时回一句」→ 不回，停掉这条", got)
    await p3.terminate()
    src = (d / "main.py").read_text(encoding="utf-8")
    body = src.split("async def cmd_alive(", 1)[-1].split("\n    @", 1)[0]
    check("self._cmd_silent(event)" in body and "event.stop_event()" in src.split("def _cmd_silent(", 1)[-1][:400],
          "源码：cmd_alive 不回的那条路统一走 _cmd_silent（stop_event）")

    # ═══════════════ /省token 权限挪进函数里判（Mario 11-28）═══════════════
    print("\n[/省token：只给 AstrBot 管理员；没权限回一句不带号码的话（以前 AstrBot 的 ADMIN 过滤回「您(ID: 号码)的权限不足」）；不回时停掉这条]")
    p = make()
    await p.initialize()
    calls = []
    for meth in ("cmd_full", "cmd_save", "cmd_reset"):
        setattr(p.budget, meth, (lambda m: (lambda *a: calls.append(m) or f"做了{m}"))(meth))
    ok_ev = Ev(G1, ADMIN, "管理员", "/省token 状态", admin=True)
    got = [r async for r in p.cmd_status(ok_ev)]
    check(len(got) == 1 and got[0] != main.TOKEN_DENY and not ok_ev.is_stopped(), "AstrBot 管理员发 /省token 状态 → 回状态，不停", got[:1])
    ok2 = Ev(G1, ADMIN, "管理员", "/省token 省着点", admin=True)
    got = [r async for r in p.cmd_save(ok2)]
    check(got == ["做了cmd_save"] and calls == ["cmd_save"], "AstrBot 管理员发 /省token 省着点 → 照做", got)
    calls.clear()
    for name, fn, args in (("状态", p.cmd_status, ()), ("火力全开", p.cmd_full, ("1", "")), ("省着点", p.cmd_save, ()),
                           ("重新算", p.cmd_reset, ()), ("光发", p.cmd_bare, ())):
        unrate(p)
        ev = Ev(G1, U1, "阿木", f"/省token {name}", role="owner")
        got = [r async for r in fn(ev, *args)]
        check(got == [main.TOKEN_DENY] and not ev.is_stopped(), f"{name}：群主（不是 AstrBot 管理员）→ 回一句没权限，不停", got)
        check(not any(U1 in str(x) for x in got) and not any(ch.isdigit() for x in got for ch in str(x)), f"{name}：回的话里没有号码", got)
        ev2 = Ev(G1, U2, "小橙", f"/省token {name}", role="member")
        got = [r async for r in fn(ev2, *args)]
        check(got == [] and ev2.is_stopped(), f"{name}：没权限那句 30 秒内被限频 → 不回，停掉这条（不让 AstrBot 拿它叫默认模型）", got)
    check(calls == [], "没权限的人发火力全开 / 省着点 / 重新算：一样都没做", calls)
    await p.terminate()
    p4 = make(FakeCtx({"*": {"platform_settings": {"no_permission_reply": False}}}))
    await p4.initialize()
    ev = Ev(G1, U1, "阿木", "/省token 状态", role="member")
    got = [r async for r in p4.cmd_status(ev)]
    check(got == [] and ev.is_stopped(), "AstrBot 关了「没权限时回一句」→ /省token 不回，停掉这条", got)
    await p4.terminate()
    src = (d / "main.py").read_text(encoding="utf-8")
    tok = src.split("def budget_cmd(", 1)[-1].split("async def cmd_alive(", 1)[0]
    check("permission_type" not in tok and tok.count("self._token_denied(event)") == 5,
          "源码：/省token 五个指令都不挂 ADMIN 过滤，都先过 _token_denied")

    # ═══════════════ M7 体检进面板：出口去长数字 ═══════════════
    print("\n[M7 体检结构进面板（state 的 alive.checkup、doctor 接口）：配置文件名里带长数字的也洗掉]")
    prof = {"default": ("默认", {}), "c1": (f"群{G1}专用", {"provider_settings": {"show_tool_use_status": True}})}
    ctx = FakeCtx(profiles=prof)
    p = make(ctx)
    res = p.run_checkup()
    titles = [x["title"] for x in res["items"] if x["id"].startswith("astrbot.tool_status")]
    check(titles and all("配置文件" in t for t in titles) and not leaks(res),
          "体检：配置文件名带群号的那一条，标题里的号码换成 #", titles)
    snap = p.snapshot()["alive"]["checkup"]
    doc = await p.web_doctor()
    check(not leaks(snap) and not leaks(doc) and G1 not in json.dumps(snap, ensure_ascii=False),
          "面板 state 的 alive.checkup、doctor 接口：没有 5 位以上的数字", (str(snap)[:200], str(doc)[:200]))
    p.checkup_last = {"at": int(time.time()), "items": [{"title": f"配置文件「测试{G2}」", "now": (f"群{G1}",)}]}
    p._ck_cache[""] = (time.time(), {"at": int(time.time()), "items": [{"title": f"别的路写进来的 {U1}"}]})
    snap = p.snapshot()["alive"]["checkup"]
    doc = await p.web_doctor()
    check(not leaks(snap) and not leaks(doc),
          "就算以后有别的路把没洗过的写进 checkup_last / 缓存：出口照样洗（元组里的也洗）", (snap, doc))
    check(main._scrub_tree((f"a{G1}", [f"b{U1}"], {"k": f"c{U2}"})) == ("a#", ["b#"], {"k": "c#"}), "_scrub_tree：元组、列表、字典里的字都洗")
    await p.terminate()

    # ═══════════════ S1 排障显示原号：开始时间进存档 ═══════════════
    print("\n[S1 排障：日志里临时带上原号 —— 重载 / 重启不重新计时，过期当关；先关再开才重新计时]")
    p = make(alive={"debug_raw_ids": True})
    check(p.raw_ids() and abs(p.store.data["meta"].get("debug_raw_since", 0) - time.time()) < 5,
          "第一次看到开着：开始时间记进存档 meta.debug_raw_since", p.store.data.get("meta"))
    p.store.data["meta"]["debug_raw_since"] = time.time() - 10 * 60  # 已经开了 10 分钟
    root = p._test_root
    await p.terminate()
    p = make(root=root, alive={"debug_raw_ids": True})
    left = p.raw_ids.left()
    check(18 * 60 < left < 21 * 60, "重载（同一个数据目录）：接着算，还剩 20 分钟左右（不重新计 30 分钟）", left)
    p.store.data["meta"]["debug_raw_since"] = time.time() - 31 * 60
    await p.terminate()
    n0 = len(CAP.lines)
    p = make(root=root, alive={"debug_raw_ids": True})
    await p.initialize()
    check(not p.raw_ids() and p.raw_ids.expired() and p.privacy_state()["debug_raw_ids"] is False,
          "开过 30 分钟再重载：还是当关着（日志照样打码）", p.privacy_state())
    check(since(n0, "「排障：日志里临时带上原号」开过", "先关"), "开机说一句：已经自动当关了，要再用先关再开", since(n0, "[隐私]"))
    p.config["alive"]["debug_raw_ids"] = False
    check(not p.raw_ids() and "debug_raw_since" not in p.store.data["meta"], "配置关掉：记的开始时间清掉")
    p.config["alive"]["debug_raw_ids"] = True
    check(p.raw_ids() and p.raw_ids.left() > 29 * 60, "再打开：重新计 30 分钟")
    await p.terminate()
    sw = main._RawIdsSwitch(lambda: True, 30, meta=lambda: None, mark=lambda: None)
    check(not sw() and sw.left() == 0, "存档还没建好（构造到一半）：当关着（打码，最安全）")
    sw = main._RawIdsSwitch(lambda: True, 30, meta=lambda: {"debug_raw_since": time.time() + 3600}, mark=lambda: None)
    check(sw.left() > 29 * 60, "记的时间在将来（钟往回拨了）：从现在重新算")
    hint = SCHEMA["alive"]["items"]["debug_raw_ids"]["hint"]
    check("重载" in hint and "先关再开" in hint and len(hint) <= 120, "配置说明写明：重载、重启不重新计时；先关再开（≤120 字）", (len(hint), hint))

    # ═══════════════ S8 没有面板接口 ═══════════════
    print("\n[S8 没有面板接口：引导、排障、体检都不让人去面板；群主发排障也说由 AstrBot 管理员导出]")
    p = make()
    check(p.web_ok() and not [x for x in p.run_checkup()["items"] if x["id"] == "core.panel"],
          "面板接口注册上了：体检不多出「面板打不开」那条")
    got = await cmd(p, Ev(G1, U2, "小橙", "/活人感 排障", role="owner"), "排障")
    check(got == [main.TROUBLE_REPLY] and "由 AstrBot 管理员" in got[0] and "导出排障信息" in got[0],
          "群主发排障：回「由 AstrBot 管理员在面板导出」（群主登不进面板）", got)
    await p.terminate()
    n0 = len(CAP.lines)
    p = make(FakeCtx({"*": {"provider_settings": {"streaming_response": True, "show_tool_use_status": True},
                            "platform_settings": {"unique_session": True, "reply_with_mention": True, "ignore_at_all": False},
                            "wake_prefix": ["/", ""], "provider_ltm_settings": {"active_reply": {"enable": True}}}},
                     web_boom=True),
             guard={"no_stream": False}, alive={"quiet_hours": ["25:00-26:00"]}, rhythm={"judge_provider_id": "gone"})
    check(not p.web_ok() and "注册失败" in p._web_why and since(n0, "面板接口注册失败"),
          "注册面板接口出错：插件照样加载，记下面板不在（日志一条）", p._web_why)
    check(p.welcome_lines()[0] == main.NOWEB_GUIDE and "面板打不开" in main.NOWEB_GUIDE, "第一次加载的引导：不说「面板在哪」，改说发指令看",
          p.welcome_lines()[0])
    item = [x for x in p.run_checkup()["items"] if x["id"] == "core.panel"]
    check(item and item[0]["status"] == "info" and "面板打不开" in item[0]["title"] and "/活人感 排障" in item[0]["fix"],
          "体检多一条提示（AstrBot 太老缺接口，十.1）：面板打不开、不升级的话发什么指令", item)
    got = await cmd(p, Ev(G1, U2, "小橙", "/活人感 排障", role="owner"), "排障")
    check(got == [main.NOWEB_TROUBLE], "没有面板：群主发排障 → 请 AstrBot 管理员私聊拿", got)
    got = await cmd(p, Ev(G2, ADMIN, "管理员", "/活人感 排障", admin=True), "排障")
    check(got == [main.NOWEB_TROUBLE], "没有面板：AstrBot 管理员在群里发 → 也是让他私聊拿（不在群里贴）", got)
    got = await cmd(p, Ev("", ADMIN, "管理员", "/活人感 排障", admin=True), "排障")
    check(got and "排障信息" in got[0] and "【体检】" in got[0] and not RUN5.search(got[0]) and len(got[0]) <= main.NOWEB_MAX,
          "没有面板：AstrBot 管理员私聊 → 直接回打过码的排障信息（没有号码）", got[:1])
    unrate(p)
    txt = await cmd(p, Ev(G1, U2, "小橙", "/活人感 体检", role="owner"), "体检")
    check(txt and "去面板看" not in txt[0] and "面板「体检」页" not in txt[0] and "私聊发「/活人感 体检」" in txt[0],
          "没有面板：群里的体检不写「去面板看」，改成 AstrBot 管理员私聊看全部", txt[:1])
    await p.terminate()
    F = {"web": {"ok": False, "why": "这个 AstrBot 版本没有插件面板接口（astrbot.api.web）"}}
    check(SC._ck_panel(F)["status"] == "info" and SC._ck_panel({}) is None and SC._ck_panel({"web": {"ok": True}}) is None,
          "体检那一条（纯函数）：没有面板 → 提示；有 / 没给 → 不出这一行")

    # ═══════════════ S9 / S17 on_agent_done ═══════════════
    print("\n[S9 4.30 唤醒那一轮回完撤掉自己记的「正在回话」；S17 回完 / 工具发过话就停「正在输入」]")
    p = make()
    stops = []
    p.send.typing_stop = lambda ev: stops.append(id(ev))
    wake = Ev(G1, U1, "阿木", "后台任务做完了", at=False)
    wake.event_kind = "agent_wakeup"
    gk = f"{PID}:{G1}"
    await p.on_waiting(wake)
    check(p.rhythm._busy(gk), "唤醒那一轮：等待钩子里照旧记「正在回话」（4.30 正在回时别接话）")
    await p.on_agent_done(wake, None, None)
    check(not p.rhythm._busy(gk), "唤醒那一轮回完（on_agent_done）：撤掉它记的那一笔（不再 90 秒都当成正在回）")
    real = Ev(G1, U2, "小橙", "在吗", at=True)
    p.rhythm.mark_busy(real)
    await p.on_agent_done(Ev(G1, U3, "阿珍", "x"), None, None)
    check(p.rhythm._busy(gk), "别的（真人）那一轮回完：不动这个群记的「正在回话」（after_message_sent 再清）")
    check(id(wake) in stops, "回完（on_agent_done）：「正在输入」停掉", stops)
    pv = Ev("", U1, "阿木", "帮我查一下", at=True)
    pv.set_extra("_send_message_to_user_current_session_plain_texts", ["查到了：在三楼"])
    n = p.note_tool_sends(pv)
    check(n == 1 and id(pv) in stops, "工具已经把话发出去了（note_tool_sends 记到新的）：「正在输入」停掉", (n, stops))
    k = len(stops)
    p.note_tool_sends(pv)
    check(len(stops) == k, "同一句不重复记，也不重复停")
    await p.terminate()

    # ═══════════════ S12 公开方法 ═══════════════
    print("\n[S12 quiet_now / ask：不往外抛；总开关关着 quiet_now 的 on=False]")
    p = make(alive={"quiet_hours": ["10:50-11:20"], "quiet_tz": "Asia/Shanghai"})
    check(p.quiet_now(TS)["on"], "总开关开着、北京 11:00 在「10:50-11:20」里：on=True")
    p.config["alive"]["enabled"] = False
    q = p.quiet_now(TS)
    check(not q["on"] and q.get("off") and q["spans"] == ["10:50-11:20"], "总开关关着：on=False（时段那几样照样给）", q)
    p.config["alive"]["enabled"] = True

    def boom(*a, **k):
        raise RuntimeError("x")

    p._quiet_state = boom
    q = p.quiet_now(TS)
    check(q["on"] is False and q.get("error") and "span" in q, "里面出错：不往外抛，on=False、带 error", q)
    del p._quiet_state
    p.budget.ask = boom
    p.config["alive"]["quiet_hours"] = []
    check(p.ask("extra", conv=f"{PID}:GroupMessage:{G1}") == (True, ""), "ask() 里出错：(True, \"\")（跟没装活人感一样）")
    p.active = boom
    check(p.ask("extra", conv=f"{PID}:GroupMessage:{G1}") == (True, ""), "ask() 判断模块开没开出错：也是 (True, \"\")")
    del p.active, p.budget.ask
    await p.terminate()

    # ═══════════════ S15 / S16 / N2 一次性升级 ═══════════════
    print("\n[S15 存配置失败不连累加载、显示货币存上了才打标记；S16 只读不动配置；N2 恢复来的存档只打标记]")
    p = make(cls=Cfg)  # 新装：建好存档
    root, data_dir = p._test_root, p.data_dir
    await p.terminate()
    stj = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))
    stj["meta"].pop("currency_checked", None)  # 装成上一个版本留下的存档
    (data_dir / "state.json").write_text(json.dumps(stj, ensure_ascii=False), encoding="utf-8")
    n0 = len(CAP.lines)
    try:
        bad = make(root=root, cls=BadCfg, budget={"currency": "CNY"})
        loaded = True
    except Exception as e:  # noqa: BLE001
        bad, loaded = None, repr(e)
    check(loaded is True and since(n0, "升级时存配置失败"), "升级时存配置出错：插件照样加载，日志说一句", loaded)
    check(bad is not None and not (bad.store.data.get("meta") or {}).get("currency_checked"),
          "配置没存上：显示货币不打标记（下次加载再试）", (bad.store.data.get("meta") if bad else None))
    if bad is not None:
        await bad.terminate()
    Cfg.saved = 0
    good = make(root=root, cls=Cfg, budget={"currency": "CNY"})
    check(good.config["budget"]["currency"] == "USD" and Cfg.saved == 1
          and good.store.data["meta"].get("currency_checked") == main.VERSION,
          "下次加载配置存得上：写成美元、存一次、打上标记", (good.config["budget"], Cfg.saved))
    await good.terminate()
    disk = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))
    check((disk.get("meta") or {}).get("currency_checked") == main.VERSION, "标记写进了盘")

    def old_cfg_dir(root_):
        """（改测试：v0.6.1 起旧插件的配置只从还装着的旧插件实例上的 config 拿，不读 data/config 里的文件 ——
        这里装一个假的旧群聊节奏（实例上带着改过的一项）→ (那一项, 装着它的假 Context)"""
        key = next(k for k, v in SCHEMA["rhythm"]["items"].items() if v.get("type") == "bool" and k != "show_advanced"
                   and k != "enable")
        old = SimpleNamespace(name="astrbot_plugin_fatfish_rhythm", root_dir_name="astrbot_plugin_fatfish_rhythm", activated=True,
                              star_cls=SimpleNamespace(config={key: not SCHEMA["rhythm"]["items"][key]["default"]}))
        ctx = FakeCtx()
        ctx.get_registered_star = lambda n, _o=old: _o if n == _o.name else None
        return key, ctx

    def risky():
        return Cfg({"alive": {"preset": "default", "enabled": True, "quiet_hours": []}, "gather": {},
                    "rhythm": {"max_turns": 9}, "budget": {"currency": "CNY"}, "guard": {}, "send": {"self_split": True},
                    "compat": {}})

    orig = main.FatfishAlive.__dict__["_load_state"]
    for how, got_state, what in (("unreadable", (None, "unreadable"), "S16 存档读不了（只读）"),
                                 ("backup", ({"schema": 1, "meta": {}}, "backup:x"), "N2 存档从备份恢复"),
                                 ("broken", (None, "broken"), "N2 存档坏了、从空的开始")):
        root = tempfile.mkdtemp(prefix="alive_fm_up_")
        key, octx = old_cfg_dir(root)
        os.environ["ASTRBOT_ROOT"] = root
        main.FatfishAlive._load_state = staticmethod(lambda path, _g=got_state: _g)
        Cfg.saved = 0
        n0 = len(CAP.lines)
        try:
            fk._HOOK_CACHE.clear()
            c = risky()
            p = main.FatfishAlive(octx, c)
            p.sp = False
        finally:
            main.FatfishAlive._load_state = orig
        meta = p.store.data.get("meta") or {}
        same = (c["alive"]["preset"] == "default" and c["send"]["self_split"] is True and c["budget"]["currency"] == "CNY"
                and key not in c["rhythm"] and Cfg.saved == 0)
        check(same, f"{what}：档位、自己分段、显示货币、旧插件配置都不动，配置一次都没存", (c, Cfg.saved))
        if how == "unreadable":
            check(p.store.readonly and not any(meta.get(k) for k in ("config_migrated", "preset_checked", "self_split_checked",
                                                                      "currency_checked")),
                  "只读：也不打标记（下次读得了再按正常的来）", meta)
        else:
            check(all(meta.get(k) for k in ("config_migrated", "preset_checked", "self_split_checked", "currency_checked"))
                  and not meta.get("self_split_off"),
                  f"{what}：只打标记（看不出是不是升级上来的，不替他改）", meta)
            check(len(since(n0, "存档是恢复来的")) == 1, "日志说一次：这次不做一次性的配置升级", since(n0, "[存档]"))
        await p.terminate()
    # 正常读到的老存档：照旧升级（对照）
    root = tempfile.mkdtemp(prefix="alive_fm_ok_")
    os.environ["ASTRBOT_ROOT"] = root
    p = main.FatfishAlive(FakeCtx(), config())
    data_dir = p.data_dir
    await p.terminate()
    stj = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))
    for k in ("preset_checked", "self_split_checked", "self_split_off", "currency_checked"):
        stj["meta"].pop(k, None)
    (data_dir / "state.json").write_text(json.dumps(stj, ensure_ascii=False), encoding="utf-8")
    Cfg.saved = 0
    c = risky()
    p = main.FatfishAlive(FakeCtx(), c)
    check(c["alive"]["preset"] == "custom" and c["send"]["self_split"] is False and c["budget"]["currency"] == "USD" and Cfg.saved >= 1,
          "对照：正常读到的老存档（升级上来的）照旧改：档位自定义、自己分段关、显示美元", (c, Cfg.saved))
    await p.terminate()

    # ═══════════════ v0.6.1 搬旧配置：只从还装着的旧插件实例上拿 ═══════════════
    print("\n[v0.6.1 搬旧配置：只从还装着的旧插件实例上的 config 拿，不读 data/config；比本插件晚加载的等它加载好再搬]")

    def old_star(name, conf):
        return SimpleNamespace(name=name, root_dir_name=name, activated=True,
                               star_cls=SimpleNamespace(config=conf) if conf is not None else None)

    def fresh(stars):
        root_ = tempfile.mkdtemp(prefix="alive_fm_old_")
        cdir = Path(root_) / "data" / "config"
        cdir.mkdir(parents=True)
        (cdir / "astrbot_plugin_fatfish_budget_config.json").write_text(json.dumps({"half_usd": 0.8}), encoding="utf-8")
        (cdir / "astrbot_plugin_fatfish_gather_config.json").write_text(json.dumps({"private": False}), encoding="utf-8")
        os.environ["ASTRBOT_ROOT"] = root_
        fk._HOOK_CACHE.clear()
        ctx = FakeCtx()
        ctx.get_registered_star = lambda n: stars.get(n)
        c = Cfg({"alive": {"preset": "default", "enabled": True, "quiet_hours": []}, "gather": {}, "rhythm": {},
                 "budget": {}, "guard": {}, "send": {}, "compat": {}})
        q = main.FatfishAlive(ctx, c)
        q.sp = False
        return q, c, root_

    stars = {"astrbot_plugin_fatfish_gather": old_star("astrbot_plugin_fatfish_gather", {"base_sec": 2.5}),
             "astrbot_plugin_fatfish_budget": old_star("astrbot_plugin_fatfish_budget", None)}  # 省 token 停用着：AstrBot 不建实例
    n0 = len(CAP.lines)
    q, c, root_ = fresh(stars)
    check(c["gather"].get("base_sec") == 2.5 and "private" not in c["gather"] and "half_usd" not in c["budget"]
          and c["alive"]["preset"] == "custom" and q.store.data["meta"].get("config_migrated") is True,
          "装着、开着的旧攒一攒：从它实例上的配置搬（档位跟着改「自定义」）；data/config 里的文件不读；停用的旧省 token 搬不了",
          (c["gather"], c["budget"], c["alive"]))
    check(set(q._cfg_wait.values()) == {"astrbot_plugin_fatfish_rhythm", "astrbot_plugin_fatfish_budget"}
          and since(n0, "把旧插件配置里改过的项搬过来了"),
          "还没看到实例的两个记下来（这次运行里晚加载好了再搬）；日志说了搬了什么", q._cfg_wait)
    late = old_star("astrbot_plugin_fatfish_rhythm", {"window_sec": 200.0})
    await q.on_plugin_load(late)
    check(c["rhythm"].get("window_sec") == 200.0 and set(q._cfg_wait.values()) == {"astrbot_plugin_fatfish_budget"},
          "旧群聊节奏比本插件晚加载：on_plugin_loaded 时再搬它的", (c["rhythm"], q._cfg_wait))
    await q.on_plugin_load(old_star("astrbot_plugin_fatfish_budget", None))
    await q.on_plugin_load(old_star("astrbot_plugin_group_chat_plus", {"half_usd": 0.8}))
    check("half_usd" not in c["budget"] and set(q._cfg_wait.values()) == {"astrbot_plugin_fatfish_budget"},
          "停用的（没有实例）、不是旧三个插件的：不搬", c["budget"])
    await q.terminate()
    q2 = main.FatfishAlive(FakeCtx(), c)
    q2.sp = False
    await q2.on_plugin_load(old_star("astrbot_plugin_fatfish_budget", {"half_usd": 0.8}))
    check(not q2._cfg_wait and "half_usd" not in c["budget"],
          "第二次加载起（已经搬过）：旧插件再加载也不搬", (q2._cfg_wait, c["budget"]))
    await q2.terminate()
    pd = Path(root_) / "data" / "plugin_data"
    check(sorted(x.name for x in pd.iterdir()) == [main.PLUGIN_NAME] and not (pd / "fatfish_common").exists(),
          "（v0.6.1）plugin_data 下只有本插件自己的目录（盐、存档都在里面，没建 fatfish_common）",
          sorted(x.name for x in pd.iterdir()))
    q3, c3, _ = fresh({"astrbot_plugin_fatfish_gather": old_star("astrbot_plugin_fatfish_gather", {"base_sec": 2.0})})
    check("base_sec" not in c3["gather"] and c3["alive"]["preset"] == "default",
          "旧配置里那一项跟默认值一样（没改过）：不搬，档位不动", (c3["gather"], c3["alive"]))
    await q3.terminate()

    # ═══════════════ N10 / N11 省 token ═══════════════
    print("\n[N10 gpt-5.1-mini / nano 的价；N11 显示字典合并]")
    mp = lambda n: (B.match_price(n, B.BUILTIN_PRICES) or ("",))[0]  # noqa: E731
    check(mp("gpt-5.1-mini") == "gpt-5-mini" and mp("gpt-5.1-nano") == "gpt-5-nano" and mp("openai/gpt-5.2-mini") == "gpt-5-mini",
          "gpt-5.1-mini / nano：先试「主版本-后缀」，按 gpt-5-mini / nano 的价（以前按 gpt-5 算，贵 5～25 倍）",
          (mp("gpt-5.1-mini"), mp("gpt-5.1-nano")))
    check(mp("gpt-5.1") == "gpt-5" and mp("gpt-4.1-mini-2025-04-14") == "gpt-4.1-mini" and mp("gpt-4.1") == "gpt-4.1"
          and mp("gemini-2.5-flash-lite") == "gemini-flash-lite" and mp("glm-4.5-flash") == "glm-flash"
          and mp("deepseek-v3.2-exp") == "deepseek",
          "别的照旧：gpt-5.1 → gpt-5、gpt-4.1-mini 带日期、Gemini / GLM / DeepSeek 不受影响",
          [mp(x) for x in ("gpt-5.1", "gpt-4.1-mini-2025-04-14", "gpt-4.1", "gemini-2.5-flash-lite", "glm-4.5-flash", "deepseek-v3.2-exp")])
    check(B.major_of("gpt-5.1-mini") == "gpt-5-mini" and B.major_of("claude-sonnet-4-5") == "claude-sonnet-4-5",
          "major_of：只去带小数点的小版本号")
    b = B.Budget({}, None)
    b.record(1000, 0, 100, t=TS, scopes=[("g", "g:abc", {"g": "群#ab12", "n": "阿*"})])
    b.record(1000, 0, 100, t=TS + 60, scopes=[("g", "g:abc", {"g": "群#ab12", "n": ""})])
    b.record(1000, 0, 100, t=TS + 120, scopes=[("g", "g:abc", {"n": "小*"})])
    s = b.who["g:abc"]["s"]
    check(s == {"g": "群#ab12", "n": "小*"}, "按群 / 按人的显示：空值不盖掉以前记的、新给的照样更新", s)


asyncio.run(flow())

six = [m.group(0)[:2] + "…" for f in (d / "tests" / "test_fix_main.py", d / "main.py", d / "core" / "budget.py", d / "core" / "selfcheck.py")
       for m in re.finditer(r"\d{6,}", f.read_text(encoding="utf-8"))]
check(not six, "改过的文件里没有 6 位以上的连续数字", six[:5])
done()
