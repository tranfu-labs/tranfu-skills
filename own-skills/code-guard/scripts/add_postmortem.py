#!/usr/bin/env python3
"""Evolution Flywheel CLI: register, graduate, rebuild index, and audit structured postmortems (Python 3.9+ stdlib only).

Safeguards:
- Unified --repo (alias --repo-root) matching all other code-guard CLI scripts
- Dual-directory compatibility: .code-guard/ primary + legacy .pr-gate/ fallback
- Single-file YAML frontmatter source of truth + deterministic `--rebuild-index` (zero index.json merge conflicts)
- Collision-proof `--id date` (`PM-YYYYMMDD-<slug>` / `REPO-YYYYMMDD-<slug>`) for concurrent team PRs + `--id auto` sequential IDs
- `--sync-frontmatter` idempotent batch sync from existing index.json into cases/*/*.md YAML frontmatter
- Blocks `--scope repo` without `--repo` (or overlay `--index`) with exit 2 (prevents dead entries in global index)
- Eliminates dual-layer global vs repo-local ID collisions by enforcing separate namespaces (`PM-*` vs `REPO-*`)
- Blocks exact ID AND numeric prefix (`PM-NNN` / `REPO-NNN`) collisions unless --force-update on same exact ID
- Cleans up stale `.md` files automatically when `--force-update` moves a case to a different `--domain`
- Cross-layer deduplication gate: rejects exact normalized duplicate or Jaccard >= 0.85 (EN + CJK) against BOTH local overlay and global index during registration AND --audit --repo (exit 2 unless --force)
- Blocks zero-trigger dead active entries (requires --keywords or --diff-patterns for active status, enforced on register/--force-update/--set-status/--audit)
- Validates `--stack-tags` (`^[a-z0-9][a-z0-9-]*$`) and verifies `compiled_to_l1` binds a real defect-blocking `G\\d+_[A-Z0-9_]+` L1 gate ID (rejects non-blocking ops/status codes)
- Preserves optional governance timestamps (`created_at` auto-populated YYYY-MM-DD, optional `last_reviewed_at`)
- Lightweight lifecycle command: `--set-status <case_id> --status active|compiled_to_l1|archived [--l1-check "..."]`
- Comprehensive governance auditor: `--audit` (IDs, prefixes, namespaces, links, orphans, regexes, triggers, cross-layer duplicate one_liners, genuine L1 gate IDs, broad globs, cluster crowding, severity drift)
- Atomic write via temporary file + os.replace()
- Includes --print-template for zero-friction onboarding
"""
from __future__ import annotations

import argparse
from datetime import date
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from _lib.config import (
    DEP_TO_EXTRA_STACK_TAG,
    GATE_REGISTRY,
    SKILL_ROOT,
    discover_domain_packs,
    is_overlay_dir_path,
    read_config_extra_stack_tags,
    resolve_repo_postmortem_indices,
    resolve_repo_postmortem_write_index,
)
from _lib.frontmatter import (
    FRONTMATTER_KEY_ORDER,
    split_frontmatter,
    upsert_frontmatter,
)
from match_postmortems import classify_glob_weight

DEFAULT_INDEX_PATH = SKILL_ROOT / "postmortems" / "index.json"

DOMAINS = ["side-effects", "async-resilience", "i18n-routing", "build-cache-assets", "testing", "state-ui"]
SEVERITIES = ["P0", "P1", "P2"]
SCOPES = ["universal", "stack", "repo"]
STATUSES = ["active", "compiled_to_l1", "archived"]

ID_RE = re.compile(r"^(PM|REPO)-(\d{3,})-([a-z0-9][a-z0-9-]*)$")
DATE_ID_RE = re.compile(r"^(PM|REPO)-(\d{8})-([a-z0-9][a-z0-9-]*)$")
SEQ_ID_RE = re.compile(r"^(PM|REPO)-(\d{3,6})-([a-z0-9][a-z0-9-]*)$")
PREFIX_RE = re.compile(r"^((PM|REPO)-(\d+))(?:-|$)")
STACK_TAG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
L1_SCRIPT_GATE_RE = re.compile(r"run_pr_gate\.py:G\d+_[A-Z0-9_]+")
L1_GATE_ID_RE = re.compile(r"\bG\d+_[A-Z0-9_]+\b")
DOC_SEVERITY_RE = re.compile(r"(?:\*\*Severity\*\*|Severity)\s*:\s*(P[012])\b")
BROAD_DIFF_PAT_WARN_RE = re.compile(
    r"^\^?(?:(?:new file mode|deleted file mode|diff --git)(?:\b|$)|(?:\.\*|\\\+?\.\*)$)",
    re.IGNORECASE,
)

DEDUP_HARD_THRESHOLD = 0.85
DEDUP_WARN_THRESHOLD = 0.65
CLUSTER_CROWD_WARN_THRESHOLD = 4
STALE_REVIEW_DAYS = 180

BUILTIN_STACK_TAGS: Set[str] = {
    "react", "vue", "svelte", "angular", "nextjs", "nuxt",
    "webpack", "vite", "rspack", "rollup", "esbuild",
    "vitest", "jest", "typescript",
    "node-backend", "postgres", "prisma", "redis", "sqlite",
}

# Operational / runner status codes in run_pr_gate.py that are NOT code-defect blocking gates
NON_BLOCKING_L1_STATUS_IDS: Set[str] = {
    "G0_INVALID_REPO",
    "G0_FILE_NOT_FOUND",
    "G8_REPO_CHECKS_NOT_RUN",
    "G8_TYPECHECK_UNAVAILABLE",
    "G8_LINT_UNAVAILABLE",
}
NON_BLOCKING_L1_SUFFIXES: Tuple[str, ...] = ("_NOT_RUN", "_UNAVAILABLE", "_SKIPPED")

CASE_TEMPLATE = """# PM-NNN / REPO-NNN · <Short Descriptive Title>

- **Severity**: P1 | **Domain**: `<domain>` | **Scope**: `<repo|stack|universal>`
- **Trigger**: <What user action, PR refactor, or runtime condition triggered this defect>
- **Root Cause**:
  1. <Primary technical root cause>
- **Fix Pattern**:
  1. <Deterministic fix pattern & invariant to enforce>
- **Automated Gate**: <L1 script gate ID or unit/integration test guarding against regression>
"""


def _atomic_write_text(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_name, str(target))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _slugify(text: str) -> str:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    if not tokens:
        return "postmortem-case"
    return "-".join(tokens[:7])[:64].strip("-") or "postmortem-case"


def _is_valid_compact_date(val: str) -> bool:
    if len(val) != 8 or not val.isdigit():
        return False
    try:
        date(int(val[:4]), int(val[4:6]), int(val[6:8]))
    except ValueError:
        return False
    return True


def _parse_case_id(case_id: str) -> Optional[Dict[str, object]]:
    """Parse sequential (`PM-NNN-slug`) or date-based (`PM-YYYYMMDD-slug[-N]`) case IDs."""
    if not case_id or ".." in case_id or "/" in case_id or "\\" in case_id:
        return None
    m_date = DATE_ID_RE.match(case_id)
    if m_date and _is_valid_compact_date(m_date.group(2)):
        return {
            "kind": "date",
            "ns": m_date.group(1),
            "date_str": m_date.group(2),
            "num": -1,
            "seq_prefix": None,
            "slug": m_date.group(3),
        }
    m_seq = SEQ_ID_RE.match(case_id)
    if m_seq:
        return {
            "kind": "seq",
            "ns": m_seq.group(1),
            "date_str": "",
            "num": int(m_seq.group(2)),
            "seq_prefix": f"{m_seq.group(1)}-{m_seq.group(2)}",
            "slug": m_seq.group(3),
        }
    return None


def _extract_prefix_info(case_id: str) -> Tuple[Optional[str], Optional[str], int]:
    """Return (seq_prefix_or_none, namespace, numeric_id_or_-1).

    Date-based IDs (PM-YYYYMMDD-slug) intentionally return prefix=None, num=-1 so
    multiple same-day team PRs never trigger false sequential prefix collisions or
    skew sequential `--id auto` allocation.
    """
    parsed = _parse_case_id(case_id)
    if parsed is not None:
        return (
            parsed["seq_prefix"],  # type: ignore[return-value]
            str(parsed["ns"]),
            int(parsed["num"]),  # type: ignore[arg-type]
        )
    m = PREFIX_RE.match(case_id)
    if not m:
        return None, None, -1
    digits = m.group(3)
    if len(digits) == 8 and _is_valid_compact_date(digits):
        return None, m.group(2), -1
    return m.group(1), m.group(2), int(digits)


def _is_valid_iso_date(val: str) -> bool:
    if not DATE_RE.match(val):
        return False
    try:
        date.fromisoformat(val)
    except ValueError:
        return False
    return True


def _is_non_blocking_l1_id(gate_id: str) -> bool:
    meta = GATE_REGISTRY.get(gate_id)
    if meta is not None and meta.get("category") == "ops-status":
        return True
    if gate_id in NON_BLOCKING_L1_STATUS_IDS:
        return True
    if gate_id.startswith("G0_"):
        return True
    return gate_id.endswith(NON_BLOCKING_L1_SUFFIXES)


def _discover_known_l1_gates() -> Set[str]:
    """Return strictly [ERROR]-blocking L1 gate IDs directly from run_pr_gate.GATE_REGISTRY."""
    return {
        gate_id
        for gate_id, meta in GATE_REGISTRY.items()
        if meta.get("blocking") is True
        and meta.get("severity") == "ERROR"
        and not _is_non_blocking_l1_id(gate_id)
    }


def _discover_warn_only_l1_gates() -> Set[str]:
    """Return [WARN]-only non-blocking L1 gate IDs directly from run_pr_gate.GATE_REGISTRY."""
    return {
        gate_id
        for gate_id, meta in GATE_REGISTRY.items()
        if not bool(meta.get("blocking"))
        and not _is_non_blocking_l1_id(gate_id)
    }


def _validate_compiled_l1_check(l1_check: str) -> Tuple[bool, str]:
    """Ensure a compiled_to_l1 entry binds at least one real [ERROR]-blocking G<n>_<NAME> L1 gate ID."""
    cleaned = l1_check.strip()
    if not cleaned:
        return False, "l1_check is empty"
    found = L1_GATE_ID_RE.findall(cleaned)
    if not found:
        return (
            False,
            f"l1_check '{cleaned}' does not reference a valid L1 gate ID "
            "(expected G<n>_<NAME>, e.g. 'run_pr_gate.py:G3_LAZY_NO_ERROR_BOUNDARY'); "
            "entries guarded only by unit tests must remain status=active",
        )
    non_blocking = sorted(set(g for g in found if _is_non_blocking_l1_id(g)))
    if non_blocking:
        return (
            False,
            f"l1_check references non-blocking operational status code(s) {non_blocking}; "
            "compiled_to_l1 requires an actual [ERROR]-blocking L1 gate ID (e.g. G3_LAZY_NO_ERROR_BOUNDARY, G8_TYPECHECK_FAILED)",
        )
    warn_only_set = _discover_warn_only_l1_gates()
    warn_only_hits = sorted(set(g for g in found if g in warn_only_set))
    if warn_only_hits:
        return (
            False,
            f"l1_check references non-blocking [WARN]-only gate(s) {warn_only_hits}; "
            "compiled_to_l1 requires an [ERROR]-blocking L1 gate (keep status=active and mark l1_check as 'partial: ... (WARN)')",
        )
    known = _discover_known_l1_gates()
    unknown = sorted(set(g for g in found if g not in known))
    if unknown:
        return (
            False,
            f"l1_check references unregistered L1 gate ID(s) {unknown}; "
            "must match a real [ERROR]-blocking gate defined in run_pr_gate.py",
        )
    return True, ""


def _discover_known_stack_tags(repo_root: str = "") -> Set[str]:
    """Return built-in + ecosystem + domain pack tags + optional repo .pr-gate/config.json extra_stack_tags."""
    known = set(BUILTIN_STACK_TAGS) | set(DEP_TO_EXTRA_STACK_TAG.values())
    for dpack in discover_domain_packs(SKILL_ROOT):
        dom = str(dpack.get("domain", "")).strip().lower()
        if dom:
            known.add(dom)
        for al in dpack.get("domain_aliases", []) or []:
            al_s = str(al).strip().lower()
            if al_s:
                known.add(al_s)
    if repo_root.strip():
        known.update(read_config_extra_stack_tags(Path(repo_root).resolve()))
    return known


def _parse_and_validate_stack_tags(raw_tags: Sequence[str]) -> Tuple[List[str], List[str]]:
    """Parse --stack-tags and validate strict lowercase kebab format ^[a-z0-9][a-z0-9-]*$."""
    valid: List[str] = []
    invalid: List[str] = []
    seen: Set[str] = set()
    for item in raw_tags:
        for piece in re.split(r"[\s,]+", str(item).strip()):
            if not piece:
                continue
            if not STACK_TAG_RE.match(piece):
                invalid.append(piece)
                continue
            if piece not in seen:
                seen.add(piece)
                valid.append(piece)
    return sorted(valid), invalid


def _extract_doc_severity(doc_path: Path) -> Optional[str]:
    """Read the first 15 body lines (after any YAML frontmatter) and extract declared Severity (P0/P1/P2)."""
    try:
        text = doc_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    _, body = split_frontmatter(text)
    for line in body.splitlines()[:15]:
        m = DOC_SEVERITY_RE.search(line)
        if m:
            return m.group(1)
    return None


def _normalize_one_liner(text: str) -> str:
    cleaned = re.sub(r"[\s`\"'.,;:!?()\[\]{}<>/\\|—–\-_]+", " ", text.strip().lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _tokenize_for_similarity(text: str) -> Set[str]:
    """Tokenize both English/ASCII words and CJK character bigrams for zero-dep similarity."""
    tokens: Set[str] = set()
    for tok in re.findall(r"[a-z0-9_]{2,}", text.lower()):
        tokens.add(tok)
    for seg in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(seg) == 1:
            tokens.add(seg)
        else:
            for i in range(len(seg) - 1):
                tokens.add(seg[i:i + 2])
    return tokens


def _jaccard_from_tokens(ta: Set[str], tb: Set[str]) -> float:
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / float(len(ta | tb))


def _jaccard_similarity(a: str, b: str) -> float:
    return _jaccard_from_tokens(_tokenize_for_similarity(a), _tokenize_for_similarity(b))


def _resolve_target_index(scope: str, repo_root: str, index_override: str) -> Path:
    if index_override:
        return Path(index_override).resolve()
    if repo_root and (scope == "repo" or not scope):
        return resolve_repo_postmortem_write_index(Path(repo_root).resolve())
    return DEFAULT_INDEX_PATH


def _is_pr_gate_overlay_path(index_path: Path) -> bool:
    """Return True if index_path targets a repo-local `.code-guard/` or legacy `.pr-gate/` overlay directory."""
    try:
        resolved = index_path.resolve()
        if resolved == DEFAULT_INDEX_PATH.resolve():
            return False
        return is_overlay_dir_path(resolved)
    except OSError:
        return is_overlay_dir_path(index_path)


def _is_repo_overlay(scope: str, repo_root: str, index_path: Path) -> bool:
    if _is_pr_gate_overlay_path(index_path):
        return True
    if scope != "repo":
        return False
    if repo_root:
        return True
    try:
        resolved = index_path.resolve()
        if resolved != DEFAULT_INDEX_PATH.resolve():
            return True
    except OSError:
        pass
    return False


def _load_or_init_index(index_path: Path) -> Dict[str, object]:
    if index_path.is_file():
        data = json.loads(index_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("cases"), list):
            raise ValueError(f"Malformed index.json at {index_path}")
        return data
    return {
        "version": "2.0.0",
        "description": "Project-local postmortem overlay index. Automatically merged by match_postmortems.py.",
        "cases": [],
    }


def _case_sort_key(case: Dict[str, object]) -> Tuple[int, int, int, str]:
    cid = str(case.get("id", ""))
    parsed = _parse_case_id(cid)
    if parsed is not None:
        ns = str(parsed["ns"])
        ns_rank = 0 if ns == "PM" else (1 if ns == "REPO" else 2)
        if parsed["kind"] == "seq":
            return (ns_rank, 0, int(parsed["num"]), cid)  # type: ignore[arg-type]
        return (ns_rank, 1, int(str(parsed["date_str"])), cid)
    _, ns_fb, num_fb = _extract_prefix_info(cid)
    ns_rank = 0 if ns_fb == "PM" else (1 if ns_fb == "REPO" else 2)
    return (ns_rank, 2, num_fb if num_fb >= 0 else 99999999, cid)


def _norm_str_list(val: object) -> List[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if x is not None and str(x).strip()]
    if isinstance(val, str) and val.strip():
        return [val.strip()]
    return []


def _canonical_case_entry(raw: Dict[str, object], doc_rel: str) -> Dict[str, object]:
    """Build a canonical, deterministically-ordered case entry for index.json."""
    entry: Dict[str, object] = {
        "id": str(raw.get("id", "")).strip(),
        "domain": str(raw.get("domain", "")).strip(),
        "severity": str(raw.get("severity", "")).strip(),
    }
    if raw.get("severity_calibrated") is True:
        entry["severity_calibrated"] = True
    entry["scope"] = str(raw.get("scope", "")).strip()
    entry["stack_tags"] = _norm_str_list(raw.get("stack_tags", []))
    entry["status"] = str(raw.get("status", "active")).strip() or "active"
    entry["cluster"] = str(raw.get("cluster", "")).strip()
    entry["one_liner"] = str(raw.get("one_liner", "")).strip()
    entry["file_globs"] = _norm_str_list(raw.get("file_globs", []))
    entry["diff_patterns"] = _norm_str_list(raw.get("diff_patterns", []))
    entry["keywords"] = _norm_str_list(raw.get("keywords", []))
    entry["l1_check"] = str(raw.get("l1_check", "")).strip()
    entry["doc"] = doc_rel.replace("\\", "/")
    created_at = str(raw.get("created_at", "")).strip()
    if created_at:
        entry["created_at"] = created_at
    last_reviewed_at = str(raw.get("last_reviewed_at", "")).strip()
    if last_reviewed_at:
        entry["last_reviewed_at"] = last_reviewed_at
    return entry


def _frontmatter_from_case(case: Dict[str, object]) -> Dict[str, object]:
    """Extract canonical frontmatter dictionary from an index.json case object (omits derived `doc`)."""
    meta: Dict[str, object] = {}
    for key in FRONTMATTER_KEY_ORDER:
        if key not in case:
            continue
        val = case[key]
        if key == "severity_calibrated" and val is not True:
            continue
        if key in ("created_at", "last_reviewed_at") and (val is None or str(val).strip() == ""):
            continue
        meta[key] = val
    return meta


def _sync_case_doc_frontmatter(pm_root: Path, case: Dict[str, object]) -> Optional[bool]:
    """Sync a single case's metadata into its Markdown YAML frontmatter.

    Returns True if updated, False if already identical, None if doc file does not exist.
    """
    doc_rel = str(case.get("doc", "")).strip()
    if not doc_rel:
        return None
    doc_abs = (pm_root / doc_rel).resolve()
    cases_root = (pm_root / "cases").resolve()
    if not str(doc_abs).startswith(str(cases_root) + os.sep) or not doc_abs.is_file():
        return None
    old_text = doc_abs.read_text(encoding="utf-8")
    new_text = upsert_frontmatter(old_text, _frontmatter_from_case(case))
    if new_text == old_text:
        return False
    _atomic_write_text(doc_abs, new_text)
    return True


def run_sync_frontmatter(index_path: Path) -> int:
    """Batch-sync all entries in index.json into their corresponding cases/*/*.md YAML frontmatter."""
    if not index_path.is_file():
        print(f"ERROR: Index not found: {index_path}", file=sys.stderr)
        return 1
    try:
        index = _load_or_init_index(index_path)
    except Exception as exc:
        print(f"ERROR: Failed to load index at {index_path}: {exc}", file=sys.stderr)
        return 1

    pm_root = index_path.parent.resolve()
    cases: List[Dict[str, object]] = list(index.get("cases", []))  # type: ignore[arg-type]
    updated = 0
    unchanged = 0
    missing: List[str] = []
    for c in cases:
        if not isinstance(c, dict):
            continue
        res = _sync_case_doc_frontmatter(pm_root, c)
        if res is True:
            updated += 1
        elif res is False:
            unchanged += 1
        else:
            missing.append(f"{c.get('id', '?')}: {c.get('doc', '<missing>')}")

    if missing:
        print(f"ERROR: Missing case file(s) during --sync-frontmatter: {missing}", file=sys.stderr)
        return 1
    print(f"SYNCED FRONTMATTER: total={len(cases)}, updated={updated}, unchanged={unchanged} | index={index_path}")
    return 0


def run_rebuild_index(index_path: Path) -> int:
    """Rebuild index.json deterministically from YAML frontmatter in cases/<domain>/*.md."""
    pm_root = index_path.parent.resolve()
    cases_root = (pm_root / "cases").resolve()
    if not cases_root.is_dir():
        print(f"ERROR: Cases directory not found: {cases_root}", file=sys.stderr)
        return 1

    header: Dict[str, object] = {}
    if index_path.is_file():
        try:
            existing = json.loads(index_path.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                for top_k in ("version", "description", "severity_policy"):
                    if top_k in existing:
                        header[top_k] = existing[top_k]
        except (OSError, json.JSONDecodeError):
            pass

    if "version" not in header:
        header["version"] = "2.0.0"
    if "description" not in header:
        if is_overlay_dir_path(index_path):
            header["description"] = "Project-local postmortem overlay index. Automatically merged by match_postmortems.py."
        else:
            header["description"] = (
                "Progressive-disclosure postmortem index with orthogonal scope/stack_tags/status/cluster metadata. "
                "Query via scripts/match_postmortems.py; never bulk-load all case docs into context."
            )

    rebuilt: List[Dict[str, object]] = []
    seen_ids: Dict[str, str] = {}
    errors: List[str] = []

    for md in sorted(cases_root.rglob("*.md")):
        if not md.is_file():
            continue
        rel_doc = os.path.relpath(str(md.resolve()), str(pm_root)).replace("\\", "/")
        try:
            text = md.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"{rel_doc}: unreadable ({exc})")
            continue
        fm, _ = split_frontmatter(text)
        if fm is None:
            errors.append(f"{rel_doc}: missing YAML frontmatter (run --sync-frontmatter first or add frontmatter)")
            continue
        cid = str(fm.get("id", "")).strip()
        if not cid:
            errors.append(f"{rel_doc}: frontmatter missing required 'id'")
            continue
        if cid in seen_ids:
            errors.append(f"duplicate id '{cid}' in {seen_ids[cid]} and {rel_doc}")
            continue
        seen_ids[cid] = rel_doc

        if not str(fm.get("domain", "")).strip():
            parts = rel_doc.split("/")
            if len(parts) >= 3 and parts[0] == "cases":
                fm["domain"] = parts[1]

        rebuilt.append(_canonical_case_entry(fm, rel_doc))

    if errors:
        print(f"ERROR: --rebuild-index failed ({len(errors)} issue(s)):", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        return 1

    out_index: Dict[str, object] = dict(header)
    out_index["cases"] = sorted(rebuilt, key=_case_sort_key)
    _atomic_write_text(index_path, json.dumps(out_index, indent=2, ensure_ascii=False) + "\n")
    print(f"REBUILT INDEX: total={len(rebuilt)} cases -> {index_path}")
    return 0


def _compare_frontmatter_with_case(fm: Dict[str, object], case: Dict[str, object]) -> List[str]:
    """Return list of field names where case .md YAML frontmatter drifts from index.json."""
    mismatched: List[str] = []
    list_fields = {"stack_tags", "file_globs", "diff_patterns", "keywords"}
    opt_str_fields = {"created_at", "last_reviewed_at"}
    for key in FRONTMATTER_KEY_ORDER:
        if key == "severity_calibrated":
            fm_b = fm.get(key) is True
            idx_b = case.get(key) is True
            if fm_b != idx_b:
                mismatched.append(key)
        elif key in list_fields:
            if _norm_str_list(fm.get(key, [])) != _norm_str_list(case.get(key, [])):
                mismatched.append(key)
        elif key in opt_str_fields:
            fm_s = str(fm.get(key, "") or "").strip()
            idx_s = str(case.get(key, "") or "").strip()
            if fm_s != idx_s:
                mismatched.append(key)
        else:
            fm_s = str(fm.get(key, "") if fm.get(key) is not None else "").strip()
            idx_s = str(case.get(key, "") if case.get(key) is not None else "").strip()
            if fm_s != idx_s:
                mismatched.append(key)
    return mismatched


def run_set_status(
    case_id: str,
    new_status: str,
    l1_check: str,
    index_path: Path,
    force: bool = False,
    last_reviewed_at: str = "",
) -> int:
    if not new_status:
        print("ERROR: --set-status requires explicit --status active|compiled_to_l1|archived.", file=sys.stderr)
        return 2
    if last_reviewed_at.strip() and not _is_valid_iso_date(last_reviewed_at.strip()):
        print(f"ERROR: Invalid --last-reviewed-at '{last_reviewed_at}' (expected YYYY-MM-DD).", file=sys.stderr)
        return 2
    if not index_path.is_file():
        print(f"ERROR: Index not found: {index_path}", file=sys.stderr)
        return 1
    try:
        index = _load_or_init_index(index_path)
    except Exception as exc:
        print(f"ERROR: Failed to load index at {index_path}: {exc}", file=sys.stderr)
        return 1

    cases: List[Dict[str, object]] = list(index.get("cases", []))  # type: ignore[arg-type]
    target: Optional[Dict[str, object]] = None
    for c in cases:
        if str(c.get("id", "")) == case_id:
            target = c
            break
    if target is None:
        print(f"ERROR: Case ID '{case_id}' not found in {index_path}.", file=sys.stderr)
        return 1

    old_status = str(target.get("status", "active"))
    eff_l1 = l1_check.strip() if l1_check.strip() else str(target.get("l1_check", "")).strip()
    if new_status == "compiled_to_l1":
        valid_l1, reason_l1 = _validate_compiled_l1_check(eff_l1)
        if not valid_l1:
            if not force:
                print(
                    f"ERROR: Cannot graduate '{case_id}' to compiled_to_l1: {reason_l1}. "
                    "Pass --force to override.",
                    file=sys.stderr,
                )
                return 2
            print(f"[WARN] Bypassing compiled_to_l1 gate validation (--force) for '{case_id}': {reason_l1}", file=sys.stderr)
    elif new_status == "active":
        kws = target.get("keywords", [])
        pats = target.get("diff_patterns", [])
        has_kws = isinstance(kws, list) and any(str(k).strip() for k in kws)
        has_pats = isinstance(pats, list) and any(str(p).strip() for p in pats)
        if not has_kws and not has_pats:
            if not force:
                print(
                    f"ERROR: Cannot activate '{case_id}': active postmortems require at least one "
                    "non-empty keyword or diff_pattern. Update triggers first or pass --force.",
                    file=sys.stderr,
                )
                return 2
            print(f"[WARN] Bypassing empty trigger check (--force) for '{case_id}'.", file=sys.stderr)

    target["status"] = new_status
    if l1_check.strip():
        target["l1_check"] = l1_check.strip()
    if last_reviewed_at.strip():
        target["last_reviewed_at"] = last_reviewed_at.strip()

    index["cases"] = sorted(cases, key=_case_sort_key)
    _atomic_write_text(index_path, json.dumps(index, indent=2, ensure_ascii=False) + "\n")
    _sync_case_doc_frontmatter(index_path.parent.resolve(), target)
    print(f"UPDATED {case_id}: status {old_status} -> {new_status} (l1_check='{target.get('l1_check', '')}') in {index_path}")
    return 0


def run_audit(index_path: Path, as_json: bool = False, repo_root: str = "") -> int:
    report: Dict[str, object] = {
        "ok": False,
        "index_path": str(index_path),
        "total_cases": 0,
        "error_count": 0,
        "warning_count": 0,
        "info_count": 0,
        "status_counts": {},
        "active_cluster_counts": {},
        "duplicate_ids": [],
        "duplicate_prefixes": [],
        "invalid_ids": [],
        "namespace_issues": [],
        "broken_links": [],
        "orphan_files": [],
        "invalid_regexes": [],
        "duplicate_one_liners": [],
        "status_l1_issues": [],
        "schema_issues": [],
        "warnings": [],
        "infos": [],
    }

    if not index_path.is_file():
        report["schema_issues"] = [f"Index file not found: {index_path}"]
        report["error_count"] = 1
        _print_audit_report(report, as_json)
        return 1

    try:
        data = _load_or_init_index(index_path)
    except Exception as exc:
        report["schema_issues"] = [f"Failed to parse index.json: {exc}"]
        report["error_count"] = 1
        _print_audit_report(report, as_json)
        return 1

    cases: List[Dict[str, object]] = list(data.get("cases", []))  # type: ignore[arg-type]
    resolved_index = index_path.resolve()
    is_global_index = resolved_index == DEFAULT_INDEX_PATH.resolve()
    is_overlay_index = (not is_global_index) and is_overlay_dir_path(resolved_index)
    pm_root = resolved_index.parent
    cases_root = (pm_root / "cases").resolve()

    seen_ids: Set[str] = set()
    seen_prefixes: Dict[str, str] = {}
    referenced_docs: Set[Path] = set()
    status_counts: Dict[str, int] = {}
    active_cluster_counts: Dict[str, int] = {}
    seen_namespaces: Set[str] = set()
    one_liner_records: List[Tuple[str, str, str, Set[str]]] = []
    known_blocking_gates = _discover_known_l1_gates()
    today_date = date.today()

    dup_ids: List[str] = []
    dup_prefixes: List[str] = []
    invalid_ids: List[str] = []
    namespace_issues: List[str] = []
    broken_links: List[str] = []
    invalid_regexes: List[str] = []
    duplicate_one_liners: List[str] = []
    status_l1_issues: List[str] = []
    schema_issues: List[str] = []
    warnings: List[str] = []
    infos: List[str] = []

    for idx_i, c in enumerate(cases):
        if not isinstance(c, dict):
            schema_issues.append(f"Case entry #{idx_i} is not a JSON object")
            continue
        cid = str(c.get("id", "")).strip()
        if not cid:
            schema_issues.append(f"Case entry #{idx_i} missing 'id'")
            continue

        if cid in seen_ids:
            dup_ids.append(cid)
        seen_ids.add(cid)

        if _parse_case_id(cid) is None:
            invalid_ids.append(cid)

        pref, ns, _ = _extract_prefix_info(cid)
        if pref:
            if pref in seen_prefixes and seen_prefixes[pref] != cid:
                dup_prefixes.append(f"{pref}: {seen_prefixes[pref]} vs {cid}")
            else:
                seen_prefixes[pref] = cid
        if ns:
            seen_namespaces.add(ns)

        # Namespace & index location consistency
        scope = str(c.get("scope", "")).strip().lower()
        if is_global_index:
            if ns and ns != "PM":
                namespace_issues.append(f"{cid}: global index only allows PM-* IDs (found '{ns}-')")
            if scope == "repo":
                namespace_issues.append(f"{cid}: scope=repo entry in global index will never match (move to <repo>/.code-guard/postmortems/)")
        elif is_overlay_index:
            if ns and ns != "REPO":
                namespace_issues.append(f"{cid}: repo-local overlay (.code-guard/.pr-gate) only allows REPO-* IDs (found '{ns}-')")
            if scope and scope != "repo":
                namespace_issues.append(
                    f"{cid}: repo-local overlay (.code-guard/.pr-gate) requires scope=repo (found '{scope}')"
                )
        else:
            if ns == "PM" and scope == "repo":
                namespace_issues.append(f"{cid}: PM-* entry cannot have scope=repo (use REPO-* inside <repo>/.code-guard/postmortems/)")

        # Doc link existence, containment, and Severity header alignment
        doc_rel = str(c.get("doc", "")).strip()
        doc_abs: Optional[Path] = None
        if not doc_rel:
            broken_links.append(f"{cid}: missing 'doc' field")
        else:
            cand_abs = (pm_root / doc_rel).resolve()
            if not str(cand_abs).startswith(str(cases_root) + os.sep):
                broken_links.append(f"{cid}: doc escapes cases/ root ({doc_rel})")
            elif not cand_abs.is_file():
                broken_links.append(f"{cid}: missing file {doc_rel}")
            else:
                referenced_docs.add(cand_abs)
                doc_abs = cand_abs

        # Regex compilability & broad diff patterns
        diff_pats = c.get("diff_patterns", [])
        if isinstance(diff_pats, list):
            for pat in diff_pats:
                p_str = str(pat)
                try:
                    re.compile(p_str)
                except re.error as exc:
                    invalid_regexes.append(f"{cid}: /{p_str}/ -> {exc}")
                if BROAD_DIFF_PAT_WARN_RE.match(p_str.strip()):
                    warnings.append(f"{cid}: broad diff_pattern '{p_str}' is downweighted at match time")

        # Status & genuine L1 gate ID consistency
        status = str(c.get("status", "active")).strip().lower()
        status_counts[status] = status_counts.get(status, 0) + 1
        l1_check = str(c.get("l1_check", "")).strip()

        if status not in STATUSES:
            status_l1_issues.append(f"{cid}: invalid status '{status}'")
        elif status == "compiled_to_l1":
            ok_l1, err_l1 = _validate_compiled_l1_check(l1_check)
            if not ok_l1:
                status_l1_issues.append(f"{cid}: status=compiled_to_l1 invalid -> {err_l1}")
        elif status == "active" and L1_SCRIPT_GATE_RE.search(l1_check) and "partial" not in l1_check.lower():
            found_gates = L1_GATE_ID_RE.findall(l1_check)
            if any(g in known_blocking_gates for g in found_gates):
                status_l1_issues.append(
                    f"{cid}: status=active yet l1_check points to deterministic [ERROR]-blocking L1 gate '{l1_check}' "
                    "(graduate via --set-status or mark l1_check as 'partial: ...')"
                )

        # Schema & orthogonality checks
        domain = str(c.get("domain", "")).strip()
        if domain not in DOMAINS:
            schema_issues.append(f"{cid}: invalid domain '{domain}' (expected one of {DOMAINS})")

        severity = str(c.get("severity", "")).strip()
        if severity not in SEVERITIES:
            schema_issues.append(f"{cid}: invalid severity '{severity}' (expected one of {SEVERITIES})")

        if scope not in SCOPES:
            schema_issues.append(f"{cid}: invalid scope '{scope}' (expected one of {SCOPES})")

        stack_tags = c.get("stack_tags", [])
        if not isinstance(stack_tags, list):
            schema_issues.append(f"{cid}: stack_tags must be a JSON array")
        else:
            for st in stack_tags:
                st_str = str(st)
                if not STACK_TAG_RE.match(st_str):
                    schema_issues.append(
                        f"{cid}: invalid stack_tag '{st_str}' (must match ^[a-z0-9][a-z0-9-]*$)"
                    )
            if scope == "universal" and len(stack_tags) > 0:
                schema_issues.append(f"{cid}: scope=universal must have empty stack_tags (got {stack_tags})")
            elif scope == "stack" and len(stack_tags) == 0:
                schema_issues.append(f"{cid}: scope=stack requires non-empty stack_tags")

        # Track active triggers, active clusters & broad file_globs (only for active cases to focus on live debt)
        kws = c.get("keywords", [])
        if kws is not None and not isinstance(kws, list):
            schema_issues.append(f"{cid}: keywords must be a JSON array")
        if diff_pats is not None and not isinstance(diff_pats, list):
            schema_issues.append(f"{cid}: diff_patterns must be a JSON array")

        cluster = str(c.get("cluster", "")).strip().lower()
        if status == "active":
            has_kws = isinstance(kws, list) and any(str(k).strip() for k in kws)
            has_pats = isinstance(diff_pats, list) and any(str(p).strip() for p in diff_pats)
            if not has_kws and not has_pats:
                schema_issues.append(
                    f"{cid}: status=active requires non-empty 'keywords' or 'diff_patterns' "
                    "(dead entry cannot be recalled via diff or keyword matching)"
                )
            if cluster:
                active_cluster_counts[cluster] = active_cluster_counts.get(cluster, 0) + 1
            globs = c.get("file_globs", [])
            if isinstance(globs, list):
                broad_globs = [str(g).strip() for g in globs if str(g).strip() and classify_glob_weight(str(g))[1]]
                if broad_globs:
                    warnings.append(
                        f"{cid}: broad file_globs {broad_globs} (downweighted at match time; consider narrowing)"
                    )

        # Optional governance metadata timestamps (YYYY-MM-DD when present) + stale active review advisory (> 180d)
        parsed_dates: Dict[str, date] = {}
        for date_field in ("created_at", "last_reviewed_at"):
            raw_date = c.get(date_field)
            if raw_date is not None and str(raw_date).strip() != "":
                raw_s = str(raw_date).strip() if isinstance(raw_date, str) else ""
                if not isinstance(raw_date, str) or not _is_valid_iso_date(raw_s):
                    schema_issues.append(f"{cid}: invalid {date_field} '{raw_date}' (expected YYYY-MM-DD)")
                else:
                    parsed_dates[date_field] = date.fromisoformat(raw_s)

        if status == "active":
            ref_review_date = parsed_dates.get("last_reviewed_at") or parsed_dates.get("created_at")
            if ref_review_date is not None:
                age_days = (today_date - ref_review_date).days
                if age_days > STALE_REVIEW_DAYS:
                    warnings.append(
                        f"{cid}: active postmortem has not been reviewed for {age_days} days "
                        f"(> {STALE_REVIEW_DAYS}d since {ref_review_date.isoformat()}); review, graduate, or archive"
                    )

        # Frontmatter consistency & Severity alignment between index.json and markdown file
        if doc_abs is not None:
            try:
                doc_text = doc_abs.read_text(encoding="utf-8", errors="replace")
            except OSError:
                doc_text = ""
            doc_fm, _ = split_frontmatter(doc_text)
            if doc_fm is not None:
                drift = _compare_frontmatter_with_case(doc_fm, c)
                if drift:
                    schema_issues.append(
                        f"{cid}: frontmatter drift vs index.json on field(s) {drift} "
                        "(run --rebuild-index or --sync-frontmatter)"
                    )
        if doc_abs is not None and severity in SEVERITIES:
            doc_sev = _extract_doc_severity(doc_abs)
            if doc_sev and doc_sev != severity:
                if c.get("severity_calibrated") is True:
                    infos.append(
                        f"{cid}: calibrated severity index={severity} vs original incident doc={doc_sev} (severity_calibrated=true)"
                    )
                else:
                    warnings.append(
                        f"{cid}: severity drift index={severity} vs doc={doc_sev} "
                        "(align severity or mark 'severity_calibrated': true in index.json)"
                    )

        one_liner = str(c.get("one_liner", "")).strip()
        if not one_liner:
            schema_issues.append(f"{cid}: missing or empty 'one_liner'")
        elif status != "archived":
            one_liner_records.append((cid, one_liner, _normalize_one_liner(one_liner), _tokenize_for_similarity(one_liner)))

    # Mixed PM-* and REPO-* namespaces inside a single index file is always an error
    if len(seen_namespaces) > 1:
        namespace_issues.append(
            f"Mixed ID namespaces {sorted(seen_namespaces)} in single index file "
            "(keep PM-* in global index and REPO-* in <repo>/.code-guard/postmortems/index.json)"
        )

    # Pairwise duplicate / near-duplicate one_liner detection (intra-index; skips archived entries)
    for i in range(len(one_liner_records)):
        cid_a, _, norm_a, tok_a = one_liner_records[i]
        for j in range(i + 1, len(one_liner_records)):
            cid_b, _, norm_b, tok_b = one_liner_records[j]
            if cid_a == cid_b:
                continue
            exact_dup = bool(norm_a) and norm_a == norm_b
            sim = 1.0 if exact_dup else _jaccard_from_tokens(tok_a, tok_b)
            if exact_dup or sim >= DEDUP_HARD_THRESHOLD:
                tag = "exact duplicate" if exact_dup else f"Jaccard={sim:.2f} >= {DEDUP_HARD_THRESHOLD:.2f}"
                duplicate_one_liners.append(f"{cid_a} <-> {cid_b} ({tag})")
            elif sim >= DEDUP_WARN_THRESHOLD:
                warnings.append(f"High one_liner similarity ({sim:.2f}): {cid_a} <-> {cid_b}")

    # Cross-layer duplicate detection against global index when auditing a repo-local overlay (skips archived)
    is_repo_audit = is_overlay_index or bool(repo_root.strip())
    if is_repo_audit and not is_global_index and DEFAULT_INDEX_PATH.is_file():
        try:
            global_data = _load_or_init_index(DEFAULT_INDEX_PATH)
            global_records: List[Tuple[str, str, Set[str]]] = []
            for gc in global_data.get("cases", []):  # type: ignore[union-attr]
                if not isinstance(gc, dict):
                    continue
                if str(gc.get("status", "active")).strip().lower() == "archived":
                    continue
                gc_id = str(gc.get("id", "")).strip()
                gc_ol = str(gc.get("one_liner", "")).strip()
                if gc_id and gc_ol:
                    global_records.append((gc_id, _normalize_one_liner(gc_ol), _tokenize_for_similarity(gc_ol)))
            for cid_local, _, norm_local, tok_local in one_liner_records:
                for cid_global, norm_global, tok_global in global_records:
                    exact_dup = bool(norm_local) and norm_local == norm_global
                    sim = 1.0 if exact_dup else _jaccard_from_tokens(tok_local, tok_global)
                    if exact_dup or sim >= DEDUP_HARD_THRESHOLD:
                        tag = "exact duplicate" if exact_dup else f"Jaccard={sim:.2f} >= {DEDUP_HARD_THRESHOLD:.2f}"
                        duplicate_one_liners.append(f"{cid_local} <-> {cid_global} [global index] ({tag})")
                    elif sim >= DEDUP_WARN_THRESHOLD:
                        warnings.append(
                            f"High cross-layer one_liner similarity ({sim:.2f}): {cid_local} <-> {cid_global} [global index]"
                        )
        except Exception as exc:
            warnings.append(f"Cross-layer global index check skipped ({exc})")

    # Active cluster crowding advisory (>= 4 active entries in same root-cause cluster)
    for cl_name, cnt in sorted(active_cluster_counts.items()):
        if cnt >= CLUSTER_CROWD_WARN_THRESHOLD:
            warnings.append(
                f"Cluster crowding: cluster '{cl_name}' has {cnt} active cases (>= {CLUSTER_CROWD_WARN_THRESHOLD}). "
                "Graduation options (confirm during weekly review / retrospective): "
                "(1) Zero-FP static check -> L1 [ERROR] + compiled_to_l1 (NEVER fake-graduate [WARN]-only gates); "
                "(2) Declarative wire/protocol blacklist -> references/domains/*.md frontmatter; "
                "(3) Cross-function invariant -> distill 1 rule into references/domains/*.md or stacks/*.md (<=60L) & archive redundant cards."
            )

    # Orphan case markdown files
    orphan_files: List[str] = []
    if cases_root.is_dir():
        for md in sorted(cases_root.rglob("*.md")):
            rp = md.resolve()
            if rp not in referenced_docs:
                orphan_files.append(os.path.relpath(str(rp), str(pm_root)).replace("\\", "/"))

    error_buckets = [
        dup_ids,
        dup_prefixes,
        invalid_ids,
        namespace_issues,
        broken_links,
        orphan_files,
        invalid_regexes,
        duplicate_one_liners,
        status_l1_issues,
        schema_issues,
    ]
    total_errors = sum(len(b) for b in error_buckets)

    report["ok"] = total_errors == 0
    report["total_cases"] = len(cases)
    report["error_count"] = total_errors
    report["warning_count"] = len(warnings)
    report["info_count"] = len(infos)
    report["status_counts"] = status_counts
    report["active_cluster_counts"] = {k: v for k, v in sorted(active_cluster_counts.items()) if v >= 2}
    report["duplicate_ids"] = dup_ids
    report["duplicate_prefixes"] = dup_prefixes
    report["invalid_ids"] = invalid_ids
    report["namespace_issues"] = namespace_issues
    report["broken_links"] = broken_links
    report["orphan_files"] = orphan_files
    report["invalid_regexes"] = invalid_regexes
    report["duplicate_one_liners"] = duplicate_one_liners
    report["status_l1_issues"] = status_l1_issues
    report["schema_issues"] = schema_issues
    report["warnings"] = warnings
    report["infos"] = infos

    _print_audit_report(report, as_json)
    return 0 if total_errors == 0 else 1


def _print_audit_report(report: Dict[str, object], as_json: bool) -> None:
    if as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return
    verdict = "PASS" if report["ok"] else "FAIL"
    sc = report.get("status_counts", {})
    sc_str = ", ".join(f"{k}={v}" for k, v in sorted(sc.items())) if isinstance(sc, dict) else ""
    print(
        f"POSTMORTEM AUDIT: {verdict} | total={report['total_cases']} ({sc_str}) | "
        f"errors={report.get('error_count', 0)}, warnings={report.get('warning_count', 0)}, infos={report.get('info_count', 0)} | "
        f"index={report['index_path']}"
    )
    fields = [
        ("duplicate_ids", "Duplicate IDs"),
        ("duplicate_prefixes", "Duplicate Prefixes"),
        ("invalid_ids", "Invalid IDs"),
        ("namespace_issues", "Namespace / Location Issues"),
        ("broken_links", "Broken Doc Links"),
        ("orphan_files", "Orphan Case Files"),
        ("invalid_regexes", "Invalid Diff Regexes"),
        ("duplicate_one_liners", "Duplicate / Near-Duplicate One-Liners"),
        ("status_l1_issues", "Status/L1 Consistency Issues"),
        ("schema_issues", "Schema Issues"),
    ]
    for key, label in fields:
        items = report.get(key, [])
        if isinstance(items, list) and items:
            print(f"  [ERROR] {label} ({len(items)}):")
            for item in items:
                print(f"      - {item}")
    warns = report.get("warnings", [])
    if isinstance(warns, list) and warns:
        print(f"  [WARN] Governance Advisory ({len(warns)}):")
        for w in warns:
            print(f"      - {w}")
    infos = report.get("infos", [])
    if isinstance(infos, list) and infos:
        print(f"  [INFO] Calibrated Notes ({len(infos)}):")
        for info in infos:
            print(f"      - {info}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Register, graduate, or audit structured postmortem case cards.")
    ap.add_argument("--print-template", action="store_true", help="Print standard markdown case card template and exit")
    ap.add_argument("--set-status", default="", metavar="CASE_ID", help="Lightweight lifecycle status update for an existing case ID")
    ap.add_argument("--rebuild-index", action="store_true", help="Rebuild index.json deterministically from YAML frontmatter in cases/*/*.md")
    ap.add_argument("--sync-frontmatter", action="store_true", help="Sync metadata from index.json into cases/*/*.md YAML frontmatter (idempotent)")
    ap.add_argument("--audit", action="store_true", help="Audit index integrity (IDs, prefixes, links, orphans, frontmatter drift, regexes, status/l1_check)")
    ap.add_argument("--json", action="store_true", help="Output JSON (for --audit)")
    ap.add_argument("--id", default="auto", help="Case ID ('auto' -> sequential PM-NNN/REPO-NNN, 'date' -> collision-free PM-YYYYMMDD/REPO-YYYYMMDD, or explicit ID)")
    ap.add_argument("--slug", default="", help="Kebab-case slug used when --id is auto or date (derived from --one-liner if omitted)")
    ap.add_argument("--domain", choices=DOMAINS, help="Postmortem domain")
    ap.add_argument("--severity", choices=SEVERITIES, help="Severity level")
    ap.add_argument("--scope", choices=SCOPES, default="", help="Scope: universal | stack | repo")
    ap.add_argument("--stack-tags", nargs="*", default=[], help="Stack/domain tags (empty for universal; e.g. vue vite)")
    ap.add_argument("--status", choices=STATUSES, default="", help="Lifecycle status (register default: active; required for --set-status)")
    ap.add_argument("--cluster", default="", help="Root-cause cluster ID for Top-K deduplication")
    ap.add_argument("--one-liner", default="", help="Concise 1-sentence lesson")
    ap.add_argument("--file-globs", nargs="*", default=[], help="File glob patterns that trigger recall")
    ap.add_argument("--diff-patterns", nargs="*", default=[], help="Regex patterns on git diff that trigger recall")
    ap.add_argument("--keywords", nargs="*", default=[], help="Keywords that trigger recall")
    ap.add_argument("--l1-check", default="", help="Corresponding L1 gate or test guardrail")
    ap.add_argument("--created-at", default="", help="Optional creation date YYYY-MM-DD (auto-filled with today on new entries)")
    ap.add_argument("--last-reviewed-at", default="", help="Optional last review date YYYY-MM-DD")
    ap.add_argument("--body-file", default="", help="Markdown file with full case card content")
    ap.add_argument("--repo", "--repo-root", dest="repo_root", default="", help="Target repo root for --scope repo overlay (.code-guard/postmortems/, compat .pr-gate/)")
    ap.add_argument("--index", default="", help="Override target index.json path directly")
    ap.add_argument("--force-update", action="store_true", help="Allow updating an existing entry with the exact same --id")
    ap.add_argument("--force", action="store_true", help="Bypass duplicate one_liner block (Jaccard >= 0.85), empty trigger check, or compiled_to_l1 check")
    args = ap.parse_args()

    if args.print_template:
        print(CASE_TEMPLATE)
        return

    if args.scope == "repo" and not args.repo_root.strip():
        idx_override_path = Path(args.index).resolve() if args.index.strip() else None
        is_explicit_overlay_idx = (
            idx_override_path is not None
            and idx_override_path != DEFAULT_INDEX_PATH.resolve()
            and is_overlay_dir_path(idx_override_path)
        )
        if not is_explicit_overlay_idx:
            print(
                "ERROR: --scope repo requires --repo <repo-path> (or --index <repo>/.code-guard/postmortems/index.json) "
                "so repo-private entries are never written as dead items into the global index.\n"
                "Example: python3 add_postmortem.py --scope repo --repo /path/to/repo ...",
                file=sys.stderr,
            )
            sys.exit(2)

    if args.sync_frontmatter:
        idx = _resolve_target_index(args.scope, args.repo_root, args.index)
        sys.exit(run_sync_frontmatter(idx))

    if args.rebuild_index:
        idx = _resolve_target_index(args.scope, args.repo_root, args.index)
        sys.exit(run_rebuild_index(idx))

    if args.audit:
        if args.repo_root.strip() and not args.index.strip():
            repo_indices = resolve_repo_postmortem_indices(Path(args.repo_root).resolve())
            if len(repo_indices) > 1:
                rc_all = 0
                for r_idx in repo_indices:
                    rc_one = run_audit(r_idx, as_json=args.json, repo_root=args.repo_root)
                    if rc_one != 0:
                        rc_all = rc_one
                sys.exit(rc_all)
        idx = _resolve_target_index(args.scope, args.repo_root, args.index)
        sys.exit(run_audit(idx, as_json=args.json, repo_root=args.repo_root))

    if args.set_status:
        idx = _resolve_target_index(args.scope, args.repo_root, args.index)
        sys.exit(
            run_set_status(
                args.set_status.strip(),
                args.status,
                args.l1_check,
                idx,
                force=args.force,
                last_reviewed_at=args.last_reviewed_at,
            )
        )

    reg_status = args.status or "active"

    # Validate required fields for registration
    missing = [
        flag for flag, val in (
            ("--domain", args.domain),
            ("--severity", args.severity),
            ("--one-liner", args.one_liner.strip()),
            ("--body-file", args.body_file.strip()),
        ) if not val
    ]
    if missing:
        print(f"ERROR: Missing required argument(s): {', '.join(missing)}", file=sys.stderr)
        sys.exit(2)

    body_path = Path(args.body_file)
    if not body_path.is_file():
        print(f"ERROR: --body-file not found: {body_path}", file=sys.stderr)
        sys.exit(2)

    cleaned_keywords = [str(k).strip() for k in args.keywords if str(k).strip()]
    cleaned_diff_patterns = [str(p).strip() for p in args.diff_patterns if str(p).strip()]
    cleaned_file_globs = [str(g).strip() for g in args.file_globs if str(g).strip()]

    if args.created_at.strip() and not _is_valid_iso_date(args.created_at.strip()):
        print(f"ERROR: Invalid --created-at '{args.created_at}' (expected YYYY-MM-DD).", file=sys.stderr)
        sys.exit(2)
    if args.last_reviewed_at.strip() and not _is_valid_iso_date(args.last_reviewed_at.strip()):
        print(f"ERROR: Invalid --last-reviewed-at '{args.last_reviewed_at}' (expected YYYY-MM-DD).", file=sys.stderr)
        sys.exit(2)

    if reg_status == "active" and not cleaned_keywords and not cleaned_diff_patterns:
        if not args.force:
            print(
                "ERROR: Active postmortems require at least one --keywords or --diff-patterns trigger "
                "(entries with neither cannot be recalled by match_postmortems.py). "
                "Add --keywords/--diff-patterns, use --status archived/compiled_to_l1, or pass --force to override.",
                file=sys.stderr,
            )
            sys.exit(2)
        print(
            "[WARN] Bypassing empty trigger check (--force): active entry has neither keywords nor diff_patterns.",
            file=sys.stderr,
        )

    # Validate all diff_patterns compile cleanly
    for pat in cleaned_diff_patterns:
        try:
            re.compile(pat)
        except re.error as exc:
            print(f"ERROR: Invalid regex in --diff-patterns '{pat}': {exc}", file=sys.stderr)
            sys.exit(1)
        if BROAD_DIFF_PAT_WARN_RE.match(pat):
            print(f"[WARN] Overly broad diff_pattern '{pat}' will be downweighted at retrieval time.", file=sys.stderr)

    for glob in cleaned_file_globs:
        if classify_glob_weight(glob)[1]:
            print(f"[WARN] Overly broad file_glob '{glob}' will be downweighted at retrieval time.", file=sys.stderr)

    stack_tags, invalid_stack_tags = _parse_and_validate_stack_tags(args.stack_tags)
    if invalid_stack_tags:
        print(
            f"ERROR: Invalid --stack-tags value(s) {invalid_stack_tags}. "
            "Each tag must match ^[a-z0-9][a-z0-9-]*$ (lowercase alphanumeric and hyphens only).",
            file=sys.stderr,
        )
        sys.exit(2)

    known_tags = _discover_known_stack_tags(args.repo_root)
    for tag in stack_tags:
        if tag not in known_tags:
            print(
                f"[INFO] Custom stack tag '{tag}' is not a built-in stack tag. "
                "Ensure it matches a dependency in package.json or register it under "
                "'extra_stack_tags' in <repo>/.code-guard/config.json (or legacy .pr-gate/config.json).",
                file=sys.stderr,
            )

    explicit_index_is_overlay = bool(args.index.strip()) and _is_pr_gate_overlay_path(Path(args.index))
    if explicit_index_is_overlay and args.scope and args.scope != "repo":
        print(
            f"ERROR: Target --index '{Path(args.index).resolve()}' points inside a repo-local overlay (.code-guard/.pr-gate), "
            f"which enforces --scope repo and REPO-* namespace (got --scope {args.scope}). "
            "Use --scope repo (you may still pass --stack-tags for stack filtering) or omit --index for the global index.",
            file=sys.stderr,
        )
        sys.exit(2)

    scope = args.scope
    if not scope:
        if args.repo_root or explicit_index_is_overlay:
            scope = "repo"
        elif stack_tags:
            scope = "stack"
        else:
            scope = "universal"

    if scope == "universal" and stack_tags:
        print(
            f"ERROR: --scope universal must have empty --stack-tags (got {stack_tags}). Use --scope stack or omit --stack-tags.",
            file=sys.stderr,
        )
        sys.exit(1)

    if scope == "stack" and not stack_tags:
        print("ERROR: --scope stack requires at least one --stack-tags value (e.g. --stack-tags vue vite).", file=sys.stderr)
        sys.exit(1)

    if reg_status == "compiled_to_l1":
        valid_l1, reason_l1 = _validate_compiled_l1_check(args.l1_check)
        if not valid_l1:
            if not args.force:
                print(
                    f"ERROR: --status compiled_to_l1 rejected: {reason_l1}. Pass --force to override.",
                    file=sys.stderr,
                )
                sys.exit(2)
            print(f"[WARN] Bypassing compiled_to_l1 gate validation (--force): {reason_l1}", file=sys.stderr)

    index_path = _resolve_target_index(scope, args.repo_root, args.index)
    is_overlay = _is_repo_overlay(scope, args.repo_root, index_path)
    if _is_pr_gate_overlay_path(index_path) and scope != "repo":
        print(
            f"ERROR: Target index '{index_path}' is inside repo-local overlay (.code-guard/.pr-gate) and requires --scope repo (got '{scope}').",
            file=sys.stderr,
        )
        sys.exit(2)
    expected_ns = "REPO" if is_overlay else "PM"

    try:
        index = _load_or_init_index(index_path)
    except Exception as exc:
        print(f"ERROR: Failed to load index at {index_path}: {exc}", file=sys.stderr)
        sys.exit(1)

    existing_cases: List[Dict[str, object]] = list(index.get("cases", []))  # type: ignore[arg-type]

    # Allocate or validate case ID + namespace isolation + numeric prefix collision check
    id_mode = (args.id or "auto").strip()
    if not id_mode or id_mode.lower() in ("auto", "date"):
        if args.slug.strip():
            slug = _slugify(args.slug)
            if slug == "postmortem-case":
                print(
                    "[WARN] --slug contains no ASCII alphanumeric tokens and fell back to 'postmortem-case'; "
                    "recommend passing an English kebab-case slug (e.g. --slug timer-cleanup-leak).",
                    file=sys.stderr,
                )
        else:
            slug = _slugify(args.one_liner)
            if slug == "postmortem-case":
                print(
                    "[WARN] --one-liner contains no ASCII alphanumeric tokens and --slug was omitted, "
                    "falling back to generic 'postmortem-case'; recommend passing --slug <english-slug> for readable IDs.",
                    file=sys.stderr,
                )
        if id_mode.lower() == "date":
            today_compact = date.today().strftime("%Y%m%d")
            base_date_id = f"{expected_ns}-{today_compact}-{slug}"
            existing_id_set = {str(c.get("id", "")) for c in existing_cases}
            cand_id = base_date_id
            suffix_num = 2
            while cand_id in existing_id_set:
                cand_id = f"{base_date_id}-{suffix_num}"
                suffix_num += 1
            case_id = cand_id
        else:
            max_num = 0
            for c in existing_cases:
                _, cns, num = _extract_prefix_info(str(c.get("id", "")))
                if cns == expected_ns and num > max_num:
                    max_num = num
            case_id = f"{expected_ns}-{max_num + 1:03d}-{slug}"
    else:
        case_id = id_mode
        parsed_id = _parse_case_id(case_id)
        if parsed_id is None:
            print(
                f"ERROR: Invalid --id '{case_id}'. Expected '{expected_ns}-NNN-kebab-slug' or '{expected_ns}-YYYYMMDD-kebab-slug' (lowercase alphanumeric & hyphens only).",
                file=sys.stderr,
            )
            sys.exit(1)
        given_ns = str(parsed_id["ns"])
        if is_overlay and given_ns != "REPO":
            print(
                f"ERROR: Repo-local overlay requires 'REPO-*' IDs (got '{case_id}') to avoid colliding with global PM-* IDs. Use --id auto or --id date.",
                file=sys.stderr,
            )
            sys.exit(1)
        if not is_overlay and index_path.resolve() == DEFAULT_INDEX_PATH.resolve() and given_ns != "PM":
            print(
                f"ERROR: Global index requires 'PM-*' IDs (got '{case_id}'). Use --scope repo --repo <repo> for REPO-* IDs.",
                file=sys.stderr,
            )
            sys.exit(1)

    old_doc_rel = ""
    old_entry: Optional[Dict[str, object]] = None
    new_prefix, _, _ = _extract_prefix_info(case_id)
    for c in existing_cases:
        cid = str(c.get("id", ""))
        cpref, _, _ = _extract_prefix_info(cid)
        if cid == case_id:
            if not args.force_update:
                print(
                    f"ERROR: Case ID '{case_id}' already exists in {index_path}. Use --id auto or pass --force-update.",
                    file=sys.stderr,
                )
                sys.exit(1)
            old_doc_rel = str(c.get("doc", "")).strip()
            old_entry = c
        elif new_prefix and cpref == new_prefix:
            print(
                f"ERROR: Numeric prefix collision: '{new_prefix}' is already used by '{cid}'. Use --id auto to allocate the next free number.",
                file=sys.stderr,
            )
            sys.exit(1)

    # Path traversal containment check
    pm_root = index_path.parent.resolve()
    cases_root = (pm_root / "cases").resolve()
    doc_rel = f"cases/{args.domain}/{case_id}.md"
    doc_abs = (pm_root / doc_rel).resolve()
    if not str(doc_abs).startswith(str(cases_root) + os.sep):
        print(f"ERROR: Unsafe target path rejected: {doc_abs}", file=sys.stderr)
        sys.exit(1)

    # Hard deduplication gate (including cross-layer check against global index when writing to repo overlay)
    dedup_sources: List[Tuple[Dict[str, object], str]] = [
        (c, "local overlay" if is_overlay else "target index") for c in existing_cases
    ]
    if is_overlay and DEFAULT_INDEX_PATH.is_file() and index_path.resolve() != DEFAULT_INDEX_PATH.resolve():
        try:
            global_data = _load_or_init_index(DEFAULT_INDEX_PATH)
            for gc in global_data.get("cases", []):  # type: ignore[union-attr]
                if isinstance(gc, dict):
                    dedup_sources.append((gc, "global index"))
        except Exception:
            pass

    cluster = args.cluster.strip().lower()
    norm_new = _normalize_one_liner(args.one_liner)
    new_tokens = _tokenize_for_similarity(args.one_liner)
    if reg_status != "archived":
        for c, source_label in dedup_sources:
            if str(c.get("status", "active")).strip().lower() == "archived":
                continue
            cid = str(c.get("id", ""))
            if cid == case_id:
                continue
            existing_ol = str(c.get("one_liner", ""))
            exact_dup = bool(norm_new) and norm_new == _normalize_one_liner(existing_ol)
            sim = 1.0 if exact_dup else _jaccard_from_tokens(new_tokens, _tokenize_for_similarity(existing_ol))

            if exact_dup or sim >= DEDUP_HARD_THRESHOLD:
                reason = "Exact normalized duplicate" if exact_dup else f"Near-duplicate (Jaccard={sim:.2f} >= {DEDUP_HARD_THRESHOLD:.2f})"
                if not args.force:
                    print(
                        f"ERROR: {reason} one_liner matches existing case '{cid}' ({source_label}): {existing_ol}\n"
                        "Refine the failure mode or update the existing case; pass --force to override.",
                        file=sys.stderr,
                    )
                    sys.exit(2)
                print(f"[WARN] Bypassing duplicate gate (--force) vs '{cid}' ({source_label}, similarity={sim:.2f}).", file=sys.stderr)
            elif sim >= DEDUP_WARN_THRESHOLD:
                print(
                    f"[WARN] High similarity ({sim:.2f}) to existing case '{cid}' ({source_label}): {existing_ol}",
                    file=sys.stderr,
                )

            if cluster and str(c.get("cluster", "")).strip().lower() == cluster:
                print(
                    f"[WARN] Same cluster '{cluster}' already contains '{cid}' ({source_label}). Verify this adds a distinct failure mode.",
                    file=sys.stderr,
                )

    updated_cases = [c for c in existing_cases if str(c.get("id", "")) != case_id]
    new_entry: Dict[str, object] = {
        "id": case_id,
        "domain": args.domain,
        "severity": args.severity,
        "scope": scope,
        "stack_tags": stack_tags,
        "status": reg_status,
        "cluster": cluster,
        "one_liner": args.one_liner.strip(),
        "file_globs": cleaned_file_globs,
        "diff_patterns": cleaned_diff_patterns,
        "keywords": cleaned_keywords,
        "l1_check": args.l1_check.strip(),
        "doc": doc_rel,
    }
    if old_entry is not None and old_entry.get("severity_calibrated") is True:
        new_entry["severity_calibrated"] = True
    eff_created_at = (
        args.created_at.strip()
        or (str(old_entry.get("created_at", "")).strip() if old_entry is not None else "")
        or date.today().isoformat()
    )
    new_entry["created_at"] = eff_created_at
    eff_last_reviewed_at = (
        args.last_reviewed_at.strip()
        or (str(old_entry.get("last_reviewed_at", "")).strip() if old_entry is not None else "")
    )
    if eff_last_reviewed_at:
        new_entry["last_reviewed_at"] = eff_last_reviewed_at

    body_text = body_path.read_text(encoding="utf-8")
    _atomic_write_text(doc_abs, upsert_frontmatter(body_text, _frontmatter_from_case(new_entry)))

    updated_cases.append(new_entry)
    index["version"] = "2.0.0"
    index["cases"] = sorted(updated_cases, key=_case_sort_key)
    _atomic_write_text(index_path, json.dumps(index, indent=2, ensure_ascii=False) + "\n")

    # Clean up stale markdown file if --force-update changed the case's --domain
    if old_doc_rel:
        old_doc_abs = (pm_root / old_doc_rel).resolve()
        if (
            old_doc_abs != doc_abs
            and str(old_doc_abs).startswith(str(cases_root) + os.sep)
            and old_doc_abs.is_file()
        ):
            still_referenced = any(
                (pm_root / str(c.get("doc", "")).strip()).resolve() == old_doc_abs
                for c in updated_cases
                if str(c.get("doc", "")).strip()
            )
            if not still_referenced:
                try:
                    old_doc_abs.unlink()
                    print(f"[INFO] Removed stale case file after domain change: {old_doc_rel}", file=sys.stderr)
                except OSError:
                    pass

    print(f"REGISTERED {case_id} (scope={scope}, status={reg_status}) -> {doc_abs} (total cases: {len(index['cases'])})")


if __name__ == "__main__":
    main()
