---
id: mecmod.mechanical_set_and_element
title: MechanicalSet & MechanicalElement (Part 根节点工具对象)
category: knowledge
domain: mecmod
keywords: [MechanicalSet, MechanicalElement, CATIDescendants, Append, CATINavigateObject, CATIParmPublisher, CATI3DGeoVisu, Part 根节点, 工具对象, B类挂载, 非几何特征, SpecTree, 持久化]
apis: [CATIDescendants, CATINavigateObject, CATIParmPublisher, CATI3DGeoVisu, CATIVisProperties, CATIContextualSubMenu, CATIReplace, CATISelectShow, CATIMmiMechanicalSet, CATIMmiMechanicalSetServices, CATOsmSUHandler, CATISpecObject]
requires: [mecmod.mechanical_form_feature, mecmod.osm_catalog_and_insertion, mecmod.feature_patterns]
patterns: []
examples: []
release: [R19, R28]
tags: [mecmod, tool-object, mechanical-set, mechanical-element, part-root, persistence]
---

# MechanicalSet & MechanicalElement (Part 根节点工具对象)

**B 类挂载**：把自定义工具作为**独立对象**保存在 CATPart 中，显示在 **Part 根节点下**，
但**不参与** PartBody 的实体历史链、不产拓扑。

它与 A 类（`MechanicalFormFeature` 原生实体特征）是**两套不同的对象模型**，
不能互相替代。本文只记录 B 类；A 类见 `mecmod.mechanical_form_feature`。

---

## 1. 为什么需要 B 类

| 场景 | A 类合适 | B 类合适 |
|---|---|---|
| 生成真实几何 | ✔ | ✘ |
| 需要被后续 Fillet/Hole 引用 | ✔ | ✘ |
| 参与 PartBody 布尔历史链 | ✔ | ✘ |
| 保存分析结果 / 检查报告 | ✘（无几何会更新报错） | ✔ |
| 保存工具配置 / 运行记录 | ✘ | ✔ |
| 聚合一组子工具 | ✘ | ✔（`MechanicalSet`） |

> 把无几何产出的工具硬做成 `MechanicalFormFeature`，结果是**空壳特征 + Update 报错**。
> 这是 CADE 必须避免的选型错误。

---

## 2. 两个可选基类（E1，均在 `MechMod.feat`）

| StartUp | 继承自 | 用途 | 能否直接实例化 |
|---|---|---|---|
| `MechanicalSet` | `MechanicalRoot` | 容器型：聚合多个 `MechanicalSet` / `MechanicalElement`（无序） | **否**，必须派生 |
| `MechanicalElement` | `MechanicalFeature` | 单个非几何工具对象 | **否**，必须派生 |

**证据**：
- `CAAMmrMechanicalSet.htm`（B28 `CAADoc/Doc/online/CAAMmrTechArticles/`）：
  > "MechanicalSet is a 'base StartUp' ... It cannot be instantiated directly: it is only a derivable StartUp."
- `CAAMmrMechanicalElement.htm`：同上，`MechanicalElement` 亦为仅可派生。
- `.osm` 实例（E2，`CAAMmrMultiMeasureAndMeasureSetCatalog.osm`）：
  ```
  feature CAAMmrMultiMeasure#2 MechanicalElement#127@`MechMod.feat` #startup
          #backup_startup(FeatureBackUpMechaElem#128@`MechMod.feat`) {
      specobject FeatureToMeasure #in
      component BRepFeatureToMeasure #in
  }
  feature CAAMmrMeasureSet#12 MechanicalSet#129@`MechMod.feat` #startup
          #backup_startup(FeatureBackUpMechaSet#130@`MechMod.feat`) {
  }
  ```

**`#backup_startup(...)` 是 B 类的必要配置**：当用户环境缺少你的代码/目录时，
CATIA 用 backup StartUp 顶替，保证文档可打开而不损坏。官方说明：
> "A BackUp StartUp has been defined to support basic behaviors if code is not present."

---

## 3. 聚合位置规则（E2）

| 对象 | 可聚合到 |
|---|---|
| `MechanicalSet` 派生实例 | `MechanicalPart` 根节点，或另一个 `MechanicalSet` 实例 |
| `MechanicalElement` 派生实例 | `MechanicalPart` 根节点、`HybridBody`、几何集（GS）、`MechanicalSet` |

**禁止**：把 `MechanicalSet` 放进 PartBody 特征链；把两类对象当作 Shape Feature 参与提高/切除。

**来源**：`CAAMmrMechanicalSet.htm` "Insertion in Graph / Aggregation Rules"、
`CAAMmrMechanicalElement.htm` 同名章节。

---

## 4. 挂载方式：`CATIDescendants::Append`

```cpp
// E2：CAADoc/CAAMechanicalModeler.edu/CAAMmrMultiMeasureAndMeasureSetUI.m
//     src/CAAMmrMeasureSetStCmd.cpp  L81-92

CAAIMmrMultiMeasureAndMeasureSetFactory *pFactory = NULL;
HRESULT rc = hFeatCont->QueryInterface(IID_CAAIMmrMultiMeasureAndMeasureSetFactory,
                                       (void**) &pFactory);
if (SUCCEEDED(rc) && pFactory != NULL)
{
    CATISpecObject *pMeasureSetInstance = NULL;
    rc = pFactory->CreateMmrMeasureSet(&pMeasureSetInstance);   // 内部走 CATOsmSUHandler
    if (SUCCEEDED(rc) && pMeasureSetInstance != NULL)
    {
        // 关键一步：聚合到 Part 根节点
        CATIDescendants *hPartDescendants = NULL;
        // hPartDescendants 来自 Part 特征（示例中为 GetPart() / CATIPrtPart）
        hPartDescendants->Append(pMeasureSetInstance);
    }
    pFactory->Release();
    pFactory = NULL;
}
```

**与 A 类的关键差异**：

| | A 类 | B 类 |
|---|---|---|
| 实例化 | `CATOsmSUHandler::Instanciate` | **相同** |
| 树挂载 | `CATIPrtProceduralView::InsertInProceduralView(...)` | `CATIDescendants::Append(...)` |
| 挂载目标 | PartBody（in-work object 或显式 Body） | Part 根节点或父 Set |

> `CATIDescendants` 位于 `ObjectSpecsLegacy`（`@CAA2Usage U5`），实测方法：
> `Append` / `Prepend` / `AddChild(feat, position)` / `RemoveChild` / `GetPosition` /
> `ChangePosition` / `GetChildAtPosition` / `GetNumberOfChildren` /
> `GetDirectChildren(CATClassId, list)` / `GetAllChildren(CATClassId, list)`。

**实例化源（E2，`CAAEMmrMultiMeasureAndMeasureSetFactory.cpp` L210-216）**：
```cpp
CATUnicodeString StartupType  = "CAAMmrMeasureSet";
CATUnicodeString ClientId     = "CAAMmrUseCaseForMechanicalSetsAndElements";
CATUnicodeString StorageName  = "CAAMmrMultiMeasureAndMeasureSetCatalog.CATfct";
CATOsmSUHandler  MSSUHandler(StartupType, ClientId, StorageName);

CATISpecObject_var spMSInstance = NULL_var;
rc = MSSUHandler.Instanciate(spMSInstance, piContainerOnThis);  // piContainerOnThis = CATPrtCont
```

**失败必须回滚**（E2，同文件 L168-172）：
```cpp
if (FAILED(rc))
{
    // Deletes the feature instantiated because it won't be aggregated
    LifeCycleObject_var(*opMultiMeasureInstance)->remove();
}
```

---

## 5. 必须自行实现的行为

| 需求 | 接口 | 不实现的后果 |
|---|---|---|
| 树节点显示/展开子节点 | `CATINavigateObject` | Part 下不显示该节点，或子节点不展开 |
| 参数在 f(x) 中可见 | `CATIParmPublisher` + 用 `CATIDescendants::Append` 聚合参数 | 参数存在但用户在 f(x) 里看不到 |
| 3D 显示（可选） | `CATI3DGeoVisu` / `CATIVisProperties` | 默认**无**可视化；隐藏/显示命令默认被禁用 |
| 隐藏/显示（可选） | `CATISelectShow` | 默认实现会禁用 Hide/Show 命令 |
| 右键菜单（可选） | `CATIContextualSubMenu` | 有默认实现 |
| 替换（可选） | `CATIReplace` | 无替换能力 |
| 更新机制 | `CATIOsmUpdate` | **官方明确要求勿重新实现**（全局标准机制已提供） |

**官方原文（`CAAMmrMechanicalSet.htm`）**：
> "As we provided a global standard Update Mechanism, please, do not re-implement
> 'CATIOsmUpdate' Interface."

### `.dico` 注册示例（E2，`CAAMechanicalModeler.edu.dico`）

```
CAAMmrMultiMeasure                    CAAIMmrMultiMeasure                 libCAAMmrMultiMeasureAndMeasureSet
CAAMmrMultiMeasure                    CATIBuild                           libCAAMmrMultiMeasureAndMeasureSet
CAAMmrMultiMeasure                    CATIReplace                         libCAAMmrMultiMeasureAndMeasureSet
CAAMmrMultiMeasure                    CATI3DGeoVisu                       libCAAMmrMultiMeasureAndMeasureSet
CAAMmrMultiMeasure                    CATIVisProperties                   libCAAMmrMultiMeasureAndMeasureSet
CAAMmrMultiMeasure                    CATIEdit                            libCAAMmrMultiMeasureAndMeasureSetUI
CAAMmrMultiMeasure                    CATISelectShow                      libCAAMmrMultiMeasureAndMeasureSetUI
CAAMmrMeasureSet                      CATI3DGeoVisu                       libCAAMmrMultiMeasureAndMeasureSet
CAAMmrMeasureSet                      CATIVisProperties                   libCAAMmrMultiMeasureAndMeasureSet
CAAMmrMeasureSet                      CATISelectShow                      libCAAMmrMultiMeasureAndMeasureSetUI
CATPrtCont                            CAAIMmrMultiMeasureAndMeasureSetFactory       libCAAMmrMultiMeasureAndMeasureSet
```

> ⚠️ **重要观察**：官方在 `CAAMmrMultiMeasure`（`MechanicalElement` 派生）上**注册了 `CATIBuild`**，
> 但 `CAAMmrMeasureSet`（`MechanicalSet` 派生）上**没有**注册 `CATIBuild`。
> 这说明 `CATIBuild` 在 `MechanicalElement` 上**合法且可控**（用于计算"计算长度/面积/体积"这类
> 数值结果），但**不是** `CATIBuildShape`。
> **铁律**：B 类**绝不**注册 `CATIBuildShape` / `CATIShapeFeatureProperties`；
> `CATIBuild` 仅在"需要计算数值结果"时按需注册，且其实现**不产 `CATBody`**。
> 本文档不将 `CATIBuild` 列为 B 类必备项，CADE 生成器默认**不生成**它。

**注意最后一行**：工厂类挂在 `CATPrtCont` 上（DataExtension 到容器），
这是 CADE 生成 B 类创建入口时可直接复用的模式。

---

## 6. 默认行为清单（E2 摘要）

| 行为 | 默认是否支持 | 说明 |
|---|---|---|
| 新建/删除 | 是 | |
| 剪切/复制/粘贴 | 是 | 切 `MechanicalSet` 会连同聚合子对象一起切 |
| 重排序（Reorder） | 是 | `MechanicalSet` 无序但支持 `ReorderChildren` |
| 拖放（Drag'n Drop） | 是 | 遵循聚合规则 |
| Define In Work Object | `MechanicalSet` 可以；其下的 `MechanicalElement` **不可以** | |
| 3D 可视化 | **否** | 需自行实现 `CATI3DGeoVisu` |
| UDF / PowerCopy | **否** | 不支持 |
| 父/子关系 | **否**（默认） | 必须自建属性并赋值才会出现 |

---

## 7. 绝对禁止事项

1. **禁止**在 B 类上实现 `CATIBuildShape`（B 类没有 Topo C 概念；实现后 Update 会找不到几何）。
2. **禁止**在 B 类 `.dico` 中注册 `CATIShapeFeatureProperties`。
3. **禁止**用 `InsertInProceduralView` 挂载 B 类（那是 A 类 PartBody 插入机制）。
4. **禁止**用 `GetFather() != NULL` 作为 B 类挂载成功的证明——必须用
   `CATIDescendants::GetDirectChildren` 在**目标父节点**下查证。
5. **禁止**重新实现 `CATIOsmUpdate`。
6. **禁止**把 `MechanicalSet` 派生的实例聚合进 PartBody 特征链。
7. **禁止**在没有 `#backup_startup(...)` 的情况下发布 B 类 StartUp——缺代码环境会打开失败。

---

## 8. 与 A 类的共存设计

同一 CATPart 可以同时包含：

```
Part1
├── PartBody
│   ├── Pad.1
│   ├── CAADateStamp.1      ← A 类（MechanicalFormFeature）
│   └── Fillet.1
└── CADE Tools              ← B 类（MechanicalSet）
    ├── CAADateStamp Settings
    └── Engineering Assistant
```

**共存注意点**：
- 两类对象的**创建路径完全独立**：A 类走 `InsertInProceduralView`，B 类走 `Append`。
- 二者**不共享** `CATIShapeFeatureBody` 的 ResultIN/ResultOUT 链。
- B 类工具若想"记录 A 类特征的信息"，应通过**属性引用**（`specobject` 输入属性）
  指向 A 类特征，而不是试图进入其历史链。
- 验证时必须**分别**执行 A 类断言与 B 类断言（C1~C3 不得合并替代）。

---

## 9. 证据等级

| 结论 | 等级 | 依据 |
|---|---|---|
| `MechanicalSet` / `MechanicalElement` 存在且仅可派生 | **E1/E2** | `MechMod.feat` + `CAAMmrMechanicalSet.htm` / `CAAMmrMechanicalElement.htm` |
| 聚合位置规则 | **E2** | 同上技术文档 "Insertion in Graph / Aggregation Rules" |
| `CATIDescendants` 方法签名 | **E1** | `ObjectSpecsLegacy/PublicInterfaces/CATIDescendants.h`，`@CAA2Usage U5` |
| `Append` 挂载方式 | **E2** | `CAAMmrMeasureSetStCmd.cpp` L81-92 |
| `.osm` 语法与 `#backup_startup` | **E2** | `CAAMmrMultiMeasureAndMeasureSetCatalog.osm` |
| `.dico` 注册组合 | **E2** | `CAAMechanicalModeler.edu.dico` |
| 默认行为清单 | **E2** | `CAAMmrMechanicalSet.htm` "Default Behaviors" |
| 运行时实际挂载成功 | **未验证** | 需 Phase 4 用 Probe 实测（B1/B2） |
