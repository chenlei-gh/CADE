# A/B Package 生成器源码级设计

**状态**：`package` 已注册为 `generate_custom_tool` 的正式入口（2026-12-04）。用该入口重新生成的 `EntryPkgFw.edu` 已在 CATIA R28 实机完成 C1、C2×2、C3×8 共 11 项，全部 PASS。**Framework E5 对这一个正式生成的 package 成立**。界面点选仍为 `NOT_EVALUATED`，且不是必需项。旧 `AuditPkg` 的 11 项 PASS 来自直接写盘，不能替代本轮证据。生成器返回值仍保持 `framework_e5=NOT_EVALUATED`、`proves_runtime=false`。
**日期**：2026-12-04
**前提**：`ab_package_host_file_list.md`、`ab_package_generation_preconditions.md`、`ab_coexistence_evidence_schema.md` 已确认。Host 最小链接探针的编译和 DLL 导入证据已确认。
**原设计冻结**（已被 2026-12-04 的有限实施授权取代）：当时本文件不授权创建生成器、修改 `mount_selector.py`、把 `package` 写入 `SUPPORTED_MOUNT_MODES`、编译或启动 CATIA。这些动作现已按授权完成。仍然禁止修改 A/B 对象模板、修改已通过 E5 的原型，以及执行 Git 操作。

`capabilities.yaml` 当前登记 31 个能力。其中没有“生成三 Module package”或“编辑已有探针函数”。本设计不新增能力，也不把现有 `create_component` 当作这个生成器。

## 1. 裁定

### 1.0 首次实机编译结果（2026-12-04，已验证）

用 `compose_package_in_memory("AuditPkg", generate_host=True)` 渲染 27 个文件，写入独立工作区 `D:/Vault/FSWorkspaces`（非 E5 原型、非仓库），`build.py` 一次构建结果：

| 产物 | 结果 |
|---|---|
| `AuditPkgAMod.dll` | 43008 B，链接成功 |
| `AuditPkgBMod.dll` | 27136 B，链接成功 |
| `AuditPkgHostMod.dll` | 46080 B，链接成功 |
| `AuditPkgACatalog.CATfct` / `AuditPkgBCatalog.CATfct` | 均生成 |
| Host DLL 导入表含 `AuditPkgAMod`/`AuditPkgBMod` | 否（隔离成立） |
| Host DLL 导入表含拓扑库 | 否（隔离成立） |

**构建中发现并修复的真实缺陷**：`PackageCreateCmd.cpp.tpl` 曾写
`rc = pDescendants->GetDirectChildren(classId, children);`，但 R28 的
`CATIDescendants::GetDirectChildren` 返回 `void`（`ObjectSpecsLegacy/PublicInterfaces/CATIDescendants.h` L97），
在 `AuditPkgCreateCmd.cpp(102)` 报 `error C2440: 无法从“void”转换为“HRESULT”`，Host 模块因此无 `.obj`、无法链接。
已改为 `CATTry` 包住调用，用「未抛异常」作为成功判据（同文件既有风格）。
静态闸门对此报 `WARN` 而非 `BLOCK`，说明虚构返回类型不在当前 gate 能力范围内。

> 这正好印证了先前的分级：**编译通过 ≠ 实机通过**。三个 DLL 只证明代码可在 R28 上构建，不证明 StartUp 能在同一会话实例化、两类对象能共存、能持久化。

### 1.0b 首次 C1 实机结果（2026-12-04，已验证）

在同一 `AuditPkgFw.edu` 上以 `run.py <workspace> --macro RunC1.CATScript` 在 CNEXT 进程内执行 Host 命令。
宏执行链完整：`MACRO_BEFORE_NEW` → `PART_CREATED` → `MACRO_AFTER_START`。
证据文件 `C1_coexist.json`（`session-1796378519`，时间戳与运行一致）：

| 观察项 | expected | observed | 结果 |
|---|---|---|---|
| `document_count` | 1 | 1 | 一致 |
| `partbody_feature_count` | 1 | 1 | 一致 |
| `part_root_tool_count` | 1 | 1 | 一致 |
| `feature_in_named_partbody` | true | true | 一致 |
| `tool_under_part_root` | true | true | 一致 |
| `tool_inside_partbody` | false | false | 一致 |
| `feature_at_part_root` | false | false | 一致 |

`status: PASS` 由上述 7 项逐项比对得出，不是汇总字段。

**取证时必须区分的一次失败**：首次运行时把 `AuditPkgFw.edu` 当作 workspace 传入，
而构建产物在 `D:/Vault/FSWorkspaces/win_b64`（workspace 根级）。
`run.py:692` 检查的是 `<ws>/<arch>`，因此报 `runtime_view_mounted: false`，
即“无法确认本工程 DLL 已加载”。那个 PASS 不写入本文件作证据；
改以 `D:/Vault/FSWorkspaces` 重跑、取得 `runtime_view_present: true` 后，才采信本次结果。

**C1 覆盖范围**：两类对象确实同时存在于同一 CATPart，且各自的父对象正确
（A 在命名 PartBody 内、B 在 Part 层——set 模式下是 Part 直接子，element 模式下是 Part 子树内
不穿过 PartBody 的容器下；口径见 `ab_coexistence_evidence_schema.md` §5）。
父子判定用对象身份比较（`spFather == spBody`）。

**C1 不覆盖**：保存/关闭/重开（C2）、修改后读回（C3）、隔离删除（C3）、界面点选。
`framework_e5` 仍为 `NOT_EVALUATED`——C1 是 `required_for_framework_e5` 的必要项，但不是充分项。

### 1.0c C2 持久化实机结果（2026-12-04，已验证）

驱动 `package_c2_driver.run_c2` 跑两次独立 `run.py --macro`，两次都是新 CATIA 进程：

| 阶段 | 宏 trace | 结果 |
|---|---|---|
| A（`C2_phase_document`） | `PROCESS_START` → `PART_CREATED` → `CREATE_CMD_STARTED` → `SAVE_AS_OK` → `DOC_CLOSED` → `DOC_REOPENED` → `OBSERVE_CMD_STARTED` | `C2_document_restore` **PASS** |
| B（`C2_phase_restart`） | `PROCESS_START` → `DOC_OPENED` → `OBSERVE_CMD_STARTED` | `C2_process_restart` **PASS** |

两阶段 `C2_observe.json` 的 `observed` 逐项完全一致：

| 观察项 | phase A | phase B |
|---|---|---|
| `partbody_feature_count` | 1 | 1 |
| `part_root_tool_count` | 1 | 1 |
| `feature_in_named_partbody` | true | true |
| `tool_under_part_root` | true | true |
| `tool_inside_partbody` | false | false |
| `feature_at_part_root` | false | false |

进程证据：`creation_process_id = 33220`，phase B `process_id = 37476`，两者不同；两阶段的 `document_path` 均为 `D:\Vault\FSWorkspaces\C2CoexistBase.CATPart`。

**上一轮 PASS 不被采信的原因**：当时用 `session_id` 作进程身份，而 `session_id` 原先定义为头文件里的 `static`，每个编译单元各持一份，同一进程内两条命令会报出不同值，于是“新进程”无从证明。现在改为 `PackageEvidence.cpp` 单一编译单元 + `GetCurrentProcessId()`，并且 `creation_process_id` 改从 phase A 自己的 `C2_observe.json` 读取（与观察值同源）。这一轮是应用该修正后的首次重跑。

**C2 不覆盖**：修改后读回（C3）、隔离删除（C3）、界面点选。

**本轮新增的真实缺陷与修正**（与 C2 实现相关，均已验证）：

| 缺陷 | 修正 |
|---|---|
| `PackageEvidence.cpp` 模板已加入渲染清单，但工作区里没有该文件（旧渲染时间戳），会导致 `ProcessId` 未解析 | 重跑 `package_writer.py --overwrite` 重渲染 31 文件 |
| `PackageEvidence.h` 用了 `CATTry`/`CATCatch`，但只包含了 `CATError.h`（只给类型，不给宏） | 显式追加 `#include "CATErrorMacros.h"`，不再依赖其它头文件的间接包含 |
| 观察命令漏 `CATCreateExternalObject.h`，`CATCreateClass` 未声明（`error C4430`） | 已在 `PackageObserveCmd.cpp.tpl` 补该 include |
| 驱动在 Python 侧对宏路径做 `\\` 转义，但 VBScript 不认 `\\` 转义，导致证据中路径双写 | 已删除全部转义，直接插入原生路径 |

### 1.1 路线

将来只增加一条 `package` 编排路线。现有两条路线保持原样：

| 路由 | 2026-12-04 时 | 当前（2026-12-07） |
|---|---|---|
| `partbody` | `generate_form_feature` | 不改 |
| `part` | `generate_tool_object` | 不改 |
| `package` | 被 `generate_custom_tool` 拒绝 | **已注册**：`SUPPORTED_MOUNT_MODES = ("partbody", "part", "package")` |

Package 不是第三种 CATIA 对象。它是一个 Framework 中的三个独立 Module：

| Module | 职责 | 实现来源 |
|---|---|---|
| A | PartBody 特征，保留拓扑依赖 | 复用 `generate_form_feature` 的模板和返回内容 |
| B | Part 层工具对象，不引入拓扑算子 | 复用 `generate_tool_object` 的模板和返回内容 |
| Host | 创建、挂载、检查 | 新文件；角色来自 `HostLoadProbe`，链接基线来自 `HostLinkProbe` |

B 的挂载位置由 `tool_type` 决定：`set` 直接挂 Part 根；`element` 因 R28 拒绝
`MechanicalElement` StartUp 挂 Part 根，改由 Host 先建一个 `MechanicalSet` 容器挂 Part 根，
再把 B 挂到容器下。两种口径在 Host 模板里用 `/*CADE:SET*/ … /*CADE:ELEMENT*/ … /*CADE:END*/`
标记块区分，`package_host_generator._apply_mode_blocks` 按 `tool_type` 收起其中一个分支。

A、B 不互相调用 C++。Host 不链接 A/B 实现库，也不链接拓扑库。DICO 只定位接口实现。StartUp Catalog 只负责实例化。IdentityCard 只记录 Framework 前置，不表示加载顺序。

## 2. 五个部分

```text
Package Generator
  Framework Builder
    一个 Framework、三行 MODULES、一份合并后的 IdentityCard
  Module A Generator
    调用现有 generate_form_feature，只取模块产物
  Module B Generator
    调用现有 generate_tool_object，只取模块产物
  Host Generator
    新的 CATStateCommand、Addin、Header、NLS
  Integration Layer
    结构化合并 DICO，隔离两份 Catalog，编译前检查
```

编排器自己不重写 A/B 的对象实现、算法、Build、BuildShape 或 Navigate。

### 2.1 调用方式

现有两个生成器在 `dry_run=False` 时会直接写文件，而且都会写同一路径的 `IdentityCard.xml` 和 `<Framework>.dico`。Package 不能先后用真实写入调用它们。

将来的调用必须是：

1. 对 A、B 都传 `dry_run=True`。
2. 从返回的 `files_generated` 反查相对路径，再按相同模板规则重建内容。这一步只在内存中完成。
3. 丢掉两份 Framework 级文件。
4. 保留两份 Module 目录、两份 `.osm`。
5. 由 Integration Layer 另写一份 IdentityCard 和一份 DICO。
6. 全部内容通过一次 `ChangeSet` 写入。

这是合理推断，不是已有函数。当前两个 developer 的返回值只有路径，没有文件内容，也没有“只返回模块文件”的参数。实施时如果不能在不改它们的前提下拿到内容，应先补一个只读渲染入口，不能改成先写后删。

`include_probe` 对 package 固定为 `False`。A 的探针属于 A 自己的验收，不进入 Host。

### 2.2 命名

名称沿用前置设计，不复用 `HostLoadProbe` 或 `HostLinkProbe`。

| 对象 | 形状 | 示例 |
|---|---|---|
| Framework | `<Pkg>Fw.edu` | `PkgFw.edu` |
| A Module | `<Pkg>AMod.m` | `PkgAMod.m` |
| B Module | `<Pkg>BMod.m` | `PkgBMod.m` |
| Host Module | `<Pkg>HostMod.m` | `PkgHostMod.m` |
| A StartUp / Catalog / client id | `<Pkg>AFeature` / `<Pkg>ACatalog.CATfct` / `<Pkg>AClientId` | 同左 |
| B StartUp / Catalog / client id | `<Pkg>BTool` / `<Pkg>BCatalog.CATfct` / `<Pkg>BClientId` | 同左 |
| 创建命令 | `<Pkg>HostMod.<Pkg>CreateCmd` | `PkgHostMod.PkgCreateCmd` |

A、B 的 StartUp 名、client id、Catalog 文件名必须不同。这是 `validate_catalogs` 的现有规则。

## 3. Framework Builder

### 3.1 产物

| 路径 | 来源 | 状态 |
|---|---|---|
| `<Fw>/Imakefile.mk` | `package_host_generator._render_framework_imakefile` | 已内存渲染（恰好三行 `MODULES`） |
| `<Fw>/IdentityCard/IdentityCard.xml` | `merge_prerequisites` | 已内存渲染（结构化并集） |
| `<Fw>/CNext/code/dictionary/<Fw>.dico` | `parse_dico`、`merge_dico_records`、`render_dico` | 已内存渲染（五条，冲突拒绝） |

三者都只存在于 `compose_package_in_memory(..., generate_host=True)` 的返回值里。写盘、编译、部署均未实施。

不生成第二份 Framework，也不把三个 Module 的源文件放进同一个 Module 目录。

### 3.2 Framework Imakefile

`HostLinkProbe` 的 Framework 文件只有一行：

```text
MODULES += HostLinkMod
```

A、B 现有生成器都不写这份文件。Package 必须显式写三行，否则三个目录不能构成三个可独立构建的 Module。

```text
MODULES += PkgAMod
MODULES += PkgBMod
MODULES += PkgHostMod
```

这三行只登记模块名。它不表示加载顺序，也不把 A/B 库交给 Host。

### 3.3 IdentityCard

输入按角色分开，不把三份模板字符串拼起来。

| 角色 | 输入 | 所有权 |
|---|---|---|
| A | `FormFeatureIdentityCard.xml.tpl` 的 prerequisite | 拓扑前置只允许从这里进入 |
| B | `ToolObjectIdentityCard.xml.tpl` 的 prerequisite | `ObjectModelerNavigator` 只允许从这里进入 |
| Host | 探针实际用到的 Framework | 不拥有拓扑前置，也不拥有 Navigator |

Host 角色的最小前置：

| 名称 | 依据 | 状态 |
|---|---|---|
| `System` | `HostLoadProbe` IdentityCard | 已证实存在于加载探针 |
| `ApplicationFrame` | 同上 | 已证实 |
| `Dialog` | 同上 | 已证实 |
| `DialogEngine` | 同上 | 已证实 |
| `ObjectModelerBase` | `HostLinkProbe` IdentityCard | 已证实存在于链接探针 |
| `ObjectSpecsModeler` | 同上 | 已证实 |
| `MecModInterfaces` | 同上 | 已证实 |
| `Visualization` | 同上 | 已证实 |
| `VisualizationBase` | 同上 | 已证实 |

`ObjectSpecsLegacy` 是头文件归属推断：`CATOsmSUHandler.h`、`CATIDescendants.h`、`CATISpecAttrAccess.h` 在该 Framework。链接探针的 IdentityCard 没有它。因此它进入 Host 角色是合理推断，不写成已证实的必要前置。实施后的第一次编译必须单独确认；失败时补 prerequisite，不反向修改 A/B 模板。

合并调用现有 `merge_prerequisites`。同名且 `access="Protected"` 保留一条。access 不一致、B 获得拓扑前置、A 或 Host 获得 `ObjectModelerNavigator`，都拒绝生成。

输出仍是一份 `eduFramework`。元素顺序按 A、B、Host 首次出现顺序，不按字母重排，避免把并集伪装成加载顺序。

## 4. Module A Generator

A 不新写对象实现。它调用现有 `generate_form_feature`，并强制这些参数：

| 参数 | package 值 | 原因 |
|---|---|---|
| `feature_name` | `<Pkg>AFeature` | 与 B 的 StartUp 隔离 |
| `framework_name` | 同一个 `<Pkg>Fw.edu` | 一个 Framework |
| `module_name` | `<Pkg>AMod.m` | 独立 Module |
| `catalog_name` | `<Pkg>ACatalog` | 独立 `.CATfct` |
| `client_id` | `<Pkg>AClientId` | 独立 client id |
| `include_probe` | `False` | 探针不属于 package Host |
| `dry_run` | `True` | 禁止它写 Framework 级文件 |

保留的文件全部位于 `<Fw>/<Pkg>AMod.m/`，外加一份 OSM：

| 路径 | 作用 |
|---|---|
| `Imakefile.mk` | A 的独立构建配置 |
| `LocalInterfaces/<Feature>Algorithm.h` | 局部形状算法声明 |
| `src/<Feature>Algorithm.cpp` | 局部形状算法 |
| `LocalInterfaces/<Feature>BuildShape.h` | `CATIBuildShape` |
| `src/<Feature>BuildShape.cpp` | 局部形状构建 |
| `LocalInterfaces/<Feature>Build.h` | `CATIBuild` |
| `src/<Feature>Build.cpp` | 实体结果构建 |
| `LocalInterfaces/<Feature>Properties.h` | `CATIShapeFeatureProperties` |
| `src/<Feature>Properties.cpp` | 形状属性 |
| `LocalInterfaces/<Feature>CreateCmd.h` | A 自己的创建命令声明 |
| `src/<Feature>CreateCmd.cpp` | A 自己的创建与挂载实现 |
| `<Fw>/CNext/resources/graphic/<ACatalog>.osm` | A 的 StartUp Catalog |

A 的 `Imakefile.mk` 原样保留现有模板，包括拓扑库。Package 不删减、不重排。

丢掉：

- `<Fw>/IdentityCard/IdentityCard.xml`
- `<Fw>/CNext/code/dictionary/<Fw>.dico`

A 的 CreateCmd 仍然生成。它让 `partbody` 路径和 package 内的 A Module 使用同一套实现。Package 验收宏不调用它，只调用 Host 命令。

A 的 OSM 继续保留自己的 `#backup_startup`，继续不添加 `catalog_manager`。

## 5. Module B Generator

B 同样只复用 `generate_tool_object`。

| 参数 | package 值 |
|---|---|
| `tool_name` | `<Pkg>BTool` |
| `framework_name` | 同一个 `<Pkg>Fw.edu` |
| `module_name` | `<Pkg>BMod.m` |
| `catalog_name` | `<Pkg>BCatalog` |
| `client_id` | `<Pkg>BClientId` |
| `tool_type` | 调用方显式给出的 `set` 或 `element` |
| `dry_run` | `True` |

保留：

| 路径 | 作用 |
|---|---|
| `Imakefile.mk` | B 的独立构建配置 |
| `LocalInterfaces/<Tool>Navigate.h` | `CATINavigateObject` 声明 |
| `src/<Tool>Navigate.cpp` | 树展示实现 |
| `LocalInterfaces/<Tool>CreateCmd.h` | B 自己的创建命令声明 |
| `src/<Tool>CreateCmd.cpp` | B 自己的实例化与 `Append` |
| `<Fw>/CNext/resources/graphic/<BCatalog>.osm` | B 的 StartUp Catalog |

B 的 `Imakefile.mk` 原样保留。它包含 `CATObjectModelerNavigator`，不包含 A 的拓扑库。Package 不得为了统一依赖把拓扑库加进来。

丢掉的两份 Framework 级文件与 A 相同。

B 的 OSM 不复制 A 的 `#backup_startup`，也不加 `catalog_manager`。父类型只允许 `MechanicalSet` 或 `MechanicalElement`。

### 5.1 B 的异常处理缺口

这是现有模板事实，不是实施许可。

A 的 `Instanciate` 和 `InsertInProceduralView` 已放在 `CATTry/CATCatch` 中。B 的 `Instanciate` 和 `Append` 目前没有同样的保护。缺 Catalog 时 R28 会抛 `CATError`，不能只看 `HRESULT`。

Package 第一版不修改 B 模板。Host 自己的两次实例化必须加保护。B 模板补保护属于后续独立变更，不能混进 package 生成器的第一份实现。

## 6. Host Generator

Host 是新文件，不从 A/B developer 产出，也不把 `HostLinkProbe` 改名。

### 6.1 第一版文件

| 路径 | 角色 | 依据 |
|---|---|---|
| `<Fw>/<HostMod>.m/Imakefile.mk` | `SHARED LIBRARY` 与链接基线 | `HostLinkProbe` |
| `LocalInterfaces/<Pkg>HostAddin.h` | Addin 声明 | `HostLoadProbe` 的角色 |
| `src/<Pkg>HostAddin.cpp` | Addin 实现；`MacDeclareHeader` 写在这里 | 加载探针没有单独 Header `.cpp` |
| `LocalInterfaces/<Pkg>CreateCmd.h` | `CATStateCommand` 声明 | 加载探针 |
| `src/<Pkg>CreateCmd.cpp` | 创建 A、B 并写 C1 | 前置设计第 6 节 |
| `<Fw>/CNext/resources/msgcatalog/<Fw>.CATNls` | 实际使用的命令 key | 加载探针有 NLS；未使用 key 不复制 |
| `msgcatalog/Simplified_Chinese/<Fw>.CATNls` | 同 key，GBK | 现有 NLS 规则 |

第一版不生成：

- Host 的 `.osm` 或 `.CATfct`
- 单独的 Header `.cpp`
- 工具栏 Starter
- `.CATRsc` 和图标
- A/B 的接口实现

图标不参与验收，因为证据命令不挂工具栏按钮。加载探针证明的是 `StartCommand`，不是按钮点击。

### 6.2 链接基线

Host 的 `LINK_WITH` 使用 `HostLinkProbe` 已编译通过的清单，不凭经验重拼：

| 库 | 状态 |
|---|---|
| `JS0GROUP` | 加载探针与链接探针都有 |
| `JS0FM` | 同上 |
| `CATApplicationFrame` | 同上 |
| `CATDialogEngine` | 同上 |
| `DI0PANV2` | 同上 |
| `CATObjectModelerBase` | 链接探针导入表已证实 |
| `CATObjectSpecsModeler` | 链接探针导入表已证实 |
| `CATMecModInterfaces` | 链接探针导入表已证实 |
| `CATVisualization` | 链接探针导入表已证实 |
| `CATViz` | 链接探针原有导入 |
| `ObjectSpecsModelerUUID` | 已从默认清单移除（2026-12-31 R28 E3+E4/C1~C3 消融实测非必需；保留完整性记录项 `ABSENT`） |

`ObjectSpecsModelerUUID` 不是 DLL。B28 不存在 `ObjectSpecsModelerUUID.dll`。它是静态库，留在 `LINK_WITH` 不能证明 `.obj` 被拉入。完整性检查只要求它“存在与否被明确记录”，不能把它缺失判为失败，也不能把它存在写成已证明的必要依赖。

禁止进入 Host：

- `CATGeometricObjects`
- `CATTopologicalOperators`
- `CATTopologicalObjects`
- `CATGMModelInterfaces`
- `CATGMOperatorsInterfaces`
- `CATObjectModelerNavigator`
- `lib<Pkg>AMod`
- `lib<Pkg>BMod`
- 任何其他 `libA` 或 `libB`

静态 `ClassName()` 导入只证明那些符号。它不证明 Host 将来每个 API 都已正确链接。第一次编译 Host 创建代码时，新增未解析符号应补对应 Dassault 库，不能补 A/B 实现库。

### 6.3 Host 做什么

Host 通过公开 API 实例化，不调用 A/B 函数：

1. 用 A 的 StartUp、client id、`<Pkg>ACatalog.CATfct` 调用 `CATOsmSUHandler::Instanciate`。
2. 对 A 实例 `QueryInterface(CATIPrtProceduralView)`，调用 `InsertInProceduralView`。
3. 用 B 的 StartUp、client id、`<Pkg>BCatalog.CATfct` 调用 `CATOsmSUHandler::Instanciate`。
4. 对 Part `QueryInterface(CATIDescendants)`，调用 `Append`。

两次 `Instanciate` 和两次挂载都放在 `CATTry/CATCatch` 中。Catalog 参数必须是源码里的完整文件名字符串，供 `compile_osm_catalogs` 从源码取回各自的 client id。

这是合理推断。`HostLinkProbe` 只引用了 `ClassName()`，没有实例化。同一进程内连续实例化两份 StartUp 仍是 `NOT_EVALUATED`。

`CATIBuild`、`CATIBuildShape` 由合并后的 DICO 在 `QueryInterface` 时定位到 A 的 DLL。Host 不直接调用这些实现。三个 DLL 的联合加载尚未在 R28 运行，不能写成已闭环。

### 6.4 命令边界

`BuildGraph()` 不是同步批处理。第一版只实现 `CreateCmd`：创建并挂载 A、B，写 `C1_coexist.json`，然后 `RequestDelayedDestruction()`。它不保存、不关闭、不删除。

保存和 `CATIA.Quit` 留在宏里，并且位于命令析构之后。一次宏不能同时代表保存和新进程重开。

**关闭文档会销毁拥有该命令的 editor**，命令无法在关闭之后存活。因此第二轮加入的 `ObserveCmd` 只做一件事：在宏已经把文件打开好之后，读取规格树并写 `C2_observe.json`。它不写 verdict，因为它无法在同一进程内知道宏做过什么。PASS/FAIL 由 `package_c2_evidence.py` 结合宏 trace 判定。

其余命令仍按前置设计分开：

| 命令 | 阶段 |
|---|---|
| `InspectCmd` | 后续；识别和 `CATPathElement` |
| `ModifyACmd`、`ModifyBCmd` | 后续；各自只改一个对象 |
| `DeleteACmd`、`DeleteBCmd` | 后续；使用独立文件副本 |

`CATPathElement` 只证明规格路径，不证明界面点击。

## 7. Integration Layer

### 7.1 DICO

只写一个文件：

```text
<Fw>/CNext/code/dictionary/<Fw>.dico
```

`_copy_dictionaries_to_runtime` 按文件名复制。两个同名 `.dico` 会互相覆盖，所以不能让 A、B 生成器各自写这份文件。

记录固定为五条：

| 角色 | 行 |
|---|---|
| A | `<Pkg>AFeature CATIBuild lib<Pkg>AMod` |
| A | `<Pkg>AFeature CATIBuildShape lib<Pkg>AMod` |
| A | `<Pkg>AFeature CATIShapeFeatureProperties lib<Pkg>AMod` |
| B | `<Pkg>BTool CATINavigateObject lib<Pkg>BMod` |
| Host | `<Pkg>HostAddin CATIAfrGeneralWksAddin lib<Pkg>HostMod` |

写入前必须走 `parse_dico` 和 `merge_dico_records`。同一个 `(late_type, interface)` 指向不同 library 时拒绝生成。后写覆盖是禁止行为，不是冲突解决策略。

B 不得出现 `CATIBuild`、`CATIBuildShape`、`CATIShapeFeatureProperties`。Host 行只登记 Addin。

### 7.2 Catalog

A、B 各保留一份 `.osm`。`compile_osm_catalogs` 已按文件循环，文件名不同即可同时部署。

Package 构建调用 `build.py` 时不得传 `--client-id`。该参数一旦给出，循环中的每一份 Catalog 都会使用同一个 id。client id 必须由两份源码里的 `CATOsmSUHandler` 字符串分别取回。

Host 没有 Catalog。`validate_catalogs` 收到 Host catalog 必须继续拒绝。

### 7.3 编译前完整性检查

检查在调用 `build.py` 之前执行。失败即停止，不进入编译。

| 检查 | 通过条件 | 失败动作 |
|---|---|---|
| 三个 Module | 三个目录各有自己的 `Imakefile.mk`，且 `BUILT_OBJECT_TYPE=SHARED LIBRARY` | 拒绝 |
| Framework 登记 | 恰好三行 `MODULES +=`，名称与目录一致 | 拒绝 |
| A StartUp | OSM 含 `MechanicalFormFeature` 和自己的 `#backup_startup` | 拒绝 |
| B StartUp | OSM 父类型是 `MechanicalSet` 或 `MechanicalElement`，无 backup、无 `catalog_manager` | 拒绝 |
| Catalog 隔离 | 两份 StartUp、client id、`.CATfct` 文件名都不同 | 拒绝 |
| Host 启动文件 | Addin、`MacDeclareHeader`、`CATStateCommand`、`StartCommand` 字符串一致 | 拒绝 |
| DICO | 五条记录，结构化合并无冲突 | 拒绝 |
| IdentityCard | prerequisite 并集通过所有权规则 | 拒绝 |
| Host 隔离 | 链接行不含禁止库和 A/B 实现库 | 拒绝 |
| UUID 静态库 | 记录存在或不存在 | 不作为失败条件 |
| 旧路由 | `SUPPORTED_MOUNT_MODES` 仍只有 `partbody`、`part`，直到单独授权 | 本设计阶段必须保持 |

检查只证明文件完整性。它不证明 CATIA 能加载，不证明 StartUp 能实例化，也不授予 Framework E5。

## 8. 原路由如何保持不变

`generate_custom_tool` 现在对未知模式抛 `ValueError`。本设计不改变这个行为。

将来注册 `package` 时，只能在新分支调用编排器。`partbody` 仍只调用 `generate_form_feature`，`part` 仍只调用 `generate_tool_object`。两个函数的默认 Framework 名、Module 名、Catalog 名、client id 和写入路径都不变。

单独生成时仍允许各自写自己的 `IdentityCard.xml` 和 `<Framework>.dico`。只有 package 编排器丢掉这两份并改走合并。这要求编排器使用 `dry_run=True`，不能靠生成后覆盖来修正。

## 9. 证据与认证

三个等级继续分开：

| 等级 | 条件 | 当前 |
|---|---|---|
| Prototype E5 | 某个手写原型在 R28 实机通过 | 不由本设计推广 |
| Generator E5 | 现有单路由生成物在 R28 实机通过 | 不由 package 设计代替 |
| Framework E5 | 正式入口生成的 package 完成 C1、C2、C3 的 11 项独立证据 | **成立**（`EntryPkgFw.edu`，R28，11/11 PASS）。这是实机记录的结论，不是汇总评分器给出的 |

`evaluate_coexistence` 的汇总 PASS 已封顶为 E4，且 `framework_e5` 固定 `NOT_EVALUATED`。Framework E5 只能由 `evaluate_framework_e5` 对 11 项独立记录加两个生成标志判定。package 相关的 6 个测试已注册进 `SUITES`（`Package Mount Rules` / `Package Orchestrator` / `Package C2 Evidence` / `Package C3 Evidence` / `Package E5 Driver` / `Workshop Application`），注册时已同步全部计数（SUITES 82、quick 81、磁盘 `test_*.py` 83）。

删除 A 与删除 B 使用独立文件副本。这个要求属于后续命令，不属于第一版 `CreateCmd`。

## 10. 已证实、推断、待验证

| 项 | 分类 | 依据 |
|---|---|---|
| 一个 Framework 可以登记多个 Module | 已证实 | `HostLinkProbe` 的 `MODULES +=`；通用 `create_framework` 也会写该行 |
| A、B 模板各自产出 Module `Imakefile.mk`、接口实现和一份 OSM | 已证实 | 两个 developer 与模板 |
| 两个 developer 都会写同名 Framework DICO 和 IdentityCard | 已证实 | 返回路径 |
| 运行时按 DICO 文件名复制，同名会覆盖 | 已证实 | `_copy_dictionaries_to_runtime` |
| 显式 `--client-id` 会套到每一份 OSM | 已证实 | `compile_osm_catalogs` 的循环 |
| DICO 冲突会拒绝而不是覆盖 | 已证实 | `merge_dico_records` 与其单元测试 |
| Host 不链接 A/B 或拓扑库即可解析本轮引用的 Dassault 符号 | 已证实 | `HostLinkProbe` 导入表 |
| Host 可由 Addin、Header、`StartCommand`、命令实例化进入进程 | 已证实 | `HostLoadProbe`；该探针没有创建对象 |
| 三 Module 联合工程可在 R28 上编译链接 | 已证实 | 正式入口生成的 `EntryPkgFw.edu` 产出三个 DLL 与两份 `.CATfct`；更早的 `AuditPkgFw.edu` 也编译通过，但不是正式入口产物 |
| Host 生成的 DLL 实际不导入 A/B 实现库与拓扑库 | 已证实 | `EntryPkgHostMod.dll` 导入表 11 项，无 A/B 实现库、无拓扑库 |
| Host 命令可创建 A、B 并挂载到同一 CATPart | 已证实 | `EntryPkg` 的 `C1_coexist` PASS：A=1、B=1，父节点正确 |
| element 模式下 B 可经 `MechanicalSet` 容器挂到 Part 层 | 已证实 | `ElemPkg` 的 `C1_coexist` PASS；`C3_path_b` 深度 3（Part → 容器 → B），`tool_type="element"` |
| `tool_type` 改动不使 set 模式回归 | 已证实 | 重新渲染的 set 模式 14 个 Host 文件与改动前逐字相同；4 个 set 基线包重跑仍 11/11 PASS |
| `ObjectSpecsModelerUUID.lib` 是必要依赖 | **非必需（E3 + E4/C1~C3 已实测，已从默认模板移除）** | 2026-12-30/31 隔离工作区移除 A/B/Host `Imakefile.mk` 的该库后 `.mkdata.mk` 全部为 `False`、DLL 大小逐字节不变（`UuidAblPkg`：`58,368` / `27,648` / `81,408` B）；R28 运行时 `UuidPvPkg`（`panel_visible=False`）**11/11 PASS**。已从三份 `.mk.tpl` 及 `HOST_LINK_WITH` 移除（自定义模块若引用仅存于该库的 `IID_*` 需自行加回）。原暴露的 `9b2b1ea` 回归（`UuidAblPkg` `C3_modify_a` 失败）已于 2026-12-31 修复：`PackageModifyCmd.cpp.tpl` 兼容 `tk_double` 与 `tk_specobject`（`CATICkeParm`），Host 增配 `KnowledgeItf` / `KnowledgeInterfaces`，`ModFixPkg`（默认 `panel_visible=True`、`tool_type="set"`）实测 B28 编译 0 error / 0 warning、R28 `package_e5_driver.py` **11/11 PASS**（`C3_modify_a`: `0.0 -> 7.5 -> 7.5`, `write_ok: true`） |
| 合并 DICO 能让 `QueryInterface` 加载 A、B DLL | 已证实（间接） | `EntryPkg` 的 A/B 均实例化成功；未单独隔离验证每条 DICO 记录 |
| 保存、重开、修改、删除隔离 | 已证实 | `EntryPkg` 的 C2×2 与 C3×8 在 R28 实机 PASS；删除 A、删除 B 使用独立副本 |
| 观察命令只读、不写 verdict | 已证实 | `PackageObserveCmd` 仅读取规格树；PASS/FAIL 由 `package_c2_evidence.py` 结合宏 trace 判定 |
| 同一进程内两条命令报告同一进程身份 | 已证实 | `PackageEvidence.cpp` 单一编译单元 + `GetCurrentProcessId()`；`C2_*` 证据用 `process_id` 而非 `session_id` |
| 非实体 A 模式 | 未定义 | 不得用实体 Build 结果代替 |

## 11. 将来的实施顺序

本表只是顺序，不是本轮授权。

1. 给两个 developer 增加不写盘的渲染结果，或提供等价的只读内容入口。不改它们的默认写入行为。（已实施：`render_form_feature_files`、`render_tool_object_files`。）
2. 实现编排器。它只在内存中合并，失败时不写 workspace。（已实施前半：`compose_package_in_memory` 合并 A/B 和调用方提供的 Host 元数据。它不生成 Host 源码，不写 Framework Imakefile，也不注册路由。）
3. 先生成 Host 最小 `CreateCmd`，不实现 Inspect、Modify、Delete。（已实施：`package_host_generator.render_host_module_files` 渲染 Addin、CreateCmd、Module Imakefile、Framework Imakefile、英文 NLS；中文 GBK NLS 属写盘阶段，尚未实施。）
4. 跑编译前完整性检查。（已实施：`check_host_integrity`，七项检查；仅文件完整性，不证明运行时。）
5. 用 `build.py` 编译生成工程。编译成功只记编译证据。（未实施：生成的 package 尚未写入任何工作区。）
6. 单独授权后，才用 `run.py <workspace> --macro` 做 C1。
7. C1 通过后，才按一次进程一件事实现 C2、C3。

任何一步都不得修改 `CAADateStampSolidPrototype.edu`，不得把 Host 链接成功写成 Framework E5。

## 12. 本轮没有做的事

- 没有创建 `package_generator.py`。已新增 `package_orchestrator.py` 与 `package_host_generator.py`，但两者只返回内存结果。
- 没有修改 `mount_selector.py` 和 `package_mount_rules.py`。`tool_object_developer.py` 只拆出不写盘渲染，默认写入路径和返回字段不变。
- 没有修改 A/B 模板、`evaluate_coexistence`、`SUITES` 或 README 文件计数。
- 没有编译，没有启动 CATIA。Host 的 `CreateCmd` 源码只经过 Python 层渲染和字符串级检查，未经过 C++ 编译器。
- 没有执行 `git add`、`commit` 或 `push`。
