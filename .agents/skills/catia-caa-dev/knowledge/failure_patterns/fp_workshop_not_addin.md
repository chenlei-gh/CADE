---
id: fp.workshop_not_addin
title: 把 Addin 或虚构 WorkshopAddin 当成开始菜单应用
category: knowledge
domain: failure_patterns
severity: wrong_capability
apis: [CATIWorkshop, CATIAfrGeneralWksAddin, CATCmdWorkbench, CATIEditor]
frameworks: [ApplicationFrame]
keywords: [workshop, start menu, CATIWorkshop, InitWorkshop, workshopaddin, CreateWorkbench, 开始菜单]
tags: [failure_pattern, ui, workshop, template]
release: [R19, R28]
automation: none
---

# 把 Addin 或虚构 WorkshopAddin 当成开始菜单应用

## 症状

生成或手写之后，CATIA 能编过，工具条也可能出现，但「开始」菜单里没有新应用。另一种情况是代码里出现 `InitWorkshop`、`AddWorkshopPages`、`RegisterDocumentTypes`，或者工作台类直接继承 `CATCmdWorkbench`。

## 原因

CADE 现有的 `create_workbench()` 注册的是 `CATIAfrGeneralWksAddin`。这只往已有应用加工具条。

`templates/workshopaddin/` 里的三个方法不在 `CATIWorkshop` 上。`templates/workbench/WorkbenchClass.h` 的继承关系也和官方工作台不同。这两个模板都不是生产入口。

## 正确边界

「开始」菜单应用按官方样例 `CAAAfrGeometryWks` 加 `CAAAfrGeoCreationWkb`：

1. 文档实现 `CATIEditor` 和 `CATIDocumentEdit`。
2. Workshop 实现 `CATIWorkshop`，类名等于 Workshop 名。
3. `CreateWorkshop()` 使用 `NewAccess(CATCmdWorkshop, ...)`。
4. `GetWorkbenchInterface()` 返回 `CATIxxxConfiguration`。
5. 工作台实现该接口，`CreateWorkbench()` 使用 `NewAccess(CATCmdWorkbench, ...)`，类本身继承 `CATBaseUnknown`。

细节和证据见 [workshop_application.md](../ui/workshop_application.md)。

## 不要做的修复

- 不要改 `create_workbench()` 去实现 `CATIWorkshop`。那会破坏已经闭环的工具条生成。
- 不要把 `templates/workshopaddin/` 改名后继续生成。先有官方样例形状的新生成器，再谈写入。
- 不要用 `CATIPrtWksConfiguration` 假装能挂进零件设计。产品字典里有实现，CAADoc 样例索引没有。
