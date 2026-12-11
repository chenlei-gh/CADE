---
id: mecmod.brep_featurize_from_cells
title: BRep Featurization from Topological Cells (从拓扑 Cell 造 BRep 特征)
category: knowledge
domain: mecmod
keywords: [BRep, featurize, FeaturizeF, FeaturizeR, CATBRepDecode, CATIFeaturize, CATIREdge, CATIMfRedge, CATIMfFedge, CreateSolidFillet, selecting object, 手工合成 BRep, 消费拓扑边, CATIBRepAccess, CATIMmiUseFeaturize]
apis: [CATBRepDecode, CATIFeaturize, CATIBRepAccess, CATIREdge, CATIMfRedge, CATIBodyRequest, CATIShapeFeatureBody, CATIPrtFactory, CATIMmiUseFeaturize, CATIMmiUseMfBRep, CATIPrtPart]
frameworks: [MecModInterfaces, MechanicalModeler, PartInterfaces, CATMecModUseItf]
requires: [mecmod.topology, mecmod.feature]
patterns: []
examples: []
release: [R28]
tags: [mecmod, brep, featurize, b28_verified, negative_result]
---

# BRep Featurization from Topological Cells (从拓扑 Cell 造 BRep 特征)

用 `CATBRepDecode` 从 `CATBody` 的拓扑 cell 手工合成 selecting object，再调 `CATIFeaturize::FeaturizeF/R` 造 BRep 特征。**本文档记录的核心是一条 B28 实测的否定结论**：这条路径在「实体特征的任意拓扑边」上全程失败，且失败点唯一且稳定。

## 证据边界 (Evidence Scope)

- **测试环境**：CATIA V5 R2018 / B28，自定义实体特征 `CAADateStampFeature`（`MechanicalFormFeature` 派生，140 面 / 369 边）
- **实测场景**：非交互命令（`CATStateCommand::BuildGraph()`）内，无 Selection Agent、无用户选择上下文
- **适用说明**：结论限定在**上述场景**。官方样例在同一 API 上是成功的（见下），差别在输入几何类型与调用上下文，**不要**把本结论外推为「`FeaturizeF` 不可用」。

---

## 1. 实测结论：断点唯一且确定

369 条边，每条都跑完整漏斗：

| 阶段 | 实测 | 判定 |
|---|---|---|
| `CATBody::GetAllCells(edges, 1)` | 369 | 边不空 |
| `CATBRepDecode(cell, support)` | 369/369 成功 | decode 没问题 |
| QI `CATIFeaturize` | 369/369 成功 | 接口可达 |
| **QI `CATIREdge`** | **369/369 成功** | **类型完全正确** |
| `FeaturizeF()` / `FeaturizeF(iMode)` | **369/369 NULL** | ❌ |
| `FeaturizeR()` / `FeaturizeR(iMode)` / `FeaturizeR(support)` | **369/369 NULL** | ❌ |
| `FeaturizeBorder()` / `FeaturizeWire()` | **369/369 NULL** | ❌ |
| QI `CATIPrtFactory` | 成功 | 工厂可达 |

**没有任何一条边成功过**（`first_non_null_edge=0`），全部调用均未抛异常（`threw=0`）——是干净的 NULL 返回，不是失败路径。

## 2. 已排除的变量（不要再试）

四轮对照实验逐个排除，每个都是 369 条边全量计数：

| 假设 | 实测 | 结论 |
|---|---|---|
| support 换成父 Body 的 `CATIBodyRequest::GetResults("")[1]` | decode 369/369 成功，`FeaturizeF` 369/369 NULL | ❌ 排除 |
| support 换成特征自己的 `CATIShapeFeatureBody::GetResultOUT()` | decode 369/369 成功，`FeaturizeF` 369/369 NULL | ❌ 排除 |
| 官方精确配对（父 Body 的 cell + 父 Body 的 support） | `pair_decode_ok=369`，`pair_f_null=369` | ❌ 排除 |
| 父 Result 就是特征自身（对照是否空操作） | `father_is_self=0`（不同对象） | 对照有效 |
| decode 产物类型错配 | `as_redge=369`，`as_rsur/fvertex/border/wire` 全 0 | ❌ 排除，类型全对 |
| `SetCurrentFeature` 顺序（先设 vs 后设） | `ctx_set_failed=0 ctx_restored=1`，仍 369/369 NULL | ❌ 排除 |

**输入侧变量已穷尽**：3 种 support × 2 种 cell 来源 × 7 个 featurize 重载 × 2 种 current-feature 时序，无一成功。

## 3. ⚠️ 官方样例类比的陷阱（本条最易误用）

`CATIFeaturize.h` L84-92 写明返回类型取决于输入接口（`CATIREdge` → `CATIMfFedge`），实测输入确实是 `CATIREdge`，却仍返回 NULL。**官方样例成功不代表这条路在任意边上可用**：

| 官方样例 | 实际输入几何 | 成功原因 |
|---|---|---|
| `CAAMmrRetrieveCornerAndVectorsFromPad` L164-176 | 轴系统 Pad 的**一个角点 + 相邻三条边**（先挑出与角点相连的边） | 特定拓扑位置，非任意边 |
| `CAAMmrTestBRep` L230-243 | 轴系统的**平面** Rsur（`GetPlaneBRepAccess`） | 平面，不是实体边 |

两个样例都**不是**「实体特征的任意拓扑边」。把「官方用 `FeaturizeF` 成功」当成「换成 `FeaturizeF` 就能修好」的依据，是错误推理 —— 探针的 369 条任意边与官方输入不是同一类几何。

另注意：两个样例的 cell 与 support **都取自父 Tool/Body 的 Result 特征**（`GetFather()` → `CATIBodyRequest::GetResults("")[1]` → `GetBodyResult()` → `GetAllCells` → `CATBRepDecode`），而非特征自身。但实测把探针改成这个精确配对同样全失败，所以「照抄官方取 support 的方式」不是解法。

## 4. 旧接口 vs 现代接口

`CATIFeaturize`（MecModInterfaces，1999）是旧接口。同一样例的现代版 `CAAV5V6MmrTestBRep`（2012，L443-449）已改用 `CATIMmiUseFeaturize`（CATMecModUseItf）：

```cpp
// 旧：返回 CATISpecObject_var，NULL 表示失败
CATISpecObject_var MFPlane = pIFeaturizeOnPlane->FeaturizeF();
if (NULL_var == MFPlane) return 1;

// 现代：HRESULT + 出参
CATIMmiUseMfBRep_var MFPlane;
pIFeaturizeOnPlane->Featurize(MFPlane);   // CAAV5V6MmrTestBRep L448-451
if (NULL_var == MFPlane) return 1;
```

`CATIMmiUseFeaturize::Featurize` 有 4 个重载，全部是 `HRESULT` + `CATIMmiUseMfBRep_var&` 出参形式。**引入成本**：属 `CATMecModUseItf` 框架，需在 `IdentityCard.xml` 声明 prerequisite 并在 `Imakefile.mk` 的 `LINK_WITH` 加 `CATMecModUseItf`（官方 `CAAV5V6MmrAxisSystemBRep.m/Imakefile.mk` 在 V5R23 分支即如此链接）。

`CATIMmiUseMfBRep` 只有 3 个方法（`IsAIntersectionBRep` / `GetBRepBuildType` / `GetBody`），**不继承 `CATISpecObject`**，没有 `Update()`。

## 5. ⚠️ 文档与实现不符的两处（核实过，不要照文档写）

| 文档说法 | 头文件实际 |
|---|---|
| `CATIPrtFactory::CreateSolidFillet` L423-424 / L475-476：入参应是由 **`CATIMmiBRepFactory`** 创建的 `CATIMfRedge` / `CATIMfRsur` | `CATIMmiBRepFactory` **只有 3 个方法**：`CreateMfPointOnEdge` ×2、`CreateMfIntersectionEdge`。**没有 `CreateMfRedge` / `CreateMfRsur`**。工厂名已过时 |
| `CATIFeaturize::FeaturizeR(iMode)` L142-156 的「Legal values」列表 | 列表**不含** `MfRelimitedFeaturization`，但官方样例 `CAAEGSMFeaturesSplReplace` L592-594 照用。文档不完整，非运行时拒绝 |

`CreateSolidFillet` 在整个 CAADoc **零官方样例**（`usecase_snippet.py --symbol CreateSolidFillet` → NOT-FOUND）。「原生 fillet 消费手工合成 BRep」这条路没有官方先例可对照。

## 6. AI 生成规则

- [ ] 手工合成 BRep 喂给下游特征前，先确认输入几何类型与官方样例同类（平面 Rsur / 角点相邻边 ≠ 任意实体边）
- [ ] 不要因为「官方样例用 `FeaturizeF` 成功」就推断换用 `FeaturizeF` 能修好失败 —— 先比对输入几何类别
- [ ] 诊断时逐阶段计数（decode / QI featurize / **QI 输入类型** / 各 featurize 重载 / 异常），不要用合并的「没有可用边」字符串
- [ ] 怀疑 support 时，官方精确配对是「父 Body Result 的 cell + 父 Body Result 的 support」同源配对；**不要**用「特征自身的 cell + 父 Body 的 support」这种官方从不使用的混合配对
- [ ] 对照实验必须验证候选对象与基线**不是同一个对象**（如 `father_is_self`），否则对照是空操作
- [ ] 用现代接口前先确认目标框架已在 `IdentityCard.xml` + `Imakefile.mk` 声明
- [ ] 不要照 `CreateSolidFillet` 文档去找 `CATIMmiBRepFactory::CreateMfRedge` —— 该方法不存在

## 7. 未验证 / 待查

- **现代接口是否解法未测**：`CATIMmiUseFeaturize::Featurize` 在实体特征任意边上是否成功，本次未验证（需跨框架改动）
- **失败根因未定位**：输入类型正确、support 正确、无异常，仍全 NULL。可能是非交互上下文缺少 selecting object 所需的运行时状态，也可能是实体特征任意边本就不支持 featurization —— **两者均未证实**
- **`FeaturizeF` 产物能否 QI 成 `CATIMfRedge` 未测**：因 `featurized_f=0`，`fedge_qi_redge=0`，这个下游卡点从未真正触发
