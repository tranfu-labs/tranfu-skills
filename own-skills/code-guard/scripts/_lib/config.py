"""Shared configuration, domain-pack discovery, and L1 gate registry (Python 3.9+ stdlib only)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set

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
}

STRICT_BLOCKING_WARNING_GATES: Set[str] = {
    gate_id
    for gate_id, meta in GATE_REGISTRY.items()
    if (not meta.get("blocking")) and bool(meta.get("strict_blocking")) and meta.get("category") != "ops-status"
}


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


def discover_domain_packs(skill_root: Path = SKILL_ROOT) -> List[Dict[str, object]]:
    """Dynamically read domain manifests from references/domains/*.md YAML frontmatter."""
    domains_dir = skill_root / "references" / "domains"
    packs: List[Dict[str, object]] = []
    if not domains_dir.is_dir():
        return packs
    for md in sorted(domains_dir.glob("*.md")):
        try:
            text = md.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not text.startswith("---"):
            continue
        end = text.find("\n---", 3)
        if end == -1:
            continue
        fm = text[3:end]
        domain_name = md.stem.lower()
        domain_aliases: List[str] = [domain_name]
        detect_deps: List[str] = []
        detect_keywords: List[str] = []
        irreversible_calls: List[str] = []
        for line in fm.splitlines():
            line = line.strip()
            if line.startswith("domain:"):
                domain_name = line.split(":", 1)[1].strip().strip('"').strip("'").lower()
                if domain_name not in domain_aliases:
                    domain_aliases.append(domain_name)
            elif line.startswith("domain_aliases:"):
                domain_aliases = [x.lower() for x in _parse_frontmatter_list(line.split(":", 1)[1])]
            elif line.startswith("detect_deps:"):
                detect_deps = _parse_frontmatter_list(line.split(":", 1)[1])
            elif line.startswith("detect_keywords:"):
                detect_keywords = [x.lower() for x in _parse_frontmatter_list(line.split(":", 1)[1])]
            elif line.startswith("irreversible_calls:"):
                irreversible_calls = _parse_frontmatter_list(line.split(":", 1)[1])
        packs.append({
            "domain": domain_name,
            "domain_aliases": domain_aliases,
            "detect_deps": detect_deps,
            "detect_keywords": detect_keywords,
            "irreversible_calls": irreversible_calls,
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


def resolve_repo_postmortem_indices(repo: Path) -> List[Path]:
    """Return existing repo-local postmortem index.json paths in merge order (.pr-gate then .code-guard).

    Loading .pr-gate first and .code-guard second ensures .code-guard overrides on identical case IDs
    while seamlessly merging cases from both directories.
    """
    out: List[Path] = []
    seen: Set[Path] = set()
    for dir_name in (LEGACY_CONFIG_DIR, PRIMARY_CONFIG_DIR):
        cand = repo / dir_name / "postmortems" / "index.json"
        if cand.is_file():
            try:
                rp = cand.resolve()
            except OSError:
                rp = cand
            if rp not in seen:
                seen.add(rp)
                out.append(cand)
    return out


def resolve_repo_postmortem_write_index(repo: Path) -> Path:
    """Resolve repo-local postmortem index.json write target.

    Defaults to <repo>/.code-guard/postmortems/index.json. If the repo already has
    .pr-gate/postmortems/ and does NOT yet have .code-guard/postmortems/, preserves
    continuity by targeting .pr-gate/postmortems/index.json.
    """
    primary_dir = repo / PRIMARY_CONFIG_DIR / "postmortems"
    legacy_dir = repo / LEGACY_CONFIG_DIR / "postmortems"
    if primary_dir.exists():
        return primary_dir / "index.json"
    if legacy_dir.exists():
        return legacy_dir / "index.json"
    return primary_dir / "index.json"


def _iter_pr_gate_configs(repo: Path, pkg_rel_dirs: Optional[Sequence[str]] = None) -> List[Dict[str, object]]:
    """Load .code-guard/config.json (with .pr-gate/config.json fallback/merge) from repo root and sub-packages.

    When both exist in the same directory, .code-guard/config.json overrides keys from .pr-gate/config.json.
    """
    target_dirs: List[Path] = [repo]
    seen_dirs: Set[str] = {"."}
    for rd in pkg_rel_dirs or ():
        clean = str(rd).replace("\\", "/").strip("/")
        if clean and clean != "." and clean not in seen_dirs:
            seen_dirs.add(clean)
            target_dirs.append(repo / clean)
    out: List[Dict[str, object]] = []
    for base_d in target_dirs:
        merged: Dict[str, object] = {}
        for dir_name in (LEGACY_CONFIG_DIR, PRIMARY_CONFIG_DIR):
            p = base_d / dir_name / "config.json"
            if p.is_file():
                data = _read_json_safe(p)
                if data:
                    merged.update(data)
        if merged:
            out.append(merged)
    return out


iter_gate_configs = _iter_pr_gate_configs


def read_config_extra_stack_tags(repo: Path, pkg_rel_dirs: Optional[Sequence[str]] = None) -> Set[str]:
    """Read custom stack tags from repo root and optional sub-package .pr-gate/config.json files."""
    tags: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs):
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


def read_config_irreversible_calls(repo: Path, pkg_rel_dirs: Optional[Sequence[str]] = None) -> List[str]:
    calls: List[str] = []
    seen: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs):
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
) -> List[str]:
    """Read custom ErrorBoundary component names from repo and sub-package .pr-gate/config.json files."""
    names: List[str] = []
    seen: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs):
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
) -> List[str]:
    """Read custom lazy helper wrapper function names from repo and sub-package .pr-gate/config.json files."""
    names: List[str] = []
    seen: Set[str] = set()
    for cfg in _iter_pr_gate_configs(repo, pkg_rel_dirs):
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
