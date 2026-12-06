"""自动更新下载过的旧安装包：版本不比现在新的删掉，别的文件不碰（2026-12-06 大检查）。"""

import os
import time

from awy import updater


def test_clean_old_installers(tmp_path):
    d = tmp_path / "updates"
    d.mkdir()
    for name in ("AlwaysWithYou-Setup-0.4.4.exe", "AlwaysWithYou-Setup-0.4.5.exe", "AlwaysWithYou-Setup-0.4.6.exe",
                 "AlwaysWithYou-Setup-0.4.6.part", "AlwaysWithYou-Setup-0.4.3.part", "别的文件.exe", "notes.txt"):
        (d / name).write_bytes(b"x")
    old = time.time() - 2 * 86400
    os.utime(d / "AlwaysWithYou-Setup-0.4.3.part", (old, old))
    assert sorted(updater.clean_old_installers("0.4.5", d, dry_run=True)) == [
        "AlwaysWithYou-Setup-0.4.3.part", "AlwaysWithYou-Setup-0.4.4.exe", "AlwaysWithYou-Setup-0.4.5.exe"]
    assert len(list(d.iterdir())) == 7                       # 试运行：什么都不删
    updater.clean_old_installers("0.4.5", d)
    assert sorted(x.name for x in d.iterdir()) == ["AlwaysWithYou-Setup-0.4.6.exe", "AlwaysWithYou-Setup-0.4.6.part",
                                                   "notes.txt", "别的文件.exe"]
    assert updater.clean_old_installers("0.4.5", tmp_path / "没有") == []
