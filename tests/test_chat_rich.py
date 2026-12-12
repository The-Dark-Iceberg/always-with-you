"""聊天的格式显示（ui/js/md.js）和发图片（chat.py / webapi.py）。"""

import base64
import contextlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from awy import chat

MD_JS = Path(__file__).resolve().parents[1] / "ui" / "js" / "md.js"
JPEG = b"\xff\xd8\xff\xe0" + b"fake-jpeg-body" * 20
DATA_URL = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode("ascii")


# ---- Markdown 显示：用 Node 跑 md.js -------------------------------------------------------------
def md(*texts: str) -> list[str]:
    code = ("globalThis.window = globalThis;" + MD_JS.read_text(encoding="utf-8") +
            ";process.stdout.write(JSON.stringify(JSON.parse(process.argv[1]).map(function (s) { return MD.render(s); })));")
    r = subprocess.run(["node", "-e", code, json.dumps(texts)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


need_node = pytest.mark.skipif(shutil.which("node") is None, reason="没装 Node，跳过")


@need_node
def test_markdown_blocks():
    h, lst, code, tbl, quote = md("## 标题\n正文 **加粗** *斜体* ~~划掉~~ `x<y`",
                                  "- 一\n  - 一点一\n- 二\n\n1. 甲\n2. 乙\n- [x] 做完了",
                                  "```python\nprint('<b>')\n```",
                                  "| 名字 | 数量 |\n|:--|--:|\n| 苹果 | 3 |",
                                  "> 引用一行\n> 第二行")
    assert '<p class="md-h md-h2">标题</p>' in h
    assert "<b>加粗</b>" in h and "<i>斜体</i>" in h and "<s>划掉</s>" in h and "<code>x&lt;y</code>" in h
    assert lst.count("<ul") == 3 and "<ol" in lst and lst.count("<li>") == 6 and "md-check on" in lst
    assert "<ul class=\"md-list\"><li>一<ul class=\"md-list\"><li>一点一</li></ul></li><li>二</li></ul>" in lst
    assert "print(&#39;&lt;b&gt;&#39;)" in code and "md-copy" in code and "<span>python</span>" in code
    assert "<th style=\"text-align:left\">名字</th>" in tbl and "<td style=\"text-align:right\">3</td>" in tbl
    assert quote.startswith('<blockquote class="md-quote">') and "引用一行<br>第二行" in quote


@need_node
def test_markdown_is_safe():
    """AI 回复里的 HTML 一律当文字；只认 http/https/mailto 链接；网络图片不自动加载。"""
    xss, js_link, img, ok_link, snake, unclosed = md(
        '<img src=x onerror=alert(1)><script>alert(1)</script>',
        "[点我](javascript:alert(1))",
        "![猫](https://example.com/cat.png)",
        "看 [文档](https://example.com/a_b?x=1&y=2) 和 https://example.com/c。",
        "变量 snake_case_name 不该变斜体",
        "```\n还没收完的代码 <b>")
    assert "<img" not in xss and "<script" not in xss and "&lt;script&gt;" in xss
    assert "href" not in js_link and "javascript:alert(1)" in js_link
    assert "<img" not in img and 'href="https://example.com/cat.png"' in img
    assert 'href="https://example.com/a_b?x=1&amp;y=2"' in ok_link and 'target="_blank"' in ok_link and 'rel="noopener noreferrer"' in ok_link
    assert 'href="https://example.com/c"' in ok_link and "c。</a>" not in ok_link   # 中文句号不算进网址
    assert "<i>" not in snake
    assert "<pre><code>还没收完的代码 &lt;b&gt;</code></pre>" in unclosed


# ---- 图片：校验、保存、读回 ------------------------------------------------------------------------
def test_decode_images_checks_everything():
    assert chat.decode_images(None) == [] and chat.decode_images([DATA_URL]) == [JPEG]
    bad = [
        "x",                                                       # 不是列表
        [DATA_URL] * (chat.MAX_CHAT_IMAGES + 1),                   # 太多
        ["data:image/png;base64,iVBORw0KGgo="],                    # 不是 JPEG
        ["data:image/jpeg;base64,!!!"],                            # 数据坏了
        ["data:image/jpeg;base64," + base64.b64encode(b"GIF89a").decode()],                         # 头不对
        ["data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8" + b"0" * chat.MAX_IMAGE_BYTES).decode()],  # 太大
    ]
    for items in bad:
        with pytest.raises(chat.ImageError):
            chat.decode_images(items)


def test_save_and_find_images(data_dir):
    refs = chat.save_images([JPEG, JPEG])
    assert refs[0] == refs[1] and chat.IMAGE_REF.fullmatch(refs[0])          # 同一张图只存一份
    assert chat.image_file(refs[0]).read_bytes() == JPEG
    for evil in ("../config.json", "2026-12-01/../../config.json", "2026-12-01/abc.jpg", "2026-12-01/" + "0" * 16 + ".png"):
        assert chat.image_file(evil) is None
    assert chat.image_file("2000-01-01/" + "0" * 16 + ".jpg") is None         # 格式对但文件不在


def test_history_keeps_image_refs_and_drops_bad_ones(data_dir):
    chat.append_history("me", "看这张", "deepseek", images=chat.save_images([JPEG]))
    chat.append_history("me", "", "deepseek", images=chat.save_images([JPEG]))   # 只发图不打字
    f = next((data_dir / "chats").glob("*.jsonl"))
    with f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": "2026-12-01T10:00:00+08:00", "role": "me", "text": "坏引用",
                             "images": ["../x.jpg", 3]}, ensure_ascii=False) + "\n")
    items = chat.load_page()["items"]
    assert [len(i.get("images", [])) for i in items] == [1, 1, 0]
    assert "images" not in items[2] and items[2]["text"] == "坏引用"             # 只去掉坏的图片，话还留着


def test_episode_mentions_images(data_dir):
    from datetime import datetime, timedelta
    from awy import clock
    chat.append_history("me", "这是我的猫", "deepseek", images=chat.save_images([JPEG]))
    now = clock.now()
    recs = chat.load_range(now - timedelta(minutes=5), now + timedelta(minutes=5))
    text = chat.render_chat_episode(recs, now - timedelta(minutes=5), now)
    assert "这是我的猫 （附了 1 张图片）" in text and "base64" not in text


# ---- 发给大脑 -------------------------------------------------------------------------------------
class _FakeResp:
    status_code = 200
    headers = {"content-type": "application/json"}

    def read(self):
        return json.dumps({"choices": [{"message": {"content": "看到了"}}]}).encode()


class _FakeClient:
    sent: list = []

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    @contextlib.contextmanager
    def stream(self, method, url, headers=None, json=None):
        _FakeClient.sent.append(json)
        yield _FakeResp()


def test_deepseek_sends_images_with_vision_model(monkeypatch, store):
    from awy.config import Settings
    from awy.ops import ReadOps
    monkeypatch.setattr(chat.vault, "unprotect", lambda s: "k")
    monkeypatch.setattr(chat.httpx, "Client", _FakeClient)
    _FakeClient.sent = []
    s = Settings(deepseek_api_key_protected="x")
    brain = chat.DeepSeekBrain(ReadOps(store, s), s)
    hist = [{"role": "me", "text": "昨天那张", "images": ["2026-12-01/" + "a" * 16 + ".jpg"]}, {"role": "ai", "text": "嗯"}]
    out = [e for e in brain.reply("", hist, [JPEG]) if e["type"] == "delta"]
    assert out == [{"type": "delta", "text": "看到了"}]
    body = _FakeClient.sent[0]
    assert body["model"] == "deepseek-flash"
    assert body["messages"][1]["content"] == "昨天那张\n（附了 1 张图片）"      # 以前的图只注明，不再发
    last = body["messages"][-1]["content"]
    assert last[0]["type"] == "text" and last[0]["text"].startswith("（现在时间：") and last[0]["text"].endswith(chat.IMAGE_ONLY_PROMPT)
    assert last[1]["image_url"]["url"] == DATA_URL
    assert body["thinking"] == {"type": "disabled"}                           # 新模型默认开着深度思考：聊天关掉
    list(brain.reply("你好", [], None))                                        # 不带图：纯文字
    assert _FakeClient.sent[1]["model"] == s.deepseek_model and _FakeClient.sent[1]["messages"][-1]["content"].endswith("你好")
    s.deepseek_model = "deepseek-chat"                                         # 旧名字：不发 thinking 参数（它本来就不思考）
    list(brain.reply("你好", [], None))
    assert "thinking" not in _FakeClient.sent[2]


def _acp(monkeypatch, images_ok):
    from awy.config import Settings
    brain = chat.AcpBrain.__new__(chat.AcpBrain)
    brain.settings, brain.ops, brain.session, brain._ctx_at = Settings(), None, "s1", 1e18
    brain.images_ok = images_ok
    brain._turns, brain._available = 0, []
    brain.extra_guide, brain._guide_sent = (lambda: ""), ""
    import threading
    brain._lock = threading.Lock()
    sent = []
    monkeypatch.setattr(brain, "_ensure_session", lambda: None)
    monkeypatch.setattr(brain, "_apply_model", lambda: None)
    monkeypatch.setattr(brain, "_request", lambda method, params, timeout, on_event=None: sent.append(params) or {"result": {}})
    return brain, sent


def test_antigravity_image_blocks(monkeypatch):
    brain, sent = _acp(monkeypatch, True)
    assert not [e for e in brain.reply("看看", [], [JPEG]) if e["type"] == "error"]
    text, img = sent[0]["prompt"]
    assert text["type"] == "text" and text["text"].startswith("（现在时间：") and text["text"].endswith("看看")
    assert img == {"type": "image", "mimeType": "image/jpeg", "data": base64.b64encode(JPEG).decode()}


def test_antigravity_without_image_support_says_so(monkeypatch):
    brain, sent = _acp(monkeypatch, False)
    evs = list(brain.reply("看看", [], [JPEG]))
    assert sent == [] and evs[-1]["type"] == "error" and "不收图片" in evs[-1]["text"]


def test_antigravity_restarts_and_retries_on_401(monkeypatch):
    """常驻 agy acp 吐出 401 UNAUTHENTICATED 时自动杀旧进程重开并静默重试一次，且不漏出 401 文本。"""
    err_401 = (
        "⚠ UNAUTHENTICATED (code 401): Request had invalid authentication credentials. "
        "Expected OAuth 2 access token, login cookie or other valid authentication credential."
    )
    assert chat.is_acp_auth_error(err_401)
    assert not chat.is_acp_auth_error(f"你发的报错意思是凭证过期：{err_401}")
    assert chat.is_acp_auth_error("UNAUTHENTICATED (code 401)", from_rpc=True)

    brain, _ = _acp(monkeypatch, True)
    restarts = []
    calls = []
    brain._restart_proc = lambda: restarts.append(1) or setattr(brain, "session", None)
    brain._ensure_session = lambda: setattr(brain, "session", f"s{len(restarts) + 1}")

    def req(method, params, timeout, on_event=None):
        calls.append(params["sessionId"])
        if len(calls) == 1:
            on_event({"type": "delta", "text": "⚠ UNAUTHENTICATED "})
            on_event({"type": "delta", "text": "(code 401): Request had invalid authentication credentials."})
            return {"result": {}}
        on_event({"type": "delta", "text": "恢复正常啦"})
        return {"result": {}}

    brain._request = req
    evs = list(brain.reply("在吗", [], None))
    deltas = "".join(e["text"] for e in evs if e["type"] == "delta")
    assert deltas == "恢复正常啦" and len(restarts) == 1 and calls == ["s1", "s2"]

    # 正常回复就算以 ⚠ 开头也不误判重试
    calls2 = []
    brain._request = lambda method, params, timeout, on_event=None: (
        calls2.append(1) or on_event({"type": "delta", "text": "⚠ 注意保暖哦"}) or {"result": {}}
    )
    evs2 = list(brain.reply("提醒我", [], None))
    assert "".join(e["text"] for e in evs2 if e["type"] == "delta") == "⚠ 注意保暖哦" and len(calls2) == 1

    # oneshot 遇到 401 同样自动重启重试一次
    restarts_one = []
    one_calls = []
    brain.workdir = chat.paths.agent_workdir("antigravity")
    brain.proc = type("P", (), {"poll": lambda self: None})()
    brain._start = lambda: setattr(brain, "proc", type("P", (), {"poll": lambda self: None})())
    brain._restart_proc = lambda: restarts_one.append(1) or setattr(brain, "proc", None)

    def req_one(method, params, timeout, on_event=None):
        if method == "session/new":
            return {"result": {"sessionId": f"o{len(restarts_one) + 1}", "models": {}}}
        one_calls.append(params["sessionId"])
        on_event({"type": "delta", "text": err_401 if len(one_calls) == 1 else "起名成功"})
        return {"result": {}}

    brain._request = req_one
    assert brain.oneshot("起名", []) == "起名成功" and len(restarts_one) == 1 and one_calls == ["o1", "o2"]


def test_antigravity_idle_timeout_reaps_proc():
    """agy acp 闲置超时后自动结束进程并清空会话，但正在忙碌时不会误杀。"""
    import time
    from awy.config import Settings

    class _FakeProc:
        def __init__(self):
            self.terminated = False
            self.pid = None

        def poll(self):
            return 0 if self.terminated else None

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

    brain = chat.AcpBrain("agy", Settings(), idle_timeout=0.05)
    fake = _FakeProc()
    brain.proc = fake
    brain.session = "s-idle"
    brain.sessions = {"g1": {"sid": "sg1", "turns": 1}}

    # 忙碌中触发闲置检测：不杀进程
    brain._busy_count = 1
    brain._last_used = time.monotonic() - 10.0
    brain._on_idle_timeout()
    assert brain.proc is fake and not fake.terminated and brain.session == "s-idle"

    # 恢复空闲并等待超时自动回收
    brain._busy_count = 0
    brain._touch()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and not fake.terminated:
        time.sleep(0.02)
    assert fake.terminated and brain.proc is None and brain.session is None and brain.sessions == {}
    brain.close()


# ---- 界面接口 -------------------------------------------------------------------------------------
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
    core.store.close()


def test_api_rejects_bad_images_before_saving(api, data_dir):
    core, w, c = api
    r = c.post("/api/chat", json={"text": "hi", "images": ["data:image/png;base64,AAAA"]})
    assert r.status_code == 400 and "JPEG" in r.json()["error"]
    assert not list((data_dir / "chats").glob("*.jsonl"))


def test_api_refuses_images_for_brain_that_cannot_see(api, data_dir):
    core, w, c = api
    core.settings.chat_brain = "antigravity"
    w.chat._acp = type("A", (), {"images_ok": False})()
    r = c.post("/api/chat", json={"text": "hi", "images": [DATA_URL]})
    evs = [json.loads(x) for x in r.text.splitlines()]
    assert evs[0]["type"] == "error" and "看不了图片" in evs[0]["text"]
    assert not list((data_dir / "chat-images").rglob("*.jpg"))                 # 没发成就不存
    assert [b["images"] for b in c.get("/api/brains").json() if b["id"] in ("deepseek", "antigravity")] == [True, False]


def test_api_serves_saved_image_with_token_only(api):
    core, w, c = api
    ref = chat.save_images([JPEG])[0]
    r = c.get("/api/chat/image/" + ref)
    assert r.status_code == 200 and r.content == JPEG and r.headers["content-type"] == "image/jpeg"
    assert c.get("/api/chat/image/" + ref, headers={"X-AWY-Token": "wrong"}).status_code == 401
    assert c.get("/api/chat/image/2026-12-01/..%2F..%2Fconfig.json").status_code == 404
