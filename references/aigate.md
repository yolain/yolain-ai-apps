# 云扉工作流接入

## 系统凭证

本页的 auth 命令只管理 Studio 工作流应用密钥。算力实例使用另一把密钥，见[镜像操作指南](mirror.md)。

对技能说“配置云扉 Token”即可打开本机密码输入框。对应命令为 `python3 scripts/aigate.py auth setup`。macOS 窗口 5 分钟后超时，Windows 和 Linux 需 Tk。取消或留空会保留原凭证。执行 `python3 scripts/aigate.py auth verify` 通过积分余额接口测试授权，不显示余额。以下 auth set 是终端手动输入方式。

macOS 使用钥匙串，Windows 使用凭据管理器，Linux 需要已解锁的 Secret Service。服务名为 `yolain-ai-apps`，账号为 `aigate`。系统服务不可用时停止鉴权。各设备分别配置。

首次安装时，在技能目录执行以下命令。独立环境已存在且 auth check 能正常访问系统凭证时无需重装。

macOS / Linux

```bash
v="$HOME/.local/share/yolain-ai-apps/venv"
python3 -m venv "$v"
"$v/bin/python" -m pip install "keyring>=25,<26"
python3 scripts/aigate.py auth set
```

Windows PowerShell

```powershell
$v = Join-Path $HOME ".local/share/yolain-ai-apps/venv"
py -3 -m venv $v
& "$v/Scripts/python.exe" -m pip install "keyring>=25,<26"
py -3 scripts/aigate.py auth set
```

在 [工作流令牌管理](https://studio.aigate.cc/dashboard/token?channel=E4LLXCB5) 创建令牌。由本人在本机终端的隐藏提示中粘贴令牌本身，不含 Bearer。重新运行 auth set 更新。auth check 只检查本机可读性与格式。auth delete 删除本机记录，云端撤销需在平台操作。Windows 其他命令也可将 python3 换为 py -3。

## 动态应用目录

list、doc 和 generate 默认读取 [GitHub main 上的 apps.json](https://raw.githubusercontent.com/yolain/yolain-ai-apps/main/apps.json)。下载超时、非 200 响应、JSON 或字段校验失败时打印警告，直接读取[技能内的 apps.json](../apps.json)。不会用旧缓存替代随附文件。清单有效但编号已下架时停止。--offline 仅跳过远程清单请求，doc 的文档查询和实际提交仍需要网络。

```bash
python3 scripts/aigate.py list
python3 scripts/aigate.py list --offline
python3 scripts/aigate.py catalog reset
```

仅在用户明确要求时通过 catalog URL 指定其他可信 GitHub 或 Gitee 公开原始文件。通过校验后只保存来源地址到 ~/.local/share/yolain-ai-apps/studio-catalog.json。旧设备曾配置其他来源时可用 catalog reset 恢复官方 GitHub。请求不跟随跳转，不发送云扉令牌。

schema 为 1。每项 code 和 appId 都是唯一字符串。name、description 为单行文本。reference 模式使用图片和可选音频，video 模式使用图片和一段视频。这两种模式还需 maxImages、maxSeconds 和 maxAudio，video 的 maxAudio 为 0。其他输入结构用 custom 模式，按 doc 生成仅含 inputParams 内容的文件，执行 `python3 scripts/aigate.py generate 编号 --inputs /绝对路径/params.json`。custom 不自动上传本地文件，使用应用支持的已上传路径或 URL。清单不控制请求地址或命令。

## 命令

以下编号均为内置目录示例，以实时 list 和 doc 为准。从技能目录运行，替换素材路径。默认校验并预览，不上传。确认实际生成后，在对应命令末尾加 `--expect-app-id 预览的appId --submit`。长文本用 `--prompt-file 提示词.txt` 替代 --prompt。可混用本地文件、服务器可读 URL 和 /aigate-aibench-file-prod/ 下的平台路径。

```bash
python3 scripts/aigate.py list
python3 scripts/aigate.py doc 001
python3 scripts/aigate.py generate 001 --image 人物.jpg --image 街道.png --audio 旁白.wav --ratio 9:16 --seconds 6 --prompt '让<Picture 1>中的人走过<Picture 2>的街道，镜头跟拍，按音频1的节奏说话。'
python3 scripts/aigate.py generate 002 --video 原视频.mp4 --image 甲.png --image 乙.png --prompt '左侧演员替换为图片1中的人，右侧演员替换为图片2中的人，保留背景、动作和构图。'
python3 scripts/aigate.py generate 003 --video 舞蹈.mp4 --image 舞者.png --pixel 480P --quality 极速 --prompt '保留图片1的人物和背景，仅跟随视频中央舞者的动作。'
python3 scripts/aigate.py status "$TASK_ID" --wait 600
```

## 接口约定

依据[工作流 API](https://docs.aigate.cc/developer/workflowAPI)。按 appId 读取 `GET https://studio.aigate.cc/api/comfyui/app/getDocument?appId={appid}`，查看 data.appDescriptionMd、apiDocumentMd 和 priceDescriptionMd。报价按最新单价乘秒数，001 另核对超过五张图片的附加费。以实际结算为准。

以下路径使用 `https://studio.aigate.cc/api/comfyui/open/v1/comfyui_workflow/` 前缀，带 `Authorization: Bearer <令牌>`。仅在后端调用。

1. 本地文件逐个 POST `uploadFile?media_type=image`，类型可为 image、video、audio。multipart/form-data 字段 file。官方上限每个 20 MB，保存三天。支持 PNG/JPEG/GIF/WebP/BMP、MP4/WebM/MOV、MP3/WAV/M4A。文档 cURL 样例缺少 /api，脚本采用请求地址栏的完整路径。
2. POST `create`，Content-Type 为 application/json。示例请求如下。

```json
{
  "appId": "1170296389809209344",
  "inputParams": {
    "prompt": "让<Picture 1>中的白鹭展翅，镜头缓慢上移。",
    "time": 5, "ratio": "16:9", "quality": "中等", "pixel": "768P",
    "image_0": "https://example.com/bird.jpg"
  }
}
```

图片、音频依次从 image_0、audio_0 开始，不使用的可选字段省略。001 支持 16:9、9:16、3:4、4:3、1:1 和 480P、768P、1088P。002/003 需加 video，去掉 ratio 和全部音频，只支持 480P、768P。质量均选极速、中等或高质量。ID 用字符串，避免 JS 精度损失。

3. 保存任务 ID，GET `getTask?taskId=任务ID`。默认提交后每 10 秒查询，最多等待 1800 秒。status 默认只查一次。code=0 代表接口成功，data.status 为 0、1、6 时继续，2 时读 data.files，3、4、5 时停止。003 和通用文档对 3、4、5、6 的含义有差异，具体原因查看[调用日志](https://studio.aigate.cc/dashboard/log)。

001 实测上传地址取 data.url，创建后取 data.taskId，查询参数为 taskId。成功时优先取 data.files 中的 downloadUrl，fileUrl 可能只有相对路径。不要把签名链接写入公开日志。

## 任务回执与账户查询

- 任务耗时优先取 data.executionDuration（001 实测单位为秒），缺失时用 endTime 减 startTime。脚本通过 executionSeconds 和 durationSource 标明秒数与来源。两者都不可用时不估算，不使用 createTime。
- consumePoints 为本次实际消耗，lockPoints 为预扣。脚本在任务结束或停止等待时单独请求一次 `GET /api/comfyui/open/v1/points/balance`，保留 data 返回的十进制字符串。pointsBalance 是查询时余额，无法反推历史余额。余额读取失败仍交付任务结果，使用 `python3 scripts/aigate.py balance` 补查。
- `python3 scripts/aigate.py queue` 调用 `GET /api/comfyui/open/v1/comfyui_queue/num`。generating 是执行中总数，aboutToGenerating 是排队总数。该接口查询至少间隔 5 秒。单任务 queueCount 是前方排队数。两个接口均使用 https://studio.aigate.cc 和工作流 Bearer 令牌。
