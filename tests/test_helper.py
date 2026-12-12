"""干活的助手（决定 0020，试验）：聊天的她写 [交给助手:…]，单独的 Antigravity 会话去做（全部放行），
做完程序转告她、图片直接发；会话满了换新的并删掉旧的。这里用假的 agy，不花额度、不碰真实的 ~/.gemini。"""

import json
from pathlib import Path
import queue
import time

import httpx

from awy import chat, qq, qqtools, vault, worker
from awy.config import Settings

OWNER, BOT = "20001", "20002"
EXEC = {"kind": "execute", "title": "python gen.py --prompt x", "name": "run_command"}


# ---- 审批 ----------------------------------------------------------------------------------
def test_permission_full_allows_everything():
    assert chat.permission_for(EXEC) == (False, "kind=execute")
    assert chat.permission_for(EXEC, full=True) == (True, "full")
    assert chat.permission_for({"kind": "delete", "title": "rm x"}, full=True)[0] is True


def _permission_answer(brain):
    sent = []
    brain._send = sent.append
    brain._handle({"id": 7, "method": "session/request_permission", "params": {
        "toolCall": EXEC, "options": [{"optionId": "a", "kind": "allow_once"}, {"optionId": "r", "kind": "reject_once"}]}}, None)
    return sent[0]["result"]["outcome"]["optionId"]


def test_chat_session_never_full_but_helper_follows_switch():
    s = Settings(chat_brain="antigravity", qq_full_access=True)
    assert _permission_answer(chat.AcpBrain("agy", s)) == "r"         # 聊天的会话：开关开着也不放行
    helper = worker._make_acp(lambda: s, "agy")
    assert _permission_answer(helper) == "a"
    s.qq_full_access = False                                          # 中途关掉：马上拒绝
    assert _permission_answer(helper) == "r"
    assert helper.workdir.name == "antigravity-worker"
    assert "汇报" in (helper.workdir / "AGENTS.md").read_text(encoding="utf-8")


# ---- 她这边 ----------------------------------------------------------------------------------
def _settings(**kw):
    return Settings(qq_enabled=True, qq_self_decide=True, qq_owner=OWNER, chat_brain="deepseek", **kw)


def test_extract_tasks_and_guide():
    rest, tasks = qqtools.extract_tasks("好，我让助手去画～[分条][交给助手:用夜景画风画一张傍晚海边，竖图，2MP]")
    assert tasks == ["用夜景画风画一张傍晚海边，竖图，2MP"] and "交给助手" not in rest
    assert "[交给助手:任务]" not in qqtools.guide(_settings(), [])
    g = qqtools.guide(_settings(qq_full_access=True), [])               # 聊天用 DeepSeek 也行：助手自己用 agy
    assert "[交给助手:任务]" in g and "[QQ·助手]" in g


class Nap:
    def __init__(self):
        self.calls = []

    def handler(self, request):
        body = json.loads(request.content or b"{}")
        self.calls.append((request.url.path.strip("/"), body))
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {}})

    def texts(self):
        return [seg["data"].get("text") for a, b in self.calls if a == "send_private_msg" for seg in b["message"]]


def _bridge(s):
    nap = Nap()
    s.qq_token_protected = vault.protect("t")
    b = qq.QQBridge(lambda: s, lambda text, images=None: "", client_factory=lambda: httpx.Client(transport=httpx.MockTransport(nap.handler)))
    b.pause = lambda secs: None
    b.self_id = BOT
    return b, nap


def test_deliver_hands_task_without_sending_it():
    s = _settings(qq_full_access=True)
    b, nap = _bridge(s)
    got = []
    b.on_helper_task = got.append
    assert b.deliver("好，我让助手去画[交给助手:画一张猫，2MP]", allow_tasks=True)
    assert got == ["画一张猫，2MP"]
    assert nap.texts() == ["好，我让助手去画"]                          # 任务不发给主人
    b.deliver("[交给助手:再画一张]")                                     # 主动找你 / 转告结果时：不认新任务
    assert got == ["画一张猫，2MP"]
    s.qq_full_access = False
    b.deliver("[交给助手:画狗]", allow_tasks=True)                       # 助手关着：当普通文字
    assert got == ["画一张猫，2MP"] and "[交给助手:画狗]" in nap.texts()[-1]


def test_local_image_only_when_helper_on(tmp_path):
    img = tmp_path / "成图.png"
    img.write_bytes(b"\x89PNG fake")
    book = qqtools.StickerBook(lambda: _settings())
    off = qqtools.plan_reply(f"[本机图片:{img}]", _settings(), book)
    assert off[0]["msg"][0]["type"] == "text"
    assert qqtools.plan_reply(f"[本机图片:{img}]", _settings(qq_full_access=True), book)[0]["msg"][0]["type"] == "image"
    bad = qqtools.plan_reply(f"[本机图片:{tmp_path / 'a.txt'}]", _settings(qq_full_access=True), book)
    assert "没发出去" in bad[0]["msg"][0]["data"]["text"]
    assert qqtools.local_image("相对路径.png") is None


# ---- 助手 ----------------------------------------------------------------------------------
def test_parse_report():
    r = worker.parse_report("开始画了\n[汇报] 用夜景画风画好了，种子 123\n[本机图片:D:\\out\\a_成图.png]\n[完成]")
    assert r["done"] and r["ok"] and r["images"] == ["D:\\out\\a_成图.png"] and r["summary"] == "用夜景画风画好了，种子 123"
    r = worker.parse_report("[汇报] ComfyUI 没开\n[没做成:ComfyUI 没开着]")
    assert r["done"] and not r["ok"] and r["reason"] == "ComfyUI 没开着"
    assert not worker.parse_report("好的，我先读一下技能说明")["done"]


class FakeProc:
    def __init__(self):
        self.dead = False

    def poll(self):
        return 0 if self.dead else None

    def wait(self, t=None):
        return 0


class FakeAcp:
    """按剧本回话：每次 prompt 取一段 (这一轮里说的, 这一轮之后才说的)。"""

    def __init__(self, workdir, script):
        self.workdir = workdir
        self.script = list(script)
        self.q = queue.Queue()
        self.session = None
        self.proc = None
        self.tasks = self.used = 0
        self.last_seen = time.time()
        self.prompts, self.made = [], []

    def new_session(self):
        self.proc = FakeProc()
        self.session = f"0000000{len(self.made)}-0000-0000-0000-000000000000"
        self.made.append(self.session)
        self.tasks = self.used = 0
        conv = chat.AGY_CLI_DIR / "conversations"
        conv.mkdir(parents=True, exist_ok=True)
        (conv / f"{self.session}.db").write_bytes(b"xx" + str(self.workdir).encode("utf-8"))
        (conv / f"{self.session}.db-wal").write_bytes(b"")
        (conv / f"{self.session}.db-shm").write_bytes(bytes(16))
        (chat.AGY_CLI_DIR / "brain" / self.session).mkdir(parents=True, exist_ok=True)

    def _request(self, method, params, timeout, on_event=None):
        self.prompts.append(params["prompt"][0]["text"])
        now, later = self.script.pop(0) if self.script else ("", [])
        if now:
            on_event({"type": "delta", "text": now})
        for t in later:
            self.q.put({"text": t})
        self.last_seen = time.time()
        return {"result": {}}

    def _handle(self, m, on_event):
        self.last_seen = time.time()
        if on_event:
            on_event({"type": "delta", "text": m["text"]})

    def _send(self, obj):
        pass

    def apply_model(self):
        self.applied = getattr(self, "applied", 0) + 1

    def close(self):
        if self.proc:
            self.proc.dead = True


def _worker(tmp_path, script):
    s = Settings(qq_full_access=True)
    wd = tmp_path / "data" / "agents" / "antigravity-worker"
    wd.mkdir(parents=True)
    fake = FakeAcp(wd, script)
    return s, worker.Worker(lambda: s, acp_factory=lambda: fake), fake


def test_waits_for_report_after_turn_ends(tmp_path):
    """实测的样子：这一轮只说「开始画了」，图画好以后才在这一轮之外汇报。"""
    _, w, fake = _worker(tmp_path, [("好的，开始画了", ["画好啦\n[汇报] 夜景画风，种子 42\n", "[本机图片:D:\\o\\x_成图.png]\n[完成]"])])
    r = w.run("用夜景画风画一张猫")
    assert r["ok"] and r["images"] == ["D:\\o\\x_成图.png"] and "种子 42" in r["summary"]
    assert fake.prompts[0].startswith("用夜景画风画一张猫") and "[完成]" in fake.prompts[0]


def test_nudges_when_quiet_then_gives_up(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "IDLE_NUDGE", 0.2)
    _, w, fake = _worker(tmp_path, [("在画了", []), ("", []), ("", [])])
    r = w.run("画")
    assert not r["ok"] and "没汇报" in r["reason"]
    assert fake.prompts[1:] == [worker.NUDGE, worker.NUDGE]
    assert fake.session is None                                        # 这个会话不再用，删掉了
    assert not (chat.AGY_CLI_DIR / "conversations" / f"{fake.made[0]}.db").exists()


def test_nudge_gets_report(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "IDLE_NUDGE", 0.2)
    _, w, _ = _worker(tmp_path, [("在画了", []), ("[汇报] 好了\n[完成]", [])])
    assert w.run("画")["ok"]


def test_full_session_is_replaced_and_old_one_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "MAX_TASKS_PER_SESSION", 2)
    ok = ("[汇报] 好了\n[完成]", [])
    _, w, fake = _worker(tmp_path, [ok, ok, ok])
    conv = chat.AGY_CLI_DIR / "conversations"
    mine = conv / "11111111-1111-1111-1111-111111111111.db"           # 别的会话（私聊的）：绝不能删
    conv.mkdir(parents=True, exist_ok=True)
    mine.write_bytes(str(tmp_path / "data" / "agents" / "antigravity").encode("utf-8"))
    w._cleaned = True
    for _ in range(3):
        assert w.run("画")["ok"]
    assert len(fake.made) == 2
    assert not (conv / f"{fake.made[0]}.db").exists() and not (chat.AGY_CLI_DIR / "brain" / fake.made[0]).exists()
    assert not list(conv.glob(f"{fake.made[0]}*"))                    # SQLite 的 -wal / -shm 也一起删了
    assert (conv / f"{fake.made[1]}.db").exists() and mine.exists()


def test_delete_session_only_if_it_is_the_helpers(tmp_path):
    wd = tmp_path / "data" / "agents" / "antigravity-worker"
    conv = chat.AGY_CLI_DIR / "conversations"
    conv.mkdir(parents=True)
    sid = "22222222-2222-2222-2222-222222222222"
    (conv / f"{sid}.db").write_bytes(str(tmp_path / "data" / "agents" / "antigravity").encode("utf-8"))
    assert not chat.delete_agy_session(sid, wd)                       # 私聊的会话：不认
    assert (conv / f"{sid}.db").exists()
    assert not chat.delete_agy_session("../../etc", wd)


def test_busy_rejects_second_task(tmp_path):
    _, w, _ = _worker(tmp_path, [])
    done = []
    w.busy = True
    assert w.submit("再画一张", lambda t, r: done.append(r)) == "busy"
    w.busy = False
    s2 = Settings(qq_full_access=False)
    assert worker.Worker(lambda: s2).submit("画", lambda t, r: None) == "主人没打开助手"


def test_submit_runs_in_background_and_reports(tmp_path):
    _, w, _ = _worker(tmp_path, [("[汇报] 好了\n[完成]", [])])
    w._cleaned = True
    done = []
    assert w.submit("画", lambda t, r: done.append((t, r))) == "ok"
    for _ in range(100):
        if done:
            break
        time.sleep(0.05)
    assert done and done[0][1]["ok"] and not w.busy and w.last["ok"]


# ---- 程序把结果转告她、发图 --------------------------------------------------------------------
def _core(monkeypatch):
    import awy.core as core_mod
    monkeypatch.setattr(core_mod.ServerThread, "start", lambda self: None)
    from awy.core import Core
    core = Core()
    core.settings.qq_owner = OWNER
    core.settings.qq_full_access = True
    nap = Nap()
    core.settings.qq_token_protected = vault.protect("t")
    core.qq.client_factory = lambda: httpx.Client(transport=httpx.MockTransport(nap.handler))
    core.qq.pause = lambda secs: None
    core.qq_server = object()       # 当成 QQ 在跑
    return core, nap


def test_result_goes_through_her_then_images(monkeypatch, tmp_path):
    core, nap = _core(monkeypatch)
    try:
        heard = []
        monkeypatch.setattr(core.chat, "proactive_text", lambda prompt, brain=None: heard.append(prompt) or "画好啦，你看看～")
        img = tmp_path / "a_成图.png"
        img.write_bytes(b"\x89PNG fake")
        core._helper_done("画一只猫", {"ok": True, "summary": "夜景画风，种子 7", "images": [str(img), str(tmp_path / "没有.png")]})
        assert heard[0].startswith("[QQ·助手] 助手做完了") and "种子 7" in heard[0] and "1 张图片" in heard[0] and "1 张图片找不到" in heard[0]
        sent = [b["message"] for a, b in nap.calls if a == "send_private_msg"]
        assert sent[0][0]["data"]["text"] == "画好啦，你看看～" and sent[1][0]["type"] == "image"
        heard.clear()
        core._helper_done("画狗", {"ok": False, "reason": "ComfyUI 没开着", "summary": "", "images": []})
        assert "没做成" in heard[0] and "ComfyUI 没开着" in heard[0]
        monkeypatch.setattr(core.chat, "proactive_text", lambda prompt, brain=None: "")   # 她没回上话：程序自己说一句
        core._helper_done("画狗", {"ok": False, "reason": "超时", "summary": "", "images": []})
        assert nap.texts()[-1] == "（助手没做成：超时）"
    finally:
        core.store.close()


def test_busy_task_is_told_to_her(monkeypatch):
    core, nap = _core(monkeypatch)
    try:
        heard = []
        monkeypatch.setattr(core.chat, "proactive_text", lambda prompt, brain=None: heard.append(prompt) or "助手还在忙，等下哈")
        core.worker.busy, core.worker.task = True, "画猫"
        monkeypatch.setattr(core.worker, "available", lambda: "")
        core._helper_task("画狗")
        for _ in range(100):
            if heard and nap.texts():
                break
            time.sleep(0.05)
        assert "还在做上一件事（画猫）" in heard[0] and nap.texts() == ["助手还在忙，等下哈"]
    finally:
        core.worker.busy = False
        core.store.close()


# ---- 图生图：主人发的原图另存、标编号，任务里的「图#编号」换成原图路径 ------------------------------------
def _img(fmt="PNG", size=(64, 48)):
    import io

    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", size, (10, 120, 200)).save(out, fmt)
    return out.getvalue()


def test_inbox_keeps_original_and_attaches_path(tmp_path):
    box = worker.Inbox(tmp_path / "inbox")
    png = _img()
    n1 = box.add(png)
    n2 = box.add(_img("GIF"))
    assert (n1, n2) == (1, 2) and box.add(b"not an image") is None
    assert box.path(1).read_bytes() == png                             # 原样，不缩小、不转格式
    assert box.path(2).suffix == ".png"                                # GIF 取第一帧存 PNG
    task = box.attach("用图生图把图#1 换个角色，保留姿势；出图2张也行；图#9")
    assert str(box.path(1)) in task and "图#9：找不到了" in task and "图#2" not in task.split("（程序附上")[1]
    assert box.attach("出图2张，图 3") == "出图2张，图 3"                # 没有 # 的不算


def test_inbox_prunes_old_and_too_many(tmp_path, monkeypatch):
    box = worker.Inbox(tmp_path / "inbox")
    monkeypatch.setattr(worker, "INBOX_MAX", 3)
    for _ in range(5):
        box.add(_img())
    assert [box.path(n) is not None for n in range(1, 6)] == [False, False, True, True, True]
    assert len(list((tmp_path / "inbox").glob("*.png"))) == 3
    d = json.loads((tmp_path / "inbox" / "index.json").read_text(encoding="utf-8"))
    d["items"]["3"]["ts"] = time.time() - 8 * 86400                      # 8 天前的
    (tmp_path / "inbox" / "index.json").write_text(json.dumps(d), encoding="utf-8")
    box.prune()
    assert box.path(3) is None and box.path(4) is not None


def test_qq_labels_images_only_when_helper_on(tmp_path):
    png = _img(size=(2000, 1200))
    s = _settings(qq_full_access=True, qq_receive_images=True)
    nap = Nap()

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, content=png)
        return nap.handler(request)
    got = []
    s.qq_token_protected = vault.protect("t")
    b = qq.QQBridge(lambda: s, lambda text, images=None: got.append((text, images)) or "",
                    client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    b.pause = lambda secs: None
    b.self_id = BOT
    b.inbox = worker.Inbox(tmp_path / "inbox")
    msg = {"post_type": "message", "message_type": "private", "user_id": int(OWNER), "self_id": int(BOT), "message_id": 1,
           "message": [{"type": "text", "data": {"text": "换成 claude"}},
                       {"type": "image", "data": {"url": "https://multimedia.nt.qq.com.cn/download?x=1", "sub_type": 0}}]}
    b.start()
    try:
        b.handle(msg)
        for _ in range(100):
            if got:
                break
            time.sleep(0.05)
        text, images = got[0]
        assert text == "换成 claude\n[图#1]" and len(images) == 1
        assert b.inbox.path(1).read_bytes() == png                     # 存的是原图；给她看的是缩小的 JPEG
        s.qq_full_access = False
        b.handle(dict(msg, message_id=2))
        for _ in range(100):
            if len(got) > 1:
                break
            time.sleep(0.05)
        assert got[1][0] == "换成 claude" and b.inbox.path(2) is None   # 助手关着：不存原图、不标编号
    finally:
        b.stop()


def test_worker_prompt_gets_image_path(tmp_path):
    _, w, fake = _worker(tmp_path, [("[汇报] 好了\n[完成]", [])])
    w.inbox = worker.Inbox(tmp_path / "inbox")
    w.inbox.add(_img())
    w._cleaned = True
    assert w.run("用图生图把图#1 换个角色")["ok"]
    assert str(w.inbox.path(1)) in fake.prompts[0]


# ---- /open-agent /close-agent、助手用的模型 ---------------------------------------------------------
def test_agent_commands_toggle_switch_and_skip_chat():
    s = _settings(qq_full_access=False)
    b, nap = _bridge(s)
    chat_got = []
    b._add = chat_got.append
    b.set_helper = lambda on: setattr(s, "qq_full_access", on)
    msg = lambda text, mid: {"post_type": "message", "message_type": "private", "user_id": int(OWNER), "self_id": int(BOT),
                             "message_id": mid, "message": [{"type": "text", "data": {"text": text}}]}
    b.handle(msg("/open-agent", 1))
    assert s.qq_full_access and nap.texts()[-1] == qq.AGENT_ON_REPLY
    b.handle(msg("／关闭助手", 2))
    assert not s.qq_full_access and nap.texts()[-1] == qq.AGENT_OFF_REPLY
    b.handle(msg("/Open-Agent", 3))
    assert s.qq_full_access
    b.handle(msg("/open-agent 顺便画个猫", 4))                          # 后面带了别的话：不是指令，交给聊天
    assert chat_got and chat_got[-1]["text"] == "/open-agent 顺便画个猫"
    other = dict(msg("/close-agent", 5), user_id=30003)                 # 别人发的：不认
    b.handle(other)
    assert s.qq_full_access


def test_helper_model_choice(tmp_path):
    s = Settings(qq_full_access=True, antigravity_model="gemini-4-hydrogen-low", qq_helper_model="gemini-4-neon-low")
    acp = worker._make_acp(lambda: s, "agy")
    sent = []
    acp._request = lambda method, params, timeout, on_event=None: sent.append(params["modelId"]) or {"result": {}}
    acp.session, acp._available, acp._model_applied = "x", ["gemini-4-neon-low", "gemini-4-hydrogen-low"], "gemini-4-hydrogen-low"
    acp.apply_model()
    assert sent == ["gemini-4-neon-low"]                               # 设置里选的（用户选了 Neon Low）
    acp.apply_model()
    assert sent == ["gemini-4-neon-low"]                               # 已经是了：不再切
    s.qq_helper_model = "gemini-9-gone"                                # agy 没有这个：退回聊天用的
    acp.apply_model()
    assert sent[-1] == "gemini-4-hydrogen-low"


def test_api_helper_model(monkeypatch):
    from starlette.testclient import TestClient

    from awy.webapi import WebApi
    core, _ = _core(monkeypatch)
    core.qq_server = None
    try:
        c = TestClient(WebApi(core, "k", 48996).app, base_url="http://127.0.0.1:48996")
        c.headers.update({"X-AWY-Token": "k"})
        st = c.post("/api/qq", json={"helperModel": "gemini-4-neon-medium"}).json()
        assert st["tools"]["helperModel"] == "gemini-4-neon-medium" and core.settings.qq_helper_model == "gemini-4-neon-medium"
        assert c.post("/api/qq", json={"helperModel": "a b; rm"}).status_code == 400
        assert Settings().qq_helper_model == ""                         # 出厂：和聊天用同一个
    finally:
        core.store.close()


def test_helper_model_empty_means_chat_model():
    s = Settings(qq_full_access=True, antigravity_model="gemini-4-hydrogen-low")
    acp = worker._make_acp(lambda: s, "agy")
    sent = []
    acp._request = lambda method, params, timeout, on_event=None: sent.append(params["modelId"]) or {"result": {}}
    acp.session, acp._available, acp._model_applied = "x", ["gemini-4-neon-low", "gemini-4-hydrogen-low"], "gemini-4-neon-low"
    acp.apply_model()
    assert sent == ["gemini-4-hydrogen-low"]


def test_agy_skills_list_goes_into_her_guide(tmp_path):
    folder = tmp_path / "my-skills"
    for name, head in (("paint-a", "---\nname: paint-a\ndescription: 画油画风格的图。触发词：油画\n---\n"),
                       ("notes", "没有前言的说明")):
        (folder / name).mkdir(parents=True)
        (folder / name / "SKILL.md").write_text(head, encoding="utf-8")
    (folder / "not-a-skill").mkdir()
    worker.AGY_SKILLS_CONFIG.write_text(json.dumps({"entries": [{"path": str(folder)}]}), encoding="utf-8")
    worker._skills_cache.update(at=0.0, list=[])
    assert worker.agy_skills() == [("notes", ""), ("paint-a", "画油画风格的图")]
    g = qqtools.guide(_settings(qq_full_access=True), [])
    assert "助手装好的技能：notes；paint-a（画油画风格的图）" in g
    worker._skills_cache.update(at=0.0, list=[])
    worker.AGY_SKILLS_CONFIG.write_text("坏了", encoding="utf-8")
    assert worker.agy_skills() == [] and "助手装好的技能" not in qqtools.guide(_settings(qq_full_access=True), [])


def test_no_personal_skill_names_in_code():
    """决定 0021：代码里不写任何人自己的技能与个人预设（用户的技能只该出现在本机设置和技能文件夹里）。"""
    import awy
    src = Path(awy.__file__).parent
    s = Settings()
    assert s.qq_draw_presets == [] and s.qq_helper_model == ""
    bad = ("krea_gen", "Comfy-Desktop", "agent-knowledge-base")
    hits = [(f.name, w) for f in src.rglob("*.py") for w in bad if w in f.read_text(encoding="utf-8")]
    assert hits == []


# ---- 私聊文件 / 视频 / 语音按需下载与本机文件回传（0.4.7）---------------------------------------------
def test_private_attachments_lazy_register_quote_and_fetch(tmp_path):
    """收到文件/视频/语音时只登记不下载；引用时附编号；交给助手时才按需下载（语音优先转 mp3、拒绝内网 URL）。"""
    src_pdf = tmp_path / "napcat_cache_report.pdf"
    src_pdf.write_bytes(b"%PDF-1.4 hello")
    src_mp3 = tmp_path / "napcat_voice.mp3"
    src_mp3.write_bytes(b"ID3mp3data")
    calls = []

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, content=b"MP4VIDEO")
        action = request.url.path.strip("/")
        body = json.loads(request.content or b"{}")
        calls.append((action, body))
        if action == "get_file" and body.get("file_id") == "fid-pdf":
            return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {
                "file": str(src_pdf), "file_name": "方案.pdf", "file_size": str(src_pdf.stat().st_size)}})
        if action == "get_file" and body.get("file") == "vid-token":
            return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {
                "url": "https://cdn.example.com/v.mp4", "file_name": "clip.mp4"}})
        if action == "get_record":
            return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {
                "file": str(src_mp3), "file_name": "voice.mp3"}})
        if action == "get_msg" and str(body.get("message_id")) == "777":
            return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {
                "message": [{"type": "file", "data": {"file": "旧文档.docx", "file_id": "fid-old", "file_size": "512"}}]}})
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {}})

    s = _settings(qq_full_access=True, qq_receive_images=True)
    s.qq_token_protected = vault.protect("t")
    got = []
    b = qq.QQBridge(lambda: s, lambda text, images=None: got.append(text) or "",
                    client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    b.pause = lambda secs: None
    b.self_id = BOT
    box = worker.Inbox(tmp_path / "inbox")
    box.fetcher = b.fetch_attachment
    b.inbox = box

    # 1. 发文件、视频、语音：只登记元数据，不调 get_file / get_record
    ev1 = {"post_type": "message", "message_type": "private", "user_id": int(OWNER), "self_id": int(BOT), "message_id": 101,
           "message": [{"type": "file", "data": {"file": "方案.pdf", "file_id": "fid-pdf", "file_size": "2048"}},
                       {"type": "video", "data": {"file": "vid-token", "file_size": "1048576"}},
                       {"type": "record", "data": {"file": "ptt-token"}}]}
    b.start()
    try:
        b.handle(ev1)
        for _ in range(100):
            if got:
                break
            time.sleep(0.05)
        assert "[文件#1: 方案.pdf (2KB)]" in got[0] and "[视频#2 (1.0MB)]" in got[0] and "[语音#3]" in got[0]
        assert not [a for a, _ in calls if a in ("get_file", "get_record")]   # 按需下载：还没交给助手，一次都没下
        assert box.path(1) is None and box.path(2) is None and box.path(3) is None

        # 2. 引用已登记消息 + 引用重启前的旧消息（走 get_msg 补登记）
        ev2 = {"post_type": "message", "message_type": "private", "user_id": int(OWNER), "self_id": int(BOT), "message_id": 102,
               "message": [{"type": "reply", "data": {"id": "101"}}, {"type": "text", "data": {"text": "让助手分析一下"}}]}
        b.handle(ev2)
        for _ in range(100):
            if len(got) >= 2:
                break
            time.sleep(0.05)
        assert "（引用了：文件#1（方案.pdf）、视频#2、语音#3）" in got[1]

        ev3 = {"post_type": "message", "message_type": "private", "user_id": int(OWNER), "self_id": int(BOT), "message_id": 103,
               "message": [{"type": "reply", "data": {"id": "777"}}, {"type": "text", "data": {"text": "看看这个旧文件"}}]}
        b.handle(ev3)
        for _ in range(100):
            if len(got) >= 3:
                break
            time.sleep(0.05)
        assert "（引用了：文件#4（旧文档.docx））" in got[2]

        # 3. 助手关着时：不登记、不标编号
        s.qq_full_access = False
        ev4 = {"post_type": "message", "message_type": "private", "user_id": int(OWNER), "self_id": int(BOT), "message_id": 104,
               "message": [{"type": "file", "data": {"file": "关着.pdf", "file_id": "fid-off"}}]}
        b.handle(ev4)
        for _ in range(100):
            if len(got) >= 4:
                break
            time.sleep(0.05)
        assert got[3] == "[文件]"
    finally:
        b.stop()

    # 4. 交给助手时触发按需下载，再次引用直接命中本机缓存不再重下
    attached = box.attach("请总结文件#1，看看视频#2，听一下语音#3")
    assert box.path(1).read_bytes() == b"%PDF-1.4 hello" and box.path(1).suffix == ".pdf"
    assert box.path(2).read_bytes() == b"MP4VIDEO" and box.path(2).suffix == ".mp4"
    assert box.path(3).read_bytes() == b"ID3mp3data" and box.path(3).suffix == ".mp3"
    assert str(box.path(1)) in attached and "原文件名：方案.pdf" in attached and str(box.path(2)) in attached and str(box.path(3)) in attached
    before_calls = len(calls)
    box.attach("再看一次文件#1")
    assert len(calls) == before_calls                                      # 已缓存，不重复下载
    assert any(a == "get_record" and body.get("out_format") == "mp3" for a, body in calls)

    # 5. 内网 URL 不下载（防 SSRF）
    n_bad = box.register("file", name="x.txt", url="http://127.0.0.1:47821/secret")
    assert "下载失败" in box.attach(f"读文件#{n_bad}")


def test_helper_sends_back_local_files(monkeypatch, tmp_path):
    """助手汇报 [本机文件:路径] 时，程序通过 upload_private_file（user_id 字符串）发回主人。"""
    doc = tmp_path / "整理结果.pdf"
    doc.write_bytes(b"%PDF-1.4 result")
    rep = worker.parse_report(f"[汇报] 整理好了\n[本机文件:{doc}]\n[完成]")
    assert rep["ok"] and rep["files"] == [str(doc)] and rep["summary"] == "整理好了"
    assert qqtools.local_file(str(doc)) == doc and qqtools.local_file("相对路径.pdf") is None

    core, nap = _core(monkeypatch)
    try:
        heard = []
        monkeypatch.setattr(core.chat, "proactive_text", lambda prompt, brain=None: heard.append(prompt) or "文件发你啦～")
        core._helper_done("把文档转成 PDF 发我", {
            "ok": True, "summary": "转好了", "images": [], "files": [str(doc), str(tmp_path / "不存在.pdf")]})
        assert "1 份文件程序会" in heard[0] and "1 份文件找不到" in heard[0]
        uploads = [b for a, b in nap.calls if a == "upload_private_file"]
        assert len(uploads) == 1
        assert uploads[0]["user_id"] == OWNER and isinstance(uploads[0]["user_id"], str)
        assert uploads[0]["file"] == str(doc.resolve()) and uploads[0]["name"] == "整理结果.pdf"
    finally:
        core.store.close()


def test_worker_restarts_and_retries_on_401(tmp_path):
    """助手常驻 agy acp 遇 401 UNAUTHENTICATED 自动退掉旧进程重开并重试一次，且不重复下载附件。"""
    _, w, fake = _worker(tmp_path, [
        ("⚠ UNAUTHENTICATED (code 401): Request had invalid authentication credentials.", []),
        ("[汇报] 重试后做好了\n[完成]", []),
    ])
    rep = w.run("帮我查一下")
    assert rep["ok"] and rep["summary"] == "重试后做好了"
    assert len(fake.made) == 2 and len(fake.prompts) == 2
