# A/B 共存证据格式：C1、C2、C3

**状态**：证据格式已用于 5 个 package（`EntryPkg` / `SecondPkg` / `RemovPkg` / `InterPkg` / `ElemPkg`）的 R28 实机验收，全部 11/11 PASS。旧汇总评分器于 2026-12-04 封顶为 E4，不再授予 Framework E5。
**日期**：2026-12-07
**范围**：规定 package 验收的独立证据。探针模板未改。

旧探针仍输出三个综合布尔值。`evaluate_coexistence` 可以把它们的总评记为 PASS，但证据等级封顶 `E4`，`framework_e5` 固定为 `NOT_EVALUATED`。Framework E5 只能由 `evaluate_framework_e5` 根据下面 11 项独立记录判定。

## 1. 为什么现有结果不够

| 位置 | 当前行为 | 问题 |
|---|---|---|
| `templates/form_feature/FormFeatureProbe.cpp.tpl` | `c1_coexist_valid`、`c2_dual_restore_valid`、`c3_crud_valid` 各是一个布尔值 | C3 把识别、访问、修改、删除合成一项 |
| `skills/form_feature_verifier.py` 的 `evaluate_coexistence` | 仍读取 `C1_coexist`、`C2_dual_restore`、`C3_crud_operations` 三个汇总项 | 汇总 PASS 现在封顶 `E4`，`framework_e5` 固定 `NOT_EVALUATED`；不再写成 `E5_WORKFLOW` |
| `HostLoadProbe` | 只记录命令加载阶段 | 没有创建、保存、重开、修改或删除 |

探针模板仍保持不动。汇总评分器只改了等级封顶，没有改成读取 11 份独立文件。

## 2. 三个认证不能互相替代

| 认证 | 证明的事情 | 不证明的事情 |
|---|---|---|
| Prototype E5 | 某个手写原型在 CATIA R28 实机通过 | CADE 能生成它 |
| Generator E5 | CADE 实际生成的单独 A 或单独 B 工程在 R28 通过 | A、B 能在同一个 CATPart 共存 |
| Framework E5 | CADE 生成的 package 在同一 CATPart 完成下面每一项必需检查 | 所有 CATIA 工具都具备该能力 |

Host 加载链、编译成功和旧综合 PASS 都不是上表中的任何一项。

## 3. 总规则

每项检查独立记录 `PASS`、`FAIL` 或 `NOT_EVALUATED`。

- 缺字段、未运行、沿用其他检查的结果，一律是 `NOT_EVALUATED`，不是 `FAIL`。
- 运行后观测值与期望值不一致，才是 `FAIL`。
- 没有任何汇总字段。禁止从若干 PASS 算出一个 `overall_status` 再授予 Framework E5。
- 必需检查中只要有一项不是 `PASS`，Framework E5 就不成立。
- 选择只接受 `CATPathElement` 路径证据。界面点击选择是单独的非必需检查，默认 `NOT_EVALUATED`。
- 删除 A 和删除 B 使用两份独立副本。禁止在同一份文档上先删一个再删另一个。

## 4. 文件格式

每项检查一个 JSON 文件。建议目录：

```text
<evidence-root>/
  manifest.json
  C1_coexist.json
  C2_document_restore.json
  C2_process_restart.json
  C3_identify_a.json
  C3_identify_b.json
  C3_path_a.json
  C3_path_b.json
  C3_modify_a.json
  C3_modify_b.json
  C3_delete_b.json
  C3_delete_a.json
  C3_ui_select_a.json
  C3_ui_select_b.json
```

`manifest.json` 只登记文件名、文档副本和会话，不保存结论。`package_e5_driver.py` 按下面的结构写出，`checks` 是对象列表而不是文件名列表，因为每一项都要带上自己的副本和进程：

```json
{
  "schema_version": "2.0",
  "schema_kind": "ab_coexistence_manifest",
  "certification_scope": "framework_e5",
  "package_name": "EntryPkg",
  "generated_by_cade": true,
  "mount_mode_registered": true,
  "catia_version": "B28",
  "mode": "run",
  "runner_injected": false,
  "checks": [
    {
      "check_id": "C3_delete_b",
      "file": "C3_delete_b.json",
      "source_dir": "C3_phase_delete_b",
      "document_copy": "D:\\Vault\\FSWorkspaces\\C3CopyDeleteB.CATPart",
      "session_id": null,
      "process_id": 38156
    }
  ]
}
```

`catia_version` 读自 `config/caa_env_config.txt`，是本机配置的版本，不是对产生证据的那个 CATIA 的测量。`runner_injected` 为 `true` 表示本次是测试或人工注入的 runner，不是 `run.run_catia_macro`。证据根目录是 `<workspace>/<Package>Evidence/`。

同目录下的 `framework_e5.json` 是 `evaluate_framework_e5` 的输出存档，不是检查记录，也不参与评分。

单项文件：

```json
{
  "schema_version": "2.0",
  "schema_kind": "ab_coexistence_check",
  "check_id": "C3_delete_b",
  "status": "NOT_EVALUATED",
  "required_for_framework_e5": true,
  "session_id": null,
  "process_id": null,
  "document_copy": null,
  "expected": {},
  "observed": {},
  "evidence_files": []
}
```

`session_id` 标识一次 CATIA 进程。`document_copy` 标识一份独立 CATPart。两个删除检查的 `document_copy` 必须不同；若还跨进程，`session_id` 也必须不同。

## 5. C1：同一文档共存

检查 `C1_coexist`。它只证明创建结束后的同一份未关闭文档。

| 字段 | 期望 |
|---|---|
| `document_count` | `1` |
| `partbody_feature_count` | `1` |
| `part_root_tool_count` | `1` |
| `feature_in_named_partbody` | `true` |
| `tool_under_part_root` | `true` |
| `tool_inside_partbody` | `false` |
| `feature_at_part_root` | `false` |

观测值必须来自创建后的对象计数和父节点，不来自生成器日志。C1 不证明保存或重开。

**`tool_under_part_root` 的口径随 `tool_type` 不同**（键名不变，避免破坏已有记录）：

| `tool_type` | B 的实际父节点 | `tool_under_part_root` 判据 |
|---|---|---|
| `set` | Part 根直接子节点 | B 的 `GetFather()` 就是 Part |
| `element` | 一个由 Host 先建好的 `MechanicalSet` 容器，该容器挂在 Part 根 | B 位于 Part 子树内，且父链到达 Part 的途中**不穿过**在用 PartBody |

`part_root_tool_count` 同理：element 下它统计的是 Part 子树内、PartBody 之外的 B 数量，不是 Part 直接子节点数量。

element 口径的原因是 R28 实测行为：`CATIDescendants::Append` 对 `MechanicalElement` 派生的 StartUp 挂 Part 根**静默失败**（返回 `S_OK`、不抛异常、子节点数不变），只有 `MechanicalSet` 能挂在 Part 根。因此 element 模式下 Host 先实例化 `<BTool>Set` 容器并挂到 Part，再把 B 挂到容器下。

## 6. C2：保存、关闭、重开

文件状态和进程状态分开。

| 检查 | 必需 | 通过条件 |
|---|---|---|
| `C2_document_restore` | 是 | 保存后关闭文档，再打开同一文件；A 仍为 1，B 仍为 1，位置与 C1 的父节点判定一致（口径见 §5 的 `tool_type` 表） |
| `C2_process_restart` | 是 | 上述文件在一个新的 CATIA 进程中打开，两个计数和位置仍然成立 |

同一进程内关闭再打开，只能评定 `C2_document_restore`。它不能顺带评定 `C2_process_restart`。

两次检查都要记录保存路径、关闭动作、重新打开路径，以及打开后的计数。路径相同但计数缺失，是 `FAIL`；没有执行重开，是 `NOT_EVALUATED`。

**实现约束（R28 实测得出）**：

- 关闭文档会销毁拥有该命令的 editor，所以保存/关闭/重开必须由宏执行，C++ 命令只能观察。
- 观察命令不写 verdict，只写 `status: OBSERVED` 与树计数；PASS/FAIL 由 `package_c2_evidence.py` 结合宏 trace 判定。
- 进程身份用 `process_id`（`GetCurrentProcessId()`，单一编译单元），不用 `session_id`。`session_id` 曾经是头文件 `static`，同一进程内两个编译单元各持一份，会报出不同值，使“新进程”无从证明。
- `creation_process_id` 必须从 phase A 自己的 `C2_observe.json` 读取，不能取自另一份日志，否则比较不同源。

## 7. C3：识别、访问、修改、删除

### 7.1 识别

| 检查 | 期望 |
|---|---|
| `C3_identify_a` | 读到 A 的 StartUp 或 late type，且不等于 B |
| `C3_identify_b` | 读到 B 的 StartUp 或 late type，且不等于 A |

只找到一个对象并假设另一个也存在，是 `FAIL`。

### 7.2 路径访问

| 检查 | 期望 |
|---|---|
| `C3_path_a` | `CATPathElement` 能到达 A，终点实现与 `C3_identify_a` 是同一个实现 |
| `C3_path_b` | `CATPathElement` 能到达 B，终点实现与 `C3_identify_b` 是同一个实现 |

身份比较使用 `CATPathElement::FindElement(const CATBaseUnknown*)`（头文件声明返回 1 表示找到）。R28 实机证明 `CurrentElement()` 返回的接口指针与 `CATISpecObject_var` 转出的 `CATBaseUnknown*` 不是同一个指针，即使路径深度正确（A=3，B=2）裸指针相等也是 false。因此裸指针相等不能作为本检查的判据。`CurrentElement()` 仍被读取且不 Release。

路径深度正确但 `FindElement` 未找到该对象，是 `FAIL`。

`C3_ui_select_a` 和 `C3_ui_select_b` 不是 Framework E5 必需项。没有真实界面选择记录时保持 `NOT_EVALUATED`，禁止由路径检查推导。

### 7.3 修改并读回

| 检查 | 期望 |
|---|---|
| `C3_modify_a` | 修改前值、写入值、读回值都被记录；读回值等于写入值，且不等于修改前值 |
| `C3_modify_b` | 同上，作用于 B 的独立属性 |

修改 A 的成功不能作为 B 的证据。读回失败或缺读回记录，不是 PASS。

### 7.4 删除隔离

两份副本的初始状态都必须是 A=1、B=1。

| 检查 | 副本 | 操作后的期望 |
|---|---|---|
| `C3_delete_b` | 副本 1，只删除 B | A=1，B=0 |
| `C3_delete_a` | 副本 2，只删除 A | A=0，B=1 |

任一检查若使用了另一项已经删除过的文档，整项为 `FAIL`，不能改记为 `NOT_EVALUATED`。删除后必须重新计数，不能只记录删除调用返回成功。

## 8. Framework E5 的必需项

以下 11 项全部为 `PASS` 才可以称 Framework E5：

1. `C1_coexist`
2. `C2_document_restore`
3. `C2_process_restart`
4. `C3_identify_a`
5. `C3_identify_b`
6. `C3_path_a`
7. `C3_path_b`
8. `C3_modify_a`
9. `C3_modify_b`
10. `C3_delete_b`
11. `C3_delete_a`

界面选择不在清单内。

另外必须同时满足：

- `generated_by_cade` 为 `true`，且工程由已注册的 `generate_custom_tool(mount_mode="package")` 产出。直接调用 `write_package` 不算。
- 运行环境是 CATIA R28 实机，不是模板单元测试或编译结果。
- A 的证据包含 PartBody 父节点；B 的证据包含符合 §5 `tool_type` 口径的 Part 层父节点，且 B 不实现 `CATIBuild`、`CATIBuildShape`。
- 非实体 A 模式尚未定义单独检查。不得用实体拓扑结果代替它，也不得把实体 Build 要求扩到所有 A 对象。

## 9. 当前状态

以正式入口生成的 `EntryPkg` 为准。最近一次是 2026-12-07 由 `package_e5_driver.py`
完成的机器判定（见 9.1）。调用是
`generate_custom_tool("D:/Vault/FSWorkspaces", "EntryPkg", mount_mode="package")`，
返回 `generated_by_cade=true`、`mount_mode_registered=true`、`framework_e5=NOT_EVALUATED`、
`proves_runtime=false`。生成器本身仍不能把 `framework_e5` 写成 PASS。

直接写盘的 `AuditPkg` 也曾在 2026-12-04 跑过同一套 11 项并且 PASS。那一轮不满足
`generated_by_cade` 的正式入口条件，不能用来授予 Framework E5。下表只记 `EntryPkg`。

| 检查 | 状态 | 依据 |
|---|---|---|
| `C1_coexist` | **PASS** | phase A 的 `C1_coexist.json` 按 `observed` 重判：一份文档，A=1、B=1，父节点符合 §5 的 `tool_type` 口径；不采信文件自带 `status` |
| `C2_document_restore` | **PASS** | 同一进程 `process_id=20840`：保存→关闭→重开后 A=1、B=1 |
| `C2_process_restart` | **PASS** | 新进程 `process_id=5776`，与 creation `20840` 不同；观察项一致 |
| `C3_identify_a` / `C3_identify_b` | **PASS** | 同一 `C3CoexistBase.CATPart`；类型 `EntryPkgAFeature` / `EntryPkgBTool` |
| `C3_path_a` / `C3_path_b` | **PASS** | `FindElement` 返回 1；深度 A=3、B=2。这是规格路径，不是界面点选 |
| `C3_modify_a` | **PASS** | `Length`：0.0 → 写入 7.5 → 读回 7.5 |
| `C3_modify_b` | **PASS** | `ToolEnabled`：0 → 写入 3 → 读回 3 |
| `C3_delete_b` | **PASS** | 独立副本 `C3CopyDeleteB.CATPart`：A 1→1，B 1→0 |
| `C3_delete_a` | **PASS** | 独立副本 `C3CopyDeleteA.CATPart`：A 1→0，B 1→1 |
| `C3_ui_select_a` / `C3_ui_select_b` | NOT_EVALUATED | 非必需项；界面选择未验证 |
| `framework_e5` | **成立** | 正式入口生成的 `EntryPkgFw.edu` 在 CATIA R28 上完成上述 11 项，全部 PASS |

### 9.0 其他已通过 package（2026-12-07 实机）

同一套 11 项、同一驱动、同一正式入口，以下 5 个包全部 `framework_e5=PASS`、`mode=run`、
`runner_injected=false`、`catia_version=B28`：

| 包 | `tool_type` | `framework_e5` | `C3_path_a` 深度 | `C3_path_b` 深度 | 删除隔离（delete_b / delete_a） |
|---|---|---|---|---|---|
| `EntryPkg` | `set` | **PASS**（11/11） | 3 | 2（Part → B） | A 1→1、B 1→0 / A 1→0、B 1→1 |
| `SecondPkg` | `set` | **PASS**（11/11） | 3 | 2（Part → B） | A 1→1、B 1→0 / A 1→0、B 1→1 |
| `RemovPkg` | `set` | **PASS**（11/11） | 3 | 2（Part → B） | A 1→1、B 1→0 / A 1→0、B 1→1 |
| `InterPkg` | `set` | **PASS**（11/11） | 3 | 2（Part → B） | A 1→1、B 1→0 / A 1→0、B 1→1 |
| `ElemPkg` | `element` | **PASS**（11/11） | 3 | 3（Part → 容器 → B） | A 1→1、B 1→0 / A 1→0、B 1→1 |

上表的深度与删除计数全部取自各包 `<check_id>.json` 的 `observed`，不是从 `status` 反推。
5 个包的 A 深度均为 3；4 个 set 包的 B 深度均为 2；`ElemPkg` 的 `path_b_depth=3` 是 element
容器挂载生效的直接证据，它与 set 包相比多出的一层正是 Host 先建的 `<BTool>Set` 容器。
删除隔离 5 个包完全一致：`delete_b` 后 A 仍为 1，`delete_a` 后 B 仍为 1，两项各用独立副本。

**`tool_type` 的实现方式（2026-12-07）**：Host 模板里的两种口径用标记块区分，而不是 Python 里的
C++ 字符串常量：

```c
/*CADE:SET*/
    <set 口径原文，一字未动>
/*CADE:ELEMENT*/
    <element 口径版本>
/*CADE:END*/
```

`package_host_generator._apply_mode_blocks` 按 `tool_type` 收起其中一个分支；空的 set 分支合法
（element-only 新增），空的 element 分支报错，标记残留也报错。C++ 留在 `.tpl` 里可审阅、可编译。

**不回归的证据**：改动后重新渲染的 set 模式 14 个 Host 文件与改动前逐字相同；4 个 set 基线包
在改动后重跑驱动仍全部 11/11 PASS。

**本轮修掉的真实缺陷**：此前 element 模式渲染出的 Host 与 set 逐字相同（B 侧全 0），
根因是模板只有 `{{ELEMENT_HELPERS}}` 一个 element 占位符，generator 里另外 9 个
element 键在模板中根本不存在（死代码）；同时 `package_orchestrator.render_host_module_files`
漏传 `tool_type`。改为标记块并补传后，element 首次真正走对分支。

`evaluate_coexistence` 的汇总 PASS 已封顶为 `E4`，且返回值里 `framework_e5` 固定为 `NOT_EVALUATED`。它仍然不读 11 份独立证据。Framework E5 由 `evaluate_framework_e5` 判定：11 项记录全部 `status=PASS` 且 `check_id` 与键一致，并且 `generated_by_cade` 与 `mount_mode_registered` 都为 true。缺记录是 `NOT_EVALUATED`，任一 `FAIL` 是 `FAIL`，标志不足即使 11 项 PASS 也是 `NOT_EVALUATED`。聚合器的 `proves_runtime` 永远为 false：它只给提交的记录打分，不证明本次进程启动过 CATIA。

C2 的判定完全在 `package_c2_evidence.py` 中，使用 `process_id` 而非 `session_id`。旧的、基于 `session_id` 的 PASS 已作废，本轮结果为修正后的首次重跑。

### 9.1 机器判定入口

`package_e5_driver.py` 把上面的流程串成一次调用：

```bash
# 1) 生成并把返回值存成 JSON。它是两个生成标志的唯一来源，所以必须留存。
#    mount_selector 没有 CLI，只能从 Python 调用：
#      import json, sys
#      sys.path.insert(0, "skills")
#      from mount_selector import generate_custom_tool
#      record = generate_custom_tool("D:/Vault/FSWorkspaces", "EntryPkg", mount_mode="package")
#      open("EntryPkgEvidence/generation_record.json", "w", encoding="utf-8").write(json.dumps(record))
# 2) 用 CADE 编译 EntryPkgFw.edu
# 3) 启动 8 次 CATIA（C2 两次、C3 六次），写出 11 份记录和 manifest，再评分
python skills/package_e5_driver.py "D:/Vault/FSWorkspaces" EntryPkg --generation-record "D:/Vault/FSWorkspaces/EntryPkgEvidence/generation_record.json"
```

它不接受调用方声明的布尔标志。`generated_by_cade` 与 `mount_mode_registered` 只从生成记录读取，下列记录一律按两个标志都为 false 处理，结果至多 `NOT_EVALUATED`：没有生成记录；记录不是 `ok`；记录指向另一个包；`mount_mode` 不是 `package`；`dry_run` 为 true（`generate_custom_tool(dry_run=True)` 也返回 `generated_by_cade=true`，但干跑不写工程）；记录本身报告任一标志为 false（直接调用 `write_package`）。

`--reevaluate` 不启动 CATIA，只按磁盘上已有的阶段目录重新判定，`mode` 记为 `reevaluate`、`runner_injected` 记为 true。它用来复核一次已经完成的实机运行，不证明当天启动过 CATIA。

2026-12-04 那一轮的 11 项是手工收集的，阶段目录和 `.CATPart` 此后被清理，没有留存。

**2026-12-07 按上面三步对 `EntryPkg` 重跑了一次实机，上表已是这次机器判定的结果。**

- 旧 `EntryPkgFw.edu` 先删除，再由正式入口重新生成（37 个文件，`integrity.ok=true`），
  返回值存为 `D:/Vault/FSWorkspaces/EntryPkgEvidence/generation_record.json`。
- `build.py` 编译通过：`error_count=0`，日志无 `mkmk-ERROR` / `make-ERROR` / `syst-ERROR`；
  三个 `EntryPkg*Mod.dll` 和两个 `.CATfct` 的修改时间都晚于本次编译开始时间。
- 驱动以 `mode=run`、`runner_injected=false` 启动 CATIA 8 次（`launcher=mkrun`，每次 `exit_code=0`），
  写出 `framework_e5.json`、`manifest.json` 和 11 份 `<check_id>.json`，均在
  `D:/Vault/FSWorkspaces/EntryPkgEvidence/`。
- 结果 `framework_e5=PASS`，11 项全部 `PASS`，`generation_record_problems=[]`。
- 阶段目录 `C2_phase_*`、`C3_phase_*` 和 4 个 `.CATPart` 这次留在工作区根目录，可用
  `--reevaluate` 复核。`reevaluate` 的 `mode` 是 `reevaluate`，不替代 `run` 的结果。

这次结果只覆盖已列出的 5 个包。它不证明其他包名、其他参数或 A/B 对象模板改动后的
工程也能通过；那些需要各自生成、编译并重跑驱动。
