---
id: mecmod.osm_catalog_and_insertion
title: OSM Catalog & Tree Insertion (StartUp 目录与树挂载)
category: knowledge
domain: mecmod
keywords: [osm, CATfct, CATfctEditorAssistant, catalog, StartUp, CATOsmSUHandler, Instanciate, InsertInProceduralView, CATIPrtProceduralView, CATIPrtPart, GetCurrentFeature, SetCurrentFeature, PartBody, dico, CATGraphicPath, 树挂载, 目录]
apis: [CATOsmSUHandler, CATIPrtProceduralView, CATIPrtPart, CATIPrtContainer, CATISpecObject, CATIContainer]
requires: [mecmod.mechanical_form_feature, mecmod.feature_patterns]
patterns: []
examples: []
release: [R19, R28]
tags: [mecmod, catalog, osm, startup, partbody, runtime-resource]
---

# OSM Catalog & Tree Insertion (StartUp 目录与树挂载)

自定义特征要能被 `CATOsmSUHandler` 实例化、并真正挂进 PartBody 的实体历史链，需要三件事同时成立：**目录里有该 StartUp 条目**（`.osm` → `.CATfct`）、**`.dico` 里有接口映射**、**命令层把实例 `InsertInProceduralView`**。缺任意一项，现象都是「树上有节点但实体不成立」或「根本创建不出来」。

> 证据标注：`E1` = 本机头文件实测；`E2` = 本机官方示例/官方目录实测；**`E2-实测`** = 本次在 `B28` 上实际执行 `CATfctEditorAssistant` 得到的输出。

## 一、三个文件缺一不可

```
<Module>.m/                         CNext/
├── Imakefile.mk                    ├── code/
│   └── LINK_WITH = ...  ①           │   └── dictionary/
├── src/*.cpp                        │       └── <module>.dico         ③ 接口 → 库
├── LocalInterfaces/*.h              └── resources/
└── ...                                   └── graphic/
                                              ├── <Catalog>.CATfct     ② 编译产物
                                              └── <Catalog>.osm        ② 源文件
```

| 序号 | 文件 | 作用 | 缺失后果 |
|---|---|---|---|
| ① | `Imakefile.mk` 的 `LINK_WITH` | 让实现接口的 `.lib` 被链接 | `.dico` 找不到库，接口未注册 |
| ② | `resources/graphic/<Catalog>.CATfct` | StartUp 定义（类型 / 参数 / 图标） | `CATOsmSUHandler` 定位不到 StartUp，`Instanciate` 失败 |
| ③ | `code/dictionary/<module>.dico` | `LateType` → `Interface` → `Library` 映射 | CATIA 调不到 `Build` / `BuildShape` |

**本机实证的缺失案例（E2）**：`D:/Vault/FSWorkspaces/CAADateStampSolidPrototype.edu` 的 `win_b64/resources/graphic/` 下只有 `CAADateStampCatalog.CATfct`，**没有** `CAADateStampSolidProto.CATfct`，而 `CNext/resources/graphic/CAADateStampSolidProto.osm` 存在。这正是「`.osm` 写了但没编译」的典型形态。

## 二、`.dico` 语法

本机官方样例（E2：`B28/CAADoc/CAAPartInterfaces.edu/CNext/code/dictionary/CAAPartInterfaces.edu.dico` L6-15）：

```
CAAPriUserPad         CATIBuild                   libCAAPriBuildUserPad
CAAPriUserPad         CATIBuildShape              libCAAPriBuildUserPad
CAAPriUserPad         CATIMechanicalCCP           libCAAPriCutCopyPaste
CAAPriUserPad         CATIShapeFeatureProperties  libCAAPriCutCopyPaste
CAAPriPatternPad      CATIBuild                   libCAAPriPattern
CAAPriPatternPad      CATIBuildShape              libCAAPriPattern
CAAPriPatternPad      CATIPrtManageFeatBuild      libCAAPriPattern
CAAPriPatternPad      CATIShapeFeatureProperties  libCAAPriPattern
CAAPriPatternPad      CATIPrtToPattern            libCAAPriPattern
CAAPriPatternPad      CATIMechanicalCCP           libCAAPriCutCopyPaste
```

格式：`<LateType> <Interface> <Library>`，三者之间用空白分隔，`Library` 带 `lib` 前缀且**不带** `.lib` 扩展名。

一个最小可用实体特征的 `.dico`：

```
# Dictionary for <Project>
<LateType>  CATIBuild                  lib<Module>
<LateType>  CATIBuildShape             lib<Module>
<LateType>  CATIShapeFeatureProperties lib<Module>
```

> **不要**把 `CATIPrtProceduralView` / `CATIShapeFeatureBody` / `CATIMfProcReport` 写进 `.dico`。它们是 `@CAA2Usage U3`，由父 StartUp `MechanicalFormFeature` 提供；自己登记会与之冲突（详见 `mecmod.mechanical_form_feature` 的 U3/U4/U5 表）。

> `CATIMechanicalCCP`（Cut/Copy/Paste）是可选项。需要支持复制粘贴时，官方做法是复用 `libCAAPriCutCopyPaste`，不要自己实现。

## 三、`.osm` 语法

### 3.1 官方真实样例（E2-实测）

用 `-describe-as-osm` 反编译官方 `CAAPriFormFeature.CATfct` 得到（节选）：

```
document `CAAPriFormFeature.CATfct` {
	history("jde","","2015-11-03 14:03",0., 0u7551aad8-0000-19bc-5638bec600000032)
	history("cmfcx","","2014-06-17 08:00",0., 0u52bb4379-0000-12c8-539ff5a80000002d)
	history("CATFctEditorAssistant","","2005-01-21 09:43",0., 0uffffffff-003e-92e4-41f0cea900000000)
	check_revision(0u7551aad8-0000-19bc-5638bec600000032)

	#maturity=`Standard`
	#type=`CAA`

	container `CATFeatCont` #root #uuid(0u8302e18c-0000-011b-38f617cf00000001) {
		catalog_manager `MechMod.feat`
		catalog_manager `Literals.feat`
		feature `CAAPriUserPad_SAMPLES`#2 assemble(container uuid(0u09dc6411-0000-011e-35dc47a100000001),feature uuid(0u09dc6411-0000-011e-35dc47a900000044),"CATIA","DocId","::File:feat::MechMod.feat") #startup #isa(`CAAPriUserPad`) {
			#uuid= 0u8302e18c-0000-011b-38f617eb0000000b
			component `_FtrList` #list
			specobject `Profile` #in
		}

// insert here your startups

	}
}
```

关键结构解读：

| 元素 | 含义 |
|---|---|
| `document `<name>.CATfct`` | 目录文件名必须与生成的 `.CATfct` 一致 |
| `history(...)` / `check_revision(...)` | 版本记录，**不要手改** |
| `#maturity=`Standard`` / `#type=`CAA`` | 目录成熟度与类型 |
| `container CATFeatCont #root` | 特征容器，所有 StartUp 放这里 |
| `catalog_manager `MechMod.feat`` | 依赖的父目录（`MechanicalFormFeature` 定义在此） |
| `feature `<LateType>_<ClientId>`#<序号>` assemble(...)` | StartUp 条目，`#isa(...)` 指向真实 late type |
| `component `_FtrList` #list` | **过程视图脊柱**，实体特征必需 |
| `specobject `Profile` #in` | 输入属性，名字要与代码里 `GetAttrKey("Profile")` 一致 |

### 3.2 简写形态（工作区在用，同样有效）

`D:/Vault/FSWorkspaces/CAADateStampSolidPrototype.edu/CNext/resources/graphic/CAADateStampSolidProto.osm`：

```
document `CAADateStampSolidProto.CATfct` {
    container CATFeatCont #root {
        catalog_manager `MechMod.feat`
        catalog_manager `Literals.feat`
        feature CAADateStampSolidFeature MechanicalFormFeature#12@`MechMod.feat` #startup {
            specobject SpecRadius #in
            specobject ReliefDepth #in
            int ReliefType #in
        }
    }
}
```

`MechanicalFormFeature#12@`MechMod.feat`` 表示「继承 `MechMod.feat` 里第 12 号 `MechanicalFormFeature`」。继承型 StartUp 不需要 `assemble(...)` 全路径，但**必须**能从 `catalog_manager` 解析到父条目。

> 两种写法都出现在真实工程。新工程建议用 3.1 的完整形态（由 `CATfctEditorAssistant` 生成），避免手写 UUID 出错。

### 3.3 属性类型速查

| 写法 | 类型 | 代码侧读取 |
|---|---|---|
| `specobject Foo #in` | 特征引用 | `CATISpecAttrAccess::GetSpecObject(key)` |
| `int Foo #in` | 整型 | `CATISpecAttrAccess::GetInteger(key)` |
| `double Foo #in` | 浮点 | `CATISpecAttrAccess::GetDouble(key)` |
| `string Foo #in` | 字符串 | `CATISpecAttrAccess::GetString(key)` |

## 四、`CATfctEditorAssistant` 命令行

可执行文件：`B28/win_b64/code/bin/CATfctEditorAssistant.exe`（E1 实测存在，`-help` 可用）。

### 4.1 官方帮助原文（E2-实测）

```
CATfctEditorAssistant -create-new-catalog -catalog-name <name_of_catalog> -with-client-id <id> [-author <name>] [-comment <comment>] [-using-template <template>] [-into-directory <output_path>]
CATfctEditorAssistant -update-catalog -catalog-name <name_of_catalog> -with-client-id <id> [-with-osm <path_of_osm>] [-author <name>] [-comment <comment>] [-into-directory <output_path>]
CATfctEditorAssistant -describe-as-osm -catalog-name <name_of_catalog> -with-client-id <id> [-in-version <level>] -as <name_of_osm> [-into-directory <output_path>]
CATfctEditorAssistant -simulate-catalog-update -catalog-name <name_of_catalog> -with-client-id <id> -in-version <level> -with-osm <path_of_osm> [-into-directory <output_path>]
CATfctEditorAssistant -help
```

### 4.2 实测可用的调用（E2-实测，2026-12-03）

**反编译（读）——成功**：

```bash
CATGraphicPath="C:/Program Files/Dassault Systemes/B28/CAADoc/CAAPartInterfaces.edu/CNext/resources/graphic" \
  "C:/Program Files/Dassault Systemes/B28/win_b64/code/bin/CATfctEditorAssistant.exe" \
  -describe-as-osm \
  -catalog-name "CAAPriFormFeature.CATfct" \
  -with-client-id "SAMPLES" \
  -as "PriFormDump.osm" \
  -into-directory "."
```

输出 `Operation succeeded.`，同时生成 `PriFormDump.osm`（即 3.1 的内容）。

**建目录（写）——失败**，实测报错：

```bash
CATGraphicPath="<某可写目录>" \
  "C:/.../CATfctEditorAssistant.exe" \
  -create-new-catalog -catalog-name "ZZTestProto.CATfct" \
  -with-client-id "ZZTestProto" -into-directory "<某可写目录>"
# → [E] OSM-CVT: 无法保存已更新的目录"ZZTestProto.CATfct"。
#   Operation failed.
```

但**副作用有效**：同目录下会生成骨架 `.osm`（`document `ZZTestProto.CATfct` { ... container `RootCont` #root #uuid(...) { // insert here your startups } }`）。

> **结论（诚实边界）**：`-describe-as-osm` 已可脚本化（E2-实测）；`-create-new-catalog` / `-update-catalog` 在当前 `B28` 环境下**未能验证成功**，属 **Phase 2 待解决项**（路线图 `MFF-2.1`）。编写生成器时不要假定它一定成功，必须校验产物 `.CATfct` 是否真的落盘。

### 4.2b 写链路攻坚记录（E2-实测，2026-12-03 第二轮，**仍未打通**）

**已确证为真（可直接复用，勿再重复验证）**：

| 事实 | 证据形式 |
|---|---|
| 工作区自有 catalog 的 client id 是 **`CADEDS`**，不是 `SAMPLES` | 对 `CAADateStampSolidProto.CATfct` / `CAADateStampCatalog.CATfct` 用 `CADEDS` describe 均 `RC=0 Operation succeeded`；用 `SAMPLES` 均 `RC=4 客户端标识符不正确` |
| client id 以 base64 编码内嵌于 `.CATfct` 内 | 二进制串 `Q0FERURT` → base64 解码 = `CADEDS`；同族还有 `full_access_password` / `restricted_access_password` / `maturity=Standard` / `type=CAA` |
| catalog 内部 `document` 名必须与文件名严格一致（含大小写） | 把 `CAAPriFormFeature.CATfct` 改名后 describe → `RC=32 Catalog file name does not match MDC catalog name` |
| `CSIDL_*` 字面量**必须由调用方展开**，否则 CATIA 自行解析失败 | CATEnv 原文含 `CATUserSettingPath=CSIDL_APPDATA\...` / `CATErrorLog=CSIDL_LOCAL_APPDATA\...`；手工 `set` 未展开时日志报 `Unable to open ErrorLog at path : CSIDL_LOCAL_APPDATA\...` |
| 按 CATEnv 全量变量（含 CSIDL 展开）+ `CATGraphicPath` 前置源目录 → **describe 稳定成功** | 多轮 `RC=0`，且能产出等价于 3.1 的完整 `.osm` |
| `-into-directory` 目标**不得**已存在同名 catalog | `RC=8 输出目录"..."中已存在目录"X.CATfct"` |
| `-into-directory` 目标**不得**出现在 `CATGraphicPath` 中（否则被判为“已存在”） | 错误枚举 `osmfeat.AlreadyInGraphicPathError`：`Catalog '/p' already exists in 'CATGraphicPath' concatenation.` |
| 输出目录不可写时错误**不同**于保存失败 | 指向 `C:\Program Files\...\resources\graphic` → `RC=1 无法访问输出目录`（权限层，可区分） |
| `mkrun` 通道**不可用于本工具** | `mkrun -W <RV> -c <bat>` 会破坏 NLS 环境：`nls file contaminated :Unable to access to : CATOsmParser`，连原本 `RC=0` 的 describe 都退化为 `RC=32` |
| `mkodt` 与本任务无关 | `mkodt` = C++ Unit Test Manager（CAA 官方文档页 `CAACenV5RADECppmkODTHome.htm` 明示），非 catalog 生成器 |

**仍未打通的核心症状（E2-实测）**：

- `-create-new-catalog` 恒为 `RC=18`（`osmfeat.CannotSaveUpgradedCatalog` / “无法保存已更新的目录”），但**骨架 `.osm` 每次都正常写出**。
- `-update-catalog` 恒为 `RC=8` 或 `RC=18`（同一保存断言），describe→update 官方闭环也无法写出 `.CATfct`。
- 内层断言（来自 `error.log`，E2-实测）：
  `Assertion failed:AssertionFailed:oCatalogSavePath.IsCatalog()` 与
  `Assertion failed:AssertionFailed:catalogData in ...CATOsmCreateNewCatalog.cpp at line 195`。
- 保存路径依赖的 `ObjectModelerSystem.dll` / `CATOmx.dll` / `CATObjectSpecsModeler.dll` **均存在于** `code/bin`，排除“缺 DLL”。

**已穷尽并排除的变量（勿重复尝试）**：client id 的 7 种猜测值、输出目录是否在 `CATGraphicPath`、`-into-directory` 与 cwd 的各种异同组合、输出到 B28 官方 graphic（权限阻断）、`-using-template std`、`V5USERID`/`CATLOGINNAME` 覆盖、`-v` / `-display-properties` / `-extract-metadatacont` / `-forge-catalog` 等隐藏选项（均 `RC=23 invalid option`）、`mkrun -W` 通道、`mkodt` 通道、C 盘与 D 盘、用户临时目录与项目目录。

> **对实现者的强约束**：截至本轮，**`.osm → .CATfct` 的写链路在本机 B28 上尚未打通**。任何生成器都必须（a）把 `.CATfct` 的真实落盘作为成功判据（存在 + 大小 > 0 + 内容与旧版不同），不得只看 `.osm` 是否生成；（b）失败时明确标记为「未验证」，不得回退成“只要 osm 生成了就算成功”。

### 4.3 环境变量

`CATfctEditorAssistant` 依赖 `CATGraphicPath` 定位目录文件（本机 `skills/env.py` L234 已把 Runtime View 的 `resources/graphic` 挂进该变量）。`-catalog-name` 接受**文件名**（可带 `.CATfct` / `.feat` 扩展名），不接受纯 base name，也不接受带路径的文件名。

## 五、`CATOsmSUHandler` 实例化

### 5.1 两种构造函数（E1：`ObjectSpecsLegacy/PublicInterfaces/CATOsmSUHandler.h` L43/L51）

```cpp
// 形态 A：标识串 + client id
CATOsmSUHandler(const CATUnicodeString & iIdentification, const CATUnicodeString & iClientId);
//   iIdentification 合法值（头文件 L38-40）：
//     "`StartUpIdentifier`@`Catalog.CATfct`"
//     "`StartUpIdentifier`#<number>@`Catalog.CATfct`"
//     "0u???????-????-????-????????????????@`Catalog.CATfct`"

// 形态 B：late type + client id + 目录名（官方示例用的是这个）
CATOsmSUHandler(const CATUnicodeString & iLateTypeName, const CATUnicodeString & iClientId,
                const CATUnicodeString & iCatalogName);
```

### 5.2 实例化（E1：L75）

```cpp
HRESULT Instanciate(CATISpecObject_var &oObject,
                    CATIContainer *iContainer,
                    const CATUnicodeString& iName = CATUnicodeString());
```

### 5.3 官方调用形态（E2：`CAAPriUserPad.cpp` L119-126）

```cpp
CATUnicodeString startupType = "CAAPriUserPad";
CATUnicodeString ClientId    = "SAMPLES";
CATUnicodeString StorageName = "CAAPriFormFeature.CATfct";

CATOsmSUHandler novelSUHandler(startupType, ClientId, StorageName);

CATISpecObject_var spUserPad;
HRESULT rc = novelSUHandler.Instanciate(spUserPad, ispPrtCont, CATUnicodeString("CAAOsmNovel1"));
if (FAILED(rc)) return NULL_var;
```

`iContainer` 传的是 **Part 容器**（`CATIPrtContainer`），不是文档根容器。取法：

```cpp
// CATIPrtContainer 真实方法（E1：MecModInterfaces/PublicInterfaces/CATIPrtContainer.h L44-58）
virtual CATISpecObject_var  GetPart() = 0;
virtual CATIContainer_var   GetMechanicalContainer() = 0;
virtual CATIContainer_var   GetGeometricContainer()  = 0;
virtual CATIContainer_var   GetSolidContainer() = 0;
virtual CATIContainer_var   GetBrepContainer () = 0;
```

> `GetRootContainer` **不在** `CATIPrtContainer` 上（`method_index.py` 报 NOT-FOUND，提示它属于 `CATInit`）。要根容器时先 `QueryInterface(IID_CATInit)` 再调 `GetRootContainer`。

## 六、`InsertInProceduralView`：真正的树挂载

### 6.1 接口语义（E1：`CATIPrtProceduralView.h` L79-98）

```cpp
virtual void InsertInProceduralView(const CATISpecObject_var& iDestination = NULL_var) = 0;
```

| `iDestination` 是 | 插入位置 |
|---|---|
| **Body / Solid Body** | 该 Body 的**首位** |
| **solid feature** | 该 feature **之后** |
| **`NULL_var`（默认）** | 取「in work object」；若 in work object 是 Body/Solid Body，则插到该 Body 的**末位** |

失败（`iDestination` 无效或 in work object 无效）抛 `CATInternalError`。

「in work object」由 `CATIPrtPart` 管理（E1：`MecModInterfaces/PublicInterfaces/CATIPrtPart.h` L61/L70）：

```cpp
virtual CATISpecObject_var GetCurrentFeature() = 0;
virtual void               SetCurrentFeature(CATISpecObject_var iCurrent) = 0;
```

### 6.2 两种调用形态

**形态 A：`NULL_var`（官方示例，依赖当前 in-work object）** —— E2：`CAAPriUserPad.cpp` L134-135

```cpp
CATIPrtProceduralView_var spProcViewOnUserPad(spUserPad);
spProcViewOnUserPad->InsertInProceduralView(NULL_var);
```

**形态 B：显式传目标（工作区原型在用）** —— 明确插入到指定 PartBody 首位，不依赖用户当前选择

```cpp
CATIPrtProceduralView_var spProcViewOnUserPad(spUserPad);
spProcViewOnUserPad->InsertInProceduralView(spPartBody);   // spPartBody = CATISpecObject_var
```

> **选型建议**：批量创建/自动化场景用形态 B（结果可预测）；交互式命令用形态 A（尊重用户的 in-work object）。无论哪种，**先确认目标 Body 存在**，否则抛 `CATInternalError`。

### 6.3 重排

```cpp
virtual void Reorder(const CATISpecObject_var& iDestination) = 0;    // E1 L67
```

仅用于**已经在**过程视图中的特征。新特征用 `InsertInProceduralView`；对已存在特征再调 `Insert` 是错误用法。

### 6.4 完整创建命令骨架

```cpp
// 在 CATStateCommand 或命令类里
HRESULT CreateMyUserPadFeature()
{
    // 1. 取 Part 容器
    CATFrmEditor * pEditor = CATFrmEditor::GetCurrentEditor();
    if (NULL == pEditor) return E_FAIL;
    CATDocument * pDoc = pEditor->GetDocument();
    if (NULL == pDoc) return E_FAIL;

    CATIContainerOfDocument_var spContOfDoc;
    if (FAILED(pDoc->QueryInterface(IID_CATIContainerOfDocument, (void**)&spContOfDoc)) || NULL_var == spContOfDoc)
    {
        return E_FAIL;
    }

    CATIContainer * pSpecCont = NULL;
    if (FAILED(spContOfDoc->GetSpecContainer(pSpecCont)) || NULL == pSpecCont)
    {
        return E_FAIL;
    }

    // 2. 实例化 StartUp
    CATOsmSUHandler suHandler("MyUserPad", "MYAPP", "MyFormFeature.CATfct");
    CATISpecObject_var spUserPad;
    HRESULT rc = suHandler.Instanciate(spUserPad, pSpecCont, CATUnicodeString("MyUserPad.1"));
    pSpecCont->Release();                       // GetSpecContainer 返回 AddRef 指针
    pSpecCont = NULL;

    if (FAILED(rc) || NULL_var == spUserPad) return E_FAIL;

    // 3. 写参数（属性名必须与 .osm 一致）
    CATISpecAttrAccess_var spAttrAccess(spUserPad);
    if (NULL_var != spAttrAccess)
    {
        CATISpecAttrKey * pKey = spAttrAccess->GetAttrKey("SpecRadius");
        if (NULL != pKey)
        {
            spAttrAccess->SetDouble(pKey, 25.0);
            pKey->Release();
            pKey = NULL;
        }
    }

    // 4. 挂进过程视图（显式目标，结果可预测）
    CATIPrtPart_var spPart(pDoc);
    CATISpecObject_var spPartBody;
    if (NULL_var != spPart)
    {
        spPartBody = spPart->GetCurrentFeature();     // 或自行定位目标 PartBody
    }

    CATIPrtProceduralView_var spProcView(spUserPad);
    if (NULL_var != spProcView)
    {
        spProcView->InsertInProceduralView(spPartBody);
    }

    // 5. 触发更新
    CATISpecObject_var spSpecObj(spUserPad);
    if (NULL_var != spSpecObj)
    {
        spSpecObj->Update();
    }

    return S_OK;
}
```

## 七、运行时资源同步（否则树上看不到图标/按钮）

| 环境变量 | 必须包含 | 依据 |
|---|---|---|
| `CATGraphicPath` | `<RuntimeView>/resources/graphic`（放 `.CATfct`） | `skills/env.py` L234 |
| `CATDictionaryPath` | `<RuntimeView>/code/dictionary`（放 `.dico`） | `skills/env.py` L233 |
| `CATMsgCatalogPath` | `<RuntimeView>/resources/msgcatalog`（放 `.CATNls` / `.CATRsc`） | `skills/env.py` L235 |

**常见故障**：`CNext/resources/graphic/X.osm` 改了但 `win_b64/resources/graphic/X.CATfct` 没更新 → 运行时读的是旧 `.CATfct`，新参数不生效。这与 `knowledge/failure_patterns/fp_runtime_resource_not_synced.md` 描述一致。

## 八、验证清单：树挂载 vs 实体成立

按顺序执行，任一步失败即停：

| 步骤 | 检查点 | 命令/方法 | 通过标准 |
|---|---|---|---|
| 1 | `.CATfct` 存在且比 `.osm` 新 | `ls -la win_b64/resources/graphic/` | 时间戳 ≥ `.osm` |
| 2 | `.dico` 三行齐全 | `grep <LateType> code/dictionary/*.dico` | `CATIBuild` / `CATIBuildShape` / `CATIShapeFeatureProperties` |
| 3 | `Instanciate` 返回成功 | 命令层日志 | `SUCCEEDED(rc) && NULL_var != spUserPad` |
| 4 | 树节点出现 | UI | **T1** |
| 5 | 挂在正确 PartBody 下 | `GetPreviousShape()` / `GetNextShape()` | **T2 / T6** |
| 6 | `BuildShape` 被调度 | 输出日志打点 | **T4** |
| 7 | `GetShape("CATBody")` 非空 | 调试命令 | **T5**（Topo C 成立） |
| 8 | `GetResultOUT()` 有体 | 调试命令 | **T5**（Topo B 成立） |
| 9 | 保存重开仍在 | 保存 `.CATPart` 后重开 | **T8** |

> **禁止**用「树上有节点」当作完成。第 4 步通过只说明 T1 成立；T2~T9 是独立验证项（详见路线图第 3.4 节）。

## 九、常见错误对照

| 报错 / 现象 | 根因 | 修法 |
|---|---|---|
| `Instanciate` 失败，无进一步信息 | `CATGraphicPath` 里没有该 `.CATfct` | 同步 `.CATfct` 到 Runtime View |
| 树上无节点 | `.dico` 缺 `CATIShapeFeatureProperties` | 按第二节补齐三行 |
| 节点在但 Update 报错 | `.dico` 里 `Library` 名写错（漏 `lib` 前缀 / 带 `.lib`） | 与 `LINK_WITH` 里的模块名对齐 |
| `CATInternalError`（`InsertInProceduralView`） | 传入的目标不是 Body/solid feature，或 in work object 无效 | 先 `SetCurrentFeature` 或显式传 Body |
| 参数改了不生效 | 读的是旧 `.CATfct` | 重新编译 `.osm → .CATfct` 并同步 |
| `GetAttrKey` 返回 `NULL` | 属性名与 `.osm` 不一致（大小写/拼写） | 逐字核对 |

## AI 生成规则

- [ ] 新建实体特征必须同时产出 `.osm`、`.dico`、`Imakefile.mk` 三件套
- [ ] `.dico` 只登记 `CATIBuild` / `CATIBuildShape` / `CATIShapeFeatureProperties`（+ 可选 `CATIMechanicalCCP`）
- [ ] `.dico` 库名带 `lib` 前缀、不带 `.lib` 扩展名
- [ ] `.osm` 的 `document` 名必须与目标 `.CATfct` 文件名一致
- [ ] 继承型 StartUp 必须能经 `catalog_manager` 解析到父条目（`MechMod.feat`）
- [ ] 实体特征 StartUp 必须含 `component _FtrList #list`
- [ ] `specobject` 属性名必须与代码里 `GetAttrKey("...")` 逐字一致
- [ ] 用 `CATOsmSUHandler(lateType, clientId, catalogName)` + `Instanciate(obj, partContainer, name)` 创建实例
- [ ] `Instanciate` 的容器参数用 `CATIPrtContainer` 的 Part 容器，不要用文档根容器
- [ ] 树挂载用 `CATIPrtProceduralView::InsertInProceduralView`；已在视图中的用 `Reorder`
- [ ] 自动化场景显式传目标 Body；交互场景可传 `NULL_var` 依赖 in-work object
- [ ] `.osm → .CATfct` 后必须同步到 Runtime View 的 `resources/graphic/`
- [ ] 不要用 `-create-new-catalog` 成功与否作为自动化前提（当前 `B28` 未验证成功），必须校验产物落盘
- [ ] 禁止把「树节点出现」当作验证完成

## 证据来源

| 编号 | 来源 |
|---|---|
| E1 | `B28/ObjectSpecsLegacy/PublicInterfaces/CATOsmSUHandler.h`、`B28/MecModInterfaces/PublicInterfaces/{CATIPrtProceduralView,CATIPrtPart,CATIPrtContainer}.h`、`D:/Vault/DevTools/CADE/.agents/skills/catia-caa-dev/skills/env.py` L233-235 |
| E2 | `B28/CAADoc/CAAPartInterfaces.edu/CAAPriBuildUserPadMain.m/src/CAAPriUserPad.cpp` L119-135、`B28/CAADoc/CAAPartInterfaces.edu/CNext/code/dictionary/CAAPartInterfaces.edu.dico` L6-15、`D:/Vault/FSWorkspaces/CAADateStampSolidPrototype.edu/CNext/resources/graphic/CAADateStampSolidProto.osm`、`.../CNext/code/dictionary/caadatestampsolidproto.dico` |
| E2-实测 | `CATfctEditorAssistant.exe -help` / `-describe-as-osm`（成功）/ `-create-new-catalog`（失败）在 `B28` 上的实际输出（2026-12-03） |
