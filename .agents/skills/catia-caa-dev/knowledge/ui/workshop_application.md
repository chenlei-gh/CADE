---
id: ui.workshop_application
title: Start Menu Application / Workshop
category: knowledge
domain: ui
keywords: [workshop, CATIWorkshop, start menu, application, CATIEditor, CATIWorkbench, CATIxxxConfiguration, document]
apis: [CATIWorkshop, CATIWorkbench, CATCmdWorkshop, CATCmdWorkbench, CATIEditor, CATIDocumentEdit, CATIDocAlias, CATIAfrGeneralWksAddin]
requires: [ui.workbench_patterns]
patterns: []
examples: []
release: [R19, R28]
tags: [ui, workshop, workbench, application, start-menu]
---

# 开始菜单应用（Workshop）

## 三层不要混

| 用户看到的 | CAA 对象 | 实现接口 | CADE 现在能不能生成 |
|---|---|---|---|
| 已有应用里多一条工具条 | Addin | `CATIAfrGeneralWksAddin` 或 `CATIPrtWksAddin` | 能。`create_workbench()` 只做这一层 |
| 某个应用内部的一个工作台 | Workbench | 该 Workshop 暴露的 `CATIxxxConfiguration` | 不能 |
| 「开始」菜单里的一个应用 | Workshop，并且绑定一种文档 | `CATIWorkshop`，文档侧还要 `CATIEditor` | 不能 |

`create_workbench()` 的字典行是 `XxxAddin CATIAfrGeneralWksAddin libXxx`。它往已有通用工作台加工具条，不创建「开始」菜单项。这条路径已经在 B28 上闭环，不要改它的接口、字典或生成内容。

## 官方形状

证据来自 B28 头文件和 CAADoc 样例 `CAAApplicationFrame.edu`，不是来自 `templates/workshopaddin/`。

Workshop 样例是 `CAAAfrGeometryWshop.m/src/CAAAfrGeometryWks.cpp`：

- 实现 `CATIWorkshop`，字典行是 `CAAAfrGeometryWks CATIWorkshop libCAAAfrGeometryWks`
- `CATImplementClass(CAAAfrGeometryWks, Implementation, CATBaseUnknown, CATNull)`
- `CreateWorkshop()` 用 `NewAccess(CATCmdWorkshop, ...)`，返回 `CATCmdWorkshop*`
- `GetWorkbenchInterface()` 返回 `"CATICAAAfrGeometryWksConfiguration"`
- `GetAddinInterface()` 返回 `"CAAIAfrGeometryWksAddin"`

`CATIWorkshop.h`（ApplicationFrame，U5）上的方法只有：

- `CreateCommands()`
- `CreateWorkshop()`
- `GetWorkbenchInterface()`
- `GetAddinInterface()`

头文件约束：实现类的名字必须等于 Workshop 名。`GetWorkbenchInterface()` 返回的接口名必须是 `CATIxxxConfiguration`，并且派生自 `CATIWorkbench`。`GetAddinInterface()` 返回的接口名必须是 `pppIxxxAddin`，并且派生自 `CATIWorkbenchAddin`。

工作台样例是 `CAAAfrGeoCreationWbench.m/src/CAAAfrGeoCreationWkb.cpp`：

- 实现上面那个 Configuration 接口，不继承 `CATCmdWorkbench`
- `CATImplementClass(CAAAfrGeoCreationWkb, Implementation, CATBaseUnknown, CATNull)`
- `CreateWorkbench()` 用 `NewAccess(CATCmdWorkbench, ...)`，返回 `CATCmdWorkbench*`
- `GetAddinInterface()` 返回该工作台自己的 Addin 接口名

文档侧，CAADoc 字典里 `CAAGeom` 实现 `CATIEditor` 和 `CATIDocumentEdit`，`CAAGeometry` 实现 `CATIDocAlias`。`CATIEditor::GetEditor()` 的头文件说明它在 File/New 或 File/Open 时被调用。没有这层，只有 Workshop 类不会变成「开始」菜单里的一种文件。

新文档不会自带零件设计的规格树、草图或特征。产品里 `PrtWks` 实现 `CATIWorkshop`，`PrtCfg` 等实现 `CATIPrtWksConfiguration`。后者是往零件设计挂工作台，不是新应用。`CATIPrtWksConfiguration` 在产品 `.dic` 里有实现，CAADoc 样例索引对它是零引用。没有样例之前不要生成这条。

## 不能用的仓库模板

| 位置 | 问题 |
|---|---|
| `templates/workshopaddin/` | `InitWorkshop`、`AddWorkshopPages`、`RegisterDocumentTypes` 不在 `CATIWorkshop` 上。`method_index` 对 `InitWorkshop` 返回 NOT-FOUND |
| `templates/workbench/WorkbenchClass.h` | 直接继承 `CATCmdWorkbench`。官方工作台不是这样写的。生产入口 `inspect_create_workbench()` 也不读这个文件，它内联生成 Addin |

`skills/generator.py` 能渲染这两个模板，但它的文件头写明自己没有接入 Kernel。`develop()` / `create_workbench()` 不走它。不要把渲染结果当成「开始」菜单应用。

## 以后补生成器时的边界

新能力必须单独命名，不能塞进 `create_workbench()`。最小闭环是：文档编辑器、一个 `CATIWorkshop`、一个 Configuration 工作台、字典和 NLS。验收不能停在编译通过，要在临时工作区里用 CADE 启动 CATIA，确认「开始」菜单里真有这一项。
