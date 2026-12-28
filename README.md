# Yolain AI Apps

用自然语言选择智算云扉 AIGate 应用，或在自己的 GPU 实例上运行 ComfyUI 工作流。技能支持两种独立的调用方式。

| 你想做的事 | 使用的服务 | 从哪里开始 |
| --- | --- | --- |
| 按素材选择视频应用、查报价、生成、追踪任务 | Studio 工作流应用 | [应用目录](apps.json) · [调用指南](references/aigate.md) |
| 查重、租用 GPU、开关机、读取镜像工作流、提交任务与下载 | 算力 OpenAPI 和实例内的 ComfyUI | [镜像操作指南](references/mirror.md) |

**只看应用列表不需要 Token。** 实际调用时，Studio 与算力各用一把密钥。租用 GPU 和提交云端生成可能产生费用。

## 安装到 Agent

需要 Git、Python 3.9+ 和可以在本机执行命令的 Agent。请安装**整个仓库**，确保 `SKILL.md`、`apps.json`、`scripts/` 与 `references/` 在同一层。以下安装方式任选一种，同一 Agent 避免重复安装。

### Codex、Cursor、Gemini CLI 和 GitHub Copilot

这几个工具支持共享的个人技能目录。macOS 或 Linux 运行以下命令。

```bash
git clone https://github.com/yolain/yolain-ai-apps.git "$HOME/.agents/skills/yolain-ai-apps"
cd "$HOME/.agents/skills/yolain-ai-apps"
python3 scripts/aigate.py list
```

### Claude Code

```bash
git clone https://github.com/yolain/yolain-ai-apps.git "$HOME/.claude/skills/yolain-ai-apps"
cd "$HOME/.claude/skills/yolain-ai-apps"
python3 scripts/aigate.py list
```

已安装到共享目录的 macOS 或 Linux 用户也可创建链接，让 Claude Code 使用同一份文件。

```bash
mkdir -p "$HOME/.claude/skills"
ln -s "$HOME/.agents/skills/yolain-ai-apps" "$HOME/.claude/skills/yolain-ai-apps"
```

### Windows PowerShell

Claude Code 用户将第一行的 `.agents` 换成 `.claude`。后续命令使用 `py -3` 代替 `python3`。

```powershell
$skill = Join-Path $HOME ".agents/skills/yolain-ai-apps"
git clone https://github.com/yolain/yolain-ai-apps.git $skill
Set-Location $skill
py -3 scripts/aigate.py list
```

### 仅在一个项目中安装

在项目根目录将仓库放入下表中对应的项目路径。若项目本身已使用 Git 且需要团队共享，建议使用子模块或复制发布文件，避免嵌套 Git 仓库。

| Agent 与官方说明 | 个人目录 | 项目目录 |
| --- | --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | `~/.agents/skills/` | `.agents/skills/` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/` | `.claude/skills/` |
| [Cursor](https://cursor.com/docs/context/skills) | `~/.cursor/skills/` | `.cursor/skills/` |
| [Gemini CLI](https://geminicli.com/docs/cli/skills/) | `~/.gemini/skills/` | `.gemini/skills/` |
| [GitHub Copilot](https://docs.github.com/en/copilot/concepts/customizations/agent-skills) | `~/.copilot/skills/` | `.github/skills/` |

表中列的是父目录。以 Codex 项目为例，最终路径应为 `.agents/skills/yolain-ai-apps/SKILL.md`。其他兼容 Agent Skills 的工具可按其技能目录规则安装。远程沙箱需要独立配置凭证，不能直接使用本机钥匙串。

安装后重开 Agent 会话。在 Codex 中输入 `$yolain-ai-apps`，在 Claude Code 中输入 `/yolain-ai-apps`，或直接提出需求。

> 用 yolain-ai-apps 列出可用应用。我有一段视频和两张人物图，想替换两位演员并保留原场景。只推荐应用，不上传素材。

## 首次使用云端服务

以下命令均在技能根目录执行。先为系统凭证组件建立独立环境，脚本会自动调用它。

**macOS / Linux**

```bash
v="$HOME/.local/share/yolain-ai-apps/venv"
python3 -m venv "$v"
"$v/bin/python" -m pip install "keyring>=25,<26"
```

**Windows PowerShell**

```powershell
$v = Join-Path $HOME ".local/share/yolain-ai-apps/venv"
py -3 -m venv $v
& "$v/Scripts/python.exe" -m pip install "keyring>=25,<26"
```

只配置需要的服务。请本人在本机隐藏窗口输入令牌，不含 Bearer 前缀。不要将密钥发到聊天、写入仓库或粘贴到命令行参数。

| 服务 | 获取密钥 | 让 Agent 执行 |
| --- | --- | --- |
| Studio | [工作流令牌管理](https://studio.aigate.cc/dashboard/token?channel=E4LLXCB5) | 配置 Studio 工作流 Token，然后只读验证 |
| 算力 | [算力控制台开发选项](https://waas.aigate.cc/user/setting?channel=E4LLXCB5) | 配置算力 Token，然后查看已有实例 |

也可在终端选择对应的一组命令。

```bash
# Studio
python3 scripts/aigate.py auth setup
python3 scripts/aigate.py auth verify

# 算力
python3 scripts/aigate.py mirror auth setup
python3 scripts/aigate.py mirror auth verify
```

凭证存入 macOS 钥匙串、Windows 凭据管理器或 Linux Secret Service。Windows 和 Linux 的图形输入需要 Tk。没有图形窗口时，可在本人交互式终端把 setup 换为 set。Linux 需先解锁 Secret Service。

## 验证安装

```bash
# 只读本地清单，确认安装完整
python3 scripts/aigate.py list --offline

# 查询应用的官方使用说明和报价
python3 scripts/aigate.py doc 001

# 以下两条需要算力 Token，只查询，不创建实例
python3 scripts/aigate.py mirror instances
python3 scripts/aigate.py mirror latest --area 华东一区 --sku 5090-32GB
```

租用前先查重。社区镜像按区域和规格选择最新稳定版。也可[租用自己保存的个人镜像](references/mirror.md#租用自己保存的个人镜像)，仅限用户确认基于 FastUse 创建的镜像。开机就绪等待默认上限 5 分钟，超时不会自动关机。请及时检查仍在计费的实例。编辑器格式的工作流需要额外的 Ego Lite 浏览器、`ego-browser` CLI 和相应技能来调用镜像前端转换，详见[转换步骤](references/mirror.md#编辑器工作流转换)。查看清单、Studio 应用和原生 API 格式工作流无需这项转换。

## 应用更新与回退

1. `list`、`doc`、`generate` 默认从 [GitHub main 分支](https://raw.githubusercontent.com/yolain/yolain-ai-apps/main/apps.json) 获取应用清单，读取时不携带云扉密钥。
2. 网络不可用、响应异常或校验失败时，自动改读技能目录的 [apps.json](apps.json)，并向标准错误输出提示。远程成功但应用已下架时不会从本地恢复该应用。
3. `--offline` 跳过远程清单。查询官方文档、提交生成仍需联网。实际提交需用 `--expect-app-id` 锁定预览中的应用 ID，防止编号被重新分配。
4. 应用目录随调用刷新。要更新脚本、说明和本地备用清单，请在安装目录运行 `git pull --ff-only`，然后重开 Agent 会话。旧版本手动指定过清单地址的用户可运行 `python3 scripts/aigate.py catalog reset` 恢复官方来源。

### 维护者

直接修改仓库根目录的 `apps.json`，按[清单字段说明](references/aigate.md#动态应用目录)维护。appId 始终使用字符串。新输入结构可选 custom 模式。不要在 JSON 中放令牌、用户素材或签名链接。发布前先验证本地文件，再把清单与相关技能改动一起提交到 main。

```bash
python3 scripts/aigate.py list --offline
python3 -m unittest discover -s tests
node --test tests/compile.test.mjs
```

最后一项是编辑器转换的离线模拟测试，需要 Node.js。测试不会租用 GPU 或提交生成任务。
