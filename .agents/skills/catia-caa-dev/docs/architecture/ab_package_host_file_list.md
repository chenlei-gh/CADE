# A/B Package Host 文件清单

**状态**：Host 文件已按本清单在内存中渲染（`package_host_generator.py` + `templates/package_host/`），未写入任何工作区，未编译，未实机。
**日期**：2026-12-04
**范围**：只列 Host 的命令、Addin、Header、字典行、NLS/Rsc 和 IdentityCard。
**不授权**：生成 package 工程，把 `package` 加入 `SUPPORTED_MOUNT_MODES`，修改 A/B 模板或已通过 E5 的原型。

本清单的文件角色来自已实机加载的 `HostLoadProbe`。探针没有的文件一律标为待设计，不从命令模板补全。

Host 加载成功不是 package，也不是 Framework E5。

## 1. 实测依据

本轮重读了 `D:/Vault/FSWorkspaces/HostLoadProbe` 的源码、字典、资源、IdentityCard、宏和证据文件。没有编译，没有启动 CATIA。

| 事实 | 依据 | 状态 |
|---|---|---|
| 只有一个 Module：`HostLoadMod` | `HostLoadProbe.edu/Imakefile.mk` 只有 `MODULES += HostLoadMod`；源码 `.cpp` 只有 Addin 和 Command | 已证实 |
| 字典只有一行，且是三列 | 源字典与 `win_b64/code/dictionary/HostLoadProbe.dico` 都是 `HostLoadModAddin CATIAfrGeneralWksAddin libHostLoadMod` | 已证实 |
| 没有 StartUp Catalog | 工作区递归搜索 `*.osm`、`*.CATfct` 均为空 | 已证实 |
| Host 不链接 A/B | `Imakefile.mk` 的 `WIZARD_LINK_MODULES` 只有 `JS0GROUP`、`JS0FM`、`CATApplicationFrame`、`CATDialogEngine`、`DI0PANV2`；工程内没有 A/B 实现库 | 已证实 |
| DLL 仍在 | `win_b64/code/bin/HostLoadMod.dll`，34816 字节 | 已证实文件存在；本轮未重编 |
| 加载链曾在 R28 跑通 | `host_load_evidence.txt` 的阶段顺序 | 先前会话的运行时证据；本轮只重读文件，未重跑 |

`mkCAAV5Licensing.cpp` 是编译生成物，不是 Host 源文件，不进入清单。

## 2. 实测文件

| 路径 | 角色 | 实测内容 |
|---|---|---|
| `HostLoadProbe.edu/Imakefile.mk` | Framework 模块清单 | 只登记 `HostLoadMod` |
| `HostLoadProbe.edu/IdentityCard/IdentityCard.xml` | Framework 前置 | `System`、`ApplicationFrame`、`Dialog`、`DialogEngine`，全部 `access="Protected"` |
| `HostLoadProbe.edu/HostLoadMod.m/Imakefile.mk` | Module 构建 | `BUILT_OBJECT_TYPE=SHARED LIBRARY`；只链接上面五个 Dassault 库 |
| `HostLoadMod.m/LocalInterfaces/HostLoadModAddin.h` | Addin 声明 | `CreateCommands()`、`CreateToolbars()`；继承 `CATBaseUnknown` |
| `HostLoadMod.m/src/HostLoadModAddin.cpp` | Addin 实现与 Header 声明 | `TIE_CATIAfrGeneralWksAddin`；`MacDeclareHeader(HostLoadProbeCmdHdr)` 写在这个文件里 |
| `HostLoadMod.m/LocalInterfaces/HostLoadProbeCmd.h` | 命令声明 | 继承 `CATStateCommand`；只有构造、析构、`BuildGraph()` |
| `HostLoadMod.m/src/HostLoadProbeCmd.cpp` | 命令实现 | `CATCreateClass`；`BuildGraph()` 取空闲状态后 `RequestDelayedDestruction()` |
| `CNext/code/dictionary/HostLoadProbe.dico` | 接口定位 | 一行：`HostLoadModAddin CATIAfrGeneralWksAddin libHostLoadMod` |
| `CNext/resources/msgcatalog/HostLoadProbe.CATNls` | 默认 NLS | 命令、Addin、工具栏标题 |
| `CNext/resources/msgcatalog/Simplified_Chinese/HostLoadProbe.CATNls` | 中文 NLS | 与英文相同的 key；文件无 BOM，按 GBK 可正确解码 |
| `CNext/resources/msgcatalog/HostLoadProbeCmdHdr.CATRsc` | Header 图标 | `HostLoadProbeCmdHdr.HostLoadMod.HostLoadProbeCmd.Icon.Normal/Large` |
| `CNext/resources/graphic/icons/normal/I_simple.bmp` | 普通图标 | 被 CATRsc 引用；本轮只确认文件存在 |
| `CNext/resources/graphic/icons/normal/I_simple_32.bmp` | 大图标 | 同上 |
| `HostLoadProbe.CATScript` | 进程内启动宏 | 位于工作区根，不在 Framework 内 |

没有单独的 Header `.cpp`。Header 由 Addin 源文件里的 `MacDeclareHeader` 声明。Package 若要拆出独立 Header 文件，属于待设计，不能把探针没有的文件写成已存在。

NLS 里出现 `HostLoadProbeDlg`、`State1`、`State2`、`State3`。命令源码没有对话框，也没有读取这些 key。它们是现存资源里的未使用条目，不是 Host 必需文件。

## 3. 四步加载链

命令标识在三处一致：`HostLoadMod.HostLoadProbeCmd`。

| 步骤 | 实测动作 | 证据 | 状态 |
|---|---|---|---|
| Addin 加载 | `HostLoadModAddin` 构造 | `STAGE=ADDIN_CONSTRUCTOR` | 已证实 |
| Header 注册 | `CreateCommands()` 执行 `new HostLoadProbeCmdHdr("HostLoadMod.HostLoadProbeCmd", "HostLoadMod", "HostLoadProbeCmd", NULL)` | `STAGE=CREATE_COMMANDS` | 已证实 |
| `StartCommand` 分发 | 宏调用 `CATIA.StartCommand "HostLoadMod.HostLoadProbeCmd"` | 有 `MACRO_BEFORE_START`，没有 `MACRO_START_ERROR`，随后进入构造 | 已证实 |
| 命令实例化 | `CATCreateClass` 路径创建 `HostLoadProbeCmd`，进入 `BuildGraph()`，再析构 | `CONSTRUCTOR`、`BUILDGRAPH`、`DESTRUCTOR` | 已证实 |

字典行只能证明接口映射存在。它单独不能证明这四步。这次是阶段文件把四步分开记录后，才算加载链通过。

`CreateToolbars()` 只创建 `HostLoadModTlb` 并 `AddToolbarView`。它没有 `SetAccessChild`，也没有把 Header 放进工具栏。因此本探针证明的是命令可被 `StartCommand` 启动，不是工具栏按钮可点击。

## 4. 三件结束不是一件事

证据文件的实际顺序是：

```text
ADDIN_CONSTRUCTOR
CREATE_COMMANDS
CREATE_TOOLBARS
MACRO_BEFORE_START
CONSTRUCTOR
BUILDGRAPH
DESTRUCTOR
MACRO_AFTER_START
```

| 事件 | 本探针里如何发生 | 不能推出的结论 |
|---|---|---|
| 命令结束 | `BuildGraph()` 调用 `RequestDelayedDestruction()`，随后写 `DESTRUCTOR` | 不能推出任意 `BuildGraph()` 都是同步批处理 |
| 宏结束 | 命令析构之后才写 `MACRO_AFTER_START` | 不能推出宏结束等于进程退出 |
| 进程退出 | 宏最后调用 `CATIA.Quit`；先前会话记录 `run.py --macro` 返回 0 且 CATIA `not_running` | 本轮未重跑，不能把旧退出记录当作新的 package 证据 |

本探针能在一个宏里看到析构，是因为命令立即请求销毁。Package Host 一旦要创建对象、修改、保存和重开，不能把这些动作都塞进同一次 `BuildGraph()` 后声称已经完成。

## 5. 冻结的 Host 边界

这些边界由探针源码直接支持：

- Host 是 `SHARED LIBRARY`，由 `CATStateCommand` 和 `CATIAfrGeneralWksAddin` 进入 CATIA 进程。
- Host 只依赖自己用到的 Dassault 库。当前四个 IdentityCard 前置全部是 `Protected`。
- Host 不拥有 `.osm` 或 `.CATfct`。对象实例化仍由 A、B 各自的 StartUp Catalog 负责。
- Host 源码不包含、不调用 A/B 的 C++ 函数。
- DICO 只负责把 Addin late type 定位到 Host 库。它不表示模块加载顺序，也不代替 Catalog。
- IdentityCard 只记录 Framework 前置。它不表示 A、B、Host 的加载顺序，也不表示 Host 链接了 A/B。

Package 以后把三份前置做并集时，沿用 `skills/package_mount_rules.py` 的结构化规则。本清单不新增合并算法。

## 6. Package Host 应复用的角色

将来的 Host Module 保留下列角色。类名、模块名和命令名仍待设计，不得直接把 `HostLoadProbe` 改名后当成 package。

| 角色 | 探针中的对应物 | Package 约束 |
|---|---|---|
| Framework 模块登记 | `MODULES += HostLoadMod` | 将来同时登记 A、B、Host；A/B 行不由本清单设计 |
| Module `Imakefile.mk` | `SHARED LIBRARY` 加五个 Dassault 库 | 不得把 A/B 实现库写入 `LINK_WITH` |
| Addin 头/源 | `HostLoadModAddin.*` | 继续实现 `CATIAfrGeneralWksAddin` |
| Header 声明 | Addin 源文件中的 `MacDeclareHeader` | 标识保持 `<Module>.<Command>`，并与 `StartCommand` 字符串一致 |
| 命令头/源 | `HostLoadProbeCmd.*` | 继续是 `CATStateCommand`；不得在这里调用 A/B 函数 |
| Framework 字典 | 单行三列字典 | Host 行只登记自己的 Addin；A/B 行另属各自实现，合并必须结构化 |
| 英文/中文 NLS | 两个 `HostLoadProbe.CATNls` | 中文文件保持 GBK；只保留实际使用的 key |
| Header CATRsc 与图标 | `HostLoadProbeCmdHdr.CATRsc` 和两张 BMP | 图标文件是否替换待设计 |
| 启动宏 | 工作区根的 `HostLoadProbe.CATScript` | 只负责写阶段和调用 `StartCommand`；重开验证不能靠这一份宏 |

## 7. 待设计

以下内容探针没有提供，禁止用模板猜测补文件：

1. Host 在不链接 A/B 实现库时，如何取得并实例化两份 StartUp。
2. 同一 CATIA 会话如何分别找到 A、B 两份 Catalog。
3. 三个 Module 的字典如何进入同一个运行时字典。现有按文件名复制会让同名 `.dico` 互相覆盖，本清单不解决这个问题。
4. 创建、保存、退出进程、重开所需的多会话驱动。当前宏在同一次 `CATMain` 里调用 `CATIA.Quit`。
5. C1/C2/C3 证据由哪个命令写入。当前命令不创建对象。
6. Package 的类名、命令名、模块名和图标是否继续使用 `I_simple`。

在这六项有单独设计并得到确认前，不生成 package 工程。

## 8. 禁止事项

- 不把本探针复制进 A/B 生成器。
- 不把 Host 加载成功写成 Framework E5。
- 不让 Host 直接调用或链接 A/B。
- 不为 Host 生成 StartUp Catalog。
- 不用字符串拼接生成字典或 IdentityCard。
- 不修改 `CAADateStampSolidPrototype.edu`。
