# -*- coding: utf-8 -*-
"""
鱼力max · 活人感（AstrBot 插件）：攒一攒 + 群聊节奏 + 省 token + 兜底 + 发消息（v0.2.0：打字节奏 / 打字刹车 / 群里引用），合成一个。
v0.3.0：攒一攒「尾巴含糊才问」、私聊「他还在输入」多等一会儿；群聊节奏的标记防伪造；让路名单加 angel_heart / reply_merge / qq_enhance。
v0.4.0：撤回 / 算了（攒一攒里还排着的他撤回了 → 不回；分段发的时候他撤回了 / 说「算了」→ 剩下的不发）；
        接话打分（借 Inner Thoughts：没点名它的群消息按 8 条打分 + 一句理由；默认影子，只记不改）。
v0.4.2：让路表补 消息防抖 / 对话分段 Pro / Enhance Mode；私聊里只管群的同类插件不算让路；显示名改「鱼力max · 活人感」
v0.4.3：有人找它就一定回（省 token 不掷）；私聊回不上时说一声（兜底）；跟天使之心一起装：拦下的那一轮替它记成结束
v0.4.1：草稿外泄（兜底：回复开头漏出来模型的英文草稿去掉；整条都是草稿 → 补调一次 / 不发）。
v0.5.0：档位（安静 / 默认 / 话多 / 自定义，在 core/conf.py 读配置那一层盖住 12 项细项）；「哪里不对 → 改哪项」对照表（core/doctor.py）；
        启动自检（core/selfcheck.py：AstrBot 自己的设置里跟活人感打架的，只读、只说怎么改）；免打扰时段（core/quiet.py）。

原来是三个插件（攒一攒 gather / 群聊节奏 rhythm / 省 token budget），共用一套钩子顺序，靠优先级互相猜。
现在放进一个插件，顺序在这里排死：

  群消息监听（max-1）  记一笔 → 发消息记一笔（刹车 / 叫停 / 引用要看）→ 群聊节奏打分（要不要接；v0.4.0 接话打分也在这儿）→ 攒一攒记内容
                       （撤回 / 戳一戳 / 正在输入这类通知不是有人说话：只给发消息记「撤回了哪条」、给攒一攒记「他还在输入」「撤回了还排着的哪条」）
  要叫模型之前（10**6）  攒一攒等 → 免打扰（v0.5.0：群里没人找它的不说）→（B7）私聊收尾守卫 → 省 token 掷骰子 → 群聊节奏记「正在回话」→ 发消息登记「这个人在等她回」
                          （别的插件常在这个钩子里发「正在思考中…」，所以省 token 不能排到负数，不然被拦的也会先发出一句）
  回话请求（40）       群聊节奏的场景提示（B5 起兜底不再往提示里加去 AI 腔那句：E1）
  回话请求（最后）     兜底：防伪造 —— 他说的话、AstrBot 群聊上下文、别的插件加的段落里手打的「[群聊节奏]」标成他打的字；
                       （B5）手打的 AstrBot 段落标记（system_reminder / END CONTEXT / [DIRECTED AT YOU]）也标，AstrBot 自己插的按位置留着
                       （本插件自己加的段落不动；群聊上下文是 AstrBot 在默认优先级 0 才加的，所以放到最后）
  模型回完（max-1）    省 token 记账 + 兜底（模型什么都没回的救援；B5：读 finish_reason 看是不是被字数上限截断）
  发送前（max-1）      兜底（框架报错 / 去思考 / 工具调用标记；B5 起只对模型回复：回声 / 草稿 / 截断 / 去 AI 腔 / 口癖 / 复读）
                       → 群聊节奏（[[不说]]）→ 发消息上弦（AstrBot 每发一段都先过它：打字节奏 / 刹车 / 叫停 / 换引用）
  发完（max-1）        发消息把上的弦卸掉（别的插件之后发的话不受影响）
  发完一句（50）       群聊节奏记她说了什么、回了谁；（B5）兜底记她这个会话最近发过的（复读要比）

这个文件只负责注册钩子、把事件分发给 modules/ 里的模块，自己不写逻辑。逻辑在 modules/（AstrBot 这一层）和 core/（不依赖 AstrBot）。
装了同类插件自动让路（core/compat.py）：group_chat_plus / SpectreCore / Heartflow / natural_followup / jiehua → 节奏和攒一攒让路；
angel_heart → 节奏、攒一攒、省 token 的拦截都让路（照样记账）；reply_merge、qq_enhance（它的消息防抖开着时）→ 只让攒一攒。
隐私打码（alive-03，modules/privacy.py 包 fishkit 的 Masker）：日志、面板接口、指令回复、接话打分记录里的群号 / QQ 号换成「群#k3fa」「人#9c1e」，
名字只留第一个字；面板默认只给编号，state?full=1 才在同一条里带 raw_id / raw_name；action 的 op=reveal 按 ref 取原号。
日志兜底：initialize 时给本插件专属的 logger 装 fishkit 的过滤器（漏网的 5 位以上数字换成 [号]），terminate 时摘掉。
配置分层（B2）：配置页默认只露出档位 / 总开关 / 免打扰时段；其余收进 alive 组最下面的「显示全部分组和高级项」（六个分组挂
「alive.show_advanced」+ 默认折叠），攒一攒 / 群聊节奏 / 省 token 的细项再挂组里的「显示这一组的高级项」（只管界面，代码不读）。
第一次加载（存档 meta 没有 welcomed）日志多三行引导；「免打扰按哪个时区」留空 = 跟 AstrBot 配置里的 timezone（quiet_tz_name）。
状态落盘（B3）：core/state.StateStore 注入 fishkit 的读写 —— 原子写（临时文件 + fsync + 替换）、每天第一次写之前留一份 .bak、
读坏了改名 .broken 并读最近的备份、被占着读不了就只读（这次运行不写盘，不拿空数据盖掉好存档）；后台存档循环的写盘放进线程。
额外调模型的账本（B3，modules/spend_mod.py → host.spend）：判断 / 尾巴含糊 / 冷场收尾 / 空回救援都过它（开关、每日上限落盘、
先占后调、失败退名额、连着失败 5 次停 10 分钟、留空时先试 AstrBot 的决策模型），分天跟 AstrBot 的时区（fk.Clock(context)）。
记账和拦分开（alive-budget-01）：recording() 只看总开关 —— 关了「开启省 token」照样记账（on_resp / record_usage / 各模块自调），只是不拦。
B4（AstrBot 4.30 兼容 + 流式降级 + 报错识别：alive-01 / C1 / gather-07 / rhythm-10 / guard-02 / ux-03）：
  - 开机能力探测（self.caps → 自检 / 面板 / /活人感）：运行中追加怎么并（fk.steering_mode）、改得了对话记录没有（_ACTIVE_AGENT_RUNNERS）、
    报错怎么认（run_end_reason）、新钩子有没有、会话开关 / 人格两版的接口。拿不到的退回 4.29 的老路。
  - 4.30 的运行中追加谁的话都并、而且在等待钩子之前就截走：这个会话正在回（群聊节奏记的「正在回话」/ on_agent_begin～done 记的）时，
    免打扰闸门挪到消息入口（fk.gate_in_handler：只禁止默认链路、不 stop_event），最低优先级收尾 fk.release_if_blocked 替天使之心收口；
    群聊节奏这时不接话（理由「它正在回话，这句先不接」）。4.29 的等待钩子那道闸照旧（插件自己 request_llm 的那条路还靠它）。
  - 流式降级（guard.no_stream，默认开）：被 @ / 私聊的、群聊节奏决定接的那几轮不走流式（fk.force_non_streaming，只在别人没设过、
    本来会流式时设；4.29.4 在 agent 阶段一开头就读，所以在消息监听里设）；读回不对 → 自检照旧报冲突。
  - 唤醒事件（4.30 AgentWakeupEvent：定时任务 / 后台任务 / 子代理 / 别的插件 run_turn）在消息入口就跳过：不攒、不当成群友说话、不上弦。
  - 插件报错（on_plugin_error，最低优先级）、模型报错（on_agent_done 看 run_end_reason）、报错分类和打码：见 modules/guard_mod.py。
  - 会改请求 / 改回复 / 记账的钩子开头问 fk.hook_allows（4.29.4 在 WebUI「会话管理」里按会话关了本插件，钩子照样派发）。
  - 新钩子（on_plugin_error / on_agent_begin / on_agent_done）两版都有，metadata 允许的 4.29.0～4.29.3 不一定有：getattr 包一层，没有就不挂。
B5（发出去之前洗干净）：思考过程（只剩 </think>、reasoning / thought、带属性的）、DeepSeek 文本式工具调用标记、抄来的群聊上下文格式、
  复读 / 刷屏、max_tokens 截断的半句都不进群；只动模型回复（res.is_llm_result()），报错、思考、标记对所有结果；改了的对话记录跟着改一次
  （4.30 改不了 → hist_fix_fail）。去 AI 腔不再往提示里加示范句（E1），改成按句删 + 用户的口癖表。规则在 core/guard.py，接法在 modules/guard_mod.py。
B6（兜底：工具发的话 / 补调回路 / 报错通知：alive-guard-07 / -08 / -10）：
  - 要调工具（on_using_llm_tool，max-1）：模型用 send_message_to_user 发到当前会话的字先原地洗一遍（兜底 guard.on_tool；跨会话、带图的不动）；
    工具调完（on_llm_tool_respond）/ 模型回完 / 发送前 / 这一轮结束：真发出去的那几句（AstrBot 记的）记成她说过的话（note_tool_sends：
    群聊节奏的最近群聊、她在回谁、接话窗口、在线一阵；兜底的「她最近发过的」）。这一轮工具发过话：最终空回不补调、不双发。
  - 空回补调：只写事实、私聊带前文；「什么都没回」补到的那句 4.29 写回这一轮的回复走正常发送（4.30 照旧直接发）。
  - 报错私信 AstrBot 管理员（guard.notify_admin，默认关）。钩子新加的两个都用 _hook 包（metadata 允许的老版本没有就不挂）。
B7（群聊节奏：该不该接，细节见 modules/rhythm_mod.py）：在跟别人说的不挑着接、句中叫名字也算叫它、「好的谢谢」不接、只 @ 一下按人接下一句、
  私聊互道晚安停得下来（on_waiting 里免打扰之后、省 token 之前）、/reset 以后清干净（after_sent 最前面 session_reset）、
  群聊节奏的冷却 / 每小时句数 / 轮数落盘；自检多一条 empty_wait（「只 @ 机器人是否触发等待」开着 = 冲突，群聊节奏 / 攒一攒真在干活才报）。
B8（群聊节奏：自己开口要克制，细节见 modules/rhythm_mod.py）：5 分钟总闸、冷场 / 收尾说之前复核（生成时有人说话 / 重样了就不发）、
  跟复读 / 观望插话（只在话多档）、回戳（通知分支交给群聊节奏：rhythm.on_poke，攒一攒的 on_notice 照旧）、插话过时不插（发送前那一步，
  早于发消息上弦）；主动说话之前先问 fk.session_allows → fk.family_may_speak，说完 fk.family_heard。给模型的话只写事实（E1）。
B9（攒一攒，细节见 modules/gather_mod.py、core/compat.py、modules/send_mod.py）：
  - 让路分「在哪让」（compat.WHERE / yields）：只管群的（天使之心、读空气类）私聊不让，只管私聊的（消息防抖动、私聊陪伴的私聊防抖）群里不让，
    消息防抖 / 思维链防抖按它的 usage_scope、gcp 私信聚合 / SpectreCore 私聊回复开了私聊也让；别的插件装上 / 卸载时马上重算（on_plugin_load / unload）。
  - 排队补一句（只在 4.29）：on_waiting 最后记「排着」，最高优先级的 on_llm_req_first 里被后来那句接走的这一轮停掉、撤销省 token 放行记数 /
    「正在回话」/ 等回登记；他补的不带 @ 的话补进请求。
  - 私聊「对方正在输入」：on_waiting 最后（各道闸都放行了）起小任务（send.typing_start），第一次调不通 1 小时不再调；群里贴表情默认关。
B10（发消息：自己分段 + 发送细节，细节见 modules/send_mod.py、core/send.py）：
  - 发送前（-sys.maxsize+200，SPLIT_PRIORITY）on_decorate_last：自己分段（send.self_split；新装开，升级上来的第一次加载 _migrate_split
    写成关、存档打标记），前几段经薄壳自己发、最后一段交回 AstrBot；发完（after_sent_first，max-1）把 result.chain 换回整段真发出去的。
  - 上弦按结果记、卸弦先确认还是我们那层（同一个事件好几个结果 / 外面又被别的插件包了一层都不出错）；段尾句号 / 句首冒号去掉；
    合并转发节点名换成她自己的、明确发不出去时拆成普通消息；引用新装默认「需要时才引用」（always）。
  - 兜底（guard.group_max_chars，默认 0 = 不限）：群里一条太长切到句末。让路表分出输出增强（只让打字节奏）、智能分段（让刹车 / 叫停）。
B11（省 token：按模型算钱、钱花在哪、按天看、缓存命中、按群按人，细节见 core/budget.py、modules/budget_mod.py）：
  - 模型回完（on_llm_resp）先问这一轮用的哪个模型、走的哪个接口（budget.turn_model），按模型的价记账，峰谷价只乘 DeepSeek 官方接口；
    活人感自己调的四种按账本传的 provider_id 查（spend.llm_generate 多传一个 umo，记进那个群 / 那个人）。
  - 回话请求的最后一步（LATE_PRIORITY）顺带记这个会话的人设哈希和对话记录条数（budget.note_request：只读不改）。
  - 公开的 record_usage 多了可选的 model / umo；别的插件交来的一律算「别的插件交来的」。/reset 以后省 token 的那一份也清掉。
  - 「显示货币」：新装按人民币，升级上来的第一次加载写成美元（_migrate_currency，跟 _migrate_split 一样只写一次）。
B12（体检：统一做法三.1～三.6，规则和三.2 的结构在 core/selfcheck.py，这里只收「事实」）：
  - 「/活人感 体检」：通用项 + AstrBot 设置（老的自检那几条）+ 活人感自己的；面板（alive.checkup、doctor 接口）、指令、日志同一份。
    只读：不调模型、不连外网、不改设置。AstrBot 管理员哪里都能看（私聊给全局明细）；群主 / 群管理员只在本群、只看全局 + 本群的
    （fk.authority 只认 QQ 给的 role，群名片写「群主」不算）；别人回一句（AstrBot 关了「没权限时回一句」就不回）。
    同一个群 30 秒只回一次、结果缓存 60 秒；群里最多列 6 条；回话里 5 位以上的数字换成 #。
  - 「/活人感 自检」「检查」留着：AstrBot 管理员照旧回老的那段（AstrBot 设置）+ 一句指路；群主 / 群管理员当成体检。
  - 「/活人感」（看状态）照旧只给 AstrBot 管理员（权限在函数里判：/活人感 体检要给群主看，指令上不能再挂 ADMIN），
    第一行多一截「体检：x 项错误、y 项警告（发 /活人感 体检 看）」。
  - 加载时（热重载也算）和 on_platform_loaded 之后各查一次：日志只写问题行（AstrBot 设置那几条照旧在 [自检] 写，这里不重复）；
    面板打开时上次体检超过 10 分钟就重查。
B13（面板：统一骨架，统一做法四.1～四.7；alive-ux-02 / alive-ux-14，按复核缩小）：
  - 接口统一成 state / doctor / spend / action / export：state 顶上带 version、astrbot（AstrBot 的版本）；spend = 花费页
    （spend_mod.page）；export = 打过码的排障信息 txt（面板用 bridge 的 download 下载；action op=export 回同一份文字给文本框）。
  - action 的 op 白名单（PANEL_OPS：reveal / export / checkup / selfcheck / tip_off / lurk / uncool），白名单外的回一句人话；
    老写法照认（m=budget do=… / m=rhythm op=lurk 带 gk 或 ref / m=alive op=selfcheck）。面板不改 AstrBot 和插件配置。
  - 最近没回的 @ / 私聊（note_miss → core/trace.Ring，只在内存里、最多 80 条）：攒一攒（撤回 / 并到下一条 / 排队被接走）、免打扰、
    4.30 忙时入口拦下、私聊收尾、省 token 跳过、兜底拦下（带报错类别）、发消息叫停各记一笔「卡在哪一关」；名字号码打码、原话最多 20 字。
  - 「/活人感 排障」只回一句「去面板点「导出排障信息」」；「开始使用」那一行关掉记进存档（不用浏览器存储）。
"""

import asyncio
import importlib
import importlib.util
import inspect
import json
import os
import re
import sys
import time
from pathlib import Path

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import LLMResponse, ProviderRequest
from astrbot.api.star import Context, Star, StarTools

from . import fishkit as fk
from .core import compat, doctor, inner
from .core import quiet as Q
from .core import selfcheck as SC
from .core import trace as TR
from .core.angel import release_angel
from .core.budget import SOUGHT_KINDS, pick_kind
from .core.conf import (PRESET_NAME, TEMP_PRESETS, Sub, covered_rows, effective_preset, preset_changed, preset_of, preset_value,
                        temp_preset, truthy, upgrade_preset)
from .core.guard import ERR_NAMES
from .core.rhythm import RESET_FLAG
from .core.state import OLD_PLUGINS, Shared, StateStore, migrate_config
from .modules.budget_mod import BudgetMod
from .modules.gather_mod import GatherMod
from .modules.guard_mod import GuardMod, astr_redact
from .modules.privacy import Privacy, member_names
from .modules.rhythm_mod import RhythmMod
from .modules.send_mod import SendMod, notice_of
from .modules.spend_mod import NAMES as SPEND_NAMES
from .modules.spend_mod import SpendMod

PLUGIN_NAME = "astrbot_plugin_fatfish_alive"
VERSION = "0.7.0"
TAG = "[活人感]"
WAIT_PRIORITY = 10**6  # on_waiting_llm_request：比「认 AI」(sys.maxsize) 后、比别的插件默认的 0 先
RAW_IDS_MIN = 30  # 排障显示原号（alive.debug_raw_ids）开着超过这么多分钟就当它关了
FULL_LOG_SEC = 300  # 面板「显示完整号码」：同一种操作 5 分钟只记一条日志（不带号码）
LATE_PRIORITY = -sys.maxsize + 100  # on_llm_request 的最后一步：防伪造（v0.3.0）
# （B9 alive-gather-01）on_llm_request 的第一步：排队时他又补了一句 → 比我们 40 的那个、比别的插件都早（被接走的这一轮别让它们白忙）
FIRST_PRIORITY = sys.maxsize
# （B4）on_plugin_error 挂最低优先级：让 AstrNa 这类也挂了这个钩子的插件先拿到（我们在群里 stop 以后，排在后面的就收不到了）
ERR_HOOK_PRIORITY = -sys.maxsize + 50
BUSY_TTL = 180.0  # （B4）on_agent_begin 记的「正在回」最多算这么久（on_agent_done 没来的时候）
# （B4 gather-07）内部的一轮（不是群友说的话）：只认框架自己的标记（fk.event_origin），不看文字；4.30 的 AgentWakeupEvent 另看 event_kind
INTERNAL_ORIGINS = ("cron", "background_task", "subagent", "plugin_wakeup")
# （B4）面板「今天」/ 体检（B12、B13）看的几个计数，跟「今天收到几条」一样按天清零、落盘
COMPAT_KEYS = ("hist_fix_fail", "tool_usage_missing", "steer_gate", "no_stream", "no_stream_fail", "wakeup",
               # （B6）补的那句直接发的次数（4.30 / 探测没过）、模型用工具发到当前会话的句数、工具发的话原地洗了却没生效的次数
               "rescue_direct", "tool_sent", "tool_wash_fail")
TESTED = ("4.29.4", "4.30.0")  # 测过的 AstrBot（4.30 是 4.30.0-beta.2）
# （B12）体检：/活人感 体检（/活人感 自检 留作别名）
DISPLAY_NAME = "鱼力max · 活人感"
try:  # 「去哪改」要本插件配置的中文名（fishkit.plugin_where 按 schema 现算）：模块载入时读一份（读不到 → 只写键名）
    _SCHEMA = json.loads((Path(__file__).parent / "_conf_schema.json").read_text(encoding="utf-8"))
except Exception:  # noqa: BLE001
    _SCHEMA = {}
# （v0.7.0 统一做法十一.1）体检、常见问题、日志里的「去哪改」都用 fishkit 1.3.0 的位置表（core 不 import fishkit：这里挂上）
SC.WHERE = lambda ref, schema=None, astrbot="": fk.where_text(ref, schema=schema or _SCHEMA, plugin=PLUGIN_NAME, name=DISPLAY_NAME,
                                                             astrbot=astrbot)
PANEL_AT = fk.panel_where(DISPLAY_NAME, plugin=PLUGIN_NAME)["text"]  # WebUI 左侧「扩展功能」→「活人感面板」


def _where(ref, astrbot=""):
    """日志、指令回复里写「去哪改」：ref → fishkit 的那句话（本插件配置 / AstrBot 设置 / 卡片上的按钮）"""
    return SC.where_of(ref, None, astrbot)
CHECKUP_WORDS = ("体检", "checkup", "doctor")
CK_RATE_SEC = 30  # 同一个群（私聊：同一个人）30 秒内只回一次
CK_CACHE_SEC = 60  # 体检结果缓存 60 秒
CK_STALE_SEC = 600  # 打开面板时上次体检超过 10 分钟就重查（alive-ux-04）
CK_REFRESH_GAP = 5  # 面板「重新检查」（doctor?refresh=1）：至少隔这么多秒才真重查
SESS_TTL = 60  # 「会话开关」那一项：60 秒内不重查
SESS_MAX = 20  # 最多查最近有消息的几个会话
SEEN_MAX = 300  # 最近有消息的会话最多记几个（只在内存里）
CK_DENY = "体检只给群主、群管理员和 AstrBot 管理员看"
TOKEN_DENY = "省 token 的指令只给 AstrBot 管理员用（看花费：活人感面板里的「省 token」「花了多少（细账）」）"
STATUS_DENY = "没有权限：/活人感（看状态）只给 AstrBot 管理员；群主、群管理员可以发「/活人感 体检」"
CMD = "省token"
CMD_ALIAS = {"省Token", "省TOKEN"}
_LIVE = None  # 现在在跑的插件实例（给「一到就记一笔」的过滤器用）
QUOTE_LABEL = {
    "always": "需要时才引用（活人感自己判断）",
    "smart": "跟着 AstrBot 的「回复时引用发送人消息」",
    "off": "不管",
}
# （B13 统一做法四.2；v0.7.0 十一.3 / 十一.4）面板 action 认的 op（老写法 m=budget do=… / m=rhythm op=lurk|uncool /
# m=alive op=selfcheck|checkup 照认）；白名单外的回一句人话。面板不改 AstrBot 的设置；本插件配置只改 CONF_PANEL 里的几项
PANEL_OPS = {
    "reveal": "显示完整号码（只认发出去过的 ref）",
    "export": "导出排障信息（回文字，给面板的文本框）",
    "checkup": "重新体检",
    "selfcheck": "重新检查（老的写法，体检一起重查）",
    "tip_off": "关掉「开始使用」那一行",
    "lurk": "群聊节奏：这次先聊到这（结束这一次在线，回到不主动说话）",
    "uncool": "群聊节奏：清掉「聊完先歇一会儿」",
    "set_conf": "改本插件配置（只认 CONF_PANEL 里的几项：选模型、体检指着的开关、每天最多几次；save_config，不重载插件）",
    "conf_ack": "「知道了」：面板改过、又被配置弹窗盖回去的那一项不再提示",
    "hold": "「这一阵」设一条临时设置（先别主动说话 / 临时档位 / 免打扰，到点自己恢复）",
    "unhold": "「这一阵」撤销一条",
}
# （v0.7.0 十一.3）面板能就地改的配置：所有选模型的项、体检要处理 / 建议指着的单个开关、每天最多几次（带范围）。
# 号码 / 群号名单、AstrBot 自己的设置、档位这种下拉、默认关的花钱开关（「话像没说完：没配判断模型时用对话模型问」）照旧去配置页
CONF_PANEL = {
    "alive.judge_provider_id": {}, "gather.tail_provider_id": {}, "rhythm.line_provider_id": {}, "guard.rescue_provider": {},
    "alive.enabled": {}, "compat.auto_yield": {}, "compat.force_send": {}, "guard.no_stream": {}, "send.enable": {},
    "send.self_split": {},
    "rhythm.judge_daily_max": {"min": 0, "max": 9999}, "gather.tail_daily_max": {"min": 0, "max": 9999},
    "rhythm.lines_daily_max": {"min": 0, "max": 9999}, "guard.rescue_daily_max": {"min": 0, "max": 9999},
}
# （v0.7.0 十一.4「这一阵」）面板设的临时设置（fk.Holds，存在 state.json 的 holds 一节，到点懒失效、重启照算）：
#   hush   先别主动说话（一个群 / 所有群）：当成冷却 —— 不接话、不插话、不冷场试探、不回戳、不跟复读、不答没人答的求助；
#          AstrBot 自带的主动回复、别的插件走 ask() 的冒泡也拦；@ / 引用 / 唤醒词照回。不告诉兄弟插件（Mario 12-01 定的）
#   preset 临时档位（一个群 / 所有群）：临时按「安静」/「话多」档走（单个群的盖过所有群那条；同一个群再设 = 换掉）；
#          跟着档位的开关（跟复读、答没人答的求助、回戳）也跟着它。盖不过免打扰、群管说了算、先别主动说话
#   dnd    免打扰（所有群）：就当现在在免打扰时段里（被 @ 回不回照配置），兄弟插件问 quiet_now() 也一样
HOLD_KINDS = {"hush": "先别主动说话", "preset": "临时档位", "dnd": "免打扰"}
PRESET_WHAT = {"quiet": "临时按「安静」档", "chatty": "临时按「话多」档"}
HOLD_TAG = "[这一阵]"
EXPORT_NAME = "活人感排障信息.txt"
TROUBLE_WORDS = ("排障", "导出", "export", "debug")
TROUBLE_DENY = "排障信息只给群主、群管理员和 AstrBot 管理员看（在 AstrBot 面板里导出）"
TROUBLE_REPLY = (  # （复查 S8）群主 / 群管理员也回这一句：面板只有 AstrBot 管理员登得进去，所以写「由 AstrBot 管理员」
    f"排障信息由 AstrBot 管理员在面板导出：{PANEL_AT} → 最下面「排查用」→「导出排障信息」"
    "（自动打码，不带群友的话；不在群里贴）"
)
# （复查 S8）这个 AstrBot 没有插件面板接口（或者注册失败）：引导、排障、体检都别让人去面板
NOWEB_GUIDE = "这个 AstrBot 没有插件面板（活人感面板打不开）：发「/活人感」看状态、「/活人感 体检」看体检（AstrBot 管理员才能看状态）"
NOWEB_TROUBLE = "这个 AstrBot 没有插件面板：排障信息请 AstrBot 管理员私聊发「/活人感 排障」直接拿（自动打码，不带群友的话）"
NOWEB_MAX = 3000  # 没有面板时私聊直接回排障信息：最多这么多字
TIP_TEXT = ("开始使用：配置最上面选「档位」、给「接话判断用哪个模型」选个便宜的就够了（「体检明细」里标着「新手先做」的那条能直接选）；"
            "最上面那句话不是「正常」就点开「体检明细」；@ 了不回先看「最近没回的 @ / 私聊」")
_NUM_CODE = re.compile(r"([群人号])#[0-9A-Za-z?]+")  # 导出里的「群#k3fa」「人#9c1e」→「群#…」
# （B10 alive-send-01）发送前最后一个钩子：自己分段（在表情包懂你 10**6、对话分段 Pro -1e17 和别的插件之后，跟对话分段 Pro 一个思路）
SPLIT_PRIORITY = -sys.maxsize + 200
SPLIT_TIP = (
    "新加的「自己分段」（把一段回话切成两三条像人发的）先关着，免得你这边的发消息方式突然变了。想用："
    + _where("plugin:send.self_split") + " 打开（面板「体检明细」里也能直接开），打开后建议关掉 AstrBot 的「分段回复」（两个二选一）"
)


def _scrub_tree(o):
    """面板里不是群友数据、但可能被用户写进号码的字（配置文件名这种）：字符串里 5 位以上的数字换成 #"""
    if isinstance(o, dict):
        return {k: _scrub_tree(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_scrub_tree(v) for v in o]
    if isinstance(o, tuple):  # （复查 M7）元组里的字也洗
        return tuple(_scrub_tree(v) for v in o)
    return fk.scrub_digits(o, "#") if isinstance(o, str) else o


class _RawIdsSwitch(fk.TimedSwitch):
    """（复查 S1）「排障：日志里临时带上原号」：开始时间记进存档 meta.debug_raw_since —— 过了 30 分钟，重载 / 重启几次都算关；
    配置先关（这时清掉记的时间）再开才重新计时。存档还没建好（构造到一半）→ 当关着（打码，最安全）。
    fishkit 1.1.1 的 TimedSwitch 只在内存里计时（每次重载重新计 30 分钟），这里包一层（已写进 fishkit_requests）"""

    KEY = "debug_raw_since"

    def __init__(self, read, minutes, meta, mark):
        super().__init__(read, minutes=minutes)
        self._meta = meta  # () → 存档的 meta（dict）/ None（还没建好）
        self._mark = mark  # () → 存档记成脏的（后台 5 秒内写）

    def left(self, now=None) -> float:
        try:
            on = bool(self.read())
        except Exception:  # noqa: BLE001
            on = False
        now = time.time() if now is None else float(now)
        try:
            meta = self._meta()
        except Exception:  # noqa: BLE001
            meta = None
        if not isinstance(meta, dict):
            self.since = None
            return 0.0
        if not on:
            self.since = None
            if meta.pop(self.KEY, None) is not None:
                self._mark()
            return 0.0
        since = meta.get(self.KEY)
        if isinstance(since, bool) or not isinstance(since, (int, float)) or since > now + 60:  # 没记过 / 记坏了 / 钟往回拨了
            since = now
            meta[self.KEY] = since
            self._mark()
        self.since = float(since)
        return max(0.0, self.minutes * 60 - (now - self.since))

    def expired(self, now=None) -> bool:
        """配置开着、但已经开过 30 分钟（重载也不重新计时）→ True"""
        try:
            return bool(self.read()) and self.left(now) <= 0
        except Exception:  # noqa: BLE001
            return False


class _SeenMask:
    """（v0.7.0「这一阵」）fk.SeenGroups 要的 masker：见过的群按群聊节奏的群 key（「平台实例:群号」）存（原号只在本插件的数据目录里）；
    给面板的 ref 跟「各个群」那一行同一个写法（Privacy.gref：g: + 12 个字母），按钮带回来 from_ref 逐个比着认"""

    def __init__(self, pm):
        self.pm = pm

    def key(self, kind, gk):
        pid, _, gid = str(gk or "").rpartition(":")
        return self.pm.gref(gid, self.pm.pt(pid)) if gid else ""

    def gid(self, gk):
        return self.pm.gk(gk)

    @staticmethod
    def reveal(ref):
        return None  # ref 表里登记的是群号、不是群 key：一律逐个比（from_ref 的第二条路）


def _hook(name, **kw):
    """（B4）挂新钩子：filter 上有这个装饰器才挂（两版都有，但 metadata 允许的 4.29.0～4.29.3 不一定有）；没有 / 出错 → 原样返回函数，什么都不注册"""
    deco = getattr(filter, name, None)
    if not callable(deco):
        return lambda fn: fn
    try:
        return deco(**kw)
    except Exception:  # noqa: BLE001
        return lambda fn: fn


def _bare(event):
    """这条是不是光发了「省token」（唤醒前缀 AstrBot 已经去掉了）"""
    s = (
        re.sub(r"\s+", "", (getattr(event, "message_str", "") or ""))
        .lstrip("/／")
        .lower()
    )
    return s == CMD.lower()


class _Arrive(filter.CustomFilter):
    """唤醒检查那一步 AstrBot 会对每条消息调一次：趁这时候让攒一攒记一笔「他发了一条」（这时图还没下载）。
    永远放行，不影响别的。"""

    def filter(self, event, cfg):
        p = _LIVE
        if (
            p is not None and notice_of(event) is None
        ):  # 撤回 / 戳一戳这类通知不是有人说了一句
            try:
                p.gather.arrive(event)
            except Exception:
                pass
        return True


class _NotBare(filter.CustomFilter):
    """挂在指令组上：光发「/省token」时别让 AstrBot 回「参数不足」，交给下面的「看状态」
    （过滤器每条消息都跑；这里出错 AstrBot 会把错误发到群里并停掉这条，所以一律兜住）"""

    def filter(self, event, cfg):
        try:
            return not _bare(event)
        except Exception:
            return True


class _OnlyBare(filter.CustomFilter):
    """光发「/省token」（被唤醒的）= 看状态"""

    def filter(self, event, cfg):
        try:
            return bool(getattr(event, "is_at_or_wake_command", False)) and _bare(event)
        except Exception:
            return False


class FatfishAlive(Star):
    """鱼力max · 活人感"""

    def __init__(self, context: Context, config: AstrBotConfig = None):
        super().__init__(context)
        global _LIVE
        self.config = config if config is not None else {}
        self.pkg_name = PLUGIN_NAME  # 各模块问会话开关、钩子开关时要用（modules 不引 main）
        self.sp = None  # （B4）问会话开关读的 SharedPreferences：None = AstrBot 的那个（单测换成假的）
        self.turns = fk.BusyTracker(ttl=BUSY_TTL)  # （B4）on_agent_begin 记上、on_agent_done 清掉：「这个会话正在回」
        self._ns_broken = False  # （B4）按轮关流式读回不对（这个 AstrBot 不认）：自检照旧报冲突
        self._ns_day = ""  # 「流式开着、改成整段发」那句日志一天说一次
        try:
            self.data_dir = Path(StarTools.get_data_dir(PLUGIN_NAME))
        except Exception:
            self.data_dir = Path(os.getcwd()) / "data" / "plugin_data" / PLUGIN_NAME
        self.data_dir.mkdir(parents=True, exist_ok=True)
        # 隐私打码（alive-03）：盐只存在本插件的数据目录（v0.6.1 起，插件市场规则：只写自己的 plugin_data/<插件名>/），写不了只在内存里；
        # 排障显示原号开着超过 30 分钟就当它关了（复查 S1：开始时间记在存档里，重载 / 重启不重新计时；配置先关再开才重新计时）
        self.raw_ids = _RawIdsSwitch(
            lambda: truthy(self.sub("alive").get("debug_raw_ids"), False), RAW_IDS_MIN,
            meta=self._raw_meta, mark=self._raw_mark,
        )
        self.mask = Privacy.from_dir(self.data_dir, raw=self.raw_ids)
        self._scrub = self._install_scrubber()  # 构造时就装上：迁移那几条日志也过兜底
        self._full_logged = {}  # 面板「显示完整号码」：哪种操作 → 上次写日志的时间
        self.trace = TR.Ring()  # （B13 alive-ux-02）最近没回的 @ / 私聊：卡在哪一关（只在内存里，重启就清）
        # （B3）跟 AstrBot 配置里 timezone 走的钟：账本分天、每日备份的日期都用它（AstrBot 没配 → 北京时间，不用机器本地时区）
        self.clock = fk.Clock(self.context)
        self.caps = self._probe_caps()  # （B4）开机探一遍 AstrBot 有什么（initialize 里再探一次）
        self.store = StateStore(
            self.data_dir,
            warn=lambda m: logger.warning(f"{TAG} [存档] {m}"),
            write_json=self._write_state,
            load_json=self._load_state,
        )
        try:  # （复查 S1）存档有了：「排障显示原号」按存档里记的开始时间算（配置关着就清掉记的时间）
            self.raw_ids.left()
        except Exception:  # noqa: BLE001
            pass
        # （v0.7.0 统一做法十一.4「这一阵」）面板设的临时设置：fk.Holds 存进 state.json 的 holds 一节（到点懒失效、重启照算；
        # 群键是群的 ref，存档里不放原号）；见过的群：fk.SeenGroups（选群下拉用，重启不空；原号只在本插件的数据目录里，跟着下一次写盘写）；
        # 面板改配置：fk.ConfEdit（要 _schema，用的时候再建；面板改过的记在 panel_conf 一节）
        self.holds = fk.Holds(self.store, kinds=HOLD_KINDS, clock=self.clock, on_change=self._hold_log)
        self.seen = fk.SeenGroups(self.store, _SeenMask(self.mask), kind="g", show=self.mask.gk, lazy=True)
        self._hk = {}  # 群聊节奏的群 key → 「这一阵」的群键（ref）：算过的记在内存里
        self._conf = None
        self.spend = SpendMod(self)  # （B3）额外调模型的账本：判断 / 尾巴含糊 / 冷场收尾 / 空回救援
        self.shared = Shared()
        self._yield_found, self._yield_at, self._yield_logged = [], 0.0, None
        self._yield_skip = {}  # （B9）刚卸载的插件名 -> 排除到什么时候（on_plugin_unloaded 来时它在列表里还算启用着）
        self._saver = None
        self._closed = False
        self.selfcheck_last = None  # （v0.5.0）上一次自检的结果（面板「自检」、/活人感 看）
        # （B12）体检：上一次全局的结果（面板 alive.checkup）、按场合的缓存（"" = 全局 / 群 key）、30 秒限频、开机日志去重
        self._t0 = time.time()
        self.checkup_last = None
        self._ck_cache = {}
        self._ck_rate = {}
        self._ck_logged = set()
        self._ck_head = ""
        self._sess_facts, self._sess_at = None, 0.0  # 「会话开关」那一项（异步查的，缓存 60 秒）
        self._seen = {}  # 最近有消息的会话：群 key / 私聊 UMO → {umo, kind, t, n}（只在内存里）
        self._notice_at = {}  # QQ 通知最近一次收到的时间：recall / typing / poke（只在内存里）
        self._platform_loaded = False
        self._quiet_cache = (None, None)  # （v0.5.0）免打扰：(配置, 解析好的)
        self._quiet_asked = {}  # （v0.5.0）别的插件 ask() 被免打扰挡下：在哪 -> 上次写日志的时间（10 分钟写一次，免得半夜刷屏）
        try:
            self._schema = json.loads(
                (Path(__file__).parent / "_conf_schema.json").read_text(encoding="utf-8")
            )
        except Exception:  # noqa: BLE001  读不到只是面板上少了中文名
            self._schema = {}
        # 先建省 token（群聊节奏要用它），其余的顺序无所谓
        self.budget = BudgetMod(self)
        self.gather = GatherMod(self)
        self.rhythm = RhythmMod(self)
        self.guard = GuardMod(self)
        self.send = SendMod(self)
        self.stats = (self.store.get("alive").get("stats")) or {}
        self.yield_log = list(self.store.get("alive").get("yield_log") or [])[-20:]
        self.store.register(
            "alive", lambda: {"stats": self.stats, "yield_log": self.yield_log[-20:]}
        )
        _LIVE = self
        # （B11）几步升级 / 迁移改了配置都经 _save_config 存；「显示货币」那一步先改、不单独存，跟后面几步一起只存一次
        self._cfg_pending = False
        self._currency_pending = False  # （复查 S15）「显示货币」改成美元了、配置还没真存上：存上了才打 currency_checked
        self._restored_noted = False  # （复查 N2）「存档是恢复来的、这次不做一次性配置升级」只说一次
        self._cfg_wait = {}  # （v0.6.1）第一次加载的这次运行里还没看到实例的旧插件：分组 → 旧插件名（它晚加载好了再搬它的配置）
        self._migrate_currency()  # （B11）「显示货币」：新装按人民币显示，升级上来的第一次加载写成美元（只做一次）
        self._migrate_config()
        self._migrate_preset()  # 要在搬旧配置之后：搬进来的也算「以前改过的」
        self._migrate_split()  # （B10）「自己分段」：新装开着，升级上来的第一次加载写成关（只做一次）
        self._migrate_judge()  # （v0.7.0）「接话判断用哪个模型」挪到配置最上面：老位置填过的搬上去（只做一次）
        if self._cfg_pending:  # 前面改了配置、后面几步都没存：存一次
            try:  # （复查 S15）存不上不能连累插件加载（没打标记，下次加载再试）
                self._save_config()
            except Exception as e:  # noqa: BLE001
                logger.warning(f"{TAG} 升级时存配置失败（不影响使用，下次加载再试）：{e!r}"[:200])
        try:
            self._faq = doctor.faq_map()  # （v0.7.0 十.1）体检里要处理 / 建议的项下面带 README「常见问题」对应的那一条
        except Exception as e:  # noqa: BLE001  对照表出错不能连累插件加载
            self._faq = {}
            logger.warning(f"{TAG} 「常见问题」对照表读不出来：{e!r}"[:200])
        self._register_web()

    async def initialize(self):
        self._scrub = self._install_scrubber()  # 日志兜底（热重载的新实例重新装一遍：只留一个、开关是新实例的）
        self._privacy_notes()
        self.ensure_loops()
        self.yield_reasons()  # 开机就查一次让路，日志里留一笔
        logger.info(
            f"{TAG} v{VERSION} 已启用（档位：{self.preset_name()}）：攒一攒{self._tag('gather')} · 群聊节奏{self._tag('rhythm')} · "
            f"省 token{self._tag('budget')} · 兜底{self._tag('guard')} · 发消息{self._tag('send')}"
        )
        self.caps = self._probe_caps()  # （B4）这时候 AstrBot 都起来了：再探一次
        logger.info(f"{TAG} [能力] {self.caps_line()}")
        if self.alive_on():
            self.run_selfcheck(log=True)  # （v0.5.0）启动自检：AstrBot 自己的设置里跟活人感打架的，写进日志（热重载也会再查一遍）
            await self.checkup_boot()  # （B12）体检：日志只写问题行（AstrBot 设置那几条上面 [自检] 写过了）
        self._welcome()  # （ux-07）第一次加载：日志多三行（面板在哪、/活人感、自检结论），只写一次
        self._tz_note()
        self._store_note()  # （B3）存档读坏了用了备份 / 读不了只读：开机说一声
        self.gather.upgrade_note()  # （B3）尾巴含糊不再默认问对话模型：没配判断模型的说一次

    # ───────── 存档读写（B3：注入给 core/state.StateStore）─────────
    def _write_state(self, path, data):
        """写存档（事件循环里、后台线程里都会调）：fishkit 的原子写（临时文件 + fsync + 替换），每天第一次写之前把旧的复制一份
        到 backups/（留 3 份，日期跟 AstrBot 时区）；旧文件是坏的就隔离成 .broken。写不成 → False（不往外抛）"""
        return fk.atomic_write_json(path, data, clock=self.clock)

    @staticmethod
    def _load_state(path):
        """读存档 → (数据, 怎么来的)：读坏了改名 .broken、用最近的备份；被独占读不了 → unreadable（StateStore 只读）。
        开机这一次多等一会儿（约 5 秒，fishkit JsonStore 开机也是这样）再进只读"""
        return fk.load_json(path, None, tries=34)

    def _store_note(self):
        try:
            h = self.store.health()
            if h:
                logger.warning(f"{TAG} [存档] {h}")
        except Exception:  # noqa: BLE001
            pass

    def store_state(self):
        """面板总览：存档的情况（不带文件名里的日期串）"""
        lf = str(getattr(self.store, "loaded_from", "") or "")
        return {
            "from": lf.split(":", 1)[0] if lf else "",
            "readonly": bool(getattr(self.store, "readonly", False)),
            "health": self.store.health(),
        }

    # ───────── 第一次加载的引导（ux-07）─────────
    def welcome_lines(self):
        """第一次加载时日志里多写的三行（不带号码、不带名字）：面板在哪、发「/活人感」看状态、自检的结论"""
        res = self.selfcheck_last
        if res is not None:
            sc = SC.summary(res)
            if not res.get("conflicts") and not res.get("suggests"):
                sc += "（以后发「/活人感 自检」能再查）"
        else:
            sc = "总开关关着，这次没查（打开后重载插件会自动查，也可以发「/活人感 自检」）"
        panel = (f"面板在 {PANEL_AT}（最上面一句话说正不正常，点「体检明细」看细的、每条下面有「去改」；"
                 "「这一阵」能临时让它先别主动说话；最近没回的 @ / 私聊也在里面）"
                 if self.web_ok() else NOWEB_GUIDE)  # （复查 S8）没有面板接口就别让人去面板
        return [
            panel,
            "发「/活人感」看它在不在干活（AstrBot 管理员才能用）；配置（" + fk.card_where("config", plugin=PLUGIN_NAME, name=DISPLAY_NAME)["text"]
            + "）默认只露出档位、接话判断用哪个模型、免打扰时段三项，其余在「显示高级项」和「还要调别的」里（收起来照样生效）",
            f"自检结论：{sc}",
        ]

    def _welcome(self):
        """（ux-07）存档 meta 里还没有 welcomed：日志多写三行，写完打标记（只写一次；升级上来的也看一次，
        顺带知道配置页现在默认只露三项）。存不上盘就下次再写。→ True = 这次写了"""
        try:
            meta = self.store.data.setdefault("meta", {})
            if not isinstance(meta, dict) or meta.get("welcomed"):
                return False
            for tip in self.welcome_lines():
                logger.info(f"{TAG} [上手] {tip}")
            meta["welcomed"] = VERSION
            self.store.save(force=True)
            return True
        except Exception as e:  # noqa: BLE001  引导出错不能连累插件加载
            logger.debug(f"{TAG} [上手] 引导日志出错：{e!r}"[:200])
            return False

    def _tz_note(self):
        """「免打扰按哪个时区」留空、又设了免打扰时段：说一次「现在跟 AstrBot 的时区」（以前留空是按服务器时间）。只说一次"""
        try:
            meta = self.store.data.setdefault("meta", {})
            if not isinstance(meta, dict) or meta.get("quiet_tz_astrbot_noted"):
                return False
            q = self.quiet_now()
            if not q.get("spans") or q.get("tz_from") != "astrbot":
                return False
            logger.info(
                f"{TAG} [免打扰] 「免打扰按哪个时区」留空：按 AstrBot 的时区算（{q['tz']}；以前留空是按服务器时间）。"
                "要换时区：" + _where("astrbot:timezone")
            )
            meta["quiet_tz_astrbot_noted"] = VERSION
            self.store.save(force=True)
            return True
        except Exception as e:  # noqa: BLE001
            logger.debug(f"{TAG} [免打扰] 时区提示出错：{e!r}"[:200])
            return False

    # ───────── 给各模块用的 ─────────
    def sub(self, name):
        return Sub(self.config, name)

    def module_path(self):
        return type(self).__module__

    def save(self, force=False):
        self.store.save(force)
        self.ensure_loops()

    def ensure_loops(self):
        if self._closed:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._saver is None or self._saver.done():
            self._saver = loop.create_task(self._save_loop())
        self.rhythm.start()

    async def _save_loop(self):
        """后台每 5 秒：脏了就存。序列化在事件循环里做完，写盘（每日备份、fsync、替换）放进线程（B3）"""
        while not self._closed:
            await asyncio.sleep(5)
            if self.store.dirty:
                try:
                    await self.store.save_async()
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # noqa: BLE001  存档出错不能把循环停掉
                    logger.warning(f"{TAG} [存档] 后台存档出错：{e!r}"[:200])

    async def terminate(self):
        global _LIVE
        self._closed = True
        if _LIVE is self:
            _LIVE = None
        self.rhythm.close()
        try:
            self.send.close()  # （B9 alive-C3）「正在输入」的小任务停掉
        except Exception:  # noqa: BLE001
            pass
        if self._saver:
            self._saver.cancel()
        self.store.save(force=True)  # 后台线程正在写的话先等它写完（同一把锁），再写最新的这一版
        try:  # 最后摘日志兜底（热重载会新建实例，不摘会越装越多）
            fk.remove_log_scrubber(PLUGIN_NAME, logger=self._scrub_logger())
        except Exception:  # noqa: BLE001
            pass

    # ───────── 隐私：日志兜底 / 面板「显示完整号码」（alive-03）─────────
    def _scrub_logger(self):
        """本插件专属的 logger（astrbot.plugin.<名字>）；拿到的是全局 logger（老版本 / 单测里直接 new 的）→ None：
        不往全局 logger 上装，免得把别的插件的日志也改了（fishkit 会按插件名自己去拿专属的）"""
        lg = getattr(self, "logger", None)
        return lg if str(getattr(lg, "name", "")).startswith("astrbot.plugin.") else None

    def _install_scrubber(self):
        """日志兜底：漏网的 5 位以上数字换成 [号]（traceback 也算）；排障显示原号开着时不换。装不上 → None（逐处打码照常）"""
        try:
            return fk.install_log_scrubber(
                PLUGIN_NAME, logger=self._scrub_logger(), show_raw=self.raw_ids
            )
        except Exception:  # noqa: BLE001  日志兜底装不上不能连累插件加载
            return None

    def _privacy_notes(self):
        """开机时说一次：兜底没装上 / 盐只在内存里 / 排障显示原号开着（都不带号码）"""
        try:
            if self._scrub is None:
                logger.warning(
                    f"{TAG} [隐私] 日志兜底没装上（这个 AstrBot 版本拿不到插件专属的 logger）：逐处打码照常，漏网的长数字不会再替换"
                )
            if self.mask.salt_from == "memory":
                logger.warning(f"{TAG} [隐私] 编号的盐写不进数据目录：只在内存里，重启后「群#」「人#」编号会整体变")
            if self.raw_ids():
                left = max(1, int(self.raw_ids.left() // 60))
                logger.warning(
                    f"{TAG} [隐私] 「排障：日志里临时带上原号」开着：日志里的编号后面带原号（还有 {left} 分钟自动失效），贴日志前记得关："
                    + _where("plugin:alive.debug_raw_ids")
                )
            elif self.raw_ids.expired():  # （复查 S1）配置还开着、但已经开过 30 分钟：重载也不重新计时
                logger.info(
                    f"{TAG} [隐私] 「排障：日志里临时带上原号」开过 {RAW_IDS_MIN} 分钟了，已自动当关了（重载不重新计时）；还要用：先关掉、保存，再打开 "
                    + _where("plugin:alive.debug_raw_ids")
                )
        except Exception:  # noqa: BLE001
            pass

    def _raw_meta(self):
        """（复查 S1）「排障显示原号」记开始时间用的存档 meta；存档还没建好 → None"""
        st = getattr(self, "store", None)
        if st is None:
            return None
        meta = st.data.setdefault("meta", {})
        return meta if isinstance(meta, dict) else None

    def _raw_mark(self):
        try:
            self.store.mark()
        except Exception:  # noqa: BLE001
            pass

    def _note_full(self, what):
        """面板打开了完整号码显示（state?full=1 / reveal）：同一种 5 分钟只记一条，不带号码"""
        now = time.time()
        if now - self._full_logged.get(what, 0) >= FULL_LOG_SEC:
            self._full_logged[what] = now
            logger.info(f"{TAG} [隐私] 面板打开了完整号码显示（{what}）")

    def _save_config(self):
        """（B11）升级 / 迁移那几步改了插件配置：存一次（WebUI 的 AstrBotConfig 才有 save_config；单测里的普通 dict 没有就不存），
        「还没存」的标记清掉"""
        if hasattr(self.config, "save_config"):
            self.config.save_config()
        self._cfg_pending = False
        if getattr(self, "_currency_pending", False):  # （复查 S15）「显示货币」写成美元这一步：配置真存上了才打标记
            self._currency_pending = False
            self.store.data.setdefault("meta", {})["currency_checked"] = VERSION
            self.store.save(force=True)

    def _store_unsure(self):
        """（复查 S16 / N2）一次性升级（搬旧配置、档位、自己分段、显示货币）要不要改配置，看存档这次是怎么读来的：
        "readonly" = 读不了（只读，meta 是空的）：什么都不动、不打标记，下次读得了再说；
        "restored" = 读坏了（从备份恢复 / 从空的开始）：看不出是不是升级上来的，只打标记、不改配置（免得把他后来自己改的盖回去）；
        "" = 正常读到 / 新装：照旧"""
        if getattr(self.store, "readonly", False):
            return "readonly"
        lf = str(getattr(self.store, "loaded_from", "") or "")
        if lf == "broken" or lf.startswith("backup"):
            if not self._restored_noted:
                self._restored_noted = True
                logger.info(f"{TAG} [存档] 存档是恢复来的：这次不做一次性的配置升级（搬旧配置、档位、自己分段、显示货币），配置照你现在的")
            return "restored"
        return ""

    def _migrate_config(self):
        """第一次加载：旧三个插件的配置里改过的项，搬进新插件对应的分组（新插件里已经改过的不动）。只试一次。
        （v0.6.1）只从还装着的旧插件实例上的 config 拿（AstrBot 给它的那份），没装 / 停用的跳过，不再读 data/config 里的文件
        （插件市场规则：只碰自己的目录）。这次运行里比本插件晚加载的旧插件，等它加载好了再搬（on_plugin_loaded → _migrate_late）"""
        meta = self.store.data.setdefault("meta", {})
        if meta.get("config_migrated"):
            return
        how = self._store_unsure()
        if how == "readonly":  # （复查 S16）存档读不了：不动用户配置（这次 meta 是空的，看不出搬没搬过）
            return
        meta["config_migrated"] = True
        if how:  # （复查 N2）存档是恢复来的：只打标记
            self.store.save(force=True)
            return
        self._cfg_wait = dict(OLD_PLUGINS)
        self._move_old_config()

    def _old_conf(self, old, md=None):
        """（v0.6.1）旧插件装着时它实例上的配置 → dict；没装 / 停用了（AstrBot 不建实例）/ 实例上没有 config → None。
        md：on_plugin_loaded 给的那个插件（不给就按名字找）"""
        try:
            if md is None:
                md = self.context.get_registered_star(old)
            if md is None:
                md = next((x for x in (self.context.get_all_stars() or [])
                           if old in (getattr(x, "name", None), getattr(x, "root_dir_name", None))), None)
            cfg = getattr(getattr(md, "star_cls", None), "config", None)
            if isinstance(cfg, dict) or (cfg is not None and hasattr(cfg, "items")):
                return dict(cfg)
        except Exception:  # noqa: BLE001  拿不到当没装
            pass
        return None

    def _move_old_config(self, md=None):
        """从还在等的旧插件（_cfg_wait）里搬配置：md=None → 现在看得到实例的都搬；给了 md → 只看它。→ 搬了什么"""
        wait = self._cfg_wait
        if not wait:
            return {}
        try:
            if md is not None:
                names = {str(getattr(md, a, "") or "") for a in ("name", "root_dir_name")} - {""}
                groups = {g: o for g, o in wait.items() if o in names}
            else:
                groups = dict(wait)
            got = {}
            for g, o in groups.items():
                c = self._old_conf(o, md)
                if c is not None:
                    got[o] = c
                    wait.pop(g, None)
            if not got:
                return {}
            schema = self._schema or json.loads((Path(__file__).parent / "_conf_schema.json").read_text(encoding="utf-8"))
            moved = migrate_config(self.config, got, schema, groups={g: o for g, o in groups.items() if o in got})
            if moved:
                self._save_config()
                self.store.save(force=True)
                logger.info(
                    f"{TAG} 把旧插件配置里改过的项搬过来了："
                    + "；".join(f"{g}（{'、'.join(d)}）" for g, d in moved.items())
                )
            return moved
        except Exception as e:
            logger.warning(
                f"{TAG} 搬旧配置失败（不影响使用，新配置都是默认值）：{e!r}"[:200]
            )
            return {}

    def _migrate_late(self, md):
        """（v0.6.1）第一次加载的这次运行里，旧插件比本插件晚加载好：这时再搬它的配置；搬进来的有档位管的项、档位还是「默认」→
        照 _migrate_preset 改成「自定义」（按以前改的走）"""
        if self._closed or not self._cfg_wait or md is None:
            return
        try:
            if self._move_old_config(md):
                self._preset_fix()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 档位的升级检查出错（不影响使用）：{e!r}"[:200])

    def _preset_fix(self):
        """档位还是「默认」、档位管的项里有改过的 → 档位设成「自定义」、存配置、日志说一次 → 改了哪几项（[] = 不用动）"""
        changed = upgrade_preset(self.config)
        if changed:
            self._save_config()
            names = []
            for ref in changed:
                g, _, k = ref.partition(".")
                try:
                    names.append(self._schema[g]["items"][k]["description"].replace("（档位管）", ""))
                except Exception:  # noqa: BLE001
                    names.append(ref)
            logger.info(
                f"{TAG} 升级到 v{VERSION}：档位管的项里你以前改过「{'、'.join(names)}」→ 档位设成「自定义」，"
                "跟以前一样按你填的走（想用档位：配置最上面「档位」换成安静 / 默认 / 话多）"
            )
        return changed

    def _migrate_preset(self):
        """（v0.5.0）升级的那一次：AstrBot 给新加的「档位」补的是「默认」；可档位管的 12 项里你以前改过的话，
        「默认」档会把你改的盖掉 —— 那就把档位设成「自定义」，行为跟以前一样。只试一次（存档里打标记）；存盘失败下次再试"""
        meta = self.store.data.setdefault("meta", {})
        if meta.get("preset_checked"):
            return
        how = self._store_unsure()
        if how == "readonly":  # （复查 S16）存档读不了：不动用户配置
            return
        if how:  # （复查 N2）存档是恢复来的：只打标记
            meta["preset_checked"] = VERSION
            self.store.save(force=True)
            return
        try:
            self._preset_fix()
            meta["preset_checked"] = VERSION
            self.store.save(force=True)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 档位的升级检查出错（不影响使用）：{e!r}"[:200])

    def _migrate_split(self):
        """（B10 alive-send-01）「自己分段」是新功能：新装（存档还不存在）照默认开着；升级上来的（以前就有存档）第一次加载把它写成关，
        行为跟以前一样，日志 / 面板提示一次「可以打开，打开后建议关掉 AstrBot 的分段回复」。照 _migrate_preset 的先例只写一次配置
        （存档 meta 打标记；存盘失败下次再试）；存档读不了（只读）这次不动。注意：WebUI 的配置页要是升级前就开着、在那个页面上
        再点一次保存，会把这一项盖回默认（开）—— 日志里写明"""
        meta = self.store.data.setdefault("meta", {})
        if meta.get("self_split_checked"):
            if meta.get("self_split_off"):
                self.send.split_note = SPLIT_TIP
            return
        how = self._store_unsure()
        if how == "readonly":
            return
        try:
            # （复查 N2）只有正常读到的老存档才算「升级上来的」；读坏了恢复来的看不出来，配置不动
            upgraded = not how and str(getattr(self.store, "loaded_from", "") or "missing") not in ("missing",)
            changed = False
            send = self.config.get("send") if hasattr(self.config, "get") else None
            if upgraded and isinstance(send, dict) and send.get("self_split", True) is not False:
                send["self_split"] = False
                changed = True
                self._save_config()
            meta["self_split_checked"] = VERSION
            meta["self_split_off"] = changed
            self.store.save(force=True)
            if changed:
                self.send.split_note = SPLIT_TIP
                logger.info(
                    f"{TAG} [发消息] 升级：{SPLIT_TIP}。（WebUI 的配置页要是升级前就开着，在那个页面上再点保存会把这一项盖回默认「开」）"
                )
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 「自己分段」的升级检查出错（不影响使用）：{e!r}"[:200])

    def _migrate_judge(self):
        """（v0.7.0 统一做法十.7）「接话判断用哪个模型」提到配置最上面（alive.judge_provider_id，默认露出），老位置 rhythm.judge_provider_id
        不在配置页显示了。读的时候新位置优先、空了才看老位置（core/conf.MOVED_UP），不搬也照样生效；搬上去是为了配置页上看得见、能改：
        升级上来的（以前就有存档）老位置填过、新位置空着 → 搬上去、老位置清空。只做一次（存档 meta 打标记，不跟着别的几步一起存）；
        存档读不了（只读）这次不动"""
        meta = self.store.data.setdefault("meta", {})
        if meta.get("judge_moved"):
            return
        how = self._store_unsure()
        if how == "readonly":
            return
        try:
            upgraded = not how and str(getattr(self.store, "loaded_from", "") or "missing") not in ("missing",)
            a = self.config.get("alive") if hasattr(self.config, "get") else None
            r = self.config.get("rhythm") if hasattr(self.config, "get") else None
            old = str(r.get("judge_provider_id") or "").strip() if isinstance(r, dict) else ""
            if upgraded and old and isinstance(a, dict) and not str(a.get("judge_provider_id") or "").strip():
                a["judge_provider_id"] = old
                r["judge_provider_id"] = ""
                self._save_config()
                logger.info(f"{TAG} 升级：「接话：判断用哪个模型」挪到了配置最上面「接话判断用哪个模型」，你选的模型一起搬过去了")
            meta["judge_moved"] = VERSION
            self.store.save(force=True)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 「接话判断用哪个模型」的升级检查出错（不影响使用：老位置照样生效）：{e!r}"[:200])

    def _migrate_currency(self):
        """（B11 alive-budget-12）「显示货币」是新加的、只管金额怎么写（配置单位一律美元）：新装（存档还不存在）照默认按人民币显示；
        升级上来的（以前就有存档）第一次加载写成美元，看到的数跟以前一样。照 _migrate_split 的先例只写一次配置（存档 meta 打标记；
        存盘失败下次再试）；存档读不了（只读）这次不动。WebUI 的配置页要是升级前就开着、在那个页面上再点保存，会把这一项盖回默认
        （人民币）—— 日志里写明"""
        meta = self.store.data.setdefault("meta", {})
        if meta.get("currency_checked"):
            return
        how = self._store_unsure()
        if how == "readonly":
            return
        try:
            # （复查 N2）只有正常读到的老存档才算「升级上来的」；读坏了恢复来的看不出来，配置不动
            upgraded = not how and str(getattr(self.store, "loaded_from", "") or "missing") not in ("missing",)
            changed = False
            bg = self.config.get("budget") if hasattr(self.config, "get") else None
            if upgraded and isinstance(bg, dict) and str(bg.get("currency", "CNY") or "CNY").strip().upper() == "CNY":
                bg["currency"] = "USD"
                changed = True
                self._cfg_pending = True  # 不单独存：跟后面几步一起只存一次（__init__ 里最后看一眼还没存就存）
                self._currency_pending = True  # （复查 S15）配置真存上了（_save_config）才打 currency_checked，存不上下次再试
            else:
                meta["currency_checked"] = VERSION
                self.store.save(force=True)
            if changed:
                logger.info(
                    f"{TAG} [省token] 升级：新加的「显示货币」照以前按美元显示（想看人民币：{_where('plugin:budget.currency')} 选人民币，"
                    "「汇率」按需要改）。WebUI 的配置页要是升级前就开着，在那个页面上再点保存会把这一项盖回默认「人民币」"
                )
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 「显示货币」的升级检查出错（不影响使用）：{e!r}"[:200])

    # ───────── 档位 / 免打扰 / 自检（v0.5.0）─────────
    def preset_key(self):
        return preset_of(self.config)

    def preset_name(self):
        return PRESET_NAME.get(self.preset_key(), "自定义")

    def quiet_tz_name(self):
        """免打扰按哪个时区 → (时区名, 从哪来)。填了用填的（"config"）；留空 = 跟 AstrBot 配置里的 timezone（"astrbot"，
        两版默认 Asia/Shanghai；读法照 AstrBot 给模型「现在」用的，见 fishkit.astrbot_tz_name）；AstrBot 也没配 → ""（"server"：
        core/quiet.make_tz("") 按服务器时间，跟以前留空一样）。配置的默认值照旧是 Asia/Shanghai（老用户不变）"""
        v = self.sub("alive").get("quiet_tz", "Asia/Shanghai")
        name = str(v if v is not None else "").strip()
        if name:
            return name, "config"
        try:
            astr = str(fk.astrbot_tz_name(self.context) or "").strip()
        except Exception:  # noqa: BLE001  读不到 AstrBot 的配置：当它没配
            astr = ""
        return (astr, "astrbot") if astr else ("", "server")

    def quiet_now(self, now=None):
        """现在在不在免打扰 → {"on", "span", "left_min", "spans", "tz", "tz_from", "at_too", "bad"}（配置没变就不重新解析）
        tz_from：config = 按「免打扰按哪个时区」填的；astrbot = 那项留空、跟 AstrBot 的时区；server = 都没有、按服务器时间。
        （复查 S12）也是给兄弟插件的公开方法（fishkit.family_may_speak 问它）：不往外抛 —— 出错 → on=False（多一个 error）、
        记一条 debug；总开关关着 → on=False（活人感什么都不管，免打扰也不算数；时段那几样照样给）"""
        try:
            st = self._quiet_state(now)
        except Exception as e:  # noqa: BLE001
            logger.debug(f"{TAG} [免打扰] 判断出错（当不在免打扰）：{e!r}"[:200])
            return {"on": False, "span": "", "left_min": 0, "spans": [], "tz": "", "tz_from": "", "at_too": False,
                    "bad": [], "error": True}
        try:  # （v0.7.0「这一阵」）面板设的临时免打扰（所有群）：就当现在在免打扰时段里（被 @ 回不回照配置）
            u = self._dnd_until(now)
            if u:
                st = Q.merge_temp(st, u, now, fk.until_text(u, now, self.clock))
        except Exception as e:  # noqa: BLE001
            logger.debug(f"{TAG} [免打扰] 读临时免打扰出错（当没设）：{e!r}"[:200])
        try:
            if st.get("on") and not self.alive_on():
                st["on"], st["off"] = False, True
        except Exception:  # noqa: BLE001
            pass
        return st

    def _quiet_state(self, now=None):
        a = self.sub("alive")
        raw = a.get("quiet_hours") or []
        tzname, tz_from = self.quiet_tz_name()
        key = (json.dumps(raw, ensure_ascii=False, default=str), tzname, tz_from)
        if self._quiet_cache[0] != key:
            spans, bad = Q.parse(raw)
            tz, label, ok = Q.make_tz(tzname)
            if bad or not ok:
                src = " AstrBot 的时区" if tz_from == "astrbot" else "时区"
                logger.warning(
                    f"{TAG} [免打扰] "
                    + (f"看不懂的时段跳过了：{'、'.join(bad)}（写成 01:00-07:00 这种）" if bad else "")
                    + ("；" if bad and not ok else "")
                    + (f"认不出{src}「{tzname}」，按北京时间算" if not ok else "")
                )
            self._quiet_cache = (key, (spans, bad, tz, label))
        spans, bad, tz, label = self._quiet_cache[1]
        st = Q.state(now, spans, tz) if spans else {"on": False, "span": "", "left_min": 0}
        st.update(
            spans=[Q.span_text(a_, b_) for a_, b_ in spans],
            tz=label,
            tz_from=tz_from,
            at_too=truthy(a.get("quiet_at_too"), False),
            bad=list(bad),
        )
        return st

    def note_quiet(self):
        """免打扰拦下了一次（面板「今天」）"""
        day = time.strftime("%Y-%m-%d")
        if self.stats.get("day") != day:
            self.stats.clear()
            self.stats["day"] = day
        self.stats["quiet"] = int(self.stats.get("quiet", 0)) + 1
        self.save()

    def _quiet_stop(self, event):
        """要叫模型之前（v0.5.0）：免打扰时段里，群里没人找它的（别的插件 / AstrBot 主动回复让它自己说的）不说；
        有人 @ / 引用 / 用唤醒词叫它的照回，「免打扰时被 @ 也不回」开着才拦（只叫名字、没 @ 的不算找它：群聊节奏那边就不接了）。私聊不管。→ True = 拦下了"""
        try:
            if self._is_private(event):
                return False
            q = self.quiet_now()
            why = Q.stop_why(
                q,
                kind=event.get_extra("fatfish_kind"),
                woken=bool(getattr(event, "is_at_or_wake_command", False)),
            )
            if not why:
                return self._hush_stop(event)  # （v0.7.0「这一阵」）先别主动说话：只管这个群，被 @ 一定回
            lm, pt = self.mask.log, self.mask.ptype_of(event)
            gid, name = event.get_group_id(), event.get_sender_name()
            names = member_names(self.shared.recent, f"{event.get_platform_id()}:{gid}", [name])
            said = f"{lm.gid(gid, pt)} {lm.who(name, event.get_sender_id(), pt)}"
            said += f"「{self.mask.clean(event.message_str, names, 20)}」"
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} [免打扰] 判断出错（这条照常）：{e!r}"[:200])
            return False
        try:
            release_angel(self.context, event, "活人感拦下（免打扰）")  # 跟天使之心一起装：替它把这一轮记成结束
            event.stop_event()
        except Exception as e:  # noqa: BLE001  停不下来就照常回
            logger.warning(f"{TAG} [免打扰] 拦这一轮出错（这条照常）：{e!r}"[:200])
            return False
        try:
            self.note_quiet()
            logger.info(f"{TAG} [免打扰] {said} → 不回（{why}；{q['span']} {q['tz']}）")
        except Exception:  # noqa: BLE001  记数 / 日志出错不影响已经拦下
            pass
        self.note_miss(event, "quiet", why=f"免打扰时段（{q.get('span', '')} {q.get('tz', '')}）：{why}")  # （B13）没人找它的不记
        return True

    def _quiet_for(self, kind, conv, where):
        """给别的插件的 ask()：免打扰时段里，群里主动说话（冒泡 / 插话 / 接话）说不行 → 原因 / ""。私聊、有人找它的不管。
        （v0.7.0「这一阵」）面板给这个群（或所有群）设了「先别主动说话」也说不行"""
        try:
            if not self.alive_on():
                return ""
            q = Q.ask_why(self.quiet_now(), kind, conv, where)
            if q or str(kind) in ("private", "direct"):
                return q
            p = fk.parse_umo(conv) if conv else {}
            if p.get("type") == "group" and p.get("group_id"):
                gk = f"{p.get('platform_id')}:{p.get('group_id')}"
                if self.hush_on(gk):
                    return self.hush_why(gk)
            return ""
        except Exception as e:  # noqa: BLE001  别的插件调的公开方法：出错当不在免打扰
            logger.debug(f"{TAG} [免打扰] ask 里判断出错：{e!r}")
            return ""

    # ───────── 「这一阵」：面板设的临时设置（v0.7.0 统一做法十一.4，fk.Holds）─────────
    def hold_key(self, gk):
        """群聊节奏的群 key（「平台实例:群号」）→「这一阵」用的群键：跟面板「各个群」那一行的 ref 同一个写法（g: + 12 个字母，存档里不放原号）。
        平台类型学到了才记进内存（不是 QQ 的平台学到以前编号会变）"""
        gk = str(gk or "")
        k = self._hk.get(gk)
        if k is not None:
            return k
        pid, _, gid = gk.rpartition(":")
        if not gid:
            return ""
        k = self.mask.gref(gid, self.mask.pt(pid))
        if pid in self.mask.ptypes or not pid:
            if len(self._hk) > 2000:
                self._hk.clear()
            self._hk[gk] = k
        return k

    def _hold(self, kind, gk="", now=None, star=True):
        """这个群（gk 空 = 只看所有群那条）现在有没有这一种临时设置 → Holds 一行 / None。总开关关着 → None（活人感什么都不管）"""
        try:
            if not self.alive_on():
                return None
            hk = self.hold_key(gk) if gk else ""
            if hk:
                return self.holds.active(kind, hk, star=star, now=now)
            return self.holds.active(kind, now=now) if star else None
        except Exception as e:  # noqa: BLE001  读不出来：当没设
            logger.debug(f"{TAG} {HOLD_TAG} 读临时设置出错（当没设）：{e!r}"[:200])
            return None

    def hush_on(self, gk, now=None):
        """面板设了这个群（或所有群）「先别主动说话」、还没到点（群聊节奏的冷却认它：core/rhythm.Rhythm.held）"""
        return self._hold("hush", gk, now) is not None

    def hush_why(self, gk, now=None):
        """「面板设了先别主动说话（到 16:00）」/「面板设了所有群先别主动说话（到 16:00）」；没设 → 空"""
        h = self._hold("hush", gk, now)
        if not h:
            return ""
        till = str(h.get("until_text") or "")
        return f"面板设了{'所有群' if h.get('gk') == '*' else ''}先别主动说话（到{' ' if till[:1].isascii() else ''}{till}）"

    def _hush_stop(self, event):
        """要叫模型之前（v0.7.0）：这个群「先别主动说话」—— 当成只管这个群、被 @ 一定回的免打扰（Q.stop_why，at_too 关着）：
        AstrBot 自带的主动回复、别的插件让它说的（fatfish_kind 标了 follow / chat / extra）都拦；@ / 引用 / 唤醒词叫它的照回。→ True = 拦下了"""
        try:
            gid = str(event.get_group_id() or "")
            if not gid:
                return False
            gk = f"{event.get_platform_id()}:{gid}"
            if not self.hush_on(gk):
                return False
            why = Q.stop_why({"on": True, "at_too": False}, kind=event.get_extra("fatfish_kind"),
                             woken=bool(getattr(event, "is_at_or_wake_command", False)))
            if not why:
                return False
            hw = self.hush_why(gk)
            release_angel(self.context, event, "活人感拦下（先别主动说话）")
            event.stop_event()
        except Exception as e:  # noqa: BLE001  判断 / 停不下来：照常回
            logger.warning(f"{TAG} {HOLD_TAG} 先别主动说话那一步出错（这条照常）：{e!r}"[:200])
            return False
        try:
            logger.info(f"{TAG} {HOLD_TAG} {self.mask.log.gid(gid, self.mask.ptype_of(event))} 没人找它的这一轮不说（{hw}）")
        except Exception:  # noqa: BLE001
            pass
        return True

    def temp_preset_of(self, gk, now=None):
        """这个群现在的临时档位（面板「这一阵」设的）→ "quiet" / "chatty" / None：单个群的盖过所有群那条（Mario 12-01 定的）"""
        h = (self._hold("preset", gk, now, star=False) if gk else None) or self._hold("preset", "", now)
        if not h:
            return None
        return next((k for k, w in PRESET_WHAT.items() if w == h.get("what")), None)

    def temp_preset_of_event(self, event):
        """群消息：这个群的临时档位；私聊、读不出来 → None（临时档位只管群）"""
        try:
            gid = str(event.get_group_id() or "")
            if not gid or self._is_private(event):
                return None
            return self.temp_preset_of(f"{event.get_platform_id()}:{gid}")
        except Exception:  # noqa: BLE001
            return None

    def preset_scope(self, x=None):
        """with self.preset_scope(event 或 群 key): 这一段里档位按这个群的临时档位算（core/conf.temp_preset；没有 = 照配置）"""
        try:
            p = self.temp_preset_of(x) if isinstance(x, str) else (self.temp_preset_of_event(x) if x is not None else None)
        except Exception:  # noqa: BLE001
            p = None
        return temp_preset(p)

    def preset_here(self):
        """现在生效的档位（preset_scope 包着的那一段里是这个群的临时档位）：跟着档位的开关（跟复读、答没人答的求助、回戳）看它"""
        return effective_preset(self.config)

    def _dnd_until(self, now=None):
        """面板设的临时免打扰（所有群）到几点（秒级时间戳）；没设 → 0"""
        try:
            h = self.holds.active("dnd", now=now)
            return float(h["until"]) if h else 0.0
        except Exception:  # noqa: BLE001
            return 0.0

    def _hold_log(self, event, h):
        """「这一阵」设 / 撤 / 到点恢复：记一行打码的日志（只有「所有群」或者「群#k3fa」这种编号，没有原号）"""
        try:
            where, what, till = str(h.get("where") or ""), str(h.get("what") or ""), str(h.get("until_text") or "")
            sp = " " if where[-1:].isascii() else ""
            if event == "add":
                msg = f"面板设了「{where}{sp}{what}」，到 {till} 自己恢复（面板「这一阵」里能撤销）"
            elif event == "undo":
                msg = f"面板撤销了「{where}{sp}{what}」（原来到 {till}）"
            else:
                msg = f"「{where}{sp}{what}」到点了，恢复（原来到 {till}）"
            logger.info(fk.scrub_digits(f"{TAG} {HOLD_TAG} {msg}", "#"))
        except Exception:  # noqa: BLE001  记日志出错不影响设 / 撤
            pass

    def _hush_now(self, gk=None, now=None):
        """设「先别主动说话」的那一刻：这个群（gk 空 = 所有群）正在「聊着」的拉回不主动说话（跟「这次先聊到这」一样，不进收尾冷却），
        挂着等人答的求助作废"""
        rm = self.rhythm
        now = time.time() if now is None else now
        for g in ([gk] if gk else list(rm.rh.g)):
            try:
                if g in rm.rh.g and rm.rh.st(g)["mode"] == "active":
                    rm.rh.to_lurk(g, now, cool=False)
                rm.lurk_q.pop(g, None)
            except Exception:  # noqa: BLE001
                continue
        rm._save()

    def _saw_group(self, event):
        """见过的群（「这一阵」的选群下拉）：群里来消息时记一笔（同一个群一小时只更新一次；原号只在本插件的数据目录里）"""
        try:
            gid = str(event.get_group_id() or "")
            if not gid:
                return
            grp = getattr(getattr(event, "message_obj", None), "group", None)
            name = str(getattr(grp, "group_name", "") or "") if grp is not None else ""
            self.seen.saw(f"{event.get_platform_id()}:{gid}", name)
        except Exception:  # noqa: BLE001  记不上只是下拉里少一个群
            pass

    def _astr_profiles(self):
        """AstrBot 的每一份配置文件 → [(名字, 配置)]（默认那份在前）；拿不到就只看默认配置"""
        out = []
        try:
            acm = getattr(self.context, "astrbot_config_mgr", None)
            confs = dict(getattr(acm, "confs", None) or {})
            names = {}
            try:
                for info in acm.get_conf_list():
                    names[str(info.get("id"))] = str(info.get("name") or "")
            except Exception:  # noqa: BLE001  拿不到名字就用 id
                pass
            for cid, conf in sorted(confs.items(), key=lambda kv: kv[0] != "default"):
                out.append(("默认" if cid == "default" else (names.get(cid) or str(cid)[:8]), conf))
        except Exception:  # noqa: BLE001
            out = []
        if not out:
            try:
                out = [("默认", self.context.get_config())]
            except Exception:  # noqa: BLE001
                out = []
        return out

    def _sc_mods(self):
        def on(n):
            return truthy(self.sub(n).get("enable"), True)

        sc = self.send.conf
        return {
            "rhythm": on("rhythm"),
            "gather": on("gather"),
            # （B7）「只 @ 机器人是否触发等待」那条：群聊节奏 / 攒一攒真在干活（开着、没在让路）才报
            "rhythm_live": self.active("rhythm"),
            "gather_live": self.active("gather"),
            "send": on("send"),
            "guard": on("guard"),
            "typing_human": bool(sc("typing_human")),
            "typing_brake": bool(sc("typing_brake")),
            "quote_mode": sc("quote_mode"),
            # （B4 C1）活人感管的那几轮会自动关流式：自检「流式输出」那条改说「已自动处理」；读回不对（这个 AstrBot 不认）照旧报冲突
            "no_stream": self.no_stream_on() and not self._ns_broken,
            # （B10）发消息真在干活（开着、没整块让路）；自己分段开着、没给分段插件让路（自检的「两边分段」「不接管」几条看它）
            "send_live": self.active("send"),
            "self_split": self.active("send") and bool(sc("self_split")) and not self.yield_reason("send_split"),
            # （B12）「合并 Agent 中间消息」那条要真注册了模型能调的工具才报；报错私信开着才查管理员 ID；
            # 今天真有对话记录被压缩 / 截断才报「压缩用的是对话模型」（两版默认都是 LLM 压缩 + 压缩模型留空，不然人人都报）
            "tools": self._llm_tool_count(),
            "notify_admin": self.active("guard") and truthy(self.sub("guard").get("notify_admin"), False),
            "cut": self._cut_today(),
        }

    def run_selfcheck(self, log=False):
        """查一遍 AstrBot 自己的设置（只读）→ 结果；log=True 写进日志（一条一行、说怎么改）"""
        try:
            res = SC.check_all(self._astr_profiles(), self._sc_mods())
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} [自检] 出错（不影响使用）：{e!r}"[:200])
            res = {"findings": [], "profiles": [], "rules": len(SC.RULES), "conflicts": 0, "suggests": 0, "error": repr(e)[:120]}
        res["at"] = int(time.time())
        self.selfcheck_last = res
        if log:  # （v0.7.0 十.1）「提示」（AstrBot 的出厂设置这类）不一条条写，汇总里数个数
            logger.info(f"{TAG} [自检] {SC.summary(res)}")
            for f in res["findings"]:
                if f["level"] in ("冲突", "建议"):
                    (logger.warning if f["level"] == "冲突" else logger.info)(f"{TAG} [自检] {SC.line(f)}")
        return res

    # ───────── 体检（B12：统一做法三.1～三.6；规则、结构、聊天 / 日志的样子在 core/selfcheck.py）─────────
    def _note_seen(self, event):
        """最近有消息的会话（「会话开关」「名单外的群」两项看；只在内存里，最多 SEEN_MAX 个）"""
        try:
            gid = str(event.get_group_id() or "")
            umo = str(event.unified_msg_origin or "")
            key = f"{event.get_platform_id()}:{gid}" if gid else umo
            if not key:
                return
            v = self._seen.get(key)
            if v is None:
                if len(self._seen) >= SEEN_MAX:  # 满了：扔掉最久没消息的一半
                    for k, _ in sorted(self._seen.items(), key=lambda kv: kv[1]["t"])[: SEEN_MAX // 2]:
                        self._seen.pop(k, None)
                v = self._seen[key] = {"kind": "group" if gid else "private", "n": 0}
            v.update(umo=umo, t=time.time(), n=int(v.get("n") or 0) + 1)
        except Exception:  # noqa: BLE001
            pass

    def _note_notice(self, raw):
        """QQ 的通知最近一次什么时候收到的（体检「QQ 通知」那一行；只在内存里，alive-ux-04 按复核只给一行信息）"""
        try:
            nt, st = str(raw.get("notice_type") or ""), str(raw.get("sub_type") or "")
            kind = ("recall" if nt in ("group_recall", "friend_recall")
                    else "typing" if nt == "notify" and st == "input_status"
                    else "poke" if nt == "notify" and st == "poke" else "")
            if kind:
                self._notice_at[kind] = time.time()
        except Exception:  # noqa: BLE001
            pass

    def _known_umos(self):
        """最近有消息的会话（新的在前，最多 SESS_MAX 个）"""
        rows = sorted(self._seen.values(), key=lambda v: -float(v.get("t") or 0))
        return [str(v.get("umo")) for v in rows[:SESS_MAX] if v.get("umo")]

    async def _refresh_sessions(self, force=False):
        """「会话开关」那一项要的（异步的：4.29 要读 sp）：最近有消息的会话里，哪几个单独关了本插件 / AI（fk.session_allows，
        两版读的地方不一样，见它的说明）。60 秒内不重查；单个会话 3 秒没查完就跳过。→ {"n", "off": [{where, why}]}"""
        now = time.time()
        if not force and self._sess_facts is not None and now - self._sess_at < SESS_TTL:
            return self._sess_facts
        umos, off = self._known_umos(), []
        for umo in umos:
            try:
                ok, why, _ = await asyncio.wait_for(
                    fk.session_allows(self.context, umo, PLUGIN_NAME, need_llm=True, sp=self.sp), 3.0)  # _ = 依据（白名单 / 会话里关的…）
            except Exception:  # noqa: BLE001  查不了的当开着
                continue
            if not ok:
                off.append({"where": self.mask.where(umo), "why": fk.clip(why, 30), "how": str(_ or "")})
        self._sess_facts, self._sess_at = {"n": len(umos), "off": off}, now
        return self._sess_facts

    async def _here_blocked(self, event):
        """群里发体检：这个群自己是不是被单独关了 AI（能收到指令，本插件就是开着的）→ (原因, 依据) / ("", "")"""
        try:
            ok, why, how = await asyncio.wait_for(
                fk.session_allows(self.context, event.unified_msg_origin, PLUGIN_NAME, need_llm=True, sp=self.sp), 3.0)
            return ("", "") if ok else (str(why or ""), str(how or ""))
        except Exception:  # noqa: BLE001
            return ("", "")

    def _llm_tool_count(self):
        """模型能调的函数工具（插件 / MCP 注册的、开着的；AstrBot 内置的不算）有几个：两版都是 get_llm_tool_manager().func_list"""
        try:
            mgr = self.context.get_llm_tool_manager()
            return sum(1 for f in list(getattr(mgr, "func_list", None) or []) if getattr(f, "active", True))
        except Exception:  # noqa: BLE001
            return 0

    def _cut_today(self):
        """今天几轮对话记录比上一轮少了一大截（被压缩 / 截断：省 token 在回话请求的最后一步记的，B11）"""
        try:
            b = self.budget.b
            return int((((b.days.get(b._day(time.time())) or {}).get("req")) or {}).get("cut") or 0)
        except Exception:  # noqa: BLE001
            return 0

    def _provider_ok(self, pid):
        """选的模型还在不在（fk.provider_exists：get_provider_by_id 两版都是同步的）；没填 → None；这个 AstrBot 没这个接口 → None（查不了）"""
        pid = str(pid or "").strip()
        if not pid or not callable(getattr(self.context, "get_provider_by_id", None)):
            return None
        return bool(fk.provider_exists(self.context, pid))

    def _fact_platforms(self):
        pm = getattr(self.context, "platform_manager", None)
        insts = getattr(pm, "platform_insts", None)
        if not isinstance(insts, (list, tuple)):
            return None
        out = []
        for p in list(insts)[:20]:
            try:
                name = str(getattr(p.meta(), "name", "") or "")
            except Exception:  # noqa: BLE001
                name = ""
            st = getattr(p, "status", None)
            conn = None
            if name == "aiocqhttp":  # 反向 WebSocket 连着几个号（aiocqhttp 库的私有表，AstrBot 自己也这么读；拿不到 → 看不出来）
                try:
                    fn = getattr(p, "get_client", None)
                    bot = fn() if callable(fn) else getattr(p, "bot", None)
                    if hasattr(getattr(bot, "_wsr_api_clients", None), "keys"):
                        conn = len(fk.connected_self_ids(bot))
                except Exception:  # noqa: BLE001
                    conn = None
            out.append({"name": name, "status": str(getattr(st, "value", st) or ""), "connected": conn})
        return out

    def _fact_tz(self):
        tzname, src = self.quiet_tz_name()
        _, label, ok = Q.make_tz(tzname)
        q = self.quiet_now()
        try:
            note = self.clock.doctor()
        except Exception:  # noqa: BLE001
            note = ""
        return {"spans": q["spans"], "quiet_ok": bool(ok), "quiet_name": tzname, "quiet_from": src, "quiet_label": label,
                "clock": self.clock.label(), "clock_note": note}

    def _fact_yield(self):
        rows = []
        for x in self.yield_reasons():
            gone = [m for m in compat.mods_of(x) if self.yield_reason(m) or self.yield_reason(m, private=True)]
            par = next((compat.parent_of(m) for m in gone if compat.parent_of(m) in ("gather", "rhythm", "budget", "send")), "")
            rows.append({"label": x[0], "text": compat.scope_text(gone, self._where_map(x)) if gone else "没让（强制开着）",
                         "force": f"compat.force_{par}" if par else "", "off": (compat.WHY.get(x[0]) or ("", ""))[1]})
        return {"auto": truthy(self.sub("compat").get("auto_yield"), True), "found": rows}

    def _fact_models(self):
        """四种用途各用哪个模型、留空时退到哪、今天走了哪一路（spend.today 记的 chat / decision / think）"""
        sp, rc, today = self.spend, self.rhythm.conf, self.spend.today()
        dec = bool(fk.has_decision(self.context))
        gc, gd = self.sub("gather"), self.sub("guard")
        judge_pid = str(rc("judge_provider_id") or "").strip()
        dec_route = dec and rc("judge_engine") != "chat"
        out = {}
        r_on, g_on, gu_on = self.active("rhythm"), self.active("gather"), self.active("guard")
        out["judge"] = {
            "used": r_on and bool(rc("ask_model")) and rc("judge_daily_max") > 0,
            "off_why": "群聊节奏没在干活" if not r_on else ("「接话：拿不准时让模型看一眼」关着" if not rc("ask_model") else "每天上限是 0"),
            "pid": judge_pid, "exists": self._provider_ok(judge_pid),
            "fallback": "decision_chat" if dec_route else "chat",
        }
        own = str(gc.get("tail_provider_id") or "").strip()
        tail_on = g_on and truthy(gc.get("tail_vague"), True) and truthy(gc.get("tail_ask"), True)
        use_chat = truthy(gc.get("tail_use_chat_model"), False)
        tail_daily = sp.limit_of("tail")
        if judge_pid:
            tail_fb = "decision_judge" if dec_route else "judge"
        elif use_chat:
            tail_fb = "decision_chat" if dec_route else "chat"
        else:
            tail_fb = "decision_fixed" if dec_route else "fixed"
        out["tail"] = {
            "used": tail_on and tail_daily > 0,
            "off_why": "攒一攒没在干活" if not g_on else ("「尾巴含糊」问模型那两项关着" if not tail_on else "每天上限是 0"),
            "pid": own, "exists": self._provider_ok(own), "fallback": tail_fb,
        }
        line_pid = str(rc("line_provider_id") or "").strip()
        line_on = r_on and bool(rc("rhythm_enable")) and (bool(rc("exit_line")) or rc("probe_prob") > 0) and rc("lines_per_hour") > 0
        out["line"] = {
            "used": line_on and sp.limit_of("line") > 0,
            "off_why": "群聊节奏没在干活" if not r_on else ("冷场试探、收尾话都关着" if not line_on else "每天上限是 0"),
            "pid": line_pid, "exists": self._provider_ok(line_pid), "fallback": "chat",
        }
        rescue_pid = str(gd.get("rescue_provider") or "").strip()
        rescue_on = gu_on and truthy(gd.get("rescue_empty"), True)
        out["rescue"] = {
            "used": rescue_on and sp.limit_of("rescue") > 0,
            "off_why": "兜底没在干活" if not gu_on else ("「空回复救援」关着" if not rescue_on else "每天上限是 0"),
            "pid": rescue_pid, "exists": self._provider_ok(rescue_pid), "fallback": "chat",
        }
        for f, m in out.items():
            m["today"] = dict(today.get(f) or {})
        for f in ("judge", "line"):  # （复查 S2）退到对话模型那一路每天按几次算（上限没改过 → 按更低的算）
            try:
                out[f]["chat_cap"] = int(sp.chat_cap(f))
                out[f]["cap_changed"] = bool(sp.limit_changed(f))
            except Exception:  # noqa: BLE001
                pass
        return out

    def _fact_spend(self):
        sp, out = self.spend, {}
        for f in SPEND_NAMES:
            until = float(sp.trip.get(f) or 0)
            out[f] = {"used": sp.used(f), "max": sp.limit_of(f), "trip_hm": sp.clock.hm(until) if until > sp.now() else ""}
        return out

    def _fact_advice(self):
        """省 token 给体检的建议（core/budget.Budget.advice，B11）：模型名里 5 位以上的数字换成 #"""
        b = self.budget.b
        b.configure(self.budget._cfg())
        return [{k: (fk.scrub_digits(v, "#") if isinstance(v, str) else v) for k, v in a.items()} for a in b.advice()]

    def _fact_preset(self):
        """（统一做法二.3 #3）档位不是「自定义」时，档位管的项里跟默认值不一样的（= 他改过的）"""
        key = self.preset_key()
        changed = []
        if key != "custom":
            refs = set(preset_changed(self.config))
            for row in covered_rows(self.config, self._schema):
                if row["ref"] in refs:
                    changed.append({"ref": row["ref"], "name": row["name"], "mine": row["mine"], "value": row["value"]})
        return {"key": key, "name": self.preset_name(), "changed": changed}

    def _fact_groups(self):
        """「只在这些群里用」填了：最近一天有消息、却不在名单里的群（打码）；名单里的有几个最近有消息"""
        if not self.active("rhythm"):
            return {"listed": 0, "off": True}
        listed = [str(x) for x in (self.rhythm.conf("groups") or [])]
        if not listed:
            return {"listed": 0}
        now, outside, inside = time.time(), [], 0
        for k, v in self._seen.items():
            if v.get("kind") != "group" or now - float(v.get("t") or 0) > 86400:
                continue
            if k.rpartition(":")[2] in listed:
                inside += 1
            else:
                outside.append({"g": self.mask.gk(k), "n": int(v.get("n") or 0)})
        outside.sort(key=lambda x: -x["n"])
        return {"listed": len(listed), "inside": inside, "outside": outside[:10]}

    def _fact_here(self, event, blocked=""):
        """群里发的体检：这个群自己的几样（blocked：_here_blocked 回的 (原因, 依据)，老的调用方给原因字符串）"""
        gid = str(event.get_group_id() or "")
        if not gid:
            return None
        why, how = (blocked if isinstance(blocked, (tuple, list)) else (blocked, ""))[:2] if blocked else ("", "")
        listed = [str(x) for x in (self.rhythm.conf("groups") or [])]
        return {
            "g": self.mask.gid(gid, self.mask.ptype_of(event)),
            "blocked": fk.clip(why, 30) if why else "", "how": str(how or ""),
            "rhythm_listed": bool(listed) and self.active("rhythm"),
            "rhythm_in": gid in listed,
            "gather_skip": self.active("gather") and gid in self.gather._list("skip_groups"),
        }

    def _fact_astr(self, event=None):
        """AstrBot 设置那几条：全局 = 每一份配置文件都查（顺带更新 selfcheck_last）；群里 = 只查这个群用的那份（4.30 含会话覆盖）"""
        if event is None or self._is_private(event):
            res = self.run_selfcheck(log=False)
        else:
            try:
                prof = [("", self.context.get_config(umo=event.unified_msg_origin))]
            except Exception:  # noqa: BLE001
                prof = self._astr_profiles()[:1]
            res = SC.check_all(prof, self._sc_mods())
        return {"profiles": res.get("profiles") or [], "findings": res.get("findings") or [],
                "rules": res.get("rules") or len(SC.RULES), "error": res.get("error") or ""}

    def _checkup_facts(self, event=None, blocked=""):
        """体检要的「事实」（core/selfcheck.checkup 的输入）：号码、名字在这里就打好码；哪一样读出错 → 那一样是 None（那一项变 skip）"""
        now = time.time()
        private = event is None or self._is_private(event)
        F = {
            "plugin": PLUGIN_NAME, "name": DISPLAY_NAME, "version": VERSION, "tested": TESTED, "at": int(now),
            "astrbot": str((self.caps or {}).get("astrbot") or fk.astrbot_version() or ""), "schema": self._schema,
            "enabled": self.alive_on(), "uptime": now - self._t0, "cross": private,
            "caps": self.caps or {}, "stats": dict(self.stats),
            "sessions": self._sess_facts,
            "web": {"ok": self.web_ok(), "why": str(getattr(self, "_web_why", "") or "")},  # （复查 S8）面板接口在不在
            # （v0.7.0 十.1）要处理 / 建议的项下面带 README「常见问题」那一条；「同类插件：认得 N 个，现在装了 M 个」
            "faq": self._faq if isinstance(getattr(self, "_faq", None), dict) else {},
            "peers_known": list(compat.KNOWN),
        }
        parts = (
            ("store", lambda: dict(self.store_state(), saved_at=float(getattr(self.store, "_saved_at", 0) or 0))),
            ("platforms", self._fact_platforms), ("tz", self._fact_tz), ("yield", self._fact_yield),
            ("family", lambda: [k for k in fk.FAMILY if k != "alive" and fk.peer(self.context, k) is not None]),
            ("caps_rows", self.caps_rows), ("models", self._fact_models), ("spend", self._fact_spend),
            ("budget_advice", self._fact_advice), ("preset", self._fact_preset),
            ("quiet", lambda: {k: self.quiet_now()[k] for k in ("spans", "bad", "tz")}), ("groups", self._fact_groups),
            ("send", lambda: self.send.effective(self.context.get_config())),
            ("late", self.gather.late_state),  # （复查 S20）排队补一句：装了会拦消息的插件时不接走
            ("temp", lambda: {"n": self.holds.view()["n"], "text": self.holds.text(limit=5)}),  # （v0.7.0）这一阵
            ("astr", lambda: self._fact_astr(event)),
            ("here", lambda: None if private else self._fact_here(event, blocked)),
        )
        for k, fn in parts:
            try:
                F[k] = fn()
            except Exception as e:  # noqa: BLE001  这一样读不出来：那一项变 skip，别的照常
                F[k] = None
                logger.debug(f"{TAG} [体检] 「{k}」读不出来：{e!r}"[:200])
        ps = F.get("platforms")
        F["boot"] = not self._platform_loaded and not ps
        F["skip_ai"] = bool(self.rhythm.conf("skip_ai"))
        up = now - self._t0
        F["notices"] = {"qq": ps is None or any(p.get("name") == "aiocqhttp" for p in ps), "uptime": up,
                        **{k: self._notice_at.get(k, 0) for k in ("recall", "typing", "poke")}}
        return F

    def run_checkup(self, event=None, log=False, blocked=""):
        """体检一遍（只读：不调模型、不连外网、不改设置）→ 统一做法三.2 的结构。event=None / 私聊：全局（私聊只有 AstrBot 管理员）；
        群里：带这个群自己的几项、不列别的群。log=True：日志写一行汇总 + 问题行（开机 / 平台加载好以后用）"""
        try:
            res = SC.checkup(self._checkup_facts(event, blocked))
        except Exception as e:  # noqa: BLE001  体检自己出错不能连累插件
            logger.warning(f"{TAG} [体检] 出错（不影响使用）：{e!r}"[:200])
            res = SC.checkup({"plugin": PLUGIN_NAME, "name": DISPLAY_NAME, "version": VERSION, "at": time.time()},
                             checks=(("checkup", SC.G_COMMON, lambda F: SC._skip("checkup", SC.G_COMMON, "体检出错了：看日志")),))
        res = _scrub_tree(res)  # 配置文件名、模型名里可能带长数字
        if event is None or self._is_private(event):
            self.checkup_last = res
        if log:
            self._log_checkup(res, why=log if isinstance(log, str) else "开机")
        return res

    def _log_checkup(self, res, why="开机"):
        """开机 / 平台加载好以后（十.1，fishkit.check_log）：每个要处理 / 建议一行（同一行这次运行只写一次；提示不写成警告）+ 一行汇总
        （跟上一次一样就不写）。AstrBot 设置那几条上面的 [自检] 已经一条一行写过了（e2e 按 [自检] 找），这里不重复，汇总照算"""
        lns = fk.check_log(res, cmd="/活人感 体检", why=why)
        astr = [x for x in (res or {}).get("items") or [] if x.get("group") == SC.G_ASTR]
        dup = set(fk.check_log(dict(res, items=astr), cmd="/活人感 体检")[:-1]) if astr else set()
        for ln in lns[:-1]:
            if ln in dup or ln in self._ck_logged:
                continue
            if len(self._ck_logged) > 200:
                self._ck_logged.clear()
            self._ck_logged.add(ln)
            logger.warning(f"{TAG} [体检] {ln}")
        tail = lns[-1] if lns else ""
        if tail and tail != self._ck_head:
            self._ck_head = tail
            logger.info(f"{TAG} [体检] {tail}")

    async def checkup_boot(self, why="开机"):
        """加载时 / on_platform_loaded 以后：查一遍、日志只写问题行（why：「开机」「平台加载完」写进汇总那一行）"""
        try:
            await self._refresh_sessions(force=True)
            res = self.run_checkup(log=why)
            self._ck_cache[""] = (time.time(), res)
        except Exception as e:  # noqa: BLE001
            logger.debug(f"{TAG} [体检] 开机那一次出错：{e!r}"[:200])

    def _ck_key(self, event=None):
        """缓存 / 限频按什么分：群 → 「平台:群号」（隔离会话时也按群算）；私聊 → UMO；没有事件 → 全局 \"\""""
        if event is None:
            return ""
        try:
            gid = str(event.get_group_id() or "")
            return f"{event.get_platform_id()}:{gid}" if gid else str(event.unified_msg_origin or "")
        except Exception:  # noqa: BLE001
            return ""

    def checkup_cached(self, event=None, max_age=CK_CACHE_SEC, blocked=""):
        """体检结果（60 秒缓存）：全局一份、每个群各一份"""
        key = "" if event is None or self._is_private(event) else self._ck_key(event)
        hit = self._ck_cache.get(key)
        if hit and time.time() - hit[0] < max_age:
            return hit[1]
        res = self.run_checkup(None if not key else event, blocked=blocked)
        if len(self._ck_cache) > 50:
            self._ck_cache.clear()
        self._ck_cache[key] = (time.time(), res)
        return res

    def _rate_hit(self, event, kind):
        """同一个群（私聊：同一个会话）CK_RATE_SEC 秒内只回一次 → True = 这次不回"""
        k, now = (self._ck_key(event), kind), time.time()
        if now - self._ck_rate.get(k, 0) < CK_RATE_SEC:
            return True
        if len(self._ck_rate) > 500:
            self._ck_rate = {kk: t for kk, t in self._ck_rate.items() if now - t < CK_RATE_SEC}
        self._ck_rate[k] = now
        return False

    def _deny(self, event, text):
        """没权限：回一句（同一个群 30 秒一次；AstrBot 关了「没权限时回一句」就不回）→ 要回的话 / \"\""""
        try:
            cfg = self.context.get_config(umo=event.unified_msg_origin)
            if not truthy(((cfg or {}).get("platform_settings") or {}).get("no_permission_reply"), True):
                return ""
        except Exception:  # noqa: BLE001
            pass
        return "" if self._rate_hit(event, "deny") else text

    async def _checkup_text(self, event):
        """体检回的那段话（不管权限、不限频）：私聊 = 全局明细；群里 = 全局 + 这个群（最多 6 条，不列别的群）"""
        # 十.1 的聊天格式（fishkit.check_chat）：只列要处理 / 建议，群里最多 6 条；提示、正常只数个数
        try:
            await self._refresh_sessions()
            # （v0.7.0 统一做法十一.2）要处理 / 建议照列，再加最要紧的 2 条提示（标了「新手先做」的在前），最后一行写面板在哪
            if self._is_private(event):
                text = fk.check_chat(self.checkup_cached(), limit=SC.PRIVATE_MAX, panel=self.web_ok(), tips=2, panel_at=PANEL_AT)
            else:
                res = self.checkup_cached(event, blocked=await self._here_blocked(event))
                text = fk.check_chat(SC.view(res, res.get("here") or ""), limit=SC.GROUP_MAX, panel=self.web_ok(),
                                     tips=2, panel_at=PANEL_AT)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} [体检] 回话出错：{e!r}"[:200])
            text = "体检出错了（只读，不影响使用）：看日志里的 [活人感] [体检]"
        if not self.web_ok():  # （复查 S8）没有面板：多的那几条 AstrBot 管理员私聊发能多看几条
            text = text.replace("没列出来", "没列出来（AstrBot 管理员私聊发「/活人感 体检」看全部）")
        return fk.scrub_digits(text, "#")

    async def checkup_reply(self, event):
        """「/活人感 体检」：AstrBot 管理员哪里都行；群主 / 群管理员只在本群（fk.authority 只认 QQ 给的 role）；别人回一句。
        同一个群 30 秒只回一次 → 要回的话 / \"\"（不回）"""
        ok, _, _, _ = fk.authority(event, self.context)
        if not ok:
            return self._deny(event, CK_DENY)
        if self._rate_hit(event, "ck"):
            return ""
        return await self._checkup_text(event)

    def trouble_reply(self, event):
        """「/活人感 排障」（alive-ux-14）：只回一句「去面板点「导出排障信息」」，不把信息贴在群里。
        跟体检一样：AstrBot 管理员 / 群主 / 群管理员（只认 QQ 给的身份）；同一个群 30 秒只回一次 → 要回的话 / \"\""""
        ok, role, _, _ = fk.authority(event, self.context)
        if not ok:
            return self._deny(event, TROUBLE_DENY)
        if self._rate_hit(event, "trouble"):
            return ""
        if self.web_ok():
            return TROUBLE_REPLY
        # （复查 S8）没有面板：AstrBot 管理员私聊直接给打过码的排障信息（跨群的明细只在私聊回 AstrBot 管理员）；别处说去私聊拿
        if role == "astrbot" and self._is_private(event):
            try:
                text = self.export_text()
            except Exception as e:  # noqa: BLE001
                logger.warning(f"{TAG} 导出排障信息出错：{e!r}"[:200])
                return "导出排障信息出错了（看日志里的 [活人感]）"
            return text if len(text) <= NOWEB_MAX else text[: NOWEB_MAX - 12] + "\n…（太长，截断了）"
        return NOWEB_TROUBLE

    def web_ok(self):
        """（复查 S8）面板接口注册上了没有（老版本 AstrBot 没有 astrbot.api.web / 注册出错 → False）"""
        return bool(getattr(self, "_web_ok", True))

    async def selfcheck_reply(self, event):
        """「/活人感 自检」（留作体检的别名）：AstrBot 管理员照旧回老的那段（AstrBot 自己的设置里跟活人感打架的，每份配置文件都查）
        + 一句指路；群主 / 群管理员当成体检（只看全局 + 本群）"""
        ok, role, _, _ = fk.authority(event, self.context)
        if not ok:
            return self._deny(event, CK_DENY)
        if self._rate_hit(event, "ck"):
            return ""
        if role != "astrbot":
            return await self._checkup_text(event)
        rep = SC.report(self.run_selfcheck(log=True))
        return fk.scrub_digits(rep + "\n活人感自己的（能力、模型、花费、存档、档位……）发「/活人感 体检」", "#")

    # ───────── AstrBot 4.30 兼容 / 流式降级 / 内部的一轮（B4）─────────
    def _probe_caps(self):
        """开机探一遍这个 AstrBot 有什么（alive-01：给自检 / 体检 / 面板用）。探不到的都当没有、退回 4.29 的老路，不往外抛。
        fk.host_caps 不带 context 调（活人感不用网页搜索，不去试那一项），跟 context 有关的几项自己填"""
        try:
            caps = dict(fk.host_caps(None))
        except Exception:  # noqa: BLE001
            caps = {}
        ctx = self.context
        try:
            caps["steering"] = fk.steering_mode(ctx)
        except Exception:  # noqa: BLE001
            caps["steering"] = "unknown"
        try:
            caps["agent_service"] = getattr(ctx, "agent", None) is not None
            caps["decision"] = bool(fk.has_decision(ctx))
        except Exception:  # noqa: BLE001
            caps.setdefault("agent_service", False)
            caps.setdefault("decision", False)
        try:  # 4.29 改对话记录（刹车 / 叫停 / 去草稿）、补工具循环用量靠的内部对象；4.30 整个重写了，没有
            fu = importlib.import_module("astrbot.core.pipeline.process_stage.follow_up")
            caps["active_runners"] = hasattr(fu, "_ACTIVE_AGENT_RUNNERS")
        except Exception:  # noqa: BLE001
            caps["active_runners"] = False
        try:  # 4.29 的会话管理（停用会话 / 关 AI）；4.30 删了、旧值迁进会话覆盖
            caps["session_llm_manager"] = importlib.util.find_spec("astrbot.core.star.session_llm_manager") is not None
        except Exception:  # noqa: BLE001
            caps["session_llm_manager"] = False
        caps["hooks"] = {n: callable(getattr(filter, n, None)) for n in (
            "on_plugin_error", "on_agent_begin", "on_agent_done",
            "on_using_llm_tool", "on_llm_tool_respond",  # （B6）模型用 send_message_to_user 发的话：调之前洗、调完记她说过的
        )}
        caps["error_redaction"] = astr_redact() is not None
        caps["persona"] = "none"
        try:
            pm = getattr(ctx, "persona_manager", None)
            fn = getattr(pm, "resolve_selected_persona", None)
            if callable(fn):
                caps["persona"] = "4.29" if "conversation_persona_id" in inspect.signature(fn).parameters else "4.30"
            elif callable(getattr(pm, "get_default_persona_v3", None)):
                caps["persona"] = "default"
        except Exception:  # noqa: BLE001
            pass
        return caps

    def steer_any(self):
        """这个 AstrBot 的运行中追加是不是谁的话都并（4.30：同一个会话里任何人的唤醒消息都并进正在跑的那一轮、打断重说）。
        认不出（unknown）也当是：这一条只让「正在回时不接话、免打扰挪到入口」多管一点，最安全"""
        return str((self.caps or {}).get("steering") or "unknown") != "same_sender"

    def busy_now(self, event, now=None):
        """这个会话现在是不是正在回：on_agent_begin～on_agent_done 记的（两版都有，4.30 才用得上）或者群聊节奏记的「正在回话」（群）"""
        try:
            if self.turns.busy(event.unified_msg_origin, now):
                return True
        except Exception:  # noqa: BLE001
            pass
        try:
            gid = event.get_group_id()
            return bool(gid) and self.rhythm._busy(f"{event.get_platform_id()}:{gid}", now)
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def is_internal(event):
        """（alive-gather-07）这一轮是不是 AstrBot / 别的插件发起的内部一轮（不是群友说的话）：只认框架自己的标记 ——
        4.30 的 AgentWakeupEvent（event_kind == "agent_wakeup"：定时任务 / 后台任务 / 子代理 / 别的插件 run_turn），或者
        fk.event_origin 是 cron / background_task / subagent / plugin_wakeup。不看文字（不会把真人的话误认成内部的）"""
        try:
            if str(getattr(event, "event_kind", "") or "") == "agent_wakeup":
                return True
            return fk.event_origin(event) in INTERNAL_ORIGINS
        except Exception:  # noqa: BLE001
            return False

    def bump(self, key, n=1):
        """今天的计数 +n（面板「今天」、体检看；跟「今天收到几条」一样按天清零、落盘）"""
        day = time.strftime("%Y-%m-%d")
        if self.stats.get("day") != day:
            self.stats.clear()
            self.stats["day"] = day
        self.stats[key] = int(self.stats.get(key, 0) or 0) + int(n)
        self.save()

    def no_stream_on(self):
        """「活人感管的那几轮不走流式」开着没（兜底这一块管的：关了兜底也就不关流式）"""
        return self.active("guard") and truthy(self.sub("guard").get("no_stream"), True)

    def no_stream(self, event, why=""):
        """（alive-C1）这一轮不走流式：流式结果不经过发送前那一步 —— 兜底、[[不说]]、发消息（引用 / 打字节奏 / 刹车 / 叫停）都管不到。
        只改这一轮、只在别人没设过时设（fk.force_non_streaming），只在这一轮本来会流式时才设（流式关着的什么都不动）。
        必须在消息监听里调：4.29.4 在 agent 阶段一开头就读 enable_streaming（早于等待钩子）。
        设完读回一次：读回来不是 False（这个 AstrBot 不认按轮覆盖）→ 记一笔，自检照旧报冲突。→ True = 设上了"""
        if not self.no_stream_on():
            return False
        try:
            if not fk.turn_streaming(self.context, event):
                return False
        except Exception:  # noqa: BLE001
            return False
        if not fk.force_non_streaming(event):  # 别的插件已经设过（True / False）：不抢
            return False
        try:
            ok = event.get_extra("enable_streaming") is False
        except Exception:  # noqa: BLE001
            ok = False
        if ok:
            self.bump("no_stream")
            day = time.strftime("%Y-%m-%d")
            if self._ns_day != day:
                self._ns_day = day
                logger.info(
                    f"{TAG} [流式] 流式输出开着：活人感管的那几轮（被 @ / 私聊、群聊节奏接的）改成整段生成完再发，"
                    "兜底、[[不说]]、发消息照常管得到（只改这一轮，不改你的设置；一天说一次）"
                )
            return True
        self.bump("no_stream_fail")
        if not self._ns_broken:
            self._ns_broken = True
            logger.warning(
                f"{TAG} [流式] 想把这一轮改成不流式、读回来没改上（这个 AstrBot 不认按轮覆盖）：流式的那几轮兜底、[[不说]]、"
                "发消息照旧管不到 —— 自检会报冲突，把「流式输出」关掉：" + _where("astrbot:provider_settings.streaming_response")
            )
        return False

    def _steer_gate(self, event):
        """（alive-01）4.30：运行中追加谁的话都会被并进正在跑的那一轮，而且在等待钩子之前就截走 —— 等待钩子里的免打扰闸门管不到。
        只在「谁的话都并」而且这个会话正在回时，在消息入口先判一次免打扰（Q.stop_why，纯函数，没有副作用）：该拦就
        fk.gate_in_handler（只禁止默认链路、不 stop_event，别的插件照样看得到这条；只管真人发的），最低优先级的收尾
        handler 里 release_if_blocked 替天使之心收口。省 token 掷骰子有副作用，不挪到这儿。私聊不管（免打扰不管私聊）。→ 原因；不拦 → 空串"""
        try:
            if not self.steer_any() or self._is_private(event) or not self.busy_now(event):
                return ""
            q = self.quiet_now()
            woken = bool(getattr(event, "is_at_or_wake_command", False))
            why = Q.stop_why(q, kind=event.get_extra("fatfish_kind"), woken=woken)
            if not why or not fk.gate_in_handler(event, why, plugin=PLUGIN_NAME):
                return ""
        except Exception as e:  # noqa: BLE001  入口闸门出错：照 4.29 的老路（等待钩子那道闸还在）
            logger.debug(f"{TAG} [免打扰] 消息入口那道闸出错（这条照常）：{e!r}")
            return ""
        if woken:  # 没唤醒的本来就不叫模型：挡上了（免得别的插件后来又把它唤醒、被并进去），不另外记数、不写日志
            try:
                self.note_quiet()
                self.bump("steer_gate")
                lm, pt = self.mask.log, self.mask.ptype_of(event)
                gid, nm = event.get_group_id(), event.get_sender_name()
                names = member_names(self.shared.recent, f"{event.get_platform_id()}:{gid}", [nm])
                said = f"{lm.gid(gid, pt)} {lm.who(nm, event.get_sender_id(), pt)}「{self.mask.clean(event.message_str, names, 20)}」"
                logger.info(
                    f"{TAG} [免打扰] {said} → 不回（{why}；它正在回话，4.30 会把这句并进去，所以在消息入口先拦；{q['span']} {q['tz']}）"
                )
            except Exception:  # noqa: BLE001  记数 / 日志出错不影响已经挡上
                pass
            self.note_miss(event, "quiet_busy", why=f"免打扰时段（{q.get('span', '')} {q.get('tz', '')}）：{why}；它正在回话，在消息入口就拦了")
        return why

    async def _hook_ok(self, event):
        """会改请求 / 改回复 / 记账的钩子开头问：这个会话里本插件开着没有（fk.hook_allows：4.30 直接是；
        4.29.4 在 WebUI「会话管理」里按会话关了本插件时钩子照样派发，这里查 session_plugin_config）。读不到当开着"""
        try:
            return bool(await fk.hook_allows(self.context, event, PLUGIN_NAME, sp=self.sp))
        except Exception:  # noqa: BLE001
            return True

    async def persona_prompt(self, umo):
        """（alive-rhythm-10）这个会话现在实际用的人格的提示词（冷场 / 收尾那句、空回补救都用它）：fk.session_persona ——
        4.29 按会话规则 → /persona 切的 → 配置默认（resolve_selected_persona 带 conversation_persona_id 的签名），
        4.30 按会话生效的配置（只带 umo / platform_name 的签名）；[%None]（不要人格）或者没有 → 空。出错退回 get_default_persona_v3"""
        try:
            info = await fk.session_persona(self.context, umo)
            return str((info or {}).get("prompt") or "")
        except Exception:  # noqa: BLE001
            try:
                p = await self.context.persona_manager.get_default_persona_v3(umo)
                return str((p or {}).get("prompt") or "")
            except Exception:  # noqa: BLE001
                return ""

    def caps_rows(self):
        """开机探到的能力 → 体检 / 面板用的几行 [{id, name, level: ok / warn, how}]（B12 体检、B13 面板接着用）"""
        c, td = self.caps or {}, self.stats
        ver = str(c.get("astrbot") or "")
        steer = str(c.get("steering") or "unknown")
        runners = bool(c.get("active_runners"))
        hooks = c.get("hooks") or {}
        rows = [
            {"id": "astrbot", "name": "AstrBot 版本", "level": "ok" if ver.startswith(TESTED) else "warn",
             "how": (ver or "认不出") + ("" if ver.startswith(TESTED) else "（没测过这个版本，测过 4.29.4、4.30.0-beta.2）")},
            {"id": "steering", "name": "运行中追加", "level": "warn" if steer == "unknown" else "ok",
             "how": {"same_sender": "只并同一个人的（4.29）：照旧",
                     "any_sender": "谁的话都并进正在跑的那一轮（4.30）：这个群正在回时不接话，免打扰挪到消息入口"}.get(
                 steer, "认不出：当成谁的话都并（正在回时不接话、免打扰挪到消息入口）")},
            {"id": "history", "name": "刹车 / 叫停 / 兜底洗过以后改对话记录", "level": "ok" if runners else "warn",
             "how": "能改（只留真发出去的）" if runners
             else f"改不了（4.30：内部对象没了，记下的还是整段；今天 {int(td.get('hist_fix_fail', 0) or 0)} 次，只计数）"},
            {"id": "tool_usage", "name": "一轮调工具的前几次用量", "level": "ok" if runners else "warn",
             "how": "补得上（照样记账）" if runners
             else f"拿不到（4.30：只记最后一次；今天 {int(td.get('tool_usage_missing', 0) or 0)} 轮，只计数）"},
            {"id": "errors", "name": "模型报错怎么认", "level": "ok",
             "how": "看 run_end_reason（4.30），发出去的那句照样在发送前拦" if c.get("run_end_reason")
             else "看文字（4.29：报错开头、人格自定义的报错文案）+ on_agent_done 兜 runner 抛异常"},
            {"id": "plugin_error", "name": "插件报错不进群", "level": "ok" if hooks.get("on_plugin_error") else "warn",
             "how": "有 on_plugin_error：群里不发「:(」那句" if hooks.get("on_plugin_error")
             else "没有 on_plugin_error（老版本）：只靠发送前那一步认「:(」开头"},
            {"id": "session", "name": "会话开关", "level": "ok",
             "how": "读「自定义规则」里的会话设置（4.29：sp 里的）" if c.get("session_llm_manager")
             else "读这个会话生效的配置（4.30：管理会话配置映射里的覆盖项）"},
            {"id": "persona", "name": "冷场 / 补救用的人格", "level": "warn" if c.get("persona") in ("default", "none") else "ok",
             "how": {"4.29": "这个会话真用的那个（会话规则 / /persona 切的 / 配置默认）",
                     "4.30": "这个会话真用的那个（会话生效的配置）",
                     "default": "只拿得到配置里的默认人格"}.get(str(c.get("persona")), "拿不到人格")},
            {"id": "decision", "name": "AstrBot 决策模型接口", "level": "ok",
             "how": "有（配了才用：判断 / 尾巴含糊先问它）" if c.get("decision") else "没有（4.29.4 以前）：判断 / 尾巴含糊用选的模型"},
            {"id": "no_stream", "name": "活人感管的几轮不走流式", "level": "warn" if self._ns_broken else "ok",
             "how": ("这个 AstrBot 不认按轮关流式：去把「流式输出」关掉" if self._ns_broken
                     else ("开着" if self.no_stream_on() else "关着（流式开着时兜底、[[不说]]、发消息管不到）"))},
            # （B6）模型用 send_message_to_user 发的话；空回补的那句怎么发
            {"id": "tool_send", "name": "模型用工具（send_message_to_user）发的话",
             "level": "ok" if hooks.get("on_using_llm_tool") and not td.get("tool_wash_fail") else "warn",
             "how": ("发之前原地洗一遍（跟发送前那一步同一套开关），记成她说过的话；这一轮发过话，最后空回不再补调"
                     + (f"；今天 {int(td.get('tool_wash_fail') or 0)} 次洗了 AstrBot 却发了原样（原地改不生效了）"
                        if td.get("tool_wash_fail") else ""))
             if hooks.get("on_using_llm_tool") else "没有 on_using_llm_tool（老版本）：工具发的话洗不到，只靠 AstrBot 自己的同句去重"},
            {"id": "rescue_send", "name": "空回补到的那句怎么发", "level": "ok" if runners else "warn",
             "how": "写回这一轮的回复：走正常发送（引用 / 打字节奏 / 叫停）、进对话记录" if runners
             else f"直接发（4.30：不经过发送前、不进对话记录；今天 {int(td.get('rescue_direct', 0) or 0)} 次）"},
        ]
        return rows

    def caps_line(self):
        """开机日志 / /活人感 那一行：AstrBot 版本 + 这一版各走的哪一路（不带号码）"""
        c = self.caps or {}
        steer = {"same_sender": "运行中追加只并同一个人", "any_sender": "运行中追加谁的话都并（正在回时不接话、免打扰挪到入口）"}.get(
            str(c.get("steering")), "运行中追加认不出（按谁的话都并处理）")
        bits = [
            f"AstrBot {c.get('astrbot') or '?'}",
            steer,
            "改对话记录：能" if c.get("active_runners") else "改对话记录：不能（只计数）",
            "报错按 run_end_reason 认" if c.get("run_end_reason") else "报错按文字认",
            "插件报错钩子：有" if (c.get("hooks") or {}).get("on_plugin_error") else "插件报错钩子：没有",
        ]
        return " · ".join(bits)

    def compat_state(self):
        """面板 / 体检（B12、B13）：开机探到的能力、这一版各走哪一路、今天的几个计数"""
        return {
            "caps": json.loads(json.dumps(self.caps or {}, default=str)),
            "rows": self.caps_rows(),
            "line": self.caps_line(),
            "today": {k: int(self.stats.get(k, 0) or 0) for k in COMPAT_KEYS},
        }

    # ───────── 总开关 / 让路 ─────────
    def alive_on(self):
        return truthy(self.sub("alive").get("enabled"), True)

    def recording(self):
        """记不记账（alive-budget-01）：只看总开关 —— 不看「开启省 token」、也不看让路。省 token 的 on_resp / record_usage、
        各模块自己调模型后的记账都看它；掷骰子（gate / ask）照旧看 active("budget")"""
        return self.alive_on()

    def _stars(self):
        """装着的插件（get_all_stars）：刚卸载 / 停用的那个先排除掉（on_plugin_unloaded 来的时候它在 AstrBot 的列表里还算启用着）"""
        stars = list(self.context.get_all_stars() or [])
        now = time.time()
        self._yield_skip = {k: t for k, t in self._yield_skip.items() if t > now}
        if not self._yield_skip:
            return stars
        return [s for s in stars if not ({str(getattr(s, a, "") or "") for a in ("name", "root_dir_name")} & set(self._yield_skip))]

    def yield_reasons(self):
        """装了并启用的同类插件 → [(标签, 插件名, 模块, 在哪让)]。20 秒查一次（别的插件装上 / 卸载时马上查：on_plugin_load / unload）；
        变了就在日志里写一笔（面板的让路记录也有）"""
        now = time.time()
        if now - self._yield_at >= 20:
            self._yield_at = now
            try:
                extra = list(self.sub("compat").get("extra_plugins") or [])
                found = compat.detect(self._stars(), extra=extra, own=PLUGIN_NAME)  # （v0.6.1）对方配置只看它实例上的，不读 data/config
            except Exception as e:
                logger.debug(f"{TAG} 查同类插件出错：{e!r}")
                found = self._yield_found
            labels = [x[0] for x in found]
            sig = [(x[0], tuple(sorted((m, compat.where_of(x, m)) for m in compat.mods_of(x)))) for x in found]
            if sig != self._yield_logged:
                first = self._yield_logged is None
                self._yield_logged = sig
                self._yield_found = found
                if labels:
                    logger.info(
                        f"{TAG} [兼容] 因为装了 {'、'.join(labels)}，让路："
                        + "；".join(
                            f"{x[0]} → {compat.scope_text(compat.mods_of(x), self._where_map(x))}" for x in found
                        )
                        + "；只在群里干活的私聊照常；想两边都开：插件卡片上的齿轮 →「还要调别的」选「跟别的插件一起装」→ 打开对应的「强制开」"
                    )
                elif not first:
                    logger.info(
                        f"{TAG} [兼容] 同类插件没有了，接话节奏和攒一攒恢复工作"
                    )
                if labels or not first:
                    self.yield_log.append(
                        {
                            "t": int(now),
                            "found": [
                                {"label": x[0], "plugin": x[1], "mods": list(compat.mods_of(x)), "where": self._where_map(x)}
                                for x in found
                            ],
                        }
                    )
                    self.yield_log = self.yield_log[-20:]
                    self.store.save()
            self._yield_found = found
        return self._yield_found

    @staticmethod
    def _where_map(entry):
        """这一家每一块在哪让 → {模块: all / group / private}"""
        return {m: compat.where_of(entry, m) for m in compat.mods_of(entry)}

    def _recheck_yield(self, skip=None, back=None):
        """（B9 统一做法一.6）别的插件装上 / 卸载 / 停用了：马上重新查（不用等 20 秒）。
        skip：刚卸载的那个（30 秒内按名字先排除：这时它在列表里还算启用着）；back：刚装上的（不再排除）"""
        if self._closed:  # 自己热重载时，旧实例也可能收到这个钩子：别拿旧实例的数据去写存档
            return
        try:
            now = time.time()
            for md, on in ((skip, True), (back, False)):
                for n in {str(getattr(md, a, "") or "") for a in ("name", "root_dir_name")} - {""} if md is not None else ():
                    if on:
                        self._yield_skip[n] = now + 30.0
                    else:
                        self._yield_skip.pop(n, None)
            self._yield_at = 0.0
            self.yield_reasons()
        except Exception as e:  # noqa: BLE001  查不了就等下一次 20 秒
            logger.debug(f"{TAG} 重新查同类插件出错：{e!r}"[:200])

    def yield_reason(self, name, private=False):
        """这个模块现在让路吗：不让 → ""；让 → "group_chat_plus、jiehua"（装了谁）。
        budget = 省 token 的拦截（掷骰子不回）让路；记账照常（v0.3.0，装了 angel_heart 时）
        private=True（v0.4.2）：这一条是私聊 —— 只在群里干活的同类插件（读空气类、天使之心）不算，私聊里照常干活
        （B9）反过来，只在私聊干活的（消息防抖动、私聊陪伴的私聊防抖、usage_scope=private 的消息防抖）群里不算；在哪让按 compat.yields
        （B8）群聊节奏里的两小块也能单独问：poke（回戳）/ repeat（跟复读）—— 强制开跟着「强制开群聊节奏」
        （B10）发消息里的三小块：send_pace（打字节奏）/ send_stop（刹车、叫停）/ send_split（自己分段）—— 强制开跟着「强制开发消息」"""
        if name not in ("gather", "rhythm", "budget", "send") and compat.parent_of(name) == name:
            return ""
        c = self.sub("compat")
        if not truthy(c.get("auto_yield"), True) or truthy(
            c.get("force_" + compat.parent_of(name)), False
        ):
            return ""
        return "、".join(x[0] for x in self.yield_reasons() if compat.yields(x, name, private))

    @staticmethod
    def _is_private(event):
        try:
            return bool(event is not None and (event.is_private_chat() or not event.get_group_id()))
        except Exception:  # noqa: BLE001
            return False

    def active(self, name, event=None):
        """这个模块现在在干活吗：总开关开着、它自己的开关开着、没在让路（省 token 让路只是不拦，照样记账 → 算在干活）
        带 event（v0.4.2）：私聊里只在群里干活的同类插件不算让路"""
        if not self.alive_on() or not truthy(self.sub(name).get("enable"), True):
            return False
        if name == "budget":
            return True
        return not self.yield_reason(name, private=self._is_private(event))

    def _tag(self, name):
        if not self.alive_on():
            return "（总开关关着）"
        if not truthy(self.sub(name).get("enable"), True):
            return "（只记账、不拦）" if name == "budget" else "（关）"
        why = self.yield_reason(name)
        if why and name == "budget":
            return f"（只记账、不拦：装了 {why}）"
        if name == "gather":  # （B9 alive-02）等他说完再回私聊、群里分开停用：只停一边的写明另一边照常
            whyp = self.yield_reason(name, private=True)
            if why and not whyp:
                return f"（群里停用了，交给 {why}；私聊照常）"
            if whyp and not why:
                return f"（私聊停用了，交给 {whyp}；群里照常）"
            if why and whyp and why != whyp:
                return f"（群里交给 {why}、私聊交给 {whyp}，都停用了）"
        return f"（停用了，交给 {why}）" if why else ""

    def gather_word(self):
        """/活人感 里攒一攒那一格：两边都在让路 → 不工作；只让一边 → 开（另一边照常，_tag 里写明）"""
        if not self.alive_on() or not truthy(self.sub("gather").get("enable"), True):
            return "不工作"
        return "不工作" if self.yield_reason("gather") and self.yield_reason("gather", private=True) else "开"

    # ───────── 钩子 ─────────
    @filter.custom_filter(_Arrive)
    @filter.event_message_type(filter.EventMessageType.ALL, priority=sys.maxsize - 1)
    async def on_message(self, event: AstrMessageEvent):
        """每条消息先过一遍：等他说完再回、群聊节奏（要不要接话）、分段和引用都在这里记一笔。"""
        # 每条消息：记一笔 →（B4）4.30 正在回时的免打扰闸门 → 发消息记一笔 → 群聊节奏（要不要接）→ 攒一攒（记内容）
        # →（B4）被 @ / 私聊的这一轮不走流式。都不拦（入口闸门只禁止默认链路、不 stop_event）；出错各自兜住
        if not self.alive_on():
            return
        self.mask.learn(event)  # 记下平台实例是哪种平台（打码时 QQ 和别的平台分开编号）
        raw = notice_of(event)
        if raw is not None:
            self._note_notice(raw)  # （B12 alive-ux-04）体检「QQ 通知」那一行：撤回 / 正在输入最近一次什么时候收到的
            # QQ 的通知（撤回 / 戳一戳 / 正在输入…）：不是有人说了一句，只记「撤回了哪条」「他还在输入」；
            # （B8 alive-rhythm-08）戳了它一下 → 群聊节奏记下（他下一句按接话算）、按概率回戳（零成本）
            self.send.on_notice(event, raw)
            self.gather.on_notice(event, raw)
            try:
                self.rhythm.on_poke(event, raw)
            except Exception as e:  # noqa: BLE001  戳一戳出错不能连累别的
                logger.debug(f"{TAG} 戳一戳那一步出错：{e!r}"[:200])
            return
        if self.is_internal(event):
            # （B4 gather-07）4.30 的唤醒那一轮（定时任务 / 后台任务 / 子代理 / 别的插件 run_turn）：不是群友说的话 ——
            # 不攒（_Arrive 那一步也跳过了）、不进群聊节奏的最近群聊、不算「他又说了一句」（刹车 / 叫停）
            try:
                self.bump("wakeup")
            except Exception:  # noqa: BLE001
                pass
            return
        try:
            self.note_msg(event)
        except Exception:
            pass
        self._steer_gate(event)  # （B4）4.30：这个会话正在回时，免打扰先在这儿判（追加在等待钩子之前就截走）
        self.send.heard(event)
        if event.get_group_id():
            self._saw_group(event)  # （v0.7.0「这一阵」）见过的群：面板的选群下拉
            await self.rhythm.on_group(event)
            self.send.woke(event)
        self.gather.on_message(event)
        if bool(getattr(event, "is_at_or_wake_command", False)) and not fk.default_llm_blocked(event):
            try:  # （B4 C1）被 @ / 私聊 / 唤醒词叫它的这一轮不走流式（群聊节奏决定接的，_trigger 里已经设了）
                self.no_stream(event, "woken")
            except Exception:  # noqa: BLE001
                pass

    @filter.event_message_type(filter.EventMessageType.ALL, priority=-sys.maxsize + 20)
    async def on_message_tail(self, event: AstrMessageEvent):
        """这条消息别的插件都处理完以后收个尾（不会叫模型的那条不再等）。"""
        # 插件都跑完了：这条不会叫模型的，告诉攒一攒「它不会再来了」；（B4）这一轮在入口被挡了（本插件 / 用 fishkit 的兄弟插件）→
        # 替天使之心收口（它在自己的 handler 里登记「处理中」，比我们的入口闸门晚）
        self.gather.on_message_tail(event)
        try:
            fk.release_if_blocked(self.context, event)
        except Exception:  # noqa: BLE001
            pass

    @filter.on_astrbot_loaded()
    async def on_loaded(self):
        """所有插件加载完以后：马上查一遍有没有装同类插件。"""
        # 所有插件都加载完了：马上查一遍有没有同类插件（开机时本插件可能比它们先加载，不然要等 20 秒才让路）
        self._yield_at = 0.0
        try:
            self.yield_reasons()
        except Exception as e:
            logger.debug(f"{TAG} 加载完查同类插件出错：{e!r}")

    @_hook("on_plugin_loaded")
    async def on_plugin_load(self, metadata=None):
        """别的插件装上或重载时：马上重新认一遍同类插件。"""
        # （B9 统一做法一.6）别的插件装上 / 启用 / 重载好了：马上重新查让路（不用等 20 秒）。两版都有这个钩子，老版本没有就不挂。
        # （v0.6.1）第一次加载的这次运行里，旧三个插件比本插件晚加载好的：这时再搬它的配置
        self._migrate_late(metadata)
        self._recheck_yield(back=metadata)

    @_hook("on_plugin_unloaded")
    async def on_plugin_unload(self, metadata=None):
        """别的插件卸掉或停用时：马上重新认一遍同类插件。"""
        # （B9）别的插件卸载 / 停用了：马上重新查。这时它在 AstrBot 的列表里还算启用着（4.29.4 star_manager：先 terminate、
        # 调这个钩子，再改 activated），所以按名字先排除它 30 秒
        self._recheck_yield(skip=metadata)

    @_hook("on_platform_loaded")
    async def on_platform_ready(self):
        """QQ 平台加载好以后再体检一次（只把要处理的写进日志）。"""
        # （B12 统一做法三.1）平台加载好了（开机时插件比平台先加载：加载时那一次看不到 QQ）：再体检一次，日志只写问题行
        # （同一行这次运行只写一次）。几个平台各来一次
        self._platform_loaded = True
        if self._closed or not self.alive_on():
            return
        await self.checkup_boot("平台加载完")

    @filter.on_waiting_llm_request(priority=WAIT_PRIORITY)
    async def on_waiting(self, event: AstrMessageEvent):
        """要叫模型之前：等他说完再回、免打扰、省 token 在这里决定这一轮回不回。"""
        # 要叫模型了：攒一攒等 →（被停掉就结束）→ 免打扰（v0.5.0）→（B7）私聊收尾守卫 → 省 token 掷骰子 →（被拦就结束）→ 群聊节奏记「正在回话」
        # （B4）4.29.4 在会话管理里关了本插件：钩子照样来 → 不管；4.30 的唤醒那一轮（定时任务 / 后台任务…，用户自己设的、挡了就再也送不出去）：
        # 不攒、不拦（跟入口闸门一样只管真人），只记「正在回话」
        if not self.alive_on() or not await self._hook_ok(event):
            return
        if self.is_internal(event):
            self.rhythm.mark_busy(event)
            return
        if await self.gather.wait(event):
            return
        if self._quiet_stop(event):  # （v0.5.0）免打扰时段；（v0.7.0）面板设的临时免打扰、这个群「先别主动说话」
            return
        if self.rhythm.closing_stop(event):  # （B7 alive-rhythm-03）私聊互道晚安：它已经道过别、这句又只是「晚安 / 嗯嗯」→ 不回
            return
        with self.preset_scope(event):  # （v0.7.0）这个群的临时档位：省 token 的曲线按那一档算（出了这一段照配置，不串到别的群）
            if not self.yield_reason("budget", private=self._is_private(event)) and self.budget.gate(event):
                return
        self.rhythm.mark_busy(event)
        self.send.waiting(event)
        self.gather.queued(event)  # （B9 alive-gather-01）4.29：各道闸都放行了，这一轮去排会话锁 → 记成「排着」（他再补一句就并进去）
        self.send.typing_start(event)  # （B9 alive-C3）私聊「对方正在输入…」：各道闸都放行了才起，被拦的轮次不调

    @filter.on_llm_request(priority=FIRST_PRIORITY)
    async def on_llm_req_first(self, event: AstrMessageEvent, req: ProviderRequest):
        """排队时他又补了一句、已经并进上一轮的：这一轮就不再叫模型了。"""
        # （B9 alive-gather-01）回话请求的第一步（4.29：这一轮刚拿到会话锁、真要叫模型了）：
        # 排队时他又补了一句要回的、已经并进那一轮了 → 这一轮停掉（不叫模型），撤销它在等待钩子里记的省 token 放行、群聊节奏「正在回话」、
        # 发消息的等回登记；他补的是不叫模型的话 → 补进这一轮的请求。同步做完、不 await（排在后面的那条在同一轮事件循环里看它开没开始）。
        # 会话里关了本插件的那一轮 on_waiting 没记「排着」，这里什么都不做；4.30 不记「排着」，也什么都不做
        if not self.alive_on():
            return
        try:
            if self.gather.started(event, req):
                self.budget.ungate(event)
                self.rhythm.unmark_busy(event)
                self.send.unwait(event)
        except Exception as e:  # noqa: BLE001  这里出错：这一轮照常
            logger.debug(f"{TAG} 回话请求第一步出错（这一轮照常）：{e!r}"[:200])

    @filter.on_llm_request(priority=40)
    async def on_llm_req(self, event: AstrMessageEvent, req: ProviderRequest):
        """叫模型时把群聊节奏、发出去前检查要的几句提示带给模型这一轮。"""
        if not self.alive_on() or not await self._hook_ok(event):
            return
        before = {id(p) for p in (getattr(req, "extra_user_content_parts", None) or [])}
        self.rhythm.on_llm_req(event, req)
        self.guard.on_llm_req(event, req)
        self.send.on_llm_req(event)
        mine = [
            id(p)
            for p in (getattr(req, "extra_user_content_parts", None) or [])
            if id(p) not in before
        ]
        if mine:  # 本插件自己加的段落：最后防伪造那一步不动
            event.set_extra("alive_parts", mine)

    @filter.on_llm_request(priority=LATE_PRIORITY)
    async def on_llm_req_late(self, event: AstrMessageEvent, req: ProviderRequest):
        """叫模型前最后一步：防止群友冒充系统提示，顺便记一下这一轮的请求。"""
        # 回话请求的最后一步：防伪造（v0.3.0；AstrBot 的群聊上下文这时候已经加进来了；B5 起也认 AstrBot 自己的段落标记）；
        # （B11 alive-budget-09）省 token 记一下这个会话的人设哈希和对话记录条数（只读不改：缓存命中率低时说得出原因）
        if not self.alive_on() or not await self._hook_ok(event):
            return
        self.guard.neutralize(req, set(event.get_extra("alive_parts") or []), event=event)
        self.budget.note_request(event, req)

    @filter.on_llm_response(priority=sys.maxsize - 1)
    async def on_llm_resp(self, event: AstrMessageEvent, resp: LLMResponse):
        """模型回完：记账（省 token），看回复是不是空的、是不是报错。"""
        # 模型回完：（B6）记工具发过的话 → 省 token 记账（B11：先查这一轮用的哪个模型、走的哪个接口，按模型的价算）→ 兜底
        if not self.alive_on() or not await self._hook_ok(event):
            return
        self.note_tool_sends(event)  # （B6）这一轮工具发过的话先记上（兜底要看「这一轮已经说过话」）
        info = None
        if self.recording():
            try:
                info = await self.budget.turn_model(event, resp)
            except Exception:  # noqa: BLE001  查不到模型就按原始返回里的记
                info = None
        self.budget.on_resp(event, resp, info=info)
        await self.guard.on_llm_resp(event, resp)

    @filter.on_decorating_result(priority=sys.maxsize - 1)
    async def on_decorate(self, event: AstrMessageEvent):
        """发出去之前：洗掉报错、思考过程、英文草稿这些不该发的。"""
        if not self.alive_on() or not await self._hook_ok(event):
            return
        self.note_tool_sends(event)  # （B6）这一轮工具发过的话先记上（最近群聊里排在最终回复前面；复读要比）
        if not await self.guard.on_decorate(event):
            self.rhythm.on_decorate(event)
        self.send.arm(event)

    @filter.on_decorating_result(priority=SPLIT_PRIORITY)
    async def on_decorate_last(self, event: AstrMessageEvent):
        """发出去之前最后一步：一段回话切成两三条，像人一样分开发。"""
        # （B10 alive-send-01）发送前最后一步（别的插件都改完了：表情包插进来的图、别家的清洗都在里面）：自己分段 ——
        # 前几段自己发（经这一轮的薄壳：打字节奏 / 刹车 / 叫停 / 引用照常），最后一段交回 AstrBot 发。只管上过弦的模型回话；
        # 出错 / 不该接管的照 AstrBot 原来的样子发
        if not self.alive_on():
            return
        try:
            if not await self._hook_ok(event):
                return
            await self.send.split_send(event)
        except Exception as e:  # noqa: BLE001  这一层出错不能连累 AstrBot 发消息
            logger.warning(f"{TAG} 自己分段那一步出错（照 AstrBot 原来的样子发）：{e!r}"[:200])

    @_hook("on_using_llm_tool", priority=sys.maxsize - 1)
    async def on_llm_tool(self, event: AstrMessageEvent, tool=None, tool_args=None):
        """模型用工具往当前会话发消息时，先把那几句洗干净。"""
        # （B6 alive-guard-07）模型要调工具了：send_message_to_user 发到当前会话的那几段字先原地洗一遍（tool_args 就是随后执行用的那个 dict，
        # 两版都是）；洗空了这次不发（工具回模型一句报错）。别的工具、跨会话、带图的不动。排最前（max-1）：跟发送前那一步一样，别的插件拿到的是洗过的
        if not self.alive_on() or fk.tool_name(tool) != fk.SEND_TOOL or not await self._hook_ok(event):
            return
        try:
            self.guard.on_tool(event, tool, tool_args)
        except Exception as e:  # noqa: BLE001  这里出错工具照原样发
            logger.debug(f"{TAG} 工具调用前那一步出错：{e!r}"[:200])

    @_hook("on_llm_tool_respond", priority=sys.maxsize - 1)
    async def on_llm_tool_done(self, event: AstrMessageEvent, tool=None, tool_args=None, tool_result=None):
        """模型用工具发出去的话，记成它说过的话。"""
        # （B6）工具调完了：send_message_to_user 真发到当前会话的那几句（AstrBot 自己记的）马上记成她说过的话（群聊节奏、复读要比的）
        if not self.alive_on() or fk.tool_name(tool) != fk.SEND_TOOL or not await self._hook_ok(event):
            return
        self.note_tool_sends(event)

    def note_tool_sends(self, event):
        """（B6 alive-guard-07）这一轮模型用 send_message_to_user 发到当前会话、AstrBot 记下的那几句（fk.tool_sent_texts，发成功才记）里还没记过的：
        群聊节奏记成她说过的话（最近群聊、她在回谁、接话窗口、在线一阵：rhythm.tool_said），兜底记进「她最近发过的」（复读要比：guard.remember）。
        工具调完、模型回完、发送前、这一轮结束都会来问：按事件上的计数（alive_tool_noted）每句只记一次。→ 这次新记了几句"""
        try:
            texts = fk.tool_sent_texts(event)
            n0 = int(fk.get_extra(event, "alive_tool_noted", 0) or 0)
            new = texts[n0:]
            if not new:
                return 0
            fk.set_extra(event, "alive_tool_noted", len(texts))
        except Exception:  # noqa: BLE001
            return 0
        try:  # （复查 S17）工具已经把话发出去了：私聊「正在输入」停掉（不然发完那句又冒出「正在输入」，最多挂 60 秒）
            self.send.typing_stop(event)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.guard.check_wash(event, new)  # 洗过的那次 AstrBot 发出去的还是原样 → 原地改不生效了：日志说一次
        except Exception:  # noqa: BLE001
            pass
        for t in new:
            try:
                self.rhythm.tool_said(event, t)
            except Exception as e:  # noqa: BLE001  记不上只是群聊节奏少知道一句
                logger.debug(f"{TAG} 记工具发的话（群聊节奏）出错：{e!r}"[:200])
            try:
                self.guard.remember(event, t)
            except Exception:  # noqa: BLE001
                pass
        try:
            self.bump("tool_sent", len(new))
        except Exception:  # noqa: BLE001
            pass
        return len(new)

    def tool_spoke(self, event):
        """（B6）这一轮模型已经用 send_message_to_user 往当前会话发过话了（兜底 / 群聊节奏看：最终空回不补调、[[不说]] 不当没接）"""
        return self.guard.tool_spoke(event)

    @_hook("on_plugin_error", priority=ERR_HOOK_PRIORITY)
    async def on_plugin_err(self, event: AstrMessageEvent, plugin_name=None, handler_name=None, error=None, traceback_text=None):
        """别的插件出错时，群里不发那句「:( 在调用插件…时出现异常」。"""
        # （B4 alive-guard-02）插件处理这条消息时抛了异常：群里不让 AstrBot 发「:(\n\n在调用插件…时出现异常」那句（stop_event），
        # 私聊交给发送前那一步换成「回不上时说一声」。挂最低优先级：别的也挂了这个钩子的插件（AstrNa 这类）先拿到
        if not self.alive_on():
            return
        try:
            if not await self._hook_ok(event):
                return
            self.guard.on_plugin_error(event, plugin_name, handler_name, error)
        except Exception as e:  # noqa: BLE001  这里出错 AstrBot 照原样发那句
            logger.debug(f"{TAG} 插件报错那一步出错：{e!r}"[:200])

    @_hook("on_agent_begin", priority=sys.maxsize - 1)
    async def on_agent_begin(self, event: AstrMessageEvent, run_context=None):
        """记下这个会话正在回。"""
        # （B4）这个会话开始回了：记「正在回」（4.30 的运行中追加谁的话都并，正在回时群聊节奏不接话、免打扰挪到消息入口）
        try:
            self.turns.begin(event.unified_msg_origin, token=id(event))
        except Exception:  # noqa: BLE001
            pass

    @_hook("on_agent_done", priority=sys.maxsize - 1)
    async def on_agent_done(self, event: AstrMessageEvent, run_context=None, response=None):
        """这一轮回完了：清掉「正在回」，模型报错的记一笔。"""
        # （B4）这一轮回完了（4.30：报错、叫停也来；4.29.4：接口报错不来，靠 BUSY_TTL 超时）：清掉「正在回」；
        # 报错了 → 兜底计数、按完整原文分类；4.30 调过工具的 → 记一笔「前几次的用量拿不到」
        try:
            self.turns.end(event.unified_msg_origin, token=id(event))
        except Exception:  # noqa: BLE001
            pass
        try:  # （复查 S17）这一轮回完了：私聊「正在输入」不再刷（空回 / 工具发完就收尾的那种不走发送前那一步，不停会挂满 60 秒）
            self.send.typing_stop(event)
        except Exception:  # noqa: BLE001
            pass
        if self.is_internal(event):
            # （复查 S9）4.30 的唤醒那一轮（后台任务 / 定时…）在等待钩子里记过群聊节奏的「正在回话」：回完就撤掉自己记的那一笔
            # （它不一定往群里发，after_message_sent 不来的话这个群会被当成「正在回话」90 秒：不接话、不冷场试探）
            try:
                self.rhythm.unmark_busy(event)
            except Exception:  # noqa: BLE001
                pass
        if not self.alive_on():
            return
        try:
            if not await self._hook_ok(event):
                return
            self.note_tool_sends(event)  # （B6）这一轮工具发过的话（报错收尾的那一轮也算她说过）
            self.guard.on_agent_done(event, run_context, response)
            self.budget.on_agent_done(event, run_context, response)
        except Exception as e:  # noqa: BLE001  计数出错不能连累 AstrBot
            logger.debug(f"{TAG} on_agent_done 那一步出错：{e!r}"[:200])

    @filter.after_message_sent(priority=sys.maxsize - 1)
    async def after_sent_first(self, event: AstrMessageEvent):
        """这一轮的话都发完了：收起分段和引用的临时设置。"""
        # 这一轮的话都发完了：发消息模块上的弦先卸掉（总开关关了也要卸）；（B10）自己分段的那一轮先把 result.chain 换回整段
        # 真发出去的（别的插件在 after_message_sent 里读结果照样看得到整段）
        self.send.after_sent(event)

    @filter.after_message_sent(priority=50)
    async def after_sent(self, event: AstrMessageEvent):
        """发完以后记下它刚说了什么（群聊节奏、不复读自己用）。"""
        if self.session_reset(event):  # （B7 alive-rhythm-09）/reset、/new 成功了：先清本插件按会话留的东西，这句回执也不算她说过话
            return
        if not self.alive_on() or not await self._hook_ok(event):
            return
        self.rhythm.after_sent(event)
        self.guard.after_sent(event)  # （B5）记她这个会话最近发过的（复读要比；只在内存里）

    def session_reset(self, event):
        """（B7 alive-rhythm-09）AstrBot 的 /reset、/new 成功时在事件上打 RESET_FLAG（两版同名；AstrBot 自己的群聊上下文也按它清）：
        各模块按会话留的东西都清掉（有 on_reset 的都挂上：现在是群聊节奏；以后攒一攒、发消息有按会话缓存的也挂这里）。
        总开关关着也清（只清本插件自己的内存，不碰 AstrBot 的数据）；拿不到标记就什么都不做。→ True = 这是重置的那一轮"""
        try:
            if not event.get_extra(RESET_FLAG):
                return False
        except Exception:  # noqa: BLE001
            return False
        n = 0
        for mod in (self.rhythm, self.gather, self.send, self.guard, self.budget):
            fn = getattr(mod, "on_reset", None)
            if callable(fn):
                try:
                    n += int(fn(event) or 0)
                except Exception as e:  # noqa: BLE001  清不掉的那一块不影响别的
                    logger.debug(f"{TAG} /reset 以后清 {getattr(mod, 'name', '?')} 出错：{e!r}"[:200])
        try:
            logger.info(
                f"{TAG} {self.mask.log.umo(event.unified_msg_origin)} 重置了对话：本插件按这个会话留着的"
                f"（上次没接话的群聊、最近群聊、接话窗口、私聊的上一句）都清掉（这次清了 {n} 样）"
            )
        except Exception:  # noqa: BLE001
            pass
        return True

    def note_msg(self, event):
        """每条消息记一笔（面板「今天收到几条」）；（B12）体检要的「最近有消息的会话」也在这里记"""
        day = time.strftime("%Y-%m-%d")
        if self.stats.get("day") != day:
            self.stats.clear()
            self.stats["day"] = day
        self.stats["msgs"] = int(self.stats.get("msgs", 0)) + 1
        self._note_seen(event)

    # ───────── 给别的插件用（跟原来的省 token 插件一样的三个公开方法）─────────
    def record_usage(self, resp_or_usage, provider_id="", purpose="", model="", umo="") -> float:
        """别的插件自己调了模型、想算进省 token（老写法 record_usage(resp) 照旧）；总开关关着不记。
        可选（B11）：provider_id（用的哪个模型：按它的价算、峰谷价只乘 DeepSeek 官方接口）、model（直接给模型名）、
        umo（为哪个会话调的：算进那个群 / 那个人的账）；purpose 只写进调试日志，花费页一律算「别的插件交来的」。出错返回 0，不抛"""
        try:
            return self.budget.record_usage(resp_or_usage, provider_id=provider_id, purpose=purpose, model=model, umo=umo,
                                            external=True)
        except Exception as e:  # noqa: BLE001  公开方法：出错返回保守值
            logger.debug(f"{TAG} 别的插件交来的用量记不上：{e!r}"[:200])
            return 0.0

    def full_on(self) -> bool:
        return self.budget.full_on()

    def ask(self, kind="extra", conv="", uid="", name="", where="") -> tuple:
        """给别的插件的公开方法（复查 S12：整个兜住，出错 → (True, "")，跟没装活人感一样）"""
        try:
            q = self._quiet_for(kind, conv, where)  # （v0.5.0）免打扰时段：群里主动冒泡说不行
            if q:
                k, now = str(where or conv), time.time()
                if now - self._quiet_asked.get(k, 0) >= 600:
                    if len(self._quiet_asked) > 300:  # 只涨不跌的表：满了清一次
                        self._quiet_asked.clear()
                    self._quiet_asked[k] = now
                    logger.info(f"{TAG} [免打扰] {self.mask.log.where(k)} 想主动说一句 → 这次算了（{q}；10 分钟内同一处不再写）")
                return False, q
            if not self.active("budget"):
                return True, ""
            p = fk.parse_umo(conv) if conv else {}
            gk = f"{p.get('platform_id')}:{p.get('group_id')}" if p.get("type") == "group" and p.get("group_id") else ""
            with self.preset_scope(gk or None):  # （v0.7.0）那个群的临时档位
                return self.budget.ask(kind, conv=conv, uid=uid, name=name, where=where)
        except Exception as e:  # noqa: BLE001  公开方法：出错不往外抛
            logger.debug(f"{TAG} 别的插件问 ask() 出错（当没拦）：{e!r}"[:200])
            return True, ""

    def _token_denied(self, event):
        """「/省token」的权限在函数里判（Mario 11-28：AstrBot 的 ADMIN 过滤对没权限的人回「您(ID: 号码)的权限不足」，会把他的号贴进群）。
        只给 AstrBot 管理员（跟以前一样）→ None = 能用；否则要回的话：没号码的一句（同一个群 30 秒一次；AstrBot 关了「没权限时回一句」就不回）。
        不回时停掉这条（复查 M1：不然 AstrBot 拿它叫默认模型）"""
        if fk.is_astrbot_admin(event, self.context):
            return None
        rep = self._deny(event, TOKEN_DENY)
        if not rep:
            self._cmd_silent(event)
        return rep

    # ───────── 指令 ─────────
    @filter.custom_filter(_NotBare)
    @filter.command_group(CMD, alias=set(CMD_ALIAS))
    def budget_cmd(self):
        """省 token：看状态、火力全开、省着点、重新算"""
        pass

    @filter.custom_filter(_OnlyBare)
    async def cmd_bare(self, event: AstrMessageEvent):
        """光发 /省token：看状态"""
        d = self._token_denied(event)
        if d is not None:
            if d:
                yield event.plain_result(d)
            return
        yield event.plain_result(fk.scrub_digits(self.budget.status_text(), "#"))

    @budget_cmd.command("状态")
    async def cmd_status(self, event: AstrMessageEvent):
        """看花了多少、回复意愿、火力全开"""
        d = self._token_denied(event)
        if d is not None:
            if d:
                yield event.plain_result(d)
            return
        yield event.plain_result(fk.scrub_digits(self.budget.status_text(), "#"))

    def _by(self, event):
        """谁开的 / 谁点的（存进火力全开、重新算，面板和日志里显示）：「阿*（人#9c1e）」，不存原号"""
        try:
            return self.mask.who(
                event.get_sender_name(), event.get_sender_id(), self.mask.ptype_of(event)
            )
        except Exception:  # noqa: BLE001
            return "管理员"

    @budget_cmd.command("火力全开")
    async def cmd_full(self, event: AstrMessageEvent, how: str = "", unit: str = ""):
        """暂时不省：/省token 火力全开 [小时数|一直]（默认 3 小时）"""
        d = self._token_denied(event)
        if d is not None:
            if d:
                yield event.plain_result(d)
            return
        yield event.plain_result(self.budget.cmd_full(how, unit, self._by(event)))

    @budget_cmd.command("省着点")
    async def cmd_save(self, event: AstrMessageEvent):
        """关掉火力全开"""
        d = self._token_denied(event)
        if d is not None:
            if d:
                yield event.plain_result(d)
            return
        yield event.plain_result(self.budget.cmd_save(self._by(event)))

    @budget_cmd.command("重新算")
    async def cmd_reset(self, event: AstrMessageEvent):
        """花费从现在重新算（过了统计窗口自动失效）"""
        d = self._token_denied(event)
        if d is not None:
            if d:
                yield event.plain_result(d)
            return
        yield event.plain_result(self.budget.cmd_reset(self._by(event)))

    @filter.command("活人感")
    async def cmd_alive(self, event: AstrMessageEvent, sub: str = ""):
        """看活人感现在的状态；「/活人感 体检」查哪里没配好（群主、群管理员在本群也能看），「/活人感 排障」导出排障信息。"""
        # 看活人感的状态：哪些模块开着、有没有让路、今天的数（AstrBot 管理员）；/活人感 体检：通用 + AstrBot 设置 + 活人感自己的
        # （群主 / 群管理员在本群也能看）；/活人感 自检：留作别名（AstrBot 管理员照旧回老的那段）；/活人感 排障：只回一句去面板导出（B13）。
        # （B12）权限在函数里判：体检要给群主 / 群管理员看，指令上不能再挂 ADMIN。群里的指令回复：5 位以上的数字一律换成 #。
        # （复查 M1）这次不回（30 秒限频、没权限那句被限频、AstrBot 关了「没权限时回一句」）也要 stop_event：既不发东西又不停，
        # AstrBot 会把「/活人感 体检」当成跟它聊天、叫默认模型回进群（两版 process_stage/stage.py 都这样；以前挂 ADMIN 时由唤醒阶段停）
        s = str(sub or "").strip()
        if s in CHECKUP_WORDS:
            rep = await self.checkup_reply(event)
        elif s in ("自检", "检查", "selfcheck", "check"):
            rep = await self.selfcheck_reply(event)
        elif s in TROUBLE_WORDS:  # （B13 alive-ux-14）排障信息不贴在群里：只回一句「去面板点」
            rep = self.trouble_reply(event)
        elif not fk.is_astrbot_admin(event, self.context):  # 看状态（各群的数、让路）只给 AstrBot 管理员
            rep = self._deny(event, STATUS_DENY)
        else:
            try:
                await self._refresh_sessions()
            except Exception:  # noqa: BLE001
                pass
            rep = fk.scrub_digits(self.status_text(), "#")
        if rep:
            yield event.plain_result(rep)
        else:
            self._cmd_silent(event)

    @staticmethod
    def _cmd_silent(event):
        """（复查 M1）指令这次不回：停掉这条（不然 AstrBot 拿它叫默认模型）。停不下来也不往外抛"""
        try:
            event.stop_event()
        except Exception:  # noqa: BLE001
            pass

    def _budget_word(self):
        """/活人感 里省 token 那一格：开 / 只记账（关了「开启省 token」：照样记账，只是不拦）/ 不工作"""
        if self.active("budget"):
            return "开" + self._tag("budget")
        if self.recording():
            return "只记账、不拦（「开启省 token」关着）"
        return "不工作" + self._tag("budget")

    def _spend_line(self):
        """/活人感 里「额外调模型」那一行：每种用途今天调了几次 / 上限（按 AstrBot 时区分天）、停着的写停到几点"""
        try:
            sp, bits = self.spend, []
            for f in ("judge", "tail", "line", "rescue"):
                s = f"{SPEND_NAMES[f]} {fk.fmt_count(sp.used(f))}/{fk.fmt_count(sp.limit_of(f))}"
                until = sp.trip.get(f, 0)
                if until and until > sp.now():
                    s += f"（连着失败，停到 {sp.clock.hm(until)}）"
                bits.append(s)
            return "额外调模型（今天）：" + " · ".join(bits)
        except Exception:  # noqa: BLE001
            return "额外调模型（今天）：读不出来"

    def status_text(self):
        g, r, gd = self.gather._today(), self.rhythm.daily.today(), self.guard.today()
        bt = self.budget.b.today()
        npass, nskip = sum(bt["pass"].values()), sum(bt["skip"].values())
        w = self.budget.b.curve(self.budget.b.spent())
        try:  # （B12）第一行带上体检的汇总（60 秒缓存；体检自己出错不连累状态；十.1 的写法：fishkit.check_status_line）
            items = list((self.checkup_cached() or {}).get("items") or [])
            ck = " · " + fk.check_status_line(fk.check_counts(items), "/活人感 体检")
        except Exception:  # noqa: BLE001
            ck = ""
        lines = [
            f"鱼力max · 活人感 v{VERSION}（档位：{self.preset_name()}）"
            + ("" if self.alive_on() else "（总开关关着：什么都不做）") + ck,
        ]
        try:  # （v0.7.0 统一做法十一.6）看状态的指令第一行下面写现在的临时设置（面板「这一阵」设的，到点自己恢复）
            ht = self.holds.text(limit=4)
            if ht:
                lines.append(ht + "（面板「这一阵」里能撤销）")
        except Exception:  # noqa: BLE001
            pass
        lines += [
            f"等他说完再回：{self.gather_word()}{self._tag('gather')}　群聊节奏：{'开' if self.active('rhythm') else '不工作'}{self._tag('rhythm')}",
            f"省 token：{self._budget_word()}　发出去前检查：{'开' if self.active('guard') else '不工作'}{self._tag('guard')}",
        ]
        found = self.yield_reasons() if self.alive_on() else []
        for x in found:
            gone = [m for m in compat.mods_of(x) if self.yield_reason(m) or self.yield_reason(m, private=True)]
            if gone:
                lines.append(f"装了 {x[0]}：{compat.scope_text(gone, self._where_map(x))}停用了（交给它）")
        lines.append(
            f"今天：等他说完合并了 {g['merges']} 次（省 {g['saved']} 次调用；还排着他撤回了、没回 {g['recall_skip']} 轮）· "
            f"接话 {r.get('follow', 0)} 次 / 插话 {r.get('chat', 0)} 次 / "
            f"想了想没接 {r.get('silent', 0)} 次 · 省 token 回了 {npass} 次、跳过 {nskip} 次（现在意愿 {w:.0%}）"
        )
        b8 = {k: int(r.get(k, 0) or 0) for k in ("repeat", "lurk", "poke_back", "stale", "burst", "line_stale", "line_dup")}
        if any(b8.values()):  # （B8）自己开口要克制：今天有过才多这一行
            lines.append(
                f"群聊节奏（今天）：跟复读 {b8['repeat']} 次 · 答没人答的求助 {b8['lurk']} 次 · 回戳 {b8['poke_back']} 次 · "
                f"插话插晚了没发 {b8['stale']} 次 · 5 分钟说太多拦下 {b8['burst']} 次 · 冷场 / 收尾想好了没发 {b8['line_stale'] + b8['line_dup']} 次"
            )
        cats = self.guard.cats_text()
        lines.append(
            f"发出去前检查：拦下报错 {gd['errors']} 次" + (f"（{cats}）" if cats else "")
            + f" · 补了空回复 {gd['rescued']} 次 · 去客服腔 {gd['tone']} 次"
            + (f" · 插件报错没发到群里 {gd['plugin_err']} 次" if gd.get("plugin_err") else "")
        )
        al = self.guard.alert()
        if al:  # （B4 ux-03）10 分钟里同一类报错 ≥ 3 次：多一行说原因、去哪改
            lines.append(f"注意：最近 10 分钟「{al['name']}」{al['n']} 次 —— {al['why']}；{al['fix']}")
        lines.append(self._spend_line())
        sd, sc = self.send.today(), self.send.conf
        split_y = self.yield_reason("send_split")
        split_w = (f"关（装了 {split_y}，交给它分）" if split_y and sc("self_split")
                   else (f"开（最多 {self.send._split_max()} 条）" if sc("self_split") else "关"))
        avg = f"，平均 {sd['split_segs'] / sd['split']:.1f} 段" if sd.get("split") else ""
        try:  # （B12 alive-send-09）开着却没在管的那几样（原因在体检「分段和引用」那一条）
            dead = [r["name"] for r in self.send.effective(self.context.get_config()) if r["on"] and not r["live"]]
        except Exception:  # noqa: BLE001
            dead = []
        lines.append(
            f"分段和引用{'' if self.active('send') else '（不工作）'}：自己分段{split_w} · 打字节奏{'开' if sc('typing_human') else '关'} · "
            f"打字刹车{'开' if sc('typing_brake') else '关'} · 撤回 / 算了叫停{'开' if sc('halt') else '关'} · "
            f"群里引用 {QUOTE_LABEL.get(sc('quote_mode'), sc('quote_mode'))}；"
            f"今天自己分段 {sd.get('split', 0)} 轮{avg} · 刹车 {sd['braked']} 次 · 叫停 {sd['halted']} 次（没发 {sd['halt_segs']} 段）· "
            f"引用换成找她的那条 {sd['quote_moved'] + sd['quote_added']} 次 · 去掉不该挂的引用 {sd['quote_dropped']} 次"
            + (f"；开着没在管：{'、'.join(dead)}（原因发 /活人感 体检 看）" if dead else "")
        )
        it = self.rhythm.it_daily.today(time.strftime("%Y-%m-%d"))
        mode = self.rhythm.conf("inner_mode")
        if mode == "live":  # （v0.7.0 十.7）接话打分是实验功能：默认（影子）不显示这一行，打开「生效」的才写
            lines.append(
                f"接话打分（{inner.MODE_NAME.get(mode, mode)}，线 {self.rhythm.conf('inner_threshold'):g}）：今天打了 {it['scored']} 次 · "
                f"打分说接 {it['it_take']} / 不接 {it['it_skip']} / 拿不准 {it['it_ask']} · 实际接了 {it['now_take']}"
                + f" · 没接后来又 @ 它 {it['at_after']} · 接了模型选不说 {it['silent']}"
            )
        q = self.quiet_now()
        lines.append(
            (f"免打扰：{'、'.join(q['spans'])}（{q['tz']}）" if q["spans"] else "免打扰：没设")
            + ((f" · 现在在免打扰（{q['span']}，面板设的，还有 {q['left_min']} 分钟）" if q.get("temp")
                else f" · 现在在免打扰（还有 {q['left_min']} 分钟）") if q["on"] else "")
            + (" · 被 @ 也不回" if q["spans"] and q["at_too"] else "")
            + (f" · 今天拦下 {self.stats.get('quiet', 0)} 次" if self.stats.get("quiet") else "")
        )
        lines.append(f"AstrBot：{self.caps_line()}")  # （B4）这一版各走的哪一路
        return "\n".join(lines)

    # ───────── 最近没回的 @ / 私聊（B13 alive-ux-02，按复核缩小：只记卡在哪一关）─────────
    def note_miss(self, event, code, why="", cat="", text=None):
        """有人找它的一条（私聊 / 群里 @ / 引用 / 唤醒词：跟省 token「有人找它」同一口径，pick_kind 是 private / direct）在某一关停下了 →
        记进「最近没回的」环形表（core/trace.Ring：只在内存里、最多 80 条、重启就清）。
        人：名字原样只在内存里（面板出口只留第一个字，full=1 才给原名）+ 显示编号 + ref；群：显示编号 + ref；
        原话：认得出的名字只留第一个字、5 位以上的数字换成 #、最多 20 字（text="" = 不记原话，比如他撤回的那句）。
        4.30 的唤醒那一轮、没人找它的（接话 / 挑着接 / 冒泡 / 别的插件让它说的）不记。出错不往外抛 → True = 记了"""
        try:
            if event is None or self.is_internal(event):
                return False
            private = self._is_private(event)
            kind = pick_kind(event.get_extra("fatfish_kind"), private, bool(getattr(event, "is_at_or_wake_command", False)))
            if kind not in SOUGHT_KINDS:
                return False
            pm, pt = self.mask, self.mask.ptype_of(event)
            gid, uid = fk.norm_id(event.get_group_id()), fk.norm_id(event.get_sender_id())
            name = str(event.get_sender_name() or "")
            if text is None:
                names = member_names(self.shared.recent, f"{event.get_platform_id()}:{gid}", [name]) if gid else {name}
                shown = pm.clean(getattr(event, "message_str", "") or "", names, TR.TEXT_MAX)
            else:
                shown = pm.clean(text, {name}, TR.TEXT_MAX) if text else ""
            row = self.trace.add({
                "code": str(code), "why": pm.reasons(fk.scrub_digits(why, "#")) if why else "", "cat": str(cat or ""),
                "via": "private" if private else "at", "where": "私聊" if private else pm.gid(gid, pt),
                "gref": "" if private else pm.gref(gid, pt), "who": name, **pm.stamp(uid, pt), "text": shown,
            })
            if row is not None and row.get("real"):
                self.bump("miss")  # 今天真没回的有几条（落盘，跟「今天收到几条」一样按天清零）
            return row is not None
        except Exception as e:  # noqa: BLE001  记不上只是面板少一行
            logger.debug(f"{TAG} 记「没回的」出错：{e!r}"[:200])
            return False

    def trace_state(self, full=False, limit=None):
        """面板总览「最近没回的 @ / 私聊」：新的在前；人只给名字首字 + 编号，群只给编号；full=True 时同一条里加 raw_id / raw_name / raw_gid。
        reasons：每种原因码卡在哪一关、怎么办、去哪改（fishkit 的位置表：「插件卡片上的齿轮 → …」/ AstrBot 那边的点法）"""
        pm, rows = self.mask, []
        for r in self.trace.list(limit=limit):
            out = {k: r.get(k) for k in ("t", "code", "stage", "why", "cat", "via", "where", "gref", "text", "real", "n")}
            out.update(pm.per_stored(r, full))
            out["stage_name"] = TR.STAGE_NAME.get(r.get("stage"), "")
            out["cat_name"] = ERR_NAMES.get(r.get("cat"), "") if r.get("cat") else ""
            if full and r.get("gref"):
                raw = pm.reveal(r["gref"])
                if raw:
                    out["raw_gid"] = str(raw).rpartition(":")[2]
            rows.append(out)
        reasons = {}
        ver = str((self.caps or {}).get("astrbot") or "")
        for x in TR.reason_rows():
            try:  # （v0.7.0 十一.1）去哪改：fishkit 的位置表（本插件配置 / AstrBot 的模型提供商、日志）
                where = SC.where_of(x["ref"], self._schema, ver) if x["ref"] else ""
            except Exception:  # noqa: BLE001
                where = ""
            reasons[x["code"]] = dict(x, where=where)
        day = time.strftime("%Y-%m-%d")
        return {
            "rows": rows, "cap": self.trace.cap, "reasons": reasons, "counts": self.trace.counts(),
            "today": int(self.stats.get("miss", 0) or 0) if self.stats.get("day") == day else 0,
        }

    # ───────── 面板「花费」页 / 导出排障信息（B13 统一做法四.5、alive-ux-14）─────────
    def _model_texts(self):
        """花费页「用哪个模型」那一格：四种用途各用哪个（选的 / 留空退到哪 / 选的找不到了）、没在用的写原因（模型 id 里的长数字换成 #）"""
        out = {}
        try:
            models = self._fact_models()
        except Exception:  # noqa: BLE001
            return out
        for f, m in models.items():
            fb = SC.FALLBACK_NAME.get(str(m.get("fallback") or ""), "对话模型（往往最贵）")
            pid = fk.scrub_digits(str(m.get("pid") or ""), "#")
            if not m.get("used"):
                txt = f"没在用：{m.get('off_why') or '关着'}"
            elif pid and m.get("exists") is False:
                txt = f"选的「{fk.clip(pid, 24)}」找不到了 → {fb}"
            elif pid:
                txt = f"选的：{fk.clip(pid, 24)}"
            else:
                txt = f"留空 → {fb}"
            out[f] = txt
        return out

    def spend_page(self):
        """花了多少（统一做法四.5；v0.7.0 十.2 面板外壳读 brief / rows / money / notes）：只有数，没有原话、没有号码。
        老字段（total、head、每行的 used / max / tok / d7 / trip / after）照留；外壳要的另加：
        brief {calls, cap, money: "¥x" / "", off}、每行 {use, today_text, paused, tokens_text, d7_text, after_cap, model}、
        money「约 ¥x」（花了钱才写）、notes（表下面的小字）"""
        page = self.spend.page(self._model_texts())
        tot = page.get("total") or {}
        try:
            fm = self._fact_models()
        except Exception:  # noqa: BLE001
            fm = {}
        for r in page.get("rows") or []:
            used, mx = int(r.get("used") or 0), int(r.get("max") or 0)
            tok = r.get("tok")
            r["use"] = str(r.get("name") or "")
            m, cc, tail = fm.get(str(r.get("feat") or "")) or {}, r.get("chat_cap"), ""
            if (cc is not None and r.get("route") != "decision" and not str(m.get("pid") or "")
                    and str(m.get("fallback")) == "chat" and 0 <= int(cc) < mx):
                # （v0.7.0 十一.7）面板写实际上限：没另选模型、也没有判断模型那一路时，全走对话模型、按更低的上限算
                # （有判断模型那一路时两路共用上限、对话模型那一路的上限写在「到上限以后」里）
                mx, tail = int(cc), "（没另选模型）"
            r["today_text"] = (f"{fk.fmt_count(used)} / {fk.fmt_count(mx)}" if mx else fk.fmt_count(used)) + tail
            r["paused"] = str(r.get("trip") or "")
            r["tokens_text"] = (str(r.get("no_tok") or "—") if tok is None
                                else fk.fmt_count(sum(int(tok.get(k) or 0) for k in ("in", "hit", "out"))))
            r["d7_text"] = f"{fk.fmt_count(int(((r.get('d7') or {}).get('calls')) or 0))} 次"
            r["after_cap"] = str(r.get("after") or "")
        usd = float(tot.get("usd") or 0)
        money = fk.money_cny(usd) if usd > 0 else ""
        page["brief"] = {"calls": int(tot.get("used") or 0), "cap": int(tot.get("max") or 0), "money": money, "off": False}
        page["money"] = f"约 {money}" if money else ""
        page["notes"] = [x for x in (str(page.get("head") or ""), str(page.get("note") or "")) if x]
        page["note"] = "默认会额外调模型的三样：接话判断、冷场 / 收尾、空回救援（话像没说完要开了问模型才调），每样每天有上限。"
        return _scrub_tree(page)

    def caps_text(self):
        """AstrBot 能力那一行（fk.caps_text；活人感不用网页搜索，那一截去掉）"""
        try:
            bits = [b for b in fk.caps_text(self.caps or {}).split(" · ") if not b.startswith("网页搜索")]
            return " · ".join(bits)
        except Exception:  # noqa: BLE001
            return ""

    def astrbot_version(self):
        """AstrBot 的版本（统一做法四.7：astrbot.core.config.default.VERSION，两版都有；拿不到退回开机探到的 / astrbot.__version__）"""
        try:
            v = getattr(importlib.import_module("astrbot.core.config.default"), "VERSION", "")
            if v:
                return str(v)
        except Exception:  # noqa: BLE001
            pass
        return str((self.caps or {}).get("astrbot") or fk.astrbot_version() or "")

    def tip_state(self):
        """「开始使用」那一行：关掉了（存档 meta 里记着，不用浏览器存储）就不显示"""
        try:
            meta = self.store.data.get("meta") or {}
            return {"show": not meta.get("panel_tip_off"), "text": TIP_TEXT}
        except Exception:  # noqa: BLE001
            return {"show": False, "text": TIP_TEXT}

    def _tip_off(self):
        meta = self.store.data.setdefault("meta", {})
        if isinstance(meta, dict):
            meta["panel_tip_off"] = VERSION
            self.store.save(force=True)
        return {"status": "ok", "data": {"tip": self.tip_state()}}

    def export_text(self):
        """（alive-ux-14，按复核缩小）排障信息：只有结构化的 —— 插件 / AstrBot 版本、能力、档位和盖住的项、模块开关和让路、体检结论（只写标题）、
        兜底报错的类别和次数、额外调模型的次数、没回的原因码（不带人、不带群、不带原话）。不带任何群友消息原文（前 20 个字也不带）。
        最后整段再过一遍：5 位以上的数字换成 #"""
        L = []
        now = time.time()
        try:
            stamp = self.clock.now(now).strftime("%Y-%m-%d %H:%M")
        except Exception:  # noqa: BLE001
            stamp = time.strftime("%Y-%m-%d %H:%M")

        def sec(title, fn):
            L.append("")
            L.append(f"【{title}】")
            try:
                got = fn()
                L.extend(got if isinstance(got, list) else [str(got)])
            except Exception as e:  # noqa: BLE001  一块出错不连累别的
                L.append(f"（这一块读不出来：{type(e).__name__}）")

        L.append(f"{DISPLAY_NAME} 排障信息（自动打码：不含 QQ 号、群号、群友名字和群友说的话）")
        L.append(f"生成时间：{stamp}（{self.clock.label()}）")
        sec("版本", lambda: [f"插件：{PLUGIN_NAME} v{VERSION} · fishkit {fk.FISHKIT_VERSION}",
                            f"AstrBot：{self.astrbot_version() or '?'}（测过 4.29.4、4.30.0-beta.2）",
                            f"能力：{self.caps_line()}"])
        sec("总开关和档位", self._export_preset)
        sec("这一阵（面板设的临时设置）", lambda: [self.holds.text(limit=10) or "没有：全按配置走"])
        sec("各模块和让路", self._export_mods)
        sec("体检", self._export_checkup)
        sec("兜底拦下的报错（今天）", self._export_guard)
        sec("额外调模型（今天）", lambda: [self._spend_line()])
        sec("最近没回的 @ / 私聊（只有原因码）", self._export_trace)
        sec("存档和打码", self._export_misc)
        L.append("")
        L.append("要看哪一条具体是谁、说了什么：在面板打开「显示完整号码」自己对（不要贴出来）。")
        # 最后整段再过一遍：5 位以上的数字换成 #；群 / 人的编号也去掉（要贴到公开的地方：编号虽然反推不出号码，也不留）
        return _NUM_CODE.sub(r"\1#…", fk.scrub_digits("\n".join(L), "#"))

    def _export_preset(self):
        out = [f"总开关：{'开' if self.alive_on() else '关'} · 档位：{self.preset_name()}"]
        rows = covered_rows(self.config, self._schema)
        if rows:
            out.append(f"档位盖住的 {len(rows)} 项（配置里你填的不看）：")
            for r in rows:
                mine = "" if r.get("mine") is None or str(r.get("mine")) == str(r.get("value")) else f"（你填的 {r.get('mine')} 不看）"
                out.append(f"  - {r.get('name')} = {r.get('value')}{mine}")
        else:
            out.append("档位是「自定义」：全按各分组里填的细项走")
        q = self.quiet_now()
        out.append("免打扰：" + ("、".join(q["spans"]) + f"（{q['tz']}）" if q["spans"] else "没设")
                   + (f" · 看不懂的时段 {len(q['bad'])} 段" if q.get("bad") else "") + (" · 被 @ 也不回" if q.get("at_too") else ""))
        return out

    def _export_mods(self):
        names = {"gather": "攒一攒", "rhythm": "群聊节奏", "budget": "省 token", "guard": "兜底", "send": "发消息"}
        out = []
        for n, label in names.items():
            en = truthy(self.sub(n).get("enable"), True)
            st = "开" if self.active(n) else ("关" if not en else "不工作")
            out.append(f"{label}：{st}{self._tag(n)}")
        c = self.sub("compat")
        found = self.yield_reasons() if self.alive_on() else []
        out.append(f"自动让路：{'开' if truthy(c.get('auto_yield'), True) else '关'}"
                   + (f" · 检测到：{'、'.join(x[0] for x in found)}" if found else " · 没检测到同类插件"))
        return out

    def _export_checkup(self):
        res = self.checkup_last or self.checkup_cached()
        out = [SC.summary_text(res)]
        for it in (res or {}).get("items") or []:
            if it.get("status") in ("error", "warn", "skip"):
                out.append(f"  [{SC.STATUS_WORD.get(it.get('status'), '?')}] {it.get('id')}：{it.get('title')}")
        return out

    def _export_guard(self):
        gd = self.guard.today()
        out = [f"拦下报错 {gd.get('errors', 0)} 次 · 插件报错没发 {gd.get('plugin_err', 0)} 次 · 补救成功 {gd.get('rescued', 0)} 次、"
               f"没成 {gd.get('rescue_failed', 0)} 次 · 私聊说了一声 {gd.get('fail_notice', 0)} 次"]
        cats = self.guard.cats_text()
        out.append("按类别：" + (cats or "没有"))
        al = self.guard.alert()
        if al:
            out.append(f"最近 10 分钟「{al['name']}」{al['n']} 次 —— {al['why']}")
        return out

    def _export_trace(self):
        rows = self.trace.list()
        if not rows:
            return ["没有（重启以后从零记；只在内存里）"]
        out = [f"按原因（最近 {len(rows)} 条，最多记 {self.trace.cap} 条）："]
        out += ["  - " + x for x in TR.count_lines(self.trace.counts())]
        out.append("最近 20 条（时间 · 私聊 / @ · 哪一关 · 原因码）：")
        out += ["  " + x for x in TR.export_lines(rows, ERR_NAMES, hm=self.clock.hm, limit=20)]
        return out

    def _export_misc(self):
        st, pv = self.store_state(), self.privacy_state()
        src = {"ok": "正常", "missing": "新装（还没有存档）", "backup": "读坏了，用了最近的备份", "broken": "读坏了，从空开始",
               "unreadable": "读不了（被别的程序占着）"}.get(str(st.get("from") or "ok"), str(st.get("from") or "正常"))
        return [
            f"存档：{src}" + ("（只读：这次运行不写盘）" if st.get("readonly") else "") + (f" · {st['health']}" if st.get("health") else ""),
            f"编号的盐：{pv['salt']} · 日志兜底：{'装上了' if pv['scrubber'] else '没装上'} · 排障显示原号：{'开着' if pv['debug_raw_ids'] else '关'}",
        ]

    # ───────── 面板（AstrBot WebUI → 插件 → 打开页面）─────────
    def _register_web(self):
        """注册面板接口。（复查 S8）结果记在 _web_ok / _web_why：引导日志、「/活人感 排障」、体检按它改说法（没有面板就别让人去面板）"""
        self._web_ok, self._web_why = False, ""
        try:
            if (
                importlib.util.find_spec("astrbot.api.web") is None
            ):  # 4.29 以后才有：老版本就不开面板
                self._web_why = "这个 AstrBot 版本没有插件面板接口（astrbot.api.web）"
                return
        except Exception:
            self._web_why = "查不到插件面板接口（astrbot.api.web）"
            return
        try:
            self._register_web_apis()
            self._web_ok = True
        except Exception as e:  # noqa: BLE001  注册面板出错不能连累插件加载
            self._web_why = f"面板接口注册失败：{type(e).__name__}"
            logger.warning(f"{TAG} 面板接口注册失败（不影响别的功能）：{e!r}"[:200])

    def _register_web_apis(self):
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/state", self.web_state, ["GET"], "活人感：状态"
        )
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/action",
            self.web_action,
            ["POST"],
            "活人感：火力全开 / 重新算 / 改群的状态",
        )
        self.context.register_web_api(  # （B12 统一做法四.2）体检的结构（60 秒缓存）
            f"/{PLUGIN_NAME}/doctor", self.web_doctor, ["GET"], "活人感：体检"
        )
        self.context.register_web_api(  # （B13 统一做法四.5）花费页
            f"/{PLUGIN_NAME}/spend", self.web_spend, ["GET"], "活人感：花费"
        )
        self.context.register_web_api(  # （B13 alive-ux-14）导出排障信息（txt，面板用 bridge 的 download 下载）
            f"/{PLUGIN_NAME}/export", self.web_export, ["GET"], "活人感：导出排障信息"
        )

    def privacy_state(self):
        """面板总览：打码的情况（盐用的哪一份、日志兜底装上没有、排障显示原号还剩几分钟）"""
        try:
            left = self.raw_ids.left()
        except Exception:  # noqa: BLE001
            left = 0.0
        return {
            "salt": self.mask.salt_text(),
            "scrubber": self._scrub is not None,
            "debug_raw_ids": left > 0,
            "debug_raw_left_min": int(left // 60) if left > 0 else 0,
        }

    def snapshot(self, full=False):
        """面板的整份状态。默认只给编号、ref 和名字首字；full=True（state?full=1）时同一条里加 raw_id / raw_name。
        （B13 统一做法四.7）顶上带 version（插件）和 astrbot（AstrBot 的版本），面板顶栏显示"""
        full = bool(full)
        out = self._snapshot(full)
        out["alive"]["selfcheck"] = _scrub_tree(out["alive"]["selfcheck"])  # 配置文件名里可能带群号
        ck = out["alive"]["checkup"]
        clean = _scrub_tree(ck)  # （复查 M7）出口再过一遍（run_checkup 已经洗过，防以后别的路写进来）
        if clean != ck:  # 真有没洗过的才换（洗过的原样给，还是 checkup_last 那一份）
            out["alive"]["checkup"] = self.checkup_last = clean
        out["version"] = VERSION
        out["astrbot"] = out["alive"].get("astrbot") or ""
        # （v0.7.0 统一做法十一.3 / 十一.4）外壳读的几样：「这一阵」现在临时生效的（fk.Holds.view：只有 ref 和打码的编号）、
        # 见过的群（选群下拉；full=1 才带原号）、面板改过又被配置弹窗盖回去的、服务器的秒级时间（算还剩多久）
        now = time.time()
        out["holds"] = self.holds.view(now)
        out["seen"] = self.seen.view(full=full)
        try:
            out["conf_overridden"] = self._confedit().overridden(now)
        except Exception:  # noqa: BLE001
            out["conf_overridden"] = []
        out["at"] = int(now)
        return out

    def _snapshot(self, full):
        found = self.yield_reasons()
        mods = {
            n: {
                "on": self.active(n),
                "enable": truthy(self.sub(n).get("enable"), True),
                "yield": self.yield_reason(n),  # 群里（以前就是这个）
                "yield_private": self.yield_reason(n, private=True),  # （B9 alive-02）私聊里让不让：只管群的那几家私聊照常
            }
            for n in ("gather", "rhythm", "budget", "guard", "send")
        }
        mods["budget"]["recording"] = self.recording()  # （alive-budget-01）关了「开启省 token」照样记账
        return {
            "alive": {
                "version": VERSION,
                "enabled": self.alive_on(),
                "today": dict(self.stats),
                "modules": mods,
                "yield": {
                    "auto": truthy(self.sub("compat").get("auto_yield"), True),
                    "found": [
                        {
                            "label": e[0],
                            "plugin": e[1],
                            "mods": [x for x in compat.mods_of(e) if self.yield_reason(x) or self.yield_reason(x, private=True)],
                            "where": self._where_map(e),  # （B9）{模块: all 两边 / group 只在群里 / private 只在私聊}
                            "why": list(compat.WHY.get(e[0], ("", ""))),  # （B9 一.6）为什么让、去对方哪项关
                        }
                        for e in found
                    ],
                    "log": self.yield_log[-10:][::-1],
                },
                "migrated": self.store.data.get("meta", {}).get("migrated"),
                "preset": {  # （v0.5.0）档位和它盖住的几项
                    "key": self.preset_key(),
                    "name": self.preset_name(),
                    "covered": covered_rows(self.config, self._schema),
                },
                "quiet": self.quiet_now(),
                "selfcheck": self.selfcheck_last,
                "checkup": self.checkup_last,  # （B12）体检（统一做法三.2 的结构；面板的状态块读 doctor 接口，这份给导出 / 老的调用方）
                "privacy": self.privacy_state(),
                "store": self.store_state(),  # （B3）存档读坏了用了备份 / 读不了只读
                "compat": self.compat_state(),  # （B4）开机探到的 AstrBot 能力、各走哪一路、今天的计数（B12 体检 / B13 面板用）
                "full": full,
                # （B13）面板顶栏 / 总览：AstrBot 版本、能力那一行、最近没回的 @ / 私聊、「开始使用」那一行
                "astrbot": self.astrbot_version(),
                "caps_text": self.caps_text(),
                "trace": self.trace_state(full),
                "tip": self.tip_state(),
                "ops": sorted(PANEL_OPS),
            },
            "gather": self.gather.snapshot(full=full),
            "rhythm": self.rhythm.snapshot(full=full),
            "budget": self.budget.snapshot(full=full),
            "guard": self.guard.snapshot(),
            "send": self.send.snapshot(full=full),
            "spend": self.spend.snapshot(full=full),  # （B3）额外调模型：每种用途今天几次 / 上限、失败、超时、带思考
        }

    @staticmethod
    def _want_full(v):
        return str(v if v is not None else "").strip().lower() in ("1", "true", "yes", "on")

    def checkup_stale(self, now=None):
        """（B12 alive-ux-04）打开面板时：上次体检超过 10 分钟（或者还没查过）→ 该重查了"""
        res = self.checkup_last
        return not res or (now or time.time()) - float(res.get("at") or 0) > CK_STALE_SEC

    async def web_state(self):
        full = False
        try:
            from astrbot.api.web import request

            full = self._want_full(request.query.get("full"))
        except Exception:  # noqa: BLE001  拿不到参数：照默认打码
            full = False
        if full:
            self._note_full("state")
        if self.checkup_stale():  # （B12）上次体检超过 10 分钟就重查（只读，很便宜）
            try:
                await self._refresh_sessions()
                self.checkup_cached(max_age=0)
            except Exception as e:  # noqa: BLE001
                logger.debug(f"{TAG} [体检] 面板重查出错：{e!r}"[:200])
        return {"status": "ok", "data": self.snapshot(full=full)}

    async def web_doctor(self):
        """面板的状态块和「体检明细」（B12 统一做法四.2；v0.7.0 十.2）：GET doctor → 三.2 的结构 + headline（一句话状态，
        fishkit.check_headline：跟 /活人感 第一行同一句）+ peers（认得 / 装了的同类插件）；要处理 / 建议的项带 faq。
        60 秒缓存；?refresh=1 =「重新检查」（不用缓存，至少隔 CK_REFRESH_GAP 秒）"""
        refresh = False
        try:
            from astrbot.api.web import request

            refresh = self._want_full(request.query.get("refresh"))
        except Exception:  # noqa: BLE001  拿不到参数：用缓存
            refresh = False
        try:
            await self._refresh_sessions(force=refresh)
        except Exception:  # noqa: BLE001
            pass
        hit = self._ck_cache.get("")
        fresh = refresh and not (hit and time.time() - hit[0] < CK_REFRESH_GAP)
        return {"status": "ok", "data": self.doctor_data(max_age=0 if fresh else CK_CACHE_SEC)}

    def doctor_data(self, max_age=CK_CACHE_SEC):
        """doctor 接口的数据：体检结构 + headline（出口统一去长数字，复查 M7）+（v0.7.0 统一做法十一.2）每一项的「去改」：
        fk.check_attach 从 ref 推 —— 白名单（CONF_PANEL）里的项面板就地画控件（选模型的下拉带 models），别的给复制直达地址 + 点法。
        go 里有现在的值：不进体检缓存，每次现算；放在打码之后（模型 id、直达地址原样给，不是群友的数据）"""
        res = dict(self.checkup_cached(max_age=max_age))
        items = list(res.get("items") or [])
        res["headline"] = fk.check_headline(fk.check_counts(items), items)
        out = _scrub_tree(res)
        try:
            out = fk.check_attach(out, schema=self._schema, plugin=PLUGIN_NAME, name=DISPLAY_NAME, conf=self._confedit(),
                                  models=fk.model_choices(self.context, value=self._model_value()))
        except Exception as e:  # noqa: BLE001  「去改」出不来：体检照常给
            logger.debug(f"{TAG} [体检] 补「去改」出错：{e!r}"[:200])
        return out

    # ───────── 面板改本插件配置（v0.7.0 统一做法十一.3，fk.ConfEdit）─────────
    def _confedit(self):
        """面板改本插件配置（fk.ConfEdit：只认 CONF_PANEL 里的键，按 schema 校验，save_config 不重载插件，记下面板改过的）"""
        if self._conf is None:
            self._conf = fk.ConfEdit(self.config, self._schema, CONF_PANEL, store=self.store, context=self.context,
                                     on_change=self._conf_log)
        return self._conf

    def _conf_log(self, r):
        """面板改了配置：记一行审计日志（改了哪一项、原来是什么），体检缓存作废（下次读就是新的；配置各模块每次现读）"""
        self._ck_cache.clear()
        self._quiet_cache = (None, None)
        lab, a, b = r.get("label"), r.get("old_text"), r.get("new_text")
        logger.info(fk.scrub_digits(f"{TAG} [面板] 面板里改了配置「{lab}」：{a} → {b}（save_config，不用重载插件）", "#"))

    def _model_value(self):
        """选模型的下拉标「现在找不到」用：白名单里选了、又找不到的那个模型 id；都在 → 接话判断选的那个"""
        vals = []
        for k in CONF_PANEL:
            node = (self._schema.get(k.split(".")[0]) or {}).get("items", {}).get(k.split(".")[-1]) if "." in k else None
            if isinstance(node, dict) and str(node.get("_special") or "").startswith("select_provider"):
                v = str(self.sub(k.split(".")[0]).get(k.split(".")[-1]) or "").strip()
                if v:
                    vals.append(v)
        for v in vals:
            if self._provider_ok(v) is False:
                return v
        return str(self.sub("alive").get("judge_provider_id") or "").strip()

    async def web_spend(self):
        """（B13 统一做法四.5）花费页：GET spend → 每种用途一行（只有数，没有原话、没有号码）"""
        try:
            return {"status": "ok", "data": self.spend_page()}
        except Exception as e:  # noqa: BLE001  面板出错回一句人话，不连累插件
            logger.warning(f"{TAG} 面板花费页出错：{e!r}"[:200])
            return {"status": "error", "message": "花费页读不出来（看日志里的 [活人感]）"}

    def export_response(self):
        """导出排障信息的下载响应：纯文字 txt（bridge 的 download 按 blob 下载，文件名由面板给）。
        两版的面板接口都认 starlette 的 Response（FastAPI 那一层原样交出去）；拿不到就退回 (文字, 200, 头) —— 两版也都认这个写法"""
        text = self.export_text()
        headers = {"Content-Disposition": "attachment; filename=\"alive-debug.txt\"", "Cache-Control": "no-store"}
        try:
            from starlette.responses import Response

            return Response(content=text.encode("utf-8"), media_type="text/plain; charset=utf-8", headers=headers)
        except Exception:  # noqa: BLE001
            return text, 200, dict(headers, **{"Content-Type": "text/plain; charset=utf-8"})

    async def web_export(self):
        """（B13 alive-ux-14）GET export → 打过码的排障信息（txt）。只有结构化的东西，不带任何群友原话"""
        try:
            return self.export_response()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{TAG} 导出排障信息出错：{e!r}"[:200])
            return {"status": "error", "message": "导出排障信息出错了（看日志里的 [活人感]）"}

    def _web_conf(self, op, body):
        """面板改配置：set_conf {key, value}（fk.ConfEdit：只认 CONF_PANEL，按 schema 校验，save_config 不重载插件）/
        conf_ack {key}（「知道了」）→ 新的 state + msg（+ undo：改回原来的值）"""
        full = self._want_full(body.get("full"))
        if op == "set_conf":
            r = self._confedit().set(str(body.get("key") or ""), body.get("value"))
            if not r.get("ok"):
                return {"status": "error", "message": r.get("msg") or "没改成"}
            data = self.snapshot(full=full)
            data["msg"] = r["msg"]
            if r.get("undo"):
                data["undo"] = r["undo"]
            return {"status": "ok", "data": data}
        key = str(body.get("key") or "")
        if key not in CONF_PANEL:
            return {"status": "error", "message": "不认识这一项：刷新一下页面再试"}
        self._confedit().ack(key)
        self.store.save(force=True)
        data = self.snapshot(full=full)
        data["msg"] = "好，这一项不再提示。"
        return {"status": "ok", "data": data}

    def _web_hold(self, op, body):
        """「这一阵」（fk.Holds）：hold {kind: hush / preset / dnd, scope: "*" 或群的 ref, hours | until: "morning", preset?} /
        unhold {id}。只认 ref（原群号、「平台:群号」一律回「没有这个群」）；免打扰只有所有群。设完马上写盘（重启、重载照样在）"""
        full = self._want_full(body.get("full"))
        now = time.time()
        ro = "（存档现在只读：重启会丢）" if getattr(self.store, "readonly", False) else ""
        if op == "unhold":
            hid = str(body.get("id") or "")
            if not hid.startswith(tuple(k + "|" for k in HOLD_KINDS)):
                return {"status": "error", "message": "不认识这一条：刷新一下页面再试"}
            r = self.holds.undo(hid, now=now)
            self.store.save(force=True)
            data = self.snapshot(full=full)
            data["msg"] = r["msg"] + ro
            return {"status": "ok", "data": data}
        kind = str(body.get("kind") or "")
        if kind not in HOLD_KINDS:
            return {"status": "error", "message": f"不认识的操作「{fk.clip(kind, 20)}」：刷新一下页面再试"}
        if not self.alive_on():
            return {"status": "error", "message": "「开启 鱼力max · 活人感」关着：设了也不生效（先打开它：" + _where("plugin:alive.enabled") + "）"}
        scope = "*" if kind == "dnd" else str(body.get("scope") or "*")
        gk, hk, show = "", "*", "所有群"
        if scope != "*":
            gk = self.seen.from_ref(scope) or self.rhythm._gk_of_ref(scope)
            if not gk:
                return {"status": "error", "message": "没有这个群（面板只认列表里的群）：刷新一下页面再选"}
            hk, show = self.hold_key(gk), self.mask.gk(gk)
        what = None
        if kind == "preset":
            pv = str(body.get("preset") or "")
            if pv not in TEMP_PRESETS:
                return {"status": "error", "message": "临时档位只有「安静」「话多」两种（长期的去配置页改「档位」）"}
            what = PRESET_WHAT[pv]
        r = self.holds.add(kind, hk, hours=body.get("hours"), until=body.get("until"), show=show, what=what, now=now)
        if not r.get("ok"):
            return {"status": "error", "message": r.get("msg") or "没设上"}
        if kind == "hush":
            self._hush_now(gk or None, now)
            note = "@ / 引用 / 唤醒词叫它的照回；不接话、不插话、不冷场试探。"
        elif kind == "preset":
            note = ("「话多」盖不过免打扰、群管说了算和「先别主动说话」。" if what == PRESET_WHAT["chatty"]
                    else "跟着档位的那几样（跟复读、答没人答的求助、回戳）也按「安静」。")
        else:
            at_too = bool(self.quiet_now(now).get("at_too"))
            note = "所有群没 @ 的都不接；被 @ " + ("也不回（配置里开着「免打扰时被 @ 也不回」）。" if at_too else "照回。")
        self.store.save(force=True)
        data = self.snapshot(full=full)
        data["msg"] = r["msg"] + note + ro
        data["undo"] = r["undo"]
        return {"status": "ok", "data": data}

    async def web_action(self):
        from astrbot.api.web import request

        body = await request.json({})
        body = body if isinstance(body, dict) else {}
        if str(body.get("op") or "") in ("selfcheck", "checkup"):  # （B12）重新检查：会话开关那一项也重查
            try:
                await self._refresh_sessions(force=True)
            except Exception:  # noqa: BLE001
                pass
        return self.do_action(body)

    def do_action(self, body):
        """面板的按钮（POST action）。按钮一律传编号 / ref，后端自己映射回原号；带 full=1 的回同一份带原号的状态。
        （B13 统一做法四.6）op 白名单（PANEL_OPS），白名单外的回一句人话；老写法照认：m=budget do=… / m=rhythm op=lurk|uncool（gk 或 ref）/
        m=alive op=selfcheck|checkup。面板不改 AstrBot 的设置；本插件配置只改 set_conf 白名单里的（CONF_PANEL，v0.7.0 十一.3）"""
        body = body if isinstance(body, dict) else {}
        op = str(body.get("op") or "")
        if op == "reveal":  # 「显示完整号码」：只认发出去过的 ref，一次最多 50 个，不写号码进日志
            self._note_full("reveal")
            return {"status": "ok", "data": self.mask.reveal_body(body)}
        if op == "export":  # （B13 alive-ux-14）排障信息的文字（面板的文本框：iframe + http 访问时剪贴板用不了，让人自己选中复制）
            return {"status": "ok", "data": {"text": self.export_text(), "filename": EXPORT_NAME}}
        if op == "tip_off":  # （B13）关掉「开始使用」那一行（记进存档，不用浏览器存储）
            return self._tip_off()
        if op in ("set_conf", "conf_ack"):  # （v0.7.0 十一.3）面板改本插件配置（白名单 CONF_PANEL）
            return self._web_conf(op, body)
        if op in ("hold", "unhold"):  # （v0.7.0 十一.4）「这一阵」
            return self._web_hold(op, body)
        if self._want_full(body.get("full")):
            self._note_full("action")
        m = str(body.get("m") or "")
        if not m and op in ("selfcheck", "checkup"):  # （B13）新写法可以不带 m
            m = "alive"
        if m == "budget":
            return self.budget.web_action(body)
        if m == "rhythm":
            return self.rhythm.web_action(body)
        if m == "alive" and str(body.get("op") or "") == "selfcheck":  # （v0.5.0）面板「自检」→ 重新检查
            self.run_selfcheck(log=True)
            self.checkup_cached(max_age=0)  # （B12）体检一起重查
            return {"status": "ok", "data": self.snapshot(full=self._want_full(body.get("full")))}
        if m == "alive" and op == "checkup":  # （B12）面板「体检」→ 重新检查（只读）
            self.checkup_cached(max_age=0)
            return {"status": "ok", "data": self.snapshot(full=self._want_full(body.get("full")))}
        if op and (op not in PANEL_OPS or m in ("alive", "")):
            return {"status": "error", "message": f"不认识的操作「{fk.clip(op, 20)}」：面板跟插件的版本对不上？刷新一下页面再试"}
        if not m:
            return {"status": "error", "message": "没说要做什么：刷新一下页面再试"}
        return {"status": "error", "message": f"不认识的模块：{fk.clip(m, 20)}"}
