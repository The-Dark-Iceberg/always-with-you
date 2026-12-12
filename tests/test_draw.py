"""QQ 画图（决定 0018 / 0021）：指令表、谁能用、在哪用、一次一张、每人每天上限、只发成图原图、调用户的 Skill 脚本（测试里不真跑）。
测试用的技能、指令名都是编的：代码里不写任何人自己的技能。"""

import base64
import json
import subprocess
import sys

import httpx
import pytest

from awy import draw, groupbot, qq, vault
from awy.config import Settings

OWNER, BOT, G1, G2, ALICE, BOB = "20001", "20002", "123456789", "987654321", "30001", "30002"
SCRIPT = "gen-skill/scripts/gen.py"
PRESETS = [
    {"cmd": "draw-light", "name": "光影", "script": SCRIPT, "guide": "light-skill/references/light.md",
     "style": "lightstyle", "hires": True, "lora": "角色包"},
    {"cmd": "draw-soft", "name": "柔光", "script": SCRIPT, "guide": "soft-skill/how.md", "style": "soft", "hires": True},
    {"cmd": "draw-plain", "name": "直出", "script": SCRIPT, "guide": "gen-skill/SKILL.md", "section": "## 1. 写提示词",
     "style": "plain", "hires": False},
]


def fake_skills(root):
    (root / "gen-skill" / "scripts").mkdir(parents=True)
    (root / "gen-skill" / "scripts" / "gen.py").write_text("# fake", encoding="utf-8")
    (root / "gen-skill" / "SKILL.md").write_text("# x\n## 1. 写提示词（英文）\n直出写法\n## 2. 别的\n不要这段", encoding="utf-8")
    (root / "light-skill" / "references").mkdir(parents=True)
    (root / "light-skill" / "references" / "light.md").write_text("光影写法", encoding="utf-8")
    (root / "soft-skill").mkdir(parents=True)
    (root / "soft-skill" / "how.md").write_text("柔光写法", encoding="utf-8")
    (root / "gen-skill" / "loras.json").write_text(json.dumps({"loras": [
        {"name": "角色包", "characters": {"alice": "orange hair", "bella": "blue braid"}}]}), encoding="utf-8")
    return root


def P(cmd):
    return draw.clean_presets([x for x in PRESETS if x["cmd"] == cmd])[0]


class Nap:
    def __init__(self):
        self.calls = []
        self.mid = 500

    def handler(self, request):
        body = json.loads(request.content or b"{}")
        self.calls.append((request.url.path.strip("/"), body))
        self.mid += 1
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {"message_id": self.mid}})

    def texts(self):
        return [seg["data"]["text"] for _, b in self.calls for seg in b.get("message", []) if seg["type"] == "text"]

    def images(self):
        return [seg["data"]["file"] for _, b in self.calls for seg in b.get("message", []) if seg["type"] == "image"]


@pytest.fixture
def env(tmp_path):
    root = fake_skills(tmp_path / "skills")
    out = tmp_path / "comfy-out"
    out.mkdir()
    s = Settings(qq_enabled=True, qq_owner=OWNER, qq_token_protected=vault.protect("t"), qq_group_enabled=True,
                 qq_groups=[G1, G2], qq_draw=True, qq_group_draw=True, qq_skills_dir=str(root),
                 qq_draw_users={G1: [ALICE]}, qq_draw_daily=1, qq_draw_presets=draw.clean_presets(PRESETS))
    nap = Nap()
    bridge = qq.QQBridge(lambda: s, lambda text, images=None: "私聊回复",
                         client_factory=lambda: httpx.Client(transport=httpx.MockTransport(nap.handler)))
    bridge.self_id = BOT
    gb = groupbot.GroupBot(lambda: s, bridge.call, bridge.stickers)
    gb.brain = lambda gid, full, delta, images=None: "嗯"
    bridge.group = gb
    asked = []

    def ask(where, prompt):
        asked.append((where, prompt))
        return '{"prompt": "alice on a balcony at sunset", "aspect": "portrait"}'
    d = draw.Drawer(lambda: s, bridge.call, ask)
    d.background = False
    d.comfy_busy = lambda: False
    d.find_python = lambda: "python"
    ran = []

    def run(py, args):
        ran.append(args)
        (out / "x_底图_00001_.png").write_bytes(b"BASE")
        (out / "x_成图_00001_.png").write_bytes(b"FINAL-PNG")
        return [{"seed": 1, "files": [str(out / "x_底图_00001_.png"), str(out / "x_成图_00001_.png")]}, {"done": 1}]
    d.run_script = run
    d.on_group_sent = gb.note_sent
    bridge.draw = gb.draw = d
    return s, bridge, gb, d, nap, asked, ran


def private(text, uid=OWNER, mid=1):
    return {"post_type": "message", "message_type": "private", "user_id": int(uid), "self_id": int(BOT),
            "message_id": mid, "message": [{"type": "text", "data": {"text": text}}]}


def group(gid, uid, text, mid=1):
    return {"post_type": "message", "message_type": "group", "group_id": int(gid), "user_id": int(uid), "self_id": int(BOT),
            "message_id": mid, "sender": {"card": "小明"}, "message": [{"type": "text", "data": {"text": text}}]}


def test_presets_are_checked():
    ok = draw.clean_presets([{"cmd": "/Draw-X", "script": "a\\b\\gen.py", "guide": "a/how.md"}])
    assert ok[0]["cmd"] == "draw-x" and ok[0]["script"] == "a/b/gen.py" and ok[0]["on"] and ok[0]["name"] == "draw-x"
    for bad in ([{"cmd": "画画", "script": "a/g.py"}],                       # 指令名只能英文
                [{"cmd": "open-agent", "script": "a/g.py"}],                 # 和别的指令重名
                [{"cmd": "x", "script": "a/g.py"}, {"cmd": "x", "script": "a/g.py"}],
                [{"cmd": "x", "script": "../evil.py"}], [{"cmd": "x", "script": "C:/evil.py"}],
                [{"cmd": "x", "script": "a/g.exe"}], [{"cmd": "x"}],
                [{"cmd": "x", "script": "a/g.py", "style": "a; rm"}], [{"cmd": "x", "script": "a/g.py", "lora": "a b"}],
                [{"cmd": f"x{i}", "script": "a/g.py"} for i in range(21)], "不是列表"):
        with pytest.raises(ValueError):
            draw.clean_presets(bad)
    assert Settings().qq_draw_presets == []                                     # 出厂是空的：代码里不带任何人的技能


def test_parse_and_args(tmp_path):
    cmds = ["draw-light", "draw-soft", "draw-plain"]
    assert draw.parse("/draw-light 海边小镇", "", cmds) == ("draw-light", "海边小镇")
    assert draw.parse("@20002 ／DRAW-Soft  阳台", "20002", cmds) == ("draw-soft", "阳台")
    assert draw.parse("/draw-plain", "", cmds) == ("draw-plain", "")
    assert draw.parse("/draw-lightx 啊", "", cmds) is None and draw.parse("看 /draw-light 这个", "", cmds) is None
    assert draw.parse("/draw-light 猫") is None                                  # 没有指令表：什么都不认
    root = fake_skills(tmp_path / "s")
    pf = tmp_path / "p.txt"
    a = draw.script_args(root, P("draw-light"), pf, "portrait", 2, "alice smiling", "QQ/x")
    assert a[0].endswith("gen.py") and "--hires" in a and a[a.index("--mp") + 1] == "1" and a[a.index("--hires-scale") + 1] == "1.41"
    assert a[a.index("--style") + 1] == "lightstyle" and "--no-tail" in a and a[a.index("--lora") + 1] == "角色包"
    b = draw.script_args(root, P("draw-plain"), pf, "landscape", 2, "a girl in rain", "QQ/x")
    assert "--hires" not in b and b[b.index("--mp") + 1] == "2" and b[b.index("--style") + 1] == "plain" and "--lora" not in b
    c = draw.script_args(root, P("draw-soft"), pf, "square", 4, "alice", "QQ/x")
    assert c[c.index("--mp") + 1] == "2" and "--lora" not in c                 # 没填角色 LoRA：提到名字也不带
    p = draw.build_prompt(root, P("draw-plain"), "雨里的女孩")
    assert "直出写法" in p and "不要这段" not in p and "雨里的女孩" in p and "alice" not in p
    assert "alice: orange hair" in draw.build_prompt(root, P("draw-light"), "x")
    assert draw.preset_files(root, P("draw-light")) == {"script": True, "guide": True}
    assert draw.preset_files(root, draw.clean_presets([{"cmd": "y", "script": "no/x.py"}])[0]) == {"script": False, "guide": None}
    assert draw.parse_answer('好的 {"prompt": "x", "aspect": "weird"}') == ("x", "landscape")
    assert draw.parse_answer("这个我不画") is None
    assert draw.clean_users("123456, 234567，123456") == ["123456", "234567"]
    with pytest.raises(ValueError):
        draw.clean_users("abc")


def test_owner_private_draw_sends_final_original(env):
    s, bridge, gb, d, nap, asked, ran = env
    bridge.handle(private("/draw-light 阳台上的 alice"))
    assert asked[0][0] == "private" and "光影写法" in asked[0][1] and "阳台上的 alice" in asked[0][1]
    assert "收到，开始画" in nap.texts()[0] and "光影" in nap.texts()[0]
    img = nap.images()[-1]
    assert base64.b64decode(img[len("base64://"):]) == b"FINAL-PNG"          # 只发成图，原样（不压缩）
    assert all(path == "send_private_msg" for path, _ in nap.calls)
    assert not bridge._pending                                                # 不交给聊天
    assert d.job is None and d.last_done


def test_who_can_draw_where(env):
    s, bridge, gb, d, nap, asked, ran = env
    bridge.handle(private("/draw-light 猫", uid=ALICE))                      # 授权的人私聊：不行（当别人的私聊丢掉）
    assert not ran
    bridge.handle(group(G2, ALICE, "/draw-light 猫"))                        # 在别的群：不行，当普通消息
    assert not ran and gb.q.qsize() == 0 and groupbot.recent(G2)[-1]["text"] == "/draw-light 猫"
    bridge.handle(group(G1, BOB, "/draw-light 猫"))                          # 没授权的人：不行
    assert not ran
    bridge.handle(group(G1, ALICE, "/draw-light 猫", mid=7))                 # 授权的群里：行
    assert len(ran) == 1
    last = nap.calls[-1]
    assert last[0] == "send_group_msg" and last[1]["message"][0] == {"type": "reply", "data": {"id": "7"}}
    assert groupbot.recent(G1)[-1]["bot"] and "画了一张图" in groupbot.recent(G1)[-1]["text"]   # 记进群聊记录
    assert str(nap.mid) in gb._sent(G1)                                      # 回复这张图也算叫她
    bridge.handle(group(G1, ALICE, "/draw-light 狗", mid=8))                  # 每天 1 张用完了
    assert len(ran) == 1 and "明天再来" in nap.texts()[-1]
    bridge.handle(group(G2, OWNER, "/draw-soft 狗", mid=9))                  # 主人：所有勾选的群都行，不限次数
    bridge.handle(group(G2, OWNER, "/draw-soft 狗", mid=10))
    assert len(ran) == 3
    s.qq_draw_presets = [dict(x, on=x["cmd"] == "draw-light") for x in s.qq_draw_presets]   # 关掉的指令：当普通消息
    bridge.handle(group(G2, OWNER, "/draw-soft 狗", mid=11))
    assert len(ran) == 3
    s.qq_group_draw = False
    bridge.handle(group(G1, OWNER, "/draw-light 狗", mid=12))
    assert len(ran) == 3


def test_missing_script_is_reported(env):
    s, bridge, gb, d, nap, asked, ran = env
    s.qq_draw_presets = draw.clean_presets([{"cmd": "draw-gone", "script": "gone/gen.py"}])
    bridge.handle(private("/draw-gone 猫"))
    assert not ran and "出图程序没找到" in nap.texts()[-1] and "gone/gen.py" in d.last_error


def test_one_at_a_time_and_comfy_state(env):
    s, bridge, gb, d, nap, asked, ran = env
    d.job = {"cmd": "draw-light", "uid": OWNER, "since": 0}                   # 正在画
    bridge.handle(private("/draw-light 猫"))
    assert not ran and "正在画别的" in nap.texts()[-1]
    d.job = None
    d.comfy_busy = lambda: True                                              # 主人在电脑上出图
    bridge.handle(private("/draw-light 猫"))
    assert not ran and "电脑上正在出别的图" in nap.texts()[-1]
    d.comfy_busy = lambda: None
    bridge.handle(private("/draw-light 猫"))
    assert not ran and "ComfyUI 没开着" in nap.texts()[-1]
    d.comfy_busy = lambda: False
    bridge.handle(private("/draw-light"))
    assert not ran and "后面写上想画什么" in nap.texts()[-1]


def test_failures_do_not_count(env):
    s, bridge, gb, d, nap, asked, ran = env
    d.run_script = lambda py, args: [{"seed": 1, "files": [], "error": ["hostbuf_file_reader_read failed"],
                                      "hint": "内存不够"}, {"done": 1}]
    bridge.handle(group(G1, ALICE, "/draw-light 猫"))
    assert "内存不够" in nap.texts()[-1] and d.usage.count(ALICE) == 0 and d.job is None and d.last_error
    d.ask = lambda where, prompt: "这个我不画。"                              # 她没写提示词：把她的话转回去
    bridge.handle(group(G1, ALICE, "/draw-light 猫", mid=3))
    assert nap.texts()[-1] == "这个我不画。" and d.usage.count(ALICE) == 0


def test_group_quiet_blocks_draw(env):
    s, bridge, gb, d, nap, asked, ran = env
    gb.state.close(G1)
    bridge.handle(group(G1, OWNER, "/draw-light 猫"))
    assert not ran


@pytest.mark.skipif(sys.platform != "win32", reason="Junction / RedirectionGuard 只有 Windows 有")
def test_skills_behind_junction_under_redirection_guard(tmp_path):
    """程序被安装包「装完马上运行」启动时会继承 RedirectionGuard，不跟随普通用户建的 Junction；
    用户的 ~/.claude/skills 下面每个 Skill 都可能是 Junction。要自己读出链接指向哪里（2026-12-05 用户遇到）。"""
    real_skills = fake_skills(tmp_path / "真的skills")
    linked = tmp_path / "skills"
    linked.mkdir()
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(linked / "gen-skill"), str(real_skills / "gen-skill")],
                       capture_output=True)
    if r.returncode != 0:
        pytest.skip("建不了 Junction")
    code = (
        "import ctypes, sys\n"
        "from pathlib import Path\n"
        "flag = ctypes.c_uint32(1)\n"
        "if not ctypes.windll.kernel32.SetProcessMitigationPolicy(16, ctypes.byref(flag), 4): print('NOGUARD'); sys.exit()\n"
        "from awy import draw\n"
        "from awy.config import Settings\n"
        f"d = Path(r'{linked}')\n"
        f"p = draw.clean_presets([{{'cmd': 'x', 'script': '{SCRIPT}', 'guide': 'gen-skill/SKILL.md'}}])[0]\n"
        "try:\n"
        "    (d / p['script']).is_file(); print('PLAIN-OK')\n"
        "except OSError:\n"
        "    print('PLAIN-BLOCKED')\n"
        "root = draw.skills_dir(Settings(qq_skills_dir=str(d)))\n"
        "print('FOUND' if root == d and draw.preset_files(root, p)['script'] else 'MISSING', len(draw.guide_text(root, p)) if root else 0)\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, encoding="utf-8", errors="replace",
                         timeout=60).stdout
    if "NOGUARD" in out:
        pytest.skip("这个 Windows 没有 RedirectionGuard")
    assert "PLAIN-BLOCKED" in out        # 确认真的复现了：系统不让跟随
    assert "FOUND" in out and not out.strip().endswith(" 0")   # 自己读链接：找得到，写法说明也读得到


def test_standalone_everyone_and_ref_images(env):
    s, bridge, gb, d, nap, asked, ran = env
    s.qq_draw_presets = draw.clean_presets(PRESETS + [
        {"cmd": "solo", "name": "独立画图", "script": SCRIPT, "standalone": True, "everyone": True},
    ])
    # ComfyUI 关着且 ComfyUI 槽位被占着，独立引擎依然可以运行
    d.comfy_busy = lambda: None
    d.job = {"cmd": "draw-light", "uid": OWNER, "since": 0.0}
    seen_refs = []
    orig_run = d.run_script

    def capture_run(py, args):
        refs = [args[i + 1] for i, a in enumerate(args) if a == "--ref-image" and i + 1 < len(args)]
        seen_refs.append([(r, open(r, "rb").read()) for r in refs])
        return orig_run(py, args)

    d.run_script = capture_run
    d.fetch_image = lambda url: (b"\x89PNG\r\n\x1a\nIMG1" if url.endswith("1.png") else b"\xff\xd8\xffIMG2")
    d.quoted_images = lambda qid: ["https://q.qq.com/2.jpg"] if qid == "88" else []

    # 非白名单群友 BOB 也能用 everyone=True 的指令，且附带图 + 引用图都能收到
    ev = {
        "post_type": "message", "message_type": "group", "group_id": int(G1), "user_id": int(BOB), "self_id": int(BOT),
        "message_id": 10, "sender": {"card": "路人"},
        "message": [
            {"type": "reply", "data": {"id": "88"}},
            {"type": "image", "data": {"url": "https://q.qq.com/1.png"}},
            {"type": "text", "data": {"text": "/solo 把这两张图合一起"}},
        ],
    }
    bridge.handle(ev)
    assert len(ran) == 1 and not asked                           # 没填 guide：直接用原话，不调 ask
    assert "--mp" not in ran[0] and "--hires" not in ran[0]
    assert len(seen_refs) == 1 and len(seen_refs[0]) == 2
    assert seen_refs[0][0][0].endswith(".png") and seen_refs[0][1][0].endswith(".jpg")
    # 临时参考图已清理
    from pathlib import Path
    assert not Path(seen_refs[0][0][0]).exists() and not Path(seen_refs[0][1][0]).exists()
    assert len(nap.images()) == 1 and d.standalone_job is None and d.job is not None

    # BOB 第二次超过每日上限（qq_draw_daily=1），被挡下
    bridge.handle(group(G1, BOB, "/solo 再来一张", mid=11))
    assert len(ran) == 1 and "今天已经画了" in nap.texts()[-1]

    # BOB 依然不能用没有 everyone 的 ComfyUI 指令
    d.comfy_busy = lambda: False
    d.job = None
    bridge.handle(group(G1, BOB, "/draw-light 猫", mid=12))
    assert len(ran) == 1

