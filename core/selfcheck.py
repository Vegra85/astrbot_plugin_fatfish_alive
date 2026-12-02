# -*- coding: utf-8 -*-
"""启动自检（v0.5.0）—— AstrBot 自己的设置里，哪些会跟活人感打架（不依赖 AstrBot，单测能直接用）

只读：只看、只说怎么改，不替用户改 AstrBot 的配置。
键名都是照 AstrBot 4.29 的源码对的（astrbot/core/config/default.py 的 DEFAULT_CONFIG，WebUI 上的中文名和位置照
CONFIG_METADATA_3），各项为什么打架也是读源码查的：
  - 主动回复：builtin_stars/astrbot/group_chat_context.py need_active_reply —— 没 @ 的群消息按概率直接 request_llm
  - 流式输出：QQ（aiocqhttp）注册时 support_streaming_message=False，默认「实时分段回复」边生成边发，不经过发送前钩子
  - 隔离对话：event_bus.py 里 aiocqhttp 的群消息会话 id 变成「QQ_群号」，一个人一个会话
  - 唤醒词：waking_check/stage.py 里 message_str.startswith(唤醒词)，空字符串谁都对得上
  - 额外唤醒前缀：astr_main_agent._matches_provider_wake_prefix，开头对不上就不叫模型（重复的唤醒词前缀会先去掉）
  - @全体成员：waking_check 里 AtAll 不忽略就算唤醒
  - 群聊上下文：group_chat_context 每次叫模型把上次以后攒的（最多 group_message_max_cnt 条）都塞进去
  - @ 发送人 / 引用回复 / 分段回复：result_decorate/stage.py，发送前钩子之后才加 @、加引用、切段
  - 显示思考内容（B5 alive-guard-01 / send-08）：result_decorate/stage.py（4.29.4 :289-315，4.30 :292-325）在发送前钩子之后
    才把「思考: …」插到回复最前面，兜底拦不到；两版默认关（4.29.4 default.py:155、4.30 :161）。只提醒、不替用户关
    （也不在发送前设 enable_reasoning：开了这项的人多半就是想所有平台都显示，WebUI 自己另有看思考的开关）
  - 只 @ 机器人是否触发等待（B7 alive-rhythm-04 / alive-ux-01）：builtin_stars/astrbot/main.py handle_empty_mention（4.29.4 :41-127、
    4.30 :42-135）—— 整条只有 @ 它时先用写死的提示让模型问一句「想聊什么」（need_reply 开着时），再 session_waiter(60) 等下一条；
    等的是整个会话（DefaultSessionFilter = unified_msg_origin，群里就是整个群），这 60 秒里群里谁的下一句都被插上 @ 它重新投递。
    两版默认都开（4.29.4 default.py:129-130、4.30 :135-136），WebUI 在「平台与消息 → 基本」。关掉以后光 @ 不带字 AstrBot 不叫模型
    （agent_sub_stages/internal.py 没字没图没引用就跳过），群聊节奏改成只认这个人：他 60 秒内接着发的那句当成找它
  - 自己分段（B10 alive-send-01）：活人感在最后一个发送前钩子里切好、前几段自己发；AstrBot 在钩子之后才做的几样会让它不接管
    （result_decorate/stage.py：回复前缀加在第一个 Plain 上 :201-206、分段回复 :208-267、TTS :269-366、文转图 :368-412）——
    「分段回复」开着 = 两边都想切（活人感让着 AstrBot，自己分段等于没开：冲突）；TTS、文转图、回复前缀 = 这一轮不切（建议）。
    这几样只在 mods 带着 self_split=True 时才查（不带 = 关，老的调用方 / 单测照旧）；seg_off（劝开 AstrBot 分段）只在自己分段关着时报
  - 引用不起作用（B10 alive-send-04）：「群里引用哪条」是「跟着 AstrBot 的引用回复」、AstrBot 的「引用回复」又关着 → 活人感的引用规则
    一条都用不上。只在 mods 带着 send_live=True（发消息真在干活）时查
  - （B12）工具调用（alive-send-09 / -13 / alive-guard-12）：「输出工具调用信息」开着 → 每调一次工具 AstrBot 直接 event.send
    「🔨 调用工具: xxx」（4.29.4 astr_agent_run_util.py:237-244；4.30 agent_output.py:415），不经过发送前那一步（冲突）；
    「合并 Agent 中间消息」关着、而且真注册了模型能调的工具（mods.tools > 0）→ 建议打开（AstrBot 自带：把「我去查一下」和答案并成一条，
    4.29.4 astr_agent_run_util.py:102 / 4.30 astr_agent_runtime/runner.py:62；流式开着时它不管，不报）。过场白过滤不做（复核：
    只能靠 4.29 私有的 _ACTIVE_AGENT_RUNNERS 认中间段、4.30 没有、还会吞真答案）
  - （B12 alive-gather-06）第三方执行器（Dify / Coze / 百炼 / DeerFlow）：不走 on_waiting_llm_request（两版 third_party.py 只调
    OnLLMRequestEvent）→ 攒一攒、免打扰、省 token 的拦截都不工作（冲突）。两版键名不一样（4.29.4 agent_runner.runner_type 不是 local；
    4.30 agent.runtime 是 dify / coze / dashscope / deerflow）：不放进 keys（单测拿 4.29.4 的默认配置对 KEYS），放 vkeys、运行时两个都试
  - （B12 alive-budget-10）悄悄花钱的：群聊上下文的图片转述（group_icl 开着、image_caption 开着、而且填了群聊图片转述模型才会转：
    builtin_stars/astrbot/group_chat_context.py:58-65 —— 每张群图一次 text_chat，活人感和 AstrBot 的统计都记不到）；上下文压缩是
    「由 LLM 压缩」而压缩模型留空（= 用对话模型；两版默认就是这样，所以只在今天真有对话记录被压缩 / 截断时报：mods.cut > 0；
    键名同样两版不一样，放 vkeys）
  - （B12 alive-guard-10）开着「报错私信 AstrBot 管理员」（mods.notify_admin）而「管理员 ID」里没有 QQ 号（默认 ["astrbot"]）→ 建议
  - （B12 alive-send-09）自己分段没开时：文转图开着而打字刹车开着（长回复整条变图，没段可刹）、TTS 开着（回话变语音：没段可刹、
    语音挂不了引用）→ 建议；自己分段开着时这两样照旧由 split_t2i / split_tts 报，不重复
"""

import re

LEVELS = ("冲突", "建议", "提示")
# 冲突 = 会出事（功能失效、漏出不该发的）；建议 = 能用，但会多花钱 / 重复 / 被盖住，而且是你自己改出来的；
# 提示（v0.7.0 统一做法十.1）= AstrBot 的出厂设置引起的、或者活人感已经自动停用了自己那块 —— 知道一下就行，体检里不亮状态条、开机日志不写
ICL_MANY = 200  # 群聊上下文一次带这么多条以上算太多
THIRD_PARTY = {"dify": "Dify", "coze": "Coze", "dashscope": "阿里云百炼", "deerflow": "DeerFlow"}  # （B12）第三方执行器
_QQ = re.compile(r"[1-9][0-9]{4,11}")  # admins_id 里像 QQ 号的（默认的「astrbot」是网页账号，不算）

# ───────── 去哪改（v0.7.0 统一做法十一.1）─────────
# 插件不再自己抄一份 AstrBot 的位置表：每一项只写 ref（astrbot:键或地方 / plugin:组.键 / card:reload / outside:一句话），
# 那句话交给 WHERE —— main.py 导入时挂上 fishkit 1.3.0 的 where_text（两版 WebUI 上真有的点法，照两版 zh-CN 语言文件一字不差）。
# core 不 import fishkit（单测把 core 当顶层包导入）：只读 core 的单测自己载 fishkit 再挂上；没挂 → 退回只写名字 / 键名
WHERE = None


def where_of(ref, schema=None, astrbot=""):
    """ref → 去哪改那一句（astrbot 给了版本就只写那一版的点法；README 不知道是哪版：给 ""，两版不一样就两版都写）"""
    if callable(WHERE):
        try:
            return str(WHERE(ref, schema, astrbot) or "")
        except Exception:  # noqa: BLE001  位置表出错：退回只写名字
            pass
    kind, _, key = str(ref or "").partition(":")
    if kind == "plugin":
        g, _, k = key.partition(".")
        try:
            return "「" + _clean(schema[g]["items"][k]["description"]) + "」"
        except Exception:  # noqa: BLE001
            return f"「{key}」"
    return {"panel": "面板", "card": "插件卡片"}.get(kind) or key


def _get(cfg, path, default=None):
    cur = cfg
    for p in str(path).split("."):
        try:
            cur = cur.get(p) if hasattr(cur, "get") else None
        except Exception:  # noqa: BLE001  配置不是 dict / 读出错：当没有
            cur = None
        if cur is None:
            return default
    return cur


def _on(v):
    if isinstance(v, bool):
        return v
    if v is None:
        return False
    return str(v).strip().lower() in ("1", "true", "yes", "on", "开")


def _num(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _prov_prefix(cfg):
    """AstrBot 实际用的「额外唤醒前缀」：它开头跟唤醒词重复的那段会先去掉（照 agent_request.py）"""
    p = str(_get(cfg, "provider_settings.wake_prefix", "") or "")
    for b in _get(cfg, "wake_prefix", []) or []:
        b = str(b)
        if p.startswith(b):
            p = p[len(b):]
    return p


# 每一项：等级、标题、去哪改（ref：fishkit 的位置表出那句话）、读了哪些键（单测拿 KEYS 去对 AstrBot 的默认配置）
RULES = {
    "active_reply": {
        "level": "建议",
        "title": "AstrBot 自带的「主动回复」开着",
        "ref": "astrbot:provider_ltm_settings.active_reply.enable",
        "keys": (
            "provider_ltm_settings.active_reply.enable",
            "provider_ltm_settings.active_reply.possibility_reply",
            "provider_ltm_settings.active_reply.whitelist",
        ),
    },
    "streaming": {
        "level": "冲突",
        "title": "「流式输出」开着",
        "ref": "astrbot:provider_settings.streaming_response",
        "keys": ("provider_settings.streaming_response", "provider_settings.unsupported_streaming_strategy"),
    },
    "display_reasoning": {
        "level": "冲突",
        "title": "「显示思考内容」开着",
        "ref": "astrbot:provider_settings.display_reasoning_text",
        "keys": ("provider_settings.display_reasoning_text",),
    },
    "unique_session": {
        "level": "建议",
        "title": "「隔离对话」开着",
        "ref": "astrbot:platform_settings.unique_session",
        "keys": ("platform_settings.unique_session",),
    },
    "empty_wait": {  # （B7 alive-rhythm-04 / alive-ux-01）
        "level": "提示",
        "title": "「只 @ 机器人是否触发等待」开着",
        "ref": "astrbot:platform_settings.empty_mention_waiting",
        "keys": ("platform_settings.empty_mention_waiting", "platform_settings.empty_mention_waiting_need_reply"),
    },
    "wake_empty": {
        "level": "冲突",
        "title": "「唤醒词」里有一项是空的",
        "ref": "astrbot:wake_prefix",
        "keys": ("wake_prefix",),
    },
    "provider_wake": {
        "level": "冲突",
        "title": "「额外唤醒前缀」填了",
        "ref": "astrbot:provider_settings.wake_prefix",
        "keys": ("provider_settings.wake_prefix", "wake_prefix"),
    },
    "at_all": {
        "level": "提示",
        "title": "@全体成员 也算在叫它",
        "ref": "astrbot:platform_settings.ignore_at_all",
        "keys": ("platform_settings.ignore_at_all",),
    },
    "icl_many": {
        "level": "建议",
        "title": "群聊上下文一次带太多条",
        "ref": "astrbot:provider_ltm_settings.group_message_max_cnt",
        "keys": ("provider_ltm_settings.group_icl_enable", "provider_ltm_settings.group_message_max_cnt"),
    },
    "icl_off": {
        "level": "提示",
        "title": "「群聊消息记录注入上下文」没开",
        "ref": "astrbot:provider_ltm_settings.group_icl_enable",
        "keys": ("provider_ltm_settings.group_icl_enable",),
    },
    "mention": {
        "level": "建议",
        "title": "「回复时 @ 发送人」开着",
        "ref": "astrbot:platform_settings.reply_with_mention",
        "keys": ("platform_settings.reply_with_mention",),
    },
    "quote_raw": {
        "level": "建议",
        "title": "AstrBot 的「回复时引用发送人消息」开着，活人感没在管引用",
        "ref": "plugin:send.quote_mode",
        "keys": ("platform_settings.reply_with_quote",),
    },
    "seg_off": {
        "level": "建议",
        "title": "打字节奏 / 打字刹车开着，AstrBot 的「分段回复」没开",
        "ref": "plugin:send.self_split",
        "keys": ("platform_settings.segmented_reply.enable",),
    },
    "seg_slow": {
        "level": "建议",
        "title": "分段间隔太长，打字节奏被盖住",
        "ref": "astrbot:platform_settings.segmented_reply.interval",
        "keys": (
            "platform_settings.segmented_reply.enable",
            "platform_settings.segmented_reply.interval_method",
            "platform_settings.segmented_reply.interval",
        ),
    },
    # （B10 alive-send-01 / -04）自己分段、引用
    "seg_both": {
        "level": "提示",
        "title": "活人感的「自己分段」和 AstrBot 的「分段回复」都开着",
        "ref": "astrbot:platform_settings.segmented_reply.enable",
        "keys": ("platform_settings.segmented_reply.enable", "platform_settings.segmented_reply.only_llm_result"),
    },
    "split_tts": {
        "level": "提示",
        "title": "「语音回复」（TTS）开着，活人感不自己分段",
        "ref": "astrbot:provider_tts_settings.enable",
        "keys": ("provider_tts_settings.enable", "provider_tts_settings.trigger_probability"),
    },
    "split_t2i": {
        "level": "提示",
        "title": "「文本转图像输出」开着，长回复活人感不切",
        "ref": "astrbot:t2i",
        "keys": ("t2i", "t2i_word_threshold"),
    },
    "split_prefix": {
        "level": "提示",
        "title": "「回复时的文本前缀」填了，活人感不自己分段",
        "ref": "astrbot:platform_settings.reply_prefix",
        "keys": ("platform_settings.reply_prefix",),
    },
    "quote_noop": {
        "level": "建议",
        "title": "活人感的引用现在不起作用",
        "ref": "plugin:send.quote_mode",
        "keys": ("platform_settings.reply_with_quote",),
    },
    # ───────── （B12）体检新加的几条 ─────────
    "tool_status": {  # alive-send-09 / alive-send-13 / alive-guard-12（同一条，只实现一次）
        "level": "冲突",
        "title": "「输出工具调用信息」开着",
        "ref": "astrbot:provider_settings.show_tool_use_status",
        "keys": ("provider_settings.show_tool_use_status",),
    },
    "buffer_off": {  # alive-send-13
        "level": "提示",
        "title": "「合并 Agent 中间消息」没开，模型调工具时一问回好几条",
        "ref": "astrbot:provider_settings.buffer_intermediate_messages",
        "keys": ("provider_settings.buffer_intermediate_messages",),
    },
    "third_party": {  # alive-gather-06：两版键名不一样 → vkeys（运行时两个都试，4.30 的先）
        "level": "冲突",
        "title": "Agent 执行器是第三方的（Dify / Coze / 百炼 / DeerFlow）",
        "ref": "astrbot:runner",
        "keys": (),
        "vkeys": {"4.29": ("agent_runner.runner_type",), "4.30": ("agent.runtime",)},
    },
    "image_caption": {  # alive-budget-10
        "level": "建议",
        "title": "群聊上下文的「自动理解图片」开着：每张群图都多调一次模型",
        "ref": "astrbot:provider_ltm_settings.image_caption",
        "keys": ("provider_ltm_settings.image_caption", "provider_ltm_settings.image_caption_provider_id",
                 "provider_ltm_settings.group_icl_enable"),
    },
    "compress_llm": {  # alive-budget-10：两版键名不一样 → vkeys（第一个是压缩策略、第二个是压缩模型）
        "level": "提示",
        "title": "上下文压缩用的是对话模型",
        "ref": "astrbot:agent_runner.config.compression.provider_id",
        "keys": (),
        "vkeys": {
            "4.29": ("agent_runner.config.compression.overflow_strategy", "agent_runner.config.compression.provider_id"),
            "4.30": ("agent.config.compression.overflow_strategy", "agent.config.compression.provider_id"),
        },
    },
    "admin_qq": {  # alive-guard-10
        "level": "建议",
        "title": "开着「报错私信 AstrBot 管理员」，可「管理员 ID」里没有 QQ 号",
        "ref": "astrbot:admins_id",
        "keys": ("admins_id",),
    },
    "t2i_long": {  # alive-send-09（自己分段开着时由 split_t2i 报）
        "level": "建议",
        "title": "「文本转图像输出」开着，长回复的打字刹车没段可刹",
        "ref": "astrbot:t2i",
        "keys": ("t2i", "t2i_word_threshold"),
    },
    "tts_on": {  # alive-send-09（自己分段开着时由 split_tts 报）
        "level": "建议",
        "title": "「语音回复」（TTS）开着：变成语音的那几轮，刹车和引用都管不到",
        "ref": "astrbot:provider_tts_settings.enable",
        "keys": ("provider_tts_settings.enable", "provider_tts_settings.trigger_probability"),
    },
}
KEYS = sorted({k for r in RULES.values() for k in r["keys"]})
# （B12）两版键名不一样的：{规则: {"4.29": (键…), "4.30": (键…)}}（单测拿装好的两版默认配置各对一遍）
VKEYS = {rid: r["vkeys"] for rid, r in RULES.items() if r.get("vkeys")}


def _vget(cfg, rid, i=0):
    """按版本取的键（RULES[rid]["vkeys"]）：两个都试（4.30 的先，老配置里残留的 agent_runner 不算数）→ (值, 哪一版 / "")"""
    for ver in ("4.30", "4.29"):
        ks = VKEYS[rid][ver]
        v = _get(cfg, ks[i]) if i < len(ks) else None
        if v is not None:
            return v, ver
    return None, ""


def _hit(rid, now, why, fix, level=None, astrbot=""):
    r = RULES[rid]
    return {
        "id": rid,
        "level": level or r["level"],
        "title": r["title"],
        "ref": r["ref"],
        "where": where_of(r["ref"], None, astrbot),
        "now": now,
        "why": why,
        "fix": fix,
    }


def check(cfg, mods=None):
    """一份 AstrBot 配置 → 查出来的 [{id, level, title, where, now, why, fix}]（冲突在前）。
    mods：活人感这边哪些开着 {"rhythm", "gather", "send", "guard": bool, "typing_human", "typing_brake": bool, "quote_mode": str,
    "no_stream": bool（B4：活人感管的那几轮会自动关流式；不给 = 不会），
    "rhythm_live", "gather_live": bool（B7：真在干活 = 开着、而且没在给同类插件让路；不给 = 跟 rhythm / gather 一样），
    "self_split": bool（B10：自己分段开着、没给分段插件让路；不给 = 关），"send_live": bool（B10：发消息真在干活；不给 = 不报「引用不起作用」）}
    —— 活人感那块关着的，跟它打架的那项就不报（比如群聊节奏关了，AstrBot 的主动回复就不算抢）"""
    m = dict(mods or {})
    ver = str(m.get("astrbot") or "")  # （v0.7.0）「去哪改」只写这一版 AstrBot 的点法；不给 = 两版都写
    rhythm, gather, send, guard = (bool(m.get(k, True)) for k in ("rhythm", "gather", "send", "guard"))
    rhythm_live, gather_live = bool(m.get("rhythm_live", rhythm)), bool(m.get("gather_live", gather))
    out = []

    ar = _get(cfg, "provider_ltm_settings.active_reply", {}) or {}
    p = _num(_get(ar, "possibility_reply", 0.1), 0.1)
    if rhythm and _on(_get(ar, "enable")) and p > 0:
        wl = _get(ar, "whitelist", []) or []
        out.append(_hit(
            "active_reply",
            f"开，回复概率 {p:g}" + ("，只在白名单里的群" if wl else "，所有群"),
            "它对每条没 @ 的群消息掷骰子、掷中就直接叫模型，跟活人感的群聊节奏是两套在抢着回："
            "群聊节奏判断不该接的它照样回，两边都接时一句话回两遍。",
            "关掉。想让它没 @ 也多接话，把活人感的档位调成「话多」。",
        ))

    strat = str(_get(cfg, "provider_settings.unsupported_streaming_strategy", "realtime_segmenting") or "")
    if (guard or rhythm or send) and _on(_get(cfg, "provider_settings.streaming_response")) and strat != "turn_off":
        if m.get("no_stream"):  # （B4 alive-C1）活人感管的那几轮自动关流式（只改那一轮）：不再算冲突
            hit = _hit(
                "streaming",
                "开（已自动处理：活人感管的那几轮不走流式）",
                "被 @ / 私聊、群聊节奏决定接的那几轮，活人感按轮改成整段生成完再发（只改那一轮、不改你的设置），"
                "发出去前检查、[[不说]]、分段和引用照常管得到；别的插件自己发起的那几轮照旧边生成边发。",
                "不用改；想全部整段发，就把「流式输出」关掉。",
                level="提示",
            )
            hit["handled"] = True  # （B12）体检里这一条算「正常」：已经自动处理了
            out.append(hit)
        else:
            out.append(_hit(
                "streaming",
                "开（QQ 不支持流式，按「实时分段回复」边生成边发）",
                "边生成边直接发出去，不经过「发送前」那一步：发出去前检查拦不到报错和英文草稿，"
                "群聊节奏「想了想不说」的 [[不说]] 会原样发到群里，发消息模块（引用 / 打字节奏 / 刹车 / 叫停）也都管不到。",
                "关掉；或者把「不支持流式回复的平台」选成「关闭流式回复」。",
            ))

    if guard and _on(_get(cfg, "provider_settings.display_reasoning_text")):
        out.append(_hit(
            "display_reasoning",
            "开（模型带思考时，QQ 里每条回复前面先挂一段「思考: …」）",
            "AstrBot 在所有发送前的钩子跑完以后，才把模型的思考插到回复最前面：发出去前检查去思考那一步管不到，"
            "群里每条回话都带着一大段思考（开着 AstrBot 的「分段回复」还会被切成好几条发出去）。",
            "关掉。只想在 WebUI 里看思考的话，WebUI 对话框自己有显示思考的开关，不用开这一项。",
        ))

    if (rhythm or send) and _on(_get(cfg, "platform_settings.unique_session")):
        out.append(_hit(
            "unique_session",
            "开：群里每个人一个会话",
            "活人感按「一个群一个会话」算：开着时群里引用看不到别人插过话、打字刹车数不到群里又来了几句、"
            "冷场试探 / 收尾那句记进的对话记录谁也看不到；AstrBot 的群聊上下文也变成每人一份，它接话时不知道别人在聊什么。",
            "关掉（群里大家共用一份对话记录，像一个人在群里聊天）。",
        ))

    # （B7 alive-rhythm-04 / alive-ux-01）只 @ 一下就按群等 60 秒：键没有（老配置）不报，AstrBot 读配置时会补上默认值
    if (rhythm_live or gather_live) and _on(_get(cfg, "platform_settings.empty_mention_waiting")):
        reply = _on(_get(cfg, "platform_settings.empty_mention_waiting_need_reply", True))
        out.append(_hit(
            "empty_wait",
            "开（AstrBot 默认就开）" + ("，还会先回一句" if reply else "，不回、只是等"),
            "有人只 @ 它一下、没说话，AstrBot "
            + ("先让模型问一句「想聊什么」，再" if reply else "")
            + "等 60 秒：按群等、不是按人，这 60 秒里这个群谁的下一句都当成在 @ 它 —— 偶尔会去回别人的话。"
            + ("活人感自己也管「只 @ 一下、下一句才说事」：只认刚才 @ 它的那个人、不多调模型。" if rhythm_live else ""),
            "建议关掉 AstrBot 的这一项"
            + ("，交给活人感（只认刚才 @ 它的那个人）" if rhythm_live else "（关掉后光 @ 不带字它不回，@ 它时带上话）")
            + "；不关也能用。",
        ))

    wp = _get(cfg, "wake_prefix", []) or []
    if isinstance(wp, str):
        wp = [wp]
    if any(str(x) == "" for x in wp):
        shown = "、".join(f"「{x}」" for x in wp)
        out.append(_hit(
            "wake_empty",
            f"唤醒词是 {shown}",
            "空的唤醒词等于每句话都在叫它：群里每条消息都会叫模型、都回。"
            "群聊节奏「没 @ 才看接不接」用不上，省 token 也把每句都当成有人找它、一定回。",
            "把空的那一项删掉（默认只有「/」）。想让它没 @ 也接话，交给群聊节奏。",
        ))

    raw = str(_get(cfg, "provider_settings.wake_prefix", "") or "")
    if (rhythm or gather) and _prov_prefix(cfg):
        out.append(_hit(
            "provider_wake",
            f"「{raw[:20]}」",
            "填了以后，消息开头得是这个前缀 AstrBot 才叫模型：群聊节奏决定接的那句（没 @、也没这个前缀）"
            "AstrBot 不会叫模型，接话 / 插话等于没开；等他说完再回也只等带前缀的那几条。",
            "清空；只想让指令带前缀，「唤醒词」就够了。",
        ))

    if not _on(_get(cfg, "platform_settings.ignore_at_all")):
        out.append(_hit(
            "at_all",
            "「是否忽略 @ 全体成员事件」：关",
            "群里发公告 @全体成员，它也会跟着回一句；省 token 把它当成有人找它、一定回。",
            "打开。",
        ))

    icl = _on(_get(cfg, "provider_ltm_settings.group_icl_enable"))
    cnt = int(_num(_get(cfg, "provider_ltm_settings.group_message_max_cnt", 1000), 1000))
    if icl and cnt > ICL_MANY:
        out.append(_hit(
            "icl_many",
            f"「注入上下文最大消息数量」：{cnt}",
            f"每次叫模型最多带上 {cnt} 条群聊（它上次说话以后积下的）。群一热闹，一次就是几千上万个 token："
            "花钱快、省 token 的意愿掉得快，太长的上下文也容易把模型带偏。",
            "改成 50～100。",
        ))
    if rhythm and not icl:
        out.append(_hit(
            "icl_off",
            "关",
            "群聊节奏接话、插话的时候，模型只看得到这一句和它自己的对话记录，看不到群里前面在聊什么，容易接得驴唇不对马嘴。",
            "打开，「注入上下文最大消息数量」填 50～100。",
        ))

    if rhythm and _on(_get(cfg, "platform_settings.reply_with_mention")):
        out.append(_hit(
            "mention",
            "开",
            "群里每句回话都 @ 那个人，连群聊节奏自己插话的那几句也 @，像在点名；活人感的发消息模块只管引用"
            "（自己分段时只把这个 @ 挪到第一段），管不到要不要 @。",
            "关掉；分清回谁交给引用：" + where_of("plugin:send.quote_mode", None, ver) + " 选「需要时才引用」。",
        ))

    qm = str(m.get("quote_mode") or "smart")
    quote_on = _on(_get(cfg, "platform_settings.reply_with_quote"))
    if gather and quote_on and (not send or qm == "off"):
        out.append(_hit(
            "quote_raw",
            "AstrBot「回复时引用发送人消息」开着；活人感" + ("发消息模块关着" if not send else "「群里引用哪条」是「不管」"),
            "AstrBot 引用的是触发这一轮的那条：等他说完再回并了几条时，常常是他随手补的最后一句；私聊、一来一回也挂引用框。",
            "选「需要时才引用」或「跟着 AstrBot 的引用回复」（这一块关着的话再打开「开启发消息这一块」）。",
        ))
    # （B10 alive-send-04）smart + AstrBot 引用关着：活人感的引用规则一条都用不上（升级上来的老配置存着 smart）
    if send and bool(m.get("send_live")) and qm == "smart" and not quote_on:
        out.append(_hit(
            "quote_noop",
            "「群里引用哪条」是「跟着 AstrBot 的引用回复」，AstrBot 的「回复时引用发送人消息」关着",
            "这样活人感一条引用都不挂：群里有人插话、几个人同时在等她回时，大家分不清她在回谁的哪句。",
            "改成「需要时才引用」（群里找她那条之后有别人说话、或几个人在等她时才挂；私聊、一来一回不挂）。",
        ))

    typing, brake = bool(m.get("typing_human")), bool(m.get("typing_brake"))
    self_split = bool(m.get("self_split"))
    seg = _get(cfg, "platform_settings.segmented_reply", {}) or {}
    seg_on = _on(_get(seg, "enable"))
    if send and self_split and seg_on:  # （B10）两边都想切：活人感让着 AstrBot
        out.append(_hit(
            "seg_both",
            "两个都开着（活人感已经自动停用自己的，交给 AstrBot 切）",
            "分段二选一：AstrBot 的「分段回复」简单（按标点切，超过 150 字的不切、颜文字和「」里的句号会被拆开、每段先等 1.5~3.5 秒），"
            "活人感的「自己分段」更像人。两个都开时为了不切两遍，活人感不自己分段。",
            "二选一就行：想用活人感的就关掉 AstrBot 的「分段回复」；用 AstrBot 的就不用管（也可以把活人感的「自己分段」关掉）。",
        ))
    if send and self_split:  # （B10）AstrBot 发送前钩子之后才做的几样：这一轮活人感不自己分段
        tts = _get(cfg, "provider_tts_settings", {}) or {}
        if _on(_get(tts, "enable")) and _num(_get(tts, "trigger_probability", 1.0), 1.0) > 0:
            out.append(_hit(
                "split_tts",
                "开着",
                "TTS 会把回复换成语音：活人感要是切了，只有最后一段会变成语音，所以 TTS 会生效的那几轮整条交给 AstrBot、不自己分段。",
                "想要分段就关掉「语音回复」；想要语音就不用管（那几轮照 AstrBot 原来的样子发）。",
            ))
        if _on(_get(cfg, "t2i")):
            th = max(50, int(_num(_get(cfg, "t2i_word_threshold", 150), 150)))
            out.append(_hit(
                "split_t2i",
                f"开着，超过 {th} 字的回复变成一张图",
                f"超过 {th} 字的回复 AstrBot 会整条变成图：这几轮活人感不切（短的照切）。",
                "想要长回复也分段就关掉「文本转图像输出」；想要图就不用管。",
            ))
        pre = str(_get(cfg, "platform_settings.reply_prefix", "") or "")
        if pre:
            out.append(_hit(
                "split_prefix",
                f"「{pre[:20]}」",
                "前缀是 AstrBot 在发送前钩子之后才加的，活人感切完它只会加在最后一段前面：填了前缀时活人感不自己分段。",
                "清空前缀，交给活人感分段；或者留着前缀、不分段。",
            ))
    if send and (typing or brake) and not seg_on and not self_split:
        out.append(_hit(
            "seg_off",
            "「启用分段回复」：关；活人感的" + "、".join(x for x, y in (("打字节奏", typing), ("打字刹车", brake)) if y) + "：开",
            "这两样是按分好的段来的：活人感的「自己分段」关着、AstrBot 的分段回复也没开，整段回话就是一条 —— 打字刹车没有可刹的，打字节奏按整段字数等一次。",
            "打开活人感的「自己分段」（不用再开 AstrBot 的）；要用 AstrBot 的：打开 "
            + where_of("astrbot:platform_settings.segmented_reply.enable", None, ver) + "，「随机间隔时间」调小（比如 0.3,0.8）。",
        ))
    if send and typing and seg_on and str(_get(seg, "interval_method", "random") or "random") == "random":
        iv = str(_get(seg, "interval", "1.5,3.5") or "")
        try:
            lo = min(float(x) for x in iv.replace("，", ",").split(",") if x.strip())
        except ValueError:
            lo = 0.0
        if lo >= 1.0:
            out.append(_hit(
                "seg_slow",
                f"「随机间隔时间」：{iv}",
                "AstrBot 每段前面先睡这么久，打字节奏只补差的：间隔比打字时间还长时，节奏就变成了 AstrBot 的随机间隔。",
                "改小，比如 0.3,0.8。",
            ))

    out.extend(_check_b12(cfg, m, gather, rhythm, send, guard, typing, brake, self_split, qm))
    for f in out:  # （v0.7.0）去哪改按这一版 AstrBot 的点法写
        f["where"] = where_of(f.get("ref"), None, ver)
    out.sort(key=lambda f: LEVELS.index(f["level"]))
    return out


def _check_b12(cfg, m, gather, rhythm, send, guard, typing, brake, self_split, qm):
    """（B12）体检新加的几条 AstrBot 设置（check 的后半段）。mods 新键不给 = 不报（老的调用方 / 单测照旧）：
    tools（注册了几个模型能调的工具）、notify_admin（报错私信开着）、cut（今天几轮对话记录被压缩 / 截断）"""
    out = []
    stream_on = _on(_get(cfg, "provider_settings.streaming_response"))
    if (guard or send) and _on(_get(cfg, "provider_settings.show_tool_use_status")):
        out.append(_hit(
            "tool_status",
            "开（模型每调一次工具，群里先冒一句「调用工具: xxx」）",
            "AstrBot 调工具的时候直接把「调用工具: 工具名」这句发出去，不经过「发送前」那一步：发出去前检查拦不到，群里看着像机器在跑；"
            "多步调工具就一步一条。",
            "关掉。想看模型调了什么工具，看 AstrBot 的日志就行。",
        ))
    tools = int(_num(m.get("tools"), 0))
    if send and tools > 0 and not stream_on and not _on(_get(cfg, "provider_settings.buffer_intermediate_messages")):
        out.append(_hit(
            "buffer_off",
            f"关；装着 {tools} 个模型能调的工具（插件 / MCP 的函数工具）",
            "模型一边说话一边调工具时，AstrBot 先把那句（「好的，我来查一下」）当一条消息发出去，查完再发答案：一问回两条，"
            "发消息的引用规则还会两条都挂引用。",
            "打开：AstrBot 自己把中间那几句和最后的答案并成一条发（只在非流式时管用）。",
        ))
    rt, ver = _vget(cfg, "third_party", 0)
    rts = str(rt or "").strip().lower()
    third = bool(rts) and (rts in THIRD_PARTY if ver == "4.30" else rts != "local")
    if (gather or rhythm) and third:
        out.append(_hit(
            "third_party",
            f"执行器：{THIRD_PARTY.get(rts, rts[:20])}",
            "第三方执行器不走「要叫模型之前」那一步：等他说完再回不等（连着发几条照样一条条回）、免打扰和省 token 都拦不住，"
            "群聊节奏加给模型的提示它多半也不看；面板上照样写着「开」，其实没在管。",
            "要用活人感的这几样，执行方式换回「内置 AI」；离不开第三方的话，知道这几样不工作就行。",
        ))
    ltm = _get(cfg, "provider_ltm_settings", {}) or {}
    cap_pid = str(_get(ltm, "image_caption_provider_id", "") or "").strip()
    if _on(_get(ltm, "group_icl_enable")) and _on(_get(ltm, "image_caption")) and cap_pid:
        out.append(_hit(
            "image_caption",
            f"开着，群聊图片转述模型：「{cap_pid[:24]}」",
            "群里每来一张图（没人 @ 它也算），AstrBot 都先调一次这个模型把图转成字记进群聊上下文：图多的群花钱很快，"
            "而且这些调用不进 AstrBot 的统计，也不进活人感的账，面板上的花费会比账单少一截。",
            "要省钱就关掉「自动理解图片」，或者把「群聊图片转述模型」换成便宜的；想让它看懂群里的图就留着。",
        ))
    cut = int(_num(m.get("cut"), 0))
    st, cver = _vget(cfg, "compress_llm", 0)
    if cut > 0 and str(st or "").strip() == "llm_compress":
        pid = str(_get(cfg, VKEYS["compress_llm"][cver][1], "") or "").strip()
        if not pid:
            out.append(_hit(
                "compress_llm",
                f"「由 LLM 压缩上下文」，压缩模型留空（= 用对话模型）；今天有 {cut} 轮对话记录被压缩 / 截断",
                "对话记录快满的时候，AstrBot 把整段记录交给模型总结：每压一次就是一次几万 token 的调用，压缩模型留空时按对话模型的价算。",
                "在「压缩模型」里选一个便宜的；对话模型本来就便宜（比如 DeepSeek）可以不管。",
            ))
    if m.get("notify_admin"):
        raw = _get(cfg, "admins_id", []) or []
        ids = [str(x).strip() for x in (raw if isinstance(raw, (list, tuple)) else [raw])]
        if not any(_QQ.fullmatch(x) for x in ids):
            out.append(_hit(
                "admin_qq",
                f"「管理员 ID」有 {len(ids)} 项，没有一个是 QQ 号（默认的 astrbot 是网页账号）",
                "报错私信只发给「管理员 ID」里的 QQ 号：一个都没有，Key 失效、余额不足时就没人收到。",
                "在「管理员 ID」里加上你的 QQ 号（在 QQ 里给它发 /sid：「UID」那串数字就是）。",
            ))
    if send and m.get("send_live") and not self_split:
        if brake and _on(_get(cfg, "t2i")):
            th = max(50, int(_num(_get(cfg, "t2i_word_threshold", 150), 150)))
            out.append(_hit(
                "t2i_long",
                f"开着，超过 {th} 字的回复变成一张图",
                f"超过 {th} 字的回复 AstrBot 在活人感之后才整条变成一张图：一张图分不了段，打字刹车没段可刹。",
                "想要长回复也能刹就关掉「文本转图像输出」；想要图就不用管（短回复不受影响）。",
            ))
        tts = _get(cfg, "provider_tts_settings", {}) or {}
        if (brake or qm == "always") and _on(_get(tts, "enable")) and _num(_get(tts, "trigger_probability", 1.0), 1.0) > 0:
            out.append(_hit(
                "tts_on",
                "开着",
                "TTS 生效的那几轮整条变成一段语音：打字刹车没段可刹，语音也挂不了引用（群里分不清在回谁）。",
                "想要刹车 / 引用就关掉「语音回复」或者把触发概率调低；想要语音就不用管。",
            ))
    return out


def check_all(profiles, mods=None):
    """[(配置文件名, AstrBot 配置)] → {"findings": [...（多份配置时带 profile）], "profiles": [名字], "rules": 查了几项,
    "conflicts": 几项冲突, "suggests": 几项建议}"""
    profiles = list(profiles or [])
    many = len(profiles) > 1
    found = []
    for name, cfg in profiles:
        try:
            got = check(cfg, mods)
        except Exception as e:  # noqa: BLE001  一份配置坏了不连累别的
            got = [{"id": "error", "level": "建议", "title": "这份配置读不懂", "where": "", "now": repr(e)[:80],
                    "why": "自检出错，跳过了这份配置。", "fix": "看一眼 AstrBot 的配置文件是不是手改坏了。"}]
        for f in got:
            f["profile"] = str(name) if many else ""
            found.append(f)
    found.sort(key=lambda f: LEVELS.index(f["level"]) if f["level"] in LEVELS else 9)
    return {
        "findings": found,
        "profiles": [str(n) for n, _ in profiles],
        "rules": len(RULES),
        "conflicts": sum(1 for f in found if f["level"] == "冲突"),
        "suggests": sum(1 for f in found if f["level"] == "建议"),
        "tips": sum(1 for f in found if f["level"] == "提示"),
    }


def line(f):
    """日志里的一行：等级 + 哪份配置 + 标题（现在怎样）→ 为什么。改：哪里、怎么改"""
    head = f"{f['level']}" + (f"（配置文件「{f['profile']}」）" if f.get("profile") else "")
    return f"{head}：{f['title']}（现在：{f['now']}）—— {f['why']} 改：{f['where']}，{f['fix']}"


def summary(res):
    n = res.get("rules", len(RULES))
    c, s = res.get("conflicts", 0), res.get("suggests", 0)
    tips = res.get("tips")
    if tips is None:
        tips = sum(1 for f in res.get("findings") or [] if f.get("level") == "提示")
    many = len(res.get("profiles") or []) > 1
    head = f"查了 AstrBot 的 {n} 项设置" + (f"（{len(res['profiles'])} 份配置文件）" if many else "")
    tip = f"另有 {tips} 项提示（AstrBot 的出厂设置这类，知道一下就行）" if tips else ""
    if not c and not s:
        return head + "：没有跟活人感打架的" + (f"；{tip}" if tip else "")
    return (head + f"：{c} 项冲突、{s} 项建议" + (f"，{tip}" if tip else "")
            + "（只读，不替你改；面板「体检明细」能看，发「/活人感 体检」重新查）")


def report(res):
    """/活人感 自检 回的那段话"""
    lines = ["鱼力max · 活人感 自检（只读，不改 AstrBot 的配置）", summary(res)]
    for i, f in enumerate(res.get("findings") or [], 1):
        lines.append(
            f"{i}. 【{f['level']}】{f['title']}" + (f"（配置文件「{f['profile']}」）" if f.get("profile") else "")
        )
        lines.append(f"   现在：{f['now']}")
        lines.append(f"   为什么：{f['why']}")
        lines.append(f"   改：{f['where']}，{f['fix']}")
    return "\n".join(lines)


# ═══════════════════════════ B12 体检（统一做法三.2～三.6；v0.7.0 起照十.1 分四级）═══════════════════════════
# 一份结构三处用：面板（doctor 接口：状态块那句话 + 「体检明细」）、指令（/活人感 体检）、日志（加载时 / 平台加载好以后只写问题行）。
# 每一项是纯函数：输入是 main 收好的「事实」F（本插件配置、上面 check_all 查出来的 AstrBot 设置、能力、今天的计数…… ——
# 号码和名字都已经打过码，core 不认识 fishkit），输出三.2 的一条
#   {id, group, status, title, now, why, fix, where, ref, scope}（多给的 short / where_ui / profile 只给显示用）。
# status（十.1）：error 要处理（功能不工作 / 会出错 / 会漏出不该发的）· warn 建议（能用，但多花钱 / 会重复 / 被盖住，而且是你自己改出来的）·
#   info 提示（AstrBot 的出厂设置引起的、没另选便宜模型、已经自动停用了重叠的那块、AstrBot 太老缺接口 —— 知道一下就行，不亮状态条）·
#   ok 正常 · skip 查不了（灰，不算问题）。
# AstrBot 设置那几条：冲突 → error、建议 → warn、提示 → info（流式那条已经自动处理的算 ok）。
# 要处理 / 建议的项能对上 README「常见问题」的，带 faq: {q: 那一条的症状（一字不差）, a: 一两句怎么办}（core/doctor.faq_for）。
# 一句话状态、/活人感 第一行、聊天里的体检、开机日志：main.py 交给 fishkit 1.2.0 的 check_headline / check_status_line / check_chat /
# check_log（9 个插件同一套写法）；这里的 chat_text / log_lines / status_line 留给老的调用方和单测。
# 任何一项出错只把这一项变成 skip「这一项查不了：原因」，别的照常。
STATUSES = ("error", "warn", "info", "ok", "skip")  # 也是排序：要处理 → 建议 → 提示 → 正常 → 查不了（跟 fishkit.CHECK_LEVELS 一样）
STATUS_WORD = {"error": "要处理", "warn": "建议", "info": "提示", "ok": "正常", "skip": "查不了"}
LEVEL_STATUS = {"冲突": "error", "建议": "warn", "提示": "info"}
FIELDS = ("id", "group", "status", "title", "now", "why", "fix", "where", "ref", "scope")
G_COMMON, G_CAPS, G_MODEL, G_ASTR, G_ALIVE = "通用", "能力", "模型和花费", "AstrBot 设置", "活人感配置"
GROUPS = (G_COMMON, G_CAPS, G_MODEL, G_ASTR, G_ALIVE)
GROUP_MAX = 6  # 群里最多列几条（要处理在前），多的写「还有 N 条，去面板看」
PRIVATE_MAX = 40
CONNECT_GRACE = 180  # 开机这么多秒内 QQ 还没连上不算问题（NapCat 常常晚几秒才连）
NOTICE_NEW = 86400  # 开机不满一天还没收到过撤回 / 正在输入通知：只说「可能只是还没人撤回」（复核：不打 ⚠）
# 「去哪改」（v0.7.0 十一.1）：一律只写 ref，那句话由 fishkit 的 where_text 出（WHERE，见文件开头）：本插件配置
# 「插件卡片上的齿轮 →「还要调别的」选「接话和插话」→「中文名」（先打开这一组的「显示高级项」）」—— 最上面那组的高级项带 ADV_TAIL、
# 组里的细项带 GROUP_ADV_TAIL（跟 fishkit 一字不差，core/doctor 拿它们认「收起来的项」）
ADV_TAIL = "（先打开「显示高级项」）"
GROUP_ADV_TAIL = "（先打开这一组的「显示高级项」）"
SECTION_KEY = "show_section"
# 存档坏了 / 读不了：state.json 在 WebUI 外面（这一句写在 fix 里；ref 指「重载插件」）
STORE_WHERE = ("AstrBot 的 data 目录（桌面版在用户目录的 .astrbot 文件夹里，Docker 在容器里）→ plugin_data → "
               "astrbot_plugin_fatfish_alive → state.json")
# 跟北京时间一样的时区名：机器上没装 tzdata、认不出时按北京时间算，结果一样 → 只提示一句（跟群管说了算一样）
SAME_AS_BEIJING = ("asia/shanghai", "asia/chongqing", "asia/chungking", "asia/harbin", "prc", "asia/hong_kong", "asia/macau",
                   "asia/taipei", "asia/singapore", "utc+8", "utc+08:00", "北京时间")
# 活人感自己调模型的四种用途：(名字, 选模型那一项, 每天上限那一项, 到上限 / 停着 / 选的模型找不到时退回什么)
FEATS = {
    "judge": ("接话判断", "alive.judge_provider_id", "rhythm.judge_daily_max", "拿不准的一律当不是、不接"),
    "tail": ("话像没说完", "gather.tail_provider_id", "gather.tail_daily_max", "话像没说完时改成固定多等几秒"),
    "line": ("冷场 / 收尾", "rhythm.line_provider_id", "rhythm.lines_daily_max", "冷场试探 / 收尾话不说"),
    "rescue": ("空回救援", "guard.rescue_provider", "guard.rescue_daily_max", "空回不补调"),
}
FALLBACK_NAME = {  # 选的模型留空 / 找不到时这一路用什么（main 按配置算好给 fallback）
    "chat": "对话模型（往往最贵）",
    "decision_chat": "AstrBot 的决策模型（没配就用对话模型）",
    "decision_fixed": "AstrBot 的决策模型（没配就不问、固定多等）",
    "fixed": "不问模型、固定多等几秒（不花钱）",
    "judge": "接话判断选的那个模型",
    "decision_judge": "AstrBot 的决策模型，没答上再问接话判断选的那个模型",
}
FAMILY_NAME = {"aiguard": "认 AI", "groupadmin": "群管说了算", "catchup": "掉线补回", "court": "法庭", "memhyg": "记忆卫生",
               "promise": "说到做到", "seememe": "看图懂梗", "sticker": "表情包懂你"}
# 省 token 给的建议里只算提示的：峰谷价开着而没走 DeepSeek 官方接口（峰谷价本来就不乘，不碍事）、有模型没定价（价格不在配置页显示了，
# 不是你改出来的：花费只是按 DeepSeek 的价估）
INFO_ADVICE = ("budget.peak_unused", "budget.unpriced")
CAP_FIX = {  # 能力那几行：没有的时候怎么办（多半改不了，只是说清楚）
    "steering": "不用改：按最保守的处理",
    "history": "不用改：只是这个 AstrBot 版本的限制（话照样停）；在意就用 4.29.4",
    "tool_usage": "不用改：只是这个 AstrBot 版本拿不到（花费会偏少一点）",
    "plugin_error": "升级到 4.29.4 以后的版本",
    "persona": "不用改；冷场那句、补救那句会用默认人格",
    "no_stream": "把 AstrBot 的「流式输出」关掉",
    "tool_send": "升级到 4.29.4 以后的版本；模型用工具发的话照原样发",
    "rescue_send": "不用改：只是这个 AstrBot 版本的限制",
}
CAP_REF = {"plugin_error": "astrbot:update", "tool_send": "astrbot:update", "no_stream": "astrbot:provider_settings.streaming_response"}


def _cnt(n):
    """次数：一万以上写成「1.2万」（群里的回话会把 5 位以上的数字换成 #）"""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "?"
    if abs(n) >= 10000:
        return f"{n / 10000:.1f}".rstrip("0").rstrip(".") + "万"
    return str(n)


def _ago(sec):
    s = max(0, int(_num(sec, 0)))
    if s < 60:
        return f"{s} 秒"
    if s < 3600:
        return f"{s // 60} 分钟"
    if s < 2 * 86400:
        return f"{s // 3600} 小时"
    return f"{s // 86400} 天"


def _clean(desc):
    """配置说明 → 名字（去掉「（档位管）」；跟 core/conf.clean_desc 一样，core 文件之间不新加互相引用）"""
    return str(desc or "").replace("（档位管）", "").strip()


def _clip(s, n=24):
    s = str(s or "")
    return s if len(s) <= n else s[: n - 1] + "…"


def ck_item(id_, group, status, title, now="", why="", fix="", where="", ref="", scope="global", short="", **extra):
    """体检的一条（统一做法三.2）。short：一句话状态里「→」后面那截（不给就取 fix 的第一句）；where_ui：聊天里用的「去哪改」（不带键名）"""
    it = {
        "id": str(id_), "group": str(group), "status": status if status in STATUSES else "skip", "title": str(title or ""),
        "now": str(now or ""), "why": str(why or ""), "fix": str(fix or ""), "where": str(where or ""), "ref": str(ref or ""),
        "scope": str(scope or "global"),
    }
    if short:
        it["short"] = str(short)
    it.update(extra)
    return it


def _skip(id_, group, title, why="", short=""):
    return ck_item(id_, group, "skip", title, why=why)


def W(F, ref):
    """检查函数里用：ref → 这一版 AstrBot 的去哪改（F["astrbot"] 是版本；读不到 → 两版都写）"""
    return where_of(ref, (F or {}).get("schema"), str((F or {}).get("astrbot") or ""))


# （v0.7.0 十一.1）会话单独关了本插件 / AI（fishkit.session_allows 回的依据）→ 去哪改
SESSION_REF = {
    "whitelist": "astrbot:platform_settings.id_whitelist", "blacklist": "astrbot:platform_settings.id_blacklist",
    "disabled_plugins": "astrbot:session.plugins", "session_plugin_config": "astrbot:session.plugins",
    "plugin_set": "astrbot:plugin_set", "provider_settings.enable": "astrbot:session.llm",
    "session_service_config": "astrbot:session.enable",
}


def session_ref(how, why=""):
    """会话开关那一条的 ref：按关掉的依据指（白名单 → 访问控制；可用插件 → 配置文件 → 插件；会话里关的 → 会话那一页）"""
    h = str(how or "")
    if h == "session_service_config" and "AI" in str(why or ""):
        return "astrbot:session.llm"
    return SESSION_REF.get(h, "astrbot:session")


def _beijing(name):
    return str(name or "").strip().lower() in SAME_AS_BEIJING


# ───────── 通用（统一做法三.4）─────────
def _ck_version(F):
    ver, astr = str(F.get("version") or "?"), str(F.get("astrbot") or "")
    tested = tuple(F.get("tested") or ("4.29.4", "4.30.0"))
    if not astr:
        return _skip("core.version", G_COMMON, f"版本：活人感 v{ver}，认不出 AstrBot 的版本", "读不到 AstrBot 的版本号")
    now = f"活人感 v{ver} · AstrBot {astr}"
    if astr.startswith(tested):
        return ck_item("core.version", G_COMMON, "ok", f"版本：{now}（测过）", now=now)
    why = "没在这个版本上测过：多半能用，出了怪事先看日志里的 [活人感]。"
    if re.match(r"4\.29\.[0-3](?!\d)", astr):
        why += "4.29.4 以前没有 AstrBot 的决策模型：接话判断、话像没说完不先问它，直接用选的模型（判断没选就用对话模型，话像没说完没选就固定多等）。"
    # 没测过的版本只提示（十.1：用户装的是哪版 AstrBot 不是他配错了）
    return ck_item("core.version", G_COMMON, "info", f"AstrBot {astr} 没测过", now=now + "（测过 4.29.4、4.30.0-beta.2）",
                   why=why, fix="能升到 4.29.4（或者 4.30.0-beta.2）最稳；不升也行", ref="astrbot:update")


def _ck_platform(F):
    ps = F.get("platforms")
    if ps is None:
        return _skip("core.platform", G_COMMON, "QQ 连没连上：读不到 AstrBot 的平台列表")
    qq = [p for p in ps if str(p.get("name") or "") == "aiocqhttp"]
    if not qq:
        if F.get("boot"):
            return _skip("core.platform", G_COMMON, "QQ 连没连上：平台还没加载完（开机时插件比平台先加载，加载好会再查一次）")
        names = "、".join(sorted({str(p.get("name") or "?") for p in ps})) or "一个都没有"
        return ck_item("core.platform", G_COMMON, "warn", "没有 QQ（aiocqhttp）平台", now=f"平台：{names}",
                       why="撤回 / 算了叫停、私聊「正在输入」、回戳、群身份这些是按 QQ 做的，别的平台上用不上；"
                           "等他说完再回、群聊节奏、省 token、发出去前检查照常",
                       fix="用 QQ 的话，点「创建机器人」加一个 aiocqhttp（OneBot v11）、连上 NapCat", ref="astrbot:platforms",
                       short="加一个 QQ 机器人")
    conns = [p.get("connected") for p in qq]
    n = sum(int(c) for c in conns if isinstance(c, int) and not isinstance(c, bool))
    if n > 0:
        return ck_item("core.platform", G_COMMON, "ok", "QQ 已连上" + (f"（{n} 个号）" if n > 1 else ""))
    if all(c is None for c in conns):
        return ck_item("core.platform", G_COMMON, "ok", "有 QQ 平台（连没连上这个版本看不出来）")
    if _num(F.get("uptime"), 0) < CONNECT_GRACE:
        return ck_item("core.platform", G_COMMON, "ok", "QQ 平台在等 NapCat 连上（刚开机）")
    return ck_item("core.platform", G_COMMON, "warn", "QQ（aiocqhttp）没连上", now=f"{len(qq)} 个 QQ 平台，一个号都没连上",
                   why="NapCat 没连到 AstrBot：群里的消息收不到，回的也发不出去",
                   fix="看 aiocqhttp 那个机器人填的端口（默认 6199）和 token，跟 NapCat 网络配置里那个 WebSocket 客户端（反向 WebSocket）填的对不对得上",
                   ref="astrbot:platforms", short="看 NapCat 的反向 WebSocket")


def _ck_enabled(F):
    if F.get("enabled", True):
        return ck_item("core.enabled", G_COMMON, "ok", "总开关：开")
    return ck_item("core.enabled", G_COMMON, "warn", "总开关关着：活人感什么都不做", now="关",
                   why="等他说完再回、群聊节奏、省 token、发出去前检查、分段和引用全都不管（体检照样能查）", fix="要用就打开",
                   ref="plugin:alive.enabled")


def _ck_panel(F):
    """（复查 S8）面板接口：注册上了不出这一行；没有（老版本没有 astrbot.api.web / 注册出错）→ 提示一条（AstrBot 太老：不是用户改出来的）"""
    w = F.get("web")
    if not isinstance(w, dict) or w.get("ok", True):
        return None
    return ck_item("core.panel", G_COMMON, "info", "这个 AstrBot 上活人感面板打不开",
                   now=_clip(w.get("why") or "这一版 AstrBot 没有插件面板的接口", 60),
                   why="面板上的状态、体检明细、花了多少、导出排障信息都看不了（活人感照常干活）",
                   fix="升级 AstrBot 到 4.29.4 或以上；不升也行：状态发「/活人感」、体检发「/活人感 体检」、排障信息 AstrBot 管理员私聊发「/活人感 排障」",
                   ref="astrbot:update")


def _ck_sessions(F):
    s = F.get("sessions")
    if not isinstance(s, dict):
        return _skip("core.sessions", G_COMMON, "会话开关：这次没查")
    off, n = list(s.get("off") or []), int(_num(s.get("n"), 0))
    if not off:
        return ck_item("core.sessions", G_COMMON, "ok",
                       f"会话开关：最近有消息的 {n} 个会话都没单独关掉本插件 / AI" if n else "会话开关：还没有会话可查")
    if F.get("cross", True):
        shown = "、".join(f"{x.get('where')}（{x.get('why')}）" for x in off[:5]) + ("等" if len(off) > 5 else "")
    else:  # 群里：不列别的群
        shown = f"{len(off)} 个会话"
    # 提示（十.1）：多半是你自己关的，知道一下就行；这个群自己的那条见 here.session。去哪改按第一个的依据指
    return ck_item("core.sessions", G_COMMON, "info", f"会话开关：{len(off)} 个会话单独关了本插件 / AI", now=shown,
                   why="在 AstrBot 里按会话关的：那几个会话里活人感不工作，关了 AI 的整个不回",
                   fix="本来就想关就不用管；不是的话在那里打开", ref=session_ref(off[0].get("how"), off[0].get("why")))


def _ck_store(F):
    st = F.get("store")
    if not isinstance(st, dict):
        return _skip("core.store", G_COMMON, "存档：读不到状态")
    if st.get("readonly"):
        return ck_item("core.store", G_COMMON, "error", "存档读不了：这次运行不写盘", now=st.get("health") or "只读",
                       why="今天的计数、冷却、刹车记录、每天的上限这次运行都不落盘，重启就丢（读得了以后不会拿空的盖掉好存档）",
                       fix=f"关掉占着 state.json 的程序（杀毒 / 同步盘 / 备份软件；存档在 {STORE_WHERE}），再重载插件",
                       ref="card:reload", short="关掉占着存档的程序再重载")
    if st.get("health"):
        return ck_item("core.store", G_COMMON, "warn", "存档读坏过一次", now=st["health"],
                       why="坏的那份改了名留着，用的是最近的备份：备份之后的计数可能少了一点",
                       fix=f"不用改；老是这样就看看磁盘、杀毒软件（存档在 {STORE_WHERE}）")
    last = _num(st.get("saved_at"), 0)
    now = f"最近一次写盘：{_ago(_num(F.get('at'), 0) - last)}前" if last else "这次运行还没写过盘（没有要存的）"
    return ck_item("core.store", G_COMMON, "ok", "存档能读能写", now=now)


def _ck_tz(F):
    tz = F.get("tz")
    if not isinstance(tz, dict):
        return _skip("core.tz", G_COMMON, "时区：读不到")
    clock = str(tz.get("clock") or "北京时间")
    if tz.get("spans") and not tz.get("quiet_ok", True):
        from_astr = tz.get("quiet_from") == "astrbot"
        name = str(tz.get("quiet_name") or "")
        if _beijing(name):  # 认不出也是按北京时间算：结果一样（多半是机器上没装 tzdata）→ 提示
            return ck_item("core.tz", G_COMMON, "info", f"免打扰的时区「{_clip(name, 30)}」按北京时间算",
                           now="这台机器上没有时区数据（tzdata）", why="按北京时间算跟这个时区一样，免打扰不会错",
                           fix="不用改；要换别的时区之前先给 AstrBot 装上 tzdata（在「安装 Pip 库」里填 tzdata）", ref="astrbot:pip")
        # 时区跟 AstrBot 走的：指 AstrBot 的系统设置；「免打扰按哪个时区」是以前在插件配置里填的（v0.7.0 起不在配置页显示）：
        # fishkit 的那句话照实说「要改只能手改配置文件」（统一做法十一.1：体检不叫人去配置页上找不到的项）
        return ck_item("core.tz", G_COMMON, "warn", "免打扰的时区认不出：按北京时间算", now=f"「{_clip(name, 30)}」",
                       why="时区名写错了（比如 Asia/Beijing）或者 Windows 上没装 tzdata：免打扰可能差好几个小时",
                       fix="写成 Asia/Shanghai、UTC+8 这种（北京时间、UTC+8 不用装 tzdata）",
                       ref="astrbot:timezone" if from_astr else "plugin:alive.quiet_tz", short="时区写成 Asia/Shanghai 这种")
    note = str(tz.get("clock_note") or "")
    if note and "没配时区" not in note:
        m = re.search(r"时区「([^」]*)」", note)
        if (m and _beijing(m.group(1))) or "（没装 tzdata）" in note:
            # 十.1：时区数据没装（北京时间那几个名字认不出时按北京时间算，结果一样）→ 提示
            return ck_item("core.tz", G_COMMON, "info", "这台机器上没装时区数据（tzdata）", now=note,
                           why="本插件按北京时间算每天的计数、上限；AstrBot 给模型的「现在」可能是服务器时间",
                           fix="不用改；要换别的时区、或者服务器不在北京时间，给 AstrBot 装上 tzdata（在「安装 Pip 库」里填 tzdata）",
                           ref="astrbot:pip", refs=["astrbot:timezone"])
        return ck_item("core.tz", G_COMMON, "warn", "AstrBot 的时区有问题", now=note,
                       why="每天的计数、上限按这个时区分天；AstrBot 给模型的「现在」可能跟它对不上",
                       fix="AstrBot 的时区写成 Asia/Shanghai 这种（Windows 上先在「安装 Pip 库」里装 tzdata）",
                       ref="astrbot:timezone", refs=["astrbot:pip"])
    bits = [f"每天的计数按{clock}分天"]
    if tz.get("spans"):
        bits.append(f"免打扰按{tz.get('quiet_label') or clock}")
    return ck_item("core.tz", G_COMMON, "ok", "时区：" + "，".join(bits))


def _ck_yield(F):
    """跟同类插件一起装（十.1）：只列装了的；装了、自动停用了重叠的那块 → 提示；关了自动停用、却装着 → 建议。没装 → 不出这一行
    （「认得 N 个、装了 M 个」由 checkup 放进 report["peers"]）"""
    y = F.get("yield")
    if not isinstance(y, dict):
        return _skip("core.yield", G_COMMON, "跟同类插件一起装：查不了")
    found = list(y.get("found") or [])
    if not found:
        return None
    labels = "、".join(str(x.get("label")) for x in found[:5])
    if not y.get("auto", True):
        other = str((found[0] or {}).get("off") or "") if found else ""
        return ck_item("core.yield", G_COMMON, "warn", f"关了自动停用，可装着 {labels}", now=labels,
                       why="两边都在管同一件事：一句话可能回两遍、等两次",
                       fix="打开它；或者关掉对方那一块" + (f"（{other}）" if other else ""),
                       ref="plugin:compat.auto_yield", short="打开「检测到同类插件自动停用重叠的那块」")
    now = "；".join(f"{x.get('label')} → {x.get('text') or '停用了'}" for x in found[:5])
    force = next((str(x.get("force")) for x in found if x.get("force")), "")
    return ck_item("core.yield", G_COMMON, "info", f"跟同类插件一起装：装了 {labels}", now=now,
                   why="重叠的那一块交给它（账照记）",
                   fix="不用改；想两边都开：打开对应的「强制开」", ref=f"plugin:{force}" if force else "")


def _ck_family(F):
    fam = F.get("family")
    if fam is None:
        return None
    names = [FAMILY_NAME.get(k, k) for k in fam]
    now = "、".join(names) if names else "没装别的"
    tail = ""
    if F.get("skip_ai") and "aiguard" not in fam:
        tail = "（没装「认 AI」：别家 AI 认不出来，防两个机器人对聊只靠「连着接几轮」的上限）"
    return ck_item("core.family", G_COMMON, "ok", f"鱼力max 一起装的：{now}" + tail)


# ───────── 能力（统一做法三.4 #4 / 三.6：追加输入、正在回、报错识别、记录没改成、工具循环用量）─────────
def _ck_caps(F):
    """这一版 AstrBot 有没有某样接口：没有 = AstrBot 太老 / 版本限制，不是用户改出来的 → 提示（十.1）"""
    rows = F.get("caps_rows")
    if rows is None:
        return _skip("cap.rows", G_CAPS, "能力：开机没探到")
    st = F.get("stats") or {}
    out = []
    for r in rows:
        rid = str(r.get("id") or "")
        if not rid or rid == "astrbot":  # 版本那一行：通用里的 core.version 已经有了
            continue
        lack = r.get("level") == "warn"
        how = str(r.get("how") or "")
        # 4.30 改不了对话记录 / 拿不到工具循环前几次的用量：今天真碰上了才算（复核：只计数，不整段写回、不改 req.contexts）
        n = {"history": "hist_fix_fail", "tool_usage": "tool_usage_missing", "rescue_send": "rescue_direct"}.get(rid)
        if n and lack and not int(_num(st.get(n), 0)):
            lack = False
        out.append(ck_item(f"cap.{rid}", G_CAPS, "info" if lack else "ok", f"{r.get('name')}：{how}", now=how,
                           why="这个 AstrBot 版本拿不到这一样，活人感退回上面写的那一路" if lack else "",
                           fix=CAP_FIX.get(rid, "") if lack else "", ref=CAP_REF.get(rid, "") if lack else ""))
    return out


def _ck_busy(F):
    """「这个会话是不是正在回」怎么认（统一做法三.6：4.29 只并同一个人，正在回时不用拦；4.30 谁的话都并，要认得出）"""
    caps = F.get("caps")
    if not caps:
        return _skip("cap.busy", G_CAPS, "认「正在回」：开机没探到")
    hooks = caps.get("hooks") or {}
    steer = str(caps.get("steering") or "unknown")
    both = bool(hooks.get("on_agent_begin")) and bool(hooks.get("on_agent_done"))
    how = ("「开始回 / 回完」两个钩子记的 + 群聊节奏记的「正在回话」" if both
           else "只有群聊节奏记的「正在回话」（这个版本没有「开始回 / 回完」两个钩子）")
    if steer == "same_sender":
        return ck_item("cap.busy", G_CAPS, "ok", "认「正在回」：" + how, now="4.29 只并同一个人的话，正在回时也不用拦")
    if both:
        return ck_item("cap.busy", G_CAPS, "ok", "认「正在回」：" + how)
    return ck_item("cap.busy", G_CAPS, "info", "这个 AstrBot 上「正在回」只认得出一半", now=how,
                   why="这个版本正在回时谁的话都并进去：认不出私聊 / 别的插件发起的那一轮正在回，那几轮里免打扰照旧在等待那一步拦",
                   fix=CAP_FIX["steering"])


# ───────── 模型和花费（统一做法三.4 #5 #6、alive-ux-04、alive-budget-10）─────────
def _ck_model(feat):
    name, ref, _, back = FEATS[feat]

    def fn(F):
        m = (F.get("models") or {}).get(feat)
        if not isinstance(m, dict):
            return _skip(f"model.{feat}", G_MODEL, f"{name}：读不到用哪个模型")
        if not m.get("used"):
            return ck_item(f"model.{feat}", G_MODEL, "ok", f"{name}：没在用（{m.get('off_why') or '关着'}）", ref=f"plugin:{ref}")
        today = m.get("today") or {}
        pid, ex = str(m.get("pid") or ""), m.get("exists")
        fb = FALLBACK_NAME.get(str(m.get("fallback") or "chat"), "对话模型（往往最贵）")
        to_chat = str(m.get("fallback")) in ("chat", "decision_chat")
        via_dec = str(m.get("fallback") or "").startswith("decision")  # 留空时先问 AstrBot 的决策模型的那几路（冷场 / 收尾、空回救援不问）
        bad, now, why, fix = [], "", "", ""
        if pid and ex is False:
            bad.append("missing")
            now = f"选的「{_clip(pid)}」找不到了（删了 / 改了名？），现在退回：{fb}"
            why = f"AstrBot 里叫不动这个模型了：这一路改用{fb}"
            fix = "重新选一个（选个便宜的）"
        elif pid:
            now = f"用你选的「{_clip(pid)}」" + ("（这个版本查不了它还在不在）" if ex is None else "")
        else:
            chat_n, dec_n = int(_num(today.get("chat"), 0)), int(_num(today.get("decision"), 0))
            now = f"留空 → {fb}"
            cap = m.get("chat_cap")
            if cap is not None and to_chat:
                # （复查 S2）退到对话模型那一路：上限没改过时按更低的算（统一做法一.3）
                now += (f"；没另选模型时每天最多 {_cnt(int(_num(cap, 0)))} 次"
                        + ("（照你填的上限）" if m.get("cap_changed") else "（上限没改过：对话模型贵，按更低的算）"))
            if to_chat and not (dec_n and not chat_n):
                # 十.1：没另选便宜模型（退到对话模型）→ 提示；今天真用了对话模型的写上次数（v0.7.0：没用过也提示 —— 新手最该先做的一件；
                # 今天问的全是 AstrBot 的决策模型 = 配了、在用：不提示）
                bad.append("chat")
                if chat_n:
                    now += f"；今天 {_cnt(chat_n)} 次用的是对话模型"
                why = "对话模型往往最贵，还常常开着思考：做这种小判断又慢又贵"
                fix = "选一个便宜、不开思考的模型" + ("（也可以在 AstrBot 的「模型提供商 → 判断」里加一个，留空时先用它）" if via_dec else "")
            elif dec_n:
                now += f"；今天 {_cnt(dec_n)} 次问的是决策模型"
        think = int(_num(today.get("think"), 0))
        if think:
            bad.append("think")
            now += f"；今天 {_cnt(think)} 次回答里带着思考"
            why = (why + "；" if why else "") + "回答带思考的模型（推理模型、开着思考的 DeepSeek）答一次要多等好几秒、多花好几倍的 token"
            fix = fix or "换一个不开思考的模型，或者在那个模型的「自定义请求体参数」里关掉思考"
        if bad:
            title = {"missing": f"{name}：选的模型找不到了",
                     "chat": f"{name}没另选模型：" + ("会用对话模型" if str(m.get("fallback")) == "chat" else "没配判断模型时会用对话模型"),
                     "think": f"{name}的模型在思考"}[bad[0]]
            if bad[0] == "chat" and "think" in bad:
                title = f"{name}在用对话模型，还在思考"
            # 十.1：没另选便宜模型、退到对话模型（连它在思考也算）→ 提示；你选的模型找不到了 / 你选的模型在思考 → 建议
            status = "warn" if pid else "info"
            extra = ({"refs": ["astrbot:provider.custom_body"]} if "think" in bad
                     else {"refs": ["astrbot:providers.decision"]} if via_dec else {})
            if feat == "judge" and status == "info":
                extra["first"] = True  # 全新安装最该先做的一件：给接话判断选个便宜的模型（群里的体检也列出来）
            return ck_item(f"model.{feat}", G_MODEL, status, title, now=now, why=why, fix=fix, ref=f"plugin:{ref}",
                           short="选个便宜、不开思考的" if bad[0] != "missing" else "重新选一个", **extra)
        return ck_item(f"model.{feat}", G_MODEL, "ok", f"{name}：{now}", ref=f"plugin:{ref}")
    return fn


def _ck_spend(F):
    """今天额外调模型：连续失败先停了 → 建议（多半是模型 / 中转站出了问题）；只是到了每天上限 → 提示（照设定在走、第二天清零）"""
    sp = F.get("spend")
    if not isinstance(sp, dict):
        return _skip("spend.today", G_MODEL, "今天额外调模型：读不到账本")
    bits, trips, caps, tref, cref = [], [], [], "", ""
    for feat, (name, _, lim, back) in FEATS.items():
        s = sp.get(feat) or {}
        used, mx = int(_num(s.get("used"), 0)), int(_num(s.get("max"), 0))
        bits.append(f"{name} {_cnt(used)}/{_cnt(mx)}")
        if s.get("trip_hm"):
            trips.append(f"{name}连续失败 5 次，先停到 {s['trip_hm']}（这段时间{back}）")
            tref = tref or "plugin:" + FEATS[feat][1]
        elif mx > 0 and used >= mx:
            caps.append(f"{name}今天到上限了（{_cnt(used)}/{_cnt(mx)}）：{back}")
            cref = cref or "plugin:" + lim
    now = " · ".join(bits)
    if trips:
        return ck_item("spend.today", G_MODEL, "warn", "额外调模型连续失败，先停一会儿：" + "；".join(trips)[:80], now=now,
                       why="停着的那一路退回不调模型的老办法；连着失败多半是模型或者中转站出了问题",
                       fix=f"看看模型 / 中转站（日志里有失败的原因：{W(F, 'astrbot:logs')}），十分钟后自己再试；一直这样就换一个模型",
                       ref=tref, refs=["astrbot:logs"], short="看日志里为什么失败")
    if caps:
        return ck_item("spend.today", G_MODEL, "info", "今天额外调模型到上限了：" + "；".join(caps)[:80], now=now,
                       why="到上限的那一路退回不调模型的老办法（日志一天说一次）；按 AstrBot 的时区第二天清零",
                       fix="嫌少就调高上限", ref=cref)
    return ck_item("spend.today", G_MODEL, "ok", "今天额外调模型：" + now, now=now)


def _ck_advice(F):
    """省 token 给的几条建议（core/budget.Budget.advice，B11：没定价的模型、峰谷价开着却没走 DeepSeek 官方接口、命中率偏低）"""
    out = []
    for a in F.get("budget_advice") or []:
        if not isinstance(a, dict) or not a.get("id"):
            continue
        status = a.get("status") or "warn"
        if a["id"] in INFO_ADVICE:  # 不多花钱、也不是你改出来的：只提示
            status = "info"
        it = ck_item(a["id"], G_MODEL, status, a.get("title"), now=a.get("now"), why=a.get("why"),
                     fix=a.get("fix"), where=a.get("where") or "", ref=a.get("ref"), scope=a.get("scope") or "global")
        out.append(it)
    return out


# ───────── AstrBot 设置（统一做法三.5：上面的 RULES / check_all）─────────
def _ck_astr(F):
    a = F.get("astr")
    if not isinstance(a, dict):
        return _skip("astrbot.settings", G_ASTR, "AstrBot 设置：这次没查")
    if a.get("error"):
        return _skip("astrbot.settings", G_ASTR, "AstrBot 设置读不出来", why=_clip(a.get("error"), 60))
    profiles = list(a.get("profiles") or [])
    out = []
    for f in a.get("findings") or []:
        rid = str(f.get("id") or "")
        if rid not in RULES:  # 「这份配置读不懂」那种
            out.append(_skip(f"astrbot.{rid or 'error'}", G_ASTR, f"AstrBot 设置：{f.get('title') or '读不懂'}",
                             why=_clip(f.get("now"), 60)))
            continue
        prof = str(f.get("profile") or "")
        status = "ok" if f.get("handled") else LEVEL_STATUS.get(f.get("level"), "warn")
        r = RULES[rid]
        iid = f"astrbot.{rid}" + (f".{profiles.index(prof) + 1}" if prof and prof in profiles else "")
        extra = {"first": True} if rid == "empty_wait" and status == "info" else {}  # 全新安装最该先做的第二件（README 第 3 步也说了）
        out.append(ck_item(
            iid, G_ASTR, status, str(f.get("title") or r["title"]) + (f"（配置文件「{prof}」）" if prof else ""),
            now=f.get("now"), why=f.get("why"), fix=f.get("fix"), ref=r["ref"], profile=prof, **extra,
        ))
    if not [x for x in out if x["status"] in ("error", "warn")]:
        many = f"（{len(profiles)} 份配置文件）" if len(profiles) > 1 else ""
        out.append(ck_item("astrbot.settings", G_ASTR, "ok", f"AstrBot 设置：查了 {_cnt(a.get('rules') or len(RULES))} 项{many}，"
                                                             "没有跟活人感打架的"))
    return out


# ───────── 活人感自己的（统一做法二.3 / 三.6、alive-ux-04、alive-send-09）─────────
def _ck_preset(F):
    p = F.get("preset")
    if not isinstance(p, dict):
        return _skip("alive.preset", G_ALIVE, "档位：读不到")
    key, name, changed = str(p.get("key") or "custom"), str(p.get("name") or "自定义"), list(p.get("changed") or [])
    if key == "custom":
        return ck_item("alive.preset", G_ALIVE, "ok", "档位：自定义（档位管的 12 项都按你填的走）")
    if not changed:
        return ck_item("alive.preset", G_ALIVE, "ok", f"档位：{name}")
    names = "「" + "」「".join(str(c.get("name") or c.get("ref")) for c in changed[:4]) + "」" + ("等" if len(changed) > 4 else "")
    # 统一做法二.3 #3：档位不是「自定义」，可档位管的项里有跟默认值不一样的（= 他改过）→ 建议；用户填的值不改、不回写
    return ck_item("alive.preset", G_ALIVE, "warn", f"档位盖住了你改过的 {len(changed)} 项",
                   now=f"你改过{names}，但现在档位是「{name}」，" + ("这项不生效" if len(changed) == 1 else "这几项不生效"),
                   why="档位不是「自定义」时，档位管的 12 项一律按档位给的值走，你填的不看（也不会被改掉，换回「自定义」还是你填的）",
                   fix="要生效：把「档位」改成「自定义」；想用档位的值就不用管", ref="plugin:alive.preset", short="档位改成「自定义」")


def _ck_quiet(F):
    q = F.get("quiet")
    if not isinstance(q, dict):
        return _skip("alive.quiet", G_ALIVE, "免打扰：读不到")
    bad, spans = list(q.get("bad") or []), list(q.get("spans") or [])
    if bad:
        return ck_item("alive.quiet", G_ALIVE, "warn", f"免打扰时段有 {len(bad)} 段看不懂，跳过了",
                       now="、".join(f"「{_clip(x, 20)}」" for x in bad[:4]),
                       why="看不懂的那几段不算：那几个钟头照常说话", fix="一行一段，写成 01:00-07:00 这种（可以跨半夜：23:30-07:00）",
                       ref="plugin:alive.quiet_hours", short="写成 01:00-07:00 这种")
    if not spans:
        return ck_item("alive.quiet", G_ALIVE, "ok", "免打扰：没设")
    return ck_item("alive.quiet", G_ALIVE, "ok", f"免打扰：{'、'.join(spans[:4])}（{q.get('tz') or '北京时间'}）")


def _ck_groups(F):
    g = F.get("groups")
    if not isinstance(g, dict):
        return _skip("alive.groups", G_ALIVE, "只在这些群里用：读不到")
    listed = int(_num(g.get("listed"), 0))
    if g.get("off"):
        return ck_item("alive.groups", G_ALIVE, "ok", "群聊节奏没在干活（「只在这些群里用」不看）")
    if not listed:
        return ck_item("alive.groups", G_ALIVE, "ok", "群聊节奏：所有群都用（「只在这些群里用」没填）")
    outside, inside = list(g.get("outside") or []), int(_num(g.get("inside"), 0))
    if not outside:
        return ck_item("alive.groups", G_ALIVE, "ok", f"群聊节奏：只在名单里的 {listed} 个群用")
    if F.get("cross", True):
        shown = "、".join(f"{x.get('g')}（{_cnt(x.get('n'))} 条）" for x in outside[:5]) + ("等" if len(outside) > 5 else "")
    else:  # 群里：不列别的群
        shown = f"{len(outside)} 个群"
    if not inside:  # 名单里的一个都没消息、名单外的倒有：多半是群号填错了
        return ck_item("alive.groups", G_ALIVE, "warn", "「只在这些群里用」里的群最近都没消息，名单外的倒有",
                       now=f"名单 {listed} 个群；最近有消息、不在名单里的：{shown}",
                       why="多半是群号填错了：群聊节奏（接话、在线一阵、冷场 / 收尾）在你想用的群里不工作",
                       fix="核对一下群号（在那个群里给它发 /sid：「Session ID」那串数字就是；开了「隔离对话」看最后一行「The group's ID」）；本来就不想在这些群里用就不用管",
                       ref="plugin:rhythm.groups", short="核对群号")
    return ck_item("alive.groups", G_ALIVE, "ok", f"群聊节奏：只在名单里的 {listed} 个群用；名单外还有 {len(outside)} 个群最近有消息",
                   now=shown, why="名单外的群里群聊节奏不接话、不主动说（被 @ 照回）", fix="要在这些群里也用，把群号加进名单",
                   ref="plugin:rhythm.groups")


def _ck_send(F):
    """分段和引用每样开着没、在不在管：开着却没在管 → 建议；没在管只因为自动交给了 AstrBot / 同类插件（AstrBot 的分段回复开着、
    装了分段插件）→ 提示（十.1：已经自动停用了重叠的那块）"""
    rows = F.get("send")
    if rows is None:
        return _skip("alive.send", G_ALIVE, "分段和引用：读不到")
    on = [r for r in rows if r.get("on")]
    if not on:
        return ck_item("alive.send", G_ALIVE, "ok", "分段和引用：自己分段、打字节奏、刹车、叫停、引用都关着")
    dead = [r for r in on if not r.get("live")]
    now = "；".join(f"{r.get('name')} · " + ("在管" if r.get("live") else f"没在管：{r.get('why') or '?'}") for r in on)
    if dead:
        d0 = next((r for r in dead if not r.get("yielded")), dead[0])
        status = "info" if all(r.get("yielded") for r in dead) else "warn"
        return ck_item("alive.send", G_ALIVE, status, f"分段和引用：开着的 {len(on)} 样里 {len(dead)} 样没在管", now=now,
                       why=("交给了 AstrBot / 同类插件：两边都开时活人感自动停用自己的这几样" if status == "info"
                            else "开着却没在管的那几样等于没开（多半是 AstrBot 的设置或者别的插件把它吃掉了，见各自那一条）"),
                       fix=str(d0.get("fix") or "看上面写的原因"), ref=str(d0.get("ref") or ""))
    return ck_item("alive.send", G_ALIVE, "ok", f"分段和引用：开着的 {len(on)} 样都在管", now=now)


def _ck_notices(F):
    n = F.get("notices")
    if not isinstance(n, dict) or not n.get("qq"):
        return None  # 没有 QQ 平台：上面 core.platform 已经说了
    at, up = _num(F.get("at"), 0), _num(n.get("uptime"), 0)
    bits = []
    for k, label in (("recall", "撤回"), ("typing", "私聊「正在输入」")):
        t = _num(n.get(k), 0)
        if t:
            bits.append(f"{label}：最近一次 {_ago(at - t)}前")
        elif up < NOTICE_NEW:
            bits.append(f"{label}：还没收到过（开机才 {_ago(up)}，可能只是还没人撤回 / 打字）")
        else:
            bits.append(f"{label}：开机 {_ago(up)}还没收到过")
    # 复核：群里本来就常常没人撤回，「很久没收到」不打 ⚠，只给一行信息
    return ck_item("alive.notices", G_ALIVE, "ok", "QQ 通知：" + "；".join(bits),
                   why="撤回 / 算了叫停、私聊多等他打完字，靠的是 NapCat 发来的这两种通知；一直收不到就看 NapCat 有没有开通知上报")


def _ck_late(F):
    """（复查 S20）等他说完再回「排着队时他又补一句」：装了会在叫模型前后拦消息的插件时不接走（不然后来那条被拦下就两条都没回）。
    事实 F["late"] = gather.late_state()：{on, risk: [插件名], works}；没给 / 没开 / 真在管 → 不列"""
    s = F.get("late")
    if not isinstance(s, dict) or not s.get("on") or not s.get("risk"):
        return None
    names = [str(x) for x in s.get("risk") or []]
    shown = "、".join(names[:3]) + (f" 等 {len(names)} 个" if len(names) > 3 else "")
    return ck_item("alive.late", G_ALIVE, "ok", "等他说完再回「排队时他又补一句」：这几轮不并、各回各的",
                   now=f"装了 {shown}：它们在叫模型前后还会拦消息",
                   why="排着的那一轮并给他后来那条以后自己就不回了；后来那条要是又被这些插件拦下，两条都没人回 —— 所以不并（最坏回两遍）",
                   fix="不用管：最坏同一件事回两遍，不会漏回", ref="plugin:gather.late_merge")


def _ck_here(F):
    """群里发的体检：这个群自己的几样（scope = group:群#…）"""
    h = F.get("here")
    if not isinstance(h, dict) or not h.get("g"):
        return None
    scope = f"group:{h['g']}"
    out = []
    if h.get("blocked"):
        out.append(ck_item("here.session", G_ALIVE, "warn", f"这个群：{h['blocked']}", scope=scope,
                           why="在 AstrBot 里给这个会话关掉的，活人感在这个群不工作（关了 AI 的整个不回）",
                           fix="本来就想关就不用管；不是的话在那里打开", ref=session_ref(h.get("how"), h.get("blocked"))))
    if h.get("rhythm_listed") and not h.get("rhythm_in"):
        out.append(ck_item("here.rhythm", G_ALIVE, "warn", "这个群不在「只在这些群里用」里：群聊节奏在这儿不工作", scope=scope,
                           why="名单外的群里不接话、不在线一阵、不冷场试探 / 收尾（被 @ 照回）", fix="要在这个群用，把群号加进去",
                           ref="plugin:rhythm.groups"))
    if h.get("gather_skip"):
        out.append(ck_item("here.gather", G_ALIVE, "warn", "这个群在「这些群不等他说完」里：等他说完再回在这儿不工作", scope=scope,
                           why="连着发几条会一条一条回", fix="要等就把这个群从名单里拿掉", ref="plugin:gather.skip_groups"))
    if not out:
        out.append(ck_item("here.ok", G_ALIVE, "ok", f"这个群（{h['g']}）：没单独关、不在排除名单里", scope=scope))
    return out


def _ck_temp(F):
    """（v0.7.0「这一阵」）面板设了临时设置（先别主动说话 / 临时档位 / 临时免打扰，到点自己恢复）→ 一条提示：有人查「怎么不说话了」
    能在体检里找到原因；提示不亮状态条，全新安装（没有临时设置）不出这一条"""
    t = F.get("temp")
    if not isinstance(t, dict) or not int(_num(t.get("n"), 0)):
        return None
    return ck_item("alive.temp", G_ALIVE, "info", "这一阵有临时设置（到点自己恢复）", now=_clip(t.get("text"), 120),
                   why="面板「这一阵」里设的，盖在配置上面：到点前按它走（先别主动说话、免打扰只会更安静；临时「话多」盖不过免打扰和群管说了算）",
                   fix="不想等到点：在面板最上面「这一阵」里点「撤销」", ref="panel:")


CHECKS = (  # (id, 分组, 纯函数)：顺序就是同一个状态里的显示顺序
    ("core.version", G_COMMON, _ck_version),
    ("core.platform", G_COMMON, _ck_platform),
    ("core.enabled", G_COMMON, _ck_enabled),
    ("core.panel", G_COMMON, _ck_panel),
    ("core.sessions", G_COMMON, _ck_sessions),
    ("core.store", G_COMMON, _ck_store),
    ("core.tz", G_COMMON, _ck_tz),
    ("core.yield", G_COMMON, _ck_yield),
    ("core.family", G_COMMON, _ck_family),
    ("cap.rows", G_CAPS, _ck_caps),
    ("cap.busy", G_CAPS, _ck_busy),
    ("model.judge", G_MODEL, _ck_model("judge")),
    ("model.tail", G_MODEL, _ck_model("tail")),
    ("model.line", G_MODEL, _ck_model("line")),
    ("model.rescue", G_MODEL, _ck_model("rescue")),
    ("spend.today", G_MODEL, _ck_spend),
    ("budget.advice", G_MODEL, _ck_advice),
    ("astrbot.settings", G_ASTR, _ck_astr),
    ("alive.preset", G_ALIVE, _ck_preset),
    ("alive.quiet", G_ALIVE, _ck_quiet),
    ("alive.groups", G_ALIVE, _ck_groups),
    ("alive.send", G_ALIVE, _ck_send),
    ("alive.notices", G_ALIVE, _ck_notices),
    ("alive.late", G_ALIVE, _ck_late),
    ("alive.temp", G_ALIVE, _ck_temp),
    ("here", G_ALIVE, _ck_here),
)

# 体检项 → README「常见问题」那一行（core/doctor.FAQ 的 id）：要处理 / 建议的项下面带上它（十.1 / 十.2）。
# 按 id 前缀配：先看整个 id，再看去掉最后一段的（astrbot.active_reply.2 → astrbot.active_reply）
FAQ_OF = {
    "core.enabled": "dead", "core.platform": "dead", "core.store": "no_reply", "core.tz": "night", "core.yield": "double",
    "core.sessions": "dead",
    "model.judge": "cost", "model.tail": "slow", "model.line": "cost", "model.rescue": "cost", "spend.today": "no_reply",
    "budget.cache_low": "cost", "budget.unpriced": "cost",
    "alive.preset": "noisy", "alive.quiet": "night", "alive.groups": "silent", "alive.send": "cut",
    "here.session": "dead", "here.rhythm": "silent", "here.gather": "one_by_one",
    "astrbot.active_reply": "double", "astrbot.streaming": "leak", "astrbot.display_reasoning": "leak",
    "astrbot.unique_session": "quote", "astrbot.empty_wait": "double", "astrbot.wake_empty": "noisy",
    "astrbot.provider_wake": "no_reply", "astrbot.at_all": "noisy", "astrbot.icl_many": "cost", "astrbot.icl_off": "silent",
    "astrbot.mention": "quote", "astrbot.quote_raw": "quote", "astrbot.quote_noop": "quote", "astrbot.seg_off": "cut",
    "astrbot.seg_slow": "slow", "astrbot.seg_both": "cut", "astrbot.split_tts": "cut", "astrbot.split_t2i": "cut",
    "astrbot.split_prefix": "cut", "astrbot.tool_status": "leak", "astrbot.buffer_off": "double",
    "astrbot.third_party": "one_by_one", "astrbot.image_caption": "cost", "astrbot.compress_llm": "cost",
    "astrbot.admin_qq": "no_reply", "astrbot.t2i_long": "cut", "astrbot.tts_on": "quote",
}


def faq_id(it):
    """这一项对应 README「常见问题」哪一行（doctor.FAQ 的 id）；对不上 → \"\""""
    iid = str((it or {}).get("id") or "")
    while iid:
        if iid in FAQ_OF:
            return FAQ_OF[iid]
        if "." not in iid:
            break
        iid = iid.rsplit(".", 1)[0]
    return ""


def peers_of(F):
    """面板体检明细最后那行「同类插件：认得 N 个，现在装了 M 个」→ {"known": [名字], "installed": [名字]}；读不到 → None。
    认得的名单由 main.py 放进事实 F["peers_known"]（core/compat.KNOWN 的那些），装了的看 F["yield"]["found"]"""
    known = F.get("peers_known")
    y = F.get("yield")
    if not isinstance(known, (list, tuple)) or not isinstance(y, dict):
        return None
    got = {str(x.get("label")) for x in (y.get("found") or []) if isinstance(x, dict)}
    known = [str(x) for x in known]
    return {"known": known, "installed": [x for x in known if x in got] + sorted(got - set(known))}


def _finish(it, schema, faq=None, astrbot=""):
    """（v0.7.0 十一.1）有 ref 的一律按 ref 现算「去哪改」（fishkit 的位置表：本插件配置的中文名一字不差、先开哪个开关写清；
    AstrBot 的设置写这一版 WebUI 上真有的点法）；没 ref 的照原样。where_ui 留着给老的调用方（跟 where 一样）。
    要处理 / 建议的项带上 README「常见问题」里对应的那一行（faq：{fid: {q, a}}）"""
    ref = str(it.get("ref") or "")
    if ref:
        it["where"] = where_of(ref, schema, astrbot) or it.get("where") or ""
    it["where_ui"] = it.get("where") or ""
    if faq and it.get("status") in ("error", "warn"):
        q = faq.get(faq_id(it))
        if q:
            it["faq"] = dict(q)
    return it


def checkup(F, checks=None):
    """事实 F → 体检的整份结构（统一做法三.2 + 十.1）：{plugin, name, version, astrbot, at, summary, items, here, peers}。
    一项出错 → 这一项变成 skip「这一项查不了：原因」，别的照常。items 按 要处理 → 建议 → 提示 → 正常 → 查不了 排（同一个状态里按 CHECKS 的顺序）。
    F["faq"]：{doctor.FAQ 的 id: {q, a}}（main.py 给；要处理 / 建议的项按 FAQ_OF 带上）"""
    F = dict(F or {})
    schema = F.get("schema") or {}
    faq = F.get("faq") if isinstance(F.get("faq"), dict) else None
    items = []
    for cid, group, fn in (checks or CHECKS):
        try:
            got = fn(F)
        except Exception as e:  # noqa: BLE001  一项出错不连累别的
            got = _skip(cid, group, f"这一项查不了：{type(e).__name__}", why="体检这一项自己出错了（只读，不影响活人感干活）")
        if not got:
            continue
        for it in got if isinstance(got, list) else [got]:
            if isinstance(it, dict):
                items.append(_finish(it, schema, faq, str(F.get("astrbot") or "")))
    items.sort(key=lambda x: STATUSES.index(x["status"]))
    rep = {
        "plugin": str(F.get("plugin") or ""),
        "name": str(F.get("name") or ""),
        "version": "v" + str(F.get("version") or "?").lstrip("v"),
        "astrbot": str(F.get("astrbot") or ""),
        "at": int(_num(F.get("at"), 0)),
        "summary": {s: sum(1 for x in items if x["status"] == s) for s in STATUSES},
        "items": items,
        "here": str(((F.get("here") or {}).get("g")) or "") if isinstance(F.get("here"), dict) else "",
    }
    try:
        pe = peers_of(F)
    except Exception:  # noqa: BLE001  同类插件读不出：不写这一行
        pe = None
    if pe is not None:
        rep["peers"] = pe
    return rep


def view(res, here="", profile=None):
    """群里看的那一份：只留全局的和这个群的（scope = global / group:群#…）；AstrBot 设置有几份配置文件时只留这个群用的那份。
    profile=None：不按配置文件筛（私聊 / 面板）"""
    res = dict(res or {})
    keep = {"global", f"group:{here}"} if here else None
    items = []
    for it in res.get("items") or []:
        if keep is not None and it.get("scope", "global") not in keep:
            continue
        if profile is not None and it.get("group") == G_ASTR and it.get("profile") and it.get("profile") != profile:
            continue
        items.append(it)
    res["items"] = items
    res["summary"] = {s: sum(1 for x in items if x["status"] == s) for s in STATUSES}
    res["here"] = here
    return res


def summary_text(res):
    """「有 1 件事要处理、2 条建议」/「正常」（后面跟「另有 3 条提示、9 项正常」；查不了的另写）—— 跟 fishkit.check_chat 第一行同一个说法"""
    s = (res or {}).get("summary") or {}
    e, w, i, o, k = (int(_num(s.get(x), 0)) for x in ("error", "warn", "info", "ok", "skip"))
    if e:
        head = f"有 {e} 件事要处理" + (f"、{w} 条建议" if w else "")
    elif w:
        head = f"有 {w} 条建议"
    else:
        head = "正常"
    rest = "、".join(x for x in (f"{i} 条提示" if i else "", f"{o} 项正常" if o else "", f"{k} 项查不了" if k else "") if x)
    return head + (f"（另有 {rest}）" if rest else "")


def status_line(res, cmd="/活人感 体检"):
    """/活人感 第一行后面那一截：「体检：正常」/「体检：有 1 件事要处理、2 条建议（发 /活人感 体检 看）」（提示不算进去）"""
    if not res:
        return f"体检：还没查（发 {cmd}）"
    s = res.get("summary") or {}
    e, w = int(_num(s.get("error"), 0)), int(_num(s.get("warn"), 0))
    if not e and not w:
        return "体检：正常"
    head = f"有 {e} 件事要处理" + (f"、{w} 条建议" if w else "") if e else f"有 {w} 条建议"
    return f"体检：{head}（发 {cmd} 看）"


def ck_line(it):
    """日志里的一行：级别 + 标题（现在怎样）—— 影响 改：去哪、怎么改"""
    head = f"{STATUS_WORD.get(it.get('status'), '?')}：{it.get('title')}"
    now = it.get("now")
    if now and now not in str(it.get("title")):
        head += f"（现在：{now}）"
    tail = ""
    if it.get("why"):
        tail += f" —— {it['why']}"
    if it.get("where") or it.get("fix"):
        tail += " 改：" + "，".join(x for x in (it.get("where"), it.get("fix")) if x)
    return head + tail
