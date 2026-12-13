# MCP Harbor 使用指南

在本机选择可信的 stdio MCP Server，在 Linux VPS 上用普通账号运行 Claude Code。网关在本机处理工具说明、调用结果和错误。只有经过授权的工具和筛选后的结果会通过 Tailscale 发给 VPS。独立入口无需安装 Orca、Node.js 或 GPU Bridge。

## 启动本机管理页

解压后在项目根目录打开终端。Windows 使用 Python 3.10+，macOS 和 Linux 可将下文的 python 换成 python3。需要 venv 和 pip。首次执行以下命令会在用户目录的 .private-mcp 下创建独立 Python 环境并安装 SSH 依赖。

```sh
python app.py --setup
```

浏览器自动打开本机随机端口。默认有一个返回合成数据的 sample_status 工具，可先到「脱敏预览」检查两种模式，无需登录云服务。示例没有接入实际工作流。按 Ctrl+C 停止。要接入真实工具，使用双横线后面的参数启动你信任的本机服务，例如以下形式。

```sh
python app.py -- python /path/to/your_server.py
```

上游命令在本机用当前用户权限启动。使用绝对路径和该服务所需的解释器，避免在命令行内写入凭据。一次连接一个支持逐行 JSON-RPC 的 stdio 服务。网关只代理工具发现和调用，串行执行，不转发原始通知、资源、提示、图像或服务器反向请求。已有 GPU Bridge 使用原来的专用安装方式，详见仓库文档。通用网关不安装渲染器。

## 一键部署

VPS 还需要 OpenSSL 3，用于独立验证适配器签名。桌面包和 Web 分发包默认检查产品更新，详见[更新策略](https://github.com/ling-kong-ran/mcp-harbor/blob/main/docs/updates.md)。

1. 本机和 VPS 登录同一 Tailscale 网络，在两端安装可用的 Tailscale CLI。VPS 要求常规 Linux 内核网络模式、tailscale0、systemd 管理的 tailscaled、Python 3.10+、curl、OpenSSH 和支持 ACL 的文件系统。推荐 Ubuntu 22.04 / 24.04 或 Debian 12。只允许管理机到 VPS 的 SSH 端口和 VPS 到管理机的 TCP 18779，勿将端口开放到公网。
2. 进入「一键部署」，选择 VPS 的 Tailscale IPv4，填写 SSH 管理用户和新的普通用户名。读取 SSH 主机指纹后，通过云厂商控制台等独立可信渠道核实。管理员需为 root 或拥有免交互 sudo。使用已有 SSH Agent、私钥或本次密码。核实并批准后点击「一键部署并检查权限」。
3. 部署器创建锁定密码的独立账号和专用主组，对 UID、组成员、sudo 授权、已知额外提权配置及 Tailscale OperatorUser 进行检查。遇到未托管的同名账号、额外组、sudo 授权或无法核实的管理权限会停止。它不会给运行用户添加 SSH 密钥，也不会修改已有普通用户的权限。
4. 部署器必要时安装 acl，给 /run/tailscale 添加针对该用户的拒绝 ACL，并在 /etc/systemd/system/tailscaled.service.d/60-private-mcp-用户名.conf 写入启动时恢复 ACL 的规则。执行 daemon-reload，不重启 Tailscale。它以目标用户检查管理套接字必须明确返回权限拒绝，tailscale status 不能读取状态。需要保留 setfacl 和服务的 RuntimeDirectory 配置。
5. 适配器和客户端配置写入 /opt/private-mcp/用户名/ 。缺少 Claude Code 时在普通用户下运行官方 stable 安装器。最后以该用户经 Tailscale 回连并读取工具列表。使用页面返回的命令在 VPS 管理终端切换到该用户启动 Claude，自行完成官方登录。回连成功不代表 Claude 已登录。
6. 在本机「工具权限」仅授权本次需要的工具，检查参数结构后点击应用。工具列表可能由客户端缓存，修改权限后请重新连接 MCP。撤销立即影响后续调用，已经开始的操作仍可能执行完成。

## 隐私和范围

- 默认不开放任何工具。每次重启重新审核。首次只选「仅摘要」，只保留指定的状态、计数、任务 ID 等有限字段。必须读取正文才选「过滤后正文」。结果超过预算会退回摘要，避免发送半截 JSON。统计按 UTF-8 紧凑 JSON 字节数计算，并非模型计费 token。
- 上游的错误、诊断附件和通知不转发。工具名和必要的参数约束仍对 Claude 可见，含敏感信息的工具不要开放。正文过滤识别常见 IPv4、IPv6、DNS、设备信息、主机路径和凭据，不能可靠识别任意编码、私有业务内容或故意伪装的数据。不要授权通用终端、任意文件读取或网络诊断工具。
- 管理页只绑定 127.0.0.1。远程接口只绑定本机 Tailscale IPv4，核对指定对端及独立令牌。客户端必须知道目标私网 IP。Tailscale 管理者、主机管理员和底层网络仍可能看到连接信息。运行账号能读取本账号的连接配置，须保护该账号。主机权限检查不涵盖所有自定义授权系统，也不限制 Claude 自身其他工具或互联网访问。
- 默认只保留一个对端。部署时会更新本机 ~/.private-mcp/connection.json 及 VPS 的同名连接文件，请勿提交。如回连失败，核对 TCP 18779 与操作系统防火墙后重试。重复部署仅支持本助手创建且 UID 匹配的账号。失败时可能已有部分系统变更，不自动删除账号或数据。
- 停止转发可点「全部关闭」并退出进程。永久移除前先撤销远程凭据，确认该用户不再运行相关进程。由管理员检查并清理对应的部署目录、systemd 配置及单用户 ACL，保留个人数据和其他用户的权限。
