# MCP Harbor

[![三平台 CI](https://github.com/ling-kong-ran/mcp-harbor/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ling-kong-ran/mcp-harbor/actions/workflows/ci.yml)

在 Windows、macOS 或 Linux 上运行本地 MCP 服务，让 Linux VPS 上的 Claude Code 通过 **Tailscale 私网**调用你选定的工具。MCP Harbor 提供桌面端和本机 Web 管理页，两者都可以独立于 Orca 使用。

## 下载

从 [GitHub Releases](https://github.com/ling-kong-ran/mcp-harbor/releases/latest) 下载并解压对应的应用包，保留整个目录。签名清单为 [harbor.json](https://github.com/ling-kong-ran/mcp-harbor/releases/latest/download/harbor.json)。

| 平台 | 稳定版下载 | 启动方式 |
| --- | --- | --- |
| Windows x64 | [桌面版 ZIP](https://github.com/ling-kong-ran/mcp-harbor/releases/latest/download/mcp-harbor-Windows-x86_64.zip) | 双击 `MCP Harbor.exe` |
| macOS Apple Silicon | [桌面版 ZIP](https://github.com/ling-kong-ran/mcp-harbor/releases/latest/download/mcp-harbor-macOS-arm64.zip) | 将 `MCP Harbor.app` 拖入「应用程序」后打开 |
| Linux x64 | [桌面版 tar.gz](https://github.com/ling-kong-ran/mcp-harbor/releases/latest/download/mcp-harbor-Linux-x86_64.tar.gz) | 解压后在应用目录运行 `./"MCP Harbor"` |
| 跨平台 Web 版 | [Web 版 ZIP](https://github.com/ling-kong-ran/mcp-harbor/releases/latest/download/mcp-harbor-web.zip) | 需要 Python 3.10+，见下方启动说明 |

桌面包包含 Python、Qt 和 SSH 依赖，需自行准备本机 MCP 服务及 Tailscale。CI 构建未经开发者证书签名或 Apple 公证，系统可能拦截。Linux 使用 Ubuntu 24.04 构建，需要图形会话和中文字体。

![MCP Harbor 桌面版的工具授权和服务连接面板](docs/images/harbor-desktop.png)

## 第一次连接

1. 在「服务与工具」选择可信的可执行程序，例如 Python 解释器。参数框每行填写一个参数，第一行可以是 MCP 服务脚本的绝对路径。点击「连接服务」读取工具列表。
2. 默认关闭全部工具。先在「脱敏预览」比较摘要和正文，再查看各工具的参数结构，仅为必要工具选择「仅摘要」并应用权限。需要读取正文时才选择「过滤后正文」。默认正文预算为 4096 字节，界面展示字节变化，实际 token 数由模型决定。
3. 两端登录同一 Tailscale 网络。从「一键部署」选择 VPS 的私网 IPv4，填写 SSH 管理员和新运行账号，通过可信渠道核对 SSH 指纹后确认。安装器会创建专用 Linux 普通用户，检查 sudo、额外用户组和 Tailscale 操作员权限，限制管理套接字访问并验证回连。权限检查失败会停止部署。
4. 在 VPS 管理终端运行生成的命令并完成 Claude Code 登录。保留桌面端运行，关闭或断开服务会停止监听。下次连接需要重新授权工具。

**隐私边界**　远程接口仅绑定 Tailscale IPv4，校验对端和令牌。客户端需要知道服务端私网 IP。工具名称、参数及获准的结果仍可见，正文过滤无法保证移除所有敏感信息。请勿开放任意命令、读文件或网络诊断工具。详见[部署条件、系统改动及隐私边界](docs/private-mcp.md)。

## 两层自动更新

| 对象 | 检查和安装方式 |
| --- | --- |
| 桌面应用与 Web 分发包 | 启动和每 6 小时检查一次 GitHub 的稳定发布。先校验 Ed25519 签名和对应平台的 SHA-256，再隔离试启动。通过后安装到用户目录，空闲时重启。源码工作区不自动更新。 |
| VPS 上的 MCP 客户端适配器 | 首次请求及距上次检查满 6 小时后的下一次请求，通过已认证的 Tailscale 通道检查服务端提供的适配器版本。只接受签名有效的更高修订版，在受限账号下切换。 |

产品检查会从本机连接 GitHub，设置环境变量 `MCP_HARBOR_UPDATES=0` 可关闭。VPS 适配器无需访问 GitHub，也不会向模型输出更新信息。旧版部署需用新版「一键部署」更新一次，才能启用客户端检查。详见[验签、回退和发布流程](docs/updates.md)。

## 一键检测和安装 Orca 插件

启动支持插件系统的 Orca（Toolkit 要求 `>=1.4.337`），打开 MCP Harbor 的「Orca 插件」。应用自动检测本机 CLI、已安装版本和内置插件权限。自定义安装路径可手动选择 Orca 的 CLI。点击「安装插件」或「升级插件」，核对内容指纹和本机代码执行权限后确认，完成后自动复查版本。开发版和更高版本会保留。禁用或待重新授权时，请在 Orca 的插件设置中处理。

内置插件为社区维护的 [Orca Toolkit](plugins/toolkit/)，继续使用 `local-tools.toolkit` 标识。桌面端安装的是插件，Orca 主程序需提前安装。三平台 CI 使用模拟 CLI 验证安装流程，不覆盖所有 Orca 发行版和旧版 Windows 专用模块。

## Web 版

![MCP Harbor Web 控制台的三档工具权限和返回策略](docs/images/harbor-web.png)

Windows、macOS、Linux 可直接使用 Python 3.10+ 启动，无需 Orca。首次在仓库根目录执行 `python app.py --setup`，macOS 和 Linux 可用 `python3`。这会打开本机管理页和离线示例。接入实际 stdio 服务请运行 `python app.py -- 你的启动命令 参数`。

在「一键部署」中核实 SSH 指纹后，助手在 Linux VPS 上创建受限用户、检查系统及 Tailscale 权限、安装 Claude Code 和 MCP 适配器，并验证私网回连。服务默认拒绝所有工具，按需开放摘要或脱敏正文。远程 MCP 仅限 Tailscale。详见 [部署、权限与隐私边界](docs/private-mcp.md)。

## 可选的 Orca 与 Windows GPU 工具集

**新手先看：[Claude Code 远程开发图文教程](docs/claude-code-guide.md)**，包含 Tailscale、VPS Orca 服务、工具集部署、日常使用、Git/GPU 流程和排错速查。

**新机器部署：[部署中心与独立安装助手](docs/deployment-center.md)**。Toolkit 1.4 系列新增统一部署入口，也可运行不依赖 Codex 的 Windows 独立包，或导出 Agent 部署包。当前为预览版；Git 加强隔离尚需系统权限与 Orca 会话兼容验收，不迁移现有项目。

## 一个插件，三个业务模块

在 Orca 中只需安装 [Orca Toolkit](plugins/toolkit/)，用 **Ctrl+Alt+T** 打开统一管理页 `http://127.0.0.1:18774/`。

| 模块 | 职责 | 管理方式 | 部署说明 |
| --- | --- | --- | --- |
| Accounts | 切换远程 Claude 账号、查看用量与重置时间 | Toolkit 本机账号页，通过已有远程连接切换 | [账号部署](docs/account-switcher.md) |
| Downloads | 并行下载、暂停续传、重试、SHA-256 校验 | Toolkit 内的下载页面；Ctrl+Alt+D | [下载模块](docs/parallel-download.md) |
| GPU | ComfyUI、Godot、Blender、VRoid、Tripo Studio、Git 渲染副本 | Toolkit 查看在线状态并打开本机 GPU 管理页；Ctrl+Alt+G | [GPU 部署](docs/gpu-bridge.md) |

Toolkit 统一管理模块入口、连接配置、启用状态与启动。账号凭据留在 VPS，GPU 服务留在 Windows，Claude MCP 插件留在 VPS；它们不是额外需要安装的 Orca UI 插件。模块各自执行任务，单个模块未配置不影响其余模块。

首次安装和旧独立插件迁移先看 **[Toolkit 部署与迁移](docs/toolkit.md)**。不再同时启用旧 GPU Workflows / Parallel Downloads 插件。

## 后台组件

- [可选旧账号面板/CLI](tools/account-switcher/)：Linux 普通用户服务；新版 Toolkit 直接调用远程 RPC，无需部署该面板。
- [Local GPU Bridge](services/local-gpu-bridge/)：Windows GPU 执行服务与 Linux Claude MCP 插件。
- [Claude Desktop GPU 接入](docs/claude-desktop-gpu.md)：Windows 官方桌面应用使用六组 GPU MCP 工具，只允许 Tailscale 对端。
- [VRoid Studio](docs/vroid.md)：角色预设、脸型体型、颜色、镜头、模型预览和项目保存。
- [Tripo Studio](docs/tripo.md)：用自己的 Studio 会员账号（国内站或国际站）图生/文生 3D、重拓扑、贴图、绑骨和动画；账号只留在本机。
- [Unity](docs/unity.md)：本机 Unity LTS 编辑器与官方 CLI/Pipeline 接入同一工具集，VPS 开发、本机运行与视口截图。
- [多语言配音](docs/tts.md)：Qwen3 TTS 的中英文及其他语言参数、音色与排错。
- [登录助手](tools/orca-startup/)：等待 Orca 打开，自动激活用户已审核启用的 Toolkit。
- [运维说明](docs/operations.md)：自启、备份、升级和移除。

## 旧版 Windows 工具集的环境与兼容性

- Windows 10/11；Linux VPS（systemd 用户服务用于账号面板）。
- Orca 桌面及远程运行时已连接。Toolkit 要求 Orca `>=1.4.337`。内部 RPC、安装器和 CLI 命令可能随版本变化。
- Windows Python **3.10+**、Node.js **18+**、Git；Linux Python **3.10+**，GPU MCP 另需已登录的 Claude Code。
- 本机与 VPS 已登录同一个获授权的 Tailscale 网络。服务绑定私网/回环，不开公网端口。
- GPU 功能还需本机 ComfyUI/Godot/Blender；工具不会自动下载模型、渲染器或运行不明安装包。
- 当前版本：Orca Toolkit **1.4.3**、Local GPU Bridge/MCP **1.12.0**。旧独立插件已合并为 Toolkit 内部模块。

## GPU 工作流的数据与执行边界

GPU 通道使用 Tailscale 加密传输、Bearer token 与来源地址白名单；管理页只绑定 `127.0.0.1`。标准远程结果过滤硬件、网络身份、本机路径和原始日志。执行 GDScript/Python 的项目必须可信：它们仍具有本机用户权限；文本过滤不能保证抵御恶意代码编码或嵌入数据。参见 [隐私与架构](docs/architecture.md)。

开发只在 VPS，本机项目是渲染副本。项目同步**只使用 Git**：VPS commit/push → 本机渲染前 fetch/reset → GPU 渲染 → 取回结果。本机受跟踪改动直接丢弃，不创建项目同步备份，非冲突未跟踪产物保留。没有另一套上传同步入口，也不暴露通用 shell 工具。

## 本地验证

桌面源码建议使用 Python 3.14 和 Node.js 22。激活独立虚拟环境后，在仓库根目录运行以下命令。macOS 和 Linux 可用 `python3`。

```sh
python -m pip install -r desktop/requirements.txt
python desktop/harbor.py
python scripts/ci.py
python scripts/build-desktop.py
```

[CI 工作流](.github/workflows/ci.yml) 在三个系统上运行源码检查、网关与插件测试、桌面启动测试和原生打包，再启动打包后的程序做离线验证。Windows 另跑完整 GPU 测试，Linux 另跑 Git Broker 集成测试。桌面包输出到 `dist/harbor/`，Web 包输出到 `dist/mcp-harbor-web.zip`。

在仓库根目录运行（Windows PowerShell 示例）：

```powershell
python scripts/check.py
python services/mcp-gateway/test_gateway.py
python scripts/test_install.py
python tools/account-switcher/test_panel.py
Push-Location services/local-gpu-bridge
python -m unittest discover -p 'test_*.py' -v
Pop-Location
node --test plugins/toolkit/test.cjs plugins/toolkit/test-accounts.cjs plugins/toolkit/test-directory-picker.cjs plugins/toolkit/test-remote-browser.cjs plugins/toolkit/modules/downloads/test.cjs plugins/toolkit/modules/downloads/test-settings.cjs
python plugins/toolkit/modules/downloads/test_remote.py
```

测试使用临时目录、临时 Git 仓库和模拟渲染器，不调用真实账号或公网模型服务。测试不代表目标电脑的显卡驱动、模型和防火墙已经就绪，首次部署仍需按文档执行验收。

## 维护

部署、升级、备份与卸载见 [运维说明](docs/operations.md)。不要提交 `*.local.json`、运行目录、OAuth 凭据、SSH 私钥、日志或渲染素材；`.gitignore` 与静态检查已覆盖常见情况，但不能代替人工审查。
