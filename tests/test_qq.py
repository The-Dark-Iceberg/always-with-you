"""QQ 私人 Bot（决定 0015）和模型列表刷新。NapCat 用 httpx 的假传输层代替，不连真的 QQ。"""

import json

import httpx
import pytest
from starlette.testclient import TestClient

from awy import chat, deepseek_api, qq, vault
from awy.config import Settings

OWNER, BOT, OTHER = "20001", "20002", "20003"
TOKEN = "test-qq-token"


class FakeNapCat:
    """记下发出去的每个动作；get_login_info 返回小号。"""

    def __init__(self, self_id=BOT, status=200):
        self.calls, self.self_id, self.status = [], self_id, status

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        self.calls.append((request.url.path.strip("/"), body, request.headers.get("authorization")))
        if self.status != 200:
            return httpx.Response(self.status, json={})
        if request.url.path.endswith("get_login_info"):
            return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {"user_id": int(self.self_id), "nickname": "小号"}})
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {"message_id": 1}})

    def sent_texts(self):
        return [b["message"][0]["data"]["text"] for a, b, _ in self.calls if a == "send_private_msg"]


@pytest.fixture
def setup(data_dir):
    s = Settings(qq_owner=OWNER, qq_token_protected=vault.protect(TOKEN), qq_daily_limit=100)
    nap = FakeNapCat()
    replies = []

    def reply(text, images=None):
        replies.append(text)
        return "收到：" + text
    bridge = qq.QQBridge(lambda: s, reply, client_factory=lambda: httpx.Client(transport=httpx.MockTransport(nap.handler)))
    return s, bridge, nap, replies


def post(bridge, ev, secret=TOKEN, host="127.0.0.1"):
    body = json.dumps(ev).encode()
    headers = {"Content-Type": "application/json"}
    if secret is not None:
        headers["X-Signature"] = qq.sign(secret, body)
    return TestClient(bridge.app, client=(host, 40000)).post("/onebot", content=body, headers=headers)


def private(user, text, self_id=BOT):
    return {"post_type": "message", "message_type": "private", "sub_type": "friend", "self_id": int(self_id),
            "user_id": int(user), "message": [{"type": "text", "data": {"text": text}}]}


# ---- 小工具 --------------------------------------------------------------------------------
def test_only_local_napcat_url():
    for ok in ("http://127.0.0.1:3000", "http://localhost:3000/", "http://[::1]:3000"):
        assert qq.is_local_url(ok), ok
    for bad in ("http://192.168.1.5:3000", "https://127.0.0.1:3000", "http://evil.example", "http://u:p@127.0.0.1:3000",
                "ftp://127.0.0.1", "http://127.0.0.1.evil.example", ""):
        assert not qq.is_local_url(bad), bad


def test_message_text_and_chunks():
    ev = {"message": [{"type": "reply", "data": {"id": "1"}}, {"type": "text", "data": {"text": "看看 "}},
                      {"type": "image", "data": {"url": "x"}}, {"type": "face", "data": {"id": "1"}}]}
    assert qq.message_text(ev) == "看看 [图片][表情]"
    assert qq.message_text({"message": "[CQ:reply,id=1]你好&#91;不是码&#93;[CQ:image,file=a.jpg]"}) == "你好[不是码][图片]"
    parts = qq.chunks("第一段\n" + "字" * 5000 + "\n结尾", 3000)
    assert all(len(x) <= 3000 for x in parts) and "".join(parts).replace("\n", "") == ("第一段" + "字" * 5000 + "结尾")


# ---- 收：签名、只听本机、只认主人 -------------------------------------------------------------
def test_receiver_checks_signature_and_local(setup):
    s, bridge, nap, _ = setup
    assert post(bridge, private(OWNER, "hi"), secret=None).status_code == 401
    assert post(bridge, private(OWNER, "hi"), secret="wrong").status_code == 401
    assert post(bridge, private(OWNER, "hi"), host="192.168.1.9").status_code == 403
    assert post(bridge, private(OWNER, "hi")).status_code == 204 and len(bridge._pending) == 1
    s.qq_token_protected = ""                                           # 没设密码：一律拒收
    assert post(bridge, private(OWNER, "hi"), secret="").status_code == 401


def test_only_owner_private_messages_are_queued(setup, data_dir):
    s, bridge, nap, _ = setup
    group = {**private(OWNER, "群里的话"), "message_type": "group", "group_id": 123}
    for ev in (group, private(OTHER, "陌生人"), private(BOT, "自己发的"), {"post_type": "meta_event", "self_id": int(BOT)}):
        assert post(bridge, ev).status_code == 204
    assert len(bridge._pending) == 0 and bridge.dropped == 3 and bridge.self_id == BOT
    assert not list((data_dir / "chats").glob("*.jsonl"))              # 群消息、陌生人的话都没存
    s.qq_owner = ""                                                     # 没填主人：谁的都不回
    post(bridge, private(OWNER, "hi"))
    assert len(bridge._pending) == 0


# ---- 处理和发：纯文字消息段、每天上限 -------------------------------------------------------------
def test_reply_is_sent_as_plain_text_segment(setup):
    s, bridge, nap, replies = setup
    bridge.process("**加粗** [CQ:at,qq=all]")
    path, body, auth = [c for c in nap.calls if c[0] == "send_private_msg"][-1]
    assert path == "send_private_msg" and auth == f"Bearer {TOKEN}" and body["user_id"] == int(OWNER)
    assert body["message"] == [{"type": "text", "data": {"text": "收到：**加粗** [CQ:at,qq=all]"}}]   # 符号原样，CQ 码不会被执行
    assert replies == ["**加粗** [CQ:at,qq=all]"]


def test_daily_limit(setup):
    s, bridge, nap, replies = setup
    s.qq_daily_limit = 1
    for text in ("一", "二", "三"):
        bridge.process(text)
    assert replies == ["一"]                                            # 只交给 AI 一次
    texts = nap.sent_texts()
    assert texts[0] == "收到：一" and "次数用完了" in texts[1] and len(texts) == 2   # 用完只说一次
    assert bridge.status()["repliesToday"] == 1


def test_napcat_errors_are_reported_not_raised(setup):
    s, bridge, nap, _ = setup
    nap.status = 401
    bridge.process("hi")
    assert "访问密码" in bridge.last_error
    s.qq_api_url = "http://10.0.0.5:3000"                               # 改成别的机器：不发密码
    with pytest.raises(RuntimeError):
        bridge.call("get_login_info", {})


def test_connection_test(setup):
    s, bridge, nap, _ = setup
    assert bridge.test() == {"user_id": BOT, "nickname": "小号"}
    assert nap.calls[-1][0] == "send_private_msg"
    nap.self_id = OWNER                                                 # NapCat 登的就是主人：提醒用小号
    with pytest.raises(RuntimeError, match="小号"):
        bridge.test()


# ---- 和「陪我聊聊」是同一段对话 --------------------------------------------------------------------
def test_qq_chat_is_recorded_with_via(store, data_dir, monkeypatch):
    from awy.ops import ReadOps
    s = Settings()
    svc = chat.ChatService(ReadOps(store, s), s)

    class Brain:
        name = "deepseek"

        def reply(self, text, history, images=None):
            yield {"type": "delta", "text": "好呀"}
    monkeypatch.setattr(svc, "_brain", lambda brain_id=None: Brain())
    assert svc.reply_text("在吗", via="qq") == "好呀"
    items = chat.load_page()["items"]
    assert [(i["role"], i.get("via")) for i in items] == [("me", "qq"), ("ai", "qq")]


# ---- 界面接口 ------------------------------------------------------------------------------------
@pytest.fixture
def api(monkeypatch):
    import awy.core as core_mod
    monkeypatch.setattr(core_mod.ServerThread, "start", lambda self: None)
    from awy.core import Core
    from awy.webapi import WebApi
    core = Core()
    c = TestClient(WebApi(core, "k", 48994).app, base_url="http://127.0.0.1:48994")
    c.headers.update({"X-AWY-Token": "k"})
    yield core, c
    core.store.close()


def test_qq_api_settings_and_token(api):
    core, c = api
    assert c.post("/api/qq/enable", json={"enabled": True}).status_code == 400        # 没有访问密码不让打开
    assert c.post("/api/qq", json={"owner": "abc"}).status_code == 400
    assert c.post("/api/qq", json={"apiUrl": "http://192.168.1.2:3000"}).status_code == 400
    assert c.post("/api/qq", json={"dailyLimit": -1}).status_code == 400
    r = c.post("/api/qq", json={"owner": OWNER, "brain": "antigravity", "dailyLimit": 5}).json()
    assert r["owner"] == OWNER and r["brain"] == "antigravity" and r["dailyLimit"] == 5 and not r["hasToken"]
    tok = c.post("/api/qq/token", json={"new": True}).json()["token"]
    assert len(tok) >= 24 and core.qq.token() == tok
    assert c.post("/api/qq/token", json={}).json()["token"] == tok                     # 再拿一次还是同一个
    assert "qq_token" not in json.dumps(c.get("/api/settings").json())                  # 普通设置接口里没有密码
    assert c.post("/api/qq/enable", json={"enabled": True}).json()["enabled"] is True


# ---- 模型列表：官方换了模型也能跟上 -----------------------------------------------------------------
def test_deepseek_models_refresh_and_state(data_dir):
    def handler(request):
        assert request.url.path == "/models" and request.headers["authorization"] == "Bearer k"
        return httpx.Response(200, json={"object": "list", "data": [
            {"id": "deepseek-flash", "name": "DeepSeek-V4.1-Flash", "input_modalities": ["text", "image"]},
            {"id": "deepseek-v4-pro", "name": "DeepSeek-V4-Pro", "input_modalities": ["text"]},
            {"id": "bad id!", "name": "x"}]})
    assert deepseek_api.model_state("deepseek-chat") == "unknown"
    models = deepseek_api.fetch_models("https://api.deepseek.com", "k", httpx.Client(transport=httpx.MockTransport(handler)))
    assert [m["id"] for m in models] == ["deepseek-flash", "deepseek-v4-pro"]
    assert deepseek_api.model_state("deepseek-flash") == "ok"
    assert deepseek_api.model_state("deepseek-chat") == "legacy"
    assert deepseek_api.model_state("deepseek-v3") == "missing"
    assert deepseek_api.vision_model("deepseek-v4-pro", "fallback") == "deepseek-flash"   # 选的不能看图：换能看图的
    assert deepseek_api.request_extras("deepseek-flash") == {"thinking": {"type": "disabled"}}
    assert deepseek_api.request_extras("deepseek-chat") == {}


def test_antigravity_skips_missing_model(data_dir):
    s = Settings(antigravity_model="gemini-3.8-flash-medium")
    brain = chat.AcpBrain.__new__(chat.AcpBrain)
    brain.settings, brain.session, brain._model_applied = s, "s1", "gemini-4-hydrogen-low"
    brain._available = ["gemini-4-hydrogen-low", "gemini-4-neon-low"]
    called = []
    brain._request = lambda *a, **k: called.append(a) or {"result": {}}
    brain._apply_model()
    assert called == []                                                 # 已下架的不硬切
    s.antigravity_model = "gemini-4-neon-low"
    brain._apply_model()
    assert called and called[0][0] == "session/set_model" and brain._model_applied == "gemini-4-neon-low"
    (chat.paths.agent_workdir("antigravity") / "models.json").write_text(
        json.dumps([{"modelId": "gemini-4-neon-low", "name": "Neon"}]), encoding="utf-8")
    assert chat.agy_model_state("gemini-4-neon-low") == "ok" and chat.agy_model_state("gemini-3.8-flash-medium") == "missing"
    brains = {b["id"]: b for b in chat.detect_brains(Settings(antigravity_model="gemini-3.8-flash-medium"))}
    if brains["antigravity"]["canChat"]:                                 # 这台电脑装了 agy 才有列表
        assert brains["antigravity"]["modelState"] == "missing"
