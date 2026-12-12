"""QQ 私人 Bot（第一阶段）：用户自己的 QQ 小号经 NapCat（OneBot 11）接进来，只和主人私聊。

怎么连（都只在本机，不加第三方库）：
- NapCat → 本程序：NapCat 的「HTTP 客户端」把事件 POST 到 http://127.0.0.1:<qq_listen_port>/onebot，
  正文用访问密码做 HMAC-SHA1 签名（OneBot 11 标准的 X-Signature 头），签名不对一律拒收。
- 本程序 → NapCat：调 NapCat「HTTP 服务器」的 /send_private_msg 等动作，带 Authorization: Bearer <访问密码>。
  地址只许 127.0.0.1 / localhost：密码不会发到别的机器上。

只认主人（用户在设置里填的 QQ 号，按号码比对，不看昵称）：
- 主人的私聊 → 交给 ChatService，和「陪我聊聊」是同一段对话（记录里标 via=qq），回复原样发回（不去格式符号，用户要求）。
- 其他人的私聊、所有群消息 → 直接丢掉：不存、不交给 AI、不花额度（群聊 Bot 是第三阶段，见决定 0015）。
- 每天最多回复多少次（qq_daily_limit），防止额度被刷光；超了只回一句固定的话。
- 等主人说完（2026-12-05）：主人连发几条时先不回，等他停手 QUIET_SECONDS 秒、而且 QQ 不再显示「正在输入」，
  再把这几条合成一段交给 AI；最多等 MAX_WAIT_SECONDS 秒。等的时候撤回的那条不算。
- 回复方式和小工具（不回 / 分条 / 表情包 / 发图 / 戳一戳）见 qqtools.py。
- AI 的回复按「纯文字消息段」发出去：回复里就算有 [CQ:...] 这种字样，也不会被 NapCat 当成指令。
- 日志里不记聊天内容。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from awy import clock, paths, qqtools, vault
from awy.config import Settings
from awy.i18n import t

log = logging.getLogger(__name__)

MAX_BODY = 1_000_000          # 一个事件最大 1 MB（正常的文字消息只有几 KB）
CHUNK = 3000                  # 一条 QQ 消息最多发多少字，长回复分几条发
HEARTBEAT_STALE = 120         # 这么多秒没收到 NapCat 的任何事件，就当没连上
QUIET_SECONDS = 3.0           # 主人停手这么久（且不在输入）才回
MAX_WAIT_SECONDS = 60.0       # 从第一条算，最多等这么久
TYPING_HOLD = 8.0             # 收到「正在输入」后，最多当他还在打字多久（没收到「停了」也不会一直等）
MAX_PENDING = 50              # 等着合并的最多几条
AGENT_CMD = re.compile(r"[/／]\s*(?:(open|close)-agent|(打开|关闭)助手)", re.I)
AGENT_ON_REPLY = "（助手打开了：私聊里让她画图、改图、找文件，她会交给助手去做）"
AGENT_OFF_REPLY = "（助手关掉了：她不会再交活；正在做的那件，后面的操作会被拦下）"
MAX_QQ_IMAGES = 4             # 一次最多看几张图（和程序里发图一样）
MAX_IMAGE_DOWNLOAD = 8_000_000
MAX_FORWARD_LINES = 300       # 聊天记录（合并转发）最多展开多少条
MAX_FORWARD_CHARS = 30_000    # ……最多多少字
IMAGE_HOSTS = (".qq.com", ".qq.com.cn", ".qpic.cn", ".gtimg.cn", ".qlogo.cn")   # QQ 的图片只从腾讯的图床下载
POKE_TEXT = "（戳了戳你）"
QQ_ID_RE = re.compile(r"[1-9]\d{4,11}")
_CQ_RE = re.compile(r"\[CQ:([a-z_]+)[^\]]*\]")
_SEG_NAMES = {"image": "图片", "face": "表情", "mface": "表情", "record": "语音", "video": "视频", "file": "文件",
              "forward": "聊天记录", "json": "卡片", "xml": "卡片", "poke": "戳一戳", "dice": "骰子", "rps": "猜拳"}
_ATTACH_SEGS = {"file": ("file", "[文件]"), "video": ("video", "[视频]"), "record": ("audio", "[语音]")}
_SAFE_EXT = re.compile(r"^\.[A-Za-z0-9]{1,10}$")
_DEFAULT_EXT = {"file": ".bin", "video": ".mp4", "audio": ".mp3"}
LIMIT_REPLY = "今天在 QQ 上的回复次数用完了（{n} 次）。明天再聊，或者到电脑上的「陪我聊聊」接着说。"
ERROR_REPLY = "（这次没回成：{e}）"


# ---- 小工具 ------------------------------------------------------------------------------
def is_local_url(url: str) -> bool:
    """NapCat 的地址只许是本机：访问密码不会发到别的机器上。"""
    try:
        u = urlsplit(url)
    except ValueError:
        return False
    if u.scheme != "http" or not u.hostname or u.username or u.password:
        return False
    if u.hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(u.hostname).is_loopback
    except ValueError:
        return False


def is_qq_id(v: object) -> bool:
    return isinstance(v, str) and bool(QQ_ID_RE.fullmatch(v))


def sign(secret: str, body: bytes) -> str:
    """OneBot 11 的 HTTP 上报签名：X-Signature: sha1=<HMAC-SHA1(密码, 正文) 的十六进制>。"""
    return "sha1=" + hmac.new(secret.encode(), body, hashlib.sha1).hexdigest()


def _unescape(s: str) -> str:
    return s.replace("&#91;", "[").replace("&#93;", "]").replace("&#44;", ",").replace("&amp;", "&")


def card_info(seg_data: dict) -> dict | None:
    """QQ 的分享卡片（json 消息段，比如从 App 分享的网页、小程序）→ {"title", "desc", "url"}。看不懂返回 None。"""
    raw = seg_data.get("data")
    try:
        d = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    found: dict[str, str] = {}

    def walk(v: object) -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                if isinstance(x, str) and x.strip():
                    key = k.lower()
                    if key in ("qqdocurl", "jumpurl", "url") and x.startswith(("http://", "https://")):
                        found.setdefault("url_" + key, x.strip())
                    elif key in ("title", "desc") and key not in found:
                        found[key] = x.strip()
                else:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(d.get("meta") or {})
    url = found.get("url_qqdocurl") or found.get("url_jumpurl") or found.get("url_url") or ""
    title = found.get("title") or str(d.get("prompt") or "").strip()
    if not (title or url):
        return None
    return {"title": title[:80], "desc": found.get("desc", "")[:200], "url": url}


def card_label(info: dict) -> str:
    """[分享：标题｜简介 网址]。网址也写上：私聊里她能把链接交给助手；群聊里 weblink.mask 会把它换成 [链接]。"""
    words = "｜".join(x for x in (info["title"], info["desc"][:60]) if x)
    url = f" {info['url']}" if info.get("url") else ""
    return f"[分享：{words}{url}]" if words or url else "[分享]"


def message_links(segs: object) -> list[str]:
    """一条消息里的网址：文字里的、分享卡片里的（去重，按顺序）。"""
    from awy.weblink import find_links
    out: list[str] = []
    for seg in segs if isinstance(segs, list) else []:
        if not isinstance(seg, dict):
            continue
        data = seg.get("data") or {}
        if seg.get("type") == "text":
            links = find_links(str(data.get("text", "")))
        elif seg.get("type") == "json":
            info = card_info(data)
            links = [info["url"]] if info and info["url"] else []
        else:
            links = []
        out += [u for u in links if u not in out]
    return out


def message_parts(ev: dict, with_images: bool = True) -> tuple[str, list[str]]:
    """一条消息事件 → (给 AI 看的文字, 图片地址)。with_images=False 时图片写成 [图片] / [表情包]。
    分享卡片写成 [分享：标题｜简介]（看不懂的写 [卡片]）。"""
    msg = ev.get("message")
    urls: list[str] = []
    if isinstance(msg, list):
        parts = []
        for seg in msg:
            if not isinstance(seg, dict):
                continue
            kind, data = seg.get("type"), seg.get("data") or {}
            if kind == "text":
                parts.append(str(data.get("text", "")))
            elif kind == "at":
                parts.append(f"@{data.get('qq', '')}")
            elif kind == "reply":
                continue
            elif kind == "image" and with_images and str(data.get("url") or "").startswith(("http://", "https://")):
                urls.append(str(data["url"]))
            elif kind == "image":
                parts.append("[表情包]" if str(data.get("sub_type")) == "1" else "[图片]")
            elif kind == "json" and (info := card_info(data)):
                parts.append(card_label(info))
            else:
                parts.append(f"[{_SEG_NAMES.get(str(kind), str(kind))}]")
        return "".join(parts).strip(), urls
    raw = msg if isinstance(msg, str) else str(ev.get("raw_message") or "")
    return _unescape(_CQ_RE.sub(lambda m: "" if m.group(1) == "reply" else f"[{_SEG_NAMES.get(m.group(1), m.group(1))}]",
                                raw)).strip(), urls


def message_text(ev: dict) -> str:
    return message_parts(ev, with_images=False)[0]


def is_qq_image_url(url: str) -> bool:
    try:
        u = urlsplit(url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return u.scheme in ("http", "https") and not u.username and any(host.endswith(h) for h in IMAGE_HOSTS)


def _parse_size(v: object) -> int:
    try:
        n = int(str(v or "").strip())
        return n if n > 0 else 0
    except ValueError:
        return 0


def _safe_ext(name: str, kind: str) -> str:
    ext = Path(str(name or "").strip()).suffix.lower()
    return ext if _SAFE_EXT.fullmatch(ext) else _DEFAULT_EXT.get(kind, ".bin")


def _seg_attachment(seg: dict) -> tuple[str, str, dict] | None:
    """把 file / video / record 消息段提取成 (kind, 原占位, 元数据字典)；不是这几种返回 None。"""
    st = str(seg.get("type") or "")
    if st not in _ATTACH_SEGS:
        return None
    kind, placeholder = _ATTACH_SEGS[st]
    data = seg.get("data") if isinstance(seg.get("data"), dict) else {}
    file_ref = str(data.get("file") or "")
    file_id = str(data.get("file_id") or "")
    url = str(data.get("url") or "")
    size = _parse_size(data.get("file_size"))
    if st == "file":
        raw_name = str(data.get("file") or data.get("name") or "")
        name = Path(raw_name).name if raw_name else ""
    elif st == "video":
        raw_name = str(data.get("name") or "")
        name = Path(raw_name).name if raw_name else ""
    else:
        name = ""
    local_hint = str(data.get("path") or "") if st == "record" else ""
    return kind, placeholder, {
        "name": name, "size": size, "file_id": file_id, "file_ref": file_ref, "url": url, "local_hint": local_hint,
    }


def chunks(text: str, size: int = CHUNK) -> list[str]:
    """长回复分成几条：尽量在换行处断开。"""
    out, rest = [], text
    while len(rest) > size:
        cut = rest.rfind("\n", size // 2, size)
        cut = cut if cut > 0 else size
        out.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip("\n")
    if rest.strip():
        out.append(rest)
    return out


# ---- 今天用了几次（按用户设的时区算「今天」）---------------------------------------------------
class Usage:
    def __init__(self) -> None:
        self.file = paths.agent_workdir("qq") / "usage.json"
        self.lock = threading.Lock()

    def _read(self) -> dict:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def today(self) -> dict:
        d = self._read()
        if d.get("day") != clock.today().isoformat():
            return {"day": clock.today().isoformat(), "replies": 0, "limit_told": False}
        return d

    def take(self, limit: int) -> str:
        """要回复前调用：'ok' 可以回；'tell' 刚好用完，回一句固定的话；'quiet' 已经说过用完了，不再回。"""
        with self.lock:
            d = self.today()
            if d.get("replies", 0) < limit:
                d["replies"] = d.get("replies", 0) + 1
                result = "ok"
            elif not d.get("limit_told"):
                d["limit_told"] = True
                result = "tell"
            else:
                result = "quiet"
            self.file.write_text(json.dumps(d), encoding="utf-8")
            return result


# ---- 主体 --------------------------------------------------------------------------------
class QQBridge:
    """收 NapCat 的事件、调 NapCat 发消息。reply_fn(text) -> 回复文字（由 Core 接到 ChatService）。"""

    def __init__(self, get_settings: Callable[[], Settings], reply_fn: Callable[[str], str],
                 client_factory: Callable[[], httpx.Client] | None = None) -> None:
        self.get_settings = get_settings
        self.reply_fn = reply_fn
        self.client_factory = client_factory or (lambda: httpx.Client(timeout=httpx.Timeout(20.0)))
        self.usage = Usage()
        self.stickers = qqtools.StickerBook(get_settings)
        self.pause: Callable[[float], None] = time.sleep   # 分条之间停一会儿（测试里换成不等）
        self._cv = threading.Condition()
        self._pending: list[dict] = []    # 等主人说完：[{id, text, urls}]
        self._first_at = self._last_at = self._typing_until = 0.0
        self.busy = False                 # 正在问 AI / 发消息（主动联系就先不插进来）
        self.proactive = None             # Core 接上 proactive.Proactive：主人说话、她记下的跟进
        self.on_helper_task: Callable[[str], None] | None = None   # Core 接上：她写的 [交给助手:…]（决定 0020）
        self.inbox = None                 # Core 接上 worker.Inbox：助手开着时另存原图、标 [图#编号]（图生图用）
        self.set_helper: Callable[[bool], None] | None = None   # Core 接上：/open-agent /close-agent 改设置（界面也跟着变）
        self.group = None                 # Core 接上 groupbot.GroupBot：勾选的群的消息交给它
        self.draw = None                  # Core 接上 draw.Drawer：画图指令交给它
        self.last_event = 0.0
        self.self_id = ""
        self.last_error = ""
        self.dropped = 0              # 丢掉的消息数（不是主人的私聊、群消息），只计数不存内容
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()
        self.app = Starlette(routes=[Route("/onebot", self.onebot, methods=["POST"])])

    # -- 密码 --
    def token(self) -> str:
        enc = self.get_settings().qq_token_protected
        try:
            return vault.unprotect(enc) if enc else ""
        except (OSError, ValueError):
            return ""

    # -- 收：NapCat 推过来的事件 --
    async def onebot(self, request: Request) -> Response:
        host = request.client.host if request.client else ""
        try:
            if not ipaddress.ip_address(host).is_loopback:
                return JSONResponse({"error": "local only"}, status_code=403)
        except ValueError:
            return JSONResponse({"error": "local only"}, status_code=403)
        body = await request.body()
        if len(body) > MAX_BODY:
            return JSONResponse({"error": "too large"}, status_code=413)
        secret = self.token()
        got = request.headers.get("x-signature", "")
        if not secret or not hmac.compare_digest(got, sign(secret, body)):
            return JSONResponse({"error": "bad signature"}, status_code=401)
        try:
            ev = json.loads(body)
        except ValueError:
            return JSONResponse({"error": "bad json"}, status_code=400)
        if isinstance(ev, dict):
            self.handle(ev)
        return Response(status_code=204)

    def handle(self, ev: dict) -> None:
        """分拣一个事件：只处理主人的私聊、主人「正在输入」、主人撤回、主人戳一戳；其余只更新状态或直接丢掉。"""
        self.last_event = time.time()
        if ev.get("self_id"):
            self.self_id = str(ev["self_id"])
        s = self.get_settings()
        user = str(ev.get("user_id", ""))
        is_owner = bool(s.qq_owner) and user == s.qq_owner and user != self.self_id
        kind = ev.get("post_type")
        if (kind == "notice" and ev.get("group_id") and self.group is not None
                and self.group.on(str(ev.get("group_id", "")))):
            self.group.notice(ev, self.self_id)   # 勾选的群里的通知（戳一戳）：交给群聊 Bot
            return
        if kind == "notice" and is_owner:
            self._notice(ev, s)
            return
        if kind != "message":
            return
        if ev.get("message_type") == "group" and self.group is not None and self.group.on(str(ev.get("group_id", ""))):
            self.group.handle(ev, self.self_id)   # 勾选的群：交给群聊 Bot（和私人 Bot、个人记忆完全分开）
            return
        if ev.get("message_type") != "private" or not is_owner:
            self.dropped += 1   # 群消息、别人的私聊：不存、不交给 AI
            return
        text, urls = message_parts(ev, with_images=s.qq_receive_images)
        segs = ev.get("message") if isinstance(ev.get("message"), list) else []
        reply_to = next((str((x.get("data") or {}).get("id", "")) for x in segs
                         if isinstance(x, dict) and x.get("type") == "reply"), "")
        mid = str(ev.get("message_id") or "")
        if text and self.set_helper is not None and self._agent_command(text, s):
            return   # 开关助手的指令：程序直接处理，不交给聊天、不存记录
        if self.draw is not None:
            draw_text, draw_urls = message_parts(ev, with_images=True)
            if draw_text and self.draw.handle("private", "", user, draw_text, mid,
                                              ref_urls=draw_urls, quote=reply_to):
                return   # 画图指令：交给画图，不交给聊天
        if self.inbox is not None and qqtools.helper_on(s):
            text = self._register_attachments(segs, mid, text)
        if self.proactive is not None:
            self.proactive.owner_spoke()   # 上一条主动消息算回了
        forwards = [seg.get("data") or {} for seg in segs
                    if isinstance(seg, dict) and seg.get("type") == "forward"]
        if text or urls:
            self._add({"id": ev.get("message_id"), "text": text, "urls": urls[:MAX_QQ_IMAGES],
                       "forwards": forwards, "reply": reply_to})

    def _register_attachments(self, segs: list, mid: str, text: str) -> str:
        """私聊收到的文件 / 视频 / 语音：只登记元数据（不下载），把占位换成带编号的 [文件#3: ...] 等。"""
        from awy.worker import attachment_label
        for seg in segs:
            if not isinstance(seg, dict):
                continue
            info = _seg_attachment(seg)
            if not info:
                continue
            kind, placeholder, meta = info
            n = self.inbox.register(kind, msg_id=mid, **meta)
            lbl = attachment_label(kind, n, meta["name"], meta["size"])
            if placeholder in text:
                text = text.replace(placeholder, lbl, 1)
            else:
                text = (text + " " + lbl).strip()
        return text

    def _agent_command(self, text: str, s: Settings) -> bool:
        """主人私聊发 /open-agent、/close-agent（或 /打开助手、/关闭助手）：开关「助手」（决定 0020）。是指令返回 True。"""
        m = AGENT_CMD.fullmatch(text.strip())
        if not m:
            return False
        on = (m.group(1) or m.group(2) or "").lower() in ("open", "打开")
        try:
            self.set_helper(on)  # type: ignore[misc]
        except Exception as e:  # noqa: BLE001
            log.warning("开关助手出错：%s", e)
            self.send_private(s.qq_owner, f"（没改成：{str(e)[:80]}）")
            return True
        self.send_private(s.qq_owner, AGENT_ON_REPLY if on else AGENT_OFF_REPLY)
        return True

    def _notice(self, ev: dict, s: Settings) -> None:
        nt, sub = ev.get("notice_type"), ev.get("sub_type")
        if nt == "notify" and sub == "input_status":        # 主人正在输入 / 停了
            with self._cv:
                self._typing_until = time.time() + TYPING_HOLD if str(ev.get("event_type")) == "1" else 0.0
                self._cv.notify()
        elif nt == "friend_recall":                          # 还没回之前撤回的，就不算了
            mid = ev.get("message_id")
            with self._cv:
                self._pending = [p for p in self._pending if p["id"] is None or p["id"] != mid]
        elif (nt == "notify" and sub == "poke" and s.qq_poke and self.self_id and str(ev.get("target_id", "")) == self.self_id
              and not ev.get("group_id")):   # 只认私聊里戳她；在群里戳她不算（以前会跑到私聊里回）
            self._add({"id": None, "text": POKE_TEXT, "urls": []})

    def _add(self, item: dict) -> None:
        with self._cv:
            if len(self._pending) >= MAX_PENDING:
                self.last_error = t("消息太多，有几条没来得及处理")
                return
            now = time.time()
            if not self._pending:
                self._first_at = now
            self._last_at = now
            self._typing_until = 0.0   # 发出来了就不算在打字
            self._pending.append(item)
            self._cv.notify()

    def _take_batch(self) -> list[dict] | None:
        """等主人说完：停手 QUIET_SECONDS 秒且不在输入，或从第一条起已经等了 MAX_WAIT_SECONDS 秒。"""
        with self._cv:
            while not self._stop.is_set():
                if not self._pending:
                    self._cv.wait(1.0)
                    continue
                now = time.time()
                if (now - self._first_at >= MAX_WAIT_SECONDS or
                        (now - self._last_at >= QUIET_SECONDS and now >= self._typing_until)):
                    batch, self._pending = self._pending, []
                    return batch
                self._cv.wait(0.25)
        return None

    # -- 处理：一批一批来（Antigravity 本来也只能一句一句回；她在回的时候主人又说的，攒成下一批）--
    def start(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._stop.clear()
        self._worker = threading.Thread(target=self._run, name="qq-worker", daemon=True)
        self._worker.start()

    def stop(self) -> None:
        self._stop.set()
        with self._cv:
            self._cv.notify_all()

    def _run(self) -> None:
        while not self._stop.is_set():
            batch = self._take_batch()
            if not batch:
                continue
            try:
                text = "\n".join(p["text"] for p in batch if p["text"])
                url_pairs = [(u, str(p.get("id") or "")) for p in batch for u in p["urls"]][:MAX_QQ_IMAGES]
                images, labels = [], []
                keep = self.inbox is not None and qqtools.helper_on(self.get_settings())
                for u, mid in url_pairs:
                    raw = self.download_image(u)
                    jpeg = None
                    if raw:
                        try:
                            jpeg = qqtools.to_jpeg(raw)
                        except ValueError as e:
                            log.warning("QQ 图片打不开：%s", e)
                    if not jpeg:
                        text += "\n[有一张图片没收到]"
                        continue
                    images.append(jpeg)
                    if keep:   # 助手开着：另存原图、标上编号，她交图生图时写「图#编号」（决定 0020）
                        n = self.inbox.add(raw, msg_id=mid)
                        if n:
                            labels.append(f"[图#{n}]")
                if labels:
                    text += "\n" + " ".join(labels)
                if keep:
                    ref_notes = self._quoted_attachments([str(p.get("reply") or "") for p in batch])
                    if ref_notes:
                        text += "\n（引用了：" + "、".join(ref_notes) + "）"
                extra = "\n\n".join(self.expand_forward(d) for p in batch for d in p.get("forwards") or [])
                self.process(text.strip(), images, extra)
            except Exception as e:   # 不让一条消息的问题把整个 QQ 收发停掉
                log.exception("处理 QQ 消息出错")
                self.last_error = str(e)[:200]

    def _quoted_attachments(self, reply_ids: list[str]) -> list[str]:
        """主人引用了之前发过的文件 / 视频 / 语音 / 图片时，找出对应编号提醒聊天的她。"""
        out: list[str] = []
        seen: set[str] = set()
        for rid in dict.fromkeys(r for r in reply_ids if r):
            refs = self.inbox.by_message(rid)
            if not refs:
                try:
                    data = self.call("get_msg", {"message_id": int(rid) if rid.lstrip("-").isdigit() else rid}, timeout=10)
                except (httpx.HTTPError, RuntimeError, ValueError):
                    data = {}
                segs = (data or {}).get("message")
                if isinstance(segs, list):
                    for seg in segs:
                        if isinstance(seg, dict) and (info := _seg_attachment(seg)):
                            self.inbox.register(info[0], msg_id=rid, **info[2])
                    refs = self.inbox.by_message(rid)
            for item in refs:
                if item not in seen:
                    seen.add(item)
                    out.append(item)
        return out

    def forward_nodes(self, data: dict) -> list[dict]:
        """一份聊天记录（合并转发）里的每一条：消息段里带着就直接用，没带就问 NapCat（get_forward_msg）。"""
        nodes = data.get("content")
        if not isinstance(nodes, list) and data.get("id"):
            try:
                r = self.call("get_forward_msg", {"id": str(data["id"])}, timeout=15) or {}
            except (httpx.HTTPError, RuntimeError, ValueError) as e:
                log.info("聊天记录没展开：%s", e)
                return []
            nodes = r.get("messages", r.get("message"))
        return [n for n in nodes if isinstance(n, dict)] if isinstance(nodes, list) else []

    def expand_forward(self, data: dict, depth: int = 0) -> str:
        """聊天记录 → 「昵称：内容」一行一条（里面再套的聊天记录展开一层）。展开不了返回一句说明。"""
        nodes = self.forward_nodes(data)
        if not nodes:
            return "[聊天记录：没展开（可能太旧或者 NapCat 没拿到）]"
        lines: list[str] = []
        size = 0
        for i, n in enumerate(nodes):
            if n.get("type") == "node" and isinstance(n.get("data"), dict):   # 另一种写法：{"type": "node", "data": {...}}
                n = n["data"]
            sender = n.get("sender") if isinstance(n.get("sender"), dict) else {}
            name = str(sender.get("card") or sender.get("nickname") or n.get("nickname") or sender.get("user_id") or "?")[:30]
            segs = n.get("message") if isinstance(n.get("message"), list) else n.get("content")
            segs = segs if isinstance(segs, list) else []
            line = message_parts({"message": segs}, with_images=False)[0] or str(n.get("raw_message") or "")
            line = f"{'  ' * depth}{name}：{line}"
            for seg in segs:
                if isinstance(seg, dict) and seg.get("type") == "forward" and depth < 1:
                    line += "\n" + self.expand_forward(seg.get("data") or {}, depth + 1)
            if len(lines) >= MAX_FORWARD_LINES or size + len(line) > MAX_FORWARD_CHARS:
                lines.append(f"{'  ' * depth}……（后面还有 {len(nodes) - i} 条，太长没展开）")
                break
            lines.append(line)
            size += len(line)
        return f"{'  ' * depth}[聊天记录，共 {len(nodes)} 条]\n" + "\n".join(lines)

    def fetch_image(self, url: str) -> bytes | None:
        """主人发的图：只从腾讯的图床下（不跟随跳转），最大 8 MB，转成 JPEG。失败返回 None。"""
        raw = self.download_image(url)
        if raw is None:
            return None
        try:
            return qqtools.to_jpeg(raw)
        except ValueError as e:
            log.warning("QQ 图片打不开：%s", e)
            return None

    def download_image(self, url: str) -> bytes | None:
        """原样下载（不转格式）：只从腾讯的图床下（不跟随跳转），最大 8 MB。失败返回 None。"""
        if not is_qq_image_url(url):
            return None
        try:
            with self.client_factory() as c, c.stream("GET", url, timeout=20) as r:
                if r.status_code != 200:
                    return None
                buf = bytearray()
                for chunk in r.iter_bytes():
                    buf += chunk
                    if len(buf) > MAX_IMAGE_DOWNLOAD:
                        return None
            return bytes(buf)
        except httpx.HTTPError as e:
            log.warning("QQ 图片没下载下来：%s", e)
            return None

    def fetch_attachment(self, item: dict, dest_dir: Path, num: int) -> Path | None:
        """按需下载主人私聊发来的文件 / 视频 / 语音（只在交给助手时调用，不设大小上限）。"""
        from awy.chat import _host_is_private
        kind = str(item.get("kind") or "file")
        file_id = str(item.get("file_id") or "")
        file_ref = str(item.get("file_ref") or "")
        resp: dict = {}
        converted_mp3 = False
        if kind == "audio" and (file_id or file_ref):
            params = {"out_format": "mp3", **({"file_id": file_id} if file_id else {"file": file_ref})}
            try:
                resp = self.call("get_record", params, timeout=120) or {}
                converted_mp3 = bool(resp)
            except (httpx.HTTPError, RuntimeError, ValueError) as e:
                log.info("get_record 没拿到，改试 get_file：%s", e)
        if not resp and (file_id or file_ref):
            attempts = ([{"file_id": file_id}] if file_id else []) + ([{"file": file_ref}] if file_ref and file_ref != file_id else [])
            for params in attempts:
                try:
                    resp = self.call("get_file", params, timeout=300) or {}
                    if resp:
                        break
                except (httpx.HTTPError, RuntimeError, ValueError) as e:
                    log.warning("NapCat get_file 失败：%s", e)
        dest_dir.mkdir(parents=True, exist_ok=True)
        local_src = str(resp.get("file") or "")
        name_hint = str(resp.get("file_name") or item.get("name") or (Path(local_src).name if local_src else ""))
        ext = ".mp3" if converted_mp3 else _safe_ext(name_hint, kind)
        dest = dest_dir / f"{num}{ext}"
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        try:
            if local_src and Path(local_src).is_file():
                shutil.copy2(local_src, tmp)
                tmp.replace(dest)
                return dest
            if resp.get("base64"):
                tmp.write_bytes(base64.b64decode(str(resp["base64"])))
                tmp.replace(dest)
                return dest
            for url in (str(resp.get("url") or ""), str(item.get("url") or "")):
                if not url.startswith(("http://", "https://")):
                    continue
                if _host_is_private(urlsplit(url).hostname or ""):
                    continue
                try:
                    with self.client_factory() as c, c.stream("GET", url, timeout=300, follow_redirects=False) as r:
                        if r.status_code != 200:
                            continue
                        with tmp.open("wb") as fh:
                            for chunk in r.iter_bytes():
                                fh.write(chunk)
                    tmp.replace(dest)
                    return dest
                except (httpx.HTTPError, OSError) as e:
                    log.warning("按需下载附件链接失败：%s", e)
                    tmp.unlink(missing_ok=True)
            hint = str(item.get("local_hint") or "")
            if hint and Path(hint).is_file():
                shutil.copy2(hint, tmp)
                tmp.replace(dest)
                return dest
        except (OSError, ValueError) as e:
            log.warning("保存按需下载附件失败：%s", e)
            tmp.unlink(missing_ok=True)
        return None

    def process(self, text: str, images: list[bytes] | None = None, extra: str = "") -> None:
        """extra：程序展开的东西（聊天记录），附在这一轮后面交给她；不算主人说的话。"""
        s = self.get_settings()
        images = images or []
        if not text and not images:
            return
        verdict = self.usage.take(max(0, int(s.qq_daily_limit)))
        if verdict == "quiet":
            return
        if verdict == "tell":
            self.send_private(s.qq_owner, LIMIT_REPLY.format(n=s.qq_daily_limit))
            return
        self.busy = True
        try:
            self.typing(s.qq_owner)
            try:
                answer = self.reply_fn(text, images, extra) if extra else self.reply_fn(text, images)
            except Exception as e:
                log.exception("QQ 消息交给 AI 时出错")
                answer = ERROR_REPLY.format(e=str(e)[:200])
            if answer:
                self.deliver(answer, allow_tasks=True)
        finally:
            self.busy = False

    def deliver(self, answer: str, force_decide: bool = False, allow_tasks: bool = False) -> bool:
        """把 AI 的回复按 QQ 的回复方式发给主人：记下跟进、[不回]、分条、表情包……返回是不是真发了东西。"""
        s = self.get_settings()
        if s.qq_followups:
            from awy import clock, proactive
            answer, todos = proactive.extract_todos(answer, clock.now())
            if self.proactive is not None:
                self.proactive.add_todos(todos)
        tasks: list[str] = []
        if qqtools.helper_on(s):
            # 交给助手的事程序拿走、不发给主人；只在回主人的话里认（主动找你、转告助手结果时不认，免得她自己没完没了地派活）
            answer, tasks = qqtools.extract_tasks(answer)
            if not allow_tasks:
                tasks = []
        try:
            actions = qqtools.plan_reply(answer, s, self.stickers, force_decide=force_decide)
        except Exception as e:  # noqa: BLE001  表情包 / 图片读不了：至少把字发出去
            log.warning("回复里的表情包 / 图片没处理好：%s", e)
            actions = [{"msg": [qqtools.text_segment(answer)]}] if answer.strip() else []
        for i, act in enumerate(actions):
            if i > 0:   # 分条：像真人一样停一会儿，期间显示「正在输入」
                self.typing(s.qq_owner)
                words = sum(len(seg["data"].get("text", "")) for seg in act.get("msg", []))
                self.pause(min(4.0, 0.8 + words / 15))
            if act.get("poke"):
                self._try("friend_poke", {"user_id": int(s.qq_owner)})
            elif act.get("msg"):
                self.send_segments(s.qq_owner, act["msg"])
        if tasks and self.on_helper_task is not None:
            self.on_helper_task(tasks[0])   # 一次只交一件
        return bool(actions) or bool(tasks)

    def typing(self, user: str) -> None:
        """让主人手机上显示「对方正在输入…」。失败了也没关系。"""
        try:
            self.call("set_input_status", {"user_id": int(user), "event_type": 1}, timeout=5)
        except (httpx.HTTPError, RuntimeError, ValueError):
            pass

    def _try(self, action: str, params: dict) -> None:
        try:
            self.call(action, params)
        except (httpx.HTTPError, RuntimeError, ValueError) as e:
            self.last_error = str(e)[:200]

    # -- 发：调 NapCat 的 HTTP 接口 --
    def call(self, action: str, params: dict, timeout: float | None = None) -> dict:
        s = self.get_settings()
        if not is_local_url(s.qq_api_url):
            raise RuntimeError(t("NapCat 地址只能是本机（127.0.0.1）"))
        secret = self.token()
        if not secret:
            raise RuntimeError(t("还没设置访问密码"))
        with self.client_factory() as c:
            r = c.post(s.qq_api_url.rstrip("/") + "/" + action, json=params,
                       headers={"Authorization": f"Bearer {secret}"},
                       **({"timeout": timeout} if timeout else {}))
        if r.status_code in (401, 403):
            raise RuntimeError(t("NapCat 不认这个访问密码"))
        if r.status_code != 200:
            raise RuntimeError(t("NapCat 返回错误 {code}", code=r.status_code))
        data = r.json()
        if not isinstance(data, dict) or data.get("status") == "failed" or data.get("retcode", 0) not in (0, 1):
            raise RuntimeError(t("NapCat 没有执行：{msg}", msg=str((data or {}).get("message") or (data or {}).get("wording") or data)[:200]))
        return data.get("data") or {}

    def send_private(self, user: str, text: str) -> None:
        """按纯文字消息段发（不解析 CQ 码），长的分几条。"""
        self.send_segments(user, [qqtools.text_segment(text)])

    def send_private_file(self, user: str, f: Path) -> None:
        """发一份本机文件给主人（走 NapCat upload_private_file；user_id 必须是字符串）。"""
        self.call("upload_private_file", {"user_id": str(user), "file": str(f.resolve()), "name": f.name}, timeout=300)

    def send_segments(self, user: str, segments: list[dict]) -> None:
        """发一条消息。文字段太长的拆成几条；图片段原样发。"""
        msgs: list[list[dict]] = []
        for seg in segments:
            if seg["type"] == "text":
                msgs.extend([qqtools.text_segment(part)] for part in chunks(seg["data"]["text"]))
            else:
                msgs.append([seg])
        try:
            for m in msgs:
                self.call("send_private_msg", {"user_id": int(user), "message": m})
            self.last_error = ""
        except (httpx.HTTPError, RuntimeError, ValueError) as e:
            self.last_error = str(e)[:200]
            log.warning("QQ 发消息失败：%s", self.last_error)

    def test(self) -> dict:
        """「测试连接」：问 NapCat 登录的是谁，再给主人发一句。返回 {nickname, user_id}；出错抛 RuntimeError。"""
        s = self.get_settings()
        if not is_qq_id(s.qq_owner):
            raise RuntimeError(t("先填主人的 QQ 号"))
        try:
            info = self.call("get_login_info", {})
        except httpx.HTTPError:
            raise RuntimeError(t("连不上 NapCat：确认它开着，并且 HTTP 服务器的地址填对了")) from None
        me = str(info.get("user_id", ""))
        if me and me == s.qq_owner:
            raise RuntimeError(t("NapCat 登录的就是主人这个号：请用小号登录 NapCat，主人填你的大号"))
        self.self_id = me or self.self_id
        try:
            self.call("send_private_msg", {"user_id": int(s.qq_owner),
                                           "message": [{"type": "text", "data": {"text": t("连上了。以后在这里也能找我聊天。")}}]})
        except httpx.HTTPError:
            raise RuntimeError(t("连不上 NapCat：确认它开着，并且 HTTP 服务器的地址填对了")) from None
        return {"user_id": me, "nickname": str(info.get("nickname", ""))[:40]}

    def status(self) -> dict:
        s = self.get_settings()
        u = self.usage.today()
        return {"selfId": self.self_id, "receiving": bool(self.last_event) and time.time() - self.last_event < HEARTBEAT_STALE,
                "lastEventAgo": int(time.time() - self.last_event) if self.last_event else None,
                "lastError": self.last_error, "repliesToday": u.get("replies", 0), "limit": s.qq_daily_limit,
                "queued": len(self._pending)}
