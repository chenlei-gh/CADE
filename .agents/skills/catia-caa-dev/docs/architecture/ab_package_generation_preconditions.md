# A/B Package 生成前约束

**状态**：约束已落实为代码（`package_host_generator.py` 的 Host 渲染与完整性检查、`package_orchestrator.py` 的 `generate_host`），仅内存渲染；未写盘、未编译、未实机。
**日期**：2026-12-04
**前提**：`ab_package_host_file_list.md` 与 `ab_coexistence_evidence_schema.md` 已确认。
**本文件不授权**：修改 `mount_selector.py`、两个 developer、A/B 模板，或把 `package` 写入 `SUPPORTED_MOUNT_MODES`。

这里只关闭 Host 文件清单第 7 节的六个待设计项。关闭方式是沿用已经存在的 CAA API 和 CADE 函数，不新造调用机制。

## 1. 总决定

| 项 | 决定 | 依据 | 仍未实机验证 |
|---|---|---|---|
| 实例化 | Host 调用 `CATOsmSUHandler`，不调用 A/B 的 C++ 函数 | 两份 CreateCmd 模板；头文件在 `ObjectSpecsLegacy` | Host 进程内同时实例化两份 StartUp |
| Catalog | 两份不同文件名的 `.CATfct`；构建时不传全局 `--client-id` | `compile_osm_catalogs` 按文件循环；显式 client id 会套到每一份 | 同一 CATIA 会话内两份都能被找到 |
| 字典 | 只生成一份 `<Framework>.dico`，内容来自结构化合并 | `_copy_dictionaries_to_runtime` 按文件名覆盖 | 合并后的字典能同时加载三个 Module |
| 会话 | 一次 `run_catia_macro` 只做一件事，进程重启是另一次调用 | `detach=False`；探针宏以 `CATIA.Quit` 结束 | 保存后的 CATPart 能在新进程打开 |
| 证据 | 每个 Host 命令只写自己的检查文件 | `BuildGraph()` 在探针里只记录阶段并立即结束 | 这些命令尚未编写 |
| 命名 | 不复用 `HostLoadProbe`，也不把 `I_simple` 当作验收物 | 探针工具栏没有 Starter | 无 |

## 2. Host 如何实例化，但不链接 A/B

A、B 现有创建命令已经使用 Dassault 公开 API：

```cpp
CATUnicodeString catalogName("Catalog.CATfct");
CATUnicodeString startupType("StartUpName");
CATUnicodeString clientId("ClientId");
CATOsmSUHandler suHandler(startupType, clientId, catalogName);
suHandler.Instanciate(spInstance, piPrtContainer, NULL); // B 的现有调用没有第三个参数
```

`CATOsmSUHandler.h`、`CATIDescendants.h`、`CATISpecAttrAccess.h` 属于 `ObjectSpecsLegacy`。`CATIPrtContainer.h` 和 `CATIPrtProceduralView.h` 属于 `MecModInterfaces`。`CATInit.h` 属于 `ObjectModelerBase`。这些都不是 A/B 实现库。

Package Host 只重复这两次调用：

1. 用 A 的 StartUp、client id、`<A>.CATfct` 实例化，再 `QueryInterface(CATIPrtProceduralView)`，调用 `InsertInProceduralView`。
2. 用 B 的 StartUp、client id、`<B>.CATfct` 实例化，再 `QueryInterface(CATIDescendants)`，调用 `Append`。

两次 `Instanciate` 都必须放在 `CATTry/CATCatch` 中。A 模板已经按 R28 行为这样做；B 模板目前没有。缺 Catalog 时会抛 `CATError`，不能只看 `HRESULT`。

Host 的 `LINK_WITH` 可以增加上述 Dassault 库。不得加入 `lib<AModule>` 或 `lib<BModule>`，也不得加入 A 的拓扑库：`CATGeometricObjects`、`CATTopologicalOperators`、`CATTopologicalObjects`、`CATGMModelInterfaces`、`CATGMOperatorsInterfaces`。`CATObjectModelerNavigator` 只留给 B。

`CATIBuild` 等实现接口由字典在 `QueryInterface` 时定位到 A 的库。HostLoadProbe 没有做过这次定位，所以它仍是待验证项，不是已证实项。

## 3. 同一会话中的两份 Catalog

`compile_osm_catalogs` 对每份 `.osm` 单独产生同名 `.CATfct`。`sync_runtime_view` 按文件名把每一份复制到 Runtime View。CATIA 按 `CATGraphicPath` 查找 `<catalog>.CATfct`。因此文件名不同就可以同时部署。

约束：

- A、B 的 StartUp 名、client id、`.CATfct` 文件名都必须不同。这是 `package_mount_rules.validate_catalogs` 的现有规则。
- Package 构建必须让 `compile_osm_catalogs` 的 `client_id` 保持为空。该参数一旦给出，循环里的每一份 Catalog 都使用同一个 id。
- Host 源码里两次 `CATOsmSUHandler` 的 Catalog 参数必须是可解析的字符串，并且分别等于两份 `.CATfct` 文件名。`_extract_client_id_from_sources` 靠这个对应关系为每份 Catalog 取回自己的 client id。
- 不允许依赖它的弱匹配回退。两个 Catalog 同时存在时，一个无法对应文件名的 client id 不能代表另一份。

同一进程内连续两次 `Instanciate` 尚未在 R28 执行，保持 `NOT_EVALUATED`。

## 4. 一份运行时字典

`form_feature_developer` 与 `tool_object_developer` 都写入：

```text
<Framework>/CNext/code/dictionary/<Framework>.dico
```

`_copy_dictionaries_to_runtime` 的目标也是 `dictionary/<文件名>`。同名文件后写覆盖先写。Package 不能先后调用两个生成器再期望字典自动合并。

生成时只写一个文件。写入前调用现有纯函数：

1. `parse_dico` 解析 A、B、Host 三组记录。
2. `merge_dico_records` 拒绝同一个 `(late_type, interface)` 指向不同库。
3. `render_dico` 输出三列行。

记录内容沿用现有模板，不新增接口：

| 角色 | 行 |
|---|---|
| A | `<AFeature> CATIBuild lib<AModule>` |
| A | `<AFeature> CATIBuildShape lib<AModule>` |
| A | `<AFeature> CATIShapeFeatureProperties lib<AModule>` |
| B | `<BTool> CATINavigateObject lib<BModule>` |
| Host | `<HostAddin> CATIAfrGeneralWksAddin lib<HostModule>` |

B 不得出现三行 A 接口。Host 行只登记 Addin。此文件布局与当前复制函数兼容，本阶段不修改 `build.py`。

## 5. 会话划分

`run_catia_macro` 对一次调用使用 `detach=False`。探针宏在命令析构后调用 `CATIA.Quit`，进程随之结束。一次宏不能同时代表“保存”和“新进程重开”。

每个检查使用一次独立的 `run.py <workspace> --macro`：

| 次序 | 进程 | 宏做什么 | 命令写什么 |
|---|---|---|---|
| 1 | 新进程 | 启动创建命令；命令返回后保存 CATPart，再 `Quit` | `C1_coexist.json` |
| 2 | 新进程 | 打开第 1 次保存的文件，启动检查命令，再 `Quit` | `C2_process_restart.json` |
| 3 | 新进程 | 打开第 1 次保存的文件 | `C3_identify_a.json`、`C3_identify_b.json`、`C3_path_a.json`、`C3_path_b.json` |
| 4 | 新进程 | 打开第 1 次保存的文件 | `C3_modify_a.json` |
| 5 | 新进程 | 打开第 1 次保存的文件 | `C3_modify_b.json` |
| 6 | 新进程 | 打开磁盘副本 1，只删除 B | `C3_delete_b.json` |
| 7 | 新进程 | 打开磁盘副本 2，只删除 A | `C3_delete_a.json` |

`C2_document_restore` 不单独占一个进程。它只在第 2 次进程中、对象计数之前记录“文件曾关闭并被重新打开”。进程 id 与第 1 次不同，才同时满足 `C2_process_restart`。

副本由驱动在启动宏之前复制。删除命令不得自己复制，也不得打开另一项用过的文件。

宏路径和工作区路径不能含空格，因为 `mkrun -c` 会按空格截断。CATPart 路径写在宏内部，同样避免空格。

## 6. 谁写证据

不扩展 `HostLoadProbeCmd`。每个 package 命令的 `BuildGraph()` 只做一件事：执行该检查、写对应 JSON、调用 `RequestDelayedDestruction()`。

| 命令 | 允许做 | 禁止做 |
|---|---|---|
| `CreateCmd` | 创建并挂载 A、B，写 C1 | 保存、关闭、删除 |
| `InspectCmd` | 识别和构造 `CATPathElement` | 修改、删除 |
| `ModifyACmd` | 写 A 的一个属性并读回 | 修改 B |
| `ModifyBCmd` | 写 B 的一个属性并读回 | 修改 A |
| `DeleteACmd` | 删除 A 后重新计数 | 删除 B |
| `DeleteBCmd` | 删除 B 后重新计数 | 删除 A |

保存和 `CATIA.Quit` 留在宏里，并且位于命令析构之后。这是探针已经观察到的顺序，不是把全部验收塞进 `BuildGraph()`。

`CATPathElement.h` 在 `VisualizationBase`。路径检查只能证明规格路径，不能证明界面点击。

## 7. 命名

以 package 名 `Pkg` 为例，实际名称实施时再定，但形状保持如下：

| 对象 | 名称 |
|---|---|
| Framework | `PkgFw.edu` |
| A Module | `PkgAMod.m`，库 `libPkgAMod` |
| B Module | `PkgBMod.m`，库 `libPkgBMod` |
| Host Module | `PkgHostMod.m`，库 `libPkgHostMod` |
| A StartUp / Catalog / client id | `PkgAFeature` / `PkgACatalog.CATfct` / `PkgAClientId` |
| B StartUp / Catalog / client id | `PkgBTool` / `PkgBCatalog.CATfct` / `PkgBClientId` |
| 创建命令 | `StartCommand "PkgHostMod.PkgCreateCmd"` |

Host 不拥有 `.osm`。A 的父类型仍是 `MechanicalFormFeature` 并保留 `#backup_startup`。B 的父类型仍是 `MechanicalSet` 或 `MechanicalElement`，不复制 backup。

**element 模式的额外容器（2026-12-07 实测）**：B 的父类型为 `MechanicalElement` 时，R28 的 `CATIDescendants::Append` 挂 Part 根静默失败（返回 `S_OK`、不抛异常、子节点数不变）。因此 Host 在 element 模式下先实例化一个名为 `<BTool>Set` 的 `MechanicalSet` 容器（同 catalog、同 client id，在该 catalog 中声明于 element 特征行之后）并挂到 Part 根，再把 B 挂到容器下。`MountB` 在 element 下是三参数（`spTool, spPart, spContainer`），失败时容器与 B **两个都** `remove()`，不允许 Part 留下半挂载的一对。element 模式下 B 的父节点是容器而非 Part，这已在 `ab_coexistence_evidence_schema.md` §5 写成正式口径。

不使用 `I_simple`。证据命令不创建工具栏 Starter，因此图标不参与验收。NLS 只保留实际命令使用的 key，中文文件保持 GBK。

IdentityCard 仍由 `merge_prerequisites` 取并集。拓扑前置只从 A 的角色进入，`ObjectModelerNavigator` 只从 B 的角色进入。Host 角色只提供它直接调用的框架，包括探针里已有的 `System`、`ApplicationFrame`、`Dialog`、`DialogEngine`，以及第 2 节头文件所属的 `ObjectModelerBase`、`ObjectSpecsLegacy`、`MecModInterfaces`、`VisualizationBase`。

## 8. 实施前仍然不做

- 不把本节的链接库清单当成已经编译通过。它只是头文件归属和现有模板的交集，第一份 Host 实现仍需单独编译。

**已完成项（2026-12-07）**：package 工程已生成、编译并在 R28 实机通过 11 项；`package` 已加入 `SUPPORTED_MOUNT_MODES`；`evaluate_coexistence` 的汇总 PASS 封顶 `E4`，`framework_e5` 由 `evaluate_framework_e5` 对 11 项独立记录判定。详见 `ab_coexistence_evidence_schema.md` §9 与 §9.0。
