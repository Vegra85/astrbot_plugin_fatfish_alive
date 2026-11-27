# -*- coding: utf-8 -*-
"""状态：原来三个插件各存一份 state.json，现在合成一份 plugin_data/astrbot_plugin_fatfish_alive/state.json：

    {"schema": 1, "gather": {...}, "rhythm": {...}, "budget": {...}, "guard": {...}, "meta": {"migrated": {...}}}

每一块的内容跟原来那个插件存的一样（所以旧存档整块搬过来就能用）。
首次加载时如果旁边有旧三个插件的 plugin_data，自动迁移一次（只读，不删旧目录），迁完写 meta.migrated 标记。

另外 Shared 是三个模块共用的几样东西：最近的群聊（含她自己说的）、她刚回了谁、每个群多吵。

B3（状态落盘）：读 / 写存档的函数可以注入（core 不认识 fishkit，由 main.py 传进来）：
  load_json(路径) → (数据, 怎么来的)：ok / missing / backup:<备份名> / broken / unreadable（fishkit.load_json 的约定）
  write_json(路径, 数据) → 写成没有（fishkit.atomic_write_json：临时文件 + fsync + 替换、每天第一次写之前留一份 .bak）
  不注入 = 以前的写法（先写 .tmp 再替换；读坏了当没有）—— 单测、老路照旧。
  - 读坏了、用了备份 → 开机马上把主文件写回去；
  - 读不了（被杀毒 / 同步盘独占）→ 只读：这次运行不写盘（不拿空数据把好存档盖掉），health() 给一句提示；
  - 后台存档循环用 save_async()：登记的各块和序列化在事件循环里做完，写盘放进线程；线程里写晚了的旧版不会盖掉新版。
  schema 还是 1：新加的块（账本 ledger、额外调模型的 spend）都是增量，读不到当空。3 秒节流 / force / dirty 的意思不变。
"""

import asyncio
import json
import re
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

SCHEMA = 1
OLD_PLUGINS = {
    "gather": "astrbot_plugin_fatfish_gather",
    "rhythm": "astrbot_plugin_fatfish_rhythm",
    "budget": "astrbot_plugin_fatfish_budget",
}
THROTTLE_SEC = 3  # 有变化就尽快存：最多 3 秒存一次（剩下的由后台每 5 秒补上）
WARN_EVERY = 600  # 写盘失败的提示：10 分钟最多一条（fishkit 自己也会写一条）


def read_json(path):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return d
    except Exception:
        return None


def load_plain(path):
    """默认的读法（没注入 fishkit 时）→ (数据, 怎么来的)：没有 → missing；读坏了 → broken（当没有，下次存档时覆盖，跟以前一样）"""
    p = Path(path)
    if not p.exists():
        return None, "missing"
    d = read_json(p)
    return (d, "ok") if isinstance(d, dict) else (None, "broken")


def write_plain(path, data):
    """默认的写法（没注入 fishkit 时）：先写 .tmp 再替换；出错照旧往外抛（调用的地方接住、写一条提示）"""
    p = Path(path)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)
    return True


def _bak_label(name):
    """备份文件名「state.bak-年月日.json」→「11-27 的备份」（提示里不放 8 位的日期串：日志兜底会把它当号码换掉）"""
    m = re.search(r"bak-\d{4}(\d{2})(\d{2})", str(name or ""))
    return f"{m.group(1)}-{m.group(2)} 的备份" if m else "备份"


class StateStore:
    def __init__(self, data_dir, warn=None, clock=time.time, write_json=None, load_json=None):
        self.dir = Path(data_dir)
        self.file = self.dir / "state.json"
        self.warn = warn or (lambda msg: None)
        self.clock = clock
        self.dumpers = {}
        self.write_json = write_json or write_plain
        self.load_json = load_json or load_plain
        self._dirty = False
        self._saved_at = 0.0
        self._ver = 0  # 第几版（mark 一次加一）
        self._written = -1  # 盘上是第几版（线程里写晚了的旧版不盖新版）
        self._wlock = threading.Lock()  # 同一时刻只有一处在写盘（事件循环里的 save / 线程里的 save_async）
        self._warned_at = 0.0
        self.clean_tmp()
        d, how = self._read()
        self.loaded_from = how
        self.readonly = how == "unreadable"
        self.data = d if isinstance(d, dict) else {}
        if not isinstance(d, dict) and how not in ("missing", "unreadable"):
            self.loaded_from = "broken"  # 读出来不是对象（手改坏了）：当坏了
        self.data.setdefault("schema", SCHEMA)
        self.migrated = self._migrate()  # 这次迁移了哪几块（[] = 没迁 / 之前迁过了）
        if str(self.loaded_from).startswith("backup:") and not self.readonly:
            # 读坏了、用了备份：马上把主文件写回去（不写回的话，这次没改东西又被强杀时，下次开机主文件不在、当成新装）
            self.save(force=True)

    def clean_tmp(self, older_than=60.0):
        """写到一半崩溃留下的临时文件（fishkit 原子写的「.state.json.<pid>.<随机>.tmp」）：清掉 older_than 秒以前的
        （别碰正在写的）→ 清了几个。读不了 / 删不掉的不管"""
        n = 0
        try:
            fs = list(self.dir.glob(f".{self.file.name}.*.tmp"))
        except OSError:
            return 0
        for f in fs:
            try:
                if f.is_file() and time.time() - f.stat().st_mtime >= float(older_than):
                    f.unlink()
                    n += 1
            except OSError:
                continue
        return n

    # ───────── 读 ─────────
    def _read(self):
        """→ (数据, 怎么来的)。注入的读法出错 → 当读不了（只读，不拿空数据把盘上的存档盖掉）"""
        try:
            got = self.load_json(self.file)
        except Exception as e:  # noqa: BLE001
            self.warn(f"读存档出错（这次运行只读、不写盘）：{e!r}"[:200])
            return None, "unreadable"
        if isinstance(got, tuple) and len(got) == 2:
            return got[0], str(got[1] or "ok")
        return got, ("ok" if got is not None else "missing")

    def health(self):
        """面板 / 开机日志一句话：'' = 正常"""
        lf = str(self.loaded_from or "")
        if self.readonly:
            return "存档读不了（多半被杀毒 / 同步盘 / 备份软件占着）：这次运行不写盘，改动重启后会丢；占用解除后重启插件"
        if lf.startswith("backup:"):
            return f"存档坏了，已用{_bak_label(lf[7:])}恢复（坏的那份改名成 .broken 留着）"
        if lf == "broken":
            return "存档坏了、也没有能用的备份：从空的开始"
        return ""

    # ───────── 迁移 ─────────
    def _migrate(self):
        if self.readonly:  # 读不了：别拿旧插件的存档盖掉盘上那份（下次读得了再迁）
            return []
        meta = self.data.setdefault("meta", {})
        if not isinstance(meta, dict):
            meta = self.data["meta"] = {}
        if meta.get("migrated"):
            return []
        got, bad = [], []
        root = self.dir.parent
        for name, old in OLD_PLUGINS.items():
            if isinstance(self.data.get(name), dict) and self.data[name]:
                continue  # 新插件自己已经有这一块了：不覆盖
            p = root / old / "state.json"
            if not p.is_file():
                continue
            d = read_json(p)
            if isinstance(d, dict):
                self.data[name] = d
                got.append(name)
            else:
                bad.append(name)  # 旧存档坏了：这一块从零开始（旧文件原样留着）
        meta["migrated"] = {"at": int(self.clock()), "from": got, "failed": bad}
        self.mark()
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:  # noqa: BLE001
            self.warn(f"迁移后写存档失败：{e!r}")
            return got
        if not self._write_now(block=True, what="迁移后写存档"):
            pass  # 已经写了提示；留着 dirty，后台下次再写
        return got

    # ───────── 读 / 存 ─────────
    def get(self, name):
        d = self.data.get(name)
        return d if isinstance(d, dict) else {}

    def register(self, name, dump):
        """存档时调 dump() 拿这一块的内容"""
        self.dumpers[name] = dump

    def mark(self):
        """改了东西、但这次不急着存（存档循环 5 秒内会写）：记成脏的"""
        self._dirty = True
        self._ver += 1

    def _collect(self):
        """登记的各块取最新的（在事件循环里调）→ 这是第几版"""
        for n, fn in self.dumpers.items():
            self.data[n] = fn()
        return self._ver

    def _warn_fail(self, msg):
        now = time.time()
        if now - self._warned_at >= WARN_EVERY:
            self._warned_at = now
            self.warn(msg)

    def _call_write(self, data, what="存档"):
        """调写盘函数 → 成没成（不往外抛）"""
        try:
            ok = self.write_json(self.file, data)
        except Exception as e:  # noqa: BLE001
            self._warn_fail(f"{what}失败：{e!r}"[:200])
            return False
        if ok is False:
            self._warn_fail(f"{what}失败（写不进去，多半被别的程序占着；过一会儿再试）")
            return False
        return True

    def _write_now(self, block=True, what="存档"):
        """在事件循环里马上写一次。后台线程正在写、又不是 force → 这次先不写（留着 dirty，后台写完再补）"""
        if self.readonly:
            return False
        if not self._wlock.acquire(blocking=bool(block)):
            return False
        try:
            ver = self._collect()
            ok = self._call_write(self.data, what)
            if ok:
                self._written = max(self._written, ver)
                if self._ver == ver:
                    self._dirty = False
            return ok
        finally:
            self._wlock.release()

    def _write(self):
        """（老接口）马上写一次 → 成没成"""
        return self._write_now(block=True)

    def save(self, force=False):
        """AstrBot 被直接关掉时不会调 terminate()，所以有变化就尽快存：最多 3 秒存一次，剩下的由后台每 5 秒补上。
        只读（开机时存档读不了）→ 不写、返回 False"""
        self.mark()
        now = self.clock()
        if not force and now - self._saved_at < THROTTLE_SEC:
            return False
        if self.readonly:
            return False
        self._saved_at = now
        return self._write_now(block=bool(force))

    def _write_job(self, ver, text):
        """（线程里）把事件循环里序列化好的那一版写下去；盘上已经是更新的版本 → 不写"""
        with self._wlock:
            if ver <= self._written:
                return True
            try:
                data = json.loads(text)
            except Exception as e:  # noqa: BLE001
                self._warn_fail(f"存档失败：{e!r}"[:200])
                return False
            ok = self._call_write(data)
            if ok:
                self._written = max(self._written, ver)
            return ok

    async def save_async(self, force=False):
        """后台存档循环用：脏了才写（force 照写）。登记的各块和序列化在事件循环里做完（别的协程同时改也不会出错），
        写盘（每日备份、fsync、替换；Windows 上可能卡几十毫秒）放进线程。写盘期间又改了 → 还算脏，下次再写"""
        if self.readonly or not (force or self._dirty):
            return False
        ver = self._collect()
        try:
            text = json.dumps(self.data, ensure_ascii=False, default=str)
        except Exception as e:  # noqa: BLE001
            self._warn_fail(f"存档序列化失败（没写）：{e!r}"[:200])
            return False
        self._saved_at = self.clock()
        ok = await asyncio.to_thread(self._write_job, ver, text)
        if ok and self._ver == ver:  # 回到事件循环里再清脏（线程里清会跟 mark 抢）
            self._dirty = False
        return bool(ok)

    @property
    def dirty(self):
        return self._dirty


class Shared:
    """三个模块共用的几样东西（都只在内存里）"""

    def __init__(self):
        self.recent = defaultdict(
            lambda: deque(maxlen=40)
        )  # 群 -> 最近的群聊（含机器人自己说的）
        self.said_to = {}  # 群 -> {"t": 她什么时候说的, "uids": 她在回谁}

    def note_said(self, gk, uids, t):
        self.said_to[gk] = {
            "t": float(t),
            "uids": sorted({str(u) for u in uids or () if str(u)}),
        }

    def noise(self, gk, now=None, window=300.0):
        """这个群最近 window 秒里每分钟有几条别人（不是她）的消息"""
        now = float(now or time.time())
        n = sum(
            1
            for h in self.recent.get(gk, ())
            if h.get("role") == "user" and now - float(h.get("ts") or 0) <= window
        )
        return round(n / (window / 60.0), 2)


def migrate_config(config, cfg_dir, schema, groups=None):
    """旧三个插件各自的配置（data/config/astrbot_plugin_fatfish_<x>_config.json）→ 搬进新插件对应的分组。
    只搬「新插件里还是默认值、旧配置里改过」的项（新插件里你已经改过的不动）。→ {分组: {项: 值}}（搬了什么）
    config：总配置（AstrBotConfig 或 dict，分组是里面的子 dict，直接就地改）；schema：_conf_schema.json 读出来的东西"""
    moved = {}
    for grp, old in (groups or OLD_PLUGINS).items():
        p = Path(cfg_dir) / f"{old}_config.json"
        if not p.is_file():
            continue
        d = read_json(p)
        sub = config.get(grp) if hasattr(config, "get") else None
        items = ((schema.get(grp) or {}).get("items")) or {}
        if not isinstance(d, dict) or not isinstance(sub, dict) or not items:
            continue
        for k, v in d.items():
            spec = items.get(k)
            if (
                not spec
                or v == spec.get("default")
                or sub.get(k, spec.get("default")) != spec.get("default")
            ):
                continue
            sub[k] = v
            moved.setdefault(grp, {})[k] = v
    return moved
