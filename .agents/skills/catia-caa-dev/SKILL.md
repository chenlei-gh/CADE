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

为节省上下文 Token，本文件仅保留**强制规则、触发词、核心架构与路由契约**；详细 API、CLI、文件树、最佳实践、故障排查与生产评估已无损外置到 [`docs/references/SKILL_DETAILS.md`](docs/references/SKILL_DETAILS.md)。**不要默认通读外置文档**——按需只读对应章节：

| 任务 | 位置 |
|------|------|
| 核心优势、支持的功能清单 | `docs/references/SKILL_DETAILS.md` → `### 核心优势` / `### 支持的功能` |
| 快速开始（Intent / Actions 示例） | `docs/references/SKILL_DETAILS.md` → `## 🚀 快速开始` |
| 支持的模板类型 | `docs/references/SKILL_DETAILS.md` → `## 📚 支持的模板类型` |
| 三接口互补关系、五层知识体系、架构层次、10 条设计原则 | `docs/references/SKILL_DETAILS.md` → `### 互补关系` / `### 架构设计` |
| Python API 调用、参数、返回值 | `docs/references/SKILL_DETAILS.md` → `## 🔧 Python API` |
| 编译、构建、Build Time 命令、启动 CATIA | `docs/references/SKILL_DETAILS.md` → `## 🛠️ 命令行工具` |
| 运行测试、测试体系与基准 | `docs/references/SKILL_DETAILS.md` → `## 📊 测试验证` |
| 文件/目录用途（完整文件树） | `docs/references/SKILL_DETAILS.md` → `## 📁 文件结构` |
| 文档存放与命名规范 | `docs/references/SKILL_DETAILS.md` → `## 📁 项目文档规范` |
| 最佳实践与代码对比 | `docs/references/SKILL_DETAILS.md` → `## 🎓 最佳实践（续）` |
| 报错、异常、构建失败排查 | `docs/references/SKILL_DETAILS.md` → `## 🔍 故障排查`（配合 `docs/FAQ.md`） |
| 生产就绪评估、使用限制 | `docs/references/SKILL_DETAILS.md` → `## 🚧 生产就绪评估` |
| 版本历史、变更记录 | `CHANGELOG.md` |

**规则：**
1. 每次激活本 Skill 时遵循上方 `⛔ 强制工作流` 与下方 `AI 的提示`、`Agent Shell 调用契约`、`检索规则`、`生产变更契约`。
2. 专项细节按上表定位到 `docs/references/SKILL_DETAILS.md` 的对应章节，用 grep 或定向读取，不要顺序通读。
3. 本文件与 `docs/references/SKILL_DETAILS.md` 共同作为仓库结构与能力导出注册表（被 `test_cross_reference.py`、`test_deep_audit.py`、`check_capabilities.py` 对账）。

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
| 🚀 **启停与检查 CATIA：零探索、严禁裸跑 tasklist** | **查状态**：调 `analyze(request="查看CATIA运行状态")` 或 `from run import check_catia_running` 或 CLI `cade run --status`（`analyze()` 严格只读探测状态，永不启动 CATIA）。**严禁**在 shell/Git Bash 裸跑 `tasklist /FI ...`（Git Bash 会把 `/` 开头的参数强转为路径如 `C:/Program Files/Git/FI` 引发无效参数崩溃）。**启动查看**：用户说"打开CATIA"、"启动CATIA"、"查看CATIA"时，调用 `develop()`（且 `preview=True` 仅返回 `pending_execution`、零进程副作用，正式启动需 `preview=False`），挂载工作区 Runtime View；**严禁**在源码中翻找启动函数，**严禁**裸跑 `CNEXT.exe`（不挂 Runtime View 无法加载自定义 CAA DLL）。 |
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


> 核心优势、支持的功能、快速开始与模板类型详见 [`docs/references/SKILL_DETAILS.md`](docs/references/SKILL_DETAILS.md)。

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


> 互补关系、架构层次、10 条设计原则、完整 Python API 与 CLI 文档详见 [`docs/references/SKILL_DETAILS.md`](docs/references/SKILL_DETAILS.md)。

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


> 其余最佳实践（先查询 / 预览模式 / 错误处理 / 批量 / 级联删除）及故障排查详见 [`docs/references/SKILL_DETAILS.md`](docs/references/SKILL_DETAILS.md)。

---

## 📖 参考文档

### 核心文档
- **SKILL.md** (本文件) - 主技能文档（强制规则、触发词、核心路由）
- **docs/references/SKILL_DETAILS.md** - 完整细节参考（API、CLI、文件树、最佳实践、故障排查、生产评估）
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
