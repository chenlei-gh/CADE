# A/B 共存证据格式：C1、C2、C3

**状态**：设计，未实施。
**日期**：2026-12-04
**范围**：规定将来 package 验收的独立证据。不修改评分器、探针模板或生成器。

当前代码仍使用一个综合布尔值。在本格式被单独实现并经过实机验证前，任何综合 PASS 都不能授予 Framework E5。

## 1. 为什么现有结果不够

| 位置 | 当前行为 | 问题 |
|---|---|---|
| `templates/form_feature/FormFeatureProbe.cpp.tpl` | `c1_coexist_valid`、`c2_dual_restore_valid`、`c3_crud_valid` 各是一个布尔值 | C3 把识别、访问、修改、删除合成一项 |
| `skills/form_feature_verifier.py` 的 `evaluate_coexistence` | `C1_coexist`、`C2_dual_restore`、`C3_crud_operations` 全部 `PASS` 时给出 `E5_WORKFLOW` | 一个总评代替了全部行为证据 |
| `HostLoadProbe` | 只记录命令加载阶段 | 没有创建、保存、重开、修改或删除 |

这三处都保持不动。本文件只定义未来证据必须长什么样。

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

`manifest.json` 只登记文件名、文档副本和会话，不保存结论：

```json
{
  "schema_version": "2.0",
  "schema_kind": "ab_coexistence_manifest",
  "certification_scope": "framework_e5",
  "generated_by_cade": false,
  "catia_version": "V5-6R2018",
  "checks": [
    "C1_coexist.json",
    "C2_document_restore.json"
  ]
}
```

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

## 6. C2：保存、关闭、重开

文件状态和进程状态分开。

| 检查 | 必需 | 通过条件 |
|---|---|---|
| `C2_document_restore` | 是 | 保存后关闭文档，再打开同一文件；A 仍为 1，B 仍为 1，位置与 C1 的父节点判定一致 |
| `C2_process_restart` | 是 | 上述文件在一个新的 CATIA 进程中打开，两个计数和位置仍然成立 |

同一进程内关闭再打开，只能评定 `C2_document_restore`。它不能顺带评定 `C2_process_restart`。

两次检查都要记录保存路径、关闭动作、重新打开路径，以及打开后的计数。路径相同但计数缺失，是 `FAIL`；没有执行重开，是 `NOT_EVALUATED`。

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
| `C3_path_a` | `CATPathElement` 能到达 A，终点对象与 `C3_identify_a` 是同一个对象 |
| `C3_path_b` | `CATPathElement` 能到达 B，终点对象与 `C3_identify_b` 是同一个对象 |

路径文本存在但终点对象不匹配，是 `FAIL`。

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

- `generated_by_cade` 为 `true`，且工程由将来的 package 生成器产出。
- 运行环境是 CATIA R28 实机，不是模板单元测试或编译结果。
- A 的证据包含 PartBody 父节点；B 的证据包含 Part 根父节点，且 B 不实现 `CATIBuild`、`CATIBuildShape`。
- 非实体 A 模式尚未定义单独检查。不得用实体拓扑结果代替它，也不得把实体 Build 要求扩到所有 A 对象。

## 9. 当前状态

本轮没有生成 package，没有运行这些检查。因此上面 10 项在当前仓库全部是 `NOT_EVALUATED`。

`evaluate_coexistence` 的旧行为仍然存在。它是已知缺口，不是本设计已经落地的证据。
