#!/usr/bin/env python3
"""Progressive-disclosure postmortem matcher (Python 3.9+ compatible, stdlib only).

Features:
- Hard stack/scope/status filtering BEFORE scoring (eliminates cross-stack pollution & retired noise)
- Supports dual-layer indices: global index (or --index) + <repo>/.code-guard/postmortems/index.json (compat .pr-gate/)
- Compatible with canonical schema (scope/stack_tags/status/cluster) AND legacy fields (layer/stack/deprecated)
- Content-gated admission: when diff or --keywords is provided, file_globs ONLY boost/rank after content match
- Broad '**' and top-level directory glob downweighting (prevents src/components/**/*.tsx noise flooding & broad-glob padding)
- Zero-dependency continuous corpus IDF weighting (no N=60 step cliff) + diminishing returns
- Two-pass Top-K selection: Pass 1 cluster diversity priority + Pass 2 high-confidence same-cluster backfill
- Relative Top-1 quality cutoff with score cap (never pads Top-K with weak trailing noise, never drops strong multi-topic hits)
- Latency: pure in-memory scoring <10ms at 500+ cases; full CLI incl. Python startup & git diff ~100-140ms
- Worktree-aware & auto-base git diff integration via detect_stack.py (skipped when direct diff/files passed)
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from _lib.config import (
    DEP_TO_EXTRA_STACK_TAG,
    SKILL_ROOT,
    discover_domain_packs,
    read_config_extra_stack_tags,
    read_config_generated_globs,
    resolve_repo_postmortem_indices,
)
from _lib.diff_utils import (
    collect_clean_added_code,
    collect_clean_modified_code,
    detect_ui_micro_edit_files,
    parse_diff_by_file,
)
from _lib.git_env import RepoReader, _strip_dot_slash, collect_diff_context
from detect_stack import detect_repo_stack

DEFAULT_INDEX_PATH = SKILL_ROOT / "postmortems" / "index.json"

INACTIVE_STATUSES = {"compiled_to_l1", "automated_in_l1", "archived", "deprecated", "retired"}
ARCHIVED_STATUSES = {"archived", "deprecated", "retired"}

FRAMEWORK_TAGS = {"react", "vue", "svelte", "angular", "nextjs", "nuxt"}
BUNDLER_TAGS = {"webpack", "vite", "rspack", "rollup", "esbuild"}
TEST_RUNNER_TAGS = {"vitest", "jest"}

# Pure syntax / boilerplate stopwords excluded from standalone keyword scoring.
# Meaningful frontend troubleshooting terms (router, cache, fallback, retry, timeout, batch, 404/503/429)
# are intentionally NOT banned here and are instead weighted smoothly by corpus IDF.
NOISY_GENERIC_WORDS = {
    "the", "and", "for", "with", "from", "that", "this", "not", "use", "using", "when", "into",
    "new", "old", "true", "false", "null", "undefined", "void", "let", "var",
    "test", "tests", "error", "errors", "bug", "fix", "code", "file", "files",
    "data", "page", "pages", "app", "src", "index", "item", "items", "list",
    "type", "types", "interface", "class", "state", "props", "value", "values",
    "check", "async", "await", "import", "export", "const", "return", "function",
    "component", "components", "default", "config", "build", "render", "update",
    "load", "loading", "click", "handler", "200", "500", "v2", "v3", "v4",
}

# Broad directory/recursive globs (including '**' wildcards such as src/components/**, src/pages/**/*.tsx)
BROAD_DIR_GLOB_RE = re.compile(
    r"^(?:"
    r"(?:(?:apps|packages|web|libs)/[^/]+/)?"
    r"(?:src/)?"
    r"(?:components\w*|pages|views|utils|hooks|request|tools|modules|lib|services|store|stores|styles|assets|features|common|shared|test|tests)"
    r"/(?:\*\*?(?:/\*\*?)*)(?:\.[a-z0-9*]+)?"
    r"|(?:src/)?\*\*(?:/\*\*?)*(?:\.[a-z0-9*]+)?"
    r"|src/\*(?:\.[a-z0-9*]+)?"
    r"|\*+(?:\.[a-z0-9*]+)?"
    r")$",
    re.IGNORECASE,
)

# Git metadata header patterns should not earn full code-pattern admission alone
GIT_HEADER_PATTERN_RE = re.compile(
    r"^\^?(?:new file mode|deleted file mode|diff --git|index [0-9a-f]|--- |\+\+\+ |@@ )",
    re.IGNORECASE,
)

# Overly generic single-token diff patterns
TRIVIAL_DIFF_PATTERN_RE = re.compile(
    r"^\^?[+\-\\s.*]*(?:import|export|const|let|var|async|await|return|function|if|else|try|catch)[\\s.*$]*$",
    re.IGNORECASE,
)

SEVERITY_RANK = {"P0": 0, "P1": 1, "P2": 2}

BASE_TAG_ALIASES: Dict[str, Set[str]] = {
    "react": {"react"},
    "reactjs": {"react"},
    "react-vite": {"react", "vite"},
    "react-webpack": {"react", "webpack"},
    "vue": {"vue"},
    "vue3": {"vue"},
    "vue2": {"vue"},
    "vuejs": {"vue"},
    "vue-vite": {"vue", "vite"},
    "next": {"nextjs", "react"},
    "nextjs": {"nextjs", "react"},
    "next.js": {"nextjs", "react"},
    "nuxt": {"nuxt", "vue"},
    "nuxt3": {"nuxt", "vue"},
    "svelte": {"svelte"},
    "sveltekit": {"svelte"},
    "angular": {"angular"},
    "vite": {"vite"},
    "rollup": {"rollup"},
    "webpack": {"webpack"},
    "webpack5": {"webpack"},
    "rspack": {"rspack"},
    "esbuild": {"esbuild"},
    "vitest": {"vitest"},
    "jest": {"jest"},
    "ts": {"typescript"},
    "typescript": {"typescript"},
}

UNIVERSAL_SENTINELS = {"", "universal", "generic", "all", "any", "none", "cross-stack", "common"}

# Precision & recall thresholds
MIN_CONTENT_SCORE = 2.0
MIN_TOTAL_SCORE = 3.2
MIN_FILE_ONLY_SCORE = 1.5
TOP1_RELATIVE_CUTOFF = 0.42
TOP1_CUTOFF_SCORE_CAP = 15.0
BACKFILL_RELATIVE_CUTOFF = 0.42
DIFF_IDF_EXPONENT = 1.15
EXPLICIT_QUERY_IDF_EXPONENT = 0.34
EXPLICIT_QUERY_SMOOTH_FLOOR = 60.0

_GLOB_CACHE: Dict[str, re.Pattern] = {}
_REGEX_CACHE: Dict[str, Optional[re.Pattern]] = {}
_DOMAIN_RULES_CACHE: Optional[Tuple[Set[str], Dict[str, Set[str]], List[Tuple[str, re.Pattern]]]] = None

_COMPOUND_OR_CJK_RE = re.compile(r"[a-z0-9_@][a-z0-9_@./:-]{1,}|[\u4e00-\u9fff]{2,}")
_SUBWORD_SPLIT_RE = re.compile(r"[./:@-]+")
_CAMEL_BOUNDARY_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_NORM_PHRASE_RE = re.compile(r"[\s_-]+")
_PATTERN_ESCAPE_RE = re.compile(r"\\[bBdDsSwW]")
_PATTERN_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{4,}")


def _get_domain_rules() -> Tuple[Set[str], Dict[str, Set[str]], List[Tuple[str, re.Pattern]]]:
    """Load exclusive domain tags, aliases, and keyword detectors from references/domains/*.md."""
    global _DOMAIN_RULES_CACHE
    if _DOMAIN_RULES_CACHE is not None:
        return _DOMAIN_RULES_CACHE
    exclusive_tags: Set[str] = set()
    aliases: Dict[str, Set[str]] = dict(BASE_TAG_ALIASES)
    keyword_detectors: List[Tuple[str, re.Pattern]] = []
    for dpack in discover_domain_packs(SKILL_ROOT):
        dom = str(dpack["domain"]).lower()
        exclusive_tags.add(dom)
        aliases[dom] = {dom}
        for al in dpack.get("domain_aliases", []):
            al_l = str(al).lower()
            if al_l:
                aliases[al_l] = {dom}
                exclusive_tags.add(al_l)
        kws = [str(k).lower() for k in (dpack.get("detect_keywords") or []) if str(k).strip()]
        strong_kws = [str(k).lower() for k in (dpack.get("detect_strong_keywords") or []) if str(k).strip()]
        merged_kws = sorted(set(kws) | set(strong_kws))
        if merged_kws:
            rx = re.compile(r"(?<![a-z0-9_])(?:" + "|".join(re.escape(k) for k in merged_kws) + r")(?![a-z0-9_])")
            keyword_detectors.append((dom, rx))
    _DOMAIN_RULES_CACHE = (exclusive_tags, aliases, keyword_detectors)
    return _DOMAIN_RULES_CACHE


def expand_stack_tags(raw_tags: Iterable[str]) -> Set[str]:
    _, aliases, _ = _get_domain_rules()
    out: Set[str] = set()
    for item in raw_tags:
        if not item:
            continue
        for piece in re.split(r"[\s,|/]+", str(item).strip().lower()):
            if not piece or piece in UNIVERSAL_SENTINELS:
                continue
            if piece in aliases:
                out.update(aliases[piece])
            else:
                out.add(piece)
    if "nextjs" in out:
        out.add("react")
    if "nuxt" in out:
        out.add("vue")
    return out


def glob_to_regex(pattern: str) -> re.Pattern:
    cached = _GLOB_CACHE.get(pattern)
    if cached is not None:
        return cached
    norm = pattern.replace("\\", "/").lstrip("./")
    parts: List[str] = []
    i = 0
    n = len(norm)
    while i < n:
        ch = norm[i]
        if ch == "*":
            if i + 1 < n and norm[i + 1] == "*":
                if i + 2 < n and norm[i + 2] == "/":
                    parts.append("(?:.*/)?")
                    i += 3
                else:
                    parts.append(".*")
                    i += 2
            else:
                # Single '*' NEVER crosses directory separator '/'
                parts.append("[^/]*")
                i += 1
        elif ch == "?":
            parts.append("[^/]")
            i += 1
        else:
            parts.append(re.escape(ch))
            i += 1
    body = "".join(parts)
    if "/" not in norm:
        expr = f"(?:^|/){body}$"
    else:
        expr = f"^{body}$"
    compiled = re.compile(expr, re.IGNORECASE)
    _GLOB_CACHE[pattern] = compiled
    return compiled


def classify_glob_weight(pattern: str) -> Tuple[float, bool]:
    """Classify glob specificity -> (weight, is_broad).

    Broad globs (including '**' recursive directory wildcards like src/components/** or
    src/pages/**/*.tsx) are strongly downweighted and rejected in file-only mode.
    """
    norm = pattern.replace("\\", "/").lstrip("./").strip()
    if not norm:
        return 0.0, True
    if BROAD_DIR_GLOB_RE.match(norm):
        return 0.4, True
    if "**" in norm:
        tail = norm.rsplit("/", 1)[-1]
        # Wildcard-only tail (e.g. **, *, *.tsx, *.test.*) or generic index.* under '**' is broad
        if re.match(r"^(?:\*+(?:\.[a-z0-9*]+)*|index\.[a-z0-9*]+)$", tail, re.IGNORECASE):
            # Keep a tiny bit more weight if rooted in a specialized directory (e.g. src/i18n/**/*.ts)
            parts = [p for p in norm.split("/") if p and p != "**"]
            if len(parts) >= 2 and parts[0].lower() == "src" and not re.match(
                r"^(?:components\w*|pages|views|utils|hooks|request|tools|modules|lib|services|stores?|styles|assets|features|common|shared|tests?)$",
                parts[1],
                re.IGNORECASE,
            ):
                return 0.85, False
            return 0.4, True
        # Named filename filter under '**' (e.g. src/components/**/*ErrorBoundary*)
        return 1.1, False
    return 1.8, False


def compile_diff_regex(pattern: str) -> Optional[re.Pattern]:
    if pattern in _REGEX_CACHE:
        return _REGEX_CACHE[pattern]
    try:
        comp = re.compile(pattern, re.MULTILINE)
    except re.error:
        comp = None
    _REGEX_CACHE[pattern] = comp
    return comp


def _infer_legacy_tags_from_text(text_lower: str) -> Set[str]:
    """Conservative fallback inference ONLY when a case omits both stack_tags and stack."""
    _, _, keyword_detectors = _get_domain_rules()
    tags: Set[str] = set()
    for dom, rx in keyword_detectors:
        if rx.search(text_lower):
            tags.add(dom)
    if re.search(r"\b(?:defineasynccomponent|onunmounted|pinia|vue-router)\b|\.vue\b", text_lower):
        tags.add("vue")
    if re.search(r"\b(?:react\.lazy|useeffect|useref|createroot|chunkerrorboundary|errorboundary)\b", text_lower):
        tags.add("react")
    if re.search(r"\b(?:splitchunks|webpackchunkname|webpack\.config|config-overrides)\b", text_lower):
        tags.add("webpack")
    if re.search(r"\b(?:manualchunks|commonjshelpers|vite\.config|vi\.mock)\b", text_lower):
        tags.add("vite")
    return tags


def normalize_case_meta(case: Dict[str, object], is_local_repo: bool = False) -> Dict[str, object]:
    """Normalize both canonical v2 schema and legacy/synthetic schema variants."""
    _, aliases, _ = _get_domain_rules()
    raw_status = str(case.get("status", "")).strip().lower()
    if case.get("deprecated") is True or case.get("archived") is True:
        status = "archived"
    elif raw_status:
        status = raw_status
    else:
        status = "active"

    raw_scope = str(case.get("scope") or case.get("layer") or "").strip().lower()
    if raw_scope in ("repo", "project", "single-repo", "local", "private"):
        scope = "repo"
    elif raw_scope in ("stack", "framework", "domain"):
        scope = "stack"
    elif raw_scope in ("universal", "generic", "global", "common"):
        scope = "universal"
    else:
        scope = ""

    raw_tags_list: List[str] = []
    has_explicit_stack = ("stack_tags" in case) or ("stack" in case)
    for field in ("stack_tags", "stack"):
        val = case.get(field)
        if isinstance(val, str):
            raw_tags_list.append(val)
        elif isinstance(val, list):
            raw_tags_list.extend(str(x) for x in val if x is not None)
    legacy_tags = case.get("tags")
    if isinstance(legacy_tags, list):
        for t in legacy_tags:
            tl = str(t).strip().lower()
            if tl in aliases:
                raw_tags_list.append(tl)

    stack_tags = expand_stack_tags(raw_tags_list)
    if not has_explicit_stack and not stack_tags:
        blob = " ".join(
            [
                str(case.get("one_liner", "")),
                " ".join(str(k) for k in case.get("keywords", []) if isinstance(k, str)),
                " ".join(str(p) for p in case.get("diff_patterns", []) if isinstance(p, str)),
            ]
        ).lower()
        stack_tags = _infer_legacy_tags_from_text(blob)

    if not scope:
        scope = "stack" if stack_tags else "universal"

    cluster = str(case.get("cluster", "")).strip().lower()
    return {
        "status": status,
        "scope": scope,
        "stack_tags": stack_tags,
        "cluster": cluster,
        "is_local_repo": is_local_repo,
    }


def infer_query_stack(extra_keywords: Sequence[str], files: Sequence[str]) -> Tuple[Set[str], bool]:
    """Infer stack hints from --keywords / --files when no --repo or --stack is given."""
    _, _, keyword_detectors = _get_domain_rules()
    blob = (" ".join(extra_keywords) + " " + " ".join(files)).lower()
    tags: Set[str] = set()
    if re.search(r"\b(?:vue|vue3|pinia|nuxt|defineasynccomponent|onunmounted)\b|\.vue\b", blob):
        tags.add("vue")
    if re.search(r"\b(?:nuxt|nuxt3)\b", blob):
        tags.add("nuxt")
        tags.add("vue")
    if re.search(r"\b(?:svelte|sveltekit)\b|\.svelte\b", blob):
        tags.add("svelte")
    if re.search(r"\b(?:react|jsx|tsx|useeffect|suspense|createroot|react\.lazy|nextjs|next\.js)\b|\.tsx\b|\.jsx\b", blob):
        tags.add("react")
    if re.search(r"\b(?:nextjs|next\.js|next/dynamic)\b", blob):
        tags.add("nextjs")
        tags.add("react")
    if re.search(r"\b(?:vite|vitest|manualchunks|commonjshelpers|vi\.mock)\b", blob):
        tags.add("vite")
    if re.search(r"\brollup\b|rollup\.config", blob):
        tags.add("rollup")
    if re.search(r"\b(?:vitest|vi\.mock)\b", blob):
        tags.add("vitest")
    if re.search(r"\b(?:jest|ts-jest|modulenamemapper)\b", blob):
        tags.add("jest")
    if re.search(r"\b(?:webpack|splitchunks|webpackchunkname|config-overrides)\b", blob):
        tags.add("webpack")
    if re.search(r"\b(?:tsc|tsconfig|typescript)\b|\.ts\b|\.tsx\b", blob):
        tags.add("typescript")
    if re.search(r"\b(?:node-backend|express|fastify|koa|hono|nestjs|prisma|postgres|postgresql|pg|redis|ioredis|bullmq|sqlite|clock_timestamp|nogroup|x-forwarded-for|oauth)\b", blob):
        tags.add("node-backend")
    if re.search(r"\b(?:postgres|postgresql|pg|clock_timestamp|42501|migration)\b", blob):
        tags.add("postgres")
    if re.search(r"\bprisma\b", blob):
        tags.add("prisma")
    if re.search(r"\b(?:redis|ioredis|bullmq|nogroup|xreadgroup)\b", blob):
        tags.add("redis")
    if re.search(r"\b(?:sqlite|better-sqlite3|sqlite3)\b", blob):
        tags.add("sqlite")
    for dom, rx in keyword_detectors:
        if rx.search(blob):
            tags.add(dom)
    return tags, bool(tags)


def _read_config_extra_stack_tags(
    repo: Optional[Path],
    scoped_packages: Optional[Sequence[str]] = None,
    *,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
) -> Set[str]:
    """Load optional custom stack tags from <repo>/.code-guard/config.json (compat .pr-gate/)."""
    if repo is None:
        return set()
    return expand_stack_tags(read_config_extra_stack_tags(repo, scoped_packages, reader=reader, ref=ref))


def _load_repo_extra_stack_tags(
    repo: Path,
    repo_stack: Optional[Dict[str, object]],
    candidate_tags: Optional[Set[str]] = None,
    *,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
) -> Set[str]:
    """Derive repo-scoped custom stack tags from .code-guard/config.json and touched package.json deps."""
    use_r = reader is not None and (reader.audit_mode or (ref is not None and ref != "WORKTREE"))
    scoped_pkgs_raw = repo_stack.get("scoped_packages") if isinstance(repo_stack, dict) else None
    scoped_pkgs: List[str] = [str(x) for x in scoped_pkgs_raw] if isinstance(scoped_pkgs_raw, list) else []
    packages = repo_stack.get("packages") if isinstance(repo_stack, dict) else None
    cfg_pkg_dirs: List[str] = list(scoped_pkgs)
    if not cfg_pkg_dirs and isinstance(packages, list):
        cfg_pkg_dirs = [
            str(p.get("rel_dir", "."))
            for p in packages
            if isinstance(p, dict) and str(p.get("rel_dir", ".")) != "."
        ]
    extra = _read_config_extra_stack_tags(repo, cfg_pkg_dirs or None, reader=reader, ref=ref)

    if not isinstance(packages, list) or not packages:
        return extra

    scoped_deps_lower: Set[str] = set()
    scoped_set = set(scoped_pkgs)
    for pkg in packages:
        if not isinstance(pkg, dict):
            continue
        rel_dir = str(pkg.get("rel_dir", "."))
        if scoped_set and rel_dir not in scoped_set and rel_dir != ".":
            continue
        for dep in pkg.get("deps", []) or []:
            if isinstance(dep, str) and dep.strip():
                scoped_deps_lower.add(dep.strip().lower())

    for dep in scoped_deps_lower:
        mapped = DEP_TO_EXTRA_STACK_TAG.get(dep)
        if mapped:
            extra.add(mapped)

    # Keep rollup strictly independent from vite: activate only when repo explicitly uses rollup
    rollup_cfgs = ("rollup.config.js", "rollup.config.mjs", "rollup.config.cjs", "rollup.config.ts")
    if use_r and reader is not None:
        rollup_rel_dirs = [""] + [d.strip("/") for d in cfg_pkg_dirs if d and d != "."]
        has_rollup_cfg = any(
            reader.exists(f"{rd}/{cfg}" if rd else cfg, ref)
            for rd in rollup_rel_dirs
            for cfg in rollup_cfgs
        )
    else:
        rollup_dirs = [repo] + [repo / d for d in cfg_pkg_dirs if d and d != "."]
        has_rollup_cfg = any((rdir / cfg).is_file() for rdir in rollup_dirs for cfg in rollup_cfgs)
    if "rollup" in scoped_deps_lower or has_rollup_cfg:
        extra.add("rollup")

    if candidate_tags:
        exclusive_domains, _, _ = _get_domain_rules()
        builtin_controlled = FRAMEWORK_TAGS | BUNDLER_TAGS | TEST_RUNNER_TAGS | {"typescript"} | exclusive_domains
        for tag in candidate_tags - builtin_controlled:
            if tag in scoped_deps_lower:
                extra.add(tag)

    return extra


def is_case_eligible(
    meta: Dict[str, object],
    active_stack: Set[str],
    strict_stack: bool,
    include_graduated: bool = False,
) -> bool:
    """Hard eligibility gate executed BEFORE regex/keyword scoring."""
    exclusive_domain_tags, _, _ = _get_domain_rules()
    status = str(meta["status"])
    if status in INACTIVE_STATUSES:
        if not (include_graduated and status == "compiled_to_l1"):
            return False

    scope = str(meta["scope"])
    if scope == "repo" and not bool(meta["is_local_repo"]):
        return False

    case_tags: Set[str] = set(meta["stack_tags"])  # type: ignore[arg-type]
    if not case_tags:
        return True

    # Domain-exclusive tags NEVER leak unless explicitly in active_stack
    case_domains = case_tags & exclusive_domain_tags
    if case_domains and not case_domains.issubset(active_stack):
        return False

    if strict_stack:
        # Full strict subset check across ALL declared stack_tags (framework, bundler, test runner,
        # typescript, domain, and custom team tags like pinia/electron/graphql/tailwind).
        # 100% unified with load_graduated_by_gate().
        return case_tags.issubset(active_stack)

    active_fw = active_stack & FRAMEWORK_TAGS
    case_fw = case_tags & FRAMEWORK_TAGS
    if active_fw and case_fw and not case_fw.issubset(active_fw):
        return False

    active_bundlers = active_stack & BUNDLER_TAGS
    case_bundlers = case_tags & BUNDLER_TAGS
    if active_bundlers and case_bundlers and not case_bundlers.issubset(active_bundlers):
        return False

    active_runners = active_stack & TEST_RUNNER_TAGS
    case_runners = case_tags & TEST_RUNNER_TAGS
    if active_runners and case_runners and not case_runners.issubset(active_runners):
        return False

    return True


def _is_ascii(s: str) -> bool:
    return all(ord(c) < 128 for c in s)


def _norm_phrase(text: str) -> str:
    return _NORM_PHRASE_RE.sub(" ", text.strip().lower()).strip()


def _tokenize_lower(text_lower: str) -> Set[str]:
    """Single-pass tokenizer extracting compound identifiers, sub-words, and CJK segments."""
    tokens: Set[str] = set()
    for raw in _COMPOUND_OR_CJK_RE.findall(text_lower):
        if ord(raw[0]) >= 128:
            tokens.add(raw)
            continue
        cleaned = raw.strip(".:/-")
        if len(cleaned) >= 2:
            tokens.add(cleaned)
            if "." in cleaned or "-" in cleaned or "/" in cleaned or ":" in cleaned or "@" in cleaned:
                for sub in _SUBWORD_SPLIT_RE.split(cleaned):
                    if len(sub) >= 2:
                        tokens.add(sub)
    return tokens


def _extract_pattern_symbols(diff_patterns: Sequence[object]) -> Set[str]:
    """Extract high-signal literal identifiers (>=5 chars) embedded inside diff_patterns."""
    symbols: Set[str] = set()
    for raw in diff_patterns:
        p = str(raw).strip()
        if not p or GIT_HEADER_PATTERN_RE.match(p):
            continue
        # Remove regex escapes like \b, \s, \d, \w before finding literal identifiers
        cleaned = _PATTERN_ESCAPE_RE.sub(" ", p)
        cleaned = cleaned.replace("\\.", ".").replace("\\-", "-")
        for tok in _PATTERN_IDENT_RE.findall(cleaned):
            t_low = tok.strip(".-").lower()
            if len(t_low) >= 5 and t_low not in NOISY_GENERIC_WORDS:
                symbols.add(t_low)
    return symbols


def _strip_diff_headers(diff_text: str) -> str:
    """Remove git diff metadata header lines so passive keyword matching inspects code lines only."""
    if "diff --git " not in diff_text:
        return diff_text
    kept: List[str] = []
    for line in diff_text.splitlines():
        if (
            line.startswith("diff --git ")
            or line.startswith("index ")
            or line.startswith("--- ")
            or line.startswith("+++ ")
            or line.startswith("@@ ")
            or line.startswith("new file mode ")
            or line.startswith("deleted file mode ")
        ):
            continue
        kept.append(line)
    return "\n".join(kept)


def _keyword_matches(kw_lower: str, target_lower: str, token_set: Set[str]) -> bool:
    if not kw_lower:
        return False
    if _is_ascii(kw_lower):
        if len(kw_lower) < 3:
            return False
        if kw_lower in NOISY_GENERIC_WORDS:
            return False
        if " " not in kw_lower:
            if kw_lower in token_set:
                return True
            if any(c in kw_lower for c in (".", "-", "/", ":")):
                return bool(re.search(rf"(?<![a-z0-9_]){re.escape(kw_lower)}(?![a-z0-9_])", target_lower))
            return False
        return bool(re.search(rf"(?<![a-z0-9_]){re.escape(kw_lower)}(?![a-z0-9_])", target_lower))
    if len(kw_lower) < 2:
        return False
    return kw_lower in target_lower


def _parse_query_terms(raw_keywords: Sequence[str]) -> Tuple[str, str, List[str]]:
    """Return (full_query_lower, full_query_norm, deduplicated_query_tokens)."""
    cleaned_args = [str(x).strip() for x in raw_keywords if str(x).strip()]
    if not cleaned_args:
        return "", "", []
    full_lower = " ".join(cleaned_args).lower()
    full_norm = _norm_phrase(full_lower)

    tokens: List[str] = []
    seen: Set[str] = set()
    for arg in cleaned_args:
        for tok in re.split(r"[\s,;]+", arg.lower()):
            tok = tok.strip("()[]{}'\"`.,:;")
            if not tok or tok in seen:
                continue
            if _is_ascii(tok):
                if len(tok) < 3 or tok in NOISY_GENERIC_WORDS:
                    continue
            else:
                if len(tok) < 2:
                    continue
            seen.add(tok)
            tokens.append(tok)
    return full_lower, full_norm, tokens


def _extract_camel_subtokens(raw_text: str) -> Set[str]:
    """Extract meaningful >=4-char camelCase components (e.g. cacheGroups -> cache/groups, i18nReady -> i18n/ready)."""
    out: Set[str] = set()
    for word in re.findall(r"[A-Za-z0-9_]+", raw_text):
        parts = _CAMEL_BOUNDARY_RE.split(word)
        if len(parts) <= 1:
            continue
        for p in parts:
            pl = p.lower()
            if len(pl) >= 4 and pl not in NOISY_GENERIC_WORDS:
                out.add(pl)
    return out


def _prepare_case_index(
    eligible_entries: Sequence[Tuple[Dict[str, object], Path, bool, Dict[str, object]]]
) -> Tuple[List[Dict[str, object]], Dict[str, int], Dict[str, int], int]:
    """Pre-tokenize eligible cases once and compute corpus DF maps for IDF weighting."""
    prepared: List[Dict[str, object]] = []
    token_df: Dict[str, int] = {}
    pattern_df: Dict[str, int] = {}

    for case, base_dir, is_local, meta in eligible_entries:
        raw_case_kws = [str(k).strip() for k in case.get("keywords", []) if isinstance(k, str) and str(k).strip()]
        case_kws = [k.lower() for k in raw_case_kws]
        case_kw_set = set(case_kws)
        case_kw_norm_map: Dict[str, str] = {}
        case_kw_subtokens: Set[str] = set()
        for raw_kw, kw in zip(raw_case_kws, case_kws):
            nk = _norm_phrase(kw)
            if nk:
                case_kw_norm_map[nk] = kw
            for st in _tokenize_lower(kw):
                if st not in NOISY_GENERIC_WORDS:
                    case_kw_subtokens.add(st)
            case_kw_subtokens.update(_extract_camel_subtokens(raw_kw))

        diff_pats = [str(p).strip() for p in case.get("diff_patterns", []) if isinstance(p, str) and str(p).strip()]
        pattern_symbols = _extract_pattern_symbols(diff_pats)

        domain_lower = str(case.get("domain", "")).strip().lower()
        domain_norm = _norm_phrase(domain_lower) if domain_lower else ""

        id_cluster_text = f"{case.get('id', '')} {meta.get('cluster', '')}".lower()
        id_cluster_tokens = _tokenize_lower(id_cluster_text)

        one_liner_lower = str(case.get("one_liner", "")).lower()
        one_liner_tokens = _tokenize_lower(one_liner_lower)

        # Document frequency across all searchable fields of this case
        doc_terms: Set[str] = set()
        doc_terms.update(case_kw_set)
        doc_terms.update(case_kw_norm_map.keys())
        doc_terms.update(case_kw_subtokens)
        doc_terms.update(pattern_symbols)
        doc_terms.update(id_cluster_tokens)
        if domain_lower:
            doc_terms.add(domain_lower)
        if domain_norm:
            doc_terms.add(domain_norm)
        doc_terms.update(one_liner_tokens)
        for t in doc_terms:
            token_df[t] = token_df.get(t, 0) + 1

        for p in set(diff_pats):
            pattern_df[p] = pattern_df.get(p, 0) + 1

        prepared.append({
            "case": case,
            "base_dir": base_dir,
            "is_local": is_local,
            "meta": meta,
            "case_kws": case_kws,
            "case_kw_set": case_kw_set,
            "case_kw_norm_map": case_kw_norm_map,
            "case_kw_subtokens": case_kw_subtokens,
            "diff_patterns": diff_pats,
            "pattern_symbols": pattern_symbols,
            "domain_lower": domain_lower,
            "domain_norm": domain_norm,
            "id_cluster_text": id_cluster_text,
            "id_cluster_tokens": id_cluster_tokens,
            "one_liner_lower": one_liner_lower,
            "one_liner_tokens": one_liner_tokens,
        })

    return prepared, token_df, pattern_df, len(prepared)


def _idf_weight(
    term: str,
    df_map: Dict[str, int],
    total_docs: int,
    exponent: float = DIFF_IDF_EXPONENT,
) -> float:
    """Scale-invariant normalized IDF weight in (0, 1.0].

    Uses canonical smooth IDF `log((N + 1) / (df + 1)) + 1.0` normalized by the corpus
    maximum `log((N + 1) / 2.0) + 1.0` with a calibrated exponent (1.15 in diff mode)
    so ubiquitous spam decays sharply while genuine cross-stack patterns stay recallable
    at 500+ scale.
    """
    if total_docs <= 1:
        return 1.0
    df = max(1, df_map.get(term, 1))
    raw_idf = math.log((total_docs + 1.0) / (df + 1.0)) + 1.0
    max_idf = math.log((total_docs + 1.0) / 2.0) + 1.0
    ratio = min(1.0, raw_idf / max_idf) if max_idf > 0 else 1.0
    return ratio ** exponent


def _query_idf_weight(
    term: str,
    df_map: Dict[str, int],
    total_docs: int,
    explicit_query_only: bool,
) -> float:
    """Continuous scale-smooth IDF for explicit --keywords queries (no N=60 step cliff).

    In explicit --keywords mode without git diff, applies a continuous effective corpus
    floor `max(N, 60)` and gentle exponent so core domain terms (i18n, cache, router, lazy)
    scale smoothly across 31 -> 60 -> 61 -> 150 -> 500+ active cases, while ubiquitous spam
    terms (df/N > 0.35) ramp smoothly down to sharp IDF suppression.
    """
    if not explicit_query_only:
        return _idf_weight(term, df_map, total_docs)
    if total_docs <= 1:
        return 1.0
    df = max(1, df_map.get(term, 1))
    n_eff = max(float(total_docs), EXPLICIT_QUERY_SMOOTH_FLOOR)
    raw_idf = math.log((n_eff + 1.0) / (df + 1.0)) + 1.0
    max_idf = math.log((n_eff + 1.0) / 2.0) + 1.0
    ratio = min(1.0, raw_idf / max_idf) if max_idf > 0 else 1.0
    base_w = ratio ** EXPLICIT_QUERY_IDF_EXPONENT
    if total_docs >= 10:
        df_frac = df / float(total_docs)
        if df_frac > 0.42:
            blend = min(1.0, (df_frac - 0.42) / 0.12)
            sharp_w = _idf_weight(term, df_map, total_docs, exponent=1.35)
            return base_w * (1.0 - blend) + sharp_w * blend
    return base_w


def _diminishing_sum(weights: Sequence[float]) -> float:
    """Sum sorted hit scores with gentle diminishing returns (no hard ceiling ties)."""
    factors = (1.0, 0.72, 0.48, 0.30)
    total = 0.0
    for idx, val in enumerate(sorted(weights, reverse=True)):
        mult = factors[idx] if idx < len(factors) else 0.18
        total += val * mult
    return total


def _score_case_detailed(
    prep: Dict[str, object],
    files: Sequence[str],
    diff_text: str,
    diff_code_lower: str,
    diff_code_tokens: Set[str],
    query_full_lower: str,
    query_full_norm: str,
    query_tokens: Sequence[str],
    token_df: Dict[str, int],
    pattern_df: Dict[str, int],
    total_docs: int,
    active_stack: Set[str],
    total_corpus_size: Optional[int] = None,
) -> Tuple[float, float, float, List[str]]:
    """Score a case and return (total_score, content_score, non_broad_score, reasons)."""
    del total_corpus_size  # Continuous IDF depends smoothly on eligible docs only (no N=60 cliff)
    case: Dict[str, object] = prep["case"]  # type: ignore[assignment]
    has_diff = bool(diff_text.strip())
    has_query = bool(query_tokens) or bool(query_full_lower)
    has_content_input = has_diff or has_query
    explicit_query_only = has_query and (not has_diff)

    reasons: List[str] = []
    content_score = 0.0

    # 1. Diff pattern regex hits (highest-precision code signal, IDF-weighted, diminishing returns)
    diff_pat_scores: List[float] = []
    if has_diff:
        diff_pats: List[str] = prep["diff_patterns"]  # type: ignore[assignment]
        for p_str in diff_pats:
            rx = compile_diff_regex(p_str)
            if rx is None or not rx.search(diff_text):
                continue
            if GIT_HEADER_PATTERN_RE.match(p_str):
                # Weak structural hint only; cannot cross MIN_CONTENT_SCORE alone
                diff_pat_scores.append(1.0)
                reasons.append(f"diff-meta:/{p_str}/")
                continue
            p_w = _idf_weight(p_str, pattern_df, total_docs)
            base_w = 2.4 if TRIVIAL_DIFF_PATTERN_RE.match(p_str) else 6.0
            diff_pat_scores.append(base_w * p_w)
            reasons.append(f"diff:/{p_str}/")
        if diff_pat_scores:
            content_score += _diminishing_sum(diff_pat_scores)

    # 2. Passive diff keyword hits (against stripped diff code lines only, IDF-weighted)
    if has_diff and diff_code_lower:
        case_kws: List[str] = prep["case_kws"]  # type: ignore[assignment]
        kw_scores: List[float] = []
        kw_hits: List[str] = []
        for kw in case_kws:
            if _keyword_matches(kw, diff_code_lower, diff_code_tokens):
                w = _idf_weight(kw, token_df, total_docs)
                kw_scores.append(2.8 * w)
                kw_hits.append(kw)
        if kw_scores:
            content_score += _diminishing_sum(kw_scores)
            reasons.append(f"kw:{','.join(kw_hits[:3])}")

    # 3. Explicit --keywords pre-coding query matching (IDF-weighted, phrase-aware, no double counting)
    if has_query:
        case_kw_set: Set[str] = prep["case_kw_set"]  # type: ignore[assignment]
        case_kw_norm_map: Dict[str, str] = prep["case_kw_norm_map"]  # type: ignore[assignment]
        case_kw_subtokens: Set[str] = prep["case_kw_subtokens"]  # type: ignore[assignment]
        pattern_symbols: Set[str] = prep["pattern_symbols"]  # type: ignore[assignment]
        domain_lower: str = str(prep.get("domain_lower", ""))
        domain_norm: str = str(prep.get("domain_norm", ""))
        id_cluster_text: str = prep["id_cluster_text"]  # type: ignore[assignment]
        id_cluster_tokens: Set[str] = prep["id_cluster_tokens"]  # type: ignore[assignment]
        one_liner_lower: str = prep["one_liner_lower"]  # type: ignore[assignment]
        one_liner_tokens: Set[str] = prep["one_liner_tokens"]  # type: ignore[assignment]

        q_scores: List[float] = []
        q_hit_weights: List[float] = []
        q_hits: List[str] = []
        covered_query_words: Set[str] = set()

        # 3a. Exact multi-word or CJK case_kw phrase match inside full query
        for nk, orig_kw in case_kw_norm_map.items():
            matched_phrase = False
            if not _is_ascii(orig_kw) and len(orig_kw) >= 2:
                if orig_kw in query_full_lower:
                    matched_phrase = True
            elif " " in nk and len(nk) >= 5:
                if re.search(rf"(?<![a-z0-9_]){re.escape(nk)}(?![a-z0-9_])", query_full_norm):
                    matched_phrase = True
            if matched_phrase:
                w = _query_idf_weight(orig_kw, token_df, total_docs, explicit_query_only)
                q_scores.append(4.8 * w)
                q_hit_weights.append(w)
                q_hits.append(orig_kw)
                for part in nk.split():
                    covered_query_words.add(part)
                covered_query_words.add(orig_kw)

        # 3b. Per-token query matching (prioritize exact keywords > diff symbols > subtokens > id/cluster/domain > one_liner)
        for q in query_tokens:
            q_norm = _norm_phrase(q)
            if q in covered_query_words or q_norm in covered_query_words:
                continue
            w = _query_idf_weight(q, token_df, total_docs, explicit_query_only)
            if q in case_kw_set or q_norm in case_kw_norm_map:
                q_scores.append(4.5 * w)
                q_hit_weights.append(w)
                q_hits.append(q)
            elif q in pattern_symbols:
                q_scores.append((4.2 if explicit_query_only else 4.0) * w)
                q_hit_weights.append(w)
                q_hits.append(q)
            elif q in case_kw_subtokens:
                q_scores.append((4.0 if explicit_query_only else 3.2) * w)
                q_hit_weights.append(w)
                q_hits.append(q)
            elif _keyword_matches(q, id_cluster_text, id_cluster_tokens) or (
                domain_lower and (q == domain_lower or q_norm == domain_norm)
            ):
                q_scores.append((3.95 if explicit_query_only else 2.6) * w)
                q_hit_weights.append(w)
                q_hits.append(q)
            elif _keyword_matches(q, one_liner_lower, one_liner_tokens):
                # Low-weight prose fallback: cannot admit a case alone on a single generic word
                q_scores.append((1.4 if w >= 0.65 else 0.8) * w)
                q_hit_weights.append(w * 0.5)
                q_hits.append(q)

        if q_scores:
            q_total = _diminishing_sum(q_scores)
            # Multi-term synergy & query-coverage boost weighted by matched specificity
            if len(q_scores) >= 2:
                avg_w = sum(q_hit_weights) / float(len(q_hit_weights))
                q_total += min(2.4, (len(q_scores) - 1) * 0.85 * avg_w)
            if len(query_tokens) >= 2:
                cov = min(1.0, len(q_scores) / float(len(query_tokens)))
                q_total *= (0.88 + 0.24 * cov)
            content_score += q_total
            reasons.append(f"query:{','.join(q_hits[:4])}")

    # Hard admission gate: when diff or --keywords is provided, NEVER admit pure path-glob-only candidates
    if has_content_input and content_score < MIN_CONTENT_SCORE:
        return 0.0, 0.0, 0.0, []

    # 4. File glob scoring (boost/rank helper after content match; standalone ONLY in file-only mode)
    glob_score = 0.0
    specific_glob_score = 0.0
    has_specific_glob = False
    if files:
        best_glob_weights: List[float] = []
        specific_glob_weights: List[float] = []
        for glob in case.get("file_globs", []):
            g_str = str(glob).strip()
            if not g_str:
                continue
            rx = glob_to_regex(g_str)
            matched = [f for f in files if rx.search(f)]
            if matched:
                weight, is_broad = classify_glob_weight(g_str)
                if not is_broad:
                    has_specific_glob = True
                    specific_glob_weights.append(weight)
                best_glob_weights.append(weight)
                reasons.append(f"file:{g_str} ({matched[0]})")
        if best_glob_weights:
            glob_score = min(2.4, _diminishing_sum(best_glob_weights))
        if specific_glob_weights:
            specific_glob_score = min(2.4, _diminishing_sum(specific_glob_weights))

    if has_content_input:
        non_broad_score = content_score + specific_glob_score
        total_score = content_score + glob_score
        # Broad globs alone may NEVER pad a sub-threshold content match across MIN_TOTAL_SCORE
        if non_broad_score < MIN_TOTAL_SCORE:
            return 0.0, 0.0, 0.0, []
    else:
        # Pure --files lookup (no diff, no keywords): require at least one specific (non-broad) glob
        if not has_specific_glob or glob_score < MIN_FILE_ONLY_SCORE:
            return 0.0, 0.0, 0.0, []
        meta: Dict[str, object] = prep["meta"]  # type: ignore[assignment]
        case_tags: Set[str] = set(meta["stack_tags"])  # type: ignore[arg-type]
        stack_bonus = 0.35 if (case_tags and case_tags.issubset(active_stack)) else 0.0
        total_score = glob_score + stack_bonus
        non_broad_score = specific_glob_score + stack_bonus

    return round(total_score, 3), round(content_score, 3), round(non_broad_score, 3), reasons


def score_case(
    prep: Dict[str, object],
    files: Sequence[str],
    diff_text: str,
    diff_code_lower: str,
    diff_code_tokens: Set[str],
    query_full_lower: str,
    query_full_norm: str,
    query_tokens: Sequence[str],
    token_df: Dict[str, int],
    pattern_df: Dict[str, int],
    total_docs: int,
    active_stack: Set[str],
    total_corpus_size: Optional[int] = None,
) -> Tuple[float, List[str]]:
    total_score, _, _, reasons = _score_case_detailed(
        prep,
        files,
        diff_text,
        diff_code_lower,
        diff_code_tokens,
        query_full_lower,
        query_full_norm,
        query_tokens,
        token_df,
        pattern_df,
        total_docs,
        active_stack,
        total_corpus_size=total_corpus_size,
    )
    return total_score, reasons


SHARD_DOMAIN_MAP: Dict[str, Set[str]] = {
    "A": {"domain-logic", "async-resilience", "state-sync", "data-integrity", "precision", "protocol-contract", "db-migration", "security-auth"},
    "B": {"security", "security-auth", "async-resilience", "build-cache-assets", "i18n-routing", "rendering-hydration", "performance", "cache-storage", "side-effects"},
    "C": {"testing", "compat-projection", "type-safety", "state-sync", "domain-logic", "anti-bypass"},
}


def _extract_fix_hint(
    base_dir: Path,
    doc_rel: str,
    *,
    is_local_repo: bool = False,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
    repo: Optional[Path] = None,
) -> str:
    """Read-only extraction of `**Fix Pattern**:` (<= 160 chars) from matched case Markdown (0 index.json schema change)."""
    if not doc_rel:
        return ""
    text: Optional[str] = None
    use_r = is_local_repo and reader is not None and repo is not None and (
        reader.audit_mode or (ref is not None and ref != "WORKTREE")
    )
    if use_r and reader is not None and repo is not None:
        try:
            rel_base = str(base_dir.resolve().relative_to(repo.resolve())).replace("\\", "/")
            rel_doc = _strip_dot_slash(f"{rel_base}/{doc_rel}")
            text = reader.read(ref, rel_doc)
        except ValueError:
            text = None
    else:
        doc_path = base_dir / doc_rel
        if doc_path.is_file():
            try:
                text = doc_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = None
    if not text:
        return ""
    m = re.search(r"(?:\*\*Fix Pattern\*\*|###?\s*Fix Pattern)\s*:?\s*(.+?)(?:\n\s*-\s*\*\*|\n##|\Z)", text, re.DOTALL | re.IGNORECASE)
    if not m:
        return ""
    snippet = re.sub(r"\s+", " ", m.group(1)).strip().lstrip("1.").strip("-* ").strip()
    return snippet[:160]


def _load_index_entries(
    index_path: Path,
    is_local_repo: bool = False,
    *,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
    repo: Optional[Path] = None,
) -> List[Tuple[Dict[str, object], Path, bool]]:
    use_r = is_local_repo and reader is not None and repo is not None and (
        reader.audit_mode or (ref is not None and ref != "WORKTREE")
    )
    if use_r and reader is not None and repo is not None:
        try:
            rel_idx = _strip_dot_slash(str(index_path.resolve().relative_to(repo.resolve())).replace("\\", "/"))
        except ValueError:
            return []
        data = reader.read_json(rel_idx, ref)
        if not data:
            return []
    else:
        if not index_path.is_file():
            return []
        try:
            data = json.loads(index_path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            return []
    base_dir = index_path.parent
    out: List[Tuple[Dict[str, object], Path, bool]] = []
    for c in data.get("cases", []):  # type: ignore[union-attr]
        if isinstance(c, dict) and c.get("id"):
            out.append((c, base_dir, is_local_repo))
    return out


def load_graduated_by_gate(
    index_path: Optional[Path] = None,
    repo: Optional[Path] = None,
    active_stack: Optional[Sequence[str]] = None,
    *,
    stack_info: Optional[Dict[str, object]] = None,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
) -> Dict[str, List[Dict[str, object]]]:
    """Map L1 gate IDs to active/compiled_to_l1 postmortems (uses passed stack_info/reader to avoid redundant disk reads)."""
    primary_idx = index_path or DEFAULT_INDEX_PATH
    entries = _load_index_entries(primary_idx, is_local_repo=False)
    if repo is not None:
        for local_idx in resolve_repo_postmortem_indices(repo, reader=reader, ref=ref):
            if local_idx.resolve() != primary_idx.resolve():
                entries.extend(_load_index_entries(local_idx, is_local_repo=True, reader=reader, ref=ref, repo=repo))

    deduped_by_id: Dict[str, Tuple[Dict[str, object], Path, bool]] = {}
    for entry in entries:
        cid = str(entry[0]["id"])
        if cid not in deduped_by_id or entry[2]:
            deduped_by_id[cid] = entry

    eff_filter: Optional[Set[str]] = expand_stack_tags(active_stack) if active_stack is not None else None
    if eff_filter is not None and repo is not None:
        grad_repo_stack = stack_info if stack_info is not None else detect_repo_stack(repo, reader=reader, ref=ref)
        if grad_repo_stack.get("is_monorepo"):
            eff_filter.update(_read_config_extra_stack_tags(repo, None, reader=reader, ref=ref))
        else:
            eff_filter.update(_load_repo_extra_stack_tags(repo, grad_repo_stack, reader=reader, ref=ref))
        for dom in grad_repo_stack.get("diff_matched_domains", []) or []:
            eff_filter.add(str(dom).lower())
    gate_map: Dict[str, List[Dict[str, object]]] = {}
    gate_re = re.compile(r"\bG\d+_[A-Z0-9_]+\b")
    for case, base_dir, is_local in deduped_by_id.values():
        meta = normalize_case_meta(case, is_local_repo=is_local)
        status = str(meta["status"])
        if status in ARCHIVED_STATUSES:
            continue
        scope = str(meta["scope"])
        if scope == "repo" and not is_local:
            continue
        pm_tags: Set[str] = set(meta["stack_tags"])  # type: ignore[arg-type]
        if eff_filter is not None and pm_tags and not pm_tags.issubset(eff_filter):
            continue
        l1_check = str(case.get("l1_check", ""))
        gates = gate_re.findall(l1_check)
        if not gates:
            continue
        doc_rel = str(case.get("doc", ""))
        item: Dict[str, object] = {
            "id": str(case["id"]),
            "one_liner": str(case.get("one_liner", "")),
            "status": status,
            "scope": scope,
            "stack_tags": sorted(pm_tags),
            "doc_path": str((base_dir / doc_rel).resolve()) if doc_rel else "",
        }
        for g in set(gates):
            gate_map.setdefault(g, []).append(item)

    for g in gate_map:
        gate_map[g].sort(
            key=lambda r: (0 if r["status"] in ("compiled_to_l1", "automated_in_l1") else 1, str(r["id"]))
        )
    return gate_map


def match_cases(
    repo: Optional[Path],
    base: str = "auto",
    head: str = "HEAD",
    keywords: Optional[Sequence[str]] = None,
    top_k: int = 3,
    *,
    index_path: Optional[Path] = None,
    stack_override: Optional[Sequence[str]] = None,
    extra_files: Optional[Sequence[str]] = None,
    worktree: Optional[bool] = None,
    include_graduated: bool = False,
    precomputed_diff: Optional[Tuple[List[str], str]] = None,
    precomputed_stack: Optional[Sequence[str]] = None,
    precomputed_repo_stack: Optional[Dict[str, object]] = None,
    diff_text_override: Optional[str] = None,
    audit_mode: bool = False,
    reader: Optional[RepoReader] = None,
    ref: Optional[str] = None,
    shard: str = "all",
) -> List[Dict[str, object]]:
    """Match Top-K active, stack-compatible, cluster-diverse historical postmortems with optional shard & fix_hint."""
    if audit_mode and worktree is True:
        raise ValueError("--audit-mode cannot be combined with --worktree.")
    files: List[str] = list(extra_files or [])
    diff_text = ""
    eff_reader = reader
    eff_ref = ref

    if precomputed_diff is not None:
        p_files, p_diff = precomputed_diff
        files = sorted(set(files) | set(p_files))
        diff_text = p_diff
    elif diff_text_override is not None:
        diff_text = diff_text_override
    elif repo is not None:
        eff_wt = False if audit_mode else worktree
        strict_refs = bool(audit_mode or (base.strip().lower() != "auto" and eff_wt is False))
        diff_ctx = collect_diff_context(repo, base=base, head=head, worktree=eff_wt, strict_refs=strict_refs)
        if diff_ctx.get("ref_error"):
            raise RuntimeError(str(diff_ctx["ref_error"]))
        files = sorted(set(files) | set(diff_ctx.get("changed_files", [])))
        diff_text = str(diff_ctx.get("diff_text", ""))
        use_wt = bool(diff_ctx.get("use_worktree"))
        if eff_ref is None:
            eff_ref = None if use_wt else str(diff_ctx.get("head_sha") or head)
        if eff_reader is None:
            eff_reader = RepoReader(repo, ref=eff_ref, audit_mode=audit_mode)

    if repo is not None and eff_reader is None and audit_mode:
        eff_reader = RepoReader(repo, ref=eff_ref or head, audit_mode=True)

    repo_stack: Optional[Dict[str, object]] = precomputed_repo_stack
    if stack_override:
        active_stack = expand_stack_tags(stack_override)
        strict_stack = True
    elif precomputed_stack is not None:
        active_stack = expand_stack_tags(precomputed_stack)
        strict_stack = True
    elif repo is not None:
        if repo_stack is None:
            gen_globs = read_config_generated_globs(repo, reader=eff_reader, ref=eff_ref)
            by_file = parse_diff_by_file(diff_text) if diff_text else {}
            ui_micro = detect_ui_micro_edit_files(diff_text, generated_globs=gen_globs, max_lines=30) if diff_text else set()
            r_for_clean = eff_reader or RepoReader(repo)
            cur_ref_clean = eff_ref or ("WORKTREE" if not audit_mode else head)
            clean_add = collect_clean_added_code(by_file, r_for_clean, cur_ref_clean, generated_globs=gen_globs) if by_file else ""
            clean_mod = (
                collect_clean_modified_code(
                    by_file, r_for_clean, cur_ref_clean, generated_globs=gen_globs, ui_micro_edit_files=ui_micro
                )
                if by_file
                else ""
            )
            repo_stack = detect_repo_stack(
                repo,
                scope_files=files or None,
                reader=eff_reader,
                ref=eff_ref,
                diff_text=diff_text,
                clean_added_code=clean_add,
                clean_modified_code=clean_mod,
            )
        active_stack = expand_stack_tags(repo_stack.get("stack_tags", []))
        strict_stack = True
    else:
        inferred, _ = infer_query_stack(keywords or [], files)
        active_stack = inferred
        strict_stack = False

    primary_idx = index_path if index_path is not None else DEFAULT_INDEX_PATH
    entries = _load_index_entries(primary_idx, is_local_repo=False)
    if repo is not None:
        for local_idx in resolve_repo_postmortem_indices(repo, reader=eff_reader, ref=eff_ref):
            if local_idx.resolve() != primary_idx.resolve():
                entries.extend(
                    _load_index_entries(local_idx, is_local_repo=True, reader=eff_reader, ref=eff_ref, repo=repo)
                )

    # Deduplicate by ID, preferring repo-local overlay if identical ID exists
    deduped_by_id: Dict[str, Tuple[Dict[str, object], Path, bool]] = {}
    for entry in entries:
        cid = str(entry[0]["id"])
        if cid not in deduped_by_id or entry[2]:
            deduped_by_id[cid] = entry

    normalized_entries: List[Tuple[Dict[str, object], Path, bool, Dict[str, object]]] = []
    candidate_tags: Set[str] = set()
    for case, base_dir, is_local in deduped_by_id.values():
        meta = normalize_case_meta(case, is_local_repo=is_local)
        normalized_entries.append((case, base_dir, is_local, meta))
        candidate_tags.update(meta["stack_tags"])  # type: ignore[arg-type]

    if repo is not None:
        if stack_override and not files:
            active_stack.update(_read_config_extra_stack_tags(repo, None, reader=eff_reader, ref=eff_ref))
        else:
            if repo_stack is None:
                repo_stack = detect_repo_stack(repo, scope_files=files or None, reader=eff_reader, ref=eff_ref)
            scoped_pkgs = repo_stack.get("scoped_packages") if isinstance(repo_stack, dict) else []
            if stack_override and not scoped_pkgs:
                active_stack.update(_read_config_extra_stack_tags(repo, None, reader=eff_reader, ref=eff_ref))
            else:
                active_stack.update(_load_repo_extra_stack_tags(repo, repo_stack, candidate_tags, reader=eff_reader, ref=eff_ref))

    shard_key = (shard or "all").strip().upper()
    shard_domains = SHARD_DOMAIN_MAP.get(shard_key)

    eligible_entries: List[Tuple[Dict[str, object], Path, bool, Dict[str, object]]] = []
    for case, base_dir, is_local, meta in normalized_entries:
        if is_case_eligible(meta, active_stack, strict_stack, include_graduated=include_graduated):
            eligible_entries.append((case, base_dir, is_local, meta))

    if not eligible_entries:
        return []

    active_corpus_size = sum(1 for _, _, _, meta in normalized_entries if str(meta["status"]) == "active")
    prepared, token_df, pattern_df, total_docs = _prepare_case_index(eligible_entries)

    diff_for_match = diff_text[:60000] if len(diff_text) > 60000 else diff_text
    diff_code_lower = _strip_diff_headers(diff_for_match).lower() if diff_for_match.strip() else ""
    diff_code_tokens = _tokenize_lower(diff_code_lower) if diff_code_lower else set()
    query_full_lower, query_full_norm, query_tokens = _parse_query_terms(keywords or [])

    scored: List[Dict[str, object]] = []
    for prep in prepared:
        s, content_s, non_broad_s, reasons = _score_case_detailed(
            prep,
            files,
            diff_for_match,
            diff_code_lower,
            diff_code_tokens,
            query_full_lower,
            query_full_norm,
            query_tokens,
            token_df,
            pattern_df,
            total_docs,
            active_stack,
            total_corpus_size=active_corpus_size,
        )
        if s > 0:
            case = prep["case"]  # type: ignore[assignment]
            base_dir = prep["base_dir"]  # type: ignore[assignment]
            is_local_case = bool(prep["is_local"])
            meta = prep["meta"]  # type: ignore[assignment]
            dom_s = str(case.get("domain", "")).lower()
            if shard_domains is not None and dom_s in shard_domains:
                s = round(s * 1.35, 2)
                reasons = [f"shard:{shard_key}"] + list(reasons)
            elif shard_domains is not None:
                continue
            doc_rel = str(case.get("doc", ""))
            scored.append({
                "id": str(case["id"]),
                "severity": str(case.get("severity", "P1")),
                "domain": str(case.get("domain", "")),
                "scope": str(meta["scope"]),
                "stack_tags": sorted(meta["stack_tags"]),  # type: ignore[arg-type]
                "cluster": str(meta["cluster"]),
                "score": round(s, 2),
                "one_liner": str(case.get("one_liner", "")),
                "l1_check": str(case.get("l1_check", "")),
                "doc_path": str((base_dir / doc_rel).resolve()) if doc_rel else "",
                "reasons": reasons[:4],
                "_base_dir": base_dir,
                "_doc_rel": doc_rel,
                "_is_local": is_local_case,
                "_content_score": content_s,
                "_non_broad_score": non_broad_s,
            })

    if not scored:
        return []

    scored.sort(key=lambda x: (-float(x["score"]), SEVERITY_RANK.get(str(x["severity"]), 9), str(x["id"])))

    top1_score = float(scored[0]["score"])
    has_content_input = bool(diff_for_match.strip()) or bool(query_tokens) or bool(query_full_lower)
    min_floor = MIN_TOTAL_SCORE if has_content_input else MIN_FILE_ONLY_SCORE
    eff_top1 = min(top1_score, TOP1_CUTOFF_SCORE_CAP)
    pass1_cutoff = max(min_floor, eff_top1 * TOP1_RELATIVE_CUTOFF)
    backfill_cutoff = max(min_floor, top1_score * BACKFILL_RELATIVE_CUTOFF)

    selected: List[Dict[str, object]] = []
    deferred_same_cluster: List[Dict[str, object]] = []
    seen_clusters: Set[str] = set()
    for item in scored:
        if float(item["score"]) < pass1_cutoff:
            break
        cl = str(item.get("cluster", ""))
        if cl and cl in seen_clusters:
            deferred_same_cluster.append(item)
            continue
        if cl:
            seen_clusters.add(cl)
        selected.append(item)
        if len(selected) >= top_k:
            break

    if len(selected) < top_k and deferred_same_cluster:
        for item in deferred_same_cluster:
            if len(selected) >= top_k:
                break
            item_score = float(item["score"])
            item_content = float(item["_content_score"])
            item_non_broad = float(item["_non_broad_score"])
            if item_score < backfill_cutoff:
                continue
            if has_content_input:
                if item_content < MIN_TOTAL_SCORE or item_non_broad < backfill_cutoff:
                    continue
            selected.append(item)

    for item in selected:
        bdir = item.pop("_base_dir", None)
        drel = str(item.pop("_doc_rel", ""))
        isloc = bool(item.pop("_is_local", False))
        item.pop("_content_score", None)
        item.pop("_non_broad_score", None)
        if isinstance(bdir, Path) and drel:
            hint = _extract_fix_hint(bdir, drel, is_local_repo=isloc, reader=eff_reader, ref=eff_ref, repo=repo)
            if hint:
                item["fix_hint"] = hint
    return selected


def main() -> None:
    ap = argparse.ArgumentParser(description="Match relevant historical postmortems against git diff or keywords.")
    ap.add_argument("--repo", default="", help="Git repository path (omitting with --files/--keywords skips git)")
    ap.add_argument("--base", default="auto", help="Base git ref (default: auto)")
    ap.add_argument("--head", default="HEAD", help="Head git ref (or WORKTREE)")
    wt_group = ap.add_mutually_exclusive_group()
    wt_group.add_argument("--worktree", action="store_true", help="Include uncommitted working-tree changes")
    wt_group.add_argument("--no-worktree", action="store_true", help="Committed base...head diff only")
    ap.add_argument("--audit-mode", action="store_true", help="Mode B strict read-only PR audit (forbids --worktree, requires resolvable SHA)")
    ap.add_argument("--shard", choices=["A", "B", "C", "all"], default="all", help="Filter/prioritize matches for L2 shard A/B/C or all")
    ap.add_argument("--diff-file", default="", help="Read diff text directly from file (skips git diff subprocesses)")
    ap.add_argument("--keywords", nargs="*", default=[], help="Optional keywords for pre-coding lookup")
    ap.add_argument("--files", nargs="*", default=[], help="Optional target file paths for pre-coding lookup")
    ap.add_argument("--stack", nargs="*", default=[], help="Explicit stack tags override (e.g. --stack vue,vite)")
    ap.add_argument("--index", default="", help="Override postmortem index.json path")
    ap.add_argument("--no-git", action="store_true", help="Match using only --keywords/--files (skip git diff)")
    ap.add_argument("--include-graduated", action="store_true", help="Also include compiled_to_l1 cases")
    ap.add_argument("--top", type=int, default=3, help="Max cases to return (default: 3)")
    ap.add_argument("--json", action="store_true", help="Output compact JSON")
    args = ap.parse_args()

    if args.audit_mode and args.worktree:
        print("ERROR: --audit-mode cannot be combined with --worktree.", file=sys.stderr)
        sys.exit(2)

    diff_override: Optional[str] = None
    if args.diff_file:
        if args.diff_file == "-":
            diff_override = sys.stdin.read()
        else:
            diff_override = Path(args.diff_file).read_text(encoding="utf-8", errors="replace")

    if args.no_git:
        repo: Optional[Path] = Path(args.repo).resolve() if args.repo else None
        if diff_override is None:
            diff_override = ""
    elif args.repo:
        repo = Path(args.repo).resolve()
    elif diff_override is not None or args.files or (args.keywords and args.stack):
        repo = None
    else:
        repo = Path(".").resolve()

    idx_path = Path(args.index).resolve() if args.index else None
    wt_flag: Optional[bool] = True if args.worktree else (False if (args.no_worktree or args.audit_mode) else None)

    try:
        hits = match_cases(
            repo,
            args.base,
            args.head,
            args.keywords,
            args.top,
            index_path=idx_path,
            stack_override=args.stack or None,
            extra_files=args.files or None,
            worktree=wt_flag,
            include_graduated=args.include_graduated,
            diff_text_override=diff_override,
            audit_mode=args.audit_mode,
            shard=args.shard,
        )
    except (RuntimeError, ValueError) as exc:
        if args.json:
            print(json.dumps({"status": "AUDIT_SHA_UNRESOLVED", "error": str(exc)}, indent=2, ensure_ascii=False))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)

    if args.json:
        print(json.dumps({"matched_count": len(hits), "shard": args.shard, "matches": hits}, indent=2, ensure_ascii=False))
        return

    if not hits:
        print("POSTMORTEM MATCH: 0 relevant historical cases matched.")
        return

    print(f"POSTMORTEM MATCH: Top {len(hits)} relevant historical cases (read ONLY these docs if needed):")
    for h in hits:
        cl_str = f", cluster={h['cluster']}" if h.get("cluster") else ""
        print(f"  [{h['severity']}] {h['id']} (score={h['score']}, {h['domain']}{cl_str}): {h['one_liner']}")
        if h.get("fix_hint"):
            print(f"      fix_hint: {h['fix_hint']}")
        print(f"      reasons: {'; '.join(h['reasons'])}")
        print(f"      doc: {h['doc_path']}")


if __name__ == "__main__":
    main()
