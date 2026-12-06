"""推送 / 发布前的隐私自查：要推上去的内容里，有没有这台电脑主人的个人信息。

用法（在项目根目录）：  uv run python packaging/privacy_check.py            # 和 origin/main 比（还没推的提交 + 没提交的改动）
                         uv run python packaging/privacy_check.py HEAD       # 只看没提交的改动

查两样：
1. 用户本机设置（%LOCALAPPDATA%\\AlwaysWithYou\\config.json，或 AWY_DATA_DIR）里的真实值——QQ 号、群号、授权名单、
   各种文件夹、钥匙、加密后的密钥——在新增的内容里出没出现。
2. 按样子查：本机用户文件夹路径、邮箱、手机号、内网地址、像 QQ 号的长数字（测试和界面假数据里的编号除外）。
只打印「哪一类、哪个文件第几行」，不打印值本身。有命中时退出码是 1。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

# 测试和界面假数据里故意用的编号 / 例子
FAKE = {"13812345678", "123456789", "987654321", "12345678", "23456789", "1048576", "2411724"}
# 这些设置项的值是公开的默认值或很常见的词，不当隐私
SKIP = re.compile(r"(model|organizer|_port$|update_repo|language|organize_times|_at$|quiet_|base_url|qq_api_url|timezone|brain|"
                  r"qq_draw_presets|blocked_apps|blocked_keywords|persona|^\.?$)", re.I)


def added_lines(base: str) -> list[tuple[str, int, str]]:
    subprocess.run(["git", "add", "-N", "."], capture_output=True)
    diff = subprocess.run(["git", "diff", "-U0", base], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    out, cur, ln = [], "", 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)", line)
            ln = int(m.group(1)) if m else 0
        elif line.startswith("+"):
            out.append((cur, ln, line[1:]))
            ln += 1
    return out


def config_values() -> dict[str, str]:
    data_dir = Path(os.environ.get("AWY_DATA_DIR") or Path(os.environ.get("LOCALAPPDATA", "")) / "AlwaysWithYou")
    try:
        cfg = json.loads((data_dir / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    vals: dict[str, str] = {}

    def walk(key: str, v: object) -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                if key == "qq_draw_users":
                    vals[f"{key} 的群号"] = str(k)
                walk(f"{key}.{k}" if key else str(k), x)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(f"{key}[{i}]", x)
        elif isinstance(v, (str, int)) and not isinstance(v, bool) and len(str(v).strip()) >= 5:
            vals[key] = str(v).strip()
    walk("", cfg)
    return {k: v for k, v in vals.items() if not SKIP.search(k)}


PATTERNS = {
    "本机用户文件夹路径": re.compile(r"(?i)[A-Z]:[\\/]+Users[\\/]+(?!me[\\/]|<|\{|%)[^\\/\s\"'`]+[\\/]"),
    "邮箱": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b"),   # 结尾要是字母域名：网址里的 u:p@127.0.0.1 不算
    "手机号": re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    "内网地址": re.compile(r"(?<!\d)(10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)"),
    "像 QQ 号的长数字": re.compile(r"(?<![\d.])[1-9]\d{6,10}(?![\d.])"),
}


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "origin/main"
    lines = added_lines(base)
    print(f"和 {base} 比，新增 {len(lines)} 行，{len({f for f, _, _ in lines})} 个文件")
    bad = False
    vals = config_values()
    print(f"拿本机设置里的 {len(vals)} 个值比对" if vals else "没读到本机设置（不在主人的电脑上？）：只按样子查")
    for key, v in vals.items():
        for f, n, text in lines:
            if v in text:
                print(f"  ⚠ 设置项 {key} 的值出现在 {f}:{n}")
                bad = True
    for name, pat in PATTERNS.items():
        hits = []
        for f, n, text in lines:
            for m in pat.finditer(text):
                v = m.group(0)
                test_data = f.startswith(("tests/", "ui/js/mock-data"))
                if v in FAKE or (test_data and name in ("像 QQ 号的长数字", "内网地址")):
                    continue
                if name == "邮箱" and (v.endswith(("example.com", "anthropic.com", "users.noreply.github.com"))
                                     or v.split("@")[0] in ("u", "noreply", "git")):
                    continue
                hits.append(f"{f}:{n}")
        print(f"  {name}：" + ("没有" if not hits else "⚠ " + "；".join(hits[:10])))
        bad = bad or bool(hits)
    print("结果：" + ("⚠ 有疑似个人信息，看一眼上面的位置再决定" if bad else "没发现个人信息"))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
