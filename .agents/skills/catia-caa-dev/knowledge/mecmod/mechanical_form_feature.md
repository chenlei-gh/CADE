---
id: mecmod.mechanical_form_feature
title: Mechanical Form Feature (原生实体特征)
category: knowledge
domain: mecmod
keywords: [MechanicalFormFeature, form feature, solid feature, CATIBuildShape, CATIBuild, CATIShapeFeatureProperties, CATIPrtProceduralView, CATIShapeFeatureBody, CATIMfProcReport, TopoA, TopoB, TopoC, ResultIN, ResultOUT, PartBody, 实体特征, 原生特征, 特征历史链]
apis: [CATIBuildShape, CATIBuild, CATIShapeFeatureProperties, CATMmrShapeFeaturePropertiesAdapter, CATIPrtProceduralView, CATIShapeFeatureBody, CATIMfProcReport, CATIMfResultManagement, CATIMechanicalProperties, CATIUpdateError, CATMfErrUpdate]
requires: [mecmod.feature, mecmod.feature_patterns, mecmod.topology]
patterns: []
examples: []
release: [R19, R28]
tags: [mecmod, feature, solid, form-feature, startup, update]
---

# Mechanical Form Feature (原生实体特征)

自定义实体特征（Form Feature）是派生自 StartUp `MechanicalFormFeature` 的几何特征：它先由 `CATIBuildShape` 算出「自己的形状印模」（Topo C），再由 `CATIBuild` 把 Topo C 与前序实体 Topo A 做布尔，得到最终实体 Topo B。只有这条链路闭合，特征才真正进入 PartBody 的实体历史链，而不只是树上多一个节点。

> 证据标注：`E1` = 本机 `B28` 头文件实测；`E2` = 本机官方示例/官方技术文章实测；`E3` = 编译通过；`E4` = 运行时验证。本文所有接口与签名均为 **E1**，流程拆解为 **E2**（来源见文末）。

## 一句话定性

| 问题 | 答案 | 依据 |
|---|---|---|
| 谁定义「我是实体特征」？ | StartUp 派生自 `MechanicalFormFeature` | E2：`CAAPriFormFeature.CATfct` 反编译显示 `#isa(`CAAPriUserPad`)`，其模板来自 `MechMod.feat` |
| 谁算「我自己的形状」？ | `CATIBuildShape::BuildShape()` → Topo C | E1：`CATIBuildShape.h` L31-34 |
| 谁算「我和前序的合成结果」？ | `CATIBuild::Build()` → Topo B | E1：`CATIBuild.h` L38；E2：`CAAPriEBuild.cpp` L80-503 |
| 谁把我插进 PartBody？ | `CATIPrtProceduralView::InsertInProceduralView()` | E1：`CATIPrtProceduralView.h` L98；E2：`CAAPriUserPad.cpp` L134-135 |

## 接口职责边界（U3 / U4 / U5）

这是本能力最容易出错的地方：**不是所有接口都由你实现**。CAA 用 `@CAA2Usage` 标注了谁实现、谁调用。

| 接口 | 框架（E1） | `@CAA2Usage` | 你的角色 | 实现者 |
|---|---|---|---|---|
| `CATIBuildShape` | `MecModInterfaces` | **U5 必须实现** | 实现，只产出 Topo C | 你自己 |
| `CATIBuild` | `ObjectSpecsLegacy` | **U5 必须实现** | 实现，产出 Topo B | 你自己 |
| `CATIShapeFeatureProperties` | `MecModInterfaces` | **U4 继承适配器** | 继承 `CATMmrShapeFeaturePropertiesAdapter` 覆写 | 你自己 |
| `CATIPrtProceduralView` | `MecModInterfaces` | **U3 仅调用** | 只调 `InsertInProceduralView` / `Reorder` | 父 StartUp `MechanicalFormFeature` |
| `CATIShapeFeatureBody` | `MecModInterfaces` | **U3 仅调用** | 只调 `GetBodyIN` / `GetShape` / `GetResultOUT` | 父 StartUp |
| `CATIMfProcReport` | `MecModInterfaces` | **U3 仅调用** | 只调 `CreateProcReport` / `StoreProcReport` / `DeleteProcReport` | 父 StartUp |
| `CATIUpdateError` | `MecModInterfaces` | **U3 仅调用** | 只调 `SetUpdateError` / `UnsetUpdateError` | 父 StartUp |

> 判定规则（可直接机械执行）：头文件里 `@CAA2Usage U5` → 我要实现；`U4` → 我继承官方 Adapter；`U3` → 我绝不实现，也**绝不写进 `.dico`**。

## 拓扑模型：Topo A / Topo B / Topo C

必须区分三个体，而不是一个 `CATBody`：

```mermaid
flowchart LR
    A["Topo A<br/>前序实体<br/>(GetBodyIN)"] --> B["Topo B<br/>本特征最终结果<br/>(GetResultOUT)"]
    C["Topo C<br/>本特征局部印模<br/>(GetShape)"] --> B
    A -.->|首特征：无 Topo A| B
```

| 概念 | 获取方式（E1） | 语义 | 首特征时 |
|---|---|---|---|
| **Topo C** | `CATIShapeFeatureBody::GetShape("CATBody")` L104 | `BuildShape()` 产出的局部形状，写进 `Shape` 属性 | 必有 |
| **Topo A** | `CATIShapeFeatureBody::GetBodyIN("CATBody")` L134 | 前序特征的结果体，写进 `ResultIN` | **为 NULL** |
| **Topo B** | `CATIShapeFeatureBody::GetResultOUT()` L80 | 本特征结果，由 `Build()` 写进 `ResultOUT` | 由 Topo C 直接建 |

与之对应还有四个「属性/接口」层面的名字，不要和体混淆：

| 名字 | 层面 | 含义 |
|---|---|---|
| `ResultIN` | 属性 | 前序**特征**（不是体），经 `GetBodyINAttributes()[1]->GetSpecObject()` 取（E2：`CAAPriEBuild.cpp` L222-234） |
| `ResultOUT` | 属性 | 本特征的结果**特征**，经 `GetResultOUT()` 取 |
| `BodyIN` | 属性 | 前序体的输入声明 |
| `BodyOUT` | 属性 | 本特征体的输出声明，`GetBodyOUT("CATBody")` L95 |

> ⚠️ `CATIShapeFeatureBody` **没有 `GetResultIN()` 方法**（E1：`CATIShapeFeatureBody.h` L65-176 全方法列表核对，`method_index.py` 报 NOT-FOUND）。需要 ResultIN 特征时只能走 `GetBodyINAttributes()[1]->GetSpecObject()`。

## `CATIBuildShape` 返回值：`int`，不是 `HRESULT`

```cpp
// E1: MecModInterfaces/PublicInterfaces/CATIBuildShape.h L26-35
class ExportedByMecModItfCPP CATIBuildShape : public CATBaseUnknown
{
  CATDeclareInterface;
public:
  virtual int BuildShape() = 0;      // ← int，不是 HRESULT
};
```

**成功语义（E2 实证）**：

| 位置 | 代码 | 含义 |
|---|---|---|
| `CAAPriEBuild.cpp` L143-147 | `int val = piBuildShape->BuildShape(); if ( 0 == val ) rc = E_FAIL;` | **0 = 失败，非 0 = 成功** |
| `CAAPriEBuildShape.cpp` L99 | `int rcode = 1 ; //OK` | 初始化为 1 = OK |
| `CAAPriEBuildShape.cpp` L745-750 | `if ( FAILED(rc) ) { rcode = 0 ; } return rcode ;` | 失败才置 0 |

> ⚠️ **已知官方文档矛盾**：技术文章 `CAAMmrBuildIntegrating.htm` 在 “Update Error Management” 一节写作「The Build method returns S_OK and the BuildShape method returns **0**」。这与官方示例代码（L143-147）直接矛盾。**以示例代码为准：`1` 成功 / `0` 失败。** 按文章的写法实现会导致每次 Update 都被当作失败。

## `CATIShapeFeatureProperties`：继承 Adapter，不要裸写

```cpp
// E1: MecModInterfaces/PublicInterfaces/CATIShapeFeatureProperties.h
virtual int             IsAContextualFeature() const = 0;              // L87
virtual int             IsAFreeFormFeature()  const = 0;              // L104
virtual CATUnicodeString GetPolarity()        const = 0;              // L130
virtual CATLISTV(CATISpecObject_var) GiveMeYourFavoriteSketches() const = 0;   // L143
virtual CATLISTV(CATISpecObject_var) GiveMeYourBRepSpecifications() const = 0; // L151
virtual int             HasAnAxis() const = 0;                        // L156
virtual int             HasAnAxis(CATBaseUnknown_var iElt) const = 0;  // L161
virtual CATMathPlane    GetBoundingPlane(CATUnicodeString& iSide) const = 0;   // L166
virtual int             CanBePatterned() const = 0;                   // L178
```

适配器 `CATMmrShapeFeaturePropertiesAdapter`（`MechanicalModeler`，`@CAA2Usage U2`，E1）已实现全部 9 个方法，只需覆写 4 个（与文章一致）：

`GetPolarity()` / `GiveMeYourFavoriteSketches()` / `GiveMeYourBRepSpecifications()` / `CanBePatterned()`

- 默认 `GetPolarity()` 返回 `EltAdd`（加料）。减料特征必须覆写返回 `EltRemove`。
- `IsAContextualFeature()` / `IsAFreeFormFeature()` **不是**要你覆写的——语义由 StartUp 继承链决定。

## StartUp 继承：`MechanicalFormFeature#12@MechMod.feat`

`MechanicalFormFeature` 是**派生型 StartUp（Derivable=TRUE）**，不是可实例化的叶类型。E2 实证：`CATfctEditorAssistant -describe-as-osm` 反编译官方 `CAAPriFormFeature.CATfct` 得到

```
container `CATFeatCont` #root #uuid(...) {
    catalog_manager `MechMod.feat`
    catalog_manager `Literals.feat`
    feature `CAAPriUserPad_SAMPLES`#2 assemble(container uuid(...),feature uuid(...),"CATIA","DocId","::File:feat::MechMod.feat") #startup #isa(`CAAPriUserPad`) {
        #uuid= ...
        component `_FtrList` #list
        specobject `Profile` #in
    }
}
```

要点：自定义 StartUp 必须带 `component _FtrList #list`（过程视图脊柱）与输入 `specobject ... #in`，并通过 `assemble(...)` 挂到 `MechMod.feat` 的 `MechanicalFormFeature` 上。简写形式（工作区原型在用）：

```
feature CAADateStampSolidFeature MechanicalFormFeature#12@`MechMod.feat` #startup {
    specobject SpecRadius #in
    specobject ReliefDepth #in
    int ReliefType #in
}
```

> 两种写法都出现在真实工程里；`#12` 是该 StartUp 在 `MechMod.feat` 中的序号。详见 `knowledge/mecmod/osm_catalog_and_insertion.md`。

## 完整可运行骨架

以下为「派生自 `MechanicalFormFeature` 的最小可更新实体特征」三段式实现。参数读取用 `CATISpecAttrAccess`（E2：`CAAPriEBuildShape.cpp` L191-207）。

```cpp
//=====================================================================
// LocalInterfaces/MyUserPadShapeProps.h
// CATIShapeFeatureProperties —— 继承官方 Adapter（U4）
//=====================================================================
#include "CATMmrShapeFeaturePropertiesAdapter.h"
#include "CATUnicodeString.h"

class MyUserPadShapeProps : public CATMmrShapeFeaturePropertiesAdapter
{
public:
    MyUserPadShapeProps();
    virtual ~MyUserPadShapeProps();

    // 只覆写适配器文档列出的 4 个方法
    virtual CATUnicodeString             GetPolarity() const;                 // "EltAdd" / "EltRemove"
    virtual CATLISTV(CATISpecObject_var) GiveMeYourFavoriteSketches() const;
    virtual CATLISTV(CATISpecObject_var) GiveMeYourBRepSpecifications() const;
    virtual int                          CanBePatterned() const;
};

// src/MyUserPadShapeProps.cpp
#include "TIE_CATIShapeFeatureProperties.h"
CATImplementClass(MyUserPadShapeProps, DataExtension, CATBaseUnknown, MyUserPad);
TIE_CATIShapeFeatureProperties(MyUserPadShapeProps);

MyUserPadShapeProps::MyUserPadShapeProps()  {}
MyUserPadShapeProps::~MyUserPadShapeProps() {}

CATUnicodeString MyUserPadShapeProps::GetPolarity() const
{
    return CATUnicodeString("EltAdd");     // 加料特征；减料写 "EltRemove"
}

CATLISTV(CATISpecObject_var) MyUserPadShapeProps::GiveMeYourFavoriteSketches() const
{
    CATLISTV(CATISpecObject_var) lst;      // 默认空列表即可
    return lst;
}

CATLISTV(CATISpecObject_var) MyUserPadShapeProps::GiveMeYourBRepSpecifications() const
{
    CATLISTV(CATISpecObject_var) lst;
    return lst;
}

int MyUserPadShapeProps::CanBePatterned() const
{
    return 1;
}
```

```cpp
//=====================================================================
// src/MyUserPadBuild.cpp  —— CATIBuild（U5）
// 本节只放骨架，逐步拆解见 form_feature_build_guide.md
//=====================================================================
#include "MyUserPadBuild.h"
#include "TIE_CATIBuild.h"

#include "CATIBuildShape.h"
#include "CATIShapeFeatureBody.h"
#include "CATIMfProcReport.h"
#include "CATIGeometricalElement.h"
#include "CATIUpdateError.h"
#include "CATMfErrUpdate.h"
#include "CATMfBRepDefs.h"
#include "CATILinkableObject.h"
#include "CATDocument.h"
#include "CATIContainerOfDocument.h"
#include "CATGeoFactory.h"
#include "CATCGMJournalList.h"
#include "CATSoftwareConfiguration.h"
#include "CATDynBoolean.h"
#include "CATDynOperatorDef.h"
#include "CATBody.h"
#include "CATDomain.h"
#include "CATLISTV_CATBaseUnknown.h"
#include "CATListOfCATUnicodeString.h"

CATImplementClass(MyUserPadBuild, DataExtension, CATBaseUnknown, MyUserPad);
TIE_CATIBuild(MyUserPadBuild);

HRESULT MyUserPadBuild::Build()
{
    HRESULT rc = E_FAIL;

    CATIUpdateError          * piUpdateErrorOnThis = NULL;
    CATIGeometricalElement   * pIGeomEltOnResultOUT = NULL;
    CATIBuildShape           * piBuildShape = NULL;
    CATIMfProcReport         * piProcReport = NULL;
    CATGeoFactory            * piGeomFactory = NULL;
    CATDynBoolean            * pOperatorBool = NULL;
    CATSoftwareConfiguration * pSoftConfig = NULL;

    rc = QueryInterface(IID_CATIUpdateError, (void**)&piUpdateErrorOnThis);
    if (FAILED(rc)) return rc;              // 拿不到 CATIUpdateError，无法上报错误，直接退出

    CATTry
    {
        // -0- 先算 Topo C：BuildShape 返回 int，0 = 失败
        rc = QueryInterface(IID_CATIBuildShape, (void**)&piBuildShape);
        if (SUCCEEDED(rc))
        {
            int val = piBuildShape->BuildShape();
            if (0 == val) { rc = E_FAIL; }
            piBuildShape->Release();
            piBuildShape = NULL;
        }

        // -1- 清掉上次错误；非首特征时删掉旧 ResultOUT 的 scope
        if (SUCCEEDED(rc))
        {
            piUpdateErrorOnThis->UnsetUpdateError();

            CATIShapeFeatureBody * pIBodyOnThis = NULL;
            rc = QueryInterface(IID_CATIShapeFeatureBody, (void**)&pIBodyOnThis);
            if (SUCCEEDED(rc))
            {
                CATListValCATBaseUnknown_var * pListBodyIn = pIBodyOnThis->GetBodyIN("CATBody");
                CATISpecObject_var spResultOUT = pIBodyOnThis->GetResultOUT();
                pIBodyOnThis->Release();
                pIBodyOnThis = NULL;

                if (NULL != pListBodyIn)                 // 非首特征
                {
                    delete pListBodyIn;
                    pListBodyIn = NULL;

                    if (NULL_var != spResultOUT)
                    {
                        rc = spResultOUT->QueryInterface(IID_CATIGeometricalElement,
                                                        (void**)&pIGeomEltOnResultOUT);
                        if (SUCCEEDED(rc))
                        {
                            pIGeomEltOnResultOUT->DeleteScope();
                            pIGeomEltOnResultOUT->Release();
                            pIGeomEltOnResultOUT = NULL;
                        }
                    }
                }
            }
        }

        // -2- 取 Topo A / Topo C / ResultIN 特征
        CATIShapeFeatureBody * pIBodyOnThis = NULL;
        if (SUCCEEDED(rc))
        {
            rc = QueryInterface(IID_CATIShapeFeatureBody, (void**)&pIBodyOnThis);
        }

        CATISpecObject_var spResultIn;
        if (SUCCEEDED(rc))
        {
            CATListValCATISpecAttribute_var * pLstAttr = pIBodyOnThis->GetBodyINAttributes();
            if (NULL != pLstAttr)
            {
                CATISpecAttribute_var spAttr = (*pLstAttr)[1];   // 首元素即 ResultIN 属性
                if (NULL_var != spAttr)
                {
                    spResultIn = spAttr->GetSpecObject();
                }
                delete pLstAttr;
                pLstAttr = NULL;
            }
        }

        CATBody_var spBodyOnResultIn;        // Topo A，首特征时为空
        if (SUCCEEDED(rc))
        {
            CATListValCATBaseUnknown_var * pLst = pIBodyOnThis->GetBodyIN("CATBody");
            if (NULL != pLst)
            {
                spBodyOnResultIn = (*pLst)[1];
                delete pLst;
                pLst = NULL;
            }
        }

        CATBody_var spBodyOnThis;            // Topo C
        if (SUCCEEDED(rc))
        {
            CATListValCATBaseUnknown_var * pLst = pIBodyOnThis->GetShape("CATBody");
            if (NULL != pLst)
            {
                spBodyOnThis = (*pLst)[1];
                delete pLst;
                pLst = NULL;
            }
        }
        if (NULL != pIBodyOnThis) { pIBodyOnThis->Release(); pIBodyOnThis = NULL; }

        if (SUCCEEDED(rc) && NULL_var == spBodyOnThis)
        {
            CATMfErrUpdate * pErr = new CATMfErrUpdate();
            pErr->SetDiagnostic(1, CATUnicodeString("The feature has no shape."));
            CATThrow(pErr);                  // BuildShape 没产出 Topo C
        }

        // -3- 创建过程报告（Build 里 BoolOper = 1）
        if (SUCCEEDED(rc))
        {
            CATLISTV(CATBaseUnknown_var)   ListSpec;
            CATListOfCATUnicodeString      ListKeys;

            ListSpec.Append(this);
            ListKeys.Append(MfKeyNone);

            if (NULL_var != spBodyOnResultIn)     // 非首特征才追加前序
            {
                ListSpec.Append(spResultIn);
                ListKeys.Append(MfKeyNone);
            }

            rc = QueryInterface(IID_CATIMfProcReport, (void**)&piProcReport);
            if (SUCCEEDED(rc))
            {
                int BoolOper = 1;                 // 1 = 结果归 ResultOUT，不是特征本身
                piProcReport->CreateProcReport(ListSpec, ListKeys, BoolOper);
            }
        }

        // -4- 取几何工厂
        if (SUCCEEDED(rc))
        {
            CATILinkableObject * piLinkable = NULL;
            rc = QueryInterface(IID_CATILinkableObject, (void**)&piLinkable);
            if (SUCCEEDED(rc))
            {
                CATDocument * pDoc = piLinkable->GetDocument();   // 不要 Release
                if (NULL != pDoc)
                {
                    CATIContainerOfDocument * piContOfDoc = NULL;
                    rc = pDoc->QueryInterface(IID_CATIContainerOfDocument, (void**)&piContOfDoc);
                    if (SUCCEEDED(rc))
                    {
                        CATIContainer * piGeomCont = NULL;
                        rc = piContOfDoc->GetResultContainer(piGeomCont);
                        if (SUCCEEDED(rc))
                        {
                            rc = piGeomCont->QueryInterface(IID_CATGeoFactory, (void**)&piGeomFactory);
                            piGeomCont->Release();
                            piGeomCont = NULL;
                        }
                        piContOfDoc->Release();
                        piContOfDoc = NULL;
                    }
                }
                piLinkable->Release();
                piLinkable = NULL;
            }
        }

        // -5- 接拓扑日志 + 算法配置
        CATTopData TopData;
        if (SUCCEEDED(rc) && NULL != piProcReport)
        {
            CATCGMJournalList * pJournal = piProcReport->GetCGMJournalList();  // 不要 Release
            TopData.SetJournal(pJournal);

            pSoftConfig = new CATSoftwareConfiguration();
            TopData.SetSoftwareConfiguration(pSoftConfig);
        }

        // -6- 首特征 vs 后续特征
        CATBody * pResultBody = NULL;
        if (SUCCEEDED(rc))
        {
            if (NULL_var != spBodyOnResultIn)
            {
                pOperatorBool = CATCreateDynBoolean(piGeomFactory, &TopData,
                                                    CATBoolUnion,
                                                    spBodyOnResultIn, spBodyOnThis);
                if (NULL != pOperatorBool)
                {
                    pOperatorBool->Run();
                    pResultBody = pOperatorBool->GetResult();
                }
            }
            else
            {
                // 首特征：不能做布尔，直接把 Topo C 的 domain 搬进新体
                pResultBody = piGeomFactory->CreateBody();
                if (NULL != pResultBody)
                {
                    int NbDomain = spBodyOnThis->GetNbDomains();
                    for (int i = 1; i <= NbDomain; i++)
                    {
                        CATDomain * pDomain = spBodyOnThis->GetDomain(i);
                        pResultBody->AddDomain(pDomain);
                    }
                }
            }
        }

        // -7- 存过程报告（Copy + BoolOper=1）
        if (SUCCEEDED(rc) && NULL != piProcReport)
        {
            if (NULL != pResultBody)
            {
                int BoolOper = 1;
                piProcReport->StoreProcReport(pResultBody, Copy, BoolOper);
            }
            else
            {
                CATMfErrUpdate * pErr = new CATMfErrUpdate();
                pErr->SetDiagnostic(1, CATUnicodeString("Error during boolean operation."));
                CATThrow(pErr);
            }
        }

        // -8- 清理
        if (NULL != pOperatorBool)          { delete pOperatorBool;  pOperatorBool = NULL; }
        if (NULL != piUpdateErrorOnThis)    { piUpdateErrorOnThis->Release(); piUpdateErrorOnThis = NULL; }
        if (NULL != piProcReport)           { piProcReport->Release();        piProcReport = NULL; }
        if (NULL != pSoftConfig)            { pSoftConfig->Release();         pSoftConfig = NULL; }
        if (NULL != piGeomFactory)          { piGeomFactory->Release();       piGeomFactory = NULL; }
    }
    CATCatch(CATMfErrUpdate, pUpdateError)
    {
        if (NULL != piUpdateErrorOnThis)
        {
            piUpdateErrorOnThis->SetUpdateError(pUpdateError);
            piUpdateErrorOnThis->Release();
            piUpdateErrorOnThis = NULL;
        }
        if (NULL != piBuildShape)             { piBuildShape->Release();  piBuildShape = NULL; }
        if (NULL != pIGeomEltOnResultOUT)     { pIGeomEltOnResultOUT->Release(); pIGeomEltOnResultOUT = NULL; }
        if (NULL != piProcReport)             { piProcReport->DeleteProcReport(); piProcReport->Release(); piProcReport = NULL; }
        if (NULL != pSoftConfig)              { pSoftConfig->Release();   pSoftConfig = NULL; }
        if (NULL != pOperatorBool)            { delete pOperatorBool;     pOperatorBool = NULL; }
        if (NULL != piGeomFactory)            { piGeomFactory->Release(); piGeomFactory = NULL; }
        CATRethrow;
    }
    CATCatch(CATError, pError)
    {
        CATMfErrUpdate * pErrorToThrow = new CATMfErrUpdate();
        pErrorToThrow->SetDiagnostic(1, pError->GetNLSMessage());
        ::Flush(pError);

        if (NULL != piUpdateErrorOnThis)
        {
            piUpdateErrorOnThis->SetUpdateError(pErrorToThrow);
            piUpdateErrorOnThis->Release();
            piUpdateErrorOnThis = NULL;
        }
        if (NULL != piBuildShape)             { piBuildShape->Release();  piBuildShape = NULL; }
        if (NULL != pIGeomEltOnResultOUT)     { pIGeomEltOnResultOUT->Release(); pIGeomEltOnResultOUT = NULL; }
        if (NULL != piProcReport)             { piProcReport->DeleteProcReport(); piProcReport->Release(); piProcReport = NULL; }
        if (NULL != pSoftConfig)              { pSoftConfig->Release();   pSoftConfig = NULL; }
        if (NULL != pOperatorBool)            { delete pOperatorBool;     pOperatorBool = NULL; }
        if (NULL != piGeomFactory)            { piGeomFactory->Release(); piGeomFactory = NULL; }
        CATThrow(pErrorToThrow);
    }
    CATEndTry;

    return rc;
}
```

```cpp
//=====================================================================
// 命令层：实例化 + 挂进 PartBody（E2: CAAPriUserPad.cpp L119-135）
//=====================================================================
CATISpecObject_var CreateMyUserPad(const CATIContainer_var& ispPrtCont)
{
    CATOsmSUHandler suHandler("MyUserPad",                     // StartUp late type
                              "MYAPP",                         // client id
                              "MyFormFeature.CATfct");         // 目录名
    CATISpecObject_var spUserPad;
    HRESULT rc = suHandler.Instanciate(spUserPad, ispPrtCont, CATUnicodeString("MyUserPad.1"));
    if (FAILED(rc) || NULL_var == spUserPad) return NULL_var;

    // NULL_var = 插入到当前 in-work object
    CATIPrtProceduralView_var spProcView(spUserPad);
    if (NULL_var != spProcView)
    {
        spProcView->InsertInProceduralView(NULL_var);
    }
    return spUserPad;
}
```

## 常见误区（会直接导致「树上有个节点但实体不成立」）

| 误区 | 真相 | 判定方法 |
|---|---|---|
| 用 `GetFather()` 非空证明进了历史链 | 父指针只能说明聚合关系，不说明参与过程视图 | 用 `CATIShapeFeatureBody::GetPreviousShape()` / `GetNextShape()` |
| 实现 `CATIPrtProceduralView` 并登记 `.dico` | 它是 U3，由父 StartUp 提供 | 头文件 `@CAA2Usage U3` |
| 把 GSD 的 `CATIGSMProceduralView` 当成 Part Design 的 | 两套完全不同的接口，框架不同 | 看框架：`MecModInterfaces` vs GSD 框架 |
| 把 Topo A / B / C 合并成一个 `CATBody` | 三者生命周期与归属不同，混用会破坏 scope 与通用命名 | 各自用对应的 getter/setter |
| 首特征也走 `CATCreateDynBoolean` | 首特征无 Topo A，必须 `CreateBody + AddDomain` | `GetBodyIN("CATBody")` 为 NULL |
| 按 `HRESULT` 处理 `BuildShape()` | 返回 `int`，`1` 成功 `0` 失败 | 见上文返回值表 |
| 用 `IsInactivate()` 调 `CATIMechanicalProperties` | 真实方法名是 **`IsInactive()`**（E1：`CATIMechanicalProperties.h` L51） | 官方文章写作 `IsInactivate` 是文档笔误 |

## 相关接口速查

| 接口 | 关键方法（E1 实测行号） |
|---|---|
| `CATIShapeFeatureBody` | `GetResultOUT()` L80、`GetBodyOUT(CATClassId)` L95、`GetShape(CATClassId)` L104、`SetBodyOUT` L109/L114、`SetShape` L119/L124、`GetBodyIN(CATClassId)` L134、`SetBodyIN` L139/L144、`GetBodyINAttributes()` L152、`GetNextShape()` L158、`GetPreviousShape()` L163、`ListPreviousShapeFeatures()` L168、`ListNextShapeFeatures()` L173 |
| `CATIMfProcReport` | `CreateProcReport(...)` L119-122、`StoreProcReport(...)` L151-153、`DeleteProcReport()` L161、`GetCGMJournalList()` L170、`InsertCGMJournalList()` L178、`GetGeoFactoryFromFeature()` L191、`InactivateResult(int=0)` L217、`SetProcTranslateRule(...)` L230 |
| `CATIPrtProceduralView` | `Reorder(iDestination)` L67、`InsertInProceduralView(iDestination=NULL_var)` L98 |
| `CATIMfResultManagement` | `CreateScopeResult(CATBody*)` L73、`CreateScopeResult(CATBody*, CATLISTP(CATCell)*, CATListOfCATUnicodeString*)` L86、`DeleteScopeResult()` L94 —— **仅用于「无过程报告」的 datum 特征**，Form Feature 一律走 ProcReport |
| `CATIUpdateError` | `SetUpdateError(CATMfErrUpdate*)` L61、`UnsetUpdateError()` L69、`GetUpdateError()` L84 |
| `CATMmrAlgoConfigServices` | `GetConfiguration(feature, config&, isToStore&)` L167、`StoreConfiguration(feature, config)` L225 |

## 枚举与常量真实位置

| 名称 | 真实头文件（E1） | 值 |
|---|---|---|
| `CATMfStoreProcReportType` | `MecModInterfaces/PublicInterfaces/CATMfReportDefs.h` L21 | `{ Copy, NoCopy }` |
| `CATDynBooleanType` | **`GMOperatorsInterfaces/PublicInterfaces/CATDynOperatorDef.h`** L25-26 | `{ CATBoolNone, CATBoolUnion, CATBoolIntersection, CATBoolRemoval }` |
| `MfKeyNone` / `MfKeyExtrudedFrom` / `MfKeyTop` / `MfKeyBottom` … | **`MecModInterfaces/PublicInterfaces/CATMfBRepDefs.h`** L34-56 | `extern const CATUnicodeString` |
| `MfShapeFeature` / `MfFormFeature` / `MfContextualFeature` / `MfGeom3D` | `MecModInterfaces/PublicInterfaces/CATMfDefs.h` L23-38 | `extern const CATUnicodeString`（只有这 4 个） |

> `CATDynBooleanType` **不在** `TopologicalOperators` 框架；`MfKey*` 常量 **不在** `CATMfDefs.h`。这两处是旧文档最常见的错位。

## AI 生成规则

- [ ] 自定义 StartUp 必须派生自 `MechanicalFormFeature`，目录条目含 `component _FtrList #list`
- [ ] `CATIBuildShape` 与 `CATIBuild` 分别放在独立 DataExtension 类，用 `TIE_CATIBuildShape` / `TIE_CATIBuild` 绑定
- [ ] `BuildShape()` 声明为 `int`，成功 `return 1`，失败 `return 0`；**不要**写成 `HRESULT`
- [ ] `CATIShapeFeatureProperties` 继承 `CATMmrShapeFeaturePropertiesAdapter`，只覆写 `GetPolarity` / `GiveMeYourFavoriteSketches` / `GiveMeYourBRepSpecifications` / `CanBePatterned`
- [ ] `CATIPrtProceduralView` / `CATIShapeFeatureBody` / `CATIMfProcReport` / `CATIUpdateError` **只调用不实现**，且**不写进 `.dico`**
- [ ] `.dico` 只登记 `CATIBuild`、`CATIBuildShape`、`CATIShapeFeatureProperties` 三类（以及按需的 `CATIMechanicalCCP`）
- [ ] Topo C 用 `GetShape("CATBody")`，Topo A 用 `GetBodyIN("CATBody")`，Topo B 用 `GetResultOUT()`
- [ ] 需要 ResultIN 特征时用 `GetBodyINAttributes()[1]->GetSpecObject()`，不要找 `GetResultIN`
- [ ] `CreateProcReport` / `StoreProcReport` 的 `BoolOper`：`Build()` 里传 `1`，`BuildShape()` 里传 `0`
- [ ] 首特征走 `piGeomFactory->CreateBody()` + `GetNbDomains()`/`GetDomain(i)`/`AddDomain()`，**不要**调用布尔算子
- [ ] 后续特征走 `CATCreateDynBoolean(factory, &TopData, CATBoolUnion|CATBoolRemoval|CATBoolIntersection, TopoA, TopoC)`
- [ ] `CATCatch(CATError, ...)` 里必须 `new CATMfErrUpdate` 转换、`::Flush(pError)`、`CATThrow`
- [ ] 每个 `CATCatch` 必须清理 `piProcReport->DeleteProcReport()`、`delete pOperatorBool`、`Release()` 所有接口指针
- [ ] 判定特征是否被禁用用 `CATIMechanicalProperties::IsInactive()`，**不是** `IsInactivate()`
- [ ] 命令层用 `CATOsmSUHandler::Instanciate` 生成实例，再 `InsertInProceduralView(NULL_var)` 挂树
- [ ] 禁止用 `GetFather()` 非空当「已进入 PartBody 历史链」的证据

## 证据来源

| 编号 | 来源 |
|---|---|
| E1 | `B28/MecModInterfaces/PublicInterfaces/{CATIBuildShape,CATIShapeFeatureProperties,CATIPrtProceduralView,CATIShapeFeatureBody,CATIMfProcReport,CATIUpdateError,CATIMechanicalProperties,CATIMfResultManagement,CATMfBRepDefs,CATMfDefs,CATMfReportDefs}.h`、`B28/ObjectSpecsLegacy/PublicInterfaces/CATIBuild.h`、`B28/MechanicalModeler/PublicInterfaces/CATMmrShapeFeaturePropertiesAdapter.h`、`B28/GMOperatorsInterfaces/PublicInterfaces/CATDynOperatorDef.h`、`B28/TopologicalOperators/PublicInterfaces/CATDynBoolean.h`、`B28/GMModelInterfaces/PublicInterfaces/{CATBody,CATTopObject}.h`、`B28/GeometricObjects/PublicInterfaces/CATGeoFactory.h` |
| E2 | `B28/CAADoc/CAAPartInterfaces.edu/CAAPriBuildUserPad.m/src/{CAAPriEBuild,CAAPriEBuildShape}.cpp`、`.../CAAPriBuildUserPadMain.m/src/CAAPriUserPad.cpp`、`B28/CAADoc/Doc/online/CAAMmrTechArticles/CAAMmrBuildIntegrating.htm`、`B28/CAADoc/CAAPartInterfaces.edu/CNext/resources/graphic/CAAPriFormFeature.CATfct`（经 `CATfctEditorAssistant -describe-as-osm` 反编译） |
