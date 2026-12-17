# audit 证据目录

本目录只保留仓库内的**验收映射**与对应的可复现测试报告：

| 文件 | 用途 |
|---|---|
| `acceptance-map.json` | 58 项验收场景到测试节点与证据的映射 |
| `contract-mapped-tests.xml` | 该映射对应的 JUnit 报告 |

其余历史验收证据（宿主实测 JSON、JUnit 报告与验收说明）已于 2026-12-16 迁至工作区文档中心；仓库不再随包分发：

`<workspace>/Doc/03_验证与测试/audit/`

原始协议事件流仍在 `Doc/03_验证与测试/<日期>_<切片>/raw/`；中间探测件与图谱生成物仍在各自日期切片目录。

## 路径约定

- 本目录内的相对路径以**仓库根**为基准。
- 指向工作区文档中心的路径以**工作区根**为基准，写作 `<workspace>/Doc/...`；这类路径只在工作区检出时可用。
- 入库文件不得写入机器专属绝对路径（用户名目录、本机盘符路径等）；新增或更新的证据统一使用 `<workspace>`、`<repo>`、`%USERPROFILE%` 等占位符。2026-12-15 已将历史审计 JSON 与 `delivery/v0.8.0/release-manifest.json` 中的本机路径统一脱敏；`<workspace>/Doc/03_验证与测试/audit/claude-host-workflow-audit-20261116.json` 因签名覆盖 `cwd` 保留原始路径，避免破坏签名有效性。

## 引用规则

- 引用工作区文档中心的证据时必须给出完整位置（如 `<workspace>/Doc/03_验证与测试/audit/zcode-protocol-final-20261025.json` 或 raw 路径），不能只写“同名 events.jsonl”一类模糊指代。
- 原始事件流只是传输层观察，不构成 Strict 授权、审核证明或 closure 证据；结论以终态文件为准。
- 历史证据不因后续修正而改写，修正以同目录的新文件或 `Doc/04_任务记录/` 的变更记录说明。
