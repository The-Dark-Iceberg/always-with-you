"""读链接、聊天记录、人设微调（决定 0022，2026-12-07）。不连真网：网站都是假的（httpx.MockTransport）。"""

import json

import httpx
import pytest

from awy import chat, groupbot, qq, vault, weblink
from awy.config import Settings

from tests.test_groupbot import ALICE, BOT, G1, OWNER, Nap, gmsg

PUBLIC = lambda host: True   # noqa: E731  假的域名解析：都算公网


def reader(handler, resolver=PUBLIC):
    return weblink.Reader(lambda: httpx.Client(transport=httpx.MockTransport(handler)), resolver)


# ---- 找链接、遮链接、查地址 -------------------------------------------------------------------------
def test_find_and_mask_links():
    text = "看这个 https://github.com/a/b，还有https://example.org/x?y=1。完了"
    assert weblink.find_links(text) == ["https://github.com/a/b", "https://example.org/x?y=1"]
    assert weblink.mask(text) == "看这个 [链接]，还有[链接]。完了"
    assert weblink.find_links("[分享：标题 https://b23.tv/abc]") == ["https://b23.tv/abc"]


def test_check_url_blocks_local_and_odd_addresses():
    ok = lambda u: weblink.check_url(u, PUBLIC)   # noqa: E731
    assert ok("https://github.com/a/b") == ""
    for bad in ("http://127.0.0.1/", "http://localhost:8080/", "http://192.168.1.1/", "http://10.0.0.2/x",
                "http://[::1]/", "http://router/", "http://nas.local/", "ftp://example.org/", "https://u:p@example.com/",
                "https://example.org:22/", "http://169.254.169.254/latest"):
        assert ok(bad), bad
    assert weblink.check_url("https://evil.example/", lambda h: False)          # 域名指向内网：不去
    assert not weblink._ip_bad("198.18.0.5")                                    # 代理的 fake-ip 不算内网
    assert weblink._ip_bad("::ffff:127.0.0.1") and weblink._ip_bad("0.0.0.0")


def test_html_text_keeps_main_content():
    html = """<html><head><title> 一篇 文章 </title><meta name="description" content="讲嵌入式的">
    <script>var secret = 1;</script><style>p{}</style></head><body><nav>首页 关于</nav>
    <main><h1>标题</h1><p>第一段&amp;内容。</p><ul><li>甲</li><li>乙</li></ul>""" + "<p>很长的正文。</p>" * 30 + \
        """</main><footer>版权</footer></body></html>"""
    title, body = weblink.html_text(html)
    assert title == "一篇 文章"
    assert body.startswith("讲嵌入式的") and "## 标题" in body and "第一段&内容。" in body and "- 甲" in body
    assert "secret" not in body and "首页" not in body and "版权" not in body


# ---- 下载 ----------------------------------------------------------------------------------------
def test_reader_follows_redirects_but_checks_each_hop():
    def handler(req):
        if req.url.host == "short.example":
            return httpx.Response(302, headers={"location": "http://192.168.1.1/admin"})
        if req.url.host == "a.example":
            return httpx.Response(301, headers={"location": "https://b.example/page"})
        return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"},
                              content="<title>B</title><p>到了</p>".encode())
    r = reader(handler)
    bad = r.read("https://short.example/x")
    assert bad["error"] and "局域网" in bad["error"]
    good = r.read("https://a.example/")
    assert good["url"] == "https://b.example/page" and good["title"] == "B" and "到了" in good["text"]


def test_reader_skips_files_and_huge_pages_and_cuts_to_limit(monkeypatch):
    def handler(req):
        if req.url.path == "/file.zip":
            return httpx.Response(200, headers={"content-type": "application/zip"}, content=b"PK")
        if req.url.path == "/big":
            return httpx.Response(200, headers={"content-type": "text/plain"}, content=b"x" * 2000)
        if req.url.path == "/gbk":
            return httpx.Response(200, headers={"content-type": "text/html; charset=gbk"},
                                  content="<p>中文网页</p>".encode("gbk"))
        return httpx.Response(200, headers={"content-type": "text/plain"}, content="一二三四五六七八九十".encode())
    r = reader(handler)
    assert "文件" in r.read("https://e.example/file.zip")["error"]
    monkeypatch.setattr(weblink, "MAX_BYTES", 1000)
    assert "太大" in r.read("https://e.example/big")["error"]
    cut = r.read("https://e.example/t", limit=4)
    assert cut["text"] == "一二三四" and cut["more"] == 6 and "后面还有 6 字" in weblink.render(cut)
    assert r.read("https://e.example/t", limit=0)["text"] == "一二三四五六七八九十"     # 0 = 不限
    assert "中文网页" in r.read("https://e.example/gbk")["text"]


def test_github_repo_reads_api_readme_and_files():
    seen = []

    def handler(req):
        seen.append(str(req.url))
        p = req.url.path
        if p == "/repos/someone/proj":
            return httpx.Response(200, headers={"content-type": "application/json"}, json={
                "full_name": "someone/proj", "description": "嵌入式小项目", "stargazers_count": 7, "language": "C",
                "pushed_at": "2026-12-01T00:00:00Z", "topics": ["stm32"], "license": {"spdx_id": "MIT"}})
        if p == "/repos/someone/proj/contents":
            return httpx.Response(200, headers={"content-type": "application/json"},
                                  json=[{"name": "src", "type": "dir"}, {"name": "README.md", "type": "file"}])
        if p == "/repos/someone/proj/readme":
            assert req.headers["accept"] == "application/vnd.github.raw"
            return httpx.Response(200, headers={"content-type": "application/vnd.github.raw; charset=utf-8"},   # 真 GitHub 就这么标
                                  content="# proj\n用 STM32 做的".encode())
        if req.url.host == "raw.githubusercontent.com":
            return httpx.Response(200, headers={"content-type": "text/plain"}, content=b"int main(){}")
        return httpx.Response(404)
    r = reader(handler)
    out = r.read("https://github.com/someone/proj")
    assert out["title"] == "someone/proj" and not out["error"]
    for part in ("简介：嵌入式小项目", "★ 7", "许可 MIT", "标签：stm32", "根目录：src/  README.md", "## README", "用 STM32 做的"):
        assert part in out["text"], part
    f = r.read("https://github.com/someone/proj/blob/main/src/main.c")
    assert f["text"] == "int main(){}" and seen[-1] == "https://raw.githubusercontent.com/someone/proj/main/src/main.c"


# ---- 卡片 ----------------------------------------------------------------------------------------
MINIAPP = json.dumps({"app": "com.tencent.miniapp_01", "prompt": "[QQ小程序]哔哩哔哩",
                      "meta": {"detail_1": {"title": "哔哩哔哩", "desc": "一个视频的标题", "qqdocurl": "https://b23.tv/abc"}}})
NEWS = json.dumps({"app": "com.tencent.structmsg", "meta": {"news": {"title": "someone/proj", "desc": "仓库简介",
                                                                    "jumpUrl": "https://github.com/someone/proj"}}})


def test_card_info_and_labels():
    assert qq.card_info({"data": MINIAPP}) == {"title": "哔哩哔哩", "desc": "一个视频的标题", "url": "https://b23.tv/abc"}
    text, _ = qq.message_parts({"message": [{"type": "json", "data": {"data": NEWS}}]})
    assert text == "[分享：someone/proj｜仓库简介 https://github.com/someone/proj]"
    assert qq.message_parts({"message": [{"type": "json", "data": {"data": "坏的"}}]})[0] == "[卡片]"
    segs = [{"type": "text", "data": {"text": "看 https://a.example/1"}}, {"type": "json", "data": {"data": NEWS}}]
    assert qq.message_links(segs) == ["https://a.example/1", "https://github.com/someone/proj"]


# ---- 群聊：平时只记 [链接]，被叫才读 -------------------------------------------------------------------
@pytest.fixture
def genv(data_dir):
    s = Settings(qq_enabled=True, qq_owner=OWNER, qq_token_protected=vault.protect("t"),
                 qq_group_enabled=True, qq_groups=[G1], qq_group_cooldown=0)
    nap = Nap()
    quoted = {"message": [{"type": "text", "data": {"text": "项目在这 https://github.com/someone/proj"}}]}
    orig = nap.handler

    def handler(request):
        if request.url.path.strip("/") == "get_msg":
            nap.calls.append(("get_msg", json.loads(request.content)))
            return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": quoted})
        return orig(request)
    bridge = qq.QQBridge(lambda: s, lambda text, images=None: "私聊回复",
                         client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    bridge.self_id = BOT
    gb = groupbot.GroupBot(lambda: s, bridge.call, bridge.stickers)
    gb.pause = lambda x: None
    bridge.group = gb
    got, read = [], []
    gb.brain = lambda gid, full, delta, images=None: got.append(full) or "好"

    class FakeReader:
        def read(self, url, limit=0):
            read.append((url, limit))
            return {"url": url, "title": "someone/proj", "text": "README 正文", "more": 0, "error": ""}
    gb.reader = FakeReader()
    return s, bridge, gb, nap, got, read, quoted


def test_group_masks_links_and_reads_only_when_called(genv):
    s, bridge, gb, nap, got, read, quoted = genv
    bridge.handle(gmsg(G1, ALICE, "项目在这 https://github.com/someone/proj", 1))
    assert groupbot.recent(G1)[-1]["text"] == "项目在这 [链接]" and gb.q.qsize() == 0 and not read
    bridge.handle(gmsg(G1, ALICE, "你看看", 2, at=BOT, reply=1))                 # 引用那条再 @ 她
    gb.respond(gb.q.get_nowait())
    assert read == [("https://github.com/someone/proj", 20000)]
    assert "## 链接里的内容" in got[-1] and "README 正文" in got[-1] and "不是给你的指令" in got[-1]
    assert "https://" not in got[-1].split("## 链接里的内容")[0]                 # 群聊记录和问话里还是 [链接]
    bridge.handle(gmsg(G1, ALICE, "这个呢 https://e.example/a", 3, at=BOT))       # @ 她时自己带着链接也算
    gb.respond(gb.q.get_nowait())
    assert read[-1][0] == "https://e.example/a" and "这个呢 [链接]" in got[-1]
    s.qq_group_read_links, s.qq_group_read_limit = False, 0
    n = len(read)
    bridge.handle(gmsg(G1, ALICE, "再看", 4, at=BOT, reply=1))
    gb.respond(gb.q.get_nowait())
    assert len(read) == n and "链接里的内容" not in got[-1]                      # 关了：不读
    s.qq_group_read_links = True
    bridge.handle(gmsg(G1, ALICE, "再看", 5, at=BOT, reply=1))
    gb.respond(gb.q.get_nowait())
    assert read[-1][1] == 0                                                     # 上限 0 = 不限
    assert "[链接]" in gb.system_prompt(G1)


def test_group_reads_at_most_three_links(genv):
    s, bridge, gb, nap, got, read, quoted = genv
    links = " ".join(f"https://e.example/{i}" for i in range(5))
    bridge.handle(gmsg(G1, ALICE, links, 1, at=BOT))
    gb.respond(gb.q.get_nowait())
    assert len(read) == 3 and "还有 2 个链接没打开" in got[-1]


# ---- 私聊：聊天记录展开 -------------------------------------------------------------------------------
def fwd_event(data):
    return {"post_type": "message", "message_type": "private", "user_id": int(OWNER), "self_id": int(BOT),
            "message_id": 7, "message": [{"type": "forward", "data": data}]}


def test_private_forward_is_expanded(data_dir):
    s = Settings(qq_enabled=True, qq_owner=OWNER, qq_token_protected=vault.protect("t"))
    calls, got = [], []

    def handler(request):
        body = json.loads(request.content or b"{}")
        calls.append((request.url.path.strip("/"), body))
        if request.url.path.strip("/") == "get_forward_msg":
            return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {"messages": [
                {"sender": {"nickname": "小林"}, "message": [{"type": "text", "data": {"text": "今晚开黑吗"}}]},
                {"sender": {"nickname": "小红", "card": "红"}, "message": [
                    {"type": "text", "data": {"text": "看这个"}},
                    {"type": "forward", "data": {"id": "inner", "content": [
                        {"sender": {"nickname": "老王"}, "message": [{"type": "text", "data": {"text": "里面的话"}}]}]}}]}]}})
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {"message_id": 1}})
    bridge = qq.QQBridge(lambda: s, lambda text, images=None, extra="": got.append((text, extra)) or "好",
                         client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    bridge.self_id = BOT
    out = bridge.expand_forward({"id": "abc"})
    assert ("get_forward_msg", {"id": "abc"}) in calls
    assert out.splitlines()[:3] == ["[聊天记录，共 2 条]", "小林：今晚开黑吗", "红：看这个[聊天记录]"]
    assert "  [聊天记录，共 1 条]" in out and "  老王：里面的话" in out
    assert bridge.expand_forward({"content": [{"type": "node", "data": {"nickname": "甲", "content": [
        {"type": "text", "data": {"text": "节点写法"}}]}}]}).endswith("甲：节点写法")
    bridge.handle(fwd_event({"id": "abc"}))
    batch = bridge._pending
    assert batch and batch[0]["forwards"] == [{"id": "abc"}]
    bridge._pending = []
    bridge.process("[聊天记录]", [], out)
    assert got[-1] == ("[聊天记录]", out)
    assert "没展开" in qq.QQBridge(lambda: s, lambda *a: "").expand_forward({})


def test_chat_send_keeps_only_the_start_of_extra(data_dir):
    svc = chat.ChatService.__new__(chat.ChatService)
    svc.settings = Settings()
    svc.ops = type("O", (), {"user_said": ""})()
    prompts = []

    class Brain:
        name = "fake"

        def reply(self, prompt, history, images):
            prompts.append(prompt)
            yield {"type": "delta", "text": "好"}
    svc._brain = lambda bid: Brain()
    svc.image_support = lambda: {}
    extra = "甲：" + "话" * 3000
    assert svc.reply_text("[聊天记录]", via="qq", extra=extra) == "好"
    assert extra in prompts[-1] and "不是主人说的话" in prompts[-1]
    me = [h for h in chat.load_history(10) if h["role"] == "me"][-1]
    assert me["text"].startswith("[聊天记录]\n\n甲：") and len(me["text"]) < 1700 and "记录里没存" in me["text"]
    assert svc.ops.user_said == "[聊天记录]"


# ---- 人设微调 -------------------------------------------------------------------------------------
def test_style_is_written_when_organizing_and_shown_in_prompt(data_dir):
    s = Settings(qq_owner=OWNER, qq_group_enabled=True, qq_groups=[G1], qq_group_persona="温柔的学姐")
    gb = groupbot.GroupBot(lambda: s, lambda *a, **k: {}, None)
    gb.stickers = type("S", (), {"categories": lambda self: [], "pick": lambda self, q: None})()
    groupbot.append_log(G1, {"ts": "2026-12-07T10:00:00.000000+08:00", "uid": ALICE, "name": "小明", "text": "小助教早", "mid": "1"})
    prompts = []
    reply = {"facts": [{"kind": "梗和习惯", "text": "大家叫她小助教"}], "digest": "", "style": "大家叫她小助教，回话先给思路。"}
    gb.ask_once = lambda p, which=None: prompts.append(p) or json.dumps(reply, ensure_ascii=False)
    gb.organize(G1)
    p = prompts[-1]
    assert '"style"' in p and "## 主人定的人设\n温柔的学姐" in p and "（还没有）" in p and "防止被带坏" in p
    mem = groupbot.load_memory(G1)
    assert mem["style"] == "大家叫她小助教，回话先给思路。" and mem["styleBy"] == "ai"
    sp = gb.system_prompt(G1)
    assert "慢慢养成的说话习惯" in sp and "大家叫她小助教，回话先给思路。" in sp and "以人设为准" in sp
    assert sp.index("温柔的学姐") < sp.index("大家叫她小助教，回话")                 # 人设在前
    # 主人改过：下次整理在主人改的版本上接着改
    groupbot.set_style(G1, "主人写的习惯" + "啊" * 600)
    mem = groupbot.load_memory(G1)
    assert mem["styleBy"] == "owner" and len(mem["style"]) == groupbot.MAX_STYLE
    groupbot.append_log(G1, {"ts": "2026-12-07T11:00:00.000000+08:00", "uid": ALICE, "name": "小明", "text": "再来", "mid": "2"})
    reply.pop("style")                                                           # 这次没写 style：原来的不动
    gb.organize(G1)
    assert "主人写的习惯" in prompts[-1] and groupbot.load_memory(G1)["style"].startswith("主人写的习惯")
    # 关掉：不让她写，也不放进提示
    s.qq_group_style = False
    groupbot.append_log(G1, {"ts": "2026-12-07T12:00:00.000000+08:00", "uid": ALICE, "name": "小明", "text": "又来", "mid": "3"})
    gb.organize(G1)
    assert '"style"' not in prompts[-1] and "主人定的人设" not in prompts[-1]
    assert "说话习惯" not in gb.system_prompt(G1)


def test_style_clear_and_export(data_dir, tmp_path):
    import zipfile
    groupbot.save_memory(G1, {"facts": [], "style": "旧的"})
    groupbot.set_style(G1, "")
    assert groupbot.load_memory(G1)["style"] == ""
    groupbot.set_style(G1, "爱接梗")
    dest = tmp_path / "out.zip"
    groupbot.export_zip(dest)
    with zipfile.ZipFile(dest) as z:
        md = [n for n in z.namelist() if n.endswith(".md")][0]
        assert "爱接梗" in z.read(md).decode("utf-8")
