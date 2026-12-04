# CATIA CAA 开发技能 - 文档目录

本目录包含 CATIA CAA V5 智能开发助手的所有详细文档。

---

## 📂 文档结构

```
docs/
├── architecture/        # 架构契约（检索、能力、变更）
├── guides/              # 使用指南
├── references/          # 技术参考
├── examples/            # 示例代码
└── validation/          # 验证证据（审计 JSON / 截图 / 物理验证记录）
```

---

## 🏛️ 架构契约 (architecture/)

CADE 的架构级约束，定义"什么是权威来源、什么入口必须走、什么禁止做"：

- **[retrieval.md](architecture/retrieval.md)** - 检索架构契约（**§0 Lookup Map**：问题→索引→命令；五索引、权威来源、Decision Rules、禁止事项）
- **[ADR-CADE-UI-Semantic-Layer.md](architecture/ADR-CADE-UI-Semantic-Layer.md)** - CADE UI Semantic Layer 架构决策（所有权边界、create/regen 变更语义、roadmap）
- **[UI_GENERATOR_CLARIFICATION_POLICY.md](architecture/UI_GENERATOR_CLARIFICATION_POLICY.md)** - UI Generator 澄清策略（四轴不可安全推断边界、触发条件、Non-Goals）
- **[ADR-Icon-Provider-Freeze.md](architecture/ADR-Icon-Provider-Freeze.md)** - Icon Provider v4.0：Official-Only（71 Primitive 已删除），CATIA 官方 BMP 运行时引用（本机 B28 `I_*.bmp` 只读、不入库）+ Badge Overlay + 官方兜底图
- **[ICON_GENERATION_SPEC.md](architecture/ICON_GENERATION_SPEC.md)** - 生成式图标规范（官方 BMP 无法语义匹配时的 Generated Base 管线，v3）
- **[ab_package_host_file_list.md](architecture/ab_package_host_file_list.md)** - Package Host 文件清单（仅设计；依据为 HostLoadProbe 实测文件）
- **[ab_coexistence_evidence_schema.md](architecture/ab_coexistence_evidence_schema.md)** - C1/C2/C3 独立证据格式（仅设计；禁止综合 PASS 授予 Framework E5）
- **[ab_package_generation_preconditions.md](architecture/ab_package_generation_preconditions.md)** - Package 生成前六项约束（仅设计；未接入路由）
- **[ab_package_generator_design.md](architecture/ab_package_generator_design.md)** - Package 生成器源码级设计（仅设计；不创建生成器、不改路由）

---

## 📖 使用指南 (guides/)

新手入门和操作指南：

- **[AI_GUIDE.md](guides/AI_GUIDE.md)** - AI 使用指南（如何通过 AI 使用本技能）
- **[GETTING_STARTED.md](guides/GETTING_STARTED.md)** - 快速入门教程
- **[BUILD_RUN_TIME_USAGE_GUIDE.md](guides/BUILD_RUN_TIME_USAGE_GUIDE.md)** - 编译和运行时使用指南
- **[DEPLOYMENT_GUIDE.md](guides/DEPLOYMENT_GUIDE.md)** - 部署指南
- **[DICTIONARY_GUIDE.md](guides/DICTIONARY_GUIDE.md)** - Dictionary 注册指南
- **[TROUBLESHOOTING_FLOWCHART.md](guides/TROUBLESHOOTING_FLOWCHART.md)** - 故障排查流程图
- **[FAQ.md](guides/FAQ.md)** - 常见问题解答

---

## 📚 技术参考 (references/)

技术文档和 API 参考：

- **[ARCHITECTURE.md](references/ARCHITECTURE.md)** - 系统方向图（快照，非契约；行数/模块表会过期，结案以源码为准）
- **[CAA_REFERENCE.md](references/CAA_REFERENCE.md)** - CAA V5 API 参考
- **[CGM_REFERENCE.md](references/CGM_REFERENCE.md)** - CGM 几何建模参考
- **[COMMAND_QUICK_REFERENCE.md](references/COMMAND_QUICK_REFERENCE.md)** - 命令开发快速参考
- **[DIALOG_QUICK_REFERENCE.md](references/DIALOG_QUICK_REFERENCE.md)** - 对话框开发快速参考
- **[QUICK_REFERENCE.md](references/QUICK_REFERENCE.md)** - 快速参考卡
- **[CHEAT_SHEET.md](references/CHEAT_SHEET.md)** - 速查表
- **[QUICK_DECISION_TREE.md](references/QUICK_DECISION_TREE.md)** - 快速决策树

---

## 💡 示例代码 (examples/)

实际开发示例：

- **[EXAMPLE_COMMAND.md](examples/EXAMPLE_COMMAND.md)** - 命令开发示例
- **[EXAMPLE_DIALOG.md](examples/EXAMPLE_DIALOG.md)** - 对话框开发示例
- **[EXAMPLE_EXTENSION.md](examples/EXAMPLE_EXTENSION.md)** - 数据扩展示例
- **[EXAMPLE_MULTI_INTERFACE.md](examples/EXAMPLE_MULTI_INTERFACE.md)** - 多接口实现示例
- **[EXAMPLE_CALCULATOR.md](examples/EXAMPLE_CALCULATOR.md)** - 计算器完整示例
- **[AI_WORKFLOW_EXAMPLES.md](examples/AI_WORKFLOW_EXAMPLES.md)** - AI 工作流示例

---

## 📄 顶层文档

项目根目录的核心文档：

- **[TEST_DOCUMENTATION.md](TEST_DOCUMENTATION.md)** - 测试体系文档（L1-L7 分层 + 48 链路矩阵）
- **[CATIA_DETECTION.md](CATIA_DETECTION.md)** - 动态 CATIA 检测系统
- **[PREREQUISITES_MANAGER.md](PREREQUISITES_MANAGER.md)** - Framework 依赖管理系统
- **[PREREQUISITES_SETUP.md](PREREQUISITES_SETUP.md)** - Workspace 环境自动配置（`cade setup`）
- **[KNOWLEDGE_SYSTEM_ARCHITECTURE.md](KNOWLEDGE_SYSTEM_ARCHITECTURE.md)** - 五层知识系统架构
- **[HARDCODE_CHECK_REPORT.md](HARDCODE_CHECK_REPORT.md)** - 硬编码检查报告
- **[CAPABILITY_HISTORY.md](CAPABILITY_HISTORY.md)** - 能力治理与变更历史
- **[AI_SKILL_ACTIVATION_FINDINGS.md](AI_SKILL_ACTIVATION_FINDINGS.md)** - Skill 自动激活调查报告（**调查记录，非架构契约**；宿主机制、实测数据、已推翻假说、禁止推断）
- **[WIKI_HOME.md](WIKI_HOME.md)** - Wiki 跳转页（GitHub Wiki 入口）
- **[validation/provenance_guard_physical_verification.md](validation/provenance_guard_physical_verification.md)** - provenance_guard 物理验证记录（**证据材料，非契约**）

---

## 🚀 快速导航

### 我在维护 CADE 自身（不是做 CAA 项目）
1. 方向图：[ARCHITECTURE.md](references/ARCHITECTURE.md)（快照；含「问题 → 先看哪」）
2. 检索契约：[retrieval.md](architecture/retrieval.md)
3. 能力路由 / 生命周期：`capabilities.yaml`、`skills/lifecycle.yaml`
4. 测试活清单：`tests/test_master.py` 的 `SUITES`，索引见 [tests/README.md](../tests/README.md)

### 我要配置环境
1. 阅读 [CATIA_DETECTION.md](CATIA_DETECTION.md)
2. 运行 `cade setup --detect`
3. 查看 [GETTING_STARTED.md](guides/GETTING_STARTED.md)

### 我要管理依赖
1. 阅读 [PREREQUISITES_MANAGER.md](PREREQUISITES_MANAGER.md)
2. 运行 `cade prereq --help`

### 我是新手
1. 先阅读 [GETTING_STARTED.md](guides/GETTING_STARTED.md)
2. 然后查看 [EXAMPLE_COMMAND.md](examples/EXAMPLE_COMMAND.md)
3. 遇到问题查看 [FAQ.md](guides/FAQ.md)

### 我要开发命令
1. 查看 [COMMAND_QUICK_REFERENCE.md](references/COMMAND_QUICK_REFERENCE.md)
2. 参考 [EXAMPLE_COMMAND.md](examples/EXAMPLE_COMMAND.md)

### 我要开发对话框
1. 查看 [DIALOG_QUICK_REFERENCE.md](references/DIALOG_QUICK_REFERENCE.md)
2. 参考 [EXAMPLE_DIALOG.md](examples/EXAMPLE_DIALOG.md)

### 我要使用 AI
1. 阅读 [AI_GUIDE.md](guides/AI_GUIDE.md)
2. 查看 [AI_WORKFLOW_EXAMPLES.md](examples/AI_WORKFLOW_EXAMPLES.md)

### 我遇到问题
1. 查看 [TROUBLESHOOTING_FLOWCHART.md](guides/TROUBLESHOOTING_FLOWCHART.md)
2. 查看 [FAQ.md](guides/FAQ.md)

---

## 📝 文档贡献

如需更新文档，请确保：
1. 使用 Markdown 格式
2. 包含清晰的示例
3. 更新本 README.md 的索引

---

**最后更新**: 2026-09-29  
**维护者**: Kiro AI Agent
