"""主动找主人（决定 0016）：程序到点才叫醒 AI；免打扰、没回不追、每天上限；她记下的跟进。"""

from datetime import datetime, timedelta

import httpx
import pytest
from starlette.testclient import TestClient

from awy import chat, clock, proactive, qq, vault
from awy.config import Settings

OWNER, BOT = "20001", "20002"


def at(h, m=0, days=0):
    n = clock.now()
    return n.replace(hour=h, minute=m, second=0, microsecond=0) + timedelta(days=days)


def test_quiet_hours_and_time_parse():
    assert proactive.parse_hhmm("8:05").minute == 5 and proactive.parse_hhmm("24:00") is None
    assert proactive.in_quiet(at(23, 45), "23:30", "08:00") and proactive.in_quiet(at(7, 59), "23:30", "08:00")
    assert not proactive.in_quiet(at(12), "23:30", "08:00")
    assert proactive.in_quiet(at(13), "12:00", "14:00") and not proactive.in_quiet(at(15), "12:00", "14:00")
    assert not proactive.in_quiet(at(3), "", "08:00")


def test_extract_todos():
    now = at(20)
    tomorrow = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    text, todos = proactive.extract_todos(f"好的，祝你顺利！[记一下:{tomorrow} 15:00 问问考得怎么样]", now)
    assert text == "好的，祝你顺利！" and len(todos) == 1
    assert todos[0]["text"] == "问问考得怎么样" and todos[0]["at"].startswith(tomorrow + "T15:00")
    _, t2 = proactive.extract_todos("[记一下:07:30 叫他起床]", now)              # 只写时间、已经过了：算明天
    assert t2[0]["at"].startswith(tomorrow + "T07:30")
    _, t3 = proactive.extract_todos("[记一下:2020-01-01 10:00 过去的] [记一下:2099-01-01 10:00 太远的]", now)
    assert t3 == []


@pytest.fixture
def pro(data_dir):
    s = Settings(qq_enabled=True, qq_owner=OWNER, qq_quiet_from="", qq_quiet_to="")
    fired = []
    reply = {"sent": True, "can": True}

    def fire(prompt):
        fired.append(prompt)
        return reply["sent"]
    p = proactive.Proactive(lambda: s, fire, lambda: reply["can"])
    return s, p, fired, reply


def test_followup_fires_once_and_waits_for_reply(pro):
    s, p, fired, reply = pro
    s.qq_followups = True
    now = at(14)
    p.add_todos([{"id": "t1", "at": (now - timedelta(minutes=1)).isoformat(timespec="minutes"), "text": "问考试", "made": ""},
                 {"id": "t2", "at": (now + timedelta(hours=2)).isoformat(timespec="minutes"), "text": "以后的事", "made": ""}])
    assert p.tick(now) == "followup"
    assert "问考试" in fired[0] and fired[0].startswith(proactive.HEAD) and "[不回]" in fired[0]
    st = p.status()
    assert st["awaiting"] and st["sentToday"] == 1 and [x["id"] for x in st["todos"]] == ["t2"]
    assert p.tick(now + timedelta(hours=3)) is None and len(fired) == 1    # 没回不追（到点的 t2 也先等着）
    p.owner_spoke()
    assert p.tick(now + timedelta(hours=3)) == "followup" and "以后的事" in fired[1]
    assert p.delete_todo("nope") is False


def test_greetings_window_recent_chat_and_limits(pro, data_dir):
    s, p, fired, reply = pro
    s.qq_morning, s.qq_morning_at = True, "08:30"
    assert p.tick(at(8, 0)) is None                                       # 还没到
    assert p.tick(at(12, 0)) is None                                      # 过了 3 小时就算了
    assert p.tick(at(9, 0)) == "morning" and "早上" in fired[-1]
    p.owner_spoke()
    assert p.tick(at(9, 5)) is None                                       # 今天问候过了
    s.qq_evening, s.qq_evening_at = True, "21:00"
    chat.append_history("me", "刚聊过", "deepseek", via="qq")             # 刚聊过：这次晚上问候跳过
    now = clock.now()
    s.qq_evening_at = now.strftime("%H:%M")
    assert p.tick(now + timedelta(minutes=1)) is None
    assert p.state()["greeted"]["evening"] == now.date().isoformat()


def test_quiet_cap_and_she_can_decline(pro):
    s, p, fired, reply = pro
    s.qq_followups = True
    now = at(23, 50)
    p.add_todos([{"id": "a", "at": (now - timedelta(minutes=5)).isoformat(timespec="minutes"), "text": "x", "made": ""}])
    s.qq_quiet_from, s.qq_quiet_to = "23:30", "08:00"
    assert p.tick(now) is None and not fired                              # 免打扰：等着
    s.qq_quiet_from = s.qq_quiet_to = ""
    reply["can"] = False
    assert p.tick(now) is None and p.status()["todos"]                    # NapCat 没在线：不叫 AI，事情还留着
    reply["can"], reply["sent"] = True, False                             # 她决定不发
    assert p.tick(now) == "followup"
    assert not p.status()["awaiting"] and p.status()["sentToday"] == 0
    s.qq_proactive_max = 0
    p.add_todos([{"id": "b", "at": (now - timedelta(minutes=1)).isoformat(timespec="minutes"), "text": "y", "made": ""}])
    assert p.tick(now) is None                                            # 今天的次数用完了


def test_idle_once_per_silence(pro):
    s, p, fired, reply = pro
    s.qq_idle, s.qq_idle_hours = True, 6
    chat.append_history("me", "在吗", "deepseek")
    last = clock.now()
    assert p.tick(last + timedelta(hours=2)) is None
    assert p.tick(last + timedelta(hours=7)) == "idle" and "7 小时" in fired[-1]
    p.owner_spoke()
    assert p.tick(last + timedelta(hours=9)) is None                      # 同一段沉默只问一次


def test_off_by_default(data_dir):
    s = Settings(qq_enabled=True, qq_owner=OWNER)
    p = proactive.Proactive(lambda: s, lambda prompt: pytest.fail("不该叫 AI"), lambda: True)
    assert p.tick(at(9)) is None


# ---- 和 QQ、聊天接起来 --------------------------------------------------------------------------
def test_bridge_deliver_records_todos_and_owner_reply(data_dir):
    s = Settings(qq_enabled=True, qq_owner=OWNER, qq_token_protected=vault.protect("t"), qq_followups=True)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {}})
    b = qq.QQBridge(lambda: s, lambda text, images=None: "好", client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    b.pause = lambda x: None
    p = proactive.Proactive(lambda: s, lambda prompt: True, lambda: True)
    b.proactive = p
    tomorrow = (clock.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    assert b.deliver(f"加油！[记一下:{tomorrow} 18:00 问问面试]") is True
    assert [x["text"] for x in p.status()["todos"]] == ["问问面试"]
    assert b.deliver(f"[记一下:{tomorrow} 19:00 只记不说]") is False         # 只有标记：什么都不发
    s.qq_self_decide = False
    assert b.deliver("[不回]", force_decide=True) is False                 # 主动时 [不回] 一定算数
    with p.lock:
        d = p.state(); d["awaiting"] = True; p.save(d)
    b.self_id = BOT
    b.handle({"post_type": "message", "message_type": "private", "user_id": int(OWNER), "self_id": int(BOT),
              "message_id": 1, "message": [{"type": "text", "data": {"text": "回你了"}}]})
    assert not p.status()["awaiting"]


def test_proactive_text_not_stored_as_user(store, data_dir, monkeypatch):
    from awy.mcp_servers import ReadOps
    s = Settings()
    svc = chat.ChatService(ReadOps(store, s), s)
    got = {}

    class Fake:
        name = "deepseek"

        def reply(self, text, history, images):
            got["text"] = text
            yield {"type": "delta", "text": "早呀"}
    monkeypatch.setattr(svc, "_brain", lambda brain_id=None: Fake())
    assert svc.proactive_text(proactive.HEAD + "早上") == "早呀"
    items = chat.load_page()["items"]
    assert [(i["role"], i.get("via"), i["text"]) for i in items] == [("ai", "qq", "早呀")]   # 提醒本身不存
    assert got["text"].startswith("[QQ·主动]") and svc.ops.user_said == ""


def test_api_validates_times(monkeypatch):
    import awy.core as core_mod
    monkeypatch.setattr(core_mod.ServerThread, "start", lambda self: None)
    from awy.core import Core
    from awy.webapi import WebApi
    core = Core()
    c = TestClient(WebApi(core, "k", 48997).app, base_url="http://127.0.0.1:48997")
    c.headers.update({"X-AWY-Token": "k"})
    try:
        assert c.post("/api/qq", json={"morningAt": "25:00"}).status_code == 400
        assert c.post("/api/qq", json={"idleHours": 0}).status_code == 400
        st = c.post("/api/qq", json={"morning": True, "morningAt": "07:45", "quietFrom": "", "proactiveMax": 3}).json()
        assert st["tools"]["morning"] and st["tools"]["morningAt"] == "07:45" and st["tools"]["quietFrom"] == ""
        assert st["tools"]["proactiveMax"] == 3 and st["proactive"] == {"sentToday": 0, "awaiting": False, "todos": []}
        core.proactive.add_todos([{"id": "z", "at": "2099-01-01T00:00+08:00", "text": "x", "made": ""}])
        assert c.post("/api/qq/todos/delete", json={"id": "z"}).json()["proactive"]["todos"] == []
    finally:
        core.store.close()
