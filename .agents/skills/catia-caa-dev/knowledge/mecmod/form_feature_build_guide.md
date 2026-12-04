---
id: mecmod.form_feature_build_guide
title: Form Feature Build Guide (BuildShape 与 Build 拆解)
category: knowledge
domain: mecmod
keywords: [CATIBuildShape, CATIBuild, BuildShape, Build, TopoA, TopoB, TopoC, CATCreateDynBoolean, CreateBody, AddDomain, StoreProcReport, CreateProcReport, CATMfErrUpdate, 首特征, 后续特征, 布尔运算, 过程报告, 通用命名]
apis: [CATIBuildShape, CATIBuild, CATIShapeFeatureBody, CATIMfProcReport, CATCreateDynBoolean, CATGeoFactory, CATBody, CATTopData, CATCGMJournalList, CATSoftwareConfiguration, CATIUpdateError, CATMfErrUpdate]
requires: [mecmod.mechanical_form_feature, mecmod.topology]
patterns: []
examples: []
release: [R19, R28]
tags: [mecmod, build, boolean, proc-report, update]
---

# Form Feature Build Guide (BuildShape 与 Build 拆解)

本文按官方 `CAAPriEBuild.cpp`（Build）与 `CAAPriEBuildShape.cpp`（BuildShape）的真实执行顺序逐段拆解，给出可直接照抄的分支条件、参数值与清理顺序。

> 证据标注：`E2` = 本机官方示例源码；`E1` = 本机头文件。行号均指 `B28/CAADoc/CAAPartInterfaces.edu/CAAPriBuildUserPad.m/src/` 下的原始文件。

## 一、两个方法的职责分工

```mermaid
flowchart TD
    U["CATIA Update 调度"] --> B["CATIBuild::Build()"]
    B -->|"第一步 QueryInterface CATIBuildShape<br/>调用 BuildShape()"| S["CATIBuildShape::BuildShape()"]
    S --> S1["读取自身参数"]
    S1 --> S2["拓扑算子生成 Topo C"]
    S2 --> S3["CreateProcReport BoolOper=0"]
    S3 --> S4["StoreProcReport(TopoC, NoCopy, 0)"]
    S4 --> B
    B --> B1["GetShape → Topo C<br/>GetBodyIN → Topo A"]
    B1 --> B2{"Topo A 是否为空"}
    B2 -->|"空：首特征"| B3["CreateBody + AddDomain"]
    B2 -->|"非空：后续特征"| B4["CATCreateDynBoolean"]
    B3 --> B5["StoreProcReport(TopoB, Copy, 1)"]
    B4 --> B5
```

| | `BuildShape()` | `Build()` |
|---|---|---|
| 接口框架 | `MecModInterfaces`（E1） | `ObjectSpecsLegacy`（E1） |
| 返回类型 | **`int`**，`1`=OK / `0`=FAIL（E2 L99/L143-147） | `HRESULT`（E1 L38） |
| 产出 | Topo C（写 `Shape` 属性） | Topo B（写 `ResultOUT` 属性） |
| `CreateProcReport` 的 `BoolOper` | **`0`**（E2 L380） | **`1`**（E2 L348） |
| `StoreProcReport` 类型参数 | **`NoCopy`**（E2 L529） | **`Copy`**（E2 L492） |
| 输入规格列表 | Profile 等 `#in` 参数，键 `MfKeyExtrudedFrom`（E2 L362-363） | `this` + 前序，键 `MfKeyNone`（E2 L323-332） |
| 是否处理前序实体 | **否**，绝不访问 `GetBodyIN` 做布尔 | **是**，首/后续分支 |

> `NoCopy` vs `Copy` 的选择规则（E2 文章原话）：过程报告对某个输入使用的 copy/no-copy 约定，应当与该输入在拓扑算子内部的实际行为一致。`BuildShape` 里的局部形状是「全新生成」，故 `NoCopy`；`Build` 里的结果复用前序未修改的节点，故 `Copy`。

## 二、BuildShape 的完整执行顺序（6 步）

### 步骤 0：声明 + 初始化返回码

```cpp
// E2: CAAPriEBuildShape.cpp L95-140
int CAAPriEBuildShape::BuildShape()
{
    int   rcode = 1 ;          // ← 1 = OK
    HRESULT rc ;

    // 所有「跨越可能 throw 的调用」的指针，一律在 CATTry 之前声明
    CATIUpdateError          * piUpdateErrorOnThis        = NULL;
    CATIGeometricalElement   * pIGeometricalElementOnThis = NULL;
    CATTopPrism              * pOperatorPrism             = NULL;
    CATIPrtProfile           * pPrtProfile                = NULL;
    CATIMfProcReport         * piProcReport               = NULL;
    CATGeoFactory            * piGeomFactory              = NULL;
    CATSoftwareConfiguration * pSoftConfig                = NULL;
    CATBody_var                spBodyOnProfile ;
    ...
```

**为什么必须在 `CATTry` 前声明**：`CATCatch` 分支需要访问这些指针做清理。声明在 `CATTry` 内部会因作用域结束而不可见，导致 catch 分支无法释放，泄漏或野指针。

### 步骤 1：清错误 + 删旧 scope

```cpp
// E2: L151-167
rc = QueryInterface( IID_CATIUpdateError , (void**) &piUpdateErrorOnThis);
if ( SUCCEEDED(rc) ) { piUpdateErrorOnThis->UnsetUpdateError(); }

rc = QueryInterface( IID_CATIGeometricalElement , (void**) &pIGeometricalElementOnThis );
if ( SUCCEEDED(rc) )
{
    pIGeometricalElementOnThis->DeleteScope() ;     // 可 throw
    pIGeometricalElementOnThis->Release();
    pIGeometricalElementOnThis = NULL ;
}
```

注意 `DeleteScope()` 之后**立即** `Release()` 并置 `NULL`——若 `DeleteScope` 抛出，catch 分支还能安全地跳过它。

### 步骤 2：读输入参数（这里是 `Profile`）

```cpp
// E2: L186-235
CATISpecObject * pSpecObjectOnThis = NULL;
rc = QueryInterface( IID_CATISpecObject , (void**) &pSpecObjectOnThis );

CATISpecAttrAccess * piSpecAttrAccessOnThis = NULL;
rc = pSpecObjectOnThis->QueryInterface(IID_CATISpecAttrAccess, (void**) & piSpecAttrAccessOnThis);
pSpecObjectOnThis->Release();
pSpecObjectOnThis = NULL ;

CATISpecAttrKey * piSpecAttrKeyOnProfile = NULL;
piSpecAttrKeyOnProfile = piSpecAttrAccessOnThis->GetAttrKey("Profile");   // 属性名 = .osm 里的 specobject 名

CATISpecObject * pSpecObjectOnProfileAtt = NULL;
pSpecObjectOnProfileAtt = piSpecAttrAccessOnThis->GetSpecObject(piSpecAttrKeyOnProfile);

rc = pSpecObjectOnProfileAtt->QueryInterface( IID_CATIPrtProfile, (void**) &pPrtProfile );
CATMathPlane SketchPlane;
rc = pPrtProfile->GetPlane(SketchPlane);
CATMathVector normalDir;
SketchPlane.GetNormal(normalDir);          // 拉伸方向 = 草图法向
```

关键约定：`GetAttrKey("Profile")` 里的字符串**必须**与 `.osm` 中 `specobject Profile #in` 的名字逐字一致。

若参数缺失，**必须抛异常**而不是静默返回：

```cpp
// E2: L330-336
if ( /* 没有有效 Profile */ )
{
    CATMfErrUpdate *pErrorNotValidProfile = new CATMfErrUpdate();
    CATUnicodeString Diagnostic("No valid profile");
    pErrorNotValidProfile->SetDiagnostic(Diagnostic);   // 当前签名；见文末签名说明
    CATThrow(pErrorNotValidProfile);
}
```

### 步骤 3：创建过程报告（`BoolOper = 0`）

```cpp
// E2: L358-382
CATLISTV(CATBaseUnknown_var) ListSpec;
CATListOfCATUnicodeString    ListKeys;

ListSpec.Append( spSpecObjectOnProfileElt );   // 我依赖的输入特征
ListKeys.Append( MfKeyExtrudedFrom  );         // 侧面来源语义

rc = QueryInterface( IID_CATIMfProcReport , (void**) &piProcReport );
if ( SUCCEEDED(rc) )
{
    int BoolOper = 0;      // ← 0：scope 归「特征自己」
    piProcReport->CreateProcReport(ListSpec,ListKeys,BoolOper);
}
```

`MfKeyExtrudedFrom` 的语义（E1：`CATMfBRepDefs.h` L22-24）：Pad/Pocket/Stiffener 由草图元素生成的**侧面**。用错键会让通用命名错乱，后续特征引用该侧面时断链。

### 步骤 4：建几何工厂 + 接日志/配置

与 `Build()` 完全相同的一段代码（E2 L397-453），见下文「共用代码块」章节。

### 步骤 5：跑拓扑算子生成 Topo C

```cpp
// E2: L464-515
CATBody *pResultBody = NULL ;
CATLength endOffset   = 30.;
CATLength startOffset = 0.;

pOperatorPrism = CATCreateTopPrism(piGeomFactory, &TopData, spBodyOnProfile,
                                   &ExtrusionDirection, startOffset, endOffset);
if ( NULL != pOperatorPrism )
{
    pOperatorPrism->SetOperation(CatBoolUnion);      // 本特征加料
    pOperatorPrism->SetLimit(CatLimStart, CatLimOffsetFromProfile, 1, startOffset,
                             NULL, CATBody_var(NULL_var), CatPropagSingle, FALSE);
    pOperatorPrism->SetLimit(CatLimEnd,   CatLimOffsetFromProfile, 0, endOffset,
                             NULL, CATBody_var(NULL_var), CatPropagSingle, FALSE);
    pOperatorPrism->Run();
    pResultBody = pOperatorPrism->GetResult();
}
```

### 步骤 6：存过程报告 + 清理

```cpp
// E2: L523-540
if ( NULL != pResultBody )
{
    int BoolOper = 0 ;                              // 与 CreateProcReport 一致
    piProcReport->StoreProcReport(pResultBody, NoCopy, BoolOper);
}
else
{
    CATMfErrUpdate *pErrorBuildShape = new CATMfErrUpdate();
    CATUnicodeString Diagnostic("Error during BuildShape operation");
    pErrorBuildShape->SetDiagnostic(Diagnostic);
    CATThrow(pErrorBuildShape);
}
```

清理顺序（E2 L548-588），**顺序不可乱**：

1. `piGeomFactory->Remove(spBodyOnProfile)` —— 临时的 profile 体必须先摘掉
2. `delete pOperatorPrism`
3. `piUpdateErrorOnThis->Release()`
4. `piProcReport->Release()`
5. `pSoftConfig->Release()`
6. `piGeomFactory->Release()`

### 步骤 7：`return` 前把 `rc` 折叠成 `int`

```cpp
// E2: L743-750
CATEndTry;

if ( FAILED(rc) )
{
   rcode = 0 ;        // 只有失败才置 0
}

return rcode ;
```

## 三、Build 的完整执行顺序（7 步）

### 步骤 0：调用 BuildShape

```cpp
// E2: CAAPriEBuild.cpp L139-152
rc = QueryInterface(IID_CATIBuildShape,(void**)&piBuildShape);
if ( SUCCEEDED(rc) )
{
    int val = piBuildShape->BuildShape();     // 可 throw
    if ( 0 == val ) { rc = E_FAIL ; }         // 0 = 失败
    piBuildShape->Release();
    piBuildShape = NULL ;
}
```

### 步骤 1：清错误 + 删旧 ResultOUT 的 scope

```cpp
// E2: L160-199
piUpdateErrorOnThis->UnsetUpdateError();

CATIShapeFeatureBody * pIShapeFeatureBodyOnThis = NULL ;
rc = QueryInterface( IID_CATIShapeFeatureBody,(void**) &pIShapeFeatureBodyOnThis);
if ( SUCCEEDED(rc) )
{
   CATListValCATBaseUnknown_var *pListBodyIn = NULL ;
   pListBodyIn = pIShapeFeatureBodyOnThis->GetBodyIN("CATBody");

   CATISpecObject_var spSpecObjectOnResultOUT ;
   spSpecObjectOnResultOUT = pIShapeFeatureBodyOnThis->GetResultOUT();

   pIShapeFeatureBodyOnThis->Release();
   pIShapeFeatureBodyOnThis = NULL ;

   if (NULL != pListBodyIn)          // ← 非首个特征才需要删旧 scope
   {
      delete pListBodyIn ;
      pListBodyIn = NULL ;

      rc = spSpecObjectOnResultOUT->QueryInterface( IID_CATIGeometricalElement ,
                                                    (void**) &pIGeometricalElementOnResultOUT );
      if ( SUCCEEDED(rc) )
      {
         pIGeometricalElementOnResultOUT->DeleteScope() ;
         pIGeometricalElementOnResultOUT->Release();
         pIGeometricalElementOnResultOUT = NULL ;
      }
   }
}
```

**为什么用 `GetBodyIN` 判首特征**：`GetBodyIN("CATBody")` 返回非空 = 有前序体。首特征没有前序，返回 `NULL`，此时无权删别人的 scope。

### 步骤 2：取三件套（ResultIN 特征、Topo A、Topo C）

```cpp
// E2: L207-283
CATIShapeFeatureBody * pIShapeFeatureBodyOnThis = NULL ;
rc = QueryInterface( IID_CATIShapeFeatureBody,(void**) &pIShapeFeatureBodyOnThis);

// --- ResultIN 特征 ---
CATISpecObject_var  spResultIn ;
CATListValCATISpecAttribute_var *pListSpecAttribute = NULL ;
pListSpecAttribute = pIShapeFeatureBodyOnThis->GetBodyINAttributes();
if ( NULL != pListSpecAttribute )
{
   CATISpecAttribute_var spSpecAttribute = (*pListSpecAttribute)[1];   // 首元素 = ResultIN
   if ( NULL_var != spSpecAttribute )
   {
      spResultIn = spSpecAttribute->GetSpecObject();     // ← 唯一正确取法
   }
   delete pListSpecAttribute ;
   pListSpecAttribute = NULL ;
}

// --- Topo A（前序体，首特征为 NULL）---
CATBody_var spCATBodyOnResultIn ;
CATListValCATBaseUnknown_var *pListBodyIn = pIShapeFeatureBodyOnThis->GetBodyIN("CATBody");
if ( NULL != pListBodyIn )
{
   spCATBodyOnResultIn = (*pListBodyIn)[1];
   delete pListBodyIn ;
   pListBodyIn = NULL ;
}

// --- Topo C（本特征形状）---
CATBody_var spCATBodyOnThis ;
CATListValCATBaseUnknown_var *pListBody = pIShapeFeatureBodyOnThis->GetShape("CATBody");
if ( NULL != pListBody )
{
   spCATBodyOnThis = (*pListBody)[1];
   delete pListBody ;
   pListBody = NULL ;
}
pIShapeFeatureBodyOnThis->Release();
pIShapeFeatureBodyOnThis = NULL ;
```

Topo C 为空必须抛：

```cpp
// E2: L294-301
if ( NULL_var == spCATBodyOnThis )
{
   CATMfErrUpdate *pErrorNoShape = new CATMfErrUpdate();
   CATUnicodeString Diagnostic("The feature has no shape.");
   pErrorNoShape->SetDiagnostic(Diagnostic);
   CATThrow(pErrorNoShape);
}
```

### 步骤 3：创建过程报告（`BoolOper = 1`）

```cpp
// E2: L319-351
CATLISTV(CATBaseUnknown_var) ListSpec;
CATListOfCATUnicodeString    ListKeys;

ListSpec.Append( this );        // 自己
ListKeys.Append( MfKeyNone );

if (NULL_var != spCATBodyOnResultIn)      // 非首特征才追加前序
{
   ListSpec.Append( spResultIn );
   ListKeys.Append( MfKeyNone );
}

rc = QueryInterface( IID_CATIMfProcReport , (void**) &piProcReport );
if ( SUCCEEDED(rc) )
{
   int BoolOper = 1;         // ← 1：scope 归 ResultOUT 特征
   piProcReport->CreateProcReport(ListSpec,ListKeys,BoolOper);
}
```

`BoolOper` 的语义（E1：`CATIMfProcReport.h` L104-114）：`0` = scope 归特征本身（contextual 的 Build，或 form 的 BuildShape）；`1` = scope 归 shape feature 的 `ResultOUT`（form 的 Build）。

### 步骤 4：建几何工厂 + 接日志/配置（与 BuildShape 相同）

```cpp
// E2: L365-422
CATILinkableObject *piLinkableObjectOnUserPad = NULL;
rc = QueryInterface( IID_CATILinkableObject, (void**)& piLinkableObjectOnUserPad );
if ( SUCCEEDED(rc) )
{
   CATDocument * pDocument = NULL ;
   pDocument = piLinkableObjectOnUserPad->GetDocument();      // 不要 Release
   if ( NULL != pDocument )
   {
      CATIContainerOfDocument * pIContainerOfDocument = NULL ;
      rc = pDocument->QueryInterface(IID_CATIContainerOfDocument, (void**)& pIContainerOfDocument );
      if ( SUCCEEDED(rc) )
      {
         CATIContainer * pIContainerOnGeomContainer = NULL ;
         rc = pIContainerOfDocument->GetResultContainer(pIContainerOnGeomContainer);
         if ( SUCCEEDED(rc) )
         {
            rc = pIContainerOnGeomContainer->QueryInterface( IID_CATGeoFactory ,
                                                             (void**) &piGeomFactory );
            pIContainerOnGeomContainer->Release();
            pIContainerOnGeomContainer = NULL ;
         }
         pIContainerOfDocument->Release();
         pIContainerOfDocument = NULL ;
      }
   }
   piLinkableObjectOnUserPad->Release();
   piLinkableObjectOnUserPad = NULL ;
}

CATTopData TopData ;
if ( SUCCEEDED(rc) && piProcReport)
{
   CATCGMJournalList *pCGMJournalList = piProcReport->GetCGMJournalList();  // 不要 Release
   TopData.SetJournal(pCGMJournalList) ;

   pSoftConfig = new CATSoftwareConfiguration();
   TopData.SetSoftwareConfiguration(pSoftConfig) ;
}
```

链路：`CATILinkableObject` → `GetDocument()` → `CATIContainerOfDocument` → `GetResultContainer()` → `CATGeoFactory`。**注意 `GetDocument()` 返回的指针不归你释放**（E2 注释 “Do not release this pointer”）。

### 步骤 5：首特征 vs 后续特征（核心分支）

```cpp
// E2: L429-479
CATBody *pResultBody = NULL ;

if ( SUCCEEDED(rc) )
{
  if (NULL_var != spCATBodyOnResultIn)      // ===== 后续特征 =====
  {
    CATDynBooleanType internalOperType = CATBoolUnion;

    pOperatorBool = CATCreateDynBoolean(piGeomFactory,
                                        &TopData,
                                        internalOperType,
                                        spCATBodyOnResultIn,   // iPart = Topo A
                                        spCATBodyOnThis);      // iTool = Topo C

    if ( NULL != pOperatorBool )
    {
      pOperatorBool->Run();
      pResultBody = pOperatorBool->GetResult();
    }
  }
  else                                      // ===== 首特征 =====
  {
     pResultBody = piGeomFactory->CreateBody();
     if ( NULL != pResultBody )
     {
         CATDomain *Domain = NULL;
         int NbDomain = spCATBodyOnThis->GetNbDomains();

         for (int i = 1; i <= NbDomain; i++)     // ← 1 起始，不是 0
         {
            Domain = spCATBodyOnThis->GetDomain(i);
            pResultBody->AddDomain(Domain);
         }
     }
  }
}
```

签名核实（E1：`TopologicalOperators/PublicInterfaces/CATDynBoolean.h` L141-145）：

```cpp
ExportedByBODYNOPE CATDynBoolean* CATCreateDynBoolean (CATGeoFactory*     iFactory,
                                                       CATTopData*        iData,
                                                       CATDynBooleanType  iOperation,
                                                       CATBody*           iPart,
                                                       CATBody*           iTool);
```

枚举（E1：`GMOperatorsInterfaces/PublicInterfaces/CATDynOperatorDef.h` L25-26）：`CATBoolUnion` / `CATBoolIntersection` / `CATBoolRemoval`（`iTool` 从 `iPart` 中减去）。

`GetNbDomains()` / `GetDomain(i)` 来自 `CATTopObject`（E1 L44/L55，`iNum` 从 **1** 开始）；`AddDomain(CATDomain*, CATLocation=CATLocationIn3DSpace)` 来自 `CATBody`（E1 L263）。

### 步骤 6：存过程报告（`Copy` + `BoolOper = 1`）

```cpp
// E2: L487-503
if ( SUCCEEDED(rc) && piProcReport)
{
   if ( NULL != pResultBody )
   {
      int BoolOper = 1 ;            // same as CreateProcReport
      piProcReport->StoreProcReport(pResultBody,Copy, BoolOper);
   }
   else
   {
      CATMfErrUpdate *pErrorNoIntersection = new CATMfErrUpdate();
      CATUnicodeString Diagnostic("Error during boolean operation.");
      pErrorNoIntersection->SetDiagnostic(Diagnostic);
      CATThrow(pErrorNoIntersection);
   }
}
```

### 步骤 7：清理

```cpp
// E2: L513-545
if ( NULL != pOperatorBool )            { delete pOperatorBool;  pOperatorBool = NULL ; }
if ( NULL != piUpdateErrorOnThis )      { piUpdateErrorOnThis->Release(); piUpdateErrorOnThis = NULL ; }
if ( NULL != piProcReport )             { piProcReport->Release();        piProcReport = NULL ; }
if ( pSoftConfig != NULL )              { pSoftConfig->Release();         pSoftConfig = NULL ; }
if ( NULL != piGeomFactory )            { piGeomFactory->Release();       piGeomFactory = NULL ; }
```

## 四、异常处理的三段式

### 第一段：`CATCatch(CATMfErrUpdate, ...)`

```cpp
// E2: CAAPriEBuild.cpp L549-608
CATCatch( CATMfErrUpdate , pUpdateError)
{
   if ( NULL != piUpdateErrorOnThis )
   {
      piUpdateErrorOnThis->SetUpdateError(pUpdateError);
      piUpdateErrorOnThis->Release();
      piUpdateErrorOnThis = NULL;
   }
   if ( NULL != piBuildShape )                  { piBuildShape->Release(); piBuildShape = NULL ; }
   if ( NULL != pIGeometricalElementOnResultOUT){ pIGeometricalElementOnResultOUT->Release(); pIGeometricalElementOnResultOUT = NULL ; }

   if (NULL != piProcReport)                    { piProcReport->DeleteProcReport(); piProcReport->Release(); piProcReport = NULL ; }
   if ( pSoftConfig!= NULL)                     { pSoftConfig->Release(); pSoftConfig = NULL ; }
   if ( NULL != pOperatorBool)                  { delete pOperatorBool; pOperatorBool = NULL; }
   if (NULL != piGeomFactory)                   { piGeomFactory->Release(); piGeomFactory = NULL ; }

   CATRethrow;                                  // ← 继续向上传播
}
```

`CATRethrow` 是必须的：错误已被挂到特征上，但 update 机制仍需知道这次更新失败。

### 第二段：`CATCatch(CATError, ...)`

```cpp
// E2: L610-628
CATCatch ( CATError , pError)
{
   CATMfErrUpdate *pErrorToThrow = new CATMfErrUpdate();
   pErrorToThrow->SetDiagnostic(pError->GetNLSMessage());

   ::Flush(pError);                     // ← 必须先 Flush 旧的，再挂新的

   if(NULL != piUpdateErrorOnThis)
   {
      piUpdateErrorOnThis->SetUpdateError(pErrorToThrow);
      piUpdateErrorOnThis->Release();
      piUpdateErrorOnThis = NULL ;
   }
   /* 同样的清理序列 ... */
}
```

非 `CATMfErrUpdate` 的异常必须**转换成** `CATMfErrUpdate`，否则 update 机制无法在特征上标记错误，用户看不到诊断。

### 第三段：`BuildShape` 的 `CATCatch` 结尾用 `CATThrow` 而非 `CATRethrow`

`CAAPriEBuildShape.cpp` L740 用 `CATThrow(pErrorToThrow)`，因为它是把 `CATError` 转成新异常抛出；`CAAPriEBuild.cpp` L606 对 `CATMfErrUpdate` 用 `CATRethrow`，因为原异常已是对的类型，只需传递。

## 五、容易踩错的 8 个点

| 序号 | 坑 | 正确做法 | 依据 |
|---|---|---|---|
| 1 | `BuildShape()` 当 `HRESULT` 判 `FAILED()` | 返回 `int`，判 `0 == val` 为失败 | E2 L143-147 |
| 2 | `GetDomain(0)` | 从 **1** 开始 | E1 `CATTopObject.h` L49 |
| 3 | 首特征也调布尔算子 | 首特征 `CreateBody + AddDomain` | E2 L461-478 |
| 4 | `Build()` 里用 `NoCopy` | `Build()` 用 `Copy`，`BuildShape()` 用 `NoCopy` | E2 L492 / L529 |
| 5 | `BuildShape()` 里找 `GetBodyIN` 做布尔 | 绝不；BuildShape 只产出自身形状 | E2 全文无 `GetBodyIN` |
| 6 | 用 `CATIMechanicalProperties::IsInactivate()` | 真实名字 `IsInactive()` | E1 L51 |
| 7 | 忘记 `piGeomFactory->Remove(spBodyOnProfile)` | 临时体必须摘除，否则工厂内泄漏 | E2 L551 |
| 8 | `CATCatch` 里不 `::Flush(pError)` | 先 `::Flush` 再 `SetUpdateError(new)` | E2 L619 |

## 六、可复用片段：几何工厂获取

```cpp
// 任意需要 CATGeoFactory 的 CAA 特征方法中复用
// 入参：一个已实现 CATILinkableObject 的对象（通常就是 this）
CATGeoFactory * GetGeoFactoryFrom(CATBaseUnknown * iPObject)
{
    CATGeoFactory * pFactory = NULL;
    if (NULL == iPObject) return NULL;

    CATILinkableObject * pLinkable = NULL;
    if (FAILED(iPObject->QueryInterface(IID_CATILinkableObject, (void**)&pLinkable)) || NULL == pLinkable)
    {
        return NULL;
    }

    CATDocument * pDoc = pLinkable->GetDocument();          // 不要 Release
    if (NULL != pDoc)
    {
        CATIContainerOfDocument * pContOfDoc = NULL;
        if (SUCCEEDED(pDoc->QueryInterface(IID_CATIContainerOfDocument, (void**)&pContOfDoc)))
        {
            CATIContainer * pGeomCont = NULL;
            if (SUCCEEDED(pContOfDoc->GetResultContainer(pGeomCont)))
            {
                pGeomCont->QueryInterface(IID_CATGeoFactory, (void**)&pFactory);
                pGeomCont->Release();
            }
            pContOfDoc->Release();
        }
    }
    pLinkable->Release();
    return pFactory;                                        // 调用方负责 Release
}
```

## 七、可复用片段：判断是否首特征

```cpp
// 返回 1 = 首特征（无前序体），0 = 后续特征，-1 = 查询失败
int IsFirstSolidFeature(CATBaseUnknown * iPFeature)
{
    int result = -1;
    if (NULL == iPFeature) return result;

    CATIShapeFeatureBody * pBody = NULL;
    if (SUCCEEDED(iPFeature->QueryInterface(IID_CATIShapeFeatureBody, (void**)&pBody)) && NULL != pBody)
    {
        CATListValCATBaseUnknown_var * pList = pBody->GetBodyIN("CATBody");
        result = (NULL == pList) ? 1 : 0;
        if (NULL != pList) { delete pList; pList = NULL; }
        pBody->Release();
    }
    return result;
}
```

## AI 生成规则

- [ ] `Build()` 第一步必须 `QueryInterface(IID_CATIBuildShape)` 并调用 `BuildShape()`，判 `0 == val` 为失败
- [ ] `BuildShape()` 初始 `int rcode = 1`，`CATEndTry` 后 `if (FAILED(rc)) rcode = 0;`，末尾 `return rcode`
- [ ] 所有跨 `CATThrow` 使用的指针，一律声明在 `CATTry` **之前**并初始化 `NULL`
- [ ] `GetBodyIN("CATBody")` 返回非空 ⇒ 后续特征；返回 `NULL` ⇒ 首特征。这是唯一判定依据
- [ ] 首特征分支只能用 `CreateBody()` + `GetNbDomains()`/`GetDomain(i)`/`AddDomain()`，循环从 `1` 开始
- [ ] 后续特征分支用 `CATCreateDynBoolean(geomFactory, &TopData, CATBoolUnion, TopoA, TopoC)` 后依次 `Run()` / `GetResult()`
- [ ] `CreateProcReport` 与 `StoreProcReport` 的 `BoolOper` 必须**成对一致**：`Build()` 用 `1`，`BuildShape()` 用 `0`
- [ ] `StoreProcReport` 的 copy 语义必须**成对一致**：`Build()` 用 `Copy`，`BuildShape()` 用 `NoCopy`
- [ ] `BuildShape()` 的输入键用 `MfKeyExtrudedFrom`（侧面来自草图）；`Build()` 的自己和前序都用 `MfKeyNone`
- [ ] Topo C 为空、布尔结果为 `NULL` 时，必须 `new CATMfErrUpdate` + `SetDiagnostic(msg)` + `CATThrow`
- [ ] `CATCatch(CATError, ...)` 必须先 `::Flush(pError)`，再 `SetUpdateError(new CATMfErrUpdate)`
- [ ] `CATCatch(CATMfErrUpdate, ...)` 结尾必须 `CATRethrow`
- [ ] 每个 catch 分支必须清理：`piProcReport->DeleteProcReport()`、`delete pOperatorBool`、`piGeomFactory->Release()`
- [ ] 正常路径清理前，`BuildShape` 要 `piGeomFactory->Remove(spBodyOnProfile)` 摘掉临时体

## 证据来源

| 编号 | 来源 |
|---|---|
| E1 | `B28/MecModInterfaces/PublicInterfaces/{CATIMfProcReport,CATIMechanicalProperties,CATMfBRepDefs,CATIUpdateError,CATIGeometricalElement}.h`、`B28/ObjectSpecsLegacy/PublicInterfaces/CATIBuild.h`、`B28/TopologicalOperators/PublicInterfaces/CATDynBoolean.h`、`B28/GMOperatorsInterfaces/PublicInterfaces/CATDynOperatorDef.h`、`B28/GMModelInterfaces/PublicInterfaces/{CATBody,CATTopObject}.h`、`B28/GeometricObjects/PublicInterfaces/CATGeoFactory.h` |
| E2 | `B28/CAADoc/CAAPartInterfaces.edu/CAAPriBuildUserPad.m/src/{CAAPriEBuild,CAAPriEBuildShape}.cpp`（全部行号引用）、`B28/CAADoc/Doc/online/CAAMmrTechArticles/CAAMmrBuildIntegrating.htm` |
| E1-签名 | `B28/MecModInterfaces/PublicInterfaces/CATMfErrUpdate.h` L113：`void SetDiagnostic(const CATUnicodeString& iDiagnosis);`。L118 的 `SetDiagnostic(int, const char*, ...)` 标了 `@deprecated V5R15`。官方示例里的 `SetDiagnostic(1, Diagnostic)` 是旧写法，新代码用单参数。`CAADateStampSolidBuild.cpp`（R28 E5）使用 `SetDiagnostic(CATUnicodeString(...))`。 |
| E5 | `CAADateStampSolidPrototype.edu`：自定义实体特征的 `GetPolarity()` 返回 `"Add"` / `"Remove"`，`Build()` 用 `polarity == "Remove"` 选 `CATBoolRemoval`，否则 `CATBoolUnion`。头文件 `CATIShapeFeatureProperties.h` L127 允许自定义实体特征返回 `Add`、`EltAdd`、`Remove` 或 `EltRemove`。生成器模板仍用 `EltAdd` / `EltRemove` / `EltIntersect`，与布尔类型一一对应；两边字符串必须和自己的 `Build()` 比较式一致，不能混用。 |
