"""Validated Studio metadata. No credentials, scripts or endpoint overrides."""

import http.client
import json
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlsplit

DEFAULT = Path(__file__).resolve().parents[1] / "apps.json"
CACHE = Path.home() / ".local/share/yolain-ai-apps/studio-catalog.json"
GITHUB = "https://raw.githubusercontent.com/yolain/yolain-ai-apps/main/apps.json"
LIMIT = 1024 * 1024


def validate(data):
    if (
        not isinstance(data, dict)
        or data.get("schema") != 1
        or not isinstance(data.get("apps"), list)
        or not data["apps"]
    ):
        raise ValueError("需要 schema=1 的非空 apps 清单")
    result = {}
    ids = set()
    for app in data["apps"]:
        if not isinstance(app, dict) or any(
            not isinstance(app.get(k), str)
            for k in ("code", "name", "description", "mode", "appId")
        ):
            raise ValueError("应用的编号、名称、说明、模式、appId 须为字符串")
        code = app["code"]
        aid = app["appId"]
        if (
            not re.fullmatch("[A-Za-z0-9_-]{1,48}", code)
            or not re.fullmatch("[0-9]{1,20}", aid)
            or code in result
            or aid in ids
        ):
            raise ValueError("应用编号或 appId 无效或重复")
        if (
            not app["name"].strip()
            or not app["name"].isprintable()
            or not app["description"].isprintable()
        ):
            raise ValueError("应用名称及说明应为单行文本")
        if app["mode"] not in ("reference", "video", "custom"):
            raise ValueError("未知应用模式")
        if app["mode"] != "custom":
            for k in ("maxImages", "maxSeconds", "maxAudio"):
                if type(app.get(k)) is not int or app[k] < (
                    0 if k == "maxAudio" else 1
                ):
                    raise ValueError("应用素材或时长限制无效")
            if app["mode"] == "video" and app["maxAudio"]:
                raise ValueError("video 模式不支持音频")
        result[code] = app
        ids.add(aid)
    return result


def fetch(url):
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or u.netloc not in ("raw.githubusercontent.com", "gitee.com")
        or u.query
        or u.fragment
        or not u.path.endswith(".json")
        or (u.netloc == "gitee.com" and "/raw/" not in u.path)
    ):
        raise ValueError(
            "请使用 GitHub 或 Gitee 的公开 HTTPS JSON 原始文件链接，不含令牌"
        )
    conn = http.client.HTTPSConnection(u.hostname, timeout=5)
    try:
        conn.request("GET", u.path, headers={"Accept": "application/json, text/plain"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"清单 HTTP {response.status}，未跟随跳转")
        raw = response.read(LIMIT + 1)
    finally:
        conn.close()
    if len(raw) > LIMIT:
        raise ValueError("清单超过 1 MiB")
    return json.loads(raw.decode("utf-8-sig"))


def bundled():
    return validate(json.loads(DEFAULT.read_text(encoding="utf-8-sig")))


def load(*, offline=False, source=None):
    if offline:
        return bundled()
    if source:
        # Save an explicit override only after the full document validates.
        apps = validate(fetch(source))
        CACHE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", dir=CACHE.parent, encoding="utf8", delete=False
        ) as f:
            json.dump(dict(url=source), f)
        Path(f.name).replace(CACHE)
        return apps
    try:
        url = GITHUB
        if CACHE.exists():
            settings = json.loads(CACHE.read_text(encoding="utf8"))
            if isinstance(settings, dict) and isinstance(settings.get("url"), str):
                url = settings["url"]
        return validate(fetch(url))
    except (OSError, ValueError, http.client.HTTPException, RecursionError) as exc:
        print(
            f"远程应用清单读取失败（{type(exc).__name__}），已回退到技能内 apps.json。",
            file=sys.stderr,
        )
        return bundled()
