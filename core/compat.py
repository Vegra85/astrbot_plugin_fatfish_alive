# -*- coding: utf-8 -*-
"""兼容：装了同类插件（也在做「读空气 / 接话 / 合并消息」）就让路，不然两个都在回，会重复回。

检测的是「装了并启用」的插件：看插件名、目录名、显示名里有没有这几个关键字（忽略大小写、下划线和横线）。
本插件自己和别的 fatfish_ 插件不算。

每个同类插件写明让哪几个模块让路（v0.3.0）：
  gather 攒一攒 / rhythm 群聊节奏 / budget 省 token 的拦截（照样记账，只是不再「掷骰子不回」）
  - 读空气 / 接话类（group_chat_plus、SpectreCore、Heartflow、natural_followup、jiehua）：攒一攒 + 群聊节奏
  - angel_heart（天使之心）：攒一攒 + 群聊节奏 + 省 token 的拦截 —— 它放行一条回复前先登记「处理中」、发出去才收口，
    要是我们在调模型之前把它放行的那条拦下，它那边要等 300 秒兜底才恢复
  - reply_merge（思维链式消息防抖）：只让攒一攒（它也在合并连发的几条）
  - qq_enhance（QQ 能力增强）：只在它的「消息防抖」开着时让攒一攒（它默认开着）
（B8）群聊节奏里新加的两小块也能单独让路（SUBS：强制开跟群聊节奏一起看「强制开群聊节奏」）：
  - poke 回戳：qqmind 自己接戳一戳（回一句 + 按好感回戳），一起装会双回戳
  - repeat 跟复读：作者自己的「大肥鱼 · 幽默」（fatfish_humor，复读跟风开着时；它是 fatfish_ 自家插件，只有它不按「自家不算」跳过）、
    private_companion（群里跟复读默认开）
  群聊节奏整块让路的（group_chat_plus 这些）回戳、跟复读本来就不做
（B9 alive-02 / alive-gather-05）分「在哪让」：每家每一块写明群里让 / 私聊让 / 两边都让（WHERE），读得到对方配置就按它实际管哪边：
  - 只在群里干活的（读空气类、天使之心…）私聊不让；group_chat_plus 开了私信聚合、SpectreCore 开了私聊回复 → 攒一攒私聊也让
  - 只在私聊干活的（消息防抖动 continuous_message、私聊陪伴 private_companion 的私聊防抖）群里不让
  - 消息防抖 debounce 按它的 enabled / usage_scope、思维链防抖 reply_merge 按 usage_scope 只让它管的那一边；读不到按两边都让（以前的样子）
  detect() 给 (标签, 插件名, KNOWN 那一行的模块, 每一块在哪让)；第三项照旧是 KNOWN 写的（B8 起的看法，单测按它对），
  第四项是读过对方配置以后、每一块实际在哪让（含它另一边自带的：私聊陪伴群里跟复读、私聊防抖）。判断让不让一律用 yields() / where_of()，
  老的三元组（单测、存档里的）也认：按 WHERE 表。
（B10 alive-send-05）发消息分成几小块让（SEND_PARTS：强制开跟着「强制开发消息」）：
  - splitter_pro 只留对话分段 Pro：它前几段绕过 event.send，发消息整块让（打字节奏 / 刹车 / 叫停 / 引用都管不到）
  - outputpro 输出增强：它前几段走 event.send（薄壳管得到），只有打字节奏两边都等会翻倍 → 只让打字节奏（send_pace）+ 自己分段
  - smart_segmentation 智能分段：后面几段走 context.send_message 补发（绕过薄壳）→ 让刹车 / 叫停（send_stop：不然第一段被拦、
    后面几段照发）+ 自己分段；打字节奏不让（它补发的不经过薄壳，等不了两遍）
  - 三家都在时活人感的「自己分段」都让路（send_split），免得切两遍
（B11 alive-C4 / 统一做法一.6）省 token 里按群 / 按人的每日上限也能单独让（BUDGET_PARTS：强制开跟着「强制开省 token 的拦截」）：
  - cost_control（Token 成本控制）、token_controller（Token 流量控制）本来就按会话 / 用户 / 群管额度：装着时我们的两个每日上限让给它们，
    账照记；回复意愿的曲线、有人找它一定回这些照旧（那是活人感自己的节奏，不是额度）"""

import json
import re
from pathlib import Path

ALL = ("gather", "rhythm")
SUBS = {"poke": "rhythm", "repeat": "rhythm"}  # （B8）群聊节奏里能单独让路的小块 → 强制开看哪个模块的开关
# （复查 S11）群聊节奏里「自己主动开口」那块（冷场试探 / 收尾潜水 / 观望插话）：装了「闭嘴」类插件就让路 —— 这几句走 context.send_message，
# 不经过消息流水线，对方闭嘴时拦不到。另放一张表（SUBS 单测写死了只有两项），强制开同样跟着「强制开群聊节奏」
SPEAK_PARTS = {"speak": "rhythm"}
# （B10 alive-send-05）发消息里能单独让路的小块：打字节奏 / 刹车和叫停 / 自己分段 → 强制开看「强制开发消息」
SEND_PARTS = {"send_pace": "send", "send_stop": "send", "send_split": "send"}
# （B11 alive-C4）省 token 里能单独让路的小块：按群 / 按人的每日上限 → 强制开看「强制开省 token 的拦截」
BUDGET_PARTS = {"budget_cap": "budget"}
KNOWN = {
    "group_chat_plus": (("groupchatplus",), ALL),
    "SpectreCore": (("spectrecore",), ALL),
    "Heartflow": (("heartflow",), ALL),
    "natural_followup": (("naturalfollowup",), ALL),
    "jiehua": (("jiehua",), ALL),
    "angel_heart": (("angelheart",), ("gather", "rhythm", "budget")),
    "reply_merge": (("replymerge",), ("gather",)),
    "qq_enhance": (("qqenhance",), ("gather",)),
    # v0.4.2（11-08 隔壁窗口查出让路表缺的）：
    "debounce": (("debounce",), ("gather",)),                       # 消息防抖（ONNX 判「说完没」）：跟攒一攒挂同样两个钩子
    # 对话分段 Pro（目录 astrbot_plugin_splitter）：前 N-1 段绕过 event.send → 发消息整块让路（B10：输出增强挪出去单列）
    "splitter_pro": (("splitterpro", "对话分段", "astrbotpluginsplitter"), ("send",)),
    # （B10 alive-send-05）输出增强：前几段走 event.send、每段后面自己睡 → 只让打字节奏 + 自己分段（刹车 / 叫停 / 引用照常）
    "outputpro": (("outputpro", "输出增强"), ("send_pace", "send_split")),
    # （B10）智能分段：后面几段走 context.send_message 补发 → 刹车 / 叫停让路（不然「算了」只拦得住第一段）+ 自己分段
    "smart_segmentation": (("smartsegmentation", "智能分段"), ("send_stop", "send_split")),
    "Enhance Mode": (("enhancemode",), ("rhythm",)),                 # 群聊增强：它的主动回复开着时会和群聊节奏抢着回
    # B8（自己开口要克制）：回戳 / 跟复读各自让路
    "qqmind": (("qqmind",), ("poke",)),                              # 它自己接戳一戳（回一句、按好感回戳）
    # 群里跟复读默认开；（B9）私聊还自带防抖（默认开，开关存在它自己的库里读不到）→ 攒一攒私聊也让（WHERE 里写的，不在这一行）
    "private_companion": (("privatecompanion", "我会永远陪着你"), ("repeat",)),
    "fatfish_humor": (("fatfishhumor",), ("repeat",)),               # 作者自己的「大肥鱼 · 幽默」：复读跟风（repeat.enabled）开着时
    # （B9 gather-05）消息防抖动：强制只在私聊干活（basic.enable 关着不让）
    "continuous_message": (("continuousmessage", "消息防抖动"), ("gather",)),
    # （B11 alive-C4）按会话 / 用户 / 群管额度的两家：按群 / 按人的每日上限让给它们（账照记）
    "cost_control": (("costcontrol", "token成本控制"), ("budget_cap",)),
    "token_controller": (("tokencontroller", "token流量控制"), ("budget_cap",)),
    # （复查 S11）「闭嘴」类：对方叫它闭嘴时只拦得住经过消息流水线的回话（它们 priority 10000 stop_event / 禁止默认链路），
    # 活人感自己开口的几样（冷场 / 收尾 / 观望插话走 context.send_message、跟复读、回戳走协议端接口）拦不到 → 这几样让路
    "quiet_mode": (("quietmode", "闭嘴模式"), ("speak", "repeat", "poke")),
    "shutup": (("astrbotpluginshutup", "shutup"), ("speak", "repeat", "poke")),
    # 礼貌性沉默：把骚扰的人拉进忽略名单（它在消息里 stop_event，回戳走协议端接口拦不到）→ 回戳让路
    "polite_silence": (("politesilence", "礼貌性沉默"), ("poke",)),
}
# 让路表的「为什么 / 去对方哪项关」（统一做法一.6：放成数据，体检、README「和别的插件一起装」、单测用同一份；B8 起补）
WHY = {
    "group_chat_plus": ("它也在读空气接话、合并连发（开了私信聚合时私聊也管）", "关掉它，或者活人感「强制开群聊节奏 / 攒一攒」"),
    "SpectreCore": ("它也在读空气接话（开了私聊回复时私聊也管）", "关掉它的群聊回复，或者活人感强制开"),
    "Heartflow": ("它也在判断要不要接话", "关掉它，或者活人感强制开"),
    "natural_followup": ("它也在接没 @ 的话", "关掉它，或者活人感强制开"),
    "jiehua": ("它也在接没 @ 的话", "关掉它，或者活人感强制开"),
    "angel_heart": ("它也在接话 / 合并，还要等放行的那条发出去才收口", "关掉它，或者活人感强制开"),
    "reply_merge": ("它也在合并连发的几条（按它的「生效范围」只让它管的那边）", "关掉它，或者活人感「强制开攒一攒」"),
    "qq_enhance": ("它的消息防抖也在合并连发", "它的「消息防抖」关掉就不让路"),
    "debounce": ("它也在等「说完没」再合并（按它的「使用场景」只让它管的那边）", "关掉它，或者活人感「强制开攒一攒」"),
    "splitter_pro": ("它自己切段发，前几段绕过 event.send：打字节奏 / 刹车 / 叫停 / 引用都管不到", "关掉它，或者活人感「强制开发消息」"),
    "outputpro": ("它自己分段、每段后面按字数等：活人感的打字节奏再等就翻倍，自己分段也会切两遍（刹车 / 叫停 / 引用照常）",
                  "关掉它的「分段回复」，或者活人感「强制开发消息」"),
    "smart_segmentation": ("它后面几段走 context.send_message 补发：说「算了」只拦得住第一段、后面照发，自己分段也会切两遍",
                           "关掉它，或者活人感「强制开发消息」"),
    "Enhance Mode": ("它的主动回复会和群聊节奏抢着回", "关掉它的主动回复，或者活人感「强制开群聊节奏」"),
    "qqmind": ("它自己接戳一戳（回一句、回戳），一起装会戳两遍", "活人感「强制开群聊节奏」（两边都回戳）"),
    "private_companion": ("它群里跟复读默认开，私聊自带防抖（默认开）：一起装会跟两遍、私聊等两遍",
                          "关掉它的群里跟复读 / 私聊防抖，或者活人感「强制开群聊节奏 / 攒一攒」"),
    "fatfish_humor": ("它的复读跟风开着，一起装会跟两遍", "它配置里「复读跟风」关掉就不让路"),
    "continuous_message": ("它在私聊里也在合并连发、等输入（它只管私聊）", "它的「启用消息防抖动功能」关掉就不让路，或者活人感「强制开攒一攒」"),
    "cost_control": ("它按会话 / 用户 / 模型 / 全局管预算：两边都设每日上限会各拦各的、账也对不上",
                     "额度交给它管就行；想两边都管：活人感「强制开省 token 的拦截」"),
    "token_controller": ("它按人 / 按群管每日 token 额度（超了还换模型）：两边都设每日上限会各拦各的",
                         "额度交给它管就行；想两边都管：活人感「强制开省 token 的拦截」"),
    "quiet_mode": ("它叫机器人闭嘴时只拦得住回话；活人感自己开口的冷场 / 收尾 / 观望插话、跟复读、回戳它拦不到",
                   "活人感「强制开群聊节奏」（闭嘴时这几样照样会说）"),
    "shutup": ("它叫机器人闭嘴时只拦得住回话；活人感自己开口的冷场 / 收尾 / 观望插话、跟复读、回戳它拦不到",
               "活人感「强制开群聊节奏」（闭嘴时这几样照样会说）"),
    "polite_silence": ("它会忽略骚扰的人，回戳走 QQ 接口它拦不到：被忽略的人戳它还会被戳回去",
                       "活人感「强制开群聊节奏」（两边都回戳）"),
}
# 只在群里干活的同类插件：私聊里它们不管事，我们在私聊里就不用让路（v0.4.2：以前 yield_reason 不分私聊群聊 —— 隔壁窗口查出）
# （B9）判断让不让改用下面的 WHERE（每一块分开写）；这个集合留着给老代码 / 文档看，跟 WHERE 对得上（单测会对）
GROUP_ONLY = {"group_chat_plus", "SpectreCore", "Heartflow", "natural_followup", "jiehua", "angel_heart", "Enhance Mode",
              "qqmind", "private_companion", "fatfish_humor"}  # （B8）这三家的回戳 / 跟复读只在群里
# （B9 gather-05）只在私聊干活的：群里我们照常（消息防抖动强制只管私聊）
PRIVATE_ONLY = {"continuous_message"}
# （B9 alive-02 / gather-05）每一家、每一块在哪让：group 只在群里 / private 只在私聊；没写 = 两边都让。
# 读得到对方配置时按它实际管哪边改（_where）。私聊陪伴的 gather 不在 KNOWN 那一行里：它群里是跟复读、私聊是防抖，两块不同的事
WHERE = {
    "group_chat_plus": {"gather": "group", "rhythm": "group"},  # 私信聚合（enable_private_chat + private_enable_message_aggregator）开着 → gather 两边
    "SpectreCore": {"gather": "group", "rhythm": "group"},      # 私聊回复（enabled_private）开着 → gather 两边
    "Heartflow": {"gather": "group", "rhythm": "group"},
    "natural_followup": {"gather": "group", "rhythm": "group"},
    "jiehua": {"gather": "group", "rhythm": "group"},
    "angel_heart": {"gather": "group", "rhythm": "group", "budget": "group"},  # 私聊只缓存、交给主框架直接回（它的 roles/front_desk）
    "Enhance Mode": {"rhythm": "group"},
    "qqmind": {"poke": "group"},
    "private_companion": {"repeat": "group", "gather": "private"},  # 私聊防抖的开关在它自己的库里：读不到 → 私聊整体让
    "fatfish_humor": {"repeat": "group"},
    "continuous_message": {"gather": "private"},
}
SCOPE_NAMES = {"all": "群里私聊都让", "group": "只在群里让", "private": "只在私聊让"}
OWN_PREFIX = "astrbot_plugin_fatfish_"
FAMILY_OK = {"fatfish_humor"}  # （B8）自家（fatfish_）插件里只有这几个照样查（别的自家插件一律不算同类）
MOD_NAMES = {"gather": "攒一攒", "rhythm": "群聊节奏", "budget": "省 token 的拦截",
             "send": "发消息（打字节奏 / 刹车 / 叫停 / 引用 / 自己分段）",
             "poke": "回戳", "repeat": "跟复读", "speak": "自己开口（冷场试探 / 收尾 / 观望插话）",
             "send_pace": "打字节奏", "send_stop": "打字刹车 / 叫停", "send_split": "自己分段",
             "budget_cap": "省 token 的按群 / 按人每日上限"}


def parent_of(name):
    """小块 → 它属于哪个模块（强制开看那个模块的开关）：poke / repeat → rhythm；send_pace / send_stop / send_split → send；
    （B11）budget_cap → budget；别的就是自己"""
    return SUBS.get(name) or SPEAK_PARTS.get(name) or SEND_PARTS.get(name) or BUDGET_PARTS.get(name) or name


def norm(s):
    return re.sub(r"[^a-z0-9一-鿿]", "", str(s or "").lower())


def _names(star):
    return [getattr(star, a, None) for a in ("name", "root_dir_name", "display_name")]


def _section_on(star, cfg_dir=None, section="debounce"):
    """别的插件配置里某一组的 enabled 开没开：先看插件实例上的配置，再看 data/config 里它的配置文件；都看不到当成开着（它们的默认值）"""
    cfg = getattr(getattr(star, "star_cls", None), "config", None)
    try:
        d = cfg.get(section) if hasattr(cfg, "get") else None
        if isinstance(d, dict) and "enabled" in d:
            return bool(d.get("enabled"))
    except Exception:  # noqa: BLE001  看不到就当默认
        pass
    if cfg_dir:
        for n in {getattr(star, "root_dir_name", None), getattr(star, "name", None)} - {
            None,
            "",
        }:
            p = Path(cfg_dir) / f"{n}_config.json"
            try:
                d = (json.loads(p.read_text(encoding="utf-8-sig")) or {}).get(
                    section
                )
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(d, dict) and "enabled" in d:
                return bool(d.get("enabled"))
    return True


def _debounce_on(star, cfg_dir=None):
    """qq_enhance 的「消息防抖」开没开（看不到当成开着：它的默认值）"""
    return _section_on(star, cfg_dir, "debounce")


def _conf(star, cfg_dir=None):
    """（B9）别的插件的整份配置 → dict：先看插件实例上的 config，再看 data/config 里它的配置文件；都拿不到 → None（按「读不到」处理）"""
    cfg = getattr(getattr(star, "star_cls", None), "config", None)
    try:
        if isinstance(cfg, dict) or (cfg is not None and hasattr(cfg, "keys") and hasattr(cfg, "get")):
            return dict(cfg)
    except Exception:  # noqa: BLE001  看不到就去读文件
        pass
    if cfg_dir:
        for n in {getattr(star, "root_dir_name", None), getattr(star, "name", None)} - {None, ""}:
            p = Path(cfg_dir) / f"{n}_config.json"
            try:
                d = json.loads(p.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if isinstance(d, dict):
                return d
    return None


def _dig(conf, path, default=None):
    """配置里按「a.b」取值；中间缺了 → default"""
    cur = conf
    for part in str(path).split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def _on(v, default=True):
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on", "开")


def _scope(v):
    """usage_scope 这类「生效范围」→ all / group / private（认不出 = all：两边都让，以前的样子）"""
    s = str(v or "").strip().lower()
    return {"group": "group", "private": "private"}.get(s, "all")


def _skip(label, conf):
    """（B9）读到对方配置、它自己那块关着 → 不冲突、不报（读不到照样报：按它的默认值）"""
    if conf is None:
        return False
    if label == "debounce":
        return not _on(conf.get("enabled"), True)
    if label == "continuous_message":  # 文件里是 basic.enable；它实例上的 config 另外摊平成了 enable
        v = _dig(conf, "basic.enable")
        return not _on(conf.get("enable") if v is None else v, True)
    return False


def _where(label, mods, conf=None):
    """（B9 alive-02 / gather-05）这一家每一块在哪让 → {模块: all / group / private}：先按 WHERE 表，读得到对方配置再按它实际管哪边改。
    读不到（conf=None）：群聊类照表（只在群里）；消息防抖 / 思维链防抖按两边都让（整块让，以前的样子）"""
    w = {m: "all" for m in mods}
    w.update(WHERE.get(label, {}))
    if conf is None:
        return w
    if label == "group_chat_plus" and _on(conf.get("enable_private_chat"), False) and _on(
        conf.get("private_enable_message_aggregator"), False
    ):
        w["gather"] = "all"  # 开了私信聚合：私聊连发它也在并
    elif label == "SpectreCore" and _on(conf.get("enabled_private"), False):
        w["gather"] = "all"  # 开了私聊回复：私聊它也在回
    elif label in ("debounce", "reply_merge") and "usage_scope" in conf:
        w["gather"] = _scope(conf.get("usage_scope"))
    return w


def mods_of(entry):
    """detect() 的一条 → 这一家让的全部模块（含它另一边自带的那块：私聊陪伴的私聊防抖）。老的三元组：第三项 + WHERE 表里多的"""
    try:
        if len(entry) > 3 and isinstance(entry[3], dict):
            return tuple(entry[3])
        mods = tuple(entry[2])
        return mods + tuple(m for m in WHERE.get(entry[0], {}) if m not in mods)
    except Exception:  # noqa: BLE001
        return ()


def where_of(entry, mod):
    """这一家在哪让 mod → all / group / private；不让 → ""（老的三元组按 WHERE 表，没写 = all）"""
    try:
        if len(entry) > 3 and isinstance(entry[3], dict):
            return str(entry[3].get(mod) or "")
        if mod in mods_of(entry):
            return WHERE.get(entry[0], {}).get(mod, "all")
    except Exception:  # noqa: BLE001
        pass
    return ""


def yields(entry, mod, private=False):
    """这一家让我们的 mod 在这边（private=True 私聊 / False 群里）让路吗"""
    w = where_of(entry, mod)
    return w == "all" or w == ("private" if private else "group")


def scope_text(mods, where=None):
    """日志 / 面板里写让了哪几块；给了 where（{模块: 在哪}）的话，只在私聊让的写「（只在私聊）」（只在群里的照旧不写：以前就是这样）"""
    out = []
    for m in mods:
        s = MOD_NAMES.get(m, m)
        if (where or {}).get(m) == "private":
            s += "（只在私聊）"
        out.append(s)
    return "、".join(out)


def rows():
    """（B9 统一做法一.6）让路表本身 → [{label, keys, mods: [{mod, name, where}], why, how}]：体检、README「和别的插件一起装」、单测用同一份"""
    out = []
    for label, (needles, mods) in KNOWN.items():
        w = _where(label, mods)
        why, how = WHY.get(label, ("", ""))
        out.append(
            {
                "label": label,
                "keys": list(needles),
                "mods": [{"mod": m, "name": MOD_NAMES.get(m, m), "where": SCOPE_NAMES.get(s, s)} for m, s in w.items()],
                "why": why,
                "how": how,
            }
        )
    return out


def detect(stars, extra=(), own="", cfg_dir=None):
    """stars：get_all_stars() 的结果。→ [(标签, 插件名, 让路的模块, 每一块在哪让)]，每个插件最多报一次。
    第三项是 KNOWN 那一行写的模块（照旧）；第四项 {模块: all / group / private} 是读过对方配置以后实际在哪让（含它另一边自带的那块），
    判断让不让用 yields() / where_of()。extra：配置里另外填的关键字（攒一攒和群聊节奏都让路，两边都让）"""
    keys = dict(KNOWN)
    for x in extra or ():
        n = norm(x)
        if len(n) >= 3:
            keys[str(x).strip()] = ((n,), ALL)
    found, seen = [], set()
    for st in stars or ():
        if not getattr(st, "activated", True):
            continue
        names = [str(x) for x in _names(st) if x]
        if not names:
            continue
        if any(x == own for x in names):
            continue
        family = any(x.startswith(OWN_PREFIX) for x in names)  # 自家插件：只认 FAMILY_OK 里的几个（B8：幽默的复读跟风）
        blob = " ".join(norm(x) for x in names)
        for label, (needles, mods) in keys.items():
            if family and label not in FAMILY_OK:
                continue
            if any(n in blob for n in needles):
                if label == "qq_enhance" and not _debounce_on(st, cfg_dir):
                    break  # 它的消息防抖关着：不冲突
                if label == "fatfish_humor" and not _section_on(st, cfg_dir, "repeat"):
                    break  # （B8）它的复读跟风关着：不冲突
                conf = _conf(st, cfg_dir) if label in READS else None
                if _skip(label, conf):
                    break  # （B9）消息防抖关着 / 消息防抖动关着：不冲突
                shown = names[0]
                if shown not in seen:
                    seen.add(shown)
                    found.append((label, shown, tuple(mods), _where(label, mods, conf)))
                break
    return found


# （B9）要读对方配置才知道在哪让 / 开没开的几家（别的照表，不去读文件）
READS = {"group_chat_plus", "SpectreCore", "debounce", "reply_merge", "continuous_message"}
