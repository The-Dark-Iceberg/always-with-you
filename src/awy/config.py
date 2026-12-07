"""程序设置。保存在数据目录的 config.json 里（不在代码仓库里）。

设计原则：
- 所有字段都有默认值，旧版本的配置文件缺字段也能正常读。
- 密钥字段只存 DPAPI 加密后的内容（见 vault.py）。
- MCP 的两把钥匙（读取 / 整理）首次运行时随机生成。
"""

from __future__ import annotations

import json
import secrets as _rand
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from awy import paths

TERMS_VERSION = "2026-11-22"   # 风险说明的版本（2026-11-22 加了手机数据那条）（界面文字在 ui/js/app.js 的 TERMS）

DEFAULT_BLOCKED_APPS = [
    # 密码管理器 / 银行 / 支付类桌面程序（按进程名，大小写不敏感）
    "KeePass.exe", "KeePassXC.exe", "1Password.exe", "Bitwarden.exe",
    "AliPay.exe", "Alipay.exe", "UnionPay.exe",
]
DEFAULT_BLOCKED_KEYWORDS = [
    # 窗口标题里出现这些词时，整条记录只记成「隐私窗口」
    "密码", "password", "网银", "银行", "支付宝", "alipay", "微信支付", "paypal",
    "银联", "证券", "私密浏览", "InPrivate", "无痕", "Incognito",
]


@dataclass
class Settings:
    # 采集
    collect_enabled: bool = True
    poll_seconds: int = 5
    idle_threshold_seconds: int = 300
    blocked_apps: list[str] = field(default_factory=lambda: list(DEFAULT_BLOCKED_APPS))
    blocked_keywords: list[str] = field(default_factory=lambda: list(DEFAULT_BLOCKED_KEYWORDS))
    raw_retention_days: int = 30  # 原始记录保留天数；摘要和记忆永久保留

    # 整理
    organize_times: list[str] = field(default_factory=lambda: ["10:00", "14:00", "19:00", "23:30"])
    organizer: str = "deepseek"  # deepseek | claude_cli | none
    deepseek_api_key_protected: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"   # 官方会换名字：「由谁来回答」页可以刷新列表再选（deepseek_api.py）
    deepseek_vision_model: str = "deepseek-flash"   # 消息里带图片时改用这个能看图的模型（2026-12 官方文档）
    organizer_max_steps: int = 60

    # 我所在的地区（时区）："" = 跟随电脑；或 IANA 名如 Europe/London。见 clock.py、决定 0011
    timezone: str = ""

    # 界面语言："" 表示跟随 Windows 系统语言；zh | en（见 i18n.py）
    language: str = ""

    # 聊天（「陪我聊聊」）由谁回答：deepseek | antigravity | claude
    chat_brain: str = "deepseek"
    chat_history_turns: int = 20  # 用 DeepSeek 时带上最近多少轮对话
    chat_in_memory: bool = True   # 聊天内容（双方）参与整理，见决定 0011
    chat_in_memory_since: str = ""   # 最近一次打开上面这个开关的时间：关着那段时间的聊天不补进整理
    # 「检查更新」去哪个公开仓库看（只放安装包的发布仓库；源码仓库是私有的）
    update_repo: str = "The-Dark-Iceberg/always-with-you"

    # Antigravity 聊天用哪个模型档位。Flash Low 最快；High 会先深度思考，实测一句话要几分钟（2026-11-20）
    antigravity_model: str = "gemini-4-hydrogen-low"   # 选的模型官方下架时先用 agy 默认的，界面会提示重选

    # MCP 服务（只监听本机）
    read_port: int = 47821
    browser_port: int = 47823   # 浏览器扩展发数据的端口（改了要同步改 browser-extension 里的地址）
    write_port: int = 47822
    read_token: str = ""
    write_token: str = ""

    # 上下文预算（字符数，中文约等于 token 数）
    context_budget_static: int = 1500
    context_budget_recent: int = 2000
    context_budget_today: int = 1500

    # 向量模型
    embedding_enabled: bool = True

    # 手机（决定 0014）：接收手机端 AwyRead 的数据。要监听局域网，所以默认关着
    phone_enabled: bool = False
    phone_port: int = 47824     # TCP（接收）和 UDP（让手机找到电脑）都用这个端口；手机端写死了 47824
    phone_pc_id: str = ""       # 这台电脑的编号（首次运行随机生成），手机靠它认出配对过的电脑
    phone_devices: list[dict] = field(default_factory=list)   # [{id, name, key（DPAPI 加密）, paired_at}]

    # QQ 私人 Bot（决定 0015）：用户自己的 QQ 小号经 NapCat 接进来，只和主人私聊。默认关着
    qq_enabled: bool = False
    qq_listen_port: int = 47825          # NapCat 把事件 POST 到 http://127.0.0.1:这个端口/onebot（只听本机）
    qq_api_url: str = "http://127.0.0.1:3000"   # NapCat「HTTP 服务器」的地址（只许本机）
    qq_token_protected: str = ""         # 访问密码（DPAPI 加密）：NapCat 两边都填同一个
    qq_owner: str = ""                   # 主人的 QQ 号：只回这个号的私聊
    qq_brain: str = ""                   # QQ 上由谁回答："" = 跟「陪我聊聊」一样；deepseek | antigravity
    qq_daily_limit: int = 100            # QQ 上每天最多回复多少次（防止额度被刷光）
    qq_napcat_dir: str = ""              # NapCat 文件夹（有 node.exe 的那个）：填了就由本程序在后台启动 / 关闭 NapCat
    qq_self_id: str = ""                 # NapCat 上次登录的小号：下次用它快速登录，不用再扫码
    # QQ 私人 Bot 的回复方式和小工具（qqtools.py），每样都能单独开关
    qq_self_decide: bool = True          # 让她自己决定回不回、要不要分几条发
    qq_receive_images: bool = True       # 主人发的图片 / 表情包交给 AI 看
    qq_poke: bool = False                # 戳一戳（收和发）
    qq_stickers: bool = False            # 发表情包（从 qq_sticker_dir 里挑）
    qq_sticker_dir: str = ""
    qq_send_images: bool = False         # 从 qq_image_dir 里按文件名找图片发
    qq_image_dir: str = ""
    # 主动找主人（proactive.py，决定 0016）：每样都能单独开关，默认都关着
    qq_followups: bool = False           # 她用 [记一下:时间 事] 记下的跟进，到点提醒她
    qq_morning: bool = False
    qq_morning_at: str = "08:30"
    qq_evening: bool = False
    qq_evening_at: str = "22:30"
    qq_idle: bool = False                # 很久没聊（白天）就问一句
    qq_idle_hours: int = 8
    qq_quiet_from: str = "23:30"         # 免打扰（按设置的时区），可以跨午夜
    qq_quiet_to: str = "08:00"
    qq_proactive_max: int = 5            # 每天最多主动找几次（也算进每天回复次数）
    # QQ 群聊 Bot（groupbot.py，决定 0017）：只管勾选的群，被 @ 或被回复才说话，不接个人记忆
    qq_group_enabled: bool = False
    qq_groups: list[str] = field(default_factory=list)   # 勾选的群号
    qq_group_persona: str = ""           # 群聊人设（空 = 默认的普通群友）
    qq_group_brain: str = ""             # 群里由谁回答："" = 跟私人 Bot 一样
    qq_group_daily_limit: int = 50       # 每个群每天最多回几次
    qq_group_cooldown: int = 20          # 同一个人连着叫她，隔多少秒才再理
    qq_group_stickers: bool = False      # 群里也发表情包（同一个表情包文件夹）
    qq_group_digest: bool = True         # 单向门：群里的要点整理进个人记忆
    qq_group_dir: str = ""               # 群聊记忆放哪（空 = 数据目录里的 groups）；换的时候整个搬过去
    qq_group_keep_months: int = 3        # 群聊记录留几个月（0 = 一直留）；记忆清单不受影响
    qq_group_max_facts: int = 40         # 每个群的记忆最多几条（满了整理时删最旧、最不重要的）
    qq_group_style: bool = True          # 人设随群聊微调：整理群记忆时顺带写「在这个群里的说话习惯」（决定 0022）
    qq_group_read_limit: int = 20000     # 群里读链接 / 网页，每个最多给她多少字（0 = 不限）
    # 群聊 Bot 的工具（「QQ 工具 → 群聊工具」，每样单独开关，默认关）；表情包 / 发图片用私聊工具里选的同一个文件夹
    qq_group_receive_images: bool = False   # 叫她的那条消息里的图片交给她看
    qq_group_poke: bool = False             # 群里戳一戳（她戳叫她的人；有人在群里戳她也算叫她）
    qq_group_send_images: bool = False      # 群里也能从发图文件夹里发图（群友都看得到）
    qq_group_commands: bool = True          # 主人在群里的 /close /open /silence /fully close /fully open
    qq_group_read_links: bool = True        # 引用一条带链接的消息并 @ 她（或 @ 她时带着链接）：程序读网页交给她（决定 0022）
    # QQ 上画图（draw.py，决定 0018）：调用户自己的出图 Skill（只调用、不改），默认关
    qq_draw: bool = False                   # 私聊里主人能用
    qq_group_draw: bool = False             # 群里：主人，和主人在这个群授权的人
    qq_draw_presets: list = field(default_factory=list)   # 画图指令表（决定 0021，主人自己填，见 draw.clean_presets）；出厂是空的
    qq_draw_mp: int = 2                     # 成图多少 MP：1 / 2 / 4（默认 2，省电脑）
    qq_draw_daily: int = 5                  # 除主人外，每人每天最多画几张
    qq_draw_users: dict = field(default_factory=dict)   # {群号: [被授权的 QQ 号]}：只能在授权的那个群里用
    qq_skills_dir: str = ""                 # 出图 Skill 在哪（空 = ~/.claude/skills）
    # 私聊的「助手」（决定 0020，试验）：聊天的她把要动电脑的事交给一个单独的 Antigravity 会话（worker.py），
    # 那个会话的工具请求全部放行（能用用户装的技能画图、读写文件、运行命令）。默认关；聊天、群聊的会话不受影响
    qq_full_access: bool = False
    qq_helper_model: str = ""   # 助手用哪个 Antigravity 模型（空 = 和聊天用同一个）；agy 没有选的这个就用聊天的

    # 其他
    autostart: bool = False

    # 第一次打开（决定 0012）：先确认风险，再看引导。接受之前不记录任何东西。
    accepted_terms: str = ""    # 接受过的风险说明版本（TERMS_VERSION）；说明有实质改动时改版本号，会重新问一次
    onboarded: bool = False     # 引导看完或跳过了

    def ensure_tokens(self) -> bool:
        changed = False
        if not self.read_token:
            self.read_token = _rand.token_urlsafe(32)
            changed = True
        if not self.write_token:
            self.write_token = _rand.token_urlsafe(32)
            changed = True
        if not self.phone_pc_id:
            self.phone_pc_id = _rand.token_hex(8)
            changed = True
        return changed


RETENTION_MIN, RETENTION_MAX = 1, 3650   # 原始记录保留天数的范围（设置页写的也是这个）


def is_valid_retention(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and RETENTION_MIN <= v <= RETENTION_MAX


def clean_retention(v: object) -> int:
    """保留天数整理成 1~3650 的整数：不是整数就用默认 30，超出范围就取边界。
    0 或负数如果不拦，会把今天的原始记录也删掉。"""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:   # v != v：NaN
        return Settings.raw_retention_days
    return int(min(max(v, RETENTION_MIN), RETENTION_MAX))


def load(path: Path | None = None) -> Settings:
    path = path or paths.config_file()
    s = Settings()
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        known = {f.name for f in fields(Settings)}
        for k, v in data.items():
            if k in known:
                setattr(s, k, v)
        if "onboarded" not in data:   # 从旧版本升级上来的老用户：不用再看引导（风险确认还是要看一次）
            s.onboarded = True
        s.raw_retention_days = clean_retention(s.raw_retention_days)   # 手改过的配置文件里可能是乱填的
    migrated = s.update_repo in OLD_UPDATE_REPOS
    if migrated:   # 0.4.2 及以前存的是没建成的发布仓库，换成公开的源码仓库
        s.update_repo = Settings.update_repo
    if s.ensure_tokens() or migrated or not path.exists():
        save(s, path)
    return s


OLD_UPDATE_REPOS = {"The-Dark-Iceberg/always-with-you-releases"}


def save(s: Settings, path: Path | None = None) -> None:
    path = path or paths.config_file()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
