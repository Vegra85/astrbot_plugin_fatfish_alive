# -*- coding: utf-8 -*-
"""「常见问题」对照表（症状 → 先看什么 → 改哪项；v0.5.0 起，v0.7.0 照统一做法十.1 / 十.2 改）—— README「常见问题」那张表、
体检里每条「要处理 / 建议」下面带的那条常见问题（faq：{q: 症状, a: 一两句怎么办}）用的是同一份。
为什么放成数据：README、体检、单测看的是同一份，单测对一遍「提到的配置项真的存在、中文名对得上、症状跟 README 一字不差」，
改了配置项名字忘了改这里，单测就会没过。

fix 里每一项：(配置项, 怎么改)。配置项两种写法：
  「分组.键」= 活人感自己的配置；「astrbot:自检的项」= AstrBot 自己的设置（core/selfcheck.py 的 RULES 里那一项的 ref）。
v0.7.0（统一做法十一.1）：「在哪」那一截一律交给 fishkit 的位置表（selfcheck.where_of → main.py 挂上的 fk.where_text）：
本插件配置写「插件卡片上的齿轮 →「还要调别的」选「X」→「中文名」（先打开这一组的「显示高级项」）」，AstrBot 的设置写 WebUI 上真有的点法；
README 不知道用户是哪版 AstrBot：两版不一样的地方两版都写。「怎么改」里不再自己写位置。
（B12）跟体检（core/selfcheck.checkup）并着用：体检查出来的新毛病并进已有的那几行（表限 10～13 条），「先看什么」写上发「/活人感 体检」；
新引用的 astrbot: 项都是 selfcheck.RULES 里的 id。README「常见问题」那张表照这里重新生成（rows / table_rows）。"""

from .conf import clean_desc
from .selfcheck import ADV_TAIL, GROUP_ADV_TAIL, where_of

# 指向档位管的项时，「怎么改」里都得带这句：档位不是「自定义」时那几项不看，照做也白改（单测会对）
PRESET_FIRST = "先把「档位」改成「自定义」"
# 配置页上收起来的项（「在哪」那一截里带着）：最上面那组的高级项 / 别的组里的细项
ADV_FIRST = "先打开「显示高级项」"
ADV_MARKS = (ADV_TAIL, GROUP_ADV_TAIL)

FAQ = [
    {
        # README 模板要「常见问题」第一行固定是「装了没反应」
        "id": "dead",
        "symptom": "装了没反应",
        "look": "发「/活人感 体检」：总开关、QQ 连没连上（只支持 aiocqhttp / NapCat）、AstrBot 里有没有给这个会话单独关掉活人感、"
                "是不是跟同类插件一起装时停用了、执行器是不是第三方的；面板最上面那句话和「各块现在」。"
                "当场试：私聊连发两三条，看是不是只回一次；群里 @ 它、等它回了，不 @ 接着问一句「你刚才说的是啥意思？」，看接不接",
        "a": "先发「/活人感 体检」看总开关、QQ 连没连上、是不是在会话里被关了，按它说的改。",
        "fix": [
            ("alive.enabled", "确认开着"),
            ("compat.auto_yield", "体检或面板说跟同类插件一起装时停用了：要用活人感的那块，打开对应的「强制开…」，或者关掉那个插件的同类功能"),
            ("astrbot:third_party", "用的是 Dify / Coze / 百炼 / DeerFlow 的话等他说完再回、免打扰、省 token 的拦截都不工作：要用就换回 AstrBot 自己的执行器"),
        ],
    },
    {
        "id": "noisy",
        "symptom": "群里太吵 / 插嘴太多",
        "look": "面板「接话和插话」：今天接话、插话各几次，「最近的接话判断」里接的都是什么；发「/活人感 体检」：AstrBot 自带的「主动回复」开没开",
        "a": "先把「档位」换成「安静」；还嫌多就在「接话和插话」里调低插话的概率。AstrBot 自带的「主动回复」开着就关掉。",
        "fix": [
            ("alive.preset", "改成「安静」"),
            ("rhythm.reply_prob", "还嫌多：先把「档位」改成「自定义」，再把这项调低，比如 0.1"),
            ("rhythm.yes_score", "先把「档位」改成「自定义」，再调高（比如 5）：没 @ 时要更明显才接"),
            ("rhythm.rhythm_enable", "不想要「说上话以后跟着聊一阵」就关掉"),
            # （B8）几分钟里连着刷好几句 / 跟着复读 / 答没人答的求助：新症状并进这一行（表限 10～13 条）
            ("rhythm.burst_max", "几分钟里连着说好几句：调小（被 @、私聊不算）"),
            ("rhythm.repeat_follow", "不想它跟着复读就选「关」（「跟着档位」只在话多档跟）"),
            ("rhythm.lurk_help", "不想它答没人答的求助就选「关」（「跟着档位」只在话多档开）"),
            ("astrbot:active_reply", "开着就关掉（它跟群聊节奏抢着回）"),
            ("astrbot:at_all", "打开：群公告 @全体成员 时它不跟着回"),
        ],
    },
    {
        "id": "silent",
        "symptom": "群里太安静 / 没 @ 就不说话",
        "look": "面板「各块现在」：群聊节奏是不是跟同类插件一起装时停用了、现在是不是在免打扰；面板「接话和插话」：最近的接话判断是不是都「分不够」；"
                "在那个群里发「/活人感 体检」：这个群在不在「只在这些群里用」里、是不是单独关了",
        "a": "先把「档位」换成「话多」；填了「只在这些群里用」的，确认这个群在里面。",
        "fix": [
            ("alive.preset", "改成「话多」"),
            ("rhythm.enable", "确认开着"),
            ("rhythm.groups", "填了群号的话，确认这个群在里面"),
            ("rhythm.yes_score", "先把「档位」改成「自定义」，再调低，比如 3"),
            ("alive.quiet_hours", "看现在是不是在免打扰时段"),
            ("astrbot:icl_off", "想让它接话时看得到群里前面在聊什么：打开，「注入上下文最大消息数量」填 50～100"),
        ],
    },
    {
        "id": "slow",
        "symptom": "回得太慢",
        "look": "面板「等他说完再回」：最近几轮「等了几秒、为什么等」、今天平均等几秒；日志里的 [攒一攒]（为什么等、问了模型、他还在输入）",
        "a": "它在等你说完：换「话多」档等得最短；嫌哪一种等法慢就关掉那一项。",
        "fix": [
            ("gather.base_sec", "先把「档位」改成「自定义」，再调小；或者直接换「话多」档：1.5 秒"),
            ("gather.tail_vague", "嫌「话像没说完多看一眼」慢就关掉"),
            ("gather.tail_preview", "嫌「问你个事」这种开场白多等慢就关掉"),
            ("gather.typing_wait", "私聊里嫌等他打完字慢就关掉"),
            ("gather.typing_hold_sec", "私聊里他一直显示在输入时最多等这么久：调小"),
            # （B12 alive-budget-08 / -10）判断 / 话像没说完的模型在思考（体检看实际返回认的，不只看名字）：答一次多等好几秒
            ("gather.tail_provider_id", "体检说话像没说完的模型「在思考」：换一个不开思考的"),
            ("send.typing_human", "开着打字节奏的话，关掉或者调高下一项"),
            ("send.typing_cps", "调高"),
        ],
    },
    {
        "id": "one_by_one",
        "symptom": "连着发几条，它一条一条回",
        "look": "面板「各块现在」：等他说完再回是不是在工作、是不是跟同类插件一起装时停用了（装了消息防抖类插件；群里、私聊分开写）；"
                "发「/活人感 体检」：执行器是不是第三方的。一句回话分成几条发出来不是这个问题（那是分段：看「话说到一半停了 / 分段不对」那一行）",
        "a": "确认「等他说完再回」开着、没被同类插件停用；用的是 Dify / Coze 这类第三方执行器时它不工作。",
        "fix": [
            ("gather.enable", "确认开着"),
            ("gather.private", "私聊连发的：确认开着"),
            ("gather.group", "群里连发的：确认开着"),
            ("gather.skip_groups", "这个群不能在里面"),
            ("compat.force_gather", "停用了、又想用就打开，或者关掉那个插件的防抖"),
            # （B12 alive-gather-06）Dify / Coze 这类第三方执行器不走「要叫模型之前」那一步
            ("astrbot:third_party", "用的是 Dify / Coze / 百炼 / DeerFlow 的话等他说完再回不工作：要用就换回 AstrBot 自己的执行器"),
        ],
    },
    {
        "id": "no_reply",
        # （B12）「群里突然都不回了」并进这一行：多半是模型那边报错（Key 失效 / 余额不足 / 限流），发出去前检查把报错拦下了
        # （B13 alive-ux-02）先指去面板「最近没回的 @ / 私聊」：每条写了卡在哪一关
        "symptom": "被 @ 了不回 / 群里突然都不回了",
        "look": "面板「最近没回的 @ / 私聊」：每条写了卡在哪一关（等他说完再回 / 免打扰 / 省 token / 发出去前检查 / 分段和引用）；"
                "面板「发出去前检查」：今天拦下的报错是哪一类（Key 无效 / 余额不足 / 限流……）；发「/活人感 体检」：QQ 连没连上、会话开关、模型找不找得到；"
                "日志里那条后面有没有 [省token]「这次不回」、[兜底]、免打扰",
        "a": "看面板「最近没回的 @ / 私聊」那一条卡在哪一关；多半是模型报错（Key 失效、余额不足）被拦下了：去 WebUI 左侧「模型提供商」查 Key 和余额。",
        "fix": [
            ("astrbot:provider_key", "Key 失效 / 余额不足（面板「发出去前检查」里报错类别是这两种）：去那一家的设置里换 Key、充值"),
            ("budget.never_skip_sought", "确认开着：有人找它就一定回"),
            ("alive.quiet_at_too", "免打扰时也想回 @ 就关掉"),
            ("guard.notify_admin", "想在 Key 失效、余额不足时收到私信：打开（「管理员 ID」里要有你的 QQ 号）"),
            ("astrbot:provider_wake", "填了就清空（消息开头没这个前缀，AstrBot 不叫模型）"),
        ],
    },
    {
        "id": "cost",
        "symptom": "花钱太快",
        # （B11）钱花在哪（主回复 / 活人感自己）、按天 / 本月、缓存命中率、按群按人：并进这一行（表限 10～13 条）
        "look": "面板「省 token」：最近 24 小时花了多少、钱花在哪（主回复 / 活人感自己）、缓存命中率、哪个群 / 谁花得最多；"
                "面板「花了多少（细账）」：活人感自己额外调了几次模型；发「/活人感 体检」：判断 / 话像没说完在用哪个模型、在不在思考，AstrBot 里悄悄花钱的设置",
        "a": "给「接话判断用哪个模型」选个便宜、不开思考的；档位换「安静」也更省。",
        "fix": [
            ("alive.judge_provider_id", "体检说判断「在用对话模型」或者「在思考」：选一个便宜、不开思考的"),
            ("alive.preset", "改成「安静」（也更省）"),
            ("budget.half_usd", "先把「档位」改成「自定义」，再调低"),
            ("budget.floor", "先把「档位」改成「自定义」，再调低"),
            ("budget.group_daily_usd", "一个群特别能花：设个每日上限（只压它自己接话 / 插话 / 冒泡，有人找它照回）"),
            # （B12 alive-budget-10）AstrBot 里悄悄花钱的
            ("astrbot:icl_many", "调到 50～100"),
            ("astrbot:image_caption", "开着的话群里每张图都多调一次模型（活人感和 AstrBot 的统计都记不到）：用不着就关掉"),
            ("astrbot:compress_llm", "留空 = 拿对话模型压缩对话记录：选一个便宜的"),
        ],
    },
    {
        "id": "bot_loop",
        "symptom": "跟别的机器人聊个没完",
        "look": "面板「各个群现在」：「连着接了几轮」",
        "a": "换「安静」档（同一个人不 @ 最多连着接 3 轮），再装「鱼力max · 认 AI」认出别家的 AI。",
        "fix": [
            ("rhythm.max_turns", "先把「档位」改成「自定义」，再调小；或者直接换「安静」档：3 轮"),
            ("rhythm.skip_ai", "打开，再装「鱼力max · 认 AI」：它认出来的别家 AI 不接话"),
        ],
    },
    {
        "id": "leak",
        # （B12 alive-send-09 / alive-guard-12）「调用工具: xxx」那句也并进这一行
        "symptom": "报错、[[不说]]、英文草稿、思考过程或者「调用工具」发到群里了",
        "look": "日志里的 [兜底]；发「/活人感 体检」：流式输出、显示思考内容、输出工具调用信息开没开",
        "a": "AstrBot 的「流式输出」「显示思考内容」「输出工具调用信息」开着就关掉：这几样在发出去前检查之后才发，拦不到。",
        "fix": [
            ("astrbot:streaming", "活人感管的那几轮会自动不走流式；还漏就关掉（别的插件发起的那几轮照旧边生成边发，拦不到）"),
            ("astrbot:display_reasoning", "开着就关掉"),
            ("astrbot:tool_status", "开着就关掉：「调用工具: xxx」那句 AstrBot 直接发，发出去前检查拦不到"),
            ("guard.enable", "确认开着"),
            ("guard.block_errors", "确认开着"),
            ("guard.no_stream", "确认开着：流式开着时，被 @ 和群聊节奏接的那几轮整段生成完再发"),
            ("guard.block_plugin_errors", "确认开着：别的插件出错时那句「:(」不进群"),
            ("guard.strip_draft", "确认开着：去开头的英文草稿"),
            ("guard.rescue_empty", "确认开着：模型只想没说时补一句正文"),
        ],
    },
    {
        "id": "double",
        # （B12 alive-send-13）模型调工具时先发一句「我去查一下」、查完再发答案：一问回两条，也并进这一行
        "symptom": "一句话回了两遍 / 跟别的插件抢着回 / 先说「我去查一下」再发答案",
        "look": "面板「各块现在」：跟同类插件一起装时停用了哪些；发「/活人感 体检」：AstrBot 自带的「主动回复」、「只 @ 机器人是否触发等待」、"
                "「合并 Agent 中间消息」",
        "a": "AstrBot 自带的「主动回复」开着就关掉；装了同类插件的，确认「检测到同类插件自动停用重叠的那块」开着。",
        "fix": [
            ("astrbot:active_reply", "关掉"),
            ("astrbot:buffer_off", "开了工具（搜索、记忆这类）的：打开，AstrBot 把「我去查一下」和答案并成一条"),
            ("astrbot:empty_wait", "建议关掉（只 @ 它一下时 AstrBot 先回一句「想聊什么」，接下来谁说话又当成 @ 它再回）；活人感自己会等刚才 @ 它的那个人"),
            ("compat.auto_yield", "确认开着"),
            ("compat.extra_plugins", "名单里没有的同类插件，把它目录名的一段填进来"),
            # （B9 alive-gather-01）它正在回别人 / 分段发时他补的那句，又单独回了一遍
            ("gather.late_merge", "它在回别人时他补的那句又单独回了一遍：确认开着（AstrBot 4.29 上才管用）"),
        ],
    },
    {
        "id": "night",
        "symptom": "半夜还在群里说话",
        "look": "面板「各块现在」：免打扰那一行",
        "a": "填「免打扰时段」，比如 01:00-07:00（按北京时间）。",
        "fix": [
            ("alive.quiet_hours", "填上，比如 01:00-07:00"),
        ],
    },
    {
        "id": "quote",
        # （B12 alive-send-09）「开了引用没感觉」（一条都不挂）也并进这一行：体检「分段和引用」那一条写着哪样开着没在管
        "symptom": "引用 / @ 挂得不对（私聊也挂引用、自己插话也 @ 人、一条引用都不挂）",
        "look": "发「/活人感 体检」：「回复时 @ 发送人」「回复时引用发送人消息」、分段和引用那几样开着的在没在管",
        "a": "「群里引用哪条」选「需要时才引用」；AstrBot 的「回复时 @ 发送人」开着就关掉。",
        "fix": [
            ("send.quote_mode", "选「需要时才引用」（新装的默认：群里有人插话、几个人在等她时才挂）；嫌多选「不管」；"
                                "选了「跟着 AstrBot 的引用回复」而 AstrBot 的引用关着，就一条都不挂"),
            ("astrbot:mention", "关掉"),
            ("astrbot:tts_on", "语音回复开着的话，变成语音的那几轮挂不了引用"),
        ],
    },
    {
        "id": "cut",
        # （B10 alive-send-01）分段的三种毛病（一条一大段 / 一句拆好多条 / 颜文字被拆开）并进这一行（表限 10～13 条）
        "symptom": "话说到一半停了 / 后面几段没发 / 分段不对（一条一大段、一句拆好多条、颜文字被拆开）",
        "look": "日志里的 [刹车]、[叫停]：写着因为什么停的；分段看日志里的 [发消息]「这一轮不自己分段」，发「/活人感 体检」看 AstrBot 的「分段回复」开没开",
        "a": "分段二选一：AstrBot 的「分段回复」（简单）或者活人感的「自己分段」（更像人），别两个都开。",
        "fix": [
            ("send.halt", "不想他一说「算了」就停，关掉"),
            ("send.typing_brake", "关掉打字刹车：默认就是关的"),
            ("send.self_split", "一条一大段：打开；一句拆好多条、颜文字被拆开多半是 AstrBot 的分段在切：把它关掉、交给这一项"),
            ("send.split_max", "嫌条数多：调小（1 = 不切）"),
            ("astrbot:seg_both", "开着活人感的「自己分段」时关掉（两边都开时活人感自动停用自己的）"),
        ],
    },
]


def refs():
    """表里提到的所有配置项（单测拿去对）"""
    return [r for e in FAQ for r, _ in e["fix"]]


def faq_map():
    """体检用：{id: {"q": 症状（跟 README「常见问题」一字不差）, "a": 一两句怎么办}}"""
    return {e["id"]: {"q": e["symptom"], "a": e["a"]} for e in FAQ}


# 表里的 AstrBot 设置除了自检那几项（RULES 的 id），还有几样不是「设置项」的地方（直接写 fishkit 位置表的 ref）
EXTRA_REFS = {"provider_key": "astrbot:provider.key"}


def ref_of(ref, rules=None):
    """表里的写法 → fishkit 的 ref：「astrbot:自检的项」→ 那一项 RULES 的 ref；「分组.键」→ plugin:分组.键"""
    if ref.startswith("astrbot:"):
        rid = ref.split(":", 1)[1]
        r = (rules or {}).get(rid) or {}
        return str(r.get("ref") or EXTRA_REFS.get(rid) or ref)
    return f"plugin:{ref}"


def name_of(ref, schema=None, rules=None, astrbot=""):
    """配置项 → (中文名, 在哪改)。活人感的：中文名 = 配置说明（去掉「（档位管）」）；AstrBot 的：自检那一项的标题。
    在哪 = fishkit 的位置表（selfcheck.where_of；astrbot="" = 两版不一样就两版都写，README 用）"""
    full = ref_of(ref, rules)
    if ref.startswith("astrbot:"):
        where = where_of(full, schema, astrbot)
        name = where.rsplit("→", 1)[-1].strip() if "→" in where else (where or ref)
        return name, where
    g, _, k = ref.partition(".")
    desc = ""
    try:
        desc = str(schema[g]["items"][k]["description"])
    except Exception:  # noqa: BLE001  拿不到就用键名
        desc = ""
    return (clean_desc(desc) or ref), where_of(full, schema, astrbot)


def rows(schema=None, rules=None, astrbot=""):
    """[{id, symptom, look, a, fix: [{ref, name, where, how}]}]（README 那张表、单测用）"""
    out = []
    for e in FAQ:
        fx = []
        for ref, how in e["fix"]:
            name, where = name_of(ref, schema, rules, astrbot)
            fx.append({"ref": ref, "name": name, "where": where, "how": how})
        out.append({"id": e["id"], "symptom": e["symptom"], "look": e["look"], "a": e["a"], "fix": fx})
    return out


def table_rows(schema=None, rules=None):
    """README「常见问题」那张表的每一行（Markdown）：| 症状 | 先看什么 | 改哪项（在哪 → 怎么改，几项用 <br> 隔开；活人感的键名写在括号里）|"""
    out = []
    for e in rows(schema, rules):
        cells = []
        for x in e["fix"]:
            key = "" if x["ref"].startswith("astrbot:") else f"（`{x['ref']}`）"
            cells.append(f"{x['where']}{key} → {x['how']}")
        out.append(f"| {e['symptom']} | {e['look']} | {'<br>'.join(cells)} |")
    return out
