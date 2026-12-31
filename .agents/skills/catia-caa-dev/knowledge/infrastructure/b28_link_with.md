---
id: infra.b28_link_with
title: B28 链接库实测清单 (LINK_WITH)
category: knowledge
domain: infrastructure
keywords: [LINK_WITH, B28, lib, imakefile, 链接库, 库名漂移, MecModItf, CATCGMGeoMath, CATNewTopologicalObjects, JS0CTYP, JS0DSPA, 实体特征, 工具对象]
apis: []
requires: [infra.imakefile_advanced]
patterns: []
examples: []
release: [R28]
tags: [infrastructure, build, link, b28, verified]
---

# B28 链接库实测清单 (`LINK_WITH`)

本文是 `LINK_WITH` 的**唯一可信来源**。所有条目均为 **E1 级**：直接在
`C:\Program Files\Dassault Systemes\B28\win_b64\code\lib` 下用
`os.path.isfile(<name>.lib)` 实测，不依赖任何旧文档或官方示例的 `Imakefile.mk`。

**为什么需要本文**：早期 `CAADoc` 示例（2000~2007 年）的 `Imakefile.mk` 与 B28 实库
存在**库名漂移**。直接照抄会在链接阶段报 `LNK1104: cannot open file 'xxx.lib'`，
而编译阶段（`-c`）完全不报错——这是最容易误判为「代码有问题」的假故障。

---

## 1. 实测存在（E1）

### 1.1 A 类：Mechanical Form Feature（PartBody 内原生实体特征）

以下为本机实测存在的 `.lib`，是「StartUp + BuildShape + Build + 拓扑布尔 + 树挂载」链路的最小充分集：

| 库名 | 提供什么 | 何时必需 |
|---|---|---|
| `JS0GROUP` | 系统基础（`CATBaseUnknown`、`CATUnicodeString`、`LifeCycleObject`） | 始终 |
| `CATObjectModelerBase` | `CATIContainer` | 始终 |
| `CATObjectSpecsModeler` | `CATISpecObject`、`CATISpecAttribute` | 始终 |
| `ObjectSpecsModelerUUID` | 上述框架的静态 UUID 库 | **可选**（默认 A/B/Host 模板经 R28 E3+E4/C1~C3 消融实测非必需，仅当自定义代码显式引用仅存于该库的 `IID_*` 时加回） |
| `CATMecModInterfaces` | `CATIBuildShape`、`CATIShapeFeatureBody`、`CATIMfProcReport`、`CATIPrtProceduralView`、`CATIShapeFeatureProperties`、`CATIPrtPart`、`CATIPrtContainer` | 始终 |
| `CATMechanicalModeler` | `CATMmrShapeFeaturePropertiesAdapter`、`CATMmrAlgoConfigServices` | 实现 `CATIShapeFeatureProperties` 时 |
| `MechanicalModelerUUID` | 上述 UUID | 同上 |
| `CATGeometricObjects` | `CATBody`/`CATFace`/`CATEdge`/`CATDomain` 等拓扑对象 | 始终（建体） |
| `CATTopologicalOperators` | `CATCreateDynBoolean`（`CATDynBoolean.h`） | 后续特征布尔 |
| `CATTopologicalObjects` | `CATBody::AddDomain` 等体操作 | 首特征 `CreateBody+AddDomain` |
| `CATGMOperatorsInterfaces` | `CATDynOperatorDef.h` → 枚举 `CATDynBooleanType` | 用 `CATBoolUnion` 等枚举时 |
| `CATGMModelInterfaces` | `CATGeoFactory` 等几何模型接口 | 始终 |
| `CATMathematics` | `CATMathPoint`/`CATMathDirection` | 几何计算 |
| `CATMathStream` | 数学流（部分拓扑 API 依赖） | 建议带上 |
| `KnowledgeItf` | `CATICkeParm`（参数发布） | 参数暴露到 f(x) 时 |
| `CATVisualization` + `CATViz` | 3D 显示基础 | 需要可视化时 |
| `CATPartInterfaces` | `CATIPrtFactory`（原生特征创建） | 需要建原生 Pad/Hole 时 |
| `CATMecModUseItf` | `CATIMmiUseMechanicalTool` 等 UseItf | 查询 Part 结构时 |

> `CATMecModExtendItf` 与 `CATObjectModelerNavigator` 属 B 类，见 1.2。

### 1.2 B 类：Part 根节点下的独立工具对象

| 库名 | 提供什么 | 何时必需 |
|---|---|---|
| `CATMecModExtendItf` | `CATIMmiMechanicalSet`、`CATIMmiMechanicalSetServices` | 遍历/校验 MechanicalSet 聚合 |
| `CATObjectModelerNavigator` | `CATINavigateObject`（SpecTree 展示） | 自定义节点在树上的展开行为 |
| `CATGraphicProperties` | 图标/图形属性 | 自定义图标/显示 |
| `CATObjectModelerBase` / `CATObjectSpecsModeler` | 同上（`CATIDescendants` 在 `ObjectSpecsLegacy`，随 `CATObjectSpecsModeler` 提供；`ObjectSpecsModelerUUID` 为可选静态库，默认模板无需链接） | 始终 |

### 1.3 工作台 / UI（若含命令与对话框）

`JS0FM`、`CATApplicationFrame`、`CATDialogEngine`、`DI0PANV2`、`CATMechanicalModelerUI`、`MechanicalModelerUIUUID` —— 均在 B28 实测存在。

---

## 2. 实测不存在（E1，禁用）

| 库名 | 出现位置 | 真相 |
|---|---|---|
| `MecModItf` | `CAAPriBuildUserPad.m/Imakefile.mk` | **B28 无此 `.lib`**。`CATIBuildShape.h` 里 `#include "MecModItfCPP.h"` 是历史遗留命名，不代表存在该库 |
| `CATCGMGeoMath` | 多个早期示例 + 工作区 `CAADateStampSolidProtoCmd.m` | **B28 全盘 0 命中** |
| `CATNewTopologicalObjects` | `CAAPriBuildUserPad.m`、工作区 `Imakefile.mk` | **不存在**。B28 只有 `NewTopologicalObjectsUUID.lib`（UUID 库）与目录 `B28/NewTopologicalObjects/`，没有同名 `.lib` |
| `JS0CTYP` | 工作区 `CAADateStampSolidProtoCmd.m` | **不存在** |
| `JS0DSPA` | 工作区 `CAADateStampSolidProtoCmd.m` | **不存在** |
| `ObjectModeler` / `SpecsModeler` | `CAAMmrMultiMeasureAndMeasureSet.m/Imakefile.mk` | **不存在**（易与 `CATObjectModelerBase`/`CATObjectSpecsModeler` 混淆） |

> ⚠️ **路线图 3.3 节原有表述需修正**：旧版把 `CATNewTopologicalObjects` 列为「存在」、
> 把 `CATMmiUUID` 列为「废弃」。实测结果是 **`CATNewTopologicalObjects` 不存在**，
> 而 **`CATMmiUUID.lib` 存在**（类型库，通常无需显式链接）。以本文为准。

---

## 3. 可编译的最小 `LINK_WITH`

### 3.1 A 类（实体特征模块）

```makefile
BUILT_OBJECT_TYPE = SHARED LIBRARY

LINK_WITH = $(WIZARD_LINK_MODULES) \
            CATMathematics \
            CATMathStream \
            CATGeometricObjects \
            CATTopologicalOperators \
            CATTopologicalObjects \
            CATGMModelInterfaces \
            CATGMOperatorsInterfaces \
            CATObjectModelerBase \
            CATObjectSpecsModeler \
            CATMecModInterfaces \
            CATMechanicalModeler \
            MechanicalModelerUUID \
            CATPartInterfaces \
            KnowledgeItf \
            CATVisualization \
            CATViz
```

### 3.2 B 类（Part 根节点工具对象）

```makefile
BUILT_OBJECT_TYPE = SHARED LIBRARY

LINK_WITH = $(WIZARD_LINK_MODULES) \
            CATObjectModelerBase \
            CATObjectSpecsModeler \
            CATMecModInterfaces \
            CATMecModExtendItf \
            CATObjectModelerNavigator \
            CATGraphicProperties \
            CATMechanicalModeler \
            MechanicalModelerUUID \
            KnowledgeItf \
            CATVisualization \
            CATViz \
            CATMathematics
```

**不要**在 B 类里加 `CATTopologicalOperators` / `CATGeometricObjects`：B 类不产拓扑，多链接只会拖慢构建并掩盖误用。

---

## 4. 旧示例 / 工作区 `Imakefile.mk` 对照表

| 来源 | 错误库名 | 应替换为 |
|---|---|---|
| `CAAPriBuildUserPad.m/Imakefile.mk` | `MecModItf`、`CATMmiUUID`、`CATCGMGeoMath`、`CATNewTopologicalObjects` | 删除前三个的依赖；`CATMecModInterfaces` + `CATMechanicalModeler` 已覆盖 |
| `CAAMmrMultiMeasureAndMeasureSet.m/Imakefile.mk` | `ObjectModeler`、`SpecsModeler`、`CATTopologicalObjects BODYNOPE` | `CATObjectModelerBase`、`CATObjectSpecsModeler`、`CATTopologicalObjects` |
| 工作区 `CAADateStampSolidPrototype.edu/CAADateStampSolidProtoCmd.m/Imakefile.mk` | `CATCGMGeoMath`、`CATNewTopologicalObjects`、`JS0CTYP`、`JS0DSPA` | 全部删除 |

---

## 5. 自查命令（复制即用）

```bash
python -c "
import os
base = r'C:\Program Files\Dassault Systemes\B28\win_b64\code\lib'
for n in ['CATMecModInterfaces','CATNewTopologicalObjects','MecModItf','CATCGMGeoMath']:
    print(n, os.path.isfile(os.path.join(base, n + '.lib')))
"
```

判定规则：**只有输出 `True` 的库名才能写进 `LINK_WITH`**。写完后必须走
`python .agents/skills/catia-caa-dev/skills/build.py <module>` 编译验证（唯一合法入口），
不得裸跑 `mkmk`。

---

## 6. 证据等级

| 结论 | 等级 | 依据 |
|---|---|---|
| 1.1 / 1.2 中「存在」 | **E1** | `B28/win_b64/code/lib` 文件存在性实测 |
| 2 中「不存在」 | **E1** | 同上，全盘 glob 0 命中 |
| 3.1 / 3.2 片段可编译 | **E3（待实测）** | 需在隔离原型工程跑通 `build.py` 后升级为 E3 |
