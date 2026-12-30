<div align="center">

<img src="https://img.shields.io/badge/python-3.7%2B-blue?style=for-the-badge" />
<img src="https://img.shields.io/badge/CATIA-V5-orange?style=for-the-badge" />
<img src="https://img.shields.io/badge/license-MIT-lightgrey?style=for-the-badge" />

</div>

# CADE — CATIA CAA Development Engine

**AI-native development kernel for CATIA V5 CAA C++.** From intent to verified, compiled, and runtime-tested code.

[English](README.md) · [简体中文](README.zh-CN.md)

---

## What CADE Does

CADE replaces the fragmented CAA development workflow (RADE wizards, manual file assembly, doc hunting, trial-and-error debugging) with a single closed loop:

```text
Intent → Clarify → Plan → Generate → Verify → Build (mkmk) → Run (mkrun) → Repair (if needed)
```

Three stable entry points, everything else is handled internally:

| Mode | What it does |
|---|---|
| `develop` | Decompose requirements, plan changes, generate CAA scaffolding, verify syntax and structure |
| `analyze` | Scan workspace topology, query API signatures against official SDK headers, compute dependency graphs and blast-radius impact |
| `repair` | Diagnose build failures, execute targeted fixes, validate against compiler gates, rollback on regression |

---

## Core Capabilities

### Code Generation

Generates complete, compilable CAA component scaffolding in a single call — not fragments you stitch together yourself.

- **Commands & StateCommands**: State-chart initialization, `PathElementAgent` bindings, lifecycle methods (`Activated`, `Canceled`, `Desactivated`), OK/Cancel dialog patterns.
- **Dialogs**: `CATDlgDialog` with container/control layouts, event subscriber callbacks, NLS message catalog entries.
- **Workbenches & Addins**: Custom workbench containers, toolbars, `CommandHeader` registration, `CATIAfrGeneralWksAddin` dictionary bindings.
- **Components & Interfaces**: COM-style interface declarations, `TIE`/`BOA` macros, verified extension scaffolding (`CATIVisu`/`CATI3DGeoVisu` via `CATExtIVisu` + `TIE_CATI3DGeoVisu`), data member scaffolding.
- **Resources**: `.dico` dictionary entries, `.CATNls`/`.CATRsc` message catalogs, BMP icon generation (22×22 Normal + 32×32 Large, anti-aliased, domain-mapped).
- **Imakefile.mk**: Correct `BUILT_OBJECT_TYPE`, `LINK_WITH` dependencies, and prerequisite framework declarations.

Every generated component includes the cross-directory files that CAA requires: `LocalInterfaces/*.h`, `src/*.cpp`, `CNext/code/dictionary/*.dico`, `CNext/resources/msgcatalog/*.CATNls`, and the module `Imakefile.mk`.

### Build & Runtime

- **mkmk integration**: Incremental builds (`mkmk -u`), full/clean rebuilds, multi-threaded compilation, and GBK-aware compiler output decoding (`_decode_mkmk_output`).
- **Pre-build static gate (`build_gate.py`)**: Checks headers, includes, and fabricated API calls against `MethodIndex` / `HeaderMap` before launching `mkmk`.
- **Prerequisites engine**: Automatic `IdentityCard.xml` framework dependency resolution and `mkGetPreq` workspace population.
- **OSM catalog compilation**: Compiles `.osm` feature catalogs to `.CATfct` and syncs the Runtime View (`--compile-catalogs`).
- **Runtime View assembly**: Automated `mkCreateRuntimeView` for `win_b64` runtime trees (`cade rv [workspace]`).
- **CATIA launch with workspace mounted**: `run.py <workspace>` invokes `tck_init → mkinit → mkrun` with `CATDLLPath` / `CATDictionaryPath` / `CATMsgCatalogPath` set. Bare `CATSTART.exe` starts CATIA without loading custom CAA DLLs — check `runtime_view_mounted` in the result, not just `status=started`.
- **Compiled CAA Batch**: `run_caa_batch` runs descriptor-driven `batchmain` libraries through `CATBatch.exe` with preflight validation (descriptor, DLL, export table, input files).

### Static Analysis & Impact Assessment

- **Workspace topology scanning**: Parses Framework/Module/Interface/Component relationships from `IdentityCard.xml`, `.dico` dictionaries, and `Imakefile.mk` files.
- **API grounding**: Verifies CAA API usage against official CATIA B28 SDK headers — prevents AI hallucination of non-existent macros, classes, and method signatures.
- **Dependency graph**: Inter-module dependency visualization with Mermaid export.
- **Blast-radius analysis**: Identifies affected files, dictionary entries, and callers before refactoring.

### Repair & Refactoring

- **ChangeSet mechanism**: All destructive operations produce a preview with backup-backed rollback before any disk write.
- **Dictionary-aware refactoring**: Renaming a command or interface updates `.dico` entries, NLS catalogs, and header includes in a single atomic operation.
- **Auto-fix plans**: Targeted remediation for common CAA setup mistakes (missing prerequisites, incorrect macro usage, broken dictionary references).

### Safety, Encoding & Governance

CADE treats silent data corruption and hallucinated APIs as first-class defects:

- **Strict text encoding**: `Simplified_Chinese/` and `Chinese/` `.CATNls` catalogs are treated as GBK. Production read-modify-write, template, diagnostic, verification, and scan paths eliminate lossy `errors="replace"` decoding; `ChangeSet.apply()` writes exact encoded bytes (`write_bytes`) so encoding errors fail cleanly without truncating target files.
- **Real provenance & verification gating**: `cade edit-logic` captures the true pre-edit file SHA256 baseline before writing and blocks intent registration (`.cade/intent/`) whenever post-edit verification fails.
- **Intent gate (git commit-msg)**: Enforces explicit declarations (`CADE-Intent:` trailer or `.cade/intent/*.json`) for staged controlled assets (`.cpp`/`.h`/`.dico`/`.CATNls`/`.CATRsc`/`Imakefile.mk`/`IdentityCard.xml`), including CADE's own `templates/**` when running in the self-repo.
- **Honest capability boundaries**: `capabilities.yaml` registers **32** capabilities. Unverified or proven-fabricated paths refuse cleanly instead of guessing — for example, `create_feature` returns `action: "do_not_fix"` (B28 audit confirmed fabricated APIs), and `create_extension` only generates verified `CATIVisu`/`CATI3DGeoVisu` recipes.
- **Safe mirror deployment & workspace cache isolation**: Per-workspace caches (`clean.json`, `workspace.json`, `generate.json`) are isolated under workspace buckets via `Cache(..., workspace_root=...)`. When mirroring `.agents/` to a workspace shadow copy, exclude the mutable `cache/` subtree from destructive mirror/purge and only copy top-level static indexes (`*.json`, `*.pickle`) while excluding `runtime.json`, `runtime_view.json`, `clean.json`, `workspace.json`, `generate.json`, and `test.json`.
- **Performance & token efficiency**: `SKILL.md` is split losslessly into a concise index plus `.agents/skills/catia-caa-dev/docs/references/SKILL_DETAILS.md` (reducing default agent context load by ~63%). MCP and CLI outputs apply result deduplication and compact JSON, while `mcp_server.py` caches `Kernel` instances (max 8) and routing short-circuits deterministic question patterns.

### Knowledge System

Structured knowledge stack with 7 independent indexes, each answering a different question:

| Index | Answers | Evidence level |
|---|---|---|
| `Catalog` | Which knowledge file covers this topic? | Knowledge routing |
| `HeaderMap` | Which header declares this type? | Official SDK proof |
| `MethodIndex` | What methods does this class expose? | Official SDK proof |
| `ApiRegistry` | Is this API registered and verified? | Curated registry |
| `DicIndex` | Does this name ship in the product dictionary? | Shipping evidence |
| `UseCaseIndex` | Did an official sample mention this symbol? | Occurrence evidence |
| `SampleDataIndex` | Where is the built-in test model? | File location |

A hit in one index is not proof for another. `DicIndex` matching a name doesn't mean a public C++ entry point exists. `UseCaseIndex` finding a symbol in an official sample doesn't prove the call chain is correct.

---

## Installation

### Prerequisites

| Requirement | Details |
|---|---|
| **OS** | Windows 64-bit (10 or 11) |
| **CATIA V5** | B28 or later, installed with CAA RADE / TCK |
| **Compiler** | Visual Studio 2012+ (VC11 for B28, VC14 for B30+) |
| **Python** | 3.7+ (standard library only — zero external dependencies) |
| **Optional** | `pip install Pillow` (only for BMP icon generation) |

### Step 1: Clone CADE

```bash
git clone https://github.com/chenlei-gh/CADE.git
```

### Step 2: Deploy to Your CAA Workspace

Copy the skill files and governance rules into your CAA project root:

```powershell
# PowerShell
Copy-Item -Recurse .\CADE\.agents D:\YourCAAWorkspace\
Copy-Item .\CADE\AGENTS.md D:\YourCAAWorkspace\
```

```bash
# Bash / Git Bash
cp -r ./CADE/.agents /d/YourCAAWorkspace/
cp ./CADE/AGENTS.md /d/YourCAAWorkspace/
```

The `AGENTS.md` file at the project root tells the AI agent to use CADE's toolchain instead of guessing CAA code patterns.

### Step 3: Install Git Hooks (One-Time Per Clone)

There are two separate hook sets depending on the repository:

```bash
# A) CADE repository itself: pre-push static audit (runs scripts/static_audit.py)
cd D:/DevTools/CADE
sh scripts/install-git-hooks.sh

# B) Your CAA workspace: pre-commit warning + commit-msg CADE-Intent gate
python .agents/skills/catia-caa-dev/tools/check_intent.py \
    --install-hooks --workspace "D:/YourCAAWorkspace"
```

### Step 4: Verify Environment Detection

```bash
python .agents/skills/catia-caa-dev/skills/env.py
```

Expected output includes your CATIA installation path, TCK environment, and workspace configuration. If detection fails, check that `CATIA_HOME` or the standard Dassault registry entries are set.

### Step 5: Connect Your Editor

- **Zed**: Works out of the box — reads `.agents/skills/` and `AGENTS.md` automatically.
- **Cursor / VS Code / Windsurf / Claude Desktop**: Run the MCP setup script:
  ```bash
  python .agents/skills/catia-caa-dev/tools/setup_mcp.py
  ```

### Step 6: Verify the Installation

```bash
# Quick test suite (88 suites, ~55s with -j 4, no CATIA needed)
python .agents/skills/catia-caa-dev/tests/test_master.py --quick -j 4

# Static audit (cross-reference + deep audit, no CATIA needed)
python scripts/static_audit.py
```

Both should report 100% pass. If they don't, the most common cause is a missing or misconfigured CATIA installation path.

### Step 7: Create Runtime View & Launch CATIA

```bash
python .agents/skills/catia-caa-dev/skills/run.py D:/YourCAAWorkspace
```

Check the JSON output for `"runtime_view_mounted": true`. If it says `false`, create the workspace Runtime View first:

```bash
python .agents/skills/catia-caa-dev/skills/cade.py rv D:/YourCAAWorkspace
```

---

## Usage

### Generate a CAA Component

Tell your AI editor in natural language:

```text
"Create a CATIA state command named MyAnalysisCmd in AnalysisModule.m
with an OK/Cancel dialog, and register it to MyWorkbench."
```

CADE generates the complete file set:

```text
AnalysisModule.m/
 ├── LocalInterfaces/
 │    ├── MyAnalysisCmd.h
 │    └── MyAnalysisCmdHeader.h
 ├── src/
 │    ├── MyAnalysisCmd.cpp
 │    └── MyAnalysisCmdHeader.cpp
 ├── CNext/
 │    ├── code/dictionary/Framework.dico
 │    └── resources/msgcatalog/MyAnalysisCmd.CATNls
 └── Imakefile.mk
```

### Build

```bash
python .agents/skills/catia-caa-dev/skills/build.py D:/YourCAAWorkspace --timeout 900
```

> Note: Pass `--module <Module.m>` to target a module, though `mkmk -u` may still incrementally relink other modified modules present in the same workspace. Pass `--compile-catalogs` to rebuild `.osm → .CATfct` without running `mkmk`.

### Run

```bash
python .agents/skills/catia-caa-dev/skills/run.py D:/YourCAAWorkspace
```

### CLI Reference

```text
cade develop "<request>" [--preview]             # Full pipeline: intent → code
cade build [workspace] [--full|--clean]          # mkmk build
cade dev <workspace>                             # Build + Run in one command
cade run [workspace] [--stop|--macro|--status]   # CATIA runtime
cade batch <param.xml> [ws] [--dry-run]          # Compiled CAA batch (CATBatch)
cade rv [workspace]                              # Create Runtime View
cade edit-logic --file <path> --reason "..."     # Register manual code edit (baseline + verify)
cade analyze [workspace] [--modules|--deps|--graph]  # Workspace analysis & Mermaid graph
cade diagnose [workspace]                        # Diagnose issues
cade fix [workspace]                             # Diagnose + auto-fix
cade verify [module]                             # Targeted code & UI verification
cade feedback <module> --symptom "..."           # Record runtime observation
cade validate [workspace]                        # Validate workspace
cade prereq <add|remove|list|validate|suggest|init> ...  # IdentityCard prerequisites
cade icon <name> [options]                       # Generate/deploy 22x22 & 32x32 icons
cade refactor rename <old> <new> --module <m>    # Rename with dict update
cade rollback [--list|--id <id>]                 # List or rollback a changeset
cade plan <type> <name> <module> [--fw fw]       # Generate development plan
cade impact <entity> <type> <op>                 # Analyze change impact
cade test [--quick]                              # Run test suite
```

---

## Verification

CADE maintains quality gates verified through automated test suites:

- **Static verification**: C++ syntax, header includes, macro expansions, and Imakefile definitions — without requiring a compiler.
- **Encoding integrity**: Strict GBK/UTF-8 round-trip, zero truncation on encode error, and `Simplified_Chinese`/`Chinese` catalog checks (`test_text_encoding.py`).
- **Architecture contracts**: Layer isolation, single-facade retrieval access, module boundary enforcement, and intent-gate self-repo checks.
- **Fault injection**: Recovery from corrupt manifests, broken builds, and interrupted operations.
- **Lifecycle verification (`Int-1`, `test_build_and_run.py`)**:
  - **Tier A**: Environment detection, command generation, parser, and process management.
  - **Tier B** (opt-in via `CADE_REAL_WORKSPACE`): Real `mkmk` incremental build + DLL check; bumps source `mtime` via `os.utime` without rewriting file bytes and restores timestamps afterwards.
  - **Tier C**: Live CATIA start/stop lifecycle (`CNEXT`).

```bash
# Fast suite (88 suites, skips live CATIA; add -j 4 for parallel safe suites)
python .agents/skills/catia-caa-dev/tests/test_master.py --quick

# Only suites impacted by current git changes
python .agents/skills/catia-caa-dev/tests/test_master.py --quick --changed -j 4

# Filter by label or script substring
python .agents/skills/catia-caa-dev/tests/test_master.py --only verifier

# Full regression (includes CATIA lifecycle)
python .agents/skills/catia-caa-dev/tests/test_master.py

# Static drift gate only
python scripts/static_audit.py
```

**Test baseline**: 89 suites (88 fast + 1 CATIA lifecycle).

---

## Scope & Boundaries

| CADE is | CADE is not |
|---|---|
| CAA development automation kernel | CATIA itself |
| AI development assistant for CAA engineers | General-purpose CAD automation |
| CAA component scaffolding generator | Your proprietary engineering algorithms |
| Build, runtime, diagnosis & rollback tooling | A replacement for CATIA/RADE or MSVC |
| Grounded CAA knowledge & retrieval engine | A generic, hallucination-prone coding assistant |
| Official use-case fragment recovery | A proven call-chain synthesizer |

> CADE is a developer tool for CATIA CAA. It is not an end-user CATIA product.

---

## Documentation

- [CADE Roadmap (Chinese)](.agents/skills/catia-caa-dev/docs/architecture/ROADMAP-CADE.md) — Priorities, milestones, and acceptance criteria

- [SKILL Specification](.agents/skills/catia-caa-dev/SKILL.md) — Agent instructions and execution contracts
- [SKILL Details](.agents/skills/catia-caa-dev/docs/references/SKILL_DETAILS.md) — Detailed tool, workflow, and troubleshooting reference
- [Architecture Guide](.agents/skills/catia-caa-dev/docs/references/ARCHITECTURE.md) — Kernel, Domain Model, and ChangeSet internals
- [Deployment Guide](.agents/skills/catia-caa-dev/docs/guides/DEPLOYMENT_GUIDE.md) — Environment setup and upgrade procedures
- [Examples](.agents/skills/catia-caa-dev/docs/examples/) — Working examples of Commands, Extensions, and Multi-Interface components
- [Changelog](.agents/skills/catia-caa-dev/CHANGELOG.md) — Version history

---

## License

Distributed under the [MIT License](LICENSE).
Copyright © 2026 [chenlei-gh](https://github.com/chenlei-gh) & CADE Contributors.

### Tool Licensing & Generated Code Ownership

- **CADE Engine & CLI**: MIT License.
- **Generated Work Products**: CADE asserts no copyright or license propagation over generated CAA code, scaffolding, or component artifacts. Ownership remains with the user, subject to applicable employment agreements, project contracts, and third-party licenses.
- **Proprietary Dependencies**: Generated code references Dassault Systèmes CAA APIs, headers, macros, and runtime linkages. These remain governed by your commercial licensing agreements with Dassault Systèmes SE.

### Trademark Disclaimer

**CATIA**, **CAA**, **RADE** are registered trademarks of Dassault Systèmes SE. CADE is an independent third-party open-source tool, not affiliated with, endorsed by, or sponsored by Dassault Systèmes.
