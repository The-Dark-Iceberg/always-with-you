"""本程序在后台管 NapCat（决定 0015 补充）。不跑真的 NapCat：用一段 Python 脚本假装 index.js。"""

import json
import sys
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from awy import config, napcat, vault
from awy.config import Settings

TOKEN = "test-qq-token"

FAKE = r'''
import os, sys, time
sys.stdout.reconfigure(encoding="utf-8")   # 真的 NapCat（node）输出 UTF-8
print("\x1b[32m[NapCat] [WebUi] WebUi User Panel Url: http://127.0.0.1:6099/webui?token=secret123\x1b[0m", flush=True)
print("args:", " ".join(sys.argv[1:]), flush=True)
mode = os.environ.get("FAKE_MODE", "run")
if mode == "crash":
    print("出错了 token=secret123", flush=True)
    print("[NapCat] [WebUi] WebUi Token: secret123", flush=True)
    sys.exit(3)
cache = os.path.join("napcat", "cache")
os.makedirs(cache, exist_ok=True)
with open(os.path.join(cache, "qrcode.png"), "wb") as f:
    f.write(b"\x89PNG fake")
print("请扫描下面的二维码", flush=True)
time.sleep(60)
'''


def make_root(base: Path, accounts=()) -> Path:
    root = base / "NapCat.Shell"
    (root / "napcat" / "config").mkdir(parents=True)
    (root / "node.exe").write_bytes(b"")
    (root / "index.js").write_text(FAKE, encoding="utf-8")
    (root / "napcat" / "napcat.mjs").write_text("", encoding="utf-8")
    for a in accounts:
        (root / "napcat" / "config" / f"napcat_{a}.json").write_text("{}", encoding="utf-8")
    return root


def test_find_root(tmp_path):
    root = make_root(tmp_path)
    assert napcat.find_root(root) == root
    assert napcat.find_root(tmp_path) == root            # 选了上一层也认
    assert napcat.find_root(tmp_path / "nope") is None
    assert napcat.find_root("") is None
    (root / "node.exe").unlink()
    assert napcat.find_root(root) is None


def test_write_config_keeps_user_entries(tmp_path):
    root = make_root(tmp_path, accounts=["20002"])
    cfg = root / "napcat" / "config"
    (cfg / "onebot11_20002.json").write_text(json.dumps({"musicSignUrl": "x", "network": {
        "httpServers": [{"name": "mine", "port": 3005}, {"name": "old", "port": 3000}],
        "websocketServers": [{"name": "ws"}]}}), encoding="utf-8")
    (cfg / "webui.json").write_text(json.dumps({"host": "::", "port": 6099, "token": "napcat"}), encoding="utf-8")
    napcat.write_config(root, TOKEN, "http://127.0.0.1:3000", 47825)
    napcat.write_config(root, TOKEN, "http://127.0.0.1:3000", 47825)   # 写两次也只有一份
    for name in ("onebot11.json", "onebot11_20002.json"):
        d = json.loads((cfg / name).read_text(encoding="utf-8"))
        servers, clients = d["network"]["httpServers"], d["network"]["httpClients"]
        ours = [x for x in servers if x["name"] == napcat.SERVER_NAME]
        assert len(ours) == 1 and ours[0]["host"] == "127.0.0.1" and ours[0]["token"] == TOKEN and ours[0]["port"] == 3000
        assert [x["url"] for x in clients] == ["http://127.0.0.1:47825/onebot"] and clients[0]["token"] == TOKEN
        assert clients[0]["messagePostFormat"] == "array" and not clients[0]["reportSelfMessage"]
        assert "old" not in [x["name"] for x in servers]                 # 占着同一个端口的旧项去掉
    d = json.loads((cfg / "onebot11_20002.json").read_text(encoding="utf-8"))
    assert "mine" in [x["name"] for x in d["network"]["httpServers"]] and d["musicSignUrl"] == "x"
    assert d["network"]["websocketServers"] == [{"name": "ws"}]
    w = json.loads((cfg / "webui.json").read_text(encoding="utf-8"))
    assert w["host"] == "127.0.0.1" and w["token"] not in ("", "napcat") and len(w["token"]) >= 16
    assert napcat.known_accounts(root) == ["20002"]


class Login:
    def __init__(self, uid=""):
        self.uid = uid

    def __call__(self):
        if not self.uid:
            raise RuntimeError("连不上")
        return {"user_id": int(self.uid)}


def runner(root, login, logged=None, self_id=""):
    s = Settings(qq_napcat_dir=str(root), qq_self_id=self_id)
    r = napcat.NapCatRunner(lambda: s, lambda: TOKEN, login, (logged if logged is not None else []).append)
    r.command = lambda root_, quick: [sys.executable, "-I", str(root_ / "index.js")] + (["-q", quick] if quick else [])
    return r


def wait(cond, secs=10):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


def test_runner_scan_login_stop(tmp_path, monkeypatch):
    root = make_root(tmp_path, accounts=["20002"])
    login, logged = Login(), []
    r = runner(root, login, logged, self_id="20002")
    r.start()
    try:
        assert r.running
        assert wait(lambda: r.phase() == "scan")                         # 二维码出来了
        assert r.webui_url == "http://127.0.0.1:6099/webui?token=secret123"
        assert any("-q 20002" in ln for ln in r.lines)                   # 登录过的号用快速登录
        assert r.qr_file() and r.status()["qr"]
        assert json.loads((root / "napcat" / "config" / "onebot11_20002.json").read_text(encoding="utf-8"))["network"]["httpClients"]
        login.uid = "20002"
        r._last_check = 0
        assert r.phase() == "online" and logged == ["20002"] and r.qr_file() is None
        st = r.status()
        assert st["napcatSelfId"] == "20002" and st["webui"] and not st["logTail"]
    finally:
        r.stop()
    assert r.phase() == "off" and not r.running


def test_runner_reports_crash_without_token(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    monkeypatch.setenv("FAKE_MODE", "crash")
    r = runner(root, Login())
    r.start()
    assert wait(lambda: r.phase() == "exited")
    assert wait(lambda: any("出错了" in ln for ln in r.lines))
    st = r.status()
    assert st["exitCode"] == 3 and any("出错了" in ln for ln in st["logTail"])
    assert "secret123" not in json.dumps(st)                             # 日志里的管理页密码不给界面
    r.stop()


def test_runner_uses_napcat_already_running(tmp_path):
    root = make_root(tmp_path)
    r = runner(root, Login("20002"))
    r.start()
    assert r.proc is None and r.phase() == "external" and r.status()["napcatSelfId"] == "20002"
    r.stop()
    assert r.phase() == "off"


def test_runner_errors(tmp_path):
    r = runner(tmp_path / "nope", Login())
    with pytest.raises(napcat.NapCatError):
        r.start()
    root = make_root(tmp_path)
    s = Settings(qq_napcat_dir=str(root))
    r2 = napcat.NapCatRunner(lambda: s, lambda: "", Login(), lambda u: None)
    with pytest.raises(napcat.NapCatError):                              # 没有访问密码
        r2.start()


# ---- 界面接口 --------------------------------------------------------------------------------
@pytest.fixture
def api(monkeypatch):
    import awy.core as core_mod
    monkeypatch.setattr(core_mod.ServerThread, "start", lambda self: None)
    from awy.core import Core
    from awy.webapi import WebApi
    core = Core()
    w = WebApi(core, "k", 48995)
    c = TestClient(w.app, base_url="http://127.0.0.1:48995")
    c.headers.update({"X-AWY-Token": "k"})
    yield core, w, c
    core.napcat.stop()
    core.store.close()


def test_napcat_api(api, tmp_path):
    core, w, c = api
    root = make_root(tmp_path / "pick")
    assert c.post("/api/qq/napcat/pick").status_code == 400                       # 网页模式没有选文件夹
    w.pick_folder = lambda: str(tmp_path / "pick")
    st = c.post("/api/qq/napcat/pick").json()
    assert st["napcat"]["dir"] == str(root) and st["napcat"]["found"] and st["napcat"]["phase"] == "off"
    (tmp_path / "empty").mkdir()
    w.pick_folder = lambda: str(tmp_path / "empty")
    assert c.post("/api/qq/napcat/pick").status_code == 400
    assert c.post("/api/qq/napcat/start").status_code == 400                      # Bot 还没打开
    assert c.get("/api/qq/napcat/qr.png").status_code == 404
    assert c.post("/api/qq/napcat/webui").status_code == 400
    assert c.post("/api/qq/napcat/nope").status_code == 404
    assert c.post("/api/qq/napcat/pick", json={"clear": True}).json()["napcat"]["dir"] == ""


def test_core_starts_and_stops_napcat_with_bot(api, tmp_path, monkeypatch):
    core, w, c = api
    root = make_root(tmp_path)
    core.update_settings(qq_napcat_dir=str(root), qq_token_protected=vault.protect(TOKEN), accepted_terms=config.TERMS_VERSION)
    core.napcat.command = lambda root_, quick: [sys.executable, "-I", str(root_ / "index.js")]
    core.napcat.login_info = Login()
    core.set_qq_enabled(True)
    try:
        assert core.napcat.running
        assert wait(lambda: core.qq_status()["napcat"]["phase"] == "scan")
        assert c.get("/api/qq/napcat/qr.png").content == b"\x89PNG fake"
    finally:
        core.set_qq_enabled(False)
    assert not core.napcat.running and core.qq_status()["napcat"]["phase"] == "off"
