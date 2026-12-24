---
name: catia-caa-dev
description: "CATIA CAA V5 二次开发引擎（CADE）：基于 Kernel 架构（3 Mode: develop/analyze/repair），提供 CAA 架构设计、代码生成与重构、命令与状态机、对话框与 UI、图纸曲面、工作区依赖分析、mkmk 编译构建与运行时诊断闭环。当用户进行任何 CATIA V5 / CAA 开发、修改模块、生成或排查 CAA 代码、管理工作区、排查编译错误或执行构建时使用此 Skill。"
triggers:
  - CAA component
  - CATIA component
  - CAA interface
  - CAA framework
  - CAA module
  - CAA dialog
  - CATIA dialog
  - CATIA UI
  - CAA drawing
  - CATIA drawing
  - engineering drawing
  - 工程图
  - 图纸
  - CAA surface
  - GSD
  - Generative Shape Design
  - surface flatten
  - 曲面
  - 展平
  - FTA
  - 3D annotation
  - PMI
  - 3D 标注
  - tolerance
  - 公差
  - context menu
  - 右键菜单
  - right click
  - CATIContextualMenu
  - CATCmdStarter
  - DataExtension
  - CAA command
  - CATIA command
  - CAA workbench
  - CATIA workbench
  - CAA feature
  - CATIA feature
  - compile CAA
  - build CAA
  - run CATIA
  - start CATIA
  - stop CATIA
  - check workspace
  - analyze workspace
  - list modules
  - list commands
  - create command
  - delete command
  - preview changes
  - 创建CATIA组件
  - 创建对话框
  - 创建命令
  - 创建工作台
  - 编译CAA模块
  - 运行CATIA
  - 分析工作区
  - 列出模块
  - 列出命令
  - create CAA
  - generate CAA
  - mkmk
  - incremental build
  - full build
  - clean build
  - mkmk build
  - compile workspace
  - create runtime view
  - Runtime View
  - workspace info
  - workspace where
  - mkwhereami
  - dependency analysis
  - impact analysis
  - prerequisite
  - mkGetPreq
  - identity card
  - mkCreateIC
  - generate doc
  - mkmancpp
  - export symbols
  - Framework update
  - Framework copy
  - Framework remove
  - build with threads
  - mkmk -j
  - CNEXT
  - CNEXT -macro
  - CNEXT -batch
  - run macro
  - execute macro
  - batch mode
  - 编译
  - 增量编译
  - 全量编译
  - 清理编译
  - 创建RuntimeView
  - 查看工作区
  - 依赖分析
  - 创建IdentityCard
  - 启动CATIA
  - 打开CATIA
  - 开CATIA
  - 启动软件
  - 打开软件
  - 查看CATIA
  - 查看一下
  - 查CATIA状态
  - 检查CATIA
  - 停止CATIA
  - 运行宏
  - generate code
  - generator
  - 代码生成
  - 规范
  - 契约
  - diagnose
  - diagnostics
  - FixPlan
  - fix plan
  - auto fix
  - rename command
  - rename interface
  - move command
  - refactor
  - 诊断
  - 修复方案
  - 重命名
  - 重构
  - setup environment
  - setup workspace
  - detect CATIA
  - configure workspace
  - CATIA detection
  - manage prerequisites
  - add prerequisite
  - remove prerequisite
  - validate prerequisites
  - circular dependency
  - prerequisite manager
  - 环境配置
  - 检测CATIA
  - 配置工作区
  - 依赖管理
  - 循环依赖
  - get dependencies
  - check dependencies
  - visualize dependencies
  - dependency graph
  - validate workspace
  - find orphaned
  - cascade delete
  - create feature
  - create extension
  - data extension
  - recommend
  - rollback
  - undo
  - list backups
  - restore
  - 创建Feature
  - 创建扩展
  - 回滚
  - 撤销
  - 查询依赖
  - 查询依赖
  - 依赖关系
  - 可视化依赖
  - 验证工作区
  - 级联删除
  - CAA knowledge
  - CAA API reference
  - CAA API doc
  - CAA pattern
  - CAA example
  - CAA demo
  - fillet check
  - hole check
  - chamfer check
  - geometry analyzer
  - rule checker
  - result dialog
  - batch process
  - feature traversal
  - feature visitor
  - 圆角检查
  - 孔检查
  - 倒角检查
  - 几何分析
  - CAA知识库
  - CAA范例
  - CAA模式
  - 开发模式
  - 批量处理
  - CAA naming convention
  - CAA lifecycle
  - CAA error handling
  - CAA memory management
  - CAA dialog layout
  - CAA dialog widget
  - CAA event handling
  - CAA workbench pattern
  - CAA state command
  - CAA feature pattern
  - CAA imakefile
  - CAA code style
  - CAA 命名规范
  - CAA 生命周期
  - CAA 错误处理
  - CAA 内存管理
  - CAA 对话框布局
  - CAA 事件处理
  - CAA 工作台
  - CAA Feature 开发
  - CAA 编译链接
---

# CATIA CAA V5 智能开发助手

> ## ⛔ 强制工作流（AI 必读，不可跳过）
>
> 0. **意图路由** → 先查 [`capabilities.yaml`](capabilities.yaml) 的触发词**定位能力**（以该文件登记的能力为准，不写死个数）。**入口选择**按下方「🔀 入口仲裁」规则处理：MCP 工具（`develop`/`analyze`/`repair`）可用时优先 MCP；未配置 MCP 时按 binding 表用 cli/python **绝对路径**。**未匹配到能力时不得自行虚构能力**（不猜能力，但入口可按规则选择）；`forbidden` 列出的路径禁止。**触发词零命中** → 禁止猜测/直接 shell/自行发挥，退回 develop/analyze/repair 三个 kernel 兜底模式或询问用户；**命中多个能力** → 报告候选列表交由用户消歧。契约与实现的一致性由 `tools/check_capabilities.py` 对账。
> 0.5 **无状态 shell 调用** → 若你（AI）通过 terminal/shell 工具直接执行命令（而不是经 MCP），你没有持久 cwd/PATH：调用任何 capabilities.yaml 的 cli/python binding 前先解析一次本技能的 SKILL_ROOT 绝对路径，之后一律用绝对路径调用，禁止裸相对路径、禁止假设 PATH 上有 cade。详见下方“Agent Shell 调用契约”。
> 1. **创建/生成** → 调 `develop()`。它**自动注入相关知识内容**（`knowledge_content`）并**自动静态验证**。**先读响应里的 `knowledge_content` 再写代码**；若出现 `verification_failed: true`，**必须先修复 `verification_errors` 再继续**。
> 2. **知识/API 问题** → 调 `analyze(request, detail=true)`，一次返回排序后的知识**文件内容**，不要再 grep / 多轮读文件。
> 3. **编译错/修复** → 调 `repair()`，不要手动改生成代码。
> 4. **绝不凭记忆写 CAA API**——`knowledge_content` / `api_registry` 里才是验证过的 API；训练记忆里的 CATIxxx 可能是虚构的。

## 🧭 阅读地图（AI 如何读这份文档）

本文档很长。**不要默认通读全文**——先读必读区，再按当前任务从下表定位单个章节，只读那一节。

**必读区（每次都要读）：**

1. Frontmatter（触发词与路由）
2. ⛔ 强制工作流（上方引用块）
3. 本节（阅读地图）

**按任务定位章节（章节标题是稳定锚点，行号会漂移，不要依赖行号）：**

| 任务 | 阅读章节 |
|------|----------|
| 看能创建/生成什么（命令、对话框、工作台等） | `## 📚 支持的模板类型` |
| 判断任务是否属于高级算法研发、怎么做算法研究 | `## 🎯 核心特性` 的「高级算法研发」小节 |
| CLI / MCP / Python API 三者怎么配合 | `## 🔌 三接口协作` |
| Python API 具体调用、参数、返回值 | `## 🔧 Python API` |
| 编译、构建、Build Time 命令、启动 CATIA | `## 🛠️ 命令行工具` |
| 运行测试、看测试体系 | `## 📊 测试验证` |
| 查某个文件/目录是干什么的 | `## 📁 文件结构` |
| 文档该放哪、命名规范 | `## 📁 项目文档规范` |
| 常见错误、正确用法对比 | `## 🎓 最佳实践` |
| 报错、异常、构建失败的排查路径 | `## 🔍 故障排查`（再配合 `docs/FAQ.md`） |
| 当前能力边界、未就绪项 | `## 🚧 生产就绪评估` |
| 版本历史、变更记录 | `CHANGELOG.md` |

**规则：**

1. 必读区始终先读；专项章节只在任务需要时读对应那一节。
2. 拿不准读哪节 → 先读 `## 🎯 核心特性` 开头再决定。
3. 章节标题找不到或内容对不上 → 用 grep 按章节标题或关键词定位，不要顺序通读。
4. 本文件同时是仓库结构的注册表（版本号、文件树、能力名被测试对账），**不要移动或重命名章节**；新增内容追加到对应章节内部。

## 🎯 核心特性

**版本**: 3.2.1
**状态**: ✅ 活跃开发  
**测试**: 套件数以 `tests/test_master.py` 的 `SUITES` 为准；快速模式跳过 `SKIP_SLOW`（当前为 Int-1）

这是一个**智能的 CAA 开发引擎（Development Kernel）**，将模糊的开发需求，经过需求分析、规划、知识推理和验证，稳定地转化为可执行实现。

### 🏗️ Kernel 架构（v3.0）

```text
AI 只知道 3 个 Mode:

  develop()   — 创建/生成 (Command — 可能修改文件)
  analyze()   — 查询/诊断 (Query   — 只读)
  repair()    — 修复/重构 (Command — 带安全网)
         │
         ▼
  ┌──────────────────────────────┐
  │       CADE Kernel             │
  │   (AI 完全不可见的内部)         │
  │                                │
  │  Requirement → Intent → Plan   │
  │       │           │       │    │
  │  Clarify    Intent   Planner   │
  │       │     Models  + Impact   │
  │  Decompose     │       │       │
  │       │        │       │       │
  │       └────────┼───────┘       │
  │                ↓               │
  │        Capability→Playbook     │
  │                ↓               │
  │        Knowledge→Generator     │
  │                ↓               │
  │        CodeVerifier→Repair     │
  └──────────────────────────────┘
```

### 🤖 给 AI 的提示（最高优先级）

> **你是 CADE 的主要使用者。请遵循以下规则以获得最佳效果：**

| 规则 | 说明 |
|------|------|
| 🚀 **启停与检查 CATIA：零探索、严禁裸跑 tasklist** | **查状态**：调 `analyze(request="查看CATIA运行状态")` 或 `from run import check_catia_running` 或 CLI `cade run --status`。**严禁**在 shell/Git Bash 裸跑 `tasklist /FI ...`（Git Bash 会把 `/` 开头的参数强转为路径如 `C:/Program Files/Git/FI` 引发无效参数崩溃）。**启动查看**：用户说"打开CATIA"、"启动CATIA"、"查看CATIA"时，直接调 `develop()` 或 `analyze()`，Kernel 保证零 preview 阻断秒级启动并挂载工作区；**严禁**在源码中翻找启动函数，**严禁**裸跑 `CNEXT.exe`（不挂 Runtime View 无法加载自定义 CAA DLL）。 |
| 🎯 **MCP 只有 3 个工具** | **MCP 面**只暴露三个 kernel 模式：`develop`（创建/生成）、`analyze`（查询/诊断）、`repair`（修复/重构）。CLI 面另有 `build.py`/`cade.py` 等入口，见 [`capabilities.yaml`](capabilities.yaml) 的 bindings。 |
| 🔌 **有 MCP 用 MCP，没有就走 CLI** | 配置了 CADE MCP 时所有功能通过 MCP 工具调用（响应已自动 Token 优化）。**当前环境没有 MCP 时**，按 [`capabilities.yaml`](capabilities.yaml) 的 `cli`/`python` binding 用**绝对路径**直跑——例如编译 = `python <SKILL_ROOT>/skills/build.py <workspace>`，修复 = `python <SKILL_ROOT>/skills/cade.py fix <workspace>`。**例外：用户显式指定入口时以用户为准**（见下方「🔀 入口仲裁」）。详见下方「Agent Shell 调用契约」。 |
| 📊 **信 status 不信 output** | API 返回 `{"status": "ok", "error_count": 0}` 就够了。CLI 默认已剔除原始 mkmk 日志（只留 `output_tail` 尾部片段），完整日志在 `output_log` 指向的 build.log；需要全文用 `build.py --full-output`。 |
| 🆕 **模糊需求用 develop()** | 用户说"我想做一个..."、"能不能..."时直接调用 `develop()`。Kernel 自动做需求澄清 → 分解增强（Playbook/Capability/依赖）→ 规划 → 生成 → **自动写入磁盘（auto-apply）** → 代码验证。如果返回 `needs_clarification`，把问题展示给用户。 |
| ✅ **develop() 一次调用即完成，不要等"确认"** | `develop()` 会自动把生成结果写入磁盘并自带备份（`result.apply_result.rollback_id`），不存在"生成预览 → 再手动 apply"的第二步。返回 `status: "ok"` 就代表文件已经真实存在；意图无法解析或底层报错（如模块不存在、能力不可用）时返回 `status: "error"`，此时没有文件被写入。需要撤销时用 `repair()` 的 rollback，而不是去找一个不存在的 confirm 接口。 |
| 🔍 **只读操作用 analyze()** | 所有查询、诊断、分析用 `analyze()`。它永不会修改文件，无需确认。 |
| 📄 **知识问题加 detail=true** | 问 CAA API/Pattern/做法类问题时调 `analyze(request, detail=true)`，一次调用直接返回排序后的知识**文件内容**，不要再 analyze → read 文件 → grep 定位的多轮往返。返回已按相关性排序并带 reading_guide。 |
| 🔧 **修复用 repair()** | 修复诊断问题、重构（重命名/移动）、回滚用 `repair()`。Kernel 内部运行 diagnose → fix → verify 最多重试 3 次。 |
| ⚡ **两层路由，都不靠猜** | **Tier 1 意图**（3 Mode）："创建/生成/做一个" → `develop`；"检查/分析/诊断" → `analyze`；"修复/改名/回滚" → `repair`——动词分类。**Tier 2 能力**（以 `capabilities.yaml` 登记数为准）：查 [`capabilities.yaml`](capabilities.yaml) 的触发词**定能力**；**入口按「🔀 入口仲裁」选择**（MCP 优先，除非用户显式指定）——不自由发挥。 |
| 🚫 **新工具禁止复制旧工具骨架** | 创建新命令/对话框/工作台时，必须调 `develop()` 走模板生成器，**不要**把工作区里现有工具的 .cpp/.h/.CATNls/.CATRsc 复制一份再改名。旧工具可能还带着已修复的历史 bug（如硬编码 `SetTitle`、错误的 `_Chinese.CATNls` 约定），复制 = 把 bug 克隆进新工具，还会错过模板/图标/双语 NLS 的持续更新。已有工具**只可参考业务逻辑**（API 组合、算法、项目命名习惯）；文件骨架、资源文件、注册代码永远以生成器输出为准。 |
| 🎨 **图标自动生成与 Universal Icon Studio** | `develop()` 创建命令时自动生成 22x22 Normal + 32x32 Large 双位图并注入 `.CATRsc`。对已有工具更换/高清化图标或任意图片重制，调 `from icon_studio import generate_icon, deploy_icon` 或 CLI `cade icon <name> --deploy <fw>`（512 Master 超采样，8-bit 调色板 Palette[0]=#C0C0C0 透明契约）。 |
| 📖 **Framework → CAADoc（不是直接搜）** | knowledge/ 没有时，先查 `knowledge/frameworks/` 定位属哪个框架，再走 `python tools/build_caadoc_index.py --query <Name>`（签名已打到 stdout）。不要跳过 Framework 直接全文搜 CAADoc，也不要 `read_file` 打开 `<CATIA_INSTALL>/CAADoc/` 页面。 |
| 📝 **CAADoc 洞察沉淀** | 用 CAADoc 学到**踩坑经验/跨 API 组合/非文档化的行为**时，创建 knowledge/ 文件沉淀。纯 API 签名查询不需要沉淀——下次用 Framework 索引秒查。 |
| 📍 **查头文件位置用 header_map，禁止猜路径** | 要位置：`python skills/header_map.py <Name> [Name2 ...]`（毫秒级返回 框架/模块/绝对路径）。要看声明：`python skills/header_map.py --show <Name> [--method <Method>]`，只读打印有界窗口。编辑器 `read_file` 读不了 CATIA 安装目录，**禁止**再 `read_file` 返回的 `path=`，也**禁止**自写 Python 去打印该路径。**禁止**凭类名前缀猜 `<CATIA_INSTALL>/<Framework>/PublicInterfaces/`——类名前缀和框架名不对应（`CATDlgEditor.h` 在 Dialog 不在 DialogEngine，`CATPathElement.h` 在 VisualizationBase）。未命中时 did-you-mean 就是正确头文件名（如 `CATListValCATBaseUnknown` → `CATLISTV_CATBaseUnknown`）。 |
| 🧭 **核实"类型有没有某方法"用 method_index** | 不确定某接口是否真有某方法（尤其"看起来合理"的遍历/Get 方法，如  就是虚构）时，跑 `python skills/method_index.py <Type> <Method1> [Method2 ...]`：OK=方法真实（含继承链），NOT-FOUND 会同时给出**该类型上的相近方法名**和**真正拥有该方法的接口列表**（如 GetAllChildren → CATIProduct/CATIParmPublisher）。比翻 CAADoc 页面快一个数量级。 |
| 🔎 **核实 API 真实性先用索引工具** | 怀疑 playbooks/patterns/knowledge 里某接口、方法、框架名是否真实存在（尤其是“看起来很统一”的 Factory/Manager 名字，经常是虚构）时，先跑 `python tools/build_caadoc_index.py --query <name>` 或 `--search <pattern>`（cache 命中约 0.3 秒，比手动打开 CAADoc 页面或 `grep` 全量扫描快得多；连续核对多个名字用 `--repl` 交互模式，避免反复启动进程）。只有索引覆盖不到的语义性问题（官方样例怎么组合调用、设计意图是什么）才需要再去翻 `Doc/generated/refman/` 页面或 `.cpp` 样例代码。索引没查到不等于 100% 不存在（可能是拼写变体或索引未覆盖的老旧接口），但命中即可作为“确实存在”的强证据。 |
| 📄 **批量核实整份文档用 `--check-file`** | 需要一次性核实某个 playbook/pattern/knowledge 文件里所有 API 时，不要逐个手敲 `--query`：跑 `python tools/build_caadoc_index.py --check-file <path>`，它会自动扫描文件里所有 ```cpp 代码块中的 `CAT*` 类型名和 `->`/`::` 方法调用，一次调用只打印疑点（SUSPECT），比人工逐个核对快一个数量级。`--query`/`--check-file` 都支持 `--quiet` 输出一行式 FOUND/NOT-FOUND/MISMATCH verdict，适合批量核对多个名字时减少输出体积。局限：只扫描代码块，不扫描正文反引号提及的 API 名；枚举成员/类型常量可能被误报，需人工用 `--query` 复核。 |
| 🥇 **冲突时信 SDK 头文件** | `--query` 会自动扫描 CATIA 安装目录下所有 Framework/PublicInterfaces 的 .h 头文件，把 refman 的方法列表与头文件的方法列表交叉比对，不一致时打印 `SDK/refman mismatch` 提示。头文件是 refman 的生成源，比 refman htm 页面更权威（refman 存在生成缺失），看到 mismatch 提示时以头文件为准。同一命令还会展示查询名命中的枚举值列表及其行内注释，用于核实枚举成员是否真实存在（refman 枚举页经常遗漏这些信息）。 |
| 🏆 **查“组件实现了哪些接口”信随产品发布的字典** | `--query <接口名>` 会自动扫描 CATIA 安装目录下 `<arch>/code/dictionary/*.dic`（比 CAADoc 自带的 44 个教学 `.dico` 大得多，约 885 个文件/7.3 万条），列出真正发布产品里哪个组件真实实现了该接口，标记为 "ground truth"。遇到“接口真实存在但不知道怎么获取实例”的情况时，先用它反查实现组件，往往能发现真实获取方式是对该组件做 `QueryInterface`（如 `CATTPSSet` 实现了 `CATITPSFactoryElementary`/`CATITPSCaptureFactory`/`CATITPSViewFactory` 三个工厂接口，都需对 Set 实例 QI 获取）。 |
| 📋 **手写知识文档已完成核实，仍建议查审计表** | `capabilities/`（13）、`playbooks/`（15）、`knowledge/`、`patterns/` 里的手写教学文档已全部核实完毕（见 [`KNOWLEDGE_AUDIT_STATUS.md`](KNOWLEDGE_AUDIT_STATUS.md)）。对于 `frameworks/` 148 个自动生成的 API 索引文件，具体签名以 `--query` 实时核对头文件为准。 |
| 🧠 **跨项目记忆库** | 遇到疑难问题（编译、运行时、工具链），先查 `D:/Vault/Memory/BestPractices.md`。症状速查表见下方 **故障排查** 章节。 |

### 🔀 入口仲裁：用户提供的 CLI 命令

> **核心契约：用户给出的 CLI 命令本身不构成执行入口指定。**

| 用户陈述 | 处理 |
|---------|------|
| 明确要求"用 / 运行 / 执行"某个具体命令、脚本或工具 | 按用户指定的入口执行（CLI） |
| 明确禁止某入口（如"不要用 MCP"） | 遵从该约束 |
| 仅在"工具链 / 环境 / 路径 / 示例"中给出命令 | **不构成入口指定** → 走 CADE 路由 |

任务匹配 CADE 能力、且用户未显式指定入口时：**MCP 可用（`develop`/`analyze`/`repair`）则优先 MCP**，否则用文档化的 CLI fallback。**不要求用户显式说出 "CADE"**——任务匹配 CADE 能力即可。

本位规则**不覆盖**用户对具体工具 / 命令 / 脚本 / 执行方式的直接指定。

### 🧠 高级算法研发（Advanced Algorithm Development）

本小节只做**任务识别与路由**，不是新的 Kernel 模式、Capability 或 Playbook；算法的具体方法与证据标准见 [docs/guides/ALGORITHM_RESEARCH_PROTOCOL.md](docs/guides/ALGORITHM_RESEARCH_PROTOCOL.md)。

Consider a task algorithm-intensive when it involves one or more of the following:

- Designing or substantially replacing a non-trivial algorithm.
- Solving geometric, numerical, optimization, planning, or constraint-satisfaction problems.
- Improving algorithmic correctness, robustness, scalability, or performance beyond local bug fixing.
- Comparing competing algorithmic approaches or investigating fundamental limitations of the current approach.

For such tasks:

1. Establish the problem model, constraints, and measurable success criteria before implementation.
2. Evaluate appropriate candidate approaches rather than immediately committing to the first plausible solution.
3. Identify failure modes and define independent verification before implementation.
4. Implement only after the approach is sufficiently justified.
5. Report evidence, limitations, and unresolved risks explicitly.

**Do not** invoke the full research protocol for straightforward edits, localized bug fixes, or tasks that do not require substantive algorithm design — routine CAA work keeps the existing workflow (`develop` / `analyze` / `repair`).

The protocol guides reasoning and verification only. It does **not** override repository constraints, public API evidence requirements (see 「给 AI 的提示」中的 `--query` / `header_map` / `method_index` 规则), change-control rules, or user authorization. It also adds no new entry point: the work still goes through the same three kernel modes.

> 局限：本节能提高识别与执行该流程的概率，但**不保证**宿主环境一定自动加载本 Skill。支持显式调用的宿主，建议直接点名本指南以提高确定性。

### ✨ 核心优势

1. **Kernel 架构** — develop/analyze/repair 三模式，AI 只需选模式，内核自动调度
2. **意图驱动** — AI 只需表达意图，Planner + Capability/Playbook 自动规划步骤
3. **需求分析** — 模糊需求自动澄清，决策树引导，生成结构化 RequirementDocument
4. **Token 优化** — MCP 响应自动压缩，平均节省 50% token，关键信息不丢
5. **安全操作** — 默认生成后立即应用（备份→应用→可回滚）；只有显式 `--preview` 才停在审查，不存在默认确认门
6. **代码验证** — 生成后自动静态检查（宏/头文件/命名规范），无需 mkmk
7. **自动修复** — Repair Loop：诊断→修复→验证，最多 3 次重试
8. **高性能** — 模板生成约50ms，比 RADE 工具快 100 倍
9. **完整测试** — 套件数以 `tests/test_master.py` 的 `SUITES` 为准；快速模式跳过 `SKIP_SLOW`
10. **依赖图管理** — 完整的实体关系图和 Mermaid 可视化
11. **知识体系** — Capability→Playbook→Knowledge→Philosophy→Framework→CAADoc + Failure Patterns + Decision Trees

### 📦 支持的功能

**v3.0 核心**
- ✅ **Kernel 三模式** — develop / analyze / repair
- ✅ **需求澄清** — 模糊需求 → 决策树 → 结构化需求文档
- ✅ **需求分解** — 决策映射到 Playbook/Capability/依赖，自动增强生成代码
- ✅ **静态代码验证** — 生成后自动检查宏/头文件/命名/格式
- ✅ **修复闭环** — 诊断 → 修复 → 验证，最多 3 次重试
- ✅ **知识检索** — analyze() 自动搜索 CAA API/Pattern/Playbook
- ✅ **反馈学习** — 失败模式记录 + 模式检测 + 自动建议 Playbook
- ✅ **全工具覆盖** — 41 个旧工具全部通过 3-mode 接口可达

**核心工作流**
- ✅ 工作区分析（Framework、Module、Command 检测）
- ✅ 组件生成（17+ 模板类型）
- ✅ 编译管理（mkmk）
- ✅ 运行时执行（CNEXT）
- ✅ 变更预览和回滚
- ✅ **依赖图管理**（Phase 1 新增）
- ✅ **级联删除检测**（Phase 1 新增）

**智能查询**
- ✅ 列出所有 Framework
- ✅ 列出所有 Module
- ✅ 列出所有 Command
- ✅ 列出所有 Workbench
- ✅ 列出所有 Interface
- ✅ **查询实体依赖关系**（Phase 1 新增）
- ✅ **查询被依赖关系**（Phase 1 新增）
- ✅ **可视化依赖图**（Phase 1 新增）
- ✅ **验证工作区完整性**（Phase 1 新增）
- ✅ **查找孤立文件**（Phase 1 新增）

**创建操作**
- ✅ 创建 Framework
- ✅ 创建 Module
- ✅ 创建 Command（简单/状态）
- ✅ 创建 Workbench
- ✅ 创建 Dialog
- ✅ 创建 Interface
- ✅ 创建 Component（支持 BOA）
- ✅ 创建 Feature（含 Factory）
- ✅ 创建 Extension（数据扩展）
- ✅ 添加命令到工作台
- ✅ **一站式命令创建**（Phase 2 新增）
- ✅ **暴露服务接口**（Phase 2 新增）

**删除操作**
- ✅ 删除 Command（级联删除所有关联文件）
- ✅ 删除 Module
- ✅ 自动清理依赖
- ✅ **破坏性依赖检测**（Phase 1 新增）

**回滚操作**
- ✅ **操作回滚**（Phase 3 新增）
- ✅ **列出回滚点**（Phase 3 新增）
- ✅ **清理旧备份**（Phase 3 新增）

**智能推荐**
- ✅ **下一步操作建议**（Phase 4 新增）
- ✅ **工作区健康分析**（Phase 4 新增）

---

## 🚀 快速开始

### 推荐方式：使用 Intent Layer（一次调用）

```python
from intents import create_executable_command
from actions import ActionContext

ctx = ActionContext("D:/workspace")

# 一次调用创建完整命令（含对话框 + 工作台）
result = create_executable_command(
    ctx,
    name="MyCommand",
    module="MyModule.m",
    with_dialog=True,
    add_to_workbench="MyWorkbench"
)

# 预览将要创建/修改的文件
print(result["preview"])

# 确认后应用
# result["changeset"] 可在审查后 apply
```

### 底层方式：使用 Actions（精细控制）

```python
from actions import ActionContext, analyze_workspace, list_modules

ctx = ActionContext("D:/workspace")
result = analyze_workspace(ctx)

# 返回:
{
  "status": "ok",
  "summary": {
    "frameworks": [
      {
        "name": "TestFramework.edu",
        "modules": [
          {"name": "TestModule.m", "commands": 5}
        ]
      }
    ]
  }
}
```

### 2. 列出所有模块

```python
from actions import list_modules

result = list_modules(ctx)

# 返回:
{
  "status": "ok",
  "modules": [
    {"name": "TestModule.m", "framework": "TestFramework.edu", "commands": 5}
  ],
  "count": 1
}
```

### 3. 创建命令（预览模式，仅适用于直接调用 `actions.py` 底层 API）

> ⚠️ **这是底层 `actions.py` 函数的行为，不是 `develop()` 的行为。**
> 如果你通过 MCP/CLI 的 `develop()`（推荐路径）调用，Kernel 会在返回前自动完成 `ChangeSet.apply()`，最终 `status` 是 `"ok"` 而不是 `"pending"`，文件已经写入磁盘。
> 下面的 `pending`/`changeset` 返回值只会在你绕过 Kernel、直接调用 `actions.create_command()` 本身时出现（如需手动应用，参考本文件后面的 Python API 章节）。

```python
from actions import create_command

result = create_command(
    ctx,
    name="MyCommand",
    module="TestModule.m",
    framework="TestFramework"
)

# 返回:
{
  "status": "pending",
  "preview": {
    "will_create": [
      "TestModule.m/src/MyCommand.cpp",
      "TestModule.m/LocalInterfaces/MyCommand.h",
      "TestModule.m/src/MyCommandHeader.cpp",
      "TestModule.m/CNext/resources/msgcatalog/MyCommandHeader.CATNls"
    ],
    "will_modify": [
      "TestModule.m/Imakefile.mk"
    ]
  },
  "changeset": {...}
}

# 手动应用（仅在直接调用 actions.py 时需要；develop() 已自动完成这一步）：
from changeset import ChangeSet
cs = ChangeSet.from_dict(result["changeset"])
apply_result = cs.apply(workspace_root=ctx.workspace_root)
```

### 4. 删除命令（级联删除）

```python
from actions import delete_command

result = delete_command(
    ctx,
    name="MyCommand",
    module="TestModule.m",
    framework="TestFramework"
)

# 自动删除:
# - MyCommand.cpp
# - MyCommand.h
# - MyCommandHeader.cpp
# - Catalog 条目
# - NLS 资源
# - Icon 文件
# - Imakefile 引用
```

---

## 📚 支持的模板类型 (17+)

### 核心结构
- **Framework** - 项目根结构
- **Module** - 编译单元

### 命令
- **Command** - 普通命令
- **StateCommand** - 多步交互命令
- **CommandHeader** - 命令声明

### 工作台
- **Workbench** - 工作台
- **WorkbenchAddin** - 工作台扩展

### 界面
- **Dialog** - 对话框

### 组件
- **Component** - CAA 组件（支持 BOA/TIE）
- **Interface** - C++ 接口
- **IDLInterface** - IDL 接口
### 对象建模
- **Feature** - 特征

### 扩展
- **Extension** - 数据扩展
- **BehaviorExtension** - 行为扩展

### 工具类
- **Class** - 普通 C++ 类
- **Utility** - 工具类

### 测试
- **TestCase** - CAA 测试用例
- **XmlTestCase** - XML 数据驱动测试

### 插件
- **EventListener** (CATEventSubscriber) - 事件订阅器

### 资源（自动生成）
- **Catalog** - 命令注册
- **Dictionary** - 组件注册
- **IdentityCard** - Framework 信息
- **NLS** - 国际化资源（**中英双语自动生成**：英文 `msgcatalog/Xxx.CATNls` + 中文 `msgcatalog/Simplified_Chinese/Xxx.CATNls`，创建命令/对话框时无需手动提示加语言）
- **Icon** - 图标资源
- **Imakefile** - 编译配置

> ⚠️ **NLS 三规则**（生产项目 + B28 实证）：catalog 用 **framework 共享名**（`msgcatalog/<Framework>.CATNls`），key 用语义名（`类名.控件名`）；代码里用 `CATMsgCatalog::BuildMessage(catalog, key, NULL, 0, fallback)` + 英文 fallback 保底；多语言用 `Simplified_Chinese/` 子目录而非 `_Chinese` 文件名后缀，且**中文 catalog 必须 GBK 编码**（CADE 生成自动处理，内容不能含 emoji）。详见 `knowledge/ui/dialog_dataflow.md → NLS 国际化`。

---

## 🔌 三接口协作

CADE 提供三种接口，各有定位，互补不重叠：

| 接口 | 谁用 | 何时用 | Token | 示例 |
|------|------|--------|-------|------|
| **MCP Server** | 🤖 AI Agent | **首选**。每次调用自动优化响应 | 🟢 低 | `analyze_workspace(ws)` |
| **CLI (cade.py)** | 👤 开发者 / CI | 终端操作、脚本、流水线 | 🟡 中 | `cade build --full` |
| **Python API** | 🛠 高级脚本 | 自定义自动化、批量处理 | 🔴 高 | `from build import full_build` |

### 调用优先级

```
AI Agent 有需求
    ↓
① MCP Server — 首选（自动 Token 优化 + 错误格式化）
    ↓ (如果没有 MCP)
② CLI — 使用 --json 输出
    ↓ (如果需要自定义逻辑)
③ Python API — 直接调用
```

### 互补关系

| 场景 | 用这个 | 不用那个 | 原因 |
|------|--------|---------|------|
| AI 创建命令 | MCP | CLI | MCP 响应已优化，CLI 输出冗长 |
| CI/CD 编译 | CLI `--json` | Python API | CLI 一行搞定，不用写脚本 |
| 批量生成 50 个命令 | Python API | MCP | 循环调 MCP 太慢，import 直接循环 |
| 调试一个错误 | CLI | MCP | 开发者需要看完整输出 |
| 重构影响分析 | Python `intent.impact` | MCP | 需要编程式评估结果 |

> ⚠️ **AI Agent 优先用 MCP**：AI Agent 可通过 CADE MCP 的 `develop` / `analyze` / `repair` 入口访问相应能力，**无需为每个能力单独声明 MCP binding**。未配置 MCP 时按 [`capabilities.yaml`](capabilities.yaml) 的 `cli`/`python` binding 用**绝对路径**直跑。**用户显式指定入口时以用户为准**（见「🔀 入口仲裁」）。CLI 和 Python API 主要给人类和脚本用。
>
> **MCP 覆盖范围声明**：`mcp_server.py` 暴露 3 个 kernel 模式（`develop`/`analyze`/`repair`），其余 `capabilities.yaml` 能力没有单独的 mcp binding。这是设计内决定，不是遗漏：这些能力是开发/构建/诊断类操作，**AI Agent 仍经 `develop`/`analyze`/`repair` 抵达，不因此要求改用 CLI**——不要求逐能力 mcp binding；其余属于人类/CI 场景。若以后真需要（例如某个 cli-only 能力频繁被 AI 误触发），再补 mcp binding，不要现在预先补齐。

---

### 🖥️ Agent Shell 调用契约

> 适用对象：通过 `terminal`/shell 工具直接执行命令的 AI agent（不经 MCP）。MCP client 的 cwd 由 `config/editors/*.json` 中的 `"cwd": ".agents/skills/catia-caa-dev"` 固定，本节不适用。

根因：无状态 shell 执行的 agent 每次调用都是全新进程，**不继承上一次调用的 cwd 或 PATH**。“刚刚在 A 目录 cd 过去跑通了”对下一次调用无效。`cade` 目前也未安装为 PATH 可执行命令（无 `bin/cade` 包装层），假设它在 PATH 上一定会失败。

规则：

1. 任务开始时解析一次 `SKILL_ROOT`（本技能根目录，即 `capabilities.yaml` 所在目录）的绝对路径，之后全部调用复用这个绝对路径。
2. 禁止裸相对路径（如 `python skills/build.py`）——只有 cwd 恰巧等于 SKILL_ROOT 时才能跑通，你无法保证下一次调用时 cwd 仍然如此。
3. 禁止假设 PATH 上有 `cade`。
4. 所有 `capabilities.yaml` 中 `cli`/`python` binding 一律用 `SKILL_ROOT` 拼出的绝对路径调用，例如：

   ```
   python "<SKILL_ROOT>/skills/build.py" <workspace> [options]
   python "<SKILL_ROOT>/skills/cade.py" build <workspace>
   ```

5. 若未来出现第三类调用主体（如 CI runner），到那时再补一条规则；不要现在预先设计通用 execution-context 字段（Rule of Three，目前只有 2 个已验证消费者类型）。

说明：这不是在“修 bug”，而是将之前隐含的运行约束显式化——`bin/cade` 包装脚本是给人类/CI 的 UX 便利层，不是本契约的前提，未实施不影响以上规则的有效性。

---

### 🏗️ 架构设计

### 五层知识体系

```
用户需求
    │
    ▼
🎯 Capability (能力层)      ← AI 入口：识别"要做什么"
    │
    ▼
📋 Playbook (方案层)         ← 成熟方案："怎么完成这件事"
    │
    ▼
📚 Knowledge (知识层)        ← API 代码："具体怎么写"
    │
    ▼
🗂 Framework (导航层)        ← CAADoc 定位："属于哪个框架"
    │
    ▼
📖 CAADoc (官方文档)         ← 查缺补漏
```

### 检索规则（Retrieval Rules）

CADE 的所有知识检索必须走统一门面，禁止绕过：

- **Never scan knowledge/ directly** — 用 `CatalogIndex.search()`
- **Never parse B28 headers directly** — 用 `HeaderMap`（接口存在性的权威）
- **Never grep SDK for methods** — 用 `MethodIndex`（含继承链）
- **Never infer capability from file existence** — 路由查 `capabilities.yaml`（意图→能力→binding），存在性查 `skills/lifecycle.yaml`（防 Phantom）
- **Never assert header path / framework without lookup** — 头文件路径、框架归属的陈述必须附 `HeaderMap.lookup()` 或 CAADoc `headers_by_name` 证据；查不到就只能说“未找到”，禁止按命名规律外推
- **Use Retrieval facade only** — `from retrieval import get_retrieval`

权威级别：HeaderMap > ApiRegistry > Knowledge 文档。
Agent 诊断：`python skills/retrieval.py` 输出七索引健康报告。

**UseCaseIndex（官方样例存在性索引）** — 回答“CAA 官方有没有这样用过？”：
- 数据源：CAADoc 用例 .cpp（1233 个）+ 官方资源（Imakefile 566 / LocalInterfaces 774 / CATNls 273 / CATRsc 61），builder `tools/build_usecase_index.py` 生成 `cache/usecase_index.json`
- 只记录**存在性**（include / 方法调用 / 枚举出现于哪个样例），不推断归属、不做推荐
- 方法归属在查询时用 `MethodIndex.owners_of()` join；最佳实践判断属于 Knowledge/failure_patterns
- 查询：`r.find_usecases_for_interface("CATIVisProperties")`、`r.find_usecases_for_method("SetPropertiesAtt")`（返回 `{owners, examples}`）
- 查到 = 有官方样例；查不到 = “No official example found”，**不代表**接口不存在（那是 HeaderMap 的职责）
- **要看源码用片段读取，禁止自写 Python 去打印安装目录**：编辑器 `read_file` 读不了 CATIA 安装目录。索引只记录存在性；读源码走 `python skills/usecase_snippet.py --interface <Name>`（也可 `--method` / `--symbol` / `--example` / `--resource`）。只读、只打印有界窗口，不写文件，也不把窗口当已验证调用链。
- **要看 SDK 头文件声明也走窗口**：`HeaderMap.lookup()` 只给位置。读声明走 `python skills/header_map.py --show <Name> [--method <Method>]` 或 `Retrieval.read_header_window()`。禁止 `read_file` 安装路径，禁止自写 Python 打印 `path=`。窗口是签名摘录，不是调用配方。

详细架构契约：[docs/architecture/retrieval.md](docs/architecture/retrieval.md)

### 架构层次

```
AI / CLI / MCP
     │
     ▼
API Layer (intents.py + actions.py)
     │
     ▼
Kernel Pipeline (Requirement → Intent → Planner)
     │
     ▼
Generator (generator.py + templates/)
     │
     ▼
ChangeSet & Writer (changeset.py)
     │
     ▼
Verification & Build Gate (verifier.py + build_gate.py)
     │
     ▼
Build Engine (build.py) + Runtime Engine (run.py)
     │
     ▼
Repair Loop (repair.py) / Rollback (backup.py)
```

### 10 条设计原则

1. **Everything is Object** — 每个 CAA 实体都是 Rich Domain Object，知道自己的一切
2. **Everything is Semantic** — 不解析字符串，理解 CAA 语义
3. **AI Never Touch Files** — AI 产生 Intent/Plan，Generator + ChangeSet 负责受控修改
4. **Development First** — 面向 CAA 开发生命周期，不是面向孤立代码生成
5. **Generator Is Backend** — Generator 专注模板与骨架生成，不直接越权操作文件
6. **Verification Before Build** — 代码静态检查与规则校验在编译前执行
7. **Repository Is Single Source** — Workspace 状态统一管理和查询
8. **ChangeSet Is Contract** — 所有文件写操作全部纳入原子事务管理
9. **Diagnostics Before Fix** — 问题诊断输出结构化 FixPlan，不输出字符串
10. **Safe Modification** — 备份→应用→可回滚；默认不等待确认，显式 `--preview` 才进入审查后再应用

### 🛡️ 生产变更契约与来源准入规范（Change Provenance Contract）

为保证生产工作区状态的可追溯性，防止外部旁路修改冒充受控维护成果，确立以下最小约束边界：

1. **强制登记 ChangeSet 的操作范围**：
   所有对受控资产（C++ 源码 `.cpp`/`.cxx`/`.h`/`.hpp`、构建定义 `Imakefile.mk`、架构注册 `IdentityCard.xml`、字典 `.dico`、国际化资源 `.CATNls`、命令图标定义 `.CATRsc` 等）的创建、修改、打补丁或删除，必须通过 CADE 的 `ChangeSet` 进行原子登记与事务写入。严禁绕过 ChangeSet 直接写入生产文件后触发受控构建。

2. **外部工具、Zed Agent 和手工修改后的重新校验要求**：
   若工作区发生外部编辑、第三方工具写入或未登记修改，构建前必须进行状态核验。未被当前任务 `ExpectedChange` 显式登记的受控资产差异，Provenance Guard 将准确识别为 `UNTRACKED_EXTERNAL` 并**阻断维护账本附着**（独立构建继续执行，但绝不记入维护上下文）。如需将外部修改正式纳入受控维护生命周期，必须在受控任务中重新捕获基线并完成变更登记，绝不静默吸收。

3. **审计状态的使用边界**：
   - `NOT_EVALUATED`：独立裸构建、未传入基线或缺少预期变更集时的正常降级状态。执行 0 扫描、对维护账本 0 污染；绝不推断为来源受控通过。
   - `FAILED`：审计流程本身发生异常时的 Fail-Open 安全隔离状态。构建允许正常返回，但绝对禁止标记为验证通过，严禁将未审计结果附着到维护账本。
   - `provenance_verified`：只有输入合法、受控资产比对 100% 吻合预期且无任何未登记差异时方可赋予，作为维护成果入账与受控背书的充要前提。

---

## 🔧 Python API

### ActionContext

所有操作的入口点：

```python
from actions import ActionContext

ctx = ActionContext("D:/workspace")  # 工作区根目录
ctx.refresh()  # 刷新快照（自动记录版本）
snapshot = ctx.snapshot  # 获取工作区快照
ctx.history.summary()  # 查看快照版本历史
```

### 查询操作

```python
from actions import (
    analyze_workspace,
    list_modules,
    list_commands,
    list_workbenches,
    list_interfaces
)

# 分析工作区
result = analyze_workspace(ctx)

# 列出模块
result = list_modules(ctx)

# 列出命令
result = list_commands(ctx)

# 列出工作台
result = list_workbenches(ctx)

# 列出接口
result = list_interfaces(ctx)
```

### 创建操作

```python
from actions import (
    create_framework,
    create_module,
    create_command,
    create_workbench,
    create_dialog,
    create_interface,
    create_component,
    add_command_to_workbench
)

# 创建 Framework
result = create_framework(ctx, name="MyFramework")

# 创建 Module
result = create_module(ctx, framework_name="MyFramework", module_name="MyModule")

# 创建 Command
result = create_command(
    ctx,
    name="MyCommand",
    module="MyModule.m",
    framework="MyFramework"
)

# 创建状态命令 + 对话框
result = create_command(
    ctx,
    name="MyStatefulCmd",
    module="MyModule.m",
    framework="MyFramework",
    is_stateful=True,
    dialog_name="MyStatefulCmdDlg"
)

# 创建 Workbench
result = create_workbench(ctx, name="MyWorkbench", framework="MyFramework")

# 添加命令到工作台
result = add_command_to_workbench(
    ctx,
    command_name="MyCommand",
    workbench_name="MyWorkbench"
)

# 创建 Dialog
result = create_dialog(ctx, name="MyDialog", module="MyModule.m")

# 创建 Interface
result = create_interface(
    ctx,
    name="IMyInterface",
    module="MyModule.m",
    use_idl=True
)

# 创建 Component
result = create_component(
    ctx,
    name="MyComponent",
    module="MyModule.m",
    implements="IMyInterface"
)
```

### 删除操作

```python
from actions import delete_command, delete_module

# 删除命令（级联删除所有关联文件）
result = delete_command(
    ctx,
    name="MyCommand",
    module="MyModule.m",
    framework="MyFramework"
)

# 删除模块（删除所有内容）
result = delete_module(ctx, name="MyModule.m", framework="MyFramework")
```

### 依赖关系查询 (Phase 1 新增)

```python
from actions import (
    get_dependencies,
    get_dependents,
    visualize_dependencies,
    validate_workspace,
    find_orphaned_files
)

# 查询实体的依赖项
result = get_dependencies(ctx, "MyCommand", "command")
# 返回: {"dependencies": [{"name": "MyDialog", "type": "dialog"}, ...]}

# 查询依赖此实体的其他实体
result = get_dependents(ctx, "MyCommand", "command")
# 返回: {"dependents": [{"name": "MyWorkbench", "type": "workbench"}, ...]}

# 生成依赖关系图（Mermaid 格式）
result = visualize_dependencies(ctx, "MyCommand")
print(result["diagram"])  # Mermaid 图

# 验证工作区完整性
result = validate_workspace(ctx)
# 返回: {"errors": [...], "warnings": [...], "suggestions": [...]}

# 查找孤立文件
result = find_orphaned_files(ctx)
# 返回: {"orphaned_files": ["path/to/file.cpp", ...]}
```

### Intent Layer - 高级意图接口 (Phase 2 新增)

```python
from intents import (
    create_executable_command,
)

# 创建完整的可执行命令（一次调用完成所有工作）
result = create_executable_command(
    ctx,
    name="CalculateVolume",
    module="GeometryTools.m",
    framework="MyFramework",
    with_dialog=True,              # 自动创建对话框
    add_to_workbench="GeometryWB"  # 自动添加到工作台
)
# 自动创建：Command、Dialog、Header、Catalog、NLS、Icon、Dictionary

# create_ui_dialog 已删除 — 对话框创建通过 create_executable_command(with_dialog=True) 实现
```

### 回滚支持 (Phase 3 新增)

```python
from actions import (
    rollback_operation,
    list_rollback_points,
    cleanup_old_backups
)

# 列出所有可用的回滚点
result = list_rollback_points(ctx)
for backup in result["backups"]:
    print(f"{backup['backup_id']}: {backup['action']} - {backup['description']}")

# 回滚到指定备份点
result = rollback_operation(ctx, backup_id="20260707_143022")
if result["status"] == "success":
    print(f"已回滚: {result['message']}")
    print(f"恢复的文件: {len(result['restored']['restored_modified_files'])}")

# 清理旧备份（保留最近10个）
result = cleanup_old_backups(ctx, keep_count=10)
print(f"删除了 {len(result['deleted'])} 个旧备份")
```

### 高级意图 (Phase 4 新增)

```python
from intents import create_feature, create_extension

# 创建 Feature 对象
result = create_feature(
    ctx,
    name="MyFeature",
    module="TestModule.m",
    attributes=[
        {"name": "Length", "type": "CATLength", "default": "10mm"},
        {"name": "Angle", "type": "CATAngle", "default": "90deg"}
    ],
    with_factory=True
)
# 自动创建：Feature、Factory、StartUp Catalog、属性定义

# 创建数据扩展
result = create_extension(
    ctx,
    name="MyExt",
    target_object="CATPart",
    module="TestModule.m",
    data_members=[{"name": "_length", "type": "double"}],
    implements=["CATIMyExt"]
)
# 自动创建：Extension、DataExtension 声明、TIE、Dictionary
```

### Diagnostics + FixPlan（新增）

结构化诊断 + 自动修复方案：

```python
from diagnostics import diagnose_workspace, DiagnosticsEngine, FixPlan
from actions import ActionContext

ctx = ActionContext("D:/workspace")

# 一键诊断
result = diagnose_workspace(ctx)
print(f"发现 {result['total']} 个问题（{result['errors']} 错误, {result['warnings']} 警告）")
print(f"{result['auto_fixable']} 个可自动修复")

for d in result["diagnostics"]:
    print(f"[{d['severity']}] {d['problem']}")
    print(f"       原因: {d['reason']}")
    if d.get("fix_plan"):
        print(f"       修复: {d['fix_plan']['description']}")
```

### Refactor（新增）

安全重构，基于依赖图自动更新所有引用：

```python
from refactor import rename_command, rename_interface, move_command
from actions import ActionContext

ctx = ActionContext("D:/workspace")
ctx.refresh()
snapshot = ctx.snapshot

# 重命名命令（自动更新 Dictionary/Catalog/NLS/Imakefile/Workbench）
result = rename_command(
    snapshot, module_name="TestMod.m",
    old_name="OldCmd", new_name="NewCmd"
)
print(result["preview"])  # 审查所有变更

# 移动命令到另一个模块
result = move_command(
    snapshot,
    source_module="TestMod.m",
    target_module="OtherMod.m",
    command_name="MyCmd"
)
```

---

## 🛠️ 命令行工具

### 1. 编译 (mkmk)

```bash
python skills/build.py [workspace_path] [options]
```

**示例**:
```bash
python skills/build.py                        # 编译当前目录
python skills/build.py D:\workspace\MyFw.edu  # 编译指定 Framework
python skills/build.py . -g                   # 全局编译
python skills/build.py . --timeout 1200       # 自定义超时

# 模块级编译（变更最小化，不影响其他工具）
python skills/build.py ./MyFw.edu/MyModule.m  # 只编译指定模块
```

**输出**（CLI 默认瘦身，不含原始日志；完整日志在 `output_log` 指向的 build.log）：
```json
{
  "status": "success",
  "message": "Build successful",
  "error_count": 0,
  "cascade_count": 0,
  "warning_count": 1,
  "codepage_warning_count": 3,
  "codepage_warning_files": ["src/Foo.cpp"],
  "duration": "2m 35s",
  "workspace": "D:\\workspace\\MyFw.edu",
  "output_tail": "...日志末尾片段...",
  "output_log": "D:\\workspace\\MyFw.edu\\...\\build.log"
}
```

字段口径：`error_count` 只计根因（连锁报错的缺失产物归 `cascade_count`）；`warning_count` 只含可行动警告（C4819 代码页噪音隔离在 `codepage_warning_*`，要消除就把对应源文件存成带 BOM 的 UTF-8）；需要原始 mkmk 全文用 `--full-output`。

### 2. Build Time 命名命令（27 个，AI 友好）

```python
from build import (
    # 编译 (7)
    incremental_build,   # mkmk -u -a      增量编译（-u 重置持久编译选项）
    full_build,          # mkmk -a         全量编译
    clean_build,         # mkmk -a -u      重置持久选项后重编（B28 无 -c，不删 win_b64）
    debug_build,         # mkmk -a -g      Debug编译
    dry_run_build,       # mkmk -a -nobuild 预览模式（B28 无 -n）
    build_with_threads,  # mkmk -a -j N    多线程编译
    mkmk_version,        # mkmkversion

    # Runtime View (2)
    create_runtime_view,            # mkCreateRuntimeView
    multi_create_runtime_view,      # mkMultiCreateRuntimeView

    # Workspace (4)
    workspace_info,          # mkwhereami + mkreadcpd
    workspace_where,         # mkwhereami
    workspace_config,        # mkreadcpd
    workspace_module_info,   # mkreadms

    # Framework (3)
    update_framework,    # MkUpToDateAFramework
    copy_framework,      # MkCopyFw
    remove_framework,    # MkRemoveAFramework / mkRmFw

    # 依赖 (4)
    dependency_analysis,  # mkmkdepend
    impact_analysis,      # mkmkimpact
    get_prerequisite,     # mkGetPreq
    print_prerequisite,   # mkPrintPreq

    # IdentityCard (1)
    create_identity_card,  # mkCreateIC

    # 文档 (3)
    generate_cpp_doc,    # mkmancpp
    generate_idl_doc,    # mkmanidl
    extract_methods,     # mkGetMethodsProto

    # 导出 (1)
    export_symbols,      # mkexportsymbols

    # 工具 (2)
    run_executable,      # mkrun
    register_vs,         # mkManageDevenvReg
)

# 使用示例
result = incremental_build(Path("D:/workspace"))
result = create_runtime_view(Path("D:/workspace"))
result = workspace_info(Path("D:/workspace"))
result = get_prerequisite(Path("D:/workspace"), target="MyModule.m")

# 通用接口：运行任意 Build Time 命令
from env import CAAEnvironment
env = CAAEnvironment(); env.load_config()
cmd_list, cmd_display = env.run_command("mkwhereami", "D:/workspace")
```

### 3. 运行 CATIA (CNEXT)

```bash
python skills/run.py [workspace] [options]
```

**重要**: `workspace` 是位置参数（不是 `--workspace` flag）。必须带上 workspace 路径才会走 `mkrun` 并挂载该工作区的 Runtime View（`CATDLLPath`/`CATDictionaryPath`/`CATMsgCatalogPath`）。不带路径会回退到 `CATSTART.exe -run CNEXT.exe`，这是裸机启动：任何自定义 CAA DLL 都不会加载，但仍会返回 `"status": "started"`。看 `runtime_view_mounted`，不要只看 `status`。禁止直接运行安装目录里的 `CATSTART.exe` / `CNEXT.exe`。宏和 batch 同样：带 workspace 走 `mkrun`，不带则是裸机。禁止手写 bat 去调 `mkrunM` / `setcatenv`，禁止 `mkrun -c` 接 `LOAD MODULE` 独立 exe（`FormFeatureProbe` 没有 `main`，必须由 `run.py <workspace> --macro` 在 CNEXT 进程内调用）。

**示例**:
```bash
python skills/run.py D:\workspace         # 启动 CATIA 并挂载该工作区 Runtime View（验证自定义工具时必须带 workspace）
python skills/run.py D:\workspace --wait  # 挂载后启动并等待 CATIA 退出
python skills/run.py --stop               # 停止所有 CATIA 进程（不启动）
python skills/run.py --dev D:\workspace   # 编译 + 挂载 Runtime View 启动，一步到位
```

不要复制不带 workspace 的 `python skills/run.py`。那是裸机回退：会打印 WARNING，CATIA 起来，自定义 CAA DLL 不加载。

**Python API**:
```python
from run import (
    start_catia_runtime,   # CNEXT
    run_catia_macro,       # CNEXT -macro
    run_catia_batch,       # CNEXT -batch（脚本批处理，入口 CATMain）
    run_caa_batch,         # CATBatch.exe（编译型 Batch，入口 batchmain）
    stop_catia,
    check_catia_running,
)

# 启动 CATIA
result = start_catia_runtime(workspace_path="D:/workspace")

# 运行宏（必须带 workspace，否则是裸机）
result = run_catia_macro("D:/scripts/my_macro.CATScript", workspace_path="D:/workspace")

# 检查是否运行（严禁在终端用 tasklist /FI，Git Bash 会破坏 / 开头的参数；统一用 Python API 或 cade run --status）
result = check_catia_running()

# 停止 CATIA
result = stop_catia()

# 指定环境启动
result = run_catia_with_env("CATIA_P3.V5-6R2018.B28", workspace_path="D:/workspace")

# Batch 模式（必须带 workspace）
result = run_catia_batch(workspace_path="D:/workspace")

# 编译型 CAA Batch（CATBatch.exe）—— 与上面的 run_catia_batch 不是同一机制
# 先预检（--dry-run 对等）：描述符、库、batchmain 导出、输入文件
result = run_caa_batch("D:/workspace/Param.xml", workspace_path="D:/workspace", dry_run=True)
```

> ⚠️ `run_catia_batch` 与 `run_caa_batch` **不可互换**。前者用 `CNEXT -batch -macro`
> 跑脚本、需 `CATMain`；后者用 `CATBatch.exe` 加载库、需 `batchmain` 和批描述符。
> 判据看 DLL 导出表。详见 [`knowledge/infrastructure/batch_infrastructure.md`](knowledge/infrastructure/batch_infrastructure.md)。

> 🚫 **CATBatch 不能做文档级操作**（B28 实测）。`run_caa_batch` 的预检和描述符解析都是好的，
> 库能加载、`batchmain` 能进入，但托管会话建不起来：`batchmain` 里调 `Create_Session` 后
> `Documents.Add("Part")` / `Documents.Open(...CATPart)` 一律返回 `0x80004005`。
> 对照实验证明安装、授权、Runtime View 都正常（同一份 Runtime View 下
> `mkrun -c "CNEXT -batch -macro ..."` 两种调用都成功），**差别在启动器本身**，
> 属 CATBatch/DASSAULT 层面限制，CADE 侧不修。
> 所以：`batchmain` 里做**纯计算 / 文件读写**没问题；
> 要打开或新建 CATIA 文档，请走 `run_catia_batch` / `run_catia_macro`（CNEXT 脚本路径，实测可用）。

> ℹ️ workspace 模式（mkrun 链路）下，宏/参数文件路径**不能含空格**：
> `mkrun` 把 `-c` 载荷按空格简单切分，裸路径、嵌套引号、反斜杠转义三种写法实测全部截断。
> CADE 对此 fail-fast，返回 `status: error` 并说明。`run_caa_batch` 不走 mkrun，不受此限。

### 3. 清理工作区

**输出**:

```bash
python skills/clean.py [workspace_path] [options]
```

**示例**:
```bash
python skills/clean.py                  # 清理当前目录
python skills/clean.py D:\workspace     # 清理指定工作区
python skills/clean.py . --deep         # 深度清理（包括缓存）
```

### 4. 工作区验证

```bash
python skills/workspace.py [workspace_path]
```

**输出**:
```json
{
  "status": "valid",
  "workspace": "D:\\workspace\\MyFw.edu",
  "has_identity_card": true,
  "modules": ["Module1.m", "Module2.m"]
}
```

### 5. Runtime View 管理

```bash
python skills/runtime_view.py [workspace_path]
```

**输出**:
```json
{
  "status": "valid",
  "runtime_view": "D:\\RuntimeView",
  "dll_count": 15,
  "missing_dlls": []
}
```

---

## 📊 测试验证

详细测试文档: [TEST_DOCUMENTATION.md](docs/TEST_DOCUMENTATION.md)

### 当前验证范围

> ✅ 已达到条件性生产就绪（详见本文件「🚧 生产就绪评估」章节）。但快速模式仍只执行安全的静态/模拟回归，不执行真实 Build、CNEXT 或 CATIA 生命周期，因此仍需每次生成代码后在真实工作区跑一次 Build 确认（非阻塞使用规程，不是待修复的缺陷）。

**Full Integration**: 49/49 通过
```bash
python tests/test_full_integration.py
```

**Full Regression quick**: 350/350 通过（0 quarantine）
```bash
python tests/test_full_regression.py --quick
```

**Master quick**: 执行 `SUITES` 减去 `SKIP_SLOW`（当前跳过 Int-1）；套件数以 `tests/test_master.py` 为准，不写死个数
```bash
python tests/test_master.py --quick
```

**测试分组**:
- ✅ 模块导入测试 (13/13)
- ✅ 元模型测试 (7/7)
- ✅ 变更集测试 (7/7)
- ✅ 模板生成器测试 (6/6)
- ✅ 工作区分析器测试 (4/4)
- ✅ 原子操作测试 (7/7)
- ✅ 环境与构建测试 (5/5)
- ✅ 场景集成测试 (L3-2, 6 scenarios)
- ✅ 需求分解器测试 (L1-2, 21/21)
- ✅ 代码验证器测试 (L0-5, 15/15)
- ✅ Token 状态测试 (L0-6, 29/29)
- ✅ SKILL YAML 测试 (L0-7, 17/17)

### 性能基准

| 操作 | 时间 | 对比 |
|------|------|------|
| 模板生成 | ~50ms | 比 RADE 快 100x |
| 工作区分析 | ~100ms | 即时反馈 |
| 预览变更 | ~20ms | 实时响应 |
| 应用变更 | ~100ms | 高效执行 |

### 测试报告

详细测试报告请查看阶段完成报告：
- 运行 `python tests/test_master.py --quick` 进行快速检查
- 运行 `python tests/test_master.py` 进行全系统检查

---

## 📁 文件结构

```text
.agents/skills/catia-caa-dev/
├── SKILL.md                          # 主技能文档（本文件）
├── CHANGELOG.md                      # 更新日志
├── capabilities.yaml                 # 意图→能力→binding 路由契约
├── .gitignore                        # Git 忽略文件
│
├── skills/                           # Python 模块
│   ├── intents/                      # Intent Layer (5 文件)
│   │   ├── commands.py               # 命令意图
│   │   ├── services.py               # 服务意图
│   │   ├── objects.py                # 对象意图
│   │   └── helpers.py                # 辅助函数
│   ├── actions.py                    # Development Engine
│   ├── diagnostics.py                # Diagnostics + FixPlan
│   ├── refactor.py                   # 安全重构
│   ├── generator.py                  # 代码生成器
│   ├── form_feature_developer.py     # Mode A 实体特征生成器 (MFF Phase 3)
│   ├── tool_object_developer.py      # Mode B 独立工具对象生成器 (MFF Phase 3)
│   ├── generator_common.py           # 三个生成器共用的模板读取 / C++ 标识符校验 / 字符串字面量转义（错误文案由调用方传入）
│   ├── mount_selector.py             # 统一挂载门面：partbody / part / package 三条显式路由
│   ├── package_mount_rules.py        # A/B/Host package 纯规则（catalog 校验等）
│   ├── package_host_generator.py     # Host 模块渲染（Addin/Create/Observe/Inspect/Modify/Delete/E evidence/NLS）与编译前完整性检查；tool_type=set|element 用模板内标记块区分
│   ├── package_orchestrator.py       # A/B 内存合并，可选渲染 Host；不写盘
│   ├── package_writer.py             # package 唯一写盘入口；拒绝写出 workspace 之外
│   ├── package_trace_common.py       # C2/C3 共用的 trace 解析与路径规范化（parse_trace / event_names / first_arg / normalise_path）
│   ├── package_c2_evidence.py        # C2 判定器（trace + observation → PASS/FAIL/NOT_EVALUATED）
│   ├── package_c2_driver.py          # C2 两阶段驱动（两次独立 run.py --macro）
│   ├── package_c3_evidence.py        # C3 判定器（输入 trace + record，输出八项独立 verdict）
│   ├── package_c3_driver.py          # C3 六阶段驱动（每阶段一次独立 run.py --macro）
│   ├── package_e5_driver.py          # Framework E5 总驱动：跑 C2/C3，写 11 份记录 + manifest，从生成记录读标志后评分
│   ├── form_feature_verifier.py      # 实体特征与工具对象运行时验证器 (MFF Phase 4)
│   ├── meta_model.py                 # Rich Domain Model (8 实体)
│   ├── analyzer.py                   # 工作区分析器
│   ├── changeset.py                  # Writer/变更集管理
│   ├── snapshot_invalidation.py      # 进程级写入 epoch：让本进程自己的写盘立即失效 ActionContext 快照（TTL 不得吞掉自己刚写的模块）
│   ├── backup.py                     # 回滚系统
│   ├── env.py                        # 环境管理
│   ├── parser.py                     # mkmk 输出解析
│   ├── utils.py                      # 日志和缓存
│   ├── build.py                      # Build Engine (35 命令)
│   ├── run.py                        # Runtime Engine (7 函数)
│   ├── clean.py                      # 清理管理
│   ├── workspace.py                  # 工作区验证
│   ├── runtime_view.py               # Runtime View 管理
│   ├── cade.py                       # CLI 入口 (21 命令)
│   ├── mcp_server.py                 # MCP Server (3 Mode, v3.0)
│   ├── kernel.py                     # Development Kernel (v3.0)
│   ├── lifecycle.yaml               # 能力生命周期（能不能用；防 Phantom）
│   ├── catalog.py                    # Knowledge Catalog Index (v3.0)
│   ├── api_registry.py               # API 白名单注册表（知识库驱动）
│   ├── header_map.py                # CAA header→module→framework 映射（缓存；位置: header_map.py <Name>；声明窗口: --show，禁止读安装路径）
│   ├── method_index.py             # 类型→方法存在性检查（继承链；CLI: python skills/method_index.py <Type> <Method...>）
│   ├── dic_index.py                # 随产品发布的 .dic 事实索引（接口↔实现组件；CLI: python skills/dic_index.py <Name>）
│   ├── late_type_resolver.py       # 需求实体 → 真实 CATIA 组件（late type）解析，无证据则拒绝生成（CLI: python skills/late_type_resolver.py <Name>）
│   ├── sample_data_index.py        # 随产品发布的样件索引（.CATPart/.CATProduct/.CATDrawing；CLI: python skills/sample_data_index.py）
│   ├── usecase_snippet.py          # 官方样例只读源码窗口（安装目录不在编辑器内；CLI: python skills/usecase_snippet.py）
│   ├── jev_judge.py                # Jev 判定层（路由/排序/措辞，非证据源；无 key 或网络失败自动降级）
│   ├── retrieval.py                 # 统一检索门面（七索引：catalog/registry/header_map/method_index/usecase/dic/sample_data）
│   ├── chain_explorer.py            # 官方例程时序调用链探索器（真实源码切片提取/隔离结晶）
│   ├── build_gate.py              # 编译前静态门禁（虚构 API 拦截；PASS/WARN/BLOCK/SKIP + JSONL 遥测；build.py --skip-gate 可绕过）
│   ├── ui_lint.py                    # UI 失效模式静态检查器（failure_patterns）
│   ├── requirements.py               # Requirements Clarifier + UI 4-axis clarifier (v3.0)
│   ├── verifier.py                   # Code Verifier — static + mkmk (v3.0)
│   ├── icon_provider.py              # Official-Only icons (CATIA BMP runtime ref), semantic resolver, 22px CATIA + HD PNG (v4.0)
│   ├── icon_studio.py                # Universal Icon Studio: 512 Master RGBA, 22 Normal + 32 Large 8-bit BMP (#C0C0C0 Palette[0]), one-click deploy
│   ├── maintenance_context.py        # 维护任务轻量上下文与构建证据持久化（P3-A）
│   ├── provenance_guard.py           # 变更来源审计（Provenance Guard；未登记变更入账阻断）
│   ├── workshop_application.py       # 开始菜单应用工作区生成器（Workshop Application, Schema 2.0, CATIWorkshop/CATIWorkbench）
│   ├── workshop_codegen.py           # Workshop 应用的 C++/资源文件体渲染（纯函数，返回 file_creations + guids，不写盘）
│   ├── repair.py                     # Repair Loop (v3.0)
│   ├── token_optimizer.py            # AI Token 优化器
│   ├── docgen.py                     # 文档生成器
│   ├── version_strategy.py           # 版本策略
│   ├── intent/                       # Intent Engine (P0 Planner)
│   │   ├── models.py                 # Intent / Plan 数据模型
│   │   ├── planner.py                # 意图→计划转换
│   │   ├── impact.py                 # 影响分析 (P1)
│   │   └── templates/                # Task Templates
│
├── templates/                        # 模板库（目录名全小写；契约见 templates/README.md）
│   ├── README.md                     # 类型→目录对照，禁止 PascalCase
│   ├── framework/                    # IdentityCard / .dico / Imakefile
│   ├── module/                       # Imakefile.mk + AddinClass（不是空目录）
│   ├── command/
│   ├── dialog/
│   ├── workbench/
│   ├── feature/
│   ├── form_feature/                 # Mode A 实体特征模板 (StartUp, Build, BuildShape, Algorithm)
│   ├── tool_object/                  # Mode B 独立工具模板 (StartUp, Navigate, CreateCmd)
│   ├── package_host/                 # A/B package 的 Host 模块模板 (Addin, CreateCmd, NLS)
│   └── ...                           # 另有根级 IInterface.* / Component.*
│
├── catalog/                           # 全局索引
│   └── index.yaml                    # 关键词→ID→文件映射
│
├── capabilities/                     # CAA 能力文档（当前 13 个 md；路由契约在根目录 capabilities.yaml）
│   ├── assembly-tree.md
│   ├── geometry-query.md
│   ├── feature-recognition.md
│   ├── parameter-system.md
│   ├── visualization.md
│   ├── selection.md
│   ├── document-export.md
│   ├── surface-operations.md
│   ├── annotation.md
│   ├── powercopy.md
│   ├── persistence.md
│   ├── undo-redo.md
│   └── update-mechanism.md
│
├── playbooks/                          # 方案层: 业务目标驱动
│   ├── pb_auto_color.md
│   └── pb_export_bom.md
│
├── knowledge/                         # CAA 知识库 (按 CAA 域组织)
│   ├── mecmod/                       # MecMod: Feature 模型、拓扑
│   ├── part/                         # Part Design: 圆角、孔、倒角
│   ├── product/                      # Assembly: 装配、约束
│   ├── ui/                           # GUI: Dialog、布局、事件、Toolbar
│   │   ├── dialog.md                 # Dialog 基础
│   │   ├── dialog_layout.md          # 布局模式 + GridConstraints
│   │   ├── dialog_patterns.md        # 控件模式 + 决策索引
│   │   ├── dialog_dataflow.md        # 数据流、持久化、NLS
│   │   ├── event_patterns.md         # 事件回调模式
│   │   ├── toolbar.md                # 工具栏/CommandHeader
│   │   ├── workbench_patterns.md     # Workbench/Addin
│   │   ├── layout_advanced.md        # 高级布局（列表-详情/动态/树/向导）
│   │   └── layout_anti_patterns.md   # 布局反模式/常见错误
│   ├── drawing/                    # Drawing: 视图、标注、BOM表
│   │   ├── drawing_basics.md
│   │   └── drawing_annotations.md
│   ├── surface/                    # GSD: 曲面、扫掠、展平
│   │   └── surface_basics.md
│   ├── fta/                        # FTA: 3D标注、公差
│   │   └── fta_basics.md
│   ├── frameworks/                  # Framework 导航 (148 个 CAADoc Framework)
│   │   └── infrastructure/               # 基础设施: Selection、CodeStyle、Memory
│   ├── philosophy/               # CAA 底层哲学 (v3.0, 6 篇)
│   │   ├── updates.md
│   │   ├── late_types.md
│   │   ├── reference_vs_instance.md
│   │   ├── com_lifecycle.md
│   │   ├── caterror.md
│   │   └── undo_redo.md
│   ├── failure_patterns/          # 失败模式 (v3.0, 3 篇)
│   │   ├── fp_imakefile_link.md
│   │   ├── fp_missing_include.md
│   │   └── fp_undeclared_class.md
│   └── infrastructure/               # 基础设施: Selection、CodeStyle、Memory、Batch
│       ├── batch_infrastructure.md   # CAA Batch: CATBatch / batchmain / 描述符
│
├── patterns/                          # 开发模式库 (Coarse + Block)
│   ├── analyzer/                     # 粗模式: 几何分析、规则检查
│   ├── ui/                           # 粗模式: 结果对话框、Master-Detail、Wizard
│   │   ├── result_dialog.md
│   │   ├── master_detail.md          # 列表-详情模式
│   │   ├── dynamic_form.md           # 动态表单模式
│   │   └── wizard.md                 # 多步骤向导模式
│   ├── drawing/                    # Drawing: 批量工程图
│   │   └── batch_drawing.md
│   ├── surface/                    # Surface: 曲面分析/展平
│   │   └── surface_analysis.md
│   ├── fta/                        # FTA: 自动3D标注
│   │   └── auto_annotate.md
│   ├── workflow/                     # 粗模式: 批量处理
│   └── blocks/                       # 积木: Visitor、Locator
│
├── examples/                          # 真实 CAA 项目示例
│   └── geometry/                     # fillet_checker 完整项目
│
├── docs/                             # 文档目录
│   ├── guides/                       # 使用指南
│   │   ├── AI_GUIDE.md
│   │   ├── ALGORITHM_RESEARCH_PROTOCOL.md
│   │   ├── GETTING_STARTED.md
│   │   ├── BUILD_RUN_TIME_USAGE_GUIDE.md
│   │   ├── DEPLOYMENT_GUIDE.md
│   │   ├── DICTIONARY_GUIDE.md
│   │   ├── TROUBLESHOOTING_FLOWCHART.md
│   │   └── FAQ.md
│   ├── architecture/                 # 架构契约（检索/ADR；不是方向图）
│   │   └── retrieval.md
│   ├── references/                   # 技术参考
│   │   ├── ARCHITECTURE.md
│   │   ├── CAA_REFERENCE.md
│   │   ├── CGM_REFERENCE.md
│   │   ├── COMMAND_QUICK_REFERENCE.md
│   │   ├── DIALOG_QUICK_REFERENCE.md
│   │   ├── QUICK_REFERENCE.md
│   │   ├── CHEAT_SHEET.md
│   │   └── QUICK_DECISION_TREE.md
│   ├── examples/                     # 示例代码
│   │   ├── EXAMPLE_COMMAND.md
│   │   ├── EXAMPLE_DIALOG.md
│   │   ├── EXAMPLE_EXTENSION.md
│   │   ├── EXAMPLE_MULTI_INTERFACE.md
│   │   ├── EXAMPLE_CALCULATOR.md
│   │   └── AI_WORKFLOW_EXAMPLES.md
│   └── README.md                     # 文档索引
│
├── tests/                            # 套件数以 test_master.py 的 SUITES 为准（磁盘 test_*.py 另有 runner，不等于套件数）
│   ├── test_master.py                # 主运行器 / SUITES 权威清单
│   └── README.md                     # 测试索引（勿把文件个数当套件数）
│
├── tools/                            # 辅助工具(与 skills/ 无关,不属于 Kernel 模块)
│   ├── build_caadoc_index.py         # CAADoc API 索引与核实
│   ├── build_usecase_index.py        # 官方样例存在性索引 builder
│   ├── check_capabilities.py         # capabilities.yaml 与实现双向对账
│   ├── verify_form_feature.py        # 实体特征与工具对象运行时深层验证 CLI (MFF Phase 4)
│   ├── check_code_reuse.py
│   ├── check_intent.py               # 受控资产变更的意图闸门（pre-commit/commit-msg）
│   ├── check_nls_conventions.py
│   ├── intent_hook_install.py        # 安装/卸载意图闸门 hook
│   ├── catia_detector.py
│   ├── prerequisites_manager.py
│   └── ...
│
└── config/                           # 配置文件
    ├── caa_env_config.txt
    ├── requirements.txt
```

---

## 📁 项目文档规范

每个 CADE 生成的 Framework 自动包含以下文档结构：

| 文件/目录 | 用途 | 规则 |
|----------|------|------|
| `README.md` | 项目入口 | 一句话定位 + 快速开始 + 模块表 |
| `ARCHITECTURE.md` | 架构说明 | 模块依赖图 + 接口/命令清单 |
| `CHANGELOG.md` | 版本记录 | 按 Added/Changed/Fixed 分类 |
| `docs/API/` | API 参考 | 接口文档、类图、调用示例 |
| `docs/Design/` | 设计说明 | 架构图、流程图、技术决策 |
| `docs/Images/` | 图片资源 | PNG 截图，不放源文件 |
| `examples/` | 测试数据 | 示例 CATPart/CATProduct，大文件用 LFS |

**原则**：
- 不放 Obsidian 知识库内容（TODO/Meeting/Knowledge）
- 文档面向开发者（clone 项目的人直接可读）
- 和 CAA 标准目录（IdentityCard/CNext/FunctionTests）互不冲突
- build/run/test 直接用 CADE CLI，不放脚本

---

## 🎓 最佳实践

### 0. 三不原则（最高优先级）

> **不重复造轮，不瞎猜，不跳过帮助**

| 规则 | 说明 |
|------|------|
| 🚫 **不重复造轮** | 有成熟模板直接用，不要手写 CAA 样板代码 |
| 🚫 **不瞎猜** | 遇到未知错误，第一时间查帮助文档，不要凭经验猜测 |
| 🚫 **不跳过帮助** | capabilities/ → playbooks/ → knowledge/ → patterns/ → examples/ → frameworks/ → CAADoc → docs/ 帮助文档 |

```python
# ❌ 错误：遇到编译错误直接猜原因
# "可能是少了某个 include"
# "试一下加个 CATBaseUnknown"

# ✅ 正确：先查帮助系统
# 1. 查 docs/FAQ.md、docs/guides/ 找已知解决方案
# 2. 查 knowledge/part/ 或 knowledge/infrastructure/ 获取正确 API
# 3. 查 patterns/workflow/ 看正确的流程
# 4. 查 examples/ 找真实示例代码
# 5. 用 cade diagnose 让引擎帮你找问题
# 6. 用 cade fix --apply 让引擎自动修复
```

### 1. 始终先查询
```python
# ❌ 错误：直接创建
create_command(ctx, name="MyCmd", module="TestModule.m")

# ✅ 正确：先查询可用的模块、接口、工作台
modules = list_modules(ctx)
interfaces = list_interfaces(ctx, module="TestModule.m")
workbenches = list_workbenches(ctx)
# 然后基于现有结构创建
create_command(ctx, name="MyCmd", module=modules[0]["name"])
```

### 2. 使用预览模式（仅适用于直接调用 `actions.py`；通过 `develop()` 则无需手动 apply）
```python
# 创建命令（自动返回预览）
result = create_command(ctx, name="MyCmd", module="TestModule.m")

# 检查预览
if result["status"] == "pending":
    preview = result["preview"]
    print(f"将创建 {len(preview['will_create'])} 个文件")
    print(f"将修改 {len(preview['will_modify'])} 个文件")

    # 确认后应用
    from changeset import ChangeSet
    cs = ChangeSet.from_dict(result["changeset"])
    cs.apply(workspace_root=ctx.workspace_root)

# 若使用 Kernel 的 develop()（MCP/CLI 推荐路径），上面的 apply 步骤已由
# Kernel 自动完成，无需手动处理：
# result = kernel.execute(KernelMode.DEVELOP, "create command MyCmd in TestModule.m")
# result["status"] == "ok"  # 文件已存在，已自动备份（result["apply_result"]["rollback_id"]）
```

### 3. 处理错误
```python
result = create_command(ctx, name="MyCmd", module="NonExistent.m")

if result["status"] == "error":
    print(f"错误: {result['message']}")
    # 输出: 错误: Module 'NonExistent.m' not found
```

### 4. 批量操作
```python
# 创建多个命令
commands = ["Cmd1", "Cmd2", "Cmd3"]
for cmd in commands:
    result = create_command(ctx, name=cmd, module="TestModule.m")
    if result["status"] == "pending":
        print(f"✓ {cmd} 准备就绪")
```

### 5. 级联删除
```python
# 删除命令会自动删除所有关联文件
result = delete_command(ctx, name="MyCmd", module="TestModule.m")

# 自动删除:
# - MyCmd.cpp, MyCmd.h
# - MyCommandHeader.cpp
# - Catalog 条目
# - NLS 资源
# - Icon 文件
```

---

## 🔍 故障排查

### 🔴 核心法则：遇到未知错误，先查帮助，不猜

```
未知错误发生
    ↓
① 查 capabilities/ → playbooks/     ← 能力入口 + 成熟方案
    ↓
② 查 docs/FAQ.md / docs/guides/     ← 先查帮助文档，找已知方案
    ↓
③ cade diagnose                     ← 让引擎帮你分析
    ↓
④ knowledge/ 查 API 参考             ← 查正确用法
    ↓
⑤ patterns/ 查架构模式               ← 查正确流程
    ↓
⑥ examples/ 查实战代码               ← 查真实案例
    ↓
⑦ knowledge/frameworks/ → CAADoc    ← Framework 导航定位 → 精准查官方文档
    ↓
⑧ cade fix --apply                  ← 让引擎自动修复

> ⚠️ **不要**跳过前两步直接写代码。docs/ 帮助文档和 knowledge/patterns/examples 里 90% 的问题已有答案。

### 🚨 症状速查表

| 症状 | 第一排查点 | 文档 |
|------|-----------|------|
| CNEXT 无工具栏按钮 | `MacDeclareHeader` 在 .cpp 中？ | `knowledge/ui/toolbar.md` |
| 编译成功但 DLL 未生成 | `build.py` false positive？ | `BestPractices.md → 编译输出完整性审计` |
| 输出含 `mkmk-ERROR` / `syst-ERROR` | 即使 mkmk 返回 0，也必须判 Build 失败 | `skills/parser.py` wrapper 解析规则 |
| mkmk 报 License 错误 | TCK 未注册？CATEnv 回退 | `BestPractices.md → TCK 回退策略` |
| 编译无 make 输出 | `mkGetPreq` 缺 `call` 前缀 | `BestPractices.md → mkGetPreq 静默退出` |
| CNEXT 找不到 addin | `CATDictionaryPath` 指向 Runtime View？ | `BestPractices.md → CNEXT 环境变量` |
| Runtime View 缺资源 | 编译后是否同步 dico/NLS/icons？ | `BestPractices.md → Runtime View 同步` |
| Dialog LNK2001 错误 | 误用 `CATImplementClass`？ | `knowledge/ui/dialog.md` |

### Build 结果判定

B28 的正式错误前缀是 `mkmk-ERROR`，构建系统错误使用 `syst-ERROR`；`make-ERROR` 仅作为历史兼容变体保留。parser 支持带或不带 `#`、带前导缩进的行首 wrapper，但不会把普通正文中的同名字符串误判为错误。

不能只依据 mkmk 进程返回码判定成功。Build 成功必须同时满足：

1. parser 的错误数为 0，且输出不含 `mkmk-ERROR`、`make-ERROR` 或 `syst-ERROR`；
2. 预期 DLL 存在且大小大于 0；
3. DLL 修改时间不早于本次 Build 开始时间，不能接受旧缓存产物。

### 常见问题

#### 1. "Module not found"
```python
# 问题：模块名称错误或不存在
result = create_command(ctx, name="MyCmd", module="WrongModule.m")

# 解决：先查询可用模块
modules = list_modules(ctx)
print([m["name"] for m in modules["modules"]])
```

#### 2. "Framework not found"
```python
# 问题：工作区路径错误
ctx = ActionContext("D:/wrong/path")

# 解决：使用正确的工作区根目录（包含 *.edu 目录）
ctx = ActionContext("D:/workspace")  # 包含 MyFramework.edu/
```

#### 3. 分析器返回空结果
```python
# 问题：传入的是 Framework 目录而不是工作区根目录
ctx = ActionContext("D:/workspace/MyFramework.edu")  # ❌ 错误

# 解决：使用工作区根目录
ctx = ActionContext("D:/workspace")  # ✅ 正确
```

---

## 📖 参考文档

### 核心文档
- **SKILL.md** (本文件) - 主技能文档
- **docs/references/ARCHITECTURE.md** - 架构设计
- **docs/references/ARCHITECTURE.md** - 系统架构
- **docs/KNOWLEDGE_SYSTEM_ARCHITECTURE.md** - 知识系统架构
- **docs/guides/AI_GUIDE.md** - AI 使用指南
- **docs/guides/ALGORITHM_RESEARCH_PROTOCOL.md** - 高级算法研发协议（问题建模 / 方案比较 / 反例分析 / 验证标准）
- **docs/guides/GETTING_STARTED.md** - 快速入门

### 参考指南
- **docs/references/CAA_REFERENCE.md** - CAA V5 API 参考
- **docs/references/COMMAND_QUICK_REFERENCE.md** - 命令快速参考
- **docs/references/DIALOG_QUICK_REFERENCE.md** - 对话框快速参考
- **docs/references/CHEAT_SHEET.md** - 速查表
- **docs/references/QUICK_DECISION_TREE.md** - 快速决策树

### 测试与验证
- 运行 `python tests/test_master.py --quick` 进行快速检查(20s)
- 运行 `python tests/test_master.py` 进行全系统检查(含 CATIA 启停)

### 示例
- **docs/examples/EXAMPLE_COMMAND.md** - 命令开发示例
- **docs/examples/EXAMPLE_DIALOG.md** - 对话框开发示例
- **docs/examples/EXAMPLE_EXTENSION.md** - 扩展开发示例
- **docs/examples/EXAMPLE_MULTI_INTERFACE.md** - 多接口示例
- **docs/examples/EXAMPLE_CALCULATOR.md** - 计算器示例
- **docs/examples/AI_WORKFLOW_EXAMPLES.md** - AI 工作流示例

---

## 🚧 生产就绪评估

### 当前判定：✅ 条件性生产就绪（Conditional GO）

核心 Kernel 缺陷（ChangeSet 失败零副作用、组合创建、merge 冲突阻断、Build 输出解析、Repair 当前输出诊断、DLL 新鲜度验证、Analyzer 去重、develop 模式自动应用、对话框命令 3 处根因）均已修复并通过实机验证（见下方 2026-07-17/07-19 修复记录）。知识库高风险区域（`knowledge/drawing/*`、`patterns/drawing/batch_drawing.md` 曾疑似含虚构 `CATIDrw*`/`CATIAnnBOM` API 体系）已于 2026-07-20 完成核实与重写，不再阻塞生产使用。

**结论**：可以在满足下方「部署前检查清单」的前提下投入生产使用。以下为已知的**非阻塞**残余风险，需在使用规程中显式规避，不需要在使用前修复：

- quick 模式不执行真实 Build、CNEXT 或 CATIA 生命周期（`test_build_and_run.py` 整套在 `test_master.py --quick` 下被跳过）；真实 Build 验证需要单独跑 Tier B（见下方「已验证范围」），**每次生成代码后仍需在自己的工作区跑一次真实 Build 确认**，这是使用规程而非工具缺陷。
- 模板全集和 CATIA 运行时验收证据仍只覆盖 `TTEST` 单一工作区的一个模块；新工作区/新模板组合首次使用时应加强人工审查。
- 知识库手写教学文档（`capabilities/` 13 个、`playbooks/` 15 个、`knowledge/` 各子目录、`patterns/` 目录）已全部完成虚构 API 校核并重写修正（详见下方「知识库可信度」及 [`KNOWLEDGE_AUDIT_STATUS.md`](KNOWLEDGE_AUDIT_STATUS.md)）。`frameworks/` 148 个文件为自动提取索引，具体方法签名仍以 `--query` 实时比对头文件为准。

### 部署前检查清单

- [ ] 已阅读并接受上方「非阻塞残余风险」的使用规程（尤其：生成代码后必须在真实工作区跑一次 Build）
- [ ] 已跑通 `python tests/test_master.py --quick`，确认本机 quick 模式通过（跳过 `SKIP_SLOW`，当前为 Int-1；套件数以 `SUITES` 为准）
- [ ] 已确认目标 CATIA 版本 ≥ R19（工具在 B28 上做过实机验证；跨版本首次使用建议先在测试工作区跑一次 `develop()`/`repair()` 全流程）
- [ ] 团队已知晓 `KNOWLEDGE_AUDIT_STATUS.md` 中的审计状态与核实方法论，涉及关键 API 时以 `--query` 核验为准
- [ ] 首次在新工作区使用时，先用小范围改动验证 ChangeSet 应用 + Build 闭环，再扩大到完整开发任务

**2026-07-17 修复**：`build.py` 的 `incremental_build()` / `clean_build()` / `debug_build()` / `build_with_threads()` 此前只传递修饰标志（如 `-u`、`-g`、`-j N`），未附带 mkmk 强制要求的目标选择器 `-a`，导致对任意真实工作区调用都会失败，报出误导性的"must be executed in a workspace containing, at least, one framework"错误（实际是缺少 `-a`，与许可证/环境无关）。已修复为始终包含 `-a`；`dry_run_build()` 改用 `-a -nobuild`（mkmk 无 `-n` 选项，会被拒绝为非法参数）。新增 `test_build_and_run.py` Part 4.5（Tier B，opt-in、不启停 CATIA）对 `D:/Vault/FSWorkspaces/TTEST` 执行真实 `incremental_build()`，验证 0 编译错误、DLL 新鲜度校验通过、DLL mtime 确实刷新。

**2026-07-17 修复（develop 模式自动应用）**：`kernel.py` 的 `_execute_develop_plan()` 以前仅把 `actions.py`/`intents/*` 返回的 `status="pending"` + 序列化 `changeset` 原样返回，从未调用 `ChangeSet.from_dict().apply()`。结果：通过文档推荐的 MCP/CLI `develop()` 路径发出的请求永远停在 "pending"，没有任何公开接口可以完成应用；后续的 Phase 2.5（extras）、Phase 3（静态验证）、Phase 3.5（IdentityCard）因文件不存在而静默无操作。已修复：`_execute_develop_plan()` 在拿到 `pending` + `changeset` 后，新方法 `_apply_changeset_dict()` 会立即 `ChangeSet.from_dict(...).apply(workspace_root=...)`，并将最终 `status` 改为 `"ok"`（失败则 `"error"`）。`ModePolicy` 中 `DEVELOP` 的 `auto_apply` 已从 `False` 改为 `True`（与 `REPAIR` 同模式：备份终断应用，可通过 `repair()` 回滚）。同时修复了 `mcp_server.py` 中 `develop` 工具的 `description`，明确说明“一次调用即完成，不要等待确认步骤”。回归：`test_kernel_edge_cases.py`（ModePolicy 断言）、`test_ui_scenario.py`（Section 3 不再手动 apply）已同步更新。

**2026-07-19 修复（对话框命令生成的 3 个根因 —— 生成的“打开对话框”命令实机不可用）**：在 `TTEST` 工作区手动实机验证 `--dialog` 命令时，发现按钮完全无响应或对话框打不开/关不掉。逐一定位到 `actions.py` 的 `create_command()`（`--dialog` 分支）里 3 处独立根因，均已修复并通过官方 CAADoc 样例（`CAADialogEngine.edu\CAADegGeoCommands.m\src\CAADegAnalysisNumericCmd.cpp`、`CAAApplicationFrame.edu\CAAAfrGeometryWshop.m\src\CAAAfrGeometryWks.cpp`）交叉核对，并在真实 CATIA（B28）里逐一点击验证：

1. **对话框父窗口为 NULL → 完全不可见**：`BuildGraph()` 原来用 `new XxxDlg(NULL)` 创建对话框。在 B28 下，无父窗口的顶层 `CATDlgDialog` 永远不会被窗口管理器映射（既不报错也不显示）。已修复为始终传入 `CATApplicationFrame::GetFrame()->GetMainWindow()` 作为父窗口。
2. **多个命令挂同一个工具栏时，只有最后一个按钮可点击**：`CreateToolbars()` 生成代码对每个命令都调用 `SetAccessChild(pToolbar, X)`——这个 API 是“设置唯一子节点”，每次调用都会**覆盖**前一个，不是追加。结果是同一工具栏里先注册的命令按钮全部失效（不可见/不可点）。已修复：第一个 Starter 用 `SetAccessChild`，之后每个新增的 Starter 改用 `SetAccessNext(prev, new)` 链接成单链表（与官方 `CAAAfrGeometryWks.cpp` 的写法一致）。
3. **对话框打开后点击“关闭”没有任何反应**：生成的 `AddTransition(pDlgState, NULL, IsOutputSetCondition(_pDlgAgent))` 这种“回到 NULL 结束态”写法，在对话框被关闭时框架实际调用的是 **`Cancel()`**，不是 `Desactivate()`（通过在 `Activate`/`Desactivate`/`Cancel` 里加日志实机追踪确认）。之前生成的代码只在 `Desactivate()` 里隐藏/销毁对话框，`Cancel()` 是空的，所以点击关闭没有效果。已修复为与官方样例一致的模式：`Desactivate()` 和 `Cancel()` 都只调用 `_pDialog->SetVisibility(CATDlgHide)`（隐藏，不销毁），真正的 `_pDialog->RequestDelayedDestruction()` 只放在析构函数里。**切勿在 `Cancel()`/`Desactivate()` 里直接 `delete _pDialog` 或调用非 delayed 的销毁——对话框可能仍在处理待发的通知，直接销毁会导致崩溃或悬空指针。**

这 3 处修复目前只覆盖生成器对 `--dialog` 分支的代码模板；已存在的旧生成代码（在本次修复之前创建的项目）需要手工按上述模式回填，生成器不会自动迁移历史文件。回归：`test_master.py --quick` 当时 39/39 通过（含修复前后各一次基线对比；当前套件数以 `SUITES` 为准，不要把 39 当活数字）。诊断脚本已归档到 `skills/debug_tools/`（`cade_enumwin.ps1`/`cade_findbtn.ps1` 等，用于从进程外部检查 CATIA 窗口/工具栏；详见该目录的 README）。

### 📚 知识库可信度（与上述 Kernel 开发流程无关的另一个维度）

`develop()`/`analyze()`/`repair()` 的代码生成质量还取决于它引用的 `capabilities/`/`knowledge/`/`patterns/`/`playbooks/` 手写文档里的 API 是否真实存在。这些文档历史上曾大量包含 AI 自己“看起来合理”但 CAADoc 里不存在的虚构 API（已修复 40+ 处）。**当前核实状态**：

- ✅ **完全已核实**：`capabilities/` 全部 13 个、`playbooks/` 全部 15 个（除 README）、`knowledge/` 与 `patterns/` 各子目录全部手写教学文档均已完成虚构 API 校核并纠正。
- ℹ️ **索引类数据**：`frameworks/` 148 个文件为 CAADoc 脚本自动提取的 API 索引数据，不作为手写教学代码，具体方法签名以 `--query` 实时核对头文件为准。
- 完整清单、核实方法论、维护指引见 **[`KNOWLEDGE_AUDIT_STATUS.md`](KNOWLEDGE_AUDIT_STATUS.md)**。

### 已验证范围

- **测试套件**: 以 `tests/test_master.py` 的 `SUITES` 为准；快速模式跳过 `SKIP_SLOW`（当前为 Int-1）。
- **Full Integration**: 49/49 通过。
- **Full Regression quick**: 350/350 通过，`QUARANTINE` 为空集。
- **真实 mkmk Build（Tier B，非 quick 模式）**: 对 `TTEST` 工作区执行 `incremental_build()`，0 error，DLL 校验通过且已刷新（`Int-1 Build & Run` 套件，约 33s）。
- **适用场景**: 静态分析、预览、受控生成、模拟回归，以及对已知测试工作区的真实增量 Build 验证；新生成的项目仍须人工审查并在自己的真实工作区跑一次 Build 确认。

### 使用限制

- 不应将 quick 测试结果解释为 CAA 项目可编译、可加载或可运行。
- 不应在未审查 ChangeSet 和生成代码的情况下用于生产项目。
- CLI、MCP 和 Python API 各有用途，不能笼统宣称 CLI 可替代所有脚本。

---

## 📞 支持

### 获取帮助

1. **查看文档** - docs/ 目录包含详细指南
2. **运行测试** - 验证环境配置是否正确
3. **查看示例** - EXAMPLE_*.md 文件提供实际用例
4. **故障排查** - TROUBLESHOOTING_FLOWCHART.md 提供诊断流程

### 版本信息

**当前版本**: 3.2.1
- **发布日期**: 2026-07-15
- **状态**: 活跃开发 / ✅ 条件性生产就绪（见上方「部署前检查清单」，2026-07-20）
- **Python 版本**: 3.7+
- **CATIA 版本**: V5 R19+

---

## 📜 许可证

该技能为内部开发工具，遵循项目许可证。

---

**最后更新**: 2026-08-28  
**维护者**: Kiro AI Agent  
**状态**: ✅ 活跃开发（已通过 P0-P2 安全审计）  
**测试**: 套件数以 `tests/test_master.py` 的 `SUITES` 为准
