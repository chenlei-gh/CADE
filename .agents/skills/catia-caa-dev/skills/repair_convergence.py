"""
Repair Convergence Helpers (Phase 2: ECRCL + Cost-Aware Stopping)
=================================================================
Pure, deterministic helpers used by ``repair.py`` to:

1. **ECRCL (Error-Cluster Root-Cause Localization)** — group raw MSVC / mkmk /
   static diagnostics into prioritized root-cause clusters so the repair loop
   and AI agents target Tier-0/1 root causes instead of chasing cascading
   downstream symptoms.
2. **Tier-shift annotation** — distinguish a likely genuine regression from a
   deeper compiler error newly unmasked after fixing a header/syntax blocker
   (advisory metadata only; never suppresses Flip-Set regression gating).
3. **Cost-aware stopping** — track wall-clock time budget, mkmk build-call
   budget, frontier oscillation (A -> B -> A), and stagnation across rounds so
   ``RepairLoop`` stops early with an explicit ``stop_reason`` instead of
   burning slow mkmk builds.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple


# ─── Symbol / Tier Classification ─────────────────────────────────

_QUOTED_SYMBOL_RE = re.compile(r"['\"]([^'\"]+\.(?:h|hpp|hxx|m|edu|lib|dll))['\"]", re.IGNORECASE)
_ANY_QUOTED_RE = re.compile(r"['\"]([^'\"]{2,80})['\"]")
_HEADER_EXTS = (".h", ".hpp", ".hxx", ".inl")

# Lower number = more foundational (root cause candidate).
_TIER_0_CODES = frozenset({
    "C1083",  # Cannot open include file
    "C1010",  # Unexpected EOF while looking for precompiled header
    "C1021",  # Invalid preprocessor command
    "syst-ERROR",
    "unwired_link_var",
    "undefined_link_macro",
    "cyclic_link_macro",
    "missing_prereq",
})

_TIER_1_CODES = frozenset({
    "C2504",  # Base class undefined
    "C2653",  # Is not a class or namespace name
    "C2027",  # Use of undefined type
    "C2143",  # Syntax error: missing ...
    "C2146",  # Syntax error: missing ';' before identifier
    "C2061",  # Syntax error: identifier ...
    "C2011",  # Type redefinition
    "C2059",  # Syntax error
    "C2079",  # Uses undefined class/struct
})

_TIER_3_CODES = frozenset({
    "LNK2001",
    "LNK2019",
    "LNK2005",
    "LNK1120",
    "LNK1181",
    "LNK1104",
    "make-ERROR",
    "mkmk-ERROR",
})

_CASCADE_HINT_RE = re.compile(
    r"no such file or directory|cannot find|cannot open",
    re.IGNORECASE,
)


def _norm_path(path: Any) -> str:
    return str(path or "").replace("\\", "/").lower()


def _basename(path: Any) -> str:
    norm = _norm_path(path)
    return norm.rsplit("/", 1)[-1] if "/" in norm else norm


def _is_header_file(path: Any) -> bool:
    return _basename(path).endswith(_HEADER_EXTS)


def extract_diagnostic_symbol(diag: Dict[str, Any]) -> str:
    """Extract the most informative symbol/header token from a diagnostic."""
    explicit = str(diag.get("symbol") or "").strip()
    if explicit:
        return explicit
    msg = str(diag.get("message") or "")
    m = _QUOTED_SYMBOL_RE.search(msg)
    if m:
        return m.group(1)
    m2 = _ANY_QUOTED_RE.search(msg)
    if m2:
        return m2.group(1)
    return ""


def diagnostic_tier(diag: Dict[str, Any]) -> int:
    """Return priority tier (0=config/header root ... 3=link/wrapper fallout)."""
    code = str(diag.get("code") or "").strip()
    kind = str(diag.get("kind") or "").strip()
    msg = str(diag.get("message") or "")

    if kind in _TIER_0_CODES or code in _TIER_0_CODES:
        return 0
    if code == "mkmk-ERROR" and not _CASCADE_HINT_RE.search(msg):
        return 3
    if code in _TIER_1_CODES:
        return 1
    if code in _TIER_3_CODES or code.startswith("LNK"):
        return 3
    return 2


def diagnostic_identity(diag: Dict[str, Any]) -> Tuple[str, str, str, str]:
    """Stable identity tuple matching RepairLoop._diagnostic_signature."""
    return (
        str(diag.get("category", "")),
        str(diag.get("code", "")),
        _norm_path(diag.get("file", "")),
        str(diag.get("message", "")).strip(),
    )


def _module_of(diag: Dict[str, Any]) -> str:
    mod = str(diag.get("module") or "").strip()
    if mod:
        return mod.lower()
    norm = _norm_path(diag.get("file", ""))
    m = re.search(r"(?:^|/)([\w\-]+\.m)(?:/|$)", norm)
    return m.group(1) if m else ""


def _safe_line(diag: Dict[str, Any]) -> int:
    try:
        return int(diag.get("line") or 0)
    except (TypeError, ValueError):
        return 0


def _code_family(code: str) -> str:
    if code.startswith("LNK"):
        return "LNK"
    return code or "GENERIC"


def _attach_symptom(
    cluster: Dict[str, Any],
    diag: Dict[str, Any],
    reason: str,
) -> None:
    cluster["symptoms"].append({
        "code": str(diag.get("code") or ""),
        "file": str(diag.get("file") or ""),
        "line": _safe_line(diag),
        "message": str(diag.get("message") or ""),
        "reason": reason,
    })
    f = str(diag.get("file") or "")
    if f and f not in cluster["affected_files"]:
        cluster["affected_files"].append(f)


# ─── #3 ECRCL: Error-Cluster Root-Cause Localization ──────────────


def cluster_root_causes(diagnostics: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Group diagnostics into ordered root-cause clusters (ECRCL).

    Deterministic clustering order:
      1. Sort all diagnostics by (tier, is_not_header, file, line, code).
      2. Cross-file identical ``(code, symbol)`` collapse (Tier 0/1 with a
         non-empty symbol, e.g. missing ``Foo.h`` across 6 ``.cpp`` files).
      3. Header-to-source propagation: errors in the same module referencing
         the same missing header/symbol attach to the header root cluster.
      4. Same-file cascade suppression: later higher-or-equal-tier errors in
         the same file attach to the file's primary root cluster.
      5. Module compile-to-link suppression: if a module already has a Tier
         0/1/2 compile error, ``LNK*`` / wrapper errors attach to its top
         compile cluster; otherwise ``LNK*`` errors group by ``(module, LNK)``.

    Returns a JSON-serializable dict with ``clusters``, ``root_diagnostics``,
    ``total_diagnostics``, ``cluster_count``, ``suppressed_count``, and
    ``compression_ratio``.
    """
    valid = [d for d in (diagnostics or []) if isinstance(d, dict)]
    if not valid:
        return {
            "clusters": [],
            "root_diagnostics": [],
            "total_diagnostics": 0,
            "cluster_count": 0,
            "suppressed_count": 0,
            "compression_ratio": 0.0,
        }

    indexed: List[Tuple[int, int, str, int, str, int, Dict[str, Any]]] = []
    for orig_idx, d in enumerate(valid):
        tier = diagnostic_tier(d)
        not_hdr = 0 if _is_header_file(d.get("file", "")) else 1
        norm_file = _norm_path(d.get("file", ""))
        line = _safe_line(d)
        code = str(d.get("code") or "")
        indexed.append((tier, not_hdr, norm_file, line, code, orig_idx, d))
    indexed.sort(key=lambda t: (t[0], t[1], t[2], t[3], t[4], t[5]))

    clusters: List[Dict[str, Any]] = []
    by_code_sym: Dict[Tuple[str, str], Dict[str, Any]] = {}
    by_file: Dict[str, Dict[str, Any]] = {}
    by_module_compile: Dict[str, Dict[str, Any]] = {}
    by_module_link: Dict[Tuple[str, str], Dict[str, Any]] = {}
    by_missing_stem: Dict[Tuple[str, str], Dict[str, Any]] = {}

    for tier, _not_hdr, norm_file, _line, code, _orig_idx, d in indexed:
        sym = extract_diagnostic_symbol(d)
        sym_key = sym.lower()
        mod = _module_of(d)
        fam = _code_family(code)

        # Rule 1: Cross-file identical (code, symbol) for Tier 0/1
        if tier in (0, 1) and code and sym_key:
            cs_key = (code, sym_key)
            if cs_key in by_code_sym:
                parent = by_code_sym[cs_key]
                _attach_symptom(parent, d, "same_code_and_symbol")
                if norm_file and norm_file not in by_file:
                    by_file[norm_file] = parent
                continue

        # Rule 2: Header-to-source propagation via missing header stem
        if sym_key and mod and (mod, sym_key) in by_missing_stem:
            parent = by_missing_stem[(mod, sym_key)]
            if tier >= parent["tier"]:
                _attach_symptom(parent, d, "missing_header_propagation")
                if norm_file and norm_file not in by_file:
                    by_file[norm_file] = parent
                continue

        # Rule 3: Module compile-to-link suppression
        if tier == 3 and mod and mod in by_module_compile:
            _attach_symptom(by_module_compile[mod], d, "downstream_of_compile_error")
            continue

        # Rule 4: Linker/wrapper family grouping per module
        if tier == 3:
            lk_key = (mod, fam)
            if lk_key in by_module_link:
                _attach_symptom(by_module_link[lk_key], d, "same_module_link_cluster")
                continue

        # Rule 5: Same-file cascade suppression (only when file already has a
        # strictly foundational or same-tier earlier root; keep distinct
        # Tier-0 errors separate unless caught by Rule 1).
        if norm_file and norm_file in by_file:
            parent = by_file[norm_file]
            if tier > parent["tier"] or (tier == parent["tier"] and tier >= 1):
                _attach_symptom(parent, d, "same_file_cascade")
                continue

        # Otherwise start a new root-cause cluster.
        f_raw = str(d.get("file") or "")
        cluster: Dict[str, Any] = {
            "tier": tier,
            "code": code,
            "symbol": sym,
            "module": mod,
            "root": d,
            "affected_files": [f_raw] if f_raw else [],
            "symptoms": [],
        }
        clusters.append(cluster)

        if tier in (0, 1) and code and sym_key:
            by_code_sym[(code, sym_key)] = cluster
        if tier == 0 and code == "C1083" and sym_key and mod:
            stem = _basename(sym_key)
            by_missing_stem[(mod, stem)] = cluster
            if "." in stem:
                by_missing_stem[(mod, stem.rsplit(".", 1)[0])] = cluster
        if norm_file and norm_file not in by_file:
            by_file[norm_file] = cluster
        if tier < 3 and mod and mod not in by_module_compile:
            by_module_compile[mod] = cluster
        if tier == 3:
            by_module_link[(mod, fam)] = cluster

    # Finalize counts & sort by tier then cluster size descending.
    for c in clusters:
        c["count"] = 1 + len(c["symptoms"])
        c["reason"] = (
            "root_cause"
            if not c["symptoms"]
            else f"root_cause_with_{len(c['symptoms'])}_symptoms"
        )
    clusters.sort(key=lambda c: (c["tier"], -c["count"], _norm_path(c["root"].get("file", ""))))

    root_diagnostics = [c["root"] for c in clusters]
    total = len(valid)
    suppressed = total - len(clusters)
    compression = round(suppressed / total, 3) if total else 0.0

    return {
        "clusters": clusters,
        "root_diagnostics": root_diagnostics,
        "total_diagnostics": total,
        "cluster_count": len(clusters),
        "suppressed_count": suppressed,
        "compression_ratio": compression,
    }


def compact_clusters(report: Dict[str, Any], max_symptoms_per_cluster: int = 3) -> List[Dict[str, Any]]:
    """Return token-compact cluster summaries suitable for RepairResult JSON."""
    out: List[Dict[str, Any]] = []
    for c in report.get("clusters", []):
        root = c.get("root", {})
        symptoms = c.get("symptoms", [])
        item: Dict[str, Any] = {
            "tier": c.get("tier", 2),
            "code": c.get("code", ""),
            "symbol": c.get("symbol", ""),
            "file": str(root.get("file") or ""),
            "line": _safe_line(root),
            "message": str(root.get("message") or ""),
            "count": c.get("count", 1),
            "affected_files": list(c.get("affected_files", [])),
        }
        if symptoms:
            item["sample_symptoms"] = symptoms[:max_symptoms_per_cluster]
            if len(symptoms) > max_symptoms_per_cluster:
                item["more_symptoms"] = len(symptoms) - max_symptoms_per_cluster
        out.append(item)
    return out


def classify_flip_tier_shift(
    fixed: List[Dict[str, Any]],
    introduced: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Annotate whether introduced errors are strictly deeper than fixed ones.

    Fixing a Tier-0 header error (e.g. ``C1083``) frequently *unmasks* a
    pre-existing Tier-2 member/type error in the same body. This advisory
    metadata lets humans and AI tell unmasking apart from a peer/upstream
    regression without disabling the Flip-Set stop gate.
    """
    if not introduced:
        return {"unmasked_downstream": False, "fixed_min_tier": None, "introduced_min_tier": None}
    fixed_tiers = [diagnostic_tier(d) for d in fixed] if fixed else []
    intro_tiers = [diagnostic_tier(d) for d in introduced]
    fixed_min = min(fixed_tiers) if fixed_tiers else None
    intro_min = min(intro_tiers)
    unmasked = fixed_min is not None and intro_min > fixed_min
    return {
        "unmasked_downstream": unmasked,
        "fixed_min_tier": fixed_min,
        "introduced_min_tier": intro_min,
    }


# ─── #4 Cost-Aware Stopping ───────────────────────────────────────


@dataclass
class ConvergenceTracker:
    """Tracks time budget, build-call budget, oscillation, and stagnation."""

    time_budget_s: Optional[float] = 600.0
    max_build_calls: Optional[int] = None
    max_stagnation: int = 2
    start_time: float = field(default_factory=time.monotonic)
    build_calls: int = 0
    stagnation_rounds: int = 0
    stop_reason: Optional[str] = None
    _seen_states: Set[FrozenSet[Tuple[str, str, str, str]]] = field(default_factory=set)
    _best_cluster_count: Optional[int] = None
    _best_total_count: Optional[int] = None
    frontier_history: List[Dict[str, Any]] = field(default_factory=list)

    def elapsed_s(self) -> float:
        return max(0.0, time.monotonic() - self.start_time)

    def seed_initial(self, diagnostics: List[Dict[str, Any]], cluster_count: int) -> None:
        sig = frozenset(diagnostic_identity(d) for d in diagnostics if isinstance(d, dict))
        self._seen_states.add(sig)
        self._best_cluster_count = cluster_count
        self._best_total_count = len(diagnostics)
        self.frontier_history.append({
            "round": 0,
            "total": len(diagnostics),
            "clusters": cluster_count,
            "fixes_applied": 0,
        })

    def record_build_call(self) -> None:
        self.build_calls += 1

    def check_pre_build(self) -> Optional[str]:
        """Return a stop reason before spawning another expensive mkmk build."""
        if self.max_build_calls is not None and self.build_calls >= self.max_build_calls:
            self.stop_reason = "build_budget_exceeded"
            return self.stop_reason
        if self.time_budget_s is not None and self.elapsed_s() >= self.time_budget_s:
            self.stop_reason = "time_budget_exceeded"
            return self.stop_reason
        return None

    def record_round(
        self,
        attempt: int,
        diagnostics: List[Dict[str, Any]],
        cluster_count: int,
        fixes_applied: int,
    ) -> Optional[str]:
        """Record a post-fix verification frontier and return stop_reason if any."""
        sig = frozenset(diagnostic_identity(d) for d in diagnostics if isinstance(d, dict))
        total = len(diagnostics)
        self.frontier_history.append({
            "round": attempt,
            "total": total,
            "clusters": cluster_count,
            "fixes_applied": fixes_applied,
        })

        # Detect oscillation (A -> B -> A) when the state repeats an earlier round
        # AND we actually applied mutations in this round (no-op unchanged rounds
        # are stagnation/no-progress rather than oscillation).
        if fixes_applied > 0 and sig in self._seen_states:
            # First exact repeat when total did not shrink counts as oscillation
            # only if we've seen >= 2 distinct states, else stagnation.
            if len(self._seen_states) >= 2:
                self.stop_reason = "oscillation"
                return self.stop_reason
        self._seen_states.add(sig)

        improved = (
            self._best_cluster_count is None
            or cluster_count < self._best_cluster_count
            or total < (self._best_total_count if self._best_total_count is not None else total + 1)
        )
        if improved:
            self._best_cluster_count = min(
                cluster_count,
                self._best_cluster_count if self._best_cluster_count is not None else cluster_count,
            )
            self._best_total_count = min(
                total,
                self._best_total_count if self._best_total_count is not None else total,
            )
            self.stagnation_rounds = 0
        else:
            self.stagnation_rounds += 1
            if self.max_stagnation > 0 and self.stagnation_rounds >= self.max_stagnation:
                self.stop_reason = "stagnation"
                return self.stop_reason

        if self.time_budget_s is not None and self.elapsed_s() >= self.time_budget_s:
            self.stop_reason = "time_budget_exceeded"
            return self.stop_reason
        return None

    def report(self) -> Dict[str, Any]:
        return {
            "stop_reason": self.stop_reason,
            "elapsed_s": round(self.elapsed_s(), 3),
            "time_budget_s": self.time_budget_s,
            "build_calls": self.build_calls,
            "max_build_calls": self.max_build_calls,
            "max_stagnation": self.max_stagnation,
            "stagnation_rounds": self.stagnation_rounds,
            "frontier_history": list(self.frontier_history),
        }
