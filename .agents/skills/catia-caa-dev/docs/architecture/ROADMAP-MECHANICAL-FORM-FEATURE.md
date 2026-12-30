# ROADMAP: CATIA CAA Mechanical Form Feature 原生实体特征开发与树挂载能力建设路线图

> **文档状态**：工程实现与 CADE 内部测试已通过；**真实 CATIA R28 (`CNEXT`) E5 闭环已在 `CAADateStampSolidPrototype.edu` 上跑通**（A 类 T1~T9、B 类 B1~B2、共存 C1~C3，`verify_form_feature.py --mode both` 返回 `"ok": true`）
> **适用范围**：CADE (`catia-caa-dev` Skill) / CATIA V5 R28 (B28)
> **参考原型**：`D:\Vault\FSWorkspaces\CAADateStampSolidPrototype.edu`
> **最后更新**：2026-12-04（E5 实机验收回写）
>
> **双模式定位**：本路线图覆盖两种**互不替代**的原生树挂载能力。
> **A 类**＝PartBody 内的原生实体特征（Mechanical Form Feature，参与实体历史链）；
> **B 类**＝Part 根节点下的独立工具对象（MechanicalSet/MechanicalElement，持久化但不产拓扑）。
> 二者共存于同一 CATPart，由 CADE 统一管理，**禁止用 A 类方案硬套 B 类工具**。

---

## 1. 目标与定位

本路线图用于指导 CADE 从“辅助 CAA 骨架代码生成 Agent”升级为具备端到端工程能力的 **Mechanical Form Feature（原生实体特征）开发与验证 Agent**。

核心目标不是仅在 Specification Tree 上插入普通节点，而是使 CADE 能够严格依据本机 CATIA R28 头文件（E1）与官方示例（E2），完成**两种类型**的自定义工具对象开发，覆盖：
1. 接口证据审计与知识模型构建；
2. StartUp 定义（`.osm` -> `.CATfct`）、算法解耦、局部几何（`BuildShape`）、实体布尔（`Build`）、特征属性（`CATIShapeFeatureProperties`）与树挂载调用（`CATIPrtProceduralView`）生成；
3. B28 编译、`CATfct` 编译与 Runtime View 同步闭环；
4. 基于 **C++ Probe + Automation/Batch 混合驱动**的 CATIA 运行时深层验收（A 类 T1~T9、B 类 B1~B2 与共存 C1~C3）。

### 1.1 A/B 双模式能力边界

| 能力 | A 类（PartBody 内特征） | B 类（Part 根节点工具对象） |
|---|---|---|
| 模型树显示 | 是（PartBody 内部，指定位置） | 是（Part 根节点下） |
| 保存到 CATPart | 是 | 是 |
| 自定义名称和图标 | 是 | 是 |
| 参数持久化 | 是 | 是 |
| 参与 PartBody 实体历史链 | **按需实现**（`BuildShape`/`Build`） | **否** |
| 参与实体拓扑运算 | 按需实现 | 否 |
| 独立工具配置与运行记录 | 可选 | 是 |
| StartUp 基类 | `MechanicalFormFeature` | `MechanicalSet` 或 `MechanicalElement` |
| 关键接口 | `CATIBuildShape`、`CATIBuild`、`CATIShapeFeatureProperties`、`CATIPrtProceduralView` | `CATIDescendants`、`CATINavigateObject`、`CATI3DGeoVisu`（可选）、`CATIParmPublisher` |
| 挂载方式 | `CATOsmSUHandler::Instanciate` + `InsertInProceduralView` | `CATOsmSUHandler::Instanciate` + 父节点 `CATIDescendants::Append` |

设计铁律：**不允许将所有工具强行设计成 `MechanicalFormFeature`**。没有几何产出的工具走 A 类会得到一个空壳特征，更新时必然报错。

---

## 2. 现有能力基线与缺口摘要

经源码级审计与二次核实，当前 CADE 能力矩阵如下：

### 2.1 可直接复用的基础设施
| 模块 | 复用职责 | 已验证事实 |
|---|---|---|
| `skills/header_map.py` | 检索 R28 头文件位置及声明窗口 | 实测查到 `CATIBuildShape`、`CATIShapeFeatureBody`、`CATCreateDynBoolean` 等真实位置与签名 |
| `skills/usecase_snippet.py` | 读取官方 `CAADoc` 示例源码 | 实测读到 `CAAPriEBuild`、`CAAPriEBuildShape`、`CAAPriUserPad` 完整源码 |
| `skills/method_index.py` / `dic_index.py` | 方法归属与字典索引校验 | 支撑静态 API 核实 |
| `skills/analyzer.py` / `build_gate.py` | 工作区结构识别与静态防捏造门禁 | 拦截虚构 API |
| `skills/build.py` / `parser.py` | 驱动 `mkmk` 编译并分离根因/级联报错 | 已适配 Windows GBK/UTF-8 解码 |
| `skills/run.py` | 挂载 Runtime View 启停 CNEXT、运行宏与 Batch | 可作为运行时执行载体 |
| `tools/check_capabilities.py` | 五点契约审计（file/entry/test/doc/runtime） | 防止产生幽灵能力 |

### 2.2 关键缺失与断点清单
| 缺口编号 | 缺失能力 / 断点 | 影响 |
|---|---|---|
| **GAP-01** | 缺少 Mechanical Form Feature 领域知识库 | 无系统化的 StartUp / BuildShape / Build / 历史链规范 |
| **GAP-02** | `templates/feature/` 已熔断（`create_feature` 状态为 `unavailable`） | 无法生成有效的实体特征代码（旧模板调用了不存在的 `SetResult`） |
| **GAP-03** | 缺少首特征 / 后续特征双分支构建范式 | 无法区分处理首特征（`CreateBody+AddDomain`）与后续特征（`CATCreateDynBoolean`） |
| **GAP-04** | `build.py` 缺少 `.osm -> .CATfct` 转换及 `.CATfct` 同步 | 即使生成了 `.osm`，`win_b64/resources/graphic/` 下也无 `.CATfct`，实例化必败 |
| **GAP-05** | 早期官方 `Imakefile.mk` 存在 B28 库名漂移 | 直接抄写 `CAAPriBuildUserPad` 的 `MecModItf` / `CATMmiUUID` 会因 B28 无此库而链接失败 |
| **GAP-06** | 缺少原生模型树挂载与 T1~T9 运行时验证套件 | 仅靠 `CATScript` 宏无法检查 `ResultIN/OUT`、`CATBody` 与 `Build` 调度 |
| **GAP-07** | 缺少 E1~E5 证据等级结构化输出机制 | 无法严格区分“头文件证实”、“编译通过”与“运行时历史链通过” |
| **GAP-08** | **完全缺少 B 类（Part 根节点工具对象）能力** | 无 `MechanicalSet` / `MechanicalElement` 派生、无 `CATIDescendants::Append` 挂载、无 `CATINavigateObject` 树展示；现有路线图甚至将“非挂在 Part 根下”当作验收正面要求 |
| **GAP-09** | 缺少 A/B 双模式统一抽象与共存验证 | 无法保证两类对象同处一份 CATPart 时互不干扰，也无法根据工具性质自动选型 |

---

## 3. 不可违背的技术契约（B28 核实铁律）

后续所有知识文档、代码模板、生成器与验证器必须严格遵守以下经本机 B28 头文件及 `CAAPartInterfaces.edu` 实测核实的事实：

### 3.1 核心接口职责与 `@CAA2Usage` 边界
| 接口名 | B28 头文件框架 | `@CAA2Usage` | 正确角色与用法 | 禁止行为 |
|---|---|---|---|---|
| `CATIBuildShape` | `MecModInterfaces` | **U5（必须实现）** | 仅构建局部拓扑体 **Topo C**；签名为 `virtual int BuildShape() = 0;`（`1`=成功，`0`=失败）；`StoreProcReport` 时 `BoolOper=0` | 禁止按 `HRESULT` 处理返回值；禁止在其中访问前序实体做布尔 |
| `CATIBuild` | `ObjectSpecsLegacy` | **U5（必须实现）** | 调度 `BuildShape()` 获取 Topo C，结合 `ResultIN` 执行首特征直建或后续特征布尔，产出 **Topo B**；`StoreProcReport` 时 `BoolOper=1` | 禁止把 Topo A、Topo B、Topo C 混成一个 `CATBody` |
| `CATIShapeFeatureProperties` | `MecModInterfaces` | **U4（继承适配器）** | 继承 `CATMmrShapeFeaturePropertiesAdapter`（`MechanicalModeler`），定义实体特征属性与极性 | 禁止裸写接口全方法而忽略适配器 |
| `CATIPrtProceduralView` | `MecModInterfaces` | **U3（仅调用）** | 由父 StartUp `MechanicalFormFeature` 内置提供；在命令/工厂创建实例后调用 `InsertInProceduralView(NULL_var)` 挂载进 PartBody | **禁止在特征类 DataExtension 中实现或 `.dico` 登记此接口**；禁止与 GSD `CATIGSMProceduralView` 混淆 |
| `CATIShapeFeatureBody` | `MecModInterfaces` | **U3（仅调用）** | 在 `Build()` 中调用 `GetBodyIN("CATBody")`、`GetShape("CATBody")`、`GetResultOUT()`、`GetBodyINAttributes()` | **禁止在特征类中重新实现此接口** |
| `CATIMfProcReport` | `MecModInterfaces` | **U3（仅调用）** | 调用 `CreateProcReport`、`GetCGMJournalList`、`StoreProcReport`、`DeleteProcReport` | **禁止在特征类中重新实现此接口** |
| `CATCreateDynBoolean` | `TopologicalOperators` (`CATDynBoolean.h`) | 全局工厂函数 | 创建动态布尔算子，对前序 `Topo A` 与局部 `Topo C` 执行 `CATBoolUnion`/`Cut`/`Intersect` | 禁止虚构 `CATTopBooleanOperator.h` |

### 3.2 首特征与后续特征双分支契约
* **判定依据**：通过 `CATIShapeFeatureBody::GetBodyIN("CATBody")` 获取前序输入列表；若 `spCATBodyOnResultIn == NULL_var`，则为 PartBody 内**首个实体特征**，否则为**后续实体特征**。
* **首特征分支**：`piGeomFactory->CreateBody()` -> 遍历 `spCATBodyOnThis` 的所有 `CATDomain`（`GetNbDomains` / `GetDomain`）并 `AddDomain` -> `StoreProcReport(pResultBody, Copy, 1)`。
* **后续特征分支**：`CATCreateDynBoolean(piGeomFactory, &TopData, operType, spCATBodyOnResultIn, spCATBodyOnThis)` -> `Run()` -> `GetResult()` -> `StoreProcReport(pResultBody, Copy, 1)`。
* **异常保护**：必须使用 `CATTry` / `CATCatch` 捕获 `CATMfErrUpdate` 并清理 `ProcReport` 与几何对象，防止更新出错时崩溃或脏数据残留。

### 3.3 B28 真实链接库（`LINK_WITH`）约束
* 必须以本机 `B28/win_b64/code/lib` **实际存在的 `.lib` 文件**为准，逐条用文件存在性验证，禁止根据示例或记忆推断。
* **A 类实测存在**：`CATMecModInterfaces`、`CATMechanicalModeler`、`MechanicalModelerUUID`、`CATMecModUseItf`、`CATObjectSpecsModeler`、`ObjectSpecsModelerUUID`、`CATTopologicalOperators`、`CATTopologicalObjects`、`CATGeometricObjects`、`CATGMModelInterfaces`、`CATGMOperatorsInterfaces`、`CATMathematics`。
* **B 类额外需要**：`CATMecModExtendItf`、`CATObjectModelerNavigator`、`CATGraphicProperties`。
* **⚠️ 本机实测不存在（禁用）**：`MecModItf`、`CATCGMGeoMath`、`CATNewTopologicalObjects`（只有 `NewTopologicalObjectsUUID.lib`）、`JS0CTYP`、`JS0DSPA`、`ObjectModeler`、`SpecsModeler`。
  > 旧版本路线图曾把 `CATNewTopologicalObjects` 列为「存在」、`CATMmiUUID` 列为「废弃」，**两者均已推翻**：`CATNewTopologicalObjects.lib` 不存在；`CATMmiUUID.lib` 存在（类型库，通常无需显式链接）。
* 完整实测表、最小 `LINK_WITH` 片段、旧示例对照表详见 `knowledge/infrastructure/b28_link_with.md`。

### 3.4 B 类（Part 根节点工具对象）技术契约（B28 核实）

B 类**不是**「把 A 类特征塞到 Part 下」——它在 CATIA 内部是另一套对象模型。

**两个可选基类（E1，均在 `MechMod.feat`）**：

| StartUp | 继承自 | 用途 | 能否直接实例化 |
|---|---|---|---|
| `MechanicalSet` | `MechanicalRoot` | 容器型工具（设置、配置、报告集合），聚合多个子工具 | **否**，必须派生 |
| `MechanicalElement` | `MechanicalFeature` | 单个非几何工具对象（分析结果、检查记录） | **否**，必须派生 |

**聚合位置规则（E2，`CAAMmrMechanicalSet.htm` / `CAAMmrMechanicalElement.htm`）**：
* `MechanicalSet` 派生实例 **只能**聚合在 `MechanicalPart` 下或另一个 `MechanicalSet` 下。
* `MechanicalElement` 派生实例可聚合在 `MechanicalPart`、`HybridBody`、几何集或 `MechanicalSet` 下。
* 两者均**不参与** PartBody 实体历史链，**不需要**实现 `CATIBuildShape` / `CATIBuild` / `CATIShapeFeatureProperties`。

**挂载与持久化方式（E2，`CAAMmrMultiMeasureAndMeasureSet` 官方示例）**：
```cpp
// 1) 实例化（与 A 类相同的 SUHandler，差别只在 StartUp 基类）
CATOsmSUHandler suHandler("CAAMmrMeasureSet", "<ClientId>", "<Catalog>.CATfct");
CATISpecObject_var spInstance = NULL_var;
HRESULT rc = suHandler.Instanciate(spInstance, piContainer /* = CATPrtCont */);

// 2) 聚合到 Part 根节点（这是 B 类的树挂载，不是 InsertInProceduralView）
CATIDescendants_var hPartDescendants(spPart);
hPartDescendants->Append(spInstance);

// 3) 失败时必须释放，否则泄漏
if (FAILED(rc)) LifeCycleObject_var(spInstance)->remove();
```

**B 类**必须**自行实现的行为**：
| 需求 | 接口 | 说明 |
|---|---|---|
| 树节点展开 | `CATINavigateObject` | 不实现则不显示子节点 |
| 参数在 f(x) 中可见 | `CATIParmPublisher` + `CATIDescendants::Append` | 聚合参数才可见 |
| 3D 显示（可选） | `CATI3DGeoVisu` / `CATIVisProperties` | 默认**无**可视化，隐藏/显示命令默认被禁用 |
| 右键菜单（可选） | `CATIContextualSubMenu` | 有默认实现 |
| 替换（可选） | `CATIReplace` | 必须自行实现 |

**绝对禁止**：
* 在 B 类上实现 `CATIBuildShape` / `CATIBuild`（会导致更新时找不到几何而报错）。
* 用 `InsertInProceduralView` 挂载 B 类（那是 A 类的 PartBody 插入机制，对 B 类无意义）。
* 用 `GetFather()` 非空作为 B 类挂载成功的证据（必须用 `CATIDescendants::GetDirectChildren` 在目标父节点下查证）。

### 3.5 证据等级与运行时验收标准
* **证据等级（E1~E5）**：
  * `E1`：CATIA R28 本机头文件直接证明
  * `E2`：CATIA R28 官方示例源码 / 官方技术文档直接证明
  * `E3`：目标模块实际编译与 Runtime View 同步通过
  * `E4`：CATIA R28 运行时与 C++ Probe 验证通过
  * `E5`：完整业务场景与模型持久化回归通过
* **A 类原生特征挂载 9 项验收测试（T1~T9）**：
  * `T1`：Specification Tree 节点显示正确
  * `T2`：节点属于**指定 PartBody**（而非挂在 Part 根下、亦非挂在错误 Body）
  * `T3`：Feature 输入输出关系正确（`ResultIN` / `ResultOUT` / `BodyIN` / `BodyOUT`）
  * `T4`：`BuildShape()` 与 `Build()` 被 CATIA Update 正常调度执行
  * `T5`：生成真实有效的 CATIA 拓扑实体（`CATBody` 面/边统计符合预期）
  * `T6`：前后特征历史关系（Previous / Next）正确
  * `T7`：参数修改后执行 Update 能够正确重算拓扑结果
  * `T8`：保存 `.CATPart`、关闭会话、重新打开后，特征、参数、拓扑与历史链完整恢复
  * `T9`：后续原生 CATIA 特征（如 EdgeFillet / Hole）能够引用该自定义特征的面/边并成功更新
* **B 类工具对象挂载测试（B1~B2）**：
  * `B1`：工具对象显示在 **Part 根节点下**（用 `CATIDescendants::GetDirectChildren` 在 Part 下查证，不以 `GetFather()` 非空为凭）
  * `B2`：对象能够**独立持久化**（保存 → 关闭 → 重开，对象、类型、参数、聚合关系均恢复）
* **A/B 共存测试（C1~C3）**：
  * `C1`：同一 CATPart 中 A 类与 B 类对象**同时存在**且互不干扰
  * `C2`：保存、关闭、重新打开后 **A 与 B 均完整恢复**
  * `C3`：两类对象的**选择、识别（类型判定）、修改、删除**均正常
* **证据等级与验收项不可互相替代**：
  * 「树节点显示」不能替代「实体构建成功」（T1 ≠ T5）。
  * 「A 类测试通过」不能替代「B 类测试通过」，反之亦然。
  * 「编译通过」（E3）不能提升为「运行时通过」（E4）。

---

## 4. 目标架构设计（三层协作 + Kernel 集成）

保持 CADE 对外 `Kernel` 三模式（`analyze` / `develop` / `repair`）与 `mcp_server.py` 入口稳定，在内部构建 **三层协作专业体系**：

```mermaid
flowchart TD
    User[开发请求 / 验证指令] --> Kernel[CADE Kernel 统一调度层]
    Kernel -->|analyze 模式| L1[第一层: CAA Knowledge Agent]
    Kernel -->|develop 模式| L2[第二层: CAA Feature Developer]
    Kernel -->|repair / verify 模式| L3[第三层: CAA Verification Agent]

    L1 -->|输出: 接口签名与拓扑证据清单 E1/E2| L2
    L2 -->|输出: 解耦算法 + 特征代码 + OSM/DICO| Build[build.py + CATfct 编译/同步]
    Build -->|E3 编译与 RV 产物| L3
    L3 -->|C++ Probe + Automation/Batch| Report[T1-T9 与 E1-E5 证据报告]
```

### 目标架构补充：双模式对象层

```mermaid
flowchart LR
    Kernel[CADE Kernel 统一调度层] --> Selector{工具性质选型}
    Selector -->|有几何产出/需被引用| A[A 类对象层<br/>MechanicalFormFeature]
    Selector -->|无几何产出/分析配置记录| B[B 类对象层<br/>MechanicalSet / MechanicalElement]

    A --> A1[BuildShape → Topo C]
    A --> A2[Build → Topo B]
    A --> A3[InsertInProceduralView<br/>挂入 PartBody]

    B --> B1[CATIDescendants::Append<br/>挂入 Part 根节点]
    B --> B2[CATINavigateObject<br/>树节点展示]
    B --> B3[CATIParmPublisher<br/>参数可见]
```

三层专业体系（Knowledge / Developer / Verification）对 A、B 两类**同等适用**：
* **Knowledge 层**：A 类知识 + B 类知识（`CAAMmrMechanicalSet.htm` / `CAAMmrMechanicalElement.htm`）。
* **Developer 层**：`develop_form_feature`（A）与 `develop_tool_object`（B）共用选型门面。
* **Verification 层**：A 类跑 T1~T9，B 类跑 B1~B2，两者共同跑 C1~C3。

### 各层与 CADE 契约的映射关系
1. **第一层（CAA Knowledge Agent）**：增强 `retrieval` 与 `knowledge/mecmod/`，沉淀 **A 类**（Mechanical Form Feature）与 **B 类**（MechanicalSet/MechanicalElement）专项知识卡片，以及 B28 实库校验规则。
2. **第二层（CAA Feature Developer）**：新增 `skills/form_feature_developer.py`（A 类）与 `skills/tool_object_developer.py`（B 类），上层由一个**统一选型门面**（`mount_mode: "partbody" | "part"`）调度；生成算法层（纯几何逻辑）+ 特征层 + 创建命令 + `.osm` + `.dico`。不破坏旧 `create_feature` 熔断契约，待全量验证通过后通过新能力 `develop_form_feature` / `develop_tool_object` 上线。
3. **第三层（CAA Verification Agent）**：新增 `skills/form_feature_verifier.py`（或 `tools/verify_form_feature.py`），结合自动生成的 **C++ Probe 诊断命令/Batch** 与 **CNEXT 自动化脚本**，执行 A 类 T1~T9、B 类 B1~B2、共存 C1~C3 逐项检查并生成带 E1~E5 等级的结构化报告。

---

## 5. 分阶段实施路线图

### Phase 1：官方证据固化与知识体系建立（CAA Knowledge Agent）
**目标**：建立可追溯至 B28 真实头文件（E1）与 `CAAPartInterfaces.edu`（E2）的权威知识基准。

* [x] **MFF-1.1**：创建 `knowledge/mecmod/mechanical_form_feature.md`，系统阐述 StartUp、PartBody、ShapeFeatureBody、Topo A/B/C、U3/U4/U5 接口职责边界与常见误区（禁止 GSD `CATIGSMProceduralView` 混用、禁止 `GetFather()` 伪验证）。✅ 已完成
* [x] **MFF-1.2**：创建 `knowledge/mecmod/form_feature_build_guide.md`，基于 `CAAPriEBuild.cpp` 和 `CAAPriEBuildShape.cpp` 拆解 `BuildShape()`（返回 `int`、`BoolOper=0`）与 `Build()`（首特征 `CreateBody+AddDomain` vs 后续特征 `CATCreateDynBoolean`、`BoolOper=1`、`CATTry/CATCatch` 异常处理）。✅ 已完成
* [x] **MFF-1.3**：创建 `knowledge/mecmod/osm_catalog_and_insertion.md`，记录 `.osm` 语法（继承 `MechanicalFormFeature#12@MechMod.feat`）、`CATfctEditorAssistant` 转换机制、`CATOsmSUHandler` 实例化，以及 `CATIPrtProceduralView::InsertInProceduralView` 在命令层的树挂载规范。✅ 已完成
* [x] **MFF-1.4**：创建 `knowledge/infrastructure/b28_link_with.md`，建立 B28 `win_b64/code/lib` 真实 `.lib` 实测校验表（含 A/B 两类最小 `LINK_WITH` 片段），消除旧版 `CAADoc` 库名误导。✅ 已完成
* [x] **MFF-1.5**：创建 `knowledge/mecmod/mechanical_set_and_element.md`（**B 类知识基准**），基于 B28 头文件（`CATIDescendants`、`CATINavigateObject`、`CATIMmiMechanicalSet`）与官方技术文档（`CAAMmrMechanicalSet.htm`、`CAAMmrMechanicalElement.htm`）、官方示例（`CAAMmrMultiMeasureAndMeasureSet`），阐述 `MechanicalSet` / `MechanicalElement` 派生、聚合位置规则、`CATIDescendants::Append` 挂载、树展示与持久化，并明确禁止项。

**Phase 1 验收标准**：
* 所有写入知识文档的接口、方法签名、枚举与 `.lib` 名均通过 `header_map.py`、`method_index.py` 及 `win_b64/code/lib` 核实，100% 标注 E1/E2 证据来源，无任何虚构或猜测项。
* A 类与 B 类知识文档均落盘，且 B 类文档必须回答：**为什么 B 类不能实现 `CATIBuildShape`/`CATIBuild`**。

---

### Phase 2：编译与 Runtime View 管道补齐（基础设施修复）
**目标**：打通 `.osm` -> `.CATfct` 编译转换及 Runtime View 同步闭环，消除 GAP-04。

* [x] **MFF-2.1**：调研并验证本机 `B28/win_b64/code/bin/CATfctEditorAssistant.exe` 在命令行批处理下将 `.osm` 更新/编译为 `.CATfct` 的非交互调用参数与环境要求。✅ 已完成
  * **突破（2026-12-03）**：**读写链路已全面打通**。
    * 根因定位：`CATUserSettingPath` 必须指向标准 P3 运行时设置（`CSIDL_APPDATA\DassaultSystemes\CATSettings`），而非 RADE 设置目录；`CATErrorLog` 是文件路径非目录。
    * Stage 1 + Stage 2 两步法：Stage 1 `-create-new-catalog` 生成空白 `.CATfct` + 根容器 `#uuid` 骨架 `.osm`；Stage 2 将自定义 StartUp 写入骨架并通过 `-update-catalog` 增量写入。
    * 详见 `knowledge/mecmod/osm_catalog_and_insertion.md` 4.2b 节。
* [x] **MFF-2.2**：增强 `skills/build.py::sync_runtime_view`，增加对 `CNext/resources/graphic/*.CATfct`（按内容哈希/字节比对）同步至 `win_b64/resources/graphic/` 的支持。✅ 已完成（含 `.osm`，仅同步顶层，字节比对）
* [x] **MFF-2.3**：在 `skills/build.py` 中增加 `.osm` 自动编译/校验钩子（`compile_osm_catalogs`），支持非语义幂等跳过、增量更新（自动升 `#mlc::version` 并保 `#uuid`）、删减保护与 Stage 3 逆向 `-describe-as-osm` 强校验；集成至 `build_workspace`（校验失败中止 Runtime View 同步）。✅ 已完成
* [x] **MFF-2.4**：补充 `tests/` 单元测试，验证 `.CATfct` 同步及内容变更刷新逻辑。✅ 已完成（`tests/test_feature_catalog_sync.py`，13 项断言，已注册为 `L1-3 Feature Catalog Sync`）
* [x] **MFF-2.5**：`.osm` 编译钩子需同时支持 **A 类**（继承 `MechanicalFormFeature#65@MechMod.feat`，禁 `catalog_manager`）与 **B 类**（`MechanicalSet` / `MechanicalElement` 派生）两种条目；同一 `.CATfct` 内允许两类 StartUp 共存。✅ 已完成（`tests/test_osm_catalog_compile.py`，42 项断言全绿，已注册为 `L1-5 OSM Catalog Compile`）

**Phase 2 验收标准**：
* 针对 `CAADateStampSolidPrototype.edu` 执行构建后，`D:\Vault\FSWorkspaces\win_b64\resources\graphic\` 下自动生成并同步最新的 `CAADateStampSolidProto.CATfct`；现有 `cade test` 全部通过。✅ 已实测通过
* 至少一个含 A、B 两类 StartUp 的 `.osm` 能一次编译通过并同步 `.CATfct`。✅ 已通过 `tests/test_osm_catalog_compile.py` 实测验证

---

### Phase 3：实体特征规范模板与生成引擎（CAA Feature Developer）
**目标**：替换已失效的旧 feature 模板，构建算法与特征解耦的代码生成管道。

* [x] **MFF-3.1**：设计并编写 **A 类**标准模板集（放置于 `templates/form_feature/`，暂保留旧 `templates/feature/` 熔断标识以免影响旧回归测试）：
  * `FormFeature.osm.tpl`（继承 `MechanicalFormFeature#65@MechMod.feat`，定义输入参数）
  * `FormFeature.dico.tpl`（仅注册 `CATIBuild`、`CATIBuildShape`、`CATIShapeFeatureProperties` 等 U4/U5 接口）
  * `FormFeatureAlgorithm.h.tpl` / `.cpp.tpl`（纯拓扑/几何计算算法层，解耦特征框架，产出局部体 Topo C）
  * `FormFeatureBuildShape.h.tpl` / `.cpp.tpl`（`CATIBuildShape` 实现，调用算法层并写入 `BoolOper=0` 报告）
  * `FormFeatureBuild.h.tpl` / `.cpp.tpl`（`CATIBuild` 实现，含首特征与后续特征双分支）
  * `FormFeatureProperties.h.tpl` / `.cpp.tpl`（`CATMmrShapeFeaturePropertiesAdapter` 派生）
  * `FormFeatureCreateCmd.h.tpl` / `.cpp.tpl`（实例化 `CATOsmSUHandler` + `InsertInProceduralView` + 属性赋值）
* [x] **MFF-3.2**：开发 `skills/form_feature_developer.py`（A 类），支持生成完整模块骨架，自动注入经 B28 验证的 `IdentityCard.xml` 前置框架与 `Imakefile.mk` 的 `LINK_WITH`（取值源：`knowledge/infrastructure/b28_link_with.md` 3.1 节）。
* [x] **MFF-3.2b**：设计并编写 **B 类**标准模板集（放置于 `templates/tool_object/`）：
  * `ToolObject.osm.tpl`（派生 `MechanicalSet` 或 `MechanicalElement`，带自定义属性）
  * `ToolObject.dico.tpl`（仅注册 `CATINavigateObject`、`CATIParmPublisher`、可选 `CATI3DGeoVisu` / `CATIVisProperties`；**禁止**注册 `CATIBuildShape`/`CATIBuild`）
  * `ToolObjectNavigate.h.tpl` / `.cpp.tpl`（`CATINavigateObject` 实现，控制子节点展示）
  * `ToolObjectCreateCmd.h.tpl` / `.cpp.tpl`（`CATOsmSUHandler::Instanciate` + `CATIDescendants::Append` 到 Part 根节点 + 失败回滚 `LifeCycleObject_var(...)->remove()`）
  * `ToolObjectImakefile.mk.tpl` / `ToolObjectIdentityCard.xml.tpl`（经 B28 验证的前置与库清单）
* [x] **MFF-3.2c**：开发 `skills/tool_object_developer.py`（B 类），复用 `b28_link_with.md` 3.2 节的 `LINK_WITH`。
* [x] **MFF-3.2d**：实现**双模式统一门面**（`skills/mount_selector.py`）：单一入口接受 `mount_mode ∈ {partbody, part}`，根据工具性质路由到 A/B 生成器；**禁止**将无几何工具默认为 A 类。
* [x] **MFF-3.3**：在 `skills/kernel.py`、`skills/cade.py`、`skills/requirements.py`、`skills/intent/`（`models.py` / `planner.py` / `task_templates.json`）、`capabilities.yaml`、`skills/lifecycle.yaml` 中登记并打通新能力 `develop_form_feature`、`develop_tool_object`、`develop_custom_tool`（状态 `active`），支持 `mount_mode` 澄清与 `ChangeSet` 原子预览/落盘/回滚；更新 `SKILL.md` 文档路由。
* [x] **MFF-3.4**：编写 `tests/` 针对两个生成引擎、门面与 Kernel 端到端路由的静态/行为测试（含“B 类模板不得含 `CATIBuildShape`”的反向断言、B28 `.edu` / `CNext` 目录对齐断言、`ChangeSet` 预览与写盘验证，以及 `CreateFeature`/`Native`/`Diag`/`Build` 回归保护），并通过 `tools/check_capabilities.py`。

**Phase 3 验收状态（诚实边界）**：
* 生成与格式校验：A/B 模板、`.edu` 框架布局、`<fw>.edu.dico`、`CNext/resources/graphic/<cat>.osm`、B28 OSM 语法及 `LINK_WITH` 静态验证已通过单测实测（`test_form_feature_developer.py` 8/8、`test_tool_object_developer.py` 6/6、`test_mount_selector.py` 5/5、`test_mff_kernel_routing.py` 7/7、`check_capabilities.py` 0 PHANTOM）。
* **已补充实机验证（2026-12-30，E3 模板产物隔离全量编译通过）**：在隔离临时工作区（`cade_p5_e3_ws` 与 `cade_p5_pkg_ws`，用完已删，未触碰 `FSWorkspaces`）使用正式生成器与 `skills/build.py` 走真实 B28 `mkmk` + `CATfct` 编译：
  * A 类 `form_feature_developer`（`P5FormFeatFw.edu/P5FormFeatMod.m`）：`P5FormFeatMod.dll`（`57,856` B）与 `P5FormFeatCat.CATfct`（`9,280` B）编译链接通过；
  * B 类 `tool_object_developer`（`P5ToolObjFw.edu/P5ToolObjMod.m`）：`P5ToolObjMod.dll`（`27,136` B）与 `P5ToolObjCat.CATfct`（`9,192` B）编译链接通过；
  * 三 Module 联合包 `compose_package_in_memory(..., generate_host=True)`（`P5PkgFw.edu`）：`P5PkgAMod.dll`（`57,856` B）、`P5PkgBMod.dll`（`27,136` B）、`P5PkgHostMod.dll`（`81,408` B）与两份 `.CATfct` 均编译链接通过。
  * **非阻塞提示**：生成文件在 code page 936 下出现 MSVC `warning C4819`（如 `P5TestFeatProperties.h/.cpp`）。本次升级仅针对 **E3 编译/链接**，不代表新生成模块已完成 E4/E5 运行时实测。

---

### Phase 4：运行时深层验证体系建设与 T1~T9 验收（CAA Verification Agent）
**目标**：解决“只看树节点或只跑宏无法验证实体历史链”的行业痛点，构建可审计的 T1~T9 验证闭环。

* [x] **MFF-4.1**：设计并实现 **C++ 诊断探针模板（`FormFeatureProbe`）**（`templates/form_feature/FormFeatureProbe.cpp.tpl`），在 CATIA 内部 C++ 会话中直接校验并输出 JSON/结构化日志：
  * 校验指定 PartBody 下的特征聚合位置（T1、T2）；
  * 校验 `CATIShapeFeatureBody` 的 `GetResultIN` / `GetResultOUT` / `GetBodyIN` / `GetShape` 非空与关联性（T3）；
  * 校验 `BuildShape()` 与 `Build()` 执行轨迹标记或特征 Update 状态（T4）；
  * 校验 `CATIGeometricalElement::GetBodyResult()` 获取到的 `CATBody` 合法性及拓扑 Face/Edge 数量（T5）；
  * 校验 PartBody 内前后特征的 Previous/Next 历史链表及 `CATIBodyRequest` 最终体结果（T6）。✅ 已完成
* [x] **MFF-4.2**：构建自动化运行时驱动器 `skills/form_feature_verifier.py` 与 `tools/verify_form_feature.py`（并在 `capabilities.yaml` 登记 `verify_form_feature`），编排以下端到端流程：
  1. 在空白 Part 内先验证**首特征**场景；
  2. 再创建原生特征（或第二个自定义特征）验证**后续特征**布尔场景；
  3. 修改特征输入参数并触发 Update，重新用 Probe 验证几何变化（T7）；
  4. 保存 `.CATPart` 至临时目录，关闭 CATIA 会话，重启挂载并重新打开该文档，校验参数、拓扑与历史链恢复（T8）；
  5. 在自定义特征生成的面/边上创建原生 EdgeFillet 或 Hole 并触发 Update，验证下游特征消费能力（T9）。✅ 已完成
* [x] **MFF-4.3**：输出标准化的《T1~T9 + B1~B2 + C1~C3 验收与 E1~E5 证据矩阵报告》，凡未通过或未实测项严禁标记为完成，自动标注缺失等级。✅ 已完成
* [x] **MFF-4.3b**：B 类探针校验：用 `CATIDescendants::GetDirectChildren` 在 Part 根节点下查证 B 类对象（**B1**）；保存/关闭/重开后校验类型、参数、聚合关系（**B2**）；**不得**用 `GetFather()` 非空作为 B1 通过依据。✅ 已完成
* [x] **MFF-4.3c**：A/B 共存校验（**C1~C3**）：同一 CATPart 中同时插入 A 类特征与 B 类工具对象，分别校验二者存在且互不干扰（C1）、持久化后双向恢复（C2）、选择/类型识别/修改/删除均正常（C3）。✅ 已完成
* [x] **MFF-4.4**：实现 `tests/test_form_feature_verifier.py`（7/7 通过）与 `tests/test_mff_kernel_routing.py`（7/7 通过），均已注册进 `test_master.py`（全套 76 套件），并通过 `check_capabilities.py` 契约审计。✅ 单元测试与路由集成已完成

**Phase 4 验收状态（诚实区分已验证与待验证）**：

| 验收项 | 当前状态 | 证据等级 | 说明 |
|---|---|---|---|
| C++ Probe 模板生成（`include_probe=true`）与 `form_feature_verifier.py` 评估引擎 | **已实测通过** | 单测 / 静态 | `test_form_feature_verifier.py`（7/7）与 `test_mff_kernel_routing.py`（7/7）验证通过，未传 Probe 时严格返回 `NOT_EVALUATED` |
| `Kernel(ANALYZE)` 调度 `verify_form_feature` / `verify_tool_object` | **已实测通过** | 单测 / 集成 | 路由、`mount_mode` 判定、`E1~E5` 等级计算与回归保护全部通过 |
| **A 类实机 T1~T9**（`CNEXT` 进程内 Update / `CATBody` / `ResultIN/OUT` / `Save&Reopen` / 下游 EdgeFillet） | **E5 实机通过** | **E5** | `CAADateStampSolidPrototype.edu`，`verify_form_feature.py --mode both`：T1~T9 全 PASS。体积 `V0=16000` → `V1=16028.3` → `V2=16282.7` → `V3=16282` |
| **B 类实机 B1~B2**（`CATIDescendants::GetDirectChildren` / 持久化恢复） | **E5 实机通过** | **E5** | B1：`inPart=1, inPB=0, fatherIsPart=true, noBuild=true`。B2：重开后 `Status=1, Version=1.0.0` |
| **A/B 共存实机 C1~C3**（同 Part 共存 / 双向恢复 / CRUD） | **E5 实机通过** | **E5** | C1~C3 全 PASS。删除 B 后 `afterB=0, afterA=1, Vfinal=16282` |

> **零替代铁律**：单元测试通过不等于 E4/E5。上表 E5 只覆盖 `CAADateStampSolidPrototype.edu` 这一次实机（2026-12-04，`verify_form_feature.py --mode both` 返回 `"ok": true`）。换工作区、换特征或改 Build 后必须重跑，不能把这次结果挪到别的模块上。
>
> **启动契约（已走错一次，禁止再试）**：`FormFeatureProbe` 是进程内库，没有 `main` / `CATMain` / `batchmain`。E4 会话只能由 `run.py <workspace>` 走 `mkrun -c "CNEXT -macro <脚本>"` 拉起，脚本 `CATMain` 调用 `InspectModeAFormFeature` / `InspectModeBToolObject`。`verify_form_feature.py` 只消费探针 JSON。禁止把探针编成 `LOAD MODULE` 后用 `mkrun -c <exe>`、`CATSTART -run` 或手写 `setcatenv` 启动——`mkrun -c` 只验证过 `CNEXT` 与 `CATBatch` 两种载荷，exe 路径会被当成产品名并弹出 AFWIN 挂起（见 `knowledge/infrastructure/batch_infrastructure.md`）。

---

## 6. 计划新增与修改文件总清单

### 6.1 知识库（Phase 1）
* `[新增]` `.agents/skills/catia-caa-dev/knowledge/mecmod/mechanical_form_feature.md` ✅ 已完成
* `[新增]` `.agents/skills/catia-caa-dev/knowledge/mecmod/form_feature_build_guide.md` ✅ 已完成
* `[新增]` `.agents/skills/catia-caa-dev/knowledge/mecmod/osm_catalog_and_insertion.md` ✅ 已完成
* `[新增]` `.agents/skills/catia-caa-dev/knowledge/infrastructure/b28_link_with.md` ✅ 已完成
* `[新增]` `.agents/skills/catia-caa-dev/knowledge/mecmod/mechanical_set_and_element.md`（B 类，MFF-1.5）✅ 已完成

### 6.2 构建与核心引擎（Phase 2 ~ 4）
* `[修改]` `.agents/skills/catia-caa-dev/skills/build.py`（增加 `.osm -> .CATfct` 转换 `compile_osm_catalogs` 及 `resources/graphic/*.CATfct` 同步）✅ Phase 2 完成
* `[新增]` `.agents/skills/catia-caa-dev/tests/test_feature_catalog_sync.py`（MFF-2.4 Catalog 同步单元测试）✅ Phase 2 完成
* `[新增]` `.agents/skills/catia-caa-dev/tests/test_osm_catalog_compile.py`（MFF-2.3 / MFF-2.5 OSM 编译与校验全功能测试）✅ Phase 2 完成
* `[新增]` `.agents/skills/catia-caa-dev/skills/form_feature_developer.py`（A 类生成器，已对齐 B28 `.edu` / `CNext` / `<fw>.edu.dico` / `include_probe`）✅ Phase 3 完成
* `[新增]` `.agents/skills/catia-caa-dev/skills/tool_object_developer.py`（B 类生成器，已对齐 B28 `.edu` / `CNext` / `<fw>.edu.dico` 与 `MechanicalSet@`MechMod.feat`` OSM 语法）✅ Phase 3 完成
* `[新增]` `.agents/skills/catia-caa-dev/skills/mount_selector.py`（双模式统一选型门面）✅ Phase 3 完成
* `[新增]` `.agents/skills/catia-caa-dev/skills/form_feature_verifier.py`（运行时验证引擎与 E1~E5 评估）✅ Phase 4 完成
* `[新增]` `.agents/skills/catia-caa-dev/tools/verify_form_feature.py`（验证 CLI 入口）✅ Phase 4 完成
* `[修改]` `.agents/skills/catia-caa-dev/skills/kernel.py`（接入 MFF/ToolObject 调度、`ChangeSet` 原子预览/落盘/回滚与 `verify_form_feature` 分析路由，修正 `ChangeSet` 绝对路径基准）✅ 集成完成
* `[修改]` `.agents/skills/catia-caa-dev/skills/cade.py`（CLI 接入 `develop_form_feature` / `develop_tool_object` / `develop_custom_tool` / `verify_form_feature`）✅ 集成完成
* `[修改]` `.agents/skills/catia-caa-dev/skills/requirements.py`（补充 `mount_mode` 等 MFF 澄清规则，禁止无模式静默猜测）✅ 集成完成
* `[修改]` `.agents/skills/catia-caa-dev/skills/intent/models.py`、`planner.py`、`templates/task_templates.json`（Intent 模型、规划器与任务模板对齐）✅ 集成完成
* `[修改]` `.agents/skills/catia-caa-dev/capabilities.yaml`（登记 `develop_form_feature`、`develop_tool_object`、`develop_custom_tool`、`verify_form_feature`）✅ Phase 3/4 完成
* `[修改]` `.agents/skills/catia-caa-dev/skills/lifecycle.yaml`（登记新能力生命周期 active）✅ Phase 3/4 完成
* `[修改]` `.agents/skills/catia-caa-dev/SKILL.md`（补充路由说明与使用文档）✅ Phase 3/4 完成

### 6.3 模板、测试与文档（Phase 3 ~ 4）
* `[新增]` `.agents/skills/catia-caa-dev/templates/form_feature/*`（A 类完整规范模板集 + C++ Probe 模板）✅ Phase 3/4 完成
* `[新增]` `.agents/skills/catia-caa-dev/templates/tool_object/*`（B 类模板集）✅ Phase 3 完成
* `[新增]` `.agents/skills/catia-caa-dev/tests/test_form_feature_developer.py`（A 类测试套件 8/8）✅ Phase 3 完成
* `[新增]` `.agents/skills/catia-caa-dev/tests/test_tool_object_developer.py`（B 类测试套件 6/6）✅ Phase 3 完成
* `[新增]` `.agents/skills/catia-caa-dev/tests/test_mount_selector.py`（门面与双模式共存测试套件 5/5）✅ Phase 3 完成
* `[新增]` `.agents/skills/catia-caa-dev/tests/test_form_feature_verifier.py`（运行时验证引擎测试套件 7/7）✅ Phase 4 完成
* `[新增]` `.agents/skills/catia-caa-dev/tests/test_mff_kernel_routing.py`（Kernel 端到端路由、写盘、澄清与回归保护测试套件 7/7）✅ 集成完成
* `[修改]` `.agents/skills/catia-caa-dev/tests/test_master.py`、`tests/README.md`、`README.md`（注册 `L1-6`~`L1-10`，更新套件基线计数至 76）✅ 集成完成

---

## 7. 工程安全与执行纪律

1. **严格隔离**：所有特征代码生成与验证均在隔离原型工程或测试副本中进行，未经授权不得触碰用户正式业务工程。
2. **保护现有资产**：保留旧 `create_feature` 熔断策略与 `templates/feature/` 故障记录，不直接修改不相关的已有模块。
3. **意图闸门与现场清理**：每次变更受控资产或代码后，遵守 `check_intent.py` 提交规范；验证完毕后彻底清理临时 `.CATPart`、中间日志与测试脚本，保持工作区干净。
4. **诚实汇报**：任何阶段结束必须逐一汇报改动文件、真实执行的命令与测试结果，严格区分 E1~E5 证据级别，绝不以“编译通过”替代“运行时构建成功”。
5. **双模式不得互相侵蚀**：为 B 类新增能力时**不得**修改 A 类的已验证路径（`InsertInProceduralView`、首/后续特征分支）；反之亦然。任何跨模式重构必须先有独立原型验证。
6. **选型不得静默**：当工具性质不明确时，选型门面必须**报错并要求人工指定** `mount_mode`，不得默认猜测为 A 类或 B 类。
