"""替用户在后台管 NapCat（决定 0015 补充）：不用开命令行、关了程序 NapCat 也跟着关。

- 用户在设置里选一次 NapCat 文件夹（`NapCat.Shell.Windows.Node.zip` 解压出来的那个，里面有 node.exe、index.js、napcat/）。
- 启动前把「HTTP 服务器」「HTTP 客户端」和访问密码写进 NapCat 的配置（onebot11.json 和每个登录过的号的
  onebot11_<号>.json），管理页改成只听 127.0.0.1。用户不用再去管理页手动填。
- 用 node.exe 直接跑，不弹窗口；放进一个 Windows「作业对象」，本程序退出（哪怕是崩溃）NapCat 也跟着退出。
- 登录过的小号下次用快速登录（`-q 号`），失败了 NapCat 自己会改成出二维码；二维码在设置页里显示。
- NapCat 的输出只留最近 200 行在内存里（不写文件）：它会把收到的群消息也打出来，不能落盘（决定 0015：群消息不存）。
"""

from __future__ import annotations

import collections
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from awy.config import Settings
from awy.i18n import t

log = logging.getLogger(__name__)

REQUIRED = ("node.exe", "index.js", "napcat/napcat.mjs")
SERVER_NAME = "awy-http-server"     # 本程序写进 NapCat 配置的两项，按名字认（不动用户自己加的别的项）
CLIENT_NAME = "awy-http-client"
LOGIN_CHECK_EVERY = 5               # 没登录上时，每隔几秒问一次 NapCat「登录的是谁」
LOG_LINES = 200
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_TOKEN = re.compile(r"(token\s*[=:]\s*)[^\s&\"']+", re.I)   # 「token=xxx」和「WebUi Token: xxx」两种写法
_WEBUI = re.compile(r"WebUi User Panel Url:\s*(http://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?/webui\S*)", re.I)
_UIN_FILE = re.compile(r"^(?:napcat|onebot11)_([1-9]\d{4,11})\.json$")


class NapCatError(RuntimeError):
    pass


# ---- 文件夹和配置 ------------------------------------------------------------------------
def is_root(p: Path) -> bool:
    return all((p / r).is_file() for r in REQUIRED)


def find_root(folder: str | Path) -> Path | None:
    """用户选的文件夹本身，或者它下面一层（比如选了 napcat/，真正的在 napcat/NapCat.Shell/）。"""
    if not folder:
        return None
    p = Path(folder)
    if is_root(p):
        return p
    try:
        subs = sorted(x for x in p.iterdir() if x.is_dir())
    except OSError:
        return None
    return next((x for x in subs if is_root(x)), None)


def config_dir(root: Path) -> Path:
    return root / "napcat" / "config"


def known_accounts(root: Path) -> list[str]:
    """登录过的号：NapCat 每个号一份 napcat_<号>.json / onebot11_<号>.json。"""
    try:
        names = [f.name for f in config_dir(root).iterdir()]
    except OSError:
        return []
    return sorted({m.group(1) for n in names if (m := _UIN_FILE.match(n))})


def _read_json(f: Path) -> dict:
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(f: Path, data: dict) -> None:
    tmp = f.with_suffix(f.suffix + ".awy-tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, f)


def port_of(url: str) -> int:
    u = urlsplit(url)
    return u.port or (443 if u.scheme == "https" else 80)


def write_config(root: Path, token: str, api_url: str, listen_port: int) -> None:
    """把本程序要的两项写进 NapCat 的 OneBot 配置；管理页只许本机访问。NapCat 启动时才读，所以要在启动前写。"""
    cdir = config_dir(root)
    cdir.mkdir(parents=True, exist_ok=True)
    api_port = port_of(api_url)
    server = {"name": SERVER_NAME, "enable": True, "port": api_port, "host": "127.0.0.1", "enableCors": False,
              "enableWebsocket": False, "messagePostFormat": "array", "token": token, "debug": False}
    client = {"name": CLIENT_NAME, "enable": True, "url": f"http://127.0.0.1:{listen_port}/onebot",
              "messagePostFormat": "array", "reportSelfMessage": False, "token": token, "debug": False}
    targets = [cdir / "onebot11.json"] + [cdir / f"onebot11_{u}.json" for u in known_accounts(root)]
    for f in targets:
        data = _read_json(f)
        net = data.get("network") if isinstance(data.get("network"), dict) else {}
        servers = [e for e in net.get("httpServers") or [] if isinstance(e, dict)
                   and e.get("name") != SERVER_NAME and e.get("port") != api_port]   # 同端口的旧项会抢端口，去掉
        clients = [e for e in net.get("httpClients") or [] if isinstance(e, dict)
                   and e.get("name") != CLIENT_NAME and e.get("url") != client["url"]]
        net["httpServers"] = servers + [server]
        net["httpClients"] = clients + [client]
        data["network"] = net
        _write_json(f, data)
    webui = cdir / "webui.json"
    w = _read_json(webui)
    if w.get("host") not in ("127.0.0.1", "localhost", "::1"):
        w["host"] = "127.0.0.1"
    if not w.get("token") or w.get("token") == "napcat":
        w["token"] = secrets.token_urlsafe(18)
    w.setdefault("port", 6099)
    _write_json(webui, w)


def clean_line(raw: bytes) -> str:
    return _ANSI.sub("", raw.decode("utf-8", "replace")).rstrip()


# ---- 关不掉的子进程：Windows 作业对象 ------------------------------------------------------
class _Job:
    """本程序退出时（包括崩溃），系统把作业里的进程全部结束。只在 Windows 上有。"""

    def __init__(self) -> None:
        self.handle = None
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]

            class BASIC(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class EXTENDED(ctypes.Structure):
                _fields_ = [("Basic", BASIC), ("Io", IO_COUNTERS), ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
            k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            h = k32.CreateJobObjectW(None, None)
            if not h:
                raise OSError(ctypes.get_last_error())
            info = EXTENDED()
            info.Basic.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):   # 9 = 扩展限制
                k32.CloseHandle(h)
                raise OSError(ctypes.get_last_error())
            self._k32, self.handle = k32, h
        except Exception as e:  # noqa: BLE001  拿不到也能用，只是程序崩溃时 NapCat 不会跟着关
            log.warning("建不了作业对象：%s", e)

    def add(self, proc: subprocess.Popen) -> None:
        if self.handle:
            if not self._k32.AssignProcessToJobObject(self.handle, int(proc._handle)):   # type: ignore[attr-defined]
                log.warning("NapCat 进程没放进作业对象")

    def close(self) -> None:
        if self.handle:
            self._k32.CloseHandle(self.handle)
            self.handle = None


# ---- 运行 ----------------------------------------------------------------------------------
class NapCatRunner:
    """login_info() -> dict：问 NapCat 登录的是谁（QQBridge.call("get_login_info")），没登录 / 没起来就抛错。"""

    def __init__(self, get_settings: Callable[[], Settings], get_token: Callable[[], str],
                 login_info: Callable[[], dict], on_login: Callable[[str], None]) -> None:
        self.get_settings = get_settings
        self.get_token = get_token
        self.login_info = login_info
        self.on_login = on_login
        self.proc: subprocess.Popen | None = None
        self.root: Path | None = None
        self.started_at = 0.0
        self.lines: collections.deque[str] = collections.deque(maxlen=LOG_LINES)
        self.webui_url = ""
        self.self_id = ""
        self.external = False          # 不是本程序启动的 NapCat 已经在跑（比如用户自己双击了 napcat.bat）
        self.last_error = ""
        self._last_check = 0.0
        self._lock = threading.Lock()
        self._job: _Job | None = None

    # -- 状态 --
    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _check_login(self, force: bool = False) -> None:
        if self.self_id and not force:
            return
        if not force and time.time() - self._last_check < LOGIN_CHECK_EVERY:
            return
        self._last_check = time.time()
        try:
            info = self.login_info()
        except Exception:  # noqa: BLE001  没登录、还没起来
            return
        uid = str(info.get("user_id") or "")
        if uid:
            first = uid != self.self_id
            self.self_id = uid
            if first:
                self.on_login(uid)

    def qr_file(self) -> Path | None:
        """这次启动后 NapCat 存下的二维码；登录上了就不再给。"""
        if not self.root or not self.running or self.self_id:
            return None
        f = self.root / "napcat" / "cache" / "qrcode.png"
        try:
            return f if f.stat().st_mtime >= self.started_at - 1 else None
        except OSError:
            return None

    def phase(self) -> str:
        if self.external:
            return "external"
        if self.proc is None:
            return "off"
        if not self.running:
            return "exited"
        self._check_login()
        if self.self_id:
            return "online"
        if self.qr_file():
            return "scanned" if any("二维码已被扫描" in ln for ln in list(self.lines)[-30:]) else "scan"
        return "starting"

    def status(self) -> dict:
        s = self.get_settings()
        root = find_root(s.qq_napcat_dir)
        ph = self.phase()
        tail = [_TOKEN.sub(r"\1***", ln) for ln in list(self.lines)[-12:]] if ph == "exited" else []
        qr = self.qr_file()
        try:
            qr_at = int(qr.stat().st_mtime) if qr else 0
        except OSError:
            qr, qr_at = None, 0
        return {"dir": s.qq_napcat_dir, "found": bool(root), "phase": ph,
                "napcatSelfId": self.self_id if ph in ("online", "external") else "",
                "exitCode": self.proc.returncode if ph == "exited" and self.proc else None,
                "qr": bool(qr), "qrAt": qr_at,   # 二维码过期换新的：界面靠 qrAt 知道要重新取图
                "webui": bool(self.webui_url) and ph in ("online", "scan", "scanned", "starting"),
                "napcatError": self.last_error, "logTail": tail}

    # -- 启停 --
    @staticmethod
    def command(root: Path, quick: str) -> list[str]:
        args = [str(root / "node.exe"), str(root / "index.js")]
        return args + ["-q", quick] if quick else args   # 快速登录；不行的话 NapCat 自己改成出二维码

    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            s = self.get_settings()
            root = find_root(s.qq_napcat_dir)
            if not root:
                raise NapCatError(t("没找到 NapCat：请选 NapCat.Shell.Windows.Node.zip 解压出来的文件夹（里面有 node.exe）"))
            token = self.get_token()
            if not token:
                raise NapCatError(t("还没设置访问密码"))
            self.external = False
            self.self_id = ""
            self._last_check = 0.0
            try:   # 已经有一个 NapCat 在跑（端口被它占着），就不再启动第二个
                self._check_login(force=True)
            except Exception:  # noqa: BLE001
                pass
            if self.self_id:
                self.external = True
                self.last_error = ""
                return
            try:
                write_config(root, token, s.qq_api_url, s.qq_listen_port)
            except OSError as e:
                raise NapCatError(t("写不了 NapCat 的配置：{e}", e=e)) from e
            quick = s.qq_self_id if s.qq_self_id and s.qq_self_id in known_accounts(root) else ""
            args = self.command(root, quick)
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            self.lines.clear()
            self.webui_url = ""
            self.started_at = time.time()
            try:
                self.proc = subprocess.Popen(args, cwd=str(root), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                             stderr=subprocess.STDOUT, creationflags=flags)
            except OSError as e:
                self.proc = None
                raise NapCatError(t("NapCat 启动不了：{e}", e=e)) from e
            self.root = root
            self.last_error = ""
            if self._job is None:
                self._job = _Job()
            self._job.add(self.proc)
            threading.Thread(target=self._read, args=(self.proc,), name="napcat-output", daemon=True).start()
            log.info("NapCat 已在后台启动（pid %s）", self.proc.pid)

    def _read(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:
            ln = clean_line(raw)
            if not ln:
                continue
            self.lines.append(ln)
            m = _WEBUI.search(ln)
            if m:
                self.webui_url = m.group(1)
        code = proc.wait()
        if proc is self.proc:
            self.self_id = ""
            log.info("NapCat 退出了（%s）", code)

    def stop(self) -> None:
        with self._lock:
            proc, self.proc = self.proc, None
            self.external = False
            self.self_id = ""
            if proc is None or proc.poll() is not None:
                return
            try:
                if sys.platform == "win32":   # 连同它带起来的子进程一起结束
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=15)
                else:
                    proc.terminate()
                proc.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired) as e:
                log.warning("NapCat 没关干净：%s", e)
                proc.kill()
            log.info("NapCat 已关闭")
