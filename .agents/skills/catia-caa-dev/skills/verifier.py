"""
CAA Code Static Verifier
=========================
Validates CADE-generated C++ source files without requiring mkmk/CATIA.

Design principle:
  Catch 80% of template errors before the developer hits compile.
  Pure Python, no external tools needed. Runs in ~100ms after generation.

Checks:
  Macro       — CATCreateClass/CATImplementClass/CATImplementBOA/CATImplementTIE present
  Include     — #include references known CAA headers
  Naming      — file names match class/interface conventions
  Dictionary  — .dico entry format
  Imakefile   — SOURCES completeness
  NLS         — title/tip entries present
  Consistency — .h/.cpp class name matches

Usage:
  from verifier import CodeVerifier
  verifier = CodeVerifier()
  result = verifier.verify_file("src/MyCmd.cpp", content)
  result = verifier.verify_module("MyModule.m")
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


# ─── Results ────────────────────────────────────────────────────────


@dataclass
class CodeIssue:
    """A single issue found in generated code"""
    severity: str  # "error" | "warning" | "info"
    category: str  # "macro" | "include" | "naming" | "dictionary" | "imakefile" | "nls" | "consistency"
    file: str
    line: int = 0
    message: str = ""
    suggestion: str = ""

    def to_dict(self) -> dict:
        return {
            "severity": self.severity,
            "category": self.category,
            "file": self.file,
            "line": self.line,
            "message": self.message,
            "suggestion": self.suggestion,
        }


@dataclass
class CodeVerifyResult:
    """Result of static code verification"""
    success: bool
    error_count: int = 0
    warning_count: int = 0
    info_count: int = 0
    files_checked: int = 0
    issues: List[CodeIssue] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "success": self.success,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "info_count": self.info_count,
            "files_checked": self.files_checked,
            "issues": [i.to_dict() for i in self.issues],
        }


# ─── Known CAA Headers (for include validation) ─────────────────────

# Maps common CAA types to their header files
CAA_INCLUDES = {
    # Base
    "CATBaseUnknown": "CATBaseUnknown.h",
    "CATISpecObject": "CATISpecObject.h",
    "CATISpecObject_var": "CATISpecObject.h",
    # Command
    "CATStateCommand": "CATStateCommand.h",
    "CATCommand": "CATCommand.h",
    "CATCommandHeader": "CATCommandHeader.h",
    "CATCmdStarter": "CATCmdStarter.h",
    # Dialog
    "CATDlgDialog": "CATDlgDialog.h",
    "CATDlgFrame": "CATDlgFrame.h",
    "CATDlgEditor": "CATDlgEditor.h",
    "CATDlgCombo": "CATDlgCombo.h",
    "CATDlgList": "CATDlgList.h",
    "CATDlgLabel": "CATDlgLabel.h",
    "CATDlgPushButton": "CATDlgPushButton.h",
    "CATDlgGridConstraints": "CATDlgGridConstraints.h",
    # Product/Assembly
    "CATIProduct": "CATIProduct.h",
    "CATIPrtContainer": "CATIPrtContainer.h",
    "CATIProductOccurrence": "CATIProductOccurrence.h",
    # Part/Feature
    "CATIPrtPart": "CATIPrtPart.h",
    "CATIFillet": "CATIFillet.h",
    "CATIHole": "CATIHole.h",
    "CATIChamfer": "CATIChamfer.h",
    # Mechanical
    "CATIMechanicalUpdate": "CATIMechanicalUpdate.h",
    "CATIMeasurable": "CATIMeasurable.h",
    # Visualization
    "CATIVisProperties": "CATIVisProperties.h",
    "CATIVisManager": "CATIVisManager.h",
    # Selection
    "CATISelection": "CATISelection.h",
    "CATPathElement": "CATPathElement.h",
    # Context menu
    "CATIContextualMenu": "CATIContextualMenu.h",
    "CATExtIContextualMenu": "CATExtIContextualMenu.h",
    # Math
    "CATMathTransformation": "CATMathTransformation.h",
    "CATMathVector": "CATMathVector.h",
    "CATMathPoint": "CATMathPoint.h",
    # String
    "CATUnicodeString": "CATUnicodeString.h",
    # Collections
    "CATListOfInt": "CATListOfInt.h",
    "CATListOfDouble": "CATListOfDouble.h",
    # Error
    "CATError": "CATError.h",
    "HRESULT": "CATError.h",
    # Factory
    "CATICatalog": "CATICatalog.h",
    # Model events
    "CATIModelEvents": "CATIModelEvents.h",
    # Late type
    "CATDerivation": "CATDerivation.h",
    "CATIDerivation": "CATIDerivation.h",
}

# CAA macros — .cpp files need one of these for component registration
REGISTRATION_MACROS = [
    "CATCreateClass",       # Commands, Dialogs (external objects)
    "CATCreateClassArg",    # Variant of CATCreateClass with extra constructor arg
    "CATImplementClass",    # DataExtension, Implementation classes
    "CATImplementBOA",      # BOA implementation
    "CATImplementTIE",      # TIE interface implementation
]

# TIE interface patterns
TIE_PATTERNS = {
    "CATImplementBOA": r"CATImplementBOA\(\s*\w+\s*,\s*\w+\s*\)",
    "CATImplementTIE": r"CATImplementTIE\(\s*\w+\s*,\s*\w+\s*\)",
}


# ─── CodeVerifier ──────────────────────────────────────────────────


class CodeVerifier:
    """
    Static verifier for CADE-generated CAA source files.

    Checks generated .cpp, .h, .dico, .CATNls, Imakefile.mk files
    for common template errors before compilation.
    """

    def __init__(self, skill_root: Path | str | None = None):
        self.issues: List[CodeIssue] = []
        # skill_root enables header_map-based authoritative include validation.
        # Auto-detect from this file's location if not provided.
        if skill_root is not None:
            self._skill_root = Path(skill_root)
        else:
            # verifier.py lives at {skill_root}/skills/verifier.py
            self._skill_root = Path(__file__).resolve().parent.parent
        # Module root for the file currently being checked. Set by
        # verify_module so the own-header check can look for the header on
        # disk; None under verify_file (content-only, no filesystem).
        self._module_root: Optional[Path] = None

    def verify_module(self, module_path: str | Path) -> CodeVerifyResult:
        """
        Verify all generated source files in a CAA module directory.

        Args:
            module_path: Path to module directory (e.g., "MyModule.m")

        Returns:
            CodeVerifyResult with all issues found
        """
        module = Path(module_path)
        self.issues = []
        self._module_root = module
        files_checked = 0

        # Check source files
        src_dir = module / "src"
        if src_dir.exists():
            for f in src_dir.glob("*.cpp"):
                self._check_cpp_file(f)
                files_checked += 1

        # Check header files
        local_iface = module / "LocalInterfaces"
        if local_iface.exists():
            for f in local_iface.glob("*.h"):
                self._check_h_file(f)
                files_checked += 1

        # Check public interfaces
        public_iface = module / "PublicInterfaces"
        if public_iface.exists():
            for f in public_iface.glob("*.h"):
                self._check_interface_h(f)
                files_checked += 1

        # Check Imakefile
        imakefile = module / "Imakefile.mk"
        if imakefile.exists():
            self._check_imakefile(imakefile)
            files_checked += 1

        # Check resources
        rsc_dir = module / "CNext" / "resources" / "msgcatalog"
        if rsc_dir.exists():
            for f in rsc_dir.glob("*.CATNls"):
                self._check_nls(f)
                files_checked += 1

        code_dir = module / "CNext" / "code" / "dictionary"
        if code_dir.exists():
            for f in code_dir.glob("*.dico"):
                self._check_dictionary(f)
                files_checked += 1

        self._module_root = None
        return self._build_result(files_checked)

    def verify_file(self, file_path: str, content: str) -> List[CodeIssue]:
        """
        Verify a single file by content (for pre-write validation).

        Args:
            file_path: Virtual file path (e.g., "src/MyCmd.cpp")
            content: File content to check

        Returns:
            List of CodeIssue found
        """
        self.issues = []
        self._module_root = None
        path = Path(file_path)

        if path.suffix == ".cpp":
            if "Header" in path.stem:
                self._check_header_cpp(path.stem, path, content)
            else:
                self._check_cpp_content(path, content)
        elif path.suffix == ".h":
                if path.stem.startswith("I"):
                    self._check_interface_h_content(path, content)
                elif "PublicInterfaces" in str(path):
                    self._check_interface_naming(path)
                    self._check_h_content(path, content)
                else:
                    self._check_h_content(path, content)
        elif path.suffix == ".mk":
            self._check_imakefile_content(path, content)
        elif path.suffix == ".CATNls":
            self._check_nls_content(path, content)
        elif path.suffix == ".dico":
            self._check_dictionary_content(path, content)

        return self.issues

    # ─── File-level checks (reads files) ────────────────────────

    def _check_cpp_file(self, filepath: Path):
        content = filepath.read_text(encoding="utf-8", errors="replace")
        self._check_cpp_content(filepath, content)

    def _check_h_file(self, filepath: Path):
        content = filepath.read_text(encoding="utf-8", errors="replace")
        self._check_h_content(filepath, content)

    def _check_interface_h(self, filepath: Path):
        content = filepath.read_text(encoding="utf-8", errors="replace")
        self._check_interface_h_content(filepath, content)

    # ─── Content-level checks ───────────────────────────────────

    def _check_cpp_content(self, path: Path, content: str):
        """Check a .cpp implementation file"""
        filename = path.name

        # Header files and utility files don't need registration macros
        if filename.endswith('Header.cpp') or filename.endswith('Util.cpp'):
            self._check_includes(path, content)
            return

        # Only CAA object files need registration macros. Helper classes
        # (Allocator, Collector, Engine, Applicator, Builder, Config, ...)
        # are plain C++ and must not be forced to register. Interface
        # implementation files (I-prefixed) use TIE/BOA macros instead.
        # Heuristic: check files whose names look like commands/addins/
        # extensions, or any file that already contains a CAA macro.
        stem = Path(filename).stem
        if stem.startswith('I'):
            self._check_includes(path, content)
            self._check_base_classes(path, content)
            self._check_method_calls(path, content)
            return
        looks_like_caa_object = (
            stem.endswith(('Cmd', 'Addin', 'Impl', 'Extension', 'Undo'))
            or any(m in content for m in REGISTRATION_MACROS)
        )
        if looks_like_caa_object:
            has_macro = any(re.search(m + r'\s*\(', content) for m in REGISTRATION_MACROS)
            if not has_macro:
                self._error("macro", str(path), 0,
                           f"Missing CAA registration macro in {filename} "
                           f"(expected one of: {', '.join(REGISTRATION_MACROS)})",
                           "Add: CATCreateClass(MyClass) or CATImplementClass(...)")

        # Should include its own header. Three facts the old check ignored:
        #  - the header may not exist at all (then including it is impossible,
        #    and suggesting it sends the reader after a file that isn't there);
        #  - the real header may be .hpp (clipper.cpp includes clipper.hpp);
        #  - the .cpp may carry no code at all. A file that is nothing but
        #    comments (a deprecated placeholder kept only so an existing
        #    Imakefile SOURCES line still resolves) has nothing to include.
        base = Path(filename).stem
        variants = (f'{base}.h', f'I{base}.h', f'{base}.hpp', f'I{base}.hpp')
        if not any(f'#include "{v}"' in content for v in variants) \
                and self._blank_noise(content).strip():
            if self._module_root is None:
                # No filesystem to check against (verify_file / pre-write):
                # keep the original name-based advice.
                self._warn("include", str(path), 0,
                          f"Missing #include for own header '{base}.h'",
                          f'Add: #include "{base}.h"')
            else:
                on_disk = self._own_header_on_disk(base)
                if on_disk:
                    self._warn("include", str(path), 0,
                              f"Missing #include for own header '{on_disk}'",
                              f'Add: #include "{on_disk}"')
                # No such header anywhere in the module: including it is
                # impossible, so there is nothing to warn about.

        # Check #include references
        self._check_includes(path, content)
        self._check_base_classes(path, content)
        self._check_method_calls(path, content)

    def _own_header_on_disk(self, base: str):
        """Find this .cpp's own header in the module.

        Returns the header file name to suggest, or None when no such header
        exists anywhere in the module. Only meaningful when self._module_root
        is set; the caller checks that first.
        """
        root = self._module_root
        for name in (f"{base}.h", f"I{base}.h", f"{base}.hpp", f"I{base}.hpp"):
            for sub in ("src", "LocalInterfaces", "PublicInterfaces"):
                if (root / sub / name).is_file():
                    return name
        return None

    def _check_h_content(self, path: Path, content: str):
        """Check a .h declaration file"""
        filename = path.name

        # Check for at least one CAA declaration macro or base class pattern.
        # .h files use DECLARE macros (CATDeclareClass / CATDeclareInterface /
        # CATDeclareHandler), not the .cpp REGISTRATION_MACROS.
        # Only enforced for CAA object headers (Cmd/Addin/Impl/Extension);
        # helper class headers (Allocator, Config, Types, ...) are plain C++.
        stem = Path(filename).stem
        looks_like_caa_object = stem.endswith(
            ('Cmd', 'Addin', 'Impl', 'Extension', 'Undo'))
        if looks_like_caa_object:
            has_macro = any(re.search(m + r'\s*;?', content)
                            for m in ('CATDeclareClass', 'CATDeclareInterface',
                                      'CATDeclareHandler'))
            has_base = any(b in content for b in ('CATStateCommand', 'CATDlgDialog',
                                                   'CATBaseUnknown', 'CATISpecObject'))
            if not has_macro and not has_base:
                self._error("macro", str(path), 0,
                           f"Missing CATDeclareClass or base class in {filename}",
                           "Add CATDeclareClass (or inherit from "
                           "CATStateCommand/CATDlgDialog)")

        self._check_includes(path, content)
        self._check_base_classes(path, content)

    def _check_interface_h_content(self, path: Path, content: str):
        """Check an interface .h file (I-prefixed)"""
        filename = path.name
        self._check_interface_naming(path)

        # Should have CATDeclareInterface or CATDeclareClass
        has_declare = re.search(r'CATDeclareClass|CATDeclareInterface', content)
        if not has_declare:
            self._warn("macro", str(path), 0,
                      f"Missing declaration macro in {filename}",
                      "Add CATDeclareInterface or CATDeclareClass")

        self._check_includes(path, content)

    def _check_interface_naming(self, path: Path):
        """Check that interface filenames follow I-prefix convention"""
        filename = path.name
        if not filename.startswith("I"):
            self._error("naming", str(path), 0,
                       f"Interface file '{filename}' should start with 'I'",
                       "Rename to follow I-prefix convention")

    def _check_header_cpp(self, stem: str, path: Path, content: str):
        """Check a Command Header .cpp file"""
        # Should reference the command class
        base = stem.replace("Header", "")
        if base not in content:
            self._warn("consistency", str(path), 0,
                      f"Header file may not reference command class '{base}'",
                      f"Ensure {base} is instantiated in BuildGraph")

        self._check_cpp_content(path, content)

    def _check_imakefile(self, filepath: Path):
        content = filepath.read_text(encoding="utf-8", errors="replace")
        self._check_imakefile_content(filepath, content)

    def _check_imakefile_content(self, path: Path, content: str):
        """Check Imakefile.mk completeness"""
        # SOURCES is optional: CAA Wizard-generated Imakefiles rely on
        # the mk system's implicit src/*.cpp scan. Downgrade to info.
        if "SOURCES" not in content:
            self._info("imakefile", str(path), 0,
                      "Imakefile has no explicit SOURCES (using implicit scan)",
                      "Add: SOURCES = src/MyCmd.cpp src/MyCmdHeader.cpp")

        # Must have LINK_WITH
        if "LINK_WITH" not in content:
            self._warn("imakefile", str(path), 0,
                      "Imakefile missing LINK_WITH — may fail to link",
                      "Add: LINK_WITH = ...")

        # Should have BUILT_OBJECT_TYPE
        if "BUILT_OBJECT_TYPE" not in content:
            self._warn("imakefile", str(path), 0,
                      "Imakefile missing BUILT_OBJECT_TYPE",
                      "Add: BUILT_OBJECT_TYPE = SHARED_LIBRARY")

        # Check SOURCES lists real files
        src_match = re.search(r'SOURCES\s*=\s*(.+?)$', content)
        if src_match:
            sources = src_match.group(1).strip().replace("\\", " ").split()
            module_dir = path.parent
            for src in sources:
                src = src.strip()
                if src and not (module_dir / src).exists():
                    self._warn("imakefile", str(path), 0,
                              f"SOURCES references non-existent file: {src}",
                              "Ensure the file exists or remove from SOURCES")

    def _check_nls(self, filepath: Path):
        content = filepath.read_text(encoding="utf-8", errors="replace")
        self._check_nls_content(filepath, content)

    def _check_nls_content(self, path: Path, content: str):
        """Check .CATNls catalog file"""
        # Should have Title entry
        if 'Title' not in content:
            self._warn("nls", str(path), 0,
                      "NLS file missing Title entry",
                      'Add: MyCmd.Title = "My Command";')

        # Should have Tip/Help entry
        if 'Tip' not in content and 'Help' not in content:
            self._info("nls", str(path), 0,
                      "NLS file missing Tip/Help entry — command won't show tooltip",
                      'Add: MyCmd.Tip = "Description";')

    def _check_dictionary(self, filepath: Path):
        content = filepath.read_text(encoding="utf-8", errors="replace")
        self._check_dictionary_content(filepath, content)

    def _check_dictionary_content(self, path: Path, content: str):
        """Check .dico dictionary entry format"""
        for line_no, line in enumerate(content.split("\n"), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            # Dictionary format: module.component libModule parentClass
            parts = line.split()
            if len(parts) < 3:
                self._error("dictionary", str(path), line_no,
                           f"Malformed dictionary entry: '{line}'",
                           "Format: MyModule.MyCommand libMyModule CATExtension")

    # ─── Shared checks ──────────────────────────────────────────

    def _check_includes(self, path: Path, content: str):
        """Check #include directives against known CAA headers.

        Two-layer validation:
          1. header_map (authoritative — 5500+ real headers from CATIA
             installation). If the header is not in header_map, it does
             NOT exist in the installed CATIA → error.
          2. api_registry (knowledge-driven whitelist) — for headers that
             exist in header_map, no further check needed. For headers
             NOT in header_map, check if they're in the knowledge
             whitelist as a fallback.

        An include is suspect only when ALL of these hold:
          - it names a CAA-like identifier (CAT-prefixed)
          - it is not found in header_map (authoritative check)
          - it is not in the knowledge whitelist (fallback check)
          - it is not a local project header
        """
        try:
            from api_registry import get_registry
            registry = get_registry()
        except ImportError:
            registry = None

        _hm = self._load_header_map()

        includes = re.findall(r'#include\s+[<"]([^>"]+)[>"]', content)
        own_stem = path.stem.lstrip("I")  # MyCmd.cpp / IMyCmd.h → MyCmd
        for inc in includes:
            basename = Path(inc).stem
            # Standard library and system headers are always OK
            if inc.startswith(("std", "cstd", "string", "vector", "map", "iostream")):
                continue
            # Local project headers (own class, same-module) are OK
            if basename == path.stem or basename == own_stem or basename == f"I{own_stem}":
                continue
            # Only police CAA-like headers; user custom headers pass
            if registry and not registry.is_caa_like(basename):
                continue
            if registry is None:
                # Without registry, do a basic CAT-prefix check
                if not basename.startswith("CAT"):
                    continue

            # Layer 1: header_map (authoritative — real headers from CATIA install)
            if _hm is not None:
                if _hm.lookup(basename) is not None:
                    continue  # header exists in CATIA installation
                # Not in header_map → fabricated or typo
                suggestions = self._hm_suggest(_hm, basename)
                hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else \
                       " This header does not exist in the CATIA installation."
                self._error("include", str(path), 0,
                            f"Fabricated CAA header '{inc}' (not found in CATIA installation).{hint}",
                            "Check CAADoc for the correct header name, or use the type name "
                            "to find the header (e.g. type CATListValXxx_var → CATLISTV_Xxx.h)")
                continue

            # Layer 2: knowledge whitelist fallback (when header_map unavailable)
            if registry is None:
                continue
            if registry.is_known_header(basename):
                continue
            suggestions = registry.suggest(basename)
            hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else \
                   " Check CAADoc — this API may not exist."
            self._warn("include", str(path), 0,
                       f"Unknown CAA header '{inc}' (not in knowledge whitelist).{hint}",
                       "Verify the API name against capabilities/*.md or CAADoc")

    @staticmethod
    def _hm_suggest(hm, basename: str, n: int = 3) -> list:
        """Find closest real headers from header_map for a suspect name."""
        from difflib import get_close_matches
        return get_close_matches(basename, sorted(hm._map.keys()), n=n, cutoff=0.70)

    def _load_header_map(self):
        """Header map via the shared retrieval layer (once per process)."""
        if hasattr(self, "_hm_cache"):
            return self._hm_cache
        try:
            from retrieval import get_retrieval
            self._hm_cache = get_retrieval(self._skill_root).header_map \
                if self._skill_root else None
        except Exception:
            self._hm_cache = None
        return self._hm_cache

    # CAA classes that exist but have no dedicated header of the same name
    # (macros, template aliases, or nested classes). Verified against B28:
    # CATBaseUnknown.h and CATEventSubscriber.h both exist (System framework),
    # so they are NOT whitelisted — header_map validates them directly.
    _BASE_CLASS_WHITELIST: set = set()

    def _check_base_classes(self, path: Path, content: str):
        """Check CAT-prefixed base classes in class declarations against header_map.

        Fabricated base classes (e.g. CATDlgStandaloneCommand) compile-fail
        at first build; catch them statically. Local project classes (no CAT
        prefix) and template parameters are ignored.
        """
        hm = self._load_header_map()
        if hm is None:
            return
        # Match: class Foo : public Bar, private Baz ...
        for m in re.finditer(
            r'class\s+\w+\s*:\s*((?:public|protected|private)\s+CAT\w[\w]*)',
            content,
        ):
            base = m.group(1).split()[-1]  # strip access specifier
            if base in self._BASE_CLASS_WHITELIST:
                continue
            if hm.lookup(base) is not None:
                continue  # base class header exists → class is real
            suggestions = self._hm_suggest(hm, base)
            hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else \
                   " This class does not exist in the CATIA installation."
            self._error("naming", str(path), 0,
                        f"Fabricated base class '{base}' (no such header in CATIA).{hint}",
                        "Dialog commands inherit CATStateCommand + compose CATDlgDialog; "
                        "dialogs inherit CATDlgDialog/CATDlgDocument")

    def _load_method_index(self):
        """Method index via the shared retrieval layer (once per process)."""
        if hasattr(self, "_mi_cache"):
            return self._mi_cache
        try:
            from retrieval import get_retrieval
            self._mi_cache = get_retrieval(self._skill_root).method_index \
                if self._skill_root else None
            if self._mi_cache is not None and self._mi_cache.type_count == 0:
                self._mi_cache = None  # cache not built yet — skip silently
        except Exception:
            self._mi_cache = None
        return self._mi_cache

    # Variable declaration:  CATIContainer_var spCont;  /  CATIContainer *pCont;
    # (also matches function parameters and for-loop init, same-file scope)
    _VAR_DECL_RE = re.compile(
        r'\b(CAT[A-Za-z0-9_]*?)(?:_var)?\s*[\*&]?\s*([a-zA-Z_]\w*)\s*[,;=)]'
    )
    # Method call on a variable:  spCont->GetAllChildren(  /  spCont.ListMembersHere(
    # The receiver and the '(' must share a line: '\s*' between them used to
    # span newlines, so a comment ending in 'here.' followed by a statement
    # was read as the member access 'here->LogDiag('.
    #
    # A negative lookbehind rejects a receiver that is itself the tail of a
    # member chain: in 'rec.instName.empty()' the real receiver is the
    # std::string member rec.instName, but the pattern reported 'instName'
    # and then judged std::string's empty() against whatever unrelated
    # declaration the bare name 'instName' happened to have elsewhere in the
    # file (a CATUnicodeString local). Same for 'ioIdx.name.insert(mb)'.
    _CALL_RE = re.compile(
        r'(?<![.\w])\b(\w+)[ \t]*(?:->|\.)[ \t]*(\w+)[ \t]*\(')

    # Comments and string literals, blanked out before declaration/call scanning.
    # Replaced by same-length spaces so offsets (and therefore line numbers)
    # stay identical to the original content.
    _NOISE_RE = re.compile(
        r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'',
        re.DOTALL)

    @staticmethod
    def _blank_noise(content: str) -> str:
        """Replace comments and string literals with spaces, preserving offsets."""
        return CodeVerifier._NOISE_RE.sub(
            lambda m: " " * len(m.group(0)), content)

    @staticmethod
    def _brace_blocks(code: str):
        """[(open, close)] for every '{' ... '}' pair, innermost pairs included.

        Preprocessor conditionals inside a class body (#if / #endif) leave the
        brace nesting untouched, so this stays a faithful depth map even though
        it does not understand the directives themselves.
        """
        stack, blocks = [], []
        for i, c in enumerate(code):
            if c == '{':
                stack.append(i)
            elif c == '}' and stack:
                blocks.append((stack.pop(), i))
        blocks.sort()
        return blocks

    @staticmethod
    def _innermost_block(blocks, offset: int):
        """The '{' offset of the innermost block containing `offset`, or None
        when `offset` is at file scope."""
        best = None
        for open_i, close_i in blocks:
            if open_i < offset < close_i:
                if best is None or open_i > best:
                    best = open_i
        return best

    @classmethod
    def _resolve_type(cls, offset: int, candidates, blocks):
        """CAA type of the declaration of one name that is visible at `offset`.

        `candidates` is the sorted [(decl_offset, type)] list for a single
        variable name. A declaration is visible only when it precedes the call
        AND its block encloses the call site: a file-scope declaration is
        visible everywhere after it, a declaration inside a block only within
        that block. Anything else is a different entity that merely shares the
        name — a class member reached through implicit `this`, or a same-named
        local in an unrelated function — and judging the call against it is a
        false positive (CAAPtsCopyPaste.cpp: `name` is a CATUnicodeString
        local in one function and an unordered_set member of the struct whose
        methods use `name.find(...)`).
        """
        call_block = cls._innermost_block(blocks, offset)
        enclosing = {b[0] for b in blocks if b[0] < offset < b[1]}
        for decl_off, cat_type in reversed(candidates):
            if decl_off >= offset:
                continue
            decl_block = cls._innermost_block(blocks, decl_off)
            if decl_block is None or decl_block in enclosing:
                return cat_type
        return None

    def _check_method_calls(self, path: Path, content: str):
        """Check var->Method() calls against the receiver's declared CAA type.

        Catches wrong-receiver fabrications like spCont->GetAllChildren()
        where spCont is CATIContainer_var (GetAllChildren exists only on
        CATIProduct/CATIParmPublisher). Heuristic: type must be declared in
        the same file; unknown types and unknown methods are skipped silently
        (warning only when the receiver type is known AND the method is
        verifiably absent from it and all ancestors).

        A variable name may legitimately be reused for different types in one
        file (two scopes, two loops). The old map kept only the last
        declaration and judged every call against it; here each call is
        resolved against the nearest declaration ABOVE it, so a later
        declaration never invalidates an earlier call.
        """
        mi = self._load_method_index()
        if mi is None:
            return

        code = self._blank_noise(content)

        # 1. Collect declarations with their position: (offset, var, type)
        decls = []
        for m in self._VAR_DECL_RE.finditer(code):
            cat_type, var = m.group(1), m.group(2)
            if mi.has_type(cat_type):
                decls.append((m.start(), var, cat_type))
        if not decls:
            return
        by_var = {}
        for off, var, cat_type in decls:
            by_var.setdefault(var, []).append((off, cat_type))
        for lst in by_var.values():
            lst.sort()

        blocks = self._brace_blocks(code)

        # 2. Check calls on those vars (each type/method pair reported once).
        seen = set()
        for m in self._CALL_RE.finditer(code):
            var, method = m.group(1), m.group(2)
            candidates = by_var.get(var)
            if not candidates:
                continue
            cat_type = self._resolve_type(m.start(), candidates, blocks)
            if cat_type is None:
                continue  # no declaration of this name is visible here
            if (cat_type, method) in seen:
                continue
            seen.add((cat_type, method))
            ok = mi.method_exists(cat_type, method)
            if ok is not False:
                continue  # True → fine; None → unknown type, skip
            owners = mi.owners_of(method)
            sugg = mi.suggest_on(cat_type, method)
            hint = ""
            if sugg:
                hint += f" Did you mean: {', '.join(sugg)}?"
            if owners:
                hint += f" ({method} exists on: {', '.join(owners)})"
            self._warn("include", str(path), 0,
                       f"'{cat_type}' has no method '{method}' (receiver: {var}).{hint}",
                       "Verify against the SDK header — the method may belong to a "
                       "different interface (e.g. GetAllChildren is on CATIProduct/"
                       "CATIParmPublisher, NOT CATIContainer)")

    # ─── Issue recording ────────────────────────────────────────

    def _error(self, category: str, file: str, line: int, msg: str, suggestion: str = ""):
        self.issues.append(CodeIssue("error", category, file, line, msg, suggestion))

    def _warn(self, category: str, file: str, line: int, msg: str, suggestion: str = ""):
        self.issues.append(CodeIssue("warning", category, file, line, msg, suggestion))

    def _info(self, category: str, file: str, line: int, msg: str, suggestion: str = ""):
        self.issues.append(CodeIssue("info", category, file, line, msg, suggestion))

    def _build_result(self, files_checked: int) -> CodeVerifyResult:
        errors = sum(1 for i in self.issues if i.severity == "error")
        warnings = sum(1 for i in self.issues if i.severity == "warning")
        infos = sum(1 for i in self.issues if i.severity == "info")
        return CodeVerifyResult(
            success=errors == 0,
            error_count=errors,
            warning_count=warnings,
            info_count=infos,
            files_checked=files_checked,
            issues=self.issues,
        )


# ─── BuildVerifier (mkmk compile verification, backward compat) ───


class BuildVerifier:
    """
    Verifies generated CAA code via mkmk compilation + static checks.
    Requires CATIA Build Time environment for mkmk verification.
    Static checks work without CATIA.
    """

    def __init__(self, workspace_root: Path):
        self.workspace_root = Path(workspace_root)

    def verify(self) -> dict:
        """Run mkmk compilation check."""
        try:
            from build import incremental_build
            result = incremental_build(self.workspace_root)
            if isinstance(result, dict):
                return {
                    "success": result.get("status") in ("success", "ok"),
                    "error_count": result.get("error_count", 0),
                    "warning_count": result.get("warning_count", 0),
                    "duration": result.get("duration", ""),
                }
            return {"success": True, "error_count": 0, "warning_count": 0}
        except ImportError:
            return {"success": False, "error_count": 0, "message": "Build module not available."}
        except Exception as e:
            return {"success": False, "error_count": 1, "message": str(e)}

    def verify_static(self) -> dict:
        """Run static code checks (no mkmk required)."""
        verifier = CodeVerifier()
        result = verifier.verify_module(self.workspace_root)
        return result.to_dict()
