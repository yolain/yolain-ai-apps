"""AIGate Studio workflow client. Python 3.9+, native credential store."""
import argparse
from datetime import datetime
import getpass
import warnings
import subprocess
import http.client
import json
import mimetypes
from pathlib import Path
import re
import secrets
import sys
import time
from urllib.parse import urlencode, urlsplit

ROOT = "/api/comfyui/open/v1/comfyui_workflow/"
FORMATS = dict(image="png jpg jpeg gif webp bmp", video="mp4 webm mov", audio="mp3 wav m4a")


BALANCE = "/api/comfyui/open/v1/points/balance"
QUEUE = "/api/comfyui/open/v1/comfyui_queue/num"
SERVICE = "yolain-ai-apps"
ACCOUNT = "aigate"
MIRROR = False
TOKEN_KIND = "工作流"
TOKEN_HELP = "还没有 Token？请前往 https://studio.aigate.cc/dashboard/token?channel=E4LLXCB5 创建。"
VENV = Path.home() / ".local" / "share" / SERVICE / "venv"
PYTHON = VENV / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def use_native_runtime():
    if Path(sys.prefix) == VENV and sys.flags.isolated:
        return
    if not PYTHON.is_file():
        raise ValueError("请先按 references/aigate.md 安装凭证组件")
    sys.exit(subprocess.call([str(PYTHON), "-I", str(Path(__file__).resolve()), *sys.argv[1:]]))


def credential(operation, *args):
    try:
        if sys.platform == "darwin":
            from keyring.backends.macOS import Keyring
        elif sys.platform == "win32":
            from keyring.backends.Windows import WinVaultKeyring as Keyring
        elif sys.platform.startswith("linux"):
            from keyring.backends.SecretService import Keyring
        else:
            raise RuntimeError
        return getattr(Keyring(), operation)(SERVICE, ACCOUNT, *args)
    except Exception:
        raise ValueError("系统凭证管理不可用，请检查 keyring 安装、解锁状态和访问权限。") from None


def validate_token(value):
    if not value or not re.fullmatch(r"[!-~]+", value):
        command = "mirror auth setup" if MIRROR else "auth setup"
        raise ValueError(f"令牌为空或格式错误。{TOKEN_HELP} 已有 Token 请用 {command} 配置。")
    return value


def read_token():
    return validate_token(credential("get_password"))


def token_dialog():
    title = "Yolain AI Apps · AIGate"
    verb = "替换现有" if credential("get_password") is not None else "保存"
    prompt = f"请输入云扉{TOKEN_KIND} API Token（无需 Bearer）。确认后将{verb}本机系统凭证。\n\n{TOKEN_HELP}"
    if sys.platform == "darwin":
        script = (f'activate\nset reply to display dialog "{prompt}" with title "{title}" '
                  'default answer "" with hidden answer buttons {"取消", "保存"} '
                  'default button "保存" cancel button "取消" giving up after 300\n'
                  'if gave up of reply then return ""\n')
        script += "return text returned of reply"
        result = subprocess.run(["/usr/bin/osascript", "-e", script],
                                capture_output=True, check=False)
        if result.returncode and b"-128" not in result.stderr:
            raise ValueError("无法打开系统输入窗口，请在本机终端使用 auth set。")
        value = result.stdout.decode("utf-8") if not result.returncode else ""
    else:
        try:
            import tkinter as tk
            from tkinter.simpledialog import askstring
            root = tk.Tk()
            root.withdraw()
            try:
                value = askstring(title, prompt, show="*", parent=root)
            finally:
                root.destroy()
        except Exception:
            raise ValueError("无法打开输入窗口，请检查 Tk 或在本机终端使用 auth set。") from None
    if not value or not value.strip():
        raise ValueError("已取消、超时或未输入，凭证未更改。")
    return validate_token(value.strip())


def auth(action):
    if action == "check":
        read_token()
        print("系统凭证可读取，未验证云端授权。")
    elif action == "verify":
        if MIRROR:
            import mirror
            mirror.cloud("page", {"current": 1, "pageSize": 1})
            print("云扉算力实例列表接口已接受当前凭证。")
        else:
            api(BALANCE)
            print("云扉积分查询接口已接受当前凭证。")
    elif action == "delete":
        if credential("get_password") is not None:
            credential("delete_password")
            if credential("get_password") is not None:
                raise ValueError("未能确认删除，请检查系统凭证管理器。")
        print("本机已无云扉算力凭证，Studio 凭证未更改。" if MIRROR else "本机已无云扉工作流凭证。")
    else:
        if action == "setup":
            token = token_dialog()
        else:
            if not sys.stdin.isatty():
                raise ValueError("请在本人交互式终端运行 auth set。")
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                try:
                    token = validate_token(getpass.getpass(f"{TOKEN_HELP}\n云扉令牌（输入隐藏）：").strip())
                except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
                    raise ValueError("安全输入已取消或不可用。") from None
        if MIRROR:
            import mirror
            mirror.cloud("page", {"current": 1, "pageSize": 1}, access_token=token)
        credential("set_password", token)
        if not secrets.compare_digest(read_token(), token):
            raise ValueError("写入后验证失败。")
        print("云扉凭证已保存到系统凭证管理器并通过回读验证。")


def show(value):
    print(json.dumps(value, ensure_ascii=False, indent=2), flush=True)


def api(path, body=None, mime="application/json", **query):
    headers = {}
    if path.startswith(ROOT) or path in (BALANCE, QUEUE):
        token = read_token()
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        headers["Content-Type"] = mime
    if query:
        path += "?" + urlencode(query)
    conn = http.client.HTTPSConnection("studio.aigate.cc", timeout=120)
    try:
        conn.request("GET" if body is None else "POST", path, body, headers)
        res = conn.getresponse()
        if res.status != 200:
            raise ValueError(f"HTTP {res.status}，请检查令牌及调用日志")
        obj = json.load(res)
    finally:
        conn.close()
    if not isinstance(obj, dict) or str(obj.get("code")) != "0" or obj.get("ok") is False:
        code = obj.get("errCode") or obj.get("code") if isinstance(obj, dict) else "?"
        raise ValueError(f"接口未确认成功，错误码 {code}，请检查调用日志")
    return obj.get("data")


def upload(kind, file):
    boundary = secrets.token_hex(20)
    mime = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    prefix = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
              f'filename="input{file.suffix.lower()}"\r\nContent-Type: {mime}\r\n\r\n')
    body = prefix.encode() + file.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    data = api(ROOT+"uploadFile", body, "multipart/form-data; boundary="+boundary, media_type=kind)
    if isinstance(data, dict):
        data = next((data[k] for k in ("filePath", "path", "url", "fileUrl") if data.get(k)), None)
    if not isinstance(data, str) or not data.strip():
        raise ValueError("上传响应缺少文件地址，未创建任务")
    return data


def build(args, app):
    appid = app["appId"]
    if app["mode"]=="custom":
        if not args.inputs or args.video or args.image or args.audio or args.ratio:
            raise ValueError("自定义应用请按 doc 提供 --inputs 参数文件")
        params=json.loads(Path(args.inputs).read_text(encoding="utf-8-sig"))
        if not isinstance(params,dict):
            raise ValueError("inputParams 必须为对象")
        return dict(appId=appid,inputParams=params),{}
    if args.inputs:
        raise ValueError("此应用请用 --prompt 或 --prompt-file")
    limit,duration=app["maxImages"],app["maxSeconds"]
    first = app["mode"]=="reference"
    if not 1 <= len(args.image) <= limit or not 1 <= args.seconds <= duration:
        raise ValueError(f"需要 1–{limit} 张图，时长 1–{duration} 秒")
    if first and (args.video or len(args.audio) > app["maxAudio"]):
        raise ValueError(f"不接受视频，最多 {app['maxAudio']} 段音频")
    if not first and (not args.video or args.audio or args.ratio or args.pixel == "1088P"):
        raise ValueError("需要原视频，不接受音频、比例或 1088P")
    prompt = (Path(args.prompt_file).read_text(encoding="utf-8-sig") if args.prompt_file else args.prompt).strip()
    if not prompt:
        raise ValueError("提示词不能为空")
    params = dict(prompt=prompt, time=args.seconds, pixel=args.pixel, quality=args.quality)
    if first:
        params["ratio"] = args.ratio or "16:9"
    local = {}
    for kind, items in (("image", args.image), ("audio", args.audio), ("video", [args.video] if args.video else [])):
        for index, value in enumerate(items):
            key = "video" if kind == "video" else f"{kind}_{index}"
            url = urlsplit(value)
            if url.scheme in ("https", "http") and url.hostname and not url.username:
                params[key] = value
            elif value.startswith("/aigate-aibench-file-prod/"):
                params[key] = value
            else:
                file = Path(value).expanduser()
                if not file.is_file() or file.suffix.lower()[1:] not in FORMATS[kind].split():
                    raise ValueError(f"{key} 文件不存在或格式不支持，支持 {FORMATS[kind]}")
                if not 0 < file.stat().st_size <= 20*1024*1024:
                    raise ValueError(f"{key} 为空或超过 20 MB")
                local[key] = (kind, file)
                params[key] = f"<待上传 {file.name}>"
    return dict(appId=appid, inputParams=params), local


def balance():
    value = str(api(BALANCE)).strip()
    if not re.fullmatch(r"-?[0-9]+(?:[.][0-9]+)?", value):
        raise ValueError("积分余额格式异常")
    return value


def duration(data):
    value = data.get("executionDuration")
    if re.fullmatch(r"[0-9]+(?:[.][0-9]+)?", str(value)):
        return value, "executionDuration"
    try:
        start = datetime.fromisoformat(data.get("startTime"))
        end = datetime.fromisoformat(data.get("endTime"))
        if end >= start:
            return (end - start).total_seconds(), "endTime-startTime"
    except (TypeError, ValueError):
        pass
    return None, None


def report(task, status, data, include_balance):
    result = dict(taskId=task, status=status, consumePoints=data.get("consumePoints"))
    if status == "0":
        result["queueCount"] = data.get("queueCount")
    if status in ("2", "3", "4", "5"):
        result["executionSeconds"], result["durationSource"] = duration(data)
        if data.get("errorCode") is not None:
            result["errorCode"] = data["errorCode"]
    if include_balance:
        try:
            result["pointsBalance"] = balance()
        except (OSError, ValueError, http.client.HTTPException, TypeError):
            result.update(pointsBalance=None, balanceError="余额暂不可用，可用 balance 单独查询")
    show(result)


def monitor(task, wait, query_key):
    deadline = time.monotonic() + wait
    while True:
        data = api(ROOT+"getTask", **{query_key: task})
        if not isinstance(data, dict) or str(data.get("taskId", task)) != task:
            raise ValueError("查询响应异常或任务 ID 不一致")
        status = str(data.get("status"))
        stopping = status not in ("0", "1", "6") or wait == 0 or time.monotonic()+10 > deadline
        report(task, status, data, stopping)
        if status == "2":
            if not data.get("files"):
                raise ValueError("平台状态成功但未返回文件，请按原 ID 复查")
            show({"files": data["files"]})
            return
        if status not in ("0", "1", "6"):
            raise ValueError("任务终止或状态未知，请查调用日志")
        if wait == 0:
            return
        if stopping:
            raise ValueError("已停止等待，云端任务可能仍在运行，请用 status 续查")
        time.sleep(10)


def tracking(p, wait):
    p.add_argument("--wait", type=int, default=wait, help="最多轮询秒数，0 只查一次")
    p.add_argument("--query-key", default="taskId")


def main():
    global MIRROR, ACCOUNT, TOKEN_KIND, TOKEN_HELP
    if sys.argv[1:2] == ["mirror"]:
        if sys.argv[2:3] == ["auth"]:
            parser = argparse.ArgumentParser(prog="aigate.py mirror auth")
            parser.add_argument("action", choices=["setup", "set", "check", "verify", "delete"])
            action = parser.parse_args(sys.argv[3:]).action
        else:
            action = None
        if not any(x in ("--help", "-h") for x in sys.argv[2:]):
            use_native_runtime()
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import mirror
        MIRROR = True
        ACCOUNT = "aigate-waas"
        TOKEN_KIND = "算力专用"
        TOKEN_HELP = "在 https://waas.aigate.cc/user/setting?channel=E4LLXCB5 开发选项创建算力令牌。"
        mirror.read_token = read_token
        if action:
            return auth(action)
        return mirror.main(sys.argv[2:])
    parser = argparse.ArgumentParser(description=__doc__, epilog="镜像实例与 ComfyUI 请用 mirror --help")
    sub = parser.add_subparsers(dest="command", required=True)
    credentials = sub.add_parser("auth", help="管理当前用户的云扉凭证")
    credentials.add_argument("action", choices=["setup", "set", "check", "verify", "delete"])
    sub.add_parser("balance", help="查询当前积分余额")
    sub.add_parser("queue", help="查询运行和排队任务总数，间隔至少 5 秒")
    sub.add_parser("list").add_argument("--offline",action="store_true")
    sub.add_parser("catalog").add_argument("source",help="公开 JSON 原始链接或 reset 恢复官方 GitHub")
    doc = sub.add_parser("doc")
    doc.add_argument("app")
    doc.add_argument("--offline", action="store_true", help="使用随附的应用清单，文档仍需联网")
    status = sub.add_parser("status")
    status.add_argument("task")
    tracking(status, 0)
    run = sub.add_parser("generate")
    run.add_argument("app")
    run.add_argument("--offline", action="store_true", help="使用随附的应用清单")
    group = run.add_mutually_exclusive_group(required=True)
    group.add_argument("--prompt")
    group.add_argument("--prompt-file")
    group.add_argument("--inputs")
    run.add_argument("--image", action="append", default=[])
    run.add_argument("--expect-app-id")
    run.add_argument("--audio", action="append", default=[])
    run.add_argument("--video", action="append")
    run.add_argument("--seconds", type=int, default=5)
    run.add_argument("--ratio", choices=["16:9","9:16","3:4","4:3","1:1"])
    run.add_argument("--pixel", choices=["480P","768P","1088P"], default="768P")
    run.add_argument("--quality", choices=["极速","中等","高质量"], default="中等")
    run.add_argument("--submit", action="store_true", help="实际上传并创建计费任务")
    tracking(run, 1800)
    a = parser.parse_args()
    if a.command in ("auth", "status", "balance", "queue") or (a.command == "generate" and a.submit):
        use_native_runtime()
    if a.command == "balance":
        return show({"pointsBalance": balance()})
    if a.command == "queue":
        counts = api(QUEUE)
        if not isinstance(counts, dict):
            raise ValueError("队列响应格式异常")
        return show({key: counts.get(key) for key in ("generating", "aboutToGenerating")})
    if a.command == "auth":
        return auth(a.action)
    if a.command in ("list","doc","generate","catalog"):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import studio_catalog as catalog
        if a.command=="catalog":
            if a.source in ("reset","local"):
                catalog.CACHE.unlink(missing_ok=True)
                return show(catalog.load(offline=a.source=="local"))
            return show(catalog.load(source=a.source))
        if a.command=="list":
            return show(catalog.load(offline=a.offline))
        app=catalog.load(offline=a.offline).get(a.app)
        if not app:
            raise ValueError("应用不在当前清单，请先执行 list")
    if a.command == "doc":
        data = api("/api/comfyui/app/getDocument", appId=app["appId"])
        if str(data["appId"]) != app["appId"]:
            raise ValueError("文档 ID 不匹配")
        for key in ("appDescriptionMd", "apiDocumentMd", "priceDescriptionMd"):
            print(data[key])
        return
    if a.wait < 0:
        parser.error("--wait 不能为负")
    if a.command == "status":
        return monitor(a.task, a.wait, a.query_key)
    if a.video:
        if len(a.video) != 1:
            parser.error("只支持一段视频")
        a.video = a.video[0]
    if a.expect_app_id and a.expect_app_id!=app["appId"]:
        raise ValueError("应用 ID 已变化，请重新预览")
    if a.submit and not a.expect_app_id:
        raise ValueError("提交需 --expect-app-id 指定预览的 appId")
    payload, local = build(a,app)
    if not a.submit:
        show(payload)
        return
    for key, (kind, file) in local.items():
        payload["inputParams"][key] = upload(kind, file)
    print("即将创建任务。若响应中断，请先核对 https://studio.aigate.cc/dashboard/log ，避免重复扣费。", flush=True)
    data = api(ROOT+"create", json.dumps(payload).encode())
    task = data.get("taskId") or data.get("id") if isinstance(data, dict) else data
    if not isinstance(task, (str, int)) or not re.fullmatch(r"[\w-]+", str(task)) or isinstance(task, bool):
        raise ValueError("未识别任务 ID，请先检查调用日志")
    show({"taskId": str(task)})
    monitor(str(task), a.wait, a.query_key)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as err:
        sys.exit(str(err))
