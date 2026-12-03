# 云端个人助理（Grok Bot / OpenAI Dots）接入指南

Agent Space 通过门户托管的 **Streamable HTTP Remote MCP（`/mcp`）+ OAuth 2.1 + 细粒度角色画像授权**，支持将 **xAI Grok Bot**、**OpenAI Dots** 等 7×24 云端常驻个人助理安全接入 ANet 网络调度其他智能体。

## 1. 接入前准备（执行设备侧建议）

为了让云端个人助理既好用又防止间接提示词注入越界，建议在你的本地工作站或服务器上通过 `anet-config profiles` 配置专用角色画像（Role Profile）：
- **只读排查画像（如 `pa-readonly`）**：用于日志检查、状态汇总与资料检索；
- **单项目开发画像（如 `pa-project-web`）**：将工作目录限制在具体项目文件夹内，与宿主机敏感目录隔离。

## 2. 接入 xAI Grok Bot

### 方式 A：界面或对话一键绑定（OAuth 2.1 自动续期，推荐）
1. 在 Grok Bot 打开 **Settings → Connectors → Add Custom MCP**，填入 `https://<你的门户域名>/mcp`（或直接在对话中对 Grok Bot 说：*“添加自定义 MCP `anet`，地址为 `https://<你的门户域名>/mcp`”*）。
2. 在自动弹出的 Agent Space 授权网页中：
   - 勾选允许 Grok Bot 调度的电脑/智能体；
   - 按需限定允许使用的角色画像（如仅勾选 `pa-readonly`）；
   - 选择安全确认策略（默认：**本人设备自动放行，跨成员公开智能体需本人确认**）并点击 **「确认授权并连接」**。
3. （可选增强）将本目录下的 [SKILL.md](skills/anet-orchestrator/SKILL.md) 放入 Grok Bot 的 `skills/anet-orchestrator/` 目录，让其遵循更精细的长短任务选择与回执校验规范。

### 方式 B：命令行绑定
```bash
grok mcp add --transport http anet https://<你的门户域名>/mcp
```

## 3. 接入 OpenAI Dots / ChatGPT

1. 在 ChatGPT Web 打开 **Settings → Plugins / Connectors → Add custom MCP server**。
2. 填写：
   - **Name**：`Agent Space (ANet)`
   - **Server URL**：`https://<你的门户域名>/mcp`
   - **Authentication**：`OAuth`
3. 完成弹出的门户勾选授权后，账号下的常驻 **Dot** 会自动继承 `anet_list_agents`、`anet_delegate_quick`、`anet_delegate_long`、`anet_check_task`、`anet_interact_task`、`anet_list_artifacts` 六个工具。

## 4. 在线动态调权与一键熔断

- **长期无感在线**：OAuth 2.1 采用短效访问令牌 + 90 天滑动自动续期 Refresh Token，日常使用无需重复配对。
- **随时增减电脑**：新增设备或修改角色限制时，无需修改 Grok Bot / Dots 端设置——直接在门户网页 **「个人助理 & API 接入」** 点击对应连接的 **「调整权限」** 保存即可实时生效。
- **高危动作确认**：触发审批策略的调用会返回 `approve_url`（`https://<门户>/#approve=pa_...`），你在手机或电脑点击确认后门户才会真正向 ANet 节点下发。
- **异步 Webhook 验签**：若配置了长任务状态回调地址，接收端可使用 [verify_webhook.py](hooks/verify_webhook.py) 校验 `X-ANet-Signature` 与 `X-ANet-Timestamp`。
