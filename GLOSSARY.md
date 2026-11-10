# OpenViking / VikingBot

OpenViking is a memory engine; VikingBot is its optional chat-gateway that connects the engine to chat platforms.

## Language

**飞书 (Feishu)**:
字节跳动的国内协作平台，开放平台域名为 `open.feishu.cn`。
_Avoid_: 飞书国际版

**Lark**:
飞书的国际版，开放平台域名为 `open.larksuite.com`。与飞书共用同一套开放 API 和 SDK，仅域名不同；由同一条 feishu 通道承载，靠 `domain` 配置区分。
_Avoid_: 飞书海外版, Lark Suite

**通道 (Channel)**:
机器人接入一个聊天平台的连接单元，如 telegram、feishu、slack。飞书和 Lark 同属 feishu 通道。

## Credentials

**普通用户 key (user key)**:
OpenViking 发给普通用户的 API key，角色为 `user`。机器人用它连接时，身份由 key 在服务端解析。

**管理员 key (admin key)**:
OpenViking 发给管理员的 API key，角色为 `admin`。与普通用户 key 同属 api_key 模式，行为差异沿用现有规则（如 HTTP 网关中普通用户连接禁用 `exec`）。

**root key**:
OpenViking 的根 API key，配账号和用户身份头部使用（trusted 模式），不是给 bot 常规连接用的身份。
_Avoid_: 管理员 key（两者角色不同）

**接入已有应用 (Connect existing app)**:
用户先在开放平台自己创建应用，再把凭证填给 studio 的接入方式。
_Avoid_: 手动接入

**自动创建应用 (Auto-create app)**:
studio 通过浏览器自动化替用户在开放平台创建应用并抄回凭证的接入方式。Lark 不支持这种方式。

## Configuration

**热更新 (hot reload)**:
`ov.conf` 改动后不重启服务即在运行中的服务生效。默认每个字段都可热更新。
_Avoid_: 实时生效、动态配置（后者指 Account/Cluster 运行时配置）

**需重启字段 (restart-only field)**:
无法热更新、改动后需重启服务才生效的 `ov.conf` 字段；只标记这类字段，其余字段默认可热更新。

**运行时配置 (runtime config)**:
经 Admin API 修改、按 Account 或 Cluster 存储的配置覆盖层，与 `ov.conf` 是两个来源。
_Avoid_: 热更新

**推荐配置 (recommended config)**:
写入用户 `ov.conf` 的一组建议值：文档标注推荐的值与按用户实际环境给出的建议；已有值保留，不写默认值。

**内置本地模型 (built-in local model)**:
在服务进程内运行、首次使用时下载到本地缓存的模型，无需外部推理服务。现有 embedding 即此类；rerank 与检索规划按需启用。
_Avoid_: Ollama 模型（依赖外部服务）

**检索规划 (query planner)**:
检索前做意图分析与查询改写的轻量模型；未配置时回退到 VLM。
