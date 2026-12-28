"""Cloud instance lifecycle and native ComfyUI. Run via aigate.py mirror."""

import argparse
from contextvars import ContextVar
import hashlib
import http.client
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import time
from urllib.parse import quote, urlencode, urlsplit

MARKET_ID = 1008026699704696832
LEGACY_IDS = {1185544594928574464}  # Previously verified, for reuse only
IMAGE_NAME = "2027 ComfyUI FastUse🌟乱乱呀"
STARTUP_TIMEOUT = 300
POLL_DELAYS = (5, 10, 15)
REFRESH_INTERVAL = 60
STATE = Path.home() / ".local/share/yolain-ai-apps"
PENDING = STATE / ("creating-%s.json" % MARKET_ID)
FIELDS = "instanceId imageId imageType instanceName areaName count operationStatus chargeType skuName".split()
OFF = {"22", "26"}
GONE = {"4", "21"}
read_token = None  # Injected by the isolated credential runtime.


def show(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)


class Retry(Exception):
    """Transient failure, retry only on reads."""

    def __init__(self, message, retry_after=0):
        super().__init__(message)
        self.retry_after = retry_after


def request(
    url, payload=None, token=None, *, mime="application/json", dest=None, timeout=25
):
    u = urlsplit(url)
    headers = {}
    if token:
        if u.netloc != "waas.aigate.cc" or not u.path.startswith("/api/openapi/"):
            raise ValueError("拒绝向实例或外部地址发送算力令牌")
        headers["Authorization"] = "Bearer " + token
    if payload is not None:
        headers["Content-Type"] = mime
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, allow_nan=False).encode()
    conn = http.client.HTTPSConnection(u.hostname, u.port, timeout=timeout)
    try:
        conn.request(
            "GET" if payload is None else "POST",
            u.path + ("?" + u.query if u.query else ""),
            payload,
            headers,
        )
        res = conn.getresponse()
        if res.status in (408, 425, 429, 500, 502, 503, 504):
            delay = res.getheader("Retry-After", "").strip()
            raise Retry(f"HTTP {res.status}", int(delay) if delay.isdecimal() else 0)
        if res.status == 424 and token:
            try:
                error = json.load(res)
            except ValueError:
                error = None
            if isinstance(error, dict) and error.get("msg") == "用户凭证已过期":
                raise ValueError(
                    "算力接口 HTTP 424，用户凭证已过期。请检查算力控制台令牌。"
                )
        if not 200 <= res.status < 300:
            if res.status == 400 and u.path.endswith("/prompt"):
                try:
                    nodes = list(json.load(res).get("node_errors", {}))
                except (ValueError, AttributeError, TypeError):
                    nodes = []
                raise ValueError(f"ComfyUI 校验失败，检查节点 {nodes}")
            raise ValueError(f"HTTP {res.status}，请检查权限和服务路径，未跟随跳转")
        if dest:
            if "text/html" in res.getheader("Content-Type", ""):
                raise ValueError("文件返回了网页")
            with dest.open("xb") as out:
                try:
                    shutil.copyfileobj(res, out)
                    if not out.tell() or out.tell() != int(
                        res.getheader("Content-Length", str(out.tell()))
                    ):
                        raise ValueError("下载不完整")
                except BaseException:
                    dest.unlink(missing_ok=True)
                    raise
            return str(dest)
        try:
            return json.load(res)
        except (ValueError, UnicodeError):
            raise Retry("未返回 JSON，请检查服务是否就绪或需要网页登录") from None
    finally:
        conn.close()


def cloud(op, body=None, *, timeout=25, access_token=None, **query):
    route = {
        "balance": "user/balance",
        "imagePage": "image/page",
        "imageGet": "image/get",
    }.get(op, "instance/" + op)
    url = "https://waas.aigate.cc/api/openapi/" + route
    if query:
        url += "?" + urlencode(query)
    token = access_token or read_token()
    obj = request(url, body, token, timeout=timeout)
    if (
        not isinstance(obj, dict)
        or str(obj.get("code")) != "0"
        or obj.get("ok") is False
        or "data" not in obj
    ):
        code = obj.get("errCode") or obj.get("code") if isinstance(obj, dict) else "?"
        reason = str(obj.get("msg") or "") if isinstance(obj, dict) else ""
        reason = re.sub(
            r"https?://\S+|[A-Za-z0-9_.-]{24,}", "***", reason.replace(token, "***")
        )[:180]
        raise ValueError(f"算力 {op} 未确认成功，错误码 {code}，{reason}，先核对控制台")
    return obj["data"]


def brief(row):
    return {
        k: str(row[k]) if k.endswith("Id") else row[k]
        for k in FIELDS
        if row.get(k) is not None
    }


def instances():
    rows = {}
    total = None
    i = 1
    while True:
        data = cloud("page", {"current": i, "pageSize": 20, "operationStatus": None})
        records = data["records"]
        if not isinstance(records, list) or (
            total is not None and total != int(data["total"])
        ):
            raise ValueError("分页发生变化，请重新查重")
        total = int(data["total"])
        for row in records:
            iid = str(row["instanceId"])
            if not iid.isdecimal() or iid in rows:
                raise ValueError("实例分页重复或 ID 异常，停止租用")
            if (
                not row.get("imageId")
                or not row.get("imageType")
                or row.get("operationStatus") is None
            ):
                row = detail(iid)
            if (
                not str(row.get("imageId")).isdecimal()
                or not str(row.get("imageType")).isdecimal()
            ):
                raise ValueError("镜像信息不完整，停止租用")
            rows[iid] = brief(row)
        if len(rows) == total:
            return list(rows.values())
        if not records or len(rows) > total:
            raise ValueError("分页不完整，停止租用")
        i += 1


def detail(iid, *, timeout=25):
    d = cloud("get", instanceId=iid, timeout=timeout)
    if not isinstance(d, dict) or str(d.get("instanceId")) != iid:
        raise ValueError("实例详情 ID 不匹配")
    return d


def latest(area, sku):
    seen = set()
    versions = {}
    total = None
    page = 1
    while True:
        data = cloud(
            "imagePage",
            dict(
                current=page,
                pageSize=20,
                areaName=area,
                skuName=sku,
                imageType="2",
                imageName=IMAGE_NAME,
            ),
        )
        rows = data["records"]
        count = int(data["total"])
        if total is not None and total != count:
            raise ValueError("镜像列表发生变化，请重新查询")
        total = count
        for row in rows:
            wid = int(row["worksId"])
            if wid in seen or wid <= 0 or wid == MARKET_ID:
                raise ValueError("镜像 worksId 重复或无效")
            seen.add(wid)
            if (
                row.get("name") != IMAGE_NAME
                or row.get("areaName") != area
                or str(row.get("imageType")) != "2"
                or str(row.get("status")) != "1"
            ):
                continue
            version = row.get("imageVersion") or ""
            if not re.fullmatch(r"[vV]?\d+\.\d+\.\d+", version):
                continue
            key = tuple(map(int, version.lstrip("vV").split(".")))
            if key in versions:
                raise ValueError("同版本存在多个 worksId，停止自动选择")
            versions[key] = dict(
                marketId=str(MARKET_ID),
                imageName=IMAGE_NAME,
                version=version,
                worksId=str(wid),
                areaName=area,
                skuName=sku,
                imageChargeInfo=row.get("imageChargeInfo"),
            )
        if len(seen) == total:
            break
        if not rows or len(seen) > total:
            raise ValueError("镜像分页不完整")
        page += 1
    if not versions:
        raise ValueError("该区域和 SKU 未找到同名可用稳定版本，停止新租")
    return versions[max(versions)]


# Scope the user's provenance confirmation to one CLI invocation.
PERSONAL = ContextVar("confirmed_fastuse_image", default=None)


def personal_images():
    images = {}
    total = None
    page = 1
    while True:
        data = cloud("imagePage", dict(current=page, pageSize=20, imageType="3"))
        if total is not None and int(data["total"]) != total:
            raise ValueError("个人镜像列表已变化，请重新查询")
        total = int(data["total"])
        for row in data["records"]:
            wid = str(row["worksId"])
            if (
                str(row["imageType"]) != "3"
                or not wid.isdecimal()
                or int(wid) <= 0
                or wid in images
            ):
                raise ValueError("个人镜像类型或 ID 异常")
            images[wid] = dict(
                worksId=wid,
                imageType="3",
                name=row["name"],
                areaName=row["areaName"],
                status=str(row["status"]),
                imageChargeInfo=row.get("imageChargeInfo"),
            )
        if len(images) == total:
            return images
        if not data["records"] or len(images) > total:
            raise ValueError("个人镜像分页异常")
        page += 1


def target(row):
    if PERSONAL.get():
        return (
            str(row.get("imageType")) == "3"
            and str(row.get("imageId")) == PERSONAL.get()
        )
    if str(row.get("imageType")) != "2":
        return False
    wid = int(row["imageId"])
    if wid in LEGACY_IDS or wid == MARKET_ID:
        return True
    info = cloud("imageGet", dict(imageId=wid, imageType="2"))
    if str(info.get("worksId")) != str(wid) or not info.get("name"):
        raise ValueError("无法核对已有实例镜像，停止自动分配")
    return info["name"] == IMAGE_NAME and str(info.get("imageType")) == "2"


def checked(iid, *, timeout=25):
    d = detail(iid, timeout=timeout)
    if not target(d):
        raise ValueError("实例不属于指定镜像")
    return d


def status(iid, *, timeout=25):
    return str(cloud("status", instanceId=iid, timeout=timeout))


def ensure(a):
    personal = PERSONAL.get()
    if personal and a.apply and getattr(a, "expect_works_id", None) != personal:
        raise ValueError("请用 --expect-works-id 锁定预览的个人镜像 ID")
    # Take an exclusive local reservation before the final list to close local races.
    if a.apply:
        STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            with PENDING.open("x") as f:
                json.dump({"time": int(time.time())}, f)
        except FileExistsError:
            raise ValueError(
                f"存在未核实的创建记录 {PENDING}，先查 instances 和控制台，勿重复创建"
            )
    uncertain = False
    created = False
    try:
        matches = [
            r
            for r in instances()
            if target(r) and str(r["operationStatus"]) not in GONE
        ]
        if len(matches) > 1:
            show({"matches": matches})
            raise ValueError("多个同镜像实例，请按 ID 选择，未开机或新租")
        if matches:
            row = matches[0]
            iid = row["instanceId"]
            st = status(iid)
            show({"reuse": row, "status": st})
            constraints = {"areaName": a.area, "skuName": a.sku, "count": a.count}
            if any(v is not None for v in constraints.values()):
                actual = {**row, **brief(checked(iid))}
                conflicts = [
                    k
                    for k, v in constraints.items()
                    if v is not None and str(actual.get(k)) != str(v)
                ]
                if conflicts:
                    raise ValueError(
                        f"已有同镜像实例 {iid}，{conflicts} 不匹配或无法核实，未开机或新租"
                    )
            if st in GONE:
                raise ValueError("状态已变化，请重新查重")
            if st in OFF:
                show({"plan": "open", "instanceId": iid})
                if a.apply:
                    checked(iid)
                    cloud("open", instanceId=iid)
            elif st not in {"1", "2", "8", "9", "13", "19", "20"}:
                raise ValueError("当前状态暂不能复用，未新租")
            if a.apply:
                return iid, None if st in OFF else st
            return
        if not a.area or not a.sku:
            return show(
                {
                    "plan": "需要新租，请根据 skus 指定 --area 和 --sku",
                    **(
                        {"personalId": personal}
                        if personal
                        else {"marketId": str(MARKET_ID)}
                    ),
                }
            )
        a.count = a.count or 1
        options = cloud("skuList", areaName=a.area)
        sku = next(
            (s for s in options if s["skuName"] == a.sku and s["areaName"] == a.area),
            None,
        )
        if not sku or a.count > int(sku["maxGpuCount"]):
            raise ValueError("区域、SKU 或数量不可用")
        if personal:
            selected = personal_images().get(personal)
            if (
                not selected
                or selected["areaName"] != a.area
                or selected["status"] != "1"
            ):
                raise ValueError("个人镜像不存在、区域不符或保存状态未就绪")
        else:
            selected = latest(a.area, a.sku)
        wid = int(selected["worksId"])
        body = dict(
            areaName=a.area,
            skuName=a.sku,
            count=a.count,
            imageId=wid,
            imageType="3" if personal else "2",
            instanceName="Yolain ComfyUI",
        )
        show(
            {
                "plan": "start",
                **selected,
                "request": dict(body, imageId=str(wid)),
                "priceRaw": sku["price"],
            }
        )
        if not a.apply:
            return
        if (
            getattr(a, "expect_works_id", None)
            and a.expect_works_id != selected["worksId"]
        ):
            raise ValueError("镜像版本已变化，请重新预览")
        if str(
            (selected.get("imageChargeInfo") or {}).get("chargeType")
        ) != "0" and not getattr(a, "expect_works_id", None):
            raise ValueError(
                "镜像收费或收费未知，请核实后用 --expect-works-id 指定预览的版本"
            )
        uncertain = True
        d = cloud("start", body)
        iid = str(d["instanceId"])
        if not iid.isdecimal():
            raise ValueError("未能确认新实例 ID")
        show({"created": iid})
        PENDING.write_text(json.dumps({"instanceId": iid}))
        # Discover immediately. Reconcile the guard once after discovery, not in a page loop.
        created = True
        return iid, "2" if str(d.get("operationStatus")) == "2" else None
    finally:
        if a.apply and not uncertain:
            PENDING.unlink(missing_ok=True)
        if uncertain and not created:
            print(
                "创建结果待核对，已保留防重记录。请查控制台与 instances，禁止重试创建。",
                file=sys.stderr,
            )


def control(a):
    row = checked(a.id)
    st = status(a.id)
    op = a.action
    if (
        st in GONE
        or (op == "open" and st not in OFF)
        or (op not in ("open", "release") and st != "2")
    ):
        raise ValueError(f"状态 {st} 不支持此操作")
    body = None
    if op == "release" and a.apply and a.confirm != a.id:
        raise ValueError("释放不可逆，须用 --confirm 再次指定实例 ID")
    if op == "idle":
        op = "setTimerStop"
        body = dict(
            instanceId=int(a.id),
            stopType="2",
            utilizationRate=a.rate,
            leisureTime=a.minutes,
        )
    if op == "timer":
        from datetime import datetime

        if not a.at:
            raise ValueError(
                "请指定平台时间 --at 'YYYY-MM-DD HH:MM:SS'，至少提前 10 分钟"
            )
        datetime.strptime(a.at, "%Y-%m-%d %H:%M:%S")
        op = "setTimerStop"
        body = dict(instanceId=int(a.id), stopType="1", closeTime=a.at)
    if op == "renew":
        limits = {"0": 24, "1": 365, "2": 52, "3": 12}
        if (
            str(row.get("chargeType")) not in {"1", "2", "3", "4"}
            or not a.unit
            or not a.times
            or not 1 <= a.times <= limits[a.unit]
        ):
            raise ValueError("须为运行中的周期实例，指定有效 --unit 和 --times")
        op = "reOrder"
        body = dict(instanceId=int(a.id), type=a.unit, rentTimes=a.times)
    show({"plan": op, "instance": brief(row), "status": st, "body": body})
    if a.apply:
        if body:
            cloud(op, body)
        else:
            cloud(op, instanceId=a.id)
        show({"accepted": op, "instanceId": a.id})


def endpoints(row):
    result = []
    for tool in row.get("instanceUtilList") or []:
        if str(tool.get("httpType")) == "2" or str(tool.get("protocol")).upper() in {
            "TCP",
            "SSH",
            "UDP",
        }:
            continue
        name = (str(tool.get("name")) + str(tool.get("alias"))).lower().replace(" ", "")
        if str(tool.get("port")) != "8188" and (
            "comfyui" not in name or str(tool.get("port")) == "5006"
        ):
            continue
        host = tool.get("host")
        if not host:
            continue
        u = urlsplit(host if "://" in host else "https://" + host)
        if (
            not u.hostname
            or not u.hostname.endswith(".aigate.cc")
            or u.username is not None
            or u.query
            or u.fragment
            or not re.fullmatch(r"[\w.-]+(:\d+)?", u.netloc)
            or ".." in u.path
            or not re.fullmatch(r"[/\w.-]*", u.path)
        ):
            continue
        ports = [u.port]
        port = str(tool.get("instancePort", ""))
        if not u.port and port.isdigit() and 0 < int(port) < 65536 and port != "443":
            ports.append(int(port))
        for p in ports:
            base = "https://" + u.hostname + (f":{p}" if p else "") + u.path.rstrip("/")
            if base not in result:
                result.append(base)
    return result


class Comfy:
    def __init__(self, base):
        self.base = base

    def call(self, path, body=None, **kwargs):
        return request(self.base + "/" + path, body, **kwargs)

    def files(self, *, timeout=10):
        data = self.call(
            "userdata?dir=workflows&recurse=true&full_info=true", timeout=timeout
        )
        if not isinstance(data, list):
            raise Retry("未取得工作流列表")
        paths = [item["path"] if isinstance(item, dict) else item for item in data]
        return sorted(
            p.replace("\\", "/") for p in paths if p.lower().endswith(".json")
        )

    def workflow(self, path):
        if any(part in ("", ".", "..") for part in path.split("/")) or "\\" in path:
            raise ValueError("需要列表中的完整相对路径")
        return self.call("userdata/" + quote("workflows/" + path, safe=""))


NETWORK = (Retry, OSError, http.client.HTTPException)


def ready(iid, wait, *, listing=True, initial_status=None):
    """Start immediately. A zero timeout requests one pass, without retries."""
    deadline = time.monotonic() + wait
    st = initial_status
    last = ""
    candidates = []
    next_refresh = 0
    confirmed = None
    attempt = 0
    index = 0

    def budget(limit):
        if wait == 0:
            return limit
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise Retry("已达到等待上限")
        return min(limit, remaining)

    while attempt == 0 or time.monotonic() < deadline:
        retry_after = 0
        try:
            if st is None or (
                st == "2" and candidates and time.monotonic() >= next_refresh
            ):
                st = status(iid, timeout=budget(10))
                candidates = []
                confirmed = None
            if st in GONE:
                raise ValueError(f"实例 {iid} 已释放或清理")
            last = "实例状态 " + st
            if st == "2":
                if not candidates:
                    urls = endpoints(checked(iid, timeout=budget(10)))
                    candidates = [
                        url + suffix for url in urls for suffix in ("/api", "")
                    ]
                    next_refresh = time.monotonic() + REFRESH_INTERVAL
                if not candidates:
                    last = "尚无可信的 ComfyUI HTTPS 工具地址，请核对 8188 端口"
                    st = None
                else:
                    # One candidate per round. Once verified, only retry the directory.
                    c = confirmed or Comfy(candidates[index % len(candidates)])
                    try:
                        if confirmed is None:
                            index += 1
                            stats = c.call("system_stats", timeout=budget(6))
                            if (
                                not isinstance(stats, dict)
                                or not {"system", "devices"} <= stats.keys()
                            ):
                                raise Retry("未识别到 ComfyUI")
                            confirmed = c
                        paths = c.files(timeout=budget(10)) if listing else []
                        return c, paths
                    except ValueError as e:
                        last = str(e)
            elif st in {"1", "8", "9", "13", "19", "20", "22", "26"}:
                st = None
            else:
                raise ValueError("请先核对实例，" + last)
        except NETWORK as e:
            last = str(e)
            if isinstance(e, Retry):
                retry_after = e.retry_after
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        delay = POLL_DELAYS[min(attempt, len(POLL_DELAYS) - 1)]
        time.sleep(min(max(delay, retry_after), remaining))
        attempt += 1
    raise ValueError(
        f"实例 {iid} 尚未就绪，{last}。可能仍在计费，请按原 ID 续查，勿重新租用。"
    )


def reconcile_creation(iid):
    """Keep the guard if the list is stale or unavailable."""
    try:
        if (
            not PENDING.exists()
            or json.loads(PENDING.read_text()).get("instanceId") != iid
        ):
            return
        if any(r["instanceId"] == iid and target(r) for r in instances()):
            if json.loads(PENDING.read_text()).get("instanceId") == iid:
                PENDING.unlink(missing_ok=True)
            return
    except (
        Retry,
        OSError,
        http.client.HTTPException,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
    ):
        pass
    print(
        f"实例 {iid} 尚未在列表中确认，已保留防重记录。请按 ID 续查。", file=sys.stderr
    )


def prompt_of(data):
    for g in (data.get("prompt"), data):
        if (
            isinstance(g, dict)
            and g
            and all(
                isinstance(n, dict)
                and isinstance(n.get("inputs"), dict)
                and n.get("class_type")
                for n in g.values()
            )
        ):
            return g


def describe(data, full=False):
    result = {"format": "UI" if isinstance(data.get("nodes"), list) else "unknown"}
    notes = []
    nodes = []
    for k in ("description", "intro"):
        for section in (data, data.get("extra") or {}):
            if isinstance(section.get(k), str):
                notes.append(section[k])
    for n in data.get("nodes", []):
        if n["type"].lower() in ("note", "markdownnote", "markdown note", "stickynote"):
            notes.extend(
                s for s in (n.get("widgets_values") or []) if isinstance(s, str)
            )
        elif full:
            nodes.append([n["id"], n["type"], n.get("title"), n.get("mode", 0)])
    g = prompt_of(data)
    if g:
        result["format"] = "API"
        for node, n in g.items():
            title = (n.get("_meta") or {}).get("title")
            if "note" in n["class_type"].lower():
                notes.extend(v for v in n["inputs"].values() if isinstance(v, str))
            if full:
                nodes.append(
                    [
                        node,
                        n["class_type"],
                        title,
                        {
                            k: type(v).__name__
                            for k, v in n["inputs"].items()
                            if not link(v, g)
                        },
                    ]
                )
    result["description"] = "\n".join(dict.fromkeys(notes))[: 12000 if full else 500]
    if full:
        result["nodes"] = nodes
    return result


def link(value, g):
    return (
        isinstance(value, list)
        and len(value) == 2
        and str(value[0]) in g
        and isinstance(value[1], int)
    )


def upload(c, path):
    boundary = secrets.token_hex(16)
    name = secrets.token_hex(10) + path.suffix.lower()
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: {mime}\r\n\r\n'
    ).encode()
    data = head + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    result = c.call(
        "upload/image",
        data,
        mime="multipart/form-data; boundary=" + boundary,
        timeout=180,
    )
    return "/".join(filter(None, [result.get("subfolder"), result["name"]]))


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def load_prompt(data, a):
    g = prompt_of(data)
    if a.compiled:
        packet = json.loads(a.compiled.read_text(encoding="utf-8"))
        if (
            packet["sha256"] != digest(data)
            or packet["path"] != a.path
            or packet["instanceId"] != a.id
        ):
            raise ValueError("编译版本、实例或路径不匹配，请重新读取工作流")
        g = prompt_of(packet["prompt"])
    if not g:
        raise ValueError(
            "编辑器工作流需先通过镜像前端 graphToPrompt 转换，见 references/mirror.md"
        )
    return g


def prepare(g, changes):
    if not isinstance(changes, dict):
        raise ValueError("修改文件必须是节点 ID 到输入字段的映射")
    uploads = []
    for nid, edits in changes.items():
        if nid not in g or not isinstance(edits, dict):
            raise ValueError(f"无效节点 {nid}")
        fields = g[nid]["inputs"]
        for key, value in edits.items():
            if key not in fields or link(fields[key], g):
                raise ValueError(f"{nid}.{key} 不存在或已连线，请改上游输入")
            old = fields[key]
            if (
                isinstance(value, dict)
                and set(value) == {"$file"}
                and isinstance(old, str)
            ):
                path = Path(value["$file"]).expanduser()
                if not path.is_file() or not re.fullmatch(
                    r"\.[A-Za-z0-9]+", path.suffix
                ):
                    raise ValueError(f"素材文件无效 {nid}.{key}")
                uploads.append((nid, key, path))
            elif type(value) in (int, float, str, bool) and (
                type(value) is type(old) or type(old) is float and type(value) is int
            ):
                fields[key] = value
            else:
                raise ValueError(f"{nid}.{key} 值类型不匹配或不支持复杂控件")
    return uploads


def history(c, pid, wait, directory):
    if not re.fullmatch(r"[\w-]+", pid):
        raise ValueError("prompt_id 无效，请核对队列")
    end = time.monotonic() + wait
    while True:
        try:
            h = c.call("history/" + quote(pid)).get(pid)
        except NETWORK:
            h = None
        if h:
            state = h.get("status") or {}
            outputs = []
            for node, values in (h.get("outputs") or {}).items():
                for kind, items in values.items():
                    if not isinstance(items, list):
                        continue
                    for item in items:
                        if isinstance(item, str) and kind == "text":
                            outputs.append({"node": node, "text": item})
                        if not isinstance(item, dict) or not item.get("filename"):
                            continue
                        params = {
                            k: item.get(k, "")
                            for k in ("filename", "subfolder", "type")
                        }
                        params["type"] = params["type"] or "output"
                        route = "view?" + urlencode(params)
                        out = {
                            "node": node,
                            "kind": kind,
                            **params,
                            "view": c.base + "/" + route,
                        }
                        if directory and params["type"] == "output":
                            directory.mkdir(parents=True, exist_ok=True)
                            fname = Path(params["filename"]).name
                            out["local"] = c.call(
                                route,
                                dest=directory / f"{pid}-{len(outputs)}-{fname}",
                                timeout=180,
                            )
                        outputs.append(out)
            show(
                {
                    "prompt_id": pid,
                    "status": state.get("status_str", "unknown"),
                    "completed": state.get("completed"),
                    "outputs": outputs,
                }
            )
            if state.get("status_str") == "error":
                raise ValueError("工作流执行失败，请检查该任务节点错误")
            return
        left = end - time.monotonic()
        if left <= 0:
            return show(
                {
                    "prompt_id": pid,
                    "status": "尚无可读取的历史记录，请按 ID 续查，勿重提",
                }
            )
        time.sleep(min(5, left))


def execute(a):
    personal = getattr(a, "confirmed_fastuse_id", None)
    if personal is not None and not re.fullmatch(r"[1-9][0-9]*", personal):
        raise ValueError("个人镜像 ID 应为正整数")
    token = PERSONAL.set(personal)
    try:
        return execute_selected(a)
    finally:
        PERSONAL.reset(token)


def execute_selected(a):
    if a.command == "personal":
        return show(
            {"images": list(personal_images().values()), "fastUseOrigin": "未核实"}
        )
    cmd = a.command
    if cmd == "latest":
        return show(latest(a.area, a.sku))
    if cmd == "instances":
        rows = instances()
        return show(
            {
                "instances": [dict(r, match=target(r)) for r in rows],
                "pending": PENDING.exists(),
            }
        )
    if cmd == "skus":
        return show(cloud("skuList", areaName=a.area))
    if cmd == "balance":
        return show({"balanceRaw": cloud("balance", {})["balance"]})
    if cmd == "control":
        return control(a)
    if cmd == "info":
        d = detail(a.id)
        return show(
            {
                "instance": brief(d),
                "status": status(a.id),
                "match": target(d),
                "candidates": endpoints(d),
            }
        )
    initial_status = None
    if cmd == "ensure":
        plan = ensure(a)
        if not plan:
            return
        a.id, initial_status = plan
    c, paths = ready(
        a.id, a.timeout, listing=cmd != "history", initial_status=initial_status
    )
    url = c.base.removesuffix("/api") + "/"
    if cmd in ("ensure", "workflows"):
        show({"instanceId": a.id, "comfyUrl": url, "api": c.base, "workflows": paths})
        reconcile_creation(a.id)
        if getattr(a, "describe", False):
            for path in paths:
                try:
                    show({"path": path, **describe(c.workflow(path))})
                except (
                    Retry,
                    ValueError,
                    KeyError,
                    TypeError,
                    AttributeError,
                    OSError,
                    http.client.HTTPException,
                ):
                    show({"path": path, "error": "无法读取说明"})
        return
    if cmd == "history":
        return history(c, a.prompt_id, a.wait, a.out)
    if a.path not in paths:
        raise ValueError("工作流不在当前实例列表，请用完整相对路径")
    data = c.workflow(a.path)
    if cmd == "inspect":
        report = describe(load_prompt(data, a) if a.compiled else data, True)
        if a.export_ui:
            if report["format"] != "UI" or a.compiled:
                raise ValueError("仅编辑器工作流需要导出")
            with open(
                a.export_ui,
                "x",
                encoding="utf8",
                opener=lambda p, f: os.open(p, f, 0o600),
            ) as f:
                json.dump(
                    dict(
                        url=url,
                        instanceId=a.id,
                        path=a.path,
                        sha256=digest(data),
                        workflow=data,
                    ),
                    f,
                )
        return show({"path": a.path, "sha256": digest(data), **report})
    if a.expect and a.expect != digest(data):
        raise ValueError("工作流已发生变化，请重新检查和预览")
    g = load_prompt(data, a)
    changes = json.loads(a.params.read_text(encoding="utf-8")) if a.params else {}
    uploads = prepare(g, changes)
    types = {n["class_type"] for n in g.values()}
    info = c.call("object_info", timeout=60)
    missing = types - set(info)
    if missing:
        raise ValueError(f"镜像缺少节点 {sorted(missing)}")
    for nid, edits in changes.items():
        node = g[nid]
        spec = info[node["class_type"]].get("input", {})
        for key in edits:
            rule = spec.get("required", {}).get(key) or spec.get("optional", {}).get(
                key
            )
            if not rule:
                continue
            value = node["inputs"][key]
            if (
                isinstance(value, (int, float))
                and len(rule) > 1
                and isinstance(rule[1], dict)
            ):
                limit = rule[1]
                if value < limit.get("min", value) or value > limit.get("max", value):
                    raise ValueError(f"{nid}.{key} 超出范围")
            if (
                isinstance(rule[0], list)
                and not isinstance(edits[key], dict)
                and value not in rule[0]
            ):
                raise ValueError(f"{nid}.{key} 不在可选值中")
    show(
        {
            "instanceId": a.id,
            "path": a.path,
            "sha256": digest(data),
            "nodes": len(g),
            "changes": {k: list(v) for k, v in changes.items()},
            "uploads": len(uploads),
            "submit": a.submit,
        }
    )
    if not a.submit:
        return
    for nid, key, path in uploads:
        g[nid]["inputs"][key] = upload(c, path)
    client = secrets.token_hex(16)
    show(
        {
            "client_id": client,
            "notice": "若提交响应不明，按 client_id 核对队列和历史，勿重复提交",
        }
    )
    res = c.call("prompt", {"prompt": g, "client_id": client}, timeout=120)
    pid = res["prompt_id"]
    show({"instanceId": a.id, "prompt_id": pid})
    history(c, pid, a.wait, a.out)


def main(argv):
    parser = argparse.ArgumentParser(prog="aigate.py mirror", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("auth", help="setup / check / verify / set / delete")
    lookup = sub.add_parser("latest")
    lookup.add_argument("--area", default="华东一区")
    lookup.add_argument("--sku", default="5090-32GB")
    sub.add_parser("personal", help="列出个人镜像，来源需另行确认")

    def add_personal_option(parser):
        parser.add_argument(
            "--confirmed-fastuse-id", help="仅填用户确认基于 FastUse 创建的个人镜像 worksId"
        )

    add_personal_option(sub.add_parser("instances"))
    sub.add_parser("balance")
    sub.add_parser("skus").add_argument("area")
    for name in ("info", "control", "ensure", "workflows", "inspect", "run", "history"):
        p = sub.add_parser(name)
        add_personal_option(p)
        if name != "ensure":
            p.add_argument("id")
        if name in ("control", "ensure"):
            p.add_argument("--apply", action="store_true", help="实际执行，可能计费或中断服务")
        if name == "control":
            p.add_argument(
                "action",
                choices=[
                    "open",
                    "close",
                    "restart",
                    "release",
                    "idle",
                    "timer",
                    "renew",
                ],
            )
            p.add_argument("--confirm")
            p.add_argument("--at")
            p.add_argument("--rate", type=int, choices=[10, 30, 50], default=10)
            p.add_argument("--minutes", type=int, choices=[30, 60], default=30)
            p.add_argument("--unit", choices=["0", "1", "2", "3"])
            p.add_argument("--times", type=int)
        if name == "ensure":
            p.add_argument("--expect-works-id")
            p.add_argument("--area")
            p.add_argument("--sku")
            p.add_argument("--count", type=int, choices=range(1, 9))
        if name not in ("control", "info"):
            p.add_argument(
                "--timeout",
                type=int,
                default=STARTUP_TIMEOUT if name in ("ensure", "workflows") else 60,
                help="就绪等待上限（秒），默认 %(default)s，0 仅检查一轮",
            )
        if name == "workflows":
            p.add_argument("--describe", action="store_true")
        if name in ("inspect", "run"):
            p.add_argument("path")
            p.add_argument("--compiled", type=Path)
        if name == "inspect":
            p.add_argument("--export-ui", type=Path)
        if name == "run":
            p.add_argument("--expect", help="核对预览时的工作流 sha256")
            p.add_argument("--params", type=Path)
            p.add_argument("--submit", action="store_true")
        if name == "history":
            p.add_argument("prompt_id")
        if name in ("run", "history"):
            p.add_argument("--wait", type=int, default=1800 if name == "run" else 0)
            p.add_argument("--out", type=Path)
    a = parser.parse_args(argv)
    if getattr(a, "timeout", 0) < 0 or getattr(a, "wait", 0) < 0:
        parser.error("等待时长不能为负")
    if hasattr(a, "id") and not a.id.isdecimal():
        parser.error("实例 ID 应为数字")
    try:
        execute(a)
    except (AttributeError, KeyError, TypeError, IndexError) as err:
        raise ValueError(
            "接口或文件结构异常，请核对版本和控制台，勿重复发送写请求"
        ) from err
    except NETWORK as err:
        raise ValueError(f"通信未完成 {err}，写入结果需核对，勿自动重试") from None
