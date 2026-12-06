"""QQ 私人 Bot 主动找主人（决定 0016，2026-12-05）。

省额度的关键：**不让 AI 隔一会儿醒来想「要不要找他」**（什么都不说也在花额度）。
程序每 30 秒在本机看一眼「有没有到点的事」，真到点了才叫醒她一次，她写一条发出去（也可以写 [不回]）：
1. 她自己记下的跟进：聊天时写 `[记一下:2026-12-06 15:00 问考试结果]`，到点提醒她。
2. 早上 / 晚上问候：到了用户设的时间（3 小时内；刚聊过就跳过）。
3. 很久没聊：白天超过 N 小时没说话，问一句（同一段沉默只问一次）。
刹车：免打扰时段（按程序设置的时区）、上一条主动消息主人还没回就不再发、每天主动次数上限（也算进每天回复次数）。
每样都有开关，默认都关着。
"""

from __future__ import annotations

import json
import logging
import re
import threading
import uuid
from datetime import datetime, time as dtime, timedelta
from typing import Callable

from awy import clock, paths
from awy.config import Settings

log = logging.getLogger(__name__)

TICK_SECONDS = 30
MAX_TODOS = 20
TODO_MAX_DAYS = 30
GREET_WINDOW = timedelta(hours=3)        # 过了问候时间 3 小时还没问（比如电脑刚开）就算了
RECENT_CHAT = timedelta(minutes=30)      # 刚聊过就不用问候
HHMM = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")
_TODO = re.compile(r"\[记一下[:：]\s*(?:(\d{4}-\d{1,2}-\d{1,2})[ T]?)?\s*(\d{1,2}:\d{2})\s*([^\]\n]{1,80})\]")

PROMPTS = {
    "followup": "你之前记下：{text}（原定 {at}）。现在到点了，可以主动找对方问问。",
    "morning": "现在是早上（{now}）。可以主动给对方发条消息，比如打个招呼、提一下今天要做的事。",
    "evening": "现在是晚上（{now}）。可以主动给对方发条消息，比如问问今天过得怎么样。",
    "idle": "你们已经 {hours} 小时没聊了。想找对方聊点什么就写。",
}
HEAD = "[QQ·主动]（这不是对方说的话，是程序到点提醒你。）"
TAIL = "\n没什么想说的、或者现在不合适，就只写 [不回]。"


def parse_hhmm(v: str) -> dtime | None:
    m = HHMM.fullmatch((v or "").strip())
    return dtime(int(m.group(1)), int(m.group(2))) if m else None


def in_quiet(now: datetime, start: str, end: str) -> bool:
    """免打扰：start ~ end（可以跨午夜，比如 23:30 ~ 08:00）。两个都没设或相同 = 不设免打扰。"""
    a, b = parse_hhmm(start), parse_hhmm(end)
    if not a or not b or a == b:
        return False
    t = now.time()
    return a <= t < b if a < b else (t >= a or t < b)


def extract_todos(answer: str, now: datetime) -> tuple[str, list[dict]]:
    """回复里的 [记一下:时间 事] → (去掉标记的回复, 待办)。时间只写 HH:MM 的，过了就算明天。"""
    todos: list[dict] = []

    def take(m: re.Match) -> str:
        day, hm, text = m.group(1), m.group(2), m.group(3).strip()
        t = parse_hhmm(hm)
        if not t or not text:
            return ""
        try:
            d = datetime.strptime(day, "%Y-%m-%d").date() if day else now.date()
        except ValueError:
            return ""
        at = datetime.combine(d, t, tzinfo=now.tzinfo)
        if not day and at <= now:
            at += timedelta(days=1)
        if now < at <= now + timedelta(days=TODO_MAX_DAYS):
            todos.append({"id": uuid.uuid4().hex[:8], "at": at.isoformat(timespec="minutes"), "text": text[:80],
                          "made": now.isoformat(timespec="seconds")})
        return ""
    clean = _TODO.sub(take, answer)
    return clean.strip(), todos


def last_chat_at() -> datetime | None:
    from awy.chat import load_history
    h = load_history(1)
    try:
        return datetime.fromisoformat(h[-1]["ts"]) if h else None
    except (KeyError, ValueError):
        return None


class Proactive:
    """fire(prompt) -> 是否真的发出去了（由 Core 接：问 AI → 按 QQ 的回复方式发给主人）。
    can_send() -> NapCat 在线、QQ 在跑、没有正在处理的消息。"""

    def __init__(self, get_settings: Callable[[], Settings], fire: Callable[[str], bool],
                 can_send: Callable[[], bool]) -> None:
        self.get_settings = get_settings
        self.fire = fire
        self.can_send = can_send
        self.file = paths.agent_workdir("qq") / "proactive.json"
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- 状态文件 --
    def state(self) -> dict:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
            d = d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            d = {}
        d.setdefault("todos", [])
        d.setdefault("greeted", {})
        today = clock.today().isoformat()
        if d.get("day") != today:
            d["day"], d["sent"] = today, 0
        return d

    def save(self, d: dict) -> None:
        self.file.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")

    # -- 外面调的 --
    def owner_spoke(self) -> None:
        """主人发消息了：上一条主动消息算回了。"""
        with self.lock:
            d = self.state()
            if d.get("awaiting"):
                d["awaiting"] = False
                self.save(d)

    def add_todos(self, todos: list[dict]) -> None:
        if not todos:
            return
        with self.lock:
            d = self.state()
            d["todos"] = sorted(d["todos"] + todos, key=lambda x: x["at"])[:MAX_TODOS]
            self.save(d)

    def delete_todo(self, tid: str) -> bool:
        with self.lock:
            d = self.state()
            n = len(d["todos"])
            d["todos"] = [x for x in d["todos"] if x.get("id") != tid]
            self.save(d)
            return len(d["todos"]) < n

    def status(self) -> dict:
        d = self.state()
        return {"sentToday": d.get("sent", 0), "awaiting": bool(d.get("awaiting")),
                "todos": [{"id": x["id"], "at": x["at"], "text": x["text"]} for x in d["todos"]]}

    # -- 每 30 秒看一眼 --
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="qq-proactive", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(TICK_SECONDS):
            try:
                self.tick()
            except Exception:  # noqa: BLE001  一次出错不让它停掉
                log.exception("主动联系检查出错")

    def due(self, now: datetime, s: Settings, d: dict) -> tuple[str, dict] | None:
        """现在该不该找主人：返回 (哪种, 参数) 或 None。只在本机判断，不花额度。"""
        if s.qq_followups:
            for x in d["todos"]:
                if datetime.fromisoformat(x["at"]) <= now:
                    return "followup", x
        last = last_chat_at()
        for kind, on, at in (("morning", s.qq_morning, s.qq_morning_at), ("evening", s.qq_evening, s.qq_evening_at)):
            t = parse_hhmm(at)
            if not on or not t or d["greeted"].get(kind) == now.date().isoformat():
                continue
            start = datetime.combine(now.date(), t, tzinfo=now.tzinfo)
            if start <= now < start + GREET_WINDOW:
                if last and now - last < RECENT_CHAT:   # 刚聊过：今天这次就不用问候了
                    d["greeted"][kind] = now.date().isoformat()
                    self.save(d)
                    continue
                return kind, {}
        if s.qq_idle and last:
            quiet_since = d.get("idleFor")
            if now - last >= timedelta(hours=max(1, s.qq_idle_hours)) and quiet_since != last.isoformat():
                return "idle", {"hours": int((now - last).total_seconds() // 3600), "last": last.isoformat()}
        return None

    def tick(self, now: datetime | None = None) -> str | None:
        s = self.get_settings()
        if not s.qq_enabled or not s.qq_owner:
            return None
        if not (s.qq_followups or s.qq_morning or s.qq_evening or s.qq_idle):
            return None
        now = now or clock.now()
        with self.lock:
            d = self.state()
            if in_quiet(now, s.qq_quiet_from, s.qq_quiet_to):
                return None
            if d.get("awaiting") or d.get("sent", 0) >= max(0, s.qq_proactive_max):
                return None   # 没回不追；今天的次数用完了
            hit = self.due(now, s, d)
            if not hit or not self.can_send():
                return None
            kind, arg = hit
            if kind == "followup":
                d["todos"] = [x for x in d["todos"] if x.get("id") != arg["id"]]
                at = datetime.fromisoformat(arg["at"])
                body = PROMPTS["followup"].format(text=arg["text"], at=at.strftime("%m-%d %H:%M"))
            elif kind == "idle":
                d["idleFor"] = arg["last"]   # 同一段沉默只问一次
                body = PROMPTS["idle"].format(hours=arg["hours"])
            else:
                d["greeted"][kind] = now.date().isoformat()
                body = PROMPTS[kind].format(now=now.strftime("%H:%M"))
            self.save(d)   # 先记下「这次已经叫过了」：AI 出错也不会每 30 秒重叫一次
        sent = self.fire(HEAD + body + TAIL)
        if sent:
            with self.lock:
                d = self.state()
                d["sent"] = d.get("sent", 0) + 1
                d["awaiting"] = True
                d["lastSentAt"] = now.isoformat(timespec="seconds")
                self.save(d)
        log.info("主动联系：%s，%s", kind, "发了" if sent else "她决定不发")
        return kind
