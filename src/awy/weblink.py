"""群聊 Bot 读链接（决定 0022，2026-12-07）。

实测（12-07）：Antigravity 在群聊会话里只会「上网搜索」，不会打开指定的网址——搜不到的仓库它就说「看不了」。
所以由程序自己去读，读到的正文附在问话后面交给她：
- **只读公网**：本机、局域网、内网地址一律不去；每次跳转后的地址、域名解析出来的地址都重新查。
  代理软件的 fake-ip（198.18.0.0/15）不算内网。
- **只读网页和文字**：HTML 取正文（去掉脚本、样式、导航），纯文字 / Markdown / JSON 原样；别的类型（文件、图片、视频）不下载。
  单个网页最多下载 MAX_BYTES。
- **GitHub**：仓库页读简介、星数、README、根目录的文件列表；文件页读原文；Issue / PR 读标题和正文（都走 GitHub 公开接口，不登录）。
- 字数上限由调用方给（群聊里主人可以设，0 = 不限）。
不加第三方库：正文提取用 Python 自带的 html.parser。
"""

from __future__ import annotations

import ipaddress
import json
import logging
import re
import socket
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import urljoin, urlsplit

import httpx

from awy.i18n import t

log = logging.getLogger(__name__)

URL_RE = re.compile(r"https?://[^\s\"'<>\\\[\]（）「」《》，。！？、；]+", re.I)
LINK_MARK = "[链接]"
MAX_LINKS = 3                 # 一次最多读几个链接
MAX_BYTES = 5_000_000         # 单个网页最多下载多少
MAX_REDIRECTS = 5
TIMEOUT = 20
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
TEXT_TYPES = ("text/", "application/json", "application/xhtml+xml", "application/xml", "application/rss+xml",
              "application/atom+xml", "application/ld+json", "application/vnd.github")   # GitHub 接口的 README 原文 / JSON
FAKE_IP = ipaddress.ip_network("198.18.0.0/15")   # Clash 等代理的 fake-ip 网段：不是真的内网
GITHUB_RESERVED = {"settings", "orgs", "topics", "explore", "marketplace", "sponsors", "login", "join", "about",
                   "features", "pricing", "notifications", "search", "trending", "collections", "events", "apps"}


# ---- 找链接、遮链接 ---------------------------------------------------------------------------------
def _trim(url: str) -> str:
    url = url.rstrip(".,;:!?)'\"）】")
    return url


def find_links(text: str) -> list[str]:
    """文字里的网址（去重、按出现顺序）。"""
    out: list[str] = []
    for m in URL_RE.finditer(text or ""):
        u = _trim(m.group(0))
        if u not in out:
            out.append(u)
    return out


def mask(text: str) -> str:
    """把文字里的网址换成 [链接]（群聊记录里只留这个，省 Token，也不让她随手去开）。"""
    return URL_RE.sub(LINK_MARK, text or "")


# ---- 地址检查 ------------------------------------------------------------------------------------
def _ip_bad(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return True
    if a.version == 4 and a in FAKE_IP:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return (a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_unspecified
            or a.is_multicast or not a.is_global)


def resolve_public(host: str) -> bool:
    """域名解析出来的地址都得是公网（防止一个域名指向本机或路由器）。解析不了也算不行。"""
    try:
        infos = socket.getaddrinfo(host, None)
    except (OSError, UnicodeError):
        return False
    ips = {i[4][0] for i in infos}
    return bool(ips) and not any(_ip_bad(ip) for ip in ips)


def check_url(url: str, resolver: Callable[[str], bool] = resolve_public) -> str:
    """能读返回 ""，不能读返回原因。"""
    from awy.chat import _host_is_private
    try:
        u = urlsplit(url)
    except ValueError:
        return t("网址不对")
    if u.scheme not in ("http", "https") or not u.hostname:
        return t("只读 http / https 网址")
    if u.username or u.password:
        return t("网址里带了账号密码，不读")
    host = u.hostname
    if _host_is_private(host):
        return t("本机或局域网的地址，不读")
    if u.port not in (None, 80, 443, 8080, 8443):
        return t("不常见的端口，不读")
    try:
        ipaddress.ip_address(host.strip("[]"))
        return "" if not _ip_bad(host.strip("[]")) else t("本机或局域网的地址，不读")
    except ValueError:
        pass
    if not resolver(host):
        return t("这个网址的服务器找不到，或者指向本机 / 局域网")
    return ""


# ---- 网页 → 正文 -----------------------------------------------------------------------------------
SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "iframe", "canvas", "head", "button", "select", "form"}
NOISE_TAGS = {"nav", "footer", "aside"}
BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "tr", "table", "section", "article", "main", "header", "h1", "h2", "h3",
              "h4", "h5", "h6", "pre", "blockquote", "dd", "dt", "hr", "figure", "figcaption"}


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.noise = 0
        self.main = 0
        self.title = ""
        self._in_title = False
        self.desc = ""
        self.all: list[str] = []
        self.main_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "title":
            self._in_title = True
        if tag == "meta" and not self.desc:
            name = (a.get("name") or a.get("property") or "").lower()
            if name in ("description", "og:description"):
                self.desc = a.get("content", "").strip()
        if tag in SKIP_TAGS:
            self.skip += 1
        elif tag in NOISE_TAGS:
            self.noise += 1
        elif tag in ("main", "article"):
            self.main += 1
        if tag in BLOCK_TAGS:
            self._put("\n")
        if tag in ("h1", "h2", "h3"):
            self._put("## ")
        if tag == "li":
            self._put("- ")

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        if tag in ("br", "hr"):
            self._put("\n")
        elif tag == "meta":
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
        elif tag in NOISE_TAGS:
            self.noise = max(0, self.noise - 1)
        elif tag in ("main", "article"):
            self.main = max(0, self.main - 1)
        if tag in BLOCK_TAGS:
            self._put("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
            return
        if self.skip:
            return
        self._put(data)

    def _put(self, s: str) -> None:
        if self.skip or self.noise:
            return
        self.all.append(s)
        if self.main:
            self.main_parts.append(s)


def _tidy(parts: list[str]) -> str:
    text = "".join(parts)
    lines = [re.sub(r"[ \t\r\f\v 　]+", " ", ln).strip() for ln in text.split("\n")]
    out: list[str] = []
    for ln in lines:
        if ln in ("", "-", "##", "## -"):
            if out and out[-1] != "":
                out.append("")
            continue
        out.append(ln)
    return "\n".join(out).strip()


def html_text(html: str) -> tuple[str, str]:
    """HTML → (标题, 正文)。有 <main> / <article> 且内容够多时只取那一块。"""
    p = _Text()
    try:
        p.feed(html)
        p.close()
    except Exception:  # noqa: BLE001  坏掉的 HTML：有多少算多少
        pass
    body = _tidy(p.main_parts)
    if len(body) < 200:
        body = _tidy(p.all)
    if p.desc and p.desc not in body[:500]:
        body = p.desc + "\n\n" + body
    return re.sub(r"\s+", " ", p.title).strip(), body


def _decode(raw: bytes, ctype: str) -> str:
    m = re.search(r"charset=([\w-]+)", ctype, re.I) or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", raw[:4096], re.I)
    cs = m.group(1) if m else "utf-8"
    cs = cs.decode("ascii", "ignore") if isinstance(cs, bytes) else cs
    if cs.lower() in ("gb2312", "gbk"):
        cs = "gb18030"
    try:
        text = raw.decode(cs, errors="replace")
    except LookupError:
        text = raw.decode("utf-8", errors="replace")
    return text.lstrip("﻿")   # 有的文件开头带一个看不见的 BOM


# ---- 下载 ----------------------------------------------------------------------------------------
class Reader:
    """读链接。client_factory / resolver 可以换掉（测试用）。"""

    def __init__(self, client_factory: Callable[[], httpx.Client] | None = None,
                 resolver: Callable[[str], bool] = resolve_public) -> None:
        self.client_factory = client_factory or (lambda: httpx.Client(headers={"User-Agent": UA}))
        self.resolver = resolver

    def get(self, url: str, accept: str = "") -> tuple[str, str, str]:
        """下载（自己跟跳转，每一跳都查地址）→ (最后的地址, 内容类型, 文字)。不能读抛 ValueError（原因给人看）。"""
        with self.client_factory() as c:
            for _ in range(MAX_REDIRECTS + 1):
                why = check_url(url, self.resolver)
                if why:
                    raise ValueError(why)
                headers = {"Accept": accept} if accept else {}
                with c.stream("GET", url, headers=headers, timeout=TIMEOUT, follow_redirects=False) as r:
                    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                        url = urljoin(url, r.headers["location"])
                        continue
                    if r.status_code != 200:
                        raise ValueError(t("网站回了 {code}", code=r.status_code))
                    ctype = r.headers.get("content-type", "").lower()
                    if ctype and not ctype.startswith(TEXT_TYPES):
                        raise ValueError(t("这是个文件（{type}），没读", type=ctype.split(";")[0]))
                    buf = bytearray()
                    for chunk in r.iter_bytes():
                        buf += chunk
                        if len(buf) > MAX_BYTES:
                            raise ValueError(t("网页太大了（超过 5 MB），没读"))
                    return url, ctype, _decode(bytes(buf), ctype)
            raise ValueError(t("跳转太多次了，没读"))

    def get_json(self, url: str) -> dict | list:
        _, _, text = self.get(url, "application/vnd.github+json")
        return json.loads(text)

    # -- GitHub --
    def github(self, url: str) -> tuple[str, str] | None:
        """GitHub 的仓库 / 文件 / Issue / PR：走公开接口读。不是这几种返回 None（按普通网页读）。"""
        u = urlsplit(url)
        if (u.hostname or "").lower() not in ("github.com", "www.github.com"):
            return None
        seg = [s for s in u.path.split("/") if s]
        if len(seg) < 2 or seg[0].lower() in GITHUB_RESERVED:
            return None
        owner, repo = seg[0], seg[1].removesuffix(".git")
        api = f"https://api.github.com/repos/{owner}/{repo}"
        if len(seg) >= 4 and seg[2] in ("blob", "raw"):
            raw = f"https://raw.githubusercontent.com/{owner}/{repo}/{'/'.join(seg[3:])}"
            _, _, text = self.get(raw)
            return f"{owner}/{repo} · {'/'.join(seg[4:]) or seg[3]}", text
        if len(seg) >= 4 and seg[2] in ("issues", "pull") and seg[3].isdigit():
            d = self.get_json(f"{api}/issues/{seg[3]}")
            if not isinstance(d, dict):
                return None
            kind = "PR" if seg[2] == "pull" else "Issue"
            body = f"{kind} #{seg[3]}（{d.get('state', '')}）作者 {((d.get('user') or {}).get('login') or '')}\n\n{d.get('body') or ''}"
            return f"{owner}/{repo} · {d.get('title') or ''}", body
        if len(seg) > 2 and seg[2] not in ("tree",):
            return None
        d = self.get_json(api)
        if not isinstance(d, dict):
            return None
        head = [f"仓库：{d.get('full_name') or owner + '/' + repo}"]
        if d.get("description"):
            head.append(f"简介：{d['description']}")
        facts = [f"★ {d.get('stargazers_count', 0)}", f"语言 {d.get('language') or '未知'}"]
        if d.get("license") and isinstance(d["license"], dict) and d["license"].get("spdx_id"):
            facts.append(f"许可 {d['license']['spdx_id']}")
        if d.get("pushed_at"):
            facts.append(f"最近更新 {str(d['pushed_at'])[:10]}")
        head.append(" · ".join(facts))
        if d.get("topics"):
            head.append("标签：" + "、".join(d["topics"][:10]))
        try:
            files = self.get_json(f"{api}/contents")
            if isinstance(files, list):
                names = [f.get("name", "") + ("/" if f.get("type") == "dir" else "") for f in files if isinstance(f, dict)]
                head.append("根目录：" + "  ".join(names[:80]))
        except (ValueError, httpx.HTTPError) as e:
            log.info("GitHub 文件列表没读到：%s", e)
        readme = ""
        try:
            _, _, readme = self.get(f"{api}/readme", "application/vnd.github.raw")
        except (ValueError, httpx.HTTPError) as e:
            log.info("GitHub README 没读到：%s", e)
        return d.get("full_name") or f"{owner}/{repo}", "\n".join(head) + ("\n\n## README\n" + readme if readme else "\n\n（没有 README）")

    # -- 读一个 --
    def read(self, url: str, limit: int = 0) -> dict:
        """→ {"url", "title", "text", "more"(没给的字数), "error"}。limit=0 不限。"""
        out = {"url": url, "title": "", "text": "", "more": 0, "error": ""}
        try:
            gh = self.github(url)
            if gh:
                out["title"], text = gh
            else:
                final, ctype, raw = self.get(url)
                out["url"] = final
                if "html" in ctype or (not ctype and raw.lstrip()[:200].lower().startswith(("<!doctype", "<html"))):
                    out["title"], text = html_text(raw)
                else:
                    text = raw.strip()
        except ValueError as e:
            out["error"] = str(e)
            return out
        except (httpx.HTTPError, OSError) as e:
            out["error"] = t("没连上：{e}", e=type(e).__name__)
            return out
        if not text.strip():
            out["error"] = t("网页上没读到文字（可能要登录，或者内容是程序动态加载的）")
            return out
        if limit and len(text) > limit:
            out["more"] = len(text) - limit
            text = text[:limit]
        out["text"] = text
        return out


def render(r: dict) -> str:
    """读到的一个链接 → 交给她的一段。"""
    head = f"### {r['title'] or r['url']}\n地址：{r['url']}"
    if r.get("error"):
        return head + f"\n（没读到：{r['error']}）"
    tail = f"\n……（后面还有 {r['more']} 字，超过了主人设的上限，没给你）" if r.get("more") else ""
    return head + "\n\n" + r["text"] + tail
