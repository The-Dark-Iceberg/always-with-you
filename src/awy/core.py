"""程序核心：把各个部件组装起来。界面（ui.py）和无界面模式（__main__ serve）都用它。

部件：设置 → 记忆库 → 电脑采集线程 → 只读 MCP 服务 → 整理 MCP 服务 → 定时整理线程。
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from dataclasses import asdict
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

from awy import clock, config, i18n, library, paths
from awy.i18n import t
from awy.browser import BrowserBridge
from awy.chat import ChatService, agy_models
from awy.collect_more import MediaCollector, RecentFilesCollector
from awy.collect_pc import PcCollector
from awy.config import Settings
from awy.mcp_servers import ServerThread, asgi_app, build_read_server, build_write_server
from awy.memory import embed
from awy.memory.store import MemoryStore
from awy.ops import ReadOps, WriteOps
from awy.phone import Discovery, PhoneBridge
from awy.pipeline import Scheduler, skip_pending_chat
from awy.napcat import NapCatError, NapCatRunner
from awy import qqtools
from awy.draw import Drawer
from awy.groupbot import DIGEST_SOURCE, GroupBot
from awy.proactive import Proactive
from awy.qq import QQBridge
from awy.worker import Worker

log = logging.getLogger(__name__)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "AlwaysWithYou"


def setup_logging() -> None:
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        return
    h = RotatingFileHandler(paths.logs_dir() / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(h)
    root.setLevel(logging.INFO)


def close_logging() -> None:
    """关掉日志文件（搬家、换记忆库前要先放开 logs/ 里的文件）。"""
    root = logging.getLogger()
    for h in [h for h in root.handlers if isinstance(h, RotatingFileHandler)]:
        root.removeHandler(h)
        h.close()


class Core:
    def __init__(self, on_message: Callable[[str], None] | None = None) -> None:
        setup_logging()
        self.on_message = on_message or (lambda m: None)
        self.settings: Settings = config.load()
        i18n.set_lang(i18n.resolve(self.settings.language))
        clock.set_zone(self.settings.timezone)
        self._settings_lock = threading.Lock()
        self._stopped = False
        try:
            library.write_folder_readme()   # 数据文件夹最外层的「记忆库说明.md」（决定 0012）
        except OSError:
            log.warning("写记忆库说明失败", exc_info=True)
        self.startup_notices: list[str] = []   # 启动时发生的、要告诉用户的事（托盘图标出来后再提醒）
        emb = self._make_embedder()
        keep_pending = False
        try:
            # 上次启用存档换到一半就退出了：新库可能能打开、聊天却只换了一部分，一律先换回去（决定 0012 补充二）
            restored = library.recover_interrupted_enable()
            if restored:
                log.error("上次换记忆库没换完，已自动换回备份 %s（另存 %s）", restored["backup"], restored["saved"])
                self.startup_notices.append(t("上次换记忆库时程序中途退出了，已经自动换回原来的记忆库"))
                if restored["saved"]:
                    self.startup_notices.append(t("换回之前，上次之后新记下的内容另存在「记忆存档」里：{name}", name=restored["saved"]))
        except Exception:
            log.exception("上次换记忆库没换完，自动换回也失败了（下次启动再试）")
            keep_pending = True
            self.startup_notices.append(t("上次换记忆库时程序中途退出了，自动换回没有成功，下次启动会再试。原来的记忆库备份在「记忆存档」里"))
        try:
            self.store = MemoryStore(paths.memory_db(), embedder=emb)
        except Exception:
            # 刚换过记忆库、新的打不开：用换之前的自动备份换回去再试一次（决定 0012 补充）
            restored = library.recover_failed_enable()
            if not restored:
                raise
            log.error("换上的记忆库打不开，已自动换回备份 %s", restored)
            self.startup_notices.append(t("换上的记忆库打不开，已经自动换回原来的记忆库"))
            self.store = MemoryStore(paths.memory_db(), embedder=emb)
        if keep_pending:
            # 换回失败：留着标记下次再试；这次接着用当前的库，记一笔，下次换回前先把这段时间的数据另存，不会被覆盖
            library.mark_recovery_failed()
        else:
            dropped = library.enable_finished()
            if dropped:
                self.startup_notices.append(t("换上的记忆库里有 {n} 行聊天记录看不懂，已经跳过", n=dropped))
        self.collector = PcCollector(lambda: self.settings, power_watch=True)
        self.extra_collectors = [MediaCollector(lambda: self.settings), RecentFilesCollector(lambda: self.settings)]
        self.browser = BrowserBridge(lambda: self.settings)
        self.browser_server = ServerThread(self.browser.app, self.settings.browser_port, "browser-bridge")
        self.phone = PhoneBridge(lambda: self.settings, self.update_settings)
        self.phone_server: ServerThread | None = None   # 手机接收入口：用户在设置里打开才启动（决定 0014）
        self.phone_discovery: Discovery | None = None
        self._phone_lock = threading.Lock()
        self.read_ops = ReadOps(self.store, self.settings, "chat")
        # 「陪我聊聊」和 QQ 私人 Bot 共用一个（同一段对话、同一个 Antigravity 进程）
        self.chat = ChatService(self.read_ops, self.settings)
        self.qq = QQBridge(lambda: self.settings,
                           lambda text, images, extra="": self.chat.reply_text(text, via="qq", brain_id=self.settings.qq_brain or None,
                                                                               images=images, extra=extra))
        # 主动找主人（决定 0016）：程序到点才叫醒 AI；回复按 QQ 的回复方式发
        self.proactive = Proactive(lambda: self.settings, self._proactive_fire, self._proactive_can_send)
        self.qq.proactive = self.proactive
        # QQ 上的回复方式（不回 / 分条 / 表情包分类……）写进系统提示：只有开关或分类变了才变
        self.chat.extra_guide = lambda: qqtools.guide(self.settings, self.qq.stickers.categories()
                                                      if self.settings.qq_stickers else [])
        self.qq_server: ServerThread | None = None   # QQ 事件入口：用户在设置里打开才启动（决定 0015）
        self._qq_lock = threading.Lock()
        # 设置里选了 NapCat 文件夹：由本程序在后台启动 / 关闭 NapCat（不弹命令行，程序退出时一起关）
        self.napcat = NapCatRunner(lambda: self.settings, self.qq.token,
                                   lambda: self.qq.call("get_login_info", {}, timeout=3), self._on_napcat_login)
        self.read_server = ServerThread(
            asgi_app(build_read_server(self.read_ops), self.settings.read_token),
            self.settings.read_port, "mcp-read")
        self.write_server = ServerThread(
            asgi_app(build_write_server(WriteOps(self.store, "mcp-organizer",
                                                   chat_allowed=lambda: self.settings.chat_in_memory)), self.settings.write_token),
            self.settings.write_port, "mcp-write")
        self.scheduler = Scheduler(self.store, lambda: self.settings, self.on_message)
        # 群聊 Bot（决定 0017）：勾选的群交给它；定时整理时先整理各群记忆，要点单向放进个人记忆
        paths.set_groups_dir(self.settings.qq_group_dir)
        self.groupbot = GroupBot(lambda: self.settings, self.qq.call, self.qq.stickers)
        self.qq.group = self.groupbot
        self.groupbot.fetch_image = self.qq.fetch_image
        # QQ 上画图（决定 0018）：调用户自己的出图 Skill；提示词由 AI 一次性写好（不带记忆）
        self.drawer = Drawer(lambda: self.settings, self.qq.call, self._draw_ask)
        self.drawer.on_group_sent = self.groupbot.note_sent
        self.drawer.fetch_image = self.qq.fetch_image
        self.drawer.quoted_images = self.groupbot.quoted_images
        self.qq.draw = self.groupbot.draw = self.drawer
        # 干活的助手（决定 0020，试验）：她把要动电脑的事交给它，做完由她转告主人
        self.worker = Worker(lambda: self.settings)
        self.worker.inbox.fetcher = self.qq.fetch_attachment
        self.qq.on_helper_task = self._helper_task
        self.qq.inbox = self.worker.inbox
        self.qq.set_helper = lambda on: self.update_settings(qq_full_access=bool(on))
        self.scheduler.before_organize = self._group_digest

    # ---- 生命周期 --------------------------------------------------------------
    @property
    def terms_accepted(self) -> bool:
        return self.settings.accepted_terms == config.TERMS_VERSION

    def start(self) -> None:
        self.read_server.start()
        self.write_server.start()
        self._embed_missing()
        threading.Thread(target=self._agy_cleanup_loop, name="agy-cleanup", daemon=True).start()
        if self.terms_accepted:
            self._start_recording()
        else:
            log.info("还没确认风险说明，先不记录")

    def _start_recording(self) -> None:
        """采集、浏览器扩展接口、定时整理：确认风险说明之后才开始（决定 0012）。"""
        if getattr(self, "_recording", False):
            return
        self._recording = True
        self.collector.start()
        self.browser_server.start()
        for c in self.extra_collectors:
            c.start()
        self.scheduler.start()
        if self.settings.phone_enabled:
            self._start_phone()
        if self.settings.qq_enabled:
            self._start_qq()

    # ---- 手机接收入口（决定 0014）--------------------------------------------------
    def _start_phone(self) -> None:
        with self._phone_lock:
            if self.phone_server is not None:
                return
            port = self.settings.phone_port
            self.phone_server = ServerThread(self.phone.app, port, "phone-bridge", host="0.0.0.0")
            self.phone_discovery = Discovery(self.phone, port)
            self.phone_server.start()
            self.phone_discovery.start()
            log.info("手机接收入口已打开（端口 %d）", port)

    def _stop_phone(self) -> None:
        with self._phone_lock:
            server, disc = self.phone_server, self.phone_discovery
            self.phone_server = self.phone_discovery = None
        self.phone.cancel_pairing()
        if server:
            server.stop()
        if disc:
            disc.stop()

    def set_phone_enabled(self, enabled: bool) -> None:
        """打开 / 关闭手机接收入口。关掉时配对过的手机还在，下次打开接着用。"""
        self.update_settings(phone_enabled=bool(enabled))
        if enabled and self.terms_accepted and not self._stopped:
            self._start_phone()
        elif not enabled:
            self._stop_phone()

    def phone_status(self) -> dict:
        from awy.phone import lan_addresses
        srv, disc = self.phone_server, self.phone_discovery
        return {"enabled": self.settings.phone_enabled, "running": bool(srv and srv.running),
                "error": (srv.error if srv else None) or (disc.error if disc else None),
                "port": self.settings.phone_port, "addresses": lan_addresses(),
                "devices": self.phone.devices(), "pairing": self.phone.pairing_info()}

    # ---- QQ 私人 Bot（决定 0015）--------------------------------------------------------
    def _start_qq(self) -> None:
        with self._qq_lock:
            if self.qq_server is not None:
                return
            self.qq_server = ServerThread(self.qq.app, self.settings.qq_listen_port, "qq-bridge")   # 只听本机
            self.qq_server.start()
            self.qq.start()
            self.proactive.start()
            self.groupbot.start()
            log.info("QQ 事件入口已打开（端口 %d）", self.settings.qq_listen_port)
        if self.settings.qq_napcat_dir:
            try:
                self.napcat.start()
            except NapCatError as e:
                self.napcat.last_error = str(e)

    def _stop_qq(self) -> None:
        with self._qq_lock:
            server, self.qq_server = self.qq_server, None
        self.napcat.stop()
        self.proactive.stop()
        self.groupbot.stop()
        self.qq.stop()
        if server:
            server.stop()

    def set_qq_enabled(self, enabled: bool) -> None:
        self.update_settings(qq_enabled=bool(enabled))
        if enabled and self.terms_accepted and not self._stopped:
            self._start_qq()
        elif not enabled:
            self._stop_qq()

    def qq_status(self) -> dict:
        s, srv = self.settings, self.qq_server
        return {"enabled": s.qq_enabled, "running": bool(srv and srv.running), "error": srv.error if srv else None,
                "owner": s.qq_owner, "apiUrl": s.qq_api_url, "listenPort": s.qq_listen_port, "brain": s.qq_brain,
                "dailyLimit": s.qq_daily_limit, "hasToken": bool(s.qq_token_protected), **self.qq.status(),
                "tools": {"selfDecide": s.qq_self_decide, "receiveImages": s.qq_receive_images, "poke": s.qq_poke,
                          "stickers": s.qq_stickers, "stickerDir": s.qq_sticker_dir,
                          "sendImages": s.qq_send_images, "imageDir": s.qq_image_dir,
                          "followups": s.qq_followups, "morning": s.qq_morning, "morningAt": s.qq_morning_at,
                          "evening": s.qq_evening, "eveningAt": s.qq_evening_at, "idle": s.qq_idle, "idleHours": s.qq_idle_hours,
                          "quietFrom": s.qq_quiet_from, "quietTo": s.qq_quiet_to, "proactiveMax": s.qq_proactive_max,
                          "fullAccess": s.qq_full_access, "helper": self.worker.status(), "helperWhy": self.worker.available(),
                          "helperModel": s.qq_helper_model, "agyModels": [{"id": m["modelId"], "name": m.get("name") or m["modelId"]}
                                                                       for m in agy_models()]},
                "napcat": self.napcat.status(), "proactive": self.proactive.status(),
                "group": {"enabled": s.qq_group_enabled, "persona": s.qq_group_persona, "brain": s.qq_group_brain,
                          "dailyLimit": s.qq_group_daily_limit, "cooldown": s.qq_group_cooldown,
                          "stickers": s.qq_group_stickers, "digest": s.qq_group_digest, "groups": list(s.qq_groups),
                          "dir": str(paths.groups_dir()), "customDir": bool(s.qq_group_dir),
                          "keepMonths": s.qq_group_keep_months, "maxFacts": s.qq_group_max_facts,
                          "receiveImages": s.qq_group_receive_images, "poke": s.qq_group_poke,
                          "sendImages": s.qq_group_send_images, "commands": s.qq_group_commands,
                          "style": s.qq_group_style, "readLinks": s.qq_group_read_links, "readLimit": s.qq_group_read_limit,
                          "lastError": self.groupbot.last_error},
                "draw": self.drawer.status()}

    def _draw_ask(self, where: str, prompt: str) -> str:
        s = self.settings
        which = (s.qq_brain or s.chat_brain) if where == "private" else (s.qq_group_brain or s.qq_brain or s.chat_brain)
        return self.groupbot.ask_once(prompt, which)

    def _on_napcat_login(self, uid: str) -> None:
        if uid != self.settings.qq_self_id:
            self.update_settings(qq_self_id=uid)   # 下次快速登录用

    def organize_group(self, gid: str) -> None:
        """群聊 Bot 页「现在整理」：只整理这一个群；要点照样单向放进个人记忆（下次整理个人记忆时处理）。"""
        now = clock.now()
        digest = self.groupbot.organize(gid, now)
        if digest and self.settings.qq_group_digest:
            from awy import groupbot
            name = groupbot.load_memory(gid).get("name") or gid
            start = self.store.latest_episode_end(DIGEST_SOURCE) or (now - timedelta(days=1)).isoformat(timespec="seconds")
            self.store.add_episode(DIGEST_SOURCE, f"## QQ 群「{name}」({gid})\n{digest}", start, now.isoformat(timespec="seconds"))

    def _group_digest(self, now: datetime) -> None:
        """单向门：各群整理完，「主人可能想知道的要点」存成个人记忆的一份待整理材料。群聊 Bot 读不到个人记忆。"""
        text = self.groupbot.organize_all(now)
        if not text:
            return
        start = self.store.latest_episode_end(DIGEST_SOURCE) or (now - timedelta(days=1)).isoformat(timespec="seconds")
        self.store.add_episode(DIGEST_SOURCE, text, start, now.isoformat(timespec="seconds"))

    def _proactive_can_send(self) -> bool:
        """QQ 在跑、NapCat 登录着、她没在忙着回别的消息。"""
        if self.qq_server is None or self.qq.busy or self.qq._pending:
            return False
        if self.settings.qq_napcat_dir:
            return self.napcat.phase() in ("online", "external")
        return bool(self.qq.self_id)

    def _proactive_fire(self, prompt: str) -> bool:
        s = self.settings
        if self.qq.usage.take(max(0, int(s.qq_daily_limit))) != "ok":   # 也算进每天回复次数
            return False
        self.qq.busy = True
        try:
            answer = self.chat.proactive_text(prompt, s.qq_brain or None)
            return bool(answer) and self.qq.deliver(answer, force_decide=True)
        finally:
            self.qq.busy = False

    # ---- 干活的助手（决定 0020）------------------------------------------------------------
    def _helper_task(self, task: str) -> None:
        """她写了 [交给助手:…]：交给助手；接不了（正忙、没开）也告诉她，由她跟主人说。"""
        verdict = self.worker.submit(task, self._helper_done)
        if verdict == "ok":
            return
        if verdict == "busy":
            prompt = (f"[QQ·助手] 助手还在做上一件事（{self.worker.task[:80]}），你刚交的这件没接：{task[:150]}。"
                      "跟主人说一声，等上一件做完再交。")
        else:
            prompt = f"[QQ·助手] 你刚交的事助手没接：{verdict}。跟主人说一声。"
        threading.Thread(target=self._helper_feedback, args=(prompt, [], f"（助手没接这件事：{'正在忙上一件' if verdict == 'busy' else verdict}）"),
                         name="helper-feedback", daemon=True).start()

    def _helper_done(self, task: str, result: dict) -> None:
        """助手做完（或没做成）：图片和文件程序直接发，结果转告她，由她用平常的语气跟主人说。"""
        images = [f for f in (qqtools.local_image(p) for p in result.get("images") or []) if f]
        missing = len(result.get("images") or []) - len(images)
        files = [f for f in (qqtools.local_file(p) for p in result.get("files") or []) if f]
        missing_files = len(result.get("files") or []) - len(files)
        report = result.get("summary") or "（没写汇报）"
        if result.get("ok"):
            prompt = f"[QQ·助手] 助手做完了你交的事：{task[:200]}\n助手的汇报：{report}\n"
            if images:
                prompt += f"{len(images)} 张图片程序会在你这条话后面直接发给主人，你不用再发。"
            if missing:
                prompt += f"另外有 {missing} 张图片找不到或太大，没发出去。"
            if files:
                prompt += f"{len(files)} 份文件程序会在你这条话后面直接发给主人，你不用再发。"
            if missing_files:
                prompt += f"另外有 {missing_files} 份文件找不到，没发出去。"
            prompt += "用平常聊天的语气简短告诉主人；要改的话等主人说。"
            fallback = "（助手做完了）"
        else:
            prompt = (f"[QQ·助手] 助手没做成你交的事：{task[:200]}\n原因：{result.get('reason') or '没说'}\n"
                      f"助手的汇报：{report}\n跟主人说一下怎么回事；需要的话问主人要不要换个说法再试。")
            fallback = f"（助手没做成：{result.get('reason') or '没说原因'}）"
        self._helper_feedback(prompt, images, fallback, files=files)

    def _helper_feedback(self, prompt: str, images: list, fallback: str, files: list | None = None) -> None:
        """等她没在忙着回主人（最多 10 分钟），让她看着结果说一句；她没回上话就发 fallback。然后发图、发文件。"""
        for _ in range(600):
            if self._stopped or not (self.qq.busy or self.qq._pending):
                break
            time.sleep(1)
        s = self.settings
        if self._stopped or self.qq_server is None or not s.qq_owner:
            return
        self.qq.busy = True
        try:
            answer = self.chat.proactive_text(prompt, s.qq_brain or None)
            if answer:
                self.qq.deliver(answer)
            else:
                self.qq.send_private(s.qq_owner, fallback)
            for f in images:
                try:
                    self.qq.send_segments(s.qq_owner, [qqtools.image_segment(f)])
                except Exception as e:  # noqa: BLE001
                    log.warning("助手画的图没发出去：%s", e)
                    self.qq.send_private(s.qq_owner, "（有张图没发出去）")
            for f in files or []:
                try:
                    self.qq.send_private_file(s.qq_owner, f)
                except Exception as e:  # noqa: BLE001
                    log.warning("助手要发的文件 %s 没发出去：%s", f.name, e)
                    self.qq.send_private(s.qq_owner, f"（文件 {f.name} 没发出去）")
        finally:
            self.qq.busy = False

    def organize_stickers(self) -> None:
        """「让她看图整理」：在后台给没整理过的表情包起名、分类（用 QQ 上回答的那个 AI）。"""
        book = self.qq.stickers
        if book.progress.get("running"):
            return
        brain = self.settings.qq_brain or None

        def describe(jpegs: list[bytes], cats: list[str]) -> list[dict]:
            return qqtools.parse_describe(self.chat.describe_images(qqtools.describe_prompt(len(jpegs), cats), jpegs, brain))
        book.progress = {"running": True, "done": 0, "total": 0, "error": ""}
        threading.Thread(target=book.organize, args=(describe,), name="sticker-organize", daemon=True).start()

    def napcat_start(self) -> None:
        if not self.settings.qq_enabled or self.qq_server is None:
            raise NapCatError(t("先打开 QQ 私人 Bot"))
        self.napcat.start()

    def napcat_restart(self) -> None:
        """访问密码、地址换了：NapCat 只在启动时读配置，在跑的话重启一下。"""
        if self.napcat.running:
            self.napcat.stop()
            self.napcat.start()

    def _agy_cleanup_loop(self) -> None:
        """启动时和之后每天一次：删掉本程序建的、30 天没动过的 agy 旧会话（私聊和群聊两个目录，不碰用户自己的）；
        顺便删掉自动更新下载过、已经装上的旧安装包。"""
        from awy.chat import cleanup_agy_sessions
        from awy.updater import clean_old_installers
        while not self._stopped:
            for name in ("antigravity", "antigravity-group", "antigravity-worker"):
                try:
                    cleanup_agy_sessions(paths.agent_workdir(name))
                except Exception as e:  # noqa: BLE001  清理失败不影响别的
                    log.warning("清理 agy 旧会话出错：%s", e)
            try:
                self.worker.inbox.prune()   # 主人发给助手用的原图：7 天前的删掉
            except Exception as e:  # noqa: BLE001
                log.warning("清理旧图出错：%s", e)
            try:
                gone = clean_old_installers()
                if gone:
                    log.info("删掉了用不上的旧安装包：%s", "、".join(gone))
            except Exception as e:  # noqa: BLE001
                log.warning("清理旧安装包出错：%s", e)
            for _ in range(24 * 60):
                if self._stopped:
                    return
                time.sleep(60)

    def accept_terms(self) -> None:
        self.update_settings(accepted_terms=config.TERMS_VERSION)
        if not self._stopped:
            self._start_recording()
        # 决定 0008：聊天只在本程序里进行，不再生成「陪伴文件夹」，也不改任何别家软件的配置。
        log.info("程序已启动")

    def stop(self) -> None:
        """可以重复调用（换记忆库 / 搬家时先停一次，退出时还会再调一次）。"""
        if self._stopped:
            return
        self._stopped = True
        self.scheduler.stop()
        self.collector.stop()
        self.browser_server.stop()
        self._stop_phone()
        self._stop_qq()
        self.worker.close()
        for c in self.extra_collectors:
            c.stop()
        self.read_server.stop()
        self.write_server.stop()
        self.store.close()
        log.info("程序已退出")

    # ---- 设置 ----------------------------------------------------------------
    def update_settings(self, **changes: object) -> None:
        """原地修改设置并保存（各部件拿的是同一个对象，改完立刻生效）。端口改动需重启程序。"""
        with self._settings_lock:
            was_chat_on = self.settings.chat_in_memory
            known = asdict(self.settings).keys()
            for k, v in changes.items():
                if k in known:
                    setattr(self.settings, k, v)
            if "chat_in_memory" in changes:
                self.settings.chat_in_memory = bool(self.settings.chat_in_memory)
                if self.settings.chat_in_memory and not was_chat_on:
                    self.settings.chat_in_memory_since = clock.now_iso()   # 重新打开：从现在开始算，关着时的聊天不补读
            config.save(self.settings)
        if "chat_in_memory" in changes and not self.settings.chat_in_memory:
            skip_pending_chat(self.store)   # 关掉时，已经排队的聊天也立刻不再交给整理 AI
        if "timezone" in changes:
            clock.set_zone(self.settings.timezone)
        if "language" in changes:
            i18n.set_lang(i18n.resolve(self.settings.language))
            try:
                library.write_folder_readme()
            except OSError:
                pass
        if "autostart" in changes:
            set_autostart(bool(changes["autostart"]))

    # ---- 向量模型 --------------------------------------------------------------
    def _make_embedder(self) -> embed.Bge3Embedder | None:
        if self.settings.embedding_enabled and embed.is_installed(paths.models_dir()):
            return embed.Bge3Embedder(paths.models_dir())
        return None

    def model_installed(self) -> bool:
        return embed.is_installed(paths.models_dir())

    def download_model(self, progress: Callable[[str, int, int], None] | None = None) -> str:
        embed.download(paths.models_dir(), progress)
        return self.enable_embedder()

    def enable_embedder(self, progress: Callable[[int, int], None] | None = None) -> str:
        if not self.model_installed():
            return t("模型还没有下载")
        self.store.embedder = embed.Bge3Embedder(paths.models_dir())
        n = self.store.reembed_all(progress)
        return t("向量模型已启用，已为 {n} 条记忆建立索引", n=n)

    def _embed_missing(self) -> None:
        """有记忆还没有向量（比如刚换成别的电脑导出的记忆库）：后台补上。"""
        if self.store.embedder is None or not self.store.missing_embeddings():
            return

        def work() -> None:
            try:
                n = self.store.reembed_all()
                log.info("已为 %d 条记忆补建向量索引", n)
            except Exception:
                log.exception("补建向量索引失败")
        threading.Thread(target=work, name="embed-missing", daemon=True).start()

    def disable_embedder(self) -> None:
        self.store.embedder = None

    # ---- 状态 ----------------------------------------------------------------
    def status(self) -> dict:
        return {
            "collecting": self.settings.collect_enabled,
            "read_server": self.read_server.running,
            "write_server": self.write_server.running,
            "server_error": self.read_server.error or self.write_server.error,
            "embedder": self.store.embedder is not None,
            "model_installed": self.model_installed(),
            "last_organize": self.scheduler.last_message,
            **self.store.stats(),
        }


# ---- 开机自启（只写当前用户的注册表，不需要管理员权限）----------------------------
def _launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    pyw = Path(sys.executable).with_name("pythonw.exe")
    return f'"{pyw if pyw.exists() else sys.executable}" -m awy --minimized'


def set_autostart(enabled: bool) -> None:
    if sys.platform != "win32":
        return
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, _launch_command())
        else:
            try:
                winreg.DeleteValue(k, RUN_VALUE)
            except FileNotFoundError:
                pass
