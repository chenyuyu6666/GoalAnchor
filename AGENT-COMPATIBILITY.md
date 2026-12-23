# GoalAnchor Agent 兼容性

GoalAnchor 的规则入口是标准的 `SKILL.md`：YAML frontmatter 只使用 `name` 和 `description`，正文只描述规则、输入、决策和验证，不调用任何宿主专用 API。

## 支持层级

| 层级 | 目标 | 方式 |
|---|---|---|
| 规则兼容 | 规则语义保持一致 | 同一份 `skills/goalanchor/SKILL.md` |
| 发现兼容 | 宿主能自动找到 Skill | 安装到宿主对应的 `skills/<name>/SKILL.md` 根目录 |
| 执行兼容 | 不依赖宿主工具名 | 使用自然语言规则、统一 Agent Dispatcher 和可选 Python CLI |
| 结果兼容 | 结果可比较 | 使用统一的 Goal Contract、Evidence 和 Closure 字段 |

不同 Agent 的模型、权限、上下文和工具集仍可能不同；本项目保证的是文件格式、规则入口、目录映射、Agent 角色协议和确定性校验，不保证模型输出逐字相同。

## 多 Agent 执行层

GoalAnchor 不直接绑定 Codex、Claude Code、DSH 或 Zcode 的私有 API。它提供统一的
`AgentProfile`、`AgentDispatcher` 和 JSON-over-stdio 协议：宿主负责展示/启动命名子智能体，
GoalAnchor 负责角色绑定、Reviewer 并行、Arbiter 汇总、Meta Reviewer 复核和争议轮次。

逻辑角色固定为：

- `reviewer`：相同上下文的独立并行分析；
- `arbiter`：汇总本轮 Reviewer；
- `meta_reviewer`：独立审查 Arbiter。

像 `Euclid` 这样的名称属于宿主 Agent Profile；GoalAnchor 只依赖其 `profile_id`、支持角色
和启用状态。各平台只需提供一个桥接命令或实现同一 Dispatcher 接口，不能改变 GoalAnchor
的判定规则。完整配置格式见 `skills/goalanchor/references/agent-runtime.md`。

### 内置多平台调度适配

执行层提供两条调度路径。**界面可见**是首选：用 `python -m goalanchor review-prompt`
按角色渲染提示词，然后用**宿主自己的子 Agent 机制**并行拉起（子 Agent 会话在宿主 UI
里可见，如独立页签/任务卡片），收集 JSON 回复后用
`python -m goalanchor gate --phase review-cycle --record <cycle.json>` 做确定性校验聚合。
**无头调度**是备用：宿主无法拉起子 Agent 但平台 CLI 可用时，用
`python -m goalanchor review-cycle --request <request.json> --config <config.json>`
直接并发调起平台子进程。

无头路径的要点：

- 内置平台（提示词全部经 stdin 管道传入，规避 Windows `.cmd` 转义与 argv 长度限制）：
  `codex`（`codex exec -`）、`claude`（`claude -p`）、`gemini`、`opencode`（`opencode run`）；
  其他平台在 `platforms.<name>.argv` 里自定义，`{prompt}` 是提示词占位，无占位即 stdin 模式。
- 提示词由 GoalAnchor 按角色渲染并注入共享 `ReviewContext` 指纹；平台输出兼容直接
  JSON、信封包装（如 `{"result": "<json 文本>"}`）和正文夹带 JSON 三种形态；`codex exec`
  的提示词回显/转写不会干扰解析（优先取最后一个带结果字段的 JSON）。
- 2026-12-17 本机当前安装版本为 Claude Code 2.1.322 与 Codex CLI 0.177.4。Claude Code
  2.1.322 已完成真实三角色审核，并用真实 `claude -p` 作为 legacy `Workflow` 执行器跑到
  `CLOSED`；Codex App Server 全场景闭环已在 0.177.4 复验（smoke、question、cancel、
  decline、accept、reconcile、real-review 与 efficiency）。平台偶发失败会以退出码 2 +
  stderr 详情显式报错，不自动重试。
- 同一轮 Reviewer 强制绑定不同 profile 并发执行；`LOW/MEDIUM/HIGH/CRITICAL` 分别需要
  1/2/2/3 个 `reviewer` profile——LOW 不再免审（单审可信度不足），非 LOW 风险一律多审。
- 无头结果附带 `agent_bindings` 审计数组（agent_id → profile → 平台 → 轮次）。
- 可运行示例见 `examples/multi-platform-review/`（含离线 echo Agent 与真实平台参考配置
  `config.real.json`，可在未安装平台 CLI 时先验证调度链路）。

## 目录映射

`python -m goalanchor` 会根据目标和作用域计算目录，不拼接 shell 命令，也不写入未明确指定的目录：

| 目标 | 用户级默认目录 | 项目级默认目录 |
|---|---|---|
| Codex | `$CODEX_HOME/skills` 或 `~/.codex/skills` | `.agents/skills` |
| Claude Code | `~/.claude/skills` | `.claude/skills` |
| DSH | `$DSH_HOME/skills` 或 `~/.dsh/skills` | `.dsh/skills` |
| Zcode | 宿主配置的 Skill 根目录；安装时必须显式提供 `--destination` | 宿主配置的 `.zcode/skills` |
| Cursor | `~/.cursor/skills` | `.cursor/skills` |
| Gemini CLI | `~/.gemini/skills` | `.gemini/skills` |
| Antigravity | `~/.gemini/config/skills` | `.agents/skills` |
| OpenCode | `~/.config/opencode/skills` | `.opencode/skills` |
| Pi | `~/.pi/agent/skills` | `.pi/skills` |
| WorkBuddy | `~/.workbuddy/skills` | `.workbuddy/skills` |
| MiniMax Code | `~/.minimax/agents/<agent>/skills`、`~/.minimax/skills` | `.minimax/skills` |
| StepCode | `~/.stepcode/skills`、`~/.stepcode/agent/skills`、`~/.agents/skills` | `.stepcode/skills` |
| Agent Skills 通用根 | `~/.agents/skills` | `.agents/skills` |
| 其他工具 | `--destination` 指定 | `--destination` 指定 |

DSH 要求直接的一层目录 bundle：最终必须是 `<root>/goalanchor/SKILL.md`，不要再套一层仓库目录；其他宿主对 `.agents` 是否递归发现由各自实现决定，本工具始终生成这个标准第一层结构。

## 安装

在仓库根目录执行。首次使用建议先 dry-run：

```text
python -m goalanchor install --target claude --scope user --source skills/goalanchor --dry-run --json
```

安装到当前项目：

```text
python -m goalanchor install --target codex --scope project --project-root . --source skills/goalanchor
python -m goalanchor install --target claude --scope project --project-root . --source skills/goalanchor
python -m goalanchor install --target dsh --scope project --project-root . --source skills/goalanchor
python -m goalanchor install --target cursor --scope project --project-root . --source skills/goalanchor
python -m goalanchor install --target gemini --scope project --project-root . --source skills/goalanchor
python -m goalanchor install --target antigravity --scope project --project-root . --source skills/goalanchor
python -m goalanchor install --target opencode --scope project --project-root . --source skills/goalanchor
python -m goalanchor install --target pi --scope project --project-root . --source skills/goalanchor
```

安装后检查内容哈希：

```text
python -m goalanchor check --target claude --scope project --project-root . --source skills/goalanchor --json
```

默认不覆盖已有 Skill。确认要替换时才加 `--force`；路径不在目标表中时使用 `--target custom --destination <skill-root>`。

## 宿主说明

### Codex

`skills/goalanchor/SKILL.md` 可作为 Codex Skill 包安装。`agents/openai.yaml` 是可选的 Codex 界面元数据，其他宿主可以忽略它；规则正文不依赖这个文件。
在 Codex 中按 `$goalanchor` 调用；不再使用旧的 `$plan-audit`。
本机 CLI 0.177.4 已用默认（经本地 Magpie 网关路由的）模型 `auto/deepseek-v4.1-flash` 复验
App Server 全场景：smoke 返回 `GOALANCHOR_HOST_OK`；question 完成签名方向回调；cancel 到达
`turn_status=interrupted`；decline 正确拒绝审批请求；accept 达到 `closure=CLOSED` 且二次派发
`BLOCKED:ContractValidationError`；reconcile 完成 `UNKNOWN → SUCCEEDED → CLOSED`；real-review
四个真实角色（reviewer-1/2、arbiter、meta）全部 PASS，合计 198,008 tokens、四个独立 thread，
随后闭合并复验一次性消费阻断；efficiency probe 取得 20,475 tokens / 6.859s 并返回
`MEASURED / WITHIN_BUDGET`。本轮 user_agent 为
`goalanchor/0.177.4 ... (goalanchor; 0.10.3)`。证据位于
`<workspace>/Doc/03_验证与测试/audit/codex-appserver-*-20261217.json` 与
`<workspace>/Doc/03_验证与测试/audit/codex-efficiency-live-20261217.json`；0.167.2（2026-11-17）
与 0.163.0（2026-10-26）的记录保留为历史证据。`thread/tokenUsage/updated` 发生在审批回调
之后，不能作为同回合命令执行前的预算测量；需要额外宿主 forecast 时，当前正确结果是
`UNAVAILABLE` 并 fail closed。原生 UI 与签名 account 溯源仍未验证。

### Claude Code

项目级入口是 `.claude/skills/goalanchor/SKILL.md`，用户级入口是 `~/.claude/skills/goalanchor/SKILL.md`。通过 `/goalanchor` 直接调用，或由 `description` 触发自动加载。
当前 Claude Code 2.1.322 经本地 Magpie 网关完成真实三角色审核与 legacy `Workflow`
执行闭环。该证据不构成 StrictWorkflow 完成：CLI 不提供本实现所需的签名 runtime binding、
principal/account 来源和宿主审核投递证明。

### DSH

项目级入口是 `.dsh/skills/goalanchor/SKILL.md`，用户级入口是 `$DSH_HOME/skills/goalanchor/SKILL.md`。Skill 名必须保持 kebab-case；不使用 DSH 专用插件 API，因此可作为普通文件 Skill 加载。
DSH 的 Skill 名为 `goalanchor`；通过宿主的 Skill 加载入口选择该名称。
2026-11-16 在 DSH 0.2.2-rc.1 真实会话中验证了菜单发现、完整 Skill 文本注入和
PLAN/VERIFY/EXECUTE 规则遵守，宿主自带 Python 也能运行 CLI gate。该宿主机当前没有
基于 `tool_call` 的公开强制层，因此“Skill 被遵守”不等于“未批准工具无法绕过”。

### Zcode

Zcode 使用 `--target zcode --destination <skill-root>` 安装 Skill。其 Agent UI/调度方式由
Zcode 自己提供；只需把命名 Agent 映射到 `reviewer`、`arbiter` 和 `meta_reviewer` 三个逻辑
角色，或提供符合 JSON-over-stdio 协议的桥接命令。

Windows 桌面安装可能不注册 `zcode` PATH 命令。检测时应同时检查安装注册表、开始菜单和
安装目录中的 `resources/glm/zcode.cjs`，不能把 `Get-Command zcode` 失败解释为未安装。
本机当前为 3.18.2 桌面版，CLI 报告 0.17.1；两者分别记录。2026-11-17 已在新版本上
复跑有界协议验收：预检 `PREFLIGHT_VERIFIED`，一次无工具模型回合达到
`turn.completed` / `resultType=success`、0 工具调用、2,414 tokens、20.9s；CLI 二进制
SHA-256 已从 10 月的 `97490d0f…` 变为 `dd70b11e…`。桌面四角色审核与签名工作流 demo
仍是 3.16.3 / CLI 0.17.0 的证据。

2026-12-20 在同一安装版本上复验：协议预检 `PREFLIGHT_VERIFIED`，使用 `magpie` /
`auto/deepseek-v4.1-flash` / `medium` 完成一次关联无工具回合（`resultType=success`、
0 工具调用、2,510 tokens、16.218s）；`ark-code-latest/low` 预检通过但一次 send 返回
`turn.failed`（UNCLASSIFIED），本轮未采用。ZCode 通过项目 `.zcode/config.json` 发现
`goalanchor` MCP server（初始 `untrusted`），`workspace/mcp/trust` 接受后 `mcp/list`
的 `connect` 返回 `connected`、`toolCount=3`、`protocolEra=legacy`；该证据仅证明宿主
MCP 发现/信任/连接与工具列表加载，CLI app-server 路径不执行工具调用，桌面 UI 内 MCP
工具调用仍未验证。四角色合成审核提示（reviewer-1/2、arbiter、meta_reviewer，来源
2026-10-25 packet）经 app-server 使用 `magpie` / `auto/glm-5.3-flash` / `high` 全部
返回 `SUCCESS` + `FAIL` 且 packet digest 一致（合计 12,639 tokens）；这是 app-server
传输层证据，不是桌面 UI 四角色证据。证据位于
`<workspace>/Doc/03_验证与测试/audit/zcode-protocol-{preflight,send}-20261220.json`、
`<workspace>/Doc/03_验证与测试/audit/zcode-mcp-load-20261220.json` 与
`<workspace>/Doc/03_验证与测试/audit/zcode-appserver-four-role-review-20261220.json`。

`scripts/zcode_protocol_probe.py` 是仓库内的有界原生协议验收工具（不随 wheel 安装）。
执行 `python scripts/zcode_protocol_probe.py --help` 查看参数：显式指定 CLI、隔离工作目录、
Provider、模型和该模型支持的 reasoning level；Provider 配置只按路径交给宿主，不读写凭据。
默认仅预检，`--send` 才发送一次固定短句；请求 ID、session/input/turn 和终态必须关联，
`session/event.params.type` 是事件类型，`accepted: true` 只表示请求已接纳。
只有 `turn.completed` 且 `payload.resultType == success`、结果匹配、无工具调用才记成功。
超时保持 UNKNOWN，仅停止本次会话，不自动重发。若需 `--allow-workspace-mode-write`，
只对显式指定的隔离测试目录使用；宿主可能持久化该测试目录的模式偏好。
0.17.0 的计划状态与权限模式是两个字段：`mode=build` 可以同时 `planEnabled=true`。
探测器读取并核验本会话的 v4 conversation snapshot；不凭 `setMode` ACK 猜测计划状态。
创建时推理档位同时传入 `model.options.reasoningLevel` 和顶层 `thoughtLevel`，随后读回验证。
较大或无法解析的分片 snapshot 目前明确拒绝，不能降级为通过。

2026-10-25 本机记录：桌面 GLM-5.3-Flash 完成短句测试和四角色缺证据拒绝测试；
App Server 的 Coding Plan `ark-code-latest/low` 完成一次关联终态、零工具调用的真实测试。
详见 `<workspace>/Doc/03_验证与测试/audit/zcode-desktop-review-20261025.json` 与 `<workspace>/Doc/03_验证与测试/audit/zcode-protocol-plan-state-20261025.json`。

`scripts/zcode_goalanchor_bridge.py` 目前是实验性的 legacy/advisory 适配器。
它拒绝 Strict 输入、错误 envelope、多段 JSON 和不明确的终态；0.17.0 的 one-shot
`type: result` 输出缺少本适配器所需的明确成功标记，不能据此出具可信审核证明。
原生 UI 的真实模型答复另作证据，不能用离线 fake CLI 测试替代。
Strict question、approval、reconcile 和 closure 强制能力仍需独立验收。
2026-12-20 通过 `scripts/zcode_appserver_bridge.py` 运行 GoalAnchor `review-cycle` 时，
两名 reviewer 结果校验通过，但 arbiter 返回额外 `findings` 字段被严格字段集校验拒绝
（`role result has missing or unsupported fields`），四角色链路未完成；上述四角色证据
使用原始逐角色提示直接经 app-server 取证。该字段契约已修复（PR #64）：仲裁者提示词不再要求
`findings`（只有结果结构带该字段的评审者与元审核者才收到这条规则），ZCode 桥接也只容忍
这一个多余键，app-server 桥接同时补上 `strict_binding` 的启动前拒绝；真实宿主上的四角色
链路仍待重新取证。

当前源码另有零依赖的 `python -m goalanchor.mcp_server`，通过 MCP 暴露只读 gate 和能力
查询；它不授权、不做模型审核、也不拦截宿主工具。ZCode 3.18.2 / CLI 0.17.1 已通过
app-server `mcp/list` 验证项目 `.zcode/config.json` 的 `goalanchor` MCP server 加载
（`connected`、`toolCount=3`）；桌面 UI 内 MCP 工具调用与其他宿主的实际加载仍未验证。

### Antigravity

Antigravity 的 Skill 规范与 GoalAnchor 的 `SKILL.md` 兼容，目录由宿主固定发现：

- 工作区：`<workspace-root>/.agents/skills/goalanchor/`
- 全局：`~/.gemini/config/skills/goalanchor/`
- IDE 还兼容 legacy `~/.gemini/antigravity/skills/`；CLI 另有
  `~/.gemini/antigravity-cli/skills/` 和 `~/.gemini/skills/`

**原生安装（Skill + plugin hooks + MCP，推荐）**：

```text
python -m goalanchor antigravity install --scope project --with-graphify --hooks enforce
python -m goalanchor antigravity verify --live
```

安装器写入：

- Skill：沿用 `install --target antigravity` 的 user/project 路径。
- 工作区 plugin：`.agents/plugins/goalanchor/`，包含 `plugin.json`、`hooks.json`、
  `rules/AGENTS.md`、`mcp_config.json` 和 `scripts/`。
- Graphify：调用 `graphify antigravity install` 获取全局 Skill，并由 GoalAnchor
  安装器补齐 Graphify MCP、SessionStart/PreInvocation hooks；Graphify 自带的
  `~/.gemini/antigravity/mcp_config.json` 提示是旧路径，不采用。
- 权限模式：`--hooks audit|enforce|off`；`enforce` 才会 deny 未授权的变更类工具。
- **外层工作区**：如果 IDE 打开的是外层目录（`<workspace>`），
  而 Git/Python 仓库在子目录（如 `<workspace>\Project\GoalAnchor`），使用
  `--workspace-root` 让安装器同时写外层：

  ```text
  python -m goalanchor antigravity install --scope project --workspace-root <workspace> --with-graphify --hooks enforce
  python -m goalanchor antigravity verify --workspace-root <workspace>
  ```

  安装器会把 plugin 镜像到外层 `.agents/plugins/goalanchor/`，并把 Skill 写到
  外层 `.agents/skills/goalanchor/`；镜像原地覆盖，避免运行中的 MCP server
  锁定目录。不传 `--workspace-root` 时只写代码仓库。
- **工程图谱位置**：`--graphify-out <dir>` 同时把 Graphify MCP 指向该目录的
  `graph.json`，并在 graphify hook 中写入 `GRAPHIFY_OUT`；省略时依次读取
  `GRAPHIFY_OUT` 环境变量、已安装 plugin 配置，最后才回退到仓库 `graphify-out/`。
  本工作区的工程图谱位于 `<workspace>/Doc/GoalAnchor-Knowledge-Graph/graphify-out/`：

  ```text
  python -m goalanchor antigravity install --scope project --workspace-root <workspace> --with-graphify --hooks enforce --graphify-out <workspace>\Doc\GoalAnchor-Knowledge-Graph\graphify-out
  python -m goalanchor antigravity verify --workspace-root <workspace> --graphify-out <workspace>\Doc\GoalAnchor-Knowledge-Graph\graphify-out
  ```

MCP：Antigravity 2.39 只从以下位置读取 `mcpServers`：

- 全局：`~/.gemini/config/mcp_config.json`
- plugin：`<plugin-root>/mcp_config.json`（工作区 `.agents/plugins/goalanchor/` 或
  全局 `~/.gemini/config/plugins/goalanchor/`）

**没有**项目根 `.agents/mcp_config.json`；旧的 README/样例若写到该路径是错误
的。`examples/mcp/antigravity.mcp.json` 只保留为全局手工注册样例；原生安装优先
使用 plugin，避免全局配置绑定仓库绝对路径。`agy mcp list` 只列全局配置，不列
workspace plugin 的 server；验证 plugin 要在 `agy` 会话里看 server 分组，或看
`~/.gemini/antigravity*/mcp/` 的 schema cache。

Antigravity 2.39 把 plugin/global MCP 工具以 **lazy tools** 暴露：系统提示的
`<mcp_servers>` 段落列出 server 和工具名，但工具不会直接成为函数名。模型必须调用
内置的 `call_mcp_tool`：

```json
{"ServerName": "goalanchor_graphify", "ToolName": "graph_stats", "Arguments": {}}
```

GoalAnchor 的 server 是 `goalanchor_goalanchor`。插件规则和 Graphify 的
`PreInvocation` 提醒都写明了这个调用形状；看不到直接的 `graph_stats` 工具不等于
MCP 未加载。首次 MCP 调用会触发宿主权限确认：resource 为
`mcp / <server>/<tool>`（例如 `mcp / goalanchor_graphify/graph_stats`），
trigger 为 `TYPE_DEFAULT_FALLBACK`；这是 Antigravity 的权限层，不是 plugin 安装
失败。选择 Allow（或 Always allow）后即可继续；Antigravity 会把授权持久化为
`mcp(server/tool)`（本机实测为 `mcp(goalanchor_goalanchor/goalanchor_capabilities)`
与 `mcp(goalanchor_graphify/graph_stats)`），后续同类调用不再重复询问。当前会话的
`GetMcpServerStates` 会显示两个 server 为 `MCP_SERVER_STATUS_READY`，并列出各自
的工具。

2026-12-11 IDE 实测：`call_mcp_tool` 调用 `goalanchor_capabilities` 返回
`0.10.3 / 15 gates`；调用 `graph_stats` 返回 `3,873 nodes / 14,192 edges /
140 communities`，`EXTRACTED 89% / INFERRED 11% / AMBIGUOUS 0%`，commit
`5d1f406`（matches HEAD）。两条结果均来自 MCP，不是本地 `GRAPH_REPORT.md`
回退。同一轮 IDE 验收还验证了 `enforce` 的 `PreToolUse`：直接 `run_command` 被
deny，审计写入 `.goalanchor/antigravity/audit.jsonl`；只读 `call_mcp_tool` 不受
影响。

Hooks：Antigravity 支持 `SessionStart`、`PreToolUse`、`PostToolUse`、
`PreInvocation`、`PostInvocation`、`Stop`。GoalAnchor 的 `PreToolUse` 在
`enforce` 模式下要求先通过 `goalanchor_preflight` 取得精确 operation 的一次性
grant；只读工具直接放行。Antigravity 的 user/workspace hooks 在执行错误时
**fail open**，因此这是“可执行但非安全沙箱”的宿主层门控，不能替代不可绕过的
安全边界。`--hooks audit` 只记录不拦截，适合首次安装或排障。

Skill 预算：Antigravity 的 customization budget 约 20,000 tokens，与 subagents、
workflows 和 MCP tools 共享；GoalAnchor 的 `SKILL.md` 约 15 KB，插件本身不再
重复打包 Skill，避免双重占用。

`agy` 安装后可能不在当前 shell 的 PATH；先运行一次 `agy install`，或在自定义
`platforms.<name>.argv` 中使用绝对路径。在 Git Bash 中测试 `/goalanchor` 时要
注意 MSYS 路径转换：`/goalanchor` 会被改写成 `D:/.../goalanchor`；请改用
PowerShell，或设置 `MSYS_NO_PATHCONV=1`。

边界：Skill、rules 与 MCP 都是协议/提示层；只有 hooks 能在宿主执行前 deny。
Antigravity 的原生子 Agent 可用于多角色审核（`python -m goalanchor review-prompt ...`
渲染提示词后交给宿主拉起，再用 `gate --phase review-cycle` 校验）。`agy` CLI
有无头模式，可作为自定义 `platforms.<name>.argv` 的审核执行器；其 `-p` 通过
argv 接收提示词，长上下文需要自行桥接，因此 GoalAnchor 暂不把 Antigravity
列为内置 stdin 调度平台。

官方目录、MCP、hooks 与 plugin 规范见 `~/.gemini/antigravity/builtin/skills/agy-customizations/docs/`
以及 [Antigravity skills](https://antigravity.google/docs/skills/)、
[Antigravity MCP](https://antigravity.google/docs/mcp)、
[Antigravity hooks](https://antigravity.google/docs/hooks/)、
[Antigravity plugins](https://antigravity.google/docs/plugins)。

### 其他 Agent

优先使用 `.agents/skills/goalanchor/SKILL.md` 或工具文档指定的等价目录。若宿主只支持自定义目录，使用 `--target custom --destination`，并保留 `SKILL.md` 文件名和 `name: goalanchor`。

### Cursor、Gemini CLI、OpenCode

三者都支持标准 `SKILL.md` 目录形式，项目级默认入口分别是 `.cursor/skills`、`.gemini/skills` 和 `.opencode/skills`；本仓库的 `cursor`、`gemini`、`opencode` target 会生成对应目录。它们的其他配置（权限、信任、自动调用开关）仍由各宿主自己的配置控制，不由 GoalAnchor CLI 越权修改。表中的用户目录是宿主默认值，不额外假设宿主支持自定义环境变量。

### Pi

Pi 支持 `.pi/skills`、`.agents/skills` 和 `~/.pi/agent/skills`。本仓库的 `pi` target 使用 Pi 原生目录；也可以使用 `agents` target 复用中立目录。当前机器未安装 Pi，因此本地记录只覆盖目录投影和文件哈希，未覆盖 Pi 运行时自动发现。
Pi 的显式调用名为 `/skill:goalanchor`。

### WorkBuddy、MiniMax Code、StepCode

三个宿主都有自己的工具调用拦截面，因此 GoalAnchor 用宿主原生机制接入，而不是只放一个 Skill 文件。
本节的能力契约来自本机已安装宿主包的**一手代码**（WorkBuddy 5.13.2、MiniMax Code 3.1.28、StepCode 1.0.6）；
三个安装器的**出厂默认值都是 `--enforcement audit`**（只记录、不拦截）。真实会话里的宿主拒绝只在同族
CodeBuddy Code CLI 2.191.1 上采集到（证据见
`<workspace>/Doc/03_验证与测试/audit/codebuddy-cli-hook-denial-20261222.json`）；被适配的 WorkBuddy 桌面应用
本身没有 headless 入口，其 hook 加载、作用域与拒绝处理仍未验证。

| 宿主 | Skill 根目录 | 强制面 | MCP 配置 | 强制等级 |
|---|---|---|---|---|
| WorkBuddy | `~/.workbuddy/skills`（项目 `.workbuddy/skills`） | `~/.workbuddy/settings.json` → `hooks.PreToolUse`；`matcher` 是正则，命中后执行命令型 hook，可用 `permissionDecision` = `deny` / `ask` / `allow` | `~/.workbuddy/mcp.json` | `hooks` 模式 `LIMITED` |
| MiniMax Code | `~/.minimax/agents/mavis/skills`（主 agent 根目录优先级最高）、`~/.minimax/skills`（项目 `.minimax/skills`） | `~/.minimax/hooks.json`（顶层需 `"enabled": true`）或插件内 `hooks/hooks.json`；**门控不注册 `matcher`**——宿主把 matcher 当"精确候选"而不是正则，写 `mcp__.+` 会让每个 MCP 调用绕过门控；不带 matcher 时宿主对每次工具调用都跑处理器，由门控自己判定哪些调用需要授权 | 插件 `servers.mcp.json`（带 `GOALANCHOR_HOST`） | `hooks` 模式 `LIMITED` |
| StepCode | `~/.stepcode/skills`、`~/.stepcode/agent/skills`、`<项目>/.stepcode/skills`、`~/.agents/skills` | `~/.stepcode/agent/extensions/goalanchor-guard.mjs`：`pi.on('tool_call')` 返回 `{block: true}` 即被宿主拒绝；`audit`/`off` 不拦截，只有 `enforce` 才在助手跑起来并拒绝时拦下 | `~/.stepcode/config.toml` → `[mcp_servers.goalanchor]`（带 `GOALANCHOR_HOST`） | `extension` 模式 `LIMITED` |

**MiniMax Code 的宿主语义与另外两个不同**，门控按它的语义写：

- `matcher` 是**精确候选**列表而不是正则，所以门控**不注册 matcher**：宿主对每次工具调用都跑
  处理器，由门控自己判定哪些调用需要一次性授权（只读工具与未知工具照旧放行）。
- 宿主把**退出码 0 与 2 之外**的一切都当成 hook 失败并**放行**这次调用，所以门控启动器在
  自己起不来时（导入失败）必须自己输出拒绝并以 2 退出，而不是崩溃——崩溃就是失效开放。
- 宿主会为同一来源分配带 `_2` 后缀的运行时名，`goalanchor_2` 与 `goalanchor` 是同一个 server；
  门控按归一化后的名字判断，GoalAnchor 自己的 MCP 工具始终豁免。
- 用户作用域与项目作用域各注册一次门控时，同一次工具调用会被两个处理器各跑一遍：第一遍消费掉
  一次性授权，第二遍找不到授权就把已批准的操作拒掉。安装器因此拒绝重复注册（`--dry-run` 只警告），
  `verify` 报 `gate_duplicate` 与 `gate_duplicate_file`；门控另外记录"这次调用已被授权"，重复的
  处理器看到记录就放行。
- `verify` 还报 `gate_matcher_stale`：本机装的是 #66 之前的门控（matcher 还是旧的精确候选）时，
  MCP 覆盖并没有生效，重装一次即可。

**MCP server 知道自己服务哪个 host**：每个宿主写的 MCP 声明都带 `GOALANCHOR_HOST`，
`goalanchor_preflight` 按"显式 `host` 参数 → 该环境变量 → `antigravity`"解析 host。签发方因此与
门控落在同一个库里——否则授权会签进另一个宿主的库，那边的门控永远读不到，每一次变更类调用都被
判成"没有一次性授权"。

**授权签名在两侧归一**：签发方哈希的是 Python 对象，门控拿到的是宿主给的 JSON 文本再解析回来；
JSON 只有一种数字类型，`30.0` 到门控那里就是 `30`。整数值浮点在哈希前折成整数（超出精确整数范围
的浮点保持浮点），两边才算同一个操作——否则签好的授权永远消费不掉。

命令：

```text
python -m goalanchor workbuddy install --scope user [--enforcement audit|enforce|off]
python -m goalanchor minimax install --scope user [--enforcement audit|enforce|off]
python -m goalanchor stepcode install --scope user [--enforcement audit|enforce|off]
python -m goalanchor workbuddy verify --scope user
python -m goalanchor minimax verify --scope user
python -m goalanchor stepcode verify --scope user
```

每个安装器都会写：宿主原生插件包（`.codebuddy-plugin/plugin.json` / `.minimax-plugin/plugin.json` /
`step.plugin.json`）、Skill、强制面配置，并合并 MCP server。写入是原子的（临时文件 + `os.replace`），
旧文件留 `.bak`，重复执行结果不变；**不写穿符号链接**——`goalanchor install` 遇到符号链接目标会直接
拒绝并说明链接指向，需要 `--replace-link` 才会把链接换成 GoalAnchor 自有副本（链接指向的目录本身不受影响）。

StepCode 另外提供**原生审核子代理**：`~/.stepcode/agent/agents/goalanchor-{reviewer,arbiter,meta-reviewer}.md`，
正文沿用其它宿主同一套角色提示与 JSON 契约，可用 StepCode 自带的 `subagent` 工具并行拉起两名 reviewer，
再链式拉起仲裁与元审核。

一次性授权**按宿主分开存放**：`goalanchor_preflight` 的 `host` 参数取 `antigravity` / `workbuddy` /
`minimax` / `stepcode`，授权库互不通用，宿主 hook 只消费一次。

门控启动器**放在插件包之外**（WorkBuddy `~/.workbuddy/goalanchor/`、MiniMax Code
`~/.minimax/goalanchor/`）：宿主的插件管理器一旦移除插件目录，插件包内的命令就会失效，而宿主在
命令起不来时会拦下所有变更类调用。插件包本身**只承载 Skill**，不再声明门控、启动器或 MCP
server：宿主自己的 `~/.workbuddy/mcp.json` 是 MCP server 唯一的声明处，写的是解析好的
解释器绝对路径与 `-m goalanchor.mcp_server`，工作目录由宿主决定——插件包里的声明既起不来
（裸解释器没有模块参数），又把 server 的工作目录钉在插件目录下，签发方写出的授权库门控根本找不到。
**不再重复注册门控**——
若同一门控在 `settings.json` 与插件包里各注册一次，宿主注册插件后会跑两遍：第一次消费掉一次性
授权，第二次找不到授权，反而把刚被批准的操作拒掉。

启动器**只固定 enforcement 模式**，不固定项目目录：授权库路径由门控依据事件里的 `cwd` 解析，
与 `goalanchor_preflight` 写入的库一致。把安装期的项目目录写死，会让换到别的项目后的会话永远读到
另一个授权库，于是每一次变更类调用都被判成"没有一次性授权"。重装安装器会重写启动器，
所以 `--enforcement` 的切换立即生效。

启动器里也**不出现安装期的项目与它的虚拟环境**：`PYTHONPATH` 只有源码根，用户作用域的解释器
取自安装时正在运行的那个（若它就在安装期项目的 `.venv` 里，则退到该虚拟环境的基础解释器）。
否则那个 checkout 一旦被移动或删除，启动器就会指向一个过期或根本不存在的 GoalAnchor 包，
门控起不来——WorkBuddy 遇到命令起不来会拦下所有变更类调用。

授权由 MCP server 签发、门控消费，两边必须指向同一个库，而 MCP server 的工作目录门控看不见：
宿主按 MCP SDK 的约定用 `cwd = 条目里的 cwd ?? 宿主进程的工作目录` 启动 stdio server
（在同族 CodeBuddy Code CLI 2.191.1 的安装包里读到：`cwdDir: this.serverParams.cwd ?? process.cwd()`），
MiniMax Code 则固定用 home 目录。因此三个门控都会读**几个可能的库**：会话所在项目的库与 home
目录下的库——WorkBuddy 额外读门控进程工作目录下的那一个，StepCode 则按门控进程的工作目录解析
项目库，MiniMax Code 的 MCP server 固定以 home 目录为工作目录。读到的授权仍绑定会话与精确操作，
读第二个库不会放宽授权范围。
门控**不创建库**：库由签发授权的 MCP server 创建，不存在的库里不可能有授权。

每个适配器都在自己的 `paths` 模块里给出**唯一一份**清单 `candidate_grant_stores()`，门控与
`install`/`verify` 报告共用它：报告里的 `grant_stores_read` 就是门控实际会读的那些库
（只列已经存在的）。报告里那个固定的单库路径（`grants` / `grants_path`）只是项目那一个锚点，
不构成"门控只读这一个库"的承诺。

授权的**会话与模型绑定按门控知道的过滤**：WorkBuddy 的宿主不报告模型，门控拿不到这个绑定，
此时按任意模型匹配——否则 agent 把授权绑到自己的模型名上（agent 知道模型名，却不知道宿主会话 id），
授权就永远消费不掉。**会话绑定始终严格**：别的会话签发的授权不会被消费掉。

**enforcement 模式决定门控拦不拦**，三个宿主语义一致：`audit`（三个安装器的出厂默认）只记录不拦截，
记录里区分"有一次性授权覆盖这次操作"与"没有覆盖"，**即使一个授权库都不存在也照样放行**；
`enforce` 才在没有精确授权时拒绝变更类调用；`off` 什么都不做。

模式写在宿主实际执行的东西里——StepCode 扩展的 `const ENFORCEMENT`、WorkBuddy 启动器的
`--enforcement`、MiniMax Code hook 命令的 `--enforcement`——宿主自己从不报告它，因此三个宿主的
`verify` 都报 `enforcement` 字段，把门控实际生效的模式读回来给用户看。

StepCode 的拦截扩展是从 Python 模板渲染出来的 JavaScript，模板里的值一律按 **JSON 字面量**渲染
（`json.dumps`），所以未钉死授权库时写的是 `const STORE = null;` 而不是 Python 的 `None`——
后者不是 JavaScript 字面量，整个扩展会解析失败，宿主随后拦下每一次工具调用。扩展的行为由
`tests/js/test_stepcode_extension.cjs` 用 `node --test` 驱动真实渲染结果验证，CI 的 JavaScript
检查会执行它。

**已知边界**：三个强制面只覆盖变更类工具（WorkBuddy 的
`Bash|PowerShell|Edit|Write|MultiEdit|NotebookEdit` 与非 goalanchor 的 MCP 工具、
MiniMax Code 的 `bash|edit|write|memory|todowrite` 与 MCP 工具、StepCode 的 `bash|edit|write`），
只读工具永远放行。**fail-closed 的范围按宿主不同**：StepCode 把未知工具按变更类处理；WorkBuddy 与
MiniMax Code 把未知工具交给宿主自身的权限系统——这两个宿主的工具面无法在本机复核，把不认识的工具
一律拦下会误伤只读调用。两个宿主对 **MCP 工具调用**都按变更类处理，但 GoalAnchor 自己的 MCP 工具
（`goalanchor_preflight` 等）是例外：把签发授权的那一次调用拦掉，授权流程就永远无法开始。
宿主自身 hook 出错时的行为由宿主决定，GoalAnchor 的 hook 实现对变更类工具一律 fail-closed。
真实会话中的宿主拒绝事件只在同族 CodeBuddy Code CLI 2.191.1 上采集到，WorkBuddy 桌面应用仍未复验，
状态记为"已安装、未在真实会话复验"。

### PI-Desktop（vastsa）

PI-Desktop 与 Pi CLI 分开适配；桌面不会自动导入 `~/.pi`。使用
`python -m goalanchor.pi_desktop build --destination <新目录> --archive <新包.piplug>`
生成 Skill/Extension 插件，再通过宿主 Plugins 导入并审核权限。以 0.18.0 为最低基线，
后续版本按公开 API 能力检测，不依赖固定安装路径、私有 IPC 或数据库。

已验证 0.18.0 发行包的 manifest/Skill 描述投影及实际 ExtensionRunner 加载、命令、工具 Hook、
Python 预检和会话重建清零；0.18.0 与 0.19.1 的真实安装、审核、门控和卸载路径也已验收。
当前 PI-Desktop 0.22.0 上安装的是插件 0.10.1：真实对话框批准、一次性消费、Guard 运行时
闭环和 closure gate 双向行为已有宿主证据。完整 Strict store 生命周期、可信 account
溯源和执行 receipt 持久化仍未验证。仅在所列范围宣称实测；未知后续版本接受非关键新增
字段，必需接口不兼容时明确拒绝。

审核复用原有 Reviewer/Arbiter/Meta 及两轮策略，通过当前模型独立 completion 执行；
0.18.0 不提供公开的可见子会话派发。门控由用户 `/goalanchor-guard on` 主动启用，
经预检和宿主确认绑定单次精确工具调用。宿主 Hook 的 fail-open、模型额度与取消限制见
[`goalanchor/_pi_desktop/README.md`](goalanchor/_pi_desktop/README.md)。

### ChatGPT / OpenAI Skills API

ChatGPT 的工作区 Skill 和 OpenAI Skills API 属于上传/版本 API，不是本地目录自动发现。可以把安装器复制出的 Skill 目录压缩后上传，或通过对应 API 创建版本；本仓库不在本地 CLI 中伪造账号、上传和权限操作。

## 兼容性检查

```text
python -m goalanchor check --target agents --scope project --project-root . --source skills/goalanchor --json
```

检查失败时先确认：目标目录是否正确、Skill 是否被旧版本覆盖、`SKILL.md` 是否位于目录第一层，以及源文件和目标文件 SHA-256 是否一致。
