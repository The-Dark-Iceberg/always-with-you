"""省 Token / 提示词缓存（2026-12-06 大检查）：发给 AI 的前缀要尽量和上一轮一模一样，DeepSeek 才能按缓存价算。"""

import json
from datetime import datetime, timedelta

import httpx

from awy import chat, clock, groupbot, vault
from awy.config import Settings
from awy.ops import ReadOps


def msgs(n, start=0):
    t0 = datetime(2026, 12, 6, 8, 0)
    return [{"ts": (t0 + timedelta(minutes=i)).isoformat(timespec="seconds"), "role": "me" if i % 2 == 0 else "ai",
             "text": f"第 {i} 条", "brain": "deepseek"} for i in range(start, start + n)]


def test_history_window_keeps_prefix_for_most_turns():
    n, anchor, prev, same, total = 40, "", None, 0, 0
    everything = msgs(40)
    for turn in range(40):                       # 已经聊满 40 条以后，再聊 40 轮
        everything += msgs(2, start=len(everything))
        loaded = everything[-chat.history_limit(20):]
        win, anchor = chat.history_window(loaded, n, anchor)
        assert n <= len(win) < n + n // 2         # 带的历史在 40~59 条之间
        assert win[-1] is everything[-1]          # 最新的一定在
        if prev is not None:
            total += 1
            same += win[0] is prev[0]              # 起点没动 = 前面一整段和上一轮一样，能命中缓存
        prev = win
    assert same >= total * 0.85                   # 滑动窗口是 0：每轮起点都变


def test_history_window_short_history_and_lost_anchor():
    h = msgs(6)
    win, a = chat.history_window(h, 40, "")
    assert win == h and a == h[0]["ts"]
    win, a = chat.history_window(msgs(60, start=100), 40, h[0]["ts"])   # 起点那条已经读不到了：重新从最近 40 条开始
    assert len(win) == 40


def test_deepseek_private_prefix_is_stable_between_turns(store, monkeypatch):
    """两轮之间：系统提示（陪伴说明 + 记忆）一样；历史前面一整段一样；「现在时间」只在最后一条里。"""
    s = Settings(deepseek_api_key_protected=vault.protect("k"), chat_history_turns=3)
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        body = 'data: {"choices":[{"delta":{"content":"嗯"}}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    real = httpx.Client
    monkeypatch.setattr(chat.httpx, "Client", lambda *a, **k: real(transport=httpx.MockTransport(handler)))
    anchor = {"ts": ""}
    ops = ReadOps(store, s, "chat")
    history = msgs(8)
    for minute in range(3):
        monkeypatch.setattr(clock, "now", lambda m=minute: datetime(2026, 12, 6, 9, m).astimezone())
        list(chat.DeepSeekBrain(ops, s, "", anchor).reply("你好", history[-chat.history_limit(3):]))
        history = history + msgs(2, start=len(history))
    a, b = sent[0]["messages"], sent[1]["messages"]
    assert a[0] == b[0]                                            # 系统提示一字不差
    assert "现在时间" not in a[0]["content"] and "现在时间" in a[-1]["content"]
    assert a[1:-1] == b[1:len(a) - 1]                              # 上一轮的历史原样在前面（起点没动）


def test_group_prompt_time_goes_after_transcript(data_dir, monkeypatch):
    s = Settings(qq_owner="20001", qq_group_enabled=True, qq_groups=["123456789"])
    gb = groupbot.GroupBot(lambda: s, lambda *a, **k: {"message_id": 1}, None)
    gb.stickers = type("S", (), {"categories": lambda self: [], "pick": lambda self, q: None})()
    got = []
    gb.brain = lambda gid, full, delta, images=None: got.append(full) or "[不回]"
    # 固定「今天」：群聊记录按今天的日期分文件，不固定的话过了 12-06 这天，前 30 条和后两条会落进不同日期的文件
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 12, 6, 8, 59).astimezone())
    for i in range(30):
        groupbot.append_log("123456789", {"ts": f"2026-12-06T08:{i:02d}:00.000000+08:00", "uid": "30001", "name": "小明",
                                          "text": f"话{i}", "mid": str(i)})
    job = {"gid": "123456789", "uid": "30001", "name": "小明", "mid": "99", "text": "@20002 在吗", "self": "20002", "how": "@了你"}
    for minute, extra in ((10, "a"), (11, "b")):
        monkeypatch.setattr(clock, "now", lambda m=minute: datetime(2026, 12, 6, 9, m).astimezone())
        groupbot.append_log("123456789", {"ts": f"2026-12-06T09:{minute:02d}:00.000000+08:00", "uid": "30002",
                                          "name": "小红", "text": extra, "mid": extra})
        s.qq_group_cooldown = 0
        gb.respond(dict(job, mid=extra))
    first, second = got
    assert first.startswith("## 最近的群聊") and "（现在时间" in first.split("---")[-1]
    head = first.split("\n\n---\n")[0]
    assert second.startswith(head)                                  # 第二次的群聊记录以第一次的为开头：能命中缓存
    assert gb.system_prompt("123456789") == gb.system_prompt("123456789")


def test_group_deepseek_is_one_running_conversation(data_dir):
    """2026-12-07 实测：DeepSeek 只认「和上一次请求开头一样」的部分，群聊原来每轮只命中系统提示（约 500 Token）。
    现在每个群一段连续的对话：下一轮的请求 = 上一轮整段 + 她的回复 + 新消息。系统提示变了就重新开始。"""
    s = Settings(qq_group_enabled=True, qq_groups=["123456789"], qq_group_brain="deepseek")
    gb = groupbot.GroupBot(lambda: s, lambda *a, **k: {}, None)
    gb.stickers = type("S", (), {"categories": lambda self: [], "pick": lambda self, q: None})()
    sent = []
    gb._deepseek = lambda messages, temperature, model="": sent.append([dict(m) for m in messages]) or f"回复{len(sent)}"
    gb.brain("123456789", "全的1", "新的1")
    gb.brain("123456789", "全的2", "新的2")
    gb.brain("123456789", "全的3", "新的3", images=[b"JPEG"])
    first, second, third = sent
    assert [m["content"] for m in first[1:]] == ["全的1"]
    assert second[:2] == first and second[2:] == [{"role": "assistant", "content": "回复1"}, {"role": "user", "content": "新的2"}]
    assert third[:4] == second and isinstance(third[-1]["content"], list)        # 带图那轮：图只发这一次
    assert gb.ds_conv["123456789"]["msgs"][-2] == {"role": "user", "content": "新的3"}  # 存进对话的只有文字
    s.qq_group_persona = "换了人设"                                                  # 系统提示变了：重新开始
    gb.brain("123456789", "全的4", "新的4")
    assert len(sent[-1]) == 2 and sent[-1][1]["content"] == "全的4" and "换了人设" in sent[-1][0]["content"]
