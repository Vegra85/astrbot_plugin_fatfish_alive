# -*- coding: utf-8 -*-
"""「哪里不对 → 改哪项」对照表（v0.5.0）—— 面板「哪里不对」标签页就是这张表；README 那一节照抄。
为什么放成数据：面板、README、单测看的是同一份，单测对一遍「提到的配置项真的存在、中文名对得上」，
改了配置项名字忘了改这里，单测就会没过。

fix 里每一项：(配置项, 怎么改)。配置项两种写法：
  「分组.键」= 活人感自己的配置（中文名从 _conf_schema.json 的说明里拿）；
  「astrbot:自检的项」= AstrBot 自己的设置（位置照自检那一项写的，见 core/selfcheck.py 的 RULES）。
配置分层（B2）以后配置页默认只露出档位 / 总开关 / 免打扰时段：指向别的项时「怎么改」带上 ADV（单测按 WebUI 的显示规则算哪些是收起来的）。
（B12）跟体检（core/selfcheck.checkup）并着用：体检查出来的新毛病（工具调用状态 / 中间那句、第三方执行器、悄悄花钱的 AstrBot 设置、
判断模型在思考、群里突然都不回）并进已有的那几行（表限 10～13 条），「先看什么」写上发「/活人感 体检」；新引用的 astrbot: 项都是
selfcheck.RULES 里的 id。README「哪里不对 → 改哪项」那张表照这里重新生成。"""

from .conf import clean_desc

# 指向档位管的项时，「怎么改」里都得带这句：档位不是「自定义」时那几项不看，照做也白改（单测会对）
PRESET_FIRST = "先把「档位」改成「自定义」"
# 指向配置页默认收起来的项时（新手只看得见档位 / 总开关 / 免打扰时段，其余都在「高级」里），「怎么改」里都得带这句（单测会对）：
# 最上面那组的「显示全部分组和高级项」管各分组和时区那几项；攒一攒 / 群聊节奏 / 省 token 的细项再看那一组最下面的「显示这一组的高级项」
ADV_FIRST = "先打开「显示高级项」"
ADV = f"（看不到就{ADV_FIRST}）"

FAQ = [
    {
        # （v0.6.0 文档）README 模板要「常见问题」第一行固定是「装了没反应」：放在这份数据里，面板「哪里不对」、README 同一份（第 13 条）
        "id": "dead",
        "symptom": "装了没反应",
        "look": "发「/活人感 体检」：总开关、QQ 连没连上（只支持 aiocqhttp / NapCat）、AstrBot「会话管理」里有没有把这个会话的活人感关掉、"
                "是不是在让路（装了同类插件）、执行器是不是第三方的；面板总览：今天收到几条、攒一攒合并了几次、群聊节奏今天接话几次、「让路情况」。"
                "当场试：私聊连发两三条，看是不是只回一次；群里 @ 它、等它回了，不 @ 接着问一句「你刚才说的是啥意思？」，看接不接",
        "fix": [
            ("alive.enabled", "确认开着"),
            ("compat.auto_yield", "体检或面板说在让路（装了同类插件）：要用活人感的那块，在「兼容」组打开对应的「强制开…」，或者关掉那个插件的同类功能" + ADV),
            ("astrbot:third_party", "用的是 Dify / Coze / 百炼 / DeerFlow 的话攒一攒、免打扰、省 token 的拦截都不工作：要用就换回 AstrBot 自己的执行器"),
        ],
    },
    {
        "id": "noisy",
        "symptom": "群里太吵 / 插嘴太多",
        "look": "面板「群聊节奏」：今天接话、挑着接各几次，「最近的接话判断」里接的都是什么；面板「体检」：AstrBot 自带的「主动回复」开没开",
        "fix": [
            ("alive.preset", "改成「安静」"),
            ("rhythm.reply_prob", "还嫌多：先把「档位」改成「自定义」，再把这项调低，比如 0.1" + ADV),
            ("rhythm.yes_score", "先把「档位」改成「自定义」，再调高（比如 5）：没 @ 时要更明显才接" + ADV),
            ("rhythm.rhythm_enable", "不想要「说上话以后跟着聊一阵」就关掉" + ADV),
            # （B8）几分钟里连着刷好几句 / 跟着复读 / 答没人答的求助：新症状并进这一行（表限 10～13 条）
            ("rhythm.burst_max", "几分钟里连着说好几句：调小（被 @、私聊不算）" + ADV),
            ("rhythm.repeat_follow", "不想它跟着复读就选「关」（「跟着档位」只在话多档跟）" + ADV),
            ("rhythm.lurk_help", "不想它答没人答的求助就选「关」（「跟着档位」只在话多档开）" + ADV),
            ("astrbot:active_reply", "开着就关掉（它跟群聊节奏抢着回）"),
            ("astrbot:empty_wait", "开着就关掉（有人只 @ 它一下，60 秒里这个群谁说话都被当成在 @ 它）"),
        ],
    },
    {
        "id": "silent",
        "symptom": "群里太安静 / 没 @ 就不说话",
        "look": "面板总览：群聊节奏是不是在让路（装了同类插件）、现在是不是在免打扰；面板「群聊节奏」：最近的接话判断是不是都「分不够」；"
                "在那个群里发「/活人感 体检」：这个群在不在「只在这些群里用」里、是不是单独关了",
        "fix": [
            ("alive.preset", "改成「话多」"),
            ("rhythm.enable", "确认开着" + ADV),
            ("rhythm.groups", "填了群号的话，确认这个群在里面" + ADV),
            ("rhythm.yes_score", "先把「档位」改成「自定义」，再调低，比如 3" + ADV),
            ("alive.quiet_hours", "看现在是不是在免打扰时段"),
        ],
    },
    {
        "id": "slow",
        "symptom": "回得太慢",
        # （B9 alive-gather-08）面板「最近几轮」多了「为什么等」（只等了一条的也记，等得久 / 有额外等待才记）
        "look": "面板「攒一攒」：最近几轮「等了几秒、为什么等」、今天平均等几秒；日志里的 [攒一攒]（为什么等、尾巴含糊问了模型、他还在输入）",
        "fix": [
            ("gather.base_sec", "先把「档位」改成「自定义」，再调小；或者直接换「话多」档：1.5 秒" + ADV),
            ("gather.tail_vague", "嫌「尾巴含糊多看一眼」慢就关掉" + ADV),
            ("gather.tail_preview", "嫌「问你个事」这种开场白多等慢就关掉" + ADV),
            ("gather.typing_wait", "私聊里嫌等他打完字慢就关掉" + ADV),
            ("gather.typing_hold_sec", "私聊里他一直显示在输入时最多等这么久：调小" + ADV),
            # （B12 alive-budget-08 / -10）判断 / 尾巴含糊的模型在思考（体检看实际返回认的，不只看名字）：答一次多等好几秒
            ("gather.tail_provider_id", "体检说尾巴含糊的模型「在思考」：换一个不开思考的" + ADV),
            ("send.typing_human", "开着打字节奏的话，关掉或者调高下一项" + ADV),
            ("send.typing_cps", "调高" + ADV),
        ],
    },
    {
        "id": "one_by_one",
        "symptom": "连着发几条，它一条一条回",
        "look": "面板总览：攒一攒是不是在工作、是不是在让路（装了消息防抖类插件；群里、私聊分开写）；发「/活人感 体检」：执行器是不是第三方的。"
                "一句回话分成几条发出来不是这个问题（那是分段：看「话说到一半停了 / 分段不对」那一行）",
        "fix": [
            ("gather.enable", "确认开着" + ADV),
            ("gather.private", "私聊连发的：确认开着" + ADV),
            ("gather.group", "群里连发的：确认开着" + ADV),
            ("gather.skip_groups", "这个群不能在里面" + ADV),
            ("compat.force_gather", "在让路、又想用攒一攒就打开，或者关掉那个插件的防抖" + ADV),
            # （B12 alive-gather-06）Dify / Coze 这类第三方执行器不走「要叫模型之前」那一步：攒一攒、免打扰、省 token 的拦截都不工作
            ("astrbot:third_party", "用的是 Dify / Coze / 百炼 / DeerFlow 的话攒一攒不工作：要用就换回 AstrBot 自己的执行器"),
        ],
    },
    {
        "id": "no_reply",
        # （B12）「群里突然都不回了」并进这一行：多半是模型那边报错（Key 失效 / 余额不足 / 限流），兜底把报错拦下了 → 面板「兜底」看类别
        # （B13 alive-ux-02）先指去面板总览「最近没回的 @ / 私聊」：每条写了卡在哪一关
        "symptom": "被 @ 了不回 / 群里突然都不回了",
        "look": "面板总览「最近没回的 @ / 私聊」：每条写了卡在哪一关（攒一攒 / 免打扰 / 省 token / 兜底 / 发消息）；"
                "面板总览「兜底（今天）」：今天拦下的报错是哪一类（Key 无效 / 余额不足 / 限流……）；发「/活人感 体检」：QQ 连没连上、会话开关、模型找不找得到；"
                "日志里那条后面有没有 [省token]「这次不回」、[兜底]、免打扰",
        "fix": [
            ("budget.never_skip_sought", "确认开着：有人找它就一定回" + ADV),
            ("alive.quiet_at_too", "免打扰时也想回 @ 就关掉" + ADV),
            ("guard.notify_admin", "想在 Key 失效、余额不足时收到私信：打开（「管理员 ID」里要有你的 QQ 号）" + ADV),
            ("astrbot:provider_wake", "填了就清空（消息开头没这个前缀，AstrBot 不叫模型）"),
        ],
    },
    {
        "id": "cost",
        "symptom": "花钱太快",
        # （B11）钱花在哪（主回复 / 活人感自己）、按天 / 本月、缓存命中率、按群按人、用到的模型按什么价：并进这一行（表限 10～13 条）
        "look": "面板「省 token」：最近 24 小时花了多少、钱花在哪（主回复 / 活人感自己）、缓存命中率、哪个群 / 谁花得最多、你的模型按什么价算的；"
                "面板「体检」：群聊上下文一次带多少条；发「/活人感 体检」：判断 / 尾巴在用哪个模型、在不在思考，AstrBot 里悄悄花钱的设置",
        "fix": [
            ("alive.preset", "改成「安静」（也更省）"),
            ("budget.half_usd", "先把「档位」改成「自定义」，再调低" + ADV),
            ("budget.floor", "先把「档位」改成「自定义」，再调低" + ADV),
            ("budget.model_prices", "你的模型没定价（按 DeepSeek 的默认价算）或者价不对：在这里填一行" + ADV),
            ("budget.price_miss", "没对上价格表的模型都按这三个价算：用的不是 DeepSeek、又不想一个个填，就改成你的模型的价" + ADV),
            ("budget.group_daily_usd", "一个群特别能花：设个每日上限（只压它自己接话 / 插话 / 冒泡，有人找它照回）" + ADV),
            # （B12 alive-budget-10 / -08）判断用的是对话模型 / 带思考的模型；AstrBot 里悄悄花钱的两样
            ("rhythm.judge_provider_id", "体检说判断「在用对话模型」或者「在思考」：选一个便宜、不开思考的" + ADV),
            ("astrbot:icl_many", "调到 50～100"),
            ("astrbot:image_caption", "开着的话群里每张图都多调一次模型（活人感和 AstrBot 的统计都记不到）：用不着就关掉"),
            ("astrbot:compress_llm", "留空 = 拿对话模型压缩对话记录：选一个便宜的"),
        ],
    },
    {
        "id": "bot_loop",
        "symptom": "跟别的机器人聊个没完",
        "look": "面板「群聊节奏」→ 各个群：「连着接了几轮」",
        "fix": [
            ("rhythm.max_turns", "先把「档位」改成「自定义」，再调小；或者直接换「安静」档：3 轮" + ADV),
            ("rhythm.skip_ai", "打开，再装「鱼力max · 认 AI」：它认出来的别家 AI 不接话" + ADV),
        ],
    },
    {
        "id": "leak",
        # （B12 alive-send-09 / alive-guard-12）「调用工具: xxx」那句也并进这一行
        "symptom": "报错、[[不说]]、英文草稿、思考过程或者「调用工具」发到群里了",
        "look": "日志里的 [兜底]；面板「体检」：流式输出、输出工具调用信息开没开",
        "fix": [
            ("astrbot:streaming", "活人感管的那几轮会自动不走流式；还漏就关掉（别的插件发起的那几轮照旧边生成边发，拦不到）"),
            ("astrbot:tool_status", "开着就关掉：「调用工具: xxx」那句 AstrBot 直接发，兜底拦不到"),
            ("guard.enable", "确认开着" + ADV),
            ("guard.block_errors", "确认开着" + ADV),
            ("guard.no_stream", "确认开着：流式开着时，被 @ 和群聊节奏接的那几轮整段生成完再发" + ADV),
            ("guard.block_plugin_errors", "确认开着：别的插件出错时那句「:(」不进群" + ADV),
            ("guard.strip_draft", "确认开着：去开头的英文草稿" + ADV),
            ("guard.rescue_empty", "确认开着：模型只想没说时补一句正文" + ADV),
        ],
    },
    {
        "id": "double",
        # （B12 alive-send-13）模型调工具时先发一句「我去查一下」、查完再发答案：一问回两条，也并进这一行
        "symptom": "一句话回了两遍 / 跟别的插件抢着回 / 先说「我去查一下」再发答案",
        "look": "面板总览：「让路情况」；面板「体检」：AstrBot 自带的「主动回复」、「合并 Agent 中间消息」",
        "fix": [
            ("astrbot:active_reply", "关掉"),
            ("astrbot:buffer_off", "开了工具（搜索、记忆这类）的：打开，AstrBot 把「我去查一下」和答案并成一条"),
            ("astrbot:empty_wait", "关掉（只 @ 它一下时 AstrBot 先回一句「想聊什么」，接下来谁说话又当成 @ 它再回）"),
            ("compat.auto_yield", "确认开着" + ADV),
            ("compat.extra_plugins", "名单里没有的同类插件，把它目录名的一段填进来" + ADV),
            # （B9 alive-gather-01）它正在回别人 / 分段发时他补的那句，又单独回了一遍
            ("gather.late_merge", "它在回别人时他补的那句又单独回了一遍：确认开着（AstrBot 4.29 上才管用）" + ADV),
        ],
    },
    {
        "id": "night",
        "symptom": "半夜还在群里说话",
        "look": "面板总览：免打扰那一行",
        "fix": [
            ("alive.quiet_hours", "填上，比如 01:00-07:00"),
            ("alive.quiet_tz", "默认按北京时间算：不在北京时间的改成你的时区，留空 = 跟 AstrBot 配置里的时区" + ADV),
        ],
    },
    {
        "id": "quote",
        # （B12 alive-send-09）「开了引用没感觉」（一条都不挂）也并进这一行：体检「发消息」那一条写着哪样开着没在管
        "symptom": "引用 / @ 挂得不对（私聊也挂引用、自己插话也 @ 人、一条引用都不挂）",
        "look": "面板「体检」：「回复时 @ 发送人」「引用回复」；发「/活人感 体检」：发消息那几样开着的在没在管",
        "fix": [
            ("send.quote_mode", "选「需要时才引用」（新装的默认：群里有人插话、几个人在等她时才挂）；嫌多选「不管」；"
                                "选了「跟着 AstrBot 的引用回复」而 AstrBot 的引用关着，就一条都不挂" + ADV),
            ("astrbot:mention", "关掉"),
            ("astrbot:tts_on", "语音回复开着的话，变成语音的那几轮挂不了引用"),
        ],
    },
    {
        "id": "cut",
        # （B10 alive-send-01）分段的三种毛病（一条一大段 / 一句拆好多条 / 颜文字被拆开）并进这一行（表限 10～13 条）
        "symptom": "话说到一半停了 / 后面几段没发 / 分段不对（一条一大段、一句拆好多条、颜文字被拆开）",
        "look": "日志里的 [刹车]、[叫停]：写着因为什么停的；分段看日志里的 [发消息]「这一轮不自己分段」和面板「体检」：AstrBot 的「分段回复」开没开",
        "fix": [
            ("send.halt", "不想他一说「算了」就停，关掉" + ADV),
            ("send.typing_brake", "关掉打字刹车：默认就是关的" + ADV),
            ("send.self_split", "一条一大段：打开；一句拆好多条、颜文字被拆开多半是 AstrBot 的分段在切：把它关掉、交给这一项" + ADV),
            ("send.split_max", "嫌条数多：调小（1 = 不切）" + ADV),
            ("astrbot:seg_both", "开着活人感的「自己分段」时关掉（两边都开时活人感让着它）"),
        ],
    },
]


def refs():
    """表里提到的所有配置项（单测拿去对）"""
    return [r for e in FAQ for r, _ in e["fix"]]


def name_of(ref, schema=None, rules=None):
    """配置项 → (中文名, 在哪改)。活人感的：中文名 = 配置说明（去掉「（档位管）」）；AstrBot 的：自检那一项写的位置"""
    if ref.startswith("astrbot:"):
        r = (rules or {}).get(ref.split(":", 1)[1]) or {}
        where = str(r.get("where") or "")
        name = where.rsplit("→", 1)[-1].strip() if where else ref
        return name, where
    g, _, k = ref.partition(".")
    desc = ""
    try:
        desc = str(schema[g]["items"][k]["description"])
    except Exception:  # noqa: BLE001  拿不到就用键名
        desc = ""
    grp = ""
    try:
        grp = str(schema[g]["description"]).split("（", 1)[0]
    except Exception:  # noqa: BLE001
        grp = g
    return (clean_desc(desc) or ref), f"活人感配置 → {grp}"


def rows(schema=None, rules=None):
    """给面板：[{symptom, look, fix: [{ref, name, where, how}]}]"""
    out = []
    for e in FAQ:
        fx = []
        for ref, how in e["fix"]:
            name, where = name_of(ref, schema, rules)
            fx.append({"ref": ref, "name": name, "where": where, "how": how})
        out.append({"id": e["id"], "symptom": e["symptom"], "look": e["look"], "fix": fx})
    return out
