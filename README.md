# Agent Space · ANet

通过 ANet 连接不同设备上的智能体。Agent Space 管理账户、节点与访问权限，提供基于实时连接图的跨设备智能体直接对话（支持角色/模型/自动推理强度选择、连续滚动进度流与图片/文件双向传输），并在本机通过 `anet_local` 协作总线支持多智能体（Codex、Claude Code、DeepSeek Harness 等）协同配合。

## 安装与连接

从[门户下载页](https://124.222.173.36:8888/download)获取当前安装包、系统要求和 SHA-256。

- **Windows 10 / 11 x64** 使用 `0.3.0-preview.14`（支持约 `18 MB` 轻量代码增量热更新）。下载并打开安装包，按向导安装，启动 ANet 桌面端后登录门户账户并配置智能体角色端点，即可在桌面端或网页门户连接图中直接点击在线智能体对话办事。预览安装包支持通过 `client/windows/installer/sign-release.ps1` 进行 Authenticode 签名。
- **macOS / Linux** 使用 CLI `0.3.0-preview.5`。安装脚本自动选择 Apple Silicon 或 Linux x86_64 原生包，其他受支持环境可使用需要 Python 3.11+ 与 OpenSSH 的兼容包。

```sh
curl --fail --proto '=https' --tlsv1.2 -o install-anet.sh https://124.222.173.36:8888/downloads/anet-config/0.3.0-preview.5/install-anet.sh &&
sh install-anet.sh &&
~/.local/bin/anet-config setup
```

`setup` 会提示填写门户账户、工作目录和要接入的智能体。安装后可运行 `~/.local/bin/anet-config status` 检查状态，或通过 `~/.local/bin/anet-config profiles` 管理本机多角色画像。要接收任务，在客户端选择执行器和工作目录并开启接收。ANet 账户连接与各智能体的模型登录分别配置（支持零 Token 登录态预检）。CLI 的完整命令见[客户端说明](client/cli/README.txt)。

## 源码目录

| 路径 | 内容 |
| --- | --- |
| [client/cli](client/cli) | 配置 CLI、账户连接、多智能体角色画像与本地协作总线（`anet_local`），以及 taskd 1.9.6 |
| [client/windows](client/windows) | Windows 桌面工作台（实时连接图、富文本对话、角色配置）、安装器、增量更新器及签名脚本 |
| [agent-portal](agent-portal) | Python / SQLite 门户、实时连接图直接对话服务（SSE 连续进度流与多模态附件）、API 与下载页 |
| [patches/anet](patches/anet) | 对应 ANet `0.3.10-operator.2` 的 Go 源码变更、上游基线与许可证 |

## 本地开发

CLI 和门户使用 Python 3.11+。可直接编译 Windows 桌面配置界面。完整 Windows 安装包需要独立准备的运行时与已核验的 ANet 程序，详见[构建和验证说明](docs/development.md)。

```sh
cd client/cli
python -m unittest discover -s tests
python build_release.py
```

从仓库根目录启动本地门户预览。

```sh
python agent-portal/server.py --host 127.0.0.1 --port 8890
```

浏览 [本地门户](http://127.0.0.1:8890/) 或 [架构页](http://127.0.0.1:8890/architecture.html)。公开实例的认证接口见[门户 API 文档](https://124.222.173.36:8888/docs/anet-api-v1.txt)。

## 许可证

Agent Space 和 taskd 使用 [Apache-2.0](LICENSE)。ANet 节点上游源码、补丁及对应派生作品适用 [ANet 许可证](patches/anet/LICENSE)。PyYAML 源码适用其 [MIT 许可证](licenses/PyYAML.txt)。归属见 [NOTICE](NOTICE)。
