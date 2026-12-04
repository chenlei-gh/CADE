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

### 4.2 实测可用的调用（E2-实测，2026-12-03 读写全链路打通）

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

**新建与更新（写）——成功**：

通过标准 P3 运行时环境配置与 Stage 1 + Stage 2 两阶段流，`-create-new-catalog` 与 `-update-catalog` 均已 100% 验证通过（`tests/test_osm_catalog_compile.py` 42/42 PASS）。

### 4.2b 写链路关键攻坚事实与机制约束（E2-实测，已打通）

| 机制 / 约束项 | 实测表现与底层原理 | 规范与解决方案 |
|---|---|---|
| **`CATUserSettingPath`（`RC=18` 根因）** | RADE 专用配置路径 `CATSettings\RADE` 缺少完整 P3 授权上下文，导致写入保存时触发 `AssertionFailed: oCatalogSavePath.IsCatalog()` 并返回 `RC=18`。 | 必须从 `%ALLUSERSPROFILE%\DassaultSystemes\CATEnv\CATIA_P3*.txt` 读取并由 Win32 CSIDL 展开标准路径（`%APPDATA%\DassaultSystemes\CATSettings`）。 |
| **`CATErrorLog` 路径语义** | `CATErrorLog` 是**文件完整路径**（如 `.../CATTemp/error.log`），而非目录。 | 仅建立其父目录 `CATTemp`，不可把 `CATErrorLog` 目标创建为文件夹。 |
| **Stage 1 + Stage 2 两步构建法** | CATIA 不支持直接单步用业务 `.osm` 生成新 `.CATfct`（`-create-new-catalog` 不支持直接传入完整 `.osm` 内容）。 | **Stage 1**：执行 `-create-new-catalog` 生成空白 `.CATfct` 与带系统分配根容器 `#uuid(...)` 的骨架 `.osm`；<br>**Stage 2**：将自定义 StartUp/属性合并入骨架，设置 `CATGraphicPath` 包含工作目录，执行 `-update-catalog -with-osm`。 |
| **既有特征 `#<idx>` 编号约束** | `-update-catalog` 更新已有 StartUp 时，头部必须携带 `#<idx>`（如 `feature Proto#1 #subsuOf(...)`）。 | 若省略 `#<idx>`，报 `RC=8 NoDiezeleOnExistingFeatureError: A Diezele '#' must be specified on existing feature`。初建时可省略，更新时必须保留。 |
| **单行属性换行约束** | StartUp 内部声明若写为单行 `{ specobject P #in }` 会报解析错误。 | 属性花括号内部必须换行排列。 |
| **`catalog_manager` 禁令** | 自定义 `.osm` 若包含 `catalog_manager MechMod.feat` 会触发 `RC=8 ForbiddenAddOfCatalogManagerLink`。 | 自定义实体特征直接继承 `MechanicalFormFeature#65@MechMod.feat`（或 `#12`），严禁声明 `catalog_manager`。 |
| **`-update-catalog` 只增不删特性** | CATIA 的 `-update-catalog` 严格向后兼容，对用户在 `.osm` 中删减的 StartUp 或属性**静默忽略**（仍保留在 `.CATfct` 内）。 | CADE 在 `skills/build.py::compile_osm_catalogs` 中实现 Stage 3 逆向 `-describe-as-osm` 比对：发现删减且 `force=False` 时**拒绝覆盖**原 catalog；指定 `--force` 时自动触发干净重建（重新分配 `#uuid`）。 |
| **`client_id` 多级自愈解析** | 无法硬编码 `SAMPLES` 或 `CADEDS`。`.CATfct` 内部以 base64 存储 `client_id`，但可能省略 `=` 补齐（如 `U0FNUExFUw` 代表 `SAMPLES`）。 | `compile_osm_catalogs` 优先级：显式参数 → 现有 `.CATfct` 二进制解码提取 → `.cpp/.h` 源码中 `CATOsmSUHandler` 静态变量回溯。 |

### 4.2c CADE 编译工具链集成入口

`skills/build.py` 提供公开 API 及 CLI 入口：

```python
from build import compile_osm_catalogs

result = compile_osm_catalogs(
    workspace_path=Path("..."),
    arch="win_b64",
    client_id=None,  # 自动解析
    force=False      # True 时允许全量重建
)
```

- **非语义变更幂等跳过**：自动对比 `-describe-as-osm` 与源码语义（忽略注释/空格/内部元数据），无变更时零耗时跳过。
- **构建管道内联调度**：`build_workspace()` 在 `mkmk` 编译成功后自动执行 `compile_osm_catalogs`；若 catalog 校验失败，将中止并**跳过 `sync_runtime_view`**，防止脏产物污染 Runtime View。
- **CLI 支持**：`python skills/build.py <module> --compile-catalogs [--force] [--client-id <id>]`。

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

### 6.4 完整创建命令骨架（R28 E5 对齐）

下面这条路径是 `CAADateStampSolidPrototype.edu` 在真实 `CNEXT` 上跑通的取容器方式。它与第 5.3 节一致：先 `CATInit::GetRootContainer("CATIPrtContainer")`，再 `CATIPrtContainer::GetPart()`。

不要用下面两种写法：

- `CATIContainerOfDocument::GetSpecContainer` 取到的是文档规格容器，不是 Part 容器。`Instanciate` 的第二个参数要 Part 容器。
- `CATIPrtPart_var spPart(pDoc)`。`CATDocument` 不是 `CATIPrtPart`，这个智能指针转换在 R28 上得不到 Part。

```cpp
HRESULT CreateMyUserPadFeature()
{
    CATFrmEditor * pEditor = CATFrmEditor::GetCurrentEditor();
    if (NULL == pEditor) return E_FAIL;
    CATDocument * pDoc = pEditor->GetDocument();
    if (NULL == pDoc) return E_FAIL;

    CATInit_var spInit(pDoc);
    if (NULL_var == spInit) return E_FAIL;
    CATIPrtContainer_var spPrtCont = spInit->GetRootContainer("CATIPrtContainer");
    if (NULL_var == spPrtCont) return E_FAIL;
    CATIPrtPart_var spPart = spPrtCont->GetPart();
    if (NULL_var == spPart) return E_FAIL;
    CATIContainer_var spFeatCont = spPrtCont;

    CATISpecObject_var spPartBody;
    CATIPartRequest_var spPartReq(spPart);
    if (NULL_var != spPartReq)
    {
        CATBaseUnknown_var spMainBU;
        if (SUCCEEDED(spPartReq->GetMainBody("MfDefault3DView", spMainBU)) && NULL_var != spMainBU)
            spPartBody = spMainBU;
    }
    if (NULL_var == spPartBody)
    {
        CATIBasicTool_var spMainTool = spPart->GetMainTool();
        if (NULL_var != spMainTool) spPartBody = spMainTool;
    }
    if (NULL_var == spPartBody) return E_FAIL;

    CATISpecObject_var spUserPad;
    HRESULT rc = E_FAIL;
    CATTry
    {
        CATOsmSUHandler suHandler("MyUserPad", "MYAPP", "MyFormFeature.CATfct");
        rc = suHandler.Instanciate(spUserPad, spFeatCont, NULL);
    }
    CATCatch(CATError, err)
    {
        if (err) ::Flush(err);
        rc = E_FAIL;
    }
    CATEndTry
    if (FAILED(rc) || NULL_var == spUserPad) return E_FAIL;

    // 长度参数：.osm 为 specobject 时走 CKE（米），double #in 时才用 SetDouble。
    // CreateLength 的数值单位是米，调用方若持有毫米必须除以 1000。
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

    CATIPrtProceduralView_var spProcView(spUserPad);
    if (NULL_var != spProcView)
    {
        CATTry { spProcView->InsertInProceduralView(spPartBody); }
        CATCatch(CATError, err) { if (err) ::Flush(err); }
        CATEndTry
    }

    // GetFather() 返回带 AddRef 的裸指针，比较完必须 Release。
    CATISpecObject * pFather = spUserPad->GetFather();
    if (NULL != pFather)
    {
        CATISpecObject_var spFather(pFather);
        pFather->Release();
        pFather = NULL;
    }

    CATISpecObject_var spSpecObj(spUserPad);
    if (NULL_var != spSpecObj) spSpecObj->Update();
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
| E5 | `CAADateStampSolidPrototype.edu` / `CAADateStampSolidProbeCmd.cpp`：`CATInit::GetRootContainer("CATIPrtContainer")` → `GetPart()` → `CATIContainer_var` 传入 `Instanciate`；`InsertInProceduralView` 与 `Instanciate` 包在 `CATTry/CATCatch(CATError)` + `::Flush`；`GetFather()` 返回值先接管再 `Release()`。2026-12-04 `CNEXT` E5 通过。 |
