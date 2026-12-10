# COPYRIGHT DASSAULT SYSTEMES / CADE 2026
"""Identifier and template helpers shared by the A/B/package generators.

The three generators (``form_feature_developer``, ``tool_object_developer``,
``package_host_generator``) each validated C++ identifiers and escaped string
literals with their own copy of the same rules. The rules are shared here; the
error wording is not, because each generator names its own artefact ("feature
name", "tool name", "package Host ...") and those messages are what a user
reads when a generated project is rejected.

Callers pass a ``label`` so the wording stays theirs.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FRAMEWORK = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.edu)?$")


def read_template(template_dir: Path, template_name: str, label: str) -> str:
    """Read one template from ``template_dir``.

    ``label`` names the generator in the error, e.g. ``"Form feature"``.
    """
    tpl_path = template_dir / template_name
    if not tpl_path.is_file():
        raise FileNotFoundError(f"{label} template not found: {tpl_path}")
    return tpl_path.read_text(encoding="utf-8")


def require_identifier(name: str, label: str) -> str:
    """Return ``name`` when it is a valid C++ identifier, else raise."""
    if not name or not _IDENTIFIER.match(name):
        raise ValueError(f"Invalid {label} '{name}': must be valid C++ identifier.")
    return name


def require_framework_name(name: str) -> str:
    """Return ``name`` with a ``.edu`` suffix, or raise when it is not a
    valid CAA framework identifier."""
    if not name or not _FRAMEWORK.match(name):
        raise ValueError(
            f"Invalid framework name '{name}': must be valid CAA framework identifier (optional .edu suffix)."
        )
    return name if name.endswith(".edu") else f"{name}.edu"


def bare_framework_name(name: str) -> str:
    """Return the framework name without its ``.edu`` suffix.

    The interface dictionary is named after the bare framework: a framework
    ``MyFw.edu`` ships ``MyFw.dico``. CNEXT does not resolve a
    ``MyFw.edu.dico`` under CATDictionaryPath, so a suffixed name silently
    disables every interface record in the file — the DLL builds, the catalog
    compiles, and the feature still shows nothing in the tree.
    """
    return name[:-4] if name.endswith(".edu") else name


def escape_cpp_str(val: Any) -> str:
    """Escape a value for use inside a C++ double-quoted string literal."""
    return str(val).replace("\\", "\\\\").replace('"', '\\"')
