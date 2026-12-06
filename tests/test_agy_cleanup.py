"""清理本程序建的 agy 旧会话：只删写着本程序工作目录、30 天没动过的；用户自己的会话一个都不碰。"""

import os
import time
import uuid

from awy import chat


def make(root, marker: bytes, days_old: float, side=True):
    sid = str(uuid.uuid4())
    f = root / "conversations" / f"{sid}.db"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"SQLite format 3\x00" + b"x" * 100 + marker + b"y" * 100)
    t = time.time() - days_old * 86400
    os.utime(f, (t, t))
    if side:
        (root / "brain" / sid).mkdir(parents=True, exist_ok=True)
        (root / "brain" / sid / "a.md").write_text("x", encoding="utf-8")
        (root / "annotations").mkdir(exist_ok=True)
        (root / "annotations" / f"{sid}.pbtxt").write_text("x", encoding="utf-8")
    return sid


def test_only_our_old_sessions_are_removed(tmp_path):
    root = tmp_path / "agy"
    work = tmp_path / "data" / "agents" / "antigravity"
    ours_old = make(root, b"read_file(" + work.as_posix().encode() + b")", 40)
    ours_old16 = make(root, str(work).encode("utf-16-le"), 35)
    ours_moved = make(root, b"D:/Elsewhere/AlwaysWithYou/agents/antigravity", 31)   # 搬过家的旧路径也认
    ours_new = make(root, work.as_posix().encode(), 5)
    users_old = make(root, b"C:/Users/me/projects/my-site", 90)                     # 用户自己的
    (root / "conversations" / "not-a-uuid.db").write_bytes(work.as_posix().encode())
    os.utime(root / "conversations" / "not-a-uuid.db", (0, 0))

    plan = chat.cleanup_agy_sessions(work, root=root, dry_run=True)
    assert sorted(plan) == sorted([ours_old, ours_old16, ours_moved])
    assert (root / "conversations" / f"{ours_old}.db").exists()                   # 试运行不删

    gone = chat.cleanup_agy_sessions(work, root=root)
    assert sorted(gone) == sorted(plan)
    for sid in gone:
        assert not (root / "conversations" / f"{sid}.db").exists()
        assert not (root / "brain" / sid).exists() and not (root / "annotations" / f"{sid}.pbtxt").exists()
    for sid in (ours_new, users_old):
        assert (root / "conversations" / f"{sid}.db").exists() and (root / "brain" / sid / "a.md").exists()
    assert (root / "conversations" / "not-a-uuid.db").exists()
    assert chat.cleanup_agy_sessions(work, root=tmp_path / "nothing") == []


def test_group_sessions_are_cleaned_too(tmp_path):
    """群聊 Bot 的会话在 antigravity-group 目录：清理时明确传这个目录也认得出（2026-12-06 大检查）。"""
    import os
    import time
    from awy import chat
    root = tmp_path / "agy"
    (root / "conversations").mkdir(parents=True)
    wd = tmp_path / "AlwaysWithYou" / "agents" / "antigravity-group"
    sid = "12345678-1234-1234-1234-1234567890ab"
    f = root / "conversations" / f"{sid}.db"
    f.write_bytes(b"xx" + str(wd).encode("utf-16-le") + b"yy")
    old = time.time() - 40 * 86400
    os.utime(f, (old, old))
    assert chat.cleanup_agy_sessions(wd, root=root) == [sid] and not f.exists()
