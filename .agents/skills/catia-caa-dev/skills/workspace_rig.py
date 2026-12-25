"""
CAA Workspace RIG & Imakefile Declaration Graph Evaluator
==========================================================
Two deterministic, zero-dependency building blocks inspired by:
  - RIG / SPADE (arXiv:2601.10112): deterministic, evidence-backed build &
    runtime topology map that marks unverifiable items as UNKNOWN instead of
    guessing.
  - MDfixer (ASE 2025, DOI:10.1109/ase63991.2025.00056): Imakefile declaration
    graph evaluation & style detection (e.g. WIZARD_LINK_MODULES vs inline
    LINK_WITH) to catch unwired link variables, missing prerequisites, and
    non-prerequisite SDK links before mkmk.
  - EChecker (ISSTA 2024, arXiv:2404.13295): optional incremental scoping via
    ``changed_files`` so only touched modules pay source-scanning cost.

CLI:
  python skills/workspace_rig.py [workspace_path] [--changed f1 f2 ...] [--compact]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from utils import read_text_strict

SCHEMA_VERSION = "cade.rig/1"

# Well-known non-Windows OS tokens in mkmk ``ifos`` blocks.
_NON_WINDOWS_OS = frozenset({
    "aix", "hp-ux", "hpux", "sunos", "solaris", "irix", "linux",
    "intel_a", "win_a", "osf1",
})
_WINDOWS_OS = frozenset({
    "windows_nt", "win_b64", "win_b32", "intel_a", "win64", "win32", "nt",
})
# Macros provided by mkmk/environment rather than assigned in the module Imakefile.
_BUILTIN_LINK_MACROS = frozenset({
    "OS", "MKMK_OS", "MKMK_HOST", "SYS_LIBRARIES", "BUILD_FLAGS",
})
# Names that are never standalone link-library bugs if unwired? Keep strict:
# only well-known link-module carrier variables count as dead_link_vars.
_LINK_VAR_RE = re.compile(r"^(?:WIZARD_LINK_MODULES|.*_LINK_MODULES|.*_LINK_LIBS|LINK_LIBS)$")
_VAR_REF_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$\(([A-Za-z_][A-Za-z0-9_]*)\)")
_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(\+=|:=|\?=|=)\s*(.*)$")
_INCLUDE_RE = re.compile(r'#include\s+[<"]([^>"/\\]+\.h)[>"]')
_CPP_COMMENT_RE = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)
_PREREQ_XML_RE = re.compile(r'<prerequisite\s+[^>]*name="([^"]+)"')
_PREREQ_H_RE = re.compile(r'AddPrereqComponent\("([^"]+)"')

try:
    from header_map import _ALWAYS_AVAILABLE as _DEFAULT_ALWAYS_AVAILABLE
except ImportError:
    _DEFAULT_ALWAYS_AVAILABLE = frozenset({
        "System", "ObjectModelerBase", "CATIAApplicationFrame",
        "ApplicationFrame", "DialogEngine", "InteractiveInterfaces",
    })


@dataclass
class ImakefileModel:
    """Evaluated declaration graph of a single module ``Imakefile.mk``."""

    path: str = ""
    exists: bool = False
    parse_error: str = ""
    built_object_type: str = ""
    variables: Dict[str, str] = field(default_factory=dict)
    variable_lines: Dict[str, int] = field(default_factory=dict)
    link_with_present: bool = False
    link_with_line: int = 0
    link_with_raw: List[str] = field(default_factory=list)
    link_with_effective: List[str] = field(default_factory=list)
    duplicate_links: List[str] = field(default_factory=list)
    referenced_vars: List[str] = field(default_factory=list)
    dead_link_vars: Dict[str, List[str]] = field(default_factory=dict)
    undefined_vars: List[str] = field(default_factory=list)
    cycles: List[str] = field(default_factory=list)
    declaration_style: str = "unknown"

    def to_dict(self) -> Dict:
        return {
            "path": self.path,
            "exists": self.exists,
            "parse_error": self.parse_error,
            "built_object_type": self.built_object_type,
            "link_with_present": self.link_with_present,
            "link_with_line": self.link_with_line,
            "link_with_raw": list(self.link_with_raw),
            "link_with_effective": list(self.link_with_effective),
            "duplicate_links": list(self.duplicate_links),
            "referenced_vars": list(self.referenced_vars),
            "dead_link_vars": {k: list(v) for k, v in self.dead_link_vars.items()},
            "undefined_vars": list(self.undefined_vars),
            "cycles": list(self.cycles),
            "declaration_style": self.declaration_style,
        }


def _strip_imakefile_comment(line: str) -> str:
    """Strip ``#`` and ``//`` comments (both are used in real B28 Imakefile.mk)."""
    # Strip whichever comment marker appears first.
    hash_idx = line.find("#")
    slash_idx = line.find("//")
    cut = -1
    if hash_idx >= 0 and slash_idx >= 0:
        cut = min(hash_idx, slash_idx)
    elif hash_idx >= 0:
        cut = hash_idx
    elif slash_idx >= 0:
        cut = slash_idx
    return line[:cut] if cut >= 0 else line


def _join_logical_lines(text: str) -> List[Tuple[int, str]]:
    """Join trailing-backslash continuations while keeping 1-based start line numbers."""
    raw_lines = text.splitlines()
    logical: List[Tuple[int, str]] = []
    buf: List[str] = []
    start_line = 0

    for lineno, raw in enumerate(raw_lines, 1):
        stripped_comment = _strip_imakefile_comment(raw).rstrip()
        if not buf:
            if not stripped_comment.strip():
                continue
            start_line = lineno
        if stripped_comment.endswith("\\"):
            buf.append(stripped_comment[:-1].strip())
        else:
            buf.append(stripped_comment.strip())
            joined = " ".join(part for part in buf if part).strip()
            if joined:
                logical.append((start_line, joined))
            buf = []

    if buf:
        joined = " ".join(part for part in buf if part).strip()
        if joined:
            logical.append((start_line, joined))

    return logical


def _detect_declaration_style(
    raw_text: str,
    link_with_present: bool,
    referenced_vars: Sequence[str],
    has_wizard_var: bool,
) -> str:
    if not link_with_present:
        return "missing_link_with" if has_wizard_var else "empty"
    if "WIZARD_LINK_MODULES" in referenced_vars:
        if re.search(r"^[ \t]*LINK_WITH[ \t]*=[ \t]*.*\\[ \t]*$", raw_text, re.MULTILINE):
            return "wizard_multiline"
        return "wizard_and_inline"
    return "direct"


def parse_imakefile(source: str | Path) -> ImakefileModel:
    """Parse and macro-expand a CATIA CAA ``Imakefile.mk``.

    Accepts either a filesystem ``Path`` or raw file text.
    """
    model = ImakefileModel()
    if isinstance(source, Path):
        model.path = str(source)
        if not source.is_file():
            model.exists = False
            return model
        try:
            text = read_text_strict(source)
        except OSError as exc:
            model.exists = True
            model.parse_error = str(exc)
            return model
        model.exists = True
    else:
        text = str(source)
        model.exists = True

    logical = _join_logical_lines(text)
    variables: Dict[str, str] = {}
    var_lines: Dict[str, int] = {}

    # Track simple mkmk OS conditionals so foreign-OS blocks don't pollute Windows LINK_WITH.
    os_stack: List[bool] = []  # True = active for Windows

    for lineno, line in logical:
        lower = line.lower()
        if lower.startswith("ifos "):
            tokens = {t.strip().lower() for t in re.split(r"[\s,]+", line[5:]) if t.strip()}
            active = True
            if tokens:
                # Active if Windows_NT/win_b64 matches or if unknown token (fail-open).
                if tokens.isdisjoint(_WINDOWS_OS) and tokens.issubset(_NON_WINDOWS_OS):
                    active = False
            os_stack.append(active)
            continue
        if lower.startswith("else"):
            if os_stack:
                os_stack[-1] = not os_stack[-1]
            continue
        if lower.startswith("endif"):
            if os_stack:
                os_stack.pop()
            continue
        if os_stack and not all(os_stack):
            continue

        m = _ASSIGN_RE.match(line)
        if not m:
            continue
        name, op, rhs = m.group(1), m.group(2), m.group(3).strip()
        if op == "?=":
            if name not in variables:
                variables[name] = rhs
                var_lines[name] = lineno
        elif op == "+=":
            prev = variables.get(name, "")
            variables[name] = f"{prev} {rhs}".strip() if prev else rhs
            var_lines.setdefault(name, lineno)
        else:
            variables[name] = rhs
            var_lines[name] = lineno

    model.variables = variables
    model.variable_lines = var_lines
    model.built_object_type = variables.get("BUILT_OBJECT_TYPE", "").strip()

    referenced: List[str] = []
    seen_ref: Set[str] = set()
    undefined: List[str] = []
    seen_undef: Set[str] = set()
    cycles: List[str] = []
    seen_cycles: Set[str] = set()

    def _expand(value: str, stack: Tuple[str, ...], track: bool = True) -> str:
        def _repl(match: re.Match) -> str:
            vname = match.group(1) or match.group(2)
            if track and vname not in seen_ref:
                seen_ref.add(vname)
                referenced.append(vname)
            if vname in stack:
                if track:
                    cycle_str = " -> ".join((*stack, vname))
                    if cycle_str not in seen_cycles:
                        seen_cycles.add(cycle_str)
                        cycles.append(cycle_str)
                return ""
            if vname not in variables:
                if track and vname not in _BUILTIN_LINK_MACROS and vname not in seen_undef:
                    seen_undef.add(vname)
                    undefined.append(vname)
                return ""
            return _expand(variables[vname], (*stack, vname), track=track)

        return _VAR_REF_RE.sub(_repl, value)

    if "LINK_WITH" in variables:
        model.link_with_present = True
        model.link_with_line = var_lines.get("LINK_WITH", 0)
        raw_val = variables["LINK_WITH"]
        model.link_with_raw = raw_val.split()
        expanded = _expand(raw_val, ("LINK_WITH",))
        tokens = expanded.split()
        seen_tok: Set[str] = set()
        eff: List[str] = []
        dups: List[str] = []
        for tok in tokens:
            if tok in seen_tok:
                if tok not in dups:
                    dups.append(tok)
            else:
                seen_tok.add(tok)
                eff.append(tok)
        model.link_with_effective = eff
        model.duplicate_links = dups

    model.referenced_vars = referenced
    model.undefined_vars = undefined
    model.cycles = cycles

    # Dead link-module carrier variables: defined non-empty but unreachable from LINK_WITH.
    ref_set = set(referenced)
    dead: Dict[str, List[str]] = {}
    for vname, raw_val in variables.items():
        if vname == "LINK_WITH" or not _LINK_VAR_RE.match(vname):
            continue
        if vname in ref_set:
            continue
        expanded_dead = _expand(raw_val, (vname,), track=False).split()
        if expanded_dead:
            dead[vname] = expanded_dead
    model.dead_link_vars = dead

    model.referenced_vars = referenced
    model.declaration_style = _detect_declaration_style(
        text,
        model.link_with_present,
        sorted(ref_set),
        has_wizard_var="WIZARD_LINK_MODULES" in variables,
    )
    return model


def parse_identity_card(ic_path: Path) -> Optional[List[str]]:
    """Return sorted prerequisite framework names, or ``None`` if unreadable/missing."""
    if not ic_path.is_file():
        return None
    try:
        content = read_text_strict(ic_path)
    except OSError:
        return None
    prereqs: Set[str] = set()
    for m in _PREREQ_XML_RE.finditer(content):
        prereqs.add(m.group(1))
    for m in _PREREQ_H_RE.finditer(content):
        prereqs.add(m.group(1))
    return sorted(prereqs)


def _strip_cpp_comments(text: str) -> str:
    return _CPP_COMMENT_RE.sub("", text)


def _collect_module_includes(mod_path: Path, only_files: Optional[Set[Path]] = None) -> List[str]:
    """Collect non-commented ``#include`` header stems starting with ``CAT``."""
    includes: Set[str] = set()
    for sub in ("src", "LocalInterfaces", "PublicInterfaces"):
        src_dir = mod_path / sub
        if not src_dir.is_dir():
            continue
        for fpath in src_dir.rglob("*"):
            if not fpath.is_file() or fpath.suffix.lower() not in (".h", ".hpp", ".cpp", ".cxx"):
                continue
            if only_files is not None and fpath.resolve() not in only_files:
                continue
            try:
                content = read_text_strict(fpath)
            except OSError:
                continue
            cleaned = _strip_cpp_comments(content)
            for m in _INCLUDE_RE.finditer(cleaned):
                stem = m.group(1).rsplit(".", 1)[0]
                if stem.startswith("CAT"):
                    includes.add(stem)
    return sorted(includes)


def _safe_header_map(header_map=None):
    if header_map is not None:
        return header_map
    try:
        from retrieval import get_retrieval
        skill_root = Path(__file__).resolve().parent.parent
        hm = get_retrieval(skill_root).header_map
        if getattr(hm, "_loaded", False) and getattr(hm, "header_count", 0) > 0:
            return hm
    except Exception:
        pass
    return None


def _is_linkable_module(built_object_type: str) -> bool:
    bot = built_object_type.upper()
    if not bot:
        return True  # assume linkable when unspecified
    return any(tok in bot for tok in ("SHARED LIBRARY", "LOAD MODULE", "ARCHIVE", "LIBRARY", "EXE"))


def evaluate_module_imakefile(
    mod_path: Path,
    fw_name: str,
    fw_prereqs: Optional[Sequence[str]],
    workspace_modules: Set[str],
    header_map=None,
    only_files: Optional[Set[Path]] = None,
) -> Dict:
    """Evaluate a module's ``Imakefile.mk`` declaration graph against sources & IdentityCard."""
    imk_path = mod_path / "Imakefile.mk"
    model = parse_imakefile(imk_path)
    hm = _safe_header_map(header_map)
    prereq_set = set(fw_prereqs) if fw_prereqs is not None else None
    issues: List[Dict] = []
    unknowns: List[str] = []

    if not model.exists:
        unknowns.append(f"{fw_name}/{mod_path.name}: Imakefile.mk missing")
    elif model.parse_error:
        unknowns.append(f"{fw_name}/{mod_path.name}: Imakefile.mk unreadable ({model.parse_error})")

    if model.exists and not model.parse_error and _is_linkable_module(model.built_object_type):
        # 1. Unwired link-module variables (e.g. WIZARD_LINK_MODULES defined but not in LINK_WITH)
        for vname, dead_tokens in sorted(model.dead_link_vars.items()):
            sample = ", ".join(dead_tokens[:5])
            extra = f" (+{len(dead_tokens) - 5} more)" if len(dead_tokens) > 5 else ""
            issues.append({
                "kind": "unwired_link_var",
                "severity": "error",
                "framework": fw_name,
                "module": mod_path.name,
                "file": str(imk_path),
                "line": model.variable_lines.get(vname, 0),
                "symbol": vname,
                "message": (
                    f"{vname} defines {len(dead_tokens)} module(s) ({sample}{extra}) "
                    f"but is not referenced by LINK_WITH; mkmk will not link them."
                ),
                "suggestion": (
                    f"Prepend $({vname}) to LINK_WITH in {mod_path.name}/Imakefile.mk "
                    "(avoid $(LINK_WITH) self-reference)."
                ),
                "evidence": "imakefile_graph",
            })

        # 2. Undefined macros referenced in LINK_WITH
        for vname in model.undefined_vars:
            issues.append({
                "kind": "undefined_link_macro",
                "severity": "warning",
                "framework": fw_name,
                "module": mod_path.name,
                "file": str(imk_path),
                "line": model.link_with_line,
                "symbol": vname,
                "message": (
                    f"LINK_WITH references undefined macro '$({vname})' in {mod_path.name}/Imakefile.mk."
                ),
                "suggestion": f"Define '{vname} = ...' or remove '$({vname})' from LINK_WITH.",
                "evidence": "imakefile_graph",
            })

        # 3. Cyclic macro expansion
        for cyc in model.cycles:
            issues.append({
                "kind": "cyclic_link_macro",
                "severity": "error",
                "framework": fw_name,
                "module": mod_path.name,
                "file": str(imk_path),
                "line": model.link_with_line,
                "symbol": cyc,
                "message": f"Cyclic macro expansion in LINK_WITH: {cyc}",
                "suggestion": "Break the self-reference by wiring $(WIZARD_LINK_MODULES) directly.",
                "evidence": "imakefile_graph",
            })

    # Classify effective LINK_WITH tokens into workspace siblings vs SDK modules.
    ws_deps: List[str] = []
    sdk_deps: List[Dict[str, str]] = []
    non_prereq_links: List[Dict[str, str]] = []
    for tok in model.link_with_effective:
        if tok in workspace_modules:
            ws_deps.append(tok)
            continue
        if hm is None:
            continue
        try:
            dep_fw = hm.framework_of_module(tok)
        except Exception:
            dep_fw = None
        if not dep_fw:
            continue
        sdk_deps.append({"module": tok, "framework": dep_fw})
        if (
            prereq_set is not None
            and dep_fw != fw_name
            and dep_fw not in _DEFAULT_ALWAYS_AVAILABLE
            and dep_fw not in prereq_set
        ):
            non_prereq_links.append({"module": tok, "framework": dep_fw})
            issues.append({
                "kind": "non_prereq_link",
                "severity": "warning",
                "framework": fw_name,
                "module": mod_path.name,
                "file": str(imk_path),
                "line": model.link_with_line,
                "symbol": tok,
                "message": (
                    f"LINK_WITH includes '{tok}' from framework '{dep_fw}', which is not "
                    f"declared in {fw_name}/IdentityCard/IdentityCard.xml. mkmk silently "
                    "ignores modules from undeclared prerequisite frameworks."
                ),
                "suggestion": f'Add <prerequisite name="{dep_fw}" access="Protected" /> to IdentityCard.xml.',
                "evidence": "imakefile_graph",
            })

    # Source #include analysis
    includes = _collect_module_includes(mod_path, only_files=only_files)
    missing_prereqs: Dict[str, List[str]] = {}
    included_fws: Dict[str, List[str]] = {}
    linked_fws = {d["framework"] for d in sdk_deps}

    if hm is None and includes:
        unknowns.append(f"{fw_name}/{mod_path.name}: HeaderMap unavailable; SDK header-to-framework check skipped")
    elif hm is not None and includes:
        for stem in includes:
            entry = hm.lookup(stem)
            if not entry:
                continue
            _hdr_mod, hdr_fw = entry
            if hdr_fw == fw_name:
                continue
            included_fws.setdefault(hdr_fw, []).append(stem)
            if (
                prereq_set is not None
                and hdr_fw not in _DEFAULT_ALWAYS_AVAILABLE
                and hdr_fw not in prereq_set
            ):
                missing_prereqs.setdefault(hdr_fw, []).append(stem)

    # Exact framework-level gap: headers included from fw, zero modules of fw in LINK_WITH.
    # (HeaderMap maps headers accurately to frameworks, not necessarily to the single exporting
    # DLL inside multi-module frameworks, so we report gaps at framework granularity.)
    unlinked_frameworks: Dict[str, List[str]] = {}
    if model.exists and hm is not None:
        for inc_fw, stems in sorted(included_fws.items()):
            if inc_fw in _DEFAULT_ALWAYS_AVAILABLE or inc_fw in linked_fws:
                continue
            unlinked_frameworks[inc_fw] = stems

    ic_file = str(mod_path.parent / "IdentityCard" / "IdentityCard.xml")
    for dep_fw, stems in sorted(missing_prereqs.items()):
        preview = ", ".join(stems[:3]) + ("..." if len(stems) > 3 else "")
        issues.append({
            "kind": "missing_prereq",
            "severity": "error",
            "framework": fw_name,
            "module": mod_path.name,
            "file": ic_file,
            "line": 0,
            "symbol": dep_fw,
            "headers": stems,
            "message": (
                f"Missing prerequisite: '{dep_fw}' not declared in IdentityCard.xml "
                f"(included headers: {preview})."
            ),
            "suggestion": f'Add <prerequisite name="{dep_fw}" access="Protected" /> to IdentityCard.xml.',
            "evidence": "header_map",
        })

    return {
        "name": mod_path.name,
        "path": str(mod_path),
        "imakefile": model.to_dict(),
        "workspace_deps": ws_deps,
        "sdk_deps": sdk_deps,
        "non_prereq_links": non_prereq_links,
        "missing_prereqs": missing_prereqs,
        "unlinked_frameworks": unlinked_frameworks,
        "included_cat_headers_count": len(includes),
        "issues": issues,
        "unknowns": unknowns,
    }


def _parse_dico_entries(fw_path: Path) -> List[Dict[str, str]]:
    dico_dir = fw_path / "CNext" / "code" / "dictionary"
    if not dico_dir.is_dir():
        return []
    entries: List[Dict[str, str]] = []
    for dico in sorted(dico_dir.glob("*.dico")):
        try:
            text = read_text_strict(dico)
        except OSError:
            continue
        for lineno, raw in enumerate(text.splitlines(), 1):
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) >= 3:
                entries.append({
                    "file": dico.name,
                    "line": lineno,
                    "impl": parts[0],
                    "interface": parts[1],
                    "library": parts[2],
                })
    return entries


def _scan_runtime_view(
    ws_root: Path,
    fw_name: str,
    module_stems: Optional[Set[str]] = None,
    dico_entries: Optional[Sequence[Dict[str, str]]] = None,
) -> Dict:
    rv_bin = ws_root / "win_b64" / "code" / "bin"
    rv_dico = ws_root / "win_b64" / "code" / "dictionary"
    rv_ctrl = ws_root / "win_b64" / "resources" / "msgcatalog" / "CATSysCtrlWNTN.ctrl"

    expected_dll_stems: Set[str] = {fw_name.split(".")[0].lower()}
    if module_stems:
        expected_dll_stems.update(s.lower() for s in module_stems)
    expected_dicos: Set[str] = {fw_name.split(".")[0].lower()}
    if dico_entries:
        for ent in dico_entries:
            lib = ent.get("library", "").strip()
            if lib:
                lib_low = lib.lower()
                expected_dll_stems.add(lib_low)
                if lib_low.startswith("lib"):
                    expected_dll_stems.add(lib_low[3:])
            dfile = ent.get("file", "").strip()
            if dfile:
                expected_dicos.add(Path(dfile).stem.lower())

    dlls: List[str] = []
    if rv_bin.is_dir():
        for p in sorted(rv_bin.glob("*.dll")):
            stem_low = p.stem.lower()
            if stem_low in expected_dll_stems or stem_low.startswith(fw_name.split(".")[0].lower()):
                dlls.append(p.name)
    dicos: List[str] = []
    if rv_dico.is_dir():
        for p in sorted(rv_dico.glob("*.dico")):
            stem_low = p.stem.lower()
            if stem_low in expected_dicos or stem_low.startswith(fw_name.split(".")[0].lower()):
                dicos.append(p.name)
    ctrl_declared = None
    if rv_ctrl.is_file():
        try:
            ctrl_text = read_text_strict(rv_ctrl)
            ctrl_declared = f"/{fw_name}" in ctrl_text
        except OSError:
            ctrl_declared = None
    return {
        "dlls": dlls,
        "dicos": dicos,
        "ctrl_declared": ctrl_declared if ctrl_declared is not None else "UNKNOWN",
    }


def _scan_catalogs(fw_path: Path) -> Dict[str, List[str]]:
    osm_files = sorted(p.name for p in fw_path.rglob("*.osm") if p.is_file())
    catfct_files = sorted(p.name for p in fw_path.rglob("*.CATfct") if p.is_file())
    return {"osm": osm_files, "catfct": catfct_files}


def build_workspace_rig(
    workspace_path: Path | str,
    header_map=None,
    changed_files: Optional[Sequence[str | Path]] = None,
) -> Dict:
    """Build a deterministic, evidence-backed CAA Repository Intelligence Graph (RIG)."""
    ws = Path(workspace_path).resolve()
    if not ws.is_dir():
        return {
            "schema": SCHEMA_VERSION,
            "workspace": str(ws),
            "status": "error",
            "error": f"Workspace does not exist: {ws}",
            "frameworks": [],
            "edges": [],
            "issues": [],
            "unknowns": [f"workspace missing: {ws}"],
            "summary": {},
        }

    # Resolve root if caller pointed at a single framework or module.
    if ws.name.endswith(".m") and ws.parent.name.endswith(".edu"):
        fws = [ws.parent]
        root = ws.parent.parent
    elif ws.name.endswith(".edu"):
        fws = [ws]
        root = ws.parent
    else:
        root = ws
        fws = sorted(
            d for d in root.iterdir()
            if d.is_dir() and not d.name.startswith(".") and (d.name.endswith(".edu") or (d / "IdentityCard").is_dir())
        )

    hm = _safe_header_map(header_map)
    changed_set: Optional[Set[Path]] = None
    if changed_files:
        changed_set = set()
        for cf in changed_files:
            p = Path(cf)
            if not p.is_absolute():
                p = root / p
            changed_set.add(p.resolve())

    # Collect all workspace module names first for cross-workspace dependency typing.
    ws_modules: Set[str] = set()
    for fw in fws:
        for mod in fw.glob("*.m"):
            if mod.is_dir():
                ws_modules.add(mod.stem)
                ws_modules.add(mod.name)

    frameworks_out: List[Dict] = []
    edges: List[Dict] = []
    all_issues: List[Dict] = []
    all_unknowns: List[str] = []
    total_modules = 0
    total_dico = 0
    total_dlls = 0

    if hm is None:
        all_unknowns.append("HeaderMap unavailable: SDK module-to-framework edges marked incomplete")

    for fw in fws:
        ic_path = fw / "IdentityCard" / "IdentityCard.xml"
        prereqs = parse_identity_card(ic_path)
        if prereqs is None:
            all_unknowns.append(f"{fw.name}: IdentityCard.xml missing or unreadable")
        else:
            for dep in prereqs:
                edges.append({
                    "type": "fw_prereq",
                    "from": fw.name,
                    "to": dep,
                    "evidence": str(ic_path),
                })

        modules_out: List[Dict] = []
        for mod in sorted(fw.glob("*.m")):
            if not mod.is_dir():
                continue
            total_modules += 1
            if changed_set is not None:
                mod_changed = {p for p in changed_set if str(p).startswith(str(mod.resolve()))}
                imk_changed = (mod / "Imakefile.mk").resolve() in mod_changed
                if not mod_changed:
                    modules_out.append({
                        "name": mod.name,
                        "path": str(mod),
                        "scope": "skipped_unchanged",
                    })
                    continue
                only_files = None if imk_changed else mod_changed
            else:
                only_files = None

            m_info = evaluate_module_imakefile(
                mod,
                fw.name,
                prereqs,
                ws_modules,
                header_map=hm,
                only_files=only_files,
            )
            modules_out.append(m_info)
            all_issues.extend(m_info["issues"])
            all_unknowns.extend(m_info["unknowns"])
            for dep in m_info["workspace_deps"]:
                edges.append({
                    "type": "link_with_workspace",
                    "from": f"{fw.name}/{mod.name}",
                    "to": dep,
                    "evidence": str(mod / "Imakefile.mk"),
                })
            for dep in m_info["sdk_deps"]:
                edges.append({
                    "type": "link_with_sdk",
                    "from": f"{fw.name}/{mod.name}",
                    "to": f"{dep['framework']}/{dep['module']}",
                    "evidence": str(mod / "Imakefile.mk"),
                })

        dico_entries = _parse_dico_entries(fw)
        total_dico += len(dico_entries)
        for ent in dico_entries:
            edges.append({
                "type": "dico_binds",
                "from": ent["impl"],
                "to": ent["interface"],
                "library": ent["library"],
                "evidence": f"{fw.name}/CNext/code/dictionary/{ent['file']}:{ent['line']}",
            })

        mod_stems = {m.stem for m in fw.glob("*.m") if m.is_dir()}
        rv = _scan_runtime_view(root, fw.name, module_stems=mod_stems, dico_entries=dico_entries)
        total_dlls += len(rv["dlls"])
        for dll in rv["dlls"]:
            edges.append({
                "type": "runtime_ships",
                "from": fw.name,
                "to": dll,
                "evidence": str(root / "win_b64" / "code" / "bin" / dll),
            })

        frameworks_out.append({
            "name": fw.name,
            "path": str(fw),
            "identity_card": str(ic_path) if ic_path.is_file() else "UNKNOWN",
            "prerequisites": prereqs if prereqs is not None else "UNKNOWN",
            "modules": modules_out,
            "dictionary_entries": len(dico_entries),
            "catalogs": _scan_catalogs(fw),
            "runtime_view": rv,
        })

    return {
        "schema": SCHEMA_VERSION,
        "workspace": str(root),
        "status": "ok",
        "frameworks": frameworks_out,
        "edges": edges,
        "issues": all_issues,
        "unknowns": all_unknowns,
        "summary": {
            "frameworks": len(frameworks_out),
            "modules": total_modules,
            "edges": len(edges),
            "dictionary_entries": total_dico,
            "runtime_dlls": total_dlls,
            "issues": len(all_issues),
            "unknowns": len(all_unknowns),
            "incremental": changed_set is not None,
        },
    }


def check_workspace_imakefiles(workspace_path: Path | str, header_map=None) -> List[Dict]:
    """Return high-confidence Imakefile wiring findings for ``build_gate.py``."""
    rig = build_workspace_rig(workspace_path, header_map=header_map)
    findings: List[Dict] = []
    for iss in rig.get("issues", []):
        if iss["kind"] not in ("unwired_link_var", "undefined_link_macro", "cyclic_link_macro", "non_prereq_link"):
            continue
        findings.append({
            "module": iss["module"],
            "rule": "imakefile_wiring",
            "severity": "warning",
            "file": iss["file"],
            "line": iss.get("line", 0),
            "message": iss["message"],
            "suggestion": iss["suggestion"],
            "symbol": iss["symbol"],
            "evidence": "imakefile_graph",
            "kind": iss["kind"],
        })
    return findings


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build deterministic CAA-RIG topology view")
    parser.add_argument("workspace", nargs="?", default=".", help="Workspace, framework, or module path")
    parser.add_argument("--changed", nargs="*", default=None, help="Incremental scope: changed file paths")
    parser.add_argument("--compact", action="store_true", help="Compact JSON output")
    args = parser.parse_args(argv)
    rig = build_workspace_rig(args.workspace, changed_files=args.changed)
    if args.compact:
        print(json.dumps(rig, ensure_ascii=False, separators=(",", ":")))
    else:
        print(json.dumps(rig, ensure_ascii=False, indent=2))
    return 0 if rig.get("status") == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
