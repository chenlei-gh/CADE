# CADE 总路线图

更新：2026-12-30 · 状态：第一期（R01–R07）、第二期（P2-1–P2-4）、第三期（含真实 `FSWorkspaces` 单模块抽检）与第四期（脱敏回放、测试分层、基准度量与只读冗余核查）均已完成代码与回归验收，待提交推送与镜像 · 审查基线：`7eab06f` 及当时的本地测试改动

先让 Agent 能准确判断操作是否成功、文件能否恢复，再减少调用成本，最后把运行证据接到交付包。下列风险来自源码审查，不等于已在生产复现。路线图不改变现行契约，也不授权提交、镜像或发布。

| 阶段 | 需要回答的问题 | 完成依据 |
|---|---|---|
| 一、可靠性 | 失败会不会被报成成功？查询会不会执行操作？ | 负例能检出故障，修复后定向测试和快速回归通过 |
| 二、架构与 AI 效率 | 同一任务能否用更少调用和 Token 正确完成？ | 同条件任务对照结果、入口合同测试 |
| 三、生产交付 | 发布包里的 DLL 是不是实际验证过的那份？ | 变更、构建、加载和包内文件逐项可追溯 |
| 四、持续改进 | 测试还能发现历史故障吗？哪些功能值得保留？ | 真实任务回放、故障检出记录、性能趋势 |

## 第一期：可靠性与数据保护

先用 R07 建立负例，优先处理 R01–R03（P0），再处理 R04–R06（P1）。R07 随每项交付，不留到最后补。若无法复现，记录触发条件和反证，先不改实现。

| 编号 | 范围与拟议变更 | 状态 | 最低验收标准 / 验证记录 |
|---|---|---|---|
| R01 | `kernel.py`、`mcp_server.py`、`token_optimizer.py`：区分整体、执行与验证状态 | 已验收 | 分别模拟构建、启动、停止和组合流程失败。新增 `_normalize_action_outcome` 与 `_action_kernel_dict` 防止 `KernelResult.to_dict()` 覆写顶层状态；`token_optimizer._substatus_failed()` 同步传播 `execution`/`verification` 失败且移除全局 `_PASSTHROUGH_KEYS` 中 `execution`/`verification` 以遵循 P5.4 隔离契约（P5.3 仍由 `mcp_server._forward_p53_envelopes()` 按动作透传）。`test_phase1_reliability.py`（37/37）与 `test_p54_boundary_exposure.py`（16/16）通过。 |
| R02 | `changeset.py`：同目录暂存、校验后原子替换，单独处理多文件回滚 | 已验收 | 新增 `_atomic_write_bytes()`（同目录 `mkstemp`→`write`→`flush`→`fsync`→`os.replace`）与 `_expected_text_bytes()`；`_rollback_operations()` 返回错误清单，写入 `rollback_status` / `rollback_errors`。覆盖短写/替换失败/多文件部分失败回滚/回滚失败 `rollback_partial`。`test_phase1_reliability.py` 通过。 |
| R03 | `kernel.py`：区分状态查询、预览和明确启动 | 已验收 | `analyze` Path 0.2 改为只读 `check_catia_running()`（返回 `read_only=True`、`side_effect_performed=False`）；`develop` `start_catia` `preview=True` 返回 `pending_execution` 零副作用；同步更新 `SKILL.md`。`test_phase1_reliability.py` 与 `test_master.py --quick -j 4` 通过。 |
| R04 | `tests/test_master.py`：区分零执行与通过 | 已验收 | `--only` 无匹配打印 `[ERROR]` 并返回非零；`--changed` 无文件/纯文档打印 `[SKIP]` 返回 True；有代码变更但未命中套件打印 `[WARN]` 并回退全量；汇总输出实际执行数与跳过数。`test_phase1_reliability.py` 与 `test_master.py --quick -j 4` 通过。 |
| R05 | `cade.py`、`changeset.py`：区分无变化、登记已有修改和实际写入 | 已验收 | `edit-logic` 不传 `--content-file` 走纯登记（跳过 `cs.apply()`、建只读备份 manifest 后 `bless`，返回 `status="registered"`、`written=False`）；`content_bytes == target_bytes` 返回 `status="unchanged"`、`written=False`。保留混合 EOL/BOM/GBK/无末尾换行原始字节。`test_phase1_reliability.py` 通过。 |
| R06 | 仓库根目录 `sync_agents.sh`：区分正式镜像与开发副本 | 已验收 | 支持 `--dry-run`（传 `/L` 且不写 `.sync_stamp`）、`--allow-dirty`、环境变量覆盖、引号包裹 glob/排除项；默认拒绝脏 `.agents`；校验 `.sync_stamp` 退出码与非空。已在隔离临时 git 仓 + mock `robocopy` 验证（未向生产目录同步）。 |
| R07 | 针对 R01–R06 补回归与故障注入 | 已验收 | 新增 `tests/test_phase1_reliability.py`（37/37 passed）并注册进 `test_master.py`（同步更新 `README.md` 套件计数为 87/86，修复 `test_cross_reference.py` 至 386/386）。注：单独直跑 `test_kernel_routing.py` 时，若本机 `CNEXT.exe` 正在运行，`Fix-4` 会因 DLL 锁保护报预期环境失败（未杀进程；`test_master.py --quick -j 4` 下 `L0-4 Routing Coverage` 实际通过）。 |

**验收记录（2026-12-30，未提交、未镜像）**：`test_p54_boundary_exposure.py` 16/16、`test_cross_reference.py` 386/386、`test_phase1_reliability.py` 37/37、`test_master.py --quick -j 4` **86/86 executed (100%), 1 skipped**（wall 35.8s）。快速套件不证明真实 CATIA 启停、DLL 加载或生产镜像行为。

## 第二期：架构与 AI 效率

以第一期的行为测试为边界，先采集基准，再逐项调整。保留 `develop`、`analyze`、`repair` 三个 MCP 入口。

- [x] **P2-1 拆分 Kernel 职责**：提取纯 stdlib 的 `skills/kernel_policy.py`（策略枚举、数据类、`POLICIES`、`compute_plan_digest`、`ALLOWED_BUILD_OPTIONS` 及 `_normalize_action_outcome`/`_action_kernel_dict`）与 `skills/kernel_build_run.py`（原 559 行 `_handle_build_run`）。`skills/kernel.py` 原位重导出保持 100% 向后兼容，`_handle_build_run` 改为薄委托；`kernel.py` 从 5,225 行降至 4,483 行（净减 742 行，-14.2%）。同步在 `docs/references/SKILL_DETAILS.md` 登记两个新模块。`test_capability_contract.py` 新增重导出身份一致断言。
- [x] **P2-2 让能力声明参与执行**：在 `tools/check_capabilities.py` 的 `CONTRACT_FIELDS` 新增 `side_effect`、`preview_supported`、`rollback` 并在 `check_contract_schema()` 中加入值域与冲突校验（拒绝 `read_only + backup/changeset`、`external_sync + changeset`）。在 [能力注册表](../../capabilities.yaml) 为 8 个核心能力补齐这 3 个字段（`agent_workspace_sync`、`build_workspace`、`runtime_publish`、`create_runtime_view`、`analyze_workspace`、`diagnose_workspace`、`edit_logic`、`run_catia`）并细化 `edit_logic.note`。`test_capability_contract.py` 新增 6 条非法/冲突负例与 4 条合法正例单元测试。
- [x] **P2-3 统一逻辑编辑入口**：对齐根目录 `AGENTS.md` 第 5 节第 2 条（替换已过时的“待补”措辞），明确 `edit_logic` 已登记进 `capabilities.yaml`（32 个能力），CLI 统一为 `python <SKILL_ROOT>/skills/cade.py edit-logic ...`，MCP 仍保持 `develop`/`analyze`/`repair`，并区分传 `--content-file`（受控写入）与不传（事后登记 `registered`、`written=False`）。备注：已于后续收窄复核中移除过宽的 `查看一下`（见第四期）。
- [x] **P2-4 按任务衡量成本**：新增只读离线基准工具 `tools/bench_task_cost.py`（临时工作区，输出字节估算 `~3.5 B/token`，**非**实测 API Token）。拆分前后对照（5/5 任务全部 `ok`，输出字节完全一致 `642 B`）：
  - 拆分前：`[COLD] 5/5 ok | 70.14 ms | 642 B | ~184 est_tok`；`[WARM] 5/5 ok | 2.55 ms | 642 B | ~184 est_tok`
  - 拆分后：`[COLD] 5/5 ok | 63.19 ms | 642 B | ~184 est_tok`；`[WARM] 5/5 ok | 2.36 ms | 642 B | ~184 est_tok`

**验收记录（2026-12-30，未提交、未镜像）**：`tools/check_capabilities.py` 0 PHANTOM（324 能力 / 32 路由契约，零 error）；`test_capability_contract.py` 含 `PHASE2 CONTRACT CHECKS OK`；`test_cross_reference.py` **390/390 (100.0%)**；`test_master.py --quick -j 4` **86/86 executed (100%), 1 skipped**（wall 46.2s，suite sum 116.6s）。**未覆盖项**：真实模型 API 输入/输出 Token 与端到端调用次数尚未在固定在线模型快照下实测；快速套件不证明真实 CATIA 启停、DLL 加载或生产镜像行为；上游工具参数 JSON 解析失败不属于 CADE 责任，未在 CADE 中做截断或猜测重组。

## 第三期：生产交付与运行证据

先核查现有维护上下文和 [Runtime 分层验证方案](PLAN-P0-INTENT-ROUTING-AND-RUNTIME-EVIDENCE.md)，只补证据缺口。开发工具镜像、运行时资源同步与交付 ZIP 是三项不同操作。

- [x] **关联变更与构建**：`skills/build.py` 为 `verify_build()` 的 DLL 条目增加 `sha256` 摘要，新增 `_extract_toolchain_flags()`（日志回退）、`_extract_mkdata_toolchain_flags()`（解析 `Objects/<arch>/.mkdata.mk` 白名单脱敏字段：`LOCAL_CCFLAGS` / `LOCAL_POST_CCFLAGS` / `OS_FLAGS` / `LOCAL_LDFLAGS` / `USE_PDB_FILE` / `MKMK_DEBUG` / `MKMK_DEBUGEDITANDCONTINUE` / `MK_BUILD_CONFIGURATION` / `BUILT_OBJECT_TYPE` / `TARGET_DYNLINK` 及 `LINK_WITH`、`REAL_LINK_WITH` 计数）、`_collect_toolchain_flags()`（标注 `source`：`mkdata.mk` / `mkmk_output` / `mkmk_output+mkdata.mk` / `unavailable`）、`_format_toolchain_flags_log_line()`（写入 `build.log` 脱敏摘录）与 `_read_git_head_sha()`（只读 `source_rev`）。`skills/maintenance_context.py` 扩展 `BuildRecord`（`rollback_id`、`changeset_id`、`source_rev`、`dll_digests`、`toolchain_flags`、`provenance_audit_state`、`change_link_reason`），并新增 `resolve_unique_change_link()`（仅当备份 manifest 唯一匹配时自动关联；0 个或多个歧义时不自动入账）；`provenance_audit_state` 严格透传，不因独立构建成功而伪造来源审计通过。
- [x] **核对实际加载**：升级 `skills/run.py` 的 `verify_module_loaded()`：精确路径命中时同步报告同名的其他已加载副本（`duplicate_same_name_paths`）与预期 DLL SHA-256；未命中时显式区分 `stale_same_name_dll`（同名旧 DLL 影子加载）与 `not_loaded_possibly_deferred`（未加载/可能延迟加载），严禁从 L2 或延迟加载推断 `PASS`；未指定目标模块保持 `NOT_RUN`（`target_module_not_specified`）。
- [x] **实现 `pack_runtime`**：新增纯 stdlib 模块 `skills/pack_runtime.py`（版本化清单 `schema_version == 1`，不硬编码历史条目数或 DLL 数），支持默认排除调试与本地缓存文件、脏工作区默认阻断（需显式 `allow_dirty=True` 且 `releasable=False`）、预期 DLL SHA-256 校验、与上版 ZIP 的增删改差异、`RELEASE.txt` + `RELEASE.json`、只读 `ToolsData` 权限位、同目录临时文件原子写与回读 `testzip()` CRC + 逐条目 SHA-256 校验。已接入 `cade pack-runtime` CLI，并登记进 `capabilities.yaml`（33 个能力）与 `docs/references/SKILL_DETAILS.md`。
- [x] **支持安全续接**：在 `skills/pack_runtime.py` 中实现 `DeliveryTaskState`（`.cade/delivery/<task_id>.json` 原子持久化）与 `plan_resume_steps()`：已完成的 `change_applied` 永不重放；`built` 仅在 `source_rev` 与 DLL SHA-256 摘要仍一致时复用，发生漂移或缺失时显式标记失效并要求重建与重打包。

**验收记录（2026-12-30）**：隔离回归——`tests/test_phase3_delivery.py`（8/8 OK，过程中发现并修复 `pack_runtime._read_git_state()` 在无初始提交的新 `git init` 仓库中跳过 `git status` 的缺陷）；`test_capability_contract.py` 0 `PHANTOM` / 33 路由契约；`test_cross_reference.py` **396/396 (100.0%)**；`test_master.py --quick -j 4` **88/88 executed (100%), 1 skipped**。真实 `FSWorkspaces` 单模块端到端抽检（`CAAAutoColorCmd.m`）已通过：`build.py` 增量构建 `success`（`10.3s`、`source_rev: 144d90b03a33b0dd949f6f7153aaf91a084c71c8`、7 个 DLL 均输出 `sha256`、`provenance_audit.audit_state: NOT_EVALUATED`）；`run.py` 启动真实 `CNEXT.exe`（PID `9396`）`L0`/`L1`/`L2` 全 `PASS`（空 `CAAToolsData.dico` 报 `valid_syntax: true, empty: true`）；`run.verify_module_loaded()` 枚举 `1,055` 模块，4 个真实 DLL 全 `PASS` 且 SHA-256 与构建一致，错路径同名 DLL 判 `FAIL`/`stale_same_name_dll`，不存在 DLL 判 `FAIL`/`not_loaded_possibly_deferred`；`run.py --stop` 优雅退出；`pack_runtime` 无 `--allow-dirty` 阻断（23 个未提交文件），`--preview --allow-dirty` 零落盘，错 digest 阻断，正 digest 产出 `2,124,746` B / `174` 条目且 `testzip()` CRC 全过、`ToolsData/*` 为 `0o444`。抽检发现并已修复 2 项：`DEFAULT_EXCLUDE_PATTERNS` 补入 `__pycache__`/`*.pyc`/`*.prev.*`；`RELEASE.json` 顶层与 `RELEASE.txt` 补写 `releasable` 字段（`test_phase3_delivery.py` 8/8 OK）。另记录业务文件 `ToolsData/auto_rename_sidecar/sidecar_config.json` 不硬编码进 CADE 默认排除，建议由业务 manifest 显式排除。

**勘误与补修（2026-12-30，`v1.2.0` 后）**：此前将 `toolchain_flags` 为空归因于“增量 `-u` 未触发 `cl.exe`/`link.exe`”，属误判。经实测全量编译日志 `FSWorkspaces/.agents/skills/catia-caa-dev/logs/69b96690/build.log`（`CAAAssemblyExplodeCmd.m`，含 `compilation`/`link1st`/`link2nd`），**B28 `mkmk -u -a` 默认不回显 `cl.exe`/`link.exe` 命令行**，`_extract_toolchain_flags()` 对真实日志始终返回空。已改为优先读取 `Objects/<arch>/.mkdata.mk` 并保留日志解析作为回退，同步写入 `build.log` 单行脱敏摘录。真实只读核验 `CAAAssemblyExplodeCmd.m`：`source=mkdata.mk, compiler=['/EHsc'], linker=[], USE_PDB_FILE=YES, BUILT_OBJECT_TYPE=SHARED LIBRARY, TARGET_DYNLINK=link1st link2nd, modules=1, link_with=24, real_link_with=23`（无本机路径泄露）。`test_phase3_delivery.py` 更新至 **9/9 passed**；退出 CATIA 后 `test_kernel_routing.py` 补验 **94/94 passed**；真实端到端 `build.py` 增量构建 `CAAAutoColorCmd.m` 实测 `build.log` 落盘：`Toolchain flags (source=mkdata.mk): compiler=['/EHsc'] linker=[] USE_PDB_FILE=YES BUILT_OBJECT_TYPE=SHARED LIBRARY TARGET_DYNLINK=link1st link2nd modules=1 link_with=17 real_link_with=16`（`build.json` 同步写入结构化 `toolchain_flags`）。

## 第四期：持续验证与精简

- [x] **回放真实需求**：新增声明式脱敏故障回放套件 `tests/test_phase4_replay.py`（5 个案例 `RPL-01`~`RPL-05`），覆盖输入、预期路由、副作用约束与失败判据，并已注册进 `test_master.py`（5/5 OK，0.399s）。
- [x] **测试分层**：在 `tests/test_master.py` 新增轻量 `--tier`（`T0`/`T1`/`T2`/`T3`）过滤与分层统计汇总：`T0:8` 静态契约（实测 `--tier T0` 8/8 OK，4.7s，81 skipped）、`T1:64` 隔离单元与故障注入、`T2:13` 临时工作区集成、`T3:4` 真实 CATIA 与交付验证（quick 模式下 3 run / 1 skip）。原有 `SERIAL_ONLY_SCRIPTS` 串行隔离保持不变。
- [x] **持续度量**：复用 `tools/bench_task_cost.py` 采集当前基准（离线只读，字节估算 `~3.5 B/token`，**非**实测 API Token）：`[COLD] 5/5 ok | 64.41 ms | 642 B | ~184 est_tok`、`[WARM] 5/5 ok | 2.69 ms | 642 B | ~184 est_tok`（与第二期拆分后 COLD 63.19 ms / WARM 2.36 ms 基本持平，字节数完全一致）。
- [x] **按证据清理冗余（已复核收窄）**：`test_capability_contract.py` 核查 0 `PHANTOM`；低频不等同死代码，未删功能模块。已复核 `run_catia` triggers：移除零引用且过宽的 `查看一下`（同步从 `capabilities.yaml` 与 `SKILL.md` 移除）；保留 `查看CATIA`（`analyze` 下已受 R03 只读保护且 `develop` 支持 `preview=True`，并被 `test_phase1_reliability.py` R03 与 `test_phase4_replay.py` RPL-01 显式回归）。

**验收记录（2026-12-30）**：`test_capability_contract.py` `CAPABILITY CONTRACT OK`、`test_cross_reference.py` **396/396 (100.0%)**（已同步更新 `README.md` 与 `README.zh-CN.md` 计数为 89/88）、`test_master.py --tier T0` **8/8 (100%)**、`test_master.py --quick -j 4` **88/88 executed (100%), 1 skipped**（wall 37.9s，suite sum 99.3s）。**未覆盖项**：真实在线模型 API Token 计费尚未在固定模型快照下实测；暂不全面重写 Kernel，不引入大型向量库、模型训练或自建网关。

## 第五期：实证校准与模板实编译

- [x] **机械特征模板 E3 实编译**（来源：`ROADMAP-MECHANICAL-FORM-FEATURE.md:286`，2026-12-30）：在隔离临时工作区（已清理，未触碰 `FSWorkspaces`）使用 `form_feature_developer`、`tool_object_developer` 与 `compose_package_in_memory(..., generate_host=True)` 生成 A/B 及三 Module 联合包，经 `skills/build.py` 走真实 B28 `mkmk` + `CATfct` 全量编译通过（`P5FormFeatMod.dll` `57,856` B、`P5ToolObjMod.dll` `27,136` B、`P5PkgHostMod.dll` `81,408` B，共 4 份 `.CATfct` 全部生成；非阻塞提示：code page 936 下存在 `C4819` 警告）。
- [x] **`ObjectSpecsModelerUUID.lib` 依赖必要性验证与移除（E3 + E4/C1~C3）**（来源：`ab_package_generator_design.md:506`，2026-12-30/31）：隔离工作区移除 A/B/Host `Imakefile.mk` 的该库并全量重编重链后，`.mkdata.mk` 确认全部 `False`、三 DLL 大小逐字节不变（`58,368` / `27,648` / `81,408` B）；R28 运行时 `package_e5_driver.py` 实测 `panel_visible=False` 对照包（`UuidPvPkg`）**11/11 PASS**（默认 `panel_visible=True` 的 `UuidAblPkg` 曾为 10/11 PASS，唯一失败 `C3_modify_a` 实为 `9b2b1ea` 回归：`form_feature_developer` 默认将 `Length` 发为 `specobject`，而 `PackageModifyCmd.cpp.tpl` 仍调用 `GetDouble`/`SetDouble`）。已从 A/B/Host 三个 `.mk.tpl` 及 `HOST_LINK_WITH` 移除该库（自定义模块若显式引用仅存于该库的 `IID_*` 需自行加回）。
- [x] **`PackageModifyCmd.cpp.tpl` 回归修复（`9b2b1ea`）**（2026-12-31）：`ModifyDouble()` 改为按 `pKey->GetType()` 兼容 `tk_double` 与 `tk_specobject`（`CATICkeParm`，若初始为 `NULL_var` 则在 `spObject->GetFeatContainer()` 上 `CreateLength(attr, 0.0)` 并挂载），Host 新增 `KnowledgeItf` / `KnowledgeInterfaces` 依赖。隔离工作区 `ModFixPkg`（默认 `panel_visible=True`、`tool_type="set"`）经真实 B28 编译（0 error / 0 warning，3 DLL：`57,856` / `27,648` / `83,456` B；`.mkdata.mk` 确认 `ObjectSpecsModelerUUID=False`）与 R28 `package_e5_driver.py` 实测 **11/11 PASS**（`C3_modify_a`: `before: 0.0`, `written: 7.5`, `after: 7.5`, `write_ok: true`；无 `--generation-record` 时 `framework_e5` 为 `NOT_EVALUATED`）。
- [ ] **固定在线模型快照 API Token 实测**：当前会话无外部计费 API 入口（不读取也不外传 Zed 配置中的密钥），需外部提供固定模型快照的真实 API usage 日志或账单数据，以校准 `tools/bench_task_cost.py` 的离线估算口径（`~3.5 B/token`）。

注：业务侧 `FSWorkspaces/ToolsData/auto_rename_sidecar/sidecar_config.json` 属业务 manifest 排除配置，不纳入 CADE 默认排除规则。

## 进度维护

按编号或清单项更新：`待验证 → 已复现 → 已修复 → 已验收`；新能力从设计与验收用例开始。关闭时附提交、测试命令、结果和未覆盖环境。无法复现或决定延期的项目写明依据与重启条件，不勾选为完成。

[机械形状特征专项路线图](ROADMAP-MECHANICAL-FORM-FEATURE.md) 独立维护，专项冻结状态不代表本路线图已完成。
