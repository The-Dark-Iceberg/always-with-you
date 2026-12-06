"""DeepSeek API 的几件公用小事：列出能用的模型、关掉深度思考、带回思考内容。聊天（chat.py）和整理（organize/deepseek.py）都用。

为什么要有这个文件（2026-12，按官方文档 api-docs.deepseek.com）：
- 官方会换模型名：现在列出的是 deepseek-flash / deepseek-v4-pro；旧名 deepseek-chat / deepseek-reasoner 官方已宣布停用，
  但实测（用户这台电脑）还能用。所以不写死：GET /models 拿当前列表，存一份到数据目录，界面上可以「刷新模型列表」再选。
- 新模型默认开着深度思考。思考 + 工具调用时，后面的每次请求都必须把 reasoning_content 原样带回去，否则 400。
  聊天要快、整理要省钱，所以默认关掉思考（thinking.type=disabled）；万一服务器还是回了思考内容，也照规矩带回去。
- 旧名字不发 thinking 参数：它们本来就不思考，多发一个参数可能被拒。
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import httpx

from awy import paths

log = logging.getLogger(__name__)

LEGACY_MODELS = {"deepseek-chat", "deepseek-reasoner"}   # 官方已宣布停用、不再列出的旧名字
MODEL_ID_RE = re.compile(r"[A-Za-z0-9._:\-/]{1,80}")


def request_extras(model: str) -> dict:
    """发请求时要额外带的参数：新模型关掉深度思考；旧名字什么也不加。"""
    if model in LEGACY_MODELS:
        return {}
    return {"thinking": {"type": "disabled"}}


def assistant_message(content: str, calls: list[dict], reasoning: str = "") -> dict:
    """工具调用那一轮的 assistant 消息。服务器回了思考内容就原样带上（开着思考又用工具时，不带会 400）。"""
    msg: dict = {"role": "assistant", "content": content, "tool_calls": calls}
    if reasoning:
        msg["reasoning_content"] = reasoning
    return msg


# ---- 模型列表 -----------------------------------------------------------------------------
def _cache_file() -> Path:
    return paths.agent_workdir("deepseek") / "models.json"


def cached_models() -> list[dict]:
    """上次拿到的模型列表 [{id, name, image}]；没拿过返回 []。"""
    try:
        data = json.loads(_cache_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [m for m in data if isinstance(m, dict) and isinstance(m.get("id"), str) and MODEL_ID_RE.fullmatch(m["id"])]


def fetch_models(base_url: str, api_key: str, client: httpx.Client | None = None) -> list[dict]:
    """GET /models，整理成 [{id, name, image}] 并存下来。失败抛 httpx.HTTPError / ValueError。"""
    own = client is None
    client = client or httpx.Client(timeout=httpx.Timeout(20.0))
    try:
        r = client.get(base_url.rstrip("/") + "/models", headers={"Authorization": f"Bearer {api_key}"})
        if r.status_code != 200:
            raise ValueError(f"HTTP {r.status_code}: {r.text[:200]}")
        out = []
        for m in r.json().get("data") or []:
            mid = str(m.get("id") or "")
            if not MODEL_ID_RE.fullmatch(mid):
                continue
            mods = m.get("input_modalities")
            out.append({"id": mid, "name": str(m.get("name") or mid)[:80],
                        "image": isinstance(mods, list) and "image" in mods})
    finally:
        if own:
            client.close()
    if not out:
        raise ValueError("empty model list")
    _cache_file().write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def model_state(model: str, models: list[dict] | None = None) -> str:
    """当前选的模型怎么样：ok（在列表里）/ legacy（官方旧名字，还能用但不再列出）/ missing（列表里没有了）/ unknown（还没拿过列表）。"""
    models = cached_models() if models is None else models
    if not models:
        return "unknown"
    if any(m["id"] == model for m in models):
        return "ok"
    return "legacy" if model in LEGACY_MODELS else "missing"


def vision_model(chosen: str, fallback: str, models: list[dict] | None = None) -> str:
    """带图片时用哪个模型：选的那个能看图就用它；否则用列表里第一个能看图的；没有列表时用设置里的默认（deepseek-flash）。"""
    models = cached_models() if models is None else models
    for m in models:
        if m["id"] == chosen and m.get("image"):
            return chosen
    return next((m["id"] for m in models if m.get("image")), fallback)
