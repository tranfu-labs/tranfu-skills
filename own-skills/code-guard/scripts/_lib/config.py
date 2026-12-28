"""Shared configuration, domain-pack discovery, and L1 gate registry (Python 3.9+ stdlib only).

DAG invariant: bottom-level library module alongside `_lib/frontmatter.py`.
MUST NOT import `_lib.git_env` at runtime; accepts optional `reader` via duck typing.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Set

from _lib.frontmatter import split_frontmatter

if TYPE_CHECKING:
    from _lib.git_env import RepoReader

SKILL_ROOT = Path(__file__).resolve().parent.parent.parent
PRIMARY_CONFIG_DIR = ".code-guard"
LEGACY_CONFIG_DIR = ".pr-gate"
CONFIG_DIR_NAMES = (PRIMARY_CONFIG_DIR, LEGACY_CONFIG_DIR)

# Single source of truth for well-known ecosystem dependency -> stack tag mappings.
DEP_TO_EXTRA_STACK_TAG: Dict[str, str] = {
    "pinia": "pinia",
    "vuex": "vuex",
    "electron": "electron",
    "graphql": "graphql",
    "@apollo/client": "graphql",
    "urql": "graphql",
    "@urql/vue": "graphql",
    "tailwindcss": "tailwind",
    "@reduxjs/toolkit": "redux",
    "redux": "redux",
    "react-redux": "redux",
    "zustand": "zustand",
    "mobx": "mobx",
    "@tanstack/react-query": "tanstack-query",
    "@tanstack/vue-query": "tanstack-query",
    "@tanstack/svelte-query": "tanstack-query",
    "react-query": "tanstack-query",
    "swr": "swr",
    "antd": "antd",
    "element-plus": "element-plus",
    "storybook": "storybook",
    "@storybook/react": "storybook",
    "@storybook/vue3": "storybook",
    "playwright": "playwright",
    "@playwright/test": "playwright",
    "cypress": "cypress",
    "astro": "astro",
    "solid-js": "solid",
    "preact": "preact",
    "react-router": "react-router",
    "react-router-dom": "react-router",
    "vue-router": "vue-router",
    "@tanstack/react-table": "tanstack-table",
    "express": "node-backend",
    "fastify": "node-backend",
    "koa": "node-backend",
    "hono": "node-backend",
    "@nestjs/core": "node-backend",
    "@prisma/client": "prisma",
    "prisma": "prisma",
    "pg": "postgres",
    "postgres": "postgres",
    "drizzle-orm": "postgres",
    "typeorm": "node-backend",
    "mysql2": "node-backend",
    "ioredis": "redis",
    "redis": "redis",
    "bullmq": "redis",
    "better-sqlite3": "sqlite",
    "sqlite3": "sqlite",
}

# Explicit L1 Gate Registry — single source of truth for severity and blocking contracts.
# Imported by run_pr_gate.py and add_postmortem.py to validate `compiled_to_l1` graduations.
GATE_REGISTRY: Dict[str, Dict[str, object]] = {
    "G1_PR_SCOPE": {"severity": "WARN", "blocking": False, "strict_blocking": False, "category": "scope"},
    "G2_NESTING_DEPTH": {"severity": "WARN", "blocking": False, "strict_blocking": False, "category": "complexity"},
    "G2_LONG_FUNCTION": {"severity": "WARN", "blocking": False, "strict_blocking": False, "category": "complexity"},
    "G2_CONSOLE_LOG": {"severity": "WARN", "blocking": False, "strict_blocking": False, "category": "hygiene"},
    "G3_LAZY_NO_ERROR_BOUNDARY": {"severity": "ERROR", "blocking": True, "strict_blocking": True, "category": "async-resilience"},
    "G3_DYNAMIC_IMPORT_NO_CATCH": {"severity": "ERROR", "blocking": True, "strict_blocking": True, "category": "async-resilience"},
    "G3_SETTIMEOUT_NO_CLEANUP": {"severity": "WARN", "blocking": False, "strict_blocking": False, "category": "async-resilience"},
    "G4_DELETED_IMPORT_SIDE_EFFECT": {"severity": "WARN", "blocking": False, "strict_blocking": True, "category": "side-effects"},
    "G4_DELETED_BARE_IMPORT_SIDE_EFFECT": {"severity": "WARN", "blocking": False, "strict_blocking": True, "category": "side-effects"},
    "G5_REPLACED_ASSET_RESIDUAL": {"severity": "ERROR", "blocking": True, "strict_blocking": True, "category": "build-cache-assets"},
    "G6_LAZY_IMPORT_AFTER_SIDE_EFFECT": {"severity": "ERROR", "blocking": True, "strict_blocking": True, "category": "async-resilience"},
    "G7_I18N_FALLBACK_RACE": {"severity": "WARN", "blocking": False, "strict_blocking": False, "category": "i18n-routing"},
    "G8_REPO_CHECK_FAILED": {"severity": "ERROR", "blocking": True, "strict_blocking": True, "category": "repo-checks"},
    "G8_REPO_CHECK_TIMEOUT": {"severity": "ERROR", "blocking": True, "strict_blocking": True, "category": "repo-checks"},
    "G8_TYPECHECK_FAILED": {"severity": "ERROR", "blocking": True, "strict_blocking": True, "category": "repo-checks"},
    "G8_REPO_CHECKS_NOT_RUN": {"severity": "WARN", "blocking": False, "strict_blocking": True, "category": "ops-status"},
    "G8_TYPECHECK_UNAVAILABLE": {"severity": "WARN", "blocking": False, "strict_blocking": True, "category": "ops-status"},
    "G8_LINT_UNAVAILABLE": {"severity": "WARN", "blocking": False, "strict_blocking": True, "category": "ops-status"},
    "G9_SUPPRESSION_COMMENT": {"severity": "WARN", "blocking": False, "strict_blocking": True, "category": "anti-bypass"},
    "G10_ASYNC_OR_RETURN_PROMISE_EXECUTOR": {"severity": "ERROR", "blocking": True, "strict_blocking": True, "category": "async-resilience"},
    "G11_FLOAT_DECIMAL_SCALING": {"severity": "WARN", "blocking": False, "strict_blocking": True, "category": "precision"},
    "G12_SINGLE_FILE_BLOAT": {"severity": "WARN", "blocking": False, "strict_blocking": False, "category": "scope"},
    "G13_FORBIDDEN_WIRE_METHOD": {"severity": "WARN", "blocking": False, "strict_blocking": False, "category": "protocol-contract"},
    "G14_EXTERNAL_FETCH_NO_REDIRECT": {"severity": "WARN", "blocking": False, "strict_blocking": False, "category": "security"},
    "G15_TEST_SILENT_RETURN_GUARD": {"severity": "WARN", "blocking": False, "strict_blocking": False, "category": "testing"},
}

STRICT_BLOCKING_WARNING_GATES: Set[str] = {
    gate_id
    for gate_id, meta in GATE_REGISTRY.items()
    if (not meta.get("blocking")) and bool(meta.get("strict_blocking")) and meta.get("category") != "ops-status"
}

# Only non-blocking advisory gates may be silenced via `.code-guard/config.json` `gate_allowlist`.
ALLOWLISTABLE_GATE_ALIAS_MAP: Dict[str, str] = {
    "G12": "G12_SINGLE_FILE_BLOAT",
    "G12_SINGLE_FILE_BLOAT": "G12_SINGLE_FILE_BLOAT",
    "G14": "G14_EXTERNAL_FETCH_NO_REDIRECT",
    "G14_EXTERNAL_FETCH_NO_REDIRECT": "G14_EXTERNAL_FETCH_NO_REDIRECT",
    "G15": "G15_TEST_SILENT_RETURN_GUARD",
    "G15_TEST_SILENT_RETURN_GUARD": "G15_TEST_SILENT_RETURN_GUARD",
}

_PUBLIC_FQDN_RE = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_IPV4_LITERAL_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


def _read_json_safe(path: Path) -> Dict[str, object]:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _parse_frontmatter_list(raw: str) -> List[str]:
    inner = raw.strip()
    if inner.startswith("[") and inner.endswith("]"):
        inner = inner[1:-1]
    items: List[str] = []
    for part in inner.split(","):
        tok = part.strip().strip('"').strip("'").strip()
        if tok:
            items.append(tok)
    return items


def _coerce_str_list(val: object, *, lowercase: bool = False) -> List[str]:
    out: List[str] = []
    raw_items: List[str] = []
    if isinstance(val, list):
        for x in val:
            if isinstance(x, str) and x.strip():
                raw_items.append(x.strip())
    elif isinstance(val, str) and val.strip():
        raw_items.extend(_parse_frontmatter_list(val))
    seen: Set[str] = set()
    for item in raw_items:
        norm = item.lower() if lowercase else item
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def _coerce_dict_list(val: object) -> List[Dict[str, object]]:
    out: List[Dict[str, object]] = []
    if isinstance(val, str) and val.strip():
        try:
            parsed = json.loads(val)
            if isinstance(parsed, list):
                val = parsed
            elif isinstance(parsed, dict):
                val = [parsed]
        except json.JSONDecodeError:
            return out
    if not isinstance(val, list):
        return out
    for item in val:
        if isinstance(item, dict):
            out.append(dict(item))
        elif isinstance(item, str) and item.strip().startswith("{"):
            try:
                parsed = json.loads(item)
                if isinstance(parsed, dict):
                    out.append(parsed)
            except json.JSONDecodeError:
                continue
    return out


def _coerce_str_dict(val: object) -> Dict[str, str]:
    if isinstance(val, str) and val.strip().startswith("{"):
        try:
            parsed = json.loads(val)
            if isinstance(parsed, dict):
                val = parsed
        except json.JSONDecodeError:
            return {}
    if not isinstance(val, dict):
        return {}
    out: Dict[str, str] = {}
    for k, v in val.items():
        ks = str(k).strip()
        vs = str(v).strip()
        if ks and vs:
            out[ks] = vs
    return out


def discover_domain_packs(skill_root: Optional[Path] = None) -> List[Dict[str, object]]:
    """Dynamically read domain manifests from references/domains/*.md YAML frontmatter."""
    eff_root = skill_root if skill_root is not None else SKILL_ROOT
    domains_dir = eff_root / "references" / "domains"
    packs: List[Dict[str, object]] = []
    if not domains_dir.is_dir():
        return packs
    for md in sorted(domains_dir.glob("*.md")):
        try:
            text = md.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        meta, _ = split_frontmatter(text)
        if not isinstance(meta, dict):
            continue
        domain_name = str(meta.get("domain") or md.stem).strip().lower()
        domain_aliases = _coerce_str_list(meta.get("domain_aliases"), lowercase=True)
        if domain_name and domain_name not in domain_aliases:
            domain_aliases.insert(0, domain_name)
        detect_deps = _coerce_str_list(meta.get("detect_deps"), lowercase=False)
        detect_keywords = _coerce_str_list(meta.get("detect_keywords"), lowercase=True)
        detect_strong_keywords = _coerce_str_list(meta.get("detect_strong_keywords"), lowercase=True)
        irreversible_calls = _coerce_str_list(meta.get("irreversible_calls"), lowercase=False)
        forbidden_wire_methods = _coerce_dict_list(meta.get("forbidden_wire_methods"))
        probe_allow_methods = _coerce_str_list(meta.get("probe_allow_methods"), lowercase=False)
        allow_http_modes = _coerce_str_list(meta.get("allow_http_modes"), lowercase=True)
        probe_param_guards = _coerce_dict_list(meta.get("probe_param_guards"))
        canonical_probe_urls = _coerce_str_dict(meta.get("canonical_probe_urls"))
        packs.append({
            "domain": domain_name,
            "domain_aliases": domain_aliases,
            "detect_deps": detect_deps,
            "detect_keywords": detect_keywords,
            "detect_strong_keywords": detect_strong_keywords,
            "irreversible_calls": irreversible_calls,
            "forbidden_wire_methods": forbidden_wire_methods,
            "probe_allow_methods": probe_allow_methods,
            "allow_http_modes": allow_http_modes,
            "probe_param_guards": probe_param_guards,
            "canonical_probe_urls": canonical_probe_urls,
            "pack_path": f"references/domains/{md.name}",
        })
    return packs


def is_overlay_dir_path(path: Path) -> bool:
    """Return True if path resides inside a repo-local .code-guard/ or legacy .pr-gate/ directory."""
    try:
        parts = path.resolve().parts
    except OSError:
        parts = path.parts
    return any(d in parts for d in CONFIG_DIR_NAMES)


def _use_reader(reader: Optional["RepoReader"], ref: Optional[str]) -> bool:
    if reader is None:
        return False
    if getattr(reader, "audit_mode", False):
        return True
    return ref is not None and ref != "WORKTREE"


def resolve_repo_postmortem_indices(
    repo: Path,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> List[Path]:
    """Return existing repo-local postmortem index.json paths in merge order (.pr-gate then .code-guard).

    When `reader` is bound to a git ref or `audit_mode=True`, checks existence strictly via `reader.exists()`.
    """
    out: List[Path] = []
    seen: Set[str] = set()
    use_r = _use_reader(reader, ref)
    for dir_name in (LEGACY_CONFIG_DIR, PRIMARY_CONFIG_DIR):
        rel = f"{dir_name}/postmortems/index.json"
        if use_r and reader is not None:
            exists = bool(reader.exists(rel, ref))
        else:
            exists = (repo / rel).is_file()
        if exists:
            cand = repo / dir_name / "postmortems" / "index.json"
            key = rel if use_r else str(cand.resolve())
            if key not in seen:
                seen.add(key)
                out.append(cand)
    return out


def resolve_repo_postmortem_write_index(repo: Path) -> Path:
    """Resolve repo-local postmortem index.json write target."""
    primary_dir = repo / PRIMARY_CONFIG_DIR / "postmortems"
    legacy_dir = repo / LEGACY_CONFIG_DIR / "postmortems"
    if primary_dir.exists():
        return primary_dir / "index.json"
    if legacy_dir.exists():
        return legacy_dir / "index.json"
    return primary_dir / "index.json"


def _iter_pr_gate_configs(
    repo: Path,
    pkg_rel_dirs: Optional[Sequence[str]] = None,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> List[Dict[str, object]]:
    """Load .code-guard/config.json (with .pr-gate/config.json fallback/merge) from repo root and sub-packages.

    When `reader` is provided in git-ref or audit mode, reads strictly through `reader.read_json()` (0 disk leakage).
    """
    target_rels: List[str] = ["."]
    seen_dirs: Set[str] = {"."}
    for rd in pkg_rel_dirs or ():
        clean = str(rd).replace("\\", "/").strip("/")
        if clean and clean != "." and clean not in seen_dirs:
            seen_dirs.add(clean)
            target_rels.append(clean)

    use_r = _use_reader(reader, ref)
    out: List[Dict[str, object]] = []
    for rel_dir in target_rels:
        merged: Dict[str, object] = {}
        for dir_name in (LEGACY_CONFIG_DIR, PRIMARY_CONFIG_DIR):
            rel_cfg = f"{dir_name}/config.json" if rel_dir == "." else f"{rel_dir}/{dir_name}/config.json"
            if use_r and reader is not None:
                data = reader.read_json(rel_cfg, ref)
            else:
                p = repo / rel_cfg
                data = _read_json_safe(p) if p.is_file() else {}
            if isinstance(data, dict) and data:
                merged.update(data)
        if merged:
            out.append(merged)
    return out


iter_gate_configs = _iter_pr_gate_configs


def read_config_extra_stack_tags(
    repo: Path,
    pkg_rel_dirs: Optional[Sequence[str]] = None,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> Set[str]:
    tags: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs, reader=reader, ref=ref):
        for key in ("extra_stack_tags", "stack_tags"):
            val = cfg.get(key)
            raw_items: List[str] = []
            if isinstance(val, list):
                raw_items.extend(str(x) for x in val if isinstance(x, str) and x.strip())
            elif isinstance(val, str) and val.strip():
                raw_items.append(val)
            for item in raw_items:
                for piece in re.split(r"[\s,|/]+", item.strip().lower()):
                    if piece:
                        tags.add(piece)
    return tags


def read_config_irreversible_calls(
    repo: Path,
    pkg_rel_dirs: Optional[Sequence[str]] = None,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> List[str]:
    calls: List[str] = []
    seen: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs, reader=reader, ref=ref):
        extra = cfg.get("irreversible_calls")
        raw_items: List[str] = []
        if isinstance(extra, list):
            raw_items.extend(str(c).strip() for c in extra if isinstance(c, str) and c.strip())
        elif isinstance(extra, str) and extra.strip():
            raw_items.extend(p.strip() for p in re.split(r"[\s,]+", extra.strip()) if p.strip())
        for item in raw_items:
            if item not in seen:
                seen.add(item)
                calls.append(item)
    return calls


def read_config_error_boundary_components(
    repo: Path,
    pkg_rel_dirs: Optional[Sequence[str]] = None,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> List[str]:
    names: List[str] = []
    seen: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs, reader=reader, ref=ref):
        extra = cfg.get("error_boundary_components")
        raw_items: List[str] = []
        if isinstance(extra, list):
            raw_items.extend(str(c).strip() for c in extra if isinstance(c, str) and c.strip())
        elif isinstance(extra, str) and extra.strip():
            raw_items.extend(p.strip() for p in re.split(r"[\s,]+", extra.strip()) if p.strip())
        for item in raw_items:
            if re.match(r"^[A-Za-z_$][\w$.]*$", item) and item not in seen:
                seen.add(item)
                names.append(item)
    return names


def read_config_lazy_helpers(
    repo: Path,
    pkg_rel_dirs: Optional[Sequence[str]] = None,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> List[str]:
    names: List[str] = []
    seen: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs, reader=reader, ref=ref):
        extra = cfg.get("lazy_helpers")
        raw_items: List[str] = []
        if isinstance(extra, list):
            raw_items.extend(str(c).strip() for c in extra if isinstance(c, str) and c.strip())
        elif isinstance(extra, str) and extra.strip():
            raw_items.extend(p.strip() for p in re.split(r"[\s,]+", extra.strip()) if p.strip())
        for item in raw_items:
            if re.match(r"^[A-Za-z_$][\w$]*$", item) and item not in seen:
                seen.add(item)
                names.append(item)
    return names


def read_config_thresholds(
    repo: Path,
    pkg_rel_dirs: Optional[Sequence[str]] = None,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> Dict[str, Optional[int]]:
    """Read soft non-blocking threshold overrides (`max_code_files`, `max_single_file_lines`)."""
    out: Dict[str, Optional[int]] = {"max_code_files": None, "max_single_file_lines": None}
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs, reader=reader, ref=ref):
        for key in ("max_code_files", "max_single_file_lines"):
            raw = cfg.get(key)
            if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
                out[key] = raw
    return out


def read_config_generated_globs(
    repo: Path,
    pkg_rel_dirs: Optional[Sequence[str]] = None,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> List[str]:
    globs: List[str] = []
    seen: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs, reader=reader, ref=ref):
        for item in _coerce_str_list(cfg.get("generated_globs"), lowercase=False):
            if item not in seen:
                seen.add(item)
                globs.append(item)
    return globs


def read_config_forbidden_wire_methods(
    repo: Path,
    pkg_rel_dirs: Optional[Sequence[str]] = None,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> List[Dict[str, str]]:
    rules: List[Dict[str, str]] = []
    seen: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs, reader=reader, ref=ref):
        for item in _coerce_dict_list(cfg.get("forbidden_wire_methods")):
            method = str(item.get("method", "")).strip()
            if method and method not in seen:
                seen.add(method)
                rules.append({
                    "method": method,
                    "replacement": str(item.get("replacement", "")).strip(),
                    "protocol": str(item.get("protocol", "custom")).strip() or "custom",
                })
    return rules


def read_config_first_party_api_hosts(
    repo: Path,
    pkg_rel_dirs: Optional[Sequence[str]] = None,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> List[str]:
    hosts: List[str] = []
    seen: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs, reader=reader, ref=ref):
        for raw in _coerce_str_list(cfg.get("first_party_api_hosts"), lowercase=True):
            h = re.sub(r"^https?://", "", raw).split("/", 1)[0].split(":", 1)[0].strip(".")
            if h and h not in seen:
                seen.add(h)
                hosts.append(h)
    return hosts


def read_config_safe_fetch_helpers(
    repo: Path,
    pkg_rel_dirs: Optional[Sequence[str]] = None,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> List[str]:
    helpers: List[str] = []
    seen: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs, reader=reader, ref=ref):
        for item in _coerce_str_list(cfg.get("safe_fetch_helpers"), lowercase=False):
            if re.match(r"^[A-Za-z_$][\w$.]*$", item) and item not in seen:
                seen.add(item)
                helpers.append(item)
    return helpers


def read_config_gate_allowlist(
    repo: Path,
    pkg_rel_dirs: Optional[Sequence[str]] = None,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> Dict[str, List[str]]:
    """Read repo gate allowlist globs; strictly limited to non-blocking G12/G14/G15."""
    out: Dict[str, List[str]] = {}
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs, reader=reader, ref=ref):
        raw_map = cfg.get("gate_allowlist")
        if not isinstance(raw_map, dict):
            continue
        for raw_gate, raw_globs in raw_map.items():
            canon = ALLOWLISTABLE_GATE_ALIAS_MAP.get(str(raw_gate).strip().upper())
            if not canon:
                continue
            bucket = out.setdefault(canon, [])
            for g in _coerce_str_list(raw_globs, lowercase=False):
                if g not in bucket:
                    bucket.append(g)
    return out


def is_valid_public_fqdn(host: str) -> bool:
    """Validate strict public FQDN for probe_allowed_hosts (rejects IPs, wildcards, localhost/.local/.internal)."""
    h = (host or "").strip().lower().rstrip(".")
    if not h or "*" in h or ":" in h or "/" in h:
        return False
    if _IPV4_LITERAL_RE.match(h):
        return False
    if h == "localhost" or h.endswith((".localhost", ".local", ".internal", ".lan", ".home", ".arpa", ".localdomain")):
        return False
    return bool(_PUBLIC_FQDN_RE.match(h))


def read_config_probe_proxy(
    repo: Path,
    pkg_rel_dirs: Optional[Sequence[str]] = None,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> Dict[str, object]:
    """Read probe network proxy policy, allowed public FQDNs, and HTTP probe modes."""
    mode = "direct"
    allowed_hosts: List[str] = []
    seen_hosts: Set[str] = set()
    http_modes: List[str] = []
    seen_modes: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs, reader=reader, ref=ref):
        raw_mode = str(cfg.get("probe_proxy_mode", "")).strip().lower()
        if raw_mode in ("direct", "system_allowlist"):
            mode = raw_mode
        for h in _coerce_str_list(cfg.get("probe_allowed_hosts"), lowercase=True):
            clean = re.sub(r"^https?://", "", h).split("/", 1)[0].split(":", 1)[0].strip(".")
            if is_valid_public_fqdn(clean) and clean not in seen_hosts:
                seen_hosts.add(clean)
                allowed_hosts.append(clean)
        for hm in _coerce_str_list(cfg.get("allow_http_modes"), lowercase=True):
            if hm in ("head", "get") and hm not in seen_modes:
                seen_modes.add(hm)
                http_modes.append(hm)
    return {
        "probe_proxy_mode": mode,
        "probe_allowed_hosts": allowed_hosts,
        "allow_http_modes": http_modes,
    }


def compute_endpoint_config_sha256(
    config: Optional[Dict[str, Any]] = None,
    env_template_text: str = "",
) -> str:
    """Deterministic SHA-256 over endpoint/proxy config + env template (shared by readonly_probe & run_pr_gate)."""
    cfg = config if isinstance(config, dict) else {}
    relevant: Dict[str, Any] = {
        "first_party_api_hosts": sorted(_coerce_str_list(cfg.get("first_party_api_hosts"), lowercase=True)),
        "probe_proxy_mode": str(cfg.get("probe_proxy_mode", "direct")).strip().lower() or "direct",
        "probe_allowed_hosts": sorted(_coerce_str_list(cfg.get("probe_allowed_hosts"), lowercase=True)),
        "allow_http_modes": sorted(_coerce_str_list(cfg.get("allow_http_modes"), lowercase=True)),
        "forbidden_wire_methods": _coerce_dict_list(cfg.get("forbidden_wire_methods")),
    }
    payload = json.dumps(relevant, sort_keys=True, ensure_ascii=False) + "\n---\n" + (env_template_text or "").strip()
    return hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()


def compute_repo_endpoint_config_sha256(
    repo: Path,
    *,
    reader: Optional["RepoReader"] = None,
    ref: Optional[str] = None,
) -> str:
    """Compute canonical endpoint config hash for `repo` (reads ONLY config.json + safe .env.example/.env.template)."""
    merged_cfg: Dict[str, Any] = {}
    for cfg in _iter_pr_gate_configs(repo, None, reader=reader, ref=ref):
        merged_cfg.update(cfg)
    use_r = _use_reader(reader, ref)
    template_parts: List[str] = []
    for tpl_name in (".env.example", ".env.template", ".env.sample"):
        if use_r and reader is not None:
            txt = reader.read(ref, tpl_name)
        else:
            p = repo / tpl_name
            try:
                txt = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else None
            except OSError:
                txt = None
        if txt:
            template_parts.append(f"[{tpl_name}]\n{txt}")
    return compute_endpoint_config_sha256(merged_cfg, "\n".join(template_parts))
