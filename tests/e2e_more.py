#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
这一轮（鱼力max 统一改造 B1～B13 + 三个角度复查）新加的行为的端到端：真的 AstrBot（4.29.4 / 4.30.0b2 都跑）+ 这个插件
+ 假 QQ 端（假 NapCat 反向 WebSocket，群消息带群名）+ 假模型（OpenAI 兼容，按关键字回；会用 send_message_to_user 工具）。
  H 回戳（复查 S7）：「默认」档被戳不回戳；回戳选「开」、概率 1 → 回戳（group_poke）
  A 指令：/活人感 体检 —— 群主能用、名片改成「群主」的普通群友不行；回话里没有测试号码、名字、群名；
    同一个群 30 秒里再发、没权限那句被限频 → 不回，而且不叫模型（复查 M1：不回时也停事件）；
    /活人感 排障 → 一句「排障信息由 AstrBot 管理员在面板导出：…」；AstrBot 管理员私聊发 /活人感 体检 → 全局明细
  C 报错识别（两版各一条）：模型接口报错 → 群里不发、私聊一句系统提示；面板兜底按类别记了；
    体检写明这一版怎么认（4.29.4 看报错文字；4.30 看 run_end_reason）
  D 自己分段（B10）：一段长回话 → 群里切成 2～3 条、只有第一条挂引用（找她那条之后有别人说话）、段尾句号去掉、字一个不少；
    模型用 send_message_to_user 发过一模一样的一句 → 不切、只发一次（复查 M3：tool_same）
  E 4.30 运行中追加 + 免打扰（被 @ 也不回）：她正在回 A（进了免打扰时段），B @ 她 → 不回、模型看不到 B 的话
    （4.30 在消息入口那道闸拦；4.29.4 运行中追加只并同一个人，在等待那一步拦）
  F 5 分钟总闸（B8）：同一个群 5 分钟里她说够 5 句 → 不再接话；@ 照回
  G 群里没人找她的那一轮模型空回（复查 S4）：不补调、不发；私聊空回照补
  I （v0.7.0 统一做法十一.3）面板改配置 op set_conf：插件没重载（开机那一行没再出现、内存里那份自检结果还是同一份）、配置文件和 WebUI 读配置的
    接口拿到的都是新值、日志记了改了什么；白名单外的回一句人话；撤销改回去
  J （十一.4）「这一阵」：先别主动说话（按 ref 设：这个群不接话、@ 照回、别的群照常；原群号被拒；存档里没有原群号；重载插件以后还在；
    撤销以后恢复接话）、临时档位来回一趟、临时免打扰（所有群：不 @ 不接、@ 照回；撤销恢复）；日志里有打码的 [这一阵]
  B 面板接口 state / doctor / spend / export：都能返回；不带 full=1 时没有测试号码、名字、群名（full=1 才有原名）
  Z 日志里没有本插件的报错堆栈；隐私守护：本插件的日志、面板四个接口、指令回复里没有测试用的号码、名字、群名
用法：python tests/e2e_more.py [插件目录 默认上一层] [--keep] [--alone（这个脚本不装兄弟插件，忽略）]
  只在临时文件夹里跑：模型是假的、QQ 端是假的，不连外网；随机端口。机器忙时设 E2E_SLOW=2（等待乘它）。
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
    sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else Path(__file__).resolve().parent.parent
).resolve()
KEEP = "--keep" in sys.argv
PNAME = PLUGIN_SRC.name
BIN = Path(sys.executable).parent
ASTRBOT = str(BIN / "astrbot") if (BIN / "astrbot").exists() else (shutil.which("astrbot") or "astrbot")
SLOW = float(os.environ.get("E2E_SLOW") or 1)
try:  # 只读版本号，不 import astrbot.core（统一做法五.1）
    from importlib.metadata import version as _pkg_version

    AB_VER = _pkg_version("AstrBot")
except Exception:  # noqa: BLE001
    AB_VER = ""
V430 = AB_VER.startswith("4.30")

# 编的号码（5 位）和名字；群带群名（群名也不能进日志 / 面板）
SELF, A, B, C, OWNER, FAKE, ADMIN = 99999, 30011, 30012, 30013, 30014, 30015, 30019
G1, G2, G3, G4, G5, G6, G7, G8 = 7101, 7102, 7103, 7104, 7105, 7106, 7107, 7108
NAMES = {SELF: "大头鲢", A: "阿木", B: "小橙", C: "老周", OWNER: "大熊", FAKE: "小鹿", ADMIN: "柚子"}
CARDS = {FAKE: "群主"}  # 名片改成「群主」的普通群友（冒充）
ROLES = {OWNER: "owner"}
GROUP_NAMES = {G1: "火锅研究三班", G2: "周末羽毛球队", G3: "楼下奶茶群", G4: "考研互助二组", G5: "猫咪交流群", G6: "夜跑打卡群",
               G7: "桌游周末局", G8: "露营装备群"}
GUARD_NUMS = (SELF, A, B, C, OWNER, FAKE, ADMIN, G1, G2, G3, G4, G5, G6, G7, G8)
GUARD_NAMES = tuple(NAMES[x] for x in (A, B, C, OWNER, FAKE, ADMIN)) + tuple(GROUP_NAMES.values())
RES = []


def check(cond, msg, why=""):
    RES.append((bool(cond), msg))
    print(("  [过]   " if cond else "  [没过] ") + msg + ("" if cond or not why else f"\n           {str(why)[:900]}"), flush=True)
    return bool(cond)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


LLM_PORT, WS_PORT, DASH_PORT = free_port(), free_port(), free_port()
ROOT = Path(tempfile.mkdtemp(prefix="astrbot-e2e-more-"))
SECRET = "e2e-secret-" + "abcdef" * 6
API = f"http://127.0.0.1:{DASH_PORT}/api/v1/plugins/extensions/{PNAME}"
chat_calls, judge_calls, rescue_calls, line_calls = [], [], [], []
JUDGE = {"answer": "不是"}
# 一段长回话：三句、六十来个字（自己分段会切成 2～3 条）
LONG = "今天下午我去了一趟超市买东西，人特别多。买了好多新鲜的水果回来，有苹果有香蕉还有橙子。晚上大家一起来吃吧，顺便聊聊周末去哪里玩！"
CMD_SAID = []  # 指令的回复（隐私守护也搜）


def text_of(m):
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
    return ""


def first_text(m):
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return next((p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text"), "")
    return ""


def _reply(body, text=None, tool_calls=None):
    msg = {"role": "assistant", "content": text}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return web.json_response({
        "id": "x", "object": "chat.completion", "created": int(time.time()), "model": body.get("model", "fake"),
        "choices": [{"index": 0, "message": msg, "finish_reason": "tool_calls" if tool_calls else "stop"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
    })


# ───────────── 假模型 ─────────────
async def chat_completions(request):
    body = await request.json()
    msgs = body.get("messages") or []
    system = "\n".join(text_of(m) for m in msgs if m.get("role") == "system")
    users = [m for m in msgs if m.get("role") == "user"]
    first = first_text(users[-1]) if users else ""  # 这一轮他说的那句（工具调完再叫一次时，最后一条是工具结果）
    if "你在旁观一个 QQ 群" in system:
        judge_calls.append({"t": time.time(), "body": text_of(msgs[-1]) if msgs else ""})
        return _reply(body, JUDGE["answer"])
    if "你上一次没有给出正文" in system:
        rescue_calls.append({"t": time.time()})
        return _reply(body, "补救：这是补上的一句")
    if "突然安静了几分钟" in system or "现在想下线" in system:
        line_calls.append({"t": time.time()})
        return _reply(body, "主动说的一句")
    chat_calls.append({"t": time.time(), "first": first, "last": text_of(msgs[-1]) if msgs else "", "messages": msgs})
    if "BOOM" in first:
        return web.json_response({"error": {"message": "boom 假的接口报错", "type": "server_error"}}, status=500)
    if "SLOWQ" in first:
        await asyncio.sleep(8.0)
        return _reply(body, "慢慢回的这一句")
    if "EMPTY" in first:
        return _reply(body, "")
    if "TOOLSAME" in first:
        if any(m.get("role") == "tool" for m in msgs):
            return _reply(body, LONG)  # 工具调完：最后又回一模一样的一句（AstrBot 发送那一步会跳过它）
        args = json.dumps({"messages": [{"type": "plain", "text": LONG}]}, ensure_ascii=False)
        return _reply(body, None, [{"id": "call_e2e_1", "type": "function",
                                    "function": {"name": "send_message_to_user", "arguments": args}}])
    if "LONGSEG" in first:
        await asyncio.sleep(2.0)  # 想 2 秒：这中间别人说一句，引用才有意义
        return _reply(body, LONG)
    return _reply(body, f"收到第{len(chat_calls)}句")


async def models(request):
    return web.json_response({"object": "list", "data": [{"id": "fake-model", "object": "model"}]})


# ───────────── 假 QQ 端（NapCat 反向 WebSocket） ─────────────
class FakeQQ:
    def __init__(self):
        self.ws = None
        self.mid = 40000 + int(time.time()) % 1000 * 5  # 消息号 4 万多：跟测试号码、群号都不会撞
        self.sent = []  # (群号 / -QQ 号, 文字, 时间, 消息号)
        self.msgs = {}
        self.acts = []  # 别的动作（回戳、正在输入……）：(动作, 参数, 时间)
        self.new_sent = asyncio.Event()

    async def connect(self):
        for _ in range(240):
            try:
                self.ws = await websockets.connect(
                    f"ws://127.0.0.1:{WS_PORT}/ws/", additional_headers={"X-Self-ID": str(SELF), "X-Client-Role": "Universal"})
                break
            except Exception:
                await asyncio.sleep(0.5)
        if not self.ws:
            raise RuntimeError("连不上 AstrBot 的反向 WebSocket")
        asyncio.create_task(self.loop())
        await self.ws.send(json.dumps({"post_type": "meta_event", "meta_event_type": "lifecycle", "sub_type": "connect",
                                       "self_id": SELF, "time": int(time.time())}))

    def sender(self, uid):
        return {"user_id": uid, "nickname": NAMES.get(uid, "某人"), "card": CARDS.get(uid, NAMES.get(uid, "")),
                "role": ROLES.get(uid, "member")}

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
                    text = ("".join((s.get("data") or {}).get("text", "") for s in msg
                                    if isinstance(s, dict) and s.get("type") == "text")
                            if isinstance(msg, list) else str(msg))
                    gid = int(p.get("group_id") or 0) or -int(p.get("user_id") or 0)
                    self.sent.append((gid, text, time.time(), self.mid))
                    data = {"message_id": self.mid}
                    self.new_sent.set()
                elif act == "get_group_member_info":
                    data = dict(self.sender(int(p.get("user_id") or 0)), group_id=int(p.get("group_id") or 0))
                elif act == "get_group_info":
                    g = int(p.get("group_id") or 0)
                    data = {"group_id": g, "group_name": GROUP_NAMES.get(g, ""), "member_count": 30}
                elif act in ("get_stranger_info", "get_login_info"):
                    uid = int(p.get("user_id") or SELF)
                    data = {"user_id": uid, "nickname": NAMES.get(uid, "某人")}
                else:
                    self.acts.append((act, p, time.time()))
                await self.ws.send(json.dumps({"status": "ok", "retcode": 0, "data": data, "echo": echo}))
        except Exception:
            pass

    async def say(self, gid, uid, text="", at_bot=False, at=None):
        self.mid += 1
        segs = []
        if at_bot:
            segs.append({"type": "at", "data": {"qq": str(SELF)}})
        if at:
            segs.append({"type": "at", "data": {"qq": str(at)}})
        if text:
            segs.append({"type": "text", "data": {"text": (" " if at_bot or at else "") + text}})
        ev = {"post_type": "message", "message_type": "group", "sub_type": "normal", "message_id": self.mid,
              "group_id": gid, "group_name": GROUP_NAMES.get(gid, ""), "user_id": uid, "self_id": SELF,
              "time": int(time.time()), "message": segs, "raw_message": text, "font": 0, "sender": self.sender(uid)}
        await self.ws.send(json.dumps(ev, ensure_ascii=False))
        return self.mid

    async def say_private(self, uid, text):
        self.mid += 1
        ev = {"post_type": "message", "message_type": "private", "sub_type": "friend", "message_id": self.mid,
              "user_id": uid, "self_id": SELF, "time": int(time.time()),
              "message": [{"type": "text", "data": {"text": text}}], "raw_message": text, "font": 0,
              "sender": {"user_id": uid, "nickname": NAMES.get(uid, "某人")}}
        await self.ws.send(json.dumps(ev, ensure_ascii=False))
        return self.mid

    async def poke(self, gid, uid):
        await self.ws.send(json.dumps({"post_type": "notice", "notice_type": "notify", "sub_type": "poke", "group_id": gid,
                                       "user_id": uid, "target_id": SELF, "self_id": SELF, "time": int(time.time())}))

    def reply_of(self, mid):
        return next((str((x.get("data") or {}).get("id")) for x in self.msgs.get(mid) or []
                     if isinstance(x, dict) and x.get("type") == "reply"), None)

    def got(self, where, since):
        return [x for x in self.sent if x[0] == where and x[2] >= since]

    async def wait_n(self, where, since, n=1, timeout=15.0):
        end = time.time() + timeout * SLOW
        while time.time() < end:
            if len(self.got(where, since)) >= n:
                return self.got(where, since)
            self.new_sent.clear()
            try:
                await asyncio.wait_for(self.new_sent.wait(), max(0.05, end - time.time()))
            except asyncio.TimeoutError:
                pass
        return self.got(where, since)


# ───────────── 临时 AstrBot ─────────────
BASE = {  # 插件配置：每次都从 schema 默认值起，再叠这些。开头这份不动档位管的项 —— 动了的话第一次加载会被当成
    # 「升级上来、以前改过档位管的项」自动换成「自定义」档（_migrate_preset），H 段就测不到「默认」档了
    "alive": {"preset": "default"},
    "gather": {"enable": False},  # 攒一攒这套不测（它要等几秒，时序更难控）
    "rhythm": {"exit_line_prob": 0.0},
    "guard": {"rescue_cooldown_sec": 0},
}
# H 段以后：「自定义」档，细项照填的（不挑着接、不冷场试探；同一个人连着接 10 轮；接话线 3 分）
CUSTOM_RHYTHM = {"reply_prob": 0.0, "probe_prob": 0.0, "exit_line_prob": 0.0, "max_turns": 10, "yes_score": 3.0}


def plugin_conf(**groups):
    schema = json.loads((PLUGIN_SRC / "_conf_schema.json").read_text(encoding="utf-8"))
    # （v0.7.0）最外层多了「还要调别的」（show_section，不是分组）：照它自己的默认值
    c = {g: ({k: v.get("default") for k, v in (gv.get("items") or {}).items()} if gv.get("type") == "object" else gv.get("default"))
         for g, gv in schema.items()}
    for src in (BASE, groups):
        for g, v in src.items():
            c.setdefault(g, {}).update(v)
    return c


def setup_root():
    env = dict(os.environ, ASTRBOT_ROOT=str(ROOT))
    subprocess.run([ASTRBOT, "init", "-y"], cwd=ROOT, env=env, check=True, capture_output=True)
    shutil.copytree(PLUGIN_SRC, ROOT / "data" / "plugins" / PNAME,
                    ignore=shutil.ignore_patterns("__pycache__", "dev", "*.pyc", ".git", "tests", ".ruff_cache"))
    code = ("from astrbot.core.config.astrbot_config import AstrBotConfig;"
            f"AstrBotConfig(config_path=r'{ROOT / 'data' / 'cmd_config.json'}')")
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, check=True, capture_output=True)
    p = ROOT / "data" / "cmd_config.json"
    cfg = json.loads(p.read_text(encoding="utf-8-sig"))
    cfg["platform"] = [{"id": "napcat", "type": "aiocqhttp", "enable": True, "ws_reverse_host": "127.0.0.1",
                        "ws_reverse_port": WS_PORT, "ws_reverse_token": ""}]
    cfg["platform_settings"]["rate_limit"]["count"] = 1000
    cfg["admins_id"] = [str(ADMIN)]
    cfg.setdefault("dashboard", {}).update(port=DASH_PORT, host="127.0.0.1", jwt_secret=SECRET)
    cfg["provider"] = [{"id": "fake", "type": "openai_chat_completion", "provider_type": "chat_completion", "enable": True,
                        "key": ["sk-fake"], "api_base": f"http://127.0.0.1:{LLM_PORT}/v1", "timeout": 30,
                        "model": "fake-model", "modalities": ["text", "tool_use"]}]
    cfg.setdefault("provider_settings", {})["default_provider_id"] = "fake"
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    pc = ROOT / "data" / "config" / f"{PNAME}_config.json"
    pc.parent.mkdir(parents=True, exist_ok=True)
    pc.write_text(json.dumps(plugin_conf(), ensure_ascii=False, indent=2), encoding="utf-8")


def log_text():
    return (ROOT / "astrbot_stdout.log").read_text(encoding="utf-8", errors="replace")


def plugin_log():
    return pg.plugin_log(log_text(), PNAME)


def mine_tb(text):
    return [blk[:300] for blk in text.split("Traceback (most recent call last)")[1:]
            if PNAME in blk[:6000].replace("\\", "/")]


async def api_get(s, hdr, path="state"):
    async with s.get(f"{API}/{path}", headers=hdr) as r:
        return r.status, ((await r.json(content_type=None)) or {})


async def api_post(s, hdr, body):
    async with s.post(f"{API}/action", headers=hdr, json=body) as r:
        return r.status, ((await r.json(content_type=None)) or {})


async def set_config(s, hdr, **groups):
    async with s.put(f"http://127.0.0.1:{DASH_PORT}/api/v1/plugins/{PNAME}/config", headers=hdr,
                     json={"config": plugin_conf(**groups)}) as r:
        d = await r.json(content_type=None)
    await asyncio.sleep(2.0 * SLOW)  # 插件热重载
    return r.status, d


async def cmd(qq, where, uid, text, quiet=4.0):
    """发一条指令 → (回的话[], 这期间叫了几次对话模型)；where = 群号，0 = 私聊"""
    nc, t0 = len(chat_calls), time.time()
    if where:
        await qq.say(where, uid, text)
        got = await qq.wait_n(where, t0, 1, timeout=quiet)
    else:
        await qq.say_private(uid, text)
        got = await qq.wait_n(-uid, t0, 1, timeout=quiet)
    await asyncio.sleep(1.0)
    said = [x[1] for x in qq.got(where or -uid, t0)]
    CMD_SAID.extend(said)
    return said, len(chat_calls) - nc


async def caps_now(s, hdr):
    """体检重查一遍 → (能力那几行 id → 一条, 面板 compat.today 的计数, 整份 state)"""
    await api_post(s, hdr, {"op": "checkup"})
    _, doc = await api_get(s, hdr, "doctor")
    _, st = await api_get(s, hdr, "state")
    items = {x.get("id"): x for x in ((doc.get("data") or {}).get("items") or [])}
    sd = st.get("data") or {}
    return items, (((sd.get("alive") or {}).get("compat") or {}).get("today") or {}), sd


def _plain(t):
    return re.sub(r"[。，！？、\s]", "", t or "")


# ───────────── 各段 ─────────────
async def part_poke(qq, s, hdr):
    print("\n[H 回戳（复查 S7）：默认档不回戳；回戳选「开」才回]")
    t0 = time.time()
    await qq.poke(G3, A)
    await asyncio.sleep(4.0 * SLOW)
    acts = [a for a in qq.acts if a[2] >= t0 and "poke" in a[0]]
    check(not acts and "回戳关着" in plugin_log(),
          "「默认」档：被戳了不回戳（rhythm.poke_back 跟着档位，只在「话多」「自定义」开）；日志写了为什么",
          (acts, [x for x in plugin_log().splitlines() if "戳了它一下" in x][-2:]))
    code, _ = await set_config(s, hdr, rhythm=dict(BASE["rhythm"], poke_back="on", poke_back_prob=1.0))  # 还是「默认」档
    t1 = time.time()
    await qq.poke(G3, B)
    for _ in range(int(20 * SLOW)):
        if [a for a in qq.acts if a[2] >= t1 and "poke" in a[0]]:
            break
        await asyncio.sleep(0.5)
    acts = [a for a in qq.acts if a[2] >= t1 and "poke" in a[0]]
    check(code == 200 and acts and acts[0][0] in ("group_poke", "send_poke")
          and str((acts[0][1] or {}).get("user_id")) == str(B),
          "回戳选「开」、概率 1：回戳了（零成本：group_poke，不叫模型）", acts[:2])
    await set_config(s, hdr, alive={"preset": "custom"}, rhythm=CUSTOM_RHYTHM)  # 后面几段：自定义档（细项照填的）


async def part_commands(qq, s, hdr):
    print("\n[A 指令：/活人感 体检、/活人感 排障（群主 / 冒充群主的 / AstrBot 管理员）]")
    said, n = await cmd(qq, G1, OWNER, "/活人感 体检")
    body = "\n".join(said)
    check(said and "体检" in body and n == 0, "群主在群里发「/活人感 体检」：回了体检结果，没叫模型", (said, n))
    hits = pg.find(body, GUARD_NUMS, GUARD_NAMES)
    check(said and not hits and not re.search(r"\d{5,}", body),
          "体检回话里没有测试号码、名字、群名（5 位以上的数字一个都没有）", hits[:5])
    said, n = await cmd(qq, G1, OWNER, "/活人感 体检")
    check(not said and n == 0,
          "30 秒里同一个群再发：不回，而且没叫模型（复查 M1：不回也停事件，不会被 AstrBot 当成聊天）", (said, n))
    said, n = await cmd(qq, G1, FAKE, "/活人感 体检")
    check(said and "只给群主、群管理员和 AstrBot 管理员看" in said[0] and n == 0,
          "名片改成「群主」的普通群友：用不了（只认 QQ 给的身份），没叫模型", (said, n))
    said, n = await cmd(qq, G1, FAKE, "/活人感 体检")
    check(not said and n == 0, "没权限那句 30 秒里只说一次：再发不回、也没叫模型", (said, n))
    said, n = await cmd(qq, G1, A, "/活人感")
    check(not said and n == 0, "普通群友发「/活人感」（没权限那句还在限频里）：不回、也没叫模型", (said, n))
    said, n = await cmd(qq, G1, OWNER, "/活人感 排障")
    check(said and said[0].startswith("排障信息由 AstrBot 管理员在面板导出：") and n == 0,
          "群主发「/活人感 排障」：只回一句去面板导出（不在群里贴）", said)
    said, n = await cmd(qq, 0, ADMIN, "/活人感 体检")
    body = "\n".join(said)
    check(said and "体检" in body and n == 0 and not pg.find(body, GUARD_NUMS, GUARD_NAMES),
          "AstrBot 管理员私聊发「/活人感 体检」：全局明细，同样没有测试号码、名字、群名", (said[:1], n))


async def part_errors(qq, s, hdr):
    print("\n[C 报错识别（两版各一条）：模型接口报错]")
    # AstrBot 对接口 500 会退避重试 5 次（1+2+4+8 秒，两版都是）：报错那句十几秒后才到发送前那一步 —— 等兜底拦下来的那条日志
    t0 = time.time()
    nlog = plugin_log().count("框架报错没发出去")
    await qq.say(G1, A, "BOOM 在吗", at_bot=True)
    for _ in range(int(60 * SLOW)):
        if plugin_log().count("框架报错没发出去") > nlog:
            break
        await asyncio.sleep(0.5)
    await asyncio.sleep(1.5)
    said = [x[1] for x in qq.got(G1, t0)]
    check(plugin_log().count("框架报错没发出去") > nlog
          and not [x for x in said if any(w in x for w in ("Error", "错误", "error", "Traceback", "失败"))],
          "群里：模型接口报错的那句拦下了、没发出去", said)
    t1 = time.time()
    await qq.say_private(A, "BOOM 私聊在吗")
    got = await qq.wait_n(-A, t1, 1, timeout=30)
    await asyncio.sleep(1.0)
    said_p = [x[1] for x in qq.got(-A, t1)]
    check(len(said_p) == 1 and "（系统提示）" in said_p[0] and not any(w in said_p[0] for w in ("Error", "错误")),
          "私聊：报错没发，换成一句系统提示", said_p)
    items, today, sd = await caps_now(s, hdr)
    g = ((sd.get("guard") or {}).get("today") or {})
    cats = g.get("err_cats") or {}
    cap = (items.get("cap.errors") or {}).get("title", "")
    if V430:
        check(int(g.get("agent_err", 0)) >= 1 and cats.get("server", 0) >= 1 and "run_end_reason" in cap,
              "（4.30）认报错走 on_agent_done 的 run_end_reason=error：面板记了、按类别「server」；体检写明这一版看 run_end_reason",
              (g, cap))
    else:
        check(int(g.get("errors", 0)) >= 1 and cats.get("server", 0) >= 1 and "看文字" in cap,
              "（4.29.4）认报错看发出去之前的那句（「LLM 响应错误: …」）：面板记了、按类别「server」；体检写明这一版看文字",
              (g, cap))
    lg = plugin_log()
    check(not pg.find(lg, GUARD_NUMS, GUARD_NAMES) and ("框架报错没发出去" in lg or "报错" in lg),
          "日志里写了拦下的报错（类别打了、号码名字打码）", [x for x in lg.splitlines() if "报错" in x][-2:])


async def part_split(qq, s, hdr):
    print("\n[D 自己分段（B10）+ 工具发过同一句不切（复查 M3）]")
    t0 = time.time()
    m_a = await qq.say(G2, A, "LONGSEG 你下午干嘛去了", at_bot=True)
    await asyncio.sleep(1.0)
    await qq.say(G2, B, "我也想知道")  # 找她那条之后有别人说话：第一条挂引用才有意义
    got = await qq.wait_n(G2, t0, 2, timeout=20)
    await asyncio.sleep(6.0 * SLOW)  # 段与段之间按轻节奏等
    got = qq.got(G2, t0)
    texts = [x[1] for x in got]
    check(2 <= len(got) <= 3 and _plain("".join(texts)) == _plain(LONG),
          f"一段长回话切成了 {len(got)} 条，字一个不少", texts)
    check(got and qq.reply_of(got[0][3]) == str(m_a) and all(qq.reply_of(x[3]) is None for x in got[1:]),
          "只有第一条挂引用（引用的是找她的那条）", [(x[1][:8], qq.reply_of(x[3])) for x in got])
    check(got and not any(t.endswith("。") for t in texts), "段尾的句号去掉了（「！」留着）", texts)
    _, st = await api_get(s, hdr, "state")
    sdt = (((st.get("data") or {}).get("send") or {}).get("today") or {})
    check(sdt.get("split", 0) >= 1 and sdt.get("split_segs", 0) >= 2, "面板：今天自己分段 1 轮以上", sdt)

    t1 = time.time()
    nc = len(chat_calls)
    await qq.say(G2, C, "TOOLSAME 推荐点吃的", at_bot=True)
    await qq.wait_n(G2, t1, 1, timeout=20)
    await asyncio.sleep(6.0 * SLOW)
    got = qq.got(G2, t1)
    used_tool = any(any(m.get("role") == "tool" for m in c["messages"]) for c in chat_calls[nc:])
    check(used_tool and len(got) == 1 and _plain(got[0][1]) == _plain(LONG),
          "模型先用 send_message_to_user 发了这句、最后又回一模一样的一句：只发了一次（没被切成几段再发一遍）",
          (used_tool, [x[1] for x in got]))
    check("这一轮不自己分段" in plugin_log() and "send_message_to_user" in plugin_log(),
          "日志写了这一轮为什么不自己分段（工具已经发过一模一样的一句）",
          [x for x in plugin_log().splitlines() if "不自己分段" in x][-2:])


async def part_steer(qq, s, hdr):
    print("\n[E 免打扰 + 被 @ 也不回：她正在回 A 的时候进了免打扰，B @ 她]")
    tz = timezone(timedelta(hours=8))
    now = datetime.now(tz)
    T = (now + timedelta(minutes=1)).replace(second=0, microsecond=0)
    if (T - now).total_seconds() < 12 * SLOW:  # 来不及改配置、等它热重载：再往后一分钟
        T += timedelta(minutes=1)
    span = f"{T.strftime('%H:%M')}-{(T + timedelta(minutes=60)).strftime('%H:%M')}"
    await set_config(s, hdr, alive={"preset": "custom", "quiet_hours": [span], "quiet_tz": "Asia/Shanghai",
                                    "quiet_at_too": True}, rhythm=CUSTOM_RHYTHM)
    wait = (T - datetime.now(tz)).total_seconds() - 4.0
    await asyncio.sleep(max(0.0, wait))
    t0 = time.time()
    await qq.say(G4, A, "SLOWQ 你帮我想想这道题", at_bot=True)  # 免打扰前 4 秒：照回（模型要想 8 秒）
    await asyncio.sleep(max(0.0, (T - datetime.now(tz)).total_seconds()) + 1.5)
    a_call = [c for c in chat_calls if "SLOWQ" in c["first"] and c["t"] >= t0]
    check(a_call and a_call[0]["t"] < T.timestamp(),
          "（前提）A 那一轮在免打扰开始之前就在想了（这时候她正在回话）", [(c["t"] - T.timestamp()) for c in a_call])
    tb = time.time()
    await qq.say(G4, B, "QUIETB 你也看看我这个", at_bot=True)
    await asyncio.sleep(12.0 * SLOW)
    seen = [c for c in chat_calls if c["t"] >= tb and "QUIETB" in json.dumps(c["messages"], ensure_ascii=False)]
    to_g4 = [x[1] for x in qq.got(G4, tb)]
    check(not seen, "模型一次都没看到 B 那句（没被并进正在回 A 的那一轮，也没单独回）", [c["first"][:40] for c in seen])
    check(not [x for x in to_g4 if "QUIETB" in x or "收到第" in x], "B 那句没回", to_g4)
    items, today, sd = await caps_now(s, hdr)
    lg = plugin_log()
    if V430:
        check(int(today.get("steer_gate", 0)) >= 1 and "在消息入口先拦" in lg,
              "（4.30）运行中追加谁的话都并、在等待钩子之前就截走：活人感在消息入口那道闸拦下（日志、计数都有）",
              (today, [x for x in lg.splitlines() if "[免打扰]" in x][-2:]))
    else:
        check(int(today.get("steer_gate", 0)) == 0 and "被 @ 也不回" in lg,
              "（4.29.4）运行中追加只并同一个人：B 那句走正常流程，在等待那一步被免打扰拦下",
              (today, [x for x in lg.splitlines() if "[免打扰]" in x][-2:]))
    await set_config(s, hdr, alive={"preset": "custom"}, rhythm=CUSTOM_RHYTHM)  # 恢复：不免打扰


async def part_burst(qq, s, hdr):
    print("\n[F 5 分钟总闸（B8）：同一个群 5 分钟里说够 5 句 → 不再接话；@ 照回]")
    JUDGE["answer"] = "是"
    t0 = time.time()
    await qq.say(G5, A, "总闸测试在吗", at_bot=True)
    await qq.wait_n(G5, t0, 1)
    await asyncio.sleep(1.0)
    took = 1
    for line in ("你刚才说的啥意思", "你再说说你的看法呢", "那你觉得明天会下雨吗", "你还在吗"):
        t1 = time.time()
        await qq.say(G5, A, line)
        took += bool(await qq.wait_n(G5, t1, 1, timeout=10))
        await asyncio.sleep(1.0)
    t2 = time.time()
    await qq.say(G5, A, "你怎么不说话了呀")
    blocked = not await qq.wait_n(G5, t2, 1, timeout=6)
    t3 = time.time()
    await qq.say(G5, A, "总闸拦不住 @ 吧", at_bot=True)
    at_ok = bool(await qq.wait_n(G5, t3, 1))
    JUDGE["answer"] = "不是"
    lg = plugin_log()
    check(took == 5 and blocked and "（总闸 5 句）" in lg,
          f"@ 一次 + 接话 4 句 = 5 句以后，第 6 句接话不接了（日志：这 5 分钟已经说了 5 句）；前面回了 {took} 句",
          (took, blocked, [x for x in lg.splitlines() if "总闸" in x][-1:]))
    check(at_ok, "总闸到了：被 @ 照回（有人找它不受限）")


async def part_unsought_empty(qq, s, hdr):
    print("\n[G 群里没人找她的那一轮模型空回（复查 S4）：不补调、不发；私聊照补]")
    t0 = time.time()
    await qq.say(G6, A, "空回测试在吗", at_bot=True)
    await qq.wait_n(G6, t0, 1)
    await asyncio.sleep(1.0)
    nr, nc, t1 = len(rescue_calls), len(chat_calls), time.time()
    await qq.say(G6, A, "EMPTY 你刚才说的啥意思")  # 没 @：接话（follow），不算有人找她
    await asyncio.sleep(8.0 * SLOW)
    asked = [c for c in chat_calls[nc:] if "EMPTY" in c["first"]]
    check(asked and not qq.got(G6, t1) and len(rescue_calls) == nr,
          "接话那一轮模型空回：没补调、群里什么都没发（没人找她，当成不说）",
          (len(asked), [x[1] for x in qq.got(G6, t1)], len(rescue_calls) - nr))
    nr, t2 = len(rescue_calls), time.time()
    await qq.say_private(A, "EMPTY 私聊在吗")
    got = await qq.wait_n(-A, t2, 1, timeout=20)
    check(got and "补救：" in got[0][1] and len(rescue_calls) == nr + 1, "私聊空回：照旧补调一次、发补到的那句", [x[1] for x in got])


async def part_fresh(qq, s, hdr):
    """（v0.7.0 统一做法十.1 目标）刚装好（AstrBot 出厂设置 + 插件默认配置，只配了 QQ 和一个模型）：体检没有要处理、没有建议"""
    print("\n[0b 刚装好的体检：没有要处理、没有建议（十.1）；提示照列]")
    code, dc = await api_get(s, hdr, "doctor?refresh=1")
    dd = dc.get("data") or {}
    items = dd.get("items") or []
    bad = [(x.get("id"), x.get("status"), x.get("title")) for x in items if x.get("status") in ("error", "warn")]
    infos = [x.get("title") for x in items if x.get("status") == "info"]
    print(f"  （刚装好的提示 {len(infos)} 条：{'；'.join(infos)}）")
    check(code == 200 and items and not bad and dd.get("headline") == "正常" and (dd.get("summary") or {}).get("info", 0) >= 1,
          f"刚装好：没有要处理、没有建议，最上面那句话是「正常」（{len(infos)} 条提示，「只 @ 机器人是否触发等待」在里面）", bad or dd.get("headline"))
    check(any("只 @ 机器人是否触发等待" in str(t) for t in infos), "「只 @ 机器人是否触发等待」（AstrBot 默认开）报的是提示，建议关掉自带的", infos)
    noref = [x.get("id") for x in items if x.get("ref") and not x.get("go")]
    first = [x.get("id") for x in items if x.get("first")]
    mj = next((x for x in items if x.get("id") == "model.judge"), {})
    ew = next((x for x in items if str(x.get("id", "")).startswith("astrbot.empty_wait")), {})
    check(items and not noref and sorted(first) == sorted([mj.get("id"), ew.get("id")]) and (mj.get("go") or {}).get("kind") == "conf"
          and mj["go"].get("special") == "select_provider" and any(m.get("id") == "fake" for m in dd.get("models") or [])
          and (ew.get("go") or {}).get("kind") == "link" and ew["go"].get("hash") == "/config",
          "（v0.7.0 十一.2）每一条有 ref 的都带「去改」；新手先做的两条：接话判断没另选模型（面板就地画选模型的下拉，带 models）、"
          "「只 @ 机器人是否触发等待」（复制直达地址 #/config + 点法）", (noref, first, mj.get("go"), ew.get("go")))
    w = str(ew.get("where") or "")
    check(("更多配置" in w) == V430 and w.startswith("配置文件 → 平台与消息 → 基本"),
          f"「去哪改」只写这一版 AstrBot 的点法（{AB_VER}：{'4.30 收在「更多配置」里' if V430 else '4.29.4 直接在「基本」里'}）", w)


async def part_conf(qq, s, hdr):
    print("\n[I 面板改配置（set_conf：save_config，不重载插件）]")
    cfg_file = ROOT / "data" / "config" / f"{PNAME}_config.json"
    n_boot = log_text().count("[活人感] v")
    _, st0 = await api_get(s, hdr, "state")
    sc0 = (((st0.get("data") or {}).get("alive") or {}).get("selfcheck") or {}).get("at")  # 这个实例开机时自检的时间（只在内存里）
    code, d = await api_post(s, hdr, {"op": "set_conf", "key": "rhythm.judge_daily_max", "value": 77})
    dd = d.get("data") or {}
    check(code == 200 and d.get("status") == "ok" and str(dd.get("msg", "")).startswith("改好了：「接话：每天最多让模型判断几次」300 → 77")
          and dd.get("undo") == {"op": "set_conf", "key": "rhythm.judge_daily_max", "value": 300} and dd.get("alive"),
          "POST action op=set_conf：改好了（回执写原来是多少、带撤销），回的就是新的 state", str(d)[:300])
    await asyncio.sleep(1.5 * SLOW)
    try:
        on_disk = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
    except Exception as e:  # noqa: BLE001
        on_disk = {"err": repr(e)}
    check((on_disk.get("rhythm") or {}).get("judge_daily_max") == 77,
          "配置文件 data/config/<插件名>_config.json 里是新值（AstrBot 自己的 save_config 写的）", str(on_disk.get("rhythm"))[:200])
    async with s.get(f"http://127.0.0.1:{DASH_PORT}/api/v1/plugins/config", headers=hdr, params={"plugin_id": PNAME}) as r:
        wd, wcode = await r.json(content_type=None), r.status
    wcfg = ((wd or {}).get("data") or {}).get("config") or {}
    check(wcode == 200 and (wcfg.get("rhythm") or {}).get("judge_daily_max") == 77,
          "WebUI 读本插件配置的接口（配置弹窗打开时读的就是它）拿到的也是新值", (wcode, str(wd)[:300]))
    _, st1 = await api_get(s, hdr, "state")
    sc1 = (((st1.get("data") or {}).get("alive") or {}).get("selfcheck") or {}).get("at")
    check(log_text().count("[活人感] v") == n_boot and sc0 and sc1 == sc0,
          "插件没重载：开机那一行没再出现，内存里那份自检结果还是同一份（同一个实例）", (log_text().count("[活人感] v"), n_boot, sc0, sc1))
    check("面板里改了配置「接话：每天最多让模型判断几次」：300 → 77" in plugin_log(), "审计：日志里记了改了什么、原来是什么")
    code, bad = await api_post(s, hdr, {"op": "set_conf", "key": "rhythm.groups", "value": [str(G1)]})
    check(bad.get("status") == "error" and "不能在面板里改" in str(bad.get("message")), "白名单外的（群号名单）：不改，回一句人话", bad)
    code, d = await api_post(s, hdr, dd.get("undo") or {})
    await asyncio.sleep(1.5 * SLOW)
    on_disk = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
    check(d.get("status") == "ok" and (on_disk.get("rhythm") or {}).get("judge_daily_max") == 300, "撤销：改回 300", (on_disk.get("rhythm") or {}).get("judge_daily_max"))


async def follow(qq, gid, text, timeout=10):
    """不 @ 接着说一句 → 回了没有"""
    t = time.time()
    await qq.say(gid, A, text)
    got = bool(await qq.wait_n(gid, t, 1, timeout=timeout))
    await asyncio.sleep(1.0)
    return got


async def at_bot(qq, gid, text):
    t = time.time()
    await qq.say(gid, A, text, at_bot=True)
    got = bool(await qq.wait_n(gid, t, 1))
    await asyncio.sleep(1.0)
    return got


async def part_hold(qq, s, hdr):
    print("\n[J 「这一阵」：先别主动说话（按 ref）、临时档位、临时免打扰；重载插件以后还在]")
    M = pg.masker(ROOT, PLUGIN_SRC)
    JUDGE["answer"] = "是"
    ok7 = await at_bot(qq, G7, "这一阵测试在吗")
    ok8 = await at_bot(qq, G8, "另一个群在吗")
    _, st = await api_get(s, hdr, "state")
    sd = st.get("data") or {}
    seen = {x.get("show"): x.get("ref") for x in sd.get("seen") or []}
    ref7 = seen.get(M.gid(G7))
    check(ok7 and ok8 and ref7 and str(G7) not in json.dumps(sd.get("seen"), ensure_ascii=False),
          "（前提）两个群里 @ 它都回了；面板的选群下拉里有这两个群（只有编号和 ref，没有原群号）", (ok7, ok8, seen))
    code, d = await api_post(s, hdr, {"op": "hold", "kind": "hush", "scope": f"napcat:{G7}", "hours": 1})
    check(d.get("status") == "error" and "没有这个群" in str(d.get("message")), "原群号（「平台:群号」）被拒：面板只认 ref", d)
    code, d = await api_post(s, hdr, {"op": "hold", "kind": "hush", "scope": ref7, "hours": 1})
    dd = d.get("data") or {}
    check(d.get("status") == "ok" and str(dd.get("msg", "")).startswith(f"好了：{M.gid(G7)} 先别主动说话，到 ")
          and (dd.get("holds") or {}).get("n") == 1 and dd.get("undo") == {"op": "unhold", "id": "hush|" + ref7},
          "hold 先别主动说话（这个群 1 小时）：设上了，「现在临时生效的」列出来、带撤销", str(dd.get("msg"))[:200])
    no7 = not await follow(qq, G7, "你刚才说的啥意思")
    yes8 = await follow(qq, G8, "你刚才说的啥意思")
    at7 = await at_bot(qq, G7, "那 @ 你呢")
    check(no7 and yes8 and at7, "先别主动说话：这个群不 @ 的接话不接；@ 它照回；别的群照常接话", (no7, yes8, at7))
    hs = json.loads((ROOT / "data" / "plugin_data" / PNAME / "state.json").read_text(encoding="utf-8")).get("holds")
    check(hs and ref7 in json.dumps(hs) and str(G7) not in json.dumps(hs), "存档 state.json 的 holds 一节：群键是 ref，没有原群号", hs)
    n_boot = log_text().count("[活人感] v")
    async with s.post(f"http://127.0.0.1:{DASH_PORT}/api/v1/plugins/{PNAME}/reload", headers=hdr) as r:
        await r.text()
    end = time.monotonic() + 30 * SLOW
    while time.monotonic() < end and log_text().count("[活人感] v") <= n_boot:
        await asyncio.sleep(0.3)
    await asyncio.sleep(3 * SLOW)
    _, st = await api_get(s, hdr, "state")
    rows = ((st.get("data") or {}).get("holds") or {}).get("rows") or []
    check(log_text().count("[活人感] v") > n_boot and any(x.get("id") == "hush|" + ref7 for x in rows),
          "重载插件（跟配置弹窗点保存一样，新的实例读存档）以后：那一条还在", rows[:2])
    check(not await follow(qq, G7, "重载以后呢你还接吗"), "重载以后：这个群不 @ 的照样不接")
    code, d = await api_post(s, hdr, {"op": "unhold", "id": "hush|" + ref7})
    check(d.get("status") == "ok" and str((d.get("data") or {}).get("msg", "")).startswith(f"撤销了：{M.gid(G7)} 先别主动说话"),
          "unhold：撤销了", d.get("data", {}).get("msg") if isinstance(d.get("data"), dict) else d)
    back = await at_bot(qq, G7, "撤销以后在吗") and await follow(qq, G7, "那你刚才说的啥意思")
    check(back, "撤销以后：不 @ 的接话又接了")
    # 临时档位来回一趟
    code, d = await api_post(s, hdr, {"op": "hold", "kind": "preset", "scope": ref7, "hours": 1, "preset": "chatty"})
    _, st = await api_get(s, hdr, "state")
    g7 = next((g for g in ((st.get("data") or {}).get("rhythm") or {}).get("groups") or [] if g.get("g") == M.gid(G7)), {})
    check(d.get("status") == "ok" and g7.get("temp") == "话多", "hold 临时档位（这个群「话多」）：各个群那一行标着「临时按话多」", g7)
    code, d = await api_post(s, hdr, {"op": "unhold", "id": "preset|" + ref7})
    check(d.get("status") == "ok" and "撤销了" in str((d.get("data") or {}).get("msg")), "临时档位撤销")
    # 临时免打扰（所有群）
    code, d = await api_post(s, hdr, {"op": "hold", "kind": "dnd", "hours": 1})
    _, st = await api_get(s, hdr, "state")
    q = ((st.get("data") or {}).get("alive") or {}).get("quiet") or {}
    check(d.get("status") == "ok" and str((d.get("data") or {}).get("msg", "")).startswith("好了：所有群免打扰") and q.get("on") and q.get("temp"),
          "hold 免打扰（所有群）：面板的免打扰状态开着（写着临时到几点）", q)
    no8 = not await follow(qq, G8, "免打扰了你还接吗")
    at8 = await at_bot(qq, G8, "免打扰拦不住 @ 吧")
    check(no8 and at8, "临时免打扰：不 @ 的不接，@ 照回（「免打扰时被 @ 也不回」关着）", (no8, at8))
    code, d = await api_post(s, hdr, {"op": "unhold", "id": "dnd|*"})
    _, st = await api_get(s, hdr, "state")
    q = ((st.get("data") or {}).get("alive") or {}).get("quiet") or {}
    check(d.get("status") == "ok" and not q.get("on") and await follow(qq, G8, "撤销了你再说说"), "撤销以后：不在免打扰了，接话又接了")
    JUDGE["answer"] = "不是"
    lg = plugin_log()
    hl = [x for x in lg.splitlines() if "[这一阵]" in x]
    check(any(f"面板设了「{M.gid(G7)} 先别主动说话」" in x for x in hl) and any("面板撤销了「所有群免打扰」" in x for x in hl)
          and not any(str(G7) in x or str(G8) in x for x in hl),
          "日志：设、撤都记了一行 [这一阵]（打码：只有群#编号）", hl[-4:])


async def part_panel(qq, s, hdr):
    print("\n[B 面板接口：state / doctor / spend / export（不带 full=1 时打码）]")
    code, st = await api_get(s, hdr, "state")
    sd = st.get("data") or {}
    check(code == 200 and st.get("status") == "ok" and (sd.get("alive") or {}).get("astrbot", "").startswith(AB_VER[:4]),
          f"state：能返回（AstrBot {(sd.get('alive') or {}).get('astrbot')}）", str(st)[:300])
    code, dc = await api_get(s, hdr, "doctor")
    dd = dc.get("data") or {}
    check(code == 200 and dc.get("status") == "ok" and dd.get("items") and set(dd.get("summary") or {}) == {"error", "warn", "info", "ok", "skip"}
          and isinstance(dd.get("headline"), str) and dd["headline"] and len((dd.get("peers") or {}).get("known") or []) >= 10
          and "faq" not in dd and "yields" not in dd,
          "doctor（十.2）：体检结构（items、五级 summary）+ headline（一句话状态）+ peers（认得 / 装了的同类插件）", str(dc)[:300])
    code, sp = await api_get(s, hdr, "spend")
    sd_ = sp.get("data") or {}
    br = sd_.get("brief") or {}
    check(code == 200 and sp.get("status") == "ok" and sd_.get("rows") and isinstance(br.get("calls"), int) and br.get("cap", 0) > 0
          and br.get("off") is False and all({"use", "today_text", "tokens_text", "d7_text", "after_cap"} <= set(r) for r in sd_["rows"]),
          "spend：花费页（每种用途一行）+ 面板外壳要的 brief（额外调模型 n / 上限）和每行 use / today_text / tokens_text / d7_text / after_cap",
          str(sp)[:300])
    # （v0.7.0 统一做法十.2）共用的面板外壳是 index.html 旁边的 fishkit_panel.js（相对路径）：从 AstrBot 发页面的那个带 token 的地址拿
    async with s.get(f"http://127.0.0.1:{DASH_PORT}/api/v1/plugins/{PNAME}/views/panel", headers=hdr) as r:
        raw = json.dumps(await r.json(content_type=None), ensure_ascii=False)
    m = re.search(r'(/api/v1/plugins/[^"\s]+?/views/panel/_t/[^"\s/]+/)', raw)
    page_url = f"http://127.0.0.1:{DASH_PORT}{m.group(1)}" if m else ""
    html = js = ctype = ""
    st_html = st_js = 0
    if page_url:
        async with s.get(page_url) as r:
            st_html, html = r.status, await r.text()
        async with s.get(page_url + "fishkit_panel.js") as r:
            st_js, js, ctype = r.status, await r.text(), r.headers.get("Content-Type", "")
    local = (PLUGIN_SRC / "views" / "panel" / "fishkit_panel.js").read_text(encoding="utf-8")
    check(st_html == 200 and '<script src="fishkit_panel.js"></script>' in html and "FishPanel.mount(" in html and "bridge-sdk.js" in html,
          "从 AstrBot 的面板地址拿 index.html：200，引着同目录的 fishkit_panel.js、调 FishPanel.mount，AstrBot 插上了桥",
          (st_html, page_url[-60:], html[:200]))
    check(st_js == 200 and js == local and "javascript" in ctype,
          "同一个带 token 的地址拿 fishkit_panel.js（相对路径）：200、内容跟插件里的一模一样、按脚本发", (st_js, ctype, len(js), len(local)))
    async with s.get(f"{API}/export", headers=hdr) as r:
        ctype, ex = r.headers.get("Content-Type", ""), (await r.read()).decode("utf-8", errors="replace")
    check(r.status == 200 and "text/plain" in ctype and "排障信息" in ex, f"export：交出来的是 txt（{ctype}）", ex[:200])
    src = await pg.panel_texts(s, API, hdr)
    bad = pg.leaks(src, GUARD_NUMS, GUARD_NAMES)
    check(not bad, "面板四个接口（不带 full=1）：没有测试号码、名字、群名", bad[:6])
    async with s.get(f"{API}/state?full=1", headers=hdr) as r:
        full = pg.decoded(await r.text())
    check(any(NAMES[x] in full for x in (A, B, C)),
          "（对照）state?full=1（面板「显示完整号码」）才带原名 —— 说明上面的守护不是空搜", [NAMES[x] for x in (A, B, C) if NAMES[x] in full])


async def main():
    setup_root()
    pd_before = pg.tree(ROOT, PNAME)  # （v0.6.1）开跑前 data/plugin_data 下本插件目录以外的东西
    app = web.Application()
    app.router.add_post("/v1/chat/completions", chat_completions)
    app.router.add_get("/v1/models", models)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", LLM_PORT).start()
    env = dict(os.environ, ASTRBOT_ROOT=str(ROOT), DASHBOARD_PORT=str(DASH_PORT), PYTHONUNBUFFERED="1",
               ASTRBOT_DISABLE_METRICS="1")
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env[k] = "http://127.0.0.1:9"  # AstrBot 启动时自己想连外网：让它连不出去（测试不连外网）
    env["NO_PROXY"] = env["no_proxy"] = "127.0.0.1,localhost"
    log = open(ROOT / "astrbot_stdout.log", "w", encoding="utf-8")
    proc = subprocess.Popen([ASTRBOT, "run"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    tok = jwt.encode({"username": "astrbot", "exp": int(time.time()) + 3600}, SECRET, algorithm="HS256")
    hdr = {"Authorization": f"Bearer {tok}"}
    s = None
    try:
        qq = FakeQQ()
        await qq.connect()
        for _ in range(int(120 * SLOW)):
            if "[活人感] v" in log_text():
                break
            await asyncio.sleep(0.5)
        await asyncio.sleep(4 * SLOW)
        s = aiohttp.ClientSession()
        print(f"[0 装上：AstrBot {AB_VER or '?'}]")
        check("[活人感] v" in log_text() and not mine_tb(log_text()), "AstrBot 起来了、活人感加载了、没有本插件的堆栈",
              log_text()[-800:])
        await part_fresh(qq, s, hdr)
        code, d = await api_post(s, hdr, {"m": "budget", "do": "full", "hours": -1})
        check(code == 200 and d.get("status") == "ok", "（测试用）省 token「火力全开」一直开着：接话不掷骰子", d)
        await part_poke(qq, s, hdr)
        await part_commands(qq, s, hdr)
        await part_errors(qq, s, hdr)
        await part_split(qq, s, hdr)
        await part_steer(qq, s, hdr)
        await part_burst(qq, s, hdr)
        await part_unsought_empty(qq, s, hdr)
        await part_conf(qq, s, hdr)
        await part_hold(qq, s, hdr)
        await part_panel(qq, s, hdr)

        print("\n[Z 收尾：堆栈、隐私守护]")
        text = log_text()
        check(not mine_tb(text), "整个过程 AstrBot 日志里没有本插件的报错堆栈", mine_tb(text)[:3])
        src = {"本插件的日志": plugin_log(), "指令回复": "\n".join(CMD_SAID)}
        src.update(await pg.panel_texts(s, API, hdr))
        bad = pg.leaks(src, GUARD_NUMS, GUARD_NAMES)
        check(not bad and CMD_SAID and len(plugin_log()) > 2000,
              f"隐私守护：本插件的日志（{len(plugin_log().splitlines())} 行）、面板四个接口、{len(CMD_SAID)} 条指令回复里"
              "没有测试用的号码、名字、群名", bad[:8])
        # （v0.6.1 插件市场规则：插件只写自己的 data/plugin_data/<插件名>/）
        extra = pg.strays(ROOT, PNAME, pd_before)
        check(
            not extra and not (ROOT / "data" / "plugin_data" / "fatfish_common").exists()
            and (ROOT / "data" / "plugin_data" / PNAME / "fishkit_mask_salt.txt").is_file(),
            "跑完：data/plugin_data 下除了本插件目录，没有本插件建出来的别的目录或文件（盐在本插件目录里，没有 fatfish_common）",
            extra[:10],
        )
    finally:
        if s is not None:
            await s.close()
        proc.terminate()
        try:
            proc.wait(20)
        except Exception:
            proc.kill()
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
