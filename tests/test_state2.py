#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""状态落盘（B3：统一做法一.5）的单元测试：python tests/test_state2.py [插件目录 默认上一层]

core/state.StateStore 注入 fishkit 的读写以后（main.py 就是这么接的）：
  1 原子写（临时文件 + fsync + 替换，没有 .tmp 残留）、每天第一次写之前把旧的复制成 backups/state.bak-年月日.json、只留 3 份
  2 存档坏了：改名 .broken 留着、读最近的备份、开机马上把主文件写回去；health() 说用了哪天的备份（不带 8 位日期串）
  3 被占着读不了：只读 —— save / save_async 都不写，盘上那份原样（不拿空数据盖掉），也不去迁旧插件的存档
  4 schema 还是 1；v0.5.3 的老存档原样读回、原样存回；新加的块（ledger / spend）读不到当空
  5 不注入 = 以前的写法（单测、老路照旧）
  6 3 秒节流 / force / dirty 的意思不变；mark() 只记脏
  7 后台存档 save_async：登记的块和序列化在事件循环里、写盘在线程里；写的时候又改了还算脏；
    后台正在写时 save() 不抢（force 的等它写完再写新的）；晚到的旧版不盖新版
  8 写盘失败：返回 False、留着 dirty，提示 10 分钟一条；注入的读法出错 → 当读不了（只读）
  9 fishkit 的账本（CostLedger）存进 state.json 的一节：写盘再读回，今天的次数不清零
  10 main.py 的接线（源码）：注入 fishkit 的读写、后台循环用 save_async、钟跟 AstrBot 时区
不用跑 AstrBot（fishkit 拿不到 AstrBot 也能用）；号码、名字都是编的；文件里没有 6 位以上的连续数字。"""

import asyncio
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

os.environ.setdefault("ASTRBOT_ROOT", tempfile.mkdtemp(prefix="alive_state2_root_"))
d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent).resolve()
sys.path.insert(0, str(d))
from core import state as stt  # noqa: E402
import fishkit as fk  # noqa: E402

RES = []


def check(c, m, why=""):
    RES.append((bool(c), m))
    print(("  [过]   " if c else "  [没过] ") + m + ("" if c or not why else f"\n           {str(why)[:700]}"))


def done():
    ok = sum(1 for c, _ in RES if c)
    bad = [m for c, m in RES if not c]
    print("\n" + "=" * 60)
    print(f"  结果：{ok} 项过了" + (f"，{len(bad)} 项没过" if bad else "，全过"))
    for m in bad:
        print("    -", m)
    print("=" * 60)
    sys.exit(1 if bad else 0)


TMP = Path(tempfile.mkdtemp(prefix="alive_state2_"))
T = 15 * 10**8  # 假的「当时」（Unix 秒）


def day(m, dd):
    """备份文件名里的日期「年月日」（拼出来的：源码里不放 8 位数）"""
    return "2026" + f"{m:02d}{dd:02d}"


DAY = [day(11, 1)]


def W(p, data):
    """main.py 注入的写法（这里把「今天」换成 DAY[0]，好测每天一份）"""
    return fk.atomic_write_json(p, data, day=DAY[0])


def L(p):
    """main.py 注入的读法（开机那次 main 多等一会儿；这里少等，测得快）"""
    return fk.load_json(p, None, tries=2, delay=0.01)


def store(path, **kw):
    kw.setdefault("write_json", W)
    kw.setdefault("load_json", L)
    return stt.StateStore(path, **kw)


def disk(s):
    return json.loads(s.file.read_text(encoding="utf-8"))


# ═══════════════ 1 原子写 + 每天一份 .bak ═══════════════
print("[1 注入 fishkit 的读写：原子写、每天第一次写之前留一份 .bak、只留 3 份]")
root = TMP / "a" / "astrbot_plugin_fatfish_alive"
s = store(root)
check(s.loaded_from == "missing" and s.file.exists() and disk(s).get("schema") == 1,
      "新装：没有存档 → 迁移那一步写了盘，schema 是 1", (s.loaded_from, s.file.exists()))
check(not fk.list_backups(s.file), "第一次写：没有旧文件，不备份")
N = [0]
s.register("gather", lambda: {"n": N[0]})
N[0] = 1
check(s.save(force=True) is True, "save(force=True) 写成了")
bks = fk.list_backups(s.file)
check(len(bks) == 1 and bks[0]["name"] == f"state.bak-{day(11, 1)}.json",
      "同一天第二次写：先把旧文件复制成 backups/state.bak-年月日.json", bks)
first_bak = json.loads((s.file.parent / "backups" / bks[0]["name"]).read_text(encoding="utf-8")) if bks else {}
check("gather" not in first_bak and first_bak.get("schema") == 1, "备份里是写之前的那一份", first_bak)
N[0] = 2
s.save(force=True)
check(len(fk.list_backups(s.file)) == 1, "同一天再写：不再备份（一天一份）")
for dd in (2, 3, 4):
    DAY[0] = day(11, dd)
    N[0] += 1
    s.save(force=True)
names = [b["name"] for b in fk.list_backups(s.file)]
check(len(names) == 3 and names[0] == f"state.bak-{day(11, 4)}.json" and not any(day(11, 1) in n for n in names),
      "每天一份、只留最近 3 份（最老的那份挤掉了）", names)
check(not list(root.glob(".state.json.*.tmp")) and not (root / "state.tmp").exists(), "原子写：没有临时文件残留")
check(disk(s)["gather"]["n"] == N[0] and disk(s)["schema"] == 1, "盘上是最新的一版")
crash_old = root / ".state.json.77.abc.tmp"  # 写到一半崩溃留下的（fishkit 原子写的临时文件名）
crash_new = root / ".state.json.78.def.tmp"
crash_old.write_text("{半截", encoding="utf-8")
crash_new.write_text("{正在写", encoding="utf-8")
os.utime(crash_old, (time.time() - 120, time.time() - 120))
check(s.clean_tmp() == 1 and not crash_old.exists() and crash_new.exists(),
      "开机清掉一分钟以前的临时文件残留（正在写的那种不碰）")
crash_new.unlink()

# ═══════════════ 2 存档坏了 ═══════════════
print("\n[2 存档坏了：改名 .broken、读最近的备份、马上写回主文件]")
latest = json.loads((s.file.parent / "backups" / names[0]).read_text(encoding="utf-8"))
s.file.write_text("{坏了", encoding="utf-8")
s2 = store(root)
check(str(s2.loaded_from).startswith("backup:") and s2.data == latest,
      "读坏了：用最近的那份备份（内容一样）", (s2.loaded_from, s2.data.get("gather"), latest.get("gather")))
check(len(fk.list_broken(s2.file)) == 1, "坏的那份改名成 .broken 留着", fk.list_broken(s2.file))
check(s2.file.exists() and disk(s2) == s2.data, "开机马上把主文件写回去了（下次开机不会当成新装）")
h = s2.health()
check("备份" in h and "11-04" in h and not re.search(r"\d{5,}", h), "health() 说用了哪天的备份（不带 8 位的日期串）", h)
check(s2.migrated == [], "用备份恢复的：不再迁一遍旧插件的存档")

# ═══════════════ 3 读不了（被占着）═══════════════
print("\n[3 被占着读不了：只读，不拿空数据盖掉好存档]")
before = s2.file.read_bytes()
with mock.patch.object(Path, "read_text", side_effect=PermissionError("locked")):
    s3 = store(root)
check(s3.loaded_from == "unreadable" and s3.readonly and s3.data.get("gather") is None,
      "读不了：进只读（内存里是空的）", (s3.loaded_from, s3.readonly))
s3.register("gather", lambda: {"n": -1})
check(s3.save(force=True) is False and s3.save() is False and s3.file.read_bytes() == before,
      "只读：save 不写，盘上那份原样")
check(asyncio.run(s3.save_async(force=True)) is False and s3.file.read_bytes() == before, "只读：后台存档也不写")
check(s3.migrated == [] and "meta" not in s3.data, "只读：也不去迁旧插件的存档（迁了也写不下去）")
check("读不了" in s3.health() and "重启" in s3.health(), "health() 说存档读不了、怎么办", s3.health())

# ═══════════════ 4 schema 1、老存档原样 ═══════════════
print("\n[4 schema 还是 1；老存档原样读回、原样存回；新块读不到当空]")
OLD = {
    "schema": 1,
    "gather": {"stats": {"day": "2026-11-16", "merges": 5}, "recent": [{"n": 3, "who": "阿木"}]},
    "rhythm": {"stats": {"day": "2026-11-16", "follow": 7}, "decisions": [], "lines": [], "inner": {"stats": {}, "recent": []}},
    "budget": {"ledger": {str(25 * 10**6): [0.1, 0, 0, 1000, 0, 50, 1]}, "full": None, "reset": None},
    "guard": {"stats": {"day": "2026-11-16", "rescued": 2}, "recent": []},
    "send": {"stats": {}, "recent": []},
    "alive": {"stats": {"day": "2026-11-16", "msgs": 9}, "yield_log": []},
    "meta": {"migrated": {"at": T, "from": [], "failed": []}, "config_migrated": True, "preset_checked": "0.5.3"},
}
od = TMP / "old" / "astrbot_plugin_fatfish_alive"
od.mkdir(parents=True)
(od / "state.json").write_text(json.dumps(OLD, ensure_ascii=False), encoding="utf-8")
s4 = store(od)
check(s4.loaded_from == "ok" and s4.data == OLD and s4.migrated == [], "v0.5.3 的老存档：原样读回、不再迁", s4.loaded_from)
check(s4.get("ledger") == {} and s4.get("spend") == {}, "新加的块（ledger / spend）读不到当空")
s4.save(force=True)
check(disk(s4) == OLD and stt.SCHEMA == 1, "没登记新块就存：内容原样（schema 还是 1、格式不变）")

# ═══════════════ 5 不注入 = 以前的写法 ═══════════════
print("\n[5 不注入：以前的写法（先写 .tmp 再替换；读坏了当没有）]")
s5 = stt.StateStore(TMP / "plain" / "x")
check(s5.write_json is stt.write_plain and s5.load_json is stt.load_plain and s5.loaded_from == "missing", "默认的读写还是老的那两个")
bad = TMP / "plainbad" / "x"
bad.mkdir(parents=True)
(bad / "state.json").write_text("not json", encoding="utf-8")
s6 = stt.StateStore(bad)
check(s6.loaded_from == "broken" and s6.get("rhythm") == {} and not fk.list_broken(bad / "state.json"),
      "读坏了当没有（跟以前一样，不改名）", s6.loaded_from)
check(not list((TMP / "plain" / "x").glob("*.tmp")), "老写法也没有 .tmp 残留")

# ═══════════════ 6 3 秒节流 / force / dirty ═══════════════
print("\n[6 3 秒节流 / force / dirty 的意思不变（注入 fishkit 也一样）]")
clk = [100.0]
s7 = store(TMP / "thr" / "x", clock=lambda: clk[0])
s7.register("gather", lambda: {"n": clk[0]})
check(s7.save() is True and s7.save() is False and s7.dirty, "最多 3 秒存一次（后面的等后台补），没存的还算脏")
clk[0] += 3.5
check(s7.save() is True, "过了 3 秒又能存")
check(s7.save(force=True) is True and not s7.dirty, "force 马上存，存完不脏")
check(disk(s7)["gather"]["n"] == clk[0], "存下去的是登记过的那块的最新内容")
s7.mark()
check(s7.dirty and disk(s7)["gather"]["n"] == clk[0], "mark()：只记脏、不马上写")

# ═══════════════ 7 后台存档：序列化在事件循环、写盘在线程 ═══════════════
print("\n[7 save_async：序列化在事件循环里、写盘在线程里；写的时候又改了还算脏；不抢、不倒着写]")
SEEN = {"d": [], "w": []}
CLK8 = [1000.0]


def W2(p, data):
    """慢一点的写法（线程里）：记下在哪个线程写的"""
    SEEN["w"].append(threading.get_ident())
    time.sleep(0.2)
    return fk.atomic_write_json(p, data, day=DAY[0])


V = {"n": 0}


def dumper():
    SEEN["d"].append(threading.get_ident())
    return {"n": V["n"]}


s8 = store(TMP / "async" / "x", write_json=W2, clock=lambda: CLK8[0])
s8.register("x", dumper)
MAIN = threading.get_ident()


async def run8():
    V["n"] = 1
    s8.mark()
    t = asyncio.create_task(s8.save_async())
    await asyncio.sleep(0.05)  # 线程正在写（要 0.2 秒）
    V["n"] = 2
    s8.mark()  # 写的时候又改了
    r1 = await t
    still = s8.dirty
    r2 = await s8.save_async()
    return r1, still, r2, s8.dirty


r1, still, r2, after = asyncio.run(run8())
check(r1 and still and r2 and not after, "写盘期间又改了：这次写完还算脏，下一次再写，写完才不脏", (r1, still, r2, after))
check(disk(s8)["x"]["n"] == 2, "盘上是最新的一版")
check(SEEN["d"] and set(SEEN["d"]) == {MAIN} and SEEN["w"][-2:] and MAIN not in SEEN["w"][-2:],
      "登记的块在事件循环那个线程里取、写盘在别的线程里", (len(SEEN["d"]), len(SEEN["w"])))
check(asyncio.run(s8.save_async()) is False, "不脏就不写")


async def race():
    V["n"] = 3
    s8.mark()
    t = asyncio.create_task(s8.save_async())
    await asyncio.sleep(0.05)  # 后台线程正拿着锁写 n=3
    V["n"] = 4
    CLK8[0] += 100  # 过了节流时间
    nf = s8.save()  # 不是 force：不抢（留着脏，后台再写）
    still = s8.dirty
    f = s8.save(force=True)  # force：等后台写完，再写最新的
    await t
    return nf, still, f


nf, still2, ff = asyncio.run(race())
check(nf is False and still2 and ff is True and disk(s8)["x"]["n"] == 4 and not s8.dirty,
      "后台正在写：save() 不抢、留着脏；force 等它写完再写最新的（盘上是 4，不会被晚到的 3 盖掉）", (nf, still2, ff, disk(s8)))
old_text = json.dumps({"schema": 1, "x": {"n": 0}})
check(s8._write_job(0, old_text) is True and disk(s8)["x"]["n"] == 4, "晚到的旧版本（版本号更小）：不写，盘上的新版不动")

# ═══════════════ 8 写盘失败 / 读法出错 ═══════════════
print("\n[8 写盘失败：返回 False、留着 dirty、提示 10 分钟一条；读法出错：只读]")
warns = []
s9 = stt.StateStore(TMP / "wfail" / "x", warn=warns.append, write_json=lambda p, data: False, load_json=L)
check(s9.save(force=True) is False and s9.dirty and len(warns) == 1 and "失败" in warns[0],
      "写不进去：返回 False、还算脏；提示只写一条（迁移那次写了，这次在 10 分钟里不再写）", warns)
w2 = []


def boom(p):
    raise RuntimeError("x")


s10 = stt.StateStore(TMP / "rfail" / "x", warn=w2.append, load_json=boom, write_json=W)
check(s10.readonly and s10.loaded_from == "unreadable" and s10.save(force=True) is False and w2,
      "注入的读法自己出错：当读不了（只读、不写），提示一条", (s10.loaded_from, w2))
w3 = []
s11 = stt.StateStore(TMP / "wraise" / "x", warn=w3.append, write_json=lambda p, data: 1 / 0, load_json=L)
check(s11.save(force=True) is False and s11.dirty and w3, "写法抛异常：接住、返回 False、提示一条", w3)

# ═══════════════ 9 账本存进 state.json ═══════════════
print("\n[9 fishkit 的账本存进 state.json 的一节：写盘再读回，今天的次数不清零]")
ld = TMP / "ledger" / "astrbot_plugin_fatfish_alive"
s12 = store(ld)
led = fk.CostLedger(s12, section="ledger")
for _ in range(3):
    led.reserve("judge", daily_max=10, hourly_max=0)
check(s12.dirty, "账本 reserve 以后：store 记成脏的（mark）")
s12.save(force=True)
s13 = store(ld)
led2 = fk.CostLedger(s13, section="ledger")
check(led2.used("judge") == 3 and "ledger" in disk(s13) and disk(s13)["schema"] == 1, "重开以后：今天的 3 次还在（不清零）", led2.used("judge"))
ok, why = led2.reserve("judge", daily_max=3, hourly_max=0)
check(not ok and "上限" in why, "上限照算重启前的次数", why)

# ═══════════════ 10 main.py 接线 ═══════════════
print("\n[10 main.py：注入 fishkit 的读写、后台循环用 save_async、钟跟 AstrBot 时区]")
ms = (d / "main.py").read_text(encoding="utf-8")
check("write_json=self._write_state" in ms and "load_json=self._load_state" in ms, "StateStore 注入了 _write_state / _load_state")
ws = ms.split("def _write_state(self, path, data):", 1)[-1].split("\n    def ", 1)[0]
ls = ms.split("def _load_state(path):", 1)[-1].split("\n    def ", 1)[0]
check("fk.atomic_write_json(path, data, clock=self.clock)" in ws and "fk.load_json(path, None" in ls,
      "写：fishkit 原子写（每日备份的日期跟 AstrBot 时区）；读：fishkit.load_json")
loop = ms.split("async def _save_loop(self):", 1)[-1].split("\n    async def ", 1)[0]
check("await self.store.save_async()" in loop and "self.store.save(force=True)" not in loop, "后台存档循环：写盘放进线程（save_async）")
check("self.clock = fk.Clock(self.context)" in ms and ms.find("self.clock = fk.Clock") < ms.find("self.store = StateStore("),
      "钟在建存档之前就有（fk.Clock(context)：跟 AstrBot 配置的时区）")
src = (d / "core" / "state.py").read_text(encoding="utf-8")
check(not re.search(r"^\s*(from|import)\s+(\.\.|\S*fishkit|\S*modules)", src, re.M) and "SCHEMA = 1" in src,
      "core/state.py 不引 fishkit、不引 modules；SCHEMA 还是 1")
six = [m.group(0)[:2] + "…" for m in re.finditer(r"\d{6,}", Path(__file__).read_text(encoding="utf-8"))]
check(not six, "这个文件里没有 6 位以上的连续数字", six)
done()
