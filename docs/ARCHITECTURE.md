# 架构

## 数据流

```
【采集】collect_pc.py：每 5 秒看一次前台窗口和空闲时间，状态变化才记一条
   │  经过 privacy.py：黑名单 → [隐私窗口]；标题打码
   ▼
【正本】rawlog.py：%LOCALAPPDATA%\AlwaysWithYou\raw\YYYY-MM-DD\events.jsonl（默认保留 30 天）
   │
   ▼  pipeline.Scheduler：每天 10:00 / 14:00 / 19:00 / 23:30（可改；错过的开机后补一次）
【摘要】summarize.py：零碎记录 → 时间段 + 统计 → 一页 Markdown
   │  同时存一份到 summaries\YYYY-MM-DD\HHMM.md
   ▼
【待整理】memory.db 的 episodes 表（processed_at 为空）
   │                                         ┌── 陪伴聊天时 AI 留的便条（inbox 表）
   ▼                                         ▼
【整理】organize/：DeepSeek API（工具调用循环）或 Claude Code（无界面模式 + 整理入口 MCP）
   │  按 organize/rules.md：抽取事实 → 先查相似 → 重复则加强 / 矛盾则旧的标失效 / 新的就新增
   ▼
【记忆库】memory/store.py：facts（双时间）、entities+aliases、persona（核心画像）、audit（写入日志）
   │
   ▼
【读取】只读入口 MCP（127.0.0.1:47821）→ 陪伴文件夹里的 Claude Code / Gemini CLI / Codex
        get_user_context：「前稳后动」拼装（memory/context.py）
        search_memory：关键词 + 向量 → RRF → 衰减×重要度×强度 → MMR（memory/rank.py）
```

## 界面与聊天（决定 0006 已被网页界面 + pywebview 取代，0004 已被 0008 取代）

```
AlwaysWithYou.exe
 ├─ pywebview 窗口（Windows 自带 Edge WebView2）── 打开 http://127.0.0.1:<随机端口>/?t=<随机钥匙>
 │     └─ ui/（HTML/CSS/JS）── fetch /api/...（带 X-AWY-Token）
 ├─ webapi.py（uvicorn 线程）── 今天 / 记忆 / 写入日志 / 设置 / 由谁来回答 / 聊天（逐行流式返回）/ 头像壁纸
 ├─ pystray 托盘
 └─ chat.py
      ├─ DeepSeek：本进程直接调 API，工具 = ReadOps（只读 + 便条）
      └─ Antigravity：子进程 `agy acp`；session/new 时传入只读 MCP（127.0.0.1:47821 + 只读钥匙）；
         Agent 的每次工具调用都要本程序同意：只放行 mcp_awy-memory_*，其余（读写文件、命令等）一律拒绝
```

- 聊天记录：数据目录 `chats/YYYY-MM-DD.jsonl`。头像、壁纸：`prefs/`。
- 订阅制 Agent 的工作目录：`agents/<名字>/`（空文件夹，只有陪伴说明 AGENTS.md / GEMINI.md）。
- `runtime.json`：当前界面接口的端口和钥匙，供「第二次打开」叫醒已运行的窗口；退出时删除。

## 进程与线程

一个进程（AlwaysWithYou.exe），里面：
- 主线程：Qt 界面与托盘（ui.py）。
- `pc-collector` 线程：采集。
- `mcp-read`、`mcp-write` 线程：各跑一个 uvicorn（只监听 127.0.0.1）。
- `scheduler` 线程：每 30 秒检查是否到了整理时间。
- 临时线程：整理、下载模型、重建向量索引（界面通过 Qt 信号拿结果）。

记忆库 `MemoryStore` 内部用一把锁串行化所有操作（个人数据量小，足够）。

## 两个 MCP 入口

| | 只读入口 | 整理入口 |
|---|---|---|
| 端口 | 47821 | 47822 |
| 钥匙 | `read_token` | `write_token` |
| 谁用 | 陪伴文件夹里的 Agent | 定时整理任务（Claude Code 方式时） |
| 工具 | get_user_context、search_memory、recall_period、leave_note | list_pending、get_persona、find_similar_facts、add_fact、invalidate_fact、reinforce_fact、upsert_entity、update_persona、mark_processed |

DeepSeek 方式整理时不走 HTTP，直接在进程内调用同一个 `WriteOps`（ops.py），所以两种方式规则完全一致。

## 工作模式 vs 陪伴模式

聊天只在本程序的「陪我聊聊」里进行（决定 0008）。本程序**不修改任何别家软件的配置**，也不再生成「陪伴文件夹」；
用户自己打开 Antigravity / Claude Code / Codex 时，它们照常工作、看不到记忆。

## 数据目录（%LOCALAPPDATA%\AlwaysWithYou）

```
config.json        设置（API Key 已 DPAPI 加密）
memory.db          记忆库
raw/YYYY-MM-DD/    原始记录
summaries/YYYY-MM-DD/HHMM.md   每次整理用的摘要
models/bge-m3/     向量模型（可选）
phone/             手机接收入口的状态：批次号、去重索引、收到记录（决定 0014）
agents/qq/usage.json        QQ 私人 Bot 今天回复了几次（按设置的时区算「今天」，决定 0015）；不存聊天内容
agents/deepseek/models.json DeepSeek 上次拿到的模型列表 [{id, name, image}]
agents/antigravity/models.json agy 上次报告的可用模型（每次新会话都更新）
logs/app.log       运行日志
```

卸载时会询问是否删除这个目录（默认保留）。

## 0.3.0 新增的模块（决定 0012）

- `power.py`：电脑睡眠 / 关机识别（读系统日志 wevtutil、校准间隔、配对睡眠段）。采集线程 collect_pc.PcCollector 调用它。
- `library.py`：记忆库说明文件、导出压缩包、记忆存档（导入 / 启用）、搬家。会停下各部分的操作由 webapi._maintenance 负责，
  做完后 desktop.restart 开一个新的自己（带 --restarted，等旧的退出）再退出。
- `paths.py`：数据目录可以被 location.json 指到别处。
- 界面：`ui/js/app.js` 里的 showTerms（风险确认）、openGuide / renderGuide（引导）、trackForm / leaveOk（没保存提醒）、
  openArchives / moveLibrary / libJob（记忆库）；`ui/js/zones-zh.js`（时区城市中文名）。

## QQ 私人 Bot（决定 0015）

```
QQ 小号（NapCat，本机）          本程序
  HTTP 客户端 ── POST 127.0.0.1:47825/onebot（X-Signature 签名）──→ qq.QQBridge.onebot
                                                                   ↓ 只留主人的私聊（其余丢掉）
                                                                   ↓ 队列 → 每日上限（qq.Usage）
                                                                   ↓ Core.chat.reply_text(via="qq")
                                                                     （和「陪我聊聊」同一个 ChatService）
  HTTP 服务器 ←── /send_private_msg（Bearer 访问密码，纯文字消息段）──┘
```

- 开关：`Core.set_qq_enabled` / `_start_qq` / `_stop_qq`；状态 `Core.qq_status`；界面接口 `/api/qq*`（webapi.py），
  设置页「QQ 私人 Bot」卡片（app.js 的 qqBox / qqAct）；聊天页 `chatPoll` 补上 QQ 来的消息。
- NapCat 由本程序管（`napcat.py` 的 NapCatRunner，设置 `qq_napcat_dir`）：`Core._start_qq` 时先写 NapCat 的
  onebot11*.json / webui.json，再后台跑 `node.exe index.js [-q 小号]`；登录状态靠调 `get_login_info`，二维码读
  `napcat/cache/qrcode.png`；接口 `/api/qq/napcat/{pick,start,stop,restart,webui,qr.png}`。
- 回复方式和小工具（`qqtools.py`）：`QQBridge._take_batch` 等主人说完（input_status / friend_recall / poke 通知）→
  `fetch_image` 收图 → `reply_fn(text, images)` → `qqtools.plan_reply` 把 `[不回] [分条] [表情包:…] [发图:…] [戳一戳]` 换成动作；
  `qqtools.guide` 是写进系统提示的说明（`ChatService.extra_guide`），`StickerBook` 存在 `agents/qq/stickers.json`。
  界面：左边栏「QQ 连接」→ `#qq-conn` / `#qq-private` / `#qq-group`，NapCat 管理页 `#qq-napcat`（iframe）。
- 群聊 Bot（`groupbot.py`，决定 0017）：`QQBridge.handle` 把勾选的群交给 `GroupBot.handle`（存记录、认 @ / 回复）→
  `respond`（冷却、每群上限、`system_prompt` 只有规则 + 人设 + 群记忆）→ DeepSeek 连续对话 `ds_conv` / `GroupAcp.ask`（都是每群一段连续的会话，为了缓存；不接记忆工具）→
  `send_group_msg`。整理：`Scheduler.before_organize` → `Core._group_digest` → `GroupBot.organize_all`（每群更新 memory.json，
  要点存成 episode，source=group_digest）。数据在 `groups/<群号>/`，`library.build_zip` / `_stage` / `_swap_in` 带上它。
  读链接（`weblink.py`，决定 0022）：`GroupBot.handle` 存记录时 `weblink.mask` 把网址换成 [链接]，job 带上 `qq.message_links`（文字 + 分享卡片）；
  `respond` 里 `quoted_segments` 要被引用的那条 → `read_links` 用 `weblink.Reader.read`（只读公网、GitHub 走接口）→ 正文附在问话最后。
  人设微调：`organize` 让 AI 顺带写 `style` 存进 memory.json，`system_prompt` 放在人设后面；主人在界面上改走 `set_style`。
  私聊的合并转发：`QQBridge.handle` 记下 forward 段 → `_run` 里 `expand_forward` → `process(extra=…)` → `ChatService.send(extra=…)`
  （这一轮全给，聊天记录只存前 `EXTRA_KEEP` 字）。
- QQ 画图（`draw.py`，决定 0018）：`QQBridge.handle`（私聊）/ `GroupBot.handle`（群）先问 `Drawer.handle`：有权限的画图指令
  → 查「一次一张」和 ComfyUI 队列 → 后台线程 `ask_once` 写提示词 → `subprocess` 跑用户 Skill 的 `krea_gen.py`（不弹窗）
  → 取 `_成图` 原样 base64 发回；群里的图经 `GroupBot.note_sent` 记进群聊记录。
- 私聊的助手（`worker.py`，决定 0020，试验）：`QQBridge.deliver(allow_tasks=True)` 拿走她回复里的 `[交给助手:…]`
  → `Core._helper_task` → `Worker.submit`（一次一件）→ 后台线程在单独的 agy 会话（`antigravity-worker`，全部放行）里做，
  一直收消息到 `[完成]` / `[没做成]` → `Core._helper_done` 用 `[QQ·助手]` 让她转告、再直接发图。会话满了先关 agy 再 `delete_agy_session`。
- 主动找主人（`proactive.py`，决定 0016）：`Proactive.tick` 每 30 秒在本机判断（跟进 / 问候 / 久未聊天 + 免打扰、没回不追、
  每天上限）→ `Core._proactive_fire` → `ChatService.proactive_text`（提醒不存、回复存 via=qq）→ `QQBridge.deliver`。
  状态在 `agents/qq/proactive.json`。agy 旧会话清理：`chat.cleanup_agy_sessions`（`Core._agy_cleanup_loop` 每天一次）。
- 模型列表：`deepseek_api.py`（GET /models、关思考、带回 reasoning_content）；`chat.agy_models` / `AcpBrain.refresh_models`；
  界面接口 `/api/brains/{brain}/models`。

## 手机（决定 0014）

```
手机 AwyRead（android/）                         电脑
  UsageReader / HealthExport                       phone.Discovery   UDP 47824：回答「谁是 AlwaysWithYou」
     ↓ 每小时（SyncJob）或打开 App                  phone.PhoneBridge TCP 47824（0.0.0.0，设置里打开才启动）
  Sync：去重 → queue.jsonl                           /phone/hello  /phone/pair  /phone/upload
     ↓ 连着 Wi-Fi 且已配对                              ↓ 解密 → clean_event（检查 + 隐私）→ 去重
  PcLink：AES-GCM 加密一批（≤400 条）  ──────→        rawlog（src=phone，带 rx）+ phone/batches.jsonl
                                       ←── 加密的「收到了」  ↓ 整理时
                                                    pipeline.make_phone_episode → summarize.render_phone
                                                    → episode（source=phone_summary）→ 整理 AI
```

- 开关：`Core.set_phone_enabled` / `_start_phone` / `_stop_phone`；状态 `Core.phone_status`；界面接口 `/api/phone*`（webapi.py），
  设置页的「手机」卡片（app.js 的 phoneBox / phoneAct）。
- `mcp_servers.ServerThread` 多了 `host` 参数，只有手机入口传 `0.0.0.0`，其他都还是 127.0.0.1。
