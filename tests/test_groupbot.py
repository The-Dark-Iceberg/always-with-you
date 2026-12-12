"""QQ 群聊 Bot（决定 0017）：只管勾选的群、被 @ 或被回复才说话、每群一份记忆、单向门、跟着备份走。"""

import json
import zipfile

import httpx
import pytest
from starlette.testclient import TestClient

from awy import clock, groupbot, library, paths, qq, qqtools, vault
from awy.config import Settings

OWNER, BOT, G1, G2, ALICE = "20001", "20002", "123456789", "987654321", "30001"


class Nap:
    def __init__(self):
        self.calls = []
        self.mid = 900

    def handler(self, request):
        body = json.loads(request.content or b"{}")
        path = request.url.path.strip("/")
        self.calls.append((path, body))
        if path == "send_group_msg":
            self.mid += 1
            return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {"message_id": self.mid}})
        if path == "get_msg":   # 被引用的那条消息：一张群里的图
            return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {"message_id": body.get("message_id"), "message": [
                {"type": "image", "data": {"url": "https://multimedia.nt.qq.com.cn/quoted", "sub_type": 0}}]}})
        if path == "get_group_list":
            return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": [
                {"group_id": int(G1), "group_name": "复习群", "member_count": 40},
                {"group_id": int(G2), "group_name": "家族群", "member_count": 9}]})
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {}})

    def group_sends(self):
        return [b for p, b in self.calls if p == "send_group_msg"]


@pytest.fixture
def env(data_dir):
    s = Settings(qq_enabled=True, qq_owner=OWNER, qq_token_protected=vault.protect("t"),
                 qq_group_enabled=True, qq_groups=[G1])
    nap = Nap()
    bridge = qq.QQBridge(lambda: s, lambda text, images=None: "私聊回复",
                         client_factory=lambda: httpx.Client(transport=httpx.MockTransport(nap.handler)))
    bridge.self_id = BOT
    gb = groupbot.GroupBot(lambda: s, bridge.call, bridge.stickers)
    gb.pause = lambda x: None
    bridge.group = gb
    answers = {"text": "我在呢"}
    seen = []

    def brain(gid, full, delta, images=None):
        seen.append((gid, full, delta))
        return answers["text"]
    gb.brain = brain
    return s, bridge, gb, nap, answers, seen


def gmsg(gid, uid, text, mid, at=None, reply=None, name="小明"):
    segs = []
    if reply:
        segs.append({"type": "reply", "data": {"id": str(reply)}})
    if at:
        segs.append({"type": "at", "data": {"qq": at}})
    segs.append({"type": "text", "data": {"text": text}})
    return {"post_type": "message", "message_type": "group", "group_id": int(gid), "user_id": int(uid),
            "self_id": int(BOT), "message_id": mid, "sender": {"card": name}, "message": segs}


def test_only_ticked_groups_are_stored_and_at_or_reply_triggers(env):
    s, bridge, gb, nap, answers, seen = env
    bridge.handle(gmsg(G2, ALICE, "别的群", 1, at=BOT))
    assert bridge.dropped == 1 and not (paths.groups_dir() / G2).exists()   # 没勾的群：不存
    bridge.handle(gmsg(G1, ALICE, "大家好", 2))
    bridge.handle(gmsg(G1, ALICE, "看这个", 3, at="40000"))                  # @ 别人不算
    assert gb.q.qsize() == 0 and len(groupbot.recent(G1)) == 2
    bridge.handle(gmsg(G1, ALICE, " 你好呀", 4, at=BOT))
    job = gb.q.get_nowait()
    assert job["how"] == "@了你" and job["mid"] == "4"
    gb.respond(job)
    sent = nap.group_sends()[0]
    assert sent["group_id"] == int(G1) and sent["message"][0] == {"type": "reply", "data": {"id": "4"}}
    assert sent["message"][1] == qqtools.text_segment("我在呢")
    assert "小明(30001) @了你" in seen[0][1] and "@你" in seen[0][1] and "大家好" in seen[0][1]
    bridge.handle(gmsg(G1, "30002", "继续说", 5, reply=901, name="小红"))   # 回复她发的那条也算
    assert gb.q.get_nowait()["how"] == "回复了你"
    gb.sent.clear()                                                         # 重启后从记录里找回她发过的消息
    bridge.handle(gmsg(G1, "30002", "再说", 6, reply=901, name="小红"))
    assert gb.q.qsize() == 1
    s.qq_group_enabled = False
    bridge.handle(gmsg(G1, ALICE, "关了", 7, at=BOT))
    assert bridge.dropped == 2


def test_cooldown_limit_and_no_reply(env):
    s, bridge, gb, nap, answers, seen = env
    s.qq_group_cooldown, s.qq_group_daily_limit = 1000, 2
    job = {"gid": G1, "uid": ALICE, "name": "小明", "mid": "1", "text": "hi", "self": BOT, "how": "@了你"}
    gb.respond(job)
    gb.respond(dict(job, mid="2"))                                        # 冷却中
    assert len(nap.group_sends()) == 1
    gb.respond(dict(job, uid="30002", mid="3"))
    gb.respond(dict(job, uid="30003", mid="4"))                           # 今天的 2 次用完了
    assert len(nap.group_sends()) == 2 and gb.usage.count(G1) == 2
    s.qq_group_daily_limit = 10
    answers["text"] = "[不回]"
    gb.respond(dict(job, uid="30004", mid="5"))
    assert len(nap.group_sends()) == 2                                    # 她决定不接话


def test_system_prompt_has_no_personal_memory(env):
    s, bridge, gb, nap, answers, seen = env
    s.qq_group_persona = "你是群里的猫猫"
    groupbot.save_memory(G1, {"facts": [{"kind": "群友", "text": "小明(30001)在准备考研"}]})
    s.chat_brain = "deepseek"
    p = gb.system_prompt(G1)
    assert "你是群里的猫猫" in p and "小明(30001)在准备考研" in p and "不要说谎说自己是真人" in p
    assert "关于用户的记忆" not in p and "get_user_context" not in p and "[戳一戳]" not in p
    assert "主动上网搜索" not in p
    s.qq_group_brain = "antigravity"
    assert "主动上网搜索" in gb.system_prompt(G1)


def test_organize_group_memory_and_digest(env):
    s, bridge, gb, nap, answers, seen = env
    bridge.handle(gmsg(G1, ALICE, f"@{OWNER} 明天一起去图书馆吗", 1))
    asked = []

    def ask_once(prompt):
        asked.append(prompt)
        return '好的：{"facts": [{"kind": "群友", "text": "小明(30001)常去图书馆"}, {"kind": "乱写", "text": "x"}], "digest": "- 小明约主人明天去图书馆"}'
    gb.ask_once = ask_once
    assert gb.organize(G1) == "- 小明约主人明天去图书馆"
    assert OWNER in asked[0] and "明天一起去图书馆吗" in asked[0]
    mem = groupbot.load_memory(G1)
    assert [f["kind"] for f in mem["facts"]] == ["群友", "群里的事"] and mem["organizedTo"]
    assert gb.organize(G1) is None                                        # 没有新消息：不问 AI
    assert len(asked) == 1
    bridge.handle(gmsg(G1, ALICE, "还有一件事", 2))
    gb.ask_once = lambda prompt: "看不懂"
    with pytest.raises(RuntimeError):
        gb.organize(G1)
    gb.ask_once = ask_once
    gb.names[G1] = "复习群"
    text = gb.organize_all()
    assert "复习群" in text and "小明约主人" in text
    s.qq_group_digest = False
    bridge.handle(gmsg(G1, ALICE, "又一件", 3))
    assert gb.organize_all() == ""                                        # 单向门关了：不交给个人记忆


def test_group_list_and_clear(env):
    s, bridge, gb, nap, answers, seen = env
    bridge.handle(gmsg(G1, ALICE, "hi", 1))
    rows = gb.group_list()
    assert [(r["id"], r["on"], r["name"]) for r in rows] == [(G1, True, "复习群"), (G2, False, "家族群")]
    assert groupbot.load_memory(G1)["name"] == "复习群"
    groupbot.clear_group(G1)
    assert not (paths.groups_dir() / G1).exists()


def test_group_acp_session_per_group(monkeypatch):
    from awy import chat
    monkeypatch.setattr(chat, "find_agy", lambda: "agy")
    acp = groupbot._group_acp(Settings())
    acp.proc = type("P", (), {"poll": lambda self: None})()
    sent = []

    def req(method, params, timeout, on_event=None):
        sent.append((method, params))
        if method == "session/new":
            return {"result": {"sessionId": f"s{len(sent)}", "models": {}}}
        if on_event:
            on_event({"type": "delta", "text": "好"})
        return {"result": {}}
    acp._request = req
    assert acp.ask(G1, "FULL", "DELTA") == "好"
    assert acp.ask(G1, "FULL", "DELTA") == "好"
    acp.ask(G2, "FULL2", "DELTA2")
    prompts = [p["prompt"][0]["text"] for m, p in sent if m == "session/prompt"]
    assert prompts == ["FULL", "DELTA", "FULL2"]                        # 每个群一个会话；接着聊只发新消息
    assert all(p["mcpServers"] == [] for m, p in sent if m == "session/new")   # 不接记忆工具
    assert "awy-memory" not in (acp.workdir / "AGENTS.md").read_text(encoding="utf-8")
    assert acp.workdir.name == "antigravity-group"


def test_group_acp_restarts_and_retries_on_401(monkeypatch):
    """群聊常驻 agy acp 遇 401 UNAUTHENTICATED 自动重启进程、清空会话并带着 FULL 重试一次。"""
    from awy import chat
    monkeypatch.setattr(chat, "find_agy", lambda: "agy")
    acp = groupbot._group_acp(Settings())
    restarts = []
    acp.proc = type("P", (), {"poll": lambda self: None})()
    acp._start = lambda: setattr(acp, "proc", type("P", (), {"poll": lambda self: None})())
    acp._restart_proc = lambda: restarts.append(1) or setattr(acp, "proc", None)
    prompts = []
    prompt_calls = 0

    def req(method, params, timeout, on_event=None):
        nonlocal prompt_calls
        if method == "session/new":
            return {"result": {"sessionId": f"gs{len(restarts) + 1}", "models": {}}}
        prompt_calls += 1
        prompts.append(params["prompt"][0]["text"])
        if prompt_calls == 2:   # 第二轮复用的老会话遇 401
            on_event({"type": "delta", "text": "⚠ UNAUTHENTICATED (code 401): Request had invalid authentication credentials."})
            return {"result": {}}
        on_event({"type": "delta", "text": f"回复{prompt_calls}"})
        return {"result": {}}

    acp._request = req
    assert acp.ask(G1, "FULL", "DELTA") == "回复1"
    assert acp.ask(G1, "FULL", "DELTA") == "回复3"
    assert len(restarts) == 1 and prompts == ["FULL", "DELTA", "FULL"]


def test_backup_and_restore_carry_groups(env, store):
    s, bridge, gb, nap, answers, seen = env
    bridge.handle(gmsg(G1, ALICE, "备份里要有我", 1))
    groupbot.save_memory(G1, {"facts": [{"kind": "群友", "text": "小明喜欢猫"}]})
    z = paths.data_dir() / "b.zip"
    m = library.build_zip(z, store, kind="backup")
    assert m["groups"] == 1
    names = zipfile.ZipFile(z).namelist()
    assert f"groups/{G1}/memory.json" in names and any(n.startswith(f"groups/{G1}/log/") for n in names)
    groupbot.clear_group(G1)
    stage = paths.data_dir() / "stage"
    db, chats, _ = library._stage(z, stage)
    library._swap_in(db, chats)
    assert groupbot.load_memory(G1)["facts"][0]["text"] == "小明喜欢猫"
    assert groupbot.recent(G1)[0]["text"] == "备份里要有我"


def test_core_digest_goes_to_personal_memory_one_way(monkeypatch):
    import awy.core as core_mod
    monkeypatch.setattr(core_mod.ServerThread, "start", lambda self: None)
    from awy.core import Core
    from awy.webapi import WebApi
    core = Core()
    try:
        core.update_settings(qq_group_enabled=True, qq_groups=[G1], qq_owner=OWNER)
        groupbot.append_log(G1, {"ts": clock.now_iso(), "uid": ALICE, "name": "小明", "text": "找主人", "mid": "1"})
        core.groupbot.ask_once = lambda p: '{"facts": [], "digest": "- 小明在找主人"}'
        core._group_digest(clock.now())
        eps = [e for e in core.store.pending_episodes() if e["source"] == groupbot.DIGEST_SOURCE]
        assert len(eps) == 1 and "小明在找主人" in eps[0]["content"]
        c = TestClient(WebApi(core, "k", 48998).app, base_url="http://127.0.0.1:48998")
        c.headers.update({"X-AWY-Token": "k"})
        assert c.post("/api/qq", json={"groupBrain": "x"}).status_code == 400
        st = c.post("/api/qq", json={"groupPersona": "猫猫", "groupDailyLimit": 5, "groupEnabled": True}).json()
        assert st["group"]["persona"] == "猫猫" and st["group"]["dailyLimit"] == 5
        assert c.post("/api/qq/groups/toggle", json={"id": "abc", "on": True}).status_code == 400
        c.post("/api/qq/groups/toggle", json={"id": G2, "on": True})
        assert core.settings.qq_groups == [G1, G2]
        assert c.get(f"/api/qq/groups/{G1}/memory").json()["facts"] == []
        # 人设微调、读链接（决定 0022）：主人能看能改；开关和上限
        m = c.post(f"/api/qq/groups/{G1}/style", json={"style": "爱接梗"}).json()
        assert m["style"] == "爱接梗" and m["styleBy"] == "owner" and m["styleMax"] == groupbot.MAX_STYLE
        assert c.get(f"/api/qq/groups/{G1}/memory").json()["style"] == "爱接梗"
        assert c.post("/api/qq", json={"groupReadLimit": -1}).status_code == 400
        st = c.post("/api/qq", json={"groupReadLimit": 0, "groupReadLinks": False, "groupStyle": False}).json()["group"]
        assert st["readLimit"] == 0 and st["readLinks"] is False and st["style"] is False
        c.post(f"/api/qq/groups/{G1}/clear")
        assert not (paths.groups_dir() / G1).exists()
    finally:
        core.store.close()


# ---- 群聊记忆：换文件夹、导出、清理、上限 -------------------------------------------------------------
def test_move_group_folder_and_back(env, tmp_path, store):
    s, bridge, gb, nap, answers, seen = env
    bridge.handle(gmsg(G1, ALICE, "搬家前的话", 1))
    groupbot.save_memory(G1, {"name": "复习群", "facts": [{"kind": "群友", "text": "小明喜欢猫"}]})
    old = paths.groups_dir()
    (old / "别动我.txt").write_text("不是群文件夹", encoding="utf-8")         # 不是群号命名的东西不删
    with pytest.raises(ValueError):
        groupbot.plan_folder(old / G1)                                     # 不能搬到自己里面
    busy = tmp_path / "busy"
    (busy / groupbot.FOLDER_NAME).mkdir(parents=True)
    (busy / groupbot.FOLDER_NAME / "x.txt").write_text("x")
    with pytest.raises(ValueError):
        groupbot.plan_folder(busy)                                         # 里面已经有东西
    dest = groupbot.plan_folder(tmp_path / "D盘")
    assert dest.name == groupbot.FOLDER_NAME
    groupbot.move_groups(dest)
    assert paths.groups_dir() == dest and not (old / G1).exists() and (old / "别动我.txt").exists()
    assert groupbot.load_memory(G1)["facts"][0]["text"] == "小明喜欢猫" and groupbot.recent(G1)[0]["text"] == "搬家前的话"
    bridge.handle(gmsg(G1, ALICE, "搬家后的话", 2))
    assert (dest / G1 / "log").is_dir() and len(groupbot.recent(G1)) == 2
    m = library.build_zip(paths.data_dir() / "b.zip", store, kind="backup")    # 备份从新位置读
    assert m["groups"] == 1
    groupbot.move_groups(paths.default_groups_dir())                       # 搬回默认位置
    assert paths.groups_dir() == paths.default_groups_dir() and not (dest / G1).exists()
    assert len(groupbot.recent(G1)) == 2


def test_export_prune_and_cap(env, tmp_path):
    s, bridge, gb, nap, answers, seen = env
    groupbot.save_memory(G1, {"name": "复习群", "facts": [{"kind": "群友", "text": "小明的手机号 13812345678"}]})
    bridge.handle(gmsg(G1, ALICE, "我的密码是 abc", 1))
    n = groupbot.export_zip(tmp_path / "out.zip")
    z = zipfile.ZipFile(tmp_path / "out.zip")
    assert n == 1 and f"复习群({G1}).md" in z.namelist() and f"groups/{G1}/memory.json" in z.namelist()
    assert "13812345678" not in z.read(f"groups/{G1}/memory.json").decode("utf-8")    # 隐私打码
    logs = paths.groups_dir() / G1 / "log"
    (logs / "2020-01-01.jsonl").write_text('{"ts": "2020-01-01T00:00:00+08:00", "text": "很久以前"}\n', encoding="utf-8")
    (logs / "notes.jsonl").write_text("不是日期", encoding="utf-8")
    assert gb.prune(0) == 0 and (logs / "2020-01-01.jsonl").exists()          # 0 = 一直留
    assert gb.prune(90) == 1
    assert not (logs / "2020-01-01.jsonl").exists() and (logs / "notes.jsonl").exists()
    assert groupbot.load_memory(G1)["facts"]                                # 记忆清单不删
    s.qq_group_max_facts = 12
    asked = []
    many = json.dumps({"facts": [{"kind": "群友", "text": f"第{i}条"} for i in range(30)], "digest": ""})
    gb.ask_once = lambda p: asked.append(p) or many
    gb.organize(G1)
    assert "最多 12 条" in asked[0] and len(groupbot.load_memory(G1)["facts"]) == 12


def test_group_memory_api(monkeypatch, tmp_path):
    import awy.core as core_mod
    from awy import export
    monkeypatch.setattr(core_mod.ServerThread, "start", lambda self: None)
    monkeypatch.setattr(export, "export_dir", lambda: tmp_path / "docs")
    monkeypatch.setattr(export, "reveal", lambda f: None)
    from awy.core import Core
    from awy.webapi import WebApi
    core = Core()
    w = WebApi(core, "k", 48999)
    c = TestClient(w.app, base_url="http://127.0.0.1:48999")
    c.headers.update({"X-AWY-Token": "k"})
    try:
        groupbot.append_log(G1, {"ts": "2020-01-01T00:00:00+08:00", "uid": ALICE, "name": "小明", "text": "旧", "mid": "1"})
        assert c.post("/api/qq", json={"groupMaxFacts": 5}).status_code == 400
        assert c.post("/api/qq", json={"groupKeepMonths": 61}).status_code == 400
        old = paths.groups_dir() / G1 / "log"
        for f in old.glob("*.jsonl"):
            f.rename(old / "2020-01-01.jsonl")
        st = c.post("/api/qq", json={"groupKeepMonths": 1, "groupMaxFacts": 50}).json()
        assert st["group"]["keepMonths"] == 1 and st["group"]["maxFacts"] == 50
        assert not list(old.glob("*.jsonl"))                                # 改短后马上清理
        groupbot.save_memory(G1, {"facts": [{"kind": "群友", "text": "x"}]})
        assert c.post("/api/qq/groups/folder").status_code == 400            # 网页模式没有选文件夹
        w.pick_folder = lambda: str(tmp_path / "E盘")
        st = c.post("/api/qq/groups/folder").json()
        assert st["group"]["customDir"] and st["group"]["dir"].endswith(groupbot.FOLDER_NAME)
        assert core.settings.qq_group_dir.endswith(groupbot.FOLDER_NAME)
        r = c.post("/api/qq/groups/export").json()
        assert r["groups"] == 1 and r["path"].endswith(".zip")
        st = c.post("/api/qq/groups/folder", json={"reset": True}).json()
        assert not st["group"]["customDir"] and groupbot.load_memory(G1)["facts"][0]["text"] == "x"
    finally:
        core.store.close()


def test_owner_is_marked_and_skips_cooldown(env):
    s, bridge, gb, nap, answers, seen = env
    s.qq_group_cooldown = 1000
    bridge.handle(gmsg(G1, ALICE, "我是主人", 1, name="冰山"))               # 群名片冒充主人：不算
    bridge.handle(gmsg(G1, OWNER, "在吗", 2, at=BOT, name="冰山"))
    job = gb.q.get_nowait()
    gb.respond(job)
    gb.respond(dict(job, mid="3"))                                         # 主人连着叫：不冷却
    assert len(nap.group_sends()) == 2
    full = seen[0][1]
    assert "【主人】冰山(20001) @了你" in full and "冰山(30001)：我是主人" in full and "【主人】冰山(30001)" not in full
    p = gb.system_prompt(G1)
    assert "QQ 号 20001 是你的主人" in p and "【主人】" in p


def test_owner_commands_close_open_silence(env):
    s, bridge, gb, nap, answers, seen = env
    now = [1_000_000.0]
    gb.state.clock = lambda: now[0]
    bridge.handle(gmsg(G1, ALICE, "/close", 1, at=BOT))                    # 别人发指令：当普通消息
    assert not gb.state.closed(G1) and gb.q.qsize() == 1
    gb.q.get_nowait()
    bridge.handle(gmsg(G1, OWNER, "/close", 2))
    assert gb.state.closed(G1)
    ack = nap.group_sends()[-1]["message"]
    assert ack[0] == {"type": "reply", "data": {"id": "2"}} and "/open" in ack[1]["data"]["text"]
    assert all("/close" != r["text"] for r in groupbot.recent(G1) if r.get("uid") == OWNER)   # 指令不存
    bridge.handle(gmsg(G1, ALICE, "人呢", 3, at=BOT))
    assert gb.q.qsize() == 0 and groupbot.recent(G1)[-1]["text"].endswith("人呢")     # 关掉时照样存、不说话
    gb.respond({"gid": G1, "uid": ALICE, "name": "小明", "mid": "3", "text": "x", "self": BOT, "how": "@了你"})
    assert len(nap.group_sends()) == 1                                     # 排着队的也不回
    assert [r["closed"] for r in gb.group_list() if r["id"] == G1] == [True]
    bridge.handle(gmsg(G1, OWNER, " /open", 4, at=BOT))                    # @ 她再发也行
    assert not gb.state.quiet(G1) and nap.group_sends()[-1]["message"][1]["data"]["text"] == "我回来啦。"
    bridge.handle(gmsg(G1, OWNER, "/silence 30", 5))
    assert gb.state.silent_until(G1) == now[0] + 1800 and "30 分钟" in nap.group_sends()[-1]["message"][1]["data"]["text"]
    bridge.handle(gmsg(G1, OWNER, "说话", 6, at=BOT))
    assert gb.q.qsize() == 0
    assert [r["silentUntil"] != "" for r in gb.group_list() if r["id"] == G1] == [True]
    now[0] += 1801                                                         # 时间到了自己恢复
    bridge.handle(gmsg(G1, OWNER, "说话", 7, at=BOT))
    assert gb.q.qsize() == 1
    gb.q.get_nowait()
    bridge.handle(gmsg(G1, OWNER, "/安静", 8))                             # 中文也认，默认 10 分钟
    assert gb.state.silent_until(G1) == now[0] + 600
    again = groupbot.GroupState()                                          # 存在文件里，重启后还在
    again.clock = gb.state.clock
    assert again.quiet(G1)
    gb.state.open(G1)
    assert not gb.state.quiet(G1)
    assert groupbot.parse_command("/close 一下") is None and groupbot.parse_command("／silence 99999") == ("silence", 1440)


def test_acp_session_renews_when_prompt_changes(env):
    s, bridge, gb, nap, answers, seen = env

    class FakeAcp:
        def __init__(self):
            self.sessions = {}
            self.firsts = []

        def ask(self, gid, first, delta, images=None):
            if gid not in self.sessions:
                self.sessions[gid] = 1
                self.firsts.append(first)
            return "好"
    fake = FakeAcp()
    gb._acp = fake
    s.qq_group_brain = "antigravity"
    del gb.brain                                                           # 用真的 brain
    gb.brain(G1, "全", "增")
    gb.brain(G1, "全", "增")
    assert len(fake.firsts) == 1
    s.qq_group_persona = "换了人设"
    gb.brain(G1, "全", "增")
    assert len(fake.firsts) == 2 and "换了人设" in fake.firsts[1]


def test_owner_fully_close_and_open(env):
    s, bridge, gb, nap, answers, seen = env
    bridge.handle(gmsg(G1, ALICE, "/fully close", 1))                      # 别人发：普通消息
    assert not gb.state.fully_closed(G1)
    before = len(groupbot.recent(G1))
    bridge.handle(gmsg(G1, OWNER, "/fully  close", 2))
    assert gb.state.fully_closed(G1) and "/fully open" in nap.group_sends()[-1]["message"][1]["data"]["text"]
    bridge.handle(gmsg(G1, ALICE, "有人吗", 3, at=BOT))
    assert len(groupbot.recent(G1)) == before and gb.q.qsize() == 0       # 完全关闭：不存也不回
    bridge.handle(gmsg(G1, OWNER, "/open", 4))                             # /open 不管用，提醒用 /fully open
    assert gb.state.fully_closed(G1) and "/fully open" in nap.group_sends()[-1]["message"][1]["data"]["text"]
    assert [r["fully"] for r in gb.group_list() if r["id"] == G1] == [True]
    gb.state.silence(G1, 10)
    bridge.handle(gmsg(G1, OWNER, "/完全打开", 5))
    assert not gb.state.quiet(G1)                                          # 完全打开：关掉、安静一起取消
    bridge.handle(gmsg(G1, ALICE, "有人吗", 6, at=BOT))
    assert len(groupbot.recent(G1)) == before + 1 and gb.q.qsize() == 1
    assert groupbot.parse_command("/fully open 5") is None and groupbot.parse_command("/FULLY CLOSE") == ("fully_close", 10)


def test_group_tools_images_poke_and_commands_switch(env):
    s, bridge, gb, nap, answers, seen = env
    got = []
    gb.brain = lambda gid, full, delta, images=None: got.append(images) or answers["text"]
    gb.fetch_image = lambda url: b"JPEG" if "qq.com" in url else None
    pic = gmsg(G1, ALICE, "看这个", 1, at=BOT)
    pic["message"].append({"type": "image", "data": {"url": "https://multimedia.nt.qq.com/x"}})
    bridge.handle(pic)
    gb.respond(gb.q.get_nowait())
    assert got[-1] == [] and "[图片]" in groupbot.recent(G1)[0]["text"]     # 看图没开：不交给她
    s.qq_group_receive_images, s.qq_group_cooldown = True, 0
    pic["message_id"] = 2
    bridge.handle(pic)
    gb.respond(gb.q.get_nowait())
    assert got[-1] == [b"JPEG"]
    # 戳一戳：没开时群里戳她不算叫她；开了算，她也能戳回去
    poke = {"post_type": "notice", "notice_type": "notify", "sub_type": "poke", "group_id": int(G1),
            "user_id": int(ALICE), "target_id": int(BOT), "self_id": int(BOT)}
    bridge.handle(poke)
    assert gb.q.qsize() == 0
    s.qq_group_poke = True
    assert "[戳一戳]" in gb.system_prompt(G1)
    bridge.handle(poke)
    job = gb.q.get_nowait()
    assert job["how"] == "戳了戳你" and job["mid"] == ""
    answers["text"] = "别戳啦[戳一戳]"
    gb.respond(job)
    calls = [p for p, b in nap.calls]
    assert "group_poke" in calls and nap.calls[-2][1]["message"][0]["type"] == "text"   # 没有可引用的消息：不加引用
    assert [b for p, b in nap.calls if p == "group_poke"][-1] == {"group_id": int(G1), "user_id": int(ALICE)}
    # 群管理指令关掉：主人发 /close 就是普通消息
    s.qq_group_commands = False
    bridge.handle(gmsg(G1, OWNER, "/close", 9))
    assert not gb.state.closed(G1) and groupbot.recent(G1)[-1]["text"] == "/close"


def test_group_reads_images_in_quoted_message(env):
    """先发一张图，再引用那张图 @ 她：图在被引用的那条里（2026-12-06 用户遇到她说「看不到图」）。"""
    s, bridge, gb, nap, answers, seen = env
    got = []
    gb.brain = lambda gid, full, delta, images=None: got.append((full, images)) or answers["text"]
    gb.fetch_image = lambda url: url.encode() if "qq.com" in url else None
    s.qq_group_cooldown, s.qq_group_read_links = 0, False
    bridge.handle(gmsg(G1, ALICE, "你猜这是谁", 2, at=BOT, reply=1913174188))
    gb.respond(gb.q.get_nowait())
    assert got[-1][1] == [] and not [b for p, b in nap.calls if p == "get_msg"]   # 看图、读链接都没开：不去要那条消息
    s.qq_group_receive_images = True
    bridge.handle(gmsg(G1, ALICE, "你猜这是谁", 3, at=BOT, reply=1913174188))
    gb.respond(gb.q.get_nowait())
    assert [b for p, b in nap.calls if p == "get_msg"][-1] == {"message_id": 1913174188}
    full, images = got[-1]
    assert images == [b"https://multimedia.nt.qq.com.cn/quoted"] and "引用的那条消息里的图" in full
    gb.fetch_image = lambda url: None                                           # 图下载失败：告诉她
    bridge.handle(gmsg(G1, ALICE, "再看", 4, at=BOT, reply=1913174188))
    gb.respond(gb.q.get_nowait())
    assert "[有图片没收到]" in got[-1][0] and got[-1][1] == []
