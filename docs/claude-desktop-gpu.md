# Claude Desktop 远程使用 GPU

Windows 客户端只需 Python 3.10+ 和 Claude Desktop。Unity、Blender、Godot、Tripo 等仍运行在原 GPU 主机。

## 网络

只允许两台不同的 Tailscale 节点。把客户端的 Tailscale IPv4 加入 Bridge 的 allowed_peers，通过可信通道交付客户端配置。连接地址必须为服务端 Tailscale IPv4，禁用代理和重定向。旧版 VM 中继已停用，升级前请停止旧进程并移除其自启项。虚拟机需要独立加入 Tailscale。客户端与服务端都需要可用的 Tailscale CLI。

## 安装

通过已配对的可信文件传输通道，将 `services/local-gpu-bridge/plugin/client.py`、同目录的 `tailnet.py`、安装脚本和私密连接配置送到 Windows 当前用户的私人目录。不要在终端命令、聊天或截图中粘贴令牌。

```powershell
python scripts/install-claude-desktop-gpu.py --source-client services/local-gpu-bridge/plugin/client.py --client-config PRIVATE_CLIENT_JSON
```

安装器会：

1. 将客户端放到 `%LOCALAPPDATA%/OrcaGpuClient`，限制目录为当前用户与 SYSTEM 可访问。
2. 识别普通版及商店版 Claude 的配置位置；新版商店应用优先使用 `%LOCALAPPDATA%/Claude-Data/claude_…`。备份已有配置并保留其他 MCP 服务。
3. 注册 `orca-gpu`、`orca-godot`、`orca-blender`、`orca-vroid`、`orca-tripo`、`orca-unity` 六个 stdio 服务。Desktop 配置只保存程序和私密配置文件路径，不内嵌令牌。

完全退出并重新打开 Claude Desktop，在设置的本地 MCP 服务中检查连接。聊天中先查询工作流或项目列表，再执行任务。仅安装配置不等于已验证 Desktop UI；应检查实际 MCP 日志及只读调用结果。

卸载时只移除上述六项 MCP 配置，保留其他服务器、账号和项目。
