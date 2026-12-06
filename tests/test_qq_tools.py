"""QQ 私人 Bot 的回复方式和小工具（2026-12-05）：等主人说完、不回 / 分条、表情包、发图、戳一戳、收图片。"""

import io
import json
import time

import httpx
import pytest
from PIL import Image
from starlette.testclient import TestClient

from awy import qq, qqtools, vault
from awy.config import Settings

OWNER, BOT = "20001", "20002"
TOKEN = "test-qq-token"


def png(color=(255, 0, 0), size=(40, 40)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


class Nap:
    def __init__(self):
        self.calls = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":   # 图床
            if "multimedia.nt.qq.com.cn" in str(request.url):
                return httpx.Response(200, content=png())
            return httpx.Response(404)
        body = json.loads(request.content or b"{}")
        self.calls.append((request.url.path.strip("/"), body))
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {}})

    def sent(self):
        return [b["message"] for a, b in self.calls if a == "send_private_msg"]

    def actions(self):
        return [a for a, _ in self.calls]


@pytest.fixture
def env(data_dir, tmp_path):
    s = Settings(qq_enabled=True, qq_owner=OWNER, qq_token_protected=vault.protect(TOKEN))
    nap = Nap()
    got = []
    answer = {"text": "好呀"}

    def reply(text, images=None):
        got.append((text, len(images or [])))
        return answer["text"]
    b = qq.QQBridge(lambda: s, reply, client_factory=lambda: httpx.Client(transport=httpx.MockTransport(nap.handler)))
    b.pause = lambda secs: None
    b.self_id = BOT
    return s, b, nap, got, answer


def ev_msg(text="", mid=1, image_url=None, user=OWNER):
    msg = [{"type": "text", "data": {"text": text}}] if text else []
    if image_url:
        msg.append({"type": "image", "data": {"url": image_url, "sub_type": 0}})
    return {"post_type": "message", "message_type": "private", "user_id": int(user), "self_id": int(BOT),
            "message_id": mid, "message": msg}


def notice(**kw):
    return {"post_type": "notice", "user_id": int(OWNER), "self_id": int(BOT), **kw}


# ---- 回复 → 动作 ---------------------------------------------------------------------------
def test_no_reply_and_split(env):
    s, b, *_ = env
    assert qqtools.plan_reply("[不回]", s, b.stickers) == []
    assert qqtools.plan_reply("  [不回]。 ", s, b.stickers) == []
    acts = qqtools.plan_reply("在呢[分条]刚才在发呆[分条]你呢？", s, b.stickers)
    assert [a["msg"][0]["data"]["text"] for a in acts] == ["在呢", "刚才在发呆", "你呢？"]
    many = qqtools.plan_reply("[分条]".join(str(i) for i in range(8)), s, b.stickers)
    assert len(many) == qqtools.MAX_PARTS and "7" in many[-1]["msg"][0]["data"]["text"]
    s.qq_self_decide = False                                          # 关掉：标记当普通文字
    assert qqtools.plan_reply("[不回]", s, b.stickers)[0]["msg"][0]["data"]["text"] == "[不回]"


def test_disabled_tools_stay_text_and_poke(env):
    s, b, *_ = env
    acts = qqtools.plan_reply("戳你[戳一戳]", s, b.stickers)
    assert acts == [{"msg": [qqtools.text_segment("戳你[戳一戳]")]}]
    s.qq_poke = True
    assert qqtools.plan_reply("戳你[戳一戳]", s, b.stickers) == [{"msg": [qqtools.text_segment("戳你")]}, {"poke": True}]


def test_stickers_organize_and_pick(env, tmp_path):
    s, b, *_ = env
    d = tmp_path / "stickers"
    d.mkdir()
    for i in range(55):
        (d / f"{i:02d}.png").write_bytes(png((i, 0, 0)))
    s.qq_sticker_dir, s.qq_stickers = str(d), True
    book = b.stickers
    assert len(book.entries()) == qqtools.MAX_STICKERS and book.total_in_folder() == 55
    assert book.categories() == [] and qqtools.guide(s, book.categories()).count("表情包") == 1   # 没整理过：提示里没有分类
    seen = []

    count = [0]

    def describe(jpegs, cats):
        seen.append((len(jpegs), list(cats)))
        assert all(j[:2] == b"\xff\xd8" for j in jpegs)
        out = []
        for _ in jpegs:
            count[0] += 1
            n = count[0]
            out.append({"name": "狗头" if n == 1 else f"图{n}", "category": "开心" if n % 2 else "委屈"})
        return out
    book.organize(describe)
    assert book.progress == {"running": False, "done": 50, "total": 50, "error": ""}
    assert len(seen) == 10 and all(k == 5 for k, _ in seen)              # 一次看 5 张：50 张只问 10 次
    assert seen[0][1] == [] and set(seen[1][1]) == {"开心", "委屈"}      # 后面的会参考已有分类
    assert qqtools.parse_describe('好的：[{"name": "a", "category": "b"}, 3]') == [{"name": "a", "category": "b"}, {}]
    assert qqtools.parse_describe("看不懂") == []
    assert set(book.categories()) == {"开心", "委屈"}
    g = qqtools.guide(s, book.categories())
    assert "开心" in g and "委屈" in g and "狗头" not in g               # 提示里只放分类，不放名字
    f = book.pick("开心 狗头")
    assert f and f.name == "00.png"
    acts = qqtools.plan_reply("哈哈[表情包:开心 狗头]", s, book)
    assert acts[0]["msg"][0]["data"]["text"] == "哈哈" and acts[1]["msg"][0]["type"] == "image"
    assert acts[1]["msg"][0]["data"]["sub_type"] == 1
    assert book.pick("完全对不上的词") is None
    assert qqtools.plan_reply("[表情包:完全对不上]", s, book) == []      # 找不到就不发，也不发标记
    (d / "00.png").write_bytes(png((9, 9, 9)))                         # 换了图：要重新整理
    assert next(e for e in book.entries() if e["file"] == "00.png")["category"] == ""
    book.set("00.png", "新名字", "生气")
    assert "生气" in book.categories()
    with pytest.raises(ValueError):
        book.set("../secret.png", "x", "y")


def test_find_image_stays_in_folder(env, tmp_path):
    s, b, *_ = env
    d = tmp_path / "pics"
    (d / "sub").mkdir(parents=True)
    (d / "猫咪睡觉.png").write_bytes(png())
    (d / "sub" / "昨天的截图.jpg").write_bytes(png())
    (tmp_path / "外面的截图.png").write_bytes(png())
    assert qqtools.find_image(str(d), "猫咪").name == "猫咪睡觉.png"
    assert qqtools.find_image(str(d), "昨天截图").name == "昨天的截图.jpg"
    assert qqtools.find_image(str(d), "外面") is None
    assert qqtools.find_image("", "猫咪") is None
    s.qq_send_images, s.qq_image_dir = True, str(d)
    acts = qqtools.plan_reply("给你[发图:猫咪]", s, b.stickers)
    assert acts[1]["msg"][0]["type"] == "image" and acts[1]["msg"][0]["data"]["file"].startswith("base64://")


def test_guide_follows_switches(env):
    s, *_ = env
    g = qqtools.guide(s, ["开心"])
    assert "[不回]" in g and "[分条]" in g and "表情包:" not in g and "[戳一戳]" not in g
    s.qq_stickers, s.qq_poke, s.qq_self_decide = True, True, False
    g = qqtools.guide(s, ["开心"])
    assert "[不回]" not in g and "开心" in g and "[戳一戳]" in g
    s.qq_enabled = False
    assert qqtools.guide(s, ["开心"]) == ""


# ---- 等主人说完 -----------------------------------------------------------------------------
def wait(cond, secs=5):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_waits_until_owner_finishes(env, monkeypatch):
    s, b, nap, got, answer = env
    monkeypatch.setattr(qq, "QUIET_SECONDS", 0.4)
    b.start()
    try:
        b.handle(ev_msg("我跟你说", mid=1))
        time.sleep(0.2)
        b.handle(ev_msg("今天", mid=2))
        b.handle(notice(notice_type="notify", sub_type="input_status", event_type=1))   # 还在打字
        time.sleep(0.6)
        assert got == []                                                # 打字中：不回
        b.handle(ev_msg("发错了", mid=3))
        b.handle(notice(notice_type="friend_recall", message_id=3))      # 撤回的不算
        b.handle(ev_msg("好累", mid=4))
        assert wait(lambda: got)
        assert got == [("我跟你说\n今天\n好累", 0)]
        assert wait(lambda: nap.sent())
        assert nap.sent()[0] == [qqtools.text_segment("好呀")]
        assert "set_input_status" in nap.actions()                     # 回之前显示「正在输入」
    finally:
        b.stop()


def test_cap_and_no_reply(env, monkeypatch):
    s, b, nap, got, answer = env
    monkeypatch.setattr(qq, "QUIET_SECONDS", 5)
    monkeypatch.setattr(qq, "MAX_WAIT_SECONDS", 0.5)                   # 一直有新消息也不会无限等
    answer["text"] = "[不回]"
    b.start()
    try:
        for i in range(4):
            b.handle(ev_msg(f"嗯{i}", mid=i))
            time.sleep(0.15)
        assert wait(lambda: got)
        time.sleep(0.2)
        assert nap.sent() == []                                         # 她决定不回：什么都不发
    finally:
        b.stop()


def test_poke_and_images(env, monkeypatch):
    s, b, nap, got, answer = env
    monkeypatch.setattr(qq, "QUIET_SECONDS", 0.2)
    b.start()
    try:
        b.handle(notice(notice_type="notify", sub_type="poke", target_id=int(BOT)))   # 没开戳一戳：不理
        time.sleep(0.4)
        assert got == []
        s.qq_poke = True
        b.handle(notice(notice_type="notify", sub_type="poke", target_id=int(BOT), group_id=123456789))   # 在群里戳她：私聊不回
        time.sleep(0.4)
        assert got == []
        b.handle(notice(notice_type="notify", sub_type="poke", target_id=int(BOT)))
        assert wait(lambda: got) and got[-1] == (qq.POKE_TEXT, 0)
        b.handle(ev_msg("看", mid=7, image_url="https://multimedia.nt.qq.com.cn/download?x=1"))
        b.handle(ev_msg("", mid=8, image_url="https://evil.example.com/a.png"))
        assert wait(lambda: len(got) == 2)
        assert got[-1] == ("看\n[有一张图片没收到]", 1)                 # 腾讯图床的收下，别的地址不去下
        s.qq_receive_images = False
        b.handle(ev_msg("再看", mid=9, image_url="https://multimedia.nt.qq.com.cn/download?x=2"))
        assert wait(lambda: len(got) == 3) and got[-1] == ("再看[图片]", 0)
    finally:
        b.stop()


def test_split_reply_sends_several_with_typing(env):
    s, b, nap, got, answer = env
    pauses = []
    b.pause = pauses.append
    answer["text"] = "第一句[分条]第二句话长一点"
    b.process("在吗")
    assert [m[0]["data"]["text"] for m in nap.sent()] == ["第一句", "第二句话长一点"]
    assert len(pauses) == 1 and 0.8 <= pauses[0] <= 4
    assert nap.actions().count("set_input_status") == 2


# ---- 聊天：QQ 来的标上 [QQ]，系统提示带上回复方式 -------------------------------------------------------
def test_chat_marks_qq_and_adds_guide(store, data_dir, monkeypatch):
    from awy import chat
    from awy.mcp_servers import ReadOps
    s = Settings(qq_enabled=True)
    svc = chat.ChatService(ReadOps(store, s), s)
    svc.extra_guide = lambda: qqtools.guide(s, [])
    seen = {}

    class Fake:
        name = "deepseek"

        def reply(self, text, history, images):
            seen["text"] = text
            yield {"type": "delta", "text": "[不回]"}
    monkeypatch.setattr(svc, "_brain", lambda brain_id=None: Fake())
    assert svc.reply_text("在吗", via="qq") == "[不回]"
    assert seen["text"] == "[QQ] 在吗"
    assert chat.load_page()["items"][0]["text"] == "在吗"               # 记录里存的是原话
    assert "[不回]" in chat.deepseek_system_prompt(ReadOps(store, s), svc.extra_guide())


# ---- 界面接口 --------------------------------------------------------------------------------
@pytest.fixture
def api(monkeypatch):
    import awy.core as core_mod
    monkeypatch.setattr(core_mod.ServerThread, "start", lambda self: None)
    from awy.core import Core
    from awy.webapi import WebApi
    core = Core()
    w = WebApi(core, "k", 48996)
    c = TestClient(w.app, base_url="http://127.0.0.1:48996")
    c.headers.update({"X-AWY-Token": "k"})
    yield core, w, c
    core.store.close()


def test_tools_api(api, tmp_path):
    core, w, c = api
    st = c.post("/api/qq", json={"poke": True, "stickers": True, "selfDecide": False}).json()
    assert st["tools"]["poke"] and st["tools"]["stickers"] and not st["tools"]["selfDecide"] and st["tools"]["receiveImages"]
    d = tmp_path / "st"
    d.mkdir()
    (d / "a.png").write_bytes(png())
    w.pick_folder = lambda: str(d)
    assert c.post("/api/qq/folder/stickers").json()["tools"]["stickerDir"] == str(d)
    assert c.post("/api/qq/folder/nope").status_code == 404
    r = c.get("/api/qq/stickers").json()
    assert r["entries"] == [{"file": "a.png", "name": "", "category": ""}] and r["max"] == 50
    assert c.get("/api/qq/stickers/img/a.png").headers["content-type"] == "image/png"
    assert c.get("/api/qq/stickers/img/..%2Fsecret.png").status_code == 404
    r = c.post("/api/qq/stickers/edit", json={"file": "a.png", "name": "狗头", "category": "开心"}).json()
    assert r["categories"] == ["开心"]
    assert c.post("/api/qq/stickers/edit", json={"file": "b.png"}).status_code == 404
    assert c.post("/api/qq/folder/stickers", json={"clear": True}).json()["tools"]["stickerDir"] == ""
