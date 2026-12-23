# 变更记录

本文件按 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 组织，
版本号遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

## [未发布]

以下内容属于 `v0.10.3` 之后、尚未进入新版本的维护线，不会出现在已发布
`v0.10.3` 的 wheel/sdist 中。相关改动已通过 PR #59、#60、#62、#63、#64、#65、#66、#67、#68 合入 `master`
（GitHub `f2518a2` → `0b87e69` → `1c991c3` → `93f6462` → `5c6c269` → `499c89b` → `c3981ce` → `0ce83a7`；
Gitee 同步提交 `1253b0c` → `16eb758` → `7df0444` → `2d31a86` → `5a006cd` → `4558c2f` → `15c78e8` →
`bbbfaa6`）；PR 使用 squash 合并，未重写历史。

### Added

- WorkBuddy、MiniMax Code、StepCode 三个宿主改为**原生接入**：各自使用宿主自己的工具调用
  拦截面，而不是只落一个 Skill 文件。
  - WorkBuddy：`python -m goalanchor workbuddy install|verify|uninstall` 写
    `~/.workbuddy/settings.json` 的 `hooks.PreToolUse`（`matcher` 为正则，决策用
    `permissionDecision` = `deny`/`ask`/`allow`）、`.codebuddy-plugin/plugin.json` 插件包、
    Skill 与 `~/.workbuddy/mcp.json`。
  - MiniMax Code：`python -m goalanchor minimax install|verify|uninstall` 写
    `~/.minimax/hooks.json`（顶层 `"enabled": true`）、`.minimax-plugin/plugin.json` 插件包
    （含 `servers.mcp.json`）、主 agent 的 Skill 根目录 `~/.minimax/agents/mavis/skills`。
  - StepCode：`python -m goalanchor stepcode install|verify|uninstall` 写 `step.plugin.json`
    插件包、`~/.stepcode/agent/agents/goalanchor-{reviewer,arbiter,meta-reviewer}.md` 三个原生
    审核子代理、`~/.stepcode/agent/extensions/goalanchor-guard.mjs` 拦截扩展
    （`pi.on('tool_call')` 返回 `{block:true}` 即被宿主拒绝）与 `config.toml` 的
    `[mcp_servers.goalanchor]`。
  - 三个安装器默认 `--enforcement audit`（只记录不拦截），确认宿主行为后再切 `enforce`；
    只读工具永远放行。未知工具是否按变更类处理按宿主不同：StepCode fail-closed，WorkBuddy 与
    MiniMax Code 交给宿主自身的权限系统（这两个宿主的工具面无法在本机复核）。
  - 强制等级按宿主契约登记：WorkBuddy/MiniMax Code 的 `hooks` 模式为 `LIMITED`，
    StepCode 的 `extension` 模式为 `LIMITED`；真实会话中的宿主拒绝事件尚未采集。
- 新增 `goalanchor install --target <host>` 的 `--replace-link` 与 `goalanchor uninstall
  --target <host>`：目标是符号链接时安装器**拒绝写穿**（避免改动 magpie 共享技能库等他人
  管理的目录），只有显式 `--replace-link` 才会把链接换成 GoalAnchor 自有副本且不触碰链接目标；
  卸载只删除通过校验的 GoalAnchor 自有目录，遇到符号链接直接拒绝。
- 新增 `goalanchor/_grants.py`：跨进程一次性授权库成为宿主无关的共享实现，Antigravity、
  WorkBuddy、MiniMax Code、StepCode 共用；`goalanchor_preflight` 新增 `host` 参数
  （`antigravity`/`workbuddy`/`minimax`/`stepcode`），授权按宿主分库，互不通用。
- 新增 `python -m goalanchor mcp --target <workbuddy|minimax|stepcode>`：把只读
  `goalanchor.mcp_server` 合并进宿主原生配置（`~/.workbuddy/mcp.json`、
  `~/.minimax/mcp.json`、`~/.stepcode/config.toml` 的 `mcp_servers`），保留用户已有的
  `magpie`/`node_repl` 等条目；StepCode 的 Skill 发现由 `config.toml` 顶层 `skills` 数组驱动，
  同一条命令一并登记 Skill 根目录。写入原子（`.bak` 备份 + `os.replace`）且幂等，
  `config.toml` 内联 `mcp_servers` 表时明确失败并保持原文件不变。StepCode 的 `skills`
  数组改为可选（`--register-skills`）：宿主的 `~/.stepcode/skills`、`<项目>/.stepcode/skills`
  会被自动发现，再登记一次反而会让同一 Skill 出现两份。
- 零依赖 stdio MCP server：通过 NDJSON JSON-RPC 暴露 `goalanchor_gate`、
  `goalanchor_preflight` 与 `goalanchor_capabilities`；preflight 只签发宿主 hook
  可消费的一次性 operation grant，不执行宿主工具。附带通用与 ZCode 注册样例。
- Antigravity 接入：新增 `--target antigravity`（全局 `~/.gemini/config/skills`、
  工作区 `.agents/skills`）及只读 MCP 注册样例 `examples/mcp/antigravity.mcp.json`。
  `agy` 无头模式暂作为自定义 `platforms.<name>.argv` 建议，不列为内置 stdin 调度平台。
- Antigravity 原生适配：新增 `python -m goalanchor antigravity install|verify|uninstall`。
  安装器写 workspace plugin（`.agents/plugins/goalanchor/`）、hooks、rules、
  GoalAnchor/Graphify `mcp_config.json`，并调用 `graphify antigravity install` 后
  校正 Graphify 的旧 MCP 路径；支持 `--scope project|user`、`--hooks audit|enforce|off`、
  `--migrate-global`、`--dry-run`。新增 `goalanchor_preflight` MCP 工具与跨进程
  SQLite 一次性 grant；Antigravity `PreToolUse` 在 enforce 模式下按精确 operation
  消费 grant，只读工具放行。Antigravity user/workspace hooks 出错时 fail open，
  因此这是宿主层门控而非安全沙箱。
- Antigravity 外层工作区：`install|verify|uninstall` 新增 `--workspace-root`。当 IDE
  打开外层目录、Git/Python 仓库在子目录时，安装器会把 plugin 镜像到外层
  `.agents/plugins/goalanchor/` 并安装外层 Skill；镜像原地覆盖，避免运行中的 MCP
  server 锁定目录。`verify --workspace-root` 同时校验代码仓库与外层两份 plugin。
- Antigravity lazy MCP：2.39 将 MCP 工具作为 Lazy tools 暴露，plugin rule 与
  Graphify `PreInvocation` 提醒改为 `call_mcp_tool` 的精确 ServerName/ToolName
  调用；IDE 内 `goalanchor_capabilities`、`graph_stats` 与 `PreToolUse` deny 均已
  实测。
- Graphify 上游快照从 v0.9.45 升级到 v0.9.129（commit `10e7522`）：同步
  `skill-codex.md` 与 6 个变更的 references，保留 License/NOTICE 和 GoalAnchor
  来源说明；`graphifyy` CLI 同步升级到 0.9.129。`graphify-out/` 未重建。
- ZCode 免插件权限面探针：区分 CLI/app-server 无执行钩子、桌面宿主内部审批门与标准 MCP
  路线；不把模型输出的工具文本记为真实执行。
- Claude Code 2.1.322、DSH 0.2.2-rc.1 与 ZCode 协议层的真实宿主证据归档。
- `Workflow` / `StrictWorkflow` 可选接入效率准入：成对注入 `efficiency_runtime` 与
  `efficiency_observation_provider`；派发前校验观测绑定的 tool、operation fingerprint
  与 review risk。缺失观测、UNKNOWN token、超预算、超时、重复操作或证据错绑均 fail-closed，
  且在一次性授权消费前阻断。
- 新增 `efficiency_host` 宿主测量桥接：`RecordedUsageEfficiencyObservationProvider`
  将真实 token/耗时绑定 Workflow 语义；`CodexTurnUsageTracker` 从 App Server
  `thread/tokenUsage/updated` 读取宿主累计 token，以单调时钟在准入时重算耗时，并按
  thread 独立保存累计基线。Codex live probe（0.169.0）实测
  36,217 tokens / 4.281s，并得到 `MEASURED / WITHIN_BUDGET`。
- 新增 `efficiency_admission` 持久准入账本：append-only SQLite admission history 与
  每 scope 一个累计预算 head；跨进程写入使用 `BEGIN IMMEDIATE`，支持幂等重放、
  `CONFLICT` 拒绝和单调 head，并在每次读写时核对完整表/触发器 DDL。`EfficiencyRuntime` 可选注入该账本；
  Workflow/StrictWorkflow 在 execute/resume 前传入 goal/baseline/review scope 与
  attempt/recovery 幂等键。
- 持久准入 hardening：budget head 同时绑定 scope、token/time budget 并禁止删除、换 scope
  或放宽策略；payload/row 的 request digest、admission ID、决策字段逐项校验；完整
  allowed/denied 历史重算 generation 与累计用量，head 丢失、链不一致或 DDL 缺失/改写时
  新 admission、重放和证据读取均 fail closed；同幂等键重复请求不再推进 watchdog。

### Changed

- 状态文件、宿主矩阵、需求验收矩阵、中英文 README、Agent 兼容性说明与验证索引刷新到
  `master` PR #55 后的 `d79f0c1` / `0.10.3` 基线，并明确区分“当前安装版本”和
  “深度验收版本”。
- 新增 v0.10.3 发布资料勘误：插件包实际 SHA-256 为
  `905daa5e…a20353b6a1`，原发布说明中的 `d9653e…` 是错误值；已发布 tag 与 Release
  保持原样，勘误只在 tag 后的维护材料中记录。
- 历史验收证据迁移：`audit/` 下 37 个宿主/协议 JSON、8 个 JUnit XML 与 `zcode-acceptance-20261025.md`
  迁至 `<workspace>/Doc/03_验证与测试/audit/`，文档引用已更新；仓库 `audit/` 仅保留 `README.md`、
  `acceptance-map.json` 与 `contract-mapped-tests.xml`。
- 发布包移出 Git：`delivery/` 下 10 个 wheel/tar.gz 改为仅通过 GitHub Release 分发，仓库保留
  `release-manifest.json`、`SHA256SUMS.txt`、发布说明与 README；`.gitignore` 忽略
  `delivery/*/*.whl` 与 `delivery/*/*.tar.gz`，CONTRIBUTING 与各版本交付 README 同步更新。
- Antigravity 安装器新增 `--graphify-out <dir>`：Graphify MCP 指向该目录的 `graph.json`，
  graphify hook 写入 `GRAPHIFY_OUT`；省略时依次读取 `GRAPHIFY_OUT` 环境变量、已安装 plugin
  配置，最后回退到仓库 `graphify-out/`。本工作区工程图谱迁至
  `<workspace>/Doc/GoalAnchor-Knowledge-Graph/graphify-out/`，仓库不再生成 `graphify-out/`。

### Fixed

- **WorkBuddy 插件包里的 MCP 声明起不来，也把授权库写偏了**：插件包的 `mcp.json` 声明的是
  `command: "python"` 且没有模块参数——裸 `python` 会把 stdin 当成 Python 表达式读掉就退出，
  MCP server 根本不会完成握手（实测 `initialize` 请求无任何响应）；它还把 server 的工作目录
  钉在 `${PLUGIN_ROOT}`，于是 server 写的授权库落在插件目录下，而门控只在会话项目、门控工作
  目录与 home 目录里找。宿主一旦注册这个插件包，`goalanchor_preflight` 不可用，授权发不出来，
  enforce 模式下每一次变更类调用都会被拒。现在**插件包不再声明 MCP server**：宿主自己的
  `~/.workbuddy/mcp.json` 是唯一的声明处，写的是解析好的解释器绝对路径与
  `-m goalanchor.mcp_server`，工作目录由宿主决定，签发方与门控因此落在同一个库里。
- **`GOALANCHOR_WORKBUDDY_GRANTS` 现在签发方也认**：此前只有门控认这个覆盖，签发授权的 MCP
  server 仍按自己的 `cwd` 写库，于是"钉住授权库"必然造成两边对不上，每一次变更类调用都被拒。
  现在 `_grants.host_store_path` 对 WorkBuddy 走适配器的 `store_path()`，与门控读的是同一个文件。
- **MCP 工具的只读判定不再被"看起来像只读"的名字骗过**：判定只看名字里的动词，`search_replace`、
  `web_write`、`read_write`、`list_files_and_remove` 这类名字都会落到变更类并需要一次性授权；
  `web_search`、`get_file_contents` 这类仍是只读。
- **audit 模式现在会查授权库**：此前 audit 分支根本不查库，无论那次操作有没有被授权覆盖，
  审计记录里写的是同一句话——而这正是 audit 模式唯一要回答的问题。现在 audit 会查一次库
  （只查不消费），记录会区分"有授权覆盖"与"没有授权覆盖"。
- **插件包文件与门控启动器改为原子写入**：此前用 `path.write_text` 直写，与文档承诺的
  "临时文件 + `os.replace`、旧文件留 `.bak`"不符；启动器现在每次安装都会重写，宿主可能正好
  在读它，写到一半的命令会让宿主拦下所有变更类调用。现在两者都走临时文件 + `os.replace`，
  并留 `.bak`。
- **升级后的插件包会清掉它不再拥有的旧文件**：#66 之前的插件包里有两个启动器（其中一个把
  授权库钉死在安装期的项目上），重装安装器不会删它们，包里仍然留着那份会自己变旧的启动器。
  现在 `write_plugin` 会清掉 `scripts/`、`hooks/` 与旧目录名。
- **`uninstall --dry-run` 不再谎报"已删除"**：此前 dry run 也会把插件包、启动器与 MCP 条目
  报成 `removed: true`，而文件都还在盘上。现在 dry run 报 `removed: false` 与
  `would_remove: true`。
- **用户作用域的启动器不再依赖某个项目**：此前用户作用域的启动器跑的是安装期项目的
  `.venv` 解释器，那个项目被移动或删除后启动器就起不来，宿主于是拦下所有变更类调用。
  现在用户作用域用安装时正在运行的解释器，项目作用域仍用项目的虚拟环境。

- **门控不会按自己看不见的绑定拒掉授权**：授权可以绑定会话与模型，但 WorkBuddy 的宿主**不报告
  模型**，门控拿不到这个绑定。此前门控把"未知的模型"当成"只接受未绑定模型的授权"，于是 agent
  若把授权绑到自己的模型名上（agent 知道自己的模型名，却不知道宿主的会话 id），授权就永远消费
  不掉，每一次变更类调用都被判成"没有一次性授权"。现在门控用 `None` 表示"宿主没有报告模型"，
  此时按任意模型匹配；**会话绑定仍然严格**——别的会话签发的授权依旧消费不掉。
- **门控会读到 MCP server 真正写入的那个授权库**：授权由 MCP server 签发、门控消费，两边必须指向
  同一个库，而 MCP server 的工作目录门控看不见——宿主按 MCP SDK 的约定用
  `cwd = 条目里的 cwd ?? 宿主进程的工作目录` 启动 stdio server（同族 CodeBuddy Code CLI 2.191.1
  的安装包里是 `cwdDir: this.serverParams.cwd ?? process.cwd()`），MiniMax Code 则固定用 home 目录。
  此前 WorkBuddy 只读事件 `cwd` 推导出的那一个库，StepCode 只读门控进程工作目录下的那一个库：
  只要两者不同，签发的授权就永远读不到，于是每一次变更类调用都被判成"没有一次性授权"。
  现在三个门控都读几个可能的库（会话项目、门控工作目录、home 目录）；授权仍绑定会话与精确操作，
  读第二个库不会放宽授权范围。门控也**不再创建库**：库由签发授权的 MCP server 创建。
- **StepCode 的拦截扩展有了行为测试**：扩展是从 Python 模板生成的 JavaScript，Python 侧另有一份
  分类规则，两份实现可能各自漂移——PR #66 修掉的死锁（扩展拦死 `goalanchor__goalanchor_preflight`）
  在 Python 侧有断言，JS 侧此前完全没有测试，CI 的 JavaScript 检查也只覆盖两个上游脚本。
  现在新增 `tests/js/test_stepcode_extension.cjs`，用 `node --test` 驱动真实渲染出的扩展：
  只读工具放行、GoalAnchor 自身的 MCP 工具放行、无授权的变更类调用被拦、有精确授权的调用放行且
  授权一次性、工具名与参数里的引号/反斜杠/中文不会破坏扩展。
- **StepCode 门控不再拦死自己的授权签发方**：扩展此前对 `{find, grep, ls, read}` 之外的工具一律
  fail-closed，而 StepCode 把 MCP 工具暴露为 `<server>__<tool>`，于是
  `goalanchor__goalanchor_preflight` 本身被拦——签发授权的那一次调用无法执行，授权流程永远无法开始，
  每一个变更类调用都被判成"没有一次性授权"。GoalAnchor 自己的 MCP 工具现在豁免门控
  （`goalanchor/_stepcode/guard.py`），扩展与 Python 判定共用同一份前缀表。
- **StepCode 补上 `--enforcement`**：此前 `goalanchor/_stepcode/` 下没有任何 `enforcement` 字样，
  `python -m goalanchor stepcode install --scope user` 装上去的是一个**永久硬拦**且没有关闭开关的
  门控，文档所写的"先 audit 再 enforce"在宿主上无法执行。现在三个宿主一致支持
  `--enforcement audit|enforce|off`，出厂默认 `audit`；audit 模式只记录不消费授权
  （新增 `goalanchor/_grants.peek()`），并写入 `.goalanchor/stepcode/audit.jsonl`。
- **StepCode 的授权库不再冻结在安装期**：扩展此前把安装时的绝对授权库路径写死进源码，而
  `goalanchor_preflight` 按自己的 `cwd` 写库，换项目后签发与消费指向两个库。现在扩展不写死路径，
  由守卫子进程按工作目录解析，与 MCP server 的解析规则一致。
- **StepCode 的拦截扩展此前渲染出非法 JavaScript**：模板里的值用 Python 的 `repr` 渲染，而
  扩展不钉死授权库时 `None` 会被写成 `const STORE = None;`——`None` 不是 JavaScript 字面量，
  整个扩展解析失败，宿主加载不了扩展，于是**每一次工具调用都被拦下**（连只读工具也一起）。
  现在模板里的值一律用 `json.dumps` 渲染（`const STORE = null;`），`verify` 读 enforcement
  的解析也跟着改；新增回归测试：未钉死授权库的渲染结果要通过 `node --check`。
- **StepCode 的 audit 模式此前会拦下工具调用**：门控在"一个授权库都不存在"时直接走拒绝分支，
  于是 audit 模式下第一次调用就被拒——而 audit 的承诺是"只记录不拦截"。现在 audit 分支先于
  拒绝分支：没有库时按"没有一次性授权覆盖这次操作"记录后放行；enforce 模式仍然拒绝。
- **`verify` 现在报出门控实际生效的 enforcement 模式**：模式写在宿主实际执行的东西里
  （StepCode 扩展的 `const ENFORCEMENT`、WorkBuddy 启动器的 `--enforcement`、MiniMax Code hook
  命令的 `--enforcement`），宿主自己从不报告它。此前只有 StepCode 的 `verify` 会报它，另外两个
  宿主的用户按文档切到 enforce 之后无从确认切换是否生效。现在三个宿主的 `verify` 都报
  `enforcement` 字段。
- **报告里的授权库清单现在就是门控真正会读的那些**：三个适配器各自维护"门控会读哪些库"的清单，
  此前清单写在门控里（内联逻辑），报告里却只给一个固定的库路径——用户据此签发授权，就会签到
  门控读不到的库里，每次变更类调用都被判成"没有一次性授权"。现在每个适配器都在自己的 `paths`
  模块里给出唯一一份 `candidate_grant_stores()`，门控与 `install`/`verify` 报告共用它；报告新增
  `grant_stores_read` 字段，列出门控实际会读的库（只列已存在的：门控从不创建库，不存在的库里
  不可能有授权）。StepCode 的 `grants_path`/`audit_path` 也改走共享解析，不再自己拼路径、
  不再写死库文件名。
- **StepCode 门控此前把工具名强制小写**：签发方按 preflight 记录里的名字签发授权，门控却按宿主
  报上来的名字（强制小写）查找——记录写 `Bash`、宿主报 `bash` 时，这份授权永远消费不掉，操作被
  永久拒绝，agent 只会一次次重新 preflight。现在分类仍按大小写不敏感，查找按宿主报上来的原名。
- **StepCode 门控此前把整个操作负载塞进命令行**：Windows 的命令行只有 32767 字符，而 preflight
  允许的操作可达 32 KiB，于是 `spawn` 以 `ENAMETOOLONG` 起不来，已批准的操作被永久拒绝。现在
  负载走 stdin，命令行不再有长度上限。
- **StepCode 门控此前把"门控没跑起来"当成拒绝**：`audit` 与 `off` 两种模式文档写的是不拦截，
  但助手起不来时（解释器不存在、负载超限、超时）扩展一律拒绝。现在 `off` 模式根本不拉起助手，
  `audit` 模式记录后放行，只有助手真的跑起来并返回非零才算拒绝，两种情况的提示语也分开了。
- **StepCode 的 audit 模式在"门控跑起来却没给出结论"时仍然拦下调用**：门控读不到授权库时以
  非零码退出，扩展照旧拒绝，而 audit 的承诺是"只记录不拦截"。现在 audit 模式下门控没给出
  "拒绝"的结论就放行并记录；失败记录也不再只在钉死授权库时才有——未钉死时（默认的用户作用域
  安装）扩展按门控同样的规则解析出审计目录，失败也进审计文件。
- **StepCode 门控此前一个授权库读不动就整体拒绝**：门控要读几个可能的库（签发方的工作目录门控
  看不见），一个损坏的库就打断了整个扫描，后面那个真正存着授权的库根本没被读到。现在某个库读不动
  就继续试下一个，全部试完仍无授权才拒绝，并把读库失败的原因带进提示。
- **WorkBuddy 启动器此前仍把安装期项目写进 `PYTHONPATH`**：文档写的是"启动器只固定 enforcement
  模式，不固定项目目录"，而启动器仍把安装期的 checkout 放进 `PYTHONPATH`——那个 checkout 一旦被
  移动或删除，启动器就会指向一个过期或根本不存在的 GoalAnchor 包，门控起不来，宿主于是拦下所有
  变更类调用。现在 `PYTHONPATH` 只有源码根；用户作用域的解释器也不再取自安装期项目的虚拟环境
  （解释器就在那个 `.venv` 里时退到该虚拟环境的基础解释器）。
- **MiniMax 门控此前可以靠参数里的一个字符串解锁**：判定"这次调用是不是 GoalAnchor 自己的 MCP
  调用"时，会递归扫描全部参数，任何一个嵌套字典里的 `server: "goalanchor"` 就把这次变更类调用
  放行——而那些参数只是被调工具的参数。现在只看执行器载荷顶层承载 server/tool 的字段，
  自由文本里提到 GoalAnchor 不再解锁门控。
- **MiniMax 门控此前认不出宿主分配给同一个 server 的运行时名**：宿主会给同一来源分配带 `_2`
  后缀的名字（`goalanchor_2`），门控此前按 server 名精确比对，于是 GoalAnchor 自己的签发器
  被当成变更类，enforce 模式下再也签不出授权（与 #66 在 StepCode 上修掉的死锁同一类）。现在归一化
  server 名，并把工具名作为权威信号。
- **MiniMax 用户作用域的门控此前钉在安装期 checkout 的 `.venv` 上**：仓库被移动或虚拟环境被重建
  后启动器起不来，而宿主把退出码 0/2 之外的一切都当失败并**放行**这次调用——门控就此失效开放。
  现在用户作用域用安装时正在运行的解释器，启动器在导入失败时自己输出拒绝并以 2 退出。
- **MiniMax 的 `matcher` 此前按正则写**：宿主把 matcher 当"精确候选"列表，`mcp__.+` 永远不匹配，
  每个 `mcp__<server>__<tool>` 调用都绕过门控。现在门控不注册 matcher，由门控自己判定哪些调用
  需要授权。
- **MiniMax 双作用域重复注册此前会把已批准的操作拒掉**：用户作用域与项目作用域各注册一次门控，
  同一次调用被两个处理器各跑一遍，第一遍消费掉一次性授权，第二遍找不到授权就拒绝。现在安装器
  拒绝重复注册（`--dry-run` 只警告），`verify` 报 `gate_duplicate`/`gate_duplicate_file`，门控另外
  记录"这次调用已被授权"让重复的处理器放行。
- **MiniMax 的只读判定此前会放过没列入的变更动词**：`web_publish`、`web_deploy`、`info_publish`
  这类名字被当成只读。现在改成白名单式判定：只读词表之外的都按变更类处理。
- **MiniMax 的 `verify` 此前看不出装的是旧门控**：本机装的是 #66 之前的版本（matcher 还是旧的
  精确候选，MCP 覆盖并未生效），`verify` 却照常报好。现在报 `gate_matcher_stale` 并计入 `ok`。
- **`goalanchor_preflight` 此前把 host 硬编码成 `antigravity`**：每个适配器写的 MCP 声明都没告诉
  代理该传哪个 host，授权签发进了 Antigravity 的库，StepCode/MiniMax Code/WorkBuddy 的门控永远
  读不到它。现在每个宿主写的 MCP 声明都带 `GOALANCHOR_HOST`，preflight 按"显式参数 → 环境变量 →
  antigravity"解析 host，签发方与门控落在同一个库里。
- **`peek()`/`consume()` 此前会把授权库文件创建出来**，与"门控从不创建库"这句承诺相反：库应由签发
  授权的 MCP server 创建。现在读路径用 `mode=ro`、写路径用 `mode=rw` 打开已有的库，文件不存在就
  直接返回"没有授权"，连目录都不再被创建。
- **授权签名此前在两侧可能不同**：签发方哈希的是 Python 对象，门控拿到的是宿主给的 JSON 文本再
  解析回来，而 JSON 只有一种数字类型——`30.0` 到门控那里就是 `30`，两个哈希不同，签好的授权永远
  消费不掉。现在整数值浮点在哈希前折成整数（超出精确整数范围的浮点保持浮点），两边一致。
- **CI 的 JavaScript 检查现在覆盖 StepCode 扩展**：此前 `node --test` 只跑
  `tests/js/test_pi_desktop.cjs`，StepCode 扩展的行为测试在 CI 上从不执行，扩展渲染成非法
  JavaScript 也就不会被发现。现在同一个 job 里渲染真实扩展并跑
  `tests/js/test_stepcode_extension.cjs`，另加一道 `node --check` 检查未钉死授权库的渲染结果。
- **WorkBuddy 的 `--enforcement` 切换立即生效**：启动器此前只在文件不存在时写一次，于是
  `install(--enforcement audit)` 之后再 `install(--enforcement enforce)` 仍是 audit（实测
  `LAUNCHER REWRITTEN: False`）。现在每次安装都重写启动器，文档所写的切换步骤才成立。
- **WorkBuddy 启动器不再钉死安装期项目与授权库**：启动器此前导出
  `GOALANCHOR_WORKBUDDY_ROOT` 与 `GOALANCHOR_WORKBUDDY_GRANTS`，把安装时的项目根与授权库路径写死，
  换到别的项目后门控读的是一个 `goalanchor_preflight` 从不写入的库，于是每一次变更类调用都被拒。
  现在启动器只固定 enforcement 模式，项目根与授权库由门控依据事件里的 `cwd` 解析。
- **WorkBuddy 插件包不再携带第二份门控启动器**：插件包里的 `scripts/goalanchor-*-hook.cmd` 会
  独立变旧（自带一份 `--enforcement`），与"插件包只承载 Skill 与 MCP 声明"的约定矛盾。现在插件包
  不再写启动器，门控启动器只存在于插件包之外。
- **MiniMax Code 的出厂 `--enforcement` 默认值改为 `audit`**：此前 CLI、安装器与 hook 的默认值都是
  `enforce`，与 README/AGENT-COMPATIBILITY 所写"三个宿主默认 audit"不符；该宿主上尚未观察到一次
  真实会话的宿主拒绝，默认值现与另外两个宿主一致。
- **MiniMax Code 的门控覆盖到 MCP 工具调用**：门控此前只认 `bash|write|edit|memory|todowrite`，
  其余工具归为 unknown 并放行，于是宿主侧的 MCP 执行器 `mcp_invoke`（以及 `mcp__<server>__<tool>`
  形式）完全不受门控约束。现在 MCP 工具调用按变更类处理，`matcher` 相应扩到
  `bash|edit|memory|todowrite|write|mcp_invoke|mcp__.+`；GoalAnchor 自己的 MCP 工具仍然豁免，
  否则签发授权的调用会被自己拦死。豁免只看承载 server/tool 名的字段，自由文本参数里提到
  goalanchor 不会解锁门控。
- `verify` 不再报告从未被写出的 `plugin_hooks` / `plugin_hooks_exists`：这两个字段描述
  `hooks/hooks.json`，而插件包按约定不写它，字段恒为 false，读起来像安装坏了。
- `goalanchor/_workbuddy/paths.py` 与 `install.py` 的模块注释与实际行为对齐：
  只跟随 `WORKBUDDY_CONFIG_DIR`（`CODEBUDDY_CONFIG_DIR` 属于 CodeBuddy CLI，刻意不跟随），
  显式 `home` 参数优先于环境变量；插件包不写 `hooks/hooks.json`。
- 仲裁者提示词不再要求填写 `findings`（PR #64）：仲裁者的结果结构只有 `summary`/`rationale`，并没有
  `findings` 字段，而共用的字段规则会要求 verdict 为 WARN/FAIL 时给出非空 `findings`。ZCode
  桥接按字段集合严格校验，模型一旦照提示多给 `findings`，整轮评审就以「role result has missing
  or unsupported fields」失败；Codex 路径则把多余键静默丢弃，两个宿主的实际行为并不一致。
  现在 `findings` 规则只发给结果结构里确实带该字段的评审者与元审核者
  （`goalanchor/platforms/platform_prompt.py` 的 `field_rules()`），StepCode 的三个原生子代理
  档案同步生效。
- ZCode CLI 桥接对仲裁者结果只容忍一个多余的 `findings` 键并丢弃它：该键不属于仲裁者契约，
  丢弃不会丢掉契约要求的证据（裁决写在 `summary`/`rationale`，发现项由评审者与元审核者承担）。
  其余多余键（如 `model`）与任何缺失字段仍然照原样失败，评审者与元审核者的严格校验不变。
- ZCode app-server 桥接补上它文档里承诺的 `strict_binding` 拒绝：该传输不产出 Strict 证明，
  带 Strict 绑定的请求现在在任何一次 app-server 启动之前被拒绝（此前只有 CLI 桥接做了这个
  检查）。

### Verified

- 三个原生宿主门控复核（PR #68）：pytest 1,614 passed / 0 failed / 0 skipped；Ruff、Mypy 76 文件、
  Skill bundle sync 通过；`node --test tests/js/test_stepcode_extension.cjs` 6/6 通过，
  未钉死授权库的扩展渲染结果 `node --check` 通过。复核期间修掉两处自查出的严重缺陷：扩展渲染出
  `const STORE = None;`（不是 JavaScript 字面量，整个扩展解析失败，宿主随后拦下每一次工具调用）
  与 audit 模式在"一个授权库都不存在"时反而拒绝工具调用；两条都补了回归测试。CI 的 JavaScript
  检查新增"渲染真实扩展并跑行为测试"与"未钉死授权库的渲染结果要过 `node --check`"两步。
- ZCode 仲裁者字段契约修复（PR #64）：pytest 1,580 passed / 0 failed / 0 skipped；Ruff、Mypy 76 文件、
  Skill bundle sync 通过。四条新断言在修复前均为红灯（提示词契约、StepCode 档案、仲裁者
  多余 `findings` 键、app-server 的 `strict_binding` 拒绝），修复后转绿；新增
  `tests/test_zcode_appserver_bridge.py`。

- pytest 1,314 passed / 0 failed / 0 skipped（188.491s，
  `<workspace>/Doc/03_验证与测试/audit/full-suite-0.10.3-post-mcp.xml`）；Ruff、Mypy 43 文件、Skill sync、fixtures
  12/12 与 Node 21/21 通过；PR #53 CI 15/15。
- 2026-11-19 Efficiency runtime/host-provider/admission 切片：pytest
  `1,428 passed / 0 failed / 0 skipped`（136.685s，
  `<workspace>/Doc/03_验证与测试/audit/full-suite-efficiency-admission.xml`）；Ruff、Mypy 45 文件与 Skill
  sync 通过。
- Codex App Server 全场景在 0.177.4 上复验（默认模型 `auto/deepseek-v4.1-flash`，经本地
  Magpie 网关）：smoke 返回 `GOALANCHOR_HOST_OK`；question 完成签名方向回调；cancel 到达
  `interrupted`；decline 正确拒绝审批；accept `closure=CLOSED` 且二次派发
  `BLOCKED:ContractValidationError`；reconcile `UNKNOWN → SUCCEEDED → CLOSED`；四角色真实审核
  （reviewer-1/2、arbiter、meta 全 PASS，四个独立 thread，198,008 tokens）后闭合；
  efficiency 取得 20,475 tokens / 6.859s 并返回 `MEASURED / WITHIN_BUDGET`。此前
  0.167.2 / 0.163.0 的复验保留为历史证据。证据为
  `<workspace>/Doc/03_验证与测试/audit/codex-appserver-*-20261117.json`、
  `<workspace>/Doc/03_验证与测试/audit/codex-appserver-*-20261217.json` 与
  `<workspace>/Doc/03_验证与测试/audit/codex-efficiency-live-20261217.json`。
- ZCode app-server 传输层在当前安装版本 3.18.2 / CLI 0.17.1 上复验：有界探针预检
  `PREFLIGHT_VERIFIED`，一次无工具模型回合达到 `turn.completed` / `resultType=success`、
  0 工具调用、2,414 tokens；CLI 二进制 SHA-256 已变更。证据为
  `<workspace>/Doc/03_验证与测试/audit/zcode-protocol-{preflight,send}-20261117.json`。桌面四角色审核与签名工作流 demo
  仍是 3.16.3 / CLI 0.17.0 的证据。
- 2026-12-20 ZCode 3.18.2 / CLI 0.17.1 复验：协议预检 `PREFLIGHT_VERIFIED`，使用
  `magpie` / `auto/deepseek-v4.1-flash` / `medium` 完成无工具回合（`resultType=success`、
  0 工具调用、2,510 tokens / 16.218s）；项目 `.zcode/config.json` 的 `goalanchor` MCP
  server 经 `workspace/mcp/trust` 后由 `mcp/list` 报告 `connected`、`toolCount=3`、
  `protocolEra=legacy`；四角色合成审核（reviewer-1/2、arbiter、meta_reviewer，
  `magpie/auto/glm-5.3-flash/high`）经 app-server 全部返回 `FAIL` 且 packet digest 一致
  （合计 12,639 tokens）。证据为
  `<workspace>/Doc/03_验证与测试/audit/zcode-protocol-{preflight,send}-20261220.json`、
  `zcode-mcp-load-20261220.json` 与 `zcode-appserver-four-role-review-20261220.json`。
  桌面 UI 四角色与签名工作流 demo 仍为 3.16.3 / CLI 0.17.0 证据。
- 新增固定代表性效率任务集
  `<workspace>/Doc/03_验证与测试/audit/efficiency-task-set-v1.json`：冻结 LOW/MEDIUM/HIGH
  三个 no-tool 单轮任务（与 `scripts/run_real_efficiency_samples.py` 文案一致）并定义
  UNKNOWN/reconcile 档；UNKNOWN/reconcile 仍为 `NOT_RUN`，不伪造 token。

### Known limitations

- MCP server 已在 ZCode 3.18.2 / CLI 0.17.1 上通过 app-server `mcp/list` 验证加载
  （`goalanchor` `connected`、`toolCount=3`）；桌面 UI 内 MCP 工具调用与其他宿主的实际加载仍未验证。
- MCP 只读 gate 不授权、不做模型审核，也不阻止宿主自己的未批准工具调用。
- ZCode 的桌面四角色审核与签名工作流 demo，尚未在当前安装版本上复跑。
- ZCode 2026-12-20 复验中 `ark-code-latest/low` 一次 send 返回 `turn.failed`
  （UNCLASSIFIED），`magpie/auto/deepseek-v4.1-flash/medium` 成功。
- `scripts/zcode_appserver_bridge.py` 经 GoalAnchor `review-cycle` 运行四角色时，arbiter
  返回的额外 `findings` 字段被严格字段集校验拒绝，四角色链路尚未完整跑通；四角色证据
  使用原始逐角色提示经 app-server 取证。
- Codex 的原生 UI 与签名 account 溯源仍未验证；real-review 的 `turn_status=TIMEOUT`
  是既有客户端等待边界，不是回归。
- EfficiencyRuntime 已接入操作边界，Codex App Server 已提供真实 tokenUsage/耗时
  观测，效率准入也可持久记录并跨进程累计预算；仍缺同回合派发前 forecast、其他宿主观测
  适配器和更大真实样本，因此效率结论继续为 `PARTIAL/BOUNDED`。
- 持久准入的结构校验用于发现缺表、缺触发器、链断点和自洽但累计量错误的历史；本地数据库
  所有者仍可重写无密钥摘要，因此这不是密码学防伪或原生宿主身份证明。
- 2026-11-19 复核后：schema 校验从"必需对象存在且定义一致"收紧为"对象集合必须完全一致"，
  额外表或额外触发器（例如吞掉 denied 插入的 `RAISE(IGNORE)` 触发器）同样被
  `UNTRUSTED` 拒绝，否则同一 attempt 键可先记拒绝后又被放行。
- 同一 attempt/recovery 幂等键一旦记录为拒绝即保持终态，使用新观测重试必须使用新的
  attempt/recovery 键；宿主无法复现原观测时，Workflow 继续以 `UNAVAILABLE` fail closed。
- Codex 的 tokenUsage 事件在审批回调之后才到达；同回合命令执行前没有可信 token
  测量，启用效率准入时会以 `UNAVAILABLE` fail closed，不能把回合后数据倒填为执行前事实。

## [0.10.3] - 2026-11-16

> 版本号由 0.10.2 跳到 0.10.3：GitHub 的 immutable-release 记录永久锁定了 `v0.10.2` 这个 tag 名（首次建 Release 时未带资产，删除后重建被平台拒绝），因此用未被占用的版本号发布同一内容。`0.10.0`、`0.10.1` 均为未发布的中间开发态，不单独发版。

### Fixed

- **移除 composer 批准分支的临时调试日志**（0.10.1 取证期间为定位宿主路由行为加入，仅写本地诊断文件，不参与任何授权判定）；行为与 Node 21/21 测试完全一致。

### Added

- **原生 closure gate 宿主实证**：PI-Desktop 0.22.0 会话内 `goalanchor_gate(phase=closure)` 双向验证——有效 Root Fix 断言 `passed=true`；超额 Product Closure 无 artifact manifest → `ARTIFACT_MANIFEST_REQUIRED` + `recommended_level=Build Success`（fail-closed 且降级建议正确）。这是 T9 首个 native closure gate 证据。

### Changed

- 状态文档刷新为当前证据：`<workspace>/Doc/03_验证与测试/audit/host-matrix-v1.0.json`（pi-desktop 状态改为 `GUARD_RUNTIME_LOOP_VERIFIED_CLOSURE_GATE_VERIFIED_STRICT_STORE_NOT_EXPOSED`，旧 `GUARD_RUNTIME_BLOCKING_NOT_EFFECTIVE` 探针标为历史并记录根因）、`<workspace>/Doc/03_验证与测试/audit/goalanchor-v1.0-status.json`（host_matrix + remaining + native_host_matrix）、验收矩阵 T9 行。

## [0.10.1] - 2026-11-14

### Fixed

- **Composer 批准通路（对话框已验证可达）**：新增 `/goalanchor-approve <记录>.json` 输入框批准分支（extension 0.10.1）——经 2 轮独立评审（第 2 轮仲裁+Meta PASS，八项验收条件全部落实）：工作区 jail 读记录、本地 preflight（12s 超时）、真实宿主确认对话框（标注 prompt-initiated，模型可触发但点击永远是用户的授权）、批准前后 generation/model 双重复检、28KiB 显示上限失败封闭、全部分支返回真实通知（失败注入截断+前缀）；armedNotice/APPROVE_HINT/阻断理由全部改指 composer 通路（不再指向失效的命令面板）。
- Node 测试 18/18：完整批准流（对话框授权→一次性消费→未批准仍拦）、未武装拒绝、非 JSON/缺记录失败分支、缺会话身份拒绝、通知文案一致性。

### Fixed

- **composer 授予存活修复（纪元配对）**：composer 批准发生在批准回合内，原实现会在该回合自身的 agent_end 立即撤销刚授予的批准——授予永远无法被消费（设计缺陷，与宿主异步行为无关）。修复：授予绑定回合纪元（before_agent_start 每回合递增），agent_end 仅在纪元配对时跳过一次 revoke（授予活过其所在回合的结束，供下一回合消费），此后正常撤销；宿主丢弃 agent_end 时漂移有界（下一回合纪元递增即失配）。palette 批准清除配对（同回合交错不继承），stale 保护与语义不变。评审闭环：实现后 reviewer-1 PASS、reviewer-2 WARN（交错发现，探针实证）→修复→reviewer-2 r2 PASS、仲裁 PASS（自跑 21/21）、Meta PASS；gate outcome PASS。Node 21/21、pytest 1305/0。

### Known Issues

- **批准授予投递（已解决，2026-11-15 晚）**：宿主把 composer 斜杠文本路由到**面板扩展命令路径**（runtime 活跃时带参数）——palette approve 全链实测通过：preflight → 对话框 → 人工点击 → state.approve → **已批准 Bash 真实执行**（转录 entry 17，exitCode 0，stdout GUARD_PROBE_OK）→ **第二次同命令被拦**（entry 21，一次性消费）。完整闭环 arm→approve→execute→re-block 全部有转录铁证。before_agent_start composer 分支保留为备用武装通路（可达性经调试日志确认），授予投递以面板路径为准。
- **运行时拦截端到端已验证（2026-11-15）**：武装会话中，未批准的 Bash 尝试被 tool_call 钩子真实阻止（转录含 tool_call 块、阻断理由 5ms 返回、Bash 未执行；模型原样引用了含 composer 批准指引的阻断文案）。v0.9.4 遗留的"运行时拦截未生效"已知缺陷至此以直接证据关闭。方法：门禁自测协议（拒绝而不尝试=测试失败），绕过模型的自我拒绝。
- 命令面板对空闲会话的扩展命令报 "runtime not found" 且不传参数。
- 插件重载或宿主重启静默复位门禁（模块 Map 清空）；每回合武装通知消失即为复位信号。

### Changed

- `skills/goalanchor/SKILL.md`「PI-Desktop runtime guard」一节更新为 composer 批准通路现实（含慢点击失败封闭症状）；插件 README 同步。

### Notes

- 评审记录：v1 状态文件 FAIL（模型可植入自批准文件）；v2 模块级设计一轮收敛 WARN（五门槛）；v3 composer 批准两轮（r2 仲裁 PASS + Meta PASS，与 reviewer-1 PASS 一致、推翻 reviewer-2 WARN 的"流程位置"异议——八项要求全部保留为 merge 前验收条件）。桌面实测完整时间线见 `<workspace>/Doc/03_验证与测试/audit/pi-desktop-runtime-20261114.json`（v2_followup.v3_followup）。
- 插件包：`build/goalanchor-0.10.1.piplug`，SHA-256 `69c13531ffd0a04c31425fe2b8c3fdd21e6aacb2061968f4c3c26fafbeec93ad`。

## [0.10.0] - 2026-11-14

### Fixed

- **PI-Desktop 0.22.0 Guard 武装通路与跨回合持久修复**：输入框键入的斜杠文本被宿主作为普通 prompt 发给模型（扩展命令处理器只从命令面板可达且对空闲会话失败），`GuardState.enable()` 从未执行——模型"Guard 已启用"的叙述与运行时事实脱节。更深一层：宿主按回合重建扩展运行时，工厂局部守卫状态每回合失忆（欺骗探针实测未批准 Bash 成功执行）。修复（extension 0.10.0）：`before_agent_start` 钩子在精确 prompt `/goalanchor-guard on` 时武装并把守卫状态提升到**模块级 Map<sessionId,GuardState>**（依赖宿主 runner 的模块级工厂缓存，状态跨回合存活；无任何模型可写持久面——v1 状态文件设计因"模型可植入自批准状态文件"被评审 FAIL 否决）；武装通知每回合重注入并携带进程实例标识；缺失会话身份时拒绝武装、拦截侧 fail-closed；prompt（含模型组合的委托 prompt）只能武装、不能解除，解除 = 新会话。

### Known Issues

- **Guard 运行时拦截的端到端宿主证据未取得**（如实记录）：武装后模型的每回合真实状态通知使其持续自我拒绝，无法在武装会话中诱导出真实工具调用，转录中因此没有"被阻止的 tool_call"证据块。跨回合持久机制由 Node 测试直接覆盖（两次工厂调用共享武装条目、异 sessionId 隔离、禁解除、基座系统提示逐字保留），pytest 1305/0、ruff/mypy/fixtures 全绿。诚实状态：已知根因（跨回合状态丢失）已按构造修复并有测试，剩余是证据缺口而非已知缺陷。
- 0.22.0 命令面板对空闲会话的扩展命令报 "runtime not found" 且不传参数——没有可用的批准 UI，武装会话默认只读。
- 插件重载或宿主重启静默复位门禁（模块 Map 清空）；每回合武装通知消失即为复位信号。

### Changed

- `skills/goalanchor/SKILL.md` 新增「PI-Desktop runtime guard」一节：加载 Skill 不等于武装；模型不得在没有对应机制返回结果时宣称门禁已武装/已解除/存在批准；记录 0.22.0 输入框路由事实与命令面板唯一批准/解除通路。插件 README 同步。

### Notes

- 实现经过两轮 GoalAnchor 独立评审：v1 状态文件设计被 reviewer-2 FAIL 否决（模型可植入自批准状态文件的信任升级）；v2 模块级设计 2 reviewer + arbiter + meta 一轮收敛 WARN（HIGH 风险），五项实现门槛全部落实并有测试覆盖（Node 15 项：跨工厂调用持久化、会话隔离、缺身份 fail-closed、禁解除、基座系统提示逐字保留、通知文案不宣传不可用的批准路径）。
- 桌面实测证据与完整时间线见 `<workspace>/Doc/03_验证与测试/audit/pi-desktop-runtime-20261114.json`（v3 schema + v2_followup）；`<workspace>/Doc/03_验证与测试/audit/pi-desktop-runtime-20261113.json` 的 0.9.3 缺陷结论保留为当时事实。

## [0.9.4] - 2026-11-14

### Changed

- PI-Desktop 验收证据更新到 0.22.0 真实会话：插件从 0.6.0 升级到 0.9.3，`/goalanchor.capabilities` 返回实时能力报告（review available、host-completion）；首个成功审核轮次（LOW 单轮 1m 9s，结论 WARN）；`/goalanchor-guard on` 执行成功，宿主确认 Guard 已启用。
- 仓库 `audit/` 证据规则固化为 `audit/README.md`；未入库的原始证据迁入工作区 `Doc/03_验证与测试/`。
- 发布规范消歧（`docs/开发Git提交与维护更新规范.md` 第 9.1/13 节）：区分 Release 标题（纯版本号）与 tag message（带一行说明）；发布聚合提交四段正文；构建产物走独立 `chore(delivery)` 提交；tag 直接指向发布聚合提交。

### Fixed

- 发布合规勘误（v0.9.3 五项违规留痕）：发布聚合提交正文四段、版本类型判定、构建产物入库方式、tag 指向、tag 内 manifest 状态；规范文本同步修订以消除 9.1 内部矛盾。

### Notes

- **本版本无产品代码变更**：`goalanchor/`、`tests/`、`scripts/` 相对 0.9.3 零差异；变更全部为验证证据、审计记录与规范文档。wheel/sdist 内容与 0.9.3 一致（仅版本号不同）。
- **已知缺陷（如实记录，未修复）**：PI-Desktop 0.22.0 上 Guard 启用成功后，运行时拦截未生效——Bash 探针在无批准的情况下正常执行（`tool.log` `tool.execution.completed`）。根因候选：tool_call 钩子未被调用、GuardState 被运行时重载重置、事件形状异常被静默 revoke。证据见 `<workspace>/Doc/03_验证与测试/audit/pi-desktop-runtime-20261113.json`。在该缺陷修复前，PI-Desktop 的 Guard 运行时拦截不能宣称可用。
- 原生宿主状态不变：Codex 深层闭环已验证；PI-Desktop 审核/启用已验证、执行闭环未完成；ZCode/Claude/DSH 未闭合。
- Gitee 镜像 refs 已同步；Gitee Release 页面未创建（需 access token）。

## [0.9.3] - 2026-11-13

### Added

- StrictWorkflow 生命周期补全：scope grant/revoke、accepted-risk、resume、observation reuse、cancellation 与 closure；审核证明链采用 append-only proof/head、原子 attestation 与 CAS 串行化。
- 宿主中立公共接口：宿主能力描述、`TrustedRuntimeBindingProvider`、`TrustedReviewProofProvider`、review delivery proof 与 `EfficiencyObservationProvider`。
- 效率治理组件：`EfficiencyRuntime` fail-closed 准入门面、`TaskComplexityEngine`、`BudgetGovernor`、`ProgressWatchdog` 与 `PromptOptimizer`/context reuse。
- ZCode app-server 传输桥接与协议探测器；桥接明确拒绝 `strict_binding`，不把模型输出或环境标签当作身份证明。
- Codex App Server 五场景（smoke/question/cancel/decline/accept）与真实四角色审核深层闭环验证，含 UNKNOWN/reconcile/closure。
- `audit/README.md`：把「被引用 + 终态才入库」的证据规则固化到仓库内。

### Changed

- `AgentRuntime` 按角色投影结果字段，容忍非关键扩展字段。
- PI-Desktop 插件与 Skill 同步证据更新到宿主 0.21.0。
- v1.0 状态表与宿主矩阵按真实验收证据刷新；原始协议事件流、中间探测件与图谱产物迁入工作区 `Doc/03_验证与测试/`，仓库只保留终态证据。

### Fixed

- 审核消费侧改用冻结上下文，闭合 reconcile→close 缺口；证据删除/篡改/过期仍 fail-closed。
- Windows cp1252 编码崩溃：子进程、CLI 与宿主传输全面强制 UTF-8。
- 依赖：pytest 收紧至 `>=9.0.3,<10.0`（PYSEC-2026-1845），项目范围 pip-audit 零漏洞。

### Security

- 测试 SQL 拼接的扫描拦截模式已消除；`journal_mode` PRAGMA 改为字面量分支；fuzz 随机数改为本地确定性实现。

### Notes

- 原生宿主仍是 `PARTIAL/BOUNDED`：Codex 深层闭环已验证；PI-Desktop 仅验证审核工具与 host-completion 路径；ZCode/Claude/DSH 未闭合；58 项原生场景按证据记录 `NOT_RUN`。
- 本版本为向后兼容发布，不宣称 v1.0 完成；P2b–P7、全项目 Graphify 与 Gitee 镜像对齐仍未完成。

## [0.9.2] - 2026-10-24

### Changed

- StrictWorkflow 离线核心链已接通审核、授权问题、一次性 grant、受限执行、UNKNOWN/reconcile、取消、观察和关闭；legacy Workflow 保持兼容。
- legacy `ONE_TIME` 在无显式消费 ledger 时 fail-closed，返回 `LEGACY_UNVERIFIED`；显式 `OneTimeAuthorizationLedger` 仅提供进程内一次性消费，跨进程可信消费继续使用 Strict Workflow。
- 效率治理输入和 review delivery binding 采用 fail-closed 校验；这些本地能力尚未代表真实 runtime 或宿主闭环。

### Notes

- 这是兼容性修复版本；旧 `AUTONOMY_GRANT`、自动动作和序列化格式保持兼容。
- 原生宿主验收、真实效率 runtime 和完整 P2b–P7 交付仍按矩阵保持 `PARTIAL/BOUNDED`，不把离线 fixture 计作原生完成。

## [0.9.1] - 2026-10-20

### Added

- `StrictWorkflow` 增量 API：目标基线、证据快照、Strict 审核上下文与受限操作注册。旧 `Workflow` 的对象、JSON 和历史空证据行为保持兼容，旧记录不会因此变成 Strict 证明。
- SQLite schema v2：不可变 Strict proof/event 历史与 CAS 保护的当前 head；v1→v2 只新增结构，不把 legacy baseline、evidence、review、授权或关闭记录迁移成可信来源。
- `ReviewContext.strict_binding` 及 `TrustedEventProofProvider` / `TrustedRuntimeBindingProvider` / `TrustedReviewProofProvider` 类型；Strict 基线证明绑定 policy、host、principal、account、session 与 generation 摘要。
- Strict/legacy 导入、存储迁移、事件与 proof 回归测试。

### Changed

- `workflow.py` 保留为稳定公共门面；legacy 实现迁至 `workflow_legacy.py`，Strict 实现位于 `workflow_strict.py`，SQLite 存储拆为 `workflow_store_core` / `workflow_store_strict`。
- `workflow_cli` 的只读检查接受 schema v2。
- 仓库 `docs/` 精简为开发规范、项目帮助与 CI 任务定义；v0.8.0 交付物纳入 `delivery/v0.8.0`，仓库外不再保留第二套 `Delivery`。

### Notes

- 无破坏性 API 变更；`Workflow` 旧路径继续可用。
- Strict 审核、问答、授权、执行、reconcile 与关闭仍返回 `UNAVAILABLE`；P2b–P7 未完成，不能把本版本当作完整严格闭环。
- 核心场景映射 58/58 PASS；58 项原生宿主状态均 `NOT_RUN`。fixture 与受控回调不替代原生宿主验收。
- 验证：Ruff、Mypy（37 files）、Skill bundle 同步通过；strict/legacy 重点测试 284 项通过；排除 `test_idempotent_recovery.py`、`test_contract_remaining.py` 后全量 807 项通过；这两个文件中的 SQLite 跨进程用例仍受 Windows 负载影响。

## [0.8.0] - 2026-10-16

### Added

- 显式 `resume_transport`：一次新用户许可、原授权/backend/key 冻结、可信幂等测试证据和两段 CAS；原 UNKNOWN 仍需独立 reconcile。`reuse_observation` 绑定完全相同的 criterion、当前对象摘要与原观察来源链，旧授权不复活；presentation 更新仅限 title。
- host binding 冻结可信 embedding 的版本/model/mode/Hook 事实，变化后失效，不自证原生 Hook。`review_packets` 与 session/digest/DELIVERED 回执强制绑定；synthetic 回执不证明模型阅读。五 host 的 TextHostAdapter 共用可信文本 fixture，不等于五原生宿主验证。
- 旧授权缺少可信来源 proof 时明确返回 `LEGACY_UNVERIFIED`，无通用旧记录迁移。

- v0.8 严格运行时本地候选：内容绑定基线、可信签名事件、证据快照、逐项异议处置、结构化问题、持久化一次性授权、受限 scope、回执及验收观察；既有辅助 API 保留。
- `python -m goalanchor workflow` 提供 synthetic `demo`、`capabilities`、离线 DELETE journal 的零写入 `status` / `audit`，以及允许 WAL 的显式写入 `recover`；恢复不重发操作。
- Codex App Server 控制器绑定精确 callback；0.162.1 已取得真实模型命令、问答 fixture、拒绝/取消与固定命令批准闭环证据。批准闭环使用 synthetic review 和 explicit test approval，未证明人类 UI 或独立多模型审核。
- 严格运行时使用与兼容说明（现已移至项目文档中心，不再随代码分发）：可信密钥/数据库边界、cwd 非沙箱、UNKNOWN 处理和宿主证据分层。

- v0.8.0 首批：`ReviewContext.evidence_digests` 可选绑定全部证据引用的 SHA-256；校验格式和覆盖范围、冻结输入、规范化顺序，并随上下文序列化传递。无摘要的旧调用保留原指纹及 JSON 形态。

### Changed

- CI push 验证仅由 `master` 触发，PR 与手动触发保持启用；MyPy 固定为 2.4.0，清理类型诊断后改为阻断门禁。

### Fixed

- 审核周期从实际 Reviewer/Arbiter 结论检测分歧，避免自报“无分歧”吞掉异议；沿既有最多两轮路径处理，一致失败无需额外复审。
- PASS 关闭前校验结果验收集合与当前 GoalContract 一致，拒绝用替换、缺失或新增的标准关闭原目标；保留阶段检查顺序及既有 WARN/FAIL、空证据策略。

### Notes

- 严格运行时随 v0.8.0 正式发布。核心场景映射 58/58 PASS；宿主状态为 55 NOT_RUN、2 个共享 TextHostAdapter fixture PASS、1 个本地 controller fixture PASS，58 项原生宿主状态均 NOT_RUN。fixture 和受控回调不证明人类 UI 或全工具原生强制；Claude / DSH / Zcode 为 ADVISORY / UNAVAILABLE。scope 的 cwd/声明路径检查不构成 shell 沙箱，控制侧须保护密钥、账本与 executor。

- 本版本包括首批可信基础及后续严格运行时；实现细节和接入限制见独立指南，不据此宣称全部规格通过。摘要由调用方提供，不证明真实性；无摘要时仍为仅引用绑定。

## [0.7.0] - 2026-10-13

### Added

- PI-Desktop Skill/Extension 插件构建入口、零依赖 Python JSON 桥接及独立同模型审核；可生成目录和 `.piplug`，复用既有审核裁决与两轮策略。
- 主动启用的会话工具门控：三个阶段预检、用户确认、完整参数绑定和单次批准；撤销世代阻止迟到确认恢复批准。
- 以 0.18.0 为最低接口基线的能力诊断与后续协议兼容测试；Skill 展示字段投影兼容桌面解析器，规则保持单一来源。
- 桌面安装/使用/宿主限制说明、Python 与 Node 行为回归、发行包外构建验证。

### Notes

- 0.18.0 实际扩展加载器及安装/LOW 模型审核已验证；0.19.1 已验证原生安装、LOW 审核、确认/单次工具批准、Stop 与卸载后的回合刷新清理。未知未来版本不作为已验证成果。
- 真实桌面测试修复 ToolSearch 与 Read/Glob/Grep 大小写白名单遗漏，样例使用实际核心 Write；同版本重装需完整重启以避免依赖缓存。
- 宿主限制：审核工具 110 秒预算、completion 90 秒预算与限流；无公开可见子会话派发/远程取消 API，Hook 异常可能被宿主忽略。

## [0.6.0] - 2026-09-22

本版本是一次工程质量与分发能力的优化批次（无破坏性 API 变更），由对发布候选的系统盘点驱动。

### Added

- **wheel 现携带可安装 Skill**：`goalanchor/_skill/`（SKILL.md 与 references/agents）作为 package data 打入发行包，`pip install goalanchor` 的用户在仓库外也能运行 `python -m goalanchor install`。新增 `scripts/sync_skill_bundle.py` 以 `skills/goalanchor` 为单一来源同步包内副本，CI 用 `--check` 检测漂移。
- **PEP 561 `py.typed` 标记**：下游类型检查器可读取库的内联类型。
- **Gitee Go 流水线**：`.workflow/gitee-go.yml`（仓库真实远端），与 GitHub Actions 对齐。
- **质量门禁**：CI 新增 ruff（强制）与 mypy（可见基线）步骤及包副本同步检查。

### Changed

- **`platforms` 模块重构为子包**（1070 行单文件 → `platform_common` / `platform_prompt` / `platform_parse` / `platform_config`)，职责分离；`goalanchor.platforms` 门面重导出全部原公共符号，导入路径向后兼容。
- **dispatch 不再重复解析 argv**：argv 模板在配置加载期解析一次并缓存（`_prepared_argv`)，消除「配置校验」与「派发」两层 `_apply_model` 口径漂移的根源。
- README（中英文双版本）：优化表述与层次；仓库结构处明确 **`docs/`（仓库内、随包版本化）与 `Doc/`（仓库旁、设计/记录中心）** 的分工。
- `validate-multi-round.ps1` 增加依赖自检：隔离目录缺失或 pytest/pyyaml 残缺时，先报出可执行的重建指令，而非在后续 pytest 处模糊失败。
- `_enum` 辅助函数泛型化（TypeVar），返回具体枚举类型，提升类型精度。

### Tests

- ruff 自动整理全项目导入排序与未用符号；修复 1 处真实问题（`evaluate_fixtures.py` 使用未导入的 `Sequence`)。
- `tests/test_platforms.py` 增加测试类索引注释（导航改进；物理拆分为多文件属高 churn 的可选项，未做）。
- 全量 **206 passed**;`validate-multi-round.ps1` 基线 206;压测默认强度 **739 项校验零失败**。

### Notes

- mypy 以非阻断基线运行：代码早于类型化，存在一批已知的动态属性/边界 object 类型精度项（非运行时缺陷），收敛后改为强制门禁。
- CI YAML（GitHub Actions / Gitee Go）语法需在对应平台首次启用时核验，本地不可执行。

## [0.5.1] - 2026-09-22

### Fixed

- `MODEL_NOT_PINNED` 告警措辞修正(stderr 与 `warnings` 双通道):原 message 在「platform/profile 级已钉定、仅顶层主模型未声明」的合法配置下断言「未声明任何子 Agent 模型、可能回落平台默认模型」——与事实相反(子 Agent 确被钉定,但一致性保证因主模型缺失而不可执行)。现改为如实说明:主模型未声明 → 一致性不可强制,子 Agent 可能运行于 platform/profile 级声明模型或平台默认值。触发时机不变(主模型未声明即告警,该情形需要信号)。来源:GA-V050-AUDIT 独立审核 AUD1-01/A2-F1(P2)。
- `argv` 模型 flag 防护:带**自有取值**的模型 flag 一律拒绝——裸写(`-m preset`)与附着值(`--model=opus`);不误拒前缀相近的无关选项(`--model-config=x`)。`{model}` 占位符仅在**模型取值槽**被填充(独立元素、`-m {model}`、`--model={model}`、`--model{model}`),出现在其他参数文本中的 `{model}` 按字面传递;紧贴短选项(`-mopus`)刻意不做检测(无法与同前缀无关选项区分,见第三轮条目②)。来源:AUD1-02 + Meta META-04 + 三轮核验收敛。
- argv 模板校验前移至**配置加载阶段**(`PlatformDispatchConfig` 构造期),覆盖 `review-cycle`、`--dry-run` 与 `platforms --config` 三条路径:硬编码模型 flag 与「`{model}` 占位符但无模型可填」现在都在启动任何 Agent 之前失败;保留条件语义(无可注入模型时 argv 钉定配置依旧合法)。来源:A2-F4 + Meta META-01/03。
- 平台配置内的桥接 profile 声明 `model` 现在直接拒绝(此前仅 legacy 桥接配置报错,平台形态配置会静默丢弃该声明并在审计中记为 null)。来源:AUD1-03。
- `platforms --config <cfg> --probe` 现在按 dispatch 同一优先级解析出的模型探测(profile 级 > 平台级 > 顶层,经该平台首个 enabled profile 解析),且配置在任何探测之前加载校验——无效配置快速失败、不再消耗探测调用。此前新增的 `probe_platform(model=...)` 形参无生产调用点,探测始终走未钉定链路,与文档宣称不符。来源:AUD1-04/A2-F3 + Meta META-03 + 四轮核验收敛。
- `[0.5.0]` 段 Tests 数字自相矛盾修正(709/195 与 739/196 并存),改为显式标注阶段演进。来源:AUD1-05/A2-F2。
- 第二轮复核加固(GA-V051-VERIFY):①配置加载期 argv 预检跳过 `enabled=false` 的 profile——它们永不派发(`PlatformDispatchConfig.binding()` 拒绝、`AgentCatalog.select` 跳过),其 argv 不应使整份配置失败;②`{model}` 占位符与带自有取值的硬编码 flag 并存同样拒绝(替换值会与第二个 flag 并存且多数 CLI 后者生效);③`platforms --config --probe` 的模型解析补齐 profile 级钉定;④`declared_main_model` docstring 同步为真实语义(残留的「未钉定/可能回落默认模型」断言清除)。
- 第三轮核验加固(GA-V051-VERIFY2):①恢复 `-m {model}` / `--model={model}` 合法模板(flag 的取值槽恰为占位符时视为占位符位点并原地填充;上一轮加固曾误拒该写法——占位符与自有取值必须区分);②紧贴短选项(`-mopus`)检测整体移除:无法与同前缀无关选项(`-max-tokens`)区分,保留检测会误拒合法配置,该拼写改为文档明确不覆盖(不要紧贴取值);③分歧校验同样跳过 disabled profile——与 argv 预检口径统一(「不可达 profile 不阻断配置」),同时使「禁用分歧 profile」成为可行修复路径;④probe 模型解析改为与 dispatch 完全同优先级(profile 级 > 平台级 > 顶层,经该平台首个 enabled profile 解析);⑤注释与发布说明修正:`select_agents` 实为 `AgentCatalog.select`;预检口径写明「所有 enabled 平台 profile 均须可派发,未使用者请置 enabled=false」。

### Tests

- 新增/迁移:附着 flag 拼写拒绝(+前缀相近选项不误拒,含自定义平台 `-max-tokens` 合法路径)、`-m {model}`/`--model={model}`/`--model{model}` 合法模板接受、参数文本中的 `{model}` 按字面传递且不跳过注入、`{model}` 与自有取值 flag 并存拒绝、平台形态桥接 profile 声明 model 拒绝、disabled profile 不参与预检且其分歧模型不阻断、platform 级钉定告警措辞真实性(含 argv 注入证据)、`platforms --config --probe` 模型传递(profile/平台/顶层三层优先级)、无效配置先失败零探测;两条既有测试的失败点从派发期迁移到配置加载期(**206 passed**,同步 `validate-multi-round.ps1` 基线 196→201→203→205→206)。

## [0.5.0] - 2026-09-22

### Added

- 机器可读告警通道:`review-cycle`(含别名 `review-run`)与 `review-cycle --dry-run` 的 JSON 输出新增顶层 `warnings` 数组(恒为数组,可为空,形状确定)。`MODEL_NOT_PINNED` 标记未钉定主模型的平台调度(stderr 人类可读告警保留),`MODEL_DIVERGENCE_APPROVED` 标记配置携带用户确认的 `model_divergence`(条目回显 `confirmed_by`);stdio bridge 按设计边界不产生告警。只读 stdout 的自动化流水线由此获得固定的审计锚点,不再依赖 stderr 文本或 usage_summary 内层字段。

### Fixed

- 多平台调度模型一致性(紧急修复):部分平台在子 Agent 未指定模型时回落到自身默认模型,导致与主 Agent 模型不一致、审核失败。现在子 Agent 强制与主 Agent 同模型:配置顶层 `"model"` 或 `review-cycle --model <主模型>`(覆盖配置,每次运行重传当前值即实现主模型中途切换后的同步)声明主模型,内置平台按各自 flag 注入(`codex -m`、`claude --model`、`gemini -m`、`opencode -m`),自定义平台支持 `argv` 内 `{model}` 占位符或默认 `-m` 插入(`platforms.<name>.model_flag` 可覆盖);生效优先级 profile `model` > `platforms.<name>.model` > 顶层 `"model"`。
- 未经用户确认的模型分歧在配置加载阶段即拒绝(`review-cycle` 与 `--dry-run` 均预检),不会启动任何 Agent;确需不同模型必须先暂停询问用户,并将决定记录为 `"model_divergence": {"confirmed_by": "...", "reason": "..."}`,确认信息回显进运行输出供审计。
- 模型审计:每条 `agent_bindings` 记录实际 `model`(stdio bridge 恒为 null),`usage_summary` 新增 `models_used`;`platforms` 报告输出 `model_flag`/`main_model`/`model_divergence`;`probe_platform` 支持 `model` 参数以按钉定模型探测。SKILL.md 派发序列新增"Pin the model"步骤(逐轮复检主模型、切换即同步、分歧先询问),`agent-runtime.md` 与示例文档同步补充模型一致性章节。
- 关闭三条静默失效路径(审查发现):①`argv` 硬编码模型 flag 时注入会产生重复 flag、末尾者(硬编码值)生效而静默推翻钉定——现在直接拒绝并要求改用 `{model}` 占位符;②stdio bridge 配置上声明的 `model` 被静默忽略——桥接协议不携带模型字段,现在直接报错;③未声明任何模型的平台调度无任何提示——现在向 stderr 打印告警,且 `usage_summary` 新增 `main_model` 字段(未声明为 null)供审计。

### Tests

- 新增多轮压测:独立脚本 `scripts/stress_model_sync.py`(全离线,6 场景可调强度:争议轮全角色重拉、主模型切换同步、并发派发、失败重试逐 attempt 校验、分歧拦截 fuzz、整进程 CLI 端到端);warnings 断言加入前为 709 项校验/195 passed,加入后默认强度一轮 **739 项校验零失败/196 passed**;`tests/test_stress_model_sync.py` 以小强度子集进 CI。
- warnings 通道测试:未钉定结构化告警、已钉定零噪声、分歧确认告警回显 `confirmed_by`、dry-run 同通道(未钉定/已钉定两腿)、legacy bridge 收集器边界(196 passed,同步 `validate-multi-round.ps1` 基线 195→196)。
- 压测 CLI 端到端场景每轮增加 pinned `warnings==[]` 与去 model 配置副本 `MODEL_NOT_PINNED`+`main_model=null` 断言(默认强度一轮 739 项校验零失败)。

## [0.4.1] - 2026-09-20

### Fixed

- SKILL.md 门控边界澄清:DIALOGUE-07 对话体验测试暴露"量化验收标准归属"歧义(R1/R2 PASS、R3 FAIL)。Q1 明确语义化验收在目标/blocker/决策链接完整时成立,PLAN 阶段缺量化阈值不是有效 FAIL 理由;VERIFY 明确量化阈值在首个 EXIT_CRITERION 固定,无它启动动作是 VERIFY 违规。
- 澄清后 DIALOGUE-07 复测 3/3 一致 PASS(见 `Doc/validation/2026-09-20-dialogue-v0.4.1-case07-retest.md`)。

## [0.4.0] - 2026-09-20

### v0.4.0 目标内容

- 增加生命周期状态 `HUMAN_DECISION_REQUIRED` 和 `STOPPED`。
- 增加五 Gate 兼容映射、DecisionRecord、轻量 Authorization 和 Verification 闭环。
- 增加有限 Multi-Agent Review 协议：统一上下文、Reviewer、Arbiter、DisputePacket、Meta Review、DecisionReport 和 JSON CLI 入口。
- 增加平台无关的命名 Agent Profile/Dispatcher、Reviewer 并行调度及 JSON-over-stdio 桥接协议。
- 增加 Phase 6 固定 Benchmark 与开发者最小示例。

### 执行层与治理收紧（2026-09-20）

- 多平台 Agent 调度适配：内置 `codex`/`claude`/`gemini`/`opencode`（提示词走 stdin，规避 Windows `.cmd` 转义与 argv 上限），codex 回显解析、平台 env/超时/重试（含空 stdout）、`platforms --probe` 环境与认证自检。
- 宿主可见调度路径：`review-prompt` 逐角色渲染 + 宿主原生子 Agent 拉起 + `gate --phase review-cycle` 确定性校验；无头 `review-cycle`（别名 `review-run`）降为备用。
- 多审强制策略：风险深度 `LOW=1 / MEDIUM=2 / HIGH=2 / CRITICAL=3`，LOW 不再免审。
- Meta Reviewer 可核验：请求携带本轮 Reviewer 原始结果；HIGH/CRITICAL 下 Meta 裁决与 Arbiter 裁决不一致视为争议。
- CRITICAL 强制 `risk_declaration` 签署（`declared_by`/`reason`），缺失即拒绝且不调用任何 Agent。
- 审计与对账：`agent_bindings`（profile/平台/轮次/attempts/`tokens_used`）并入 `ReviewServiceResult`，`review-cycle` 输出 `usage_summary`；瞬时失败可配 `retries` 重试。
- 提示词支持 `"language": "zh"` 中文模板（schema 与精确取值行保持机器锚定）；`review-cycle --dry-run` 预览。
- 新增 `examples/multi-platform-review/`（离线 echo Agent、离线/真实平台配置）与平台实测记录（claude 2.1.272 / codex-cli 0.154.0 真机全链路）。
- `agent_runtime` Meta 回调签名新增本轮 Reviewer 结果参数（破坏性变更，调用点已同步）。

- 阶段 2 已实现：增加 Q1–Q5、VERIFY、EXECUTE 和 PLAN_CHANGED 的纯 Python 闸门及 CLI。
- 阶段 3 已实现：增加 EvidenceRecord、ExperimentPlan、结论强度、观察窗口、混杂变量和设计必要性校验。
- 阶段 4 已实现：增加 ArtifactManifest、六节点 ProvenanceChain、闭环等级和安全降级校验。
- 阶段 5 已实现：增加 Review/Graphify 结果适配、来源与不确定性边界及统一 CLI 输入校验。

## [0.3.4] - 2026-09-08

### Documentation

- 明确日常提交类型、scope、提交正文和验证记录要求。
- 明确发布聚合提交与 SemVer 标签的对应关系。

## [0.3.3] - 2026-09-08

### Changed

- 按 GitHub Flow 重构协作管理：日常使用 `master` 和短期 PR 分支，合并后删除工作分支。
- 将历史提交转为只读 `history/*` 标签，保留原始提交但不占用日常分支。
- 明确日常提交与发布提交的标题职责，避免每个开发提交绑定版本号。

## [0.3.2] - 2026-09-08

### Changed

- 简化多人协作流程：日常使用 `master` 与短期工作分支，发布使用 PR Squash 和 SemVer 标签。
- 保留现有 `archive/*` 分支作为历史归档，不再为每个版本创建长期开发分支。
- 日常开发提交使用 `type(scope): 中文说明`，只有发布聚合提交带版本号。

### 文档驱动测试任务

- 新增 `docs/GoalAnchor-自动测试任务.md`，统一定义核心测试目标、检查范围、退出码和扩展规则。
- 新增 `scripts/run_test_task.py`，读取 Markdown 中的 JSON 测试定义，执行 pytest、固定回归夹具、GoalAnchor CLI 和关键文件检查。
- 测试运行器输出带任务哈希、提交版本、命令、耗时、日志和 JSON 断言结果的 `test-results` 报告。
- 新增 `docs/GoalAnchor-对话体验测试任务.md`，将真实对话体验与代码回归测试分开，覆盖 9 个施压、边界、正例和工具观察案例。
- 阶段 6 已实现固定回归夹具、版本比较器和跨平台 CI 工作流；CI 实际运行记录仍待补齐。
- 阶段 5 已实现：增加 Review/Graphify 结果适配、来源与不确定性边界及统一 CLI 输入校验。

## [0.3.1] - 2026-09-06

### Documentation

- 统一后续提交标题为 `vX.Y.Z 中文变更说明`，并要求标题版本号与 Git 标签一致。
- 明确版本递增、提交正文、发布标签和历史提交保护规则。

## [0.3.0] - 2026-08-29

### Changed

- 收紧 Plan Audit v3 诊断边界，明确调查、诊断和 A/B 步骤的阻塞不确定性与决策影响。
- 明确普通不确定性、验证失败或方案比较不单独触发前提复核，并扩展前提复核对象。

## [0.2.0] - 2026-08-29

### Added

- 加入任务目标、阻塞不确定性和决策关联字段。
- 明确诊断逻辑、决策相关性和前提复核规则。

### Notes

- 提交标题为 `v0.2.0 加入 Plan Audit v2 目标与验证约束`。
- 后续 Plan Audit v3 提交属于 `v0.3.0`，不属于本版本内容。

## [0.1.0] - 2026-08-29

### Added

- 导入 `skills` 目录及其引用、脚本、素材和代理配置。
- 恢复 Plan Audit 基础 `PLAN -> VERIFY -> EXECUTE` 规则。
- 增加 Graphify、Deeply 及系统 Skill 快照。

### Notes

- `v0.1.0` 是最初的 skills/Plan Audit 基线。
- 后续 Plan Audit v2/v3 提交保留在 Git 历史中，作为演进记录，不属于
  `v0.1.0` 的发布内容。

## 历史提交说明

历史记录使用中文描述实际变化；日常提交使用 `type(scope): 中文说明`，发布聚合提交
使用 `vX.Y.Z 中文变更说明`，并与对应版本标签保持一致。历史提交不会被删除或回写，
版本边界以标签和本文件为准。

[未发布]: https://github.com/chenyuyu6666/GoalAnchor/compare/v0.8.0...master
[0.8.0]: https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.8.0
[0.7.0]: https://github.com/chenyuyu6666/GoalAnchor/tree/v0.7.0
[0.6.0]: https://github.com/chenyuyu6666/GoalAnchor/tree/v0.6.0
[0.5.1]: https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.5.1
[0.5.0]: https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.5.0
[0.4.1]: https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.4.1
[0.4.0]: https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.4.0
[0.3.4]: https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.3.4
[0.3.3]: https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.3.3
[0.3.2]: https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.3.2
[0.3.1]: https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.3.1
[0.3.0]: https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.3.0
[0.2.0]: https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.2.0
[0.1.0]: https://github.com/chenyuyu6666/GoalAnchor/releases/tag/v0.1.0
