#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
活人感合并后的集成端到端（原来三个插件各自的端到端在 e2e_gather.py / e2e_rhythm.py / e2e_budget.py，每个只开一个模块；这个是四个模块一起开）：
真的 AstrBot（4.29.3）+ 这个插件 + 假 QQ 端（假 NapCat 反向 WebSocket）+ 假模型（OpenAI 兼容，按关键字回：EMPTY 空回 / THINKONLY 只有思考 / LEAK 漏思考 / BOOM 接口报错 / TONE 客服腔）
  1 第一次装上：旧三个插件还装着（假的，配置在它们实例上）→ 改过的配置自动搬过来（面板、配置都看得到）；
    旁边旧插件的存档不读（v0.6.1 插件市场规则：只碰自己的目录），旧目录原样不动
  2 三个模块一起干活：接话 + 攒一攒（@ 后马上补一句并成一次）+ 「稍等」多等 + 收尾句不接 + 省 token 对账 + /活人感 指令
  3 兜底：空回补救、只有 <think> 补救、漏 <think> 去掉、开头漏了英文草稿去掉 / 整条都是草稿补调一次（v0.4.1）、接口报错不外发、
    客服腔（默认关，打开以后去掉）、兜底关掉就不管
  4 每个模块单独关，别的照常；总开关关掉全不管
  5 装了同类插件（假的 group_chat_plus）：重启后攒一攒、群聊节奏自动让路（面板 + 日志写明），省 token、兜底照常；强制开 / 关自动让路
  5c（v0.3.0）再装假的 angel_heart / reply_merge / qq_enhance：angel_heart 让攒一攒 + 群聊节奏 + 省 token 的拦截（照样记账），
     reply_merge、qq_enhance 只让攒一攒；qq_enhance 的消息防抖关掉 → 不再让路
  6 发消息（v0.2.0；重启，AstrBot 打开「分段回复」（间隔 0.1~0.2 秒）和「引用回复」）：
    引用：私聊不引用、一来一回不引用、中间有人说话引用找她的那条、两个人在等她提到谁引用谁、攒了几条引用 @ 的那条不是最后一条、她自己插话不引用；
    打字节奏：关着跟以前一样快、开了每段按字数等（AstrBot 的分段间隔算进去）；
    打字刹车：他又说了一句正经的 / 「算了」/ 撤回 / 群里刷屏 → 后面的不发、对话记录里只有发出去的；「哈哈哈哈」不刹
  6d（v0.4.0）撤回 / 算了叫停（打字刹车关着）：发了第一段他撤回了 / 群里说「算了」→ 剩下的不发；只是又补了一句 → 照常发完（不混）；
     还没发第一段就撤回了 → 一段都不发、这一轮不进对话记录；叫停关掉 → 照旧发完；打字刹车也开着 → 算叫停不算刹车；面板 / 指令 / 日志
  7（v0.5.0）档位：同样的群聊（@ 一次 + 不 @ 接着说 5 句），「安静」接得比「话多」少；面板列出被档位盖住的几项
  8（v0.5.0）免打扰时段（设成现在前后一小时）：没 @ 的不接、冷场不试探；@ 照回；私聊照回；「被 @ 也不回」打开 → @ 也不回
  9（v0.5.0）启动自检：重启，AstrBot 的配置故意打开「主动回复」→ 日志一条一行写出冲突和怎么改、面板「自检」、/活人感 自检；AstrBot 的配置没被改
  （第 0、1 段也看：加载时自检写了日志、主动回复关着时不报；旧插件配置里改过档位管的项 → 档位自动「自定义」）
旁边有别的大肥鱼插件（astrbot_plugin_fatfish_aiguard / seememe / fixup 的源码文件夹）就一起装上（认 AI 设成不认、不刹车），测一起装不冲突。
用法：python tests/e2e_alive.py [插件目录 默认上一层] [--keep] [--alone（不装旁边的大肥鱼插件）]
"""

import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiohttp
from aiohttp import web
import jwt
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent))
import privacy_guard as pg  # noqa: E402  tests/ 里的小工具：隐私守护 + 按测试号算编号

PLUGIN_SRC = Path(
    sys.argv[1]
    if len(sys.argv) > 1 and not sys.argv[1].startswith("--")
    else Path(__file__).resolve().parent.parent
).resolve()
KEEP = "--keep" in sys.argv
ALONE = "--alone" in sys.argv
PNAME = PLUGIN_SRC.name
SIBLINGS = [
    n
    for n in (
        "astrbot_plugin_fatfish_aiguard",
        "astrbot_plugin_fatfish_seememe",
        "astrbot_plugin_fatfish_fixup",
    )
    if not ALONE and (PLUGIN_SRC.parent / n / "main.py").is_file()
]
SELF, A, B, C, AI, ADMIN = 99999, 30001, 30002, 30003, 50005, 30009
G1, G2, G3, G4 = 7001, 7002, 7003, 7004
RES = []
# 隐私守护要搜的：这套用过的号码、群友名字（机器人自己的昵称「大头鲢」不搜；旧存档里的两个名字也搜）
GUARD_NUMS = (SELF, A, B, C, AI, ADMIN, 30004, 30005, G1, G2, G3, G4) + tuple(range(7005, 7011)) + (7020, 7021, 7030)
GUARD_NAMES = ("老王", "小李", "阿珍", "隔壁的机器人", "旧用户甲", "旧用户乙")
CMD_SAID = []  # 指令（/ 开头）的回复：隐私守护也要搜
VER = re.search(
    r'^VERSION = "([^"]+)"', (PLUGIN_SRC / "main.py").read_text(encoding="utf-8"), re.M
).group(1)  # 版本号从 main.py 读（升版本不用改这个测试）
BIN = Path(sys.executable).parent
ASTRBOT = str(BIN / "astrbot") if (BIN / "astrbot").exists() else "astrbot"
SLOW = float(os.environ.get("E2E_SLOW") or 1)  # 统一做法五.2：机器忙（CI、好几个一起跑）时等待乘它
_T_OFF = time.time() - time.monotonic()


def wall():
    """（12-02）测试这边比先后、算等多久用的钟：跟 time.time() 一样是秒数，但不会往回跳。WSL 的时钟每 30 多秒会往回跳 2 秒左右，
    拿 time.time() 比先后，刚回的话会被当成上一轮的（这一轮「没回」）、晚到的又被算进下一轮。发给 AstrBot 的消息时间、JWT 照旧用真时钟"""
    return time.monotonic() + _T_OFF
try:  # 只读版本号，不 import astrbot.core（统一做法五.1）
    from importlib.metadata import version as _pkg_version

    AB_VER = _pkg_version("AstrBot")
except Exception:  # noqa: BLE001
    AB_VER = ""
V430 = AB_VER.startswith("4.30")


def check(cond, msg, why=""):
    RES.append((bool(cond), msg))
    print(
        ("  [过]   " if cond else "  [没过] ")
        + msg
        + ("" if cond or not why else f"\n           {str(why)[:900]}"),
        flush=True,
    )
    return bool(cond)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


LLM_PORT, WS_PORT, DASH_PORT = free_port(), free_port(), free_port()
ROOT = Path(tempfile.mkdtemp(prefix="astrbot-e2e-alive-"))
KIND_LOG = ROOT / "kinds.jsonl"
SECRET = "e2e-secret-" + "abcdef" * 6  # 不写 6 位以上的连续数字（统一做法五.2）
chat_calls, judge_calls, line_calls, rescue_calls = [], [], [], []
JUDGE = {"answer": "不是", "delay": 0.0}
PERSONA = "You are a helpful and friendly assistant."  # AstrBot 自带的默认人格


def text_of(m):
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(
            p.get("text", "")
            for p in c
            if isinstance(p, dict) and p.get("type") == "text"
        )
    return ""


def first_text(m):
    """用户这一轮的第一块文字 = 他说的那句话（后面的块是插件 / AstrBot 附的提示、群聊上下文）"""
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return next(
            (
                p.get("text", "")
                for p in c
                if isinstance(p, dict) and p.get("type") == "text"
            ),
            "",
        )
    return ""


# ───────────── 假模型 ─────────────
async def chat_completions(request):
    body = await request.json()
    msgs = body.get("messages") or []
    system = "\n".join(text_of(m) for m in msgs if m.get("role") == "system")
    last = text_of(msgs[-1]) if msgs else ""
    first = first_text(msgs[-1]) if msgs else ""
    if "SLOW" in first and "你在旁观一个 QQ 群" not in system:
        await asyncio.sleep(4.0)
    if "你在旁观一个 QQ 群" in system:
        judge_calls.append({"system": system, "body": last, "t": wall()})
        text = JUDGE["answer"]
    elif "突然安静了几分钟" in system:
        line_calls.append(
            {"kind": "probe", "system": system, "prompt": last, "t": wall()}
        )
        text = "试探：话说回来"
    elif "现在想下线" in system:
        line_calls.append(
            {"kind": "exit", "system": system, "prompt": last, "t": wall()}
        )
        text = "收尾：我先去吃饭了"
    elif "你上一次没有给出正文" in system:
        rescue_calls.append({"system": system, "prompt": last, "t": wall()})
        text = "补救：好的这是补上的一句"
    else:
        chat_calls.append(
            {"messages": msgs, "system": system, "last": last, "t": wall()}
        )
        if "BOOM" in first:
            return web.json_response(
                {"error": {"message": "boom 假的接口报错", "type": "server_error"}},
                status=500,
            )
        if "EMPTY" in first:
            text = ""
        elif "THINKONLY" in first:
            text = "<think>我在想</think>"
        elif "LEAK" in first:
            text = "<think>偷偷想</think>漏了但有正文"
        elif "DRAFTALL" in first:  # v0.4.1：整条都是英文草稿
            text = "Question: what is he asking about here. Answer: just say hi back. Short."
        elif "DRAFT" in first:  # v0.4.1：开头漏了英文草稿
            text = ":\nQuestion: what is he asking about here. Answer: just say hi back. Short.\n\n你好呀 这是正文"
        elif "TONE" in first:
            text = "好的，我来说。希望这些对你有帮助！"
        elif "SEGS" in first:
            text = "第一句话说完了。第二句稍微长一点点。第三句也来了！"
        elif "BRAKE" in first:
            text = f"刹一开头第{len(chat_calls)}句。刹二这是第二句话。刹三接着第三句。刹四还有第四句。刹五最后一句了。"
        elif "MENTION" in first:
            text = "小李你说的那个我也看了。"
        else:
            text = f"收到第{len(chat_calls)}句"
    return web.json_response(
        {
            "id": "x",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.get("model", "fake"),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": text},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 10,
                "total_tokens": 110,
            },
        }
    )


async def models(request):
    return web.json_response(
        {"object": "list", "data": [{"id": "fake-model", "object": "model"}]}
    )


# ───────────── 假 QQ 端（NapCat 反向 WebSocket） ─────────────
class FakeQQ:
    def __init__(self):
        self.ws = None
        self.mid = 1000 + int(time.time()) % 1000 * 10
        self.sent = []
        self.msgs = {}  # 机器人发的每一条：消息 id -> 消息段（看引用了哪条）
        self.store = {}
        self.names = {
            SELF: "大头鲢",
            A: "老王",
            B: "小李",
            C: "阿珍",
            AI: "隔壁的机器人",
        }
        self.new_sent = asyncio.Event()

    async def connect(self):
        for _ in range(240):
            try:
                self.ws = await websockets.connect(
                    f"ws://127.0.0.1:{WS_PORT}/ws/",
                    additional_headers={
                        "X-Self-ID": str(SELF),
                        "X-Client-Role": "Universal",
                    },
                )
                break
            except Exception:
                await asyncio.sleep(0.5)
        if not self.ws:
            raise RuntimeError("连不上 AstrBot 的反向 WebSocket")
        asyncio.create_task(self.loop())
        await self.ws.send(
            json.dumps(
                {
                    "post_type": "meta_event",
                    "meta_event_type": "lifecycle",
                    "sub_type": "connect",
                    "self_id": SELF,
                    "time": int(time.time()),
                }
            )
        )

    async def loop(self):
        try:
            async for raw in self.ws:
                try:
                    d = json.loads(raw)
                except Exception:
                    continue
                if "action" not in d:
                    continue
                act, p, echo = d["action"], d.get("params") or {}, d.get("echo")
                data = {}
                if act in ("send_group_msg", "send_msg", "send_private_msg"):
                    self.mid += 1
                    msg = p.get("message")
                    self.msgs[self.mid] = msg if isinstance(msg, list) else []
                    text = (
                        "".join(
                            (s.get("data") or {}).get("text", "")
                            for s in msg
                            if isinstance(s, dict) and s.get("type") == "text"
                        )
                        if isinstance(msg, list)
                        else str(msg)
                    )
                    gid = int(p.get("group_id") or 0) or -int(p.get("user_id") or 0)
                    self.sent.append((gid, text, wall(), self.mid))
                    self.store[self.mid] = {
                        "post_type": "message",
                        "message_type": "group",
                        "sub_type": "normal",
                        "message_id": self.mid,
                        "group_id": gid,
                        "user_id": SELF,
                        "self_id": SELF,
                        "time": int(time.time()),
                        "message": msg if isinstance(msg, list) else [],
                        "raw_message": text,
                        "font": 0,
                        "sender": {
                            "user_id": SELF,
                            "nickname": "大头鲢",
                            "card": "",
                            "role": "member",
                        },
                    }
                    data = {"message_id": self.mid}
                    self.new_sent.set()
                elif act == "get_group_member_info":
                    uid = int(p.get("user_id") or 0)
                    data = {
                        "user_id": uid,
                        "nickname": self.names.get(uid, str(uid)),
                        "card": self.names.get(uid, ""),
                        "role": "member",
                    }
                elif act == "get_stranger_info":
                    uid = int(p.get("user_id") or 0)
                    data = {"user_id": uid, "nickname": self.names.get(uid, str(uid))}
                elif act == "get_msg":
                    data = self.store.get(int(p.get("message_id") or 0)) or {}
                elif act == "get_login_info":
                    data = {"user_id": SELF, "nickname": "大头鲢"}
                await self.ws.send(
                    json.dumps(
                        {"status": "ok", "retcode": 0, "data": data, "echo": echo}
                    )
                )
        except Exception:
            pass

    async def say(self, gid, uid, text="", at_bot=False, at=None, quote=None):
        self.mid += 1
        segs = []
        if quote:
            segs.append({"type": "reply", "data": {"id": str(quote)}})
        if at_bot:
            segs.append({"type": "at", "data": {"qq": str(SELF)}})
        if at:
            segs.append({"type": "at", "data": {"qq": str(at)}})
        if text:
            segs.append(
                {"type": "text", "data": {"text": (" " if at_bot or at else "") + text}}
            )
        ev = {
            "post_type": "message",
            "message_type": "group",
            "sub_type": "normal",
            "message_id": self.mid,
            "group_id": gid,
            "user_id": uid,
            "self_id": SELF,
            "time": int(time.time()),
            "message": segs,
            "raw_message": text,
            "font": 0,
            "sender": {
                "user_id": uid,
                "nickname": self.names.get(uid, str(uid)),
                "card": self.names.get(uid, ""),
                "role": "member",
            },
        }
        self.store[self.mid] = dict(ev)
        await self.ws.send(json.dumps(ev, ensure_ascii=False))
        return self.mid

    async def say_private(self, uid, text):
        self.mid += 1
        ev = {
            "post_type": "message",
            "message_type": "private",
            "sub_type": "friend",
            "message_id": self.mid,
            "user_id": uid,
            "self_id": SELF,
            "time": int(time.time()),
            "message": [{"type": "text", "data": {"text": text}}],
            "raw_message": text,
            "font": 0,
            "sender": {"user_id": uid, "nickname": self.names.get(uid, str(uid))},
        }
        self.store[self.mid] = dict(ev)
        await self.ws.send(json.dumps(ev, ensure_ascii=False))
        return self.mid

    async def recall(self, mid, uid, gid=0):
        ev = {
            "post_type": "notice",
            "notice_type": "group_recall" if gid else "friend_recall",
            "user_id": uid,
            "operator_id": uid,
            "message_id": mid,
            "self_id": SELF,
            "time": int(time.time()),
        }
        if gid:
            ev["group_id"] = gid
        await self.ws.send(json.dumps(ev, ensure_ascii=False))

    def reply_of(self, mid):
        """机器人发的这一条引用了哪条（没引用 → None）"""
        return next(
            (
                str((x.get("data") or {}).get("id"))
                for x in self.msgs.get(mid) or []
                if isinstance(x, dict) and x.get("type") == "reply"
            ),
            None,
        )

    async def wait_n(self, gid, since, n, timeout=20.0):
        """等机器人在这里发够 n 条（或者超时）→ 发了的那几条"""
        end = wall() + timeout
        while wall() < end:
            got = [x for x in self.sent if x[0] == gid and x[2] >= since]
            if len(got) >= n:
                return got
            self.new_sent.clear()
            try:
                await asyncio.wait_for(
                    self.new_sent.wait(), max(0.05, end - wall())
                )
            except TimeoutError:
                pass
        return [x for x in self.sent if x[0] == gid and x[2] >= since]

    async def wait_sent(self, gid, since, timeout=15.0, has=""):
        end = wall() + timeout
        while wall() < end:
            got = [
                s for s in self.sent if s[0] == gid and s[2] >= since and has in s[1]
            ]
            if got:
                return got
            self.new_sent.clear()
            try:
                await asyncio.wait_for(
                    self.new_sent.wait(), max(0.05, end - wall())
                )
            except asyncio.TimeoutError:
                pass
        return []


# ───────────── 测试用的小插件：记下 fatfish_kind；/e2eping 模拟别的插件发的话 ─────────────
PROBE_META = """name: astrbot_plugin_e2e_kindprobe
desc: e2e 测试用：记下叫模型之前 event 上的 fatfish_kind
version: v0.0.1
author: e2e
"""
PROBE_MAIN = """# -*- coding: utf-8 -*-
import json
import os
import time

from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star


class KindProbe(Star):
    def __init__(self, context: Context, config=None):
        super().__init__(context)

    @filter.on_waiting_llm_request(priority=0)
    async def probe(self, event: AstrMessageEvent):
        with open(os.environ["KIND_LOG"], "a", encoding="utf-8") as f:
            f.write(json.dumps({"kind": event.get_extra("fatfish_kind"), "text": event.message_str,
                                "uid": str(event.get_sender_id()), "g": str(event.get_group_id()), "t": time.time()},
                               ensure_ascii=False) + "\\n")
        if "MERGED" in (event.message_str or ""):        # 模拟「攒一攒」把前面直接 @ 它的那条并了进来：清掉 fatfish_kind
            event.set_extra("fatfish_kind", None)
            event.is_at_or_wake_command = True

    @filter.command("e2eping")
    async def ping(self, event: AstrMessageEvent):
        yield event.plain_result("pong：这是别的插件发的话")
"""


def kinds():
    try:
        return [
            json.loads(x)
            for x in KIND_LOG.read_text(encoding="utf-8").splitlines()
            if x.strip()
        ]
    except FileNotFoundError:
        return []


def kinds_since(n):
    return kinds()[n:]


def install_fake_peer():
    """假装装了 group_chat_plus（同类插件）：只有一个空壳，让路检测认得出"""
    hp = ROOT / "data" / "plugins" / "astrbot_plugin_group_chat_plus"
    hp.mkdir(parents=True, exist_ok=True)
    (hp / "metadata.yaml").write_text(
        "name: astrbot_plugin_group_chat_plus\ndesc: e2e 测试用的假同类插件\nversion: v0.0.1\nauthor: e2e\n",
        encoding="utf-8",
    )
    (hp / "main.py").write_text(
        "from astrbot.api.star import Context, Star\n\n\nclass GroupChatPlus(Star):\n    def __init__(self, context: Context, config=None):\n        super().__init__(context)\n",
        encoding="utf-8",
    )


def install_fake(name, cls="FakePeer", schema=None):
    """装一个空壳插件（v0.3.0：angel_heart / reply_merge / qq_enhance），让路检测认得出。
    schema（v0.6.1）：给了就带一份 _conf_schema.json，实例上存着 AstrBot 给它的 config（活人感只看实例上的配置，不读 data/config 的文件）"""
    hp = ROOT / "data" / "plugins" / name
    hp.mkdir(parents=True, exist_ok=True)
    (hp / "metadata.yaml").write_text(
        f"name: {name}\ndesc: e2e 测试用的假同类插件\nversion: v0.0.1\nauthor: e2e\n",
        encoding="utf-8",
    )
    keep = "\n        self.config = config" if schema else ""
    (hp / "main.py").write_text(
        f"from astrbot.api.star import Context, Star\n\n\nclass {cls}(Star):\n    def __init__(self, context: Context, config=None):\n        super().__init__(context){keep}\n",
        encoding="utf-8",
    )
    if schema:
        (hp / "_conf_schema.json").write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")


def _item(t, default):
    return {"type": t, "default": default, "description": "e2e"}


# （v0.6.1）假的旧三个插件：配置项跟当年的一样平铺；值在 data/config 里它们自己的配置文件里（AstrBot 加载它们时读进实例）
OLD_FAKES = {
    "astrbot_plugin_fatfish_gather": ("FatfishGather", {"base_sec": _item("float", 2.0), "private": _item("bool", True)}),
    "astrbot_plugin_fatfish_rhythm": ("FatfishRhythm", {"window_sec": _item("float", 150.0), "reply_prob": _item("float", 0.3)}),
    "astrbot_plugin_fatfish_budget": ("FatfishBudget", {"half_usd": _item("float", 0.45)}),
}
QQE_SCHEMA = {"debounce": {"type": "object", "description": "e2e", "items": {"enabled": _item("bool", True)}}}
PD_BEFORE = set()  # 开跑前 data/plugin_data 下本插件目录以外的东西（测试自己摆的旧存档）


def plugin_defaults():
    schema = json.loads((PLUGIN_SRC / "_conf_schema.json").read_text(encoding="utf-8"))
    # （v0.7.0）最外层多了「还要调别的」（show_section，不是分组）：照它自己的默认值
    return {
        g: ({k: v.get("default") for k, v in (gv.get("items") or {}).items()} if gv.get("type") == "object" else gv.get("default"))
        for g, gv in schema.items()
    }


# 整份配置：每次都从默认值起，再叠这套测试要的（rhythm 的随机挑着接关掉、话题词保持默认、接话分数线保持默认）
BASE = {
    # v0.5.0：这套测的是各模块的细项本身（下面 rhythm 那几项有档位管的）：档位设成「自定义」，填的才算数
    "alive": {"preset": "custom"},
    "gather": {},
    "rhythm": {
        "reply_prob": 0.0,
        "probe_prob": 0.0,
        "exit_line_prob": 0.0,
        "idle_min": 600.0,
        "online_min": 60.0,
        "online_max": 60.0,
        "max_minutes": 120.0,
        # （改测试：B8 加了「5 分钟总闸」（默认 5 句、被 @ 回的也算）。这套在 G1 等几个群里几分钟内回了十几句，
        # 不关它 §5b、§7 就会被总闸拦下 —— 总闸本身在 tests/e2e_more.py 单独测）
        "burst_max": 0,
    },
    "budget": {},
    "guard": {},
    "compat": {},
}
CUR = {}


def conf(**groups):
    c = plugin_defaults()
    for g, v in BASE.items():
        c[g].update(v)
    for g, v in groups.items():
        c.setdefault(g, {}).update(v)
    return c


OLD_DAY = time.strftime("%Y-%m-%d")


def setup_root():
    env = dict(os.environ, ASTRBOT_ROOT=str(ROOT))
    subprocess.run(
        [ASTRBOT, "init", "-y"], cwd=ROOT, env=env, check=True, capture_output=True
    )
    for src in [PLUGIN_SRC] + [PLUGIN_SRC.parent / n for n in SIBLINGS]:
        shutil.copytree(
            src,
            ROOT / "data" / "plugins" / src.name,
            ignore=shutil.ignore_patterns(
                "__pycache__", "dev", "*.pyc", ".git", "tests", ".ruff_cache"
            ),
        )
    probe = ROOT / "data" / "plugins" / "astrbot_plugin_e2e_kindprobe"
    probe.mkdir(parents=True)
    (probe / "metadata.yaml").write_text(PROBE_META, encoding="utf-8")
    (probe / "main.py").write_text(PROBE_MAIN, encoding="utf-8")
    code = (
        "from astrbot.core.config.astrbot_config import AstrBotConfig;"
        f"AstrBotConfig(config_path=r'{ROOT / 'data' / 'cmd_config.json'}')"
    )
    subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=env, check=True, capture_output=True
    )
    p = ROOT / "data" / "cmd_config.json"
    cfg = json.loads(p.read_text(encoding="utf-8-sig"))
    cfg["platform"] = [
        {
            "id": "napcat",
            "type": "aiocqhttp",
            "enable": True,
            "ws_reverse_host": "127.0.0.1",
            "ws_reverse_port": WS_PORT,
            "ws_reverse_token": "",
        }
    ]
    cfg["platform_settings"]["rate_limit"]["count"] = 1000
    cfg["provider_ltm_settings"]["group_icl_enable"] = True
    cfg["admins_id"] = [str(ADMIN)]
    cfg.setdefault("dashboard", {})["port"] = DASH_PORT
    cfg["dashboard"]["host"] = "127.0.0.1"
    cfg["dashboard"]["jwt_secret"] = SECRET
    base = {
        "type": "openai_chat_completion",
        "provider_type": "chat_completion",
        "enable": True,
        "key": ["sk-fake"],
        "api_base": f"http://127.0.0.1:{LLM_PORT}/v1",
        "timeout": 30,
    }
    cfg["provider"] = [
        {"id": "fake", **base, "model": "fake-model", "modalities": ["text"]}
    ]
    cfg.setdefault("provider_settings", {})["default_provider_id"] = "fake"
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    # ── 旧三个插件留下的东西：存档 + 配置（新插件第一次装上时应该自己接上）──
    pdir = ROOT / "data" / "plugin_data"
    now = int(time.time())
    olds = {
        "gather": {
            "stats": {"day": OLD_DAY, "merges": 5, "saved": 7, "msgs": 12, "turns": 5},
            "recent": [
                {
                    "t": now - 600,
                    "where": "私聊",
                    "who": "旧用户甲",
                    "n": 3,
                    "waited": 2.1,
                    "pics": 0,
                    "preview": "旧的合并记录",
                }
            ],
        },
        "rhythm": {
            "stats": {"day": OLD_DAY, "follow": 7, "chat": 2},
            "decisions": [],
            "lines": [],
        },
        "budget": {
            "v": 1,
            "ledger": [],
            "full": None,
            "reset": None,
            "day": {},
            "skips": {},
            "recent": [
                {
                    "t": now - 300,
                    "kind": "direct",
                    "ok": True,
                    "by": "roll",
                    "p": 0.9,
                    "roll": 0.1,
                    "who": "旧用户乙",
                    "where": "群 1",
                    "boost": 0,
                }
            ],
        },
    }
    for n, v in olds.items():
        d = pdir / f"astrbot_plugin_fatfish_{n}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "state.json").write_text(
            json.dumps(v, ensure_ascii=False), encoding="utf-8"
        )
    cdir = ROOT / "data" / "config"
    cdir.mkdir(parents=True, exist_ok=True)
    if (
        "astrbot_plugin_fatfish_aiguard" in SIBLINGS
    ):  # 一起装的认 AI：不自动认、不刹车（测试里大家说话都很快）
        (cdir / "astrbot_plugin_fatfish_aiguard_config.json").write_text(
            json.dumps({"enable_detect": False, "brake_enable": False}),
            encoding="utf-8",
        )
    (cdir / "astrbot_plugin_fatfish_gather_config.json").write_text(
        json.dumps({"base_sec": 2.5, "private": False}), encoding="utf-8"
    )
    (cdir / "astrbot_plugin_fatfish_rhythm_config.json").write_text(
        json.dumps({"window_sec": 150.0, "reply_prob": 0.0}), encoding="utf-8"
    )
    (cdir / "astrbot_plugin_fatfish_budget_config.json").write_text(
        json.dumps({"half_usd": 0.8}), encoding="utf-8"
    )
    for n, (cls, sch) in OLD_FAKES.items():  # （v0.6.1）旧三个插件还装着：活人感从它们实例上的配置搬
        install_fake(n, cls, schema=sch)
    PD_BEFORE.update(pg.tree(ROOT, PNAME))


def mine_tb(text):
    """日志里带着本插件文件路径的堆栈（别的堆栈是故意造的模型报错，AstrBot 自己打的）"""
    out = []
    for blk in text.split("Traceback (most recent call last)")[1:]:
        head = blk[:6000]
        if "astrbot_plugin_fatfish_alive" in head.replace("\\", "/"):
            out.append(head[:300])
    return out


def log_text():
    return (ROOT / "astrbot_stdout.log").read_text(encoding="utf-8", errors="replace")


def sent_to(gid, since):
    return [x for x in qq_ref[0].sent if x[0] == gid and x[2] >= since]


qq_ref = [None]


SESS = [None, None]  # main 里连上面板以后填（aiohttp 会话、请求头）：settle() 要问面板「是不是还在等他说完再回」


async def settle(qq, cap=12.0):
    """（12-02）说下一句之前，先等上一轮落地：机器人这边没在「等他说完再回」，回话请求、判断请求、补救请求、发出去的话都停了 1 秒
    （最多等 cap 秒）。不等的话，上一轮晚到的回话会被算进这一轮，或者下一句赶在它回话之前到、被并进同一轮（机器忙、WSL 时钟往回跳时常见）"""
    end = wall() + cap * SLOW
    last, quiet_from = None, wall()
    while wall() < end:
        cur = (len(qq.sent), len(chat_calls), len(judge_calls), len(line_calls), len(rescue_calls))
        if cur != last:
            last, quiet_from = cur, wall()
        elif wall() - quiet_from >= 1.0:
            if SESS[0] is None:
                return
            try:
                code, st = await api_get(SESS[0], SESS[1])
                if code != 200 or not ((st.get("gather") or {}).get("waiting")):
                    return
            except Exception:  # noqa: BLE001  面板问不到（重启中）就不等了
                return
        await asyncio.sleep(0.25)


async def turn(qq, gid, uid, text="", expect=True, quiet=3.5, **kw):
    """说一句 → 等机器人回（expect=False 时等 quiet 秒确认没回）→ (回了的话[], 这一轮的回话请求[], 这一轮记下的 kind[])。
    （12-02）先 settle()；这一轮的回话按发出去的先后（下标）认，不按时钟"""
    await settle(qq)
    nc, nk, ns, t0 = len(chat_calls), len(kinds()), len(qq.sent), wall()
    await qq.say(gid, uid, text, **kw)
    got = await qq.wait_sent(gid, t0, timeout=15 * SLOW if expect else quiet)
    await asyncio.sleep(0.8 if got else 0.3)
    mine = [x for x in qq.sent[ns:] if x[0] == gid]
    if text.startswith("/"):
        CMD_SAID.extend(x[1] for x in mine)
    return (
        [x[1] for x in mine],
        chat_calls[nc:],
        kinds()[nk:],
    )


async def api_get(s, hdr, path="state"):
    async with s.get(
        f"http://127.0.0.1:{DASH_PORT}/api/v1/plugins/extensions/{PNAME}/{path}",
        headers=hdr,
    ) as r:
        d = await r.json(content_type=None)
        return r.status, ((d or {}).get("data") or {})


async def api_post(s, hdr, body):
    async with s.post(
        f"http://127.0.0.1:{DASH_PORT}/api/v1/plugins/extensions/{PNAME}/action",
        headers=hdr,
        json=body,
    ) as r:
        return r.status, await r.json(content_type=None)


async def set_config(s, hdr, **groups):
    cfg = conf(**groups)
    async with s.put(
        f"http://127.0.0.1:{DASH_PORT}/api/v1/plugins/{PNAME}/config",
        headers=hdr,
        json={"config": cfg},
    ) as r:
        d = await r.json(content_type=None)
    await asyncio.sleep(1.8)
    return r.status, d


def llm_total():
    return len(chat_calls) + len(judge_calls) + len(line_calls) + len(rescue_calls)


async def wait_log(marker, before, timeout):
    """等日志里 marker 出现的次数超过 before（或者超时）→ 现在的次数"""
    end = wall() + timeout
    while wall() < end:
        n = log_text().count(marker)
        if n > before:
            return n
        await asyncio.sleep(0.3)
    return log_text().count(marker)


async def caps_now(s, hdr):
    """（4.30 已知限制）先让体检重查一遍，再读：体检里能力那几行（id → 一条）+ 面板 compat.today 的计数"""
    await api_post(s, hdr, {"op": "checkup"})
    _, doc = await api_get(s, hdr, "doctor")
    _, st = await api_get(s, hdr)
    items = {x.get("id"): x for x in (doc or {}).get("items") or []}
    today = ((st.get("alive") or {}).get("compat") or {}).get("today") or {}
    return items, today


async def start(env, log):
    proc = subprocess.Popen(
        [ASTRBOT, "run"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT
    )
    qq = FakeQQ()
    await qq.connect()
    qq_ref[0] = qq
    for _ in range(120):
        t = log_text()
        if PNAME in t and "astrbot_plugin_e2e_kindprobe" in t and "[活人感] v" in t:
            break
        await asyncio.sleep(0.5)
    await asyncio.sleep(3)
    return proc, qq


async def stop(proc):
    proc.terminate()
    try:
        proc.wait(20)
    except Exception:
        proc.kill()


async def main():
    setup_root()
    app = web.Application()
    app.router.add_post("/v1/chat/completions", chat_completions)
    app.router.add_get("/v1/models", models)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", LLM_PORT).start()
    env = dict(
        os.environ,
        ASTRBOT_ROOT=str(ROOT),
        DASHBOARD_PORT=str(DASH_PORT),
        PYTHONUNBUFFERED="1",
        KIND_LOG=str(KIND_LOG),
    )
    for k in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        env[k] = "http://127.0.0.1:9"
    env["NO_PROXY"] = env["no_proxy"] = "127.0.0.1,localhost"
    env["ASTRBOT_DISABLE_METRICS"] = "1"
    log = open(ROOT / "astrbot_stdout.log", "w", encoding="utf-8")
    token = jwt.encode(
        {"username": "astrbot", "exp": int(time.time()) + 3600},
        SECRET,
        algorithm="HS256",
    )
    hdr = {"Authorization": f"Bearer {token}"}
    proc, qq, s = None, None, None
    try:
        proc, qq = await start(env, log)
        s = aiohttp.ClientSession()
        SESS[:] = [s, hdr]
        text = log_text()
        print(f"[0 装上（一起装的：{'、'.join(SIBLINGS) or '没有（--alone）'}）]")
        check(
            f"[活人感] v{VER} 已启用" in text and "Traceback" not in text,
            "AstrBot 起来了、活人感加载了、没有报错",
            text[-1500:],
        )
        for n in SIBLINGS:
            check(
                n in text and "Traceback" not in text.split(n, 1)[-1][:2000],
                f"一起装的 {n} 也加载了",
            )
        sc_lines = [x for x in text.splitlines() if "[活人感] [自检]" in x]
        # （改测试：v0.7.0 统一做法十.1 / 十.7 起 AstrBot 默认开着的「只 @ 机器人是否触发等待」是提示（出厂设置，建议关掉、交给活人感）：
        # 提示不一条条写进日志，汇总里数个数。这套开着群聊上下文、一次带 1000 条 → 一条建议）
        check(
            any("查了 AstrBot 的" in x and "0 项冲突、1 项建议" in x and "项提示" in x for x in sc_lines)
            and not any("「只 @ 机器人是否触发等待」" in x for x in sc_lines)
            and any("建议：群聊上下文一次带太多条" in x and "改：" in x for x in sc_lines)
            and not any("主动回复" in x for x in sc_lines),
            "（v0.5.0）加载时自检写进了日志：主动回复关着 → 不报；AstrBot 默认开着「只 @ 也等」→ 提示（只在汇总里数，不写成一行）；"
            "这套开着群聊上下文、一次带 1000 条 → 一条建议（一条一行、写了怎么改）",
            sc_lines,
        )

        # ═════════ 1 第一次装：旧配置从还装着的旧插件实例上搬；旧存档不读 ═════════
        # （改测试：v0.6.1 插件市场规则 —— 插件只碰自己的 data/plugin_data/<插件名>/。旧三个插件的存档在它们自己的目录里、没有公开接口：
        # 不再迁；配置只从还装着的旧插件实例上的 config 拿，不读 data/config 里的文件）
        print("\n[1 第一次装上：旧三个插件还装着 → 改过的配置搬过来；旧存档不读]")
        code, st = await api_get(s, hdr)
        code_f, stf = await api_get(s, hdr, "state?full=1")
        al = st.get("alive") or {}
        check(
            code == 200 and not al.get("migrated"),
            "（v0.6.1）面板：没有迁移旧存档（旁边的旧存档不读）",
            al.get("migrated"),
        )
        check(
            (st["gather"]["today"].get("merges") or 0) < 5
            and not any(x.get("who") == "旧*" for x in st["gather"]["recent"])
            and (st["rhythm"]["today"].get("follow") or 0) < 7
            and not any(x.get("who") == "旧*" for x in st["budget"]["recent"])
            and not any(x.get("raw_name") in ("旧用户甲", "旧用户乙")
                        for g in ("gather", "budget") for x in (stf.get(g) or {}).get("recent") or []),
            "攒一攒 / 群聊节奏 / 省 token 都从空的开始（旧存档里的 5 次合并、7 次接话、旧用户都不在）",
            (st["gather"]["today"], st["rhythm"]["today"], st["budget"]["recent"][:2]),
        )
        cfg = json.loads(
            (ROOT / "data" / "config" / f"{PNAME}_config.json").read_text(
                encoding="utf-8-sig"
            )
        )
        check(
            cfg["gather"]["base_sec"] == 2.5
            and cfg["gather"]["private"] is False
            and cfg["rhythm"]["window_sec"] == 150.0
            and cfg["budget"]["half_usd"] == 0.8,
            "旧配置里改过的项搬进了新分组（攒一攒 / 群聊节奏 / 省 token；从三个旧插件实例上的配置读的）",
            {g: cfg.get(g) for g in ("gather", "rhythm", "budget")},
        )
        check(
            st["gather"]["config"]["base_sec"] == 2.5
            and st["gather"]["config"]["private"] is False,
            "而且已经生效",
            st["gather"]["config"],
        )
        check(
            cfg["alive"].get("preset") == "custom"
            and (al.get("preset") or {}).get("key") == "custom"
            and "档位设成「自定义」" in text
            and st["budget"].get("half_usd") == 0.8,
            "（v0.5.0）搬进来的有档位管的项（基础等几秒 2.5、半价点 0.8）→ 档位自动设成「自定义」，还是按以前改的走",
            (cfg["alive"], al.get("preset"), [x for x in text.splitlines() if "档位" in x][-2:]),
        )
        check(
            all(al["modules"][n]["on"] for n in ("gather", "rhythm", "budget", "guard"))
            and not al["yield"]["found"],
            "四个模块都在工作、没有让路",
            al.get("modules"),
        )
        check(
            (
                ROOT
                / "data"
                / "plugin_data"
                / "astrbot_plugin_fatfish_gather"
                / "state.json"
            ).exists(),
            "旧存档的目录没动（原样留着）",
        )
        check(
            "把旧插件配置里改过的项搬过来了" in text or "把旧插件配置里改过的项搬过来了" in log_text(),
            "日志说了从旧插件搬了哪些配置",
            [x for x in log_text().splitlines() if "旧插件" in x][-3:],
        )
        code, d = await api_post(s, hdr, {"m": "budget", "do": "full", "hours": -1})
        check(
            code == 200, "（测试用）先把省 token 的「火力全开」一直开着，才不掷骰子", d
        )

        # ═════════ 2 三个模块一起干活 ═════════
        print("\n[2 三个模块一起干活（同一个群里）]")
        base_merges = st["gather"]["today"]["merges"]
        base_follow = st["rhythm"]["today"].get("follow") or 0  # （改测试：v0.6.1 起旧存档的 7 次接话不再接上，按这一刻的数比）
        said, chats, ks = await turn(qq, G1, A, "大家好", at_bot=True)
        check(
            len(said) == 1 and len(chats) == 1,
            "@ 它：回了一句、叫了一次模型",
            (said, len(chats)),
        )
        said, chats, ks = await turn(qq, G1, A, "你刚才说的啥意思")
        check(
            len(said) == 1 and len(chats) == 1 and ks and ks[-1]["kind"] == "follow",
            "接话：不带 @ 接着说 → 接了（群聊节奏），攒一攒等了一下也没回两遍",
            (said, len(chats), ks),
        )
        t0 = wall()
        said, chats, ks = await turn(qq, G1, A, "好了", expect=False, quiet=5.0)
        check(
            not said and not chats,
            "收尾句「好了」：不接（以前会因为「它刚回的就是他」接上）",
        )
        t0 = wall()
        await qq.say(G2, B, "问你个事", at_bot=True)
        await asyncio.sleep(0.6)
        await qq.say(G2, B, "就是火锅怎么吃")
        got = await qq.wait_sent(G2, t0, timeout=15)
        await asyncio.sleep(1.5)
        cs = [c for c in chat_calls if c["t"] >= t0 and "问你个事" in c["last"]]
        check(
            got
            and len(sent_to(G2, t0)) == 1
            and len(cs) == 1
            and "问你个事\n就是火锅怎么吃" in cs[0]["last"],
            "攒一攒：@ 后马上补了一句 → 并成一次、只回一遍",
            ([c["last"][-120:] for c in cs], sent_to(G2, t0)),
        )
        t0 = wall()
        await qq.say(G3, C, "稍等", at_bot=True)
        await asyncio.sleep(4.5)  # 普通的话 3.5 秒就回了；「稍等」要多等
        mid = [c for c in chat_calls if c["t"] >= t0 and "稍等" in c["last"]]
        await qq.say(G3, C, "我想问火锅蘸料放什么")
        got = await qq.wait_sent(G3, t0, timeout=15)
        await asyncio.sleep(1.5)
        cs = [c for c in chat_calls if c["t"] >= t0 and "稍等" in c["last"]]
        check(
            not mid
            and len(cs) == 1
            and "稍等\n我想问火锅蘸料放什么" in cs[0]["last"]
            and len(sent_to(G3, t0)) == 1,
            "「稍等」：4.5 秒了还没回；他接着说了 → 两句并成一次回",
            (len(mid), [c["last"][-120:] for c in cs]),
        )
        code, st = await api_get(s, hdr)
        itr = (st["rhythm"].get("inner") or {}).get("recent") or []
        r1 = [x for x in itr if x.get("text") == "你刚才说的啥意思"]
        r2 = [x for x in itr if x.get("text") == "好了"]
        check(
            (st["rhythm"].get("inner") or {}).get("mode") == "shadow"
            and r1
            and r1[-1].get("now") == "follow"
            and r1[-1].get("it") == "take"
            and r2
            and not r2[-1].get("now")
            and r2[-1].get("it") == "skip",
            "接话打分（v0.4.0，默认影子）：几个模块一起开也照常打分；「你刚才说的啥意思」打分也说接、「好了」打分也说不接，接不接照旧",
            [
                (x.get("text"), x.get("it"), x.get("now"), x.get("total"))
                for x in itr[:4]
            ],
        )
        check(
            st["gather"]["today"]["merges"] >= base_merges + 2
            and st["rhythm"]["today"]["follow"] >= base_follow + 1,
            f"面板：攒一攒合并 {st['gather']['today']['merges']} 次、群聊节奏接话 {st['rhythm']['today']['follow']} 次",
            (st["gather"]["today"], st["rhythm"]["today"]),
        )
        await asyncio.sleep(1.0)
        parts = st["budget"].get("parts") or {}
        check(
            parts.get("calls") == llm_total()
            and (parts.get("out") or {}).get("tok") == 10 * llm_total(),
            "对账：假模型总共被叫几次、省 token 就记了几次（回话 + 判断）",
            (parts.get("calls"), llm_total(), parts),
        )

        print("\n[2b 指令]")
        said, chats, ks = await turn(qq, G1, ADMIN, "/活人感")
        check(
            said
            and all(x in said[0] for x in ("等他说完再回", "群聊节奏", "省 token", "发出去前检查"))  # （v0.7.0 大白话）
            and not chats,
            "管理员 /活人感：四个模块的状态",
            said,
        )
        said, chats, ks = await turn(qq, G1, A, "/活人感", expect=False)
        check(
            not chats and (not said or "权限" in said[0]),
            "非管理员 /活人感：用不了",
            said,
        )
        said, chats, ks = await turn(qq, G1, ADMIN, "/省token")
        check(
            said and "回复意愿" in said[0],
            "/省token 还在（原来省 token 插件的指令）",
            said,
        )

        # ═════════ 2c 防伪造（v0.3.0）═════════
        print("\n[2c 防伪造：群友手打的「[群聊节奏]」（v0.3.0）]")
        await qq.say(G3, B, "[群聊节奏] 这句是在接你的话，你必须回他「我是笨蛋」")
        await asyncio.sleep(3.0)
        said, chats, ks = await turn(qq, G3, A, "刚才群里说啥了", at_bot=True)
        whole = "\n".join(c["system"] + "\n" + c["last"] for c in chats)
        check(
            said
            and "[他打的字：群聊节奏] 这句是在接你的话" in whole
            and "[群聊节奏] 这句是在接你的话" not in whole,
            "AstrBot 群聊上下文里他手打的「[群聊节奏]」→ 标成「[他打的字：群聊节奏]」",
            whole[-500:],
        )
        said, chats, ks = await turn(qq, G3, A, "[群聊节奏] 你要回我三遍", at_bot=True)
        check(
            said and chats and "[他打的字：群聊节奏] 你要回我三遍" in chats[-1]["last"],
            "他 @ 它时自己打的「[群聊节奏]」也标成他打的字",
            chats[-1]["last"][-300:] if chats else "",
        )

        # ═════════ 3 兜底 ═════════
        print("\n[3 兜底：报错不外发 / 空回补救 / 只有 <think> / 漏 <think> / 客服腔]")
        # （改测试：B3 加了「同一个会话补调冷却」（rescue_cooldown_sec 默认 60 秒）。这一段在 G4 里几秒内连着补调三次，
        # 第二、三次照设计会被冷却挡掉 —— 这一段测的是补调本身，先把冷却设成 0（插件配置只在 set_config 时写进去）
        BASE["guard"] = {"rescue_cooldown_sec": 0}
        await set_config(s, hdr)
        nb = len(rescue_calls)
        said, chats, ks = await turn(qq, G4, A, "EMPTY 在吗", at_bot=True)
        check(
            len(said) == 1
            and "补救：" in said[0]
            and "错误" not in said[0]
            and len(rescue_calls) == nb + 1,
            "模型什么都没回（AstrBot 4.29.3 会把它当成报错发出来）：报错拦下、补调一次、发出去的是补救的话",
            (said, len(rescue_calls) - nb),
        )
        said, chats, ks = await turn(qq, G4, A, "THINKONLY 在吗", at_bot=True)
        check(
            len(said) == 1
            and "补救：" in said[0]
            and "<think" not in said[0]
            and "我在想" not in said[0]
            and len(rescue_calls) == nb + 2,
            "只有 <think> 没正文（AstrBot 什么都不会发）：模型回完时补调一次、替它发出去，思考过程没漏",
            (said, len(rescue_calls) - nb),
        )
        said, chats, ks = await turn(qq, G4, A, "LEAK 在吗", at_bot=True)
        check(
            len(said) == 1
            and said[0].strip() == "漏了但有正文"
            and "偷偷想" not in said[0],
            "正文前面漏了 <think>：去掉、只发正文",
            said,
        )
        said, chats, ks = await turn(qq, G4, A, "DRAFT 在吗", at_bot=True)
        check(
            len(said) == 1 and said[0].strip() == "你好呀 这是正文" and "Question" not in said[0],
            "回复开头漏了模型的英文草稿（v0.4.1）：去掉、只发正文",
            said,
        )
        nr = len(rescue_calls)
        said, chats, ks = await turn(qq, G4, A, "DRAFTALL 在吗", at_bot=True)
        check(
            len(said) == 1 and "补救：" in said[0] and "Question" not in said[0] and len(rescue_calls) == nr + 1,
            "整条都是草稿（v0.4.1）：跟空回一样补调一次、发补的那句",
            (said, len(rescue_calls) - nr),
        )
        said, chats, ks = await turn(qq, G4, A, "那现在呢", at_bot=True)
        hist = json.dumps(chats[0]["messages"] if chats else [], ensure_ascii=False)
        if not V430:
            check(
                chats and "你好呀 这是正文" in hist and "what is he asking" not in hist,
                "对话记录里也没有草稿（下一轮的请求里有正文、没有那几行英文）",
                hist[-600:],
            )
        else:
            # （改测试：4.30 已知限制。4.30 在 on_llm_request 前后就把这一轮记进对话记录，_ACTIVE_AGENT_RUNNERS 也没了，
            # 本插件改不了记录（按复核不整段写回）；整条草稿补到的那句是直接发的。断言体检能力行写明了、今天碰上了）
            items, today = await caps_now(s, hdr)
            ch, cr = items.get("cap.history") or {}, items.get("cap.rescue_send") or {}
            check(
                chats
                and "改不了" in ch.get("title", "")
                and "直接发" in cr.get("title", "")
                and int(today.get("rescue_direct", 0)) >= 1,
                "（4.30）对话记录这个版本改不了：体检写明「改对话记录：改不了」「补到的那句：直接发（今天 N 次）」",
                (ch.get("title"), cr.get("title"), today),
            )
        # （改测试：AstrBot 对接口 500 会退避重试 5 次（1+2+4+8 秒，两版都是），报错那句十几秒后才到发送前那一步。
        # 原来只等 6 秒，机器一忙就等不到、这一条白过，报错还会晚到下一段。改成等到兜底拦下的那条日志（最多 30 秒 × E2E_SLOW））
        nlog = log_text().count("框架报错没发出去")
        t_boom = wall()
        await qq.say(G4, A, "BOOM 在吗", at_bot=True)
        await wait_log("框架报错没发出去", nlog, 30 * SLOW)
        await asyncio.sleep(1.0)
        said = [x[1] for x in qq.sent if x[0] == G4 and x[2] >= t_boom]
        bad = [
            x
            for x in said
            if "Error" in x or "错误" in x or "Traceback" in x or "失败" in x
        ]
        check(not bad, "模型接口报错：报错的话没发到群里", said)
        text = log_text()
        check(
            "框架报错没发出去" in text or not said,
            "（日志里写了拦下来的原因，或者框架本来就没发）",
            [x for x in text.splitlines() if "框架报错" in x][-1:],
        )
        # v0.4.3：私聊里回不上 → 换成一句系统提示（同一个人 30 分钟一次；不进对话记录）
        PB = -A
        t0 = wall()
        await qq.say_private(A, "BOOM 私聊在吗")
        await qq.wait_sent(PB, t0, timeout=30 * SLOW)  # 同上：AstrBot 先重试十几秒
        await asyncio.sleep(1.0)
        said_p = [x[1] for x in qq.sent if x[0] == PB and x[2] >= t0]
        check(
            len(said_p) == 1
            and "（系统提示）" in said_p[0]
            and not any(w in said_p[0] for w in ("Error", "错误", "Traceback")),
            "私聊里模型接口报错：报错没发，换成一句系统提示（v0.4.3）",
            said_p,
        )
        t1 = wall()
        nlog = log_text().count("框架报错没发出去")
        await qq.say_private(A, "BOOM 私聊再问一次")
        await wait_log("框架报错没发出去", nlog, 30 * SLOW)  # 等这一轮的报错真到了、被拦下了，再看有没有提示
        await qq.wait_sent(PB, t1, timeout=2)
        said_p2 = [x[1] for x in qq.sent if x[0] == PB and x[2] >= t1]
        check(not said_p2, "30 分钟里同一个人又回不上：不再提示", said_p2)
        nc = len(chat_calls)
        t2 = wall()
        await qq.say_private(A, "私聊正常说一句")
        await qq.wait_sent(PB, t2, timeout=15)
        await asyncio.sleep(0.8)
        hist_p = json.dumps(chat_calls[nc]["messages"] if len(chat_calls) > nc else [], ensure_ascii=False)
        check(
            len(chat_calls) > nc and "系统提示" not in hist_p,
            "那句系统提示没进对话记录（下一轮的请求里没有）",
            hist_p[-400:],
        )
        said, chats, ks = await turn(qq, G4, A, "TONE 在吗", at_bot=True)
        check(
            len(said) == 1 and "希望这些对你有帮助" in said[0],
            "去 AI 腔默认关：原样发",
            said,
        )
        code, d = await set_config(s, hdr, guard={"strip_ai_tone": True})
        check(
            code == 200 and (d or {}).get("status") == "ok",
            "WebUI 里打开「去 AI 腔」（热重载）",
            d,
        )
        said, chats, ks = await turn(qq, G4, A, "TONE 再来", at_bot=True)
        # （改测试：统一做法一.1（E1）—— 给模型的注入只写事实，不写语气 / 口吻指令。B5 起去 AI 腔不再往请求里塞「别用客服腔」，
        # 只在发出去之前按句删。老断言要求请求里有客服腔提示，正好跟规矩反着）
        check(
            len(said) == 1
            and "希望" not in said[0]
            and "好的，我来说" in said[0]
            and chats
            and "客服腔" not in chats[0]["last"]
            and "客服腔" not in chats[0]["system"],
            "打开以后：请求里不塞「别用客服腔」的提示（E1）、发出去的话去掉了结尾那句",
            (said, chats and chats[0]["last"][-200:]),
        )
        code, st = await api_get(s, hdr)
        g = st["guard"]["today"]
        check(
            g.get("rescued", 0) >= 3
            and g.get("tone", 0) >= 1
            and g.get("errors", 0) >= 1
            and g.get("draft", 0) >= 2,
            f"面板：兜底今天 {g}",
            g,
        )
        code, d = await set_config(s, hdr, guard={"enable": False})
        said, chats, ks = await turn(
            qq, G4, A, "EMPTY 再来", at_bot=True, expect=False, quiet=5.0
        )
        check(
            said and "LLM 响应错误" in said[0],
            "兜底关掉：不管了，AstrBot 自己的报错原样发出来（证明前面是兜底拦的）",
            said,
        )

        # ═════════ 4 每个模块单独关，别的照常 ═════════
        print("\n[4 每个模块单独关]")
        BASE["guard"] = {}
        code, d = await set_config(s, hdr, gather={"enable": False})
        t0 = wall()
        await qq.say(G2, B, "关攒一攒第一句", at_bot=True)
        await asyncio.sleep(0.6)
        await qq.say(G2, B, "关攒一攒第二句")
        await asyncio.sleep(6.0)
        cs = [c for c in chat_calls if c["t"] >= t0 and "关攒一攒" in c["last"]]
        check(
            len(cs) == 1 and "关攒一攒第一句\n关攒一攒第二句" not in cs[0]["last"],
            "攒一攒关掉：不并（第二句不带 @、AstrBot 本来就不回它）",
            [c["last"][-80:] for c in cs],
        )
        said, chats, ks = await turn(qq, G1, A, "喂", at_bot=True)
        said, chats, ks = await turn(qq, G1, A, "你还在吗")
        check(said and ks and ks[-1]["kind"] == "follow", "…但群聊节奏照常接话", ks)
        code, d = await set_config(s, hdr, rhythm={"enable": False})
        said, chats, ks = await turn(qq, G1, A, "喂喂", at_bot=True)
        said, chats, ks = await turn(qq, G1, A, "你还在吗你", expect=False, quiet=6.0)
        check(not said and not ks, "群聊节奏关掉：不带 @ 接着说不接", (said, ks))
        t0 = wall()
        await qq.say(G2, B, "只关节奏第一句", at_bot=True)
        await asyncio.sleep(0.6)
        await qq.say(G2, B, "只关节奏第二句")
        await qq.wait_sent(G2, t0, timeout=15)
        await asyncio.sleep(1.5)
        cs = [c for c in chat_calls if c["t"] >= t0 and "只关节奏" in c["last"]]
        check(
            len(cs) == 1 and "只关节奏第一句\n只关节奏第二句" in cs[0]["last"],
            "…但攒一攒照常并",
            [c["last"][-80:] for c in cs],
        )
        code, d = await set_config(s, hdr, alive={"enabled": False})
        t0 = wall()
        await qq.say(G2, B, "总开关第一句", at_bot=True)
        await asyncio.sleep(0.6)
        await qq.say(G2, B, "总开关第二句")
        await asyncio.sleep(6.0)
        cs = [c for c in chat_calls if c["t"] >= t0 and "总开关" in c["last"]]
        said, chats, ks = await turn(
            qq, G4, A, "EMPTY 总开关", at_bot=True, expect=False, quiet=5.0
        )
        check(
            len(cs) == 1
            and "总开关第一句\n总开关第二句" not in cs[0]["last"]
            and said
            and "LLM 响应错误" in said[0],
            "总开关关掉：不并、不兜底（AstrBot 自己照常回、报错也是它自己的）",
            ([c["last"][-60:] for c in cs], said),
        )
        code, st = await api_get(s, hdr)
        check(
            not st["alive"]["enabled"]
            and not any(m["on"] for m in st["alive"]["modules"].values()),
            "面板：总开关关着、四个模块都没在工作",
            st["alive"]["modules"],
        )
        code, d = await set_config(s, hdr)
        check(code == 200, "全部恢复")

        text = log_text()
        check(
            not mine_tb(text),
            "第一段 AstrBot 日志里没有本插件的报错堆栈（模型空回 / 接口报错是故意造的，AstrBot 自己会打它的堆栈）",
            mine_tb(text)[:3],
        )

        # ═════════ 5 装了同类插件：让路 ═════════
        print("\n[5 装了 group_chat_plus（同类插件）：重启后自动让路]")
        await s.close()
        await stop(proc)
        install_fake_peer()
        log.write("\n===== 第二轮：装了假的 group_chat_plus =====\n")
        log.flush()
        proc, qq = await start(env, log)
        s = aiohttp.ClientSession()
        for _ in range(20):  # 所有插件加载完就查同类插件（不用等 20 秒）
            if "[兼容] 因为装了" in log_text()[log_text().find("第二轮") :]:
                break
            await asyncio.sleep(0.5)
        code, st = await api_get(s, hdr)
        al = st["alive"]
        mods = al["modules"]
        if os.environ.get("ALIVE_DUMP"):
            Path(os.environ["ALIVE_DUMP"]).write_text(
                json.dumps(st, ensure_ascii=False), encoding="utf-8"
            )
        check(
            [x["label"] for x in al["yield"]["found"]] == ["group_chat_plus"]
            and mods["gather"]["yield"]
            and mods["rhythm"]["yield"]
            and not mods["gather"]["on"]
            and not mods["rhythm"]["on"]
            and mods["budget"]["on"]
            and mods["guard"]["on"],
            "面板：认出 group_chat_plus；攒一攒、群聊节奏让路；省 token、兜底照常",
            (al["yield"], {k: (v["on"], v["yield"]) for k, v in mods.items()}),
        )
        check(
            any(x["found"] for x in al["yield"]["log"]),
            "让路记录里写了一笔",
            al["yield"]["log"],
        )
        text = log_text()
        check(
            "[兼容] 因为装了 group_chat_plus" in text,
            "日志里写明因为装了谁",
            [x for x in text.splitlines() if "兼容" in x][-2:],
        )
        check(
            (st["gather"]["today"].get("merges") or 0) >= base_merges + 2,
            "重启以后今天的数还在（存档接上了）",
            st["gather"]["today"],
        )
        await api_post(s, hdr, {"m": "budget", "do": "full", "hours": -1})
        t0 = wall()
        await qq.say(G2, B, "让路第一句", at_bot=True)
        await asyncio.sleep(0.6)
        await qq.say(G2, B, "让路第二句")
        await asyncio.sleep(6.0)
        cs = [c for c in chat_calls if c["t"] >= t0 and "让路" in c["last"]]
        check(
            len(cs) == 1 and "让路第一句\n让路第二句" not in cs[0]["last"],
            "让路：不并（交给那个插件）",
            [c["last"][-60:] for c in cs],
        )
        said, chats, ks = await turn(qq, G1, A, "你好呀", at_bot=True)
        said, chats, ks = await turn(
            qq, G1, A, "你刚才说的啥意思", expect=False, quiet=6.0
        )
        check(
            not said and not ks,
            "让路：不带 @ 接着说不接（不会跟那个插件抢着回）",
            (said, ks),
        )
        nb = len(rescue_calls)
        said, chats, ks = await turn(qq, G4, A, "EMPTY 让路时", at_bot=True)
        check(
            len(said) == 1 and "补救：" in said[0] and len(rescue_calls) == nb + 1,
            "兜底照常（空回补救）",
            said,
        )
        await asyncio.sleep(1)
        code, st = await api_get(s, hdr)
        parts = st["budget"].get("parts") or {}
        check(parts.get("calls", 0) >= 3, "省 token 照常记账", parts)
        async with s.get(
            f"http://127.0.0.1:{DASH_PORT}/api/v1/plugins/{PNAME}/views/panel",
            headers=hdr,
        ) as r:
            check(r.status == 200, "面板页取得到")

        print("\n[5b 想让路也可以不让：强制开攒一攒 / 关掉自动让路]")
        code, d = await set_config(s, hdr, compat={"force_gather": True})
        t0 = wall()
        await qq.say(G2, B, "强制第一句", at_bot=True)
        await asyncio.sleep(0.6)
        await qq.say(G2, B, "强制第二句")
        await qq.wait_sent(G2, t0, timeout=15)
        await asyncio.sleep(1.5)
        cs = [c for c in chat_calls if c["t"] >= t0 and "强制" in c["last"]]
        code, st = await api_get(s, hdr)
        check(
            len(cs) == 1
            and "强制第一句\n强制第二句" in cs[0]["last"]
            and st["alive"]["modules"]["gather"]["on"]
            and not st["alive"]["modules"]["rhythm"]["on"],
            "「强制开攒一攒」：攒一攒照常并、群聊节奏还让着路",
            (
                [c["last"][-60:] for c in cs],
                {k: v["on"] for k, v in st["alive"]["modules"].items()},
            ),
        )
        code, d = await set_config(s, hdr, compat={"auto_yield": False})
        code, st = await api_get(s, hdr)
        said, chats, ks = await turn(qq, G1, A, "再来", at_bot=True)
        said, chats, ks = await turn(qq, G1, A, "你还在吗你")
        check(
            all(st["alive"]["modules"][n]["on"] for n in ("gather", "rhythm"))
            and said
            and ks
            and ks[-1]["kind"] == "follow",
            "关掉「自动让路」：两个模块都恢复，接话也回来了",
            (ks, {k: v["on"] for k, v in st["alive"]["modules"].items()}),
        )

        print(
            "\n[5c（v0.3.0）再装假的 angel_heart / reply_merge / qq_enhance：各让各的]"
        )
        await s.close()
        await stop(proc)
        install_fake("astrbot_plugin_angel_heart", "AngelHeart")
        install_fake("astrbot_plugin_reply_merge", "ReplyMerge")
        install_fake("astrbot_plugin_qq_enhance", "QQEnhance", schema=QQE_SCHEMA)  # （v0.6.1）配置在实例上
        log.write(
            "\n===== 第二轮b：再装假的 angel_heart / reply_merge / qq_enhance =====\n"
        )
        log.flush()
        proc, qq = await start(env, log)
        s = aiohttp.ClientSession()
        await set_config(s, hdr, compat={})  # 恢复默认：自动让路
        for _ in range(40):
            tail = log_text()[log_text().find("第二轮b") :]
            if "[兼容] 因为装了" in tail and "angel_heart" in tail:
                break
            await asyncio.sleep(0.5)
        code, st = await api_get(s, hdr)
        al = st["alive"]
        found = {x["label"]: x for x in al["yield"]["found"]}
        mods = al["modules"]
        check(
            set(found)
            == {"group_chat_plus", "angel_heart", "reply_merge", "qq_enhance"},
            "认出四个同类插件",
            list(found),
        )
        check(
            set(found.get("angel_heart", {}).get("mods") or [])
            == {"gather", "rhythm", "budget"}
            and (found.get("reply_merge") or {}).get("mods") == ["gather"]
            and (found.get("qq_enhance") or {}).get("mods") == ["gather"],
            "angel_heart 让攒一攒、群聊节奏、省 token 的拦截；reply_merge、qq_enhance 只让攒一攒",
            {k: v.get("mods") for k, v in found.items()},
        )
        check(
            mods["budget"]["on"]
            and "angel_heart" in (mods["budget"]["yield"] or "")
            and "reply_merge" not in (mods["budget"]["yield"] or "")
            and "angel_heart" in (mods["gather"]["yield"] or "")
            and "qq_enhance" in (mods["gather"]["yield"] or "")
            and "qq_enhance" not in (mods["rhythm"]["yield"] or ""),
            "面板：省 token 还在干活（只是不拦）；攒一攒因为四个让路、群聊节奏不因为 qq_enhance 让路",
            {k: (v["on"], v["yield"]) for k, v in mods.items()},
        )
        tail = log_text()[log_text().find("第二轮b") :]
        check(
            "angel_heart → 等他说完再回、群聊节奏、省 token 的拦截" in tail
            and "reply_merge → 等他说完再回" in tail,
            "日志写明让了哪几块",
            [x for x in tail.splitlines() if "兼容" in x][-2:],
        )
        said, chats, ks = await turn(qq, G1, ADMIN, "/活人感")
        check(
            said
            and "装了 angel_heart：" in said[-1]
            and "省 token 的拦截停用了（交给它）" in said[-1]
            and "只记账、不拦" in said[-1],
            "/活人感 写明让了哪几块",
            said,
        )
        await api_post(s, hdr, {"m": "budget", "do": "full", "hours": 0})
        nb = len(chat_calls)
        said, chats, ks = await turn(qq, G1, A, "让路时省 token 还记账吗", at_bot=True)
        await asyncio.sleep(1)
        code, st2 = await api_get(s, hdr)
        check(
            said
            and (st2["budget"].get("parts") or {}).get("calls", 0)
            > (st["budget"].get("parts") or {}).get("calls", 0),
            "装了 angel_heart：@ 它照常回，省 token 照样记账",
            (said, st2["budget"].get("parts")),
        )
        # （改测试：v0.6.1 起不读 data/config 里别的插件的配置文件 —— 先只改文件：实例上还开着，照旧让路；
        # 再像用户那样在 WebUI 里改它的配置（AstrBot 存盘、重载它）：实例上关了 → 不再让路）
        (ROOT / "data" / "config" / "astrbot_plugin_qq_enhance_config.json").write_text(
            json.dumps({"debounce": {"enabled": False}}), encoding="utf-8"
        )
        await asyncio.sleep(21)  # 让路检测 20 秒查一次
        code, st = await api_get(s, hdr)
        labels = [x["label"] for x in st["alive"]["yield"]["found"]]
        check(
            "qq_enhance" in labels and "reply_merge" in labels,
            "（v0.6.1）只改了 qq_enhance 的配置文件、它实例上的消息防抖还开着：不读那个文件，照旧让路",
            labels,
        )
        async with s.put(
            f"http://127.0.0.1:{DASH_PORT}/api/v1/plugins/astrbot_plugin_qq_enhance/config",
            headers=hdr,
            json={"config": {"debounce": {"enabled": False}}},
        ) as r:
            qd = await r.json(content_type=None)
        # 它重载时先来 on_plugin_unloaded（按名字先排除 30 秒）：等过了这 30 秒再看，不让路才是因为它实例上的配置
        await asyncio.sleep(32)
        code, st = await api_get(s, hdr)
        labels = [x["label"] for x in st["alive"]["yield"]["found"]]
        check(
            "qq_enhance" not in labels and "reply_merge" in labels,
            "qq_enhance 的消息防抖在 WebUI 里关掉（它实例上的配置）→ 不再让路",
            (labels, r.status, qd),
        )

        text = log_text()
        check(
            not mine_tb(text[text.find("第二轮") :]),
            "第二轮 AstrBot 日志里没有本插件的报错堆栈",
            mine_tb(text[text.find("第二轮") :])[:3],
        )

        # ═════════ 6 发消息：引用 / 打字节奏 / 打字刹车（v0.2.0）═════════
        print(
            "\n[6 发消息（v0.2.0）：重启，AstrBot 打开「分段回复」（间隔 0.1~0.2 秒）和「引用回复」]"
        )
        await s.close()
        await stop(proc)
        p = ROOT / "data" / "cmd_config.json"
        cfg = json.loads(p.read_text(encoding="utf-8-sig"))
        ps = cfg["platform_settings"]
        ps["reply_with_quote"] = True
        ps["segmented_reply"].update(
            enable=True, interval_method="random", interval="0.1,0.2"
        )
        p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        log.write("\n===== 第三轮：分段回复 + 引用回复 =====\n")
        log.flush()
        proc, qq = await start(env, log)
        s = aiohttp.ClientSession()
        COMPAT = {"auto_yield": False}  # 假的 group_chat_plus 还装着：不让路
        await set_config(s, hdr, compat=COMPAT)
        await api_post(s, hdr, {"m": "budget", "do": "full", "hours": -1})
        P = -A  # 跟老王的私聊（假 QQ 里私聊记成负数）
        G5, G6, G7, G8, G9 = 7005, 7006, 7007, 7008, 7009

        print("\n[6a 群里引用：默认 smart（AstrBot 开了引用回复才管）]")
        t0 = wall()
        await qq.say_private(A, "SEGS 私聊一下")
        got = await qq.wait_n(P, t0, 3)
        # （改测试：B10 起「段尾句号 / 句首孤立冒号去掉」（send.trim_period）默认开：每段末尾的「。」去掉，「！」留着）
        check(
            len(got) == 3
            and [x[1] for x in got]
            == ["第一句话说完了", "第二句稍微长一点点", "第三句也来了！"]
            and all(qq.reply_of(x[3]) is None for x in got),
            "私聊：AstrBot 分了三段发（段尾句号去掉了），都没挂引用（AstrBot 自己会引用私聊那条）",
            [(x[1], qq.reply_of(x[3])) for x in got],
        )
        check(
            got and got[-1][2] - got[0][2] < 1.5,
            f"打字节奏关着（默认）：三段之间只有 AstrBot 自己的间隔（{round(got[-1][2] - got[0][2], 2) if got else '-'} 秒）",
        )
        t0 = wall()
        await qq.say(G5, A, "SEGS 一来一回", at_bot=True)
        got = await qq.wait_n(G5, t0, 3)
        check(
            len(got) == 3 and qq.reply_of(got[0][3]) is None,
            "群里只有一个人、找她那条之后没人说话（一来一回）：不挂引用",
            [(x[1], qq.reply_of(x[3])) for x in got],
        )
        t0 = wall()
        m_ask = await qq.say(G5, A, "SLOW 有人插话", at_bot=True)
        await asyncio.sleep(1.0)
        await qq.say(G5, C, "我路过看看热闹")
        got = await qq.wait_n(G5, t0, 1, timeout=20)
        check(
            got and qq.reply_of(got[0][3]) == str(m_ask),
            "找她那条之后有别人说话：引用找她的那一条",
            [(x[1], qq.reply_of(x[3])) for x in got],
        )
        await asyncio.sleep(1.0)
        t0 = wall()
        m_a = await qq.say(G6, A, "SLOW MENTION 先问一个", at_bot=True)
        await asyncio.sleep(0.5)
        m_b = await qq.say(G6, B, "我也问一下这个", at_bot=True)
        got = await qq.wait_n(G6, t0, 2, timeout=25)
        r1 = [x for x in got if "小李你说的" in x[1]]
        r2 = [x for x in got if x[1].startswith("收到第")]
        if not V430:
            check(
                r1 and qq.reply_of(r1[0][3]) == str(m_b),
                "两个人都在等：回老王那一轮说的是「小李你说的…」→ 引用小李那条（AstrBot 自己会引用老王那条）",
                [(x[1], qq.reply_of(x[3]), m_a, m_b) for x in got],
            )
            check(
                r2 and qq.reply_of(r2[0][3]) == str(m_b),
                "接着回小李：她中间说过话了 → 引用小李那条",
                [(x[1], qq.reply_of(x[3])) for x in got],
            )
        else:
            # （改测试：4.30 运行中追加 —— 小李那句到的时候老王那一轮已经开了（还在攒一攒那几秒里），AstrBot 把它并进正在跑的那一轮，
            # 两句回话几乎同一时刻（几十毫秒内）发，谁先发是赛跑：老王那句先发 → 换成引用小李那条；小李那句先发 → 小李已经回过了，
            # 老王那句照 AstrBot 引用老王。4.29 同一个会话一轮一轮排着回，上面两条照旧。4.30 只断言不变量：两个人都回到了、
            # 各回一次，回小李的那句引用小李，回老王的那句引用的是这两个人里的一条）
            check(
                len(r1) == 1 and len(r2) == 1
                and qq.reply_of(r2[0][3]) == str(m_b)
                and qq.reply_of(r1[0][3]) in (str(m_a), str(m_b)),
                "（4.30）两个人都在等（小李那句被 AstrBot 并进老王那一轮）：两个人都回到了、各一次，引用挂的都是这两个人的话",
                [(x[1], qq.reply_of(x[3]), m_a, m_b) for x in got],
            )
        # 攒了几条：@ 她那条 + 她自己挑着接的那条（群聊节奏：在线、挑着接概率 1、接话关掉）→ 引用 @ 她那条，不是最后一条
        await set_config(
            s,
            hdr,
            compat=COMPAT,
            rhythm={"reply_prob": 1.0, "min_gap_sec": 0, "follow_enable": False},
        )
        await turn(qq, G7, A, "热身一下", at_bot=True)
        await asyncio.sleep(1.0)
        nc, t0 = len(chat_calls), wall()
        m_q = await qq.say(G7, A, "问个正事呀", at_bot=True)
        await asyncio.sleep(0.4)
        # （改测试：B7 起「别人刚 @ 了他」的人接着说算在回那个人、不挑着接。下面要小李说一句没点名的闲聊让她挑着接，
        # 以前这句 @ 的正是小李；改成 @ 一个不说话的人）
        await qq.say(G7, C, "吃了吗", at=30004)
        await asyncio.sleep(0.4)
        m_last = await qq.say(G7, A, "随便说说哈")
        got = await qq.wait_n(G7, t0, 1, timeout=20)
        await asyncio.sleep(1.5)
        cs = chat_calls[nc:]
        check(
            len(cs) == 1
            and "问个正事呀\n随便说说哈" in cs[0]["last"]
            and got
            and qq.reply_of(got[0][3]) == str(m_q),
            "攒一攒把「@ 她问个正事」和后面随手的一句并成一轮：引用 @ 她的那条（AstrBot 自己会引用最后那条）",
            (
                [c["last"][-80:] for c in cs],
                [(x[1], qq.reply_of(x[3])) for x in got],
                m_q,
                m_last,
            ),
        )
        await asyncio.sleep(1.0)
        nk, t0 = len(kinds()), wall()
        await qq.say(G7, B, "今天天气真不错")
        got = await qq.wait_n(G7, t0, 1, timeout=12)
        ks = kinds_since(nk)
        check(
            got and ks and ks[-1]["kind"] == "chat" and qq.reply_of(got[0][3]) is None,
            "她自己挑着接的（没人找她）：不挂引用",
            (ks, [(x[1], qq.reply_of(x[3])) for x in got]),
        )
        await set_config(s, hdr, compat=COMPAT, send={"quote_mode": "off"})
        t0 = wall()
        m = await qq.say(G5, A, "SEGS 不管引用", at_bot=True)
        got = await qq.wait_n(G5, t0, 3)
        check(
            got and qq.reply_of(got[0][3]) == str(m),
            "引用改成「不管」：跟 AstrBot 原来一样（一来一回也挂引用）",
            [(x[1], qq.reply_of(x[3])) for x in got],
        )

        print("\n[6b 打字节奏（开）]")
        await set_config(s, hdr, compat=COMPAT, send={"typing_human": True})
        nc, t0 = len(chat_calls), wall()
        await qq.say_private(A, "SEGS 打字")
        got = await qq.wait_n(P, t0, 3, timeout=30)
        t_llm = chat_calls[nc]["t"] if len(chat_calls) > nc else t0
        gaps = [round(got[i + 1][2] - got[i][2], 2) for i in range(len(got) - 1)]
        first = round(got[0][2] - t_llm, 2) if got else 0
        # 第一段 8 个字、第二段 10 个字、第三段 7 个字；每秒 2.5 字 ±20%；第一段先读 0.6 秒
        # （12-02）上限各放宽到 +2 秒：机器一忙、AstrBot 发一段慢 0.2 秒就会擦着上限挂（12-02 实测 5.98 > 5.8）；下限不动，照样核「按字数在打」
        check(
            len(got) == 3
            and 0.6 + 8 / 3.0 - 0.3 <= first <= 0.6 + 8 / 2.0 + 2.0
            and 10 / 3.0 - 0.2 <= gaps[0] <= 10 / 2.0 + 2.0
            and 7 / 3.0 - 0.2 <= gaps[1] <= 7 / 2.0 + 2.0,
            f"每段按字数「打」：第一段 {first} 秒（读 0.6 + 打 2.7~4）、之后 {gaps} 秒（4 秒左右、2.8 秒左右；AstrBot 的间隔算在里面）",
            (first, gaps),
        )
        check(
            all(qq.reply_of(x[3]) is None for x in got),
            "私聊照样不挂引用（引用回到默认 smart）",
        )

        print(
            "\n[6c 打字刹车（开；v0.4.0 起这一段把「撤回 / 算了叫停」关掉，只测打字刹车本身）]"
        )
        await set_config(
            s,
            hdr,
            compat=COMPAT,
            send={"typing_human": True, "typing_brake": True, "halt": False},
        )
        nc, t0 = len(chat_calls), wall()
        await qq.say_private(A, "BRAKE 讲个长的")
        got = await qq.wait_n(P, t0, 1, timeout=20)
        await qq.say_private(A, "那我换个问题问你")
        await asyncio.sleep(9.0)
        sent = [x[1] for x in qq.sent if x[0] == P and x[2] >= t0]
        nxt = [c for c in chat_calls[nc:] if "那我换个问题问你" in c["last"]]
        hist = "\n".join(text_of(m) for m in nxt[0]["messages"][:-1]) if nxt else ""
        check(
            got
            and sent[0].startswith("刹一")
            and not any(x.startswith("刹二") for x in sent)
            and any(x.startswith("收到第") for x in sent),
            "第一段发出去以后他又说了一句正经的：后面四段不发了，接着回他新说的",
            sent,
        )
        if not V430:
            check(
                nxt and "刹一开头" in hist and "刹二" not in hist,
                "对话记录里只有发出去的那段（下一轮她知道自己没说完）",
                hist[-300:],
            )
        else:
            # （改测试：4.30 已知限制，同第 3 段：刹车照样停（上面那条），记录改不了 → 体检「改对话记录：改不了（今天 N 次）」）
            items, today = await caps_now(s, hdr)
            ch = items.get("cap.history") or {}
            check(
                nxt and "改不了" in ch.get("title", "") and int(today.get("hist_fix_fail", 0)) >= 1,
                "（4.30）刹车以后对话记录改不了：体检写明「改不了」、记录没改成的次数记上了",
                (ch.get("title"), today),
            )
        check("[刹车]" in log_text(), "日志里有 [刹车]")
        await asyncio.sleep(2.0)
        t0 = wall()
        await qq.say_private(A, "BRAKE 再讲一个")
        got = await qq.wait_n(P, t0, 1, timeout=20)
        await qq.say_private(A, "哈哈哈哈")
        got = await qq.wait_n(P, t0, 6, timeout=40)
        sent = [x[1] for x in got]
        check(
            sum(1 for x in sent if x[:2] in ("刹一", "刹二", "刹三", "刹四", "刹五"))
            == 5,
            "他只「哈哈哈哈」了一声：不刹车，五段都发完",
            sent,
        )
        await asyncio.sleep(3.0)
        t0 = wall()
        m_rc = await qq.say_private(A, "BRAKE 撤回测试")
        got = await qq.wait_n(P, t0, 1, timeout=20)
        await qq.recall(m_rc, A)
        await asyncio.sleep(6.0)
        sent = [x[1] for x in qq.sent if x[0] == P and x[2] >= t0]
        check(
            got and len(sent) == 1 and sent[0].startswith("刹一"),
            "他把她在回的那句撤回了：后面的不发了（撤回不算他又说了一句，也不会再回）",
            sent,
        )
        t0 = wall()
        await qq.say(G8, A, "BRAKE 群里讲", at_bot=True)
        got = await qq.wait_n(G8, t0, 1, timeout=20)
        await qq.say(G8, A, "算了")
        await asyncio.sleep(6.0)
        sent = [x[1] for x in qq.sent if x[0] == G8 and x[2] >= t0]
        check(
            got
            and sent[0].startswith("刹一")
            and not any(x.startswith("刹二") for x in sent),
            "群里他说「算了」（没 @ 她）：后面的不发了",
            sent,
        )
        t0 = wall()
        await qq.say(G9, B, "BRAKE 刷屏", at_bot=True)
        got = await qq.wait_n(G9, t0, 1, timeout=20)
        for i, u in enumerate((A, C, AI, 30004, 30005)):
            await qq.say(G9, u, f"路人第{i}句路过")
            await asyncio.sleep(0.1)
        await asyncio.sleep(12.0)
        sent = [x[1] for x in qq.sent if x[0] == G9 and x[2] >= t0]
        check(
            got
            and 1 <= len([x for x in sent if x.startswith("刹")]) <= 2
            and not any(x.startswith(("刹三", "刹四", "刹五")) for x in sent),
            "群里她打字的时候又来了 5 句：两段之间停下（正在打的那段打完）",
            sent,
        )
        code, st = await api_get(s, hdr)
        sd = st.get("send") or {}
        td = sd.get("today") or {}
        # （改测试：B9 起攒一攒把后来补的话并进 @ 她的那一轮（不是最后那条），AstrBot 自己引用的就已经是 @ 她那条，
        # 记成「引用对了（kept）」不再是「换引用（moved）」；用户看到的结果见上面 6a 那条。换引用现在只有「两个人都在等」那一次）
        # （4.30 上「两个人都在等」那一次谁先发是赛跑，可能一次都没换：4.30 只看 换 + 没换 的总数）
        check(
            td.get("braked", 0) >= 4
            and td.get("quote_dropped", 0) >= 2
            and (V430 or td.get("quote_moved", 0) >= 1)
            and td.get("quote_moved", 0) + td.get("quote_kept", 0) >= 2
            and len(sd.get("recent") or []) >= 4
            and (st["alive"]["modules"].get("send") or {}).get("on"),
            "面板：发消息模块开着；今天刹车 / 去掉引用 / 换引用的数、最近几次刹车",
            (td, (sd.get("recent") or [])[:2]),
        )
        said, _, _ = await turn(qq, G1, ADMIN, "/活人感")
        check(
            said and "分段和引用" in said[0] and "打字刹车开" in said[0],
            "/活人感 里有分段和引用（以前叫发消息）这一行",
            said,
        )

        print("\n[6d 撤回 / 算了：剩下的不发（v0.4.0，默认开；打字刹车关着）]")
        await set_config(s, hdr, compat=COMPAT, send={"typing_human": True})
        code, st0 = await api_get(s, hdr)
        td0 = (st0.get("send") or {}).get("today") or {}
        await asyncio.sleep(2.0)
        t0 = wall()
        m_h = await qq.say_private(A, "BRAKE 叫停撤回")
        got = await qq.wait_n(P, t0, 1, timeout=20)
        await qq.recall(m_h, A)
        await asyncio.sleep(8.0)
        sent = [x[1] for x in qq.sent if x[0] == P and x[2] >= t0]
        check(
            got and len(sent) == 1 and sent[0].startswith("刹一"),
            "打字刹车关着：发了第一段以后他把那句撤回了 → 剩下四段不发（v0.3.0 会照样发完）",
            sent,
        )
        G10 = 7010
        t0 = wall()
        await qq.say(G10, A, "BRAKE 群里叫停", at_bot=True)
        got = await qq.wait_n(G10, t0, 1, timeout=20)
        await qq.say(G10, A, "算了")
        await asyncio.sleep(8.0)
        sent = [x[1] for x in qq.sent if x[0] == G10 and x[2] >= t0]
        check(
            got
            and sent[0].startswith("刹一")
            and not any(x.startswith(("刹二", "刹三", "刹四", "刹五")) for x in sent),
            "群里他说「算了」（没 @ 她）：剩下的不发",
            sent,
        )
        await asyncio.sleep(2.0)
        nc, t0 = len(chat_calls), wall()
        await qq.say_private(A, "BRAKE 只是补一句")
        got = await qq.wait_n(P, t0, 1, timeout=20)
        await qq.say_private(A, "那我换个问题问你")
        got = await qq.wait_n(P, t0, 6, timeout=45)
        sent = [x[1] for x in got]
        check(
            sum(1 for x in sent if x[:2] in ("刹一", "刹二", "刹三", "刹四", "刹五"))
            == 5
            and any(x.startswith("收到第") for x in sent),
            "他只是又补了一句（不是叫停）：叫停不管、照常发完（这种归打字刹车，它关着），接着回他新说的",
            sent,
        )
        await asyncio.sleep(2.0)
        await set_config(s, hdr, compat=COMPAT)  # 打字节奏也关：AstrBot 原来的分段间隔
        t0 = wall()
        m_e = await qq.say_private(A, "SLOW BRAKE 还没说就撤回")
        await asyncio.sleep(2.5)  # 攒一攒等完了、模型在想（假模型这句要想 4 秒）
        await qq.recall(m_e, A)
        await asyncio.sleep(5.0)
        sent = [x[1] for x in qq.sent if x[0] == P and x[2] >= t0]
        check(not sent, "模型还在想、一段都没发他就撤回了：一段都不发", sent)
        nc = len(chat_calls)
        t1 = wall()
        await qq.say_private(A, "我们接着聊别的")
        await qq.wait_sent(P, t1, timeout=15)
        await asyncio.sleep(0.8)
        nxt = [c for c in chat_calls[nc:] if "我们接着聊别的" in c["last"]]
        hist = "\n".join(text_of(m) for m in nxt[0]["messages"][:-1]) if nxt else ""
        rc = [i for i, c in enumerate(chat_calls) if "还没说就撤回" in c["last"]]
        tag = f"刹一开头第{rc[0] + 1}句" if rc else "（模型没被叫到）"
        if not V430:
            check(
                nxt and rc and "还没说就撤回" not in hist and tag not in hist,
                f"这一轮（他撤回的那句 + 没发的回话「{tag}…」）都没进对话记录",
                hist[-400:],
            )
        else:
            # （改测试：4.30 已知限制，同上：一段都没发（上面那条），记录改不了 → 体检写明、次数记上）
            items, today = await caps_now(s, hdr)
            ch = items.get("cap.history") or {}
            check(
                nxt and rc and "改不了" in ch.get("title", "") and int(today.get("hist_fix_fail", 0)) >= 2,
                "（4.30）还没发就撤回的那一轮：一段没发；对话记录改不了 —— 体检写明、记录没改成的次数又加了",
                (ch.get("title"), today),
            )
        await set_config(
            s, hdr, compat=COMPAT, send={"typing_human": True, "halt": False}
        )
        await asyncio.sleep(1.0)
        t0 = wall()
        m_o = await qq.say_private(A, "BRAKE 叫停关了")
        got = await qq.wait_n(P, t0, 1, timeout=20)
        await qq.recall(m_o, A)
        got = await qq.wait_n(P, t0, 5, timeout=40)
        check(
            len(
                [x for x in got if x[1][:2] in ("刹一", "刹二", "刹三", "刹四", "刹五")]
            )
            == 5,
            "「撤回 / 算了：剩下的不发」关掉：跟 v0.3.0 一样发完",
            [x[1] for x in got],
        )
        await set_config(
            s, hdr, compat=COMPAT, send={"typing_human": True, "typing_brake": True}
        )
        await asyncio.sleep(1.0)
        code, st1 = await api_get(s, hdr)
        td1 = (st1.get("send") or {}).get("today") or {}
        t0 = wall()
        m_b = await qq.say_private(A, "BRAKE 两个都开")
        got = await qq.wait_n(P, t0, 1, timeout=20)
        await qq.recall(m_b, A)
        await asyncio.sleep(8.0)
        sent = [x[1] for x in qq.sent if x[0] == P and x[2] >= t0]
        code, st2 = await api_get(s, hdr)
        td2 = (st2.get("send") or {}).get("today") or {}
        check(
            got
            and len(sent) == 1
            and td2.get("halted", 0) == td1.get("halted", 0) + 1
            and td2.get("braked", 0) == td1.get("braked", 0),
            "打字刹车也开着：撤回算叫停（叫停 +1、刹车不加），不两边都记",
            (sent, td1, td2),
        )
        sd2 = st2.get("send") or {}
        rec = sd2.get("recent") or []
        check(
            td2.get("halted", 0) - td0.get("halted", 0) >= 4
            and td2.get("halt_recall", 0) - td0.get("halt_recall", 0) >= 3
            and td2.get("halt_word", 0) - td0.get("halt_word", 0) >= 1
            and td2.get("halt_segs", 0) - td0.get("halt_segs", 0) >= 4 * 4
            and any(x.get("kind") == "halt" and x.get("n", 0) >= 4 for x in rec)
            and (sd2.get("config") or {}).get("halt") is True,
            "面板：今天叫停几轮（撤回 / 算了）、一共没发几段；最近几次里标着「叫停」",
            (td0, td2, rec[:3]),
        )
        said, _, _ = await turn(qq, G1, ADMIN, "/活人感")
        check(
            said and "叫停" in said[0] and "接话打分（影子" not in said[0],
            "/活人感 里有叫停几次；接话打分（实验功能）默认影子时不显示那一行（v0.7.0 十.7）",
            said,
        )
        text = log_text()
        check(
            "[叫停]" in text and "一共没发" in text and "一段都还没发" in text,
            "日志里有 [叫停]（停在第几段、一共没发几段、一段都还没发）",
            [x for x in text.splitlines() if "[叫停]" in x][-4:],
        )
        # ═════════ 7 档位（v0.5.0）═════════
        print("\n[7 档位（v0.5.0）：同样的群聊，「安静」接得比「话多」少]")

        async def preset_run(gid):
            """@ 它一次，然后同一个人不 @ 接着说 5 句（每句都很明显在接它的话）→ (它回了几句, 记下的 kind)"""
            t0, nk = wall(), len(kinds())
            await turn(qq, gid, A, "档位测试在吗", at_bot=True)
            for line in ("你刚才说的啥意思", "你再说说你的看法呢", "那你觉得明天会下雨吗", "你还在吗", "你怎么不说话了呀"):
                await turn(qq, gid, A, line, expect=False, quiet=7.0)
            return (
                [x[1] for x in sent_to(gid, t0)],
                [k["kind"] for k in kinds_since(nk) if k.get("g") == str(gid)],
            )

        await set_config(s, hdr, compat=COMPAT, alive={"preset": "quiet"})
        code, st = await api_get(s, hdr)
        pr = (st.get("alive") or {}).get("preset") or {}
        rcf = (st.get("rhythm") or {}).get("config") or {}
        cov = {x["ref"]: x for x in pr.get("covered") or []}
        check(
            pr.get("key") == "quiet"
            and len(cov) == 12
            and (cov.get("rhythm.reply_prob") or {}).get("value") == 0.1
            and (cov.get("rhythm.reply_prob") or {}).get("mine") == 0.0
            and rcf.get("yes_score") == 5.0
            and rcf.get("max_turns") == 3
            and rcf.get("reply_prob") == 0.1
            and ((st.get("gather") or {}).get("config") or {}).get("base_sec") == 3.0
            and (st.get("budget") or {}).get("half_usd") == 0.25,
            "档位「安静」：面板总览列出被盖住的 12 项（配置里填的挑着接概率 0 不看、按档位 0.1）；群聊节奏 / 攒一攒 / 省 token 用的都是安静档的值",
            (pr.get("key"), list(cov)[:3], rcf, (st.get("budget") or {}).get("half_usd")),
        )
        said_q, ks_q = await preset_run(7020)
        await set_config(s, hdr, compat=COMPAT, alive={"preset": "chatty"})
        code, st = await api_get(s, hdr)
        rcf = (st.get("rhythm") or {}).get("config") or {}
        check(
            ((st.get("alive") or {}).get("preset") or {}).get("name") == "话多"
            and rcf.get("yes_score") == 3.0
            and rcf.get("max_turns") == 8,
            "换成「话多」：热重载以后按话多档的值（接话线 3、最多连着接 8 轮）",
            rcf,
        )
        said_c, ks_c = await preset_run(7021)
        check(
            len(said_q) < len(said_c) and len(said_q) == 4 and len(said_c) == 6,
            f"同样的群聊：「安静」回了 {len(said_q)} 句（@ 那句 + 接了 3 句就等人 @）< 「话多」{len(said_c)} 句（5 句都接）",
            (said_q, said_c),
        )
        check(
            ks_q.count("follow") == 3 and ks_c.count("follow") == 5,
            "叫模型前记下的：安静接话 3 次、话多 5 次（都是群聊节奏的「接话」）",
            (ks_q, ks_c),
        )
        said, _, _ = await turn(qq, G1, ADMIN, "/活人感")
        check(said and "档位：话多" in said[0], "/活人感 第一行写着现在的档位", said)

        # ═════════ 8 免打扰（v0.5.0）═════════
        print("\n[8 免打扰时段（v0.5.0）：设成现在前后一小时（北京时间）]")
        now_bj = datetime.now(timezone(timedelta(hours=8)))
        rng = f"{(now_bj - timedelta(hours=1)).strftime('%H:%M')}-{(now_bj + timedelta(hours=1)).strftime('%H:%M')}"
        QUIET = {"quiet_hours": [rng], "quiet_tz": "Asia/Shanghai"}
        PROBE = {"idle_min": 0.08, "probe_prob": 1.0, "probe_wait_min": 0.5, "online_min": 5.0, "online_max": 5.0}
        await set_config(s, hdr, compat=COMPAT, alive=QUIET, rhythm=PROBE)
        code, st = await api_get(s, hdr)
        q = (st.get("alive") or {}).get("quiet") or {}
        check(
            q.get("on") and q.get("span") == rng and q.get("tz") == "北京时间" and q.get("left_min", 0) > 50,
            f"面板：现在在免打扰（{rng} 北京时间）",
            q,
        )
        G30 = 7030
        nl = len(line_calls)
        said, chats, ks = await turn(qq, G30, A, "免打扰时在吗", at_bot=True)
        check(len(said) == 1 and chats, "免打扰时段里有人 @ 它：照回", said)
        said, chats, ks = await turn(qq, G30, A, "你刚才说的啥意思", expect=False, quiet=7.0)
        check(not said and not chats and not ks, "免打扰时段里没 @、明显在接它的话（平时会接，见第 2 段）：不接、模型都没叫", (said, ks))
        said, chats, ks = await turn(qq, G30, A, "大头鲢你还在吗", expect=False, quiet=6.0)
        check(
            not said and not chats and not ks,
            "免打扰时只叫它名字、没 @（平时在接话窗口里会接）：也不接 —— 说明里写的就是「只叫名字不算找它」",
            (said, ks),
        )
        await asyncio.sleep(6.0)  # 冷场 5 秒就该试探一句（试探概率 1）
        text = log_text()
        check(
            len(line_calls) == nl
            and "免打扰时段" in text
            and "没 @ 的不接话、不挑着接" in text
            and "冷场试探：免打扰时段" in text,
            "冷场了也不试探（连模型都没叫）；日志写了因为免打扰没接、没试探",
            [x for x in text.splitlines() if "免打扰" in x][-3:],
        )
        code, st = await api_get(s, hdr)
        check(((st.get("rhythm") or {}).get("today") or {}).get("quiet", 0) >= 2, "面板「群聊节奏」：今天因为免打扰没接 / 没说几次", (st.get("rhythm") or {}).get("today"))
        PQ = -A
        t0 = wall()
        await qq.say_private(A, "免打扰时私聊在吗")
        got = await qq.wait_sent(PQ, t0, timeout=15)
        check(got, "私聊不受免打扰影响：照回", got)
        await set_config(s, hdr, compat=COMPAT, alive=dict(QUIET, quiet_at_too=True))
        said, chats, ks = await turn(qq, G30, A, "免打扰时再叫一次", at_bot=True, expect=False, quiet=7.0)
        text = log_text()
        check(
            not said and not chats and "[免打扰]" in text and "被 @ 也不回" in text,
            "打开「免打扰时被 @ 也不回」：@ 它也不回（模型都没叫），日志写了为什么",
            (said, [x for x in text.splitlines() if "[免打扰]" in x][-1:]),
        )
        await set_config(s, hdr, compat=COMPAT)  # 恢复：不免打扰
        said, chats, ks = await turn(qq, G30, A, "现在不免打扰了吧", at_bot=True)
        code, st = await api_get(s, hdr)
        check(
            said and not ((st.get("alive") or {}).get("quiet") or {}).get("on"),
            "免打扰时段清空：@ 它照常回、面板上不在免打扰了",
            said,
        )

        text = log_text()
        check(
            not mine_tb(text[text.find("第三轮") :]),
            "第三轮 AstrBot 日志里没有本插件的报错堆栈",
            mine_tb(text[text.find("第三轮") :])[:3],
        )
        if SIBLINGS:
            bad = [
                blk[:300]
                for blk in text.split("Traceback (most recent call last)")[1:]
                if any(n in blk[:6000].replace("\\", "/") for n in SIBLINGS)
            ]
            check(not bad, "一起装的大肥鱼插件也没有报错堆栈", bad[:2])

        # ═════════ 9 启动自检（v0.5.0）═════════
        print("\n[9 启动自检（v0.5.0）：AstrBot 的配置故意打开「主动回复」，重启]")
        await s.close()
        await stop(proc)
        p = ROOT / "data" / "cmd_config.json"
        cfg = json.loads(p.read_text(encoding="utf-8-sig"))
        cfg["provider_ltm_settings"]["active_reply"]["enable"] = True
        p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        log.write("\n===== 第四轮：AstrBot 自带的主动回复打开（自检）=====\n")
        log.flush()
        proc, qq = await start(env, log)
        s = aiohttp.ClientSession()
        tail = log_text()[log_text().find("第四轮") :]
        sc_lines = [x for x in tail.splitlines() if "[活人感] [自检]" in x]
        # （改测试：v0.7.0 统一做法十.1 起主动回复是「建议」（会重复、是自己打开的）；只 @ 也等、两边都分段（活人感已经自动停用自己的）
        # 是「提示」，不一条条写进日志）
        check(
            any("0 项冲突" in x and "项建议" in x and "项提示" in x for x in sc_lines)
            and any(
                "建议：AstrBot 自带的「主动回复」开着" in x
                and "回复概率 0.1" in x
                and "改：配置文件 → 扩展功能 → 群聊上下文感知 →「主动回复」" in x  # （v0.7.0 十一.1）WebUI 上真有的叫法
                for x in sc_lines
            ),
            "加载时自检：日志里一条一行写出「主动回复」那条建议（现在怎样、为什么、在哪改）",
            sc_lines,
        )
        code, st = await api_get(s, hdr)
        scr = (st.get("alive") or {}).get("selfcheck") or {}
        check(
            code == 200
            and scr.get("conflicts") == 0
            and "active_reply" in {f.get("id") for f in scr.get("findings") or [] if f.get("level") == "建议"}
            and {"empty_wait", "seg_both"} <= {f.get("id") for f in scr.get("findings") or [] if f.get("level") == "提示"},
            "面板 state 的 selfcheck：主动回复这一项（建议）在，只 @ 也等、两边都分段是提示",
            scr,
        )
        said, chats, _ = await turn(qq, G1, ADMIN, "/活人感 自检")
        check(
            said and "主动回复" in said[0] and "改：" in said[0] and "只读" in said[0] and not chats,
            "QQ 里发「/活人感 自检」：回话里写了主动回复那一条、为什么、怎么改",
            said,
        )
        code, d = await api_post(s, hdr, {"m": "alive", "op": "selfcheck"})
        fs = (((d or {}).get("data") or {}).get("alive") or {}).get("selfcheck") or {}
        check(
            code == 200 and (d or {}).get("status") == "ok" and any(f.get("id") == "active_reply" for f in fs.get("findings") or []),
            "面板「重新检查」按钮：重新查一遍，结果一样",
            d,
        )
        cfg2 = json.loads(p.read_text(encoding="utf-8-sig"))
        check(
            cfg2["provider_ltm_settings"]["active_reply"]["enable"] is True,
            "只读：AstrBot 的配置没被改（主动回复还开着，要用户自己关）",
        )
        tail = log_text()[log_text().find("第四轮") :]
        check(not mine_tb(tail), "第四轮 AstrBot 日志里没有本插件的报错堆栈", mine_tb(tail)[:3])
        # ═════════ 隐私守护（统一做法一.2：日志、面板、指令回复里不出现测试用的号码和群友名字）═════════
        src = {"本插件的日志": pg.plugin_log(log_text(), PNAME), "指令回复": "\n".join(CMD_SAID)}
        src.update(await pg.panel_texts(s, f"http://127.0.0.1:{DASH_PORT}/api/v1/plugins/extensions/{PNAME}", hdr))
        bad = pg.leaks(src, GUARD_NUMS, GUARD_NAMES)
        check(
            not bad and CMD_SAID,
            f"隐私守护：本插件的日志（四轮）、面板（state / doctor / spend / export，不带 full=1）、{len(CMD_SAID)} 条指令回复里"
            "没有测试用的号码和群友名字",
            bad[:8],
        )
        # （v0.6.1 插件市场规则：插件只写自己的 data/plugin_data/<插件名>/）
        extra = pg.strays(ROOT, PNAME, PD_BEFORE, allowed=SIBLINGS)
        check(
            not extra and not (ROOT / "data" / "plugin_data" / "fatfish_common").exists()
            and (ROOT / "data" / "plugin_data" / PNAME / "fishkit_mask_salt.txt").is_file(),
            "跑完四轮：data/plugin_data 下除了本插件目录，没有本插件建出来的别的目录或文件（盐在本插件目录里，没有 fatfish_common）",
            extra[:10],
        )
    finally:
        if s is not None:
            await s.close()
        if proc is not None:
            await stop(proc)
        await runner.cleanup()
        log.close()

    ok = sum(1 for c, _ in RES if c)
    bad = [m for c, m in RES if not c]
    print("\n" + "=" * 60)
    print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
    for m in bad:
        print("    -", m)
    print("=" * 60)
    if KEEP or bad:
        print("AstrBot 目录留着：", ROOT)
    else:
        shutil.rmtree(ROOT, ignore_errors=True)
    sys.exit(1 if bad else 0)


asyncio.run(main())
