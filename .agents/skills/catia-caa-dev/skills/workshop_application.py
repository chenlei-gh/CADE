# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""
Start Menu Application (Workshop) Implementation for CADE (Schema 2.0)
======================================================================
Provides end-to-end capability to inspect and create a standalone CATIA V5
Workshop Application accessible from the "Start" menu (with dedicated
CATIWorkshop, Configuration Workbench, Factory interfaces, TIE bindings,
dictionaries, and localized resources).

Key differences from create_workbench():
  - create_workbench() creates an Addin (CATIAfrGeneralWksAddin) to insert
    a toolbar into an existing workshop. It does NOT create a Start menu item.
  - create_workshop() creates a full standalone application:
      1) CATIWorkshop implementation (Workshop class)
      2) Workshop GenericFactory interface + Factory implementation
      3) Configuration interface (inherits CATIWorkbench)
      4) Workbench implementation (implements Configuration interface)
      5) Workbench GenericFactory interface + Factory implementation
      6) Local TIE headers (TIE_CATIxxxConfiguration.h, TIE_pppIxxxFactory.h,
         TIE_pppIxxxWkbFactory.h) to resolve const signature bridges
      7) Interface & factory dictionary entries (.dico & .fact)
      8) Localized NLS & CATRsc files (English & Simplified Chinese GBK)
"""

from __future__ import annotations

import base64
from datetime import datetime
import hashlib
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import uuid
import xml.etree.ElementTree as ET

from changeset import ChangeSet
from actions import (
    ActionContext,
    _error,
    _result,
    _read_file_bytes_and_text,
    _resolve_icon_bytes,
)
from workshop_codegen import render_workshop_files


def parse_workshop_names(name: str) -> Dict[str, Any]:
    """Parse and validate workshop naming conventions according to Dassault CAA standards.

    Rules:
      - Valid C++ identifier: ^[a-zA-Z_][a-zA-Z0-9_]*$
      - Length >= 4 characters
      - Must NOT start with 'CATI' (reserved for interface prefix)
      - Must NOT end with 'Configuration', 'Wkb', 'Addin', 'Factory'
      - Prefix ppp: first 3 characters; suffix xxx: remainder
    """
    if not name or not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', name):
        return {
            "ok": False,
            "error": f"Invalid C++ identifier for workshop name: '{name}'",
        }

    if len(name) < 4:
        return {
            "ok": False,
            "error": f"Workshop name must be at least 4 characters: '{name}'",
        }

    if name.startswith("CATI"):
        return {
            "ok": False,
            "error": f"Workshop name cannot start with 'CATI' (reserved for interfaces): '{name}'",
        }

    forbidden_suffixes = ("Configuration", "Wkb", "Addin", "Factory")
    for sfx in forbidden_suffixes:
        if name.endswith(sfx):
            return {
                "ok": False,
                "error": f"Workshop name cannot end with '{sfx}': '{name}'",
            }

    ppp = name[:3]
    xxx = name[3:]

    return {
        "ok": True,
        "name": name,
        "workshop_name": name,
        "ppp": ppp,
        "xxx": xxx,
        "workshop_class": name,
        "workshop_header": f"{name}Header",
        "workshop_factory_interface": f"{ppp}I{xxx}Factory",
        "workshop_factory_class": f"{name}Factory",
        "workshop_addin_interface": f"{ppp}I{xxx}Addin",
        "configuration_interface": f"CATI{name}Configuration",
        "workbench_name": f"{name}Wkb",
        "workbench_class": f"{name}Wkb",
        "workbench_header": f"{name}WkbHeader",
        "workbench_factory_interface": f"{ppp}I{xxx}WkbFactory",
        "workbench_factory_class": f"{name}WkbFactory",
        "workbench_addin_interface": f"{ppp}I{xxx}WkbAddin",
    }


def inspect_create_workshop(
    ctx: ActionContext,
    workshop_name: str,
    *,
    framework: Optional[str] = None,
    module: Optional[str] = None,
    cs: Optional[ChangeSet] = None,
    generate_icon: bool = False,
    guid_seed: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Inspect workspace to compute a deterministic WorkshopCreatePlan (schema 2.0).

    Pure read-only pre-validation across 7 strict security gates:
      Gate 1: Identifier validity, prefix/suffix contracts, and collision checks
      Gate 2: Target host module existence and BUILT_OBJECT_TYPE == 'SHARED LIBRARY'
      Gate 3: IdentityCard.xml existence, strict XML parsing, and prerequisite audit
              (requires System, ApplicationFrame, ObjectModelerBase)
      Gate 4: Imakefile.mk token-bounded LINK_WITH audit and library injection plan
              (requires JS0GROUP, CATApplicationFrame, CATObjectModelerBase)
      Gate 5: Dictionary (*.dico, *.fact) conflict check and mapping entry plan
      Gate 6: Resources (CATNls, CATRsc, Icons) and C++ code generation planning
      Gate 7: Deterministic WorkshopCreatePlan (schema 2.0) with byte snapshots

    Guarantees zero physical disk mutation and zero mutation to caller-owned ChangeSet.
    """
    ctx.refresh()

    # ── Gate 1: Identifier validity & naming contracts ──
    names = parse_workshop_names(workshop_name)
    if not names["ok"]:
        return {
            "status": "error",
            "error": names["error"],
            "plan": None,
        }

    fw = (
        ctx.snapshot.get_framework(framework)
        if framework
        else (ctx.snapshot.frameworks[0] if ctx.snapshot.frameworks else None)
    )
    if not fw:
        return {
            "status": "error",
            "error": f"Framework not found: '{framework}'" if framework else "No framework found in workspace",
            "plan": None,
        }

    # Check for existing workshop/workbench collision in workspace
    for f in ctx.snapshot.frameworks:
        for wb in f.workbenches:
            if wb.name.lower() in (names["workshop_class"].lower(), names["workbench_class"].lower()):
                return {
                    "status": "error",
                    "error": f"Workbench/Workshop already exists in workspace: '{wb.name}'",
                    "plan": None,
                }
        for m in f.modules:
            for c in m.commands:
                if c.name.lower() in (
                    names["workshop_class"].lower(),
                    names["workbench_class"].lower(),
                    names["workshop_factory_class"].lower(),
                    names["workbench_factory_class"].lower(),
                ):
                    return {
                        "status": "error",
                        "error": f"Command already exists with matching name in module '{m.name}': '{c.name}'",
                        "plan": None,
                    }

    # ── Gate 2: Target host module existence and BUILT_OBJECT_TYPE ──
    mod = None
    if module:
        mod = fw.find_module(module)
        if not mod:
            return {
                "status": "error",
                "error": f"Module not found in framework '{fw.name}': '{module}'",
                "plan": None,
            }
    else:
        for candidate in fw.modules:
            c_imake = candidate.imakefile_path()
            _, c_text, _ = _read_file_bytes_and_text(c_imake, cs=cs)
            if c_text:
                m_type = re.search(r'^\s*BUILT_OBJECT_TYPE\s*=\s*(.+?)\s*$', c_text, re.MULTILINE)
                if m_type and m_type.group(1).strip().strip('"\'').upper().replace("_", " ") == "SHARED LIBRARY":
                    mod = candidate
                    break
        if not mod:
            if fw.modules:
                mod = fw.modules[0]
            else:
                return {
                    "status": "error",
                    "error": f"No modules found in framework '{fw.name}'",
                    "plan": None,
                }

    imake_path = mod.imakefile_path()
    imake_raw, imake_text, imake_enc = _read_file_bytes_and_text(imake_path, cs=cs)
    if imake_raw is None or imake_text is None:
        return {
            "status": "error",
            "error": f"Imakefile.mk not found or unreadable in module '{mod.name}': {imake_path}",
            "plan": None,
        }

    m_type = re.search(r'^\s*BUILT_OBJECT_TYPE\s*=\s*(.+?)\s*$', imake_text, re.MULTILINE)
    if not m_type:
        return {
            "status": "error",
            "error": f"Missing BUILT_OBJECT_TYPE in Imakefile.mk: {imake_path}",
            "plan": None,
        }
    obj_type = m_type.group(1).strip().strip('"\'')
    if obj_type.upper().replace("_", " ") != "SHARED LIBRARY":
        return {
            "status": "error",
            "error": f"Module '{mod.name}' BUILT_OBJECT_TYPE is '{obj_type}', expected 'SHARED LIBRARY'",
            "plan": None,
        }

    # Check file collision on disk and staged ChangeSet
    src_dir = mod.src_dir_path()
    li_dir = mod.local_interfaces_dir()

    expected_files = [
        li_dir / f"{names['workshop_class']}.h",
        src_dir / f"{names['workshop_class']}.cpp",
        li_dir / f"{names['workshop_factory_class']}.h",
        src_dir / f"{names['workshop_factory_class']}.cpp",
        li_dir / f"{names['workshop_factory_interface']}.h",
        src_dir / f"{names['workshop_factory_interface']}.cpp",
        li_dir / f"TIE_{names['workshop_factory_interface']}.h",
        li_dir / f"{names['configuration_interface']}.h",
        src_dir / f"{names['configuration_interface']}.cpp",
        li_dir / f"TIE_{names['configuration_interface']}.h",
        li_dir / f"{names['workbench_class']}.h",
        src_dir / f"{names['workbench_class']}.cpp",
        li_dir / f"{names['workbench_factory_class']}.h",
        src_dir / f"{names['workbench_factory_class']}.cpp",
        li_dir / f"{names['workbench_factory_interface']}.h",
        src_dir / f"{names['workbench_factory_interface']}.cpp",
        li_dir / f"TIE_{names['workbench_factory_interface']}.h",
    ]

    for target_file in expected_files:
        if target_file.exists():
            return {
                "status": "error",
                "error": f"Target file already exists on disk: {target_file}",
                "plan": None,
            }
        if cs is not None and (str(target_file) in cs.created or str(target_file) in cs.modified):
            return {
                "status": "error",
                "error": f"Target file already exists in staged ChangeSet: {target_file}",
                "plan": None,
            }

    if generate_icon:
        target_icon = fw.path / "CNext" / "resources" / "graphic" / "icons" / "normal" / f"I_{names['workbench_name']}.bmp"
        if target_icon.exists():
            return {
                "status": "error",
                "error": f"Target icon already exists on disk: {target_icon}",
                "plan": None,
            }
        if cs is not None and (str(target_icon) in cs.created or str(target_icon) in cs.modified):
            return {
                "status": "error",
                "error": f"Target icon already exists in staged ChangeSet: {target_icon}",
                "plan": None,
            }

    # ── Gate 3: IdentityCard.xml existence, strict XML parsing, & prereq audit ──
    ic_path = fw.path / "IdentityCard" / "IdentityCard.xml"
    if not ic_path.exists() and (cs is None or str(ic_path) not in cs.created):
        return {
            "status": "error",
            "error": f"IdentityCard.xml not found in framework '{fw.name}': {ic_path}",
            "plan": None,
        }

    ic_raw, ic_text, ic_enc = _read_file_bytes_and_text(ic_path, cs=cs)
    if ic_raw is None or ic_text is None:
        return {
            "status": "error",
            "error": f"Failed to read IdentityCard.xml: {ic_path}",
            "plan": None,
        }

    try:
        ic_root = ET.fromstring(ic_text)
    except ET.ParseError as e:
        return {
            "status": "error",
            "error": f"IdentityCard.xml is malformed or corrupted: {e}",
            "plan": None,
        }

    existing_prereqs = {
        elem.attrib.get("name")
        for elem in ic_root.iter()
        if elem.tag.split("}")[-1] == "prerequisite" and "name" in elem.attrib
    }
    required_prereqs = ["System", "ApplicationFrame", "ObjectModelerBase"]
    missing_prereqs = [p for p in required_prereqs if p not in existing_prereqs]

    ic_patch = None
    if missing_prereqs:
        nl = "\r\n" if "\r\n" in ic_text else "\n"
        ic_lines = ic_text.splitlines()
        close_idx = -1
        for idx, line in enumerate(ic_lines):
            if re.search(r'</([a-zA-Z0-9_:-]+)>', line):
                close_idx = idx

        indent = "  "
        for line in ic_lines:
            m_ind = re.match(r'^([ \t]+)<prerequisite', line)
            if m_ind:
                indent = m_ind.group(1)
                break

        injections = [f'{indent}<prerequisite name="{p}" access="Protected" />' for p in missing_prereqs]
        if close_idx >= 0:
            for inj in reversed(injections):
                ic_lines.insert(close_idx, inj)
            new_ic_text = nl.join(ic_lines) + (nl if ic_text.endswith(("\r\n", "\n")) else "")
        else:
            new_ic_text = ic_text.rstrip() + nl + nl.join(injections) + nl

        try:
            ET.fromstring(new_ic_text)
        except ET.ParseError as e:
            return {
                "status": "error",
                "error": f"Generated IdentityCard.xml patch would be invalid: {e}",
                "plan": None,
            }

        ic_snapshot = {
            "path": str(ic_path),
            "content_hash": hashlib.sha256(ic_raw).hexdigest(),
            "content_length": len(ic_raw),
            "encoding": ic_enc,
        }
        ic_patch = {
            "path": str(ic_path),
            "kind": "identitycard",
            "source_snapshot": ic_snapshot,
            "new_content": new_ic_text,
            "missing_prereqs": missing_prereqs,
        }

    # ── Gate 4: Imakefile.mk token-bounded LINK_WITH audit ──
    required_libs = ["JS0GROUP", "CATApplicationFrame", "CATObjectModelerBase"]
    missing_libs = [
        lib for lib in required_libs
        if not re.search(r'\b' + re.escape(lib) + r'\b', imake_text)
    ]
    imake_patch = None
    if missing_libs:
        nl = "\r\n" if "\r\n" in imake_text else "\n"
        imake_lines = imake_text.splitlines()
        last_lw_idx = -1
        for idx, line in enumerate(imake_lines):
            if re.match(r'^[ \t]*LINK_WITH[ \t]*=', line):
                last_lw_idx = idx

        injection_line = f"LINK_WITH = $(LINK_WITH) {' '.join(missing_libs)}"
        if last_lw_idx >= 0:
            imake_lines.insert(last_lw_idx + 1, injection_line)
            new_imake_text = nl.join(imake_lines) + (nl if imake_text.endswith(("\r\n", "\n")) else "")
        else:
            new_imake_text = imake_text.rstrip() + nl + injection_line + nl

        imake_snapshot = {
            "path": str(imake_path),
            "content_hash": hashlib.sha256(imake_raw).hexdigest(),
            "content_length": len(imake_raw),
            "encoding": imake_enc,
        }
        imake_patch = {
            "path": str(imake_path),
            "kind": "imakefile",
            "source_snapshot": imake_snapshot,
            "new_content": new_imake_text,
            "missing_libs": missing_libs,
        }

    # ── Gate 5: Dictionary (*.dico, *.fact) conflict check & planning ──
    dico_dir = fw.path / "CNext" / "code" / "dictionary"
    check_symbols = [
        names["workshop_class"],
        names["workbench_class"],
        names["workshop_factory_interface"],
        names["workbench_factory_interface"],
        names["configuration_interface"],
    ]

    if dico_dir.exists():
        for df in dico_dir.glob("*.dico"):
            _, d_text, _ = _read_file_bytes_and_text(df, cs=cs)
            if d_text:
                for line in d_text.splitlines():
                    parts = line.strip().split()
                    if len(parts) >= 2:
                        for sym in check_symbols:
                            if parts[0].lower() == sym.lower() and parts[1].lower() in (
                                "catiworkshop",
                                "catiworkbench",
                                names["configuration_interface"].lower(),
                            ):
                                return {
                                    "status": "error",
                                    "error": f"Dictionary mapping already exists for '{sym}' in {df}",
                                    "plan": None,
                                }
                            if parts[0].lower() == "catapplicationframe" and parts[1].lower() == sym.lower():
                                return {
                                    "status": "error",
                                    "error": f"Dictionary factory mapping already exists for '{sym}' in {df}",
                                    "plan": None,
                                }

        for ff in dico_dir.glob("*.fact"):
            _, f_text, _ = _read_file_bytes_and_text(ff, cs=cs)
            if f_text:
                for line in f_text.splitlines():
                    parts = line.strip().split()
                    if parts and parts[0].lower() in (
                        names["workshop_class"].lower(),
                        names["workbench_class"].lower(),
                    ):
                        return {
                            "status": "error",
                            "error": f"Factory dictionary entry already exists for '{parts[0]}' in {ff}",
                            "plan": None,
                        }

    target_dico = fw.dictionary_path()
    # 5 dictionary lines:
    # 1: CATApplicationFrame  {WorkshopFactory}  lib{mod_bare}
    # 2: {Workshop}  CATIWorkshop  lib{mod_bare}
    # 3: {Workbench}  CATIWorkbench  lib{mod_bare}
    # 4: {Workbench}  CATI{name}Configuration  lib{mod_bare}
    # 5: CATApplicationFrame  {WorkbenchFactory}  lib{mod_bare}
    dico_entries = [
        f"CATApplicationFrame  {names['workshop_factory_interface']}  lib{mod.bare_name}",
        f"{names['workshop_class']}  CATIWorkshop  lib{mod.bare_name}",
        f"{names['workbench_class']}  CATIWorkbench  lib{mod.bare_name}",
        f"{names['workbench_class']}  {names['configuration_interface']}  lib{mod.bare_name}",
        f"CATApplicationFrame  {names['workbench_factory_interface']}  lib{mod.bare_name}",
    ]
    dico_block = "\n".join(dico_entries) + "\n"

    dico_patch = None
    dico_creation = None
    if target_dico.exists() or (cs is not None and str(target_dico) in (cs.created or cs.modified)):
        d_raw, d_text, d_enc = _read_file_bytes_and_text(target_dico, cs=cs)
        stripped = (d_text or "").rstrip()
        nl = "\r\n" if (d_text and "\r\n" in d_text) else "\n"
        new_dico_text = (stripped + nl if stripped else "") + dico_block
        dico_snapshot = {
            "path": str(target_dico),
            "content_hash": hashlib.sha256(d_raw).hexdigest() if d_raw else "",
            "content_length": len(d_raw) if d_raw else 0,
            "encoding": d_enc or "utf-8",
        }
        dico_patch = {
            "path": str(target_dico),
            "kind": "dictionary",
            "source_snapshot": dico_snapshot,
            "new_content": new_dico_text,
            "entries": dico_entries,
        }
    else:
        dico_creation = {
            "path": str(target_dico),
            "kind": "dictionary",
            "content": dico_block,
        }

    # Factory dictionary (.fact)
    target_fact = target_dico.with_suffix(".fact")
    fact_entries = [
        f"{names['workshop_class']}  {names['workshop_factory_interface']}",
        f"{names['workbench_class']}  {names['workbench_factory_interface']}",
    ]
    fact_block = "\n".join(fact_entries) + "\n"

    fact_patch = None
    fact_creation = None
    if target_fact.exists() or (cs is not None and str(target_fact) in (cs.created or cs.modified)):
        f_raw, f_text, f_enc = _read_file_bytes_and_text(target_fact, cs=cs)
        stripped = (f_text or "").rstrip()
        nl = "\r\n" if (f_text and "\r\n" in f_text) else "\n"
        new_fact_text = (stripped + nl if stripped else "") + fact_block
        fact_snapshot = {
            "path": str(target_fact),
            "content_hash": hashlib.sha256(f_raw).hexdigest() if f_raw else "",
            "content_length": len(f_raw) if f_raw else 0,
            "encoding": f_enc or "utf-8",
        }
        fact_patch = {
            "path": str(target_fact),
            "kind": "fact_dictionary",
            "source_snapshot": fact_snapshot,
            "new_content": new_fact_text,
            "entries": fact_entries,
        }
    else:
        fact_creation = {
            "path": str(target_fact),
            "kind": "fact_dictionary",
            "content": fact_block,
        }

    # ── Gate 6: Resource & C++ code generation planning ──
    # The generated bodies live in workshop_codegen; this call only supplies the
    # naming plan, the target directories, and the GUIDs.
    file_creations, guids = render_workshop_files(
        names=names,
        fw=fw,
        li_dir=li_dir,
        src_dir=src_dir,
        guid_seed=guid_seed,
        generate_icon=generate_icon,
        dico_creation=dico_creation,
        fact_creation=fact_creation,
    )

    for fc in file_creations:
        if fc.get("kind") == "icon_binary" and fc.get("binary_b64"):
            fc["sha256"] = hashlib.sha256(base64.b64decode(fc["binary_b64"])).hexdigest()
        else:
            fc["sha256"] = hashlib.sha256(fc.get("content", "").encode("utf-8")).hexdigest()

    patches = []
    source_snapshots = []
    if ic_patch:
        patches.append(ic_patch)
        source_snapshots.append(ic_patch["source_snapshot"])
    if imake_patch:
        patches.append(imake_patch)
        source_snapshots.append(imake_patch["source_snapshot"])
    if dico_patch:
        patches.append(dico_patch)
        source_snapshots.append(dico_patch["source_snapshot"])
    if fact_patch:
        patches.append(fact_patch)
        source_snapshots.append(fact_patch["source_snapshot"])

    # ── Gate 7: Deterministic WorkshopCreatePlan (schema 2.0) ──
    plan = {
        "plan_schema_version": "2.0",
        "workshop_identity": {
            "name": workshop_name,
            "ppp": names["ppp"],
            "xxx": names["xxx"],
            "workshop_class": names["workshop_class"],
            "workshop_factory_class": names["workshop_factory_class"],
            "workshop_factory_interface": names["workshop_factory_interface"],
            "configuration_interface": names["configuration_interface"],
            "workbench_name": names["workbench_name"],
            "workbench_class": names["workbench_class"],
            "workbench_factory_class": names["workbench_factory_class"],
            "workbench_factory_interface": names["workbench_factory_interface"],
            "framework": fw.name,
            "module": mod.name,
            "module_bare_name": mod.bare_name,
            "guids": guids,
        },
        "file_creations": file_creations,
        "patches": patches,
        "source_snapshots": source_snapshots,
        "dependencies_audit": {
            "required_prereqs": required_prereqs,
            "missing_prereqs": missing_prereqs,
            "required_libs": required_libs,
            "missing_libs": missing_libs,
        },
    }

    return {"status": "ok", "error": None, "plan": plan}


def create_workshop(
    ctx: ActionContext,
    name: str,
    framework: Optional[str] = None,
    *,
    module: Optional[str] = None,
    plan: Optional[Dict[str, Any]] = None,
    cs: Optional[ChangeSet] = None,
    generate_icon: bool = False,
    guid_seed: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a Start Menu Application Workshop and stage in a pending ChangeSet.

    Strictly consumes the WorkshopCreatePlan (schema 2.0) computed by inspect_create_workshop()
    to maintain transaction integrity, concurrent modification resistance, and rollback symmetry.
    """
    ctx.refresh()

    if plan is None:
        inspect_res = inspect_create_workshop(
            ctx,
            name,
            framework=framework,
            module=module,
            cs=cs,
            generate_icon=generate_icon,
            guid_seed=guid_seed,
        )
        if inspect_res.get("status") != "ok":
            return _error(inspect_res.get("error") or f"Inspection failed for workshop '{name}'")
        plan = inspect_res["plan"]

    # 1. Plan schema and identity binding validation
    if plan.get("plan_schema_version") != "2.0":
        return _error(f"Incompatible or missing plan_schema_version: expected '2.0', got '{plan.get('plan_schema_version')}'")

    wid = plan.get("workshop_identity")
    if not isinstance(wid, dict):
        return _error("Plan missing or invalid workshop_identity")

    if wid.get("name") != name:
        return _error(f"Plan workshop_identity mismatch: expected name '{name}', got '{wid.get('name')}'")

    fw_name = wid.get("framework")
    mod_name = wid.get("module")

    if framework and fw_name != framework:
        return _error(f"Plan framework mismatch: expected '{framework}', got '{fw_name}'")
    if module and mod_name != module:
        return _error(f"Plan module mismatch: expected '{module}', got '{mod_name}'")

    target_fw = ctx.snapshot.get_framework(fw_name) if fw_name else None
    if not target_fw:
        return _error(f"Target framework '{fw_name}' not found in workspace")

    target_mod = ctx.snapshot.get_module(mod_name, fw_name) if mod_name else None
    if not target_mod:
        return _error(f"Target module '{mod_name}' not found in framework '{fw_name}'")

    fw_root = target_fw.path.resolve()

    # 2. Path boundary & scope verification (no directory escape) & Integrity
    for fc in plan.get("file_creations", []):
        p = Path(fc["path"]).resolve()
        try:
            p.relative_to(fw_root)
        except ValueError:
            return _error(f"Plan file creation path outside target framework directory: {p}")

        expected_hash = fc.get("sha256")
        if expected_hash:
            actual_bytes = (
                base64.b64decode(fc.get("binary_b64", ""))
                if fc.get("kind") == "icon_binary"
                else fc.get("content", "").encode("utf-8")
            )
            actual_hash = hashlib.sha256(actual_bytes).hexdigest()
            if actual_hash != expected_hash:
                return _error(
                    f"Plan file creation hash mismatch for {fc.get('path')}: "
                    f"expected {expected_hash[:12]}, got {actual_hash[:12]}"
                )

    for patch in plan.get("patches", []):
        p = Path(patch["path"]).resolve()
        try:
            p.relative_to(fw_root)
        except ValueError:
            return _error(f"Plan patch path outside target framework directory: {p}")

    # 3. Post-plan newly discovered file collision checks (disk state)
    for fc in plan.get("file_creations", []):
        p = Path(fc["path"])
        if p.exists():
            return _error(f"Target creation file already exists on disk: {p}")

    # 4. Caller ChangeSet conflict detection
    if cs is not None:
        for fc in plan.get("file_creations", []):
            p_str = str(Path(fc["path"]))
            if p_str in cs.created and cs.created[p_str] != fc["content"]:
                return _error(f"Conflict on {p_str}: already created with different content in caller ChangeSet")
            if p_str in cs.modified:
                return _error(f"Conflict on {p_str}: planned for creation but already marked modified in caller ChangeSet")
            if p_str in (str(d) for d in cs.deleted):
                return _error(f"Conflict on {p_str}: planned for creation but marked deleted in caller ChangeSet")

        for patch in plan.get("patches", []):
            p_str = str(Path(patch["path"]))
            if p_str in (str(d) for d in cs.deleted):
                return _error(f"Conflict on {p_str}: planned for modification but marked deleted in caller ChangeSet")
            if p_str in cs.created:
                return _error(f"Conflict on {p_str}: planned for modification but marked created in caller ChangeSet")

    # 5. Verify source snapshot physical byte hashes against concurrent tampering
    for patch in plan.get("patches", []):
        snap = patch.get("source_snapshot")
        if not snap:
            return _error(f"Plan patch missing source_snapshot: {patch.get('path')}")
        p = Path(patch["path"])
        raw_bytes, current_content, enc = _read_file_bytes_and_text(p, cs=cs)
        if raw_bytes is None:
            return _error(f"Source file not found or unreadable during workshop create: {p}")

        cur_hash = hashlib.sha256(raw_bytes).hexdigest()
        cur_len = len(raw_bytes)
        expected_hash = snap.get("content_hash") or snap.get("sha256")
        expected_len = snap.get("content_length") if "content_length" in snap else snap.get("byte_length")
        if cur_hash != expected_hash or (expected_len is not None and cur_len != expected_len):
            hash_display = expected_hash[:12] if expected_hash else "unknown"
            return _error(
                f"Concurrent modification detected on {p}: expected hash {hash_display} "
                f"({expected_len} bytes), got {cur_hash[:12]} ({cur_len} bytes)"
            )

    # 6. Initialize or reuse ChangeSet and stage operations
    master_cs = cs if cs is not None else ChangeSet(
        action="create_workshop", description=f"Create workshop application '{name}'"
    )

    for fc in plan.get("file_creations", []):
        if fc.get("kind") == "icon_binary" and fc.get("binary_b64"):
            master_cs.add_create_binary(Path(fc["path"]), base64.b64decode(fc["binary_b64"]))
        else:
            master_cs.add_create(Path(fc["path"]), fc["content"])

    for patch in plan.get("patches", []):
        master_cs.add_modify(Path(patch["path"]), patch["new_content"])

    master_cs.merge_metadata(
        workshop=name,
        workshop_class=wid.get("workshop_class"),
        workbench=wid.get("workbench_name"),
        framework=fw_name,
        module=mod_name,
        plan=plan,
    )

    return _result(master_cs, ctx.workspace_root)
